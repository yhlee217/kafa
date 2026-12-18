"""자동화 창(Playwright 로 연 Edge) 기본 끔 — 2026-12-17 사용자: "기본적으로 자동화 edge로 열지 않게끔 하자 모든 작업을"."""
import pytest

from kafa import browser_mode
from kafa.desk import Paths
from kafa.screen import actions as a
from kafa.screen.server import Ctx


@pytest.fixture
def off(monkeypatch):
    monkeypatch.delenv("KAFA_AUTOMATION", raising=False)        # conftest 가 켜 둔 것을 지우면 기본(끔)


def _ctx(tmp_path):
    base = tmp_path / "kafa"
    Paths(base).ensure()
    return Ctx(base=base)


def test_default_is_off_and_the_setting_file_turns_it_on(off):
    assert browser_mode.automation_on() is False
    assert browser_mode.set_automation(True) is True and browser_mode.settings_path().exists()
    assert browser_mode.set_automation(False) is False and not browser_mode.settings_path().exists()   # 기본이 끔 — 파일을 지운다


def test_env_overrides_the_file(monkeypatch, off):
    browser_mode.set_automation(True)
    monkeypatch.setenv("KAFA_AUTOMATION", "0")
    assert browser_mode.automation_on() is False
    monkeypatch.setenv("KAFA_AUTOMATION", "1")
    browser_mode.set_automation(False)
    assert browser_mode.automation_on() is True


def test_both_doors_refuse_to_open_an_automation_window(off, monkeypatch):
    """두 문(위하고 창 · 대행사 조회 창) — 꺼져 있으면 Playwright 를 부르지도 않는다."""
    import sys
    monkeypatch.setitem(sys.modules, "playwright", None)          # 불리면 ImportError 로 드러난다
    monkeypatch.setitem(sys.modules, "playwright.sync_api", None)
    from kafa.fetch.session import browser_page
    from kafa.lookup.pg_auto import BrowserSession
    with pytest.raises(browser_mode.AutomationOff, match="위하고 창: 자동화 창은 꺼 두었습니다"):
        with browser_page(profile_dir="unused"):
            pass
    with pytest.raises(browser_mode.AutomationOff, match="대행사 조회 창"):
        BrowserSession().__enter__()
    monkeypatch.delitem(sys.modules, "playwright")                 # WehagoSession 은 도구가 깔렸는지 먼저 본다
    monkeypatch.setitem(sys.modules, "playwright", type(sys)("playwright"))
    from kafa.collect import WehagoSession
    with pytest.raises(browser_mode.AutomationOff):                # 위하고 자동 받기 · 'W 위하고' · 기록이 쓰는 창
        WehagoSession().__enter__()


def test_screen_opens_wehago_in_the_normal_browser_and_blocks_automation_jobs(tmp_path, off):
    ctx = _ctx(tmp_path)
    opened = []
    ctx.opener = opened.append
    r = a.wehago_open(ctx)
    assert r["browser"] is True and opened == ["https://www.wehago.com/#/main"] and ctx.wehago is None   # 자동화 창은 만들지도 않음
    for call in (lambda: a.collect_start(ctx), lambda: a.collect_record(ctx, "가상상사"),
                 lambda: a.pg_start(ctx), lambda: a.pg_file_start(ctx),
                 lambda: a.pg_one_start(ctx, "toss", "2026-11-01", 1000)):
        with pytest.raises(a.ActionError, match="자동화 창은 꺼 두었습니다"):
            call()
    st = a.collect_state(ctx)
    assert st["ready"] is False and st["automation"] is False
    assert a.overview(ctx)["automation"] is False
    assert a.pg_one_state(ctx)["automation"] is False


def test_settings_switch(tmp_path, off):
    ctx = _ctx(tmp_path)
    assert a.browser_mode(ctx) == {"automation": False, "forced": False, "env": "KAFA_AUTOMATION"}
    assert a.browser_mode_set(ctx, True)["automation"] is True
    assert a.collect_state(ctx)["automation"] is True
    assert a.browser_mode_set(ctx, False)["automation"] is False


@pytest.mark.parametrize("mod", ["kafa.fetch.cli", "kafa.lookup.cli", "kafa.collect"])
def test_command_line_tools_end_with_one_line(mod, monkeypatch, capsys, off):
    """kafa-fetch(kafa-run 의 수집 단계) · kafa-lookup · python -m kafa.collect — 꺼져 있으면 오류 덩어리 대신 까닭 한 줄과 종료코드 2."""
    import importlib
    m = importlib.import_module(mod)

    def boom(*_a, **_k):
        browser_mode.require("위하고 창")
    monkeypatch.setattr(m, "_main", boom)
    assert m.main([]) == 2
    assert "자동화 창은 꺼 두었습니다" in capsys.readouterr().out


def test_broken_setting_file_falls_back_to_off(off):
    p = browser_mode.settings_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("automation_window: [true", encoding="utf-8")
    assert browser_mode.automation_on() is False


def test_scheduled_collect_is_skipped_not_left_waiting(tmp_path, off):
    """예약 '위하고 자동 받기' — 꺼져 있으면 기다림 · 7일 뒤 '프로그램이 꺼져 있어'가 아니라 이번 차례를 넘기고 까닭을 남긴다."""
    from datetime import datetime

    from kafa import schedule
    from kafa.screen import scheduler
    ctx = _ctx(tmp_path)
    ctx.last_ping = __import__("time").time()                    # 화면이 켜져 있어도
    i = a._paths(ctx).internal
    schedule.add_run(i, kind="collect", when={"repeat": "monthly", "day": 16, "time": "09:00"}, now=datetime(2026, 12, 1))
    done = scheduler.tick(ctx, datetime(2026, 12, 16, 9, 1))
    run = schedule.load(i)["runs"][0]
    assert done and "자동화 창 꺼짐" in done[0]
    assert run["pending"] == "" and run["last_due"] == "2026-12-16 09:00" and "자동화 창을 꺼 두어" in run["last_result"]
    assert scheduler.tick(ctx, datetime(2026, 12, 16, 9, 2)) == []


def test_kafa_run_skips_collecting_and_still_processes(tmp_path, monkeypatch, off):
    from kafa import clients_cli, run_cli
    from kafa.fetch import cli as fetch_cli
    from kafa.pipeline import cli as pipeline_cli
    calls = []
    monkeypatch.setattr(run_cli, "SETTINGS", tmp_path / "run.json")
    monkeypatch.setattr(fetch_cli, "main", lambda argv: calls.append("fetch") or 0)
    monkeypatch.setattr(clients_cli, "main", lambda argv: calls.append("clients") or 0)
    monkeypatch.setattr(pipeline_cli, "main", lambda argv: calls.append("pipeline") or 0)
    master = tmp_path / "master.xlsx"
    master.write_text("x", encoding="utf-8")
    assert run_cli.main(["--master", str(master), "--inbox", str(tmp_path / "in"), "--out", str(tmp_path / "out"), "--no-ask"]) == 0
    assert calls == ["clients", "pipeline"]                            # 수집만 건너뛴다


def test_lookup_try_refuses_before_asking_the_card_number(off):
    import argparse

    from kafa.lookup import pg_try
    asked = []
    args = argparse.Namespace(site="토스페이먼츠", date="2026-11-01", amount="12000", client="", config_dir=None, base=None,
                              number=None, approval="")
    with pytest.raises(browser_mode.AutomationOff):
        pg_try.main_try(args, ask_secret=lambda *_a: asked.append(1) or "")
    assert asked == []
