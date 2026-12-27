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


def mask_numbers(text: str, *, min_len: int = 6, mask: str = NUMBER_MASK) -> str:
    """글 속의 번호 덩어리(숫자 · * 가 min_len 자 이상)를 # 로 가린다. 짧은 숫자(수량 · 금액 · 연식)는 남긴다.
    mask: 가린 자리 말(사람이 읽는 AI 지시는 '(번호)' — 열 번째 써 보기 낮음)."""
    def _sub(m: re.Match) -> str:
        s = m.group(0)
        body = sum(1 for ch in s if ch.isdigit() or ch in "*＊")
        return s if body < min_len else mask
    return _NUMBER_RUN.sub(_sub, str(text or ""))


# AI · 서비스 키 모양(Anthropic sk-ant-… · 일반 sk-… · GitHub ghp_ · 긴 Bearer 값) — 업무 비서 · 사진 · 파일 요약 · AI 지시로
# 새지 않게(2026-12-22 키 유출 검토 — 번호 덩어리 가림은 영문 섞인 키를 거의 그대로 두었다)
_SECRET_RE = re.compile(r"(?:sk-ant-[A-Za-z0-9_\-]{8,}|\bsk-(?:proj-)?[A-Za-z0-9_]{32,}|\bgh[pousr]_[A-Za-z0-9]{20,}|\bxox[abp]-[A-Za-z0-9\-]{10,}"
                        r"|(?i:bearer)\s+[A-Za-z0-9._\-]{24,})")
SECRET_MASK = "(키 가림)"


def has_secret(text: str) -> bool:
    """키처럼 보이는 글이 있나(보내기 · 저장하기 전에 멈춤용)."""
    return bool(_SECRET_RE.search(str(text or "")))


def mask_secrets(text: str) -> str:
    """키처럼 보이는 글을 '(키 가림)'으로."""
    return _SECRET_RE.sub(SECRET_MASK, str(text or ""))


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


# ── 사진 글자(업무 비서 '사진 넣기') — 이름 목록에 없는 상호 · 사람 · 주소도 가린다(2026-12-17) ──

LABEL_MASK = "(가림)"
_ADDR_START = re.compile(r"(?:서울|부산|대구|인천|광주|대전|울산|세종|경기|강원|충북|충남|충청북도|충청남도|전북|전남|전라북도|전라남도|"
                         r"경북|경남|경상북도|경상남도|제주)[가-힣]*\s*[가-힣]+(?:시|군|구)(?![가-힣])")
_ROAD = re.compile(r"[가-힣0-9]+(?:로|길)\s*\d+(?:-\d+)?(?:번길\s*\d+(?:-\d+)?)?")
_CORP = re.compile(r"(?:\(주\)|㈜|주식회사|\(유\)|유한회사)\s*[가-힣A-Za-z0-9&·]+|[가-힣A-Za-z0-9&·]+\s*(?:\(주\)|㈜|주식회사|\(유\)|유한회사)")


def mask_labeled(text: str, labels) -> str:
    """'상호 새로운식당 대표자 홍길동' 처럼 칸 이름 뒤의 값을 (가림)으로 — 다음 칸 이름 앞이나 줄 끝까지.
    labels: 칸 이름(config rules.yaml assistant.photo.mask_after_labels). 긴 이름부터 맞춘다(사업장주소 > 주소)."""
    words = sorted({str(x).strip() for x in labels or () if str(x or "").strip()}, key=len, reverse=True)
    if not words:
        return str(text or "")
    lab = re.compile(r"(?<![가-힣A-Za-z])(" + "|".join(re.escape(w) for w in words) + r")(?![가-힣A-Za-z])\s*[:：]?\s*")   # '이름이' 같은 낱말 속은 아니다
    out = []
    for line in str(text or "").splitlines():
        ms = list(lab.finditer(line))
        if not ms:
            out.append(line)
            continue
        parts, pos = [], 0
        for i, m in enumerate(ms):
            end = ms[i + 1].start() if i + 1 < len(ms) else len(line)
            value = line[m.end():end]
            parts.append(line[pos:m.end()])
            parts.append(LABEL_MASK + (" " if i + 1 < len(ms) else "") if value.strip() else value)
            pos = end
        out.append("".join(parts) + line[pos:])
    return "\n".join(out)


def mask_places(text: str) -> str:
    """주소(시 · 도로 시작하는 줄은 그 뒤 끝까지, 'OO로 12' 도로명)와 법인 표기가 붙은 상호를 가린다."""
    out = []
    for line in str(text or "").splitlines():
        m = _ADDR_START.search(line)
        if m:
            line = line[:m.start()] + "(주소)"
        line = _ROAD.sub("(주소)", line)
        line = _CORP.sub("(상호)", line)
        out.append(line)
    return "\n".join(out)

