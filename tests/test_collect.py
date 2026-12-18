"""위하고 자동 받기(kafa/collect.py · kafa/fetch/flow.py) — 가짜 위하고 창으로. 합성 값만."""
import base64  # noqa: F401
import re
import threading
import time

import openpyxl
import pytest

from kafa import collect
from kafa.desk import Paths
from kafa.fetch import flow
from kafa.lookup import cards
from kafa.screen import actions as a
from kafa.screen.server import Ctx

CARD = "9410123456781111"


def _card_xlsx(path):
    wb = openpyxl.Workbook()
    for r in (["코드", "카드번호", "카드사", "구분"], ["99601", CARD, "가상카드", "체크"]):
        wb.active.append(r)
    wb.save(path)


class El:
    def __init__(self, page, key):
        self.page, self.key = page, key

    def is_visible(self):
        return True

    def click(self):
        self.page.clicks.append(self.key)
        name = self.page.downloads_on.get(self.key)
        if name:
            self.page.last_download = Download(name)

    def inner_text(self):
        return ""


class Download:
    def __init__(self, name):
        self.suggested_filename = name

    def save_as(self, path):
        _card_xlsx(path)


class Expect:
    def __init__(self, page):
        self.page = page

    def __enter__(self):
        self.page.last_download = None
        return self

    def __exit__(self, *exc):
        return False

    @property
    def value(self):
        return self.page.last_download


class Context:
    def __init__(self, page):
        self.pages = [page]


class FakeWehago:
    """로그인 전 → (login_after 번 살펴본 뒤) 수임처 목록. 수임처를 열면 제목이 그 수임처가 된다."""

    def __init__(self, login_after=1, texts=("거래처등록", "카드", "엑셀변환"), downloads_on=None):
        self.url = "https://www.wehago.com/#/main"
        self.context = Context(self)
        self.frames = [self]
        self.looks = 0
        self.login_after = login_after
        self.texts = set(texts)
        self.downloads_on = dict(downloads_on or {"엑셀변환": "거래처등록_카드.xlsx"})
        self.clicks, self.opened = [], []
        self.current = ""
        self.last_download = None

    def is_closed(self):
        return False

    def goto(self, url, **_kw):
        self.url = url if url != "about:blank" else self.url

    def fill(self, *_a, **_kw):
        pass

    def title(self):
        return f"회계 - {self.current}"

    def query_selector(self, sel):
        if 'placeholder*="회사명"' in sel:
            self.looks += 1
            return El(self, "search") if self.looks > self.login_after else None
        if not self.current:
            return None
        m = re.search(r':text-is\("([^"]+)"\)', sel)
        if m and m.group(1) in self.texts:
            return El(self, m.group(1))
        return None

    def evaluate(self, js, arg=None):
        if isinstance(arg, list) and len(arg) == 3:              # 수임처 행의 '회계' 버튼
            self.current = arg[1]
            self.opened.append(tuple(arg[:2]))
            return "ok"
        return None

    def expect_download(self, **_kw):
        return Expect(self)

    def wait_for_timeout(self, *_a):
        pass


class Session:
    def __init__(self, page):
        self.page = page

    def __call__(self):
        return self

    def __enter__(self):
        return self.page

    def __exit__(self, *exc):
        return False


STEPS = [{"tag": "a", "text": "거래처등록", "attrs": {}, "path": "", "download": False},
         {"tag": "li", "text": "카드", "attrs": {}, "path": "", "download": False},
         {"tag": "button", "text": "엑셀변환", "attrs": {}, "path": "", "download": True}]


def test_selectors_skip_dynamic_ids_and_masked_text():
    s = flow.selectors({"tag": "button", "text": "엑셀변환", "attrs": {"id": "btnExcel"}, "path": "div#grid12345 > button"})
    assert s[0] == "#btnExcel" and 'button:text-is("엑셀변환")' in s and not any("12345" in x for x in s)
    st = flow.clean_step({"type": "click", "tag": "a", "text": "(주)가상상사", "attrs": 'id="x" title="(주)가상상사"', "path": "a#x"})
    assert st["text"] == "" and "title" not in st["attrs"]                 # 회사명은 남기지 않는다
    assert flow.clean_step({"type": "change", "tag": "input", "value": "가상상사"}) is None   # 입력값은 남기지 않는다
    assert flow.trim([{"download": False}, {"download": True}, {"download": False}]) == [{"download": False}, {"download": True}]


def test_replay_clicks_in_order_and_saves_downloads(tmp_path):
    pg = FakeWehago()
    pg.current = "가상상사"
    files = flow.replay(pg, STEPS, tmp_path / "out", sleep=lambda _s: None, gap=0)
    assert pg.clicks == ["거래처등록", "카드", "엑셀변환"] and [f.name for f in files] == ["01_거래처등록_카드.xlsx"]
    pg2 = FakeWehago(texts=("거래처등록",))
    pg2.current = "가상상사"
    with pytest.raises(flow.ReplayFailed, match="2번째 단계"):
        flow.replay(pg2, STEPS, tmp_path / "o2", timeout_ms=10, sleep=lambda _s: None, gap=0)


def test_record_steps_marks_the_click_before_a_download():
    class Rec:
        def __init__(self):
            self.context = Context(self)
            self.frames = [self]
            self.cb = None
            self.batches = [[{"type": "click", "tag": "a", "text": "거래처등록", "attrs": "", "path": "a.menu"}],
                            [{"type": "click", "tag": "button", "text": "엑셀변환", "attrs": 'id="btnExcel"', "path": "button#btnExcel"}],
                            [{"type": "click", "tag": "button", "text": "닫기", "attrs": "", "path": "button.close"}]]

        def is_closed(self):
            return False

        def on(self, ev, cb):
            self.cb = cb

        def evaluate(self, js, *_a):
            if "__kafa_rec = []; return a" in js:
                out = self.batches.pop(0) if self.batches else []
                if out and out[0]["text"] == "엑셀변환":
                    self.cb(Download("x.xlsx"))
                return out
            return "installed"

    rec, n = Rec(), {"i": 0}

    def stop():
        n["i"] += 1
        return n["i"] > 4
    steps, downloads = flow.record_steps(rec, should_stop=stop, sleep=lambda _s: None)
    assert [s["download"] for s in steps] == [False, True, False] and len(downloads) == 1
    assert [s["text"] for s in flow.trim(steps)] == ["거래처등록", "엑셀변환"]


def test_collect_job_waits_for_login_then_opens_each_client_and_registers(tmp_path):
    pg = FakeWehago(login_after=2)
    got = []
    job = collect.CollectJob(clients=[{"name": "가상상사", "cno": "101"}, {"name": "나상사", "cno": ""}],
                             flow={"steps": STEPS}, on_files=lambda n, ps: got.append((n, [p.name for p in ps])) or {"note": "카드"},
                             session_factory=Session(pg), sleep=lambda _s: None)
    job.run()
    assert pg.opened == [("101", "가상상사"), ("", "나상사")]                 # 수임처코드가 있으면 그것으로
    assert got == [("가상상사", ["01_거래처등록_카드.xlsx"]), ("나상사", ["01_거래처등록_카드.xlsx"])]
    snap = job.snapshot()
    assert snap["가상상사"]["status"] == collect.DONE and snap["가상상사"]["note"] == "카드"
    assert job.message == "다 받았습니다" and not job.running


def test_collect_job_stops_while_waiting_for_login():
    pg = FakeWehago(login_after=10 ** 9)
    job = collect.CollectJob(clients=[{"name": "가상상사"}], flow={"steps": STEPS}, session_factory=Session(pg),
                             sleep=lambda _s: setattr(job, "stop", True))
    job.run()
    assert job.snapshot()["가상상사"]["status"] == collect.STOPPED and pg.opened == []


def test_one_failing_client_does_not_stop_the_rest():
    pg = FakeWehago()

    def boom(n, ps):
        if n == "가상상사":
            raise RuntimeError("등록 실패")
        return {}
    job = collect.CollectJob(clients=[{"name": "가상상사"}, {"name": "나상사"}], flow={"steps": STEPS}, on_files=boom,
                             session_factory=Session(pg), sleep=lambda _s: None)
    job.run()
    snap = job.snapshot()
    assert snap["가상상사"]["status"] == collect.FAILED and snap["나상사"]["status"] == collect.DONE


def _ctx(tmp_path):
    base = tmp_path / "kafa"
    Paths(base).ensure()
    ctx = Ctx(base=base)
    a.client_save(ctx, "가상상사", {"client_type": "corporate"}, new=True)
    return ctx


def _wait(ctx):
    for _ in range(400):
        if not ctx.collect_job.running:
            return
        time.sleep(0.02)


def fake_basics(pg, name, folder, **_kw):
    """정해진 순서(fetch/basics_script.run_basics) 대신 — 거래처등록 카드 파일 하나를 받은 것처럼."""
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / f"{name}_거래처등록_카드.xlsx"
    _card_xlsx(p)
    return [p], []


def test_screen_actions_collect_registers_cards_and_keeps_the_files(tmp_path, monkeypatch):
    monkeypatch.setattr(collect, "_cfg", lambda *_a: _fast_cfg())
    monkeypatch.setattr("kafa.fetch.basics_script.run_basics", fake_basics)
    monkeypatch.setattr("kafa.fetch.card_script.run_card", lambda *_a, **_k: None)      # 신용카드 매입 자료 없음
    ctx = _ctx(tmp_path)
    ctx.collect_session = Session(FakeWehago())
    a.collect_start(ctx)
    _wait(ctx)
    st = a.collect_state(ctx)
    assert st["kind"] == "collect" and st["clients"][0]["status"] == collect.DONE
    assert [c["number"] for c in cards.load_cards()["가상상사"]] == [CARD]   # 받은 카드 목록이 등록됐다
    assert CARD not in str(st)                                              # 화면 상태에는 번호가 없다
    assert (ctx.base / "6_기초정보" / "가상상사" / "가상상사_거래처등록_카드.xlsx").exists()


def test_update_waits_for_a_running_collect(tmp_path):
    ctx = _ctx(tmp_path)
    ctx.collect_job = type("J", (), {"running": True})()
    with pytest.raises(a.ActionError, match="진행 중"):
        a.update_apply(ctx)


def _fast_cfg():
    from kafa.fetch.wehago import load_fetch_config
    return {**load_fetch_config(), "delay_seconds": 0, "menu_retry_seconds": 0, "timeout_ms": 200}


_ = threading


def test_record_job_opens_the_client_saves_the_flow_and_registers_the_file(tmp_path, monkeypatch):
    monkeypatch.setattr(collect, "_cfg", lambda *_a: _fast_cfg())

    class Rec(FakeWehago):
        def __init__(self):
            super().__init__()
            self.cb = None
            self.batches = [[{"type": "click", "tag": "a", "text": "거래처등록", "attrs": "", "path": "a.menu"}],
                            [{"type": "click", "tag": "button", "text": "엑셀변환", "attrs": "", "path": "button.x"}]]

        def on(self, ev, cb):
            self.cb = cb

        def evaluate(self, js, arg=None):
            if isinstance(arg, list):
                return super().evaluate(js, arg)
            if "__kafa_rec = []; return a" in js:
                out = self.batches.pop(0) if self.batches else []
                if out and out[0]["text"] == "엑셀변환":
                    self.cb(Download("거래처등록_카드.xlsx"))
                if not self.batches and out == []:
                    job.stop = True                                       # 사람이 '기록 끝'을 눌렀다
                return out
            return "installed"

    got = []
    job = collect.RecordJob(client={"name": "가상상사", "cno": "101"}, session_factory=Session(Rec()),
                            on_files=lambda n, ps: got.append((n, len(ps))) or {"note": "카드"}, sleep=lambda _s: None)
    job.run()
    assert job.saved and job.files == 1 and [s["text"] for s in job.steps] == ["거래처등록", "엑셀변환"]
    assert collect.load_flow()["steps"][-1]["download"] and got == [("가상상사", 1)]
    assert "기록했습니다" in job.message


def test_collect_start_with_one_client(tmp_path, monkeypatch):
    monkeypatch.setattr(collect, "_cfg", lambda *_a: _fast_cfg())
    monkeypatch.setattr("kafa.fetch.basics_script.run_basics", fake_basics)
    monkeypatch.setattr("kafa.fetch.card_script.run_card", lambda *_a, **_k: None)      # 신용카드 매입 자료 없음
    ctx = _ctx(tmp_path)
    a.client_save(ctx, "나상사", {"client_type": "corporate"}, new=True)
    ctx.collect_session = Session(FakeWehago())
    assert a.collect_start(ctx, ["나상사"])["count"] == 1
    _wait(ctx)
    assert [c["name"] for c in a.collect_state(ctx)["clients"]] == ["나상사"]


def test_failure_leaves_a_masked_structure_note(tmp_path):
    pg = FakeWehago(texts=("거래처등록",))
    job = collect.CollectJob(clients=[{"name": "가상상사", "cno": "1"}], flow={"steps": STEPS}, session_factory=Session(pg),
                             sleep=lambda _s: None, debug_dir=tmp_path / "dbg")
    import kafa.fetch.flow as fl
    orig = fl.replay
    try:
        fl.replay = lambda *a_, **k: orig(*a_, **{**k, "timeout_ms": 10})
        job.run()
    finally:
        fl.replay = orig
    files = [f for f in (tmp_path / "dbg").glob("*.txt") if "진행기록" not in f.name]
    assert job.snapshot()["가상상사"]["status"] == collect.FAILED and len(files) == 1
    text = files[0].read_text(encoding="utf-8")
    summary = next((tmp_path / "dbg").glob("*_진행기록.txt")).read_text(encoding="utf-8")
    assert "1번째 수임처: 실패" in summary and "가상상사" not in summary          # 진행 기록도 이름은 가린다
    assert "2번째 단계" in text and "카드" in text and "가상상사" not in text      # 수임처 이름은 가린다
    assert collect.mask_lines(["123-45-67890 가상상사 12345678901"], ["가상상사"]) == ["‹사업자번호› ‹수임처› ‹번호›"]


def test_step_overrides_selector_hover_and_wait(tmp_path):
    pg = FakeWehago()
    pg.current = "가상상사"
    hovered = []
    El.hover = lambda self: hovered.append(self.key)
    steps = [{"tag": "a", "text": "", "attrs": {}, "path": "", "selector": 'a:text-is("거래처등록")', "hover": True, "wait": 0},
             {"tag": "button", "text": "엑셀변환", "attrs": {}, "path": "", "download": True}]
    assert flow.selectors(steps[0])[0] == 'a:text-is("거래처등록")'
    files = flow.replay(pg, steps, tmp_path, sleep=lambda _s: None, gap=0)
    assert hovered == ["거래처등록"] and len(files) == 1


def test_cli_show_and_run_one_client(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(collect, "_cfg", lambda *_a: _fast_cfg())
    monkeypatch.setattr("kafa.fetch.basics_script.run_basics", fake_basics)
    monkeypatch.setattr("kafa.fetch.card_script.run_card", lambda *_a, **_k: None)      # 신용카드 매입 자료 없음
    base = tmp_path / "kafa"
    ctx = _ctx(tmp_path)
    assert collect.main(["show"]) == 1
    collect.save_flow(STEPS, 1)
    assert collect.main(["show"]) == 0
    from kafa.screen import server
    orig = server.Ctx

    class FakeCtx(orig):
        def __post_init__(self):
            super().__post_init__()
            self.collect_session = Session(FakeWehago())
    monkeypatch.setattr(server, "Ctx", FakeCtx)
    assert collect.main(["run", "--client", "가상상사", "--base", str(base)]) == 0
    out = capsys.readouterr().out
    assert "1번째: 받음" in out and "가상상사" not in out                  # 수임처는 순번으로만
    _ = ctx


def test_client_status_reflects_every_part(tmp_path):
    def ok(pg, n, folder):
        return [], [], ["신용카드 11월 새 건 2건"], True

    def nodata(pg, n, folder):
        return [], [], ["신용카드 자료 없음"], False

    def boom(pg, n, folder):
        raise RuntimeError("거래처등록을 못 찾음")

    def run(parts):
        job = collect.CollectJob(clients=[{"name": "가상상사"}], parts=parts, session_factory=Session(FakeWehago()),
                                 sleep=lambda _s: None, debug_dir=tmp_path / "dbg")
        job.run()
        return job.snapshot()["가상상사"]
    assert run([("신용카드", ok), ("기초정보", boom)])["status"] == collect.PARTIAL
    assert run([("신용카드", nodata), ("기초정보", boom)])["status"] == collect.FAILED
    assert run([("신용카드", nodata)])["status"] == collect.EMPTY
    assert run([("신용카드", ok)])["status"] == collect.DONE
    assert any("_기초정보" in f.name for f in (tmp_path / "dbg").glob("*.txt"))      # 실패 기록은 일마다 따로


def test_mail_logins_are_blocked_in_the_kafa_window():
    """프로그램이 연 창에서 네이버 · 구글 로그인으로 가면 안내 화면만 — 그 사이트에는 요청을 보내지 않는다(2026-12-14 네이버 잠김)."""
    hosts = _fast_cfg()["blocked_hosts"]
    assert collect.blocked("https://nid.naver.com/nidlogin.login", hosts)
    assert collect.blocked("https://accounts.google.com/signin", hosts)
    assert not collect.blocked("https://www.wehago.com/#/main", hosts)
    assert not collect.blocked("https://smarta.wehago.com/#/smarta/account", hosts)
    assert not collect.blocked("https://evil.com/?next=nid.naver.com", hosts)
    pw_api = pytest.importorskip("playwright.sync_api")
    try:
        with pw_api.sync_playwright() as pw:
            b = pw.chromium.launch()
            page = b.new_context().new_page()
            collect.guard_logins(page, hosts)
            page.goto("https://nid.naver.com/nidlogin.login")
            assert "메일 · 포털에 로그인하지 않습니다" in page.content()
            b.close()
    except Exception as e:  # noqa: BLE001 — 브라우저가 없는 곳
        if "Executable doesn't exist" in str(e) or "BrowserType.launch" in str(e):
            pytest.skip("Chromium 없음")
        raise


# ── 보통 창 · 수집 중단(2026-12-15 사용자: 시크릿 창처럼 열림 · 중단 버튼) ──

def test_wehago_window_opens_as_a_normal_window_with_a_kept_profile(monkeypatch, tmp_path):
    """kafa 전용 프로필(로그인 · 확장이 남는다)을 창 크기 그대로, 확장 끄기 없이 연다 — 자동화 표시는 숨기지 않는다."""
    import contextlib

    from kafa.fetch import session as sess
    seen = {}

    @contextlib.contextmanager
    def fake(**kw):
        seen.update(kw)
        yield FakeWehago()
    monkeypatch.setattr(sess, "browser_page", fake)
    with collect.WehagoSession():
        pass
    assert seen["no_viewport"] is True and "--start-maximized" in seen["args"]
    assert "--disable-extensions" in seen["ignore_default_args"]
    assert "--enable-automation" not in seen["ignore_default_args"]            # 자동화 표시는 숨기지 않는다(2026-12-18 사용자 — 속이지 않음)
    assert not any("AutomationControlled" in a for a in seen["args"])
    assert "profile_dir" not in seen or seen["profile_dir"]               # 비우면 사용자 폴더의 .kafa\browser-profile(영구)
    opts = collect.browser_options({"browser": {"normal_window": False, "profile": str(tmp_path / "p")}})
    assert opts == {"profile_dir": tmp_path / "p", "sandbox": True}        # 보통 창을 끄면 예전처럼(보안 격리는 그대로)


def test_normal_window_options_really_launch():
    pw_api = pytest.importorskip("playwright.sync_api")
    import tempfile

    from kafa.fetch.session import browser_page
    opts = collect.browser_options(collect._cfg())
    try:
        with browser_page(profile_dir=tempfile.mkdtemp(), headless=True, **opts) as p:
            p.goto("data:text/html,<p>x</p>")
            assert p.evaluate("navigator.webdriver") is True                # 자동화 창임을 숨기지 않는다(2026-12-18)
    except pw_api.Error as e:
        if "Executable doesn't exist" in str(e):
            pytest.skip("브라우저 없음")
        raise


def test_closing_the_wehago_window_stops_collecting():
    pg = FakeWehago(login_after=10 ** 9)
    pg.is_closed = lambda: True
    pg.context.pages = [pg]
    job = collect.CollectJob(clients=[{"name": "가상상사"}], flow={"steps": STEPS}, session_factory=Session(pg),
                             sleep=lambda _s: None)
    job.run()
    assert "창이 닫혀" in job.message and job.snapshot()["가상상사"]["status"] == collect.STOPPED


def test_stop_during_a_part_marks_the_client_stopped_and_skips_the_rest():
    done = []

    def first(pg, n, folder):
        done.append(n)
        job.stop = True                                   # 받는 동안 '수집 중단'
        return [], [], ["신용카드 11월 새 건 1건"], True

    job = collect.CollectJob(clients=[{"name": "가상상사"}, {"name": "나상사"}], parts=[("신용카드", first)],
                             session_factory=Session(FakeWehago()), sleep=lambda _s: None)
    job.run()
    snap = job.snapshot()
    assert done == ["가상상사"] and snap["가상상사"]["status"] == collect.STOPPED
    assert snap["나상사"]["status"] == collect.STOPPED and job.message.startswith("멈췄습니다")


def test_pause_between_clients_wakes_on_stop():
    slept = []
    job = collect.CollectJob(clients=[], session_factory=Session(FakeWehago()),
                             sleep=lambda s: (slept.append(s), setattr(job, "stop", True)))
    job._pause(3.0)
    assert len(slept) == 1                                # 3초를 다 쉬지 않고 바로 깬다


def test_basics_runner_stops_between_tabs(monkeypatch, tmp_path):
    from kafa.fetch import basics_script as bs
    monkeypatch.setattr(bs, "click_text", lambda *a, **k: None)
    tabs = []

    def export(page, cfg, tab, dest, client, **kw):
        tabs.append(tab)
        return tmp_path / f"{tab}.xlsx"
    monkeypatch.setattr(bs, "export_vendor_tab", export)
    files, probs = bs.run_basics(object(), "가상상사", tmp_path, sleep=lambda _s: None,
                                 should_stop=lambda: len(tabs) >= 1)
    assert tabs == ["일반"] and len(files) == 1 and not probs     # 첫 탭 뒤 중단 — 계정과목도 읽지 않는다


def test_stop_when_nothing_runs_is_harmless(tmp_path):
    ctx = _ctx(tmp_path)
    assert a.collect_stop(ctx) == {"ok": True, "running": False}


def test_login_stage_leaves_a_masked_screen_note(tmp_path):
    """로그인 단계에서 넘어가지 못하고 멈추면 그때 화면 구조와 진행 기록을 남긴다(예전엔 아무것도 남지 않았다)."""
    pg = FakeWehago(login_after=10 ** 9)
    job = collect.CollectJob(clients=[{"name": "가상상사"}], flow={"steps": STEPS}, session_factory=Session(pg),
                             sleep=lambda _s: setattr(job, "stop", True), debug_dir=tmp_path / "dbg")
    job.run()
    names = sorted(f.name for f in (tmp_path / "dbg").glob("*.txt"))
    assert any(n.endswith("_로그인.txt") for n in names) and any(n.endswith("_진행기록.txt") for n in names)
    note = next((tmp_path / "dbg").glob("*_로그인.txt")).read_text(encoding="utf-8")
    assert "회사명" in note


POPUP_PAGE = """<!doctype html><body>
<button id="save">저장</button>
<div class="layer_popup" style="position:fixed;top:10px;left:10px;width:300px;height:200px">
  <p>공지</p><label><input type="checkbox" id="today"> 오늘 하루 보지 않기</label>
  <button id="close" onclick="this.closest('.layer_popup').remove(); window.closed_=1">닫기</button>
  <button id="ok" onclick="window.ok_=1">확인</button>
</div></body>"""


def test_notice_popup_is_closed_but_nothing_else_is_pressed():
    pw_api = pytest.importorskip("playwright.sync_api")
    try:
        with pw_api.sync_playwright() as pw:
            b = pw.chromium.launch()
            page = b.new_context().new_page()
            page.set_content(POPUP_PAGE)
            got = collect.dismiss_popups(page, collect._cfg(), sleep=lambda _s: None)
            assert got[0] == "오늘하루보지않기" and "닫기" in got
            assert page.evaluate("window.closed_") == 1 and page.evaluate("window.ok_") is None   # '확인'은 누르지 않는다
            assert page.locator(".layer_popup").count() == 0 and page.locator("#save").count() == 1
            b.close()
    except pw_api.Error as e:
        if "Executable doesn't exist" in str(e):
            pytest.skip("브라우저 없음")
        raise


def test_window_opens_with_the_sandbox_and_falls_back_without_it(monkeypatch, tmp_path):
    """Playwright 기본 --no-sandbox 대신 보안 격리를 켜서 연다 — 켤 수 없으면(리눅스 root 등) 끈 채로 다시."""
    import playwright.sync_api as api

    from kafa.fetch.session import browser_page
    calls = []

    class Ctx:
        pages = []

        def new_page(self):
            return "page"

        def close(self):
            pass

    class Chromium:
        def __init__(self, fail_sandbox):
            self.fail = fail_sandbox

        def launch_persistent_context(self, profile, **kw):
            calls.append((kw.get("channel"), kw.get("chromium_sandbox")))
            if kw.get("chromium_sandbox") and self.fail:
                raise RuntimeError("sandbox 불가")
            return Ctx()

    def fake(fail):
        class PW:
            def __enter__(self):
                return type("P", (), {"chromium": Chromium(fail)})()

            def __exit__(self, *a):
                return False
        return lambda: PW()
    monkeypatch.setattr(api, "sync_playwright", fake(False))
    with browser_page(profile_dir=tmp_path, sandbox=True) as _p:
        pass
    assert calls == [(None, True)]                                   # 켤 수 있으면 켠 채로 한 번에
    calls.clear()
    monkeypatch.setattr(api, "sync_playwright", fake(True))
    with browser_page(profile_dir=tmp_path, sandbox=True, channel="msedge") as _p:
        pass
    assert calls == [("msedge", True), (None, True), ("msedge", None)]   # Edge · 샌드박스 → … → Edge 샌드박스 없이
    assert collect.browser_options(collect._cfg())["sandbox"] is True


class CountingSession(Session):
    """창을 몇 번 열었는지 센다 — 켜져 있는 위하고 창을 이어서 쓰는지 본다."""
    def __init__(self, page):
        super().__init__(page)
        self.opened = 0
        self.closed = 0

    def __enter__(self):
        self.opened += 1
        return self.page

    def __exit__(self, *exc):
        self.closed += 1
        return False


def _until(cond, n=400):
    for _ in range(n):
        if cond():
            return True
        time.sleep(0.02)
    return False


def test_collect_reuses_the_open_wehago_window_and_leaves_it_open(tmp_path, monkeypatch):
    """위 띠 'Wehago' 로 연 창이 떠 있으면 자동 받기는 그 창에서 — 새 창을 열지 않고, 끝나도 닫지 않는다(2026-12-16 사용자)."""
    monkeypatch.setattr(collect, "_cfg", lambda *_a: _fast_cfg())
    monkeypatch.setattr("kafa.fetch.basics_script.run_basics", fake_basics)
    monkeypatch.setattr("kafa.fetch.card_script.run_card", lambda *_a, **_k: None)
    ctx = _ctx(tmp_path)
    sess = CountingSession(FakeWehago())
    ctx.collect_session = sess
    ctx.plain_wehago = (lambda: [], lambda hs: 0)
    assert a.wehago_open(ctx) == {"ok": True}
    assert _until(lambda: sess.opened == 1)
    r = a.collect_start(ctx)
    assert r["reused"] is True
    _wait(ctx)
    assert a.collect_state(ctx)["clients"][0]["status"] == collect.DONE
    assert sess.opened == 1 and ctx.wehago.alive                       # 같은 창 · 그대로 열려 있다
    assert a.wehago_open(ctx)["already"]
    ctx.wehago.close()
    assert _until(lambda: sess.closed == 1)


def test_collect_opens_its_own_window_and_closes_it_after(tmp_path, monkeypatch):
    monkeypatch.setattr(collect, "_cfg", lambda *_a: _fast_cfg())
    monkeypatch.setattr("kafa.fetch.basics_script.run_basics", fake_basics)
    monkeypatch.setattr("kafa.fetch.card_script.run_card", lambda *_a, **_k: None)
    ctx = _ctx(tmp_path)
    sess = CountingSession(FakeWehago())
    ctx.collect_session = sess
    ctx.plain_wehago = (lambda: [], lambda hs: 0)
    assert a.collect_start(ctx)["reused"] is False
    _wait(ctx)
    assert _until(lambda: sess.closed == 1) and not ctx.wehago.alive


def test_plain_browser_wehago_asks_first_and_closes_only_when_forced(tmp_path, monkeypatch):
    """일반 브라우저에 위하고가 켜져 있으면 먼저 묻고(plain), force 일 때만 그 창을 닫고 연다."""
    monkeypatch.setattr(collect, "_cfg", lambda *_a: _fast_cfg())
    monkeypatch.setattr("kafa.fetch.basics_script.run_basics", fake_basics)
    monkeypatch.setattr("kafa.fetch.card_script.run_card", lambda *_a, **_k: None)
    ctx = _ctx(tmp_path)
    sess = CountingSession(FakeWehago())
    ctx.collect_session = sess
    closed = []
    ctx.plain_wehago = (lambda: [(11, "WEHAGO - 위하고")], lambda hs: closed.extend(hs) or len(hs))
    r = a.collect_start(ctx)
    assert r == {"ok": False, "plain": 1, "titles": ["WEHAGO - 위하고"], "message": r["message"]} and not closed
    assert ctx.collect_job is None and sess.opened == 0                 # 묻기 전에는 아무것도 하지 않는다
    assert a.wehago_open(ctx)["plain"] == 1
    r = a.collect_start(ctx, force=True)
    assert r["ok"] and closed == [11]
    _wait(ctx)
    assert sess.opened == 1


def test_scheduled_collect_never_closes_a_plain_browser(tmp_path, monkeypatch):
    """예약된 자동 받기는 사람 없이 일반 브라우저를 닫지 않는다 — 기다리는 예약으로 남긴다."""
    from datetime import datetime

    from kafa import schedule
    from kafa.screen import scheduler
    ctx = _ctx(tmp_path)
    ctx.collect_session = CountingSession(FakeWehago())
    closed = []
    ctx.plain_wehago = (lambda: [(11, "WEHAGO")], lambda hs: closed.extend(hs) or len(hs))
    ctx.last_ping = time.time()                                        # 창이 열려 있다
    schedule.add_run(ctx.base / "_내부", kind="collect", when={"repeat": "monthly", "day": 16, "time": "09:00"},
                     now=datetime(2026, 12, 1))
    assert scheduler.tick(ctx, datetime(2026, 12, 16, 9, 1)) == []
    run = schedule.load(ctx.base / "_내부")["runs"][0]
    assert run["pending"] == "2026-12-16 09:00" and "일반 브라우저" in run["last_result"] and not closed


def test_plain_wehago_is_only_a_real_browser_window():
    """창 종류(Chrome_WidgetWin_1)만으로는 Claude · 슬랙 같은 앱 창도 걸린다 — 제목에 'Wehago' 가 든 Claude 대화 창을 닫은 일(2026-12-16).
    창을 만든 프로그램이 브라우저일 때만 위하고 창으로 본다."""
    from kafa.winfocus import browser_windows
    wins = {1: ("Chrome_WidgetWin_1", "WEHAGO - 개인 - Microsoft Edge"),
            2: ("Chrome_WidgetWin_1", "Wehago 세션 정리 - Claude"),
            3: ("Chrome_WidgetWin_1", "kafa 세무"),
            4: ("MozillaWindowClass", "WEHAGO — Mozilla Firefox"),
            5: ("Chrome_WidgetWin_1", "wehago 채널 - Slack")}
    procs = {1: "msedge.exe", 2: "claude.exe", 3: "msedge.exe", 4: "firefox.exe", 5: "slack.exe"}
    got = browser_windows(["WEHAGO"], wins=wins, proc=procs.get)
    assert [h for h, _ in got] == [1, 4]


def test_close_warning_lists_the_window_titles(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path)
    ctx.collect_session = CountingSession(FakeWehago())
    ctx.plain_wehago = (lambda: [(11, "WEHAGO - 개인 - Microsoft Edge")], lambda hs: len(hs))
    r = a.wehago_open(ctx)
    assert r["plain"] == 1 and r["titles"] == ["WEHAGO - 개인 - Microsoft Edge"]


def test_claude_tab_in_a_browser_is_not_a_wehago_window():
    from kafa.winfocus import browser_windows
    wins = {1: ("Chrome_WidgetWin_1", "WEHAGO - 개인 - Microsoft Edge"),
            2: ("Chrome_WidgetWin_1", "Wehago 자동 받기 - Claude - Microsoft Edge"),
            3: ("Chrome_WidgetWin_1", "WEHAGO 정리 - Claude - Chrome")}
    got = browser_windows(["WEHAGO"], wins=wins, proc=lambda h: "msedge.exe" if h < 3 else "chrome.exe")
    assert [h for h, _ in got] == [1]
