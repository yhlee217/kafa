"""호스트 Claude 추천을 운영 파이프라인에 붙인다 — 질문지 ↔ 답지 왕복(비-PII).

MCP `analyze`→`convert` 는 파일 하나·행 번호 단위라 운영(수임처 수십 곳, 매달)에 맞지
않는다. 여기서는 **특징 서명**(업태/종목/품명/유형) 단위로 묻고 답을 모아 둔다. 같은 특징은
수임처·달이 바뀌어도 같은 답을 쓴다 — 한 번 물은 것은 다시 묻지 않는다.

    <결과폴더>/_ai/questions.json   질문지 — 특징·건수·계정 목록만. Claude 가 읽는다
    <결과폴더>/_ai/answers.json     답지 — Claude 가 쓴다
    <결과폴더>/_ai/picks.json       답 모음(누적) — 파이프라인이 적용한다

보안 제0원칙: 질문지에는 거래처·사업자번호·금액·날짜가 **없다**(`make_features` 가 구조적으로
빼고, 품명의 가맹점명·긴 숫자는 `scrub_item` 이 가린다). 답은 허용 계정코드만 채택한다.

순서: 이력·시드(그 수임처가 처리해 온 방식)가 먼저다. Claude 답은 그것이 못 푼 행에만 쓴다.
결정 배경은 docs/decisions.md, 쓰는 법은 docs/cowork_ask.md.
"""
from __future__ import annotations

import json
import random
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from kafa.recommend.features import feature_signature, make_features
from kafa.recommend.recommender import Recommendation, Recommender
from kafa.rules.models import InputRow, Verdict
from kafa.security import mask_names, mask_numbers, mask_short_names

AI_DIR = "_ai"
QUESTIONS = "questions.json"
ANSWERS = "answers.json"
QUESTION_ROWS = "question_rows.json"   # 질문 id → 전표 검토 건 키(파일#행) — 이 PC 안에서만(보내지 않는다). 홈의 '물을 것'을 남은 건 기준으로 센다
PICKS = "picks.json"
EXAM_QUESTIONS = "exam_questions.json"
EXAM_ANSWERS = "exam_answers.json"
EXAM_KEY = "exam_key.json"           # 정답 — _ai 밖(<결과폴더>/_exam/)에 둔다
KEY_DIR = "_exam"                    # Cowork 에 _ai 폴더만 연결하면 정답은 보이지 않는다
EXAM_REPORT = "exam_report.txt"

BASIS_PREFIX = "AI 추정: "            # 2026-12-14 사용자: '(Claude)'는 빼고
HINT_UNKNOWN = "판단 불가"            # 클로드가 판단하지 못한 행(code null) — 담당자가 직접 고른다
HINT_LOW = "추정 불가"                # 답은 했지만 확신이 낮아 적용하지 않은 행
LEGACY_BASIS = ("AI(Claude) 추정: ", "LLM 추정: ")  # 예전 전표 검토 · 처리 이력의 근거(LLM 추정 — recommend.llm 예전 표기)
LEGACY_HINT = ("AI(Claude) 메모: ",)
HINT_PREFIX = HINT_UNKNOWN            # (옛 이름 — is_hint 를 쓴다)
from kafa.recommend.explain import plain  # noqa: E402


def is_ai_basis(basis: str) -> bool:
    """근거가 클로드 추정인가(예전 표기 포함)."""
    s = str(basis or "")
    return s.startswith(BASIS_PREFIX) or s.startswith(LEGACY_BASIS)


def is_hint(basis: str) -> bool:
    """근거가 적용하지 않은 클로드 답(판단 불가 · 추정 불가)인가(예전 표기 포함)."""
    s = str(basis or "")
    return s.startswith((HINT_UNKNOWN, HINT_LOW) + LEGACY_HINT)
FEATURE_KEYS = ("업태", "종목", "품명", "유형")
_UNKNOWN = {"", "모름", "unknown", "none", "null", "-"}
_MARKER = re.compile(r"^[\(\[]\s*(제|판|도|관|분)\s*[\)\]]")

HOW_TO_ANSWER = (
    "각 질문의 업태·종목·품명·유형만 보고, 이 카드 결제가 회계상 어떤 비용(차변계정)인지 "
    "accounts 에서 하나 고르세요. 거래처·사업자번호·금액은 일부러 빼 두었습니다. "
    "답은 같은 폴더의 answer_file 에 "
    '{"answers": [{"id": "<질문 id>", "code": <계정코드>, "confidence": 0~1, '
    '"why": "한 줄 근거"}]} 형식으로 쓰세요. '
    "판단이 서지 않으면 code 를 null 로 두세요(모름). 추측으로 채우지 마세요 — "
    "모름은 담당자가 직접 봅니다. 질문에 note 가 있으면 담당자가 그 수임처에 대해 적은 지시이니 "
    "그 질문에 한해 따르세요."
)


# ── 설정·경로 ──

def settings(config_dir: str | None = None) -> dict:
    from kafa.config_loader import load_rules
    cfg = ((load_rules(config_dir).get("recommend") or {}).get("host_picks") or {})
    return {
        "enabled": bool(cfg.get("enabled", True)),
        "min_confidence": float(cfg.get("min_confidence", 0.5)),
        "confidence_cap": float(cfg.get("confidence_cap", 0.7)),
        "ask_before_run": bool(cfg.get("ask_before_run", True)),
    }


def ai_dir(out_dir) -> Path:
    return Path(out_dir) / AI_DIR


def exam_key_path(out_dir) -> Path:
    return Path(out_dir) / KEY_DIR / EXAM_KEY


def _today() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def _read_json(path: Path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 — 없거나 깨졌으면 기본값
        return default


def _write_json(path: Path, data) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


# ── 특징·서명 ──

def pick_signature(feats: dict, *, config_dir: str | None = None) -> str:
    """질문·답의 키. 업태·종목은 표기 통일(config/industry.yaml)을 거쳐 같은 업종이 한 질문이 된다."""
    from kafa.recommend.seed import canonical_industry
    return feature_signature({
        "업태": canonical_industry(feats.get("업태", ""), "업태", config_dir=config_dir),
        "종목": canonical_industry(feats.get("종목", ""), "종목", config_dir=config_dir),
        "품명": " ".join((feats.get("품명") or "").split()),
        "유형": (feats.get("유형") or "").strip(),
    })


def client_scope(client: str, prompt: str) -> str:
    """수임처 지시(프롬프트)가 있는 수임처의 질문 · 답 범위 — 이름 대신 해시(지시가 바뀌면 범위도 바뀌어 새로 묻는다)."""
    from kafa.security import hash_id
    return "s" + hash_id(f"{client}|{' '.join(str(prompt or '').split())}", length=8)


def scoped_key(sig: str, scope: str | None) -> str:
    return f"{sig}@{scope}" if scope else sig


_CORP = re.compile(r"\(주\)|㈜|주식회사|\(유\)|유한회사|\(사\)|사단법인")


def clean_note(text: str, client: str = "", *, names=(), people=None, config_dir: str | None = None) -> str:
    """수임처 지시 → 클로드에게 보낼 글. 수임처 이름(법인 표기를 뗀 것도)은 '이 수임처'로, 번호 덩어리는 '(번호)'로,
    names(그 수임처의 거래처 · 다른 수임처 이름 — known_names)는 '(상호)'로 가린다. 질문에는 거래처 이름이 없어서
    지시 속 상호는 클로드가 쓸 수도 없다(보안 제0원칙). 목록에 없는 이름도 모양으로 찾아 가린다(note_suspects)."""
    return clean_note_report(text, client, names=names, people=people, config_dir=config_dir)[0]


_JOSA = r"(?:으로|에게|에서|하고|께서|이랑|랑|은|는|이|가|을|를|의|에|와|과|도|로|만|께|님|씨)"


def _josa_re(g: dict) -> str:
    """이름 뒤에 붙는 조사 — 기본 + config recommend.prompt_guard.extra_particles('한테' · '네' · '더러' …). '김대표한테'가 그대로 갔다
    (여섯 번째 써 보기 검토 뒤: 낮음). 긴 것부터."""
    base = _JOSA[3:-1].split("|")
    more = [str(x) for x in g.get("extra_particles") or () if str(x).strip()]
    return "(?:" + "|".join(map(re.escape, sorted(set(base) | set(more), key=len, reverse=True))) + ")"


def _surname_title_hits(t: str, g: dict) -> list[tuple[str, str]]:
    """성 한 글자 + 자리 말('김대표' · '박실장님')을 낱말 통째로만 — 앞은 글 처음 · 띄어쓰기 · 문장 부호, 뒤는 끝 · 띄어쓰기 · 문장 부호
    · 조사(님 포함). '공사장' · '연회장' · '전기사님'처럼 흔한 낱말은 config surname_title_stopwords · person_stopwords 로 뺀다
    (여섯 번째 써 보기 검토 뒤: 중간 — 낱말 뜻이 바뀌어 AI 로 갔다)."""
    roles = {str(k): str(v) for k, v in (g.get("surname_title_roles") or {}).items() if str(k)}
    sur = str(g.get("surnames") or "")
    if not roles or not sur:
        return []
    stop = {str(x) for x in (g.get("surname_title_stopwords") or ())} | {str(x) for x in (g.get("person_stopwords") or ())}
    keys = "|".join(map(re.escape, sorted(roles, key=len, reverse=True)))
    pat = re.compile(rf"(?<![가-힣A-Za-z0-9])[{re.escape(sur)}]({keys})(?={_josa_re(g)}?(?![가-힣A-Za-z0-9]))")
    out = []
    for m in pat.finditer(t):
        w = m.group(0)
        if w in stop or w.removesuffix("님") in stop:
            continue
        out.append((w, roles[m.group(1)]))
    return out


def _replace_word(t: str, word: str, role: str, g: dict) -> str:
    """낱말 통째로만 바꾼다(다른 낱말 속은 그대로 — '공사장비'의 '공사장')."""
    return re.sub(rf"(?<![가-힣A-Za-z0-9]){re.escape(word)}(?={_josa_re(g)}?(?![가-힣A-Za-z0-9]))", lambda m: role, t)


def _replace_person(t: str, name: str, role: str, g: dict) -> str:
    """사람 이름(기본 정보 · 급여 사원 — people_of)을 낱말 통째로만 자리 말로. 사무실 어딘가에 '전기' · '도서' 같은 두 글자 이름이
    있으면 모든 수임처 지시의 '전기요금' · '도서인쇄비'가 '(직원)요금'이 됐다(일곱 번째 써 보기 낮음 검토 뒤: 중간).
    앞은 글 처음 · 띄어쓰기 · 문장 부호 · 자리 말('대표홍길동'), 뒤는 끝 · 띄어쓰기 · 문장 부호 · 조사(님 포함) · 자리 말('홍길동대표님').
    person_stopwords · surname_title_stopwords 에 든 낱말은 이름으로 보지 않는다."""
    stop = {str(x) for x in (g.get("person_stopwords") or ())} | {str(x) for x in (g.get("surname_title_stopwords") or ())}
    if not name or name in stop:
        return t
    strong = sorted({str(x) for x in g.get("person_titles") or () if str(x)}, key=len, reverse=True)
    lead = {str(x) for x in g.get("person_lead_titles") or () if str(x)}
    before = "(?<![가-힣A-Za-z0-9])" + "".join(f"|(?<={re.escape(x)})" for x in sorted(set(strong) | lead, key=len, reverse=True))
    after = ("(?:" + "|".join(map(re.escape, strong)) + ")?") if strong else ""
    pat = rf"(?:{before}){re.escape(name)}(?={after}{_josa_re(g)}?(?![가-힣A-Za-z0-9]))"
    return re.sub(pat, lambda m: role, t)


def _collapse_roles(t: str, roles: set[str], g: dict) -> str:
    """가린 자리 말 뒤에 같은 말이 또 오면 하나만 — '김가나 대표가' → '(대표) 대표가' → '(대표)가'(아홉 번째 써 보기 낮음).
    방금 넣은 자리 말만, 뒤가 끝 · 조사일 때만 본다 — '가상오일(주) 주유비' · '(판) 판매촉진비'는 그대로(반박 검토 뒤 중간)."""
    for role in sorted({r for r in roles if len(r) > 2 and r.startswith("(") and r.endswith(")")}, key=len, reverse=True):
        word = role[1:-1]
        t = re.sub(rf"{re.escape(role)} ?{re.escape(word)}(?={_josa_re(g)}?(?![가-힣A-Za-z0-9]))", lambda m: role, t)
    return t


def _guard(config_dir: str | None) -> dict:
    try:
        from kafa.config_loader import load_rules
        return ((load_rules(config_dir).get("recommend") or {}).get("prompt_guard") or {})
    except Exception:  # noqa: BLE001 — 설정을 못 읽으면 모양 찾기만 빠진다(목록 가림은 그대로)
        return {}


def note_suspects(text: str, config_dir: str | None = None) -> list[tuple[str, str]]:
    """가린 뒤에도 남은 이름 같은 낱말 — [(낱말, '(상호)' | '(사람)')]. 이 PC 의 이름 목록에 없는 거래처 · 사람이 지시에 적힌 경우
    (전체 시스템 네 번째 써 보기 중간: '소망철물은 소모품비 · 대표 홍길동 식대'가 그대로 갔다). 모양만 본다 — config recommend.prompt_guard.

    상호: 이름 + 끝말(상사 · 철물 · 편의점 …, 뒤에 '점'이 더 붙어도) + 띄어쓰기 · 조사. 앞말이 흔한 말('동네' · '회사')이면 상호가 아니다.
    사람: 자리 말이 곁에 있을 때만 — '대표 홍길동' · '홍길동대표' · '홍길동 대표는' · '김철수 사장님이'. 목록 없이 모양으로 찾는 이름은
    세 글자(성 + 두 글자)만 — 두 글자 낱말('공장 직원' · '배달 기사')을 이름으로 가리지 않게(검토 후속). '직원' · '기사'처럼 흔한 자리 말은
    앞에 올 때만('직원 홍길동') 보고, 그 뒤 낱말이 비용 끝말(유류대 · 교통비)이면 이름이 아니다."""
    g = _guard(config_dir)
    t = str(text or "")
    out: list[tuple[str, str]] = []
    sufs = sorted({str(x) for x in g.get("store_suffixes") or () if str(x)}, key=len, reverse=True)
    generic = sorted({str(x) for x in g.get("generic_prefixes") or () if str(x)}, key=len, reverse=True)
    josa = _josa_re(g)
    if sufs:
        pat = re.compile(r"(?<![가-힣A-Za-z0-9&])([가-힣A-Za-z0-9&]{2,}?)(" + "|".join(map(re.escape, sufs)) + r")(점)?(?=" + josa + r"?(?![가-힣]))")
        for m in pat.finditer(t):
            head, word = m.group(1), m.group(0)
            for gp in generic:                              # '동네문구점' 은 흔한 말 — '동네한빛문구점' 이면 '한빛문구점'이 상호
                if head.startswith(gp):
                    head = head[len(gp):]
                    word = word[len(gp):]
                    break
            if len(head) < 2 or head in generic:
                continue
            out.append((word, "(상호)"))
    strong = sorted({str(x) for x in g.get("person_titles") or () if str(x)}, key=len, reverse=True)
    lead = sorted({str(x) for x in g.get("person_lead_titles") or () if str(x)}, key=len, reverse=True)
    sur = str(g.get("surnames") or "")
    stop = {str(x) for x in g.get("person_stopwords") or ()}
    not_end = tuple(str(x) for x in g.get("person_not_endings") or () if str(x))
    if (strong or lead) and sur:
        nm = rf"([{re.escape(sur)}][가-힣]{{2}})"
        tail = rf"(?={josa}?(?![가-힣]))"
        both = "|".join(map(re.escape, sorted(set(strong) | set(lead), key=len, reverse=True)))
        pats = [(re.compile(rf"(?<![가-힣])(?:{both})\s*{nm}{tail}"), True)]          # 자리 말 → 이름
        if strong:
            st = "|".join(map(re.escape, strong))
            pats.append((re.compile(rf"(?<![가-힣]){nm}\s*(?:{st}){tail}"), False))     # 이름 → 자리 말(조사가 붙어도)
        titles = set(strong) | set(lead)
        for pat, after_title in pats:
            for m in pat.finditer(t):
                w = m.group(1)
                if w in stop or w in titles or any(w.startswith(x) for x in titles):
                    continue
                if after_title and not_end and w.endswith(not_end):   # '기사 유류대' · '직원 교통비' — 비용 낱말
                    continue
                out.append((w, "(사람)"))
    # 성 한 글자 + 자리 말('김대표' · '박실장님')도 사람 지칭 — 자리 말에 따라 '(대표)' · '(직원)'(여섯 번째 써 보기 낮음, 보안 제0원칙).
    # 자리 말 · 바꿀 말은 config recommend.prompt_guard.surname_title_roles(낱말 통째로만 — _surname_title_hits)
    out += _surname_title_hits(t, g)
    return list(dict.fromkeys(out))


NOTE_NUMBER_MASK = "(번호)"   # 지시 속 번호 자리 — '# 로 연락'이 어색했다(열 번째 써 보기 낮음). 화면 · AI 모두 이 말을 본다


def clean_note_report(text: str, client: str = "", *, names=(), people=None, config_dir: str | None = None) -> tuple[str, list[str]]:
    """clean_note 과 같다 + 목록에 없어 모양으로 찾아 가린 낱말(화면이 '이름 없이 다시 적어 달라'고 보일 것 — 이 PC 에서만)."""
    from kafa.security import mask_secrets
    t = mask_secrets(" ".join(str(text or "").split()))     # 예전에 넣은 지시 속 키도 보내지 않는다(키 유출 검토 후속)
    own = {client.strip(), _CORP.sub("", client or "").strip()}
    for n in sorted((n for n in own if len(n) >= 2), key=len, reverse=True):
        t = t.replace(n, "이 수임처")
    # people: 사람 이름 → 자리 말('홍길동' → '(대표)') — 대표 이름이 '(상호)'로 적혔다(세 번째 써 보기 낮음). 화면이 기본 정보에서 준다
    pnames = [str(k).strip() for k in (people or {}) if len(str(k).strip()) >= 2]
    others = [n for n in names if n not in own]
    longer = [n for n in others if any(p in n and p != n for p in pnames)]   # 대표 이름이 든 상호('홍길동정밀')는 상호째 먼저 가린다(검토 후속)
    if longer:
        t = mask_names(t, longer)
    g = _guard(config_dir)
    for n, role in sorted(((str(k).strip(), str(v)) for k, v in (people or {}).items() if len(str(k).strip()) >= 2), key=lambda x: len(x[0]), reverse=True):
        t = _replace_person(t, n, role, g)
    t = mask_short_names(mask_names(t, others), others)
    found = note_suspects(t, config_dir)
    short = set(_surname_title_hits(t, g))
    for w, role in sorted(found, key=lambda x: len(x[0]), reverse=True):
        if (w, role) in short:                              # '김대표' 꼴은 낱말 통째로만 — 다른 낱말 속('공사장비')은 그대로(검토 뒤)
            t = _replace_word(t, w, role, g)
        else:
            t = t.replace(w, role)                          # 찾은 낱말은 어디에 있든 통째로(자리 말이 붙어도 — '홍길동대표' 가 그대로 갔다, 검토 후속)
    t = _collapse_roles(t, {r for _, r in found} | {str(v) for v in (people or {}).values()}, g)
    return mask_numbers(t, mask=NOTE_NUMBER_MASK)[:500], [w for w, _ in found]


def _employees(client: str = "") -> set[str]:
    """급여 사원 이름(~/.kafa/payroll) — 가릴 때만. 못 읽으면 빈 것."""
    try:
        from kafa.payroll.store import employee_names
        return employee_names(str(client or "").strip())
    except Exception:  # noqa: BLE001
        return set()


def people_of(client: str) -> dict[str, str]:
    """사람 이름 → 자리 말(그 수임처 것이 앞서고, 다른 수임처의 대표 · 사원도)(대표 · 세무서 담당자 · 급여 사원은 직원) — AI 지시를 보내기 전 가릴 때만(이 PC 안에서만).
    사원 이름은 다섯 번째 써 보기 중간(보안 제0원칙)에서 더했다."""
    # 다른 수임처의 대표 · 사원 이름도 자리 말로 — '(상호)'로 가려 보냈다(일곱 번째 써 보기 낮음: 푸른상사 대표 이름이 다온인쇄 지시에).
    # 이 수임처 것이 다른 곳 것보다 앞선다(같은 이름이 이곳 사원 · 다른 곳 대표면 '(직원)')
    want = str(client or "").strip()
    roles = (("ceo", "(대표)"), ("tax_officer", "(세무서 담당자)"))
    out = {n: "(직원)" for n in _employees("")}
    try:
        from kafa.client_info import load_all as _info_all
        infos = _info_all() or {}
    except Exception:  # noqa: BLE001
        infos = {}
    for name, info in infos.items():
        if name == want:
            continue
        out.update({str((info or {}).get(k) or "").strip(): role for k, role in roles if len(str((info or {}).get(k) or "").strip()) >= 2})
    if want:
        out.update({n: "(직원)" for n in _employees(want)})
        info = infos.get(want) or {}
        out.update({str(info.get(k) or "").strip(): role for k, role in roles
                    if len(str(info.get(k) or "").strip()) >= 2})            # 대표가 사원으로도 적혀 있으면 '(대표)'
    return out


def known_names(client: str = "", *, db=None, rows=(), config_dir: str | None = None) -> set[str]:
    """이 PC 가 아는 상호 — 가릴 목록(밖으로 내보내지 않는다). 수임처 이름 전부(clients.yaml) + 거래처(처리 이력 db —
    client 를 주면 그 수임처, 아니면 전부 · 지금 읽은 행 rows). 대행사 조회로 찾은 실제 가게 이름도."""
    out: set[str] = set()
    try:
        from kafa.config_loader import load_clients
        out |= {str(k) for k in ((load_clients(config_dir) or {}).get("clients") or {})}
    except Exception:  # noqa: BLE001 — 수임처 파일이 없거나 깨졌으면 그것만 빠진다
        pass
    if db is not None:
        try:
            out |= set(db.vendor_names(client or None))      # client 가 없으면 모든 수임처의 거래처
        except Exception:  # noqa: BLE001 — 이력이 없거나 잠겼으면 그것만 빠진다
            pass
    for r in rows or ():
        for v in (getattr(r, "거래처", ""), getattr(r, "실제가맹점", "")):
            if v:
                out.add(str(v))
    out |= person_and_vendor_names(client)
    return {n.strip() for n in out if n and n.strip()}


def person_and_vendor_names(client: str = "") -> set[str]:
    """사람 이름(대표자 · 세무서 담당자 — 기본 정보 · 급여 사원)과 기초정보 거래처 · 카드 이름 — client 를 주면 그 수임처, 아니면 전부.
    AI 지시 요약뿐 아니라 처리하기 때 질문지 · 자동 묻기로 가는 지시도 이 목록으로 가린다(전체 써 보기 두 번째 · 검토 후속 — 보안 제0원칙).
    금융 탭(계좌 이름 '보통예금' 등)은 넣지 않는다 — 계정 낱말이 가려져 지시가 망가졌다. 이 PC 안에서만 쓴다."""
    out: set[str] = set()
    want = str(client or "").strip()
    try:
        from kafa.client_info import load_all as _info_all
        for name, info in (_info_all() or {}).items():
            if not want or name == want:
                out |= {str((info or {}).get(k) or "").strip() for k in ("ceo", "tax_officer")}
    except Exception:  # noqa: BLE001
        pass
    out |= _employees(want)                                    # 급여 사원 이름(다섯 번째 써 보기 중간)
    try:
        from kafa import client_basics
        for name, tabs in (client_basics._view() or {}).items():   # 읽기만(잠금 없이)
            if want and name != want:
                continue
            for tab, items in (tabs or {}).items():
                if tab == "금융" or not isinstance(items, list):
                    continue
                out |= {str((x or {}).get("name") or "").strip() for x in items if isinstance(x, dict)}
    except Exception:  # noqa: BLE001
        pass
    return {n for n in out if len(n) >= 2}


def sent_features(feats: dict, names) -> dict:
    """밖으로 보낼 특징 — 품명의 알려진 상호를 가린다(id · 서명은 가리기 전 특징으로 따로 정한다).
    업태 · 종목은 업종 분류 값이라 이름으로 가리지 않는다(업종 낱말과 같은 상호가 업종을 망가뜨리지 않게 — 번호는 이미 가렸다)."""
    out = dict(feats)
    if out.get("품명"):
        out["품명"] = mask_names(out["품명"], names)
    return out


def has_info(feats: dict) -> bool:
    """물어볼 거리가 있나 — 업태·종목·품명이 다 비면(가려진 것 포함) Claude 도 모른다."""
    item = " ".join(t for t in (feats.get("품명") or "").split()
                    if t not in ("(가맹점)", "#"))
    return bool((feats.get("업태") or "").strip() or (feats.get("종목") or "").strip()
                or item)


def question_features(row) -> tuple[dict, bool]:
    """클로드에게 물을 특징 → (특징, 찾은 상품으로 묻나).

    결제대행사 건은 업태 · 종목이 대행사 것이라 물어도 답이 없어 묻지 않는다. 대행사 조회 · 수임처 답으로 **실제 상품**을 찾은
    건만 그 상품을 품명 자리에 넣어 묻는다 — 업태 · 종목은 비우고(대행사 것이니까), 품명은 찾은 가게 이름으로 가린다
    (가게 이름 · 사업자번호는 보내지 않는다 — 보안 제0원칙). 같은 상품이면 같은 질문 하나로 묶인다."""
    product = str(getattr(row, "실제품목", "") or "").strip()
    if product:
        feats = make_features(품명=product, 유형=row.유형, 거래처=getattr(row, "실제가맹점", "") or row.거래처)
        # 상품에 섞인 가게 이름은 가린 자리 표시만 남는다 — 상품만 보고 묻는 것이니 지워서 같은 상품을 한 질문으로 묶는다
        feats["품명"] = " ".join(feats["품명"].replace("(가맹점)", " ").split())
        return feats, True
    return make_features(업태=row.업태, 종목=row.종목, 품명=row.품명, 유형=row.유형, 거래처=row.거래처), False


def _is_agent(거래처: str, 업태: str, 종목: str, config_dir) -> bool:
    """결제대행사 행 — 업태·종목이 대행사의 것이라 물어봐야 소용없다(되찾기 흐름으로 간다)."""
    from kafa.rules.agents import agent_of
    return agent_of(거래처 or "", 업태=업태 or "", 종목=종목 or "",
                    config_dir=config_dir) is not None


# ── 계정 목록 ──

def account_names(config_dir: str | None = None) -> dict[int, str]:
    """허용 차변계정 {코드: 이름} — 상대계정(대변 쪽)은 빠져 있다."""
    from kafa.recommend.llm import allowed_accounts
    return {code: name for name, code in allowed_accounts(config_dir).items()}


def account_catalog(usage: dict | None = None, *,
                    config_dir: str | None = None) -> list[dict]:
    """질문지에 싣는 계정 목록. 처리 이력이 있으면 **이 사무실이 실제로 쓰는 계정**만,
    많이 쓴 순서로(같은 이름의 (제)/(판) 중 무엇을 쓰는지가 여기서 드러난다)."""
    names = account_names(config_dir)
    if usage:
        rows = [{"code": c, "name": names[c], "used": n}
                for c, n in sorted(usage.items(), key=lambda kv: (-kv[1], kv[0]))
                if c in names]
        if rows:
            return rows
    return [{"code": c, "name": n} for c, n in sorted(names.items())]


def _norm_name(name: str) -> str:
    return re.sub(r"\s+", "", name or "")


def _core(name: str) -> str:
    """(제)/(판) 같은 구분 표시를 뗀 계정 이름."""
    return _MARKER.sub("", _norm_name(name))


def resolve_code(answer: dict, names: dict[int, str]) -> tuple[int | None, str]:
    """답 한 줄 → (코드 또는 None=모름, 오류 사유). 허용 계정이 아니면 오류."""
    raw = None
    for k in ("code", "account_code", "account"):
        if k in answer:
            raw = answer[k]
            break
    if raw is None or (isinstance(raw, str) and raw.strip().lower() in _UNKNOWN):
        return None, ""
    if isinstance(raw, bool):
        return None, "계정코드 형식 오류"
    if isinstance(raw, (int, float)) or (isinstance(raw, str) and raw.strip().isdigit()):
        code = int(raw)
        return (code, "") if code in names else (None, f"허용되지 않은 계정코드 {code}")
    by_name = {_norm_name(n): c for c, n in names.items()}
    code = by_name.get(_norm_name(str(raw)))
    return (code, "") if code is not None else (None, "목록에 없는 계정명")


def _confidence(value, default: float) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    return round(max(0.0, min(1.0, v)), 3)


def _clean_why(text) -> str:
    t = " ".join(str(text or "").split())
    return mask_numbers(t)[:120]


def _parse_answers(data) -> list[dict]:
    if isinstance(data, dict):
        data = data.get("answers", [])
    return [a for a in data if isinstance(a, dict)] if isinstance(data, list) else []


# ── 답 모음(picks.json) ──

def load_picks(out_dir) -> dict[str, dict]:
    data = _read_json(ai_dir(out_dir) / PICKS, {})
    picks = data.get("picks") if isinstance(data, dict) else None
    return dict(picks) if isinstance(picks, dict) else {}


def save_picks(out_dir, picks: dict[str, dict]) -> Path:
    return _write_json(ai_dir(out_dir) / PICKS,
                       {"kind": "kafa-picks", "version": 1, "picks": picks})


@dataclass
class MergeResult:
    accepted: int = 0                    # 계정을 고른 답(채우는 답 — 확신이 낮은 답은 넣지 않는다)
    unknown: int = 0                     # '모름' — 다시 묻지 않고 담당자에게 남긴다
    rejected: list[tuple[str, str]] = field(default_factory=list)
    archived: Path | None = None      # 처리한 답지를 옮겨 둔 곳
    low: int = 0                         # 계정은 골랐지만 확신이 기준(min_confidence)보다 낮아 넣지 않은 답 — 그 질문은 다시 묻는다

    def line(self) -> str:
        s = f"Claude 답 반영: 계정 {self.accepted}건 · 판단 불가 {self.unknown}건"
        if self.low:
            s += f" · 확신 낮음 {self.low}건(다시 물음)"
        if self.rejected:
            s += f" · 받지 않음 {len(self.rejected)}건"
        return s

    def short(self) -> str:
        """화면 · 처리 결과에 — 채우는 답만 '계정'으로 세고, 확신이 낮거나 받지 않은 답은 '안 씀'으로(열 번째 써 보기 중간: 같은 답을 4 · 3 · 2로 셌다).
        확신이 낮은 답은 까닭을 붙인다 — 그 질문은 물을 것에 남는다(반박 검토)."""
        unused = len(self.rejected) + self.low
        return (f"AI 답 반영: 계정 {self.accepted}건"
                + (f" · 판단 불가 {self.unknown}건" if self.unknown else "")
                + (f" · 안 씀 {unused}건" if unused else "")
                + (f" — 확신이 낮아 안 쓴 {self.low}건은 물을 것에 남겨 다시 묻습니다" if self.low else ""))


def _low_pick(p: dict, config_dir: str | None = None) -> bool:
    """계정을 골랐지만 확신이 기준보다 낮은 답 — 예전에 넣어 둔 것(지금은 넣지 않는다). 그 질문은 다시 묻는다."""
    try:
        return p.get("code") is not None and float(p.get("confidence") or 0) < settings(config_dir)["min_confidence"]
    except (TypeError, ValueError, AttributeError):
        return False


def merge_answers(out_dir, *, config_dir: str | None = None) -> MergeResult | None:
    """answers.json 을 검증해 picks.json 에 합친다. 답지가 없으면 None.

    질문지에 없는 id·허용되지 않은 계정은 받지 않는다(이유를 남긴다). 처리한 답지는
    answers.<시각>.json 으로 옮겨 다시 합쳐지지 않게 한다.
    """
    d = ai_dir(out_dir)
    path = d / ANSWERS
    if not path.exists():
        return None
    res = MergeResult()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        res.rejected.append(("(답지)", f"JSON 형식 오류: {type(e).__name__}"))
        return res                       # 고쳐서 다시 — 옮기지 않는다
    questions = {q.get("id"): q for q in
                 (_read_json(d / QUESTIONS, {}).get("questions") or [])
                 if isinstance(q, dict)}
    names = account_names(config_dir)
    picks = load_picks(out_dir)
    min_conf = settings(config_dir)["min_confidence"]
    for a in _parse_answers(data):
        qid = str(a.get("id") or "").strip()
        q = questions.get(qid)
        if q is None:
            res.rejected.append((qid or "(id 없음)", "질문지에 없는 id"))
            continue
        code, err = resolve_code(a, names)
        if err:
            res.rejected.append((qid, err))
            continue
        conf = _confidence(a.get("confidence"), 0.6 if code is not None else 0.0)
        if code is not None and conf < min_conf:
            # 확신이 낮은 답은 넣지 않는다 — 넣으면 질문이 물을 것에서 사라지고 아무것도 채우지 않았다(반박 검토).
            # 붙여넣기(save_claude_answer) · 자동 묻기 · 2_AI 에 넣은 답 파일 · kafa-ask 가 모두 이 길로 같은 기준
            res.low += 1
            if qid in picks and picks[qid].get("code") is not None and float(picks[qid].get("confidence") or 0) < min_conf:
                picks.pop(qid)                   # 전에 넣어 둔 확신 낮은 답도 걷는다 — 다시 묻게
            continue
        picks[qid] = {
            **{k: q.get(k, "") for k in FEATURE_KEYS},
            "rows": q.get("rows", 0),
            "code": code,
            "name": names.get(code) if code is not None else None,
            "confidence": conf,
            "why": _clean_why(a.get("why") or a.get("rationale")),
            "answered": _today(),
        }
        if code is None:
            res.unknown += 1
        else:
            res.accepted += 1
    save_picks(out_dir, picks)
    res.archived = path.with_name(f"answers.{datetime.now():%Y%m%d-%H%M%S}.json")
    path.rename(res.archived)
    return res


# ── 파이프라인 적용 ──

class HostPickRecommender(Recommender):
    """이력·시드(primary)가 못 푼 행에 Claude 답(picks)을 적용한다.

    허용 계정·최소 확신을 넘는 답만 채택하고, 신뢰도는 상한으로 누른다(자기보고 확신은
    보정되지 않았다). 대행사 행에는 쓰지 않는다.
    """

    def __init__(self, picks: dict[str, dict], primary: Recommender | None = None, *,
                 min_confidence: float = 0.5, confidence_cap: float = 0.7,
                 config_dir: str | None = None, scope: str | None = None):
        self.picks = picks or {}
        self.scope = scope           # 수임처 지시가 있으면 그 수임처 몫으로 받은 답만 쓴다
        self.primary = primary
        self.allowed = set(account_names(config_dir))
        self.min_confidence = min_confidence
        self.cap = confidence_cap
        self.config_dir = config_dir
        self.applied = 0

    def _pick(self, row: InputRow) -> dict | None:
        feats, found = question_features(row)
        if not has_info(feats) or (not found and _is_agent(row.거래처, row.업태, row.종목, self.config_dir)):
            return None
        return self.picks.get(scoped_key(pick_signature(feats, config_dir=self.config_dir), self.scope))

    def _hint(self, p: dict) -> str:
        """적용하지 않은 답을 담당자가 볼 수 있게 한 줄로(미해소 행의 근거 칸)."""
        why = plain(p.get("why") or "")
        if p.get("code") is None:
            return HINT_UNKNOWN + (f": {why}" if why else "")
        conf = float(p.get("confidence") or 0)
        return (HINT_LOW + f": {p.get('name') or p.get('code')}(으)로 보았지만 확신이 낮아({conf:.1f}) 적용하지 않았습니다"
                + (f". {why}" if why else ""))

    def recommend_for(self, row: InputRow) -> Recommendation:
        rec = (self.primary.recommend_for(row) if self.primary is not None
               else Recommendation(None, 0.0, "추천 없음 → 담당자 확인", resolved=False))
        if rec.resolved or not self.picks:
            return rec
        p = self._pick(row)
        if p is None:
            return rec
        if (p.get("code") not in self.allowed
                or float(p.get("confidence") or 0) < self.min_confidence):
            return Recommendation(None, 0.0, self._hint(p), resolved=False)
        self.applied += 1
        conf = min(float(p.get("confidence") or 0), self.cap)
        why = p.get("why") or f"{p.get('업태', '')}/{p.get('종목', '')}"
        return Recommendation(int(p["code"]), round(conf, 3), BASIS_PREFIX + plain(why),
                              resolved=True)


def gate_ai(rec: Recommendation, row: InputRow, *, config_dir: str | None = None) -> Recommendation:
    """AI 답(호스트 모델 convert · LLM API)을 적용하기 전에 — 질문지 답(HostPickRecommender)과 같은 기준.
    결제대행사 건(찾은 실제 상품이 없으면)은 적용하지 않고, 확신이 최소보다 낮으면 적용하지 않고(근거 칸에 남김),
    신뢰도는 상한으로 누른다 — 자기보고 확신은 보정되지 않았고, 0.85 를 넘으면 대행사 검토 표시가 풀린다(cli._settle_agent_review)."""
    if not rec.resolved:
        return rec
    feats, found = question_features(row)
    if not found and _is_agent(row.거래처, row.업태, row.종목, config_dir):
        return Recommendation(None, 0.0, "결제대행사 건 — AI 답은 적용하지 않습니다(실제 가맹점 확인)", resolved=False)
    if not has_info(feats):
        return Recommendation(None, 0.0, HINT_UNKNOWN + ": 업태 · 종목 · 품명이 없어 AI 답을 적용하지 않았습니다",
                              resolved=False)
    s = settings(config_dir)
    if float(rec.confidence or 0) < s["min_confidence"]:
        name = account_names(config_dir).get(rec.account_code, rec.account_code)
        return Recommendation(None, 0.0, HINT_LOW + f": {name}(으)로 보았지만 확신이 낮아({float(rec.confidence or 0):.1f}) "
                              "적용하지 않았습니다", resolved=False)
    rec.confidence = round(min(float(rec.confidence), s["confidence_cap"]), 3)
    return rec


def wrap(recommender: Recommender, picks: dict, *,
         config_dir: str | None = None, scope: str | None = None) -> Recommender:
    """설정이 켜져 있고 답이 있으면 Claude 답을 붙인 추천기, 아니면 그대로.
    scope: 수임처 지시가 있는 수임처 — 그 수임처 몫으로 받은 답만(다른 수임처 답은 쓰지 않는다)."""
    s = settings(config_dir)
    if not s["enabled"] or not picks:
        return recommender
    return HostPickRecommender(picks, recommender, min_confidence=s["min_confidence"],
                               confidence_cap=s["confidence_cap"], config_dir=config_dir, scope=scope)


# ── 질문지 ──

@dataclass
class QuestionSet:
    questions: dict[str, dict] = field(default_factory=dict)  # 서명 → 질문
    unresolved_rows: int = 0     # 이력·시드·기존 답으로도 못 푼 행
    asked_rows: int = 0          # 이미 물었는데 '모름'·낮은 확신이라 남은 행
    no_info_rows: int = 0        # 업태·종목·품명이 비어 물어볼 거리가 없는 행
    agent_rows: int = 0          # 결제대행사 행(되찾기 흐름으로)
    rows_of: dict[str, list] = field(default_factory=dict)   # 서명 → 그 질문에 걸린 건 키(파일#행, 이 PC 안에서만)

    @property
    def new_rows(self) -> int:
        return sum(q["rows"] for q in self.questions.values())

    def add(self, classified, picks: dict, *, config_dir: str | None = None,
            scope: str | None = None, note: str = "", names=None, file_rel: str = "") -> None:
        """scope · note: 수임처 지시가 있는 수임처 — 질문을 그 수임처 몫으로 따로 만들고 지시(note)를 붙인다.
        names: 보내는 글에서 가릴 상호(known_names) — 없으면 이 파일 행들의 거래처 · 찾은 가게 이름. 질문 id(서명)는
        가리기 전 특징으로 정해 적용(HostPickRecommender)과 같은 키가 된다 — 이름 가림은 보내는 글에만."""
        if names is None:
            names = known_names(rows=[c.source for c in classified if c.source is not None], config_dir=config_dir)
        for c in classified:
            if c.skipped or c.source is None:
                continue
            if c.판정유형 != Verdict.UNRESOLVED or c.차변계정코드 is not None:
                continue
            row = c.source
            self.unresolved_rows += 1
            feats, found = question_features(row)
            if not found and (c.is_agent or _is_agent(row.거래처, row.업태, row.종목, config_dir)):
                self.agent_rows += 1
                continue
            if not has_info(feats):
                self.no_info_rows += 1
                continue
            sig = scoped_key(pick_signature(feats, config_dir=config_dir), scope)
            if sig in picks and not _low_pick(picks[sig], config_dir):
                self.asked_rows += 1
                continue
            q = self.questions.get(sig)
            if q is None:
                q = self.questions[sig] = {"id": sig, **sent_features(feats, names), "rows": 0, **({"note": note} if note else {})}
            q["rows"] += 1
            if file_rel:
                self.rows_of.setdefault(sig, []).append(f"{file_rel}#{row.raw_index}")

    def lines(self) -> list[str]:
        return [
            f"미해소 {self.unresolved_rows}건 중",
            f"  새로 물을 것 {len(self.questions)}가지 ({self.new_rows}건)",
            f"  이미 물었지만 판단 불가·낮은 확신 {self.asked_rows}건",
            f"  업태·종목·품명이 비어 물을 거리 없음 {self.no_info_rows}건",
            f"  결제대행사 {self.agent_rows}건 (kafa-lookup 되찾기로)",
        ]


def write_questions(out_dir, questions: dict[str, dict], catalog: list[dict], *,
                    name: str = QUESTIONS, answer_file: str = ANSWERS,
                    kind: str = "kafa-questions") -> Path:
    items = sorted(questions.values(),
                   key=lambda q: (-q.get("rows", 0), q["업태"], q["종목"], q["품명"], q["유형"]))
    return _write_json(ai_dir(out_dir) / name, {
        "kind": kind, "version": 1, "created": _today(),
        "how_to_answer": HOW_TO_ANSWER, "answer_file": answer_file,
        "accounts": catalog, "questions": items,
    })


# ── 시험(정확도 기준선) ──

def build_exam(records, out_dir, *, n: int = 150, usage: dict | None = None,
               config_dir: str | None = None, rng_seed: int = 0) -> int:
    """처리된 행(정답이 있는 행)으로 시험지를 만든다. 반은 많이 나온 특징, 반은 무작위.

    records: [(거래처, 업태, 종목, 품명, 유형, 차변코드)] — VoucherStore.account_records.
    정답(exam_key.json)은 로컬에만 두고, 시험지(exam_questions.json)는 질문지와 같은 형식이다.
    반환: 문제 수.
    """
    names = account_names(config_dir)
    agg: dict[str, dict] = {}
    hide = known_names(config_dir=config_dir) | {r[0] for r in records if r[0]}   # 보내는 글에서 가릴 상호(이 PC 안에서만)
    for 거래처, 업태, 종목, 품명, 유형, code in records:
        if code not in names or _is_agent(거래처, 업태, 종목, config_dir):
            continue
        feats = make_features(업태=업태, 종목=종목, 품명=품명, 유형=유형, 거래처=거래처)
        if not has_info(feats):
            continue
        sig = pick_signature(feats, config_dir=config_dir)
        e = agg.setdefault(sig, {"feats": feats, "codes": Counter()})
        e["codes"][code] += 1
    ranked = sorted(agg, key=lambda s: (-sum(agg[s]["codes"].values()), s))
    half = n // 2
    chosen = ranked[:half]
    rest = ranked[half:]
    random.Random(rng_seed).shuffle(rest)
    chosen += rest[: n - len(chosen)]

    questions, key = {}, {}
    for sig in chosen:
        e = agg[sig]
        rows = sum(e["codes"].values())
        questions[sig] = {"id": sig, **sent_features(e["feats"], hide), "rows": rows}
        key[sig] = {"codes": {str(c): k for c, k in e["codes"].most_common()},
                    "answer": e["codes"].most_common(1)[0][0], "rows": rows}
    write_questions(out_dir, questions, account_catalog(usage, config_dir=config_dir),
                    name=EXAM_QUESTIONS, answer_file=EXAM_ANSWERS, kind="kafa-exam")
    _write_json(exam_key_path(out_dir), {"kind": "kafa-exam-key", "key": key})
    legacy = ai_dir(out_dir) / EXAM_KEY  # 예전 위치(공유 폴더 안) — 남겨 두지 않는다
    if legacy.exists():
        legacy.unlink()
    return len(questions)


@dataclass
class ExamScore:
    questions: int = 0
    answered: int = 0
    unknown: int = 0
    exact: int = 0               # 최빈 정답과 같은 코드
    same_account: int = 0        # (제)/(판) 구분만 다르고 계정은 같음
    seen: int = 0                # 이력에 있는 계정 중 하나(사람마다 갈리는 업종)
    rows: int = 0
    rows_exact: int = 0
    # 행 단위 — 그 행을 실제로 처리한 계정과 같은 행 수. 최빈 기준은 다른 계정으로 처리한
    # 수임처의 행까지 '정답'으로 세어 부풀려진다. 사무실 이력 추천(kafa-ask prior)과 같은 잣대.
    rows_hit: int = 0
    min_confidence: float = 0.5
    applied_rows: int = 0
    applied_hit: int = 0
    bands: dict = field(default_factory=dict)       # 확신 구간 → [맞음, 전체]
    band_rows: dict = field(default_factory=dict)   # 확신 구간 → [행 맞음, 행 전체]
    misses: list = field(default_factory=list)      # (특징, 답, 정답) — 비-PII
    rejected: list = field(default_factory=list)

    def rate(self, k: int) -> str:
        return f"{k / self.answered:.0%}" if self.answered else "-"

    def render(self) -> str:
        out = [
            "Claude 추천 시험 — 처리된 행(정답 있음)으로 잰 정확도",
            f"문제 {self.questions}가지 · 답함 {self.answered} · 판단 불가 {self.unknown}"
            + (f" · 받지 않음 {len(self.rejected)}" if self.rejected else ""),
            "",
            f"정답(최빈 계정과 같음)        {self.exact}/{self.answered} ({self.rate(self.exact)})",
            f"계정은 같고 (제)/(판)만 다름   {self.same_account}",
            f"이력에 있는 다른 계정(갈리는 업종) {self.seen}",
            (f"틀림                          "
             f"{self.answered - self.exact - self.same_account - self.seen}"),
            "건수 가중(최빈 기준)           "
            + (f"{self.rows_exact / self.rows:.0%} ({self.rows_exact}/{self.rows}건)"
               if self.rows else "-"),
            "",
            "확신 구간별 정답률(문제 단위, 최빈 기준):",
        ]
        for band in ("0.8 이상", "0.5~0.8", "0.5 미만"):
            ok, tot = self.bands.get(band, (0, 0))
            out.append(f"  {band:<8} {ok}/{tot}" + (f" ({ok / tot:.0%})" if tot else ""))
        out += [
            "",
            "행 단위 — 그 행을 실제로 처리한 계정과 같은 비율(수임처마다 갈린 것까지 반영,",
            "          kafa-ask prior 와 같은 잣대):",
            f"  답한 것 전체               {_frac(self.rows_hit, self.rows)}",
            (f"  적용되는 답(확신 {self.min_confidence} 이상)  "
             f"{_frac(self.applied_hit, self.applied_rows)}"),
        ]
        for band in ("0.8 이상", "0.5~0.8", "0.5 미만"):
            ok, tot = self.band_rows.get(band, (0, 0))
            out.append(f"  {band:<8} {_frac(ok, tot)}")
        if self.misses:
            out += ["", "틀린 예(업태 / 종목 / 품명 / 유형 → 답 · 정답):"]
            for f, got, want in self.misses[:20]:
                out.append(f"  {f['업태'] or '-'} / {f['종목'] or '-'} / {f['품명'] or '-'} / "
                           f"{f['유형'] or '-'} → {got} · {want}")
        return "\n".join(out) + "\n"


def _frac(a: int, b: int) -> str:
    return f"{a}/{b}건 ({a / b:.0%})" if b else "-"


def score_exam(out_dir, *, config_dir: str | None = None) -> ExamScore | None:
    d = ai_dir(out_dir)
    key_file = exam_key_path(out_dir)
    if not key_file.exists():
        key_file = d / EXAM_KEY          # 예전 위치에 만든 시험
    key = (_read_json(key_file, {}) or {}).get("key") or {}
    if not key or not (d / EXAM_ANSWERS).exists():
        return None
    questions = {q["id"]: q for q in
                 (_read_json(d / EXAM_QUESTIONS, {}).get("questions") or [])}
    names = account_names(config_dir)
    sc = ExamScore(questions=len(key), min_confidence=settings(config_dir)["min_confidence"])
    for a in _parse_answers(_read_json(d / EXAM_ANSWERS, {})):
        qid = str(a.get("id") or "").strip()
        k = key.get(qid)
        if k is None:
            sc.rejected.append((qid, "시험지에 없는 id"))
            continue
        code, err = resolve_code(a, names)
        if err:
            sc.rejected.append((qid, err))
            continue
        if code is None:
            sc.unknown += 1
            continue
        sc.answered += 1
        want = int(k["answer"])
        rows = int(k.get("rows") or 0)
        sc.rows += rows
        conf = _confidence(a.get("confidence"), 0.6)
        band = "0.8 이상" if conf >= 0.8 else ("0.5~0.8" if conf >= 0.5 else "0.5 미만")
        hit = int((k.get("codes") or {}).get(str(code), 0))   # 실제로 이 계정이었던 행
        sc.rows_hit += hit
        if conf >= sc.min_confidence:
            sc.applied_rows += rows
            sc.applied_hit += hit
        rok, rtot = sc.band_rows.get(band, (0, 0))
        sc.band_rows[band] = (rok + hit, rtot + rows)
        ok, tot = sc.bands.get(band, (0, 0))
        if code == want:
            sc.exact += 1
            sc.rows_exact += rows
            sc.bands[band] = (ok + 1, tot + 1)
            continue
        sc.bands[band] = (ok, tot + 1)
        if _core(names.get(code, "")) == _core(names.get(want, "")):
            sc.same_account += 1
        elif str(code) in (k.get("codes") or {}):
            sc.seen += 1
        else:
            q = questions.get(qid) or {}
            sc.misses.append(({f: q.get(f, "") for f in FEATURE_KEYS},
                              names.get(code, str(code)), names.get(want, str(want))))
    (d / EXAM_REPORT).write_text(sc.render(), encoding="utf-8")
    return sc
