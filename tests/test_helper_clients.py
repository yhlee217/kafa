"""kafa 도우미 — 위하고 수임처관리 목록 읽기(2026-12-20 사용자: 기초정보 채우기를 도우미로). 엔진은 콘솔 글과 같은 파일.
진짜 Chromium + 도우미 + 가짜 수임처관리 화면(화면 데이터 cardInfoData). 합성 이름 · 번호만."""
from pathlib import Path

from kafa.screen import wehago_clients as wc
from tests.test_grid_read_paths import helper  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]

PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>WEHAGO</title></head><body>
<p>전체 2건 조회</p>
<div id="list"><a class="acceptance_card" id="0"><span class="company_kind">법인</span> 가상상사</a>
<a class="acceptance_card" id="1"><span class="company_kind">개인</span> 가상식당</a></div>
<script>
const data = [{nm_krcom: '가상상사', no_biz: '1234567891', yn_private: '0', cno: '501', no_ceosoc: '******-*******'},
              {nm_krcom: '가상식당', no_biz: '3333333336', yn_private: '1', cno: '502'}];
for (const a of document.querySelectorAll('a.acceptance_card')) a['__reactInternalInstance$x1'] = {stateNode: {state: {cardInfoData: data, total: 2}}};
</script></body></html>"""


def test_console_script_and_helper_engine_are_one_file():
    """콘솔 글과 도우미 엔진은 같은 파일(BOOT 만 다름) — 어디로도 보내지 않는다."""
    assert (ROOT / "kafa" / "screen" / "wehago_export.js").read_bytes() == (ROOT / "kafa" / "extension" / "wehago_clients_read.js").read_bytes()
    s = wc.script()
    assert '{"mode": "console"}' in s and "KAFA_BOOT" not in s and '"no_biz"' in s


def test_helper_reads_the_open_client_list_into_the_import_preview(helper):  # noqa: F811
    """'위하고에서 가져오기' › 'kafa 도우미로 읽기' → 열린 수임처관리 화면의 목록을 파일 없이 미리보기로(위하고에서는 누르지 않음)."""
    helper.bc.route("https://www.wehago.com/**", lambda r: r.fulfill(status=200, body=PAGE, content_type="text/html; charset=utf-8"))
    w = helper.bc.new_page()
    w.goto("https://www.wehago.com/#/acceptance")
    k = helper.kafa()
    k.wait_for_timeout(400)
    k.evaluate("() => wehagoClientsDialog()")
    k.get_by_role("button", name="kafa 도우미로 읽기").click()
    k.wait_for_function("() => /읽은 수임처 2곳/.test(document.body.innerText)", timeout=20000)
    assert "주민등록번호가 들어 있습니다" not in k.inner_text("body")           # 파일이 없으니 지우라는 말도 없다
    assert not list(Path(helper.ctx.downloads).glob("*.json"))
    stored = helper.sw.evaluate("chrome.storage.session.get(null)")
    assert set(stored) <= {"wehagoTabs", "kafaTabs", "navTabs"}                # 읽은 값은 저장하지 않는다


def test_helper_says_where_to_go_when_no_list_screen_is_open(helper):  # noqa: F811
    helper.bc.route("https://www.wehago.com/**", lambda r: r.fulfill(status=200, body="<html><body>다른 화면</body></html>", content_type="text/html; charset=utf-8"))
    w = helper.bc.new_page()
    w.goto("https://www.wehago.com/#/main")
    k = helper.kafa()
    k.wait_for_timeout(400)
    k.evaluate("() => wehagoClientsDialog()")
    k.get_by_role("button", name="kafa 도우미로 읽기").click()
    k.wait_for_function("() => /수임처관리' 화면이 없습니다/.test(document.body.innerText)", timeout=20000)
