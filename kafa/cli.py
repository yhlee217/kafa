"""CLI — 입력 폴더(.xlsx) → 출력 폴더(.xls).

파이프라인: 읽기 → (배치 자가 시드) → Phase1 분류 → Phase2 미추천 추천
            → 방향반전 finalize → Phase3 .xls 생성(2MB 분할) → Phase4 검토 리포트.
원천 데이터는 로컬에서만 처리. 콘솔/리포트에는 마스킹 요약만.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from kafa.agent.recon import VendorBaseline
from kafa.config_loader import load_credit_side_codes
from kafa.dup_guard import SKIP_REASON, DupGuard, make_key
from kafa.rules.deductibility import (apply_account_rule, apply_no_employee_welfare, apply_no_vat_rule,
                                      apply_restaurant_checks, flag_staff_taxed_exempt)
from kafa.recommend.host_picks import is_hint
from kafa.recommend.recommender import Recommender, SeedRecommender
from kafa.recommend.seed import SeedIndex, build_seed_from_inputrows
from kafa.rules.engine import classify_row, finalize_reversal
from kafa.rules.models import InputRow, Verdict
from kafa.rules.type_policy import apply_type_policy
from kafa.config_loader import desk_marks, reference_statuses
from kafa.store.db import REFERENCE_REASON, RULE_REFERENCE


RULE_CLIENT_MEAL = "CLIENT-MEAL"


def _client_meal_account(profile: dict | None, row, code, config_dir) -> int | None:
    """이 수임처가 식대를 따로 처리하면(meal_account) 그 계정 코드, 아니면 None.

    추천 계정이 복리후생비이고 그 행이 식대(음식점 업종)일 때만. 기준은 config
    client_profile_checks.meal_override, 배경은 docs/domain_notes.md.
    """
    if not profile or profile.get("meal_account") in (None, "") or code is None:
        return None
    from kafa.config_loader import load_rules
    cfg = ((load_rules(config_dir).get("client_profile_checks") or {})
           .get("meal_override") or {})
    if int(code) not in {int(x) for x in (cfg.get("from_account_codes") or [])}:
        return None
    text = (row.종목 or "").strip() or (row.업태 or "").strip()
    if not any(k in text for k in (cfg.get("meal_keywords") or [])):
        return None
    try:
        return int(profile["meal_account"])
    except (TypeError, ValueError):
        return None


def _hint_only_agent(c, config_dir) -> bool:
    """결제대행 · 간편결제 건(config payment_agents.history_hint_groups) — 대행사 사업자번호의 이력으로 계정을 채우지 않는 갈래인가."""
    from kafa.config_loader import load_rules
    if not getattr(c, "is_agent", False):
        return False
    groups = (load_rules(config_dir).get("payment_agents") or {}).get("history_hint_groups") or []
    return getattr(c, "agent_group", "") in {str(g) for g in groups}


def _recommend(recommender, c, row, config_dir):
    """미추천 행의 추천 — 결제대행 · 간편결제 건은 대행사 사업자번호 · 이름 · 업종의 이력으로 채우지 않는다(아홉 번째 써 보기 높음).
    찾은 가게가 있으면 그 가게 이름으로만 찾고(사업자번호 · 업종은 대행사 것이라 뺀다), 없으면 이력의 계정을 근거 칸에 참고로만 남긴다."""
    if not _hint_only_agent(c, config_dir):
        return recommender.recommend_for(row)
    from dataclasses import replace as _replace

    from kafa.recommend.recommender import Recommendation
    shop = str(getattr(row, "실제가맹점", "") or "").strip()
    product = str(getattr(row, "실제품목", "") or "").strip()
    if shop or product:
        return recommender.recommend_for(_replace(row, 거래처=shop, 사업자등록번호="", 업태="", 종목=""))
    rec = recommender.recommend_for(row)
    if not rec.resolved or rec.account_code is None:
        return rec
    from kafa.config_loader import load_rules
    from kafa.recommend.host_picks import account_names
    name = account_names(config_dir).get(rec.account_code) or str(rec.account_code)
    label = f"{name}({rec.account_code})" if str(rec.account_code) not in name else name
    tmpl = str((load_rules(config_dir).get("payment_agents") or {}).get("history_hint_note")
               or "참고: 전에 같은 결제대행사 건에 고른 계정은 {account}입니다")
    return Recommendation(None, 0.0, tmpl.replace("{account}", label), resolved=False)


def _settle_agent_review(c, confidence, config_dir) -> None:
    """대행사 건이라도 그 수임처의 과거 처리가 일관되면 검토 플래그를 뗀다.

    실제 가맹점은 끝내 알 수 없다. 하지만 **이 수임처가 그 대행사를 어떻게
    처리해왔는지**는 이력으로 알 수 있고, 그게 일관되면 사람이 다시 볼 이유가 없다
    (담당자 요청 2026-09-03). 기준값은 config 의 auto_accept_confidence.
    """
    if not getattr(c, "is_agent", False):
        return
    from kafa.config_loader import load_rules
    cfg = (load_rules(config_dir).get("payment_agents") or {})
    floor = float(cfg.get("auto_accept_confidence", 0.85))
    if confidence is None or float(confidence) < floor:
        return
    keep = _agent_reasons_kept(c, config_dir, by_history=True)   # 오픈마켓 '실제 판매자'는 이력으로 풀지 않는다(검토 뒤 고침)
    if len(keep) != len(c.review_reasons):
        c.review_reasons = keep
        c.add_rule("AGENT-HIST")
    c.needs_review = bool(keep)


def _agent_reasons_kept(c, config_dir: str | None = None, *, by_history: bool = False) -> list[str]:
    """대행사 검토 사유 가운데 풀리지 않는 것만. 찾은 가게 · 수임처 답으로 풀리는 말은 config rules.yaml payment_agents.found_clears,
    이력(같은 수임처가 그 대행사를 늘 같게 처리)으로 풀리는 말은 history_clears — 오픈마켓 · 배달('실제 판매자')은 이력으로 풀지 않는다
    (판매자마다 계정이 달라 주문내역을 봐야 한다 — 여섯 번째 써 보기 검토 뒤 고침)."""
    from kafa.config_loader import load_rules
    cfg = load_rules(config_dir).get("payment_agents") or {}
    old = ["실제 가맹점", "정산사업자", "카드사가 직접"]
    words = (cfg.get("history_clears") or old) if by_history else (cfg.get("found_clears") or old)
    return [r for r in c.review_reasons if not any(str(w) in r for w in words)]


def _settle_found_agent(c, row, config_dir: str | None = None, *, for_upload: bool = False) -> None:
    """대행사 건에 실제 가게를 찾아 두었고(대행사 조회 · 찾은 가게 적기 · 수임처 답) 계정도 정해졌으면 '실제 가맹점을 알 수 없습니다'
    검토 사유를 '찾은 가게: …'로 바꾼다 — 업로드본의 검토 리포트가 찾은 건을 '확인 필요'로 남겨 담당자가 다시 찾았다
    (2026-12-26 다섯 번째 써 보기 중간). 가게 이름은 리포트의 거래처처럼 가린다."""
    shop = str(getattr(row, "실제가맹점", "") or "").strip()
    product = str(getattr(row, "실제품목", "") or "").strip()
    if not getattr(c, "is_agent", False) or not (shop or product):
        return
    keep = _agent_reasons_kept(c, config_dir)
    if len(keep) == len(c.review_reasons):
        return
    from kafa.security import mask_name
    what = " · ".join(x for x in (mask_name(shop) if shop else "", product) if x)
    # 계정이 빈 채 올라가는 건(주문내역 · 수임처 답은 받았지만 계정을 비워 둠)도 받은 답을 적는다 — '주문내역 확인 필요'로만 남았다
    # (2026-12-26 일곱 번째 써 보기 중간). 가게 이름은 그대로 가리고, 산 것만 적는다(주문 원문 줄은 쓰지 않는다)
    # '계정이 비어 있습니다'는 실제로 계정 없이 올라가는 건(업로드본 만들기 · 리포트 — for_upload)에만 — 처리하기(전표 검토)에서는
    # 담당자가 아직 고르기 전이라 맞지 않는 말이다(일곱 번째 써 보기 검토 뒤 고침)
    blank = c.차변계정코드 is None and for_upload
    line = f"찾은 가게: {what} — 계정이 비어 있습니다(위하고에서 계정 채우기)" if blank else f"찾은 가게: {what}"
    c.review_reasons = keep + [line]                     # 검토 표시는 그대로 — 전표 검토에서 빠지지 않게(사유 글만 바꾼다)
    c.add_rule("AGENT-FOUND")


def _cap_reference_pick(c, row, config_dir: str | None = None) -> None:
    """오픈마켓 · 배달(config payment_agents.groups 의 history_reference) 건의 추천은 참고로만 — 확신을 history_reference_cap 으로
    낮추고 근거 앞에 history_reference_note 를 붙인다. 판매자마다 계정이 달라 같은 플랫폼 이력이 일관돼도 이번 건이 같다는 근거가 없다
    (2026-12-26 일곱 번째 써 보기 중간: '이력 추천 · 확신 100%'가 '실제 판매자를 알 수 없습니다'와 함께 나왔다).
    찾은 가게 · 수임처 답(실제가맹점) · 주문내역 · 수임처 답으로 산 것(실제품목)이 있는 건은 그대로 둔다.
    AI 추정은 근거 맨 앞 'AI 추정: '을 그대로 두고 그 뒤에 앞말을 넣는다 — 앞에 붙이면 AI 추정을 이력으로 알아 처리 이력 재료가 됐다
    (is_ai_basis · VoucherStore.seed_records, 일곱 번째 써 보기 검토 뒤 고침)."""
    from kafa.config_loader import load_rules
    from kafa.rules.models import Verdict
    if not getattr(c, "is_agent", False) or c.판정유형 != Verdict.RECOMMENDED or c.차변계정코드 is None:
        return
    if str(getattr(row, "실제가맹점", "") or "").strip() or str(getattr(row, "실제품목", "") or "").strip():
        return
    cfg = load_rules(config_dir).get("payment_agents") or {}
    spec = (cfg.get("groups") or {}).get(getattr(c, "agent_group", "")) or {}
    if not spec.get("history_reference"):
        return
    cap = float(cfg.get("history_reference_cap", 0.5))
    note = str(cfg.get("history_reference_note") or "참고")
    c.신뢰도 = min(float(c.신뢰도), cap) if c.신뢰도 is not None else cap
    c.추천근거 = with_reference_note(c.추천근거, note)
    c.add_rule("AGENT-REF")


def with_reference_note(basis, note: str) -> str:
    """근거 앞에 참고 앞말 — AI 추정 표기('AI 추정: ' · 예전 표기)는 맨 앞에 그대로 두고 그 뒤에 넣는다. 두 번 불러도 한 번."""
    from kafa.recommend.host_picks import BASIS_PREFIX, LEGACY_BASIS
    s = str(basis or "")
    head = next((p for p in (BASIS_PREFIX, *LEGACY_BASIS) if s.startswith(p)), "")
    rest = s[len(head):]
    if rest.startswith(note):
        return s
    return f"{head}{note} — {rest}" if rest else f"{head}{note}"


def _personal_card(row: InputRow, client_type: str | None, config_dir: str | None) -> list[str]:
    """대표자 개인카드로 넣은 건이면 확인할 것(문구) — 아니면 빈 목록. 설정 rules.yaml personal_card."""
    from kafa.config_loader import load_rules
    from kafa.personal_card import markers
    cfg = load_rules(config_dir).get("personal_card") or {}
    if not cfg:
        return []
    base, scanned = markers(config_dir)
    mark = (row.관리 or "").strip()
    if mark not in (base, scanned):
        return []
    out = [str(cfg.get("review_note") or "대표자 개인카드 — 세액 · 유형을 확인하세요")]
    if mark == scanned:                 # 스캔 · 사진을 글자 읽기로 읽은 건 — 숫자를 틀렸을 수 있다
        out.append(str((cfg.get("ocr") or {}).get("review_note") or "스캔 · 사진을 글자 읽기로 읽은 건 — 원본과 맞춰 보세요"))
    corp = (client_type or load_rules(config_dir).get("counterparty", {}).get("default_client_type")) == "corporate"
    if corp and not cfg.get("credit_account"):
        out.append(str(cfg.get("credit_note") or "법인 대표 개인카드 — 대변(상대계정)을 확인하세요"))
    return out


def settle_generated_vat(c, config_dir: str | None = None) -> bool:
    """개인카드 건(관리 칸 표시 — 세액은 합계를 10/110 으로 나눈 값)의 c.source 공급가액 · 세액을 최종 유형에 맞춘다 —
    세액 없는 유형(config personal_card.no_vat_types — 카면)이면 공급가액 = 합계 - 비과세 · 세액 0, 다른 유형이면 10/110
    (전표 검토와 같은 셈 — personal_card.settled_amounts). 바꿨으면 True.
    금액에서 나온 칸도 따라 고친다 — 카면 의제 후보의 면세매입액은 바로잡은 공급가액(엔진이 받은 그대로의 공급가액으로 셌다 — 검토 뒤 고침)."""
    from dataclasses import replace as _replace

    from kafa.personal_card import amounts_for_code
    got = amounts_for_code(c.source, c.유형코드, config_dir)
    if got is None:
        return False
    c.source = _replace(c.source, 공급가액=got[0], 세액=got[1])
    from kafa.rules.deemed_credit import CODE_카면
    if c.유형코드 == CODE_카면 and c.의제대상여부 and got[1] == 0:
        c.면세매입액 = got[0]
    return True


def _settle_generated_row(row: InputRow, config_dir: str | None = None) -> InputRow:
    """분류 전에 — 개인카드 건의 공급가액 · 세액을 그 줄의 유형에 맞춰 둔다. 엔진이 세액 · 공급가액으로 정하는 것
    (면세매입액 · 세액 없는 카과 규칙 DED-008)이 바로잡은 값을 본다. 분류 중에 유형이 바뀌면 settle_generated_vat 가 한 번 더."""
    from dataclasses import replace as _replace

    from kafa.personal_card import settled_amounts
    got = settled_amounts(row, row.유형, config_dir)
    return row if got is None else _replace(row, 공급가액=got[0], 세액=got[1])


def classify_rows(rows: list[InputRow], *,
                  client_type: str | None = None,
                  seed: SeedIndex | None = None,
                  recommender: Recommender | None = None,
                  dup: DupGuard | None = None,
                  profile: dict | None = None,
                  type_index=None,
                  config_dir: str | None = None,
                  for_upload: bool = False) -> tuple[list, int]:
    """행 목록 → (ClassifiedRow 목록, 스킵 수). 파일은 쓰지 않는다.

    for_upload: 업로드본 · 리포트를 만드는 길(process_rows)이면 True — 계정 없이 올라가는 건의 검토 사유에 '계정이 비어 있습니다'를 적는다.

    미추천 행은 recommender 로 해소(없으면 시드 기반). 스킵 행도 집계용으로 포함.
    profile: 수임처 속성(config_loader.client_profile) — 해당 시 검토 플래그만 남긴다.
    판정 배경·실무 근거는 docs/domain_notes.md, 대상 계정은 config rules.yaml 참고.
    """
    if recommender is None:
        recommender = SeedRecommender(seed, config_dir=config_dir)

    from dataclasses import replace as _replace

    from kafa.recommend.type_seed import (RULE_TYPE_HIST, build_type_index_from_inputrows,
                                          type_settings)
    tset = type_settings(config_dir)
    if tset["enabled"] and type_index is None:
        type_index = build_type_index_from_inputrows(rows)   # 이번 파일의 처리된 행에서

    classified = []
    skipped = 0
    in_batch: dict[str, int] = {}
    reference = reference_statuses(config_dir)
    blank_status = desk_marks(config_dir)[1]
    for row in rows:
        # 유형 추천 — 아직 처리 전인 행의 유형을 같은 가맹점 이력으로 채운다. 공제 여부는
        # 유형이 가르므로(담당자 확인 2026-11-23) 분류 전에 바꿔야 공제 판정이 따라온다.
        type_hint = None
        if (tset["enabled"] and type_index is not None and not type_index.empty
                and not (row.차변계정 or "").strip()
                and (row.전표상태 or "").strip() not in ("중복전표", blank_status)):   # 비운 행의 유형은 담당자가 본 그대로
            type_hint = type_index.suggest(row.거래처, row.사업자등록번호,
                                           min_support=tset["min_support"],
                                           min_share=tset["min_share"])
            if type_hint and type_hint.label == (row.유형 or "").strip():
                type_hint = None                               # 이미 같다 — 바꿀 것 없음
            if type_hint:
                row = _replace(row, 유형=type_hint.label)
        row = _settle_generated_row(row, config_dir)
        c = classify_row(row, client_type=client_type, config_dir=config_dir)
        if type_hint:
            c.add_rule(RULE_TYPE_HIST)
        if c.skipped:                       # 1.8 중복전표 등 — 집계용으로 보존
            if dup is not None and (row.전표상태 or "").strip() == "담당자제외":
                # '올리지 않음'으로 고른 거래 — 다른 파일에 든 같은 거래도 함께 빠지게 열쇠를 남긴다(반박 검토: 겹친 파일 몫으로 올라갔다)
                base = make_key(f"{row.연도}-{row.일자}", row.거래처, row.사업자등록번호, row.합계, row.품명)
                occurrence = in_batch.get(base, 0)
                in_batch[base] = occurrence + 1
                dup.record(make_key(f"{row.연도}-{row.일자}", row.거래처, row.사업자등록번호, row.합계, row.품명, occurrence))
            skipped += 1
            classified.append(c)
            continue
        pcard = _personal_card(row, client_type, config_dir)
        if pcard:                           # 대표자 개인카드 건 — 세액(10/110 으로 나눈 값) · 유형 · (법인이면) 대변을 담당자가 확인
            c.needs_review = True
            c.review_reasons.extend(pcard)
        if (row.전표상태 or "").strip() in reference:
            # 이미 위하고에서 전표확정한 행 — 다시 올리지 않고 참고로만(처리 이력 · 추천 재료로는 쓴다)
            c.skipped, c.reference, c.skip_reason = True, True, REFERENCE_REASON
            c.add_rule(RULE_REFERENCE)
            skipped += 1
            classified.append(c)
            continue
        if dup is not None:                 # 2차 중복 가드(같은 파일 재처리 방지)
            base = make_key(f"{row.연도}-{row.일자}", row.거래처,
                            row.사업자등록번호, row.합계, row.품명)
            occurrence = in_batch.get(base, 0)      # 같은 파일 안의 반복 결제는 별개 거래
            in_batch[base] = occurrence + 1
            key = make_key(f"{row.연도}-{row.일자}", row.거래처,
                           row.사업자등록번호, row.합계, row.품명, occurrence)
            if dup.is_duplicate(key):
                c.skipped = True
                c.skip_reason = SKIP_REASON
                c.dup_before = dup.was_stored(key)
                skipped += 1
                classified.append(c)
                continue
            dup.record(key)
        # Phase 2: 미추천 해소 (호스트 Claude 추정 / 시드 — recommender 가 결정)
        # 위하고가 계정을 채웠는데 못 알아본 행(수임처가 따로 만든 계정 등)은 추측해 덮어쓰지 않는다 — 위하고가 적은 그대로
        # 전표 검토에 올려 그 수임처 계정으로 등록하게 한다(desk.sheet_row · 화면 '고칠 곳')
        # 담당자가 전표 검토에서 확정 계정을 비운 행(업로드본 만들기가 표시)은 다시 추천하지 않는다 — 계정 없이 올라간다.
        if (c.판정유형 == Verdict.UNRESOLVED and c.차변계정코드 is None
                and not (row.차변계정 or "").strip()
                and (row.전표상태 or "").strip() != blank_status):
            rec = _recommend(recommender, c, row, config_dir)
            if rec.resolved and rec.account_code in load_credit_side_codes(config_dir):
                rec.resolved = False                 # 대변 쪽 계정은 차변으로 추천하지 않는다(이력 · 답 어디서 왔든)
            if rec.resolved:
                code, basis = rec.account_code, rec.basis
                # 수임처가 식대를 따로 처리하면(담당자 지정) 추천된 복리후생비를 그 계정으로
                meal = _client_meal_account(profile, row, code, config_dir)
                if meal is not None:
                    code, basis = meal, f"{basis} · 수임처 식대 계정(담당자 지정)"
                c.차변계정코드 = code
                c.판정유형 = Verdict.RECOMMENDED
                c.신뢰도 = rec.confidence
                c.추천근거 = basis
                c.add_rule("RECO-001")
                if meal is not None:
                    c.add_rule(RULE_CLIENT_MEAL)
                _settle_agent_review(c, rec.confidence, config_dir)
            elif is_hint(rec.basis) or (_hint_only_agent(c, config_dir) and str(rec.basis or "").startswith("참고:")):
                c.추천근거 = rec.basis          # Claude 가 판단 불가 · 낮은 확신 · 결제대행사 이력(참고) — 담당자 참고용
        _settle_found_agent(c, row, config_dir, for_upload=for_upload)
        _cap_reference_pick(c, row, config_dir)
        # 유형 기준표(담당자 기준, 켜져 있을 때만) — 위하고 기본 유형 대신 계정·수임처·세액으로.
        apply_type_policy(c, profile, config_dir=config_dir)
        # 추천으로 계정이 정해졌으면 계정 규칙(접대비 → 불공제)을 건다 — 환불 swap 전에.
        apply_account_rule(c, config_dir=config_dir)
        if type_hint:
            note = (f"유형 {type_hint.label}: 같은 가맹점 이력({type_hint.basis}) "
                    f"{type_hint.support}건 중 {type_hint.share:.0%}")
            c.추천근거 = f"{c.추천근거} · {note}" if c.추천근거 else note
        # 세액이 없는 카과 행 → 불공제 · 유형 일반(간이과세자 등 — 담당자 확인). 위의 유형이 다 정해진 뒤에 —
        # 근거 문장도 이력 다음에 붙어 마지막 말이 최종 유형이 된다.
        apply_no_vat_rule(c, profile, config_dir=config_dir)
        # 직원 없는 수임처의 복리후생비(추천 · 위하고가 채운 것 모두) → 확인, 공제였으면 불공제 · 일반(DED-009)
        apply_no_employee_welfare(c, profile, config_dir=config_dir)
        # 개인카드 건(세액을 kafa 가 나눈 건) — 최종 유형에 맞춘 금액(카면이면 세액 0 · 공급가액 = 합계, 카과 · 일반이면 10/110).
        # 화면에서 고르든 이력이 정하든 업로드본에 만든 세액이 '공제'로 나가지 않게(여덟 번째 써 보기 높음). 음식점 확인(세액 있는 카면 → VAT-058)보다 먼저
        settle_generated_vat(c, config_dir)
        # 음식점 — 과세 · 면세 섞인 결제 확인 표시(VAT-MIX), 카면 의제 후보(수임처 속성으로) — 유형이 다 정해진 뒤에
        apply_restaurant_checks(c, profile, config_dir=config_dir)
        # 담당자가 카면으로 고른 건에 세액이 남았으면 확인 표시만(금액은 그대로 — 아홉 번째 써 보기 높음)
        flag_staff_taxed_exempt(c, config_dir=config_dir)
        finalize_reversal(c)
        classified.append(c)

    # 중복 기록(dup.json)은 여기서 저장하지 않는다 — 그 파일이 대사까지 끝까지 통과했을 때만
    # 저장한다(process_rows / 파이프라인). 실패한 실행이 키를 남기면 다시 돌릴 때 전 행이
    # '중복'으로 빠지고, 업로드 0 + 스킵 N 으로 대사가 'OK' 가 되어 버린다.
    return classified, skipped


def process_rows(rows: list[InputRow], out_path: Path, *,
                 client_type: str | None = None,
                 seed: SeedIndex | None = None,
                 recommender: Recommender | None = None,
                 dup: DupGuard | None = None,
                 recon: VendorBaseline | None = None,
                 profile: dict | None = None,
                 client_report: bool | None = None,
                 flush_dup: bool = True,
                 type_index=None,
                 config_dir: str | None = None) -> dict:
    """flush_dup=False 면 중복 기록 저장을 호출자에게 맡긴다(파이프라인은 DB 대사 뒤에 저장)."""
    from kafa.agent.bizno_batch import check_biznos, render_bizno_summary
    from kafa.agent.prefile_check import build_prefile_check, render_prefile_check
    from kafa.agent.recon import reconcile, render_recon
    from kafa.config_loader import load_rules
    from kafa.io_wehago.writer import to_output_row, write_upload_xls
    from kafa.report.client_report import build_client_report
    from kafa.report.evidence_check import build_evidence_check, render_evidence_check
    from kafa.report.review import build_review, render_report, write_review_csv
    from kafa.report.vat_summary import (
        build_vat_summary,
        render_vat_summary,
        write_vat_summary_csv,
    )

    if client_report is None:        # 미지정 시 config 기본값(선택 기능, 기본 off)
        client_report = bool((load_rules(config_dir).get("report", {}) or {})
                             .get("client_report", False))

    classified, skipped = classify_rows(
        rows, client_type=client_type, seed=seed, recommender=recommender,
        dup=dup, profile=profile, type_index=type_index, config_dir=config_dir, for_upload=True)

    rep = build_review(classified, config_dir=config_dir)
    out_rows = [to_output_row(c, config_dir=config_dir)
                for c in classified if not c.skipped]

    # 행 수·금액 대사 — 안 맞으면 업로드본을 쓰지 않는다(kafa/integrity.py).
    from kafa.integrity import (IntegrityError, check_upload_files, hold,
                                render as render_tally, tally_batch)
    tally_path = out_path.with_name(out_path.stem + "_대사.txt")
    tally = tally_batch(rows, classified, out_rows, config_dir=config_dir)
    if not tally.ok:
        tally_path.write_text(render_tally(tally), encoding="utf-8")
        raise IntegrityError(tally, tally_path)
    # 필수값(거래일자 · 합계)이 빈 행이 있으면 업로드본을 쓰지 않는다 — 위하고가 받지 않거나 빈 날짜로 들어간다(2026-12-15 설계 점검)
    files = write_upload_xls(out_rows, out_path, strict=True, config_dir=config_dir)
    check_upload_files(tally, files)
    if not tally.ok:
        hold(files)
        tally_path.write_text(render_tally(tally, held=True), encoding="utf-8")
        raise IntegrityError(tally, tally_path)
    # 업로드본을 쓴 뒤 리포트에서 실패하면 그 업로드본도 보류한다 — 실패한 파일의 업로드본이 올릴 수 있는 이름으로 남지 않게.
    try:
        # 검토 리포트(.txt) + 중간 산출물 CSV(담당자 전용) 산출
        report_text = render_report(rep)
        report_path = out_path.with_name(out_path.stem + "_review.txt")
        report_path.write_text(report_text, encoding="utf-8")
        csv_path = out_path.with_name(out_path.stem + "_review.csv")
        write_review_csv(classified, csv_path)

        # 부가세 신고 보조 집계(세무대리인 서비스)
        vat = build_vat_summary(classified)
        vat_path = out_path.with_name(out_path.stem + "_vat.txt")
        vat_path.write_text(render_vat_summary(vat), encoding="utf-8")
        write_vat_summary_csv(vat, out_path.with_name(out_path.stem + "_vat.csv"))

        # 고객 제공용 요약 리포트(세무대리인 → 고객) — 선택(opt-in)
        client_path = None
        if client_report:
            client_path = out_path.with_name(out_path.stem + "_client.txt")
            client_path.write_text(build_client_report(classified, config_dir=config_dir),
                                   encoding="utf-8")

        # 증빙·리스크 점검(세무대리인)
        evid = build_evidence_check(classified)
        risk_path = out_path.with_name(out_path.stem + "_risk.txt")
        risk_path.write_text(render_evidence_check(evid), encoding="utf-8")

        # 신고 전 자가검증 체크리스트(세무대리인) — 항상. 이미 만든 evid 재사용(중복 스캔 방지)
        prefile = build_prefile_check(classified, evidence=evid)
        prefile_path = out_path.with_name(out_path.stem + "_prefile.txt")
        prefile_path.write_text(render_prefile_check(prefile), encoding="utf-8")

        # 사업자번호 일괄검증 — 행의 번호는 로컬에서만 처리, 요약은 마스킹
        biznos = [c.source.사업자등록번호 for c in classified
                  if c.source and c.source.사업자등록번호]
        bizno = check_biznos(biznos)
        bizno_path = out_path.with_name(out_path.stem + "_bizno.txt")
        bizno_path.write_text(render_bizno_summary(bizno), encoding="utf-8")

        # 전월 대비 거래처/계정 변동 대사 — 기준선 저장소 지정 시에만(opt-in)
        recon_obj = None
        recon_path = None
        if recon is not None:
            recon_obj, new_base = reconcile(classified, recon.mapping)
            recon.save(new_base)
            recon_path = out_path.with_name(out_path.stem + "_recon.txt")
            recon_path.write_text(render_recon(recon_obj), encoding="utf-8")

        # 중복 기록은 맨 끝에 — 대사를 통과하고 리포트까지 다 쓴 뒤에만 남긴다. 중간에 실패한 파일의 키가 남으면
        # 다시 돌릴 때 전 행이 '중복'으로 빠지고 업로드 0 + 스킵 N 으로 대사가 OK 가 되어 버린다. 저장이 실패하면
        # 업로드본도 보류한다(기록 없이 올리면 다음 실행이 같은 거래를 또 올린다).
        if dup is not None and flush_dup:
            dup.flush()
    except BaseException:
        hold(files)
        raise

    return {"report_obj": rep, "report": report_text,
            "report_path": report_path, "csv_path": csv_path,
            "vat": vat, "vat_path": vat_path, "client_path": client_path,
            "evid": evid, "risk_path": risk_path,
            "prefile": prefile, "prefile_path": prefile_path,
            "bizno": bizno, "bizno_path": bizno_path,
            "recon": recon_obj, "recon_path": recon_path,
            "classified": classified, "tally": tally, "tally_path": tally_path,
            "skipped": skipped, "written": len(out_rows), "files": files}


def process_file(in_path: Path, out_path: Path, *,
                 seed: SeedIndex | None = None, **kw) -> dict:
    from kafa.io_wehago.reader import read_download_xlsx
    rows = read_download_xlsx(in_path)
    if seed is None:
        seed = build_seed_from_inputrows(rows, config_dir=kw.get("config_dir"))
    return process_rows(rows, out_path, seed=seed, **kw)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="kafa",
                                description="위하고 신용카드 매입 전표 분류·생성")
    p.add_argument("input", help="입력 폴더 또는 .xlsx 파일")
    p.add_argument("output", help="출력 폴더")
    p.add_argument("--client-type", choices=["corporate", "individual"],
                   default=None, help="기장 클라이언트 유형(기본=config)")
    p.add_argument("--dup-store", default=None, help="중복 가드 JSON 경로")
    p.add_argument("--recon-store", default=None,
                   help="전월 대비 거래처/계정 대사 기준선 JSON 경로(지정 시 _recon.txt 산출)")
    p.add_argument("--truth", default=None,
                   help="담당자 정답 CSV(수작업 대조) — 정확도 검증")
    p.add_argument("--client-report", action=argparse.BooleanOptionalAction,
                   default=None, help="고객 제공용 요약(_client.txt) 생성 여부(기본=config)")
    p.add_argument("--config-dir", default=None)
    args = p.parse_args(argv)

    from kafa.report.review import render_report
    from kafa.service import run_batch

    batch = run_batch(args.input, args.output, client_type=args.client_type,
                      dup_store=args.dup_store, recon_store=args.recon_store,
                      truth=args.truth, client_report=args.client_report,
                      config_dir=args.config_dir)

    for name, msg in batch.failures.items():
        print(f"[{name}] 실패 → {msg}", file=sys.stderr)

    for fr in batch.files:
        parts = ", ".join(fr.output_files)
        print(f"[{fr.input_name}] 작성 {fr.written} / 스킵 {fr.skipped} "
              f"/ 자동처리율 {fr.automation_rate:.1%} → {parts}")
        print(f"  검토: {fr.review_path} / 중간산출물: {fr.csv_path}")
        if fr.integrity:
            print(f"  {fr.integrity}")
        print(render_report(fr.report_obj))
        if fr.accuracy_text:
            print(fr.accuracy_text)

    if batch.manifest_path:
        print(f"\n매니페스트: {batch.manifest_path}")
    return 0 if batch.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
