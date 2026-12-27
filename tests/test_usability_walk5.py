"""전체 시스템 다섯 번째 써 보기 — 높음 · 중간 고침(2026-12-26). 합성 값만."""
import base64

from kafa.desk import Paths
from kafa.screen import actions as a
from kafa.screen.server import Ctx


def _ctx(tmp_path):
    base = tmp_path / "kafa"
    Paths(base).ensure()
    return Ctx(base=base), base


def _upload(base, client, period, name, rows):
    """업로드본 한 장(.xls) — 머리줄 + (거래일자, 합계, 차변계정코드) 줄."""
    import xlwt
    d = base / "4_업로드본" / client / period
    d.mkdir(parents=True, exist_ok=True)
    wb = xlwt.Workbook(encoding="cp949")
    ws = wb.add_sheet("업로드")
    for c, h in enumerate(["거래일자", "합계", "차변계정코드"]):
        ws.write(0, c, h)
    for r, (date, total, code) in enumerate(rows, start=1):
        ws.write(r, 0, date)
        ws.write(r, 1, total)
        ws.write(r, 2, code)
    wb.save(str(d / name))
    return d / name


# ── 높음 ① 같은 달 업로드본 하나를 지우면 빠진 건을 알린다 ──

def test_removed_upload_is_reported_as_missing_until_restored(tmp_path):
    ctx, base = _ctx(tmp_path)
    a.add_client_folder(ctx, "가상상사")
    _upload(base, "가상상사", "2026-11", "가상상사_11월_upload.xls", [("20261102", 11000, "830")])
    _upload(base, "가상상사", "2026-11", "가상상사_11월_추가_upload.xls",
            [("20261105", 50000, "811"), ("20261106", 119500, "")])
    r = a.remove_upload(ctx, "가상상사", "2026-11", "가상상사_11월_추가_upload.xls")
    assert r["rows"] == 2 and r["total"] == 169500
    gaps = a.upload_gaps(ctx)
    assert [(g["client"], g["period"], g["rows"], g["total"], g["files"]) for g in gaps] == [("가상상사", "2026-11", 2, 169500, 1)]
    me = next(c for c in a.progress(ctx, "2026-11")["clients"] if c["client"] == "가상상사")
    assert me["upload_gap"] == {"files": 1, "rows": 2, "total": 169500}
    assert a.client_detail(ctx, "가상상사")["upload_gaps"][0]["rows"] == 2
    it = next(x for x in a.trash_list(ctx)["items"] if x["sub"] == "업로드본")
    a.trash_restore(ctx, it["id"])
    assert a.upload_gaps(ctx) == []


def test_marked_month_hides_the_gap_on_the_board(tmp_path):
    from kafa.progress import load_marks
    ctx, base = _ctx(tmp_path)
    a.add_client_folder(ctx, "가상상사")
    _upload(base, "가상상사", "2026-11", "가상상사_11월_upload.xls", [("20261102", 11000, "830")])
    _upload(base, "가상상사", "2026-11", "가상상사_11월_추가_upload.xls", [("20261105", 50000, "811")])
    a.remove_upload(ctx, "가상상사", "2026-11", "가상상사_11월_추가_upload.xls")
    a.progress_mark(ctx, "가상상사", "2026-11", True)        # 담당자가 위하고에 직접 넣었다고 표시
    assert load_marks(a._paths(ctx).internal).get("2026-11", {}).get("가상상사")
    me = next(c for c in a.progress(ctx, "2026-11")["clients"] if c["client"] == "가상상사")
    assert me["upload_gap"] is None


def test_removing_without_note_leaves_no_gap(tmp_path):
    ctx, base = _ctx(tmp_path)
    a.add_client_folder(ctx, "가상상사")
    _upload(base, "가상상사", "2026-11", "가상상사_11월_upload.xls", [("20261102", 11000, "830")])
    a.remove_upload(ctx, "가상상사", "2026-11", "가상상사_11월_upload.xls", note=False)   # 되돌리기 — 원본이 받은자료로 돌아간다
    assert a.upload_gaps(ctx) == []


# ── 높음 ② 이름 바꾸기 · 합치기 때 이름으로 짐작한 구분은 따라오지 않는다 ──

def test_rename_reguesses_a_guessed_client_type(tmp_path):
    from kafa.config_loader import client_profile
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "주식회사 한빛상사", {"client_type": "corporate", "client_type_guessed": True}, new=True)
    r = a.rename_client(ctx, "주식회사 한빛상사", "한빛상사")
    prof = client_profile("한빛상사", ctx.config_dir)
    assert prof["client_type"] == "individual" and prof["client_type_by"] == "name"
    assert "법인 → 개인" in r["type_note"]


def test_rename_keeps_a_chosen_client_type(tmp_path):
    from kafa.config_loader import client_profile
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "주식회사 한빛상사", {"client_type": "corporate"}, new=True)
    r = a.rename_client(ctx, "주식회사 한빛상사", "한빛상사")
    assert client_profile("한빛상사", ctx.config_dir)["client_type"] == "corporate"
    assert "type_note" not in r


def test_merge_does_not_carry_the_dropped_names_guess(tmp_path):
    from kafa.config_loader import client_profile
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가나상사", {"client_type": "individual", "client_type_guessed": True}, new=True)
    a.client_save(ctx, "(주)가나 상사", {"client_type": "corporate", "client_type_guessed": True, "has_employees": False}, new=True)
    pv = a.merge_preview(ctx, "(주)가나 상사", "가나상사")
    # 알림이 '개인 · 법인이 아직 정해지지 않았습니다'로 바뀌어(열 번째 써 보기 낮음) '법인' 낱말 대신 바뀐 값 · 짐작 값으로 본다
    assert not any("→ 법인" in c or "짐작: 법인" in c for c in pv["changes"])
    assert any("정해지지 않았습니다(이름으로 짐작: 개인)" in c for c in pv["changes"])
    assert set(pv["sizes"]) == {"(주)가나 상사", "가나상사"}
    r = a.merge_clients(ctx, "(주)가나 상사", "가나상사")
    prof = client_profile("가나상사", ctx.config_dir)
    assert prof["client_type"] == "individual" and prof["client_type_by"] == "name"
    assert prof["has_employees"] is False                      # 다른 빈 칸은 그대로 채운다
    assert "정해지지 않았습니다" in r["type_note"]


def test_merge_prefers_a_chosen_type_over_a_guess(tmp_path):
    from kafa.config_loader import client_profile
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가나상사", {"client_type": "individual", "client_type_guessed": True}, new=True)
    a.client_save(ctx, "(주)가나 상사", {"client_type": "corporate"}, new=True)    # 사람이 정한 법인
    a.merge_clients(ctx, "(주)가나 상사", "가나상사")
    prof = client_profile("가나상사", ctx.config_dir)
    assert prof["client_type"] == "corporate" and "client_type_by" not in prof


def test_survey_type_clears_the_guess_mark():
    from kafa.clients import merge_profiles
    out = merge_profiles({"가나상사": {"client_type": "individual", "client_type_by": "name"}}, {"가나상사": {"client_type": "individual"}})
    assert out["가나상사"] == {"client_type": "individual"}


# ── 높음 ③ 전표 검토를 지웠다 되살린 수임처를 지웠다 되살려도 확정이 돌아온다 ──

def test_client_restore_after_sheet_restore_brings_rows_back(tmp_path):
    from tests.test_trash import _put, _sheet_rows, _sheet_with
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "다온상사", {"client_type": "individual"}, new=True)
    _put(ctx, "다온상사")
    _put(ctx, "나상사")
    sheet = _sheet_with(ctx, base, "다온상사", "다온상사/11월.xlsx", chosen="(판)소모품비")
    _sheet_with(ctx, base, "나상사", "나상사/11월.xlsx")
    a.discard_sheet(ctx, "다온상사")                              # 전표 검토 삭제(그 수임처만)
    it = next(x for x in a.trash_list(ctx)["items"] if x["sub"] == "전표검토")
    a.trash_restore(ctx, it["id"])                               # 되살리기
    assert "다온상사/11월.xlsx" in a.processed_files(a._paths(ctx))
    a.remove_client(ctx, "다온상사", reviewed={"다온상사/11월.xlsx#2": "fp"})
    it = next(x for x in a.trash_list(ctx)["items"] if x["kind"] == "수임처")
    r = a.trash_restore(ctx, it["id"])
    assert "전표 검토 1건" in r["what"] and r["reviewed_back"] == {"다온상사/11월.xlsx#2": "fp"}
    row = next(x for x in _sheet_rows(sheet) if x["client"] == "다온상사")
    assert row["chosen"] == "(판)소모품비"


def test_rows_that_cannot_be_attached_stay_in_the_trash(tmp_path):
    from tests.test_trash import _put, _sheet_with
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "다온상사", {"client_type": "individual"}, new=True)
    _put(ctx, "다온상사")
    _put(ctx, "나상사")
    _sheet_with(ctx, base, "다온상사", "다온상사/11월.xlsx")
    _sheet_with(ctx, base, "나상사", "나상사/11월.xlsx")
    a.remove_client(ctx, "다온상사")
    it = next(x for x in a.trash_list(ctx)["items"] if x["kind"] == "수임처")
    import os
    f = base / "_내부" / "휴지통"                                   # 지운 파일이 그 사이 바뀌었다
    moved = next(p for p in f.rglob("11월.xlsx"))
    os.utime(moved, ns=(1, 1))
    r = a.trash_restore(ctx, it["id"])
    assert "휴지통" in r["note"]
    left = [x for x in a.trash_list(ctx)["items"] if x["sub"] == "전표검토"]
    assert len(left) == 1
    assert base64  # 쓰지 않는 import 경고 막기


# ── 중간 · 보안 제0원칙: AI 지시의 사원 실명을 가린다 ──

def test_prompt_masks_payroll_employee_names(tmp_path):
    from kafa.payroll import store as payroll_store
    from kafa.recommend.host_picks import people_of, person_and_vendor_names
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "다온인쇄", {"client_type": "individual"}, new=True)
    payroll_store.save("다온인쇄", {"people": {"1001": {"name": "박직원", "account": 801}}})
    assert people_of("다온인쇄").get("박직원") == "(직원)"
    assert "박직원" in person_and_vendor_names("다온인쇄")
    sent, _ = a._prompt_sent(ctx, "다온인쇄", "다온인쇄 박직원 교통비는 여비교통비")
    assert "박직원" not in sent and "(직원)" in sent
    assert "박직원" in payroll_store.employee_names()          # 업무 비서 가림 목록도 같은 출처


# ── 중간: 달력에서 누른 날부터 도는 매달 예약 ──

def test_monthly_run_starts_from_the_clicked_day(tmp_path):
    from datetime import datetime

    from kafa import schedule
    now = datetime(2026, 12, 26, 10, 0)
    run = schedule.add_run(tmp_path, kind="prepare", when={"repeat": "monthly", "day": 27, "time": "09:00", "from": "2027-01-27"}, now=now)
    assert schedule.next_due(run, now) == datetime(2027, 1, 27, 9, 0)
    assert schedule.due_runs(tmp_path, datetime(2026, 12, 27, 9, 30)) == []      # 내일은 돌지 않는다
    assert [r["id"] for r, _, _ in schedule.due_runs(tmp_path, datetime(2027, 1, 27, 9, 30))] == [run["id"]]
    run2 = schedule.add_run(tmp_path, kind="prepare", when={"repeat": "monthly", "day": 5, "time": "09:00", "from": "2027-01-27"}, now=now)
    assert schedule.next_due(run2, now) == datetime(2027, 2, 5, 9, 0)


# ── 중간: 합쳐 되살리기는 비어 있거나 짐작한 속성을 휴지통 값으로 채운다 ──

def test_merge_restore_fills_empty_and_guessed_attributes(tmp_path):
    from kafa.config_loader import client_profile
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "다온인쇄", {"client_type": "individual", "has_employees": True}, new=True)
    a.client_prompt_save(ctx, "다온인쇄", "합성 지시")
    a.remove_client(ctx, "다온인쇄")
    a.client_save(ctx, "다온인쇄", {"client_type": "individual", "client_type_guessed": True}, new=True)   # 같은 이름을 새로(짐작)
    gid = next(x["id"] for x in a.trash_list(ctx)["items"] if x["sub"] == "수임처묶음")
    assert a.trash_restore(ctx, gid).get("ask_merge") == "다온인쇄"
    r = a.trash_restore(ctx, gid, merge=True)
    prof = client_profile("다온인쇄", ctx.config_dir)
    assert prof["client_type"] == "individual" and "client_type_by" not in prof   # 정한 값이 짐작을 이긴다
    assert prof["has_employees"] is True and prof["prompt"] == "합성 지시"
    said = str(r.get("what") or "") + str(r.get("note") or "")
    assert "직원" in said and "AI 지시" in said


# ── 중간: 찾아 적은 가게는 검토 리포트에 '찾은 가게'로 ──

def test_found_shop_replaces_the_unknown_merchant_reason():
    from types import SimpleNamespace

    from kafa.cli import _settle_found_agent
    rules = []
    c = SimpleNamespace(is_agent=True, 차변계정코드=830, needs_review=True,
                        review_reasons=["토스 — 결제대행사라 실제 가맹점을 알 수 없습니다 — 영수증·명세로 확인 필요"],
                        add_rule=rules.append)
    row = SimpleNamespace(실제가맹점="가상철물", 실제품목="공구")
    _settle_found_agent(c, row)
    assert len(c.review_reasons) == 1 and c.review_reasons[0].startswith("찾은 가게: ") and c.review_reasons[0].endswith("· 공구")
    assert "가상철물" not in c.review_reasons[0]                 # 리포트의 거래처처럼 가린다
    assert c.needs_review and rules == ["AGENT-FOUND"]
    c2 = SimpleNamespace(is_agent=True, 차변계정코드=None, needs_review=True, review_reasons=["실제 가맹점을 알 수 없습니다"], add_rule=rules.append)
    _settle_found_agent(c2, row, for_upload=True)              # 계정 없이 올라가도 받은 답을 적고 위하고에서 채우라고(일곱 번째 써 보기 중간 · 업로드 길에서만)
    assert c2.review_reasons[0].startswith("찾은 가게: ") and "위하고에서 계정 채우기" in c2.review_reasons[0]


# ── 검토 뒤 고침(2026-12-26) ──

def _changed(base, rel):
    """받은자료 파일이 그 사이 바뀌었다(같은 이름으로 다시 받음) — 고친 때만 바꾼다."""
    import os
    os.utime(base / "1_받은자료" / rel, ns=(1, 1))


def test_sheet_restore_leaves_a_changed_file_to_be_processed_again(tmp_path):
    """전표 검토(그 수임처만)를 지운 뒤 파일이 바뀌었으면 되살려도 '처리함'으로 적지 않는다 — 업로드본 만들기가 막힌다."""
    from tests.test_trash import _put, _sheet_rows, _sheet_with
    ctx, base = _ctx(tmp_path)
    _put(ctx, "다온상사")
    sheet = _sheet_with(ctx, base, "다온상사", "다온상사/11월.xlsx")
    a.discard_sheet(ctx, "다온상사")
    _changed(base, "다온상사/11월.xlsx")
    it = next(x for x in a.trash_list(ctx)["items"] if x["sub"] == "전표검토")
    r = a.trash_restore(ctx, it["id"])
    assert "바뀐 파일" in r["note"]
    assert any(x["client"] == "다온상사" for x in _sheet_rows(sheet))         # 고친 계정은 돌아온다
    paths = a._paths(ctx)
    assert "다온상사/11월.xlsx" in a.changed_files(paths)
    assert "다온상사/11월.xlsx" not in a.processed_files(paths)
    assert any("다온상사" in b for b in a.finish_blockers(ctx))


def test_leftover_rows_restore_keeps_the_changed_file_blocked(tmp_path):
    """수임처 되살리기에서 붙이지 못한(파일 바뀜) 건 → 휴지통 '전표 검토' — 그것을 되살려도 바뀐 파일은 다시 처리할 것으로 남는다."""
    from tests.test_trash import _put, _sheet_with
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "다온상사", {"client_type": "individual"}, new=True)
    _put(ctx, "다온상사")
    _put(ctx, "나상사")
    _sheet_with(ctx, base, "다온상사", "다온상사/11월.xlsx")
    _sheet_with(ctx, base, "나상사", "나상사/11월.xlsx")
    a.remove_client(ctx, "다온상사")
    import os
    moved = next(p for p in (base / "_내부" / "휴지통").rglob("11월.xlsx"))
    os.utime(moved, ns=(1, 1))
    gid = next(x["id"] for x in a.trash_list(ctx)["items"] if x["kind"] == "수임처")
    a.trash_restore(ctx, gid)
    paths = a._paths(ctx)
    assert "다온상사/11월.xlsx" not in a.processed_files(paths)
    left = next(x for x in a.trash_list(ctx)["items"] if x["sub"] == "전표검토")
    r = a.trash_restore(ctx, left["id"])
    assert "바뀐 파일" in r["note"]
    assert "다온상사/11월.xlsx" in a.changed_files(paths)
    assert any("다온상사" in b for b in a.finish_blockers(ctx))


def test_leftover_copy_holds_only_the_refused_rows(tmp_path):
    """휴지통에 남기는 사본에는 붙이지 못한 건만 — 붙인 건까지 두면 올린 뒤 되살릴 때 다시 붙는다."""
    from tests.test_trash import _put, _sheet_rows, _sheet_with
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "다온상사", {"client_type": "individual"}, new=True)
    _put(ctx, "다온상사", "11월.xlsx")
    _put(ctx, "다온상사", "12월.xlsx")
    _put(ctx, "나상사")
    sheet = _sheet_with(ctx, base, "다온상사", "다온상사/11월.xlsx")
    _sheet_with(ctx, base, "다온상사", "다온상사/12월.xlsx")
    _sheet_with(ctx, base, "나상사", "나상사/11월.xlsx")
    a.remove_client(ctx, "다온상사")
    import os
    moved = next(p for p in (base / "_내부" / "휴지통").rglob("11월.xlsx") if "다온상사" in str(p))
    os.utime(moved, ns=(1, 1))
    gid = next(x["id"] for x in a.trash_list(ctx)["items"] if x["kind"] == "수임처")
    r = a.trash_restore(ctx, gid)
    assert "전표 검토 1건" in r["what"]
    assert [x["file"] for x in _sheet_rows(sheet) if x["client"] == "다온상사"] == ["다온상사/12월.xlsx"]
    left = next(x for x in a.trash_list(ctx)["items"] if x["sub"] == "전표검토")
    assert left["rows"] == 1
    import openpyxl

    from kafa.desk import SHEET
    wb = openpyxl.load_workbook(base / "_내부" / "휴지통" / left["id"])
    ws = wb[SHEET]
    assert [ws.cell(r_, 2).value for r_ in range(2, ws.max_row + 1)] == ["다온상사/11월.xlsx"]
    assert wb[a.SIG_SHEET].sheet_state == "hidden"


def test_merge_restore_does_not_copy_termination(tmp_path):
    """합쳐 되살리기는 수임 여부 · 해지 일자 · 폐업을 휴지통 기록에서 옮기지 않는다 — 다시 수임한 곳이 '해지'가 되지 않게."""
    from kafa import client_info
    ctx, _ = _ctx(tmp_path)
    a.client_save(ctx, "다온인쇄", {"client_type": "individual"}, new=True)
    client_info.save("다온인쇄", {"engaged": "해지", "terminated_on": "2026-06-30", "closed": "2026-06-30", "tel": "02-000-0000"})
    a.remove_client(ctx, "다온인쇄")
    a.client_save(ctx, "다온인쇄", {"client_type": "individual"}, new=True)
    client_info.save("다온인쇄", {"engaged": "수임"})
    gid = next(x["id"] for x in a.trash_list(ctx)["items"] if x["sub"] == "수임처묶음")
    r = a.trash_restore(ctx, gid, merge=True)
    info = client_info.get("다온인쇄")
    assert info.get("engaged") == "수임" and not info.get("terminated_on") and not info.get("closed")
    assert info.get("tel") == "02-000-0000"                                 # 다른 빈 칸은 채운다
    assert "해지 일자" in r["note"] and "옮기지 않았습니다" in r["note"]


def test_upload_gap_follows_rename_merge_and_delete(tmp_path):
    """지운 업로드본에서 빠진 건 알림이 이름 바꾸기 · 합치기를 따라가고, 수임처를 지우면 빠지고 되살리면 돌아온다."""
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {"client_type": "individual"}, new=True)
    _upload(base, "가상상사", "2026-11", "가상상사_11월_upload.xls", [("20261102", 11000, "830")])
    _upload(base, "가상상사", "2026-11", "가상상사_11월_추가_upload.xls", [("20261105", 50000, "811")])
    a.remove_upload(ctx, "가상상사", "2026-11", "가상상사_11월_추가_upload.xls")
    a.rename_client(ctx, "가상상사", "가상상사2")
    assert [(g["client"], g["rows"]) for g in a.upload_gaps(ctx)] == [("가상상사2", 1)]
    it = next(x for x in a.trash_list(ctx)["items"] if x["sub"] == "업로드본")
    assert it["client"] == "가상상사2"                                      # 휴지통의 지운 업로드본도 새 이름으로 — 되살리면 알림이 걷힌다
    a.client_save(ctx, "가상본점", {"client_type": "individual"}, new=True)
    a.merge_clients(ctx, "가상상사2", "가상본점", same_ok=True)
    assert [(g["client"], g["rows"]) for g in a.upload_gaps(ctx)] == [("가상본점", 1)]
    a.remove_client(ctx, "가상본점")
    assert a.upload_gaps(ctx) == []
    gid = next(x["id"] for x in a.trash_list(ctx)["items"] if x["sub"] == "수임처묶음" and x["client"] == "가상본점")   # 합칠 때 남긴 묶음과 같은 초일 수 있다
    a.trash_restore(ctx, gid)
    assert [(g["client"], g["rows"]) for g in a.upload_gaps(ctx)] == [("가상본점", 1)]


def test_marked_month_hides_the_gap_everywhere(tmp_path):
    """'위하고 올림'으로 표시한 달은 업로드본 화면 · 작업 화면(수임처 상세)에도 빠진 건을 더 띄우지 않는다."""
    ctx, base = _ctx(tmp_path)
    a.add_client_folder(ctx, "가상상사")
    _upload(base, "가상상사", "2026-11", "가상상사_11월_upload.xls", [("20261102", 11000, "830")])
    _upload(base, "가상상사", "2026-11", "가상상사_11월_추가_upload.xls", [("20261105", 50000, "811")])
    a.remove_upload(ctx, "가상상사", "2026-11", "가상상사_11월_추가_upload.xls")
    assert a.upload_gaps(ctx)
    a.progress_mark(ctx, "가상상사", "2026-11", True)
    assert a.upload_gaps(ctx) == [] and a.client_detail(ctx, "가상상사")["upload_gaps"] == []
    a.progress_mark(ctx, "가상상사", "2026-11", False)                    # 표시를 풀면 다시 알린다
    assert a.upload_gaps(ctx)


def test_old_xls_in_the_inbox_is_not_fresh(tmp_path):
    """처리하기가 읽지 못하는 옛 .xls 는 '새 파일'로 세지 않는다 — 모두 처리하기가 누를 때마다 처리할까요?를 묻지 않게."""
    ctx, base = _ctx(tmp_path)
    a.add_client_folder(ctx, "가상상사")
    (base / "1_받은자료" / "가상상사" / "11월.xls").write_bytes(b"old")
    assert a.overview(ctx)["fresh"] == []


def test_calendar_skips_monthly_runs_before_the_start_day(tmp_path):
    """매달 예약은 시작하는 날 앞의 달에는 달력에 보이지 않는다(next_due · last_due 와 같게)."""
    from datetime import datetime

    from kafa import schedule
    from kafa.screen import assistant_actions as aa
    ctx, _ = _ctx(tmp_path)
    internal = a._paths(ctx).internal
    schedule.add_run(internal, kind="prepare", when={"repeat": "monthly", "day": 5, "time": "09:00", "from": "2027-01-27"},
                     now=datetime(2026, 12, 1, 10, 0))
    def runs(y, m):
        return [e for e in aa.month_events(ctx, y, m) if e.get("run")]
    assert runs(2027, 1) == []                                             # 1월 5일은 시작(1월 27일) 앞
    assert [e["date"] for e in runs(2027, 2)] == ["2027-02-05"]
