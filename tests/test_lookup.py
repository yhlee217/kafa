"""대행사 건의 원본 결제내역 되찾기 — 합성 데이터만 쓴다."""
import csv
import sqlite3
from decimal import Decimal
from pathlib import Path

import pytest

from kafa.lookup.merge import AMBIGUOUS, FOUND, MISSING, STILL_AGENT, merge_statements
from kafa.lookup.request import build_plan
from kafa.lookup.statements import (find_header, normalize_amount, normalize_date,
                                    read_statement)


# ── 표기 정규화: 카드사마다 날짜·금액 모양이 다르다 ──

@pytest.mark.parametrize("raw,want", [
    ("2026-07-15", "2026-07-15"), ("20260715", "2026-07-15"),
    ("2026.07.15", "2026-07-15"), ("2026/7/5", "2026-07-05"),
    ("2026년 7월 5일", "2026-07-05"), ("2026-07-15 13:22:01", "2026-07-15"),
    ("", ""), (None, ""), ("2026-13-40", ""), ("합계", ""),
])
def test_dates_land_on_one_shape(raw, want):
    assert normalize_date(raw) == want


@pytest.mark.parametrize("raw,want", [
    ("1,234원", 1234), ("(1,234)", -1234), ("-1234", -1234),
    ("￦ 5,000", 5000), ("", 0), ("abc", 0), ("0", 0),
])
def test_amounts_land_on_one_shape(raw, want):
    assert normalize_amount(raw) == Decimal(want)


# ── 이용내역 읽기: 헤더가 첫 줄에 없다 ──

def _write_statement(path, header_rows, rows, encoding="utf-8-sig"):
    with Path(path).open("w", encoding=encoding, newline="") as fh:
        w = csv.writer(fh)
        for r in header_rows:
            w.writerow(r)
        for r in rows:
            w.writerow(r)


def test_header_is_found_below_a_title_block(tmp_path):
    """카드사 명세서는 제목·조회기간이 위에 붙는다."""
    f = tmp_path / "001_합성카드.csv"
    _write_statement(f, [["합성카드 이용내역"], ["조회기간: 2026.01~2026.07"], [],
                         ["이용일자", "이용가맹점", "이용금액", "승인번호"]],
                     [["2026.03.02", "행복상사", "11,000", "30001234"]])
    rows = read_statement(f)
    assert len(rows) == 1
    assert rows[0].날짜 == "2026-03-02" and rows[0].금액 == Decimal(11000)
    assert rows[0].가맹점 == "행복상사" and rows[0].승인번호 == "30001234"


def test_alternate_column_wording_still_reads(tmp_path):
    f = tmp_path / "002_다른카드.csv"
    _write_statement(f, [["승인일자", "이용하신곳", "승인금액"]],
                     [["20260415", "동네카페", "5500"]])
    rows = read_statement(f)
    assert rows[0].가맹점 == "동네카페" and rows[0].금액 == Decimal(5500)


def test_cp949_statement_reads(tmp_path):
    f = tmp_path / "003_구형카드.csv"
    _write_statement(f, [["이용일자", "가맹점명", "이용금액"]],
                     [["2026.05.06", "한빛문구", "3,300"]], encoding="cp949")
    assert read_statement(f)[0].가맹점 == "한빛문구"


def test_rows_without_a_date_or_amount_are_dropped(tmp_path):
    """소계·안내 줄은 데이터가 아니다."""
    f = tmp_path / "004.csv"
    _write_statement(f, [["이용일자", "가맹점명", "이용금액"]],
                     [["2026.05.06", "한빛문구", "3,300"],
                      ["", "소계", "3,300"], ["합계", "", ""]])
    assert len(read_statement(f)) == 1


def test_unknown_layout_says_what_to_fix(tmp_path):
    f = tmp_path / "005.csv"
    _write_statement(f, [["처음", "보는", "컬럼"]], [["a", "b", "c"]])
    with pytest.raises(ValueError, match="statements.yaml"):
        read_statement(f)


def test_find_header_reports_no_match():
    assert find_header([["가", "나"], ["다", "라"]]) == (-1, {})


# ── 의뢰서 만들기 ──

def _db(tmp_path, rows):
    path = tmp_path / "kafa.db"
    con = sqlite3.connect(path)
    con.execute("create table clients (client_id text primary key, name text, created_at text)")
    con.execute("create table vouchers (voucher_key text primary key, client_id text,"
                " period text, 거래일자 text, 거래처 text, 사업자번호 text, 품명 text,"
                " 업태 text, 종목 text, 공급가액 text, 세액 text, 비과세 text, 합계 text,"
                " 유형코드 int, 차변계정코드 int, 대변계정코드 int, 공제여부 text,"
                " 판정유형 text, 신뢰도 real, 추천근거 text, skipped int, skip_reason text,"
                " source_file text, ingested_at text)")
    for cid in {r[0] for r in rows}:
        con.execute("insert into clients values (?,?,?)", (cid, f"합성{cid}", ""))
    for i, (cid, 날짜, 거래처, 합계, skipped) in enumerate(rows):
        con.execute("insert into vouchers (voucher_key, client_id, 거래일자, 거래처,"
                    " 합계, 업태, 종목, skipped) values (?,?,?,?,?,'','',?)",
                    (f"k{i}", cid, 날짜, 거래처, 합계, skipped))
    con.commit()
    con.close()
    return path


def test_plan_covers_the_period_and_hides_names(tmp_path):
    db = _db(tmp_path, [
        ("c1", "2026-03-02", "토스페이먼츠 주식회사", "11000", 0),
        ("c1", "2026-05-09", "한국정보통신（주）", "22000", 0),
        ("c2", "2026-04-01", "주식회사 티머니", "1500", 0),
        ("c2", "2026-04-02", "행복상사", "9000", 0),          # 대행사 아님 → 제외
    ])
    plans = build_plan(db, tmp_path / "out")
    assert [p.건수 for p in plans] == [2, 1]
    assert plans[0].기간_시작 == "2026-03-02" and plans[0].기간_끝 == "2026-05-09"

    seen = (tmp_path / "out" / "lookup_plan.csv").read_text(encoding="utf-8-sig")
    assert "합성c1" not in seen and "토스페이먼츠" not in seen   # 조수는 실명을 못 본다
    assert "합성c1" in (tmp_path / "out" / "lookup_index.csv").read_text(encoding="utf-8-sig")


def test_plan_skips_rows_that_are_not_vouchers(tmp_path):
    db = _db(tmp_path, [("c1", "2026-03-02", "토스페이먼츠 주식회사", "11000", 1)])
    assert build_plan(db, tmp_path / "out") == []


def test_plan_can_narrow_to_one_group(tmp_path):
    db = _db(tmp_path, [
        ("c1", "2026-03-02", "토스페이먼츠 주식회사", "11000", 0),
        ("c1", "2026-03-03", "주식회사 티머니", "1500", 0),
    ])
    plans = build_plan(db, tmp_path / "out", groups={"결제대행"})
    assert len(plans) == 1 and plans[0].건수 == 1


# ── 대조 ──

def _targets(tmp_path, rows):
    path = tmp_path / "lookup_targets.csv"
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["번호", "client_id", "수임처", "거래일자", "합계", "거래처", "갈래"])
        w.writerows(rows)
    return path


def test_merge_finds_the_real_merchant(tmp_path):
    t = _targets(tmp_path, [["1", "c1", "합성c1", "2026-03-02", "11000",
                             "토스페이먼츠 주식회사", "결제대행"]])
    s = tmp_path / "001_합성카드.csv"
    _write_statement(s, [["이용일자", "가맹점명", "이용금액", "승인번호"]],
                     [["2026.03.02", "행복상사", "11,000", "30001234"]])
    rows, report = merge_statements(t, [s], tmp_path / "r.csv")
    assert rows[0].결과 == FOUND and rows[0].가맹점 == "행복상사"
    assert rows[0].승인번호 == "30001234" and rows[0].해소됨
    assert report.찾음 == 1 and report.해소율 == 100.0


def test_merge_flags_a_statement_that_also_only_shows_an_agent(tmp_path):
    """카드사 내역에도 대행사뿐이면 그 소스는 소용없다 — 그렇게 적는다."""
    t = _targets(tmp_path, [["1", "c1", "합성c1", "2026-03-02", "11000",
                             "토스페이먼츠 주식회사", "결제대행"]])
    s = tmp_path / "001_합성카드.csv"
    _write_statement(s, [["이용일자", "가맹점명", "이용금액"]],
                     [["2026.03.02", "토스페이먼츠(주)", "11,000"]])
    rows, report = merge_statements(t, [s], tmp_path / "r.csv")
    assert rows[0].결과 == STILL_AGENT and not rows[0].해소됨
    assert report.여전히대행사 == 1 and report.찾음 == 0


def test_merge_reports_a_row_it_cannot_find(tmp_path):
    t = _targets(tmp_path, [["1", "c1", "합성c1", "2026-03-02", "11000", "토스페이먼츠", "결제대행"]])
    s = tmp_path / "001_합성카드.csv"
    _write_statement(s, [["이용일자", "가맹점명", "이용금액"]],
                     [["2026.03.09", "행복상사", "11,000"]])
    rows, report = merge_statements(t, [s], tmp_path / "r.csv")
    assert rows[0].결과 == MISSING and report.못찾음 == 1


def test_merge_marks_same_day_same_amount_as_ambiguous(tmp_path):
    """같은 날 같은 금액이 둘이면 찍지 않고 사람에게 넘긴다."""
    t = _targets(tmp_path, [["1", "c1", "합성c1", "2026-03-02", "11000", "토스페이먼츠", "결제대행"]])
    s = tmp_path / "001_합성카드.csv"
    _write_statement(s, [["이용일자", "가맹점명", "이용금액"]],
                     [["2026.03.02", "행복상사", "11,000"],
                      ["2026.03.02", "푸른식당", "11,000"]])
    rows, report = merge_statements(t, [s], tmp_path / "r.csv")
    assert rows[0].결과 == AMBIGUOUS and report.중복 == 1
    assert "행복상사" in rows[0].가맹점 and "푸른식당" in rows[0].가맹점


def test_file_number_keeps_clients_apart(tmp_path):
    """같은 날 같은 금액이라도 다른 수임처 명세서와 섞이지 않는다."""
    t = _targets(tmp_path, [
        ["1", "c1", "합성c1", "2026-03-02", "11000", "토스페이먼츠", "결제대행"],
        ["2", "c2", "합성c2", "2026-03-02", "11000", "토스페이먼츠", "결제대행"]])
    a = tmp_path / "001_카드.csv"
    b = tmp_path / "002_카드.csv"
    _write_statement(a, [["이용일자", "가맹점명", "이용금액"]], [["2026.03.02", "행복상사", "11000"]])
    _write_statement(b, [["이용일자", "가맹점명", "이용금액"]], [["2026.03.02", "푸른식당", "11000"]])
    rows, report = merge_statements(t, [a, b], tmp_path / "r.csv")
    assert [r.가맹점 for r in rows] == ["행복상사", "푸른식당"]
    assert report.찾음 == 2


def test_refund_rows_match_by_absolute_amount(tmp_path):
    """환불은 명세서에서 음수로 온다 — 부호가 달라도 붙인다."""
    t = _targets(tmp_path, [["1", "c1", "합성c1", "2026-03-02", "11000", "토스페이먼츠", "결제대행"]])
    s = tmp_path / "001_카드.csv"
    _write_statement(s, [["이용일자", "가맹점명", "이용금액"]],
                     [["2026.03.02", "행복상사", "-11,000"]])
    rows, _ = merge_statements(t, [s], tmp_path / "r.csv")
    assert rows[0].결과 == FOUND


def test_merge_writes_a_csv_the_person_can_read(tmp_path):
    t = _targets(tmp_path, [["1", "c1", "합성c1", "2026-03-02", "11000", "토스페이먼츠", "결제대행"]])
    s = tmp_path / "001_카드.csv"
    _write_statement(s, [["이용일자", "가맹점명", "이용금액"]], [["2026.03.02", "행복상사", "11000"]])
    out = tmp_path / "r.csv"
    merge_statements(t, [s], out)
    written = list(csv.DictReader(out.open(encoding="utf-8-sig")))
    assert written[0]["찾은가맹점"] == "행복상사" and written[0]["수임처"] == "합성c1"
    assert written[0]["결과"] == FOUND


# ── 2단계: 1단계로 안 풀린 건을 어디서 찾을지 ──

def _resolved(tmp_path, rows):
    path = tmp_path / "resolved.csv"
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["번호", "수임처", "거래일자", "합계", "대행사", "갈래",
                    "결과", "찾은가맹점", "승인번호", "출처"])
        w.writerows(rows)
    return path


def test_routes_each_agent_to_where_it_can_be_found():
    from kafa.lookup.stage2 import APP_ORDER, PG_PAGE, UNKNOWN, VAN_STATEMENT, route_for

    assert route_for("토스페이먼츠 주식회사")[0] == PG_PAGE
    assert route_for("엔에이치엔한국사이버결제 주식회사")[0] == PG_PAGE
    assert route_for("쿠팡페이 주식회사")[0] == APP_ORDER
    assert route_for("나이스정보통신（주）")[0] == VAN_STATEMENT
    route, kicc = route_for("한국정보통신（주）")                 # KICC 의 PG(이지페이) 조회 화면 — 조회기는 아직 없다
    assert route == PG_PAGE and kicc["창구"] == "이지페이" and not kicc.get("driver")
    assert route_for("처음보는회사")[0] == UNKNOWN
    assert route_for("")[0] == UNKNOWN


def test_pg_route_carries_the_gate_so_nobody_tries_to_automate_it():
    """보안문자·본인인증은 사람이 통과한다 — 목록에 적어 둔다."""
    from kafa.lookup.stage2 import route_for

    _, kcp = route_for("엔에이치엔한국사이버결제 주식회사")
    assert "보안문자" in kcp["관문"]
    _, danal = route_for("(주) 다날")
    # 2026-12-05 재확인: 다날도 '신용카드' 조회는 본인인증 없이 카드번호 일부·금액·일자로 된다
    assert danal["관문"] == [] and any("카드번호" in i for i in danal["입력"])


def test_solved_rows_are_not_looked_up_again(tmp_path):
    from kafa.lookup.stage2 import build_tasks

    r = _resolved(tmp_path, [
        ["1", "합성c1", "2026-03-02", "500000", "토스페이먼츠", "결제대행", FOUND, "행복상사", "3001", "s"],
        ["1", "합성c1", "2026-03-03", "500000", "토스페이먼츠", "결제대행", STILL_AGENT, "", "3002", "s"]])
    tasks = build_tasks(r, tmp_path / "s2.csv")
    assert len(tasks) == 1 and tasks[0].승인번호 == "3002"


def test_small_amounts_are_left_alone(tmp_path):
    """건별 조회라 품이 든다 — 작은 건은 들이지 않는다."""
    from kafa.lookup.stage2 import build_tasks

    r = _resolved(tmp_path, [
        ["1", "c", "2026-03-02", "3000", "토스페이먼츠", "결제대행", STILL_AGENT, "", "1", "s"],
        ["1", "c", "2026-03-03", "500000", "토스페이먼츠", "결제대행", STILL_AGENT, "", "2", "s"]])
    tasks = build_tasks(r, tmp_path / "s2.csv")
    assert [t.승인번호 for t in tasks] == ["2"]


def test_biggest_amounts_come_first(tmp_path):
    from kafa.lookup.stage2 import build_tasks

    r = _resolved(tmp_path, [
        ["1", "c", "2026-03-02", "50000", "토스페이먼츠", "결제대행", MISSING, "", "a", ""],
        ["1", "c", "2026-03-03", "900000", "토스페이먼츠", "결제대행", MISSING, "", "b", ""],
        ["1", "c", "2026-03-04", "200000", "토스페이먼츠", "결제대행", MISSING, "", "c", ""]])
    tasks = build_tasks(r, tmp_path / "s2.csv")
    assert [t.승인번호 for t in tasks] == ["b", "c", "a"]
    assert build_tasks(r, tmp_path / "s2.csv", top_n=1)[0].승인번호 == "b"


def test_groups_with_nothing_to_look_up_are_skipped(tmp_path):
    """교통은 자동 확정되고, 카드사청구는 찾을 가맹점이 없다."""
    from kafa.lookup.stage2 import build_tasks

    r = _resolved(tmp_path, [
        ["1", "c", "2026-03-02", "500000", "주식회사 티머니", "교통·선불정산", MISSING, "", "", ""],
        ["1", "c", "2026-03-03", "500000", "삼성카드주식회사", "카드사청구", MISSING, "", "", ""],
        ["1", "c", "2026-03-04", "500000", "토스페이먼츠", "결제대행", MISSING, "", "x", ""]])
    tasks = build_tasks(r, tmp_path / "s2.csv")
    assert [t.승인번호 for t in tasks] == ["x"]


def test_giro_is_not_a_lookup_target(tmp_path):
    """실측: 금융결제원은 지로·사회보험료였다. 조회할 가맹점이 없다."""
    from kafa.lookup.stage2 import GIRO, build_tasks, route_for

    assert route_for("(사단법인) 금융결제원")[0] == GIRO
    r = _resolved(tmp_path, [
        ["1", "c", "2026-03-02", "9000000", "(사단법인) 금융결제원", "결제대행", MISSING, "", "", ""]])
    assert build_tasks(r, tmp_path / "s2.csv") == []


def test_stage2_writes_blank_columns_for_the_person_to_fill(tmp_path):
    from kafa.lookup.stage2 import build_tasks

    r = _resolved(tmp_path, [
        ["1", "합성c1", "2026-03-02", "500000", "토스페이먼츠", "결제대행", STILL_AGENT, "", "3002", "s"]])
    out = tmp_path / "s2.csv"
    build_tasks(r, out)
    row = list(csv.DictReader(out.open(encoding="utf-8-sig")))[0]
    assert row["찾은가맹점"] == "" and row["품명"] == ""
    assert row["승인번호"] == "3002" and "tosspayments" in row["주소"]


def test_summary_groups_by_route(tmp_path):
    from kafa.lookup.stage2 import build_tasks, summarize

    r = _resolved(tmp_path, [
        ["1", "c", "2026-03-02", "500000", "토스페이먼츠", "결제대행", MISSING, "", "", ""],
        ["1", "c", "2026-03-03", "500000", "쿠팡페이 주식회사", "오픈마켓·배달", MISSING, "", "", ""]])
    text = summarize(build_tasks(r, tmp_path / "s2.csv"))
    assert "pg_page" in text and "app_order" in text


# ── 수임처에게 보낼 자료요청서 ──

def _ask_source(tmp_path, rows):
    path = tmp_path / "targets.csv"
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["번호", "client_id", "수임처", "거래일자", "합계", "거래처", "갈래"])
        w.writerows(rows)
    return path


def test_only_app_order_rows_are_asked_about(tmp_path):
    """PG 조회 페이지로 되는 건은 우리가 한다 — 수임처를 귀찮게 하지 않는다."""
    from kafa.lookup.ask import collect

    src = _ask_source(tmp_path, [
        ["1", "c1", "합성상사", "2026-03-02", "50000", "쿠팡페이 주식회사", "결제대행"],
        ["1", "c1", "합성상사", "2026-03-03", "50000", "토스페이먼츠 주식회사", "결제대행"],
        ["1", "c1", "합성상사", "2026-03-04", "50000", "행복상사", "결제대행"]])
    clients = collect(src)
    assert len(clients) == 1 and clients[0].건수 == 1
    assert clients[0].항목[0].창구 == "쿠팡페이"


def test_each_client_gets_its_own_file(tmp_path):
    """한 파일에 여러 수임처를 담으면 남의 거래내역이 보인다."""
    from kafa.lookup.ask import build_requests

    src = _ask_source(tmp_path, [
        ["1", "c1", "가나상사", "2026-03-02", "50000", "쿠팡페이 주식회사", "결제대행"],
        ["2", "c2", "다라상사", "2026-03-03", "70000", "카카오페이", "결제대행"]])
    clients = build_requests(src, tmp_path / "out")
    assert len(clients) == 2
    files = {c.파일.name for c in clients}
    assert len(files) == 2
    for c in clients:
        text = c.파일.read_bytes()
        다른쪽 = "다라상사" if c.수임처 == "가나상사" else "가나상사"
        assert 다른쪽.encode("utf-8") not in text


def test_files_never_collide_even_without_a_name(tmp_path):
    """수임처명이 비어도 파일이 서로 덮어쓰지 않는다."""
    from kafa.lookup.ask import build_requests

    src = _ask_source(tmp_path, [
        ["1", "c1", "", "2026-03-02", "50000", "쿠팡페이 주식회사", "결제대행"],
        ["2", "c2", "", "2026-03-03", "70000", "카카오페이", "결제대행"]])
    clients = build_requests(src, tmp_path / "out")
    assert len({c.파일.name for c in clients}) == 2
    assert len(list((tmp_path / "out").glob("*.xlsx"))) == 2


def test_a_cancelled_purchase_is_not_asked_about(tmp_path):
    """결제와 취소가 짝을 이루면 순액이 0 — 물어봐야 살 게 없다."""
    from kafa.lookup.ask import collect

    src = _ask_source(tmp_path, [
        ["1", "c1", "합성상사", "2026-03-02", "17000", "카카오페이", "결제대행"],
        ["1", "c1", "합성상사", "2026-03-02", "-17000", "카카오페이", "결제대행"],
        ["1", "c1", "합성상사", "2026-03-05", "50000", "카카오페이", "결제대행"]])
    clients = collect(src)
    assert clients[0].건수 == 1 and clients[0].항목[0].거래일자 == "2026-03-05"


def test_a_real_refund_survives_and_is_labelled(tmp_path):
    """짝 없는 환불은 진짜 환불이다 — 남기되 무엇인지 알려준다."""
    from kafa.lookup.ask import collect

    src = _ask_source(tmp_path, [
        ["1", "c1", "합성상사", "2026-03-02", "-17000", "카카오페이", "결제대행"]])
    clients = collect(src)
    assert clients[0].건수 == 1 and clients[0].항목[0].구분 == "환불"


def test_the_form_tells_the_client_where_to_look(tmp_path):
    """수임처가 어느 앱을 열어야 하는지 적어 준다."""
    from kafa.lookup.ask import collect

    src = _ask_source(tmp_path, [
        ["1", "c1", "합성상사", "2026-03-02", "50000", "쿠팡페이 주식회사", "결제대행"],
        ["1", "c1", "합성상사", "2026-03-03", "50000", "네이버파이낸셜 주식회사", "결제대행"]])
    안내 = {a.창구: a.안내 for a in collect(src)[0].항목}
    assert "마이쿠팡" in 안내["쿠팡페이"]
    assert "pay.naver.com" in 안내["네이버파이낸셜"]


def test_rows_already_solved_are_not_asked_about(tmp_path):
    """1단계에서 풀린 건은 다시 묻지 않는다."""
    from kafa.lookup.ask import collect

    path = tmp_path / "resolved.csv"
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["번호", "수임처", "거래일자", "합계", "대행사", "갈래",
                    "결과", "찾은가맹점", "승인번호", "출처"])
        w.writerow(["1", "합성상사", "2026-03-02", "50000", "쿠팡페이", "결제대행",
                    FOUND, "행복상사", "1", "s"])
        w.writerow(["1", "합성상사", "2026-03-03", "50000", "쿠팡페이", "결제대행",
                    STILL_AGENT, "", "2", "s"])
    clients = collect(path)
    assert clients[0].건수 == 1 and clients[0].항목[0].거래일자 == "2026-03-03"


def test_dispatch_list_tells_the_person_who_gets_what(tmp_path):
    from kafa.lookup.ask import build_requests

    src = _ask_source(tmp_path, [
        ["1", "c1", "가나상사", "2026-03-02", "50000", "쿠팡페이 주식회사", "결제대행"]])
    build_requests(src, tmp_path / "out")
    sent = list(csv.DictReader((tmp_path / "out" / "발송목록.csv").open(encoding="utf-8-sig")))
    assert sent[0]["수임처"] == "가나상사" and sent[0]["건수"] == "1"
    assert sent[0]["파일"].endswith(".xlsx") and "2026-03-02" in sent[0]["기간"]


def test_the_form_has_blank_columns_for_the_client_to_fill(tmp_path):
    from openpyxl import load_workbook

    from kafa.lookup.ask import build_requests

    src = _ask_source(tmp_path, [
        ["1", "c1", "가나상사", "2026-03-02", "50000", "쿠팡페이 주식회사", "결제대행"]])
    client = build_requests(src, tmp_path / "out")[0]
    ws = load_workbook(client.파일).active
    header = [c.value for c in ws[9]]
    assert header[:3] == ["결제일", "구분", "금액"]
    assert header[-2:] == ["실제 구입처", "무엇을 구입"]
    assert [c.value for c in ws[10]][-2:] == [None, None]


def test_file_results_use_the_shown_agent_name(tmp_path):
    """'파일로 한꺼번에' 결과 엑셀의 대행사 이름은 화면과 같은 모양(KG이니시스) — 네 번째 써 보기 중간. 합성 값만."""
    import openpyxl

    from kafa.lookup.pg_auto import Target
    from kafa.lookup.pg_file import result_path, write_results
    t = Target(key="파일:x.xlsx#2", file="x.xlsx", row=2, client="", date="2026-11-02", amount=33000, vendor="(주)케이지이니시스",
               site="케이지이니시스", driver="inicis", auto=False)
    write_results(tmp_path, "x.xlsx", [t], {})
    ws = openpyxl.load_workbook(result_path(tmp_path, "x.xlsx")).active
    assert ws.cell(2, 4).value == "KG이니시스"
