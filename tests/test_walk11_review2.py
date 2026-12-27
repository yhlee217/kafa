"""전체 시스템 열한 번째 써 보기 — 중간 고침의 반박 검토 뒤 고침(2026-12-27). 합성 값만."""
import json

from kafa.screen import actions as a
from kafa.screen.server import run_finish, run_prepare, save_changes, sheet_state
from tests.test_walk10_mid import _ctx, _todo, _xlsx, nov  # noqa: F401 — 같은 틀(nov: 11월 차례)


def _rows(ctx, client=None):
    return [r for r in sheet_state(ctx)["rows"] if client is None or r["client"] == client]


def _mark(ctx, *rows):
    a.reviewed_update(ctx, put={r["key"]: f"{r['date']}|{r['total']}" for r in rows})


# ── [중간] 업로드본을 만든 뒤 남은 달 다시 맞추기가 확정한 건을 바꾸지 않는다 ──

def test_walk11_review2_left_month_rematch_keeps_confirmed_rows(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {}, new=True)
    _xlsx(base / "1_받은자료" / "가상상사" / "11월.xlsx", [_todo("가상철물", "666-66-66663", "11-20", 32000)])
    _xlsx(base / "1_받은자료" / "가상상사" / "12월.xlsx", [_todo("가상철물", "666-66-66663", "12-03", 21000),
                                                       _todo("가상철물", "666-66-66663", "12-05", 15000)])
    run_prepare(ctx)
    rows = {r["date"]: r for r in _rows(ctx)}
    blank_ok, untouched = rows["2026-12-03"], rows["2026-12-05"]
    assert not blank_ok["suggested"] and not untouched["suggested"]
    _mark(ctx, blank_ok)                                                     # '계정 비워 두고 확정' — 위하고에서 채운다
    n = rows["2026-11-20"]
    save_changes(ctx, [{"file": n["file"], "row": n["row"], "chosen": "830"}])
    res = run_finish(ctx, client="가상상사", reviewed=[n["key"]], period="2026-11")
    assert res["ok"] and res["refreshed"] == 1
    assert blank_ok["key"] not in res["changed_keys"]                        # 화면이 이 건의 확정을 거두지 않는다
    left = {r["date"]: r for r in _rows(ctx)}
    assert not left["2026-12-03"]["suggested"] and not left["2026-12-03"]["chosen"]   # 빈 채 확정 그대로
    assert "소모품비" in left["2026-12-05"]["suggested"]                     # 손대지 않은 건만 새 이력으로 추천
    assert a.reviewed_done(a.reviewed_state(ctx)["marks"], left["2026-12-03"])


# ── [중간] 0건 업로드본 — 뺀 까닭을 겹침 · 전표확정 · 올리지 않음으로 ──

def test_walk11_review2_empty_upload_counts_duplicates_apart(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {}, new=True)
    _xlsx(base / "1_받은자료" / "가상상사" / "11월.xlsx", [_todo("가상철물", "666-66-66663", "11-20", 32000),
                                                       _todo("가상문구", "777-77-77774", "11-21", 12000)])
    run_prepare(ctx)
    got = _rows(ctx, "가상상사")
    save_changes(ctx, [{"file": r["file"], "row": r["row"], "exclude": True} for r in got])
    res = run_finish(ctx, client="가상상사", reviewed=[r["key"] for r in got], period="2026-11")
    assert res["ok"] and res["uploads"] == 0
    e = res["empty"][0]
    assert (e["skipped"], e["dup"], e["ref"]) == (2, 0, 0)                   # 겹친 건이 아니다 — 담당자가 뺀 것


# ── [낮음] 기본 정보의 개인 ↔ 법인 · 가져오기 되돌리기도 전표 검토를 다시 맞춘다 ──

def test_walk11_review2_client_type_in_basic_info_rematches(tmp_path, nov):
    from tests.test_walk10 import OLD
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {"client_type": "corporate"}, new=True)
    _xlsx(base / "1_받은자료" / "가상상사" / "11월.xlsx", OLD)
    run_prepare(ctx)
    r = a.client_info_save(ctx, "가상상사", "individual", {})
    assert r["ok"] and r.get("rematched") == 2
    r = a.client_info_save(ctx, "가상상사", "individual", {})
    assert not r.get("rematched")                                            # 바뀌지 않았으면 다시 맞추지 않는다


def test_walk11_review2_import_undo_rematches_restored_basis(tmp_path, nov, monkeypatch):
    from tests.test_walk10 import OLD
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {"has_employees": True}, new=True)
    _xlsx(base / "1_받은자료" / "가상상사" / "11월.xlsx", OLD)
    run_prepare(ctx)
    calls = []
    real = a.rematch_after_chart
    monkeypatch.setattr(a, "rematch_after_chart", lambda c, n, **k: calls.append(n) or real(c, n, **k))
    undo = a._undo_start("조사표")
    out, defaults, profiles = a._client_store()
    from kafa.clients_cli import _save
    profiles["가상상사"] = {**profiles["가상상사"], "has_employees": False}
    _save(out, profiles, defaults)
    a._undo_finish(undo)
    r = a.import_undo(ctx)
    assert r["ok"] and "가상상사" in r["restored"]
    assert calls == ["가상상사"] and r["rematched"] == 2


# ── [낮음] 대행사 건이 상한(60)을 넘어도 홈 · 칩이 같은 수 ──

def test_walk11_review2_pg_counts_agree_past_the_cap(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {}, new=True)
    rows = [_todo("토스페이먼츠(주)", "111-11-11119", f"11-{1 + i % 28:02d}", 30000 + i * 100) for i in range(70)]
    _xlsx(base / "1_받은자료" / "가상상사" / "11월.xlsx", rows)
    run_prepare(ctx)
    p = a.pg_results(ctx)
    assert p["todo"] == 60                                                   # '대행사 조회 시작'이 한 번에 도는 수(상한)
    assert p["todo_open"] == len(p["todo_open_keys"]) == 70
    assert p["manual_open"] == len(p["manual_open_keys"]) == 0               # 상한 밖 10건이 '직접 찾을 건'으로 새지 않는다


# ── [중간] 해지한 곳의 '처리하지 않은 파일'은 처리하지 않은 것만 ──

def test_walk11_review2_ended_client_counts_processed_files_apart(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상회", {"client_type": "individual"}, new=True)
    a.client_info_save(ctx, "가상상회", None, {"engaged": "해지", "terminated_on": "2024-03-01"})
    _xlsx(base / "1_받은자료" / "가상상회" / "11월.xlsx", [_todo("가상정비", "222-22-22227", "11-02", 22000)])
    run_prepare(ctx)
    files = a.client_detail(ctx, "가상상회")["files"]
    assert [f["processed"] for f in files] == [True]
    c = next(x for x in a.clients_overview(ctx) if x["name"] == "가상상회")
    assert c["final"]["past"] and c["final"]["left"] == "업로드본을 만들지 않은 파일 1개"
    _xlsx(base / "1_받은자료" / "가상상회" / "12월.xlsx", [_todo("가상정비", "222-22-22227", "12-02", 22000)])
    c = next(x for x in a.clients_overview(ctx) if x["name"] == "가상상회")
    assert c["final"]["left"] == "처리하지 않은 파일 1개 · 업로드본을 만들지 않은 파일 1개"


# ── [낮음] 휴지통 되살림 알림의 단추 이름 ──

def test_walk11_review2_no_old_button_names_left():
    from pathlib import Path
    root = Path(a.__file__).resolve().parents[1]
    for f in [*root.rglob("*.py"), root / "screen" / "app.html"]:
        t = f.read_text(encoding="utf-8")
        assert "되돌려 kafa에서" not in t, f
        assert "올렸음 표시 풀기" not in t, f


# ── [낮음] 넣어 둔 AI 답 — 정말 채울 것만 센다 ──

def test_walk11_review2_ai_answers_count_only_what_will_fill(tmp_path, nov):
    from tests.test_walk11_mid3 import _questions
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {"client_type": "corporate"}, new=True)
    _xlsx(base / "1_받은자료" / "가상상사" / "11월.xlsx",
          [_todo("가상정비", "222-22-22227", "11-02", 22000, "서비스", "정비"),
           _todo("가상철물", "333-33-33336", "11-03", 11000, "소매", "철물"),
           _todo("가상커피", "444-44-44445", "11-04", 5500, "음식", "커피")])
    run_prepare(ctx)
    qs = [q["id"] for q in _questions(base)]
    by_vendor = {r["vendor"]: r for r in _rows(ctx)}
    done = by_vendor["가상정비"]
    save_changes(ctx, [{"file": done["file"], "row": done["row"], "chosen": "822"}])   # 첫 질문의 건은 담당자가 이미 골랐다
    from kafa.recommend.host_picks import KEY_DIR, QUESTION_ROWS
    rows_of = json.loads((a._paths(ctx).internal / KEY_DIR / QUESTION_ROWS).read_text(encoding="utf-8"))
    q_done = next(q for q in qs if done["key"] in (rows_of.get(q) or []))
    rest = [q for q in qs if q != q_done]
    a.save_claude_answer(ctx, json.dumps({"answers": [{"id": q_done, "code": 822, "confidence": 0.8},
                                                      {"id": rest[0], "code": 830, "confidence": 0.8},
                                                      {"id": rest[1], "code": None, "confidence": 0.8}]}))
    assert a.overview(ctx)["ai_answers"] == 1                               # 이미 고른 건의 답 · '모름'은 채우지 않는다
    st = a.claude_state(ctx)
    assert (st["answered_in_file"], st["unknown_in_file"]) == (1, 1)


# ── [낮음] 해지한 곳이 있어도 업로드본 목록은 수임처 목록을 다시 만들지 않는다 ──

def test_walk11_review2_list_uploads_does_not_build_the_client_list(tmp_path, nov, monkeypatch):
    from tests.test_walk10 import OLD, _build
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {}, new=True)
    a.client_save(ctx, "가상상회", {}, new=True)
    a.client_info_save(ctx, "가상상회", None, {"engaged": "해지", "terminated_on": "2024-03-01"})
    _build(ctx, base, "가상상사", "11월.xlsx", OLD)
    calls = []
    real = a.clients_overview
    monkeypatch.setattr(a, "clients_overview", lambda c: calls.append(1) or real(c))
    ups = a.list_uploads(ctx)
    assert len(ups) == 1 and ups[0]["display"] == "가상상사" and not calls
