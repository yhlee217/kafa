"""위하고 콘솔 통로(kafa/fetch/console.py) — Claude 에 넘어가는 결과는 가린 것뿐. 가짜 창 · 합성 값만."""
import threading

import openpyxl

from kafa.fetch import console


class Frame:
    def __init__(self, result=None, boom=False):
        self.result, self.boom, self.url = result, boom, "https://smarta.wehago.com/#/smarta/account"
        self.scripts = []

    def evaluate(self, js, *_a):
        self.scripts.append(js)
        if js.strip().startswith("() => { window.__kafa"):
            return True
        if self.boom:
            raise RuntimeError("ReferenceError: grid is not defined (가상상사)")
        return self.result


class Page:
    def __init__(self, frame):
        self.frames = [frame]
        self.context = type("C", (), {"pages": [self]})()
        self.url = frame.url

    def is_closed(self):
        return False

    def title(self):
        return "거래처등록 - 가상상사"


ROWS = {"headers": ["Code", "거래처명", "사업자번호"], "rows": [["005925", "가상문구", "222-22-22227"], ["005926", "(주)나상사", "2222222227"]],
        "count": 2}


def test_mask_hides_values_but_keeps_structure():
    m = console.mask_value({**ROWS, "cls": "rg-grid-cell", "amount": 1234567, "code": 811}, ["가상상사"])
    assert m["headers"] == ["Code", "거래처명", "사업자번호"] and m["cls"] == "rg-grid-cell" and m["code"] == 811
    assert m["rows"][0] == ["######", "가***", "###-##-#####"] and m["rows"][1][1] == "‹이름›" and m["amount"] == "#######"
    assert console.mask_value("가상상사 회계", ["가상상사"]) == "‹이름› 회계" or "가상상사" not in console.mask_value("가상상사 회계", ["가상상사"])


def test_js_result_and_errors_come_back_masked(tmp_path):
    fr = Frame(ROWS)
    res = console.handle(Page(fr), {"kind": "js", "js": "return 1"}, base=tmp_path, names=["가상상사"])
    assert res["ok"] and "가상문구" not in str(res) and res["result"]["count"] == 2
    assert any(x.startswith("async () => {") for x in fr.scripts)            # 본문만 줘도 함수로 감싼다
    bad = console.handle(Page(Frame(boom=True)), {"kind": "js", "js": "grid"}, base=tmp_path, names=["가상상사"])
    assert not bad["ok"] and "가상상사" not in bad["error"] and "ReferenceError" in bad["error"]
    tabs = console.handle(Page(fr), {"kind": "tabs"}, base=tmp_path, names=["가상상사"])
    assert "가상상사" not in str(tabs)


def test_save_writes_the_real_values_locally_and_returns_counts_only(tmp_path):
    res = console.handle(Page(Frame(ROWS)), {"kind": "save", "js": "return 1", "client": "가상상사", "name": "거래처등록_일반"},
                         base=tmp_path, names=["가상상사"])
    assert res["ok"] and res["rows"] == 2 and "가상상사" not in str(res) and "가상문구" not in str(res)
    f = tmp_path / "6_기초정보" / "가상상사" / "가상상사_거래처등록_일반.xlsx"
    rows = list(openpyxl.load_workbook(f).active.values)
    assert rows[0] == ("Code", "거래처명", "사업자번호") and rows[1][1] == "가상문구"     # 파일에는 실제 값
    bad = console.handle(Page(Frame([1, 2])), {"kind": "save", "js": "x", "client": "가상상사"}, base=tmp_path)
    assert not bad["ok"] and "headers" in bad["error"]


def test_bridge_over_http_runs_requests_on_the_window_thread(tmp_path):
    fr = Frame({"n": 3})
    bridge = console.Bridge(Page(fr), base=tmp_path, names=["가상상사"])
    srv = console.make_server(bridge, 0)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    t = threading.Thread(target=bridge.loop, daemon=True)
    t.start()
    try:
        assert console.send({"kind": "js", "js": "return 3"}, port) == {"ok": True, "result": {"n": 3}}
        assert console.send({"kind": "quit"}, port)["ok"]
        t.join(3)
        assert not t.is_alive()
    finally:
        srv.shutdown()
        srv.server_close()
    assert "켜져 있지 않습니다" in console.send({"kind": "js", "js": "1"}, port)["error"]


def test_cli_lists_clients_by_number_without_names(tmp_path, capsys):
    from kafa import collect
    from kafa.desk import Paths
    from kafa.screen import actions as a
    from kafa.screen.server import Ctx
    base = tmp_path / "kafa"
    Paths(base).ensure()
    a.client_save(Ctx(base=base), "가상상사", {"client_type": "corporate"}, new=True)
    assert collect.main(["list", "--base", str(base)]) == 0
    out = capsys.readouterr().out
    assert "1. 가***" in out and "가상상사" not in out
    assert collect.main(["run", "--no", "9", "--base", str(base)]) == 2


def _browser():
    pw_api = __import__("pytest").importorskip("playwright.sync_api")
    pw = pw_api.sync_playwright().start()
    try:
        return pw, pw.chromium.launch()
    except Exception:  # noqa: BLE001
        pw.stop()
        __import__("pytest").skip("Chromium 없음")


FORM = """<body><input id="code"><input id="name"><button id="save" onclick="window.saved=(window.saved||0)+1">저장</button>
<button id="next" onclick="window.nexted=1">다음</button></body>"""


def test_save_is_for_people_only_and_values_come_from_the_local_file(tmp_path):
    """저장 · 전송은 사람만 — 스크립트 클릭 · 프로그램 클릭이 저장 버튼에 닿으면 막고, 넣는 값은 이 PC 의 파일에서(출력에 없음)."""
    f = tmp_path / "값.xlsx"
    wb = openpyxl.Workbook()
    for r in (["계정코드", "거래처"], [811, "가상문구"], [813, "나상사"]):
        wb.active.append(r)
    wb.save(f)
    pw, b = _browser()
    try:
        page = b.new_context().new_page()
        page.set_content(FORM)
        words = ["저장", "전송"]
        js = ("const d = __kafa.data; document.getElementById('code').value = d[1]['계정코드'];"
              "document.getElementById('save').click(); document.getElementById('next').click(); return d.length;")
        res = console.handle(page, {"kind": "js", "js": js, "data": str(f)}, base=tmp_path, names=["가상상사"], words=words)
        assert res["ok"] and res["result"] == 2 and res["data"] == {"rows": 2, "columns": ["계정코드", "거래처"]}
        assert "가상문구" not in str(res) and "813" not in str(res)                   # 값은 돌려주지 않는다
        assert page.evaluate("document.getElementById('code').value") == "813"
        assert page.evaluate("window.saved") is None and page.evaluate("window.nexted") == 1   # 저장은 막고 다른 버튼은 그대로
        assert res["blocked"] and "저장" in res["blocked"][0]
        # 프로그램이 저장 버튼 자리를 누르려 하면 거절, 칸을 누르고 파일의 값을 친다
        box = page.query_selector("#save").bounding_box()
        no = console.handle(page, {"kind": "click", "x": box["x"] + 5, "y": box["y"] + 5}, base=tmp_path, words=words)
        assert not no["ok"] and "사람이 직접" in no["error"] and page.evaluate("window.saved") is None
        ok = console.handle(page, {"kind": "click", "selector": "#name"}, base=tmp_path, words=words)
        assert ok["ok"]
        typed = console.handle(page, {"kind": "keys", "data": str(f), "value_ref": "2:거래처", "keys": ["Tab"]}, base=tmp_path, words=words)
        assert typed == {"ok": True, "typed_chars": 3} and page.evaluate("document.getElementById('name').value") == "나상사"
        bad = console.handle(page, {"kind": "keys", "keys": ["Control+S"]}, base=tmp_path, words=words)
        assert not bad["ok"] and "보내지 않습니다" in bad["error"]
        # 사람이 직접 누르는 저장은 그대로 된다(신뢰된 클릭)
        page.click("#save")
        assert page.evaluate("window.saved") == 1
    finally:
        b.close()
        pw.stop()
