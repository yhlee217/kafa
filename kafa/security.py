"""보안 유틸 — PII 마스킹 (보안 제0원칙).

원천 세무데이터(사업자번호·카드번호·거래처 실명)는 어떤 LLM/에이전트 컨텍스트에도
올리지 않는다. 디스커버리·검증·리포트 노출 시 이 함수로 마스킹한다.
"""
from __future__ import annotations

import functools
import hashlib
import re


def mask_name(name: str, *, keep: int = 2) -> str:
    """거래처 실명 → 앞 keep 글자 + 마스크."""
    name = (name or "").strip()
    if not name:
        return ""
    if len(name) <= keep:
        return name[0] + "*" * (len(name) - 1) if len(name) > 1 else "*"
    return name[:keep] + "*" * (len(name) - keep)


def mask_bizno(bizno: str) -> str:
    """사업자번호 → 앞 3자리 + 마스크(예: 123-**-*****)."""
    digits = re.sub(r"\D", "", bizno or "")
    if not digits:
        return ""
    if len(digits) <= 3:
        return digits[:1] + "*" * (len(digits) - 1)
    return f"{digits[:3]}-**-*****"


# 번호 덩어리 — 숫자 · 가림표(*)가 붙임표(여러 모양) · 점 · 가운뎃점 · 빗금 · 밑줄 · 물결 · 띄어쓰기로 이어진 것.
# 사업자번호(123-45-67890 · 123 - 45 - 67890) · 카드번호(1234-****-****-5678 · 1234–5678 …) · 전화(010.1234.5678) ·
# 주민번호(900101-1******)를 한 덩어리로 본다. 쉼표는 잇지 않는다 — 금액(50,000)은 남는다.
# 영문자에 바로 붙은 숫자에서는 시작하지 않는다 — 규격 · 모델명(A4 · KF94 · SM-S921N)이 덩어리로 묶여 품명이 망가지지 않게.
_SEP = r"(?:\s*[-‐‑‒–—―－./·・_~]\s*|\s)"
_NUMBER_RUN = re.compile(r"(?<![A-Za-z])[0-9０-９*＊]+(?:" + _SEP + r"[0-9０-９*＊]+)*")
NUMBER_MASK = "#"


def mask_numbers(text: str, *, min_len: int = 6) -> str:
    """글 속의 번호 덩어리(숫자 · * 가 min_len 자 이상)를 # 로 가린다. 짧은 숫자(수량 · 금액 · 연식)는 남긴다."""
    def _sub(m: re.Match) -> str:
        s = m.group(0)
        body = sum(1 for ch in s if ch.isdigit() or ch in "*＊")
        return s if body < min_len else NUMBER_MASK
    return _NUMBER_RUN.sub(_sub, str(text or ""))


def has_number_run(text: str, *, min_len: int = 6) -> bool:
    """가리지 않은 번호 덩어리가 남았나(보내기 직전 점검용)."""
    return mask_numbers(text, min_len=min_len) != str(text or "")


_CORP_MARKS = re.compile(r"\(주\)|\(유\)|\(사\)|㈜|주식회사|유한회사|사단법인|\s+")


def name_core(name: str) -> str:
    """상호에서 법인 표기 · 띄어쓰기를 뗀 알맹이(비교용)."""
    return _CORP_MARKS.sub("", str(name or ""))


@functools.lru_cache(maxsize=8)
def _name_candidates(names: frozenset, min_len: int) -> tuple[str, ...]:
    cands: set[str] = set()
    for n in names:
        n = str(n or "").strip()
        for v in (n, name_core(n)):
            if len(v) >= min_len:
                cands.add(v)
    return tuple(sorted(cands, key=len, reverse=True))


def mask_names(text: str, names, *, placeholder: str = "(상호)", min_len: int = 3) -> str:
    """글 속의 알려진 이름(거래처 · 수임처 — 이 PC 안의 목록)을 가린다. 원래 표기와 법인 표기를 뗀 표기 둘 다,
    긴 이름부터. 너무 짧은 이름(min_len 미만)은 보통 낱말과 겹쳐 건너뛴다 — 두 글자는 mask_short_names 로."""
    t = str(text or "")
    if not t or not names:
        return t
    for v in _name_candidates(frozenset(names), min_len):
        if v in t:
            t = t.replace(v, placeholder)
    return t


def mask_short_names(text: str, names, *, placeholder: str = "(상호)") -> str:
    """두 글자 이름(법인 표기를 떼면 두 글자인 상호 등) — 앞뒤가 한글이 아닐 때만(낱말 속 두 글자는 건드리지 않는다)."""
    t = str(text or "")
    shorts = {v for n in (names or ()) for v in (str(n or "").strip(), name_core(n)) if len(v) == 2}
    for v in shorts:
        t = re.sub(rf"(?<![가-힣]){re.escape(v)}(?![가-힣])", placeholder, t)
    return t


def hash_id(value: str, *, salt: str = "kafa", length: int = 10) -> str:
    """안정적 익명 식별자(해시). 동일 입력 → 동일 토큰(중복키/매칭용)."""
    h = hashlib.sha256((salt + "|" + (value or "")).encode("utf-8")).hexdigest()
    return h[:length]
