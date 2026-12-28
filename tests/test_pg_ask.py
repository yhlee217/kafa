"""대행사 조회 › 수임처에 확인 요청 — 카드번호로 조회할 수 없는 간편결제(네이버페이 · 카카오페이 · 쿠팡 …)를
수임처마다 묶어 보낼 글 · 엑셀을 만든다. 합성 데이터만."""
from pathlib import Path

import openpyxl
import pytest

from kafa.desk import Paths, prepare
from kafa.screen import actions as a
from kafa.screen.server import Ctx, save_changes, sheet_state
from tests.test_desk import _todo, _xlsx


def _base(tmp_path):
    b = tmp_path / "kafa"
    Paths(b).ensure()
    _xlsx(b / "1_받은자료" / "고객A" / "3월.xlsx", [
        _todo(vendor="네이버파이낸셜(주)", bizno="333-33-33333", 업태="서비스", 종목="전자지급결제대행", 일자="03-03", 합계=32000),
        _todo(vendor="카카오페이", bizno="333-33-33334", 업태="서비스", 종목="전자지급결제대행", 일자="03-05", 합계=17000),
        _todo(vendor="카카오페이", bizno="333-33-33334", 업태="서비스", 종목="전자지급결제대행", 일자="03-05", 합계=-17000),
        _todo(vendor="카카오페이", bizno="333-33-33334", 업태="서비스", 종목="전자지급결제대행", 일자="03-09", 합계=-8800),
        _todo(vendor="토스페이먼츠(주)", bizno="333-33-33331", 업태="서비스", 종목="전자지급결제대행", 일자="03-10", 합계=55000),
        _todo()])
    _xlsx(b / "1_받은자료" / "고객B" / "3월.xlsx", [
        _todo(vendor="쿠팡(주)", bizno="333-33-33335", 업태="도소매", 종목="전자상거래", 일자="03-07", 합계=27500)])
    prepare(b)
    return b, Ctx(base=b)


def _row(ctx, vendor, client="고객A"):
    return next(r for r in sheet_state(ctx)["rows"] if r["vendor"] == vendor and r["client"] == client)


def test_requests_list_only_app_order_payments_per_client(tmp_path):
    _, ctx = _base(tmp_path)
    r = a.pg_requests(ctx)
    assert r["sheet"] and [c["client"] for c in r["clients"]] == ["고객A", "고객B"]
    ga, gb = r["clients"]
    # 토스(카드번호로 조회) · 인쇄소(대행사 아님)는 빠지고, 같은 날 결제 · 취소 짝(카카오페이 17,000)은 묻지 않는다
    assert [(i["date"], i["kind"], i["amount"], i["site"]) for i in ga["items"]] == [
        ("2026-03-03", "결제", 32000, "네이버파이낸셜"), ("2026-03-09", "환불", -8800, "카카오페이")]
    assert ga["count"] == 2 and ga["total"] == 40800                     # 합계는 크기(환불도 더한다) — 요청서 엑셀과 같게
    assert "pay.naver.com" in ga["items"][0]["guide"]
    assert [(i["site"], i["amount"]) for i in gb["items"]] == [("쿠팡", 27500)]
    st = a.pg_state(ctx)
    assert st["asks"] == {"clients": 2, "count": 3}
    assert [t["site"] for t in st["targets"]] == ["토스페이먼츠"]          # 카드번호 조회 대상과 겹치지 않는다


def test_chosen_rows_are_left_out_unless_asked_and_excluded_rows_always(tmp_path):
    _, ctx = _base(tmp_path)
    naver = _row(ctx, "네이버파이낸셜(주)")
    assert save_changes(ctx, [{"file": naver["file"], "row": naver["row"], "chosen": "소모품비"}])["ok"]
    coupang = _row(ctx, "쿠팡(주)", "고객B")
    assert save_changes(ctx, [{"file": coupang["file"], "row": coupang["row"], "exclude": True}])["ok"]
    r = a.pg_requests(ctx)
    assert [(c["client"], c["count"]) for c in r["clients"]] == [("고객A", 1)]   # 계정 고른 네이버 · 올리지 않는 쿠팡 빠짐
    r = a.pg_requests(ctx, include_chosen=True)
    assert [(c["client"], c["count"]) for c in r["clients"]] == [("고객A", 2)]   # 올리지 않는 건은 그래도 빠진다


def test_export_writes_one_file_per_client_without_others_rows(tmp_path):
    b, ctx = _base(tmp_path)
    r = a.pg_request_export(ctx, "고객A")
    path = b / "5_대행사조회" / "자료요청" / r["file"]
    assert r["file"].startswith("자료요청_고객A_") and path.exists()
    text = " ".join(str(c.value) for row in openpyxl.load_workbook(path).active.iter_rows() for c in row if c.value is not None)
    assert "고객A" in text and "32000" in text and "고객B" not in text and "27500" not in text
    with pytest.raises(a.ActionError):
        a.pg_request_export(ctx, "없는수임처")
    opened = []
    ctx.opener = opened.append
    a.open_folder(ctx, "pg_ask")
    assert opened == [b / "5_대행사조회" / "자료요청"]


def test_no_sheet_yet(tmp_path):
    b = tmp_path / "kafa"
    Paths(b).ensure()
    assert a.pg_requests(Ctx(base=b)) == {"sheet": False, "uploaded": False, "clients": [], "answered": 0, "answered_by": {}, "office": "",
                                           "uploaded_by": {}, "chosen_by": {}}                  # 업로드본을 만든 달(빈 화면의 까닭 — 열 번째 써 보기 낮음)


# ── 수임처가 채워 보낸 자료요청서 되받기 ──

def _answered_file(b, ctx, client="고객A", fill=None, title=True, rename=None):
    """보낸 자료요청서에 수임처가 '실제 구입처 · 무엇을 구입'을 채운 것처럼(합성)."""
    import base64
    r = a.pg_request_export(ctx, client)
    path = b / "5_대행사조회" / "자료요청" / r["file"]
    wb = openpyxl.load_workbook(path)
    ws = wb.active
    head = next(i for i, row in enumerate(ws.iter_rows(values_only=True), start=1) if row and row[0] == "결제일")
    for i, row in enumerate(ws.iter_rows(min_row=head + 1, values_only=True), start=head + 1):
        ans = (fill or {}).get(row[3])                       # 결제수단으로 고른다
        if ans:
            ws.cell(row=i, column=6, value=ans[0])
            ws.cell(row=i, column=7, value=ans[1])
            if len(ans) > 2:
                ws.cell(row=i, column=3, value=ans[2])       # 금액을 바꿔 보낸 경우
    if not title:
        ws.unmerge_cells("A1:G1")
        ws["A1"].value = None
    out = path.with_name(rename or path.name)
    wb.save(out)
    return out.name, base64.b64encode(out.read_bytes()).decode()


def test_read_answers_takes_only_filled_rows(tmp_path):
    from kafa.lookup.ask import read_answers
    b, ctx = _base(tmp_path)
    name, _ = _answered_file(b, ctx, fill={"네이버페이": ("합성마트", "사무용품")})          # 요청서의 결제수단은 앱 이름
    client, got = read_answers(b / "5_대행사조회" / "자료요청" / name)
    assert client == "고객A"
    assert [{k: v for k, v in g.items() if k != "tx"} for g in got] == [{"date": "2026-03-03", "amount": 32000, "site": "네이버페이", "merchant": "합성마트", "product": "사무용품"}]
    assert all(g.get("tx") for g in got)                                     # 숨은 칸의 거래열쇠도(아홉 번째 써 보기 중간)


def test_answers_land_on_the_review_row_and_leave_the_request_list(tmp_path):
    b, ctx = _base(tmp_path)
    name, data = _answered_file(b, ctx, fill={"네이버페이": ("합성마트", "사무용품"), "카카오페이": ("합성카페", "환불", -9900)})
    r = a.pg_answers_import(ctx, name, data)
    assert (r["client"], r["filled"], r["attached"], r["memo"], r["unmatched"]) == ("고객A", 2, 1, 1, 1)  # 금액이 다른 건은 못 잇는다
    naver = _row(ctx, "네이버파이낸셜(주)")
    assert naver["memo"] == "[수임처 답 네이버페이] 합성마트 · 사무용품"
    assert a.pg_results(ctx)["answers"][naver["key"]]["merchant"] == "합성마트"
    req = a.pg_requests(ctx)
    assert req["answered"] == 1 and [(c["client"], c["count"]) for c in req["clients"]] == [("고객A", 1), ("고객B", 1)]
    assert list((b / "5_대행사조회" / "자료요청" / "받은답").glob("*.xlsx"))      # 받은 파일도 남긴다
    # 다시 넣어도(고쳐 보낸 답) 겹쳐 쌓이지 않고, 아버님이 쓴 메모는 덮지 않는다
    assert save_changes(ctx, [{"file": naver["file"], "row": naver["row"], "memo": "아버님 메모"}])["ok"]
    name, data = _answered_file(b, ctx, fill={"카카오페이": ("합성카페", "음료 환불")})
    r = a.pg_answers_import(ctx, name, data)
    assert (r["attached"], r["memo"]) == (1, 1)
    assert _row(ctx, "네이버파이낸셜(주)")["memo"] == "아버님 메모"
    assert len(json_answers(b)) == 3


def json_answers(b):
    import json
    return json.loads((b / "_내부" / "client_answers.json").read_text(encoding="utf-8"))["answers"]


def test_client_from_file_name_when_the_title_was_removed(tmp_path):
    b, ctx = _base(tmp_path)
    name, data = _answered_file(b, ctx, fill={"네이버페이": ("합성마트", "사무용품")}, title=False,
                                rename="자료요청_고객A_20261212 (1).xlsx")
    assert a.pg_answers_import(ctx, name, data)["client"] == "고객A"
    name, data = _answered_file(b, ctx, fill={"카카오페이": ("합성카페", "음료 환불")}, title=False, rename="답장.xlsx")
    with pytest.raises(a.ActionError) as e:
        a.pg_answers_import(ctx, name, data)
    assert "어느 수임처" in str(e.value)
    with pytest.raises(a.ActionError):
        a.pg_answers_import(ctx, "다른표.csv", data)


def test_request_uses_app_names_and_greets_the_ceo(tmp_path):
    from kafa import client_info
    from kafa.lookup.ask import display_name, link_answers
    _, ctx = _base(tmp_path)
    client_info.save("고객A", {"ceo": "홍길동"})
    req = {c["client"]: c for c in a.pg_requests(ctx)["clients"]}
    assert req["고객A"]["ceo"] == "홍길동" and req["고객B"]["ceo"] == ""       # 보낼 글 인사 — 이 PC 화면에만
    assert [i["name"] for i in req["고객A"]["items"]] == ["네이버페이", "카카오페이"]
    assert [i["name"] for i in req["고객B"]["items"]] == ["쿠팡"]
    assert display_name("우아한형제들") == "배달의민족" and display_name("처음보는창구") == "처음보는창구"
    # 예전 요청서 · 기록(결제수단이 회사 이름)도 같은 건에 이어진다
    rows = sheet_state(ctx)["rows"]
    old = [{"client": "고객A", "date": "2026-03-03", "amount": 32000, "site": "네이버파이낸셜", "merchant": "합성마트"}]
    assert list(link_answers(rows, old)) == [_row(ctx, "네이버파이낸셜(주)")["key"]]


def test_office_name_goes_into_the_request(tmp_path):
    from kafa.office import load_name, office_path
    b, ctx = _base(tmp_path)
    assert a.pg_requests(ctx)["office"] == ""
    assert a.office_save(ctx, "  합성 세무회계  ")["office"] == "합성 세무회계"
    assert load_name() == "합성 세무회계" and a.pg_requests(ctx)["office"] == "합성 세무회계"
    assert office_path().parent == Path(__import__("os").environ["KAFA_CLIENTS"]).parent     # 레포 밖, 이 PC 에만
    r = a.pg_request_export(ctx, "고객A")
    ws = openpyxl.load_workbook(b / "5_대행사조회" / "자료요청" / r["file"]).active
    text = [str(c.value) for row in ws.iter_rows() for c in row if c.value]
    assert "보낸 곳: 합성 세무회계" in text
    from kafa.lookup.ask import read_answers
    assert read_answers(b / "5_대행사조회" / "자료요청" / r["file"])[0] == "고객A"          # 줄이 늘어도 되읽기는 그대로
    assert a.office_save(ctx, "")["office"] == "" and not office_path().exists()


# ── 고쳐 보낸 답 · 문자로 받은 답(사용성 점검 6차 남은 것) ──

def test_a_corrected_answer_replaces_the_program_memo_and_says_what_changed(tmp_path):
    b, ctx = _base(tmp_path)
    name, data = _answered_file(b, ctx, fill={"네이버페이": ("합성문구", "볼펜")})
    a.pg_answers_import(ctx, name, data)
    assert _row(ctx, "네이버파이낸셜(주)")["memo"] == "[수임처 답 네이버페이] 합성문구 · 볼펜"
    item = next(x for x in a._app_order_rows(ctx, "고객A") if x["site"] == "네이버페이")
    r = a.pg_answer_add(ctx, "고객A", [{"key": item["key"], "merchant": "합성마트", "product": "볼펜"}])   # 고쳐 보냄
    assert r["memo"] == 1 and r["changed"] == ["3월 3일(화) 32,000원: 합성문구 · 볼펜 → 합성마트 · 볼펜"]
    assert _row(ctx, "네이버파이낸셜(주)")["memo"] == "[수임처 답 네이버페이] 합성마트 · 볼펜"   # 프로그램이 쓴 메모는 새 답으로
    r = a.pg_answer_add(ctx, "고객A", [{"key": item["key"], "merchant": "합성마트", "product": "볼펜"}])
    assert (r["unchanged"], r["changed"], r["memo"]) == (1, [], 0)                              # 같은 답 — 바뀐 것 없음
    assert len(json_answers(b)) == 1


def test_reply_pasted_from_a_text_message_is_matched_by_date_and_amount(tmp_path):
    b, ctx = _base(tmp_path)
    got = a.pg_answer_parse(ctx, "고객A", "안녕하세요\n3/3 32,000원 — 합성마트, 사무용품\n3월 9일 8,800원 합성카페 / 음료 환불\n3/20 1,000 모름")
    assert [(m["date"], m["amount"], m["merchant"], m["product"]) for m in got["matched"]] == [
        ("2026-03-03", 32000, "합성마트", "사무용품"), ("2026-03-09", -8800, "합성카페", "음료 환불")]   # 환불은 부호 없이 써도
    assert got["unmatched"] == ["3/20 1,000 모름"]                     # 날짜 · 금액이 없는 줄(인사 · 시각만)은 세지 않는다(열 번째 써 보기 낮음)
    r = a.pg_answer_add(ctx, "고객A", [{"key": m["key"], "merchant": m["merchant"], "product": m["product"]} for m in got["matched"]])
    assert (r["filled"], r["attached"], r["memo"]) == (2, 2, 2)
    assert json_answers(b)[0]["file"] == "직접 적음"
    with pytest.raises(a.ActionError):
        a.pg_answer_add(ctx, "고객A", [{"key": got["matched"][0]["key"], "merchant": " ", "product": ""}])
    with pytest.raises(a.ActionError):
        a.pg_answer_add(ctx, "고객B", [{"key": got["matched"][0]["key"], "merchant": "x"}])        # 다른 수임처 건은 받지 않는다


def test_request_saved_again_as_old_excel_is_read(tmp_path):
    import base64

    import xlwt
    b, ctx = _base(tmp_path)
    name, _ = _answered_file(b, ctx, fill={"네이버페이": ("합성마트", "사무용품")})
    src = openpyxl.load_workbook(b / "5_대행사조회" / "자료요청" / name).active
    wb = xlwt.Workbook()
    ws = wb.add_sheet("자료요청")
    date_style = xlwt.easyxf(num_format_str="YYYY-MM-DD")
    for i, row in enumerate(src.iter_rows(values_only=True)):
        for j, v in enumerate(row):
            if v is None:
                continue
            if hasattr(v, "year"):
                ws.write(i, j, v, date_style)
            else:
                ws.write(i, j, v)
    out = b / "답장.xls"
    wb.save(str(out))
    r = a.pg_answers_import(ctx, "자료요청_고객A_20261212.xls", base64.b64encode(out.read_bytes()).decode())
    assert (r["client"], r["filled"], r["attached"]) == ("고객A", 1, 1)


def test_reply_parsing_skips_numbering_names_and_leading_words():
    from kafa.lookup.ask import parse_reply
    items = [{"date": "2026-11-25", "amount": 55000}, {"date": "2026-01-11", "amount": 55000},
             {"date": "2026-11-26", "amount": -33000}, {"date": "2026-11-27", "amount": 12000}]
    got, miss = parse_reply("1. 11/25 55,000원 다이소, 사무용품\n[홍길동] [오후 2:30] 11월 26일 33,000원 환불 - 쿠팡\n"
                            "11/27, 12,000원, 3/4인치 볼트", items)
    assert [(g["date"], g["merchant"], g["product"]) for g in got] == [
        ("2026-11-25", "다이소", "사무용품"), ("2026-11-26", "쿠팡", ""), ("2026-11-27", "3/4인치 볼트", "")] and not miss


def test_two_same_payments_each_get_their_own_answer_and_added_memo_text_is_kept(tmp_path):
    b = tmp_path / "kafa"
    Paths(b).ensure()
    _xlsx(b / "1_받은자료" / "고객A" / "3월.xlsx", [
        _todo(vendor="쿠팡(주)", bizno="333-33-33335", 업태="도소매", 종목="전자상거래", 일자="03-07", 합계=9900),
        _todo(vendor="쿠팡(주)", bizno="333-33-33335", 업태="도소매", 종목="전자상거래", 일자="03-07", 합계=9900)])
    prepare(b)
    ctx = Ctx(base=b)
    one, two = a._app_order_rows(ctx, "고객A")
    r = a.pg_answer_add(ctx, "고객A", [{"key": one["key"], "merchant": "합성상점", "product": "볼펜"},
                                     {"key": two["key"], "merchant": "합성문구", "product": "공책"}])
    assert (r["attached"], r["memo"], r["unmatched"]) == (2, 2, 0)               # 같은 날 · 같은 금액이어도 그 건에
    rows = {x["key"]: x for x in a.pg_answer_rows(ctx, "고객A")["rows"]}
    assert (rows[one["key"]]["merchant"], rows[two["key"]]["merchant"]) == ("합성상점", "합성문구")
    memo = {x["key"]: x for x in sheet_state(ctx)["rows"]}
    assert save_changes(ctx, [{"file": memo[one["key"]]["file"], "row": memo[one["key"]]["row"],
                               "memo": "[수임처 답 쿠팡] 합성상점 · 볼펜 — 소모품비로"}])["ok"]   # 프로그램 줄 뒤에 덧붙임
    r = a.pg_answer_add(ctx, "고객A", [{"key": one["key"], "merchant": "합성마트", "product": "볼펜"}])
    assert (r["memo"], r["memo_kept"]) == (0, 1)
    assert next(x for x in sheet_state(ctx)["rows"] if x["key"] == one["key"])["memo"] == "[수임처 답 쿠팡] 합성상점 · 볼펜 — 소모품비로"
    assert len(json_answers(b)) == 2
