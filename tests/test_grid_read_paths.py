"""위하고 표 읽기의 세 길 — 콘솔 · 즐겨찾기 단추 'kafa 표 읽기' · kafa 도우미(Edge 확장, kafa/extension).
엔진은 하나(kafa/fetch/wehago_read.js = kafa/extension/wehago_read.js). 합성 값과 가짜 표만 — 실제 위하고는 사용자 PC 에서."""
import json
import re
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import unquote

import pytest

from kafa.desk import Paths
from kafa.screen import actions as a
from kafa.screen import grid_inbox as gi
from kafa.screen.server import Ctx
from tests.test_grid_try import LIST

ROOT = Path(__file__).resolve().parents[1]
EXT = ROOT / "kafa" / "extension"
NO_NET = ["--no-proxy-server", "--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1"]   # 가짜 위하고 주소가 진짜 위하고로 나가지 않게(아이콘 요청 등)


def _ctx(tmp_path, monkeypatch, bizno="9876543210"):
    b = tmp_path / "kafa"
    Paths(b).ensure()
    dl = tmp_path / "Downloads"
    dl.mkdir(exist_ok=True)
    monkeypatch.setattr(a, "clients_overview", lambda ctx: [{"name": "고객A", "bizno": bizno}, {"name": "고객B", "bizno": "2222222227"}])
    return Ctx(base=b, downloads=dl)


def _grid(**kw):
    body = {"kind": "kafa-wehago-grid", "version": 1, "company_bizno": "9876543210", "read_at": "2026-12-19T03:00:00Z", "purpose": "button",
            "via": "button", "period": "", "rows": [{"date": "20260310", "vendor": "가게", "total": 1100, "card_code": "0000000101"}], **kw}
    return json.dumps(body, ensure_ascii=False)


def _now_iso():
    import datetime as _dt
    return _dt.datetime.now(_dt.timezone.utc).isoformat().replace("+00:00", "Z")


# ── 엔진 · 확장 모양 ──

def test_extension_carries_the_same_engine_and_no_remote_code():
    """확장의 엔진은 kafa 의 것과 글자까지 같다. 확장은 저장소 권한만 · 네트워크 · eval 없음(설계 3-1 · 3-4, MV3 원격 코드 금지)."""
    assert (EXT / "wehago_read.js").read_bytes() == (ROOT / "kafa" / "fetch" / "wehago_read.js").read_bytes()
    m = json.loads((EXT / "manifest.json").read_text(encoding="utf-8"))
    assert m["manifest_version"] == 3 and m["permissions"] == ["storage"]
    assert "host_permissions" not in m and "optional_permissions" not in m
    hosts = {h for c in m["content_scripts"] for h in c["matches"]}
    assert hosts == {"https://smarta.wehago.com/*", "https://www.wehago.com/*",                       # 위하고(목록 · 회계)
                     "http://127.0.0.1:8765/*", "http://localhost:8765/*"}   # kafa 주소에서만(다른 로컬 화면 X)
    for f in EXT.glob("*.js"):
        src = f.read_text(encoding="utf-8")
        if f.name == "wehago_guide.js":                       # 위하고가 보내는 요청을 지켜보기만(감싸서 그대로 넘김) — 스스로 보내지 않는다
            assert src.count("XMLHttpRequest") == 1 and "w.XMLHttpRequest.prototype" in src and ".send(" not in src
            src = src.replace("w.XMLHttpRequest.prototype", "")
        for bad in ("fetch(", "XMLHttpRequest", "eval(", "new Function", "WebSocket", "sendBeacon", "importScripts", "localStorage"):
            assert bad not in src, (f.name, bad)


def test_read_cfg_is_data_only_and_engine_changes_with_fields(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path, monkeypatch)
    c = a.wehago_read_cfg(ctx, "2026-11", "compare", "ext", "고객A")
    assert c["mode"] == "run" and "expect_bizno" not in c and c["purpose"] == "compare" and c["run"]   # 엔진은 거절하지 않는다 — kafa 가 알림
    assert set(c["fields"]) >= {"date", "vendor", "total", "type"} and "고객A" not in json.dumps(c, ensure_ascii=False)
    b = a.wehago_read_cfg(ctx, "", "button", "button")
    assert "run" not in b and b["engine"] == c["engine"]                          # 단추는 누를 때마다 이름 — 판은 같은 엔진 · 같은 칸이면 같다
    monkeypatch.setattr(a, "_wehago_fix_cfg", lambda ctx: {"grid": {"list": {**c["fields"], "item": "nm_other"}}, "bridge": {"origins": c["origins"]}})
    assert a.wehago_read_cfg(ctx, "", "button", "button")["engine"] != b["engine"]
    monkeypatch.undo()
    _ctx(tmp_path, monkeypatch)
    src = a.READ_ENGINE.read_text(encoding="utf-8")
    monkeypatch.setattr(a, "READ_ENGINE", tmp_path / "e.js")
    (tmp_path / "e.js").write_text("// 바뀐 주석만\n" + src, encoding="utf-8")
    assert a.wehago_read_cfg(ctx, "", "button", "button")["engine"] == b["engine"]   # 주석만 바뀌면 단추를 다시 만들 일 없다


# ── 즐겨찾기 단추 ──

def _page():
    pw_api = pytest.importorskip("playwright.sync_api")
    pw = pw_api.sync_playwright().start()
    try:
        return pw, pw.chromium.launch(args=NO_NET)
    except Exception:  # noqa: BLE001
        pw.stop()
        pytest.skip("Chromium 없음")


def test_bookmarklet_reads_into_a_file_and_leaves_the_page_alone(tmp_path, monkeypatch):
    """javascript: 단추 — 한 줄 주석 없이 모두 인코딩, 끝 결과가 undefined(위하고 화면이 바뀌지 않게). 파일에 purpose button · 판."""
    ctx = _ctx(tmp_path, monkeypatch)
    bm = a.wehago_bookmarklet(ctx)
    assert bm["href"].startswith("javascript:") and "\n" not in bm["href"] and " " not in bm["href"] and "고객A" not in bm["href"]
    code = unquote(bm["href"][len("javascript:"):])
    assert not [ln for ln in code.split("\n") if ln.lstrip().startswith("//")]
    pw, b = _page()
    try:
        pg = b.new_page()
        pg.route("https://smarta.wehago.com/**", lambda r: r.fulfill(status=200, body=LIST, content_type="text/html; charset=utf-8"))
        pg.goto("https://smarta.wehago.com/acc/card")                                # 출처를 보는 단추 — 위하고 주소에서
        pg.evaluate("() => { window.saved = null; window.__kafaSave = (name, text) => { window.saved = {name, text}; }; }")
        assert pg.evaluate(f"() => eval({json.dumps(code)})") is None               # 주소 결과가 없다 — 화면을 갈아 치우지 않는다
        got = pg.evaluate("window.saved")
        d = json.loads(got["text"])
        assert d["purpose"] == "button" and d["via"] == "button" and d["engine"] == bm["engine"] and d["count"] == 3
        assert re.fullmatch(r"kafa_위하고표_20261103-20261201_\d{14}\.json", got["name"])   # 대상 일자 범위 + 번호(이름 · 사업자번호 없음)
        assert "3줄을 읽었습니다" in pg.inner_text("body")                           # 콘솔이 없으니 화면에 잠깐
        pg.evaluate("() => { window.Grids = {getActiveGrid: () => null}; window.saved = null; }")
        pg.evaluate(f"() => eval({json.dumps(code)})")
        assert pg.evaluate("window.saved") is None and "단추를 다시 누르세요" in pg.inner_text("body")
    finally:
        b.close()
        pw.stop()


def test_bookmarklet_page_is_served_without_names(tmp_path, monkeypatch):
    import urllib.request

    from kafa.screen.server import make_server
    _ctx(tmp_path, monkeypatch)
    opened = []
    srv = make_server(tmp_path / "kafa", port=0, opener=opened.append)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        port = srv.server_address[1]
        html = urllib.request.urlopen(f"http://127.0.0.1:{port}/bookmarklet").read().decode("utf-8")
        assert 'class="bm" href="javascript:' in html and "고객A" not in html and "9876543210" not in html
        assert a.open_bookmarklet_page(srv.kafa_ctx)["url"] == f"http://127.0.0.1:{port}/bookmarklet" and opened == [f"http://127.0.0.1:{port}/bookmarklet"]
    finally:
        srv.shutdown()
        srv.server_close()


def test_button_file_follows_the_read_request_from_kafa(tmp_path, monkeypatch):
    """단추 파일은 어디서 눌렀는지 모른다 — kafa 에서 그 수임처 '위하고 표 읽기'를 누른 요청(몇 시간 안)을 따르고, 없으면 결제 카드로."""
    ctx = _ctx(tmp_path, monkeypatch)
    seen = []
    monkeypatch.setattr(a, "compare_state", lambda ctx, f, p, **k: {"has_snapshot": True})
    monkeypatch.setattr(a, "_compare_after_grid", lambda ctx, f, p, n, raw: seen.append((f, p)))
    monkeypatch.setattr(gi, "_engine_now", lambda ctx: "e1")
    assert gi.take_push(ctx, _grid(engine="e1"))["ok"]
    assert gi.events(ctx)["events"][-1]["kind"] == "cards" and not seen
    a.grid_intent(ctx, "고객A", "2026-03", "compare")
    gi.take_push(ctx, _grid(engine="e1"))
    assert seen == [("고객A", "2026-03")] and gi.events(ctx)["events"][-1]["kind"] == "compare"
    a.grid_intent(ctx, "", "", "intake")                                          # 그다음 자료 넣기(수임처 없이)에서 눌렀다 — 나중 것을 따른다
    gi.take_push(ctx, _grid(engine="e1"))
    assert len(seen) == 1 and gi.events(ctx)["events"][-1]["kind"] == "cards"
    a.grid_intent(ctx, "고객A", "2026-03", "compare")
    for it in ctx.grid_intent.values():
        it["at"] = time.time() - a.INTENT_TTL - 1                                  # 오래된 요청은 따르지 않는다
    gi.take_push(ctx, _grid(engine="e1"))
    assert len(seen) == 1 and gi.events(ctx)["events"][-1]["kind"] == "cards"


def test_old_button_is_told_once_but_still_taken(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path, monkeypatch)
    monkeypatch.setattr(gi, "_engine_now", lambda ctx: "new")
    for _ in range(2):
        assert gi.take_push(ctx, _grid(engine="old"))["ok"]
    texts = [e["text"] for e in gi.events(ctx)["events"]]
    assert sum("옛 판" in t for t in texts) == 1 and sum(e["kind"] == "cards" and "대행사 조회에 씁니다" in e["text"] for e in gi.events(ctx)["events"]) == 2


def test_push_checks_the_chosen_client_and_waits_for_the_lock(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path, monkeypatch)
    r = gi.take_push(ctx, _grid(purpose="intake", via="ext"), client="고객B")       # 화면 번호는 고객A — 그래도 kafa 에서 고른 고객B 로, 알림과 함께
    assert r["ok"] and any("'고객A' 로 보이지만" in e["text"] and e["kind"] == "warn" for e in r["events"]) and list((ctx.base / "_내부" / "대조" / "고객B").glob("위하고표_*.json"))
    r = gi.take_push(ctx, _grid(purpose="intake", via="ext", company_bizno=""), client="고객A")   # 화면 번호를 못 읽음 — 고른 수임처로, 알림과 함께
    assert r["ok"] and any("확인하지 못했지만" in e["text"] for e in r["events"])
    assert list((ctx.base / "_내부" / "대조" / "고객A").glob("위하고표_*.json"))
    r = gi.take_push(ctx, _grid(purpose="intake", via="ext", company_bizno="9999999999"))           # 도구 막대(수임처 모름) · 모르는 회사
    assert not r["ok"] and "'위하고 표 읽기'를 눌러" in r["events"][-1]["text"] and "끌어다" not in r["events"][-1]["text"]
    with pytest.raises(a.ActionError):
        gi.take_push(ctx, "{not json")
    ctx.lock.acquire()
    monkeypatch.setattr(ctx, "lock", _NoWait(ctx.lock))
    try:
        with pytest.raises(a.ActionError, match="다른 작업 중"):
            gi.take_push(ctx, _grid(purpose="intake", via="ext"))
    finally:
        ctx.lock.release()


class _NoWait:
    def __init__(self, lock):
        self.lock = lock

    def acquire(self, blocking=True, timeout=-1):
        return self.lock.acquire(blocking=False)

    def release(self):
        self.lock.release()


# ── kafa 도우미(확장) — 진짜 Chromium 에 넣고, 가짜 위하고 화면 · 진짜 kafa 화면으로 ──

@pytest.fixture
def helper(tmp_path, monkeypatch):
    pw_api = pytest.importorskip("playwright.sync_api")
    from kafa.screen.server import make_server
    _ctx(tmp_path, monkeypatch)
    try:
        srv = make_server(tmp_path / "kafa", port=8765, opener=lambda u: None)    # 도우미는 kafa 주소(8765)에서만 붙는다
    except OSError:
        pytest.skip("8765 포트가 쓰이는 중")
    srv.kafa_ctx.downloads = tmp_path / "Downloads"
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    pw = pw_api.sync_playwright().start()
    try:
        bc = pw.chromium.launch_persistent_context(tempfile.mkdtemp(), headless=True, channel="chromium",
                                                   args=[f"--disable-extensions-except={EXT}", f"--load-extension={EXT}", *NO_NET])
    except Exception as e:  # noqa: BLE001
        pw.stop()
        srv.shutdown()
        srv.server_close()
        pytest.skip(f"확장을 넣은 Chromium 을 띄우지 못함: {e}")
    sw = bc.service_workers[0] if bc.service_workers else bc.wait_for_event("serviceworker", timeout=10000)
    pages = {}

    def wehago(html=LIST):
        bc.route("https://smarta.wehago.com/**", lambda r: r.fulfill(status=200, body=html, content_type="text/html; charset=utf-8"))
        p = bc.new_page()
        p.goto("https://smarta.wehago.com/acc/card")
        pages["wehago"] = p
        return p

    def kafa():
        p = bc.new_page()
        p.goto(f"http://127.0.0.1:{srv.server_address[1]}/")
        p.wait_for_function("() => EXT.ready", timeout=10000)
        pages["kafa"] = p
        return p

    yield type("H", (), {"ctx": srv.kafa_ctx, "sw": sw, "wehago": staticmethod(wehago), "kafa": staticmethod(kafa), "bc": bc})
    bc.close()
    pw.stop()
    srv.shutdown()
    srv.server_close()


def _banner(p):
    return p.locator("#banner-wrap").inner_text()


def test_helper_reads_the_open_wehago_screen_when_kafa_asks(helper):
    """kafa 의 '위하고 표 읽기' → 도우미가 열린 위하고 신용카드 화면에서 읽어 kafa 로(파일 없음, 위하고에 쓰지 않음)."""
    w = helper.wehago()
    k = helper.kafa()
    k.wait_for_timeout(300)
    k.evaluate("() => readGrid('', '', 'intake', '')")
    k.wait_for_function("() => /읽어 넣었습니다/.test(document.querySelector('#banner-wrap').innerText)", timeout=15000)
    assert "고객A" in _banner(k) and "결제 카드" in _banner(k)
    assert list((helper.ctx.base / "_내부" / "대조" / "고객A").glob("위하고표_*.json"))
    assert w.evaluate("window.wrote") is None                                      # 위하고에 쓰지 않음
    assert not list(Path(helper.ctx.downloads).glob("*.json"))                      # 내려받기 파일도 없음
    stored = helper.sw.evaluate("chrome.storage.session.get(null)")
    assert set(stored) <= {"wehagoTabs", "kafaTabs", "navTabs"}                     # 도우미는 탭 번호만 기억(읽은 값은 없음)


def test_helper_waits_for_a_click_on_the_list_and_then_pushes(helper):
    """표를 아직 안 눌렀으면(지금 표 없음) 위하고 화면에 안내 → 목록 줄을 누르면 바로 읽어 kafa 로."""
    lazy = LIST.replace('<div id="g"></div>', '<button id="q">조회</button><div id="g" style="width:300px;height:100px"></div>').replace(
        "window.Grids = {getActiveGrid: () => g};",
        "let act = null; window.Grids = {getActiveGrid: () => act}; document.getElementById('g').addEventListener('mousedown', () => { act = g; });")
    w = helper.wehago(lazy)
    k = helper.kafa()
    k.wait_for_timeout(300)
    k.evaluate("() => readGrid('고객A', '', 'intake', '')")
    k.wait_for_function("() => /한 번 눌러 주세요/.test(document.querySelector('#banner-wrap').innerText)", timeout=15000)
    assert "누르면 바로 읽어" in w.inner_text("body")
    w.click("#q")                                                                   # 먼저 조회 단추를 눌러도 기다림은 그대로
    w.wait_for_timeout(600)
    assert not list((helper.ctx.base / "_내부" / "대조").glob("고객A/위하고표_*.json"))
    w.click("#g")
    k.wait_for_function("() => /읽어 넣었습니다/.test(document.querySelector('#banner-wrap').innerText)", timeout=15000)
    w.wait_for_function("() => /kafa: .*고객A/.test(document.body.innerText)", timeout=10000)


def test_helper_toolbar_reads_this_tab_and_trusts_the_chosen_client(helper):
    """도구 막대 단추(readTab) — 이 탭을 읽어 kafa 로. kafa 에서 고른 수임처와 화면 회사가 달라도 고른 수임처로 넣고 알린다(2026-12-19 사용자)."""
    w = helper.wehago()
    k = helper.kafa()
    k.wait_for_timeout(300)
    tab = helper.sw.evaluate("chrome.storage.session.get('wehagoTabs').then((v) => v.wehagoTabs[0])")
    r = helper.sw.evaluate(f"readTab({tab})")
    assert r["ok"] and any(e["kind"] == "cards" for e in r["events"])
    w.wait_for_function("() => /kafa: .*고객A/.test(document.body.innerText)", timeout=10000)
    k.evaluate("() => readGrid('고객B', '', 'intake', '')")                          # 위하고에는 고객A 가 열려 있다
    k.wait_for_function("() => /확인할 것이 있습니다/.test(document.querySelector('#banner-wrap').innerText)", timeout=15000)
    assert "'고객A' 로 보이지만" in _banner(k)


def test_without_helper_the_read_request_is_kept_for_the_button(tmp_path, monkeypatch):
    """도우미가 없으면 '위하고 표 읽기'가 읽기 요청을 남기고 단추 안내(콘솔 스크립트도 복사)."""
    ctx = _ctx(tmp_path, monkeypatch)
    r = a.grid_intent(ctx, "고객A", "2026-03", "compare")
    assert r["client"] == "고객A" and a.grid_intent_for(ctx, "고객A")["purpose"] == "compare"
    assert a.grid_intent(ctx, "고객A", "", "nonsense")["purpose"] == "intake"
    with pytest.raises(a.ActionError):
        a.grid_intent(ctx, "고객A", "2026-13", "compare")


def test_a_vendor_number_read_as_the_company_is_dropped(tmp_path, monkeypatch):
    """엔진이 고치기 전에 받은 파일 — 화면의 '열린 회사' 번호가 그 표의 거래처 번호면 회사 번호가 아니다(2026-12-19 실화면:
    맞는 수임처에 넣었는데 '다른 회사'). 비워 두면 고른 수임처 줄에는 들어가고(확인 못 함), 저절로 넣기는 끌어다 놓으라고 한다."""
    ctx = _ctx(tmp_path, monkeypatch)
    raw = _grid(company_bizno="1112223334", purpose="intake", via="console",
                rows=[{"date": "20260310", "vendor": "가게", "total": 1100, "bizno": "111-22-23334"}]).encode("utf-8")
    d = a._read_grid_json(raw)
    assert d["company_bizno"] == "" and d["company_was_vendor"]
    r = a._upload_grid_read(ctx, "고객A", raw)
    assert r["ok"] and not r["checked"] and r["why"] == "no_screen_bizno"
    r = gi.take_push(ctx, raw.decode("utf-8"))
    assert not r["ok"] and "읽지 못해" in r["events"][-1]["text"]


def test_console_file_goes_to_the_client_kafa_made_it_for(tmp_path, monkeypatch):
    """kafa 가 수임처를 알고 만든 콘솔 스크립트의 파일은 화면 번호를 못 읽어도 · 달라도 그 수임처로(일회 번호를 kafa 가 기억 — 스크립트엔 이름 없음).
    단추 파일처럼 모르는 것은 번호를 못 읽었을 때 30분 안에 '위하고 표 읽기'를 누른 수임처로(2026-12-19 사용자)."""
    ctx = _ctx(tmp_path, monkeypatch)
    run = a.wehago_read_script(ctx, "고객B", "", "intake")["run"]
    assert a.run_owner(ctx, run)["client"] == "고객B" and "고객B" not in a.wehago_read_script(ctx, "고객B", "", "intake")["script"]
    assert gi.take_push(ctx, _grid(run=run, purpose="intake", via="console", company_bizno=""))["ok"]
    assert list((ctx.base / "_내부" / "대조" / "고객B").glob("위하고표_*.json"))
    r = gi.take_push(ctx, _grid(purpose="button", company_bizno=""))                   # 모르는 단추 파일 · 요청 없음
    assert not r["ok"]
    a.grid_intent(ctx, "고객B", "", "intake")
    now = _now_iso()
    r = gi.take_push(ctx, _grid(purpose="button", company_bizno="", read_at=now))
    assert r["ok"] and any("방금 kafa 에서" in e["text"] for e in r["events"])
    a.grid_intent(ctx, "", "", "intake")                                                 # 그 뒤 수임처 없이 눌렀다 — 짐작하지 않는다
    assert not gi.take_push(ctx, _grid(purpose="button", company_bizno="", read_at=_now_iso()))["ok"]


def test_inferred_owner_never_overrides_an_exact_other_client_and_guesses_only_later_reads(tmp_path, monkeypatch):
    """(검토) 같은 콘솔 스크립트를 다른 회사 화면에서 다시 쓰면 — 화면 번호가 등록된 다른 수임처와 정확히 맞으면 그 수임처로(앞 수임처를 덮지 않음).
    짐작(방금 누른 수임처)은 누른 뒤에 읽은 파일만 · 등록된 수임처만 · 실패하면 '넣었습니다' 알림을 내지 않는다."""
    ctx = _ctx(tmp_path, monkeypatch)
    run = a.wehago_read_script(ctx, "고객A", "", "intake")["run"]
    r = gi.take_push(ctx, _grid(run=run, purpose="intake", via="console", company_bizno="2222222227"))   # 화면은 고객B
    assert r["ok"] and list((ctx.base / "_내부" / "대조" / "고객B").glob("위하고표_*.json"))
    assert not list((ctx.base / "_내부" / "대조").glob("고객A/위하고표_*.json"))
    a.grid_intent(ctx, "고객A", "", "intake")
    at = ctx.grid_intent["고객A"]["at"]
    import datetime as _dt
    before = _dt.datetime.fromtimestamp(at - 120, _dt.timezone.utc).isoformat().replace("+00:00", "Z")
    after = _dt.datetime.fromtimestamp(at + 5, _dt.timezone.utc).isoformat().replace("+00:00", "Z")
    assert not gi.take_push(ctx, _grid(purpose="button", company_bizno="", read_at=before))["ok"]    # 누르기 전에 읽은 표
    assert gi.take_push(ctx, _grid(purpose="button", company_bizno="", read_at=after))["ok"]
    ctx.grid_intent = {"없어진수임처": {**ctx.grid_intent["고객A"], "seq": 99}}                      # 이름을 바꿨거나 지운 수임처
    assert not gi.take_push(ctx, _grid(purpose="button", company_bizno="", read_at=after))["ok"]
    monkeypatch.setattr(a, "_save_grid_read", lambda *x, **k: (_ for _ in ()).throw(a.ActionError("저장 실패")))
    before_ids = gi.events(ctx)["events"][-1]["id"]
    with pytest.raises(a.ActionError):
        gi.take_push(ctx, _grid(purpose="intake", via="ext", company_bizno=""), client="고객A")
    assert not [e for e in gi.events(ctx, before_ids)["events"] if "넣었습니다" in e["text"]]            # 실패면 '넣었습니다'가 없다


def test_unknown_table_waits_and_a_person_picks_the_client(tmp_path, monkeypatch):
    """어느 수임처인지 모르는 표 — 내려받기 파일은 그대로 두고 기다리는 표로, 화면 알림 · 자료 넣기에서 수임처를 고르면 그리로 넣고 파일을 지운다.
    도우미가 보낸 것(파일 없음)도 메모리에 두었다가 같은 길로(2026-12-19 사용자: 알림에서 수임처 골라 넣기)."""
    ctx = _ctx(tmp_path, monkeypatch)
    f = ctx.downloads / "kafa_위하고표_20260102-20261102_20261219105947.json"
    f.write_text(_grid(company_bizno="", purpose="button", rows=[{"date": "20260102", "vendor": "가게", "total": 1100},
                                                                  {"date": "20261102", "vendor": "나게", "total": 2200}]), encoding="utf-8")
    assert gi.scan_once(ctx, now=time.time() + 5) == 0 and f.exists()
    ev = gi.events(ctx)["events"][-1]
    assert ev["kind"] == "unknown" and ev["pending"] == f.name and "수임처 골라 넣기" in ev["text"]
    assert gi.pending(ctx)["items"] == [{"id": f.name, "name": f.name, "rows": 2, "span": "20260102-20261102"}]
    with pytest.raises(a.ActionError, match="수임처를 골라"):
        gi.assign(ctx, f.name, "없는수임처")
    r = gi.assign(ctx, f.name, "고객B")
    assert r["ok"] and not f.exists() and gi.pending(ctx)["items"] == []
    assert list((ctx.base / "_내부" / "대조" / "고객B").glob("위하고표_*.json"))
    with pytest.raises(a.ActionError, match="이미 넣었거나"):
        gi.assign(ctx, f.name, "고객B")
    r = gi.take_push(ctx, _grid(company_bizno="", purpose="button"))                    # 도우미 도구 막대 — 수임처 모름
    pid = r["events"][-1]["pending"]
    assert not r["ok"] and pid.startswith("도우미-")
    assert gi.assign(ctx, pid, "고객A")["ok"] and gi.pending(ctx)["items"] == []


def test_picking_twice_or_after_it_went_in_does_not_put_it_in_two_clients(tmp_path, monkeypatch):
    """(검토) 고르는 사이 저절로 들어갔거나 다른 창에서 먼저 골랐으면 하지 않는다 · 파일이 바뀌었으면 넣지 않는다."""
    ctx = _ctx(tmp_path, monkeypatch)
    r = gi.take_push(ctx, _grid(company_bizno="", purpose="button"))
    pid = r["events"][-1]["pending"]
    assert gi.assign(ctx, pid, "고객A")["ok"]
    with pytest.raises(a.ActionError, match="이미 넣었거나"):
        gi.assign(ctx, pid, "고객B")
    assert not list((ctx.base / "_내부" / "대조").glob("고객B/위하고표_*.json"))
    f = ctx.downloads / "kafa_위하고표_20260101-20260131_x.json"
    f.write_text(_grid(company_bizno="", purpose="button"), encoding="utf-8")
    gi.scan_once(ctx, now=time.time() + 5)
    import os
    f.write_text(_grid(company_bizno="", purpose="button", rows=[{"date": "20260105", "vendor": "다른", "total": 9}] * 3), encoding="utf-8")
    os.utime(f, (time.time() + 60, time.time() + 60))
    with pytest.raises(a.ActionError, match="바뀌었습니다"):
        gi.assign(ctx, f.name, "고객B")
    assert f.exists() and f.name not in ctx.grid_seen                                    # 저절로 넣기가 다시 본다


def test_client_found_by_the_tab_title_name_and_file_named_by_the_mapped_bizno(tmp_path, monkeypatch):
    """화면에 회사 사업자번호는 안 보이고 탭 제목이 '신용카드(xx기) - {수임처명}'(2026-12-19 실화면) — 이름으로 수임처를 찾는다
    ((주) · 띄어쓰기 차이는 같게). 콘솔 스크립트는 kafa 에 등록된 그 수임처 사업자번호로 파일 이름(이름은 파일 이름 오류 걱정 — 사용자)."""
    ctx = _ctx(tmp_path, monkeypatch)
    monkeypatch.setattr(a, "clients_overview", lambda ctx: [{"name": "(주) 고객A", "bizno": "987-65-43210"}, {"name": "고객B", "bizno": ""}])
    assert a._name_key("(주) 고객A") == a._name_key("고객A") == a._name_key("주식회사 고객 A")
    r = gi.take_push(ctx, _grid(company_bizno="", company_name="고객B", purpose="button"))
    assert r["ok"] and not [e for e in r["events"] if e["kind"] == "warn"]          # 이름으로 확인 — '확인 못 함' 알림 없음
    assert list((ctx.base / "_내부" / "대조" / "고객B").glob("위하고표_*.json"))
    r = gi.take_push(ctx, _grid(company_bizno="", company_name="(주)고객A", purpose="button"))
    assert r["ok"] and list((ctx.base / "_내부" / "대조").glob("*고객A/위하고표_*.json"))
    r = gi.take_push(ctx, _grid(company_bizno="", company_name="고객B", purpose="intake", via="ext"), client="(주) 고객A")
    assert r["ok"] and any("'고객B' 로 보이지만" in e["text"] for e in r["events"])   # 고른 수임처대로, 다른 회사로 보인다고 알림
    s1 = a.wehago_read_script(ctx, "(주) 고객A", "", "intake")["script"]
    assert '"file_tag": "9876543210"' in s1
    assert '"file_tag"' not in a.wehago_read_script(ctx, "고객B", "", "intake")["script"]   # 번호가 없으면 그대로
    up = a._upload_grid_read(ctx, "고객B", _grid(company_bizno="", company_name="고객B").encode("utf-8"))
    assert up["checked"] and up["why"] == ""


def test_name_matching_is_careful(tmp_path, monkeypatch):
    """(검토) 법인 표시가 다르면 다른 회사 · 정확한 표기가 먼저 · 등록 번호가 화면 번호와 다르면 이름이 같아도 아님 · 같은 이름 둘은 골라 넣기 ·
    고른 수임처가 있고 화면 번호가 아무와도 안 맞아도 멈추지 않는다(NameError 였던 것)."""
    ctx = _ctx(tmp_path, monkeypatch)
    rows = [{"name": "(주)한빛", "bizno": ""}, {"name": "한빛", "bizno": ""}, {"name": "(유)누리", "bizno": ""}, {"name": "가람", "bizno": "111-11-11111"}]
    monkeypatch.setattr(a, "clients_overview", lambda ctx: rows)
    assert a.grid_owners(ctx, {"company_name": "(주)한빛"}) == (["(주)한빛"], "name")       # 정확한 표기가 먼저
    assert a.grid_owners(ctx, {"company_name": "한빛 주식회사"}) == (["(주)한빛"], "name")
    assert a.grid_owners(ctx, {"company_name": "한빛"}) == (["한빛"], "name")
    assert a.grid_owners(ctx, {"company_name": "(주)누리"}) == ([], "")                    # (주) 와 (유) — 다른 회사
    assert a.grid_owners(ctx, {"company_name": "누리"}) == (["(유)누리"], "name")            # 한쪽만 법인 표시 — 같게
    assert a.grid_owners(ctx, {"company_name": "가람", "company_bizno": "2222222227"}) == ([], "")   # 등록 번호가 다름
    assert a.grid_owners(ctx, {"company_name": "가람", "company_bizno": ""}) == (["가람"], "name")
    r = gi.take_push(ctx, _grid(company_bizno="5555555555", company_name="", purpose="intake", via="ext"), client="한빛")
    assert r["ok"] and any("다르지만" in e["text"] or "확인하지 못했지만" in e["text"] for e in r["events"])   # 멈추지 않는다
    rows.append({"name": "한빛 ", "bizno": ""})                                            # 같은 이름 둘(띄어쓰기만 다름)
    r = gi.take_push(ctx, _grid(company_bizno="", company_name="한빛", purpose="button"))
    assert not r["ok"] and "둘 이상" in r["events"][-1]["text"] and r["events"][-1]["pending"]


def test_unknown_file_from_an_old_button_says_to_remake_the_button(tmp_path, monkeypatch):
    """옛 즐겨찾기 단추(탭 제목을 읽기 전 판)로 읽은 파일은 회사를 못 읽는다 — 모른다는 알림에 단추를 새로 만들라고(2026-12-19 실화면)."""
    ctx = _ctx(tmp_path, monkeypatch)
    monkeypatch.setattr(gi, "_engine_now", lambda ctx: "new")
    r = gi.take_push(ctx, _grid(company_bizno="", purpose="button", via="button", engine="old"))
    assert not r["ok"] and "옛 판이라 위하고 탭 제목" in r["events"][-1]["text"]
    r = gi.take_push(ctx, _grid(company_bizno="", purpose="button", via="button", engine="new"))
    assert "옛 판" not in r["events"][-1]["text"]


def test_a_waiting_table_can_be_left_out(tmp_path, monkeypatch):
    """넣지 않기(2026-12-19 사용자: 업로드 안 하는 취소 단추) — 기다리는 표를 버린다. 내려받기 파일은 kafa 휴지통으로, 도우미 것은 메모리에서."""
    ctx = _ctx(tmp_path, monkeypatch)
    f = ctx.downloads / "kafa_위하고표_20260102-20261102_20261219125049.json"
    f.write_text(_grid(company_bizno="", purpose="button"), encoding="utf-8")
    assert gi.scan_once(ctx, now=time.time() + 5) == 0 and f.exists()
    r = gi.discard(ctx, f.name)
    assert r["ok"] and not f.exists() and gi.pending(ctx)["items"] == []
    assert list((ctx.base / "_내부").rglob(f"*{f.stem}*")) or list(ctx.base.rglob(f"*{f.stem}*"))   # 휴지통에 있다
    assert gi.scan_once(ctx, now=time.time() + 10) == 0                                  # 다시 알리지 않는다
    with pytest.raises(a.ActionError, match="이미 넣었거나"):
        gi.discard(ctx, f.name)
    pid = gi.take_push(ctx, _grid(company_bizno="", purpose="button"))["events"][-1]["pending"]
    assert gi.discard(ctx, pid)["ok"] and gi.pending(ctx)["items"] == []
