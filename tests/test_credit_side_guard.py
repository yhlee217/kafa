"""대변 쪽 계정(미지급비용 262 · 손익 400 …)이 차변 추천으로 새지 않게 — 합성 데이터만."""
from decimal import Decimal

from kafa.cli import classify_rows
from kafa.clients import resolve_account_text
from kafa.recommend.recommender import Recommendation, Recommender
from kafa.recommend.seed import build_seed_index
from kafa.rules.models import InputRow, Verdict


def _row(**kw):
    base = dict(연도="2026", 일자="03-01", 거래처="합성상점", 구분="법인", 품명="", 공급가액=Decimal(10000),
                세액=Decimal(1000), 비과세=Decimal(0), 합계=Decimal(11000), 국세청="공제", 업태="도매",
                종목="문구", 유형="카과", 차변계정="", 대변계정="", 전표상태="미추천",
                사업자등록번호="123-45-67891", raw_index=0)
    base.update(kw)
    return InputRow(**base)


def test_seed_skips_credit_side_codes():
    """처리 이력의 환불 건은 차변=미지급비용으로 남아 있다 — 그 가맹점 시드에 들어가면 안 된다."""
    idx = build_seed_index([("합성상점", "123-45-67891", 262), ("합성상점", "123-45-67891", 262),
                            ("합성상점", "123-45-67891", 830)])
    assert idx.top_by_vendor("합성상점")[0] == 830


class _Says(Recommender):
    def __init__(self, code):
        self.code = code

    def recommend_for(self, row):
        return Recommendation(self.code, 0.9, "합성 추천", resolved=True)


def test_credit_side_recommendation_is_not_applied():
    (c,), _ = classify_rows([_row()], client_type="corporate", recommender=_Says(262))
    assert c.판정유형 == Verdict.UNRESOLVED and c.차변계정코드 is None
    (c,), _ = classify_rows([_row()], client_type="corporate", recommender=_Says(830))
    assert c.판정유형 == Verdict.RECOMMENDED and c.차변계정코드 == 830


def test_message_says_what_is_wrong_without_meal_wording():
    code, why = resolve_account_text("255")                 # (400 손익은 담당자가 허용 — debit_allowed_codes)
    assert code is None and "부가세예수금" in why and "대변 쪽 계정" in why and "식대" not in why
