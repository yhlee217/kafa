"""전체 시스템 열 번째 써 보기 — 중간(기능 · 숫자) 반박 검토 뒤 고침(2026-12-27). 합성 값만."""
import json
from types import SimpleNamespace

from kafa.recommend.host_picks import ai_dir, load_picks
from kafa.screen import actions as a
from kafa.screen.server import run_prepare, save_changes
from tests.test_walk10_mid import (  # noqa: F401 — 기구
    _ctx,
    _questions,
    _rows,
    _survey,
    _todo,
    _xlsx,
    nov,
)


def _client(ctx, name):
    return next((c for c in a.clients_overview(ctx) if c["name"] == name), None)


# ── 조사표 '휴지통에서 되살려 넣기' — 되살린 곳에 조사표 값이 들어간다 ──

def _trashed_renamed(ctx):
    a.client_save(ctx, "가상상사", {"client_type": "individual", "has_employees": False}, new=True)
    a.rename_client(ctx, "가상상사", "가상물산")
    a.remove_client(ctx, "가상물산")


def test_walk10_review2_restore_applies_survey_values(tmp_path):
    ctx, _ = _ctx(tmp_path)
    _trashed_renamed(ctx)
    data = _survey(tmp_path / "s.xlsx", [("가상상사", "법인", "있음", "", ""), ("새봄식당", "개인", "없음", "", "")])
    r = a.import_survey(ctx, "s.xlsx", data, trash={"가상상사": "restore"})
    assert r["restored"] == ["가상물산"] and not r["skipped_removed"] and not r["held_trash"]
    c = _client(ctx, "가상물산")
    assert c["kind"] == "법인" and c["employees"] == "있음"
    assert "가상물산" not in r["new_names"] and "새봄식당" in r["new_names"]
    assert _client(ctx, "새봄식당") is not None


def test_walk10_review2_restore_with_single_row_does_not_fail(tmp_path):
    ctx, _ = _ctx(tmp_path)
    _trashed_renamed(ctx)
    data = _survey(tmp_path / "s.xlsx", [("가상상사", "법인", "있음", "", "")])
    r = a.import_survey(ctx, "s.xlsx", data, trash={"가상상사": "restore"})
    assert r["ok"] and r["restored"] == ["가상물산"]
    assert _client(ctx, "가상물산")["kind"] == "법인"
    # 되돌리기는 조사표 값만 — 되살린 수임처는 남고 값은 되살린 때로
    a.import_undo(ctx)
    c = _client(ctx, "가상물산")
    assert c is not None and c["kind"] == "개인"


def test_walk10_review2_all_rows_removed_raises_before_restoring(tmp_path):
    ctx, _ = _ctx(tmp_path)
    _trashed_renamed(ctx)
    data = _survey(tmp_path / "s.xlsx", [("가상상사", "법인", "있음", "", "")])
    r = a.import_survey(ctx, "s.xlsx", data)                          # 고르지 않으면 넣지 않는다 — 아무것도 바꾸지 않고
    assert r["held_trash"] == ["가상상사"] and _client(ctx, "가상물산") is None


# ── 같은 휴지통 묶음의 예전 이름 · 지금 이름이 함께 있으면 한 번만 묻는다 ──

def test_walk10_review2_old_and_current_name_asked_once(tmp_path):
    ctx, _ = _ctx(tmp_path)
    _trashed_renamed(ctx)
    data = _survey(tmp_path / "s.xlsx", [("가상상사", "개인", "없음", "", ""), ("가상물산", "법인", "있음", "", ""),
                                         ("새봄식당", "개인", "없음", "", "")])
    pv = a.import_survey(ctx, "s.xlsx", data, preview=True)
    assert len(pv["trashed"]) == 1
    t = pv["trashed"][0]
    assert t["name"] == "가상물산" and t["trash"] == "가상물산" and t["also"] == ["가상상사"]
    # 화면이 옛 판처럼 두 이름 모두 '되살려 넣기'로 보내도 한 번만 되살린다
    r = a.import_survey(ctx, "s.xlsx", data, trash={"가상물산": "restore", "가상상사": "restore"})
    assert r["restored"] == ["가상물산"] and not r["held_trash"]
    c = _client(ctx, "가상물산")
    assert c["kind"] == "법인" and c["employees"] == "있음"          # 지금 이름 줄이 이긴다
    assert _client(ctx, "새봄식당") is not None and _client(ctx, "가상상사") is None


# ── 지웠다가 같은 이름으로 다시 만든 수임처는 휴지통 줄이 아니다 ──

def test_walk10_review2_live_client_with_trashed_name_updates_normally(tmp_path):
    ctx, _ = _ctx(tmp_path)
    a.client_save(ctx, "가나상사", {"client_type": "corporate"}, new=True)
    a.remove_client(ctx, "가나상사")
    a.client_save(ctx, "가나상사", {"client_type": "individual"}, new=True)
    data = _survey(tmp_path / "s.xlsx", [("가나상사", "법인", "있음", "", "")])
    pv = a.import_survey(ctx, "s.xlsx", data, preview=True)
    assert pv["trashed"] == [] and pv["changed"] == ["가나상사"] and pv["new"] == []
    r = a.import_survey(ctx, "s.xlsx", data)
    assert not r["held_trash"] and not r["skipped_removed"] and r["changed_names"] == ["가나상사"]
    assert _client(ctx, "가나상사")["kind"] == "법인"


# ── 자동 묻기 · 넣어 둔 답 파일도 확신이 낮은 답은 채우지 않고 다시 묻는다 ──

class _LowClient:
    def __init__(self, conf):
        self.conf = conf
        self.messages = SimpleNamespace(create=self._create)
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kw):
        if not (kw.get("output_config") or {}).get("format"):
            return SimpleNamespace(model=kw["model"], content=[SimpleNamespace(type="text", text="네")])
        qs = json.loads(kw["messages"][0]["content"])["questions"]
        text = json.dumps({"answers": [{"id": q["id"], "code": 826, "confidence": self.conf} for q in qs]})
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)], stop_reason="end_turn", model="m",
                               usage=SimpleNamespace(input_tokens=1, output_tokens=1))


def test_walk10_review2_auto_low_answer_stays_open(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    _xlsx(base / "1_받은자료" / "가상상사" / "11월.xlsx", [_todo("가상정비", "222-22-22227", "11-02", 22000)])
    ctx.claude_client = _LowClient(0.3)
    rep = run_prepare(ctx, auto=True)
    assert rep["questions"] == 1                                      # 물을 것에 남는다
    notes = " ".join(rep["claude_notes"])
    assert "확신이 낮아" in notes and "계정 0건" in notes
    assert not load_picks(base / "_내부")
    assert not _rows(ctx)[0]["chosen"]
    assert a.claude_state(ctx)["questions"] == 1
    ctx.claude_client = None
    assert run_prepare(ctx)["questions"] == 1                         # 다음 처리에서도 묻는다


def test_walk10_review2_dropped_answer_file_low_answer_stays_open(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    _xlsx(base / "1_받은자료" / "가상상사" / "11월.xlsx",
          [_todo("가상정비", "222-22-22227", "11-02", 22000, "서비스", "정비"),
           _todo("가상철물", "333-33-33336", "11-03", 11000, "소매", "철물")])
    run_prepare(ctx)
    qs = [q["id"] for q in _questions(base)]
    (base / "2_AI" / "직접넣은답.json").write_text(json.dumps({"answers": [{"id": qs[0], "code": 826, "confidence": 0.2},
                                                                         {"id": qs[1], "code": 830, "confidence": 0.9}]}),
                                                 encoding="utf-8")
    rep = run_prepare(ctx)
    assert rep["questions"] == 1
    picks = load_picks(base / "_내부")
    assert set(picks) == {qs[1]}
    assert (ai_dir(base / "_내부")).is_dir()


# ── 다시 처리: 확정 전 고친 건은 서버가 센다 ──

def test_walk10_review2_reprocess_counts_open_edits_exactly(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {"client_type": "corporate"}, new=True)
    _xlsx(base / "1_받은자료" / "가상상사" / "11월.xlsx",
          [_todo("가상정비", "222-22-22227", "11-02", 22000, "서비스", "정비"),
           _todo("가상철물", "333-33-33336", "11-03", 11000, "소매", "철물"),
           _todo("가상커피", "444-44-44445", "11-04", 5500, "음식", "커피")])
    run_prepare(ctx)
    rows = _rows(ctx)
    save_changes(ctx, [{"file": rows[0]["file"], "row": rows[0]["row"], "chosen": "소모품비"},
                       {"file": rows[1]["file"], "row": rows[1]["row"], "memo": "확인함"},
                       {"file": rows[2]["file"], "row": rows[2]["row"], "memo": "확인함"}])
    rows = _rows(ctx)
    a.reviewed_update(ctx, put={r["key"]: f"{r['date']}|{r['total']}" for r in rows})
    r = run_prepare(ctx)
    assert r["confirmed"] == {"n": 3, "picked": 1, "asis": 0, "blank": 2, "open_edits": 0}
    # 확정을 하나 풀고 메모만 남기면 — 확정 전 고친 건 1
    one = next(x for x in _rows(ctx) if x["vendor"] == "가상철물")
    a.reviewed_update(ctx, drop=[one["key"]])
    r = run_prepare(ctx)
    assert r["confirmed"] == {"n": 2, "picked": 1, "asis": 0, "blank": 1, "open_edits": 1}


def test_walk10_review2_old_low_pick_is_asked_again(tmp_path, nov):
    """예전에 넣어 둔 확신 낮은 답(picks.json)도 물을 것을 막지 않는다."""
    from kafa.recommend.host_picks import save_picks
    ctx, base = _ctx(tmp_path)
    _xlsx(base / "1_받은자료" / "가상상사" / "11월.xlsx", [_todo("가상정비", "222-22-22227", "11-02", 22000)])
    run_prepare(ctx)
    qid = _questions(base)[0]["id"]
    save_picks(base / "_내부", {qid: {"code": 826, "name": "(판)도서인쇄비", "confidence": 0.3, "rows": 1}})
    assert run_prepare(ctx)["questions"] == 1
