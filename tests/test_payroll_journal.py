"""급여 2단계 — 위하고 일반전표 급여 전표 읽기(kafa/payroll/journal.py · kafa/fetch/wehago_payroll_journal.js). 합성 값만.
실화면 구조(2026-12-19): 그달 전표 하나 · 차변 사람마다 급여 계정 · 대변 사람마다 미지급비용 · 예수금 하나에 적요로 항목마다 한 줄."""
import json

import pytest

from kafa.payroll import journal, reconcile

FIELDS = ["year", "month", "day", "no_acct", "ty_gubn", "cd_acctit", "nm_acctit", "nm_remark", "mn_bungae1", "mn_bungae2", "nm_trade"]


def _rows():
    rows = []
    people = [("가상일", 3_000_000, 2_700_000), ("가상이", 2_500_000, 2_260_000)]
    for name, gross, net in people:
        rows.append(["2026", "11", "30", "3", "3", "50400", "급여", "직원급여 미지급", gross, 0, name])
        rows.append(["2026", "11", "30", "3", "4", "26200", "미지급비용", f"급여{name}", 0, net, name])
    for memo, amt in (("갑근세예수", 200_000), ("주민세예수", 20_000), ("국민연금예수", 150_000), ("의료보험예수", 120_000),
                      ("고용보험예수", 40_000), ("장기요양보험예수", 10_000)):
        rows.append(["2026", "11", "30", "3", "4", "25400", "예수금", memo, 0, amt, "가상기관"])
    rows.append(["2026", "11", "30", "4", "3", "81100", "복리후생비", "가상식당 식대", 30_000, 0, "가상식당"])
    rows.append(["2026", "11", "30", "4", "4", "10300", "보통예금", "", 0, 30_000, ""])
    return [dict(zip(FIELDS, r)) for r in rows]


def _run_script(rows, with_copy=True):
    from tests.test_console_bridge import _browser
    js = journal.script()
    pw, b = _browser()
    try:
        pg = b.new_page()
        logs = []
        pg.on("console", lambda m: logs.append(m.text))
        pg.set_content(f"""<body><script>
  const rows = {json.dumps(rows, ensure_ascii=False)};
  const dp = {{getRowCount: () => rows.length, getValue: (r, f) => rows[r][f], getFields: () => {json.dumps([{"fieldName": f} for f in FIELDS])}}};
  window.Grids = {{getActiveGrid: () => ({{getDataSource: () => dp, getColumns: () => []}})}};
  console.table = () => {{}};
  {"window.copy = (t) => { window.got = t; };" if with_copy else ""}
</script></body>""")
        pg.evaluate(js)
        got = pg.evaluate("window.got || null")
    finally:
        b.close()
        pw.stop()
    return got, "\n".join(logs)


def test_script_sums_payroll_voucher_shapes_only():
    got, log = _run_script(_rows())
    data = json.loads(got)
    assert data["kafa"] == "payroll-journal" and data["vouchers"] == 1 and data["rows"] == 10 and data["months"] == ["2026-11"]
    assert not data["unbalanced"]
    text = got + log
    for secret in ("가상일", "가상이", "가상식당", "복리후생비", "가상기관"):          # 사원 이름 · 거래처 · 급여 아닌 전표는 담지 않는다
        assert secret not in text
    gross = [x for x in data["lines"] if x["name"] == "급여"]
    assert gross == [{"side": "debit", "code": "50400", "name": "급여", "memo": "", "sum": 5_500_000, "n": 2}]   # 적요는 예수금 줄만


def test_payment_and_retirement_vouchers_in_the_same_month_are_not_summed():
    """같은 달의 원천세 · 4대보험 납부(차변 예수금), 지난달 급여 지급(차변 미지급비용), 퇴직급여 전표는 급여 전표가 아니다(반박 검토)."""
    rows = _rows()
    extra = [["2026", "11", "10", "7", "3", "26200", "미지급비용", "10월 급여 지급", 4_900_000, 0, ""],
             ["2026", "11", "10", "7", "4", "10300", "보통예금", "", 0, 4_900_000, ""],
             ["2026", "11", "10", "8", "3", "25400", "예수금", "갑근세예수", 220_000, 0, ""],
             ["2026", "11", "10", "8", "4", "10300", "보통예금", "", 0, 220_000, ""],
             ["2026", "11", "25", "9", "3", "80600", "퇴직급여", "퇴직연금", 450_000, 0, ""],
             ["2026", "11", "25", "9", "4", "10300", "보통예금", "", 0, 450_000, ""]]
    got, _ = _run_script(rows + [dict(zip(FIELDS, r)) for r in extra])
    data = json.loads(got)
    assert data["vouchers"] == 1 and data["days"] == ["30"]
    r = journal.classify(data)
    assert r["values"]["gross"] == 5_500_000 and r["values"]["net"] == 4_960_000 and r["values"]["income_tax"] == 200_000


def test_retirement_tax_line_is_not_income_tax():
    data = {"kafa": "payroll-journal", "lines": [{"side": "credit", "name": "예수금", "memo": "퇴직소득세예수", "sum": 30_000, "n": 1},
                                                  {"side": "debit", "name": "퇴직급여", "memo": "", "sum": 450_000, "n": 1}]}
    r = journal.classify(data)
    assert r["values"] == {} and len(r["other"]) == 2


def test_memo_mask_hides_names_in_any_script():
    from tests.test_console_bridge import _browser
    rows = _rows()
    memos = ["급여 王小明", "급여 Иван", "급여 ＫＩＭ", "급여고용석", "급여 연금희", "급여홍길동１２３", "갑근세예수"]
    for i, m in enumerate(memos):
        rows.append(dict(zip(FIELDS, ["2026", "11", "30", "3", "4", "25400", "예수금", m, 0, 1, ""])))
    rows[0]["mn_bungae1"] += len(memos)                                             # 차대 맞게
    got, log = _run_script(rows)
    for secret in ("王小明", "Иван", "ＫＩＭ", "고용석", "연금희", "홍길동", "１２３"):
        assert secret not in got and secret not in log
    memo = {x["memo"] for x in json.loads(got)["lines"]}
    assert {"○", "갑근세예수"} <= memo and not any(m in memo for m in ("급여고용", "급여 연금"))
    for name_like in ("주민세", "고용", "원천세"):                                    # 낱말로만 된 이름도 덩어리째 가린다
        rows2 = _rows() + [dict(zip(FIELDS, ["2026", "11", "30", "3", "4", "25400", "예수금", f"급여 {name_like}", 0, 1, ""]))]
        rows2[0]["mn_bungae1"] += 1
        g2, l2 = _run_script(rows2)
        assert f"급여 {name_like}" not in g2 and f"급여 {name_like}" not in l2


def test_classify_fills_items_and_matches_the_payroll_ledger(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    got, _ = _run_script(_rows())
    r = journal.read(got, "2026-11")
    assert r["values"] == {"gross": 5_500_000, "net": 4_960_000, "income_tax": 200_000, "local_tax": 20_000, "pension": 150_000,
                           "health": 120_000, "employ": 40_000, "care": 10_000}
    assert not r["other"] and not r["notes"]
    payroll = {"gross": 5_500_000, "pension": 150_000, "health": 120_000, "care": 10_000, "employ": 40_000,
               "income_tax": 200_000, "local_tax": 20_000, "net": 4_960_000}
    res = reconcile.check({"payroll": payroll, "journal": r["values"]})
    rows = {x["key"]: x["status"] for x in res["rows"]}
    assert all(rows[k] == "ok" for k in rows if k.startswith("j_")) and rows["net_calc"] == "ok"
    payroll["gross"] = 5_400_000                                                   # 급여대장과 다르면 그 줄만 차이
    rows = {x["key"]: x["status"] for x in reconcile.check({"payroll": payroll, "journal": r["values"]})["rows"]}
    assert rows["j_gross"] == "diff" and rows["j_net"] == "ok"


def test_unknown_lines_are_shown_not_guessed_and_month_mismatch_is_noted():
    rows = _rows()
    rows.insert(2, dict(zip(FIELDS, ["2026", "11", "30", "3", "3", "13100", "선급금", "가상일", 50_000, 0, ""])))
    rows[3]["mn_bungae2"] = 2_750_000                                              # 차대 맞게(합성)
    got, _ = _run_script(rows)
    r = journal.read(got, "2026-11")
    assert r["other"] == [{"side": "차변", "name": "선급금", "memo": "", "n": 1, "sum": 50_000}]
    assert any("선급금" in n and "50,000원" in n for n in r["notes"])
    with pytest.raises(journal.JournalError, match="귀속월"):                    # 다른 달 결과는 채우지 않는다
        journal.read(got, "2026-10")
    data = json.loads(got)
    data["months"] = ["2026-10", "2026-11"]
    with pytest.raises(journal.JournalError, match="여러 달"):
        journal.read(json.dumps(data), "2026-11")


def test_one_line_holding_two_items_is_not_given_to_the_first_rule():
    data = {"kafa": "payroll-journal", "lines": [{"side": "credit", "name": "예수금", "memo": "갑근세/주민세예수", "sum": 220_000, "n": 1}]}
    r = journal.classify(data)
    assert r["values"] == {} and r["other"][0]["memo"] == "갑근세/주민세예수"


def test_salary_voucher_paid_straight_from_the_bank_is_reported():
    rows = _rows() + [dict(zip(FIELDS, r)) for r in (["2026", "11", "30", "9", "3", "80500", "잡급", "", 1_000_000, 0, ""],
                                                     ["2026", "11", "30", "9", "4", "10300", "보통예금", "", 0, 1_000_000, ""])]
    got, _ = _run_script(rows)
    r = journal.read(got, "2026-11")
    assert r["skipped"] == 1 and any("넣지 않았습니다" in n for n in r["notes"]) and r["values"]["gross"] == 5_500_000


def test_paste_without_copy_prints_one_line_and_bad_text_is_refused():
    got, log = _run_script(_rows(), with_copy=False)
    assert got is None and '"kafa":"payroll-journal"' in log
    with pytest.raises(journal.JournalError):
        journal.read("아무 글")
    with pytest.raises(journal.JournalError):
        journal.read('{"kafa": "다른 것"}')
