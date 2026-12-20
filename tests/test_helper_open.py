"""kafa 도우미 — '위하고에서 열기'(2026-12-20 사용자: "도우미에 넣기"). 진짜 Chromium 에 도우미를 넣고 가짜 위하고 화면으로:
수임처 목록에서 이름을 넣고 그 줄의 '회계' → 열린 회계 탭에서 팝업 닫기 · '신용카드' 메뉴 → 신용카드 화면. 합성 이름만."""
import pytest

from kafa.screen import actions as a
from tests.test_grid_read_paths import helper  # noqa: F401 — 같은 진짜 Chromium + 도우미 + kafa 화면

LIST = """<!doctype html><html><head><meta charset="utf-8"><title>WEHAGO</title></head><body>
<input id="s" placeholder="회사명 또는 사업자번호">
<div id="list"></div>
<script>
const rows = [{cno: '101', name: '고객A'}, {cno: '202', name: '고객B'}, {cno: '303', name: '고객A지점'}];
document.getElementById('s').addEventListener('input', (e) => {
  const v = e.target.value, box = document.getElementById('list');
  box.innerHTML = '';
  rows.filter((r) => r.name.includes(v)).forEach((r) => {
    const d = document.createElement('div');
    d.innerHTML = `<span><a id="tooltip_${r.cno}" href="#">${r.name}</a></span><button class="acc">회계</button><button class="pay">급여</button>`;
    d.querySelector('.acc').onclick = () => { window.opened = r.cno; OPEN('https://smarta.wehago.com/acc/' + r.cno); };
    d.querySelector('.pay').onclick = () => { window.wrongClick = true; };
    box.appendChild(d);
  });
});
const OPEN = (u) => window.open(u);
__EXTRA__
</script></body></html>"""

LEDGER = """<!doctype html><html><head><meta charset="utf-8"><title>위하고 회계</title></head><body>
<button class="btn_new_space">__NAME__</button>
<div role="dialog" id="pop"><p>새 기능 안내</p><button onclick="document.getElementById('pop').remove(); window.popClosed = true">닫기</button></div>
<div role="dialog" id="pop2"><button onclick="window.saved2 = true"><span>저장 후</span> <span>닫기</span></button></div>
<nav><ul><li><a href="#" id="menu" onclick="show(); return false;">신용카드</a></li></ul> <button onclick="window.saved = true">저장</button></nav>
<div id="screen"></div>
<script>
function show() { document.getElementById('screen').innerHTML =
  '<div id="SAOSearchMain"><button class="LUX_basic_btn Default basic">조회</button></div>'; window.shown = true; }
</script></body></html>"""


def _routes(h, *, extra="", names=None, login_after_ms=0):
    names = names or {"101": "(주)고객A", "202": "고객B", "303": "고객A지점"}
    body = LIST.replace("__EXTRA__", extra)
    if login_after_ms:                                  # 로그인 전 — 잠시 뒤 목록(검색 칸)이 나타난다(같은 탭 안에서 화면이 바뀜)
        body = body.replace('<input id="s"', '<input id="s" style="display:none"').replace(
            "const OPEN", f"setTimeout(() => {{ document.getElementById('s').style.display = ''; }}, {login_after_ms});\nconst OPEN")
    h.bc.route("https://www.wehago.com/**", lambda r: r.fulfill(status=200, body=body, content_type="text/html; charset=utf-8"))

    def ledger(r):
        cno = r.request.url.rstrip("/").rsplit("/", 1)[-1]
        r.fulfill(status=200, body=LEDGER.replace("__NAME__", names.get(cno, "다른회사")), content_type="text/html; charset=utf-8")
    h.bc.route("https://smarta.wehago.com/**", ledger)


def _cfg_links(monkeypatch, links):
    import kafa.screen.wehago_clients as wc
    monkeypatch.setattr(wc, "load_links", lambda: links)


def _page(h, url):
    for p in h.bc.pages:
        if p.url.startswith(url):
            return p
    return None


def _wait_page(h, url, ms=15000):
    import time
    end = time.time() + ms / 1000
    while time.time() < end:
        p = _page(h, url)
        if p:
            return p
        h.bc.pages[0].wait_for_timeout(200)
    raise AssertionError(f"{url} 탭이 열리지 않음")


def _banner(p):
    return p.locator("#banner-wrap").inner_text()


def test_open_cfg_is_data_from_the_screen_settings(tmp_path, monkeypatch):
    """서버가 넘기는 것은 데이터뿐 — 실화면 설정의 글자 · 위치(Playwright 전용 문법은 뺌) · 수임처코드 · 사람만 누르는 단추 글자."""
    from kafa.screen.server import Ctx
    monkeypatch.setattr(a, "clients_overview", lambda ctx: [{"name": "고객A"}])
    _cfg_links(monkeypatch, {"고객A": {"cno": "101"}})
    c = a.wehago_open_cfg(Ctx(base=tmp_path), "고객A")
    assert c["client"] == "고객A" and c["cno"] == "101" and c["open_button"] == "회계"
    assert all(":has-text" not in s and "text=" not in s for s in c["search_input"] + c["ledger_ready"] + c["name_display"])
    assert c["ledger_ready"] and c["search_input"] and "저장" in c["human_only"] and c["dashboard_url"].startswith("https://")
    with pytest.raises(a.ActionError):
        a.wehago_open_cfg(Ctx(base=tmp_path), "없는곳")


def test_helper_opens_the_client_from_a_new_list_tab_to_the_card_screen(helper, monkeypatch):  # noqa: F811
    """목록 탭이 없으면 새 탭으로 열고 → 이름을 넣고 그 줄(수임처코드)의 '회계' → 회계 탭에서 팝업 닫고 '신용카드' → kafa 에 알림."""
    _cfg_links(monkeypatch, {"고객A": {"cno": "101"}})
    _routes(helper)
    k = helper.kafa()
    k.wait_for_timeout(300)
    k.evaluate("() => openWehagoClient('고객A')")
    k.wait_for_function("() => /신용카드 화면을 열었습니다/.test(document.querySelector('#banner-wrap').innerText)", timeout=30000)
    lst = _page(helper, "https://www.wehago.com")
    led = _page(helper, "https://smarta.wehago.com/acc/101")
    assert lst and led
    assert lst.evaluate("document.getElementById('s').value") == "고객A"
    assert lst.evaluate("window.opened") == "101" and lst.evaluate("window.wrongClick") is None   # 이름이 겹쳐도(고객A지점) 코드로 그 줄만
    assert led.evaluate("window.popClosed") and led.evaluate("window.shown") and led.evaluate("window.saved") is None   # 저장은 누르지 않음
    assert led.evaluate("window.saved2") is None                                    # '저장 후 닫기' 안의 '닫기'도 누르지 않음
    assert "고객A" in _banner(k)
    stored = helper.sw.evaluate("chrome.storage.session.get(null)")
    assert "navPlan" not in stored                                                  # 끝나면 여는 중을 잊는다


def test_helper_waits_for_login_and_opens_a_popup_blocked_tab_itself(helper, monkeypatch):  # noqa: F811
    """로그인 전(검색 칸 없음)이면 기다렸다가 이어서 · '회계'가 연 새 창이 팝업 차단에 막히면 그 주소를 도우미가 새 탭으로 연다.
    수임처코드가 없으면 이름이 하나만 맞는 줄로."""
    _cfg_links(monkeypatch, {})
    _routes(helper, extra="window.open = () => null;", login_after_ms=2500)     # 팝업 차단을 흉내
    k = helper.kafa()
    k.wait_for_timeout(300)
    k.evaluate("() => openWehagoClient('고객B')")
    k.wait_for_function("() => /로그인/.test(document.querySelector('#banner-wrap').innerText)", timeout=20000)
    k.wait_for_function("() => /신용카드 화면을 열었습니다/.test(document.querySelector('#banner-wrap').innerText)", timeout=40000)
    assert _page(helper, "https://smarta.wehago.com/acc/202")


def test_helper_says_when_the_name_is_ambiguous_or_the_screen_shows_another_company(helper, monkeypatch):  # noqa: F811
    """코드 없이 같은 이름이 둘이면 누르지 않고 알림 · 연 화면의 회사가 다르면 확인하라고 알림."""
    _cfg_links(monkeypatch, {"고객A": {"cno": "101"}})
    _routes(helper, names={"101": "전혀다른상사"})
    k = helper.kafa()
    k.wait_for_timeout(300)
    k.evaluate("() => openWehagoClient('고객A')")
    k.wait_for_function("() => /확인할 것이 있습니다/.test(document.querySelector('#banner-wrap').innerText)", timeout=30000)
    assert "보이지 않습니다" in _banner(k)


def test_old_helper_or_no_helper_gets_guidance_not_an_error(tmp_path, monkeypatch):
    """도우미가 없거나 옛 판(0.1)이면 열지 않고 안내만 — 화면 함수 단위(브라우저 없이 글자만 확인)."""
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "kafa" / "screen" / "app.html").read_text(encoding="utf-8")
    assert 'const EXT_OPEN = "0.2.0"' in src and "edge://extensions" in src
    import json
    m = json.loads((Path(__file__).resolve().parents[1] / "kafa" / "extension" / "manifest.json").read_text(encoding="utf-8"))
    assert tuple(map(int, m["version"].split("."))) >= (0, 2, 0)


def test_helper_does_not_guess_between_two_rows_with_the_same_name(helper, monkeypatch):  # noqa: F811
    """수임처코드가 없는데 목록에 같은 이름이 둘이면 누르지 않고 kafa 에 알린다(다른 수임처를 열지 않게)."""
    _cfg_links(monkeypatch, {})
    _routes(helper, extra="rows.push({cno: '404', name: '고객B'});")
    k = helper.kafa()
    k.wait_for_timeout(300)
    k.evaluate("() => openWehagoClient('고객B')")
    k.wait_for_function("() => /열지 못했습니다/.test(document.querySelector('#banner-wrap').innerText)", timeout=30000)
    assert "같은 이름이 둘 이상" in _banner(k)
    assert _page(helper, "https://www.wehago.com").evaluate("window.opened") is None
    assert "navPlan" not in helper.sw.evaluate("chrome.storage.session.get(null)")


def test_screen_has_no_two_top_level_functions_with_one_name():
    """같은 이름의 함수가 둘이면 뒤엣것이 앞엣것을 덮는다 — '위하고에서 열기'가 왼쪽 막대 '위하고' 단추를 덮은 일(2026-12-20)."""
    import re
    from collections import Counter
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "kafa" / "screen" / "app.html").read_text(encoding="utf-8")
    names = re.findall(r"^(?:async )?function ([A-Za-z0-9_]+)", src, re.M)
    assert [n for n, c in Counter(names).items() if c > 1] == []



def _short_waits(monkeypatch, ms=3000):
    orig = a.wehago_open_cfg

    def short(ctx, client):
        c = orig(ctx, client)
        c["wait"] = dict(c["wait"], row_wait_ms=ms)
        return c
    monkeypatch.setattr(a, "wehago_open_cfg", short)


def test_a_second_press_wins_and_the_first_late_failure_is_dropped(helper, monkeypatch):  # noqa: F811
    """앞서 누른 열기(못 찾고 기다리는 중)가 늦게 실패해도 뒤에 누른 열기를 지우지 않는다(반박 검토)."""
    _cfg_links(monkeypatch, {"고객A": {"cno": "999"}})
    _short_waits(monkeypatch)
    _routes(helper, extra="rows.splice(0, 1);")                                   # 목록에 고객A 가 없다 — 3초 기다리다 실패
    k = helper.kafa()
    k.wait_for_timeout(300)
    k.evaluate("() => openWehagoClient('고객A')")
    _wait_page(helper, "https://www.wehago.com")
    k.wait_for_timeout(1200)
    k.evaluate("() => openWehagoClient('고객B')")
    k.wait_for_function("() => /신용카드 화면을 열었습니다/.test(document.querySelector('#banner-wrap').innerText)", timeout=30000)
    k.wait_for_timeout(4000)                                                     # 고객A 의 늦은 실패가 와도
    assert "열지 못했습니다" not in _banner(k)
    assert _page(helper, "https://smarta.wehago.com/acc/202").evaluate("window.shown")


def test_a_row_without_the_button_does_not_press_the_next_row(helper, monkeypatch):  # noqa: F811
    """그 수임처 줄에 '회계' 단추가 없으면 옆 줄 단추를 누르지 않고 못 찾았다고 알린다(반박 검토)."""
    _cfg_links(monkeypatch, {})
    _short_waits(monkeypatch)
    _routes(helper, extra="document.getElementById('s').addEventListener('input', () => { const t = document.getElementById('tooltip_202'); "
                          "if (t) { const b = t.closest('div').querySelector('.acc'); if (b) b.remove(); } });")
    k = helper.kafa()
    k.wait_for_timeout(300)
    k.evaluate("() => openWehagoClient('고객B')")
    k.wait_for_function("() => /열지 못했습니다/.test(document.querySelector('#banner-wrap').innerText)", timeout=30000)
    assert "찾지 못했습니다" in _banner(k)
    assert _page(helper, "https://www.wehago.com").evaluate("window.opened") is None


def test_a_longer_name_on_screen_is_not_taken_as_the_same_company(helper, monkeypatch):  # noqa: F811
    """'고객A' 를 열었는데 화면이 '고객A지점'이면 같은 회사로 보지 않는다(반박 검토)."""
    _cfg_links(monkeypatch, {"고객A": {"cno": "101"}})
    _routes(helper, names={"101": "고객A지점"})
    k = helper.kafa()
    k.wait_for_timeout(300)
    k.evaluate("() => openWehagoClient('고객A')")
    k.wait_for_function("() => /확인할 것이 있습니다/.test(document.querySelector('#banner-wrap').innerText)", timeout=30000)


def test_login_that_reloads_the_page_still_continues(helper, monkeypatch):  # noqa: F811
    """로그인 · 이메일 인증 뒤 목록 탭이 통째로 새로 읽혀도(기다리던 도우미 스크립트가 죽어도) 새로 읽힌 목록에서 이어서 연다(반박 검토)."""
    _cfg_links(monkeypatch, {"고객B": {"cno": "202"}})
    reload_js = ("if (!sessionStorage.getItem('in')) { document.getElementById('s').style.display = 'none'; "
                 "setTimeout(() => { sessionStorage.setItem('in', '1'); location.reload(); }, 2500); }")
    _routes(helper, extra=reload_js)
    k = helper.kafa()
    k.wait_for_timeout(300)
    k.evaluate("() => openWehagoClient('고객B')")
    k.wait_for_function("() => /로그인/.test(document.querySelector('#banner-wrap').innerText)", timeout=20000)
    k.wait_for_function("() => /신용카드 화면을 열었습니다/.test(document.querySelector('#banner-wrap').innerText)", timeout=40000)
    assert _page(helper, "https://smarta.wehago.com/acc/202")


def test_row_with_a_code_prefix_and_a_merged_name_still_opens(helper, monkeypatch):  # noqa: F811
    """2026-12-20 사용자: 이름을 합쳤던 수임처(갈비왕 같은 곳)가 안 열림 — 위하고 목록 이름은 '[(109)] 갈비왕'처럼 앞에 번호가 붙고,
    합친 수임처는 kafa 이름과 위하고 이름이 다르다. 앞 번호는 떼고 맞추고, 수임처관리 가져오기 때 남긴 위하고 이름으로 찾는다."""
    _cfg_links(monkeypatch, {})
    _routes(helper, extra="rows[1].name = '[(109)] 고객B';")
    k = helper.kafa()
    k.wait_for_timeout(300)
    k.evaluate("() => openWehagoClient('고객B')")
    k.wait_for_function("() => /신용카드 화면을 열었습니다/.test(document.querySelector('#banner-wrap').innerText)", timeout=30000)
    assert _page(helper, "https://www.wehago.com").evaluate("window.opened") == "202"


def test_merged_client_is_searched_by_its_wehago_name(helper, monkeypatch):  # noqa: F811
    """합친 수임처 — kafa 이름 고객B, 위하고 목록 이름 '[(7)] 나다상사'(수임처관리 가져오기 때 남김). 그 이름으로 찾고 화면 회사도 그것으로 본다."""
    _cfg_links(monkeypatch, {"고객B": {"name": "[(7)] 나다상사"}})
    _routes(helper, extra="rows[1].name = '[(7)] 나다상사';", names={"202": "나다상사"})
    k = helper.kafa()
    k.wait_for_timeout(300)
    k.evaluate("() => openWehagoClient('고객B')")
    k.wait_for_function("() => /화면을 열었습니다|열지 못했습니다/.test(document.querySelector('#banner-wrap').innerText)", timeout=30000)
    lst = _page(helper, "https://www.wehago.com")
    assert lst and "열지 못했습니다" not in _banner(k), _banner(k)
    assert lst.evaluate("document.getElementById('s').value") == "나다상사"           # 앞 번호를 뗀 위하고 이름으로 검색
    assert "확인할 것" not in _banner(k)                                              # 화면 회사(나다상사)도 그 수임처로 본다
    assert _page(helper, "https://smarta.wehago.com/acc/202")


def test_open_cfg_sends_the_wehago_name_for_search_and_matching(tmp_path, monkeypatch):
    from kafa.desk import Paths
    from kafa.screen import actions as a
    from kafa.screen.server import Ctx
    base = tmp_path / "kafa"
    Paths(base).ensure()
    ctx = Ctx(base=base)
    a.client_save(ctx, "갈비왕", {}, new=True)
    _cfg_links(monkeypatch, {"갈비왕": {"name": "[(109)] 갈비왕 본점"}})
    cfg = a.wehago_open_cfg(ctx, "갈비왕")
    assert cfg["search"] == "갈비왕 본점" and cfg["names"] == ["갈비왕", "[(109)] 갈비왕 본점"] and cfg["loose"] == ["갈비왕 본점", "갈비왕"]
    assert a._same_company("갈비왕 본점", "[(109)] 갈비왕 본점")
    # 앞 번호만 다른 두 사업자(kafa 가 앞 번호를 남긴 이름) — 뗀 이름으로는 맞추지 않는다(다른 곳을 열거나 받지 않게 — 반박 검토)
    a.client_save(ctx, "[(110)] 갈비왕 본점", {}, new=True)
    _cfg_links(monkeypatch, {"갈비왕": {"name": "[(109)] 갈비왕 본점"}})
    assert a._wehago_names(ctx, "갈비왕") == (["갈비왕", "[(109)] 갈비왕 본점"], [])
    assert a._wehago_names(ctx, "[(110)] 갈비왕 본점") == (["[(110)] 갈비왕 본점"], [])


VIRTUAL = """
const s0 = document.getElementById('s'); const s1 = s0.cloneNode(true); s0.replaceWith(s1);        // 검색이 걸러지지 않는다
const all = []; for (let i = 0; i < 200; i++) all.push({cno: String(1000 + i), name: '가상' + i});
all.push({cno: '202', name: '고객B'});
const vbox = document.getElementById('list'); vbox.style.cssText = 'height:300px;overflow-y:auto;position:relative';
const inner = document.createElement('div'); inner.style.cssText = 'position:relative;height:' + (all.length * 30) + 'px'; vbox.appendChild(inner);
const draw = () => { const k0 = Math.floor(vbox.scrollTop / 30); inner.innerHTML = '';
  all.slice(k0, k0 + 12).forEach((r, j) => { const d = document.createElement('div'); d.style.cssText = 'position:absolute;top:' + ((k0 + j) * 30) + 'px';
    d.innerHTML = `<span><a id="tooltip_${r.cno}" href="#">${r.name}</a></span><button class="acc">회계</button>`;
    d.querySelector('.acc').onclick = () => { window.opened = r.cno; OPEN('https://smarta.wehago.com/acc/' + r.cno); }; inner.appendChild(d); }); };
vbox.addEventListener('scroll', draw); draw();
"""


def test_list_that_does_not_filter_and_draws_only_visible_rows_is_scrolled(helper, monkeypatch):  # noqa: F811
    """2026-12-20 실화면: 목록 위쪽 수임처만 열리고 아래는 줄줄이 못 찾음 — 검색이 안 걸러지고 보이는 줄만 그리는 목록이면 아래로 내리며 찾는다."""
    _cfg_links(monkeypatch, {})
    _routes(helper, extra=VIRTUAL)
    k = helper.kafa()
    k.wait_for_timeout(300)
    k.evaluate("() => openWehagoClient('고객B')")
    k.wait_for_function("() => /화면을 열었습니다|열지 못했습니다/.test(document.querySelector('#banner-wrap').innerText)", timeout=60000)
    assert "열지 못했습니다" not in _banner(k), _banner(k)
    assert _page(helper, "https://www.wehago.com").evaluate("window.opened") == "202"


def test_same_name_further_down_a_scrolled_list_is_not_guessed(helper, monkeypatch):  # noqa: F811
    """보이는 줄만 그리는 목록에서 이름으로 찾을 때는 끝까지 보고 — 아래쪽에 같은 이름이 또 있으면 열지 않는다(반박 검토)."""
    _cfg_links(monkeypatch, {})
    _routes(helper, extra=VIRTUAL.replace("all.push({cno: '202', name: '고객B'});",
                                          "all.splice(40, 0, {cno: '202', name: '고객B'}); all.push({cno: '909', name: '고객B'});"))
    k = helper.kafa()
    k.wait_for_timeout(300)
    k.evaluate("() => openWehagoClient('고객B')")
    k.wait_for_function("() => /화면을 열었습니다|열지 못했습니다/.test(document.querySelector('#banner-wrap').innerText)", timeout=60000)
    assert "같은 이름이 둘 이상" in _banner(k)
    assert _page(helper, "https://www.wehago.com").evaluate("window.opened") is None
