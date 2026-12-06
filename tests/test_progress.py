"""이번 달 진행표 · 다가오는 신고 — 합성 데이터만."""
import runpy
from datetime import date
from pathlib import Path

import pytest

from kafa import progress as pg
from kafa.screen import actions as a
from kafa.screen.server import Ctx

ROOT = Path(__file__).resolve().parents[1]
MAKE_DEMO = runpy.run_path(str(ROOT / "tools" / "make_demo.py"))["make_demo"]


def _cal(tmp_path, body):
    cfg = tmp_path / "config"
    cfg.mkdir()
    (cfg / "calendar.yaml").write_text(body, encoding="utf-8")
    return str(cfg)


def test_deadline_on_a_weekend_or_holiday_moves_to_the_next_day(tmp_path):
    cfg = _cal(tmp_path, """
show_days: 40
deadlines:
  - {name: 원천세, monthly: 10}
  - {name: 부가세 2기 확정, yearly: "01-25"}
holidays: ["2027-01-25"]
""")
    got = pg.upcoming(date(2026, 12, 6), config_dir=cfg)
    assert [(x["name"], x["date"], x["moved"]) for x in got] == [
        ("원천세", "2026-12-10", False), ("원천세", "2027-01-11", True)]          # 1/10 은 일요일 → 월요일
    got = pg.upcoming(date(2027, 1, 20), config_dir=cfg)
    assert ("부가세 2기 확정", "2027-01-26", True) in [(x["name"], x["date"], x["moved"]) for x in got]   # 공휴일 → 다음 날
    assert pg.upcoming(date(2026, 12, 11), days=5, config_dir=cfg) == []


def test_default_calendar_is_readable():
    got = pg.upcoming(date(2026, 12, 6))
    assert got and got[0]["name"].startswith("원천세") and all(x["days"] >= 0 for x in got)


def test_stage_follows_the_furthest_step():
    s = lambda **kw: pg.stage_of(**{**dict(waiting=0, sheet_rows=0, sheet_pick=0, uploads=0, processed=0, marked=""), **kw})[0]
    assert s() == "none" and s(waiting=1) == "received" and s(waiting=1, sheet_rows=3) == "review"
    assert s(uploads=1) == "upload" and s(uploads=1, marked="2026-12-06 10:00") == "done"
    assert pg.default_period(date(2026, 1, 15)) == "2025-12"


def test_progress_through_the_month(tmp_path):
    from kafa.desk import finish, prepare
    base = tmp_path / "kafa"
    MAKE_DEMO(base)
    ctx = Ctx(base=base)
    period = "2026-11"                                                    # 가짜 자료의 달
    stages = lambda: {c["client"]: c["stage"] for c in a.progress(ctx, period)["clients"]}
    a.progress(ctx, period)
    prepare(base)
    assert set(stages().values()) == {"review"}
    finish(base)
    assert set(stages().values()) == {"upload"}
    a.progress_mark(ctx, "가나상사", period, True)
    assert stages() == {"가나상사": "done", "다온인쇄": "upload"}
    assert a.progress(ctx, period)["clients"][-1]["client"] == "가나상사"   # 끝난 곳은 아래로
    a.progress_mark(ctx, "가나상사", period, False)
    assert stages()["가나상사"] == "upload"
    assert {c["stage"] for c in a.progress(ctx, "2026-10")["clients"]} == {"none"}   # 다른 달
    with pytest.raises(a.ActionError):
        a.progress_mark(ctx, "", period, True)


def test_terminated_clients_are_left_out(tmp_path):
    from kafa import client_info as ci
    base = tmp_path / "kafa"
    MAKE_DEMO(base)
    ci.save("다온인쇄", {"engaged": "해지"})
    assert [c["client"] for c in a.progress(Ctx(base=base))["clients"]] == ["가나상사"]
