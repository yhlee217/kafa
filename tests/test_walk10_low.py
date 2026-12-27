"""전체 시스템 열 번째 써 보기 — 낮음(화면 전환 · 기능 · 숫자) 서버 쪽 고침(2026-12-27). 합성 값만."""
import base64
import io
from datetime import date

import openpyxl
import pytest

from kafa import client_accounts
from kafa.desk import Paths
from kafa.io_wehago.account_sheet import parse_chart
from kafa.lookup.pg_auto import targets_from_sheet
from kafa.screen import actions as a
from kafa.screen.server import Ctx, run_prepare, save_changes, sheet_state

_COLS = ["연도", "일자", "Code", "거래처", "구분", "품명", "공급가액", "세액", "비과세",
         "합계", "국세청", "업태", "종목", "유형", "차변계정", "대변계정", "관리",
         "전표상태", "사업자등록번호"]


def _todo(vendor, bizno, 일자, 합계, 업태="제조", 종목="인쇄"):
    return ["2026", 일자, "A", vendor, "법인", "", 합계 - 합계 // 11, 합계 // 11, 0, 합계,
            "공제", 업태, 종목, "카과", "", "", "", "미추천", bizno]


def _xlsx(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(_COLS)
    for r in rows:
        ws.append(r)
    wb.save(path)


def _ctx(tmp_path):
    base = tmp_path / "kafa"
    Paths(base).ensure()
    return Ctx(base=base), base


@pytest.fixture
def nov(monkeypatch):
    from kafa import progress as pg
    monkeypatch.setattr(pg, "default_period", lambda today=None: "2026-11")
    real = pg.next_vat
    monkeypatch.setattr(pg, "next_vat", lambda cycle, today=None, **k: real(cycle, today or date(2026, 12, 27), **k))


@pytest.fixture
def home(tmp_path, monkeypatch):
    # 수임처 계정표 · 기본 정보는 ~/.kafa 아래 — 시험마다 빈 집으로
    h = tmp_path / "home"
    h.mkdir()
    monkeypatch.setenv("HOME", str(h))
    monkeypatch.setenv("USERPROFILE", str(h))
    monkeypatch.setenv("KAFA_CLIENTS", str(h / "c.yaml"))
    return h


def _rows(ctx, client=None):
    return [r for r in sheet_state(ctx)["rows"] if client is None or r["client"] == client]


# ── 기능 1: 홈의 대행사 수 두 개가 같은 기준 ──

def test_walk10_low_pg_counts_share_one_basis(tmp_path, nov, home):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상인쇄", {"client_type": "corporate"}, new=True)
    _xlsx(base / "1_받은자료" / "가상인쇄" / "11월.xlsx",
          [_todo("토스페이먼츠", "111-11-11119", "11-02", 55000, "서비스", "결제대행"),
           _todo("KG이니시스", "222-22-22227", "11-03", 66000, "서비스", "결제대행")])
    run_prepare(ctx, client="가상인쇄")
    before = a.pg_results(ctx)
    assert before["todo_open"] == before["todo"] == 2 and before["chosen_open"] == 0
    rows = _rows(ctx, "가상인쇄")
    save_changes(ctx, [{"file": r["file"], "row": r["row"], "chosen": "(판)소모품비"} for r in rows])
    after = a.pg_results(ctx)
    assert after["todo"] == 2                       # 조회 버튼이 쓰는 수는 그대로
    assert after["todo_open"] == 0                  # 홈 줄은 확정한 건을 빼고
    assert after["chosen_open"] == 2                # 확정했지만 가게를 적지 않은 건은 따로


# ── 기능 2: 보드 카드의 다른 달 일 ──

def test_walk10_low_card_lists_other_month_work_both_ways(tmp_path, nov, home):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상물산", {"client_type": "corporate"}, new=True)
    _xlsx(base / "1_받은자료" / "가상물산" / "11월.xlsx", [_todo("가상문구", "333-33-33336", "11-04", 33000)])
    _xlsx(base / "1_받은자료" / "가상물산" / "12월.xlsx", [_todo("가상정육", "444-44-44445", "12-03", 55000),
                                                       _todo("가상약국", "555-55-55554", "12-05", 22000)])
    run_prepare(ctx, client="가상물산")
    nov_card = {c["client"]: c for c in a.progress(ctx, "2026-11")["clients"]}["가상물산"]
    w = {x["period"]: x for x in nov_card["other_work"]}
    assert w["2026-12"]["rows"] == 2                # 11월 보드에서 12월에 남은 검토 2건
    dec = a.progress(ctx, "2026-12")
    dec_card = {c["client"]: c for c in dec["clients"]}["가상물산"]
    w2 = {x["period"]: x for x in dec_card["other_work"]}
    assert w2["2026-11"]["rows"] == 1               # 12월 보드에서도 지난 달(11월)에 남은 일
    assert any(x["period"] == "2026-11" for x in dec["other_months"])


def test_walk10_low_card_lists_past_month_files_before_processing(tmp_path, nov, home):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상물산", {"client_type": "corporate"}, new=True)
    _xlsx(base / "1_받은자료" / "가상물산" / "10월.xlsx", [_todo("가상문구", "333-33-33336", "10-04", 33000)])
    _xlsx(base / "1_받은자료" / "가상물산" / "11월.xlsx", [_todo("가상정육", "444-44-44445", "11-03", 55000)])
    card = {c["client"]: c for c in a.progress(ctx, "2026-11")["clients"]}["가상물산"]
    w = {x["period"]: x for x in card["other_work"]}
    assert w["2026-10"]["files"] == 1               # 처리 전 지난 달 파일도 카드에


# ── 기능 4: 승인번호를 적은 KCP 건은 어느 화면에서나 조회 대상 ──

def _pgrow(key, vendor, total, date="2026-11-15"):
    f, r = key.split("#")
    return {"key": key, "file": f, "row": int(r), "client": "가상상사", "date": date, "vendor": vendor, "total": total, "memo": ""}


def test_walk10_low_kcp_with_approval_is_a_target():
    rows = [_pgrow("a#1", "NHN KCP", 90000), _pgrow("a#2", "KG이니시스", 120000)]
    assert [t.key for t in targets_from_sheet(rows)] == ["a#2"]          # 승인번호가 없으면 예전처럼 뺀다
    got = targets_from_sheet(rows, approvals={"a#1": "30012345"})
    assert [t.key for t in got] == ["a#2", "a#1"]
    assert got[1].approval == "30012345" and got[0].approval == ""


def test_walk10_low_kcp_with_approval_leaves_manual_counts(tmp_path, nov, home):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {"client_type": "corporate"}, new=True)
    _xlsx(base / "1_받은자료" / "가상상사" / "11월.xlsx",
          [_todo("NHN KCP", "111-11-11119", "11-02", 90000, "서비스", "결제대행"),
           _todo("KG이니시스", "222-22-22227", "11-03", 66000, "서비스", "결제대행")])
    run_prepare(ctx, client="가상상사")
    kcp = next(r for r in _rows(ctx) if "KCP" in r["vendor"])
    man = a.pg_manual_counts(ctx, _rows(ctx))
    assert any(x["count"] == 1 and x["approval"] for x in man)          # 승인번호가 없어 표 밖에 둔 건
    a.pg_approval_save(ctx, kcp["key"], "30012345")
    man2 = a.pg_manual_counts(ctx, _rows(ctx))
    assert not any(x.get("approval") for x in man2)                      # 적은 건은 표 안으로
    keys = a.pg_results(ctx)["todo_keys"]
    assert kcp["key"] in keys
    known = a.pg_one_state(ctx)["approvals"]
    assert any({"date": "2026-11-02", "amount": 90000, "client": "가상상사", "no": "30012345"}.items() <= x.items() for x in known)   # 한 건 조회가 미리 채운다(수임처 · 대행사도 — 반박 검토)


# ── 기능 5 · 6: 계정표 가져오기 미리보기 ──

def _chart_xlsx(rows):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "계정과목"
    ws.append(["코드", "계정과목명", "사용여부", "차대구분"])
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return base64.b64encode(buf.getvalue()).decode()


def test_walk10_low_chart_preview_names_blank_rows_and_custom_cover(tmp_path, home):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상인쇄", {"client_type": "corporate"}, new=True)
    client_accounts.add_custom("가상인쇄", "(판)인쇄재료비", 830)
    data = _chart_xlsx([[811, "복리후생비", "사용", "차변"], [830, "소모품비", "사용", "차변"],
                        [809, "회사설정계정과목", "사용", "차변"], [846, "수주비", "미사용", "차변"],
                        [812, "여비교통비", "사용", "차변"], [813, "접대비", "사용", "차변"]])
    pv = a.client_accounts_preview(ctx, "가상인쇄", "가상_계정.xlsx", data)
    assert pv["count"] == 4 and pv["unused_n"] == 1
    assert pv["blank_n"] == 1 and pv["blank"][0]["code"] == 809                       # 말없이 빠지던 줄
    assert pv["custom_over"] == [{"name": "(판)인쇄재료비", "code": 830, "imported": "(판)소모품비"}]


def test_walk10_low_parse_chart_keeps_blank_list(tmp_path):
    p = tmp_path / "c.xlsx"
    p.write_bytes(base64.b64decode(_chart_xlsx([[811, "복리후생비", "사용", "차변"], [809, "회사설정계정과목", "사용", "차변"]])))
    ch = parse_chart(p)
    assert ch["blank"] == [{"code": 809, "name": "회사설정계정과목"}]


def test_walk10_low_chart_count_words_are_one_shape(tmp_path, home):
    assert a.chart_count_words({"accounts": {811: "a", 812: "b", 813: "c", 830: "d"}, "custom": {"x": 840}}) == "가져온 4 · 직접 추가 1"
    assert a.chart_count_words({"accounts": {}, "custom": {"x": 840}}) == "직접 추가 1"
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상인쇄", {"client_type": "corporate"}, new=True)
    client_accounts.add_custom("가상인쇄", "(판)촬영비", 840)
    ov = {c["name"]: c for c in a.clients_overview(ctx)}["가상인쇄"]
    assert ov["basics"]["계정_직접"] == 1 and ov["basics"]["계정"] == 0


# ── 기능 8: 검증이 맞지 않는 사업자번호 ──

def test_walk10_low_bad_bizno_is_flagged_in_list_and_detail(tmp_path, home):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {"client_type": "corporate"}, new=True)
    a.client_save(ctx, "가상물산", {"client_type": "corporate"}, new=True)
    from kafa import client_info
    client_info.save("가상상사", {"bizno": "123-45-67890"})               # 검증 숫자가 틀린 번호
    client_info.save("가상물산", {"bizno": "111-11-11119"})               # 맞는 번호
    ov = {c["name"]: c for c in a.clients_overview(ctx)}
    assert ov["가상상사"]["bizno_bad"] is True and ov["가상물산"]["bizno_bad"] is False
    assert a.client_detail(ctx, "가상상사")["bizno_bad"] is True


# ── 화면 14: 끝 표시 풀기 창 — 업로드본이 있는 달만 '올렸음' 문장 ──

def test_walk10_low_vat_month_says_if_it_has_uploads(tmp_path, nov, home):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상물산", {"client_type": "corporate"}, new=True)
    c = {x["client"]: x for x in a.progress(ctx, "2026-11")["clients"]}["가상물산"]
    assert c["vat"] and all(m["uploads"] is False for m in c["vat"]["months"])
