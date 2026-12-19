"""위하고 반영 0단계 시험 — 신용카드 화면 그림 표의 유형 칸 읽기 · 바꾸기 · 되돌리기(kafa/fetch/grid_try.py · collect try-type).
판단은 통로 안(가리기 전 값), 밖으로는 가린 보고만. 가짜 그림 표(RealGridJS 모양)와 합성 값만 — 실제 위하고는 사용자 PC 에서."""
import json
import re

import pytest

from kafa import collect
from kafa.fetch import console, grid_try
from tests.test_console_bridge import _browser, _h

def card(labels=("카과", "일반", "카면"), first="57", editable=True):
    return """<body style="margin:0">
<div id="GRID_TOP" class="realgrid_z" style="position:absolute;top:50px;left:20px;width:700px;height:300px"><canvas width="700" height="300"></canvas></div>
<div style="position:absolute;width:0;height:0" aria-hidden="true"><input id="GRID_TOP_line"></div>
<input id="search" style="position:absolute;top:10px;left:20px">
<button id="save" style="position:absolute;top:400px;left:20px" onclick="window.saved=1">저장</button>
<script>
  const CODES = ['57', '3', '58'], LABELS = %s;
  const vals = [{DT: '11-03', VN: '가상상사', AMT: '550', VT: %s}, {DT: '11-04', VN: '나상사', AMT: '5500', VT: '3'}];
  const state = vals.map(() => 'none');
  const ed = document.getElementById('GRID_TOP_line');
  const dp = {
    getRowCount: () => vals.length, getValue: (i, f) => vals[i][f], getRowState: (i) => state[i],
    getFields: () => [{fieldName: 'DT'}, {fieldName: 'VN'}, {fieldName: 'AMT'}, {fieldName: 'VT'}],
    setValue(i, f, v) { vals[i][f] = v == null ? null : String(v); state[i] = 'updated'; },
  };
  const gv = {
    cur: null,
    getColumns: () => [{name: 'DT', fieldName: 'DT', header: {text: '일자'}}, {name: 'VN', fieldName: 'VN', header: {text: '거래처'}},
                       {name: 'AMT', fieldName: 'AMT', header: {text: '합계'}},
                       {name: 'VT', fieldName: 'VT', header: {text: '유형'}, lookupDisplay: true, values: CODES, labels: LABELS,
                        editable: %s, editor: {type: 'dropDown'}}],
    getDataSource: () => dp, getDataRow: (i) => i, getItemCount: () => vals.length,
    setCurrent(c) { this.cur = c; }, setFocus() {}, showEditor() { ed.value = ''; ed.focus(); }, commit() { window.forced = 1; },
  };
  let active = null;
  window.Grids = {getActiveGrid: () => active};
  document.getElementById('GRID_TOP').addEventListener('mousedown', () => { active = gv; });
  // 사람이 치는 길 — 번호(또는 낱말)를 치고 Tab 이면 그 값, 지우고 Tab 이면 빈칸
  ed.addEventListener('keydown', (e) => { if (e.key === 'Tab') { e.preventDefault();
    if (window.postOnTab) fetch('/save', {method: 'POST'}).catch(() => {});
    if (window.breakOnTab) { const g0 = active; setTimeout(() => {}, 0); active = null; window.breakOnTab = 0; }
    const v = ed.value.trim(); const k = v === '' ? '' : CODES.indexOf(v) >= 0 ? v : LABELS.indexOf(v) >= 0 ? CODES[LABELS.indexOf(v)] : null;
    if (k !== null && gv.cur.fieldName === 'VT') dp.setValue(gv.cur.itemIndex, 'VT', k); } });
  window.vals = vals; window.gv = gv; window.activate = () => { active = gv; };
  gv.getCurrent = () => gv.cur ? {itemIndex: gv.cur.itemIndex, fieldName: gv.cur.fieldName} : null;
</script></body>""" % (json.dumps(list(labels), ensure_ascii=False), json.dumps(first), "true" if editable else "false")

def load(pg, html):
    """화면을 새로 띄운다 — 같은 창에 다시 쓰면 앞 스크립트의 변수가 남아 새 스크립트가 돌지 않는다."""
    pg.goto("about:blank")
    pg.set_content(html)

@pytest.fixture
def page(tmp_path, monkeypatch):
    pw, b = _browser()
    pg = b.new_page()
    monkeypatch.setattr(console, "send", lambda req, port=None, timeout=None: _h(pg, req, tmp_path))
    yield pg
    b.close()
    pw.stop()

def test_read_gives_only_type_words(page, tmp_path):
    load(page, card())
    r = _h(page, {"kind": "grid_try", "op": "read", "row": 1, "col": "유형"}, tmp_path)
    assert r["ok"] and r["type_column"] and r["labels"] == {"now": "카과", "options": ["카과", "일반", "카면"]} and r["editable"]
    wrong = _h(page, {"kind": "grid_try", "op": "read", "row": 1, "col": "합계"}, tmp_path)
    s = json.dumps(wrong, ensure_ascii=False)
    assert wrong["ok"] and not wrong["type_column"] and "550" not in s and "가상상사" not in s          # 엉뚱한 칸은 값이 하나도 안 나온다
    no = _h(page, {"kind": "grid_try", "op": "read", "row": 1, "col": "없는칸"}, tmp_path)
    assert not no["ok"] and "유형" in no["columns"]

def test_try_then_back_like_a_person(page, tmp_path, capsys):
    load(page, card())
    assert collect.main(["try-type"]) == 0
    out = capsys.readouterr().out
    assert "바꾸기 전: 카과" in out and "'3' 치고 Tab" in out and "바꾼 뒤: 일반" in out and "✓ 바뀌었습니다" in out
    assert "바뀐 칸 없음" in out and "가상상사" not in out and page.evaluate("vals[0].VT") == "3"
    log = (tmp_path / "_내부" / "collect_debug" / grid_try.TRY_LOG).read_text(encoding="utf-8")
    assert '"before_word": "카과"' in log and "가상상사" not in log
    assert collect.main(["try-type", "--back"]) == 0
    assert "바꾼 뒤: 카과" in capsys.readouterr().out and page.evaluate("vals[0].VT") == "57"
    assert collect.main(["try-type", "--back"]) == 1                                                   # 한 번 되돌린 것은 다시 안 함
    assert page.evaluate("window.saved") is None and page.evaluate("window.forced") is None

def test_coded_labels_api_path_and_back_refuses_another_row(page, tmp_path, capsys):
    load(page, card(labels=("57.카과", "3.일반", "58.카면")))
    assert collect.main(["try-type", "--how", "api", "--to", "카면"]) == 0
    assert page.evaluate("vals[0].VT") == "58" and "표 기능" in capsys.readouterr().out       # 가린 글자가 아니라 실제 코드로
    page.evaluate("vals.reverse()")                                                           # 다시 조회 · 정렬로 줄이 바뀜
    assert collect.main(["try-type", "--back"]) == 1
    assert "다릅니다" in capsys.readouterr().out and page.evaluate("vals[0].VT") == "3"        # 다른 거래에는 쓰지 않는다

def test_refuses_read_only_and_non_type_columns(page, tmp_path, capsys):
    load(page, card(editable=False))
    assert collect.main(["try-type", "--how", "api"]) == 1 and "읽기 전용" in capsys.readouterr().out
    assert page.evaluate("vals[0].VT") == "57"
    load(page, card())
    assert collect.main(["try-type", "--col", "거래처", "--how", "api"]) == 1
    out = capsys.readouterr().out
    assert "유형 칸으로 보이지 않아" in out and "가상상사" not in out and page.evaluate("vals[0].VN") == "가상상사"

def test_blank_cell_goes_back_to_blank_and_blocked_save_is_reported(page, tmp_path, capsys):
    load(page, card(first=""))
    page.evaluate("window.postOnTab = 1")
    assert collect.main(["try-type"]) == 0
    out = capsys.readouterr().out
    assert "바꾸기 전: (빈칸)" in out and page.evaluate("vals[0].VT") == "57" and "막힌 것" in out
    assert collect.main(["try-type", "--back"]) == 0 and page.evaluate("vals[0].VT") == ""

def test_word_of_and_pick_target():
    w = grid_try.type_words()
    assert grid_try.word_of("57.카과", w) == "카과" and grid_try.word_of("3", w) == "일반" and grid_try.word_of("가상상사", w) == ""
    assert grid_try.pick_target("카과", ["카과", "일반"], {"카과": "일반"}) == "일반"
    assert grid_try.pick_target("카과", ["카과", "카면"], {"카과": "일반"}) == "카면"                # swap 값이 목록에 없으면 목록에서

def test_back_of_a_non_word_value_does_not_show_it_and_restores_it(page, tmp_path, capsys):
    load(page, card(labels=("카과", "일반", "4321")))                     # 목록에 유형 낱말이 아닌 것이 있으면 유형 칸이 아니다
    assert collect.main(["try-type"]) == 1 and "유형 칸으로 보이지 않아" in capsys.readouterr().out
    load(page, card(first="58", labels=("카과", "일반", "72.카과")))       # 같은 낱말(카과)에 코드가 둘
    assert collect.main(["try-type"]) == 0 and page.evaluate("vals[0].VT") == "3"
    capsys.readouterr()
    assert collect.main(["try-type", "--back"]) == 0
    out = capsys.readouterr().out
    assert page.evaluate("vals[0].VT") == "58" and "'58' 치고" in out              # 원래 코드 그대로(57 이 아니라)

def test_keys_stay_in_the_pinned_frame(page, tmp_path):
    page.set_content("<iframe id=f style='width:800px;height:500px'></iframe>" + card().replace("<body", "<div").replace("</body>", "</div>"))
    page.evaluate("activate()")
    page.frames[0].evaluate("(h) => { const f = document.getElementById('f'); f.srcdoc = h; }", card())
    page.wait_for_timeout(500)
    inner = page.frames[1]
    inner.evaluate("activate()")
    r = _h(page, {"kind": "grid_try", "op": "try", "row": 1, "frame": 1}, tmp_path)
    assert r["ok"] and inner.evaluate("vals[0].VT") == "3" and page.evaluate("vals[0].VT") == "57"   # 바깥 표는 그대로
    assert page.evaluate("gv.cur") is None                                                            # 바깥 표에 커서도 안 감

def test_reread_failure_is_logged_and_can_be_undone(page, tmp_path, capsys):
    load(page, card())
    page.evaluate("window.breakOnTab = 1")
    assert collect.main(["try-type"]) == 1
    out = capsys.readouterr().out
    assert "다시 읽지 못했습니다" in out and "저장하지 말고 닫으세요" in out and page.evaluate("vals[0].VT") == "3"
    log = (tmp_path / "_내부" / "collect_debug" / grid_try.TRY_LOG).read_text(encoding="utf-8")
    assert '"touched": true' in log
    assert collect.main(["try-type", "--back"]) == 0 and page.evaluate("vals[0].VT") == "57"

def test_grid_level_lock_and_null_cells(page, tmp_path, capsys):
    load(page, card())
    page.evaluate("gv.getEditOptions = () => ({editable: false})")
    assert collect.main(["try-type", "--how", "api"]) == 1 and "읽기 전용" in capsys.readouterr().out
    assert page.evaluate("vals[0].VT") == "57"
    load(page, card())
    page.evaluate("vals[0].VT = null")
    assert collect.main(["try-type", "--how", "api"]) == 0 and page.evaluate("vals[0].VT") == "57"
    assert collect.main(["try-type", "--back"]) == 0 and page.evaluate("vals[0].VT") is None          # null 은 null 로

# ── 콘솔 스크립트(평소 Edge 에서 F12 콘솔에 붙여 넣는 것 — kafa/fetch/console_try_type.js) ──

def _console(page, html):
    from pathlib import Path
    load(page, html)
    page.evaluate("activate()")
    # 진짜 표처럼 — 확정(commit)하면 편집 칸의 값이 그 칸에 들어간다(번호만 받는 목록 칸)
    page.evaluate("""() => { gv.commit = function (force) { window.forced = force;
      const v = document.getElementById('GRID_TOP_line').value.trim();
      if (['57', '3', '58', ''].includes(v) && this.cur) vals[this.cur.itemIndex].VT = v; }; }""")
    logs = []
    page.on("console", lambda m: logs.append(m.text))
    page.evaluate(Path("kafa/fetch/console_try_type.js").read_text(encoding="utf-8"))
    page.evaluate("() => { window.confirm = () => true; }")            # 편집 · 표 화면 길의 '바로 저장될 수 있음' 물음에 '확인'
    page.evaluate("kafaPractice()")                                    # 가짜 표 = 연습용 회사(쓰기 시험은 연습용에서만 — 2026-12-19)
    return logs

def test_console_script_reads_tries_and_undoes(page):
    logs = _console(page, card())
    page.evaluate("kafaRead()")
    page.evaluate("kafaTry()")
    assert page.evaluate("vals[0].VT") == "3" and page.evaluate("window.forced") is None    # 강제 확정은 쓰지 않는다
    text = "\n".join(logs)
    assert "지금 카과" in text and "편집 칸 열고" in text and "✓ 바뀌었습니다" in text and "다른 칸: 그대로" in text
    assert "가상상사" not in text and "550" not in text and page.evaluate("window.saved") is None
    page.evaluate("kafaUndo()")
    assert page.evaluate("vals[0].VT") == "57" and "✓ 화면은 원래 값으로" in "\n".join(logs)

def test_console_script_refuses_like_the_tool(page):
    logs = _console(page, card(editable=False))
    page.evaluate("kafaTry('api')")
    assert page.evaluate("vals[0].VT") == "57" and "읽기 전용" in "\n".join(logs)
    logs = _console(page, card(labels=("카과", "일반", "가상상사")))
    page.evaluate("kafaTry()")
    assert "유형 칸으로 보이지 않아" in "\n".join(logs) and page.evaluate("vals[0].VT") == "57"
    logs = _console(page, card())
    page.evaluate("kafaTry('api')")
    assert page.evaluate("vals[0].VT") == "3"
    page.evaluate("vals.reverse()")                                    # 다시 조회 · 정렬
    page.evaluate("kafaUndo()")
    assert "다릅니다" in "\n".join(logs) and page.evaluate("vals[0].VT") == "3"

def test_console_script_handles_a_type_column_without_a_list(page):
    """위하고 실화면(2026-12-17) — 유형 칸에 고를 수 있는 값 목록이 없다(번호를 치거나 코드도움으로 고르는 칸). 지금 값이 유형 낱말이면 유형 칸."""
    html = card().replace("values: CODES, labels: LABELS,", "").replace("VT: '57'", "VT: '카과'").replace("VT: \"57\"", "VT: \"카과\"")
    logs = _console(page, html)
    page.evaluate("""() => { gv.commit = function () { const v = document.getElementById('GRID_TOP_line').value.trim();
      const m = {'57': '카과', '3': '일반', '58': '카면'}; if (this.cur && (m[v] || Object.values(m).includes(v))) vals[this.cur.itemIndex].VT = m[v] || v; }; }""")
    page.evaluate("kafaRead()")
    text = "\n".join(logs)
    assert "저장 값 모양: 글자(카과)" in text and "목록 없음" in text and "칸 설정:" in text and "가상상사" not in text
    page.evaluate("kafaTry()")
    assert page.evaluate("vals[0].VT") == "일반" and "✓ 바뀌었습니다" in "\n".join(logs)
    page.evaluate("kafaUndo()")
    assert page.evaluate("vals[0].VT") == "카과" and "✓ 화면은 원래 값으로" in "\n".join(logs)
    page.evaluate("vals[0].VT = '가상값'")                              # 지금 값이 유형 낱말이 아니면 유형 칸으로 보지 않는다
    page.evaluate("kafaTry()")
    assert page.evaluate("vals[0].VT") == "가상값" and "유형 칸으로 보이지 않아" in "\n".join(logs)

def test_console_script_edit_value_and_grid_paths(page):
    """편집 값 넣기(setEditValue)가 있으면 그 길로, 'grid' 는 표 화면 기능(setValue) — 실화면에서 입력 칸 값 + 확정이 안 받아졌다(2026-12-17)."""
    html = card().replace("values: CODES, labels: LABELS,", "")
    logs = _console(page, html)
    page.evaluate("""() => { gv.setEditValue = (v) => { window.editValue = v; };
      gv.commit = function () { if (window.editValue != null && this.cur) { vals[this.cur.itemIndex].VT = window.editValue; window.editValue = null; } };
      gv.setValue = (i, f, v) => { vals[i][f] = v == null ? null : String(v); window.gridSet = 1; }; }""")
    page.evaluate("kafaTry()")
    assert page.evaluate("vals[0].VT") == "3" and "setEditValue" in "\n".join(logs)
    page.evaluate("kafaUndo()")
    assert page.evaluate("vals[0].VT") == "57"
    page.evaluate("kafaTry('grid')")
    assert page.evaluate("vals[0].VT") == "3" and page.evaluate("window.gridSet") == 1 and "표 화면 기능" in "\n".join(logs)
    page.evaluate("kafaUndo()")
    assert page.evaluate("vals[0].VT") == "57" and "✓ 화면은 원래 값으로" in "\n".join(logs)

LINK = """() => { const d = gv.getDataSource(); const orig = d.setValue.bind(d);
  d.setValue = (i, f, v) => { orig(i, f, v); if (f === 'VT') vals[i].AMT = (v === '57' ? '550' : '500'); }; }"""

def test_linked_columns_are_named_and_undo_still_works(page, tmp_path, capsys):
    """실화면(2026-12-17): 유형을 표 기능으로 바꾸자 같은 줄의 다른 칸도 위하고 연동으로 바뀌었고, 되돌리기가 '다른 거래'로 잘못 거절됐다."""
    logs = _console(page, card())
    page.evaluate(LINK)
    page.evaluate("kafaTry('api')")
    text = "\n".join(logs)
    assert "함께 바뀐 칸 1개 — 합계" in text and "500" not in text and page.evaluate("vals[0].AMT") == "500"
    page.evaluate("kafaUndo()")
    assert page.evaluate("vals[0].VT") == "57" and page.evaluate("vals[0].AMT") == "550" and "✓ 화면은 원래 값으로" in "\n".join(logs)
    load(page, card())                                                  # try-type(자동화 창 쪽)도 같게
    page.evaluate(LINK)
    assert collect.main(["try-type", "--how", "api"]) == 0
    assert "함께 바뀐 칸 1개" in capsys.readouterr().out
    assert collect.main(["try-type", "--back"]) == 0 and page.evaluate("vals[0].VT") == "57"

def test_console_script_watches_requests_and_calls_edit_hooks(page):
    """저장 단추 없이 칸을 고치면 바로 저장하는 것으로 보인다 — kafaWatch 로 서버 요청(종류 · 경로만)을 보고,
    'event' 길은 값을 넣은 뒤 표에 걸린 '칸 고친 뒤 처리'를 사람이 고친 것처럼 불러 준다(그 처리가 저장을 보낸다면 저장된다)."""
    logs = _console(page, card())
    page.evaluate("""() => { gv.onCellEdited = (g, i, dr, f) => { window.edited = [i, f];
      fetch('/api/voucher/save/123456789?co=가상상사', {method: 'POST'}).catch(() => {}); }; }""")
    page.evaluate("kafaRead()")
    assert "표에 걸린 처리: grid.onCellEdited" in "\n".join(logs)
    page.evaluate("kafaWatch()")
    page.evaluate("kafaTry('event')")
    page.wait_for_timeout(200)
    text = "\n".join(logs)
    assert page.evaluate("vals[0].VT") == "3" and page.evaluate("window.edited") == [0, "VT"]
    assert "부른 것: onCellEdited" in text and "요청 POST /api/voucher/save/#" in text
    assert "가상상사" not in text and "123456789" not in text                     # 경로의 긴 숫자 · 물음표 뒤는 안 찍는다
    page.evaluate("kafaUndo()")
    assert page.evaluate("vals[0].VT") == "57"

def test_console_undo_after_wehago_saved_and_touched_another_column(page):
    """실화면(2026-12-17): event 길로 바꾸자 위하고가 저장 요청(PUT)을 보냈고, 응답 뒤 그 줄의 다른 칸(수정 시각 같은 것)을 또 바꿔
    되돌리기가 거절됐다 — 칸 대부분이 같으면 같은 줄로 보고 event 길로 되돌린다(원래 값도 위하고가 저장하게)."""
    logs = _console(page, card())
    page.evaluate("""() => { gv.onCellEdited = (g, i, dr, f) => { window.saves = (window.saves || 0) + 1;
      setTimeout(() => { vals[i].DT = vals[i].DT + '*'; }, 0); }; }""")       # 저장 응답 뒤 위하고가 다른 칸 하나를 바꿈
    page.evaluate("kafaTry('event')")
    page.wait_for_timeout(50)
    page.evaluate("kafaUndo()")
    text = "\n".join(logs)
    assert page.evaluate("vals[0].VT") == "57" and page.evaluate("window.saves") == 2
    assert "위하고가 함께 바꾼 칸 1개(일자)는 되돌리지 않았습니다" in text and "✓ 화면은 원래 값으로" not in text   # 함께 바뀐 칸은 손으로(검토)
    page.evaluate("kafaTry('event')")
    page.evaluate("vals.reverse()")                                    # 다른 거래(칸 대부분이 다름)면 되돌리지 않는다
    page.evaluate("kafaUndo()")
    assert "많이 다릅니다" in "\n".join(logs)


# ── 0단계 추가 확인(설계 docs/proposals/위하고_반영_2단계_설계.md 8절) — 값은 찍지 않고 이름 · 모양만 ──

def _no_values(text):
    for v in ("가상상사", "나상사", "5500", "123-45-67890"):
        assert v not in text, v


def test_console_heads_shows_fields_and_shapes_only(page):
    logs = _console(page, card())
    page.evaluate("() => { console.table = (t) => { window.__t = t; }; }")
    page.evaluate("kafaHeads()")
    t = {r["field"]: r for r in page.evaluate("window.__t")}
    assert set(t) == {"DT", "VN", "AMT", "VT"} and t["VT"]["머리글"] == "유형" and t["VT"]["편집기"] == "dropDown"
    assert t["DT"]["모양"] == "글:5:MM-DD | 글:5:MM-DD" and t["VN"]["모양"].startswith("글:4:한글")
    assert t["AMT"]["모양"] == "글:3:숫자 | 글:4:숫자"
    text = "\n".join(logs) + json.dumps(page.evaluate("window.__t"), ensure_ascii=False)
    assert "줄 수 — 화면 2 · 자료 2 · 묶음 · 합계 줄 0" in text and "getItemIndex 없음" in text
    _no_values(text)
    assert "550" not in json.dumps(page.evaluate("window.__t"), ensure_ascii=False)


def test_console_mark_and_same_find_steady_columns(page):
    logs = _console(page, card())
    page.evaluate("""() => { const m = {}; Object.defineProperty(window, 'sessionStorage', {value: {
      getItem: (k) => (k in m ? m[k] : null), setItem: (k, v) => { m[k] = String(v); }, removeItem: (k) => { delete m[k]; }}}); window.__m = m; }""")
    page.evaluate("kafaMark()")
    assert "가상상사" not in page.evaluate("JSON.stringify(window.__m)")              # 지문만 남긴다
    page.evaluate("vals[0].AMT = '990'")                                           # 다시 불러오니 한 칸이 바뀜
    page.evaluate("kafaSame()")
    text = "\n".join(logs)
    assert "그대로인 칸 3개: DT · VN · VT" in text and "바뀐 칸 1개: AMT" in text
    assert page.evaluate("JSON.stringify(window.__m)") == "{}"                     # 다 보면 지운다
    _no_values(text)


def test_console_try_picks_hooks_and_watch_shows_status_and_time(page):
    logs = _console(page, card())
    page.route("http://kafa.test/**", lambda r: r.fulfill(status=200, body="{}", headers={"Access-Control-Allow-Origin": "*"}))
    page.evaluate("""() => { window.called = [];
      gv.onEditRowChanged = () => { window.called.push('row'); };
      gv.onCellEdited = () => { window.called.push('cell'); fetch('http://kafa.test/smarta/saac0105/6/4802/', {method: 'PUT'}); }; }""")
    page.evaluate("kafaTry('event', {hooks: ['onTotallyUnknown']})")
    assert page.evaluate("vals[0].VT") == "57" and "hooks 는 onEditRowChanged · onCellEdited 중에서" in "\n".join(logs)
    page.evaluate("kafaWatch()")
    page.evaluate("kafaTry('event', {hooks: ['onCellEdited']})")
    page.wait_for_timeout(300)
    text = "\n".join(logs)
    assert page.evaluate("window.called") == ["cell"] and page.evaluate("vals[0].VT") == "3"
    assert "요청 PUT /smarta/saac0105/6/4802/" in text and re.search(r"응답 200 ← PUT /smarta/saac0105/6/4802/ · kafaTry 뒤 \d+\.\d\d초", text)
    page.evaluate("kafaUndo()")                                                    # 되돌리기도 같은 처리만
    assert page.evaluate("window.called") == ["cell", "cell"] and page.evaluate("vals[0].VT") == "57"


EXTRA = """() => { const cols = gv.getColumns();
  gv.getColumns = () => cols.concat([{name: 'AC', fieldName: 'AC', header: {text: '차변계정'}}]);
  vals[0].AC = null; vals[1].AC = '811'; vals[0].SEQ = 'K-1'; vals[1].SEQ = 'K-2';
  const fs = dp.getFields(); dp.getFields = () => fs.concat([{fieldName: 'AC'}, {fieldName: 'SEQ'}]); }"""


def test_console_try_another_column_and_after(page):
    """B12 — 다른 칸 시험은 차변 계정 칸만(넣을 값을 꼭 주고, 4자리 이하 번호만 찍는다). 원래 빈칸이면 같은 길(event)로 빈칸을 넣어
    위하고가 저장하게. B11 — 그 뒤 위하고가 더 바꾼 칸."""
    logs = _console(page, card())
    page.evaluate(EXTRA)
    page.evaluate("""() => { window.edits = []; gv.onCellEdited = (g, i, dr, f) => { window.edits.push([f, vals[dr][f]]); }; }""")
    for col in ("거래처", "합계", "일자"):                                         # 금액 · 거래처 칸은 막는다(실제로 저장되므로)
        page.evaluate(f"kafaTry('event', {{col: '{col}', to: '830'}})")
    page.evaluate("kafaTry('event', {col: '차변계정'})")
    assert page.evaluate("[vals[0].VN, vals[0].AMT, vals[0].AC]") == ["가상상사", "550", None]
    assert "칸은 시험하지 않습니다" in "\n".join(logs) and "넣을 값을 주세요" in "\n".join(logs)
    page.evaluate("kafaTry('event', {col: '차변계정', to: '830'})")
    assert page.evaluate("vals[0].AC") == "830"
    page.evaluate("vals[0].DT = '11-30'")                                           # 저장 응답 뒤 위하고가 다른 칸을 바꿈
    page.evaluate("kafaAfter()")
    page.evaluate("kafaUndo()")
    text = "\n".join(logs)
    assert page.evaluate("vals[0].AC") is None
    assert page.evaluate("window.edits") == [["AC", "830"], ["AC", None]]          # 빈칸도 event 길로 — 위하고가 저장하게
    assert "'차변계정' 바꾸기 전: (빈) → 바꿔 볼 값: 830" in text and "더 바꾼 칸 1개: 일자(DT)" in text
    assert "함께 바꾼 칸 1개(일자)는 되돌리지 않았습니다" in text                    # 함께 바뀐 칸은 손으로 확인(✓ 아님)
    _no_values(text)
    assert "550" not in text


def test_console_try_type_rules(page):
    """유형 칸을 fieldName 으로 불러도 유형 칸 검사 · 고른 유형이 틀리거나 같으면 멈춤(다른 유형으로 저장하지 않음)."""
    logs = _console(page, card())
    for args in ("{to: '면세'}", "{to: '카과'}", "{col: 'VT', to: '999'}"):
        page.evaluate(f"kafaTry('event', {args})")
    text = "\n".join(logs)
    assert page.evaluate("vals[0].VT") == "57"
    assert "모르는 유형입니다" in text and "지금 값과 같아" in text
    page.evaluate("kafaTry('event', {col: 'VT', to: '카면'})")
    assert page.evaluate("vals[0].VT") == "58"


def test_console_heads_and_same_see_data_only_fields_and_paths_are_masked(page):
    logs = _console(page, card())
    page.evaluate(EXTRA)
    page.evaluate("() => { console.table = (t) => { window.__t = t; }; }")
    page.evaluate("kafaHeads()")
    t = {r["field"]: r for r in page.evaluate("window.__t")}
    assert t["SEQ"]["머리글"] == "(칸 없음 — 자료만)" and t["SEQ"]["모양"] == "글:3 | 글:3"
    page.route("http://kafa.test/**", lambda r: r.fulfill(status=200, body="{}", headers={"Access-Control-Allow-Origin": "*"}))
    page.evaluate("kafaWatch()")
    page.evaluate("""() => { for (const u of ['http://kafa.test/card/1234-5678-9012-3456/a', 'http://kafa.test/b/123-45-67890',
      'http://kafa.test/dl/%ED%99%8D%EA%B8%B8.xlsx', 'data:text/plain;base64,SGVsbG8=']) fetch(u).catch(() => {}); }""")
    page.wait_for_timeout(300)
    text = "\n".join(logs)
    assert "요청 GET /card/#/a" in text and "요청 GET /b/#" in text and "(인코딩 " in text and "data:(내용 생략)" in text
    assert "5678" not in text and "67890" not in text and "%ED" not in text and "SGVsbG8" not in text


def test_console_csp_and_spots_print_no_values(page):
    logs = _console(page, card().replace("<body style=\"margin:0\">",
                                         "<body style=\"margin:0\"><span id=\"biz\" class=\"co num\">123-45-67890</span>"))
    page.evaluate("kafaSpots()")
    page.evaluate("kafaCSP()")
    page.wait_for_timeout(200)
    text = "\n".join(logs)
    assert "사업자번호 모양이 보이는 자리 1곳: span#biz.co.num" in text and "출처" in text and "표 기능(Grids) object" in text
    _no_values(text)


JOURNAL = """() => {   // 위하고 분개 표 모양(2026-12-19 실화면) — 'Code' 칸이 셋, 계정 코드는 cd_acctit(5자리), 줄마다 구분
  const rows = [{ty_gubn: '3', cd_acctit: '83000', nm_acctit: '소모품비', mn_bungae1: 50, cd_trade: '0000012345', nm_trade: '가상상사'},
                {ty_gubn: '3', cd_acctit: '13500', nm_acctit: '부가세대급금', mn_bungae1: 5, cd_trade: '0000012345', nm_trade: '가상상사'},
                {ty_gubn: '4', cd_acctit: '25300', nm_acctit: '미지급금', mn_bungae2: 55, cd_trade: '0000099999', nm_trade: '나카드'}];
  const d = {getRowCount: () => rows.length, getValue: (r, f) => rows[r][f], getRowState: () => 'none',
             getFields: () => Object.keys(rows[0]).map((f) => ({fieldName: f})), setValue(r, f, v) { rows[r][f] = v == null ? null : String(v); }};
  const g = {getColumns: () => [{name: 'g', fieldName: 'ty_gubn', header: {text: '구분'}}, {name: 'a', fieldName: 'cd_acctit', header: {text: 'Code'}},
      {name: 'n', fieldName: 'nm_acctit', header: {text: '계정과목'}, editable: false}, {name: 'm', fieldName: 'mn_bungae1', header: {text: '차변'}},
      {name: 't', fieldName: 'cd_trade', header: {text: 'Code'}}, {name: 'v', fieldName: 'nm_trade', header: {text: '거래처'}, editable: false}],
    getDataSource: () => d, getDataRow: (i) => i, getItemCount: () => rows.length,
    onCellEdited: (gg, i, dr, f) => { window.jedits = (window.jedits || []).concat([[dr, f, rows[dr][f]]]); }};
  window.Grids = {getActiveGrid: () => g}; window.jrows = rows; }"""


def test_console_journal_grid_is_not_tried(page):
    """분개 표(아래 표)는 차변 · 대변 · 신용카드 줄이 같은 계정 코드 칸(cd_acctit)이라 대변 줄까지 바뀔 수 있다 — 구분 값을 확인하기 전까지 시험하지 않는다."""
    logs = _console(page, card())
    page.evaluate(JOURNAL)
    page.evaluate("kafaTry('event', {col: 'Code', to: '82600'})")                     # Code 가 둘 이상 — 고르지 않음
    for col in ("cd_acctit", "cd_trade", "mn_bungae1"):
        page.evaluate(f"kafaTry('event', {{col: '{col}', row: 1, to: '82600'}})")
    text = "\n".join(logs)
    assert page.evaluate("[jrows[0].cd_acctit, jrows[2].cd_acctit, jrows[0].cd_trade]") == ["83000", "25300", "0000012345"]
    assert "이름의 칸이 둘 이상" in text and text.count("아래 분개 표에서는 시험하지 않습니다") == 3
    for v in ("가상상사", "나카드", "12345", "99999"):
        assert v not in text


def test_console_write_tries_need_practice_mode(page):
    """쓰기 시험은 연습용 회사에서만 — kafaPractice() 를 치기 전에는 kafaTry 가 아무것도 바꾸지 않는다(새로 고치면 꺼짐)."""
    logs = _console(page, card())
    page.evaluate("window.__kafaPractice = false")
    page.evaluate("kafaTry('event')")
    assert page.evaluate("vals[0].VT") == "57" and "연습용 · 시험용 회사에서만" in "\n".join(logs)


def test_console_list_grid_debit_name_and_case_aliases(page):
    """신용카드 목록 표(2026-12-19 실화면): 같은 칸이 소문자 · 대문자 두 이름(ty_mth2 / TY_MTH2) — 함께 바뀐 칸으로 세지 않는다.
    차변계정은 이름 칸(nm_acctit_cha)을 고치고(계정 이름은 찍음), 대변계정(nm_acctit_dae)은 막는다."""
    logs = _console(page, card())
    page.evaluate("""() => { const cols = gv.getColumns();
      gv.getColumns = () => cols.concat([{name: 'c', fieldName: 'nm_acctit_cha', header: {text: '차변계정'}},
                                        {name: 'd', fieldName: 'nm_acctit_dae', header: {text: '대변계정'}}]);
      vals[0].nm_acctit_cha = '소모품비'; vals[0].nm_acctit_dae = '미지급금';
      const fs = dp.getFields(); dp.getFields = () => fs.concat([{fieldName: 'vt'}, {fieldName: 'NM_ACCTIT_CHA'}]);
      const gv0 = dp.getValue; dp.getValue = (i, f) => (f in vals[i] ? vals[i][f] : vals[i][String(f).toUpperCase()] !== undefined
        ? vals[i][String(f).toUpperCase()] : vals[i][String(f).toLowerCase()]); }""")
    page.evaluate("kafaTry('event')")
    assert page.evaluate("vals[0].VT") == "3" and "다른 칸: 그대로" in "\n".join(logs)        # 같은 칸의 다른 이름은 '함께 바뀐 칸'이 아님
    page.evaluate("kafaUndo()")
    page.evaluate("kafaTry('event', {col: '대변계정', to: '보통예금'})")
    assert page.evaluate("vals[0].nm_acctit_dae") == "미지급금" and "칸은 시험하지 않습니다" in "\n".join(logs)
    page.evaluate("kafaTry('event', {col: '차변계정', to: '복리후생비'})")
    assert page.evaluate("vals[0].nm_acctit_cha") == "복리후생비"
    page.evaluate("kafaUndo()")
    text = "\n".join(logs)
    assert page.evaluate("vals[0].nm_acctit_cha") == "소모품비"
    assert "'차변계정' 바꾸기 전: 소모품비 → 바꿔 볼 값: 복리후생비" in text and text.count("✓ 화면은 원래 값으로") == 2
    _no_values(text)


def test_console_unique_counts_without_values(page):
    logs = _console(page, card())
    page.evaluate("""() => { vals[0].SQ = '0001'; vals[1].SQ = '0002';
      const fs = dp.getFields(); dp.getFields = () => fs.concat([{fieldName: 'SQ'}]); }""")
    page.evaluate("kafaUnique('sq', 'VN', 'AMT', '없는칸')")
    page.evaluate("vals[1].SQ = '0001'")
    page.evaluate("kafaUnique('SQ')")
    text = "\n".join(logs)
    assert "SQ: 거래 줄 2 · 다른 값 2 · 빈칸 0 · 겹친 줄 0 → 줄마다 다름" in text and "SQ: 거래 줄 2 · 다른 값 1 · 빈칸 0 · 겹친 줄 2" in text
    assert "없는칸: 그런 칸이 없습니다" in text
    _no_values(text)
    assert "0001" not in text


def test_console_warns_when_no_save_request_follows(page):
    """2026-12-19 실화면: 바꾸기는 PUT 이 나갔는데 되돌리기는 PUT 없이 화면만 돌아갔다(위하고가 처음 값과 같으면 저장하지 않는 것으로 보임).
    바꾸기 · 되돌리기 뒤 3초 동안 저장 요청이 있었는지 알리고, 없으면 크게 경고한다(화면 값만 보고 '됐다'고 하지 않음)."""
    logs = _console(page, card())
    page.route("http://kafa.test/**", lambda r: r.fulfill(status=200, body="{}", headers={"Access-Control-Allow-Origin": "*"}))
    page.evaluate("""() => { const first = vals[0].VT;
      gv.onCellEdited = (g, i, dr, f) => { if (vals[dr][f] !== first) fetch('http://kafa.test/smarta/saac0105/6/4802/', {method: 'PUT'}); }; }""")
    page.evaluate("kafaTry('event', {hooks: ['onCellEdited']})")
    page.wait_for_timeout(3300)
    page.evaluate("kafaUndo()")
    page.wait_for_timeout(3300)
    text = "\n".join(logs)
    assert "바꾸기: 저장 요청 1개 나감(PUT /smarta/saac0105/6/4802/)" in text
    assert "⚠ 되돌리기: 3초 동안 저장 요청이 아직 없습니다" in text and "✓ 화면은 원래 값으로" in text


def test_console_watch_sees_beacon_and_websocket_sends(page):
    """되돌리기 뒤 PUT 이 안 보였는데 서버는 원래 값이었다(2026-12-19) — 지켜보지 못한 길(sendBeacon · 웹소켓)도 본다(경로만)."""
    logs = _console(page, card())
    page.route("http://kafa.test/**", lambda r: r.fulfill(status=200, body=""))
    page.evaluate("kafaWatch()")
    page.evaluate("""() => { navigator.sendBeacon('http://kafa.test/smarta/save/1234567?co=가상상사', 'x');
      const ws = Object.create(WebSocket.prototype); Object.defineProperty(ws, 'url', {value: 'wss://kafa.test/socket/9876543'});
      try { ws.send('가상상사'); } catch (e) {} }""")
    text = "\n".join(logs)
    assert "요청 BEACON /smarta/save/#" in text and "요청 WS-SEND /socket/#" in text
    _no_values(text)


LIST = """<title>신용카드(14기) - (주)합성회사</title><body><p class="co">(주)합성회사 987-65-43210</p><p class="ellipsis">가상상사 123-45-67890</p><div id="g"></div><script>
  const rows = [{da_sbook: '20261103', nm_trade: '가상상사', mn_total: 55000, ty_mth2: '57', nm_acctit_cha: '소모품비', sq_sbook: '0001', bisocial_no: '1234567890'},
                {da_sbook: '20261104', nm_trade: '나상사', mn_total: -5500, ty_mth2: '3', nm_acctit_cha: '', sq_sbook: '0002', bisocial_no: '2222222222'},
                {da_sbook: '20261201', nm_trade: '다상사', mn_total: 1100, ty_mth2: '57', nm_acctit_cha: null, sq_sbook: '0003', bisocial_no: ''}];
  const dp = {getRowCount: () => rows.length, getValue: (r, f) => rows[r][String(f).toLowerCase()],
              getFields: () => Object.keys(rows[0]).map((f) => ({fieldName: f.toUpperCase()})), setValue() { window.wrote = 1; }};
  const g = {getColumns: () => [{fieldName: 'da_sbook', header: {text: '일자'}}, {fieldName: 'nm_trade', header: {text: '거래처'}},
             {fieldName: 'mn_total', header: {text: '합계'}}, {fieldName: 'ty_mth2', header: {text: '유형'}}],
             getDataSource: () => dp, getItemCount: () => rows.length, getDataRow: (i) => i, setValue() { window.wrote = 1; }};
  window.Grids = {getActiveGrid: () => g};
</script></body>"""


def _read_script(tmp_path, origins=False):
    from kafa.desk import Paths
    from kafa.screen import actions as a
    from kafa.screen.server import Ctx
    Paths(tmp_path / "kafa").ensure()
    s = a.wehago_read_script(Ctx(base=tmp_path / "kafa"), "고객A", "2026-11")["script"]
    assert "고객A" not in s and "smarta.wehago.com" in s                    # 수임처 이름은 넣지 않는다 · 출처는 설정에서
    return s if origins else s.replace('"origins": ["https://smarta.wehago.com"]', '"origins": []')


def test_read_script_saves_the_list_grid_to_a_file_and_prints_counts_only(page, tmp_path):
    load(page, LIST)
    logs = []
    page.on("console", lambda m: logs.append(m.text))
    page.evaluate("() => { window.saved = null; window.__kafaSave = (name, text) => { window.saved = {name, text}; }; }")
    page.evaluate(_read_script(tmp_path))
    got = page.evaluate("window.saved")
    d = json.loads(got["text"])
    assert got["name"].startswith("kafa_위하고표_") and d["kind"] == "kafa-wehago-grid" and d["period"] == "2026-11"
    assert d["count"] == 3 and d["company_bizno"] == "9876543210" and page.evaluate("window.wrote") is None   # 위하고에 쓰지 않음
    assert d["company_name"] == "(주)합성회사"                                 # 탭 제목 '신용카드(xx기) - {수임처명}'(2026-12-19 실화면)
    # 화면의 거래처 번호(누른 줄)는 회사 번호로 보지 않는다(2026-12-19 실화면) — 회사 번호가 안 보이면 비운다
    page.evaluate("() => { document.querySelector('p.co').remove(); window.saved = null; }")
    page.evaluate(_read_script(tmp_path))
    assert json.loads(page.evaluate("window.saved")["text"])["company_bizno"] == ""
    assert d["rows"][0] == {"seq": "0001", "date": "20261103", "vendor": "가상상사", "bizno": "1234567890", "total": 55000,
                            "type": "57", "debit_name": "소모품비"}
    text = "\n".join(logs)
    assert "위하고 표 3줄(그중 2026-11 2줄)" in text and "대조표 화면의 '고친 뒤 위하고 파일 넣기'" in text
    for v in ("가상상사", "55000", "1234567890", "소모품비"):
        assert v not in text


def test_read_script_refuses_other_pages_and_the_journal_grid(page, tmp_path):
    load(page, LIST)
    logs = []
    page.on("console", lambda m: logs.append(m.text))
    page.evaluate("() => { window.saved = null; window.__kafaSave = (n, t) => { window.saved = 1; }; }")
    page.evaluate(_read_script(tmp_path, origins=True))                       # about:blank — 위하고 화면이 아님
    page.evaluate("() => { const g = Grids.getActiveGrid(); g.getColumns = () => [{fieldName: 'cd_acctit', header: {text: 'Code'}}];"
                  " g.getDataSource().getFields = () => [{fieldName: 'CD_ACCTIT'}]; }")
    page.evaluate(_read_script(tmp_path))                                     # 아래 분개 표 — 목록 표가 아님
    text = "\n".join(logs)
    assert page.evaluate("window.saved") is None
    assert "위하고 신용카드 화면이 아닙니다" in text and "신용카드 목록 표가 아닙니다(없는 칸: date · vendor · total · type)" in text


def test_console_warns_on_late_delete_after_a_try(page):
    """2026-12-19 실화면: 시험 10초쯤 뒤 위하고가 분개 줄을 DELETE 했다 — 시험이 열려 있으면 늦게 온 저장 · 삭제도 크게 알린다.
    저장 요청은 위하고 화면 저장 경로(/smarta/)의 PUT · POST · DELETE 만 센다(웹소켓 · 기록 요청은 참고)."""
    logs = _console(page, card())
    page.route("http://kafa.test/**", lambda r: r.fulfill(status=200, body="{}", headers={"Access-Control-Allow-Origin": "*"}))
    page.evaluate("kafaWatch()")
    page.evaluate("kafaTry('event')")
    page.evaluate("fetch('http://kafa.test/log/click', {method: 'POST'})")                     # 기록 요청 — 저장 아님
    page.wait_for_timeout(3300)
    page.evaluate("fetch('http://kafa.test/smarta/saac0105/6/4802/1/', {method: 'DELETE'})")   # 늦게 온 삭제
    page.wait_for_timeout(300)
    text = "\n".join(logs)
    assert "⚠ 바꾸기: 3초 동안 저장 요청이 아직 없습니다" in text and "(참고 — 저장으로 세지 않은 요청 1개: POST)" in text
    assert re.search(r"⚠ 시험 뒤 \d+\.\d초 위하고 삭제 요청 DELETE /smarta/saac0105/6/4802/1/ — 무엇이 지워졌는지", text)


HEAD = """<div id="smartASpace"><span id="headecompany">(주) 합성상사</span><div class="spacewrap_top"><dl><dt class="label">접속회사</dt>
<dd class="name ellipsis" title="(주) 합성상사">(주) 합성상사</dd><dt class="blind">등록번호</dt><dd>{regno}</dd></dl></div>
<input type="hidden" id="h_selected_SmartA_Text" value="15기 2026.01.01 ~ 2026.12.31"></div>"""


def test_read_script_takes_the_company_from_the_header_box(page, tmp_path):
    """위하고 윗줄 '접속회사' 칸(2026-12-19 실화면) — 회사 이름 · 등록번호(번호 모양일 때만, 거래처 번호보다 먼저) · 기수."""
    body = LIST.replace("<title>신용카드(14기) - (주)합성회사</title>", "").replace('<p class="co">(주)합성회사 987-65-43210</p>', "")
    for regno, want in (("111-22-33333", "1112233333"), ("개인 ", ""), ("110111-1234567", "")):   # 13자리 번호의 가운데를 집지 않는다
        load(page, body.replace("<body>", "<body>" + HEAD.format(regno=regno)))
        page.evaluate("() => { window.saved = null; window.__kafaSave = (name, text) => { window.saved = {name, text}; }; }")
        page.evaluate(_read_script(tmp_path))
        d = json.loads(page.evaluate("window.saved")["text"])
        assert d["company_name"] == "(주) 합성상사" and d["fiscal"] == "15기 2026.01.01 ~ 2026.12.31"
        assert d["company_bizno"] == want                                     # '개인'이면 번호 없음(거래처 번호를 집지 않음)
