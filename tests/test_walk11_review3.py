"""전체 시스템 열한 번째 써 보기 — 낮음 고침의 반박 검토 뒤 고침(2026-12-27). 합성 값만."""
import json

import pytest

from kafa.screen import actions as a
from kafa.screen.server import run_prepare
from tests.test_walk10 import NEW, OLD, _b64, _build, _ctx, _todo, nov  # noqa: F401


def _group_of(ctx, dirname):
    return next(x for x in a.trash_list(ctx)["items"] if x["sub"] == "수임처묶음" and x["id"].endswith("_" + dirname))


def _arch(ctx, who):
    root = a._paths(ctx).internal / "_archive" / who
    return sorted(p.name for p in root.rglob("*.xlsx")) if root.is_dir() else []


# ── ③ 처리하기 알림 — 앞서 업로드본을 만든 거래와 다른 파일과 겹친 거래를 따로 센다 ──

def test_walk11_review3_prepare_counts_earlier_uploads_apart(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {}, new=True)
    _build(ctx, base, "가상상사", "11월.xlsx", OLD)                      # OLD 2건은 업로드본을 만들었다
    # 다시 받은 파일(OLD 2건 + 새 1건)과, 그 새 건이 또 든 다른 파일
    assert a.save_upload(ctx, "가상상사", "11월_다시.xlsx", _b64(OLD + NEW[:1]), period="2026-11", force=True)["ok"]
    assert a.save_upload(ctx, "가상상사", "11월_또.xlsx", _b64(NEW[:1]), period="2026-11", force=True)["ok"]
    r = run_prepare(ctx)
    assert r["dup_skipped"] == 3
    assert r["dup_before"] == 2                                      # 이미 업로드본을 만든 거래 — 한 번도 넣지 않았다
    assert r["dup_skipped"] - r["dup_before"] == 1                   # 다른 파일과 겹친 거래 — 한 번만


# ── ④ 일부만 겹친 파일 — 이 수임처 것과 겹친 수 · 다른 수임처와만 겹친 수 ──

def test_walk11_review3_overlap_tells_own_and_other_apart(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {}, new=True)
    a.client_save(ctx, "가상인쇄", {}, new=True)
    assert a.save_upload(ctx, "가상상사", "11월.xlsx", _b64(OLD[:1]), period="2026-11")["ok"]
    assert a.save_upload(ctx, "가상인쇄", "11월.xlsx", _b64(OLD[1:]), period="2026-11")["ok"]
    r = a.save_upload(ctx, "가상상사", "11월_2차.xlsx", _b64(OLD + NEW), period="2026-11")
    dup = r["duplicate"]
    assert dup["rows"] == 4 and dup["new"] == 2
    assert dup["own"] == 1                                           # 이 수임처 것과 겹침 — 처리할 때 뺀다
    # 다른 수임처와만 겹친 1건은 이 수임처에도 들어간다(rows - new - own)
    assert dup["rows"] - dup["new"] - dup["own"] == 1


# ── ⑤ 바뀐 단추 이름 — 업무 비서 파일 카드 · 진행 글 · 비서 안내 ──

def test_walk11_review3_old_button_names_are_gone():
    from kafa import assistant, progress
    from kafa.screen import file_kinds
    assert file_kinds.TARGETS["pg_answers"]["label"] == "채운 요청서 파일 넣기"
    import inspect
    assert "'올렸음 표시'" not in inspect.getsource(progress)
    assert "'올렸음 표시'" not in inspect.getsource(assistant)
    assert "'위하고에 올렸음 표시'" in inspect.getsource(assistant)
    assert "올렸음 표시 안 함" not in inspect.getsource(a) or "위하고에 올렸음 표시 안 함" in inspect.getsource(a)


# ── ⑥ 합치기가 멈췄다가 다시 합쳐도 보관함 원본을 되돌릴 기록에 남긴다 ──

def test_walk11_review3_merge_retry_keeps_archive_record(tmp_path, nov, monkeypatch):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상물산", {}, new=True)
    a.client_save(ctx, "가상인쇄소", {}, new=True)
    _build(ctx, base, "가상물산", "11월.xlsx", OLD)
    _build(ctx, base, "가상인쇄소", "11월.xlsx", NEW)                 # 같은 이름 원본 — 옮기면 ' (합침)'
    mine = _arch(ctx, "가상물산")
    assert mine == ["11월.xlsx"]
    paths = a._paths(ctx)
    real = a._merge_tree
    state = {"failed": False}

    def flaky(src, dst, renamed=None, _rel=""):
        if not state["failed"] and src.parent == paths.uploads:      # 업로드본 폴더가 엑셀에 열려 있다
            state["failed"] = True
            raise PermissionError("locked")
        return real(src, dst, renamed, _rel)
    monkeypatch.setattr(a, "_merge_tree", flaky)
    with pytest.raises(a.ActionError):
        a.merge_clients(ctx, "가상물산", "가상인쇄소", same_ok=True)
    assert _arch(ctx, "가상물산") == []                              # 보관함은 이미 옮겼다
    r = a.merge_clients(ctx, "가상물산", "가상인쇄소", same_ok=True)
    assert r["archive_files"] == 1 and any("보관함 원본" in x for x in r["undo_back"])
    back = a.trash_restore(ctx, _group_of(ctx, "가상물산")["id"])
    assert back["ok"] and "보관함 원본 1개" in back["parts"]
    assert _arch(ctx, "가상물산") == ["11월.xlsx"]                   # ' (합침)'으로 바뀐 이름도 따라 돌아온다
    assert _arch(ctx, "가상인쇄소") == ["11월.xlsx"]


# ── ⑦ 남긴 쪽이 그 뒤 이름이 바뀌었거나 다시 합쳐져도 보관함 원본을 찾아 돌려보낸다 ──

def test_walk11_review3_archive_back_follows_rename_of_keep(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상물산", {}, new=True)
    a.client_save(ctx, "가상인쇄소", {}, new=True)
    _build(ctx, base, "가상물산", "11월_물산.xlsx", OLD)
    a.merge_clients(ctx, "가상물산", "가상인쇄소", same_ok=True)
    a.rename_client(ctx, "가상인쇄소", "가상인쇄")
    assert _arch(ctx, "가상인쇄") == ["11월_물산.xlsx"]
    back = a.trash_restore(ctx, _group_of(ctx, "가상물산")["id"])
    assert back["ok"] and "보관함 원본 1개" in back["parts"]
    assert _arch(ctx, "가상물산") == ["11월_물산.xlsx"] and _arch(ctx, "가상인쇄") == []


def test_walk11_review3_archive_back_follows_chain_merge(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    for n in ("가상물산", "가상인쇄소", "가상문구"):
        a.client_save(ctx, n, {}, new=True)
    _build(ctx, base, "가상물산", "11월_물산.xlsx", OLD)
    _build(ctx, base, "가상인쇄소", "11월_인쇄.xlsx", NEW)
    a.merge_clients(ctx, "가상물산", "가상인쇄소", same_ok=True)       # 물산 → 인쇄소
    a.merge_clients(ctx, "가상인쇄소", "가상문구", same_ok=True)       # 인쇄소 → 문구(물산 원본도 함께)
    assert _arch(ctx, "가상문구") == ["11월_물산.xlsx", "11월_인쇄.xlsx"]
    back = a.trash_restore(ctx, _group_of(ctx, "가상물산")["id"])      # 앞 곳을 먼저 되살린다
    assert "보관함 원본 1개" in back["parts"]
    assert _arch(ctx, "가상물산") == ["11월_물산.xlsx"]
    back = a.trash_restore(ctx, _group_of(ctx, "가상인쇄소")["id"])    # 가운데 곳은 제 것만 — 물산 원본을 다시 가져가지 않는다
    assert "보관함 원본 1개" in back["parts"]
    assert _arch(ctx, "가상인쇄소") == ["11월_인쇄.xlsx"] and _arch(ctx, "가상물산") == ["11월_물산.xlsx"]
    assert _arch(ctx, "가상문구") == []


def test_walk11_review3_archive_back_says_when_original_is_gone(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상물산", {}, new=True)
    a.client_save(ctx, "가상인쇄소", {}, new=True)
    _build(ctx, base, "가상물산", "11월_물산.xlsx", OLD)
    a.merge_clients(ctx, "가상물산", "가상인쇄소", same_ok=True)
    (a._paths(ctx).internal / "_archive" / "가상인쇄소" / "11월_물산.xlsx").unlink()   # 그 사이 지웠다
    back = a.trash_restore(ctx, _group_of(ctx, "가상물산")["id"])
    assert back["ok"] and "보관함 원본" not in back["parts"]
    assert "보관함 원본 1개는 찾지 못했습니다" in back["note"]


# ── ⑧ 파일로 한꺼번에 — 수임처를 모르면 다른 수임처의 찾은 것 · 직접 적은 가게와 잇지 않는다 ──

def test_walk11_review3_file_found_before_needs_a_client(tmp_path, monkeypatch):
    from kafa.lookup import pg_auto
    ctx, _ = _ctx(tmp_path)
    saved = {"sheet-1": {"status": pg_auto.FOUND, "date": "2026-11-25", "amount": 12000, "site": "toss", "client": "가상물산",
                         "merchant": "가상가게", "product": "문구"}}
    monkeypatch.setattr(pg_auto, "load_results", lambda base: saved)
    monkeypatch.setattr(a, "_load_answers", lambda ctx: [{"self": True, "client": "가상물산", "date": "2026-11-24",
                                                         "amount": 5500, "merchant": "가상식당"}])
    rows = [{"key": "f1", "date": "2026-11-25", "amount": 12000, "site": "toss", "status": "대기"},
            {"key": "f2", "date": "2026-11-24", "amount": 5500, "site": "toss", "status": "대기"}]
    a._file_found_before(ctx, {"targets": [], "client": "", "guess": "", "guess_note": "수임처를 모름"}, rows, {})
    for d in rows:
        assert d["status"] == "대기" and "merchant" not in d
        assert "no_sheet" not in d                                   # 전표 검토는 보지 않았다 — '같은 건이 없습니다'라 하지 않는다


# ── ⑨ 합쳐 온 이름은 '예전 이름'이 아니다(찾기는 된다) ──

def test_walk11_review3_merged_name_is_not_a_former_name(tmp_path, nov):
    ctx, _ = _ctx(tmp_path)
    a.client_save(ctx, "가나상사", {}, new=True)
    a.client_save(ctx, "가나상사 강남점", {}, new=True)
    a.client_save(ctx, "가상물산", {}, new=True)
    a.merge_clients(ctx, "가나상사 강남점", "가나상사", same_ok=True)
    a.rename_client(ctx, "가상물산", "가상물산본점")
    got = {c["name"]: c for c in a.clients_overview(ctx)}
    assert got["가나상사"]["former"] == [] and got["가나상사"]["merged_from"] == ["가나상사 강남점"]
    assert got["가상물산본점"]["former"] == ["가상물산"] and got["가상물산본점"]["merged_from"] == []
    json.dumps(got["가나상사"], ensure_ascii=False)
