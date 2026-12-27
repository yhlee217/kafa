"""전체 시스템 여섯 번째 써 보기 — 높음 · 중간 고침(2026-12-26). 합성 값만."""
import openpyxl
import pytest

from kafa.desk import Paths, read_sheet
from kafa.screen import actions as a
from kafa.screen.server import Ctx, run_finish, run_prepare, sheet_state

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


def _todo(vendor, bizno, 일자, 합계, year="2026"):
    return [year, 일자, "A", vendor, "법인", "", 합계 - 합계 // 11, 합계 // 11, 0, 합계,
            "공제", "제조", "인쇄", "카과", "", "", "", "미추천", bizno]


def _ctx(tmp_path):
    base = tmp_path / "kafa"
    Paths(base).ensure()
    return Ctx(base=base), base


@pytest.fixture
def nov(monkeypatch):
    """이번 차례 달을 11월로 — 오늘 날짜와 상관없이."""
    from kafa import progress as pg
    monkeypatch.setattr(pg, "default_period", lambda today=None: "2026-11")


# ── 높음 ① '끝' 표시한 달에 새 건이 처리되면 표시를 푼다 ──

def test_new_rows_in_a_marked_month_release_the_mark(tmp_path, nov):
    from kafa.progress import load_marks
    ctx, base = _ctx(tmp_path)
    a.add_client_folder(ctx, "가상상사")
    a.progress_mark(ctx, "가상상사", "2026-10", True)          # 위하고에서 끝냄
    _xlsx(base / "1_받은자료" / "가상상사" / "10월.xlsx",
          [_todo("가상인쇄", "222-22-22227", "10-05", 22000), _todo("가상약국", "333-33-33336", "10-20", 5500)])
    r = run_prepare(ctx)
    assert r["unmarked"] == [{"client": "가상상사", "period": "2026-10", "rows": 2}]
    assert not load_marks(a._paths(ctx).internal).get("2026-10")
    me = next(c for c in a.progress(ctx, "2026-10")["clients"] if c["client"] == "가상상사")
    assert me["stage"] == "review" and not me["marked"]
    beh = {b["period"]: b["clients"] for b in a.progress(ctx, "2026-11")["behind"]}
    assert "가상상사" in beh.get("2026-10", [])                 # '지난 달 덜 끝난 곳'에도 다시 잡힌다
    # 같은 파일을 다시 처리해도(새 건 아님) 다시 한 표시는 풀지 않는다
    a.progress_mark(ctx, "가상상사", "2026-10", True)
    assert run_prepare(ctx)["unmarked"] == []
    assert load_marks(a._paths(ctx).internal)["2026-10"].get("가상상사")


# ── 높음 ③ 업로드본은 확인 창이 말한 달만 ──

def test_finish_for_a_month_leaves_a_later_month_file(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    inbox = base / "1_받은자료" / "가상상사"
    _xlsx(inbox / "11월.xlsx", [_todo("가상인쇄", "222-22-22227", "11-05", 22000)])
    _xlsx(inbox / "12월.xlsx", [_todo("가상약국", "333-33-33336", "12-03", 5500)])
    run_prepare(ctx)
    mine, other = a.period_files(ctx, None, "2026-11")
    assert mine == ["가상상사/11월.xlsx"] and other == ["가상상사/12월.xlsx"]
    rows = sheet_state(ctx)["rows"]
    from kafa.screen.server import save_changes
    save_changes(ctx, [{"file": r["file"], "row": r["row"], "chosen": "소모품비"} for r in rows])
    res = run_finish(ctx, client="가상상사", reviewed=[r["key"] for r in rows], period="2026-11")
    assert res["ok"] and [o["period"] for o in res["outcomes"]] == ["2026-11"]
    assert (inbox / "12월.xlsx").exists() and not (inbox / "11월.xlsx").exists()
    left = sheet_state(ctx)["rows"]
    assert [r["date"][:7] for r in left] == ["2026-12"]          # 12월 건은 전표 검토에 그대로
    assert a.period_files(ctx, None, "2026-12")[0] == ["가상상사/12월.xlsx"]


# ── 중간: '확정' 표시는 이 PC 파일에 — 이름 바꾸기 · 합치기를 따라간다 ──

def test_reviewed_marks_live_on_the_server_and_follow_rename(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    _xlsx(base / "1_받은자료" / "다온인쇄" / "11월.xlsx",
          [_todo("가상인쇄", "222-22-22227", "11-05", 22000), _todo("가상약국", "333-33-33336", "11-20", 5500)])
    run_prepare(ctx)
    rows = sheet_state(ctx)["rows"]
    from kafa.screen.server import save_changes
    save_changes(ctx, [{"file": r["file"], "row": r["row"], "chosen": "소모품비"} for r in rows])
    rows = sheet_state(ctx)["rows"]
    one = rows[0]
    a.reviewed_update(ctx, put={one["key"]: f"{one['date']}|{one['total']}"})
    st = sheet_state(ctx)
    assert st["reviewed"] == {one["key"]: f"{one['date']}|{one['total']}"}
    assert a.client_detail(ctx, "다온인쇄")["sheet"]["done"] == 1
    assert a.client_detail(ctx, "다온인쇄")["sheet"]["reco"] == 1      # 확정한 건은 '추천 검토'로 세지 않는다
    a.rename_client(ctx, "다온인쇄", "다온인쇄소")
    marks = a.reviewed_state(ctx)["marks"]
    assert list(marks) == [one["key"].replace("다온인쇄/", "다온인쇄소/", 1)]
    assert a.client_detail(ctx, "다온인쇄소")["sheet"]["done"] == 1
    # 브라우저 저장소의 옛 표시는 처음 한 번 — 이미 있는 열쇠는 서버 것
    got = a.reviewed_update(ctx, migrate={list(marks)[0]: "옛값", "x/y.xlsx#9": "2026-11-01|100"})
    assert got["marks"][list(marks)[0]] == marks[list(marks)[0]] and got["marks"]["x/y.xlsx#9"] == "2026-11-01|100"
    a.reviewed_update(ctx, drop=["x/y.xlsx#9"])
    assert "x/y.xlsx#9" not in a.reviewed_state(ctx)["marks"]


def test_reviewed_held_marks_follow_merge(tmp_path):
    from kafa.screen import reviewed_store
    ctx, base = _ctx(tmp_path)
    internal = a._paths(ctx).internal
    reviewed_store.update(internal, {"가상B/11월.xlsx#2": "?2026-11-02|1000|소모품비|0|", "가상A/11월.xlsx#2": "2026-11-02|9"})
    assert reviewed_store.move_prefix(internal, "가상B", "가상A", merge=True) == 0     # 겹치면 남기는 쪽
    assert reviewed_store.load(internal) == {"가상A/11월.xlsx#2": "2026-11-02|9"}


def test_reviewed_done_matches_the_screen_rule():
    r = {"file": "가/1.xlsx", "row": 3, "date": "2026-11-02", "total": "1000", "chosen": "소모품비", "exclude": "", "type_chosen": ""}
    assert a.reviewed_done({"가/1.xlsx#3": "2026-11-02|1000"}, r)
    assert a.reviewed_done({"가/1.xlsx#3": "?2026-11-02|1000|소모품비|0|"}, r)
    assert not a.reviewed_done({"가/1.xlsx#3": "?2026-11-02|1000|복리후생비|0|"}, r)
    assert not a.reviewed_done({"가/1.xlsx#3": "2026-11-03|1000"}, r)


# ── 중간: 합치기 — 수임 · 폐업 상태는 옮기지 않고, 채울 값은 확인 창에 ──

def test_merge_keeps_the_kept_lifecycle_and_lists_filled_info(tmp_path):
    from kafa import client_info as ci
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "푸른상사", {}, new=True)
    a.client_save(ctx, "한빛상사", {}, new=True)
    ci.save("푸른상사", {"tel": "02-000-0000"})                # 수임 여부는 비어 있다(화면엔 '수임 중')
    ci.save("한빛상사", {"engaged": "해지", "terminated_on": "2026-11-30", "bizno": "123-45-67891", "ceo": "가상대표"})
    pv = a.merge_preview(ctx, "한빛상사", "푸른상사")
    said = " / ".join(pv["changes"])
    assert "수임 여부" in said and "옮기지 않습니다" in said and "해지 일자" in said
    assert "사업자등록번호" in said and "123-45-67891" not in said             # 가려서
    assert "대표자 이름" in said and not pv["blocked"]
    a.merge_clients(ctx, "한빛상사", "푸른상사", same_ok=True)
    kept = ci.get("푸른상사")
    assert not kept.get("engaged") and not kept.get("terminated_on")          # '해지'가 옮겨 오지 않는다
    assert kept["bizno"] and kept["ceo"] == "가상대표"


def test_merge_preview_blocks_different_biznos(tmp_path):
    from kafa import client_info as ci
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상A", {}, new=True)
    a.client_save(ctx, "가상B", {}, new=True)
    ci.save("가상A", {"bizno": "123-45-67891"})
    ci.save("가상B", {"bizno": "220-81-62517"})
    assert "다른 사업자" in a.merge_preview(ctx, "가상B", "가상A")["blocked"]


# ── 중간: 수임처 답을 받은 오픈마켓 건도 리포트에 '찾은 가게' ──

def test_found_shop_clears_the_open_market_reason():
    from types import SimpleNamespace

    from kafa.cli import _settle_found_agent
    rules = []
    c = SimpleNamespace(is_agent=True, 차변계정코드=830, needs_review=True,
                        review_reasons=["쿠팡 — 오픈마켓·배달 플랫폼이라 실제 판매자를 알 수 없습니다 — 주문내역 확인 필요"],
                        add_rule=rules.append)
    _settle_found_agent(c, SimpleNamespace(실제가맹점="가상문구몰", 실제품목="토너"))
    assert len(c.review_reasons) == 1 and c.review_reasons[0].startswith("찾은 가게: ") and rules == ["AGENT-FOUND"]


# ── 중간: 넣은 파일 수 — 다른 달 거래 파일은 '(12월분 1개 포함)' ──

def test_board_label_names_a_later_month_file(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    inbox = base / "1_받은자료" / "가상상사"
    _xlsx(inbox / "11월.xlsx", [_todo("가상인쇄", "222-22-22227", "11-05", 22000)])
    _xlsx(inbox / "11월_2차.xlsx", [_todo("가상철물", "222-22-22227", "11-15", 11000)])
    _xlsx(inbox / "12월.xlsx", [_todo("가상약국", "333-33-33336", "12-03", 5500)])
    me = next(c for c in a.progress(ctx, "2026-11")["clients"] if c["client"] == "가상상사")
    assert me["waiting"] == 3 and me["label"] == "자료 3개 받음(12월분 1개 포함)"



# ── 검토 뒤 고침 ──

def test_history_keeps_the_open_market_reason():
    """이력(AGENT-HIST)은 오픈마켓 '실제 판매자'를 풀지 않는다 — 찾은 가게 · 수임처 답만 푼다."""
    from types import SimpleNamespace

    from kafa.cli import _settle_agent_review
    rules = []
    om = "쿠팡 — 오픈마켓·배달 플랫폼이라 실제 판매자를 알 수 없습니다 — 주문내역 확인 필요"
    c = SimpleNamespace(is_agent=True, needs_review=True, review_reasons=[om], add_rule=rules.append)
    _settle_agent_review(c, 0.95, None)
    assert c.review_reasons == [om] and c.needs_review and rules == []
    pg_ = "가상페이 — 결제대행사라 실제 가맹점을 알 수 없습니다 — 영수증·명세로 확인 필요"
    c = SimpleNamespace(is_agent=True, needs_review=True, review_reasons=[pg_], add_rule=rules.append)
    _settle_agent_review(c, 0.95, None)
    assert c.review_reasons == [] and not c.needs_review and rules == ["AGENT-HIST"]


def test_finish_blocks_a_later_majority_file_with_rows_of_the_month(tmp_path, nov, monkeypatch):
    """12월이 많고 11월도 든 처리한 파일 — 11월 업로드본을 그 11월 건 없이 만들지 않는다(먼저 달별로)."""
    from kafa.screen import server
    ctx, base = _ctx(tmp_path)
    inbox = base / "1_받은자료" / "가상상사"
    _xlsx(inbox / "11월.xlsx", [_todo("가상인쇄", "222-22-22227", "11-05", 22000)])
    _xlsx(inbox / "혼합.xlsx", [_todo("가상약국", "333-33-33336", "12-03", 5500), _todo("가상약국", "333-33-33336", "12-04", 6600),
                               _todo("가상철물", "222-22-22227", "11-28", 11000)])
    monkeypatch.setattr(a, "auto_split_waiting", lambda ctx, only=None: {"split": [], "processed": [], "failed": []})
    run_prepare(ctx)
    rows = sheet_state(ctx)["rows"]
    assert {r["file"] for r in rows} == {"가상상사/11월.xlsx", "가상상사/혼합.xlsx"}
    mine, other = a.period_files(ctx, None, "2026-11")
    assert other == ["가상상사/혼합.xlsx"]                      # 뒤 달 파일은 11월 쪽에 넣지 않는다(15d992d 그대로)
    server.save_changes(ctx, [{"file": r["file"], "row": r["row"], "chosen": "소모품비"} for r in rows])
    with pytest.raises(a.ActionError, match="달별로 나눠"):
        run_finish(ctx, client="가상상사", reviewed=[r["key"] for r in rows], period="2026-11")
    assert (inbox / "11월.xlsx").exists() and (inbox / "혼합.xlsx").exists()


def test_reprocessing_after_sheet_delete_keeps_the_done_mark(tmp_path, nov):
    """전표 검토를 지우고 다시 처리해도 — 표시하기 전에 처리한 파일의 건은 새 건이 아니다."""
    import json

    from kafa.progress import load_marks
    ctx, base = _ctx(tmp_path)
    a.add_client_folder(ctx, "가상상사")
    _xlsx(base / "1_받은자료" / "가상상사" / "10월.xlsx", [_todo("가상인쇄", "222-22-22227", "10-05", 22000)])
    run_prepare(ctx)
    internal = a._paths(ctx).internal
    at_p = internal / a.PROCESSED_AT_FILE
    at = json.loads(at_p.read_text(encoding="utf-8"))
    assert at["가상상사/10월.xlsx"]["at"]                        # 처음 처리한 때를 적었다
    at["가상상사/10월.xlsx"]["at"] = "2026-10-31 09:00:00"     # 표시보다 앞(같은 분이 되지 않게)
    at_p.write_text(json.dumps(at), encoding="utf-8")
    a.progress_mark(ctx, "가상상사", "2026-10", True)
    a.discard_sheet(ctx)
    r = run_prepare(ctx)
    assert r["unmarked"] == [] and load_marks(internal)["2026-10"].get("가상상사")
    # 표시 뒤에 처음 처리한 파일의 건만 새 건 — 지운 뒤 다시 처리해도 옛 파일 건은 세지 않는다
    _xlsx(base / "1_받은자료" / "가상상사" / "10월_2차.xlsx", [_todo("가상약국", "333-33-33336", "10-20", 5500)])
    a.discard_sheet(ctx)
    assert run_prepare(ctx)["unmarked"] == [{"client": "가상상사", "period": "2026-10", "rows": 1}]
    # 전표 검토를 못 읽었으면(None) 아무 표시도 풀지 않는다
    a.progress_mark(ctx, "가상상사", "2026-10", True)
    assert a.release_marks_for_new_rows(ctx, None) == []
    assert load_marks(internal)["2026-10"].get("가상상사")


def test_merge_moves_marks_to_the_renamed_clash_file(tmp_path):
    """합치기에서 같은 이름 파일이 '(합침)'으로 옮겨지면 표시도 그 파일로."""
    from kafa.screen import reviewed_store
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상A", {}, new=True)
    a.client_save(ctx, "가상B", {}, new=True)
    _xlsx(base / "1_받은자료" / "가상A" / "11월.xlsx", [_todo("가상인쇄", "222-22-22227", "11-05", 22000)])
    _xlsx(base / "1_받은자료" / "가상B" / "11월.xlsx", [_todo("가상약국", "333-33-33336", "11-06", 5500)])
    internal = a._paths(ctx).internal
    reviewed_store.update(internal, {"가상B/11월.xlsx#2": "?2026-11-06|5500|소모품비|0|", "가상A/11월.xlsx#2": "2026-11-05|22000"})
    a.merge_clients(ctx, "가상B", "가상A", same_ok=True)
    assert (base / "1_받은자료" / "가상A" / "11월 (합침).xlsx").exists()
    assert reviewed_store.load(internal) == {"가상A/11월.xlsx#2": "2026-11-05|22000",
                                             "가상A/11월 (합침).xlsx#2": "?2026-11-06|5500|소모품비|0|"}


def test_reviewed_store_refuses_to_write_over_an_unreadable_file(tmp_path):
    """깨진 표시 파일 — 앞 사본으로 되살리고, 사본도 못 읽으면 쓰지 않고 말한다(모든 확정이 지워지지 않게)."""
    from kafa.screen import reviewed_store
    ctx, base = _ctx(tmp_path)
    internal = a._paths(ctx).internal
    reviewed_store.update(internal, {"가/1.xlsx#2": "2026-11-02|1000"})
    reviewed_store.update(internal, {"가/1.xlsx#3": "2026-11-03|2000"})
    main = internal / reviewed_store.FILE
    assert (internal / reviewed_store.BAK).exists()
    main.write_text("{깨짐", encoding="utf-8")
    assert reviewed_store.load(internal) == {"가/1.xlsx#2": "2026-11-02|1000"}   # 앞 사본으로
    assert reviewed_store.load(internal) == {"가/1.xlsx#2": "2026-11-02|1000"}   # 본 파일도 되살렸다
    main.write_text("{깨짐", encoding="utf-8")
    (internal / reviewed_store.BAK).write_text("[깨짐", encoding="utf-8")
    with pytest.raises(a.ActionError, match="읽지 못했습니다"):
        a.reviewed_update(ctx, put={"가/1.xlsx#4": "2026-11-04|1"})
    assert main.read_text(encoding="utf-8") == "{깨짐"                         # 덮어쓰지 않았다
    st = sheet_state(ctx)
    assert "reviewed" not in st and "읽지 못했습니다" in st["reviewed_error"]


def test_reviewed_versions_only_grow(tmp_path):
    """판은 쓸 때마다 커진다 — 화면이 늦게 온 옛 읽기를 버릴 수 있게(GET · POST · 이름 바꾸기 모두)."""
    from kafa.screen import reviewed_store
    ctx, base = _ctx(tmp_path)
    internal = a._paths(ctx).internal
    v0 = a.reviewed_state(ctx)["version"]
    v1 = a.reviewed_update(ctx, put={"가/1.xlsx#2": "2026-11-02|1000"})["version"]
    v2 = a.reviewed_update(ctx, drop=["가/1.xlsx#2"])["version"]
    assert v0 < v1 < v2 and a.reviewed_state(ctx)["version"] == v2
    reviewed_store.update(internal, {"가/1.xlsx#3": "x"})
    v3 = a.reviewed_state(ctx)["version"]
    assert reviewed_store.move_prefix(internal, "가", "나") == 1
    assert a.reviewed_state(ctx)["version"] > v3 > v2
    assert sheet_state(ctx)["reviewed_version"] == a.reviewed_state(ctx)["version"]
