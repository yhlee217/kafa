"""전체 시스템 일곱 번째 써 보기 — 낮음 고침(2026-12-26). 합성 값만(이름 · 번호 · 금액은 지어낸 것)."""
import json
from datetime import date

import openpyxl
import pytest

from kafa.desk import Paths
from kafa.screen import actions as a
from kafa.screen.server import Ctx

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


def _todo(vendor, bizno, 일자, 합계):
    return ["2026", 일자, "A", vendor, "법인", "", 합계 - 합계 // 11, 합계 // 11, 0, 합계,
            "공제", "제조", "인쇄", "카과", "", "", "", "미추천", bizno]


def _ctx(tmp_path):
    base = tmp_path / "kafa"
    Paths(base).ensure()
    return Ctx(base=base, opener=lambda p: None), base


@pytest.fixture
def nov(monkeypatch):
    from kafa import progress as pg
    monkeypatch.setattr(pg, "default_period", lambda today=None: "2026-11")


# ── 홈: '그래도 끝으로' 한 곳은 끝 카드에 남은 차이를 ──

def test_forced_done_keeps_left_rows_note_and_follows_rename(tmp_path, nov):
    from kafa import progress as pg
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {"client_type": "corporate"}, new=True)
    a.progress_mark(ctx, "가상상사", "2026-11", True, left=2)
    me = next(c for c in a.progress(ctx, "2026-11")["clients"] if c["client"] == "가상상사")
    assert me["stage"] == "done" and "대조표 다름 2줄 — 그래도 끝으로 함" in me["label"]
    a.rename_client(ctx, "가상상사", "가상상사본점")                      # 이름을 바꿔도 따라간다
    me = next(c for c in a.progress(ctx, "2026-11")["clients"] if c["client"] == "가상상사본점")
    assert "대조표 다름 2줄" in me["label"]
    a.progress_mark(ctx, "가상상사본점", "2026-11", False)
    a.progress_mark(ctx, "가상상사본점", "2026-11", True)                  # 다시 끝으로(차이 없음) — 옛 한 마디는 없다
    me = next(c for c in a.progress(ctx, "2026-11")["clients"] if c["client"] == "가상상사본점")
    assert "대조표 다름" not in me["label"]
    assert pg.mark_note(pg.load_mark_notes(ctx.base / "_내부"), pg.load_marks(ctx.base / "_내부"), "2026-11", "가상상사본점") == ""


# ── 홈: 다른 달 거래 파일은 달을 붙인다 ──

def test_board_card_tells_other_month_waiting_file(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {"client_type": "corporate"}, new=True)
    a.progress_mark(ctx, "가상상사", "2026-10", True)                      # 끝낸 10월 — 그 뒤에 온 10월분 파일은 11월 카드에 보인다
    _xlsx(base / "1_받은자료" / "가상상사" / "10월.xlsx", [_todo("가상인쇄", "111-11-11111", "10-02", 11000)])
    me = next(c for c in a.progress(ctx, "2026-11")["clients"] if c["client"] == "가상상사")
    assert me["waiting"] == 1 and me["waiting_late"] == {"2026-10": 1}


# ── 수임처: 이름을 바꾸거나 합치면 급여 전표 폴더 · 개인카드 원본도 ──

def test_rename_and_merge_move_payroll_folder(tmp_path):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {"client_type": "corporate"}, new=True)
    pay = base / a.PAYROLL_FOLDER / "가상상사"
    pay.mkdir(parents=True)
    (pay / "4대보험_11월.xlsx").write_bytes(b"x")
    card = base / "_내부" / "개인카드원본" / "가상상사"
    card.mkdir(parents=True)
    (card / "이용내역.csv").write_bytes(b"y")
    a.rename_client(ctx, "가상상사", "가상물산")
    assert (base / a.PAYROLL_FOLDER / "가상물산" / "4대보험_11월.xlsx").exists() and not pay.exists()
    assert (base / "_내부" / "개인카드원본" / "가상물산" / "이용내역.csv").exists()
    a.client_save(ctx, "가상물산2", {"client_type": "corporate"}, new=True)
    a.merge_clients(ctx, "가상물산", "가상물산2")
    assert (base / a.PAYROLL_FOLDER / "가상물산2" / "4대보험_11월.xlsx").exists()


# ── 수임처: 여러 곳 삭제 창은 곳마다 한 줄 ──

def test_remove_preview_has_per_client_lines(tmp_path):
    ctx, base = _ctx(tmp_path)
    for n in ("가상상사", "나라인쇄", "다온문구"):
        a.client_save(ctx, n, {"client_type": "corporate"}, new=True)
    _xlsx(base / "1_받은자료" / "가상상사" / "11월.xlsx", [_todo("가상인쇄", "111-11-11111", "11-02", 11000)])
    pv = a.remove_preview(ctx, ["가상상사", "나라인쇄", "다온문구"])
    per = {x["name"]: x for x in pv["per"]}
    assert per["가상상사"]["files"] == 1
    assert per["나라인쇄"]["files"] == 0 and not per["나라인쇄"]["more"]   # 속성 · 기본 정보만 — 화면이 '빈 곳'으로 묶는다


# ── 조사표: '직원 없음'인데 사원이 있으면 미리 보기가 알린다 · '한식'도 음식점 질문 ──

def test_survey_preview_flags_employee_conflict_and_korean_food(tmp_path):
    import base64
    from kafa.payroll import store as payroll_store
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {"client_type": "corporate"}, new=True)
    payroll_store.save("가상상사", {"people": {"1001": {"name": "가상직원", "account": 802}}})
    from kafa.clients import write_template
    p = tmp_path / "조사표.xlsx"
    write_template(p)
    wb = openpyxl.load_workbook(p)
    ws = wb.worksheets[0]
    ws.append(["가상상사", "법인", "아니오", "", ""])
    ws.append(["새봄식당", "개인", "예", "한식", ""])
    wb.save(p)
    pv = a.import_survey(ctx, "조사표.xlsx", base64.b64encode(p.read_bytes()).decode(), preview=True)
    assert pv["emp_conflict"] == ["가상상사(사원 1명)"]
    assert "새봄식당" in pv["restaurant_ask"]


# ── 사원: 계정표 밖 계정은 꼬리표 ──

def test_people_marks_account_outside_chart(tmp_path, monkeypatch):
    from kafa import client_accounts
    from kafa.payroll import people
    monkeypatch.setattr(client_accounts, "load", lambda c: {"accounts": {"(판)복리후생비": 811}, "custom": {}})
    from kafa.payroll import store as payroll_store
    payroll_store.save("가상상사", {"people": {"1001": {"name": "가상직원", "account": 802}}})
    got = people.people("가상상사")
    assert got[0]["outside"] is True


# ── AI 지시: 다른 수임처 대표 · 사원 이름도 자리 말로 ──

def test_prompt_masks_other_clients_ceo_and_staff(tmp_path, monkeypatch):
    from kafa.payroll import store as payroll_store
    from kafa.recommend import host_picks as hp
    ctx, base = _ctx(tmp_path)
    monkeypatch.setattr("kafa.client_info.load_all", lambda: {"다온인쇄": {"ceo": "김다온"}, "푸른상사": {"ceo": "박푸른"}})
    payroll_store.save("푸른상사", {"people": {"1": {"name": "이직원", "account": 802}}})
    roles = hp.people_of("다온인쇄")
    assert roles["김다온"] == "(대표)" and roles["박푸른"] == "(대표)" and roles["이직원"] == "(직원)"
    sent, _ = hp.clean_note_report("박푸른 대표 개인 쇼핑은 인출금, 이직원 식대는 복리후생비", "다온인쇄",
                                   names={"푸른상사", "박푸른"}, people=roles)
    assert "박푸른" not in sent and "이직원" not in sent and "(대표)" in sent and "(직원)" in sent and "(상호)" not in sent


# ── 휴지통: 되살린 수임처 알림은 이름 한 번 · 확정 수 ──

def test_trash_restore_parts_without_repeated_name(tmp_path):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {"client_type": "corporate"}, new=True)
    a.remove_client(ctx, "가상상사")
    item = next(it for it in a.trash_list(ctx)["items"] if it["kind"] == "수임처")
    r = a.trash_restore(ctx, item["id"])
    assert r["parts"] and "가상상사" not in r["parts"]


# ── 날짜 모양 하나: 올해가 아니면 해까지 ──

def test_kr_day_one_rule_for_server():
    from kafa import progress as pg
    from kafa.assistant import kr_day
    this = date.today().year
    assert pg.kr_day(f"{this}-03-02") == kr_day(f"{this}-03-02") and "년" not in pg.kr_day(f"{this}-03-02")
    assert pg.kr_day(f"{this + 1}-01-25").startswith(f"{this + 1}년 1월 25일(")
    assert pg._kr_md(f"{this - 1}-12-22 22:42").startswith(f"{this - 1}년 ")


def test_schedule_describe_uses_same_rule():
    from kafa import schedule
    nxt = date(date.today().year + 1, 1, 25)
    assert schedule.describe_when({"repeat": "once", "date": nxt.isoformat(), "time": "09:00"}).startswith(f"한 번 {nxt.year}년 1월 25일(")


# ── 업무 비서 '직접 하신 일': 이름 · 넣은 파일 1개 ──

def test_screen_notes_name_removed_clients(tmp_path):
    from kafa.screen import assistant_actions as AA
    from kafa.screen.server import _screen_note
    ctx, _ = _ctx(tmp_path)
    conv = AA._conv(ctx)
    _screen_note(ctx, "/api/remove-clients", {"clients": ["가상상사"]}, {"ok": True, "removed": ["가상상사"]})
    _screen_note(ctx, "/api/remove-file", {"client": "가상상사"}, {"ok": True})
    notes = [t["text"] for t in conv.turns if t["role"] == "note"]
    assert notes == ["담당자가 수임처 가상상사를 휴지통으로 옮겼습니다", "담당자가 가상상사 넣은 파일 1개를 휴지통으로 옮겼습니다"]   # 열 번째 써 보기 중간


# ── 업로드본을 만든 뒤: 보관함으로 옮긴 파일 수 · 확정한 내용 폴더 ──

def test_archived_by_month_and_sheets_done_folder(tmp_path):
    from kafa.desk import upload_sources_path
    ctx, base = _ctx(tmp_path)
    paths = Paths(base)
    p = upload_sources_path(paths, "가상상사")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"2026-11/가상상사_11월_upload.xls": {"archived": "11월.xlsx"},
                             "2026-11/가상상사_11월_upload_part02.xls": {"archived": "11월.xlsx"},
                             "2026-10/가상상사_10월_upload.xls": {"archived": "10월.xlsx"}}), encoding="utf-8")
    assert a._archived_by_month(paths, "가상상사") == {"2026-10": 1, "2026-11": 1}
    opened = []
    ctx.opener = opened.append
    a.open_folder(ctx, "sheets_done")
    assert opened and str(opened[0]).endswith("_반영됨")


# ── 검토 리포트: 확정하지 않은 추천도 '추천'으로 · CSV 말 ──

def test_review_counts_kept_recommendation_and_plain_csv_words(tmp_path):
    import csv
    import io
    from decimal import Decimal

    from kafa.config_loader import desk_marks
    from kafa.report.review import build_review, write_review_csv
    from kafa.rules.models import ClassifiedRow, Deduct, InputRow, Verdict
    kept, _ = desk_marks()
    src = InputRow(연도="2026", 일자="11-15", 거래처="가상문구", 사업자등록번호="111-11-11111", 품명="x",
                   공급가액=Decimal("10000"), 세액=Decimal("1000"), 합계=Decimal("11000"), 전표상태=kept)
    rows = [ClassifiedRow(유형코드=57, 차변계정코드=830, 대변계정코드=338, 공제여부=Deduct.DEDUCTIBLE, source=src,
                          판정유형=Verdict.RULE_CONFIRMED, 판정근거=["VAT-001"])]
    rep = build_review(rows)
    assert rep.recommended == 1 and rep.kept_unconfirmed == 1
    p = write_review_csv(rows, tmp_path / "r.csv")
    head, line = list(csv.reader(io.StringIO(p.read_text(encoding="utf-8-sig"))))
    assert "뺀 까닭" in head and "스킵사유" not in head and head[-1] == "규칙 번호"
    assert "추천 그대로" in line


# ── 파일로 한꺼번에: 결과 엑셀에 승인번호 ──

def test_file_result_excel_has_approval_column(tmp_path):
    from kafa.lookup.pg_auto import Target
    from kafa.lookup.pg_file import write_results
    t = Target(key="파일:1", file="x.xlsx", row=1, client="", date="2026-11-24", amount=55000, vendor="가상페이", site="KCP",
               driver="kcp", auto=False, approval="12345678")
    ws = openpyxl.load_workbook(write_results(tmp_path, "11월.xlsx", [t], {})).active
    head = [c.value for c in ws[1]]
    assert ws.cell(2, head.index("승인번호") + 1).value == "12345678"


# ── 개인카드: 넣은 원래 이름이 목록에 ──

def test_waiting_files_show_personal_card_origin(tmp_path):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {"client_type": "individual"}, new=True)
    _xlsx(base / "1_받은자료" / "가상상사" / "개인카드_11월.xlsx", [_todo("가상문구", "111-11-11112", "11-03", 22000)])
    keep = base / "_내부" / "개인카드원본" / "가상상사"
    keep.mkdir(parents=True)
    (keep / "_names.json").write_text(json.dumps({"개인카드_11월.xlsx": "이용내역.pdf"}, ensure_ascii=False), encoding="utf-8")
    files = a.waiting_files(ctx, "가상상사")
    assert any(f["name"] == "개인카드_11월.xlsx" and f["from"] == "이용내역.pdf" for f in files)


# ── 검토 뒤 고침(2026-12-26) ──

def test_people_names_are_masked_only_as_whole_words():
    """사무실 어딘가의 두 글자 이름('전기' · '도서')이 다른 낱말 속('전기요금' · '도서인쇄비')을 망가뜨리지 않는다 — 따로 쓴 이름은 가린다."""
    from kafa.recommend.host_picks import clean_note_report
    people = {"전기": "(직원)", "도서": "(직원)", "김민수": "(대표)"}
    t, _ = clean_note_report("전기요금은 수도광열비로, 도서인쇄비는 그대로", "가상상사", people=people)
    assert "전기요금" in t and "도서인쇄비" in t and "(직원)" not in t
    t, _ = clean_note_report("도서 식대는 복리후생비, 도서한테 준 것도, 전기님 교통비", "가상상사", people=people)
    assert "도서" not in t and "전기" not in t and t.count("(직원)") == 3
    t, _ = clean_note_report("김민수 대표 식대, 김민수대표님 주유", "가상상사", people=people)
    assert "김민수" not in t and "(대표)" in t


def test_people_of_other_clients_two_letter_name_does_not_mangle_words():
    """다른 수임처 대표 이름이 두 글자여도 이 수임처 지시의 낱말 속은 그대로."""
    from kafa import client_info as ci
    from kafa.recommend.host_picks import clean_note_report, people_of
    ci.save("가상다른", {"ceo": "전기"})
    people = people_of("가상상사")
    assert people.get("전기") == "(대표)"
    t, _ = clean_note_report("전기요금은 수도광열비로", "가상상사", people=people)
    assert "전기요금" in t
    t, _ = clean_note_report("전기 대표 식대", "가상상사", people=people)
    assert "전기" not in t


def test_merge_undo_keeps_rrn_typed_after_merge(tmp_path):
    """합칠 때 옮겨 온 번호는 되돌릴 때 지우지만, 합친 뒤 새로 적은 번호는 남기고 알린다. 기록에는 번호 대신 해시만."""
    from kafa import client_info as ci
    from kafa.config_loader import load_clients
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상푸른", {"client_type": "individual"}, new=True)
    a.client_save(ctx, "가상한빛", {"client_type": "individual"}, new=True)
    ci.save("가상한빛", {"ceo_rrn": "000101-3000000"})                          # 합성 값
    a.merge_clients(ctx, "가상한빛", "가상푸른", same_ok=True)
    rec_text = "".join(p.read_text(encoding="utf-8") for p in base.rglob("*.yaml") if "휴지통" in str(p))
    assert "rrn_copied_hash" in rec_text and "3000000" not in rec_text and "0001013000000" not in rec_text
    ci.save("가상푸른", {**ci.get("가상푸른"), "ceo_rrn": "000202-4000000"})     # 합친 뒤 새로 적음
    group = next(x for x in a.trash_list(ctx)["items"] if x["sub"] == "수임처묶음")
    back = a.trash_restore(ctx, group["id"])
    load_clients.cache_clear()
    assert ci.get("가상푸른").get("ceo_rrn") == "000202-4000000"
    assert "새로 적은 번호라 그대로" in back["note"]


def test_merge_undo_still_clears_the_same_copied_rrn(tmp_path):
    """옮겨 온 번호를 그대로 두었으면(가운데 '-'만 달라도) 되돌릴 때 지운다."""
    from kafa import client_info as ci
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상푸른", {"client_type": "individual"}, new=True)
    a.client_save(ctx, "가상한빛", {"client_type": "individual"}, new=True)
    ci.save("가상한빛", {"ceo_rrn": "000101-3000000"})
    a.merge_clients(ctx, "가상한빛", "가상푸른", same_ok=True)
    ci.save("가상푸른", {**ci.get("가상푸른"), "ceo_rrn": "0001013000000"})
    group = next(x for x in a.trash_list(ctx)["items"] if x["sub"] == "수임처묶음")
    a.trash_restore(ctx, group["id"])
    assert not ci.get("가상푸른").get("ceo_rrn")


def test_delete_moves_personal_card_raw_and_rename_over_leftovers(tmp_path):
    """지우면 개인카드 원본도 휴지통 묶음에(되살리면 제자리), 빈 급여 전표 폴더는 지운다. 이름 바꾸기는 빈 옛 폴더는 치우고,
    파일이 든 옛 폴더는 어디인지 말하고 멈춘다('열려 있다'가 아니라)."""
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {"client_type": "corporate"}, new=True)
    raw = base / "_내부" / "개인카드원본" / "가상상사"
    raw.mkdir(parents=True)
    (raw / "11월.csv").write_text("x", encoding="utf-8")
    (base / "7_급여전표" / "가상상사" / "빈").mkdir(parents=True)
    a.remove_client(ctx, "가상상사")
    assert not raw.exists() and not (base / "7_급여전표" / "가상상사").exists()
    group = next(x for x in a.trash_list(ctx)["items"] if x["sub"] == "수임처묶음")
    a.trash_restore(ctx, group["id"])
    assert (raw / "11월.csv").is_file()
    # 이름 바꾸기 — 새 이름 자리에 빈 옛 폴더 · 파일 든 옛 폴더(예전에 지운 수임처가 남긴 것)
    (base / "7_급여전표" / "가상상사" / "전표.xlsx").parent.mkdir(parents=True, exist_ok=True)
    (base / "7_급여전표" / "가상상사" / "전표.xlsx").write_text("x", encoding="utf-8")
    (base / "7_급여전표" / "가상새곳" / "빈").mkdir(parents=True)
    (base / "_내부" / "개인카드원본" / "가상새곳").mkdir(parents=True)
    (base / "_내부" / "개인카드원본" / "가상새곳" / "남은.csv").write_text("x", encoding="utf-8")
    with pytest.raises(a.ActionError, match="_내부/개인카드원본/가상새곳"):
        a.rename_client(ctx, "가상상사", "가상새곳")
    assert raw.is_dir()                                                         # 멈추면 아무것도 옮기지 않았다


def test_rename_removes_empty_leftover_target(tmp_path):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {"client_type": "corporate"}, new=True)
    (base / "7_급여전표" / "가상상사").mkdir(parents=True)
    (base / "7_급여전표" / "가상상사" / "전표.xlsx").write_text("x", encoding="utf-8")
    (base / "7_급여전표" / "가상새이름" / "빈").mkdir(parents=True)
    assert a.rename_client(ctx, "가상상사", "가상새이름")["ok"]
    assert (base / "7_급여전표" / "가상새이름" / "전표.xlsx").is_file()


def test_merge_moves_mark_notes(tmp_path, nov):
    """합치면 끝 표시에 붙인 한 마디도 표시처럼 남기는 쪽으로."""
    from kafa import progress as pg
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상푸른", {"client_type": "individual"}, new=True)
    a.client_save(ctx, "가상한빛", {"client_type": "individual"}, new=True)
    a.progress_mark(ctx, "가상한빛", "2026-11", True, left=2)
    a.merge_clients(ctx, "가상한빛", "가상푸른", same_ok=True)
    notes = pg.load_mark_notes(base / "_내부")
    assert "가상한빛" not in (notes.get("2026-11") or {})
    assert "대조표 다름 2줄" in pg.mark_note(notes, pg.load_marks(base / "_내부"), "2026-11", "가상푸른")
