"""전체 시스템 아홉 번째 써 보기 — 낮음(문구 · 메시지) 고침(2026-12-27). 합성 값만."""
from datetime import date

import pytest

from kafa.desk import Paths
from kafa.screen import actions as a
from kafa.screen.server import Ctx


def _ctx(tmp_path):
    base = tmp_path / "kafa"
    Paths(base).ensure()
    return Ctx(base=base)


def test_moved_deadline_keeps_the_original_day():
    """주말 · 공휴일로 미룬 기한은 원래 날도 준다 — 화면이 '1월 10일이 토요일이라 12일로 미뤘습니다'로 적는다."""
    from kafa import progress as pg
    items = pg.upcoming(date(2026, 1, 2), days=30)
    moved = [x for x in items if x["moved"]]
    assert moved and all(x["was"] < x["date"] for x in moved)
    assert all(x["was"] == x["date"] for x in items if not x["moved"])


def test_withholding_note_reads_as_plain_sentences():
    from kafa import progress as pg
    w = next(x for x in pg.upcoming(date(2026, 1, 2), days=30) if x["name"].startswith("원천세"))
    assert "반기로 내는 수임처는 1월에 7~12월분" in w["note"]


def test_person_role_is_not_doubled_in_masked_note():
    """'김가나 대표가' → '(대표) 대표가'로 겹치지 않는다(가린 지시)."""
    from kafa.recommend.host_picks import clean_note_report
    sent, _ = clean_note_report("가상길동 대표가 산 커피는 접대비", "가상상사", people={"가상길동": "(대표)"})
    assert "(대표) 대표" not in sent and "(대표)" in sent


def test_empty_ai_key_says_what_to_do(tmp_path, monkeypatch):
    from kafa.recommend import claude_auto
    monkeypatch.setenv("HOME", str(tmp_path))
    with pytest.raises(claude_auto.ClaudeKeyError, match="AI 키를 붙여넣어 주세요"):
        claude_auto.save_key("   ")


def test_empty_client_name_asks_for_a_name(tmp_path):
    ctx = _ctx(tmp_path)
    with pytest.raises(a.ActionError, match="수임처 이름을 적어 주세요"):
        a.client_save(ctx, "  ", {}, new=True)


def test_vat_cycle_auto_says_why(tmp_path):
    ctx = _ctx(tmp_path)
    assert a._vat_cycle_now({"client_type": "individual"}, ctx).endswith("(개인이라 자동)")


def test_app_order_rows_are_counted_in_file_lookup():
    """파일로 한꺼번에 — 간편결제 건은 앱 이름별로 센다('조회할 건 0건'만 나왔다)."""
    from kafa.lookup.pg_file import FileRow, app_orders
    rows = [FileRow(1, "2026-11-08", 39000, "네이버페이"), FileRow(2, "2026-11-10", 27500, "쿠팡페이"),
            FileRow(3, "2026-11-11", 12000, "쿠팡"), FileRow(4, "2026-11-12", -12000, "쿠팡"),
            FileRow(5, "2026-11-13", 5000, "가상문구")]
    got = app_orders(rows)
    assert got.get("쿠팡") == 1 and sum(got.values()) == 2               # 같은 달 같은 금액 환불로 취소된 11일 쿠팡 결제는 빼고(반박 검토 뒤)


def test_put_into_marked_month_is_reported(tmp_path, monkeypatch):
    """이미 '위하고에 올림'으로 표시한 달에 파일을 넣으면 넣을 때 그 달을 알려 준다."""
    from kafa import progress as pg
    ctx = _ctx(tmp_path)
    paths = a._paths(ctx)
    pg.set_mark(paths.internal, "2026-11", "가상상사", True)
    assert a._marked_months(paths, "가상상사", {"2026-11": 3, "2026-12": 1}) == ["2026-11"]
    assert a._marked_months(paths, "가상다른곳", {"2026-11": 3}) == []


def test_archived_originals_are_counted_for_lists(tmp_path):
    ctx = _ctx(tmp_path)
    paths = a._paths(ctx)
    d = paths.internal / "_archive" / "가상상사"
    d.mkdir(parents=True)
    (d / "11월.xlsx").write_bytes(b"x")
    (d / "~$11월.xlsx").write_bytes(b"x")
    assert a._archived_count(paths, "가상상사") == 1
    assert a._archived_count(paths, "가상없음") == 0

