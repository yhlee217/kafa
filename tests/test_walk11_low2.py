"""전체 시스템 열한 번째 써 보기 — 낮음(메시지 · 문구) 서버 쪽 고침(2026-12-27). 합성 값만."""
import base64

import openpyxl
import pytest

from kafa.screen import actions as a
from kafa.screen.server import run_prepare
from tests.test_walk10_mid import _ctx, _todo, _xlsx


def test_walk11_low2_schedule_phrases_share_one_shape():
    """일정 · 예약 알림이 '날짜 시각 · 수임처 · 내용' 한 꼴 — '세무서 방문(서류 지참)(가나상사)'처럼 괄호가 겹쳤다."""
    from kafa.schedule import event_phrase, run_phrase
    ev = event_phrase({"date": "2026-12-01", "title": "세무서 방문(서류 지참)", "client": "가상상사"})
    assert ev.endswith("가상상사 · 세무서 방문(서류 지참)") and "(가상상사)" not in ev
    assert event_phrase({"date": "2026-12-01", "time": "15:00", "title": "가상상사 방문", "client": "가상상사"}).endswith("15:00 · 가상상사 방문")
    run = run_phrase({"kind": "prepare", "clients": ["가상상사"], "when": {"repeat": "once", "date": "2026-12-28", "time": "09:00"}})
    assert run.endswith("09:00 · 한 번 · 가상상사 처리하기")


def test_walk11_low2_calendar_names_are_one_word():
    """부가세 신고 이름이 홈 · 일정 · 달력에서 '부가세 2기 확정신고' 한 말."""
    import yaml
    from pathlib import Path
    text = Path("config/calendar.yaml").read_text(encoding="utf-8")
    joined = " ".join(str(x.get("name") or "") for x in yaml.safe_load(text)["deadlines"])
    assert "부가세 2기 확정신고" in joined and "부가가치세 확정신고(2기)" not in joined


def test_walk11_low2_rrn_wrong_length_shows_even_masked():
    """주민등록번호 '12345'가 가린 채 '******'로만 보였다 — 13자리가 아니면 가린 값 뒤에 알린다."""
    from kafa.client_info import masked
    assert "13자리가 아님" in masked({"ceo_rrn": "12345"})["ceo_rrn"]
    ok = masked({"ceo_rrn": "900101-1234567"})["ceo_rrn"]
    assert ok == "900101-1******"


def test_walk11_low2_meal_account_error_names_the_field_and_next_step(tmp_path):
    """처리 기준 오류 — '계정 코드표'가 아니라 계정표, 할 일까지. 화면이 '식대 계정:' 머리로 칸 밑에 보인다."""
    ctx, _ = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {"client_type": "corporate"}, new=True)
    with pytest.raises(a.ActionError) as e:
        a.client_save(ctx, "가상상사", {"meal_account": "아무계정"})
    msg = str(e.value)
    assert msg.startswith("식대 계정: '아무계정'은 계정표에 없습니다") and "[계정 추가]" in msg and "코드표" not in msg


def test_walk11_low2_save_upload_says_what_to_put(tmp_path):
    """txt 파일 — '넣을 수 없는 파일입니다 — 위하고에서 받은 신용카드 엑셀(.xlsx)을 넣어 주세요.' 카드사 모양일 때만 개인카드 안내."""
    ctx, _ = _ctx(tmp_path)
    with pytest.raises(a.ActionError) as e:
        a.save_upload(ctx, "가상상사", "메모.txt", base64.b64encode(b"x").decode())
    assert str(e.value) == "넣을 수 없는 파일입니다 — 위하고에서 받은 신용카드 엑셀(.xlsx)을 넣어 주세요."
    with pytest.raises(a.ActionError) as e:
        a.save_upload(ctx, "가상상사", "이용내역.pdf", base64.b64encode(b"x").decode())
    assert "개인카드 넣기" in str(e.value)


def test_walk11_low2_profile_text_reads_plainly(tmp_path):
    """구분 칸 — '개인 · 직원 모름 — 있는 것으로 처리' → '개인사업자 · 직원 여부 모름(있는 것으로 봄)'."""
    ctx, _ = _ctx(tmp_path)
    a.client_save(ctx, "가상가게", {"client_type": "individual"}, new=True)
    got = {c["name"]: c for c in a.clients_overview(ctx)}["가상가게"]
    assert got["profile"] == "개인사업자 · 직원 여부 모름(있는 것으로 봄)"


def test_walk11_low2_blank_answers_are_reported(tmp_path):
    """한 칸이 빈 답 엑셀 — 답을 넣은 건만 말하고 빈 건은 말하지 않았다. 빈 건을 날짜 · 앱 · 금액으로 돌려준다."""
    from tests.test_pg_ask import _answered_file, _base
    b, ctx = _base(tmp_path)
    name, data = _answered_file(b, ctx, fill={"네이버페이": ("합성마트", "사무용품")})
    r = a.pg_answers_import(ctx, name, data)
    assert r["filled"] == 1
    assert r["blank"] and all("원" in x for x in r["blank"]) and any("8,800원" in x for x in r["blank"])


def test_walk11_low2_pg_file_remove_gives_trash_id(tmp_path):
    """파일로 한꺼번에 — '지웠습니다'가 아니라 휴지통으로 옮겼다고, [되돌리기]가 바로 되살릴 자리를 준다."""
    from tests.test_app import _xlsx_bytes
    from tests.test_desk import _todo as _todo1
    ctx, base = _ctx(tmp_path)
    a.pg_file_load(ctx, "11월.xlsx", base64.b64encode(_xlsx_bytes(tmp_path, [_todo1(vendor="토스페이먼츠")])).decode(), "가상상사")
    r = a.pg_file_remove(ctx)
    assert r["trash_id"] and (base / "_내부" / "휴지통" / r["trash_id"]).exists()
    a.trash_restore(ctx, r["trash_id"])
    assert a.pg_file_state(ctx)["file"] == "11월.xlsx"


def test_walk11_low2_basics_unknown_file_message(tmp_path):
    """기초정보 — '무엇인지 알아보지 못했습니다(… 중 아님)' → 위하고 엑셀이 아닌 것 같다 · 무엇을 확인할지."""
    from kafa.client_basics import import_files
    p = tmp_path / "엉뚱한표.xlsx"
    wb = openpyxl.Workbook()
    wb.active.append(["가", "나", "다"])
    wb.active.append([1, 2, 3])
    wb.save(p)
    rep = import_files("가상상사", [("엉뚱한표.xlsx", p)])
    err = " ".join(str(x.get("error") or "") for x in rep)
    assert err.startswith("이 파일은 위하고 거래처등록(일반 · 금융 · 카드)") and "위하고에서 내려받은 파일인지 확인해 주세요" in err


def test_walk11_low2_prepare_reports_per_client_and_personal_rows(tmp_path):
    """처리 결과 — 수임처마다 새 파일 수 · 넣은 대표자 개인카드 건수(말하지 않았다)."""
    ctx, base = _ctx(tmp_path)
    _xlsx(base / "1_받은자료" / "가상상사" / "11월.xlsx", [_todo("가상인쇄", "222-22-22227", "11-03", 55000)])
    _xlsx(base / "1_받은자료" / "나무상회" / "11월.xlsx", [_todo("가상문구", "222-22-22227", "11-04", 33000)])
    run_prepare(ctx)
    _xlsx(base / "1_받은자료" / "가상상사" / "개인카드_11월.xlsx",
          [_todo("가상식당", "222-22-22227", "11-08", 22000), _todo("가상주유", "222-22-22227", "11-09", 44000)])
    r = run_prepare(ctx)
    assert r["new_by_client"] == {"가상상사": 1}
    assert r["personal_rows"] == 2
