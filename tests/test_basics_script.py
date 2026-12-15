"""위하고 기초정보 정해진 순서(kafa/fetch/basics_script.py) — 가짜 위하고 화면으로. 합성 값만."""
import re

import openpyxl
import pytest

from kafa.fetch import basics_script as bs

CARD = "9410123456781111"


class El:
    def __init__(self, page, text):
        self.page, self.text = page, text

    def is_visible(self):
        return True

    def click(self):
        self.page.press(self.text)

    def bounding_box(self):
        return {"x": 100, "y": 50, "width": 40, "height": 20}


class Dl:
    def __init__(self, tab):
        self.suggested_filename = "거래처등록.xlsx"
        self.tab = tab

    def save_as(self, path):
        wb = openpyxl.Workbook()
        rows = {"카드": [["코드", "카드번호", "카드사"], ["99601", CARD, "가상카드"]],
                "일반": [["코드", "거래처명", "사업자등록번호"], ["101", "가상문구", "2222222227"]],
                "금융": [["코드", "계좌명", "금융기관", "계좌번호"], ["98001", "운영통장", "가상은행", "123-456-789"]]}[self.tab]
        for r in rows:
            wb.active.append(r)
        wb.save(path)


class Expect:
    def __init__(self, page):
        self.page = page

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    @property
    def value(self):
        return self.page.download


class Mouse:
    def __init__(self, page):
        self.page = page

    def click(self, x, y, button="left"):
        if button == "right" and self.page.screen == "vendor":
            self.page.menu_open = True

    def move(self, *_a):
        pass

    def wheel(self, *_a):
        self.page.scrolled += 1


class Ctx:
    def __init__(self, page):
        self.pages = [page]


ACC_PAGES = [[["101", "현금", "일 반", "O", ""], ["102", "당좌예금", "예 금", "O", ""]],
             [["102", "당좌예금", "예 금", "O", ""], ["811", "복리후생비", "일 반", "O", ""]]]


class BasicsPage:
    def __init__(self, empty_tabs=()):
        self.context = Ctx(self)
        self.frames = [self]
        self.mouse = Mouse(self)
        self.screen = "home"
        self.tab = ""
        self.menu_open = self.popup = False
        self.download = None
        self.scrolled = 0
        self.empty_tabs = set(empty_tabs)
        self.log = []

    def is_closed(self):
        return False

    def visible(self):
        v = {"기초정보관리 / 데이터관리"}
        if self.screen == "menu":
            v |= {"거래처등록", "계정과목및적요등록(회계)"}
        if self.screen == "vendor":
            v |= {"일반", "금융", "카드"}
            if self.tab and self.tab not in self.empty_tabs:
                v |= {"Code", "거래처명"}
            if self.menu_open:
                v.add("엑셀변환")
            if self.popup:
                v |= {"엑셀 내려받기가 완료되었습니다", "확인"}
        if self.screen == "accounts":
            v |= {"Code", "계정과목", "구분", "사용", "관계"}
        return v

    def query_selector(self, sel):
        m = re.search(r'(?:text-is\(|text=|has-text\()"([^"]+)"', sel)
        if m and m.group(1) in self.visible():
            return El(self, m.group(1))
        return None

    def press(self, text):
        self.log.append(text)
        if text == "기초정보관리 / 데이터관리":
            self.screen = "menu"
        elif text == "거래처등록":
            self.screen = "vendor"
        elif text == "계정과목및적요등록(회계)":
            self.screen = "accounts"
        elif text in ("일반", "금융", "카드"):
            self.tab = text
        elif text == "엑셀변환":
            self.download = Dl(self.tab)
            self.menu_open, self.popup = False, True
        elif text == "확인":
            self.popup = False

    def expect_download(self, **_kw):
        return Expect(self)

    def evaluate(self, js, heads=None):
        if js is bs.GRID_JS:                     # 표 부품 객체는 없는 화면(글자로 그린 표) — 화면 글자로 읽는다
            return None
        if self.screen == "accounts" and heads:
            return {"rows": ACC_PAGES[min(self.scrolled, len(ACC_PAGES) - 1)], "x": 10, "y": 10}
        return None


def _clock():
    t = {"now": 0.0}

    def now():
        t["now"] += 0.5
        return t["now"]
    return now


@pytest.fixture(autouse=True)
def _excel_mode(monkeypatch):
    """이 파일의 가짜 화면(글자로 그린 표 · 우클릭 '엑셀변환')은 예전 방식(excel)으로 시험한다 — 바로 읽기(read)는 아래 따로."""
    orig = bs.settings

    def excel(config_dir=None):
        cfg = orig(config_dir)
        return {**cfg, "vendor": {**(cfg.get("vendor") or {}), "mode": "excel"}}
    monkeypatch.setattr(bs, "settings", excel)
    return orig


def _fast(page, tmp_path, **kw):
    return bs.run_basics(page, "가상상사", tmp_path, sleep=lambda _s: None, now=_clock(), **kw)


def test_whole_flow_saves_named_files_and_reads_the_account_table(tmp_path):
    pg = BasicsPage()
    files, problems = _fast(pg, tmp_path)
    assert [f.name for f in files] == ["가상상사_거래처등록_일반.xlsx", "가상상사_거래처등록_금융.xlsx",
                                       "가상상사_거래처등록_카드.xlsx", "가상상사_계정과목및적요등록.xlsx"]
    assert problems == [] and pg.log.count("확인") == 3                          # 완료 창은 매번 닫는다
    ws = openpyxl.load_workbook(files[-1]).active
    rows = list(ws.values)
    assert rows[0] == ("코드", "계정과목", "구분", "사용", "관계") and [r[0] for r in rows[1:]] == [101, 102, 811]


def test_a_tab_without_data_is_reported_and_the_rest_continue(tmp_path):
    files, problems = _fast(BasicsPage(empty_tabs={"금융"}), tmp_path)
    assert len(files) == 3 and len(problems) == 1 and "머리글" in problems[0]


def test_missing_menu_fails_with_the_step_name(tmp_path, monkeypatch):
    pg = BasicsPage()
    pg.visible = lambda: set()
    t = {"now": 0.0}

    def now():
        t["now"] += 1
        return t["now"]
    with pytest.raises(bs.StepFailed, match="기초정보관리"):
        bs.run_basics(pg, "가상상사", tmp_path, sleep=lambda _s: None, now=now)


def test_downloaded_files_register_as_cards_general_finance_and_chart(tmp_path):
    from kafa import client_accounts, client_basics
    from kafa.lookup import cards
    files, _ = _fast(BasicsPage(), tmp_path)
    rep = client_basics.import_files("가상상사", [(f.name, f) for f in files])
    assert [x["kind"] for x in rep] == ["일반", "금융", "카드", "계정과목"]
    assert [c["number"] for c in cards.load_cards()["가상상사"]] == [CARD]
    assert client_basics.get("가상상사")["금융"] and 811 in {int(k) for k in client_accounts.load("가상상사")["accounts"]}



# ── 그림(canvas)으로 그린 표(2026-12-15 실제: 머리글 'Code' 를 화면 요소로 못 찾음) ──

GRID_PAGE = """<!doctype html><body style="margin:0">
<div id="MEMO" class="realgrid_z" style="position:absolute;top:20px;left:50px;width:600px;height:70px"><canvas width="600" height="70"></canvas></div>
<div id="GRID_TOP" style="position:absolute;top:100px;left:50px;width:600px;height:300px"><canvas width="600" height="300"></canvas></div>
<div id="menu" style="display:none;position:absolute;top:10px;left:10px"><span>엑셀변환</span></div>
<script>
  const rows = [{CD: '811', NM: '복리후생비', GB: '일반', USE: 'O', REL: ''}, {CD: '101', NM: '현금', GB: '일반', USE: 'O', REL: ''},
                {CD: 'x', NM: '', GB: '', USE: '', REL: ''}];
  const gridView = {
    getColumns: () => [{fieldName: 'CD', header: {text: '코드'}}, {fieldName: 'NM', header: {text: '계정과목명'}},
                       {fieldName: 'GB_CODE', header: {text: '구분'}, visible: false},
                       {name: 'g', columns: [{fieldName: 'GB', header: {text: '구분'}}, {fieldName: 'USE', header: '사용'}]},
                       {fieldName: 'REL', header: {text: '관계'}}],
    getDataSource: () => ({getRowCount: () => rows.length, getValue: (i, f) => rows[i][f]}),
  };
  const host = document.getElementById("GRID_TOP");
  // 실제 위하고처럼 React 안이 아니라 RealGrid 가 그릇마다 기억한다(getGridInstance) — 2026-12-15 콘솔 확인
  // 실제 위하고: React 안 · getGridInstance 에는 없고, 칸을 누른 뒤 Grids.getActiveGrid() 로만 나온다(그림 표 RealGridJS — 2026-12-15 콘솔 확인)
  let active = null;
  window.RealGrid = {getGridInstance: () => null, getActiveGrid: () => null};
  window.Grids = {getActiveGrid: () => active};
  host.addEventListener('mousedown', () => { active = gridView; });
  // 같은 화면의 다른 표(적요) — 누르면 그 표가 '지금 쓰는 표'가 된다(실제 계정과목 화면, 2026-12-15)
  const memo = {getColumns: () => [{fieldName: 'cd', header: {text: 'Code'}}, {fieldName: 'nm', header: {text: '적요내용'}}],
                getDataSource: () => ({getRowCount: () => 1, getValue: () => '1'})};
  document.getElementById('MEMO').addEventListener('mousedown', () => { active = memo; });
  host.addEventListener('contextmenu', (e) => { e.preventDefault(); window.rc = [e.clientX, e.clientY];
    document.getElementById('menu').style.display = 'block'; });
</script></body>"""


def _grid_page():
    pw_api = pytest.importorskip("playwright.sync_api")
    pw = pw_api.sync_playwright().start()
    try:
        b = pw.chromium.launch()
    except Exception as e:  # noqa: BLE001
        pw.stop()                       # 멈추지 않고 건너뛰면 뒤 시험의 sync_playwright 가 'asyncio loop 안'으로 깨진다(CI)
        pytest.skip(f"브라우저 없음: {e}")
    page = b.new_context().new_page()
    page.set_content(GRID_PAGE)
    return pw, b, page


def test_canvas_grid_account_table_is_read_from_the_grid_object():
    pw, b, page = _grid_page()
    try:
        cfg = bs.settings()
        assert "표 객체 0개" in bs.grid_probe(page)                       # 누르기 전엔 꺼낼 수 없다
        rows = bs.read_accounts(page, cfg, timeout_ms=2000)
        assert [r[0] for r in rows] == ["101", "811"] and rows[1][1] == "복리후생비" and rows[1][3] == "O"
        assert rows[1][2] == "일반"                                       # '구분'이 두 칸이면 보이는 칸(숨은 코드 칸 말고)
        assert "표 객체 1개" in bs.grid_probe(page)
    finally:
        b.close()
        pw.stop()


def test_canvas_grid_is_right_clicked_below_its_header():
    pw, b, page = _grid_page()
    try:
        bs._right_click_first_row(page, "Code", timeout_ms=300, sleep=lambda _s: None, now=__import__("time").monotonic,
                                  cfg=bs.settings())
        x, y = page.evaluate("window.rc")
        assert 50 < x < 650 and 100 + 30 < y < 100 + 80                   # 표 왼쪽 위에서 머리글 바로 아래 줄
        assert bs.find_text(page, "엑셀변환", timeout_ms=500) is not None    # 우클릭 메뉴가 떴다
    finally:
        b.close()
        pw.stop()


def test_vendor_tab_without_context_menu_is_read_from_the_active_grid(tmp_path):
    """우클릭 메뉴가 안 뜨는 화면 — 줄을 누른 그림 표를 머리글 그대로 엑셀로(실제 위하고: Grids.getActiveGrid, 2026-12-15)."""
    pw, b, page = _grid_page()
    try:
        page.evaluate("document.getElementById('menu').remove(); const t = document.createElement('span'); t.textContent = '카드'; document.body.prepend(t)")
        page.evaluate("document.getElementById('GRID_TOP').replaceWith(document.getElementById('GRID_TOP').cloneNode(true))")
        page.evaluate("""() => { const h = document.getElementById('GRID_TOP');
          h.addEventListener('mousedown', () => { window.Grids = {getActiveGrid: () => ({
            getColumns: () => [{fieldName: 'CD', header: {text: 'Code'}}, {fieldName: 'NM', header: {text: '카드(사)명'}}],
            getDataSource: () => ({getRowCount: () => 2, getValue: (i, f) => [{CD: '98001', NM: '가상카드'}, {CD: '98002', NM: '나카드'}][i][f]})})}; }); }""")
        dest = bs.export_vendor_tab(page, bs.settings(), "카드", tmp_path, "가상상사", timeout_ms=300,
                                    sleep=lambda _s: None, now=__import__("time").monotonic)
        rows = list(openpyxl.load_workbook(dest).active.values)
        assert dest.name == "가상상사_거래처등록_카드.xlsx" and rows[0] == ("Code", "카드(사)명") and rows[2] == ("98002", "나카드")
    finally:
        b.close()
        pw.stop()


def test_vendor_tab_is_read_straight_from_the_grid_by_default(tmp_path, _excel_mode):
    """기본(read) — 우클릭 · 엑셀변환 없이 탭의 표를 바로 읽는다. 머리글 Code 가 있는 표만(같은 화면의 다른 표는 건너뜀)."""
    pw, b, page = _grid_page()
    try:
        cfg = _excel_mode()                                     # 원래 설정(vendor.mode: read)
        assert cfg["vendor"]["mode"] == "read"
        page.evaluate("const t = document.createElement('span'); t.textContent = '카드'; document.body.prepend(t)")
        page.evaluate("""() => { const h = document.getElementById('GRID_TOP');
          h.addEventListener('mousedown', () => { window.Grids = {getActiveGrid: () => ({
            getColumns: () => [{fieldName: 'CD', header: {text: 'Code'}}, {fieldName: 'NM', header: {text: '카드(사)명'}},
                               {fieldName: 'KEY', header: {text: 'key'}, visible: false}],
            getDataSource: () => ({getRowCount: () => 2, getValue: (i, f) => [{CD: '98001', NM: '가상카드'}, {CD: '98002', NM: '나카드'}][i][f]})})}; });
          document.getElementById('MEMO').addEventListener('mousedown', () => { window.Grids = {getActiveGrid: () => ({
            getColumns: () => [{fieldName: 'x', header: {text: '적요내용'}}],
            getDataSource: () => ({getRowCount: () => 5, getValue: () => '1'})})}; }); }""")
        dest = bs.export_vendor_tab(page, cfg, "카드", tmp_path, "가상상사", timeout_ms=1000,
                                    sleep=lambda _s: None, now=__import__("time").monotonic)
        rows = list(openpyxl.load_workbook(dest).active.values)
        assert dest.name == "가상상사_거래처등록_카드.xlsx" and rows[0] == ("Code", "카드(사)명") and len(rows) == 3
        assert page.evaluate("window.rc") is None                       # 우클릭은 하지 않았다
    finally:
        b.close()
        pw.stop()
