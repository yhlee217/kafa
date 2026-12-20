"""위하고 일반전표 급여 전표 구조 보기 스크립트(kafa/fetch/wehago_journal_probe.js) — 가짜 표(합성 값). 금액 · 사원 이름은 찍지 않는다."""
import json
from pathlib import Path

JS = (Path(__file__).resolve().parents[1] / "kafa" / "fetch" / "wehago_journal_probe.js").read_text(encoding="utf-8")


def test_probe_prints_payroll_line_shapes_without_amounts_or_names():
    from tests.test_console_bridge import _browser
    rows = [  # 25일 3번 — 가상 급여 전표 한 묶음 · 25일 4번 — 급여 아닌 전표
        ["20261125", 3, "3", "80200", "직원급여", "가상일 11월 급여", 3_000_000, 0],
        ["20261125", 3, "4", "25400", "예수금", "갑근세(예수)", 0, 50_000],
        ["20261125", 3, "4", "25400", "예수금", "국민연금(예수)", 0, 135_000],
        ["20261125", 3, "4", "10300", "보통예금", "가상일 차인지급", 0, 2_815_000],
        ["20261125", 4, "3", "81100", "복리후생비", "가상식당 식대", 30_000, 0],
        ["20261125", 4, "4", "10300", "보통예금", "", 0, 30_000],
    ]
    fields = ["DT", "NO", "GB", "CD", "NM", "JY", "DR", "CR"]
    heads = ["일자", "번호", "구분", "계정코드", "계정과목", "적요", "차변", "대변"]
    data = [dict(zip(fields, r)) for r in rows]
    pw, b = _browser()
    try:
        pg = b.new_page()
        logs = []
        pg.on("console", lambda m: logs.append(m.text))
        pg.set_content(f"""<body><script>
  const rows = {json.dumps(data, ensure_ascii=False)};
  const dp = {{getRowCount: () => rows.length, getValue: (r, f) => rows[r][f], getFields: () => []}};
  const g = {{getColumns: () => {json.dumps([{"fieldName": f, "header": {"text": h}} for f, h in zip(fields, heads)], ensure_ascii=False)},
             getDataSource: () => dp}};
  window.Grids = {{getActiveGrid: () => g}};
  console.table = (t) => console.log('TABLE ' + JSON.stringify(t));
</script></body>""")
        pg.evaluate(JS)
    finally:
        b.close()
        pw.stop()
    out = "\n".join(logs)
    assert "급여로 보이는 전표 1묶음" in out and "맞음 1 / 다름 0" in out and "25일 1묶음" in out
    shapes = json.loads(next(x for x in logs if x.startswith("TABLE ") and "적요_가림" in x)[6:])
    got = {(s["계정코드"], s["금액쪽"], s["적요_가림"]) for s in shapes}
    assert ("25400", "대변", "갑근세(예수)") in got and ("10300", "대변", "○ ○") in got and ("80200", "차변", "○ #○ ○") in got
    for secret in ("3000000", "3,000,000", "2815000", "가상일", "가상식당", "복리후생비"):
        assert secret not in out


def test_month_probe_groups_payroll_related_vouchers_by_shape():
    """그달 전표 모양 보기(kafa/fetch/wehago_journal_month.js) — 급여 · 지급 · 납부 전표를 모양으로 묶는다. 금액 · 이름 · 급여 밖 전표는 찍지 않는다."""
    from tests.test_console_bridge import _browser
    js = (Path(__file__).resolve().parents[1] / "kafa" / "fetch" / "wehago_journal_month.js").read_text(encoding="utf-8")
    F = ["day", "no_acct", "ty_gubn", "cd_acctit", "nm_acctit", "nm_remark", "mn_bungae1", "mn_bungae2"]
    rows = [["30", 3, "3", "50400", "급여", "가상일 급여", 3_000_000, 0], ["30", 3, "3", "50400", "급여", "가상이 급여", 2_500_000, 0],
            ["30", 3, "4", "26200", "미지급비용", "급여가상일", 0, 2_700_000], ["30", 3, "4", "26200", "미지급비용", "급여가상이", 0, 2_260_000],
            ["30", 3, "4", "25400", "예수금", "갑근세예수", 0, 540_000],
            ["10", 1, "3", "25400", "예수금", "갑근세예수", 220_000, 0], ["10", 1, "4", "10300", "보통예금", "원천세 납부", 0, 220_000],
            ["10", 2, "3", "25400", "예수금", "국민연금예수", 135_000, 0], ["10", 2, "3", "81700", "세금과공과", "국민연금 회사분", 135_000, 0],
            ["10", 2, "4", "10300", "보통예금", "", 0, 270_000],
            ["12", 4, "3", "81100", "복리후생비", "가상식당", 30_000, 0], ["12", 4, "4", "10300", "보통예금", "", 0, 30_000]]
    data = [dict(zip(F, r)) for r in rows]
    pw, b = _browser()
    try:
        pg = b.new_page()
        logs = []
        pg.on("console", lambda m: logs.append(m.text))
        pg.set_content(f"""<body><script>
  const rows = {json.dumps(data, ensure_ascii=False)};
  const dp = {{getRowCount: () => rows.length, getValue: (r, f) => rows[r][f]}};
  window.Grids = {{getActiveGrid: () => ({{getDataSource: () => dp}})}};
  console.table = (t) => console.log('TABLE ' + JSON.stringify(t));
</script></body>""")
        pg.evaluate(js)
    finally:
        b.close()
        pw.stop()
    out = "\n".join(logs)
    assert "표 전표 4개" in out and "든 전표 3개" in out and "전표 모양 3" in out
    for secret in ("가상일", "가상이", "가상식당", "복리후생비", "3000000", "2700000", "220000"):
        assert secret not in out
    tables = [json.loads(x[6:]) for x in logs if x.startswith("TABLE ")]
    flat = {(t["쪽"], t["계정이름"], t["적요_가림"], t["줄"]) for tb in tables for t in tb}
    assert ("차변", "급여", "○ ○", "2줄(사람마다 등)") in flat and ("대변", "미지급비용", "○", "2줄(사람마다 등)") in flat
    assert ("차변", "세금과공과", "국민연금 ○", "1줄") in flat or ("차변", "세금과공과", "○", "1줄") in flat
    assert ("대변", "보통예금", "원천세 납부", "1줄") in flat


def test_grid_export_downloads_every_field_and_row_but_prints_only_names_and_counts():
    """표 통째로 내보내기(kafa/fetch/wehago_grid_export.js) — 모든 칸 · 줄을 json 으로 내려받고, 콘솔에는 칸 이름 · 줄 수만."""
    from tests.test_console_bridge import _browser
    js = (Path(__file__).resolve().parents[1] / "kafa" / "fetch" / "wehago_grid_export.js").read_text(encoding="utf-8")
    pw, b = _browser()
    try:
        pg = b.new_page()
        logs = []
        pg.on("console", lambda m: logs.append(m.text))
        pg.set_content("""<title>일반전표입력</title><body><script>
  const rows = [{day: '30', nm_acctit: '급여', nm_trade: '가상일', mn_bungae1: 3000000, HID: 'x'}, {day: '30', nm_acctit: '예수금', mn_bungae2: 1000}];
  const dp = {getRowCount: () => rows.length, getValue: (r, f) => rows[r][f], getFields: () => [{fieldName: 'HID'}]};
  const g = {getDataSource: () => dp, getColumns: () => [{fieldName: 'day', header: {text: '일'}}, {fieldName: 'nm_acctit', header: {text: '계정과목'}},
             {fieldName: 'nm_trade', header: {text: '거래처'}}, {fieldName: 'mn_bungae1', header: {text: '차변(출금)'}}, {fieldName: 'mn_bungae2', header: {text: '대변(입금)'}}]};
  window.Grids = {getActiveGrid: () => g};
  window.got = null;
  URL.createObjectURL = (blob) => { blob.text().then((t) => { window.got = t; }); return 'blob:x'; };
  HTMLAnchorElement.prototype.click = function () { window.fname = this.download; };
</script></body>""")
        pg.evaluate(js)
        pg.wait_for_function("window.got !== null")
        got, fname = json.loads(pg.evaluate("window.got")), pg.evaluate("window.fname")
    finally:
        b.close()
        pw.stop()
    assert fname.startswith("kafa_표내보내기_일반전표입력_") and fname.endswith(".json")
    assert got["kafa"] == "grid-export" and len(got["rows"]) == 2 and got["rows"][0]["nm_trade"] == "가상일" and got["rows"][0]["HID"] == "x"
    assert {"field": "nm_trade", "header": "거래처", "visible": True} in got["fields"]
    out = "\n".join(logs)
    assert "칸 6개 · 줄 2개" in out and "가상일" not in out and "3000000" not in out


def test_grid_export_finds_a_grid_without_an_active_one_and_names_parts_when_none():
    """누른 표가 없는 화면(계정별원장 등) — 창에 있는 표 중 줄이 가장 많은 것을 내보내고, 표가 아예 없으면 부품 이름만 알려 준다."""
    from tests.test_console_bridge import _browser
    js = (Path(__file__).resolve().parents[1] / "kafa" / "fetch" / "wehago_grid_export.js").read_text(encoding="utf-8")
    mk = """
  const mk = (rows) => ({getDataSource: () => ({getRowCount: () => rows.length, getValue: (r, f) => rows[r][f], getFields: () => []}),
                         getColumns: () => [{fieldName: 'nm_acctit', header: {text: '계정과목'}}, {fieldName: 'mn', header: {text: '금액'}}]});
"""
    pw, b = _browser()
    try:
        pg = b.new_page()
        logs = []
        pg.on("console", lambda m: logs.append(m.text))
        pg.set_content("""<title>계정별원장</title><body><script>""" + mk + """
  window.Grids = {getActiveGrid: () => null};
  window.acctList = mk([{nm_acctit: '보험료'}]);
  window.ledgerGrids = {main: mk([{nm_acctit: '보험료', mn: 1}, {nm_acctit: '보험료', mn: 2}, {nm_acctit: '보험료', mn: 3}])};
  window.got = null;
  URL.createObjectURL = (blob) => { blob.text().then((t) => { window.got = t; }); return 'blob:x'; };
  HTMLAnchorElement.prototype.click = function () {};
</script></body>""")
        pg.evaluate(js)
        pg.wait_for_function("window.got !== null")
        got = json.loads(pg.evaluate("window.got"))
        assert len(got["rows"]) == 3 and len(got["others"]) == 1 and len(got["others"][0]["rows"]) == 1
        assert any("표 2개" in t for t in logs)

        pg2 = b.new_page()
        logs2 = []
        pg2.on("console", lambda m: logs2.append(m.text))
        pg2.set_content("<title>x</title><body><script>window.SpreadSheetX = {secret: '가상일'};</script></body>")
        pg2.evaluate(js)
        out = "\n".join(logs2)
        assert "표를 찾지 못했습니다" in out and "SpreadSheetX" in out and "가상일" not in out
    finally:
        b.close()
        pw.stop()


def test_grid_export_digs_into_the_grid_registry_and_page_elements():
    """누른 표도 창 이름도 없을 때 — Grids 안의 목록(Map) · 표 상자에 붙은 표를 찾는다. 못 찾으면 부품 안 이름:종류만(값 없음)."""
    from tests.test_console_bridge import _browser
    js = (Path(__file__).resolve().parents[1] / "kafa" / "fetch" / "wehago_grid_export.js").read_text(encoding="utf-8")
    mk = """
  const mk = (rows) => ({getDataSource: () => ({getRowCount: () => rows.length, getValue: (r, f) => rows[r][f], getFields: () => []}),
                         getColumns: () => [{fieldName: 'nm_acctit', header: {text: '계정과목'}}]});
  window.got = null;
  URL.createObjectURL = (blob) => { blob.text().then((t) => { window.got = t; }); return 'blob:x'; };
  HTMLAnchorElement.prototype.click = function () {};
"""
    pw, b = _browser()
    try:
        # ⓐ Grids 안의 Map
        pg = b.new_page()
        pg.set_content("<body><script>" + mk + """
  const reg = new Map([['g1', mk([{nm_acctit: '보험료'}, {nm_acctit: '보험료'}])]]);
  window.Grids = {getActiveGrid: () => null, _map: reg};
</script></body>""")
        pg.evaluate(js)
        pg.wait_for_function("window.got !== null")
        assert len(json.loads(pg.evaluate("window.got"))["rows"]) == 2
        # ⓒ 표 상자(div.rg-root)에 붙은 표
        pg2 = b.new_page()
        pg2.set_content("<body><div class='rg-root' id='box'></div><script>" + mk + """
  window.Grids = {getActiveGrid: () => null};
  document.getElementById('box').gridView = mk([{nm_acctit: '세금과공과'}]);
</script></body>""")
        pg2.evaluate(js)
        pg2.wait_for_function("window.got !== null")
        assert json.loads(pg2.evaluate("window.got"))["rows"][0]["nm_acctit"] == "세금과공과"
        # 못 찾으면 부품 안 이름:종류만
        pg3 = b.new_page()
        logs = []
        pg3.on("console", lambda m: logs.append(m.text))
        pg3.set_content("<body><script>window.Grids = {getActiveGrid: () => null, secretName: '가상일'};</script></body>")
        pg3.evaluate(js)
        out = "\n".join(logs)
        assert "getActiveGrid:fn" in out and "secretName:String" in out and "가상일" not in out
    finally:
        b.close()
        pw.stop()


def test_grid_export_keeps_the_other_grids_when_one_is_clicked():
    """계정별원장 — 왼쪽 계정 목록을 누르면 그것이 '누른 표'. 오른쪽 원장 표도 others 로 함께 담긴다."""
    from tests.test_console_bridge import _browser
    js = (Path(__file__).resolve().parents[1] / "kafa" / "fetch" / "wehago_grid_export.js").read_text(encoding="utf-8")
    pw, b = _browser()
    try:
        pg = b.new_page()
        pg.set_content("""<body><div class='rg-root' id='ledger'></div><script>
  const mk = (rows, cols) => ({getDataSource: () => ({getRowCount: () => rows.length, getValue: (r, f) => rows[r][f], getFields: () => []}),
                               getColumns: () => cols.map((f) => ({fieldName: f, header: {text: f}}))});
  const list = mk([{nm_acctit: '보험료'}, {nm_acctit: '세금과공과금'}, {nm_acctit: '미지급금'}], ['nm_acctit']);
  window.Grids = {getActiveGrid: () => list};
  document.getElementById('ledger').gridView = mk([{mn_cha: 1000}], ['mn_cha']);
  window.emptyGrid = {getDataSource: () => null, getColumns: () => []};
  window.got = null;
  URL.createObjectURL = (blob) => { blob.text().then((t) => { window.got = t; }); return 'blob:x'; };
  HTMLAnchorElement.prototype.click = function () {};
</script></body>""")
        pg.evaluate(js)
        pg.wait_for_function("window.got !== null")
        got = json.loads(pg.evaluate("window.got"))
    finally:
        b.close()
        pw.stop()
    assert got["active"] is True and len(got["rows"]) == 3
    assert got["others"][0]["rows"] == [{"mn_cha": 1000}]


def test_grid_export_asks_realgrid2_for_the_grid_in_each_rg_root_box():
    """RealGrid2 — 표 객체가 화면 요소에 안 붙어 있어도 RealGrid.getGridInstance(바깥 상자)로 찾는다(계정별원장 오른쪽 원장 표)."""
    from tests.test_console_bridge import _browser
    js = (Path(__file__).resolve().parents[1] / "kafa" / "fetch" / "wehago_grid_export.js").read_text(encoding="utf-8")
    pw, b = _browser()
    try:
        pg = b.new_page()
        pg.set_content("""<body><div id='gridLedger'><div class='rg-root rg-grid'></div></div><script>
  const mk = (rows) => ({getDataSource: () => ({getRowCount: () => rows.length, getValue: (r, f) => rows[r][f], getFields: () => []}),
                         getColumns: () => [{fieldName: 'mn_cha', header: {text: '차변'}}]});
  const ledger = mk([{mn_cha: 1}, {mn_cha: 2}]);
  window.Grids = {getActiveGrid: () => null};
  window.RealGrid = {getGridInstance: (box) => (box && (box.id === 'gridLedger' || box === 'gridLedger') ? ledger : null)};
  window.got = null;
  URL.createObjectURL = (blob) => { blob.text().then((t) => { window.got = t; }); return 'blob:x'; };
  HTMLAnchorElement.prototype.click = function () {};
</script></body>""")
        pg.evaluate(js)
        pg.wait_for_function("window.got !== null")
        got = json.loads(pg.evaluate("window.got"))
    finally:
        b.close()
        pw.stop()
    assert got["rows"] == [{"mn_cha": 1}, {"mn_cha": 2}]


def test_grid_export_finds_a_realgrid2_box_inside_another_frame():
    """원장 표가 다른 틀(iframe)에 있고 RealGrid 는 바깥 창에만 있을 때 — 바깥 RealGrid.getGridInstance 에 틀 안의 상자를 넘겨 찾는다."""
    from tests.test_console_bridge import _browser
    js = (Path(__file__).resolve().parents[1] / "kafa" / "fetch" / "wehago_grid_export.js").read_text(encoding="utf-8")
    pw, b = _browser()
    try:
        pg = b.new_page()
        pg.set_content("""<body><iframe id='f' srcdoc="<div id='outer'><div><div class='rg-root rg-grid'></div></div></div>"></iframe><script>
  const mk = (rows) => ({getDataSource: () => ({getRowCount: () => rows.length, getValue: (r, f) => rows[r][f], getFields: () => []}),
                         getColumns: () => [{fieldName: 'mn_cha', header: {text: '차변'}}]});
  const ledger = mk([{mn_cha: 7}]);
  window.Grids = {getActiveGrid: () => null};
  window.RealGrid = {getGridInstance: (box) => (box && box.id === 'outer' ? ledger : null)};
  window.got = null;
  URL.createObjectURL = (blob) => { blob.text().then((t) => { window.got = t; }); return 'blob:x'; };
  HTMLAnchorElement.prototype.click = function () {};
</script></body>""")
        pg.wait_for_function("document.getElementById('f').contentDocument && document.getElementById('f').contentDocument.querySelector('.rg-root')")
        pg.evaluate(js)
        pg.wait_for_function("window.got !== null")
        got = json.loads(pg.evaluate("window.got"))
    finally:
        b.close()
        pw.stop()
    assert got["rows"] == [{"mn_cha": 7}]


def test_grid_export_walks_react_fibers_above_the_grid_box():
    """위하고 OBT 그리드(React)처럼 표 객체가 부품 안에만 있을 때 — 표 상자의 React 연결을 따라 올라가 찾는다."""
    from tests.test_console_bridge import _browser
    js = (Path(__file__).resolve().parents[1] / "kafa" / "fetch" / "wehago_grid_export.js").read_text(encoding="utf-8")
    pw, b = _browser()
    try:
        pg = b.new_page()
        pg.set_content("""<body><div id='host'><div><div class='rg-root rg-grid' id='r'></div></div></div><script>
  const mk = (rows) => ({getDataSource: () => ({getRowCount: () => rows.length, getValue: (r, f) => rows[r][f], getFields: () => []}),
                         getColumns: () => [{fieldName: 'mn_cha', header: {text: '차변'}}]});
  const gridIface = {_gridView: mk([{mn_cha: 5}, {mn_cha: 6}])};
  const topF = {type: {name: 'OBTDataGrid'}, memoizedProps: {interface: gridIface}, stateNode: {}, return: null};
  const mid = {type: 'div', memoizedProps: {className: 'x'}, stateNode: document.body, return: topF};
  // React 연결은 RealGrid 가 만든 표 상자가 아니라 바깥 상자(host)에만 붙는다
  document.getElementById('host')['__reactFiber$abc'] = {type: 'div', memoizedProps: {}, stateNode: document.getElementById('host'), return: mid};
  window.Grids = {getActiveGrid: () => null};
  window.got = null;
  URL.createObjectURL = (blob) => { blob.text().then((t) => { window.got = t; }); return 'blob:x'; };
  HTMLAnchorElement.prototype.click = function () {};
</script></body>""")
        pg.evaluate(js)
        pg.wait_for_function("window.got !== null")
        got = json.loads(pg.evaluate("window.got"))
    finally:
        b.close()
        pw.stop()
    assert got["rows"] == [{"mn_cha": 5}, {"mn_cha": 6}]


def test_grid_export_follows_old_react15_owner_chain():
    """옛 React(15판) — 연결이 화면 부품이고(_currentElement · _hostParent), 표는 _owner._instance(만든 부품) 안에 있다."""
    from tests.test_console_bridge import _browser
    js = (Path(__file__).resolve().parents[1] / "kafa" / "fetch" / "wehago_grid_export.js").read_text(encoding="utf-8")
    pw, b = _browser()
    try:
        pg = b.new_page()
        pg.set_content("""<body><div id='host'><div class='rg-root rg-grid'></div></div><script>
  const mk = (rows) => ({getDataSource: () => ({getRowCount: () => rows.length, getValue: (r, f) => rows[r][f], getFields: () => []}),
                         getColumns: () => [{fieldName: 'mn_cha', header: {text: '차변'}}]});
  function OBTDataGrid() {}
  const owner = {_instance: {state: {grid: {gridView: mk([{mn_cha: 9}])}}}, _currentElement: {type: OBTDataGrid, _owner: null}};
  document.getElementById('host')['__reactInternalInstance$xyz'] = {_currentElement: {type: 'div', _owner: owner}, _hostParent: null, _hostNode: null};
  window.Grids = {getActiveGrid: () => null};
  window.got = null;
  URL.createObjectURL = (blob) => { blob.text().then((t) => { window.got = t; }); return 'blob:x'; };
  HTMLAnchorElement.prototype.click = function () {};
</script></body>""")
        pg.evaluate(js)
        pg.wait_for_function("window.got !== null")
        got = json.loads(pg.evaluate("window.got"))
    finally:
        b.close()
        pw.stop()
    assert got["rows"] == [{"mn_cha": 9}]
