"""전체 시스템 열 번째 써 보기 — 중간(화면 전환 · 메시지 명확성) 서버 쪽 고침(2026-12-27). 합성 값만."""
import json
import runpy
from datetime import date
from pathlib import Path

from kafa.desk import Paths
from kafa.screen import actions as a
from kafa.screen.server import Ctx

ROOT = Path(__file__).resolve().parents[1]


def _ctx(tmp_path):
    base = tmp_path / "kafa"
    Paths(base).ensure()
    return Ctx(base=base), base


def _notes(ctx):
    from kafa.screen import assistant_actions as AA
    return [t["text"] for t in AA._conv(ctx).turns if t["role"] == "note"]


# ── 직접 하신 일: 끝 · 올림 · 한 파일을 가른다 ──

def test_mark_line_tells_done_from_uploaded_and_names_files():
    from kafa.screen.server import _mark_line
    on = {"period": "2026-08", "on": True}
    assert _mark_line("가상상사", on, {"month_uploads": 0}) == "담당자가 가상상사 2026년 8월분을 '끝(위하고에서 처리)'으로 표시했습니다"
    assert _mark_line("가상상사", on, {"month_uploads": 1}) == "담당자가 가상상사 2026년 8월분을 위하고에 올림으로 표시했습니다"
    assert _mark_line("가상상사", {"period": "2026-08", "on": False}, {"month_uploads": 0}).endswith("2026년 8월분의 끝 표시를 풀었습니다")
    one = _mark_line("가상상사", {"period": "2026-11", "on": True, "names": ["가상상사_11월_upload.xls"]}, {})
    # 파일 이름은 비서에게 보내지 않는다 — 파일 수만(반박 검토 뒤 바꿈: tests/test_walk10_review3.py)
    assert one == "담당자가 가상상사 2026년 11월분 업로드본 1개를 '위하고에 올림'으로 표시했습니다"
    off = _mark_line("가상상사", {"period": "2026-11", "on": False, "names": ["a.xls"]}, {})
    assert off.endswith("업로드본 1개의 '위하고에 올림' 표시를 풀었습니다")


def test_progress_mark_says_how_many_uploads_the_month_has(tmp_path):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {"client_type": "corporate"}, new=True)
    assert a.progress_mark(ctx, "가상상사", "2026-08", True)["month_uploads"] == 0


def test_restore_line_tells_merged_and_reference():
    from kafa.screen.server import _restore_line
    assert _restore_line({"ok": True, "what": "수임처 가상인쇄(받은자료 폴더)", "merged": True, "client": "가상인쇄"}) \
        == "담당자가 휴지통의 가상인쇄를 지금 가상인쇄에 합쳐 되살렸습니다"
    assert "참고용으로 되살렸습니다" in _restore_line({"ok": True, "what": "업로드본 'x.xls'", "reference": True})
    assert _restore_line({"ok": True, "what": "합성 파일"}) == "담당자가 휴지통에서 합성 파일을 되살렸습니다"


def test_missing_screen_notes_are_kept_in_one_shape(tmp_path):
    from kafa.screen.server import _screen_note
    ctx, _ = _ctx(tmp_path)
    _notes(ctx)                                                             # 대화를 먼저 연다(없으면 남기지 않는다)
    _screen_note(ctx, "/api/import-survey", {}, {"ok": True, "new_names": ["가상하나", "가상둘"], "changed_names": ["가상셋"]})
    _screen_note(ctx, "/api/client-accounts-add", {"client": "가상상사", "name": "촬영비", "code": "855"}, {"ok": True, "name": "촬영비", "code": 855})
    _screen_note(ctx, "/api/card-add", {"client": "가상상사"}, {"ok": True})
    _screen_note(ctx, "/api/claude-key-remove", {}, {"ok": True})
    _screen_note(ctx, "/api/schedule-remove", {"kind": "run", "id": "r1"}, {"ok": True, "text": "2027년 1월 5일(화) 14:00 가상상사 처리하기"})
    _screen_note(ctx, "/api/remove-file", {"client": "가상상사", "filename": "11월.xlsx"}, {"ok": True})
    _screen_note(ctx, "/api/assistant-alias-remove", {"word": "가상"}, {"ok": True})
    notes = _notes(ctx)
    assert notes[0] == "담당자가 조사표에서 2곳을 새로 넣고 1곳을 바꿨습니다"
    assert notes[1] == "담당자가 가상상사에 '촬영비(855)' 계정을 추가했습니다"
    assert notes[2] == "담당자가 가상상사에 카드 1장을 등록했습니다"                  # 카드번호는 적지 않는다
    assert notes[3] == "담당자가 AI 키를 이 PC에서 지웠습니다"
    assert notes[4] == "담당자가 2027년 1월 5일(화) 14:00 가상상사 처리하기 예약을 지웠습니다"
    assert notes[5] == "담당자가 가상상사 넣은 파일 1개를 휴지통으로 옮겼습니다"      # 파일 이름은 적지 않는다(반박 검토 뒤 바꿈)
    assert notes[6] == "담당자가 기억한 이름 하나를 지웠습니다" and "가상" not in notes[6].replace("가상상사", "")


def test_restored_client_what_has_no_space_or_list_word(tmp_path):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {"client_type": "corporate"}, new=True)
    a.remove_client(ctx, "가상상사")
    grp = next(i for i in a.trash_list(ctx)["items"] if i.get("kind") == "수임처")
    r = a.trash_restore(ctx, grp["id"])
    assert "(목록)" not in r["what"] and " (" not in r["what"] and r["what"].startswith("수임처 가상상사")


# ── 예약 · 일정: 한 모양의 말 ──

def test_schedule_phrases_and_remove_says_what(tmp_path):
    from kafa import schedule
    from kafa.screen import assistant_actions as AA
    ctx, base = _ctx(tmp_path)
    run = {"kind": "prepare", "when": {"repeat": "once", "date": "2027-01-05", "time": "14:00"}, "clients": ["가상상사"]}
    assert schedule.run_phrase(run).endswith("1월 5일(화) 14:00 · 한 번 · 가상상사 처리하기")
    assert schedule.run_phrase({**run, "when": {"repeat": "monthly", "day": 3, "time": "09:00"}, "clients": []}) == "매달 3일 09:00 · 모든 수임처 처리하기"
    ev = {"date": "2027-01-05", "time": "15:00", "title": "세무서 방문", "client": "가상상사"}
    assert schedule.event_phrase(ev).endswith("1월 5일(화) 15:00 · 가상상사 · 세무서 방문")
    added = AA.add_run(ctx, {"kind": "prepare", "date": "2027-01-05", "time": "14:00", "clients": ["가상상사"]})
    assert added["phrase"].endswith("14:00 · 한 번 · 가상상사 처리하기")
    got = AA.remove(ctx, "run", added["run"]["id"])
    assert got["text"] == added["phrase"]


def test_event_of_a_gone_client_is_marked_missing(tmp_path):
    from kafa import schedule
    from kafa.screen import assistant_actions as AA
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {"client_type": "corporate"}, new=True)
    schedule.add_event(base / "_내부", date_=date.today().isoformat(), title="상담", client="없는상사")
    schedule.add_event(base / "_내부", date_=date.today().isoformat(), title="방문", client="가상상사")
    items = [x for x in AA.state(ctx)["items"] if x["kind"] == "event"]
    by = {x["title"]: x for x in items}
    assert by["상담"].get("missing") == ["없는상사"] and not by["방문"].get("missing")


# ── 계정표: 되살린 표를 바르게 · 직접 추가만 있던 표는 바꾸기 전 표로 남기지 않는다 ──

def test_chart_words_split_imported_and_custom():
    assert a.chart_words({"accounts": {801: "a", 802: "b", 803: "c", 804: "d"}, "custom": {"촬영비": 855},
                          "source": "C:/x/가상_계정과목.xlsx"}) == "가져온 계정 4개(가상_계정과목.xlsx) · 직접 추가 1개"
    assert a.chart_words({"accounts": {}, "custom": {"촬영비": 855}}) == "직접 추가 1개"


def test_backup_chart_skips_a_custom_only_chart(tmp_path):
    ctx, base = _ctx(tmp_path)
    assert a._backup_chart(ctx, "가상상사", {"accounts": {}, "custom": {"촬영비": 855}}) == ""
    assert a._backup_chart(ctx, "가상상사", {"accounts": {801: "급여"}, "custom": {}})


# ── 합치기 첫 창: 목록과 같은 말 ──

def test_client_size_counts_like_the_list(tmp_path):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {"client_type": "corporate"}, new=True)
    p = Paths(base)
    (p.inbox / "가상상사").mkdir(parents=True, exist_ok=True)
    (p.inbox / "가상상사" / "11월.xlsx").write_bytes(b"x")
    (p.uploads / "가상상사" / "2026-11").mkdir(parents=True)
    (p.uploads / "가상상사" / "2026-11" / "가상상사_11월_upload.xls").write_bytes(b"x")
    got = a._client_size(ctx, "가상상사")
    assert got["inbox"] == 1 and got["archive"] == 0 and got["uploads"] == 1 and got["files"] == 1


# ── 업로드본 꼬리표: 합쳐 옴 ↔ 예전 이름 ──

def test_uploads_tell_merged_from_old_name(tmp_path):
    import xlwt
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상인쇄", {"client_type": "corporate"}, new=True)
    d = base / "4_업로드본" / "가상인쇄" / "2026-11"
    d.mkdir(parents=True)
    for n in ("가상상사_11월_upload.xls", "가상프린팅_11월_upload.xls"):
        wb = xlwt.Workbook(encoding="cp949")
        wb.add_sheet("업로드").write(0, 0, "x")
        wb.save(str(d / n))
    st = base / "_내부" / "가상인쇄" / "_state"
    st.mkdir(parents=True, exist_ok=True)
    (st / a.UPLOAD_ORIGIN).write_text(json.dumps({"2026-11/가상상사_11월_upload.xls": {"from": "가상물산"}}, ensure_ascii=False), encoding="utf-8")
    ups = {u["name"]: u for u in a.list_uploads(ctx) if u["client"] == "가상인쇄"}
    assert ups["가상상사_11월_upload.xls"]["merged_from"] == "가상물산"
    old = ups["가상프린팅_11월_upload.xls"]
    assert not old["merged_from"] and old["old_name"] and old["old_prefix"] == "가상프린팅"


# ── 부가세 줄: 다음 달만 남은 곳의 이름 ──

def test_vat_line_names_clients_with_only_future_months(tmp_path):
    ctx, base = _ctx(tmp_path)
    out = a.progress(ctx)
    for g in out.get("vat") or []:
        assert isinstance(g.get("future_only_names"), list)
        assert len(g["future_only_names"]) == g["future_only"]


# ── 처리 결과: 다시 읽은 파일을 수임처와 함께 ──

def test_prepare_reports_read_paths_and_clients(tmp_path):
    from kafa.screen.server import run_prepare
    base = tmp_path / "kafa"
    runpy.run_path(str(ROOT / "tools" / "make_demo.py"))["make_demo"](base)
    ctx = Ctx(base=base)
    r = run_prepare(ctx, auto=False)
    assert r["read_count"] >= len(r["read_paths"]) and all("/" in x for x in r["read_paths"])
    assert r["read_clients"] == len({x.split("/")[0] for x in r["read_paths"]}) or r["read_count"] > 5


# ── 작업 화면: 달마다 남은 건 ──

def test_client_sheet_stats_has_months_left(tmp_path):
    from kafa.desk import prepare
    base = tmp_path / "kafa"
    runpy.run_path(str(ROOT / "tools" / "make_demo.py"))["make_demo"](base)
    prepare(base)
    ctx = Ctx(base=base)
    st = a._client_sheet_stats(ctx, "가나상사")
    assert 0 < sum(st["months_left"].values()) <= st["pick"] + st["reco"]
    assert set(st["months_left"]) <= set(st["months"])
