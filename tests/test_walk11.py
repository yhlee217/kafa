"""전체 시스템 열한 번째 써 보기 — 높음(기능 · 숫자) 고침(2026-12-27). 합성 값만."""
import json

import pytest

from kafa.screen import actions as a
from kafa.screen.server import run_prepare, sheet_state
from tests.test_walk10 import (  # noqa: F401
    NEW,
    OLD,
    _b64,
    _board,
    _build,
    _ctx,
    _group,
    _todo,
    _ups,
    _xlsx,
)


@pytest.fixture
def nov(monkeypatch):
    from kafa import progress as pg
    monkeypatch.setattr(pg, "default_period", lambda today=None: "2026-11")


def _dup(ctx, folder):
    p = a._paths(ctx).internal / folder / "_state" / "dup.json"
    return set(json.loads(p.read_text(encoding="utf-8"))) if p.exists() else set()


# ── ① 합쳤다가 되살리면 겹침 기록 · 처리 이력도 돌아온다 ──

def test_restore_after_merge_brings_back_overlap_records_and_history(tmp_path, nov):
    from kafa.store.db import VoucherStore
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상물산", {}, new=True)
    a.client_save(ctx, "가상인쇄소", {}, new=True)
    _build(ctx, base, "가상물산", "11월.xlsx", OLD)
    _build(ctx, base, "가상인쇄소", "11월.xlsx", [NEW[1]])
    mine, theirs = _dup(ctx, "가상물산"), _dup(ctx, "가상인쇄소")
    assert len(mine) == 2 and len(theirs) == 1
    a.merge_clients(ctx, "가상물산", "가상인쇄소", same_ok=True)
    assert _dup(ctx, "가상인쇄소") == mine | theirs
    back = a.trash_restore(ctx, _group(ctx)["id"])
    assert back["ok"]
    assert _dup(ctx, "가상물산") == mine                                  # 이 곳 몫은 돌아오고
    assert _dup(ctx, "가상인쇄소") == theirs                               # 남긴 쪽에는 제 것만
    with VoucherStore(a._paths(ctx).internal / "kafa.db") as store:
        assert store.client_summary("가상물산")["vouchers"] == 2
        assert store.client_summary("가상인쇄소")["vouchers"] == 1
    assert "처리 이력 2건" in back["parts"]
    assert "처리 이력" not in back.get("note", "")                          # '처리 이력은 그대로 둡니다'라 하지 않는다
    # 같은 거래 2건 + 새 거래 1건 — 겹침 창은 이 곳 이름을 대고, 새 거래만 넣는 것이 기본
    r = a.save_upload(ctx, "가상물산", "11월_다시받음.xlsx", _b64(OLD + [NEW[0]]), period="2026-11")
    assert not r["ok"]
    d = r["duplicate"]
    assert d["found"] == [{"kind": "done", "client": "가상물산", "rows": 2}]
    assert not d["other_client"] and not d["other_any"] and d["new"] == 1
    assert a.save_upload(ctx, "가상물산", "11월_다시받음.xlsx", _b64(OLD + [NEW[0]]), period="2026-11", force=True)["ok"]
    run_prepare(ctx)
    got = [r["vendor"] for r in sheet_state(ctx)["rows"] if r["client"] == "가상물산"]
    assert got == [NEW[0][3]]                                            # 옛 2건이 '계정 없음'으로 다시 나오지 않는다


def test_merge_undo_words_say_history_comes_back(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상물산", {}, new=True)
    a.client_save(ctx, "가상인쇄소", {}, new=True)
    _build(ctx, base, "가상물산", "11월.xlsx", OLD)
    r = a.merge_clients(ctx, "가상물산", "가상인쇄소", same_ok=True)
    assert "처리 이력 2건" in r["undo_back"]


# ── ② 끝 표시한 달에 새 파일이 오면 그 달은 다시 할 일 ──

def _age_mark(ctx, period, client, stamp="2026-12-01 09:00"):
    """끝 표시를 앞선 때로 — 같은 분에 넣은 파일과 가르기 위해(시험 안에서는 표시와 넣기가 같은 분이다)."""
    p = a._paths(ctx).internal / "progress.json"
    marks = json.loads(p.read_text(encoding="utf-8"))
    marks[period][client] = stamp
    p.write_text(json.dumps(marks, ensure_ascii=False), encoding="utf-8")


def _done_month(ctx, base):
    a.client_save(ctx, "가상상사", {}, new=True)
    _build(ctx, base, "가상상사", "11월.xlsx", OLD)
    up = next(iter(_ups(ctx, "가상상사")))
    a.progress_mark(ctx, "가상상사", "2026-11", True)
    _age_mark(ctx, "2026-11", "가상상사")
    assert _board(ctx)["가상상사"]["stage"] == "done"
    return up


def test_new_file_in_done_month_puts_the_card_back(tmp_path, nov):
    from kafa import progress as pg
    ctx, base = _ctx(tmp_path)
    up = _done_month(ctx, base)
    assert a.save_upload(ctx, "가상상사", "11월_2차.xlsx", _b64(NEW), period="2026-11")["ok"]
    c = _board(ctx)["가상상사"]
    assert c["stage"] == "received" and "끝으로 표시한 뒤 새 파일이 들어왔습니다" in c["label"]
    assert c["reopened"] == ["2026-11"]
    nov_m = next(m for m in c["vat"]["months"] if m["period"] == "2026-11")
    assert nov_m["state"] == "doing" and c["vat"]["left"] >= 1
    g = a.progress(ctx, "2026-11")["vat"][0]
    assert g["unfinished"] == 1
    # 업로드본마다의 '올렸음'과 달 표시 기록은 그대로(처리하면 풀린다)
    assert _ups(ctx, "가상상사")[up]["marked"]
    assert pg.load_marks(a._paths(ctx).internal)["2026-11"]["가상상사"]


def test_new_file_in_done_past_month_counts_as_behind(tmp_path, nov, monkeypatch):
    from kafa import progress as pg
    ctx, base = _ctx(tmp_path)
    _done_month(ctx, base)
    assert a.save_upload(ctx, "가상상사", "11월_2차.xlsx", _b64(NEW), period="2026-11")["ok"]
    monkeypatch.setattr(pg, "default_period", lambda today=None: "2026-12")
    d = a.progress(ctx, "2026-12")
    c = next(x for x in d["clients"] if x["client"] == "가상상사")
    assert [w["period"] for w in c["other_work"]] == ["2026-11"] and c["other_work"][0]["files"] == 1
    assert any(b["period"] == "2026-11" and "가상상사" in b["clients"] for b in d["behind"])


def test_file_put_before_the_done_mark_keeps_the_month_done(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {}, new=True)
    _build(ctx, base, "가상상사", "11월.xlsx", OLD)
    assert a.save_upload(ctx, "가상상사", "11월_2차.xlsx", _b64(NEW), period="2026-11")["ok"]
    a.progress_mark(ctx, "가상상사", "2026-11", True)                     # 파일이 있는 것을 보고 끝으로 — 위하고에서 직접 끝냄
    assert _board(ctx)["가상상사"]["stage"] == "done"


# ── ③ 해지 일자 없이 '해지' — 올해 말까지 보드 · 부가세 셈에 남긴다 ──

def test_ended_without_date_stays_on_board_until_year_end(tmp_path, nov):
    from datetime import datetime
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상회", {}, new=True)
    _xlsx(base / "1_받은자료" / "가상상회" / "11월.xlsx", OLD)
    r = a.client_info_save(ctx, "가상상회", None, {"engaged": "해지", "terminated_on": ""})
    assert a.ENDED_NO_DATE in r["warnings"]                              # 저장할 때 알린다
    c = _board(ctx).get("가상상회")
    assert c is not None and c["stage"] == "received"
    assert c["ending"] == f"{datetime.now().year}-12"
    assert "해지 일자 없음" in c["label"]
    g = a.progress(ctx, "2026-11")["vat"][0]
    assert g["clients"] == 1 and g["unfinished"] == 1
    # 해지 일자를 넣으면 알림은 없다
    r = a.client_info_save(ctx, "가상상회", None, {"engaged": "해지", "terminated_on": "2026-11-30"})
    assert a.ENDED_NO_DATE not in r["warnings"]


# ── ④ 해지한 곳을 남기고 합쳐도 올리지 않은 업로드본은 홈에 ──

def test_merge_preview_tells_which_side_has_ended(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상회", {}, new=True)
    a.client_save(ctx, "가상인쇄소", {}, new=True)
    _build(ctx, base, "가상인쇄소", "11월.xlsx", NEW)
    a.client_info_save(ctx, "가상상회", None, {"engaged": "해지", "terminated_on": "2026-10-31"})
    pv = a.merge_preview(ctx, "가상인쇄소", "가상상회")
    assert pv["ended"] == {"가상상회": "해지"}
    assert pv["unuploaded"] == {"가상인쇄소": 1}


def test_kept_ended_client_still_shows_uploads_not_yet_sent(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상회", {}, new=True)
    a.client_save(ctx, "가상인쇄소", {}, new=True)
    _build(ctx, base, "가상인쇄소", "11월.xlsx", NEW)
    a.client_info_save(ctx, "가상상회", None, {"engaged": "해지", "terminated_on": "2026-10-31"})
    assert "가상상회" not in _board(ctx)                                  # 해지 뒤 달 · 할 일 없음 — 보드에 없다
    a.merge_clients(ctx, "가상인쇄소", "가상상회", same_ok=True)
    c = _board(ctx).get("가상상회")
    assert c is not None and c["stage"] == "upload" and c["uploads"] == 1   # 합쳐 온 업로드본이 '업로드 대기'에
    up = next(iter(_ups(ctx, "가상상회")))
    a.progress_mark(ctx, "가상상회", "2026-11", True, names=[up])
    assert "가상상회" not in _board(ctx)                                  # 다 올리면 빠진다
