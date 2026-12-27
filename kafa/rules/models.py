"""룰 엔진 데이터 모델.

판정유형(Verdict):
  - rule_confirmed : 확정 규칙으로 결정. 근거 = 규칙ID. 신뢰도 개념 없음(=1.0 표기).
  - recommended    : 미추천 해소 등 추천(Phase 2). 신뢰도 0~1 의미 있음.
  - unresolved     : 결정 불가. 담당자 확인 필요.
  - review         : 자동 확정 금지, 담당자 확인 플래그(예: 비영업용 승용차 의심).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from enum import Enum
from typing import Optional


class Verdict(str, Enum):
    RULE_CONFIRMED = "rule_confirmed"
    RECOMMENDED = "recommended"
    UNRESOLVED = "unresolved"
    REVIEW = "review"


class Deduct(str, Enum):
    """공제여부 3단."""
    DEDUCTIBLE = "공제"
    NON_DEDUCTIBLE = "불공제"
    REVIEW = "검토"   # 담당자 확인 필요 (자동 확정 금지)


# 같은 가맹점 이력으로 유형을 채운 행의 규칙 ID(kafa/recommend/type_seed.py 가 붙이고 rules/type_policy.py 가 본다)
RULE_TYPE_HIST = "TYPE-HIST"

@dataclass
class RuleResult:
    """단일 룰 함수의 산출. value + 판정유형 + 근거 규칙ID + (선택)신뢰도."""
    value: object
    verdict: Verdict
    rule_id: str
    confidence: Optional[float] = None   # recommended 에만 의미
    note: str = ""


@dataclass
class InputRow:
    """다운로드본(.xlsx) 1행을 정규화한 입력. 양식엔 없지만 판정에 쓰는 컬럼 포함.

    금액은 Decimal 로 보관(부동소수 오차 방지).
    """
    연도: str = ""
    일자: str = ""
    code: str = ""
    거래처: str = ""
    구분: str = ""          # 가맹점 법인격(법인/일반) — 고객사 아님(1.4)
    품명: str = ""
    공급가액: Decimal = Decimal(0)
    세액: Decimal = Decimal(0)
    비과세: Decimal = Decimal(0)
    합계: Decimal = Decimal(0)
    국세청: str = ""        # 공제/불공제 자동추정값(참고)
    업태: str = ""          # 가맹점 업종(1.5)
    종목: str = ""
    유형: str = ""          # 위하고 1차 분류 라벨(있을 수도, 미추천일 수도)
    차변계정: str = ""      # 계정명(한글). 미추천이면 비어있음.
    대변계정: str = ""
    관리: str = ""
    전표상태: str = ""      # 미추천 / 중복전표 / ...
    사업자등록번호: str = ""
    승인번호: str = ""       # 위하고 다운로드본엔 없다(칸이 비어 있음) — 개인카드 넣기(카드사 이용내역)가 붙인 칸에서. 대행사 조회에만(lookup/approvals)

    # 원본 추적용(마스킹 전 식별). 디버그/리포트에서만.
    raw_index: Optional[int] = None

    # 결제대행사 건에서 찾은 실제 가게 · 상품(대행사 조회 · 수임처 답 — 이 PC 안에서만). 처리하기가 채운다(desk._found_hook).
    # 상품은 클로드 질문의 품명 자리에(가게 이름으로 가린 뒤) 들어가고, 가게 이름은 가리는 데만 쓴다. 업로드본에는 나가지 않는다.
    실제가맹점: str = ""
    실제품목: str = ""
    # 담당자가 전표 검토에서 유형을 바꾼 건의 위하고 원래 유형 — 검토 리포트 근거에 '위하고 카과 → 담당자가 카면으로'(열한 번째 써 보기 낮음)
    원래유형: str = ""


@dataclass
class ClassifiedRow:
    """룰 엔진 출력 1행 (spec Phase 1 컬럼)."""
    유형코드: Optional[int] = None
    차변계정코드: Optional[int] = None
    대변계정코드: Optional[int] = None
    대변거래처: str = ""              # 카드사 (양식엔 없을 수 있음 — 배치 귀속)
    공제여부: Optional[Deduct] = None
    의제대상여부: bool = False
    면세매입액: Decimal = Decimal(0)
    판정근거: list[str] = field(default_factory=list)   # 규칙ID 목록
    판정유형: Verdict = Verdict.RULE_CONFIRMED
    신뢰도: Optional[float] = None
    추천근거: str = ""                # Phase 2 추천 시 근거 설명(리포트용)

    skipped: bool = False             # 중복전표 등 스킵
    skip_reason: str = ""
    dup_before: bool = False          # 중복으로 뺀 행 가운데 앞서 업로드본을 만든 거래(아니면 이번에 다른 파일과 겹친 거래)
    reference: bool = False           # 이미 위하고에서 전표확정한 행 — 올리지 않고 참고로만(skipped 와 함께 켜진다)
    is_reversal: bool = False         # 환불/취소(음수)로 방향 반전 대상
    reversal_applied: bool = False    # 실제 차·대변 swap 적용 완료 여부(중복 방지)
    needs_review: bool = False        # review 플래그(담당자 확인)
    is_agent: bool = False            # 거래처가 결제대행사(실제 가맹점 불명)
    agent_group: str = ""             # 결제대행 / 교통·선불정산 / 카드사청구
    review_reasons: list[str] = field(default_factory=list)

    # 추적용 원본 입력(리포트에서만 사용; LLM 컨텍스트로 보내지 않음)
    source: Optional[InputRow] = None

    @property
    def dropped(self) -> bool:
        """버린 행(중복 · 담당자 제외 …). 참고 행(전표확정)은 업로드에서만 빠질 뿐 그 달의 진짜 거래라
        처리 이력 · 부가세 집계 · 증빙 점검에는 든다."""
        return self.skipped and not self.reference

    def add_rule(self, rule_id: str) -> None:
        if rule_id and rule_id not in self.판정근거:
            self.판정근거.append(rule_id)
