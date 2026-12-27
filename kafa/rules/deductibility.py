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
RULE_NO_EMPLOYEE = "DED-009"   # 직원 없는 수임처의 복리후생비 → 불공제 (담당자 2026-11-26 · 12-20)
RULE_MIXED_EXEMPT = "VAT-MIX"  # 음식점 결제의 과세 · 면세 섞임 의심 → 확인 표시만 (담당자 2026-12-20)
RULE_TAXED_EXEMPT = "VAT-058"  # 세액이 있는 카면 → 확인 표시 · 면세매입액은 면세분만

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


def restore_type(prev: str, *, account_code=None, amounts=None, profile: dict | None = None,
                 config_dir: str | None = None) -> str:
    """불공제 계정(DED-007)이 '일반'으로 바꾼 유형을 공제 계정으로 다시 고를 때 돌릴 유형(아홉 번째 써 보기 반박 검토).

    계정 규칙 말고도 '일반'을 정하는 규칙에 걸리면 '일반' 그대로 — 세액 없는 카과(DED-008, amounts = (공급가액, 세액, 비과세, 합계)) ·
    직원 없는 수임처의 복리후생비(DED-009, account_code = 새로 고른 계정 코드). 같은 config 를 읽는다. 화면 restoreType 과 같은 셈.
    """
    rules = load_rules(config_dir)
    nd = rules.get("non_deductible") or {}
    nv = nd.get("no_vat") or {}
    label = str(prev or "").strip()
    if (nv.get("non_deductible") and label in {str(t) for t in (nv.get("from_types") or [])}
            and amounts is not None and no_vat_amounts(*amounts)):
        return "일반"
    cpc = rules.get("client_profile_checks") or {}
    hit = _by_type(label, nd)
    if (profile and not profile.get("has_employees", True) and account_code is not None
            and (cpc.get("no_employee_welfare") or {}).get("non_deductible")
            and hit is not None and hit.value == Deduct.DEDUCTIBLE
            and int(account_code) in {int(x) for x in (cpc.get("welfare_account_codes") or [])}):
        return "일반"
    return label


NO_EMPLOYEE_NOTE = "직원 없는 수임처의 복리후생비 — 공제하지 않음(유형 일반). 접대비 · 개인 건인지 확인"
NO_EMPLOYEE_ASK = "직원 없는 수임처의 복리후생비 — 공제로 두지 마세요. 접대비 · 개인 건인지 확인"


def apply_no_employee_welfare(c, profile: dict | None = None, *, config_dir: str | None = None) -> bool:
    """직원 없는 수임처(수임처 속성 has_employees: false)의 복리후생비 행 — 확인 표시, 공제였으면 불공제 · 유형 일반.

    직원이 없으면 밥값 등은 카과(공제)로 가면 안 된다(담당자 2026-11-26 · 12-20 — docs/domain_notes.md).
    위하고가 채운 복리후생비도 본다(위하고 자동 분류는 커피 등도 복리후생비로 넣는다). 계정은 바꾸지 않는다 —
    접대비인지 개인 건인지는 담당자가 고른다. 담당자가 정한 행(전표확정 · 전표 검토)은 그대로.
    대상 계정 config `client_profile_checks.welfare_account_codes`, 불공제로 바꾸는지 `no_employee_welfare.non_deductible`.
    공제 여부를 바꿨으면 True(표시만 했으면 False).
    """
    from kafa.config_loader import as_shown_statuses

    if not profile or profile.get("has_employees", True) or c.skipped or c.source is None:
        return False
    cfg = load_rules(config_dir).get("client_profile_checks") or {}
    code = c.대변계정코드 if c.reversal_applied else c.차변계정코드
    if code is None or int(code) not in {int(x) for x in (cfg.get("welfare_account_codes") or [])}:
        return False
    if (c.source.전표상태 or "").strip() in as_shown_statuses(config_dir):
        return False
    c.needs_review = True
    changed = False
    # 공제 · 검토(의심 업종 — 유형이 카과면 업로드에 '공제'로 나간다) 모두 불공제로
    if (cfg.get("no_employee_welfare") or {}).get("non_deductible") and c.공제여부 in (Deduct.DEDUCTIBLE, Deduct.REVIEW):
        vat_codes = load_rules(config_dir).get("vat_type_codes") or {}
        c.공제여부 = Deduct.NON_DEDUCTIBLE
        c.유형코드 = vat_codes.get("일반")
        c.의제대상여부 = False
        c.면세매입액 = Decimal(0)
        c.add_rule(RULE_NO_EMPLOYEE)
        changed = True
    note = NO_EMPLOYEE_NOTE if c.공제여부 == Deduct.NON_DEDUCTIBLE else NO_EMPLOYEE_ASK   # 문구는 실제 결과대로
    if note not in c.review_reasons:
        c.review_reasons.append(note)
    return changed


def exempt_part(공급가액, 세액, *, min_won=100, min_share=0.02) -> Decimal | None:
    """세액이 있는 결제 안의 면세분 추정 — 공급가액 − 세액 × 10. 반올림 잔돈(원 단위 버림)은 섞임으로 치지 않는다:
    min_won 원 이하이거나 공급가액의 min_share 보다 작으면 None. 세액이 없거나 공급가액 · 세액 부호가 다르면 None.
    환불 · 취소(둘 다 음수)는 같은 크기의 음수 — 원래 결제와 서로 지워지게."""
    supply, tax = _dec(공급가액), _dec(세액)
    if tax == 0 or supply == 0 or (tax > 0) != (supply > 0):
        return None
    sign = 1 if supply > 0 else -1
    supply, tax = abs(supply), abs(tax)
    part = supply - tax * 10
    if part <= _dec(min_won) or part < supply * _dec(min_share):
        return None
    return part * sign


def _won(v: Decimal) -> str:
    return f"{int(v):,}"


STAFF_TAXED_EXEMPT = "카면인데 세액이 있습니다 — 면세 물품만이면 전표 검토에서 '세액 0으로 올리기'를, 과세 물품이 섞였으면 위하고에서 나눠 주세요"


def flag_staff_taxed_exempt(c, *, config_dir: str | None = None) -> bool:
    """담당자가 카면으로 고른 건(전표 검토 · 전표확정)에 세액이 남아 있으면 확인 표시만 — 금액은 바꾸지 않는다(섞인 결제일 수 있다).
    담당자가 [세액 0으로 올리기]를 누른 건은 업로드본 만들기가 세액을 0 으로 넘기므로 걸리지 않는다(아홉 번째 써 보기 높음).
    담당자가 정하지 않은 행은 apply_restaurant_checks(VAT-058)가 본다. 표시했으면 True."""
    from kafa.config_loader import as_shown_statuses
    from kafa.rules.deemed_credit import CODE_카면

    if c.skipped or c.source is None or c.유형코드 != CODE_카면 or _dec(c.source.세액) == 0:
        return False
    if (c.source.전표상태 or "").strip() not in as_shown_statuses(config_dir):
        return False
    c.needs_review = True
    if STAFF_TAXED_EXEMPT not in c.review_reasons:
        c.review_reasons.append(STAFF_TAXED_EXEMPT)
    c.add_rule(RULE_TAXED_EXEMPT)
    return True


def apply_restaurant_checks(c, profile: dict | None = None, *, config_dir: str | None = None) -> None:
    """유형이 다 정해진 뒤 — 의제매입 · 섞임 표시(config `restaurant_deemed_credit`). 금액 · 유형은 바꾸지 않는다.

    1. 음식점 수임처(수임처 속성 restaurant)의 세액 있는 결제에 면세분이 섞였으면(세액 × 10 < 공급가액) 확인 표시 —
       담당자가 과세분은 카과, 면세분은 카면(의제매입)으로 나눈다(2026-12-20). 나누기는 아직 하지 않는다(업로드 1행 = 1건).
    2. 카면 행 — 음식점 수임처면 의제 후보로 정한다(엔진은 수임처를 몰라 '음식점인지 아직 정하지 않아'를 붙인다).
       세액이 있는 카면은 섞인 결제일 수 있어 확인 표시, 의제 면세매입액은 면세분만.
    담당자가 정한 행(전표확정 · 전표 검토)은 그대로.
    """
    from kafa.config_loader import as_shown_statuses
    from kafa.rules.deemed_credit import CODE_카면, RULE_FLAG, RULE_PENDING

    if c.skipped or c.source is None or (c.source.전표상태 or "").strip() in as_shown_statuses(config_dir):
        return
    cfg = load_rules(config_dir).get("restaurant_deemed_credit") or {}
    mix = cfg.get("mixed") or {}
    restaurant = bool((profile or {}).get("restaurant"))
    r = c.source
    vat_codes = load_rules(config_dir).get("vat_type_codes") or {}
    if c.유형코드 == CODE_카면:
        part = exempt_part(r.공급가액, r.세액, min_won=mix.get("min_won", 100), min_share=mix.get("min_share", 0.02))
        if _dec(r.세액) != 0:
            c.needs_review = True
            c.review_reasons.append("세액이 있는 카면 — 섞인 결제면 과세분은 카과, 면세분만 카면으로")
            c.add_rule(RULE_TAXED_EXEMPT)
        if restaurant and RULE_PENDING in c.판정근거:            # 엔진이 '아직 모름'으로 둔 것 — 이 수임처는 음식점이다
            c.판정근거 = [x for x in c.판정근거 if x != RULE_PENDING]
            c.review_reasons = [x for x in c.review_reasons if "음식점인지 아직 정하지 않아" not in x]
            c.needs_review = bool(c.review_reasons)
            c.add_rule(RULE_FLAG)
            c.의제대상여부 = True
        if c.의제대상여부 and _dec(r.세액) != 0:
            c.면세매입액 = part if part is not None else Decimal(0)
        return
    if not restaurant or not mix.get("enabled"):
        return
    if c.유형코드 not in {vat_codes.get(str(t)) for t in (mix.get("types") or [])} - {None}:
        return
    if any(rid in c.판정근거 for rid in (RULE_AUTO_NON, RULE_REVIEW, RULE_SERVICE_CHARGE, RULE_BY_ACCOUNT, RULE_NO_EMPLOYEE)) \
            or NO_EMPLOYEE_NOTE in c.review_reasons or NO_EMPLOYEE_ASK in c.review_reasons:
        return                                                    # 접대비 · 봉사료 · 의심 업종 · 직원 없는 곳 복리후생비 — 카과로 나누지 않는다
    part = exempt_part(r.공급가액, r.세액, min_won=mix.get("min_won", 100), min_share=mix.get("min_share", 0.02))
    if part is None:
        return
    taxed = _dec(r.세액) * 11
    c.needs_review = True
    c.review_reasons.append(f"과세 약 {_won(taxed)}원 · 면세 약 {_won(part)}원 섞인 결제로 보임 — "
                            "나누면 과세분은 카과, 면세분은 카면(의제매입)")
    c.add_rule(RULE_MIXED_EXEMPT)
