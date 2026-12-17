"""위하고 반영 0단계 시험 — 신용카드 화면 그림 표의 유형 칸 읽기 · 바꾸기 · 되돌리기(kafa/fetch/grid_try.py · collect try-type).
가짜 그림 표(RealGridJS 모양)와 합성 값만 — 실제 위하고는 사용자 PC 에서."""
import json

from kafa import collect
from kafa.fetch import console, grid_try
from tests.test_console_bridge import _browser, _h

CARD = """<body style="margin:0">
<div id="GRID_TOP" class="realgrid_z" style="position:absolute;top:50px;left:20px;width:700px;height:300px"><canvas width="700" height="300"></canvas></div>
<div style="position:absolute;width:0;height:0" aria-hidden="true"><input id="GRID_TOP_line"></div>
<button id="save" style="position:absolute;top:400px;left:20px" onclick="window.saved=1">저장</button>
<script>
  const vals = [{DT: '11-03', VN: '가상상사', AMT: '12000', VT: '57'}, {DT: '11-04', VN: '나상사', AMT: '5500', VT: '3'}];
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
                       {name: 'VT', fieldName: 'VT', header: {text: '유형'}, lookupDisplay: true, values: ['57', '3', '58'], labels: ['카과', '일반', '카면'],
                        editor: {type: 'dropDown'}}],
    getDataSource: () => dp, getDataRow: (i) => i,
    setCurrent(c) { this.cur = c; }, setFocus() {}, showEditor() { ed.value = ''; ed.focus(); }, commit() {},
  };
  let active = null;
  window.Grids = {getActiveGrid: () => active};
  document.getElementById('GRID_TOP').addEventListener('mousedown', () => { active = gv; });
  // 사람이 치는 길 — 번호를 치고 Tab 이면 그 값이 들어간다(목록에 없는 글자는 무시)
  ed.addEventListener('keydown', (e) => { if (e.key === 'Tab') { e.preventDefault();
    const v = ed.value.trim(); const k = ['57', '3', '58'].indexOf(v) >= 0 ? v : ['카과', '일반', '카면'].indexOf(v) >= 0 ? ['57', '3', '58'][['카과', '일반', '카면'].indexOf(v)] : null;
    if (k && gv.cur.fieldName === 'VT') dp.setValue(gv.cur.itemIndex, 'VT', k); } });
  window.vals = vals;
</script></body>"""


def test_read_and_set_the_type_cell_without_returning_other_values(tmp_path):
    pw, b = _browser()
    try:
        page = b.new_page()
        page.set_content(CARD)
        r = _h(page, {"kind": "grid_try", "op": "read", "row": 1, "col": "유형"}, tmp_path)
        assert r["ok"] and r["labels"]["before"] == "카과" and r["labels"]["raw_before"] == "57"
        assert r["labels"]["options"] == ["카과", "일반", "카면"] and r["editable"] and r["editor"] == "dropDown"
        assert "가상상사" not in json.dumps(r, ensure_ascii=False) and "12000" not in json.dumps(r)     # 다른 칸 값은 돌려주지 않는다
        s = _h(page, {"kind": "grid_try", "op": "set", "row": 1, "col": "유형", "to_label": "일반"}, tmp_path)
        assert s["ok"] and s["labels"]["after"] == "일반" and s["state_after"] == "updated" and s["changed"]["columns"] == []
        assert page.evaluate("vals[0].VT") == "3" and page.evaluate("window.saved") is None               # 저장은 누르지 않는다
        wrong = _h(page, {"kind": "grid_try", "op": "read", "row": 1, "col": "거래처"}, tmp_path)         # 엉뚱한 칸을 골라도
        assert wrong["ok"] and "가상상사" not in json.dumps(wrong, ensure_ascii=False)                    # 값은 첫 글자만
        no = _h(page, {"kind": "grid_try", "op": "read", "row": 1, "col": "없는칸"}, tmp_path)
        assert not no["ok"] and "유형" in no["columns"]
    finally:
        b.close()
        pw.stop()


def test_try_type_command_changes_then_goes_back(tmp_path, monkeypatch, capsys):
    """try-type — 사람처럼(번호를 치고 Tab) 바꾸고 다시 읽어 확인, --back 으로 원래 값. 기록은 이 PC 에(유형 낱말만)."""
    pw, b = _browser()
    try:
        page = b.new_page()
        page.set_content(CARD)
        monkeypatch.setattr(console, "send", lambda req, port=None, timeout=None: _h(page, req, tmp_path))
        base = tmp_path / "kafa"
        assert collect.main(["try-type", "--base", str(base)]) == 0
        out = capsys.readouterr().out
        assert "바꾸기 전: 카과" in out and "'3' 치고 Tab" in out and "바꾼 뒤: 일반" in out and "✓ 바뀌었습니다" in out
        assert "바뀐 칸 없음" in out and "가상상사" not in out
        assert page.evaluate("vals[0].VT") == "3"
        log = (base / "_내부" / "collect_debug" / collect.TRY_LOG).read_text(encoding="utf-8")
        assert '"before": "카과"' in log and "가상상사" not in log
        assert collect.main(["try-type", "--base", str(base), "--back"]) == 0                          # 되돌리기
        assert "바꾼 뒤: 카과" in capsys.readouterr().out and page.evaluate("vals[0].VT") == "57"
        assert collect.main(["try-type", "--base", str(base), "--how", "api", "--to", "카면"]) == 0        # 표 기능으로
        assert "표 기능" in capsys.readouterr().out and page.evaluate("vals[0].VT") == "58"
    finally:
        b.close()
        pw.stop()


def test_pick_target_and_type_words():
    assert grid_try.pick_target("카과", [], {"카과": "일반"}) == "일반"
    assert grid_try.pick_target("모름", ["카과", "모름"], {}) == "카과" and grid_try.pick_target("", [], {}) == ""
    assert {"카과", "일반", "57", "3"} <= grid_try.type_words()
    out = grid_try.safe_labels({"labels": {"before": "가상상사", "options": ["카과", "주식회사가상"]}, "field": "VT",
                                "prints_before": {"VT": "a", "VN": "b"}, "prints_after": {"VT": "c", "VN": "d"}}, {"카과"})
    assert out["labels"]["before"].startswith("가") and "상사" not in out["labels"]["before"] and out["changed"]["columns"] == ["VN"]
