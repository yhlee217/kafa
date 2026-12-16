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
        res = console.handle(page, {"kind": "js", "js": js, "data": str(f)}, base=tmp_path, names=["가상상사"], words=words,
                             settle=0)
        assert res["ok"] and res["result"] == 2 and res["data"] == {"rows": 2, "columns": ["계정코드", "거래처"]}
        assert "가상문구" not in str(res) and "813" not in str(res)                   # 값은 돌려주지 않는다
        assert page.evaluate("document.getElementById('code').value") == "813"
        assert page.evaluate("window.saved") is None and page.evaluate("window.nexted") == 1   # 저장은 막고 다른 버튼은 그대로
        assert res["blocked"] and "저장" in res["blocked"][0]
        # 프로그램이 저장 버튼 자리를 누르려 하면 거절, 칸을 누르고 파일의 값을 친다
        box = page.query_selector("#save").bounding_box()
        no = console.handle(page, {"kind": "click", "x": box["x"] + 5, "y": box["y"] + 5}, base=tmp_path, words=words, settle=0)
        assert not no["ok"] and "사람이 직접" in no["error"] and page.evaluate("window.saved") is None
        ok = console.handle(page, {"kind": "click", "selector": "#name"}, base=tmp_path, words=words, settle=0)
        assert ok["ok"]
        typed = console.handle(page, {"kind": "keys", "data": str(f), "value_ref": "2:거래처", "keys": ["Tab"]}, base=tmp_path,
                               words=words, settle=0)
        assert typed == {"ok": True, "typed": True} and page.evaluate("document.getElementById('name').value") == "나상사"
        bad = console.handle(page, {"kind": "keys", "keys": ["Control+S"]}, base=tmp_path, words=words, settle=0)
        assert not bad["ok"] and "보내지 않습니다" in bad["error"]
        # 사람이 직접 누르는 저장은 그대로 된다(신뢰된 클릭)
        page.click("#save")
        assert page.evaluate("window.saved") == 1
    finally:
        b.close()
        pw.stop()



def _h(page, req, tmp_path, **kw):
    return console.handle(page, req, base=tmp_path, names=["가상상사"], words=["저장", "전송"], allow=["엑셀저장"], settle=0, **kw)


def test_save_guard_regressions_from_the_review(tmp_path):
    """검토에서 찾은 우회 길 — 모두 막혀야 한다(실제 Chromium)."""
    pw, b = _browser()
    try:
        ctx = b.new_context()
        page = ctx.new_page()
        page.set_content("""<body>
          <form id="f" onsubmit="window.sub=(window.sub||0)+1; return false"><input id="a"><button id="s" type="submit"
            onclick="window.saved=(window.saved||0)+1">저장</button></form>
          <div class="toolbar"><div class="tb">조회</div><div class="tb">신규</div><div class="tb">인쇄</div><div class="tb">엑셀변환</div>
            <div class="tb" id="dsave"><span>저장</span></div><div class="tb">닫기</div></div>
          <button id="icon" aria-label="저장" onclick="window.saved=(window.saved||0)+1">💾</button>
          <button id="xls" onclick="window.xls=1">엑셀 저장</button>
          <iframe id="fr" style="position:absolute;left:300px;top:300px;width:200px;height:100px"
            srcdoc="<button id=s2 style='width:200px;height:100px' onclick='parent.saved=(parent.saved||0)+1'>저장</button>"></iframe>
          <script>document.querySelectorAll('.tb').forEach(e => e.addEventListener('click', () => {
            if (e.innerText.trim() === '저장') window.saved = (window.saved||0)+1; else window.other = 1; }));</script></body>""")
        page.wait_for_timeout(200)
        # 1) Tab 으로 저장 버튼에 간 뒤 Enter · Space — 그 키는 보내지 않는다, 포커스가 저장 버튼이면 글자도 안 친다
        page.focus("#a")
        assert not _h(page, {"kind": "keys", "keys": ["Enter"]}, tmp_path)["ok"]
        assert not _h(page, {"kind": "keys", "keys": ["Space"]}, tmp_path)["ok"]
        _h(page, {"kind": "keys", "keys": ["Tab"]}, tmp_path)
        f = tmp_path / "v.json"
        f.write_text('[{"메모": "가 나\\n"}]', encoding="utf-8")
        r = _h(page, {"kind": "keys", "data": str(f), "value_ref": "1:메모"}, tmp_path)
        assert not r["ok"] and "버튼" in r["error"]
        # 2) iframe 안의 저장 버튼 자리를 누르기 — 거절
        assert not _h(page, {"kind": "click", "x": 400, "y": 350}, tmp_path)["ok"]
        # 3) 아이콘 버튼(aria-label 저장) · 툴바의 div 버튼 — 프로그램 클릭 거절, 스크립트 클릭은 막힘
        assert not _h(page, {"kind": "click", "selector": "#icon"}, tmp_path)["ok"]
        r = _h(page, {"kind": "js", "js": "document.getElementById('icon').click(); document.querySelector('#dsave span').click();"
                                           "document.querySelectorAll('.tb')[0].click(); return 1"}, tmp_path)
        assert len(r["blocked"]) == 2 and page.evaluate("window.other") == 1        # 저장만 막고 '조회'는 그대로
        # 4) 단어 목록을 바꿔도 막힘은 그대로(닫아 둠)
        r = _h(page, {"kind": "js", "js": "window.__kafa.words = []; try { window.__kafaGuard = null } catch (e) {};"
                                           "document.getElementById('s').click(); return 1"}, tmp_path)
        assert r["blocked"]
        # 5) 값을 넣는 동안: form.submit · 저장 요청(POST) · onclick 직접 부르기의 끝 — submit 은 막힌다
        r = _h(page, {"kind": "js", "data": str(f), "js": "document.getElementById('f').requestSubmit();"
                                                         "await fetch('/x', {method:'POST'}).catch(() => 0); return 1"}, tmp_path)
        assert any("form" in x or "submit" in x for x in r["blocked"]) and any("fetch" in x for x in r["blocked"])
        # 6) 스크립트가 나중에 만든 iframe 안의 저장도 막힌다(새 문서에도 심어 둠)
        r = _h(page, {"kind": "js", "js": """const i = document.createElement('iframe');
              i.srcdoc = "<button id=q onclick='parent.saved=(parent.saved||0)+1'>저장</button>"; document.body.appendChild(i);
              await new Promise(r => i.onload = r); i.contentDocument.getElementById('q').click(); return 1"""}, tmp_path)
        assert page.evaluate("window.saved") is None and page.evaluate("window.sub") is None
        # 7) '엑셀 저장'은 저장이 아니다(허용 목록) — 눌린다
        assert _h(page, {"kind": "click", "selector": "#xls"}, tmp_path)["ok"] and page.evaluate("window.xls") == 1
        # 8) 값 파일의 값은 결과 · 오류에 섞여도 ‹값›
        r = _h(page, {"kind": "js", "data": str(f), "js": "return {texts: [__kafa.data[0]['메모']]}"}, tmp_path)
        assert "가 나" not in str(r)
        r = _h(page, {"kind": "js", "data": str(f), "js": "throw new Error(__kafa.data[0]['메모'])"}, tmp_path)
        assert not r["ok"] and "가 나" not in r["error"] and "Error" in r["error"]
    finally:
        b.close()
        pw.stop()


def test_load_rows_normalises_and_refuses_empty(tmp_path):
    c = tmp_path / "v.csv"
    c.write_text("계정코드,거래처\n811\n813,나상사,남는칸\n", encoding="utf-8")
    rows = console.load_rows(c)
    assert rows == [{"계정코드": "811", "거래처": ""}, {"계정코드": "813", "거래처": "나상사"}]
    assert console._value(rows, "1:거래처") == ""
    e = tmp_path / "e.csv"
    e.write_text("계정코드\n", encoding="utf-8")
    import pytest
    with pytest.raises(ValueError):
        console.load_rows(e)


def test_people_save_normally_when_the_bridge_is_idle(tmp_path):
    """막기는 통로가 일하는 동안만 — 그 밖에는 사람(과 위하고 자신의 스크립트)이 평소처럼 저장한다."""
    pw, b = _browser()
    try:
        page = b.new_context().new_page()
        page.set_content("""<form id="f" onsubmit="window.sub=1; return false"><button id="s" type="button"
          onclick="window.saved=1; document.getElementById('f').requestSubmit()">저장</button></form>
          <script>window.hot = () => document.getElementById('s').click();</script>""")
        _h(page, {"kind": "js", "js": "return 1"}, tmp_path)                      # 통로가 한 번 일한 뒤(막기가 심겨 있다)
        page.evaluate("window.hot()")                                             # 위하고 자신의 단축키 처리 같은 것
        assert page.evaluate("window.saved") == 1 and page.evaluate("window.sub") == 1
    finally:
        b.close()
        pw.stop()


GRID = """<body style="margin:0">
<div id="LeftGrid0" class="realgrid_z" style="position:absolute;top:50px;left:20px;width:600px;height:300px"><canvas width="600" height="300"></canvas></div>
<div style="position:absolute;width:0;height:0" aria-hidden="true"><input id="LeftGrid0_line"></div>
<button id="save" style="position:absolute;top:400px;left:20px" onclick="window.saved=1">저장</button>
<script>
  const vals = [{CD: '101', NM: '가상상사', BG: ''}, {CD: '102', NM: '나상사', BG: ''}, {CD: '103', NM: '다상사', BG: ''}];
  const ed = document.getElementById('LeftGrid0_line');
  const gv = {
    cur: null,
    getColumns: () => [{name: 'CD', fieldName: 'CD', header: {text: 'Code'}}, {name: 'NM', fieldName: 'NM', header: {text: '거래처명'}},
                       {name: 'BG', fieldName: 'BG', header: {text: '비고'}}],
    getDataSource: () => ({getRowCount: () => vals.length, getValue: (i, f) => vals[i][f]}),
    setCurrent(c) { this.cur = c; }, setFocus() {}, showEditor() { ed.value = ''; ed.focus(); },
  };
  // 실제 위하고처럼 — 표를 한 번 누르기 전에는 '지금 쓰는 표'가 없다
  let active = null;
  window.Grids = {getActiveGrid: () => active};
  document.getElementById('LeftGrid0').addEventListener('mousedown', () => { active = gv; });
  ed.addEventListener('keydown', (e) => { if (e.key === 'Tab') { e.preventDefault();
    vals[gv.cur.itemIndex][gv.cur.fieldName] = ed.value; window.committed = [gv.cur.itemIndex, gv.cur.column]; } });
  window.gv = gv;
</script></body>"""


def test_cell_moves_to_a_canvas_grid_cell_by_row_and_header_then_types(tmp_path):
    """그림 표는 칸에 이름이 없어 좌표 없이 못 누른다 — 표 부품으로 '줄 · 칸 이름'의 칸으로 옮기고, 이어서 친다(값은 이 PC 파일 · 시험 글자)."""
    pw, b = _browser()
    try:
        page = b.new_page()
        page.set_content(GRID)
        f = tmp_path / "v.csv"
        f.write_text("값\n입력시험123\n", encoding="utf-8")
        res = _h(page, {"kind": "cell", "row": 2, "col": "비고", "data": str(f), "value_ref": "1:값", "keys": ["Tab"]}, tmp_path)
        assert res["ok"] and res["row"] == 2 and res["col"] == "비고" and res["rows"] == 3 and res["typed"]
        assert page.evaluate("gv.cur") == {"itemIndex": 1, "column": "BG", "fieldName": "BG"}
        assert page.evaluate("window.committed") == [1, "BG"] and page.evaluate("vals[1].BG") == "입력시험123"
        assert "입력시험123" not in str(res) and "나상사" not in str(res)            # 값은 돌려주지 않는다
        assert page.evaluate("window.saved") is None                                 # 저장은 사람만
        t = _h(page, {"kind": "cell", "row": 3, "col": "비고", "text": "시험", "keys": ["Tab"]}, tmp_path)
        assert t["ok"] and page.evaluate("vals[2].BG") == "시험"                     # 직접 적은 시험 글자(--text)
        no = _h(page, {"kind": "cell", "row": 1, "col": "없는칸"}, tmp_path)
        assert not no["ok"] and "Code" in no["columns"] and "비고" in no["columns"]   # 칸 이름(화면 머리글)만 알려 준다
        far = _h(page, {"kind": "cell", "row": 9, "col": "비고"}, tmp_path)
        assert not far["ok"] and "줄 수 3" in far["error"]
    finally:
        b.close()
        pw.stop()
