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
    assert ("80200", "차변", "○ #월 급여") in got and ("25400", "대변", "갑근세(예수)") in got and ("10300", "대변", "○ 차인지급") in got
    for secret in ("3000000", "3,000,000", "2815000", "가상일", "가상식당", "복리후생비"):
        assert secret not in out
