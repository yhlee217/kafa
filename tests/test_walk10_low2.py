"""전체 시스템 열 번째 써 보기 — 낮음(메시지 · 문구) 서버 쪽 고침(2026-12-27). 합성 값만."""
import base64

from kafa.desk import Paths
from kafa.screen import actions as a
from kafa.screen.server import Ctx


def _ctx(tmp_path):
    base = tmp_path / "kafa"
    Paths(base).ensure()
    return Ctx(base=base), base


def _wehago_bytes(vendor="가상인쇄소") -> bytes:
    import tempfile
    from pathlib import Path

    from tests.test_desk import _todo, _xlsx
    d = Path(tempfile.mkdtemp())
    _xlsx(d / "x.xlsx", [_todo(vendor=vendor)])
    return (d / "x.xlsx").read_bytes()


def _put(ctx, client, name="11월.xlsx", data=None):
    return a.save_upload(ctx, client, name, base64.b64encode(data or _wehago_bytes()).decode(), force=True)


# ── 홈 · 예약 문구 ──

def test_walk10_low2_run_phrase_is_one_line_everywhere():
    from kafa import schedule
    run = {"kind": "prepare", "when": {"repeat": "once", "date": "2027-01-05", "time": "14:00"}, "clients": ["가상상사"]}
    once = schedule.run_phrase(run)
    assert once.endswith("14:00 · 한 번 · 가상상사 처리하기") and "—" not in once
    monthly = schedule.run_phrase({**run, "when": {"repeat": "monthly", "day": 3, "time": "09:00"}, "clients": []})
    assert monthly == "매달 3일 09:00 · 모든 수임처 처리하기"


# ── 휴지통 ──

def test_walk10_low2_undo_rename_counts_runs_and_events_apart(tmp_path):
    """합친 곳을 되살릴 때 돌아온 것만 — 예약은 돌아오고 일정은 남는 쪽 것이면 '예약 1개'만."""
    from kafa import schedule
    internal = tmp_path / "_내부"
    internal.mkdir()
    schedule.add_run(internal, kind="prepare", when={"repeat": "monthly", "day": 3, "time": "09:00"}, clients=["가상물산"])
    changed: dict = {}
    assert schedule.rename_client(internal, "가상물산", "가상인쇄", changed) == 1
    counts: dict = {}
    assert schedule.undo_rename(internal, "가상물산", "가상인쇄", changed, counts) == 1
    assert counts == {"runs": 1, "events": 0}


def test_walk10_low2_restored_file_with_same_name_says_why(tmp_path):
    ctx, base = _ctx(tmp_path)
    _put(ctx, "가상상사", data=_wehago_bytes("처음가게"))
    a.remove_waiting(ctx, "가상상사", "11월.xlsx")
    _put(ctx, "가상상사", data=_wehago_bytes("새가게"))
    it = next(x for x in a.trash_list(ctx)["items"] if x["kind"] == "넣은 파일")
    r = a.trash_restore(ctx, it["id"])
    assert r["say"].startswith("같은 이름의 파일이 이미 있어 가상상사 '11월 (되살림).xlsx'로 되살렸습니다.")
    assert "같은 파일이면 하나를 지워 주세요" in r["say"]


def test_walk10_low2_group_labels_use_one_wording(tmp_path):
    """휴지통 줄 · 삭제 창 · 되살림 알림이 같은 말 — '받은자료 N개' · '대조표 기록' · '기억한 이름'."""
    g = tmp_path / "g"
    (g / "폴더").mkdir(parents=True)
    (g / "대조").mkdir()
    labels = a._group_labels(g, {"aliases": {"가상": "가상상사"}})
    assert labels == [a.EMPTY_INBOX, "대조표 기록", "기억한 이름"]
    assert a.EMPTY_INBOX == "받은자료 0개(빈 폴더)"


def test_walk10_low2_remove_preview_tells_base_info_of_places_without_files(tmp_path):
    """넣은 것이 없는 곳 — '빈 곳' 대신 무엇이 있는지(기본 정보 · 조사표 속성)를 화면이 적게 base 를 준다."""
    from kafa import client_info as ci
    ctx, _ = _ctx(tmp_path)
    for n in ("가상상사", "가상식당"):
        a.client_save(ctx, n, {"client_type": "corporate"}, new=True)
    ci.save("가상식당", {"tel": "02-111-1111"})
    per = {c["name"]: c for c in a.remove_preview(ctx, ["가상상사", "가상식당"])["per"]}
    assert per["가상식당"]["base"] == ["조사표 속성", "기본 정보"]
    assert per["가상상사"]["base"] == ["조사표 속성"] and per["가상상사"]["history"] == 0


def test_walk10_low2_merged_trash_row_says_where_files_went(tmp_path):
    ctx, _ = _ctx(tmp_path)
    for n in ("가상물산", "가상인쇄"):
        a.client_save(ctx, n, {"client_type": "corporate"}, new=True)
    a.merge_clients(ctx, "가상물산", "가상인쇄", same_ok=True)
    it = next(x for x in a.trash_list(ctx)["items"] if x.get("merged_into") == "가상인쇄")
    assert it["labels"] and it["labels"][-1].endswith("(받은자료 · 카드는 가상인쇄에 남음)")


def test_walk10_low2_trash_upload_row_counts_reports_apart(tmp_path):
    ctx, base = _ctx(tmp_path)
    up = base / "4_업로드본" / "가상상사" / "2026-11"
    up.mkdir(parents=True)
    for name in ("가상상사_upload.xls", "가상상사_upload_review.csv", "가상상사_upload_review.txt"):
        (up / name).write_bytes(b"x")
    a.remove_upload(ctx, "가상상사", "2026-11", "가상상사_upload.xls")
    it = next(x for x in a.trash_list(ctx)["items"] if x["kind"] == "업로드본")
    assert (it["more_parts"], it["reports"]) == (0, 2)
    r = a.trash_restore(ctx, it["id"])
    assert r["say"].endswith("— 검토 리포트 2개도 함께 돌아왔습니다")


# ── 수임처 ──

def test_walk10_low2_rename_tells_what_moved_with_it(tmp_path):
    from kafa import assistant, schedule
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {"client_type": "corporate"}, new=True)
    schedule.add_run(a._paths(ctx).internal, kind="prepare", when={"repeat": "monthly", "day": 3, "time": "09:00"}, clients=["가상상사"])
    assistant.save_alias("가상", "가상상사")
    r = a.rename_client(ctx, "가상상사", "가상상회")
    assert (r["runs"], r["events"], r["aliases"]) == (1, 0, 1)


def test_walk10_low2_type_note_names_individual_or_corporate():
    note = a._type_change_note({"client_type": "corporate"}, {"client_type": "corporate", "client_type_by": "name"})
    assert note.startswith("개인 · 법인이 아직 정해지지 않았습니다")


# ── 대행사 조회 ──

def test_walk10_low2_answer_lines_without_date_or_amount_are_not_counted():
    assert not a._answer_like("[오후 3:12]")
    assert not a._answer_like("가상상사")
    assert a._answer_like("3/20 1,000 모름") and a._answer_like("11월 25일 다이소") and a._answer_like("12900원")


# ── 급여 · AI 지시 ──

def test_walk10_low2_net_calc_row_names_both_sides():
    from kafa.payroll.reconcile import check
    rows = {r["key"]: r for r in check({"payroll": {"gross": 1000000, "pension": 45000, "net": 955010}})["rows"]}
    nc = rows["net_calc"]
    assert (nc["left_from"], nc["right_from"]) == ("계산한 차인지급액", "적은 차인지급액")
    assert nc["status"] == "diff" and nc["note"] == "지급총액에서 공제를 뺀 값과 적은 차인지급액이 10원 다릅니다 — 급여자료 합계 줄을 다시 보세요"


def test_walk10_low2_prompt_numbers_read_as_a_word():
    from kafa.recommend import host_picks as hp
    from kafa.security import mask_numbers
    t = hp.clean_note("대표가 인쇄소 일도 함. 010-1234-5678 로 연락.", "가상상사")
    assert "(번호)" in t and "#" not in t and "1234" not in t
    assert mask_numbers("사업자 123-45-67890") == "사업자 #"                      # 다른 곳(업무 비서 등)의 가림은 그대로


# ── 업로드본 · 작업 화면(앞서 고친 것) ──

def test_walk10_low2_uploads_carry_made_time_and_month_rows(tmp_path):
    """같은 달 여러 파일을 만든 차례로 — 화면이 made 로 줄 세운다. 만들기 확인 창의 '이미 있는 업로드본 N개(M건)'에 건수."""
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {"client_type": "corporate"}, new=True)
    up = base / "4_업로드본" / "가상상사" / "2026-11"
    up.mkdir(parents=True)
    (up / "가상상사_11월_upload.xls").write_bytes(b"x")
    got = [u for u in a.list_uploads(ctx) if u["period"] == "2026-11"]
    assert got and all(float(u["made"]) > 0 for u in got)
    st = a.upload_month_state(ctx, "2026-11")["clients"]["가상상사"]
    assert st["files"] == 1 and "rows" in st


def test_walk10_low2_pg_requests_tell_months_already_uploaded(tmp_path):
    """전표 검토에 건이 없는 곳 — 빈 화면에 '11월분은 업로드본을 만들어 보관함으로 옮겼습니다'를 적게 달을 준다."""
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {"client_type": "corporate"}, new=True)
    up = base / "4_업로드본" / "가상상사" / "2026-11"
    up.mkdir(parents=True)
    (up / "가상상사_11월_upload.xls").write_bytes(b"x")
    assert a.pg_requests(ctx)["uploaded_by"] == {"가상상사": ["2026-11"]}
    assert a._pg_card_rows(ctx, "가상상사") == 0                                  # 카드로 조회할 대행사 건이 없으면 '카드가 필요합니다'를 말하지 않는다


def test_walk10_low2_done_label_is_a_whole_sentence():
    import inspect
    src = inspect.getsource(a)
    assert "계정 빈 {upload_blank[folder] - filled_b}건은 위하고에서 채우세요" in src   # 위하고에서 채운 건은 뺀다(열한 번째 써 보기 중간)
