"""세액 없는 카과 행 → 불공제 · 유형 일반(DED-008). 간이과세자도 세액이 있으면 공제, 없으면 불공제
(담당자 확인 2026-11-26 — docs/domain_notes.md). 합성 데이터만."""
import shutil
from decimal import Decimal
from pathlib import Path

from kafa.cli import classify_rows
from kafa.recommend.explain import explain
from kafa.recommend.recommender import build_recommender
from kafa.recommend.seed import build_seed_from_inputrows
from kafa.rules.models import Deduct, InputRow


def _row(합계=11000, 세액=0, 공급가액=None, 비과세=0, 유형="카과", 국세청="공제",
         차변계정="(판)소모품비", 전표상태="확정가능", 거래처="합성분식", bizno="111-11-11119"):
    return InputRow(연도="2026", 일자="03-15", 거래처=거래처, 품명="분식",
                    공급가액=Decimal(합계 - 세액 - 비과세 if 공급가액 is None else 공급가액),
                    세액=Decimal(세액), 비과세=Decimal(비과세), 합계=Decimal(합계),
                    국세청=국세청, 유형=유형, 차변계정=차변계정, 전표상태=전표상태,
                    사업자등록번호=bizno, 업태="음식점업", 종목="분식")


def _one(row, **kw):
    out, _ = classify_rows([row], client_type="corporate", **kw)
    return out[0]


def test_no_vat_card_row_becomes_non_deductible():
    c = _one(_row())
    assert c.공제여부 == Deduct.NON_DEDUCTIBLE and c.유형코드 == 3
    assert "DED-008" in c.판정근거
    assert "세액 없음" in c.추천근거
    assert "세액 없음" in explain(c)
    assert not c.needs_review


def test_row_with_vat_stays_deductible():
    c = _one(_row(합계=11000, 세액=1000))
    assert c.공제여부 == Deduct.DEDUCTIBLE and c.유형코드 == 57
    assert "DED-008" not in c.판정근거


def test_file_without_vat_column_is_left_alone():
    """세액 칸이 없는 파일 — 세액은 0 으로 읽히지만 공급가액이 합계와 안 맞는다(통째로 불공제가 되면 안 된다)."""
    c = _one(_row(합계=11000, 세액=0, 공급가액=10000))
    assert c.공제여부 == Deduct.DEDUCTIBLE and c.유형코드 == 57
    c = _one(_row(합계=11000, 세액=0, 공급가액=0))          # 공급가액도 없다
    assert c.공제여부 == Deduct.DEDUCTIBLE


def test_tax_free_and_zero_rated_types_are_kept():
    for label, code in (("카면", 58), ("카영", 59)):
        c = _one(_row(유형=label))
        assert c.유형코드 == code, label
        assert "DED-008" not in c.판정근거, label


def test_already_non_deductible_row_is_not_touched_again():
    c = _one(_row(유형="일반", 국세청="불공제"))
    assert c.공제여부 == Deduct.NON_DEDUCTIBLE and c.유형코드 == 3
    assert "DED-008" not in c.판정근거


def test_rows_the_officer_decided_are_kept():
    """위하고 '전표확정' · 전표 검토로 담당자가 정한 행은 세액이 없어도 그대로."""
    for status in ("전표확정", "담당자확정"):
        c = _one(_row(전표상태=status))
        assert c.공제여부 == Deduct.DEDUCTIBLE and c.유형코드 == 57, status


def test_restaurant_client_gets_a_check_mark():
    """음식점은 면세 식재료일 수 있다(카면 · 의제매입) — 불공제로 두되 전표 검토에 올라오게."""
    c = _one(_row(), profile={"restaurant": True})
    assert c.공제여부 == Deduct.NON_DEDUCTIBLE and c.유형코드 == 3
    assert c.needs_review
    assert any("카면" in r for r in c.review_reasons)


def test_refund_without_vat():
    c = _one(_row(합계=-11000))
    assert c.공제여부 == Deduct.NON_DEDUCTIBLE and c.유형코드 == 3
    assert c.reversal_applied


def test_zero_won_row_is_left_alone():
    c = _one(_row(합계=0))
    assert "DED-008" not in c.판정근거


def test_service_charge_rule_still_comes_first():
    c = _one(_row(합계=12000, 비과세=1000))
    assert c.공제여부 == Deduct.NON_DEDUCTIBLE
    assert "DED-005" in c.판정근거 and "DED-008" not in c.판정근거


def test_recommended_row_without_vat():
    """처리 전 행(미추천)도 — 추천으로 계정이 정해진 뒤에 세액을 본다."""
    done = [_row(세액=1000, 거래처=f"분식{i}", bizno=f"10{i}-11-11111") for i in range(4)]
    new = _row(차변계정="", 전표상태="미추천", 거래처="새분식", bizno="300-33-33333")
    seed = build_seed_from_inputrows(done)
    out, _ = classify_rows(done + [new], client_type="corporate", seed=seed,
                           recommender=build_recommender(seed))
    c = out[-1]
    assert c.차변계정코드 is not None
    assert c.공제여부 == Deduct.NON_DEDUCTIBLE and c.유형코드 == 3
    assert all(x.공제여부 == Deduct.DEDUCTIBLE for x in out[:-1])


def test_switch_off_in_config(tmp_path):
    cfg = tmp_path / "config"
    shutil.copytree(Path(__file__).resolve().parents[1] / "config", cfg)
    rules = cfg / "rules.yaml"
    text = rules.read_text(encoding="utf-8")
    assert "  no_vat:\n    non_deductible: true" in text
    rules.write_text(text.replace("  no_vat:\n    non_deductible: true",
                                  "  no_vat:\n    non_deductible: false"), encoding="utf-8")
    c = _one(_row(), config_dir=str(cfg))
    assert c.공제여부 == Deduct.DEDUCTIBLE and c.유형코드 == 57


def test_type_history_note_comes_before_the_no_vat_note():
    """이력이 카과라도 이 건은 세액이 없어 일반 — 근거 문장의 마지막 말이 최종 유형."""
    done = [_row(세액=1000, 전표상태="전표확정") for _ in range(2)]
    new = _row(차변계정="", 전표상태="미추천", 유형="일반", 국세청="불공제")
    out, _ = classify_rows(done + [new], client_type="corporate")
    c = out[-1]
    assert "TYPE-HIST" in c.판정근거 and "DED-008" in c.판정근거
    assert c.유형코드 == 3
    assert c.추천근거.rstrip().endswith("불공제(간이과세자 등)")


def test_no_vat_rows_are_not_learned_as_the_vendors_type():
    """규칙이 일반으로 바꾼 세액 없는 건을 아버님이 확정해도 같은 가맹점의 세액 있는 건으로 번지지 않는다."""
    from kafa.recommend.type_seed import build_type_index_from_inputrows
    decided = [_row(유형="일반", 국세청="불공제", 전표상태="담당자확정") for _ in range(2)]
    assert build_type_index_from_inputrows(decided).empty
    new = _row(세액=1000, 차변계정="", 전표상태="미추천")
    out, _ = classify_rows(decided + [new], client_type="corporate")
    c = out[-1]
    assert "TYPE-HIST" not in c.판정근거
    assert c.공제여부 == Deduct.DEDUCTIBLE and c.유형코드 == 57


def test_store_type_records_skip_no_vat_rows(tmp_path):
    from kafa.store.db import VoucherStore
    rows = [_row(유형="일반", 국세청="불공제", 전표상태="담당자확정", 거래처="간이가게", bizno="222-22-22222"),
            _row(세액=1000, 전표상태="담당자확정", 거래처="일반가게", bizno="333-33-33333")]
    out, _ = classify_rows(rows, client_type="corporate")
    store = VoucherStore(tmp_path / "v.db")
    store.upsert_vouchers("합성수임처", "2026-03", out, source_file="a.xlsx")
    recs = store.type_records("합성수임처")
    assert [r[0] for r in recs] == ["일반가게"]
