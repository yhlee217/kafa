"""1.3 불공제 3단 분기.

기본값은 config `non_deductible.source` 가 정한다.
  유형        : 담당자가 위하고에서 정하는 유형(카과 → 공제, 일반 → 불공제). 표에 없는
                유형(카면·카영·공란)은 국세청 컬럼으로 폴백. 근거는 docs/domain_notes.md.
  국세청_컬럼 : 국세청 컬럼을 따른다(예전 방식).
  자동 불공제 : 면세사업관련 등 (config non_deductible.auto).
  검토 플래그 : 비영업용 승용차/접대성 업종 등 (자동 확정 금지 → Deduct.REVIEW).
  나머지      : 공제.
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation
from functools import lru_cache

from kafa.config_loader import load_account_codes, load_rules
from kafa.rules.models import Deduct, RuleResult, Verdict

RULE_AUTO_NON = "DED-001"      # 룰 확정 자동 불공제
RULE_FROM_NTS = "DED-002"      # 국세청 컬럼을 따름
RULE_REVIEW = "DED-003"        # 의심 → 담당자 확인 플래그
RULE_DEFAULT_DEDUCT = "DED-004"
RULE_SERVICE_CHARGE = "DED-005"  # 봉사료(접대성) → 불공제 (담당자 확인 2026-08)
RULE_FROM_TYPE = "DED-006"     # 담당자가 정한 유형을 따름 (담당자 확인 2026-11)
RULE_BY_ACCOUNT = "DED-007"    # 계정이 공제 여부를 정함 (접대비 → 불공제, 부가세법)
RULE_NO_VAT = "DED-008"        # 세액 없음 → 불공제 (간이과세자 등, 담당자 확인 2026-11-26)

_NTS_NON = {"불공제", "불공", "0"}
_NTS_DEDUCT = {"공제", "1"}


def _haystack(*parts: str) -> str:
    return " ".join(p for p in parts if p)


def _positive(amount) -> bool:
    """금액이 0보다 큰가(Decimal/숫자/문자 모두 허용, 파싱 실패는 False)."""
    try:
        return Decimal(str(amount or 0)) > 0
    except (InvalidOperation, ValueError):
        return False


def _by_type(유형: str, cfg: dict) -> RuleResult | None:
    """유형 → 공제여부(config non_deductible.by_type — 카과 공제 · 일반 불공제). 표에 없으면 None."""
    label = (유형 or "").strip()
    decided = str((cfg.get("by_type") or {}).get(label, "")).strip()
    if decided in _NTS_NON:
        return RuleResult(Deduct.NON_DEDUCTIBLE, Verdict.RULE_CONFIRMED, RULE_FROM_TYPE, note=f"유형 {label} → 불공제")
    if decided in _NTS_DEDUCT:
        return RuleResult(Deduct.DEDUCTIBLE, Verdict.RULE_CONFIRMED, RULE_FROM_TYPE, note=f"유형 {label} → 공제")
    return None


def upload_value(deduct, 유형코드, *, config_dir: str | None = None) -> str:
    """업로드본 공제여부 칸 — 공제 · 불공제만. 아직 '검토'인 행(담당자가 전표 검토에서 정하지 않은 행)은 그 행의 유형으로
    (카과 공제 · 일반 불공제), 유형으로도 모르면 불공제 — 공제가 아닌 것을 공제로 보내면 신고 때 더 큰 일이 된다(11-26 담당자)."""
    if deduct == Deduct.DEDUCTIBLE:
        return "공제"
    if deduct == Deduct.NON_DEDUCTIBLE:
        return "불공제"
    if deduct is None:
        return ""
    cfg = load_rules(config_dir)
    labels = {int(v): str(k) for k, v in (cfg.get("vat_type_codes") or {}).items()}
    hit = _by_type(labels.get(int(유형코드), "") if 유형코드 not in (None, "") else "", cfg["non_deductible"])
    return hit.value.value if hit is not None else "불공제"


def resolve_deductibility(
    nts_value: str,
    업태: str = "",
    종목: str = "",
    품명: str = "",
    *,
    봉사료=0,
    유형: str = "",
    config_dir: str | None = None,
    decided: bool = False,
) -> RuleResult:
    """공제여부 판정. 검토 대상이면 Deduct.REVIEW(자동 확정 금지).

    봉사료: 다운로드본의 비과세(=봉사료 추정) 금액. 담당자 확인(2026-08) — 봉사료가
    붙는 거래는 접대성 경비로 보아 **불공제**. 다만 '비과세=봉사료' 동일성이 아직
    확인되지 않아(config confirmed_identity=false) 불공제로 처리하되 검토 플래그를 남긴다.
    """
    cfg = load_rules(config_dir)["non_deductible"]
    text = _haystack(업태, 종목, 품명)

    # 담당자가 정한 행(전표 검토 · 위하고 전표확정)은 그 유형이 먼저 — 의심 키워드 · 봉사료로 다시 '검토'가 되지 않게.
    # 업로드본의 공제여부는 공제 · 불공제만 들어가야 한다(2026-12-14 사용자). 계정 규칙(접대비 → 불공제)은 이 뒤에 그대로.
    if decided and cfg.get("source") == "유형":
        hit = _by_type(유형, cfg)
        if hit is not None:
            return hit

    # 0) 봉사료 발생 → 접대성 경비로 불공제(담당자 확인). 국세청 값보다 우선.
    sc = cfg.get("service_charge", {}) or {}
    if sc.get("non_deductible") and _positive(봉사료):
        if sc.get("confirmed_identity"):
            return RuleResult(Deduct.NON_DEDUCTIBLE, Verdict.RULE_CONFIRMED,
                              RULE_SERVICE_CHARGE, note="봉사료(접대성) → 불공제")
        return RuleResult(
            Deduct.NON_DEDUCTIBLE, Verdict.REVIEW, RULE_SERVICE_CHARGE,
            note="봉사료가 있어 접대성 경비로 보고 불공제로 두었습니다 — 비과세 금액이 봉사료가 맞는지 확인해 주세요.")

    # 1) 검토 키워드(의심) 먼저 — 같은 가맹점도 목적에 따라 갈리므로 자동 확정 금지.
    review_kw = cfg.get("review_keywords", {}) or {}
    for category in cfg.get("flag_for_review", []) or []:
        keywords = review_kw.get(category, []) or []
        if any(kw and kw in text for kw in keywords):
            return RuleResult(
                Deduct.REVIEW, Verdict.REVIEW, RULE_REVIEW,
                note=f"공제 여부를 확인해 주세요(해당할 수 있음: {category})",
            )

    # 2) 자동 불공제(룰 확정) — auto 카테고리 키워드/업종 매칭.
    #    현재 'auto' 는 카테고리명만 주어짐. 키워드 사전 보강 시 확장.
    auto_kw = cfg.get("auto_keywords", {}) or {}
    for category in cfg.get("auto", []) or []:
        keywords = auto_kw.get(category, []) or []
        if keywords and any(kw and kw in text for kw in keywords):
            return RuleResult(
                Deduct.NON_DEDUCTIBLE, Verdict.RULE_CONFIRMED, RULE_AUTO_NON,
                note=f"자동 불공제: {category}",
            )

    # 3) 기본값: 담당자가 정한 유형(카과/일반). 표에 없는 유형이면 국세청 컬럼으로 폴백.
    if cfg.get("source") == "유형":
        hit = _by_type(유형, cfg)
        if hit is not None:
            return hit

    # 3') 국세청 컬럼.
    v = (nts_value or "").strip()
    if v in _NTS_NON:
        return RuleResult(Deduct.NON_DEDUCTIBLE, Verdict.RULE_CONFIRMED, RULE_FROM_NTS)
    if v in _NTS_DEDUCT:
        return RuleResult(Deduct.DEDUCTIBLE, Verdict.RULE_CONFIRMED, RULE_FROM_NTS)

    # 국세청 값이 비거나 미상 → 공제 기본(보수적으로 근거 표시).
    return RuleResult(Deduct.DEDUCTIBLE, Verdict.RULE_CONFIRMED, RULE_DEFAULT_DEDUCT,
                      note=f"국세청 값 미상: {nts_value!r} → 공제 기본")


def _account_decisions(config_dir: str | None) -> dict[int, str]:
    """계정코드 → '공제'/'불공제'. config `non_deductible.by_account` 의 말이 계정명에 들어 있으면.
    수임처 계정표(이름이 다를 수 있다)마다 따로 캐시한다."""
    from kafa.config_loader import account_chart_key
    return _account_decisions_for(config_dir, *account_chart_key())


@lru_cache(maxsize=None)
def _account_decisions_for(config_dir: str | None, client: str, stamp) -> dict[int, str]:
    rules = (load_rules(config_dir).get("non_deductible") or {}).get("by_account") or {}
    out: dict[int, str] = {}
    for name, code in load_account_codes(config_dir).items():
        for word, decision in rules.items():
            if word and str(word) in str(name):
                out[int(code)] = str(decision).strip()
    return out


def apply_account_rule(c, *, config_dir: str | None = None) -> bool:
    """비용 계정이 공제 여부를 정하는 경우(접대비 → 불공제) 공제여부·유형을 맞춘다.

    계정이 정해진 뒤에 부른다(위하고가 채운 계정은 엔진에서, 추천 계정은 추천 직후).
    환불로 차·대변이 이미 뒤바뀐 행은 대변 쪽이 비용 계정이다. 바꿨으면 True.
    """
    code = c.대변계정코드 if c.reversal_applied else c.차변계정코드
    if code is None:
        return False
    decided = _account_decisions(config_dir).get(int(code))
    if decided in _NTS_NON:
        target = Deduct.NON_DEDUCTIBLE
    elif decided in _NTS_DEDUCT:
        target = Deduct.DEDUCTIBLE
    else:
        return False
    vat_codes = load_rules(config_dir).get("vat_type_codes") or {}
    ilban = vat_codes.get("일반")
    if target == Deduct.NON_DEDUCTIBLE:
        if c.공제여부 == target and c.유형코드 == ilban:
            return False
        c.공제여부 = target
        c.유형코드 = ilban                 # 불공제 → 유형 일반(엔진의 불공제 오버라이드와 같은 규칙)
        c.의제대상여부 = False              # 접대 경비는 의제매입(원재료) 대상이 아니다
        c.면세매입액 = Decimal(0)
    else:
        if c.공제여부 == target:
            return False
        c.공제여부 = target
    c.add_rule(RULE_BY_ACCOUNT)
    return True


def _dec(v) -> Decimal:
    try:
        d = Decimal(str(v if v is not None else 0))
    except (InvalidOperation, ValueError):
        return Decimal(0)
    return d if d.is_finite() else Decimal(0)


def no_vat_amounts(공급가액, 세액, 비과세, 합계) -> bool:
    """세액이 정말 없는 금액인가 — 세액 0 이고 공급가액 + 비과세 = 합계(0원 제외).

    세액 칸이 없는 파일은 세액이 모두 0 으로 읽히지만 공급가액이 합계와 맞지 않아 걸리지 않는다.
    """
    total = _dec(합계)
    if _dec(세액) != 0 or total == 0:
        return False
    return _dec(공급가액) + _dec(비과세) == total


def no_vat_row(src) -> bool:
    """InputRow 판 no_vat_amounts. 유형 추천도 이 행들은 배우지 않는다(type_seed · store.type_records) —
    세액 없는 행의 '일반'은 이 규칙이 정한 것이라, 같은 가맹점의 세액 있는 건으로 번지면 안 된다."""
    return no_vat_amounts(src.공급가액, src.세액, src.비과세, src.합계)


def apply_no_vat_rule(c, profile: dict | None = None, *, config_dir: str | None = None) -> bool:
    """세액이 없는 카과 행을 불공제 · 유형 일반으로 (config `non_deductible.no_vat`). 바꿨으면 True.

    간이과세자도 세액이 있으면 공제, 없으면 불공제(담당자 확인 — docs/domain_notes.md). 간이과세자를
    알아볼 식별자가 없어 행의 세액으로 가른다. 공제로 판정된 행만 본다 — 봉사료 · 의심 업종 · 자동 불공제 ·
    접대비가 이미 정한 공제 여부는 그대로. 담당자가 정한 행(전표확정 · 전표 검토)도 그대로 둔다.
    """
    from kafa.config_loader import as_shown_statuses

    cfg = (load_rules(config_dir).get("non_deductible") or {}).get("no_vat") or {}
    if not cfg.get("non_deductible") or c.skipped or c.source is None:
        return False
    if c.공제여부 != Deduct.DEDUCTIBLE:
        return False
    vat_codes = load_rules(config_dir).get("vat_type_codes") or {}
    targets = {vat_codes.get(str(t)) for t in (cfg.get("from_types") or [])} - {None}
    if c.유형코드 not in targets:
        return False
    if (c.source.전표상태 or "").strip() in as_shown_statuses(config_dir):
        return False
    if not no_vat_row(c.source):
        return False
    c.공제여부 = Deduct.NON_DEDUCTIBLE
    c.유형코드 = vat_codes.get("일반")
    c.의제대상여부 = False
    c.면세매입액 = Decimal(0)
    c.add_rule(RULE_NO_VAT)
    note = "유형 일반: 세액 없음 → 불공제(간이과세자 등)"
    c.추천근거 = f"{c.추천근거} · {note}" if c.추천근거 else note
    if cfg.get("restaurant_review") and (profile or {}).get("restaurant"):
        c.needs_review = True
        c.review_reasons.append("세액 없음 — 면세 식재료면 유형을 카면(의제매입)으로")
    return True
