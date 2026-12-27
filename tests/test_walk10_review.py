"""전체 시스템 열 번째 써 보기 — 높음 고침의 반박 검토 뒤 고침(2026-12-27). 합성 값만."""
import base64
import json

import pytest
import yaml

from kafa import progress as pg
from kafa.screen import actions as a
from tests.test_walk10 import NEW, OLD, _b64, _board, _build, _ctx, _todo, _ups, nov  # noqa: F401 — nov 는 fixture


def _group_of(ctx, dirname):
    return next(x for x in a.trash_list(ctx)["items"] if x["sub"] == "수임처묶음" and x["id"].endswith("_" + dirname))


def _three(ctx):
    for n in ("가상물산", "가상인쇄소", "가상상회"):
        a.client_save(ctx, n, {}, new=True)


# ── 높음: 남긴 쪽이 그 뒤 다시 합쳐졌거나 · 이름이 바뀌었거나 · 지워져도 업로드본을 찾아 돌려보낸다 ──

def test_restore_finds_upload_after_keep_was_merged_again(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    _three(ctx)
    _build(ctx, base, "가상물산", "11월.xlsx", OLD)
    mine = next(iter(_ups(ctx, "가상물산")))
    a.merge_clients(ctx, "가상물산", "가상인쇄소", same_ok=True)
    a.merge_clients(ctx, "가상인쇄소", "가상상회", same_ok=True)
    assert mine in _ups(ctx, "가상상회")
    back = a.trash_restore(ctx, _group_of(ctx, "가상물산")["id"])
    assert back["ok"]
    assert mine in _ups(ctx, "가상물산")
    assert mine not in _ups(ctx, "가상상회")
    assert _board(ctx)["가상상회"]["uploads"] == 0
    assert "업로드본 1개" in back["parts"]


def test_restore_finds_upload_after_keep_was_renamed(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    _three(ctx)
    _build(ctx, base, "가상물산", "11월.xlsx", OLD)
    mine = next(iter(_ups(ctx, "가상물산")))
    a.merge_clients(ctx, "가상물산", "가상인쇄소", same_ok=True)
    a.rename_client(ctx, "가상인쇄소", "가상인쇄")
    back = a.trash_restore(ctx, _group_of(ctx, "가상물산")["id"])
    assert back["ok"]
    assert mine in _ups(ctx, "가상물산") and mine not in _ups(ctx, "가상인쇄")


def test_restore_takes_upload_out_of_deleted_keep(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    _three(ctx)
    _build(ctx, base, "가상물산", "11월.xlsx", OLD)
    mine = next(iter(_ups(ctx, "가상물산")))
    a.merge_clients(ctx, "가상물산", "가상인쇄소", same_ok=True)
    a.remove_client(ctx, "가상인쇄소")
    back = a.trash_restore(ctx, _group_of(ctx, "가상물산")["id"])
    assert back["ok"]
    assert mine in _ups(ctx, "가상물산")
    # 지운 곳을 되살려도 남의 업로드본은 따라오지 않는다
    assert a.trash_restore(ctx, _group_of(ctx, "가상인쇄소")["id"])["ok"]
    assert mine not in _ups(ctx, "가상인쇄소")


def test_blocked_upload_in_merged_again_keep_is_marked_where_it_is(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    _three(ctx)
    _build(ctx, base, "가상물산", "11월.xlsx", OLD)
    mine = next(iter(_ups(ctx, "가상물산")))
    a.merge_clients(ctx, "가상물산", "가상인쇄소", same_ok=True)
    a.merge_clients(ctx, "가상인쇄소", "가상상회", same_ok=True)
    blocker = a._paths(ctx).uploads / "가상물산" / "2026-11" / mine
    blocker.parent.mkdir(parents=True, exist_ok=True)
    blocker.write_bytes(b"x")
    back = a.trash_restore(ctx, _group_of(ctx, "가상물산")["id"])
    assert _ups(ctx, "가상상회")[mine]["foreign"] == "가상물산"
    assert _board(ctx)["가상상회"]["uploads"] == 0
    assert "가상상회에 남은 업로드본 1개" in back["note"]
    # 되살린 곳에는 처리할 자료가 없다 — '처리하기로 다시 만드세요'라 하지 않는다
    assert "처리하기로 다시" not in back["note"] and "다른 곳 위하고에 올리지 마세요" in back["note"]


# ── 중간: 옮기다 멈춘 합치기를 다시 하면 앞에서 옮긴 업로드본도 기록에 남는다 ──

def test_merge_retry_keeps_uploads_moved_in_failed_attempt(tmp_path, nov, monkeypatch):
    ctx, base = _ctx(tmp_path)
    _three(ctx)
    _build(ctx, base, "가상물산", "11월.xlsx", OLD)
    mine = next(iter(_ups(ctx, "가상물산")))
    pay = base / a.PAYROLL_FOLDER / "가상물산"
    pay.mkdir(parents=True, exist_ok=True)
    (pay / "전표.xlsx").write_bytes(b"x")
    real = a._merge_tree

    def stuck(src, dst, renamed=None, _rel=""):
        if a.PAYROLL_FOLDER in str(src):
            raise OSError("열려 있음")
        return real(src, dst, renamed, _rel)
    monkeypatch.setattr(a, "_merge_tree", stuck)
    with pytest.raises(a.ActionError):
        a.merge_clients(ctx, "가상물산", "가상인쇄소", same_ok=True)
    assert mine in _ups(ctx, "가상인쇄소")                               # 업로드본은 이미 옮겨졌다
    monkeypatch.setattr(a, "_merge_tree", real)
    r = a.merge_clients(ctx, "가상물산", "가상인쇄소", same_ok=True)
    assert r["upload_files"] == 1
    rec = yaml.safe_load(next(a._paths(ctx).internal.rglob(a.GROUP_RECORD)).read_text(encoding="utf-8"))
    assert any(m["from"].endswith(mine) for m in rec["uploads_moved"])
    assert not (a._paths(ctx).internal / a.MERGE_JOURNAL).exists()
    back = a.trash_restore(ctx, _group_of(ctx, "가상물산")["id"])
    assert mine in _ups(ctx, "가상물산") and mine not in _ups(ctx, "가상인쇄소")
    assert "업로드본 1개" in back["parts"]


# ── 남의 업로드본(올리지 마세요) — 끝 표시 · 지우기 · 이름 표시 ──

def _foreign_in_keep(ctx, base):
    """가상물산 업로드본이 가상인쇄소에 '올리지 마세요'로 남은 모양 — (그 파일 이름, 가상인쇄소 제 업로드본 이름)."""
    a.client_save(ctx, "가상물산", {}, new=True)
    a.client_save(ctx, "가상인쇄소", {}, new=True)
    _build(ctx, base, "가상물산", "11월.xlsx", OLD)
    mine = next(iter(_ups(ctx, "가상물산")))
    a.merge_clients(ctx, "가상물산", "가상인쇄소", same_ok=True)
    blocker = a._paths(ctx).uploads / "가상물산" / "2026-11" / mine
    blocker.parent.mkdir(parents=True, exist_ok=True)
    blocker.write_bytes(b"x")
    a.trash_restore(ctx, _group_of(ctx, "가상물산")["id"])
    blocker.unlink()
    assert _ups(ctx, "가상인쇄소")[mine]["foreign"] == "가상물산"
    return mine


def test_marking_own_file_finishes_month_despite_foreign_file(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    mine = _foreign_in_keep(ctx, base)
    _build(ctx, base, "가상인쇄소", "11월_인쇄.xlsx", NEW)
    own = next(n for n, u in _ups(ctx, "가상인쇄소").items() if not u["foreign"])
    r = a.progress_mark(ctx, "가상인쇄소", "2026-11", True, names=[own])
    assert r["left_files"] == []
    assert _board(ctx)["가상인쇄소"]["marked"]
    # 달 전체 표시도 남의 업로드본은 '올렸음'으로 찍지 않는다
    a.progress_mark(ctx, "가상인쇄소", "2026-11", False, all_files=True)
    a.progress_mark(ctx, "가상인쇄소", "2026-11", True)
    assert f"2026-11/{mine}" not in pg.load_file_marks(a._paths(ctx).internal, "가상인쇄소")
    assert not _ups(ctx, "가상인쇄소")[mine]["marked"]


def test_deleting_foreign_file_is_no_gap_and_mark_comes_back_with_it(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    mine = _foreign_in_keep(ctx, base)
    a.remove_upload(ctx, "가상인쇄소", "2026-11", mine)
    assert a.upload_gaps(ctx) == []
    assert _board(ctx)["가상인쇄소"]["upload_gap"] is None
    assert f"2026-11/{mine}" not in pg.load_foreign(a._paths(ctx).internal, "가상인쇄소")
    item = next(x for x in a.trash_list(ctx)["items"] if x["sub"].startswith("업로드본") and mine in x["id"])
    back = a.trash_restore(ctx, item["id"], as_upload=True)
    assert back["ok"]
    assert _ups(ctx, "가상인쇄소")[mine]["foreign"] == "가상물산"
    assert "올리지 마세요" in back.get("note", "")


def test_stale_foreign_record_does_not_flag_a_different_file(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상인쇄소", {}, new=True)
    _build(ctx, base, "가상인쇄소", "11월.xlsx", NEW)
    own = next(iter(_ups(ctx, "가상인쇄소")))
    p = a._paths(ctx).uploads / "가상인쇄소" / "2026-11" / own
    other = tmp_path / "다른파일.xls"
    other.write_bytes(b"other bytes")
    pg.save_foreign(a._paths(ctx).internal, "가상인쇄소", {f"2026-11/{own}": pg.foreign_entry(other, "가상물산")})
    assert _ups(ctx, "가상인쇄소")[own]["foreign"] == ""                  # 같은 이름이지만 다른 파일
    pg.save_foreign(a._paths(ctx).internal, "가상인쇄소", {f"2026-11/{own}": pg.foreign_entry(p, "가상물산")})
    assert _ups(ctx, "가상인쇄소")[own]["foreign"] == "가상물산"


def test_foreign_mark_follows_renamed_file_on_merge_and_back_on_restore(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    mine = _foreign_in_keep(ctx, base)
    a.client_save(ctx, "가상상회", {}, new=True)
    same = a._paths(ctx).uploads / "가상상회" / "2026-11" / mine        # 남길 쪽에 같은 이름 — '(합침)'으로 들어간다
    same.parent.mkdir(parents=True, exist_ok=True)
    same.write_bytes(b"own file of keep")
    a.merge_clients(ctx, "가상인쇄소", "가상상회", same_ok=True)
    ups = _ups(ctx, "가상상회")
    assert ups[mine]["foreign"] == ""                                       # 남길 쪽 제 파일은 그대로
    moved = next(n for n in ups if n != mine and n.startswith(mine[:-4]))
    assert ups[moved]["foreign"] == "가상물산"
    # 가상인쇄소를 되살리면 그 파일이 돌아가고 '올리지 마세요'도 함께
    a.trash_restore(ctx, _group_of(ctx, "가상인쇄소")["id"])
    assert _ups(ctx, "가상인쇄소")[mine]["foreign"] == "가상물산"
    assert _board(ctx)["가상인쇄소"]["uploads"] == 0


# ── 낮음: 업무 비서 · 겹침 새 거래 수 · 합친 뒤 알림 ──

def test_assistant_uploads_look_leaves_out_foreign_files(tmp_path, nov):
    from kafa.assistant import _look
    ctx, base = _ctx(tmp_path)
    _foreign_in_keep(ctx, base)
    _build(ctx, base, "가상인쇄소", "11월_인쇄.xlsx", NEW)
    got = {r["client"]: r for r in _look(ctx, {"what": "uploads", "period": "2026-11"})["uploads"]}
    assert got["가상인쇄소"]["files"] == 1 and got["가상인쇄소"]["do_not_upload"] == 1


def test_new_trade_count_skips_months_that_cannot_go_in(tmp_path, nov, monkeypatch):
    ctx, _ = _ctx(tmp_path)
    assert a.save_upload(ctx, "가상상사", "a.xlsx", _b64(OLD), period="2026-11")["ok"]
    sept = [_todo("가상구월", "777-77-77772", "09-05", 7700)]
    monkeypatch.setattr(a, "_month_plan", lambda ctx, client, raw, period="": [
        {"month": "2026-09", "rows": 1, "state": "filed"}, {"month": "2026-11", "rows": 4, "state": "now"}])
    r = a.save_upload(ctx, "가상물산", "b.xlsx", _b64(OLD + NEW + sept), period="2026-11")
    dup = r["duplicate"]
    assert dup["new"] == 2 and "가상구월" not in dup["new_names"]
    assert dup["new_upto"] is False
    monkeypatch.setattr(a, "_month_plan", lambda ctx, client, raw, period="": [
        {"month": "2026-09", "rows": 1, "state": "open"}, {"month": "2026-11", "rows": 4, "state": "now"}])
    dup = a.save_upload(ctx, "가상물산", "b.xlsx", _b64(OLD + NEW + sept), period="2026-11")["duplicate"]
    assert dup["new"] == 3 and dup["new_upto"] is True


def test_personal_card_preview_says_when_it_is_mostly_another_clients(tmp_path):
    from tests.test_personal_card import statement_xlsx
    ctx, _ = _ctx(tmp_path)
    raw = statement_xlsx(tmp_path / "11월 이용내역.xlsx").read_bytes()
    b64 = base64.b64encode(raw).decode()
    assert a.personal_card_add(ctx, "가상법인", "11월 이용내역.xlsx", b64)["ok"]
    pv = a.personal_card_add(ctx, "가상상사", "11월 이용내역.xlsx", b64, preview=True)
    assert pv["duplicate"]["other_client"] is True
    pv = a.personal_card_add(ctx, "가상법인", "11월 이용내역.xlsx", b64, preview=True)
    assert pv["duplicate"]["other_client"] is False


def test_merge_says_what_restore_brings_back(tmp_path, nov):
    from kafa import client_accounts
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상물산", {}, new=True)
    a.client_save(ctx, "가상인쇄소", {}, new=True)
    client_accounts.save("가상물산", {"accounts": {999: "가상계정"}})
    r = a.merge_clients(ctx, "가상물산", "가상인쇄소", same_ok=True)
    assert r["undo_back"][0] == "이름 · 기본 정보 · 처리 기준" and "계정과목" in r["undo_back"]
    assert json.dumps(r, ensure_ascii=False)
