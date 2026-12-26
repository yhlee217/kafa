"""전체 시스템 일곱 번째 써 보기 — 중간 고침(2026-12-26). 합성 값만."""
from datetime import datetime
from types import SimpleNamespace

import openpyxl
import pytest

from kafa.desk import Paths
from kafa.screen import actions as a
from kafa.screen.server import Ctx, _rows_by_client, run_finish, run_prepare, save_changes, sheet_state

_COLS = ["연도", "일자", "Code", "거래처", "구분", "품명", "공급가액", "세액", "비과세",
         "합계", "국세청", "업태", "종목", "유형", "차변계정", "대변계정", "관리",
         "전표상태", "사업자등록번호"]


def _xlsx(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(_COLS)
    for r in rows:
        ws.append(r)
    wb.save(path)


def _todo(vendor, bizno, 일자, 합계, 업태="제조", 종목="인쇄", account="", status="미추천"):
    return ["2026", 일자, "A", vendor, "법인", "", 합계 - 합계 // 11, 합계 // 11, 0, 합계,
            "공제", 업태, 종목, "카과", account, "", "", status, bizno]


def _ctx(tmp_path):
    base = tmp_path / "kafa"
    Paths(base).ensure()
    return Ctx(base=base, opener=lambda p: None), base


@pytest.fixture
def nov(monkeypatch):
    from kafa import progress as pg
    monkeypatch.setattr(pg, "default_period", lambda today=None: "2026-11")


# ── 처리 결과 알림의 수임처별 줄 — 보드 카드와 같은 셈 재료(달마다) ──

def test_rows_by_client_months_carry_board_counting(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    _xlsx(base / "1_받은자료" / "가상상사" / "11월.xlsx", [
        _todo("가상인쇄", "111-11-11111", "11-02", 11000),
        _todo("가상문구", "111-11-11112", "11-03", 22000),
        _todo("가상식당", "111-11-11113", "10-30", 33000)])
    run_prepare(ctx)
    rows = [r for r in sheet_state(ctx)["rows"] if r["client"] == "가상상사"]
    one = next(r for r in rows if r["date"].startswith("2026-11"))
    save_changes(ctx, [{"file": one["file"], "row": one["row"], "chosen": "소모품비"}])
    by = {c["client"]: c for c in _rows_by_client(ctx, None)}["가상상사"]
    nov_ = by["months"]["2026-11"]
    assert nov_["rows"] == 2 and nov_["sheet_pick"] == 1 and len(nov_["sheet_blank"]) == 1 and len(nov_["sheet_reco"]) == 1
    assert nov_["sheet_reco"][0][0] == one["key"]                        # 키 · 지문 — 화면이 '확정' 표시와 맞춘다
    assert by["months"]["2026-10"]["sheet_pick"] == 1


# ── 예약을 넣으면 달력에는 다음 실행일부터 ──

def test_calendar_shows_a_new_monthly_run_from_its_next_time(tmp_path):
    from kafa import schedule
    from kafa.screen.assistant_actions import month_events
    ctx, base = _ctx(tmp_path)
    internal = a._paths(ctx).internal
    schedule.add_run(internal, kind="prepare", when={"repeat": "monthly", "day": 26, "time": "09:00"},
                     now=datetime(2026, 12, 26, 15, 0))
    assert not [x for x in month_events(ctx, 2026, 12) if x.get("run")]        # 오늘 아침 차례는 돌지 않았다
    jan = [x for x in month_events(ctx, 2027, 1) if x.get("run")]
    assert [x["date"] for x in jan] == ["2027-01-26"]
    schedule.add_run(internal, kind="prepare", when={"repeat": "monthly", "day": 28, "time": "09:00"},
                     now=datetime(2026, 12, 26, 15, 0))
    assert [x["date"] for x in month_events(ctx, 2026, 12) if x.get("run")] == ["2026-12-28"]   # 이달 뒤 차례는 그대로


# ── 오픈마켓 · 배달 건의 이력 추천은 참고로만 ──

def _reco(group, conf=1.0, basis="이력: 같은 수임처 3건 중 100%"):
    from kafa.rules.models import Verdict
    rules = []
    return SimpleNamespace(is_agent=True, agent_group=group, 판정유형=Verdict.RECOMMENDED, 차변계정코드=830,
                           신뢰도=conf, 추천근거=basis, add_rule=rules.append, rules=rules)


def test_open_market_history_pick_is_only_a_reference():
    from kafa.cli import _cap_reference_pick
    c = _reco("오픈마켓·배달")
    _cap_reference_pick(c, SimpleNamespace(실제가맹점="", 실제품목=""))
    assert c.신뢰도 == 0.5 and c.추천근거.startswith("참고(") and c.rules == ["AGENT-REF"]
    _cap_reference_pick(c, SimpleNamespace(실제가맹점="", 실제품목=""))           # 두 번 불러도 앞말은 한 번
    assert c.추천근거.count("참고(") == 1
    found = _reco("오픈마켓·배달")
    _cap_reference_pick(found, SimpleNamespace(실제가맹점="가상문구몰", 실제품목="토너"))
    assert found.신뢰도 == 1.0 and not found.rules                              # 찾은 가게가 있으면 그대로
    pg = _reco("결제대행")
    _cap_reference_pick(pg, SimpleNamespace(실제가맹점="", 실제품목=""))
    assert pg.신뢰도 == 1.0                                                     # 결제대행사 이력은 그대로(history_clears)


def test_sheet_marks_open_market_rows(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    _xlsx(base / "1_받은자료" / "가상상사" / "11월.xlsx", [
        _todo("쿠팡(주)", "333-33-33335", "11-10", 45900, 업태="도소매", 종목="전자상거래"),
        _todo("가상인쇄", "111-11-11111", "11-02", 11000)])
    run_prepare(ctx)
    rows = {r["vendor"]: r for r in sheet_state(ctx)["rows"]}
    assert rows["쿠팡(주)"].get("seller_unknown") is True and not rows["가상인쇄"].get("seller_unknown")


# ── 주문내역 · 수임처 답을 받았지만 계정을 비운 건도 리포트에 ──

def test_found_answer_shows_for_a_blank_account():
    from kafa.cli import _settle_found_agent
    rules = []
    c = SimpleNamespace(is_agent=True, 차변계정코드=None, needs_review=True,
                        review_reasons=["쿠팡 — 오픈마켓·배달 플랫폼이라 실제 판매자를 알 수 없습니다 — 주문내역 확인 필요"],
                        add_rule=rules.append)
    _settle_found_agent(c, SimpleNamespace(실제가맹점="가상문구몰", 실제품목="토너 카트리지 2개"))
    line = c.review_reasons[0]
    assert line.startswith("찾은 가게: ") and "토너 카트리지 2개" in line and "위하고에서 계정 채우기" in line
    assert "가상문구몰" not in line                                             # 가게 이름은 그대로 가린다
    c2 = SimpleNamespace(is_agent=True, 차변계정코드=None, needs_review=True,
                         review_reasons=["실제 판매자를 알 수 없습니다"], add_rule=rules.append)
    _settle_found_agent(c2, SimpleNamespace(실제가맹점="", 실제품목="복사용지"))   # 산 것만 있어도
    assert "복사용지" in c2.review_reasons[0]


# ── 업로드본의 계정 빈 건 — 어느 건인지 ──

def test_upload_stats_list_blank_rows(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    _xlsx(base / "1_받은자료" / "가상상사" / "11월.xlsx", [
        _todo("가상인쇄", "111-11-11111", "11-02", 11000), _todo("가상문구", "111-11-11112", "11-16", 45900)])
    run_prepare(ctx)
    rows = sheet_state(ctx)["rows"]
    first = next(r for r in rows if r["vendor"] == "가상인쇄")
    save_changes(ctx, [{"file": first["file"], "row": first["row"], "chosen": "소모품비"}])
    res = run_finish(ctx, client="가상상사", reviewed=[r["key"] for r in rows], period="2026-11")
    assert res["ok"], res
    up = next(u for u in a.list_uploads(ctx) if u["display"] == "가상상사")
    assert up["blank"] == 1 and up["blank_rows"] == [{"date": "2026-11-16", "vendor": "가상문구", "total": 45900}]


# ── 빈 조사표 — 수임처 목록과 같은 곳, 조사표 없음부터 ──

def test_blank_survey_lists_folder_only_clients_first(tmp_path):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상다온", {"client_type": "corporate", "has_employees": True}, new=True)
    (base / "1_받은자료" / "가상가나").mkdir(parents=True)                       # 받은자료 폴더로만 생긴 곳
    _xlsx(base / "1_받은자료" / "가상가나" / "11월.xlsx", [_todo("가상인쇄", "111-11-11111", "11-02", 11000)])
    r = a.survey_template(ctx)
    ws = openpyxl.load_workbook(base / r["file"]).active
    names = [row[0].value for row in ws.iter_rows(min_row=2) if row[0].value]
    assert names == ["가상가나", "가상다온"]


# ── 사람이 정한 개인 · 법인이 다른 두 곳 — 따로 묻고, 합치기도 되돌린다 ──

def test_merge_with_different_human_types_asks_and_can_be_undone(tmp_path):
    from kafa import client_info as ci
    from kafa.config_loader import client_profile, load_clients
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상푸른", {"client_type": "individual", "has_employees": False}, new=True)
    a.client_save(ctx, "가상한빛", {"client_type": "corporate"}, new=True)
    ci.save("가상푸른", {"ceo": "가상대표"})
    ci.save("가상한빛", {"bizno": "220-81-62517"})
    pv = a.merge_preview(ctx, "가상한빛", "가상푸른")
    assert pv["type_conflict"] == {"drop": "법인", "keep": "개인"}
    with pytest.raises(a.ActionError, match="같은 사업자"):
        a.merge_clients(ctx, "가상한빛", "가상푸른")
    r = a.merge_clients(ctx, "가상한빛", "가상푸른", type_ok=True)
    assert "사업자등록번호" in " ".join(r["filled"]) and r["undo"] is True
    assert client_profile("가상푸른", ctx.config_dir)["client_type"] == "individual"   # 남기는 쪽 구분 그대로
    assert ci.get("가상푸른").get("bizno")
    group = next(x for x in a.trash_list(ctx)["items"] if x["sub"] == "수임처묶음")
    assert group["name"] == "가상한빛"
    back = a.trash_restore(ctx, group["id"])
    load_clients.cache_clear()
    assert back["ok"] and "가상한빛" in {c["name"] for c in a.clients_overview(ctx)}
    assert client_profile("가상한빛", ctx.config_dir)["client_type"] == "corporate"
    assert ci.get("가상한빛").get("bizno") and not ci.get("가상푸른").get("bizno")   # 채운 칸은 되돌린다
    assert ci.get("가상푸른").get("ceo") == "가상대표"                          # 원래 값은 그대로
    assert "그대로 있습니다" in back.get("note", "")


def test_merge_with_a_guessed_type_does_not_ask(tmp_path):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상주식회사", {"client_type": "corporate", "client_type_guessed": True}, new=True)
    a.client_save(ctx, "가상개인", {"client_type": "individual"}, new=True)
    assert "type_conflict" not in a.merge_preview(ctx, "가상주식회사", "가상개인")


def test_open_market_row_after_history_is_filled_only_as_a_reference(tmp_path, nov):
    """쿠팡 건을 830 으로 정해 업로드본을 만든 뒤 새 쿠팡 건 — 계정은 채우되 확신 50% · 근거 '참고(…)', 검토 사유는 그대로."""
    ctx, base = _ctx(tmp_path)
    _xlsx(base / "1_받은자료" / "가상상사" / "11월.xlsx", [
        _todo("쿠팡(주)", "333-33-33335", "11-10", 45900, 업태="도소매", 종목="전자상거래")])
    run_prepare(ctx)
    rows = sheet_state(ctx)["rows"]
    save_changes(ctx, [{"file": r["file"], "row": r["row"], "chosen": "소모품비"} for r in rows])
    assert run_finish(ctx, client="가상상사", reviewed=[r["key"] for r in rows], period="2026-11")["ok"]
    _xlsx(base / "1_받은자료" / "가상상사" / "11월_2.xlsx", [
        _todo("쿠팡(주)", "333-33-33335", "11-20", 32000, 업태="도소매", 종목="전자상거래")])
    run_prepare(ctx)
    r = next(x for x in sheet_state(ctx)["rows"] if x["date"].endswith("11-20"))
    assert r["suggested"] and r["basis"].startswith("참고(") and r["conf"] == "50%"
    assert "실제 판매자" in r["basis"]
