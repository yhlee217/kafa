"""위하고 반영 0단계 시험 — 신용카드 화면 그림 표의 유형 칸 읽기 · 바꾸기 · 되돌리기(kafa/fetch/grid_try.py · collect try-type).
판단은 통로 안(가리기 전 값), 밖으로는 가린 보고만. 가짜 그림 표(RealGridJS 모양)와 합성 값만 — 실제 위하고는 사용자 PC 에서."""
import json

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
    setValue(i, f, v) { vals[i][f] = String(v); state[i] = 'updated'; },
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
    const v = ed.value.trim(); const k = v === '' ? '' : CODES.indexOf(v) >= 0 ? v : LABELS.indexOf(v) >= 0 ? CODES[LABELS.indexOf(v)] : null;
    if (k !== null && gv.cur.fieldName === 'VT') dp.setValue(gv.cur.itemIndex, 'VT', k); } });
  window.vals = vals; window.gv = gv;
</script></body>""" % (json.dumps(list(labels), ensure_ascii=False), json.dumps(first), "true" if editable else "false")


@pytest.fixture
def page(tmp_path, monkeypatch):
    pw, b = _browser()
    pg = b.new_page()
    monkeypatch.setattr(console, "send", lambda req, port=None, timeout=None: _h(pg, req, tmp_path))
    yield pg
    b.close()
    pw.stop()


def test_read_gives_only_type_words(page, tmp_path):
    page.set_content(card())
    r = _h(page, {"kind": "grid_try", "op": "read", "row": 1, "col": "유형"}, tmp_path)
    assert r["ok"] and r["type_column"] and r["labels"] == {"now": "카과", "options": ["카과", "일반", "카면"]} and r["editable"]
    wrong = _h(page, {"kind": "grid_try", "op": "read", "row": 1, "col": "합계"}, tmp_path)
    s = json.dumps(wrong, ensure_ascii=False)
    assert wrong["ok"] and not wrong["type_column"] and "550" not in s and "가상상사" not in s          # 엉뚱한 칸은 값이 하나도 안 나온다
    no = _h(page, {"kind": "grid_try", "op": "read", "row": 1, "col": "없는칸"}, tmp_path)
    assert not no["ok"] and "유형" in no["columns"]


def test_try_then_back_like_a_person(page, tmp_path, capsys):
    page.set_content(card())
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
    page.set_content(card(labels=("57.카과", "3.일반", "58.카면")))
    assert collect.main(["try-type", "--how", "api", "--to", "카면"]) == 0
    assert page.evaluate("vals[0].VT") == "58" and "표 기능" in capsys.readouterr().out       # 가린 글자가 아니라 실제 코드로
    page.evaluate("vals.reverse()")                                                           # 다시 조회 · 정렬로 줄이 바뀜
    assert collect.main(["try-type", "--back"]) == 1
    assert "다릅니다" in capsys.readouterr().out and page.evaluate("vals[0].VT") == "3"        # 다른 거래에는 쓰지 않는다


def test_refuses_read_only_and_non_type_columns(page, tmp_path, capsys):
    page.set_content(card(editable=False))
    assert collect.main(["try-type", "--how", "api"]) == 1 and "읽기 전용" in capsys.readouterr().out
    assert page.evaluate("vals[0].VT") == "57"
    page.set_content(card())
    assert collect.main(["try-type", "--col", "거래처", "--how", "api"]) == 1
    out = capsys.readouterr().out
    assert "유형 칸으로 보이지 않아" in out and "가상상사" not in out and page.evaluate("vals[0].VN") == "가상상사"


def test_blank_cell_goes_back_to_blank_and_blocked_save_is_reported(page, tmp_path, capsys):
    page.set_content(card(first=""))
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
