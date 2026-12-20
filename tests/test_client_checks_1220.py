"""2026-12-20 담당자 대화 — 직원 없는 곳의 복리후생비(DED-009) · 음식점 과세 · 면세 섞임(VAT-MIX) · 카면 의제(수임처 속성).
docs/domain_notes.md '2026-12-20 담당자 대화'. 합성 데이터만."""
from decimal import Decimal

from kafa.cli import classify_rows
from kafa.recommend.explain import explain
from kafa.rules.deductibility import exempt_part
from kafa.rules.models import Deduct, InputRow

NOEMP = {"client_type": "individual", "has_employees": False}
REST = {"client_type": "individual", "has_employees": True, "restaurant": True}


def _row(합계=11000, 세액=1000, 공급가액=None, 비과세=0, 유형="카과", 국세청="공제",
         차변계정="(판)복리후생비", 전표상태="확정가능", 업태="음식점업", 종목="한식"):
    return InputRow(연도="2026", 일자="03-15", 거래처="합성식당", 품명="식사",
                    공급가액=Decimal(합계 - 세액 - 비과세 if 공급가액 is None else 공급가액),
                    세액=Decimal(세액), 비과세=Decimal(비과세), 합계=Decimal(합계),
                    국세청=국세청, 유형=유형, 차변계정=차변계정, 전표상태=전표상태,
                    사업자등록번호="111-11-11119", 업태=업태, 종목=종목)


def _one(row, profile=None):
    out, _ = classify_rows([row], client_type=(profile or {}).get("client_type", "corporate"), profile=profile)
    return out[0]


# ── 직원 없는 곳의 복리후생비 ──

def test_wehago_filled_welfare_at_no_employee_client_is_not_deducted():
    """위하고가 채운 복리후생비 · 카과(공제) — 직원 없는 곳이면 불공제 · 일반 + 확인. 계정은 그대로."""
    c = _one(_row(), NOEMP)
    assert c.공제여부 == Deduct.NON_DEDUCTIBLE and c.유형코드 == 3
    assert c.차변계정코드 == 811
    assert "DED-009" in c.판정근거 and c.needs_review
    assert any("직원 없는 수임처" in r for r in c.review_reasons)
    assert "직원 없는 수임처" in explain(c)


def test_already_general_welfare_only_gets_the_mark():
    c = _one(_row(유형="일반", 국세청="불공제"), NOEMP)
    assert c.공제여부 == Deduct.NON_DEDUCTIBLE and "DED-009" not in c.판정근거
    assert c.needs_review


def test_client_with_employees_or_unknown_profile_is_untouched():
    for prof in ({"client_type": "corporate", "has_employees": True}, None):
        c = _one(_row(), prof)
        assert c.공제여부 == Deduct.DEDUCTIBLE and c.유형코드 == 57 and not c.needs_review, prof


def test_other_accounts_and_decided_rows_are_untouched():
    c = _one(_row(차변계정="(판)소모품비"), NOEMP)
    assert c.공제여부 == Deduct.DEDUCTIBLE and not c.needs_review
    for status in ("전표확정", "담당자확정"):
        c = _one(_row(전표상태=status), NOEMP)
        assert c.공제여부 == Deduct.DEDUCTIBLE and "DED-009" not in c.판정근거, status


def test_switch_off_keeps_the_mark_only(tmp_path):
    import shutil
    from pathlib import Path
    cfg = tmp_path / "config"
    shutil.copytree(Path("config"), cfg)
    p = cfg / "rules.yaml"
    p.write_text(p.read_text(encoding="utf-8").replace(
        "  no_employee_welfare:\n    non_deductible: true", "  no_employee_welfare:\n    non_deductible: false"), encoding="utf-8")
    out, _ = classify_rows([_row()], client_type="individual", profile=NOEMP, config_dir=str(cfg))
    c = out[0]
    assert c.공제여부 == Deduct.DEDUCTIBLE and c.needs_review and "DED-009" not in c.판정근거


def test_recommended_welfare_gets_one_mark():
    """추천으로 복리후생비가 된 행도 같은 표시 하나(예전 '추천됨' 문구와 겹치지 않게)."""
    from kafa.recommend.recommender import build_recommender
    from kafa.recommend.seed import build_seed_from_inputrows
    hist = _row()
    rows = [hist, _row(차변계정="", 전표상태="미추천")]
    seed = build_seed_from_inputrows(rows)
    out, _ = classify_rows(rows, client_type="individual", profile=NOEMP, seed=seed,
                           recommender=build_recommender(seed))
    c = out[1]
    assert c.차변계정코드 == 811
    assert sum("직원 없는" in r for r in c.review_reasons) == 1
    assert c.공제여부 == Deduct.NON_DEDUCTIBLE


# ── 음식점 과세 · 면세 섞임 ──

def test_exempt_part_ignores_rounding():
    assert exempt_part(9091, 909) is None                     # 원 단위 버림 잔돈
    assert exempt_part(1_000_000, 99_999) is None
    assert exempt_part(49_091, 909) == Decimal(40_001)
    assert exempt_part(10_000, 0) is None and exempt_part(0, 100) is None


def test_mixed_mart_payment_at_restaurant_gets_a_mark():
    """5만 원 중 과세 1만 원 — 공급가액 49,091 · 세액 909. 금액 · 유형은 그대로, 확인 표시만."""
    c = _one(_row(합계=50000, 세액=909, 차변계정="(제)원재료비", 업태="소매", 종목="슈퍼마켓"), REST)
    assert c.needs_review and "VAT-MIX" in c.판정근거
    assert c.유형코드 == 57 and c.공제여부 == Deduct.DEDUCTIBLE
    reason = next(r for r in c.review_reasons if "섞인" in r)
    assert "9,999" in reason and "40,001" in reason


def test_general_typed_mixed_payment_is_marked_too():
    c = _one(_row(합계=50000, 세액=909, 유형="일반", 국세청="불공제", 차변계정="(제)원재료비"), REST)
    assert "VAT-MIX" in c.판정근거


def test_not_marked_for_normal_rate_non_restaurant_or_entertainment():
    assert "VAT-MIX" not in _one(_row(차변계정="(제)원재료비"), REST).판정근거          # 10% 그대로
    noREST = {"client_type": "individual", "has_employees": True}
    assert "VAT-MIX" not in _one(_row(합계=50000, 세액=909, 차변계정="(제)원재료비"), noREST).판정근거
    c = _one(_row(합계=50000, 세액=909, 차변계정="(판)접대비(기업업무추진비)"), REST)
    assert "VAT-MIX" not in c.판정근거                                               # 접대비는 의제 대상 아님


# ── 카면 의제 ──
# 국세청 '불공제'인 카면은 엔진이 유형을 일반으로 바꾼다(카면은 non_deductible.by_type 에 없어 국세청 칸을 따른다 —
# 담당자 확인 거리, docs/reports/2026-12-20_통화_보고서.md). 여기서는 카면으로 남는 행만 본다.

def test_tax_free_row_at_restaurant_is_a_deemed_candidate_without_pending_note():
    c = _one(_row(합계=40000, 세액=0, 유형="카면", 국세청="공제", 차변계정="(제)원재료비"), REST)
    assert c.의제대상여부 and c.면세매입액 == Decimal(40000)
    assert "DEEM-001" in c.판정근거 and "DEEM-090" not in c.판정근거
    assert not any("아직 정하지 않아" in r for r in c.review_reasons)


def test_tax_free_row_elsewhere_keeps_pending_note():
    c = _one(_row(합계=40000, 세액=0, 유형="카면", 국세청="공제", 차변계정="(제)원재료비"),
             {"client_type": "individual", "has_employees": True})
    assert "DEEM-090" in c.판정근거 and c.needs_review


def test_tax_free_row_with_vat_is_marked_and_counts_only_the_exempt_part():
    c = _one(_row(합계=50000, 세액=909, 유형="카면", 국세청="공제", 차변계정="(제)원재료비"), REST)
    assert "VAT-058" in c.판정근거 and c.needs_review
    assert c.의제대상여부 and c.면세매입액 == Decimal(40001)


# ── 반박 검토(2026-12-20) ──

def test_no_employee_welfare_under_suspicion_is_not_uploaded_as_deductible():
    """의심 업종(검토)이라 공제여부가 '검토'인 카과 복리후생비도 불공제 · 일반 — 업로드에 '공제'로 나가지 않게."""
    from kafa.rules.deductibility import upload_value
    c = _one(_row(업태="노래연습장", 종목="노래"), NOEMP)
    assert c.공제여부 == Deduct.NON_DEDUCTIBLE and c.유형코드 == 3
    assert upload_value(c.공제여부, c.유형코드) == "불공제"


def test_switch_off_says_do_not_deduct_instead_of_claiming_it_was_done(tmp_path):
    import shutil
    from pathlib import Path
    cfg = tmp_path / "config"
    shutil.copytree(Path("config"), cfg)
    p = cfg / "rules.yaml"
    p.write_text(p.read_text(encoding="utf-8").replace(
        "  no_employee_welfare:\n    non_deductible: true", "  no_employee_welfare:\n    non_deductible: false"), encoding="utf-8")
    out, _ = classify_rows([_row()], client_type="individual", profile=NOEMP, config_dir=str(cfg))
    assert not any("공제하지 않음" in r for r in out[0].review_reasons)
    assert any("공제로 두지 마세요" in r for r in out[0].review_reasons)


def test_refund_of_mixed_tax_free_row_cancels_the_purchase():
    from kafa.report.vat_summary import build_vat_summary
    buy = _one(_row(합계=21000, 세액=1000, 공급가액=20000, 유형="카면", 국세청="공제", 차변계정="(제)원재료비"), REST)
    back = _one(_row(합계=-21000, 세액=-1000, 공급가액=-20000, 유형="카면", 국세청="공제", 차변계정="(제)원재료비"), REST)
    assert buy.면세매입액 == Decimal(10000) and back.면세매입액 == Decimal(-10000)
    assert "VAT-058" in back.판정근거
    assert build_vat_summary([buy, back]).의제대상_면세매입액 == 0


def test_no_employee_restaurant_welfare_is_not_told_to_split_as_card_taxed():
    both = {"client_type": "individual", "has_employees": False, "restaurant": True}
    c = _one(_row(합계=30000, 세액=1000, 공급가액=29000), both)
    assert "DED-009" in c.판정근거 and "VAT-MIX" not in c.판정근거
