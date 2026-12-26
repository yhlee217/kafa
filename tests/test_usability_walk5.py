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
    assert not any("법인" in c for c in pv["changes"])
    assert any("정해지지 않았습니다" in c for c in pv["changes"])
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
    _settle_found_agent(c2, row)                               # 계정이 없으면 그대로
    assert c2.review_reasons == ["실제 가맹점을 알 수 없습니다"]
