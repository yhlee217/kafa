"""전체 시스템 두 번째 써 보기 — 낮음(2026-12-23). 서버 쪽 고친 것만, 합성 값만."""
import base64

import pytest

from kafa import client_info as ci
from kafa.desk import Paths
from kafa.lookup.ask import _kr_period
from kafa.screen import actions as a
from kafa.screen.server import Ctx


def _ctx(tmp_path):
    base = tmp_path / "kafa"
    Paths(base).ensure()
    return Ctx(base=base), base


def test_phone_takes_digits_and_dashes_only():
    v, warn = ci.clean({"tel": "abc", "mobile": "010-1234-5678", "fax": "(02) 123-4567"})
    assert "tel" not in v and v["mobile"] == "010-1234-5678" and v["fax"] == "(02) 123-4567"
    assert len(warn) == 1 and "숫자가 없습니다" in warn[0]
    # 점 · 내선이 있는 번호는 버리지 않고 알리기만 — 되살리기 · 합치기 · 가져오기에서 사라지지 않게(검토 후속)
    v, warn = ci.clean({"tel": "02.123.4567", "mobile": "02-123-4567 내선 3"})
    assert v["tel"] == "02.123.4567" and v["mobile"] == "02-123-4567 내선 3" and len(warn) == 2


def test_rejected_answer_file_is_not_kept(tmp_path):
    """자료요청서가 아닌 엑셀은 받은답 폴더에 남기지 않는다(개인정보가 든 다른 파일일 수 있다)."""
    import openpyxl
    ctx, base = _ctx(tmp_path)
    p = tmp_path / "다른엑셀.xlsx"
    wb = openpyxl.Workbook()
    wb.active.append(["이름", "금액"])
    wb.save(p)
    with pytest.raises(a.ActionError, match="자료요청서"):
        a.pg_answers_import(ctx, p.name, base64.b64encode(p.read_bytes()).decode())
    left = [f for f in base.rglob("*") if f.is_file() and "다른엑셀" in f.name]
    assert left == []


def test_upload_bundle_is_one_trash_row_and_restores_together(tmp_path):
    ctx, base = _ctx(tmp_path)
    up = base / "4_업로드본" / "가상상사" / "2026-11"
    up.mkdir(parents=True)
    for name in ("가상상사_upload.xls", "가상상사_upload_review.csv", "가상상사_upload_review.txt"):
        (up / name).write_bytes(b"x")
    a.remove_upload(ctx, "가상상사", "2026-11", "가상상사_upload.xls")
    rows = [x for x in a.trash_list(ctx)["items"] if x["kind"] == "업로드본"]
    assert len(rows) == 1 and rows[0]["name"] == "가상상사_upload.xls" and rows[0]["together"] == 2
    r = a.trash_restore(ctx, rows[0]["id"])
    assert "함께 지운 2개" in r["what"]
    assert sorted(f.name for f in up.iterdir()) == ["가상상사_upload.xls", "가상상사_upload_review.csv", "가상상사_upload_review.txt"]
    assert not [x for x in a.trash_list(ctx)["items"] if x["kind"] == "업로드본"]


def test_survey_preview_words():
    assert a._ordinal(4) == "넷째" and a._ordinal(25) == "25번째"
    got = a._survey_diff({"client_type": "individual", "has_employees": True}, {"client_type": "corporate", "has_employees": False})
    assert got == "개인→법인 · 직원 있음→없음"


def test_request_period_reads_as_days():
    assert _kr_period("2026-11-08 ~ 2026-11-08") == "11월 8일(일)"
    assert _kr_period("2026-11-08 ~ 2026-11-20") == "11월 8일(일) ~ 11월 20일(금)"


def test_approval_number_needs_digits(tmp_path, monkeypatch):
    from kafa.screen import server
    ctx, _ = _ctx(tmp_path)
    monkeypatch.setattr(server, "sheet_state", lambda c: {"rows": [{"key": "f#1", "date": "2026-11-02", "total": "1000"}]})
    with pytest.raises(a.ActionError, match="숫자"):
        a.pg_approval_save(ctx, "f#1", "12ab")


def test_assistant_alias_comes_back_with_the_client(tmp_path):
    """업무 비서가 기억한 이름은 수임처 삭제 때 휴지통 묶음에 함께 — 되살리면 돌아온다."""
    from kafa import assistant
    ctx, _ = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {"client_type": "corporate"}, new=True)
    assistant.save_alias("가상", "가상상사")
    a.remove_client(ctx, "가상상사")
    assert "가상" not in assistant.load_aliases()
    it = next(x for x in a.trash_list(ctx)["items"] if x["kind"] == "수임처")
    r = a.trash_restore(ctx, it["id"])
    assert assistant.load_aliases().get("가상") == "가상상사"
    assert "기억한 이름" in str(r)                          # 곳마다 같은 말로 '기억한 이름'(열 번째 써 보기 낮음)


def test_withdrawal_and_suspense_can_be_chosen_but_not_recommended():
    """업무무관 건 — 담당자가 인출금(338) · 가수금(257)을 고를 수 있다(전체 써 보기 세 번째 높음: 저장이 거절돼 빈 계정으로 올라갔다).
    추천 후보에는 넣지 않는다(인출금 추천은 미정 — docs/domain_notes.md)."""
    from kafa.desk import _names
    from kafa.recommend.host_picks import account_names
    names = _names(None)
    assert names.get(338) == "인출금" and names.get(257) == "가수금"
    assert 338 not in account_names(None) and 257 not in account_names(None)
