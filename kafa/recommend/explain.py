"""근거 생성 — 규칙ID + 맥락 → 사람이 읽는 한국어 근거 문장.

판정근거(DED-002 등 규칙ID)는 추적용 코드다. 담당자/리포트에는 이 모듈이 만든
자연어 근거를 함께 보여준다. 추천(LLM/시드) 행은 추천근거 문장을 그대로 쓴다.
"""
from __future__ import annotations

from kafa.rules.models import ClassifiedRow

def _eul(word) -> str:
    """'카과' → '를', '일반' → '을' — 끝 글자 받침으로. 한글이 아니면 '을(를)'."""
    ch = str(word or "").strip()[-1:] or " "
    if not ("가" <= ch <= "힣"):
        return "을(를)"
    return "을" if (ord(ch) - 0xAC00) % 28 else "를"


def _ro(word) -> str:
    """'카면' → '으로', '카과' → '로' — 받침(ㄹ 받침은 '로')."""
    ch = str(word or "").strip()[-1:] or " "
    if not ("가" <= ch <= "힣"):
        return "(으)로"
    jong = (ord(ch) - 0xAC00) % 28
    return "으로" if jong and jong != 8 else "로"


def _vat001(r) -> str:
    """유형 라벨 → 코드. 담당자가 전표 검토에서 유형을 바꿨으면 위하고 유형과 함께(열한 번째 써 보기 낮음:
    바꾼 유형을 위하고가 정한 것처럼 적었다). 받침에 맞춘 조사(여섯 번째 써 보기 낮음: "'카과'을")."""
    now, was = r.source.유형, str(getattr(r.source, "원래유형", "") or "").strip()
    if was and was != now:
        return f"위하고 유형 '{was}' → 담당자가 '{now}'{_ro(now)} 바꿈"
    return f"위하고 유형 '{now}'{_eul(now)} 코드로 바꿈"


# 규칙ID → 근거 문장(맥락 필요 시 람다)
_RULES = {
    "VAT-001": lambda r: _vat001(r),
    "VAT-002": lambda r: "과세/공제 상태로 유형 도출",
    "DED-001": lambda r: "면세사업 관련 등 자동 불공제",
    "DED-002": lambda r: f"국세청 컬럼('{r.source.국세청}')을 따라 공제여부 판정",
    "DED-003": lambda r: "업종/품명 키워드로 비영업용 승용차·접대성 의심 → 검토",
    "DED-004": lambda r: "국세청 값 미상 → 공제 기본",
    "DED-007": lambda r: "접대비 계정 → 불공제(유형 일반)",
    "DED-008": lambda r: "세액 없음(간이과세자 등) → 불공제(유형 일반)",
    "DED-009": lambda r: "직원 없는 수임처의 복리후생비 → 불공제(유형 일반)",
    "VAT-MIX": lambda r: "음식점 결제에 과세 · 면세가 섞인 것으로 보임(세액 × 10 < 공급가액) → 확인",
    "VAT-058": lambda r: "세액이 있는 카면 → 확인(면세매입액은 면세분만)",
    "ACC-001": lambda r: f"계정명 '{r.source.차변계정}' → 코드 매핑(정확)",
    "ACC-002": lambda r: f"계정명 '{r.source.차변계정}' → 코드 매핑(표기 정규화)",
    "ACC-099": lambda r: f"계정명 '{r.source.차변계정}' 미매핑 → 담당자 확인",
    "ACC-PENDING": lambda r: "미추천(차변계정 미정) → 계정 추천 대상",
    "CP-001": lambda r: "법인 상대계정 미지급비용(262)",
    "CP-002": lambda r: "개인 상대계정 미확정 → 법인(262) 폴백, 담당자 확인",
    "CP-004": lambda r: "법인 체크카드 — 위하고에 등록된 대변(보통예금)을 그대로 둠",
    "DEEM-001": lambda r: "카면(58)+고객사 음식점 → 의제 대상 후보",
    "DEEM-090": lambda r: "고객사 음식점 여부 미확정 → 의제 후보(검토)",
    "NEG-001": lambda r: "음수(환불/취소) → 차·대변 방향 반전",
    "SKIP-001": lambda r: f"전표상태 '{r.skip_reason}' → 스킵",
    "REF-001": lambda r: "위하고에서 이미 전표확정한 건 → 올리지 않고 참고로만(처리 이력 · 추천 재료)",
    "RECO-001": lambda r: None,   # 추천근거로 대체
    "CLIENT-MEAL": lambda r: "이 수임처는 식대를 따로 처리(담당자 지정) → 복리후생비 대신 그 계정",
}


def explain(row: ClassifiedRow) -> str:
    """행의 판정 근거를 한국어 문장으로. 추천행은 추천근거를 우선 노출."""
    parts: list[str] = []
    for rid in row.판정근거:
        fn = _RULES.get(rid)
        if fn is None:
            continue
        try:
            text = fn(row)
        except Exception:          # noqa: BLE001 — source 없음 등 방어
            text = None
        if text:
            parts.append(text)
    if row.추천근거:
        parts.append(row.추천근거)
    return " · ".join(parts)


def plain(text: str) -> str:
    """근거 · 설명 문장에서 줄표(—)를 뺀다(2026-12-14 사용자: 설명에 — 를 쓰지 말자). ' — ' 는 쉼표로."""
    import re
    s = str(text or "")
    s = re.sub(r"\s*—\s*", ", ", s)
    return re.sub(r"(,\s*){2,}", ", ", s).strip(" ,")


def tidy_basis(text: str) -> str:
    """예전 전표 검토의 근거를 지금 표기로(화면에 보일 때) — 'AI(Claude) 추정' → 'AI 추정', 'AI(Claude) 메모: 모름' → '판단 불가',
    그 밖의 'AI(Claude) 메모' → '추정 불가', 줄표(—) 빼기."""
    import re
    s = str(text or "")
    s = s.replace("AI(Claude) 추정: ", "AI 추정: ")
    # 예전 전표 검토에 저장된 이력 추천 근거(2026-12-17 전 표기)도 쉬운 말로
    s = re.sub(r"시드 사업자번호 최빈\((\d+%)\)", r"같은 가맹점(사업자번호) 처리 이력에서 가장 많이 쓴 계정(\1)", s)
    s = re.sub(r"시드 거래처 최빈\((\d+%)\)", r"같은 거래처 이름 처리 이력에서 가장 많이 쓴 계정(\1)", s)
    s = re.sub(r"유사 거래처\((\d+%)\) 폴백", r"이름이 비슷한 거래처의 처리 이력(닮은 정도 \1)", s)
    s = re.sub(r"업종 최빈\((.+?) (\d+)건 중 (\d+%)\)\s*[—,]\s*이 수임처 이력 기준",
               lambda m: f"같은 업종({m.group(1).replace('|', ' · ')}) 처리 이력 {m.group(2)}건 중 {m.group(3)}가 이 계정(이 수임처 기준)", s)
    s = re.sub(r"AI\(Claude\) 메모: 모름(\s*—\s*)?", lambda m: "판단 불가" + (": " if m.group(1) else ""), s)
    s = s.replace("AI(Claude) 메모: ", "추정 불가: ")
    return plain(s)

