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
    assert s(uploads=1, waiting=1) == "received"                         # 업로드본 뒤에 새 파일 — 처리하기가 먼저(세 번째 써 보기)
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
    ci.save("다온인쇄", {"engaged": "해지", "terminated_on": "2025-12-31"})
    assert [c["client"] for c in a.progress(Ctx(base=base))["clients"]] == ["가나상사"]
    # 해지 일자가 없으면 올해 말까지 보드에 남긴다(열한 번째 써 보기 높음 — 예전에는 뺐다)
    ci.save("다온인쇄", {"engaged": "해지"})
    assert "다온인쇄" in [c["client"] for c in a.progress(Ctx(base=base))["clients"]]


class _Dec6(date):
    @classmethod
    def today(cls):
        return cls(2026, 12, 6)


def test_next_vat_by_cycle():
    d = date(2026, 12, 6)
    q = pg.next_vat("분기", d)
    assert (q["name"], q["due"], q["months"]) == ("부가세 2기 확정신고", "2027-01-25", ["2026-10", "2026-11", "2026-12"])
    h = pg.next_vat("반기", d)
    assert h["due"] == "2027-01-25" and h["months"][0] == "2026-07" and len(h["months"]) == 6
    assert len(pg.next_vat("연", d)["months"]) == 12
    nxt = pg.next_vat("분기", date(2027, 1, 26))
    assert (nxt["due"], nxt["months"][0]) == ("2027-04-26", "2027-01")              # 4/25 일요일 → 월요일


def test_vat_cycle_default_and_override():
    assert pg.vat_cycle({"client_type": "corporate"}) == ("분기", True)
    assert pg.vat_cycle({"client_type": "individual"}) == ("반기", True)
    assert pg.vat_cycle({"client_type": "corporate", "vat_cycle": "반기"}) == ("반기", False)   # 소규모 법인
    assert pg.vat_cycle({"vat_cycle": "이상한"}) == ("반기", True)


def test_progress_shows_months_toward_the_next_vat_filing(tmp_path, monkeypatch):
    from kafa.desk import finish, prepare
    monkeypatch.setattr(pg, "date", _Dec6)
    base = tmp_path / "kafa"
    MAKE_DEMO(base)
    ctx = Ctx(base=base)
    a.client_save(ctx, "가나상사", {"client_type": "corporate"})                  # 법인 → 분기(10~12월)
    prepare(base)
    finish(base)
    a.progress_mark(ctx, "가나상사", "2026-11", True)
    d = a.progress(ctx)
    v = {c["client"]: c["vat"] for c in d["clients"]}
    assert [(m["period"], m["state"]) for m in v["가나상사"]["months"]] == [
        ("2026-10", "skip"), ("2026-11", "done"), ("2026-12", "future")]          # kafa 첫 기록(11월)보다 앞선 달은 '확인 안 함'(전체 써 보기)
    assert v["다온인쇄"]["cycle"] == "반기" and {k: v["다온인쇄"]["months"][4][k] for k in ("period", "state")} == {"period": "2026-11", "state": "doing"}
    assert {m["state"] for m in v["다온인쇄"]["months"][:4]} == {"skip"}
    (g,) = d["vat"]
    assert (g["due"], g["clients"], g["unfinished"], g["future"]) == ("2027-01-25", 2, 1, 2)   # 다온인쇄 11월만 덜 끝남
    a.progress_mark(ctx, "가나상사", "2026-10", True)                              # 10월분을 끝으로 표시하면 '끝'
    d = a.progress(ctx)
    assert {c["client"]: c["vat"] for c in d["clients"]}["가나상사"]["months"][0]["state"] == "done"


def test_client_vat_cycle_is_saved_and_checked(tmp_path):
    base = tmp_path / "kafa"
    MAKE_DEMO(base)
    ctx = Ctx(base=base)
    assert "자동" in a.client_detail(ctx, "가나상사")["vat_cycle_now"]
    a.client_save(ctx, "가나상사", {"vat_cycle": "연"})
    d = a.client_detail(ctx, "가나상사")
    assert d["vat_cycle"] == "연" and d["vat_cycle_now"] == "연"
    with pytest.raises(a.ActionError):
        a.client_save(ctx, "가나상사", {"vat_cycle": "월"})
    a.client_save(ctx, "가나상사", {"vat_cycle": ""})
    assert a.client_detail(ctx, "가나상사")["vat_cycle"] == ""


def test_month_deadlines_for_the_calendar(tmp_path):
    """달력 보기 — 그 달 기한 전부(지난 날 포함), 주말이면 다음 날로 미룬 날."""
    from datetime import date

    from kafa.progress import month_deadlines
    (tmp_path / "calendar.yaml").write_text(
        "deadlines:\n  - {name: 원천세, monthly: 10}\n  - {name: 부가세 2기, yearly: '01-25'}\n"
        "holidays: ['2027-01-11']\n", encoding="utf-8")
    jan = month_deadlines(2027, 1, date(2026, 12, 14), config_dir=str(tmp_path))
    assert [(x["name"], x["date"], x["moved"]) for x in jan] == [
        ("원천세", "2027-01-12", True),                 # 1/10 일요일 → 1/11 공휴일 → 1/12
        ("부가세 2기", "2027-01-25", False)]
    assert jan[1]["days"] == 42
    dec = month_deadlines(2026, 12, date(2026, 12, 14), config_dir=str(tmp_path))
    assert dec[0]["date"] == "2026-12-10" and dec[0]["days"] < 0   # 지난 기한도 보인다


def test_holidays_with_names_move_deadlines_and_show_on_the_calendar(tmp_path):
    from datetime import date

    from kafa.progress import month_deadlines, month_holidays
    (tmp_path / "calendar.yaml").write_text(
        "deadlines:\n  - {name: 원천세, monthly: 10}\n"
        "holidays:\n  - {date: '2027-10-11', name: 대체공휴일(한글날)}\n  - '2027-05-03'\n  - {date: 잘못, name: x}\n",
        encoding="utf-8")
    oct_ = month_deadlines(2027, 10, date(2026, 12, 14), config_dir=str(tmp_path))
    assert oct_[0]["date"] == "2027-10-12" and oct_[0]["moved"]          # 10/10 일 → 10/11 대체공휴일 → 10/12
    days, known = month_holidays(2027, 10, config_dir=str(tmp_path))
    assert days == [{"date": "2027-10-11", "name": "대체공휴일(한글날)"}] and known
    assert month_holidays(2027, 5, config_dir=str(tmp_path))[0] == [{"date": "2027-05-03", "name": "공휴일"}]
    assert month_holidays(2028, 1, config_dir=str(tmp_path)) == ([], False)


def test_default_calendar_has_next_years_holidays():
    from kafa.progress import month_holidays
    days, known = month_holidays(2027, 2)
    assert known and "2027-02-09" in {d["date"] for d in days}          # 설날 대체공휴일
