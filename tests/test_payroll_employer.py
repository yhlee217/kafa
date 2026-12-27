"""4대보험 회사분 월말 전표(G5, kafa/payroll/employer.py) — 합성 값만(금액 · 이름은 지어낸 것)."""
import pytest

from kafa.payroll import employer as em
from kafa.payroll import people as pp
from kafa.payroll import reconcile as rc
from kafa.payroll.people import PayrollError

BILL = {"health": "1,000,000", "care": "130,000", "pension": "1,200,000", "employ": "250,000", "accident": "90,000"}
TRADES = [{"code": "00404", "name": "국민건강보험공단"}, {"code": "00403", "name": "국민연금관리공단"},
          {"code": "00405", "name": "근로복지공단"}]
JOURNAL = {"health": "500,000", "care": "65,000", "pension": "600,000", "employ": "110,000"}


@pytest.fixture
def client():
    pp.save_person("가나상사", "1", "가", "802")      # 판관 1명
    pp.save_person("가나상사", "2", "나", "603")      # 공사(도급) 2명
    pp.save_person("가나상사", "3", "다", "603")
    from kafa import client_basics as cb
    cb._save_all({"가나상사": {"일반": TRADES}})
    return "가나상사"


def _lines(v):
    return [(x["side"], x["code"], x["amount"]) for x in v["lines"]]


def test_one_voucher_per_insurance_balanced_and_split_by_band(client):
    rc.save_month(client, "2026-01", {"bill": BILL, "journal": JOURNAL, "office": {"health": "70,000", "pension": "150,000"}})
    r = em.build(client, "2026-01", trades=TRADES)
    assert r["day"] == 31 and r["employee_from"] == "journal" and not r["skipped"]
    v = {x["kind"]: x for x in r["vouchers"]}
    assert list(v) == ["health", "pension", "employ", "accident"]
    # 건강: 대변 미지급금 두 줄(건강 · 장기요양) / 차변 예수금(합쳐서) + (판)보험료 판관 몫 + (도)보험료 나머지
    assert _lines(v["health"]) == [("차변", 254, 565000), ("차변", 821, 70000), ("차변", 621, 495000),
                                   ("대변", 253, 1000000), ("대변", 253, 130000)]
    assert _lines(v["pension"]) == [("차변", 254, 600000), ("차변", 817, 150000), ("차변", 617, 450000), ("대변", 253, 1200000)]
    assert _lines(v["employ"]) == [("차변", 254, 110000), ("차변", 621, 140000), ("대변", 253, 250000)]
    assert _lines(v["accident"]) == [("차변", 621, 90000), ("대변", 253, 90000)]      # 산재는 전부 회사분
    for x in r["vouchers"]:
        assert sum(l["amount"] for l in x["lines"] if l["side"] == "차변") == sum(l["amount"] for l in x["lines"] if l["side"] == "대변")
    assert {l["trade_code"] for l in v["health"]["lines"]} == {"00404"} and v["health"]["lines"][0]["memo"] == "건강보험료"
    assert {l["trade_code"] for l in v["accident"]["lines"]} == {"00405"} and not r["notes"]


def test_bad_numbers_skip_only_that_insurance(client):
    rc.save_month(client, "2026-02", {"bill": {**BILL, "employ": "100,000"}, "journal": JOURNAL,
                                      "office": {"pension": "700,000"}})
    r = em.build(client, "2026-02")
    why = {x["kind"]: x["why"] for x in r["skipped"]}
    assert "근로자분(110,000)이 고지액(100,000)보다" in why["employ"]          # 고지보다 많이 뗐으면 만들지 않는다
    assert "판관 몫(700,000)이 회사분(600,000)보다" in why["pension"]
    assert [x["kind"] for x in r["vouchers"]] == ["health", "accident"]


def test_without_journal_uses_payroll_deductions_and_says_so(client):
    rc.save_month(client, "2026-03", {"bill": BILL, "payroll": {"pension": "600,000", "health": "500,000", "care": "65,000", "employ": "110,000"}})
    r = em.build(client, "2026-03")
    assert r["employee_from"] == "payroll" and any("급여자료 공제" in n for n in r["notes"])
    assert len(r["vouchers"]) == 4


def test_no_bill_no_deductions_or_mixed_bands_stop(client):
    with pytest.raises(PayrollError, match="고지\\(전체\\)를 먼저"):
        em.build(client, "2026-04")
    rc.save_month(client, "2026-04", {"bill": BILL})
    r = em.build(client, "2026-04")                                  # 근로자분이 없으면 산재만
    assert [x["kind"] for x in r["vouchers"]] == ["accident"] and any("근로자분" in x["why"] for x in r["skipped"])
    pp.save_person(client, "4", "라", "504")                         # 제조 사원이 섞이면 현장 계정을 정할 수 없다
    with pytest.raises(PayrollError, match="섞여"):
        em.build(client, "2026-04")


def test_unknown_trade_is_left_blank_with_a_note(client):
    rc.save_month(client, "2026-05", {"bill": {"accident": "90,000"}})
    r = em.build(client, "2026-05", trades=[{"code": "1", "name": "다른공단"}])
    assert r["vouchers"][0]["lines"][0]["trade_code"] == "" and any("근로복지공단" in n for n in r["notes"])


def test_action_makes_a_file_for_months_in_range(client, tmp_path):
    from openpyxl import load_workbook

    from kafa.desk import Paths
    from kafa.screen import actions as a
    from kafa.screen.server import Ctx
    base = tmp_path / "kafa"
    Paths(base).ensure()
    ctx = Ctx(base=base)
    a.client_save(ctx, client, {}, new=True)
    rc.save_month(client, "2026-06", {"bill": BILL, "journal": JOURNAL})
    rc.save_month(client, "2026-08", {"bill": BILL, "journal": JOURNAL, "office": {"pension": "9,999,999"}})
    r = a.payroll_employer(ctx, client, "2026-06", "2026-08")
    assert [m["month"] for m in r["results"]] == ["2026-06", "2026-08"] and r["missing"] == ["2026-07"]
    assert r["file_name"] == "4대보험회사분_2026-06~2026-08.xlsx"
    ws = load_workbook(r["file"]).active
    rows = list(ws.iter_rows(min_row=2, values_only=True))
    assert ws.cell(1, 1).value == "월" and {x[0] for x in rows} == {6, 8}
    for m in (6, 8):
        for n in {x[2] for x in rows if x[0] == m}:
            vr = [x for x in rows if x[0] == m and x[2] == n]
            assert sum(x[9] or 0 for x in vr) == sum(x[10] or 0 for x in vr)
    assert any("판관 몫" in x["why"] for x in r["results"][1]["skipped"])      # 8월 연금은 판관 몫이 커서 빠짐


def test_months_between_limits():
    assert em.months_between("2026-11", "2027-02") == ["2026-11", "2026-12", "2027-01", "2027-02"]
    assert em.months_between("2027-02", "2026-11")[0] == "2026-11"
    with pytest.raises(PayrollError):
        em.months_between("2020-01", "2026-01")


def test_all_office_staff_puts_the_whole_company_share_in_office_accounts():
    pp.save_person("다라상사", "1", "가", "802")
    rc.save_month("다라상사", "2026-01", {"bill": BILL, "journal": JOURNAL})
    r = em.build("다라상사", "2026-01")
    v = {x["kind"]: x for x in r["vouchers"]}
    assert len(v) == 4 and not r["skipped"]
    assert _lines(v["health"])[:2] == [("차변", 254, 565000), ("차변", 821, 565000)]
    assert _lines(v["pension"])[:2] == [("차변", 254, 600000), ("차변", 817, 600000)]


def test_empty_people_table_says_so():
    rc.save_month("마바상사", "2026-01", {"bill": {"accident": "90,000"}})
    r = em.build("마바상사", "2026-01")
    why = {x["kind"]: x["why"] for x in r["skipped"]}
    assert not r["vouchers"] and "사원이 없어" in why["accident"] and "› 사원" in why["accident"]   # 메뉴 이름 · 한 갈래(여덟 번째 써 보기 낮음)
    assert next(x for x in r["skipped"] if x["kind"] == "accident").get("need_people")


def test_partial_journal_takes_each_insurance_from_a_source_that_has_all_its_items(client):
    """일반전표 칸이 일부만 있으면 그 보험만 급여자료로 — 빠진 항목을 0 으로 보아 예수금 줄이 없어지지 않게(반박 검토)."""
    rc.save_month(client, "2026-07", {"bill": BILL, "journal": {"pension": "600,000", "health": "500,000"},
                                      "payroll": {"health": "500,000", "care": "65,000", "pension": "600,000", "employ": "110,000"}})
    r = em.build(client, "2026-07")
    v = {x["kind"]: x for x in r["vouchers"]}
    assert _lines(v["health"])[0] == ("차변", 254, 565000) and _lines(v["employ"])[0] == ("차변", 254, 110000)
    assert _lines(v["pension"])[0] == ("차변", 254, 600000)
    assert any("건강보험 · 고용보험: 근로자분을 급여자료" in n for n in r["notes"])
    rc.save_month(client, "2026-07", {"bill": BILL, "journal": {"pension": "600,000", "health": "500,000"}})
    r = em.build(client, "2026-07")                                   # 급여자료도 없으면 그 보험은 만들지 않는다
    why = {x["kind"]: x["why"] for x in r["skipped"]}
    assert "장기요양 둘 다" in next(x for x in r["skipped"] if x["kind"] == "health")["hint"] and "employ" in why and [x["kind"] for x in r["vouchers"]] == ["pension", "accident"]
