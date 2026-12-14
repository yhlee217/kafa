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
    assert fr.scripts[-1].startswith("async () => {")                       # 본문만 줘도 함수로 감싼다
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
