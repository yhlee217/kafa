"""업무 비서 — 홈 오른쪽 칸에서 말로 묻고 시키는 AI. 이 PC 의 **Claude Code CLI**(구독 로그인)가 답한다 — API 키 · 요금 없음
(2026-12-16 사용자 결정). 화면에는 모델 이름을 쓰지 않는다.

구조: 화면 → 이 모듈이 `claude -p` 를 띄운다(도구는 웹 검색 · 웹 읽기와 kafa 전용 MCP 서버 kafa/assistant_mcp.py 만,
허락 묻기 없이 정한 것만 — dontAsk). MCP 서버가 일정 · 집계를 이 PC 에서 계산하고, 바꾸는 일은 제안 파일로 남긴다.

할 수 있는 일:
- 사무실 일정 · 자동 실행 예약 보기 / 넣기 · 옮기기 · 지우기(kafa/schedule.py). 바꾸는 일은 **제안만** 만들고,
  담당자가 화면에서 '넣기 · 예약하기'를 눌러야 적용된다(대화가 잘못 알아들어도 저절로 바뀌지 않게).
- 우리 자료 집계(처리 이력 · 이번 달 진행) — 이 PC 에서 계산해 숫자만 준다. 거래처 이름 · 사업자번호 · 카드번호는 주지 않는다.
- 세무 · 세법 질문 — 허용한 공식 사이트(국가법령정보센터 · 국세청)만 웹 검색해 출처와 함께 답한다. 답은 참고용.

보안 제0원칙: 밖으로 보내는 글은 모두 이 모듈을 거친다.
- 수임처 이름은 '수임처N' 으로 바꿔 보내고, 돌아온 글 · 도구 값에서 다시 이름으로 돌린다(이 PC 안에서만 짝을 안다).
- 거래처 이름(처리 이력에 있는 것)은 (상호)로, 번호 덩어리(사업자번호 · 카드번호 · 전화)는 # 로 가린다.
- 대화 기록은 이 PC 의 메모리에만(창을 다시 열면 새 대화). 저장하지 않는다.
설정: config/rules.yaml assistant (CLI 경로 · 모델 · effort · 기다리는 시간 · 웹 검색 허용 사이트).
"""
from __future__ import annotations

import functools
import json
import re
import threading
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

TOKEN = "수임처"
_TOKEN_RE = re.compile(TOKEN + r"(\d+)(?!\d)")
# 날짜 · 시각은 가리지 않는다 — 2026-12-18 · 2026.12.18 · 2026/12/18(영수증 · 글자 읽기는 점) · 시각(14:23 · 14:23:05)
_ID_RE = re.compile(r"(?<![0-9A-Za-z])[er][0-9a-f]{8}(?![0-9A-Za-z])")
_DATE_RE = re.compile(r"(?<![\d./-])(?:19|20)\d{2}([-./])(?:0?[1-9]|1[0-2])(?:\1(?:0?[1-9]|[12]\d|3[01]))?\.?"
                      r"(?:[ T]+(?:[01]?\d|2[0-3]):[0-5]\d(?::[0-5]\d)?)?(?![\d/-])")
HISTORY_KEEP = 20                 # 다음 질문에 함께 보내는 앞 대화(글만) 수


class AssistantError(ValueError):
    """화면에 그대로 보여 줄 말."""


def settings(config_dir: str | None = None) -> dict:
    from kafa.config_loader import load_rules
    cfg = load_rules(config_dir).get("assistant") or {}
    web = cfg.get("web_search") or {}
    return {"enabled": bool(cfg.get("enabled", True)), "cli": str(cfg.get("cli") or ""),
            "model": str(cfg.get("model") or ""), "effort": str(cfg.get("effort") or ""),
            "timeout": int(cfg.get("timeout", 240)),
            "proposal_minutes": int(cfg.get("proposal_minutes", 30)),
            "note_repeat_seconds": float(cfg.get("note_repeat_seconds", 5)),
            "office_rules": [str(x) for x in (cfg.get("office_rules") or []) if str(x).strip()],
            "web": bool(web.get("enabled", True)),
            "domains": [str(d) for d in (web.get("allowed_domains") or ["law.go.kr", "nts.go.kr"])]}


# ── 이름 가리기 ──

# 두 글자 이름 뒤에 붙어도 이름으로 보는 조사 · 어미(겹쳐도 — '가나에서는' · '가나한테는요'), 그 뒤는 낱말이 끝나야.
# '가나안'처럼 다른 글자가 이어지면 낱말 속이라 그대로(검토 후속 — 목록에 없는 · 겹친 조사로 이름이 나갔다)
_PARTICLE = (r"(?:에게서|한테서|으로서|으로써|에서|에게|한테|께서|까지|부터|처럼|보다|마다|이다|이요|으로|이랑|하고|이나|이며|"
             r"은|는|이|가|을|를|에|의|도|와|과|랑|로|만|께|네|님|요|서|야|고|나|며)")
_CORP = ("주식회사", "주식회사 ", "(주)", "㈜", "(유)", "유한회사", "유한회사 ")


def _two_re(v: str) -> str:
    return rf"(?<![가-힣]){re.escape(v)}(?=$|[^가-힣]|(?:{_PARTICLE})+(?![가-힣]))"


def _spaced(v: str) -> str:
    """네 글자 이상 이름은 한 군데 띄어 써도 맞춘다('다온 인쇄' · '서울세무 상사') — 띄어 쓴 이름이 그대로 나갔다(써 보기 점검).
    세 글자 이하는 그대로만 — 보통 문장('더 좋은' · '우리 집' · '이 수')이 수임처로 가려지지 않게(검토 후속)."""
    chars = [c for c in v if not c.isspace()]
    if len(chars) < 4:
        return re.escape("".join(chars))
    whole = "".join(chars)
    alts = [re.escape(whole)] + [re.escape(whole[:i]) + r"\s+" + re.escape(whole[i:]) for i in range(2, len(whole) - 1)]
    return "(?:" + "|".join(alts) + ")"


@functools.lru_cache(maxsize=16384)
def _pat(v: str, boundary: bool):
    """가릴 말 하나의 정규식(한 번만 만든다 — 수임처가 수백 곳이면 글마다 다시 만들어 되묻기가 수십 초 걸렸다, 검토 후속)."""
    body = _spaced(v)
    if boundary:
        return re.compile(rf"(?<![가-힣]){body}(?=$|[^가-힣]|(?:{_PARTICLE})+(?![가-힣]))")
    return re.compile(body)


def _spans(t: str, pairs, *, word_end: bool = False, keep=()) -> list[tuple[int, int, str]]:
    """가릴 말이 있는 자리(긴 말부터, 겹치면 먼저 잡은 것) → [(시작, 끝, 바꿀 것)]. 두 글자는 낱말 속이 아닐 때만(뒤 조사는 됨).
    word_end: 낱말 끝에서만. keep: 담당자가 '수임처 아님'이라고 한 낱말 — 그 안은 가리지 않는다."""
    taken: list[tuple[int, int, str]] = []
    held = [(m.start(), m.end()) for w in keep if w for m in re.finditer(re.escape(w), t)]
    for v, tok in pairs:
        for m in _pat(v, len(v) == 2 or word_end).finditer(t):
            if any(a < m.end() and m.start() < b for a, b in held):
                continue
            if not any(a < m.end() and m.start() < b for a, b, _ in taken):
                taken.append((m.start(), m.end(), tok))
    return sorted(taken)


def _apply(t: str, spans) -> str:
    out, i = [], 0
    for a, b, tok in spans:
        out.append(t[i:a] + tok)
        i = b
    return "".join(out) + t[i:]


_JOSA = {"은": ("은", "는"), "는": ("은", "는"), "이": ("이", "가"), "가": ("이", "가"), "을": ("을", "를"), "를": ("을", "를"),
         "과": ("과", "와"), "와": ("과", "와"), "으로": ("으로", "로"), "로": ("으로", "로"), "이랑": ("이랑", "랑"), "랑": ("이랑", "랑"),
         "이나": ("이나", "나"), "나": ("이나", "나")}
# 수임처N + 바로 뒤 조사(뒤가 낱말로 이어지면 조사가 아니다 — '수임처1이번'은 그대로)
_BACK_RE = re.compile("(" + TOKEN + r"\d+)(?!\d)(으로|이랑|이나|은|는|이|가|을|를|과|와|로|랑|나)?"
                      r"(?(2)(?=(?:는|도|의|요|만|부터|까지|라도)?(?![가-힣])))")   # '로는 · 과의 · 은요'처럼 겹친 조사도(검토 후속)


def _josa(name: str, particle: str) -> str:
    """이름 끝 글자의 받침에 맞춘 조사('으로'는 ㄹ 받침이면 '로')."""
    if particle not in _JOSA:
        return particle
    ch = (name or " ")[-1]
    if not ("가" <= ch <= "힣"):
        return particle
    jong = (ord(ch) - 0xAC00) % 28
    with_batchim, without = _JOSA[particle]
    if with_batchim == "으로":
        return "로" if jong in (0, 8) else "으로"
    return with_batchim if jong else without


class Names:
    """수임처 이름 ↔ '수임처N'. 번호는 대화 동안 고정한다(fixed — 대화의 번호표, 새 대화에서만 다시 매김). 처음 보는 수임처는 다음 번호.
    번호표에 있는 옛 이름(이름을 바꾸거나 합쳐 없어진 것 — 앞 대화 글에 남아 있다), 기억한 별칭(aliases — 담당자가 칩에서 '기억'을
    누른 말), 이 대화에서 쓴 별칭 · 옛 이름(extra — 지금은 없어도 앞 대화 글에 남은 말)도 그 번호로 가린다(설계 3장 3번)."""

    def __init__(self, clients=(), vendors=(), fixed: dict | None = None, aliases: dict | None = None,
                 extra: dict | None = None, keep=()):
        self.clients = sorted({str(c).strip() for c in clients if str(c or "").strip()})
        fixed = {str(k): str(v) for k, v in (fixed or {}).items() if str(k).strip() and _TOKEN_RE.fullmatch(str(v))}
        self.to_token: dict[str, str] = {}
        used: set[str] = set()
        for c in self.clients:                          # 번호표의 번호 — 한 번호는 한 곳만(겹치면 뒤의 것은 새 번호)
            t = fixed.get(c)
            if t and t not in used:
                self.to_token[c] = t
                used.add(t)
        n = max((int(t[len(TOKEN):]) for t in list(fixed.values()) + list((extra or {}).values())
                 if _TOKEN_RE.fullmatch(str(t))), default=0)
        for c in self.clients:
            if c not in self.to_token:
                n += 1
                self.to_token[c] = f"{TOKEN}{n}"
        self.to_name = {t: c for c, t in self.to_token.items()}
        self.old = {k: v for k, v in fixed.items() if k not in self.to_token}            # 옛 이름 → 번호(가리기만)
        for k, t in self.old.items():
            self.to_name.setdefault(t, k)
        self.aliases = {str(a).strip(): str(c) for a, c in (aliases or {}).items()
                        if str(a or "").strip() and str(c) in self.to_token}
        self.extra = {str(k): str(v) for k, v in (extra or {}).items()
                      if str(k).strip() and _TOKEN_RE.fullmatch(str(v)) and str(k) not in self.to_token}
        self.vendors = {str(v).strip() for v in vendors if str(v or "").strip()} - set(self.clients) - set(self.old)
        # '수임처 아님'이라고 한 낱말(기억한 것 · 이번 질문의 칩) — 별칭이 그 안에 있어도 가리지 않는다. 수임처 이름 그대로는 받지 않는다
        names = set(self.clients) | set(self.old)
        self.keep = {str(w) for w in keep if str(w or "").strip() and str(w) not in names}

    def _client_pairs(self) -> list[tuple[str, str]]:
        """수임처 이름 → 번호(긴 것부터) — 지금 이름 · 법인 표기 뗀 이름(두 글자면 '주식회사가나' 같은 꼴도) · 옛 이름."""
        from kafa.security import name_core
        pairs: dict[str, str] = {}
        for c, tok in list(self.to_token.items()) + list(self.old.items()):
            for v in {c, name_core(c)}:
                if len(v) >= 2:
                    pairs.setdefault(v, tok)
                if len(v) == 2:
                    for corp in _CORP:
                        pairs.setdefault(corp + v, tok)
                        pairs.setdefault(v + corp.strip(), tok)
        return sorted(pairs.items(), key=lambda p: len(p[0]), reverse=True)

    def _alias_pairs(self) -> list[tuple[str, str]]:
        pairs = {a: self.to_token[c] for a, c in self.aliases.items() if len(a) >= 2}
        for k, t in self.extra.items():
            if len(k) >= 2:
                pairs.setdefault(k, t)
        return sorted(pairs.items(), key=lambda p: len(p[0]), reverse=True)

    def mask_pairs(self) -> list[tuple[str, str]]:
        return sorted(self._client_pairs() + self._alias_pairs(), key=lambda p: len(p[0]), reverse=True)

    def names_only(self, text) -> str:
        """이름만 가린다(번호 덩어리는 그대로) — 수임처 이름 → 번호, 거래처 → (상호), 그다음 별칭(거래처 이름 속 별칭을 깨지 않게)."""
        from kafa.security import mask_names
        t = _apply(str(text or ""), _spans(str(text or ""), self._client_pairs()))
        t = mask_names(t, self.vendors)
        # 별칭 · 옛 이름은 어디서든 가린다(뒤에 '측 · 건 · 꺼'가 붙어도 — 낱말 끝만 가리면 그대로 나갔다, 검토 후속).
        # 다른 가게 이름 속('가나상회' ⊃ '가나상')은 보내기 전 칩이 묻고, '수임처 아님'이면 keep 으로 그 낱말만 그대로
        return _apply(t, _spans(t, self._alias_pairs(), keep=self.keep))

    def out(self, text) -> str:
        """밖으로 — 수임처 이름 → 수임처N, 거래처 이름 → (상호), 번호 덩어리 → #."""
        from kafa.security import mask_numbers
        t = self.names_only(text)
        # 날짜(2026-12-18 · 2026-12) · 시각(10:00)은 번호가 아니다 — 가리지 않게 잠시 빼 두었다가 되돌린다
        keep: list[str] = []

        def hold(m):
            keep.append(m.group(0))
            return f"\x00{len(keep) - 1}\x00"
        t = _DATE_RE.sub(hold, t)
        t = _ID_RE.sub(hold, t)          # 일정 · 예약 id(e/r + 16진 8자리) — 숫자가 이어져도 가리지 않는다(가리면 비서가 그 일정을 가리킬 수 없다)
        t = mask_numbers(t)
        return re.sub(r"\x00(\d+)\x00", lambda m: keep[int(m.group(1))], t)

    def back(self, text) -> str:
        """안으로 — 수임처N → 이름(모르는 번호는 그대로). 바로 뒤 조사는 이름의 받침에 맞춘다 — AI 는 '수임처1은'처럼 숫자에 맞춰
        써서 '가나상사은 · 가나상사과'가 나왔다(써 보기 점검)."""
        def one(m):
            name = self.to_name.get(m.group(1))
            if name is None:
                return m.group(0)
            return name + _josa(name, m.group(2) or "")
        return _BACK_RE.sub(one, str(text or ""))

    def back_value(self, v):
        if isinstance(v, str):
            return self.back(v)
        if isinstance(v, list):
            return [self.back_value(x) for x in v]
        if isinstance(v, dict):
            return {k: self.back_value(x) for k, x in v.items()}
        return v

    def out_value(self, v):
        if isinstance(v, str):
            return self.out(v)
        if isinstance(v, list):
            return [self.out_value(x) for x in v]
        if isinstance(v, dict):
            return {k: self.out_value(x) for k, x in v.items()}
        return v


# ── 별칭(담당자가 칩에서 '기억'을 누른 말 → 수임처) — ~/.kafa/assistant_aliases.yaml(이 PC, 레포 밖) ──

def aliases_path():
    from kafa.config_loader import local_clients_path
    return local_clients_path().with_name("assistant_aliases.yaml")


def load_aliases() -> dict[str, str]:
    import yaml
    try:
        data = yaml.safe_load(aliases_path().read_text(encoding="utf-8")) or {}
    except (OSError, ValueError, yaml.YAMLError):
        return {}
    return {str(k): str(v) for k, v in (data.get("aliases") or {}).items() if str(k).strip() and str(v).strip()}


def _save_aliases(data: dict[str, str]) -> None:
    _write_alias_file({"aliases": dict(sorted(data.items())), "not_clients": sorted(load_not_clients())})


def _write_alias_file(data: dict) -> None:
    import os

    import yaml
    p = aliases_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("# 업무 비서 — 담당자가 수임처를 부르는 말(aliases — 칩에서 '기억'을 누른 것)과 수임처가 아닌 말(not_clients).\n"
                 "# 이 PC 에만 둔다. 별칭은 보낼 때 그 수임처 번호로 가린다.\n"
                 + yaml.safe_dump({"aliases": dict(data["aliases"] or {}) if "aliases" in data else load_aliases(),
                                   "not_clients": list(data.get("not_clients") or [])},
                                  allow_unicode=True), encoding="utf-8")
    try:
        os.chmod(p, 0o600)
    except OSError:
        pass


def save_alias(alias: str, client: str) -> dict[str, str]:
    a = " ".join(str(alias or "").split())
    if not (2 <= len(a) <= 20) or _TOKEN_RE.search(a):
        raise AssistantError("기억할 말은 2~20자로(수임처N 꼴은 안 됩니다)")
    data = load_aliases()
    data[a] = str(client)
    _save_aliases(data)
    return data


def load_not_clients() -> set[str]:
    """칩에서 '수임처 아님' + '기억'을 누른 말 — 다음부터 묻지 않는다."""
    import yaml
    try:
        data = yaml.safe_load(aliases_path().read_text(encoding="utf-8")) or {}
    except (OSError, ValueError, yaml.YAMLError):
        return set()
    return {str(x) for x in data.get("not_clients") or [] if str(x).strip()}


def save_not_client(word: str) -> None:
    import yaml
    w = " ".join(str(word or "").split())
    if not (2 <= len(w) <= 20):
        raise AssistantError("기억할 말은 2~20자로")
    p = aliases_path()
    try:
        data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    except (OSError, ValueError, yaml.YAMLError):
        data = {}
    data["not_clients"] = sorted(set(data.get("not_clients") or []) | {w})
    _write_alias_file(data)


def remove_alias(word: str) -> None:
    """기억한 말 하나를 지운다(별칭이든 '수임처 아님'이든) — 관리 › 설정 › 업무 비서가 기억한 이름."""
    w = str(word or "")
    data = load_aliases()
    nots = load_not_clients()
    data.pop(w, None)
    nots.discard(w)
    _write_alias_file({"aliases": data, "not_clients": sorted(nots)})


def follow_client_change(old: str, new: str = "") -> None:
    """수임처 이름 바꾸기 · 합치기(new) · 삭제(new 없음)를 별칭이 따라간다."""
    data = load_aliases()
    changed = {k: (new if v == old else v) for k, v in data.items() if v != old or new}
    if changed != data:
        _save_aliases(changed)


_STOP = {"수임처", "거래처", "처리", "처리하기", "전표", "전표검토", "업로드", "업로드본", "위하고", "계정", "계정과목", "일정", "예약",
         "자료", "파일", "이번", "지난", "다음", "모두", "전부", "오늘", "내일", "어제", "이번달", "지난달", "부가세", "신고", "급여",
         "대행사", "조회", "휴지통", "카드", "개인카드", "법인카드", "사업자", "대표", "대표님", "사장님", "본점", "지점", "상사", "식당",
         # 두 글자 줄임을 물을 때 흔한 낱말은 빼고(수임처 이름 앞부분과 겹쳐도) — 그래도 겹치면 칩의 '수임처 아님 + 기억'
         "하나", "나라", "우리", "그거", "이거", "저거", "지금", "먼저", "다시", "정리", "확인", "계산", "세금", "은행", "통장", "미팅",
         "방문", "전화", "회의", "매출", "매입", "비용", "경비", "식대", "급여", "월급", "보험", "세무", "회계", "상황", "어때", "얼마"}


def _lev1(a: str, b: str) -> bool:
    """한 글자만 다른가(바뀜 · 빠짐 · 더함)."""
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b)) == 1
    short, long_ = (a, b) if len(a) < len(b) else (b, a)
    return any(long_[:i] + long_[i + 1:] == short for i in range(len(long_)))


def mentions(text: str, names: "Names", *, stop=()) -> list[dict]:
    """보내기 전에 되물을 이름 — 가리지 못하는 말인데(names.names_only 가 그대로 두는 말) 수임처를 가리키는 듯한 것:
    여러 곳에 걸치는 줄임말(세 글자 이상) · 한 글자 틀림(세 글자 이상). 뒤의 조사는 겹쳐도 떼고 본다.
    → [{word, start, end, options: [수임처 …]}] (이 PC 에서만 — AI 를 부르지 않는다, 설계 3장 3번)."""
    from kafa.security import name_core
    text = str(text or "")
    cores = {c: name_core(c).replace(" ", "") for c in names.clients}
    stop = _STOP | set(stop or ())
    out = []
    # 글 전체에서 가려지는 자리(띄어 쓴 이름 '다온 인쇄'처럼 낱말 둘에 걸친 것도) — 그 안의 낱말은 묻지 않는다
    covered = _spans(text, names._client_pairs())
    alias_at = _spans(text, names._alias_pairs(), keep=names.keep)
    for m in re.finditer(r"[가-힣A-Za-z0-9&]+", text):
        word = m.group(0)
        if any(a < m.end() and m.start() < b for a, b, _ in covered):
            continue
        # 별칭이 낱말 속에 들어 있는데 뒤에 조사가 아닌 글자가 붙음('가나상회') — 그 가게인지 되묻는다(가리는 것은 그대로)
        inner = [(a, b, tok) for a, b, tok in alias_at if m.start() <= a and b <= m.end()]
        if inner and word not in stop and word not in names.keep:
            a, b, tok = inner[0]
            rest = text[b:m.end()]
            if a > m.start() or (rest and not re.fullmatch(rf"(?:{_PARTICLE})+", rest)):
                # 묻는 말 · 기억할 말은 뒤 조사를 뗀 낱말('가나상회에서' → '가나상회') — 조사째 기억해 같은 가게를 또 물었다(두 번째 써 보기)
                # 별칭 끝 이후 + 뒤가 조사뿐인 자리 — 긴 조사(에서 · 에게 …)로 시작하는 자리를 먼저('가나상회'+'에서', '다온인치과'+'에서')
                lo = max(2, b - m.start())
                cuts = [i for i in range(lo, len(word)) if re.fullmatch(rf"(?:{_PARTICLE})+", word[i:])]
                cuts.sort(key=lambda i: (-len(re.match(_PARTICLE, word[i:]).group(0)), -i))
                core = word[:cuts[0]] if cuts else word
                c = names.to_name.get(tok)
                if c in names.to_token and core not in names.keep and core not in stop:
                    out.append({"word": core, "start": m.start(), "end": m.start() + len(core), "options": [c], "alias": True})
            continue
        if _TOKEN_RE.fullmatch(word) or names.names_only(word) != word:      # 번호이거나 이미 가려지는 말
            continue
        # 낱말 그대로 먼저, 그다음 뒤의 조사(겹쳐도)를 뗀 앞부분 — 긴 것부터('가나상서'의 '서'를 조사로 떼어 '가나상'을 묻지 않게)
        bases = [word] + [word[:i] for i in range(len(word) - 1, 1, -1) if re.fullmatch(rf"(?:{_PARTICLE})+", word[i:])]
        for base in bases:
            if base in names.keep:                       # '수임처 아님'으로 기억한 말 — 거기서 멈춘다(더 짧은 조각은 그 말의 일부, 더 긴 말은 위에서 이미 봄)
                break
            if len(base) < 2 or base in stop:
                continue
            if len(base) == 2:                       # 앞 두 글자만 쓴 줄임('다온 자료' · '가나 미팅') — 이름 앞부분과 같을 때만
                opts = [c for c, core in cores.items() if len(core) >= 3 and core.startswith(base)]
            else:
                opts = [c for c, core in cores.items()
                        if base != core and ((base in core) or (len(core) >= 3 and _lev1(base, core)))]
            if opts:
                if len(opts) <= 8:
                    out.append({"word": base, "start": m.start(), "end": m.start() + len(base), "options": opts})
                break
    return out


# ── 도구 ──

def _obj(props: dict, required=()) -> dict:
    return {"type": "object", "properties": props, "required": list(required), "additionalProperties": False}


_S = {"type": "string"}
TOOLS = [
    {"name": "list_schedule",
     "description": "사무실 일정, 자동 실행 예약, 신고 · 납부 기한을 본다. 날짜 범위를 주지 않으면 오늘부터 60일. "
                    "일정을 옮기거나 지우기 전에 이것으로 id 를 찾는다.",
     "input_schema": _obj({"from": {**_S, "description": "YYYY-MM-DD"}, "to": {**_S, "description": "YYYY-MM-DD"}})},
    {"name": "office_status",
     "description": "그 달(YYYY-MM, 없으면 지금 처리 차례인 달) 수임처별 진행 단계와 건수 — 자료 받음 · 전표 검토 · 업로드본 · 위하고 올림. "
                    "다음 부가세 신고에 덜 끝난 수임처 수도.",
     "input_schema": _obj({"period": {**_S, "description": "YYYY-MM"}})},
    {"name": "voucher_stats",
     "description": "처리 이력(이 PC 의 전표 기록) 집계 — 건수와 합계 금액. group_by 로 수임처 · 달 · 계정 · 유형별. "
                    "client · period 로 좁힌다. 거래처 이름 · 사업자번호는 주지 않는다.",
     "input_schema": _obj({"client": _S, "period": {**_S, "description": "YYYY-MM 또는 YYYY"},
                           "group_by": {"type": "string", "enum": ["client", "period", "account", "type"]}},
                          ["group_by"])},
    {"name": "propose_add_event",
     "description": "사무실 일정 넣기를 제안한다(담당자가 화면에서 '넣기'를 눌러야 들어간다).",
     "input_schema": _obj({"date": {**_S, "description": "YYYY-MM-DD"}, "time": {**_S, "description": "HH:MM, 없으면 빈 글"},
                           "title": _S, "client": {**_S, "description": "관련 수임처, 없으면 빈 글"}, "memo": _S},
                          ["date", "title"])},
    {"name": "propose_move_event",
     "description": "일정 옮기기를 제안한다. id 는 list_schedule 에서.",
     "input_schema": _obj({"id": _S, "date": {**_S, "description": "YYYY-MM-DD"}, "time": {**_S, "description": "HH:MM"}},
                          ["id", "date"])},
    {"name": "propose_cancel_event",
     "description": "일정 지우기를 제안한다. id 는 list_schedule 에서.",
     "input_schema": _obj({"id": _S}, ["id"])},
    {"name": "propose_add_run",
     "description": "자동 실행 예약을 제안한다. kind: prepare(처리하기 — 받은 자료를 분류해 전표 검토를 만든다, 사람 없이 돈다) · "
                    "collect(위하고 자동 받기 — 위하고 창을 열고 로그인은 사람이 한다). repeat: monthly(매달 day 일) · once(date 하루). "
                    "clients 가 비면 모든 수임처. 프로그램이 켜져 있어야 돈다.",
     "input_schema": _obj({"kind": {"type": "string", "enum": ["prepare", "collect"]},
                           "repeat": {"type": "string", "enum": ["monthly", "once"]},
                           "day": {"type": "integer"}, "date": {**_S, "description": "YYYY-MM-DD (once)"},
                           "time": {**_S, "description": "HH:MM"},
                           "clients": {"type": "array", "items": _S},
                           "parts": {"type": "array", "items": {"type": "string", "enum": ["cards", "basics"]}}},
                          ["kind", "repeat", "time"])},
    {"name": "propose_cancel_run",
     "description": "자동 실행 예약 지우기를 제안한다. id 는 list_schedule 에서.",
     "input_schema": _obj({"id": _S}, ["id"])},
    {"name": "look",
     "description": "kafa 의 지금 상태를 본다(이 PC 에서 센 건수 · 낱말만 — 거래처 이름 · 번호 · 파일 이름은 주지 않는다). "
                    "what: status(그 달 수임처별 진행) · client(수임처 하나의 속성과 건수 — client 필요) · files(넣고 아직 처리하지 않은 파일 수) · "
                    "review(전표 검토 — 수임처별 남은 건 · 계정 없음 · 고칠 곳 · 대행사 건) · uploads(만든 업로드본 — 수임처 · 달 · 위하고 올림 표시) · "
                    "accounts(계정과목 찾기 — q 에 이름 일부나 코드, client 를 주면 그 수임처 계정표) · pg(대행사 조회 — 대행사별 남은 건수 · 금액 합) · "
                    "trash(휴지통 — 종류별 건수와 되살릴 수 있는 것 휴지N · 종류 · 수임처 · 지운 때).",
     "input_schema": _obj({"what": {"type": "string", "enum": ["status", "client", "files", "review", "uploads", "accounts", "pg", "trash"]},
                           "client": _S, "period": {**_S, "description": "YYYY-MM"}, "q": {**_S, "description": "accounts: 계정 이름 일부 또는 코드"}},
                          ["what"])},
    {"name": "propose_open",
     "description": "kafa 화면 열기를 제안한다(담당자가 '열기'를 누르면 그 화면으로 간다 — 화면을 저절로 옮기지 않는다). "
                    "screen: home(홈) · work(수임처 작업 — client 필요) · intake(자료 넣기) · review(전표 검토 — client 를 주면 그 수임처) · "
                    "pg(대행사 조회) · uploads(업로드본) · compare(대조표 — client) · clients(수임처 관리) · client(수임처 상세 — client 필요) · "
                    "settings(설정) · trash(휴지통) · ai(설정의 AI 칸 — AI 키 · 자동 묻기) · assistant_settings(설정의 업무 비서 — 기억한 이름) · "
                    "payroll(수임처 상세 › 급여 맞추기 — client 필요, 4대보험 고지 넣기). review 는 period(YYYY-MM)를 주면 그 달로 연다. 처리하기 · 업로드본 만들기 같은 일은 아직 비서가 하지 않는다 — 그 화면을 열어 주고 단추를 알려 준다.",
     "input_schema": _obj({"screen": {"type": "string", "enum": ["home", "work", "intake", "review", "pg", "uploads", "compare",
                                                                 "clients", "client", "settings", "trash", "ai", "assistant_settings", "payroll"]},
                           "client": {**_S, "description": "수임처(수임처N), 없으면 빈 글"},
                           "period": {"type": "string", "pattern": "^([0-9]{4}-[0-9]{2})?$", "description": "review · pg 를 그 달로(YYYY-MM)"}}, ["screen"])},
]
from kafa import assistant_tasks as _tasks  # noqa: E402 — 2단계 가벼운 제안(계정 · 자료요청서 · 휴지통 · 4대보험 · 예약 · 키)
TOOLS += list(_tasks.TOOLS)
TASK_TOOLS = {t["name"] for t in _tasks.TOOLS}
CHANGE_TOOLS = {t["name"] for t in TOOLS if t["name"].startswith("propose_")}


def tools_for(config_dir: str | None = None) -> list[dict]:
    """AI 에게 보일 도구 — 설정(config/assistant_actions.yaml)에서 끈 일은 뺀다."""
    from kafa.assistant_ops import enabled
    return [t for t in TOOLS if t["name"] not in CHANGE_TOOLS or enabled(t["name"], config_dir)]


from kafa.assistant_ops import HUMAN_ONLY as HUMAN_ONLY_TEXT  # noqa: E402 — 사람만 하는 일(프롬프트에 그대로)


def system_prompt(today: date, office: str = "", *, web: bool = True, domains=("law.go.kr", "nts.go.kr"), rules=()) -> str:
    week = "월화수목금토일"[today.weekday()]
    return (
        f"당신은 한국 세무사 사무실{f'({office})' if office else ''}의 업무 비서다. 오늘은 {today.isoformat()}({week}). "
        "담당자는 나이가 있는 세무사라 짧고 쉬운 한국어 존댓말로 답한다. 표나 긴 목록 대신 몇 줄로.\n"
        "할 수 있는 일:\n"
        "1. 사무실 일정 · 자동 실행 예약을 보고, 넣기 · 옮기기 · 지우기를 제안한다. 바꾸는 일은 반드시 propose_ 도구로 "
        "제안만 만든다 — 담당자가 화면의 단추로 확정한다. '넣었습니다'가 아니라 '넣을까요?'로 말한다. "
        "날짜가 모호하면(다음 주 화요일 등) 오늘 기준으로 계산해 날짜를 분명히 적는다.\n"
        "2. 우리 자료 질문 — office_status · voucher_stats · look 으로 이 PC 에서 센 숫자를 그대로 쓴다. 숫자를 지어내지 않는다. "
        "화면을 보여 주는 게 나으면 propose_open 으로 '열기' 카드를 띄운다(담당자가 눌러야 옮긴다). "
        "가벼운 일은 카드로 제안할 수 있다 — 계정 넣기 · 지우기(propose_account_add · remove), 자료요청서(propose_request_sheet), "
        "휴지통 되살리기(propose_trash_restore — look trash 의 휴지N), 4대보험 전표 엑셀(propose_payroll_entries), "
        "예약 지금 하기(propose_run_now), AI 키 시험(propose_key_test). 화면에서 하는 일도 카드로 — 처리하기(propose_prepare), "
        "AI 자동 묻기(propose_ai_ask), 기초정보 수집 창(propose_basics), 위하고 표 읽기(propose_grid_read), "
        "업로드본 만들기 확인 창(propose_finish). 화면에서 한 일의 결과는 '화면:' 줄로 대화에 남는다 — 그 숫자를 그대로 쓴다. "
        "가린 값(# · (상호))은 카드에 쓸 수 없다. 삭제 · 위하고 올리기 같은 일은 비서가 하지 않는다 — 그 화면을 열어 주고 어느 단추인지 알려 준다. "
        "'했습니다'라고 말하지 않는다. 사람만 하는 일: " + " · ".join(HUMAN_ONLY_TEXT) + ".\n"
        + ("3. 세무 · 세법 질문 — WebSearch 는 allowed_domains 를 " + json.dumps(list(domains)) + " 로만 주고 찾는다"
           "(국가법령정보센터 · 국세청). 찾은 근거 조문 · 해석을 들어 답하고, 답 맨 끝에 '출처: 제목 URL' 을 한 줄에 하나씩 적는다. "
           if web else "3. 세무 · 세법 질문 — 아는 범위에서 근거 조문을 들어 답한다. ")
        + "확실하지 않으면 그렇다고 말한다. 세법 답의 끝에는 '참고용입니다 — 최종 판단은 직접 해 주세요'를 붙인다.\n"
        "그 밖의 일(파일 읽기 · 명령 실행 · 다른 사이트)은 하지 않는다. 마크다운 표 · 굵은 글씨 없이 평범한 글로 쓴다.\n"
        "답하는 법(2026-12-21 써 보기 점검):\n"
        "- 한 번에 여러 가지를 물으면 1. 2. 3. 번호를 매겨 빠짐없이 하나씩 답한다. 세무 질문을 건너뛰고 단추만 내놓지 않는다 — 단추는 답 끝에 덧붙인다.\n"
        "- 다음 할 일이 분명하면 '띄워 드릴까요?'라고 되묻지 말고 그 단추를 바로 띄운다(누르기 전에는 아무것도 바뀌지 않는다). "
        "여러 곳이면 곳마다 띄운다. 단추만 내놓지 말고, 물은 것(상황 · 숫자 · 순서)에 먼저 글로 답한 뒤 단추를 덧붙인다.\n"
        "- 화면에서는 제안을 '아래 단추'라고 부른다('카드'는 신용카드와 헷갈린다). 단추 이름은 도구가 돌려준 button 글자 그대로 쓴다. "
        "파일 이름은 아래 카드의 '받은 파일:' 줄에 보인다(파일 이름은 보안상 비서에게 오지 않는다 — '아래 카드의 받은 파일 줄에 있습니다'라고 말한다). "
        "수임처는 카드 제목 줄에 보인다. 묻지 않은 '맞는지 봐 주세요'는 붙이지 않는다. "
        "숫자는 도구가 준 그대로 단정해 말한다 — '~로 보입니다'처럼 짐작하거나, 앞 답과 숫자가 달라졌다고 사과하지 않는다(지금 숫자를 말하면 된다). "
        "처리 전 파일은 '아직 읽어 보지 않음'이라고 하고, 그 수가 늘었으면 '새로 N개 들어옴'이라고 한다. "
        "대행사 건: 카드가 등록되지 않았으면(cards_registered 0) 먼저 '수임처 카드 등록'을 말하고, 보안문자는 captcha_sites 에 든 대행사에만 말한다. "
        "look client 의 review.pg 는 대행사 건 전부(직접 찾을 건 포함)다 — 화면 '대행사 조회 N건'과 다르니, 그 숫자를 말할 때는 look pg 로 나눠 말한다. "
        "예약 카드에는 '켜져 있어야 돌아갑니다'가 이미 적혀 있다 — 답에서 되풀이하지 않는다. "
        "날짜는 '1월 25일(월)'처럼 쓰고 해가 올해와 다르면 '2027년 1월 25일(월)'처럼 해를 붙인다. 기간은 괄호를 겹치지 말고 '12월 21일(월)부터 27일(일)까지'로 쓴다. "
        "화면 열기 카드가 달을 실어 열면 '볼 달에서 고르세요'는 덧붙이지 않는다. 남은 건은 '계정 없음 N · 추천 검토 M'처럼 화면 칩 이름 그대로 나눠 말한다. "
        "세법 답의 출처는 같은 곳을 두 번 적지 않고, 확인하지 못한 부분은 본문 곳곳이 아니라 끝에 한 줄로 모은다. "
        "기초정보 카드는 질문 끝 '화면 상태'에 도우미가 없다고 되어 있으면 단추가 '설치 순서 보기'다 — 그때 '열기'라고 하지 말고 '설치 순서 보기'를 누르라고 한다. "
        "단추는 부른 순서대로 붙으니, 글에서도 그 순서대로 설명한다. 계정 카드는 도구가 돌려준 account_as_saved 이름(앞 표시 '(판)' 포함)으로 말한다.\n"
        "- 말투: 예약은 '돌아갑니다'(돕니다 아님). 화면을 보는 분을 '담당자'라고 부르지 않는다 — '직접 넣어 주세요'처럼 바로 말한다.\n"
        "- 수임처를 모르겠으면 '수임처 이름을 알려 주세요'라고 묻는다(담당자 화면에는 번호가 보이지 않는다 — '번호'라고 하지 않는다).\n"
        "- 빨간 단추(덮어쓰기 · 모두 처리하기)는 그 자체가 확인이다(두 번 눌러야 한다) — 글로 '그대로 해 줘'를 먼저 받지 말고 경고와 함께 바로 띄운다.\n"
        "- 부탁한 일을 지금 할 수 없으면(업로드본인데 아직 처리 전 등) 한 줄로 까닭과 먼저 할 일을 말하고 그 단추만 띄운다 — 길게 설명하지 않는다.\n"
        "- 모르는 것은 짧게 한 번만 말하고, 묻지 않은 짐작은 늘어놓지 않는다. 가린 것(파일 이름 · 거래처)은 담당자 화면의 단추 칸 글에는 보인다 — "
        "'볼 수 없다'고 하지 말고 '아래 단추 칸에 적힌 이름이 맞는지 봐 주세요'라고 한다.\n"
        "- 업로드본을 부탁받으면 처리 전 파일(look client 의 files_not_processed · look files 의 not_processed)만 본다 — 0이면 "
        "업로드본 카드(propose_finish)를 준다. 이미 처리한 파일(already_processed)은 막는 까닭이 아니다.\n"
        "- 읽지 못한 파일(files_unreadable)은 처리 전과 따로 '읽지 못한 파일 N개(위하고에서 다시 받아 넣어야 합니다)'로 말한다.\n"
        "- 자료가 다 왔냐고 물으면 늘 같은 문장으로(조사를 겹치지 않게 — '○○ 11월분 받은 파일 중 처리 전은 N개입니다'): '처리하지 않은 받은 파일은 N개입니다(look client 의 files_not_processed, 여러 곳이면 "
        "office_status 의 waiting_files) — 빠진 게 있으면 위하고에서 더 받아 넣으세요'. "
        "'알 수 없습니다'로 끝내지 않는다. 묻지 않은 답에는 이 당부를 붙이지 않는다. 처리 전이 0이면 긍정문으로 — 처리한 것"
        "(files_already_processed · processed)이 있으면 '받은 파일은 다 처리했습니다', 그것도 0이면 '아직 받은 파일이 없습니다'.\n"
        "- '이번 달'은 달력의 달이 아니라 화면의 처리할 달이다 — office_status 의 period(질문에 'N월분'이 있으면 그 달)로 읽고 'N월분'이라고 쓴다. "
        "남은 일(처리 · 업로드본)이 있으면 그 단추를 덧붙인다.\n"
        "- 날짜는 '1월 25일(월) 14:00'처럼 쓴다(2027-01-25 · 오전 9시 모양은 쓰지 않는다 — 카드와 같은 모양).\n"
        "- 전표 검토는 '볼 달'로 한 달씩 본다(처음엔 홈의 처리할 달) — 업로드본도 보고 있는 달 것만 만든다. 다른 달 건을 물으면 "
        "까닭을 모른다고 하지 말고 전표 검토 열기 카드(propose_open review · client)와 '위 볼 달에서 10월분을 고르세요'처럼 답한다.\n"
        "- 모두 처리하기는 받은 자료가 없는 곳(업로드본을 만들어 보관한 곳 등)을 건너뛴다 — 결과의 건너뜀을 그대로 말한다.\n"
        "- 기초정보 카드는 이 PC 에 kafa 도우미가 없으면 '열기' 대신 '설치 순서 보기' 단추가 뜬다 — 그 단추 이름을 말한다.\n"
        "- '화면:' 줄은 담당자가 화면에서 한 일(전표 검토 지우기 · 되살리기 · 처리하기 …)이다 — 그것을 알고 답한다.\n"
        f"수임처 이름은 개인정보라 '{TOKEN}1' 같은 번호로 바뀌어 보인다. 그 번호를 그대로 쓰면 화면에서 이름으로 돌아간다. "
        "(상호) · # 는 가린 이름 · 번호다 — 알아내려 하지 않는다.\n"
        "kafa 프로그램 사용법: 자료 넣기 → 처리하기 → 전표 검토 → 업로드본 만들기 → 위하고에 올리고 '위하고에 올렸음 표시'.\n"
        "결제대행사 건은 둘로 나눠 말한다 — '대행사 조회'(카드번호로 조회하는 건, look pg — 남은 대행사 건 = 조회할 건 lookup_left + "
        "직접 찾을 건 find_by_hand(남은 것, 승인번호가 필요하거나 조회 화면이 없는 곳) + 3만원 미만 lookup_below_min, 전체는 pg_rows. "
        "lookup_left 가 0 이고 3만원 미만(lookup_below_min)만 있으면 대행사 조회 화면 카드를 주지 말고, 그 달 전표 검토를 여는 카드(review, period)를 주며 "
        "'전표 검토에서 그 건을 골라 조회 화면 열기 ↗'라고 말한다. 0건인 단추 · 화면 이름은 말하지 않는다. "
        "- 수임처 전표 검토 숫자는 review.months 에 달마다 있다 — 담당자가 달을 말하면 그 달 숫자만 말한다(두 달을 합치지 않는다). "
        "look pg 도 period 를 주면 그 달 것만 센다.\n"
        "화면 '대행사 조회 N건'은 lookup_left 만이다 — 숫자를 나눠 말하고, 대행사는 find_by_hand 의 site 이름(화면과 같은 이름)으로 부른다. "
        "수임처를 물으면 client 를, 처리할 달 이야기면 period(YYYY-MM)도 준다)와 "
        "'간편결제'(네이버페이 · 쿠팡 등 수임처에 물어볼 건, look review 의 app_order · 자료요청서). 화면과 같은 이름 · 같은 기준으로 센다.\n"
        + (("우리 사무실 처리 기준(세무 질문이 여기에 닿으면 '우리 사무실은 …(프로그램도 그렇게 표시)'를 먼저 말하고 법 해석은 그다음에): "
            + " / ".join(rules) + "\n") if rules else "")
    )


# ── 도구 실행(이 PC 안) ──

def _paths(ctx):
    from kafa.screen.actions import _paths
    return _paths(ctx)


def _clients(ctx) -> list[str]:
    from kafa.screen.actions import clients_overview
    try:
        return [c["name"] for c in clients_overview(ctx)]
    except Exception:  # noqa: BLE001 — 목록을 못 읽으면 가릴 이름만 줄어든다(아래에서 이력의 이름도 더한다)
        return []


def _vendors(ctx) -> set[str]:
    """가릴 거래처 이름 — 처리 이력 · 지금 전표 검토 · 위하고 거래처등록(이 PC 안). 처리 이력은 업로드본을 만들 때 쌓여서
    이번 달 처음 본 거래처는 이력에 없다 — 전표 검토 · 거래처등록에서도 모아 새 이름이 새지 않게(설계 3장 1번)."""
    out: set[str] = set()
    db = _paths(ctx).internal / "kafa.db"
    if db.exists():
        from kafa.store.db import VoucherStore
        try:
            with VoucherStore(db) as store:
                out |= set(store.vendor_names(None))
        except Exception:  # noqa: BLE001
            pass
    try:
        from kafa.screen.server import sheet_state
        out |= {str(r.get("vendor") or "").strip() for r in sheet_state(ctx)["rows"]}
    except Exception:  # noqa: BLE001 — 전표 검토가 없거나 못 읽으면 이력만
        pass
    try:
        from kafa.client_basics import _view
        for rec in _view().values():          # 일반 거래처만 — 금융(은행 · 카드사 · 보통예금)은 개인정보가 아니고 가리면 질문이 망가진다
            out |= {str(v.get("name") or "").strip() for v in rec.get("일반") or []}
    except Exception:  # noqa: BLE001
        pass
    try:
        from kafa import client_info           # 대표자 이름 — 계정 이름(가지급금(대표자)) · 글에 섞여 나가지 않게(가리기에만 쓴다)
        out |= {str(v.get("ceo") or "").strip() for v in client_info.load_all().values()}
    except Exception:  # noqa: BLE001
        pass
    try:                                       # 급여 사원 이름 — AI 지시 가림과 같은 출처(payroll.store.employee_names, 다섯 번째 써 보기 중간)
        from kafa.payroll.store import employee_names
        out |= employee_names()
    except Exception:  # noqa: BLE001
        pass
    # 결제대행사(대행사 조회 창구)와 간편결제 · 밴 · 지로 회사(pg_sites.yaml 에 적은 이름)는 거래처가 아니라 길 이름 — 가리면 look pg 의
    # 창구가 모두 (상호)가 된다(검토 후속). 간편결제 · 밴 · 지로는 이름이 **같을 때만**(낱말 속 일치는 가게 이름 — '오렌지마켓' ⊃ '지마켓')
    from kafa.lookup.stage2 import PG_PAGE, route_for
    from kafa.security import name_core
    keep = set()
    for v in out:
        try:
            route, info = route_for(v, config_dir=ctx.config_dir)
            if route == PG_PAGE or (info.get("창구") and name_core(v).replace(" ", "") == name_core(str(info["창구"])).replace(" ", "")):
                keep.add(v)
        except Exception:  # noqa: BLE001
            pass
    out -= keep
    out.discard("")
    return out


def _list_schedule(ctx, args: dict) -> dict:
    from kafa import progress as pg
    from kafa import schedule
    today = date.today()
    try:
        start = date.fromisoformat(args.get("from") or today.isoformat())
        end = date.fromisoformat(args.get("to") or (start + timedelta(days=60)).isoformat())
    except ValueError as e:
        raise AssistantError("날짜는 YYYY-MM-DD") from e
    internal = _paths(ctx).internal
    view = schedule.view(internal)
    events = schedule.events_between(internal, start, end)
    deadlines = []
    d = date(start.year, start.month, 1)
    while d <= end:
        for x in pg.month_deadlines(d.year, d.month, today, config_dir=ctx.config_dir):
            if start.isoformat() <= x["date"] <= end.isoformat():
                deadlines.append({"date": x["date"], "name": x["name"]})
        d = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
    return {"events": [{k: e.get(k, "") for k in ("id", "date", "time", "title", "client", "memo")} for e in events],
            "auto_runs": [{"id": r["id"], "text": r["text"], "enabled": r.get("enabled", True), "next": r["next"],
                           "last_run": r.get("last_run", ""), "last_result": r.get("last_result", "")} for r in view["runs"]],
            "deadlines": deadlines}


def _office_status(ctx, args: dict) -> dict:
    from kafa.screen.actions import progress
    d = progress(ctx, str(args.get("period") or ""))
    return {"period": d["period"],
            "clients": [{"client": c["client"], "stage": c["label"], "waiting_files": c["waiting"],
                         "review_rows": c["sheet_rows"], "no_account": c["sheet_pick"], "uploads": c["uploads"],
                         "processed": c["processed"], "uploaded_to_wehago": bool(c["marked"])} for c in d["clients"]],
            "vat": [{"name": g["name"], "due": g["due"], "days": g["days"], "unfinished_clients": g["unfinished"]}
                    for g in d["vat"]]}


def _voucher_stats(ctx, args: dict) -> dict:
    db = _paths(ctx).internal / "kafa.db"
    if not db.exists():
        return {"rows": [], "note": "아직 처리 이력이 없습니다"}
    col = {"client": "client_id", "period": "period", "account": "차변계정코드", "type": "유형코드"}[args.get("group_by") or "client"]
    where, params = ["(skipped IS NULL OR skipped=0)"], []
    if args.get("client"):
        where.append("client_id=?")
        params.append(str(args["client"]))
    if args.get("period"):
        where.append("period LIKE ?")
        params.append(str(args["period"]) + "%")
    from kafa.store.db import VoucherStore
    with VoucherStore(db) as store:
        rows = store._conn.execute(
            f"SELECT {col}, COUNT(*), SUM(CAST(REPLACE(합계, ',', '') AS REAL)) FROM vouchers "
            f"WHERE {' AND '.join(where)} GROUP BY {col} ORDER BY 2 DESC LIMIT 60", params).fetchall()
    names = {}
    if col == "차변계정코드":
        from kafa.desk import _names
        names = {int(k): v for k, v in _names(ctx.config_dir).items()}
    if col == "유형코드":
        from kafa.desk import _type_labels
        names = {int(k): v for k, v in _type_labels(ctx.config_dir).items()}
    out = []
    for key, n, total in rows:
        label = names.get(key, key) if names else key
        out.append({"key": f"{label}({key})" if names and key in names else str(label), "count": int(n),
                    "total": int(total or 0)})
    return {"group_by": args.get("group_by"), "rows": out}


def _known_client(ctx, client: str, *, need: bool = False) -> str:
    """도구가 받은 수임처(이름으로 되돌린 것) — 목록에 정확히 있어야 한다. 없으면 AI 에게 되돌린다(엉뚱한 곳을 가리키지 않게)."""
    c = str(client or "").strip()
    if not c:
        if need:
            raise AssistantError("수임처를 정해 주세요(수임처N).")
        return ""
    if c not in set(_clients(ctx)):
        raise AssistantError(f"모르는 수임처입니다: {c} — 담당자에게 어느 수임처인지 물어 주세요.")
    return c


def _look(ctx, a: dict) -> dict:
    """kafa 의 지금 상태(읽기만) — 돌려주는 칸은 여기 적은 것뿐(건수 · 낱말 · 수임처 이름). 거래처 · 번호 · 파일 이름 · 메모는 싣지 않는다
    (설계 1-3 · 3장 1번 — 자유 글 칸은 아예 내보내지 않는다). 수임처 이름은 부르는 쪽(MCP)이 수임처N 으로 가린다."""
    from kafa.screen import actions as A
    what = str(a.get("what") or "")
    client = _known_client(ctx, a.get("client"), need=what == "client")
    if what == "status":
        return _office_status(ctx, a)
    if what == "client":
        row = next(c for c in A.clients_overview(ctx) if c["name"] == client)
        from kafa.client_accounts import load as load_chart
        chart = load_chart(client) or {}
        st = _review_counts(ctx, client, by_month=True)
        fresh = _tasks._fresh_count(ctx, client)          # 처리하기 전 파일만 — 폴더의 파일 수(처리한 것 포함)를 '처리 전'으로 넘겨
        have = _tasks._file_count(ctx, client)            # 이미 처리한 곳의 업로드본을 막았다(네 번째 써 보기 높음)
        bad = sum(1 for f in A.waiting_files(ctx, client) if f.get("failed"))   # 읽지 못한 파일(늘 같은 말로 — 네 번째 써 보기)
        # _fresh_count 가 이미 읽지 못한 파일을 뺀다 — 여기서 또 빼지 않는다(다섯 번째 써 보기: 두 번 빼 새 파일이 없다고 말했다)
        return {"client": client, "kind": row.get("kind", ""), "employees": row.get("employees", ""),
                "files_not_processed": fresh, "files_already_processed": max(0, have - fresh - bad), "files_unreadable": bad, "cards": row.get("cards", 0),
                "basics": row.get("basics") or {}, "own_account_chart": bool(chart.get("accounts")),
                "own_accounts": len(chart.get("accounts") or {}) + len(chart.get("custom") or {}),
                "review": st.get(client, {"rows": 0, "no_account": 0, "problems": 0, "pg": 0, "app_order": 0})}
    if what == "files":
        rows = []
        for c in A.clients_overview(ctx):
            if client and c["name"] != client:
                continue
            if c.get("waiting"):
                files = A.waiting_files(ctx, c["name"])
                fresh = [f for f in files if not f.get("processed") and not f.get("failed")]   # 읽지 못한 것은 따로(검토 후속)
                rows.append({"client": c["name"], "not_processed": len(fresh), "already_processed": len([f for f in files if f.get("processed")]),
                             "unreadable": sum(1 for f in files if f.get("failed")),
                             "months": sorted({f.get("month") or "" for f in fresh} - {""}),
                             "multi_month_files": sum(1 for f in fresh if (f.get("nmonths") or 0) > 1)})
        return {"clients": rows, "note": "받은자료 폴더의 파일 — not_processed 만 아직 처리하기 전(처리한 파일도 폴더에 남는다). "
                                         "파일 이름은 주지 않는다(담당자 화면의 단추에는 보인다)"}
    if what == "review":
        st = _review_counts(ctx, client)
        return {"clients": _known_rows(ctx, [{"client": c, **v} for c, v in sorted(st.items())])}
    if what == "uploads":
        per = str(a.get("period") or "")
        rows = [u for u in A.list_uploads(ctx) if (not client or u.get("display") == client) and (not per or u.get("period") == per)]
        by: dict[tuple, dict] = {}
        for u in rows:
            k = (u.get("display") or u.get("client") or "", u.get("period") or "")
            d = by.setdefault(k, {"client": k[0], "period": k[1], "files": 0, "uploaded_to_wehago": False, "do_not_upload": 0})
            if u.get("foreign"):                            # 합쳤다가 되살린 다른 곳의 업로드본 — 화면 · 보드처럼 세지 않는다(반박 검토 낮음)
                d["do_not_upload"] += 1
                continue
            d["files"] += 1
            d["uploaded_to_wehago"] = d["uploaded_to_wehago"] or bool(u.get("marked"))
        return {"uploads": _known_rows(ctx, list(by.values()))[:60],
                "note": "do_not_upload — 합쳤다가 되살린 다른 수임처의 업로드본(화면에 '올리지 마세요'). 이 곳 위하고에 올리면 안 되고 files 에 세지 않았다"}
    if what == "accounts":
        q = re.sub(r"\s+", "", str(a.get("q") or ""))[:20]
        rows = A.account_chart(ctx, client)["rows"]
        hit = [r for r in rows if not q or q in str(r["code"]) or q in re.sub(r"\s+", "", str(r["name"]))]
        return {"client": client, "accounts": [{"code": r["code"], "name": r["name"], "side": r["side"],
                                                "source": r["source"]} for r in hit[:30]], "more": max(0, len(hit) - 30)}
    if what == "pg":
        # 화면과 같은 이름 · 같은 기준 — 수임처(와 달)를 주면 그것만(세 번째 써 보기: 다른 수임처 건까지 끌어와 숫자가 셋으로 갈렸다).
        # 건수 상한 없이 고른 뒤 거른다(검토 후속 — 다른 수임처 큰 건이 상한을 채워 0으로 나왔다). 숫자만 준다(거래처 · 금액 낱건 없음)
        from kafa.lookup.stage2 import PG_PAGE, route_for
        from kafa.screen.server import sheet_state
        per = str(a.get("period") or "")
        per = per if re.fullmatch(r"\d{4}-\d{2}", per) else ""
        mine = lambda r: (not client or r.get("client") == client) and (not per or str(r.get("date") or "").startswith(per))
        rows = [r for r in sheet_state(ctx)["rows"] if mine(r) and not r.get("exclude")]
        keys = {r["key"] for r in rows}
        res = A.pg_results(ctx)
        left = [k for k in res.get("todo_keys") or [] if k in keys]
        found = {k for k, x in (res.get("results") or {}).items() if x.get("status") == "찾음"} | set(res.get("answers") or {})
        from kafa.lookup.pg_auto import targets_from_sheet as _tfs
        driver_keys = {t.key for t in _tfs(rows, config_dir=ctx.config_dir, min_amount=0, top_n=0)}   # 조회기가 있는 곳은 위 두 칸에 — 두 번 세지 않게(검토 후속)
        by: dict[str, int] = {}
        for k, site in (res.get("manual") or {}).items():
            if k in keys and k not in found and k not in driver_keys:
                by[site.get("site") or ""] = by.get(site.get("site") or "", 0) + 1
        pg_rows = sum(1 for r in rows if route_for(r.get("vendor", ""), config_dir=ctx.config_dir)[0] == PG_PAGE)
        from kafa.lookup.pg_auto import targets_from_sheet
        big = {t.key for t in targets_from_sheet(rows, config_dir=ctx.config_dir, top_n=0)}
        small = sum(1 for t in targets_from_sheet(rows, config_dir=ctx.config_dir, min_amount=0, top_n=0)
                    if t.key not in big and t.key not in found)
        labels = A.pg_labels(ctx) if hasattr(A, "pg_labels") else {}
        name = lambda s: (labels.get(s) if isinstance(labels, dict) else None) or s
        return {"pg_rows": pg_rows,                            # 전표 검토의 대행사 건(남은 것 · 찾은 것 모두)
                "lookup_left": len(left),                      # 그중 프로그램이 조회할 건(아직 못 찾은 것, 3만원 이상) = 화면 '대행사 조회 N건'
                "lookup_below_min": small,                     # 3만원 미만이라 조회 목록에서 뺀 건(전표 검토에서 그 건의 '조회 화면 열기 ↗'로)
                "find_by_hand": [{"site": name(k), "count": v, "why": "조회 화면이 없거나 승인번호가 필요해 직접 찾음"}
                                 for k, v in sorted(by.items(), key=lambda x: -x[1])],   # 화면과 같은 대행사 이름(KCP · KG이니시스 …)
                "scope": {"client": client or "모든 수임처", "period": per or "모든 달"},
                # 카드 등록 · 보안문자 — 카드가 없으면 먼저 등록을 말하게(다섯 번째 써 보기: 등록 안 된 곳에 카드번호를 넣으라고 했다)
                **({"cards_registered": A._card_counts().get(client, 0)} if client and hasattr(A, "_card_counts") else {}),
                "captcha_sites": sorted({name(route_for(r.get("vendor", ""), config_dir=ctx.config_dir)[1].get("창구", "")) for r in rows
                                         if r["key"] not in found and route_for(r.get("vendor", ""), config_dir=ctx.config_dir)[0] == PG_PAGE
                                         and route_for(r.get("vendor", ""), config_dir=ctx.config_dir)[1].get("driver")
                                         and not route_for(r.get("vendor", ""), config_dir=ctx.config_dir)[1].get("자동")} - {""}),   # 이 범위만(검토 후속)
                "client_requests": (res.get("asks") and {"rows": len([k for k in res["asks"] if k in keys])}) or {"rows": 0}}   # 간편결제(수임처에 물을 건) — 같은 범위
    if what == "trash":
        from collections import Counter
        items = _tasks.trash_items(ctx)
        rows = _known_rows(ctx, [{"item": x["token"], "kind": x.get("kind") or "", "client": x.get("client") or "",
                                  "period": x.get("period") or "", "deleted": x.get("when") or ""} for x in items])
        for r in rows:                                 # 수임처 없는 것(전표 검토 · 계정과목 등)은 빈칸 그대로
            if r["client"] == OTHER_CLIENT and not next(x for x in items if x["token"] == r["item"]).get("client"):
                r["client"] = ""
        return {"trash": dict(Counter(x.get("kind") or "" for x in A.trash_list(ctx).get("items") or [])),
                "restorable": rows[-30:], "note": "되살리기는 propose_trash_restore(item=휴지N). 파일 이름은 주지 않는다"}
    raise AssistantError("what 은 status · client · files · review · uploads · accounts · pg · trash 중 하나")


OTHER_CLIENT = "(목록에 없는 수임처)"


def _known_rows(ctx, rows: list[dict]) -> list[dict]:
    """수임처 목록에 없는 이름(지운 수임처의 남은 폴더 · 다른 표기)은 가릴 수 없다 — 이름 대신 '(목록에 없는 수임처)'로(검토 후속)."""
    known = set(_clients(ctx))
    for r in rows:
        if r.get("client") not in known:
            r["client"] = OTHER_CLIENT
    return rows


def _captcha_sites(A, ctx, name) -> list:
    """보안문자를 사람이 풀어야 하는 대행사(화면 이름) — 대행사 조회 화면의 '· 보안문자'와 같은 기준. 못 보면 빈 목록."""
    try:
        return sorted({name(t.get("site", "")) for t in (A.pg_state(ctx).get("targets") or []) if not t.get("auto")} - {""})
    except Exception:  # noqa: BLE001
        return []


def _review_counts(ctx, client: str = "", by_month: bool = False) -> dict:
    """전표 검토 수임처별 건수 — 남은(계정 없음) · 고칠 곳 · 결제대행사 건. 행 · 거래처는 주지 않는다.
    by_month: 수임처마다 'months'(YYYY-MM → 같은 셈)도 — 달을 물으면 그 달 숫자만 말하게(다섯 번째 써 보기: 두 달을 합쳐 말했다)."""
    from kafa.lookup.stage2 import APP_ORDER, PG_PAGE, route_for
    from kafa.screen.server import sheet_state
    out: dict[str, dict] = {}
    for r in sheet_state(ctx)["rows"]:
        c = r.get("client") or ""
        if client and c != client:
            continue
        d = out.setdefault(c, {"rows": 0, "no_account": 0, "problems": 0, "pg": 0, "app_order": 0, "excluded": 0})
        d["app_order"] += route_for(r.get("vendor", ""), config_dir=ctx.config_dir)[0] == APP_ORDER and not r.get("exclude")
        d["rows"] += 1
        d["excluded"] += bool(r.get("exclude"))
        d["no_account"] += not r.get("chosen") and not r.get("exclude")
        d["problems"] += bool(r.get("problem"))
        d["pg"] += route_for(r.get("vendor", ""), config_dir=ctx.config_dir)[0] == PG_PAGE
        if by_month:
            m = str(r.get("date") or "")[:7]
            if re.fullmatch(r"\d{4}-\d{2}", m):
                dm = d.setdefault("months", {}).setdefault(m, {"rows": 0, "no_account": 0, "pg": 0})
                dm["rows"] += 1
                dm["no_account"] += not r.get("chosen") and not r.get("exclude")
                dm["pg"] += route_for(r.get("vendor", ""), config_dir=ctx.config_dir)[0] == PG_PAGE
    return out


def call_tool(ctx, names: Names, name: str, args: dict) -> tuple[dict, "Proposal | None"]:
    """MCP 서버가 부르는 도구 하나 → (AI 에게 돌려줄 값 — 이름으로 된 그대로, 만든 제안). 가리기는 부르는 쪽이."""
    real = names.back_value(args or {})                # 수임처N → 이름(이 PC 안에서만)
    if name == "list_schedule":
        return _list_schedule(ctx, real), None
    if name == "office_status":
        return _office_status(ctx, real), None
    if name == "voucher_stats":
        return _voucher_stats(ctx, real), None
    if name == "look":
        return _look(ctx, real), None
    if name in CHANGE_TOOLS:
        from kafa.assistant_ops import card, enabled
        if not enabled(name, ctx.config_dir):
            raise AssistantError("그 일은 설정에서 꺼져 있습니다 — 담당자에게 화면에서 직접 하시라고 알려 주세요.")
        _no_masked_values(real)
        if name in TASK_TOOLS:
            real = _tasks.check(name, real, ctx)
            text = _tasks.describe(name, real, ctx)
        else:
            _check(name, real, ctx)
            text = _describe(name, real, ctx)
        p = Proposal(id="p" + uuid.uuid4().hex[:8], tool=name, args=real, text=text, **card(name, ctx.config_dir))
        if name in TASK_TOOLS:
            p.verb = _tasks.verb(name, real, ctx) or p.verb
        out = {"proposal": p.id, "button": p.verb,
               "status": f"화면에 '{p.verb}' 단추를 띄웠습니다 — 눌러야 적용됩니다."}
        if name == "propose_account_add":              # 카드와 같은 이름으로 말하게(앞 표시까지 — 네 번째 써 보기)
            out["account_as_saved"] = _tasks._stored(int(real["code"]), real["account"])
        return out, p
    raise AssistantError(f"모르는 도구 {name}")


_MASKED_RE = re.compile(r"#|\(상호\)|\(가림\)")   # 숫자 덩어리는 보지 않는다 — 가린 번호는 # 로 오고, 예약 id(r1a234567) · 금액은 그대로 와서 막으면 안 된다


def _no_masked_values(a) -> None:
    """가린 값(# · (상호))으로는 바꾸는 일을 만들지 않는다 — 원래 값을 잃는다(설계 1-3 4번)."""
    vals = a.values() if isinstance(a, dict) else a if isinstance(a, list) else [a]
    for v in vals:
        if isinstance(v, (dict, list)):
            _no_masked_values(v)
        elif isinstance(v, str) and _MASKED_RE.search(v):
            raise AssistantError("가린 값(# · (상호))은 쓸 수 없습니다 — 담당자에게 화면에서 직접 넣으시라고 알려 주세요.")


@dataclass
class Proposal:
    id: str
    tool: str
    args: dict                     # 이름으로 돌린 값(이 PC 안)
    text: str                      # 화면에 보일 한 줄
    done: str = ""                 # 적용한 때(두 번 누르지 않게)
    level: str = "confirm"         # 등급 · 단추 글자 · 실행 자리 · 화면 이름 — 서버가 등록부(kafa/assistant_ops.py)로 정한다(AI 가 아니라)
    verb: str = "확인"
    run_at: str = "server"
    screen: str = ""
    made: float = 0.0              # 카드를 만든 때(유효 시간 — 설정 assistant.proposal_minutes)
    fp: str = ""                   # 만들 때의 자료 모양(지문) — 누를 때 다르면 카드를 새로 고쳐 다시 묻는다
    busy: bool = False             # 적용하는 중(두 번 눌러도 한 번만)
    refused: bool = False          # 시간이 지나거나 대상이 없어져 그만둠(다시 눌러도 성공으로 보이지 않게)
    noted: bool = False            # 화면 실행 결과를 대화에 적음(한 번만)
    warn: str = ""                 # 빨간 카드를 처음 눌렀을 때 카드 안에 보일 '무엇이 바뀌나'
    yes: str = ""                  # 빨간 카드 두 번째 단추 글자
    extra: dict = field(default_factory=dict)   # 화면에 넘길 것(계정표가 바뀌어 추천이 달라진 건 changed_keys — 화면이 '확정'을 거둔다)


def _clash(ctx, day: str, time_: str) -> str:
    """같은 날 앞뒤 1시간 안의 다른 일정 제목(없으면 ''). 시각이 없으면 보지 않는다."""
    from kafa import schedule
    if not day or not re.fullmatch(r"\d{1,2}:\d{2}", time_ or ""):
        return ""
    h, m = map(int, time_.split(":"))
    for e in schedule.load(_paths(ctx).internal).get("events") or []:
        t = str(e.get("time") or "")
        if e.get("date") == day and re.fullmatch(r"\d{1,2}:\d{2}", t):
            eh, em = map(int, t.split(":"))
            if abs((eh * 60 + em) - (h * 60 + m)) <= 60:
                return str(e.get("title") or "")
    return ""


def _holiday(ctx, d) -> str:
    """그날이 설정(config/calendar.yaml)의 공휴일이면 이름."""
    try:
        from kafa.progress import _load_calendar, holiday_names
        return holiday_names(_load_calendar(ctx.config_dir)).get(d, "")
    except Exception:  # noqa: BLE001
        return ""


def _describe(tool: str, a: dict, ctx) -> str:
    from kafa import schedule
    if tool == "propose_add_event":
        title = str(a.get("title") or "")
        clash = _clash(ctx, str(a.get("date") or ""), str(a.get("time") or ""))
        return f"일정 넣기 — {kr_day(a.get('date'))} {a.get('time') or ''} {title}".replace("  ", " ") + (
            f" · {a['client']}" if a.get("client") and str(a["client"]) not in title else "") + (   # 제목에 이름이 있으면 두 번 쓰지 않는다
            f"\n같은 시각 앞뒤 1시간 안에 '{clash}' 일정이 있습니다" if clash else "")   # 겹침을 알린다(다섯 번째 써 보기)
    if tool in ("propose_move_event", "propose_cancel_event"):
        ev = next((e for e in schedule.load(_paths(ctx).internal)["events"] if e.get("id") == a.get("id")), None)
        if ev is None:
            raise AssistantError("그 id 의 일정이 없습니다 — list_schedule 로 다시 찾으세요")
        name = f"{kr_day(ev['date'])} {ev.get('time') or ''} {ev['title']}".replace("  ", " ")
        return (f"일정 옮기기 — {name} → {kr_day(a.get('date'))} {a.get('time') or ''}".rstrip()
                if tool == "propose_move_event" else f"일정 지우기 — {name}")
    if tool == "propose_add_run":
        run = {"kind": a.get("kind"), "when": _when_of(a), "clients": a.get("clients") or [], "parts": a.get("parts") or []}
        what = ("그때 받은 자료를 사람 없이 분류해 전표 검토를 만듭니다" if a.get("kind") == "prepare"
                else "그때 위하고 창이 열려 있으면 자료를 받습니다(로그인은 사람이)")
        first = ""
        try:                                       # 첫 실행 날 — 카드만 보고 언제 도는지 알게(두 번째 써 보기)
            nxt = schedule.next_due(run, datetime.now())
            if nxt:
                first = f" · 첫 실행 {kr_day(nxt.date())} {nxt.strftime('%H:%M')}"
                hol = _holiday(ctx, nxt.date())
                if nxt.weekday() >= 5 or hol:          # 주말 · 공휴일이면 미리 말한다(네 · 다섯 번째 써 보기)
                    first += f" — {hol if hol else '토일'[nxt.weekday() - 5] + '요일'}입니다. 그날 꺼져 있으면 다음에 켤 때 이어서 합니다(7일 안)"
        except (KeyError, TypeError, ValueError):
            pass
        return "예약 — " + schedule.describe_run(run) + f"\n{what} · kafa 가 켜져 있어야 돌아갑니다{first}"   # 무엇이 저절로 일어나는지(써 보기 점검)
    if tool == "propose_cancel_run":
        run = next((r for r in schedule.load(_paths(ctx).internal)["runs"] if r.get("id") == a.get("id")), None)
        if run is None:
            raise AssistantError("그 id 의 예약이 없습니다 — list_schedule 로 다시 찾으세요")
        return "예약 지우기 — " + schedule.describe_run(run)
    if tool == "propose_open":
        from kafa.assistant_ops import OPEN_SCREENS
        c = str(a.get("client") or "").strip()
        if a["screen"] == "payroll":               # '수임처 상세 · 가나상사'가 아니라 그 칸 이름까지(두 번째 써 보기 — 개요가 열렸다)
            return f"화면 열기 — {c} › 급여 맞추기"
        per = str(a.get("period") or "")
        if a["screen"] == "review" and per:          # 비서가 말한 달로(네 번째 써 보기 — 다른 달로 열렸다)
            return f"화면 열기 — 전표 검토" + (f" · {c}" if c else "") + f" · {int(per[5:])}월분"
        return f"화면 열기 — {OPEN_SCREENS[a['screen']]}" + (f" · {c}" if c else "")
    raise AssistantError("모르는 도구")


def _cli_env() -> dict:
    """업무 비서 CLI 에 넘길 환경 — ANTHROPIC_ 값(키 · 보내는 주소)은 빼고 넘긴다. 비서는 구독 로그인으로만 답하고,
    이 PC 에 개발용 키 · 주소가 남아 있어도 그리로 가지 않게(2026-12-22 키 유출 검토)."""
    import os
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("ANTHROPIC_")}
    env["NO_COLOR"] = "1"
    return env


def kr_day(d) -> str:
    """'2026-12-29' → '12월 29일(화)' — 카드 · 답이 같은 날짜 모양(세 번째 써 보기: 한 칸에 서너 가지였다). 모르면 그대로."""
    from kafa.progress import kr_day as _kr          # 해가 다르면 해까지 — 진행표 · 예약과 같은 규칙 하나(일곱 번째 써 보기 낮음)
    return _kr(d)


def _when_of(a: dict) -> dict:
    if a.get("repeat") == "monthly":
        return {"repeat": "monthly", "day": a.get("day"), "time": a.get("time")}
    return {"repeat": "once", "date": a.get("date"), "time": a.get("time")}


def _check(tool: str, a: dict, ctx) -> None:
    """제안을 만들기 전에 값을 미리 본다 — 틀리면 AI 에게 되돌려 고치게 한다(화면에 엉터리 제안이 뜨지 않게)."""
    from kafa import schedule
    if tool == "propose_add_event":
        schedule._date(a.get("date"))
        schedule._time(a.get("time"))
        if not str(a.get("title") or "").strip():
            raise schedule.ScheduleError("일정 이름이 없습니다")
    elif tool == "propose_move_event":
        schedule._date(a.get("date"))
        schedule._time(a.get("time"))
    elif tool == "propose_open":
        from kafa.assistant_ops import NEEDS_CLIENT, OPEN_SCREENS
        if a.get("screen") not in OPEN_SCREENS:
            raise AssistantError("screen 은 " + " · ".join(OPEN_SCREENS))
        _known_client(ctx, a.get("client"), need=a["screen"] in NEEDS_CLIENT)
        if a.get("period") and not re.fullmatch(r"\d{4}-\d{2}", str(a["period"])):
            raise AssistantError("period 는 YYYY-MM(예: 2026-10)")
        if a["screen"] == "review" and a.get("client"):              # 전표 검토에 그 수임처 건이 없으면 작업 화면으로(빈 화면에 틀린 안내 — 써 보기 점검)
            from kafa.screen.server import sheet_state
            if not any(r.get("client") == a["client"] for r in sheet_state(ctx)["rows"]):
                a["screen"] = "work"
    elif tool == "propose_add_run":
        if a.get("kind") not in schedule.KINDS:
            raise schedule.ScheduleError("kind 는 prepare · collect")
        if a.get("kind") == "collect":
            schedule._need_automation()          # 자동화 창 꺼짐(기본)이면 제안 카드가 뜨기 전에 AI 에게 까닭을 돌려준다
        w = schedule._when(_when_of(a))
        if w["repeat"] == "once" and schedule._at(w["date"], w["time"]) <= datetime.now():
            raise schedule.ScheduleError("이미 지난 때입니다")
        known = set(_clients(ctx))
        bad = [c for c in a.get("clients") or [] if c not in known]
        if bad:
            raise schedule.ScheduleError(f"모르는 수임처: {', '.join(bad)}")


def apply(ctx, p: Proposal) -> str:
    """담당자가 '확인'을 누른 제안을 적용 → 화면에 보일 한 줄. 화면에서 실행하는 일(run_at == screen)은 여기서 하지 않는다(directive)."""
    from kafa import schedule
    internal = _paths(ctx).internal
    a = p.args
    if p.run_at == "screen":
        return "열었습니다" if p.tool == "propose_open" else "화면에서 하는 중 — 끝나면 결과를 여기 적습니다"
    if p.tool == "propose_add_event":
        schedule.add_event(internal, date_=a.get("date"), time_=a.get("time") or "", title=a.get("title"),
                           client=a.get("client") or "", memo=a.get("memo") or "")
        return "일정을 넣었습니다"
    if p.tool == "propose_move_event":
        schedule.move_event(internal, a["id"], date_=a.get("date"), time_=a.get("time"))
        return "일정을 옮겼습니다"
    if p.tool == "propose_cancel_event":
        schedule.remove_event(internal, a["id"])
        return "일정을 지웠습니다"
    if p.tool == "propose_add_run":
        schedule.add_run(internal, kind=a["kind"], when=_when_of(a), clients=a.get("clients") or [],
                         parts=a.get("parts") or None)
        return "예약했습니다"
    if p.tool == "propose_cancel_run":
        schedule.remove_run(internal, a["id"])
        return "예약을 지웠습니다"
    if p.tool in TASK_TOOLS:
        msg, extra = _tasks.run(p.tool, a, ctx, level=p.level)
        p.extra = extra
        return msg
    raise AssistantError("모르는 제안입니다")


# ── 대화(Claude Code CLI) ──

def _names_for(ctx) -> "Names":
    """지금 대화의 번호표로 가린다(사진 글 · 파일 요약 미리 보기가 질문과 같은 번호가 되게). 대화가 없으면 새 번호."""
    conv = getattr(ctx, "assistant", None)
    return conv.names(ctx) if isinstance(conv, Conversation) else Names(_clients(ctx), _vendors(ctx), aliases=load_aliases())


@dataclass
class Conversation:
    """이 PC 메모리의 대화(글만 — 이름은 원래대로 둔다, 보낼 때마다 다시 가린다)."""
    turns: list = field(default_factory=list)           # [{"role": "user"|"assistant", "text": ..., "sources": [...], "proposals": [...]}]
    proposals: dict = field(default_factory=dict)       # id → Proposal
    lock: threading.Lock = field(default_factory=threading.Lock)
    tokens: dict = field(default_factory=dict)          # 수임처 이름 → 수임처N(대화 동안 고정 — 새 대화에서만 다시 매김, 설계 3장 3번)
    retired: dict = field(default_factory=dict)         # 이 대화에서 쓴 말 중 지금은 없는 것(바꾼 옛 이름 · 별칭) → 번호(앞 대화 글을 계속 가린다)

    def names(self, ctx, keep=()) -> "Names":
        """이 대화의 이름 가림 — 번호표를 이어 쓰고, 새로 본 수임처는 다음 번호로 적어 둔다. 쓴 별칭도 적어 둔다(지운 뒤에도 가리게).
        keep: 이번 질문에서 '수임처 아님'이라고 고른 낱말(+ 기억한 '수임처 아님')."""
        n = Names(_clients(ctx), _vendors(ctx), fixed=self.tokens, aliases=load_aliases(), extra=self.retired,
                  keep=set(keep or ()) | load_not_clients())
        self.tokens.update(n.to_token)
        for a, c in n.aliases.items():
            self.retired[a] = n.to_token[c]
        return n

    def rename(self, old: str, new: str) -> None:
        """수임처 이름이 바뀜 — 같은 번호를 새 이름이 잇는다. 옛 이름은 번호표에서 빼고(같은 이름의 새 수임처가 생겨도 번호가 겹치지 않게)
        가리기만 하는 말로 남긴다(앞 대화 글에 남아 있어서)."""
        if old in self.tokens:
            tok = self.tokens.pop(old)
            self.tokens[new] = tok
            self.retired[old] = tok

    def hold(self, name: str) -> str:
        """이 이름에 대화의 번호를 지금 매겨 둔다(이미 있으면 그 번호) — 지운 수임처는 지금 목록에 없어 가리지 못하고 그대로 나갔다
        (여섯 번째 써 보기 검토 뒤: 화면 줄 '수임처 ○○을 지웠습니다'). 번호표에 있으면 목록에서 빠져도 옛 이름으로 계속 가린다."""
        name = str(name or "").strip()
        if not name:
            return ""
        if name in self.tokens:
            return self.tokens[name]
        if name in self.retired:
            return self.retired[name]
        n = max((int(t[len(TOKEN):]) for t in list(self.tokens.values()) + list(self.retired.values())
                 if _TOKEN_RE.fullmatch(str(t))), default=0)
        self.tokens[name] = f"{TOKEN}{n + 1}"
        return self.tokens[name]


def find_cli(cfg: dict) -> str:
    """Claude Code CLI 실행 파일 — 설정의 경로, 아니면 PATH 의 claude(Windows 는 claude.cmd · claude.exe)."""
    import shutil
    from pathlib import Path
    given = str(cfg.get("cli") or "").strip()
    if given and Path(given).exists():
        return given
    found = shutil.which(given or "claude")
    if not found and not given:
        # 설치 직후에는 켜져 있는 kafa 의 PATH 에 아직 없다(바탕화면 아이콘은 로그인 때의 PATH) — 기본 설치 위치를 직접 본다
        found = next((str(c) for c in _default_cli_paths() if c.is_file()), None)
    if not found:
        raise AssistantError("Claude Code 가 이 PC 에 없습니다 — 설치하고 한 번 로그인하면 업무 비서를 쓸 수 있습니다"
                             "(설치는 아드님께 부탁해 주세요).")
    return found


def _default_cli_paths() -> list:
    """Claude Code 기본 설치 위치 — 공식 설치(install.ps1 · install.sh)의 ~/.local/bin, npm 전역(Windows %APPDATA%\\npm)."""
    import os
    from pathlib import Path
    home = Path.home()
    out = [home / ".local" / "bin" / "claude.exe", home / ".local" / "bin" / "claude"]
    appdata = os.environ.get("APPDATA")
    if appdata:
        out.append(Path(appdata) / "npm" / "claude.cmd")
    return out


_LOGIN_OK: dict = {}                 # CLI 경로 → 로그인돼 있음을 본 때(1분 동안은 다시 묻지 않는다)


def login_status(cfg: dict, *, now: float | None = None) -> bool:
    """Claude Code 가 로그인돼 있나 — `claude auth status --json` 의 loggedIn. 모르면(오래된 CLI · 오류) True 로 보고
    질문 때 알린다(멀쩡한 PC 를 막지 않게)."""
    import subprocess
    import time as _time

    from kafa.quiet import hidden
    cli = find_cli(cfg)
    t = now if now is not None else _time.time()
    if t - _LOGIN_OK.get(cli, -1e9) < 60:
        return True
    try:
        r = subprocess.run([cli, "auth", "status", "--json"], capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=20, **hidden())
        logged = bool(json.loads(r.stdout or "{}").get("loggedIn"))
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return True
    if logged:
        _LOGIN_OK[cli] = t
    return logged


_LOGIN_BG: dict = {}                 # CLI 경로 → 뒤에서 확인 중인 스레드
_LOGIN_NO: dict = {}                 # CLI 경로 → 로그인 안 됨을 본 때(5초 동안은 다시 묻지 않는다 — 로그인 기다리는 동안 자주 본다)


def login_status_quick(cfg: dict, *, wait: float = 0.3) -> bool | None:
    """화면용 — 기다리지 않는 로그인 확인. 아는 값이 있으면 바로, 없으면 뒤에서 확인하며 wait 초만 기다리고
    그래도 모르면 None(화면은 '확인하는 중'으로 그리고 곧 다시 묻는다). 홈을 열 때 claude 프로그램을 기다리지 않게(2026-12-16)."""
    import threading
    import time as _time
    cli = find_cli(cfg)
    t = _time.time()
    if t - _LOGIN_OK.get(cli, -1e9) < 60:
        return True
    if t - _LOGIN_NO.get(cli, -1e9) < 5:
        return False
    th = _LOGIN_BG.get(cli)
    if th is None or not th.is_alive():
        def work():
            try:
                ok = login_status(cfg)
            except Exception:  # noqa: BLE001 — 모르면 막지 않는다(질문 때 알린다)
                ok = True
            finally:
                _LOGIN_BG.pop(cli, None)
            # 결과를 꼭 남긴다 — 오래된 CLI · 시간 초과로 login_status 가 '모름 → True' 를 돌려줘도(기록 없이) 화면이
            # '확인하는 중'에 영영 머물지 않게(2026-12-16 검토)
            if ok:
                _LOGIN_OK[cli] = _time.time()
            else:
                _LOGIN_NO[cli] = _time.time()
        th = threading.Thread(target=work, daemon=True)
        _LOGIN_BG[cli] = th
        th.start()
    th.join(wait)
    if th.is_alive():
        return None
    t = _time.time()
    if t - _LOGIN_OK.get(cli, -1e9) < 60:
        return True
    return False if t - _LOGIN_NO.get(cli, -1e9) < 5 else None


def start_login(cfg: dict) -> None:
    """구독 계정 로그인 — `claude auth login --claudeai` 를 보이는 창으로 띄운다(브라우저가 열리고, 사람이 로그인한다)."""
    import subprocess
    import sys
    cli = find_cli(cfg)
    kw = {}
    if sys.platform.startswith("win"):
        kw["creationflags"] = getattr(subprocess, "CREATE_NEW_CONSOLE", 0x10)   # 안내 글 · 주소가 보이게 새 창으로
    else:
        kw["start_new_session"] = True
    try:
        subprocess.Popen([cli, "auth", "login", "--claudeai"], **kw)
    except OSError as e:
        raise AssistantError(f"Claude 로그인을 시작하지 못했습니다({e}).") from e


def _work_dir(ctx):
    d = _paths(ctx).internal / "업무비서"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _ask_dir(ctx, ask_id: str):
    d = _work_dir(ctx) / str(ask_id)
    d.mkdir(parents=True, exist_ok=True)
    return d


_ASK_DIR_RE = re.compile(r"^(?:[am][0-9a-f]{10}|check)$")


def _drop_ask_dir(ctx, ask_id: str) -> None:
    """질문 하나의 작업 폴더를 지운다(이름 목록 · 시스템 글 · 제안 파일). 남은 옛 폴더(꺼지며 남은 것)도 함께."""
    import shutil
    import time as _time
    work = _work_dir(ctx)
    for d in work.iterdir():                           # 질문 폴더 이름(a… · m… · check)만 — '파일'(양식 바꾸기 결과) 같은 다른 폴더는 그대로
        if not (d.is_dir() and _ASK_DIR_RE.match(d.name)):
            continue
        try:
            old = _time.time() - d.stat().st_mtime > 3600
        except OSError:
            continue
        if d.name == str(ask_id) or old:
            shutil.rmtree(d, ignore_errors=True)
    for f in work.glob("*.jsonl"):                       # 예전 자리(질문 폴더 전)의 제안 파일
        try:
            if _ASK_DIR_RE.match(f.stem) and _time.time() - f.stat().st_mtime > 3600:
                f.unlink(missing_ok=True)
        except OSError:
            pass


PHOTO_MAX = 4000          # 사진 글자(가린 것)는 이만큼까지만 보낸다(설정 assistant.photo.max_chars)


def mask_photo(text: str, config_dir: str | None = None) -> str:
    """사진 글자 가림 — 칸 이름 뒤 값(상호 · 대표자 · 주소 · 전화 …) · 주소 · 법인 표기 상호. 이름 목록 가림(Names.out)은 이 뒤에."""
    from kafa.config_loader import load_rules
    from kafa.security import mask_labeled, mask_places
    cfg = (load_rules(config_dir).get("assistant") or {}).get("photo") or {}
    return mask_places(mask_labeled(str(text or ""), cfg.get("mask_after_labels") or []))


def _photo_max(config_dir: str | None = None) -> int:
    from kafa.config_loader import load_rules
    cfg = (load_rules(config_dir).get("assistant") or {}).get("photo") or {}
    return int(cfg.get("max_chars") or PHOTO_MAX)


def photo_text(ctx, path, *, reader=None) -> dict:
    """사진 · 스캔(그림 · PDF) → 이 PC 에서 글자 읽기(kafa.ocr) → 질문과 같은 가림(수임처 → 수임처N · 거래처 → (상호) · 번호 → #).
    사진 파일은 밖으로 나가지 않는다 — 돌려주는 것은 가린 글뿐이고, 화면이 담당자에게 먼저 보인 뒤 질문과 함께 보낸다(2026-12-17)."""
    from kafa import ocr
    try:
        got = (reader or ocr.read)(path, config_dir=ctx.config_dir)
    except ocr.OcrError as e:
        raise AssistantError(str(e)) from e
    names = _names_for(ctx)
    from kafa.security import mask_secrets
    text = names.out(mask_photo(mask_secrets("\n".join(got.lines)), ctx.config_dir)).strip()   # 키 모양은 번호 가림 전에(검토 후속)
    if not text:
        raise AssistantError("사진에서 글자를 찾지 못했습니다 — 더 밝게 · 반듯하게 찍어 다시 넣어 주세요.")
    most = _photo_max(ctx.config_dir)
    return {"text": text[:most], "lines": len(got.lines), "pages": got.pages, "cut": len(text) > most}


def _prompt(conv: Conversation, names: Names, text: str, attach: str = "", kind: str = "photo") -> str:
    lines = []
    past = conv.turns[-HISTORY_KEEP:]
    if past:
        lines.append("앞의 대화:")
        for t in past:
            who = {"user": "담당자: ", "note": "화면(담당자가 화면 · 단추로 한 일): "}.get(t["role"], "비서: ")
            lines.append(who + names.out(t["text"]))
        lines.append("")
    lines.append("지금 질문: " + names.out(text))
    if attach and kind == "file":
        lines += ["", "함께 보낸 파일 요약(담당자 PC 에서 만든 것 — 칸 이름 · 칸 모양 · 가린 표본만. 파일 자체는 보내지 않았다. "
                      "kafa 가 알아보지 못한 표다. 무엇으로 보이는지, kafa 에서 다음에 무엇을 하면 되는지 알려 주고, "
                      "카드 이용내역처럼 보이면 업무 비서 카드의 '양식 바꾸기'로 바꿀 수 있다고 알려 준다):",
                  "<<<", attach, ">>>"]
    elif attach:
        lines += ["", "함께 보낸 사진의 글자(담당자 PC 에서 읽은 것 — 수임처 · 상호 · 사람 이름 · 주소 · 번호는 가렸고, 글자를 잘못 읽었을 수 있음):",
                  "<<<", attach, ">>>"]
    return "\n".join(lines)


_URL = re.compile(r"https?://[^\s)\]>'\"]+")


def _split_sources(text: str, domains) -> tuple[str, list[dict]]:
    """답 끝의 '출처:' 줄들 → 링크 목록(허용 사이트만). 본문에서는 그 줄을 뗀다."""
    body, srcs = [], []
    for line in text.splitlines():
        urls = _URL.findall(line)
        if urls and line.strip().startswith(("출처", "- http", "http", "* http")):
            for u in urls:
                host = re.sub(r"^https?://", "", u).split("/")[0].lower()
                if any(host == d or host.endswith("." + d) for d in domains):
                    title = line.split(u)[0].strip(" -*:·") or host
                    title = re.sub(r"^출처\s*[:：]?\s*", "", title) or host
                    srcs.append({"url": u, "title": title})
            continue
        body.append(line)
    return "\n".join(body).strip(), srcs


def _run_cli(ctx, cfg: dict, *, system: str, prompt: str, names: Names, ask_id: str) -> dict:
    import os
    import subprocess
    import sys

    from kafa.quiet import hidden
    work = _ask_dir(ctx, ask_id)                         # 질문마다 따로(질문이 끝나면 통째로 지운다 — 실명 목록 names.json 이 남지 않게, 설계 0단계)
    (work / "system.txt").write_text(system, encoding="utf-8")
    (work / "names.json").write_text(json.dumps({"clients": names.clients, "vendors": sorted(names.vendors),
                                                 "tokens": {**names.old, **names.to_token}, "aliases": names.aliases,
                                                 "extra": names.extra},
                                                ensure_ascii=False), encoding="utf-8")
    env = {"KAFA_BASE": str(ctx.base), "KAFA_ASK_DIR": str(work), "KAFA_ASK_ID": ask_id,   # MCP 서버에는 이것만(키 · 다른 환경 값 없이)
           "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
    if ctx.config_dir:
        env["KAFA_CONFIG_DIR"] = str(ctx.config_dir)
    (work / "mcp.json").write_text(json.dumps({"mcpServers": {"kafa": {
        "command": sys.executable, "args": ["-m", "kafa.assistant_mcp"], "env": env}}}, ensure_ascii=False), encoding="utf-8")
    tools = ["WebSearch", "WebFetch"] if cfg["web"] else []
    allowed = ["mcp__kafa"] + (["WebSearch"] + [f"WebFetch(domain:{d})" for d in cfg["domains"]] if cfg["web"] else [])
    args = [find_cli(cfg), "-p", "--output-format", "json", "--system-prompt-file", str(work / "system.txt"),
            "--tools", ",".join(tools), "--strict-mcp-config", "--mcp-config", str(work / "mcp.json"),
            "--allowedTools", *allowed, "--permission-mode", "dontAsk", "--no-session-persistence",
            "--disable-slash-commands"]
    if cfg["model"]:
        args += ["--model", cfg["model"]]
    if cfg["effort"]:
        args += ["--effort", cfg["effort"]]
    try:
        r = subprocess.run(args, input=prompt, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           cwd=str(work), timeout=cfg["timeout"], env=_cli_env(), **hidden())
    except subprocess.TimeoutExpired as e:
        raise AssistantError(f"{cfg['timeout']}초 안에 답이 오지 않았습니다 — 더 짧게 나눠 물어 주세요.") from e
    except OSError as e:
        raise AssistantError(f"Claude Code 를 실행하지 못했습니다({e}).") from e
    try:
        data = json.loads(r.stdout.strip().splitlines()[-1]) if r.stdout.strip() else {}
    except (ValueError, IndexError):
        data = {}
    if not data or data.get("is_error"):
        raw = (str(data.get("result") or data.get("subtype") or "") if data
               else (r.stderr or r.stdout or "").strip() or f"종료 코드 {r.returncode}")
        _log_failure(names, r, raw)
        if data.get("subtype") == "error_max_turns":
            raise AssistantError("일이 길어져 멈췄습니다 — 더 짧게 나눠 물어 주세요.")
        raise AssistantError(explain_failure(names.out(raw)))
    return data


def explain_failure(raw: str) -> str:
    """CLI 가 남긴 글 → 화면에 보일 말(알려진 까닭은 고치는 법까지). 마지막 줄 몇 글자는 그대로 붙인다(점검용)."""
    tail = " ".join(str(raw or "").strip().splitlines()[-3:])[:240]
    low = tail.lower()
    if "git-bash" in low or "git bash" in low or "bash.exe" in low:
        return ("Claude Code 가 Git for Windows 를 찾지 못했습니다 — 설치(winget install -e --id Git.Git) 뒤 kafa 를 다시 켜 주세요. "
                f"[{tail}]")
    if re.search(r"not logged in|log ?in|/login|auth|credential|401|oauth", low):
        return f"Claude 에 로그인되어 있지 않습니다 — 업무 비서 칸의 'Claude 로그인'을 눌러 주세요. [{tail}]"
    if re.search(r"rate.?limit|usage limit|429|overloaded", low):
        return f"사용 한도에 걸렸습니다 — 잠시 뒤 다시 물어 주세요. [{tail}]"
    if re.search(r"mcp", low):
        return f"kafa 도구(MCP)를 붙이지 못했습니다 — 업무 비서 '점검'을 눌러 주세요. [{tail}]"
    return f"Claude Code 가 답하지 못했습니다 — 업무 비서 '점검'을 눌러 보세요. [{tail}]"


def _log_failure(names: Names, r, raw: str) -> None:
    """실패를 이 PC 의 기록(_내부/kafa-app.log)에 — 이름 · 번호는 가려서."""
    import logging
    logging.getLogger("kafa.screen").warning(
        "업무 비서 CLI 실패(종료 %s): %s | stderr: %s", getattr(r, "returncode", "?"), names.out(raw)[:500],
        names.out(str(getattr(r, "stderr", "") or ""))[-800:])


def diagnose(ctx) -> list[dict]:
    """업무 비서 점검 — 한 단계씩 해 보고 어디서 막히는지([{step, ok, detail}]). 막힌 단계에서 멈춘다.
    ① Claude Code 찾기 ② 버전 ③ 로그인 ④ kafa 도구(MCP 서버)를 이 PC 에서 직접 ⑤ 아주 짧은 질문(도구 한 번)."""
    import os
    import subprocess
    import sys

    from kafa.quiet import hidden
    cfg = settings(ctx.config_dir)
    out: list[dict] = []

    def add(step, ok, detail=""):
        out.append({"step": step, "ok": bool(ok), "detail": str(detail)[:300]})
        return ok
    try:
        cli = find_cli(cfg)
    except AssistantError as e:
        add("Claude Code 찾기", False, e)
        return out
    add("Claude Code 찾기", True, cli)
    try:
        r = subprocess.run([cli, "--version"], capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=30, **hidden())
        if not add("버전", r.returncode == 0, (r.stdout or r.stderr).strip()):
            return out
    except (OSError, subprocess.TimeoutExpired) as e:
        add("버전", False, e)
        return out
    _LOGIN_OK.pop(cli, None)
    _LOGIN_NO.pop(cli, None)
    if not add("로그인", login_status(cfg), "" if login_status(cfg) else "로그인되어 있지 않습니다 — 'Claude 로그인'을 눌러 주세요"):
        return out
    try:                                                    # kafa 도구 서버를 이 PC 에서 직접 — 시작 · 도구 목록
        msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}]
        r = subprocess.run([sys.executable, "-m", "kafa.assistant_mcp"], input="\n".join(json.dumps(m) for m in msgs) + "\n",
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
                           cwd=str(_work_dir(ctx)), env={**os.environ, "KAFA_BASE": str(ctx.base), "KAFA_ASK_DIR": str(_work_dir(ctx)),
                                                          "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}, **hidden())
        n = sum(len((json.loads(x).get("result") or {}).get("tools") or []) for x in r.stdout.splitlines() if x.strip())
        if not add("kafa 도구", n > 0, f"도구 {n}개 · {sys.executable}" if n else (r.stderr or r.stdout).strip()[-300:]):
            return out
    except (OSError, ValueError, subprocess.TimeoutExpired) as e:
        add("kafa 도구", False, e)
        return out
    names = Names(_clients(ctx), _vendors(ctx))
    try:
        data = _run_cli(ctx, cfg, system=system_prompt(date.today(), web=False),
                        prompt="점검입니다. list_schedule 도구를 한 번 부른 뒤 '됨' 한 단어로만 답하세요.",
                        names=names, ask_id="check")
        add("짧은 질문", True, str(data.get("result") or "").strip()[:80])
    except AssistantError as e:
        add("짧은 질문", False, e)
    finally:
        _drop_ask_dir(ctx, "check")
    return out


def _read_proposals(ctx, conv: Conversation, ask_id: str) -> list[Proposal]:
    """MCP 서버(kafa/assistant_mcp.py)가 이번 질문에서 만든 제안 — 이 PC 의 파일로 건너온다. 등급 · 단추 · 실행 자리는 파일의 값이 아니라
    등록부(kafa/assistant_ops.py)로 다시 정한다(설계 1-3 — 카드 글은 AI 가 아니라 서버가)."""
    import time as _time

    from kafa.assistant_ops import OpsError, card, raise_level
    out = []
    for f in (_work_dir(ctx) / str(ask_id) / f"{ask_id}.jsonl", _work_dir(ctx) / f"{ask_id}.jsonl"):
        if not f.exists():
            continue
        for line in f.read_text(encoding="utf-8").splitlines():
            try:
                d = json.loads(line)
                tool = str(d["tool"])
                extra = card(tool, ctx.config_dir)
                args = d.get("args") or {}
                text = str(d.get("text") or "")
                if tool in TASK_TOOLS:                 # 카드 글 · 값 때문에 오르는 등급 · 지문은 이 PC(앱)에서 다시
                    args = _tasks.check(tool, args, ctx)
                    text = _tasks.describe(tool, args, ctx)
                    extra["level"] = raise_level(extra["level"], _tasks.level(tool, args, ctx))
                    extra["verb"] = _tasks.verb(tool, args, ctx) or extra["verb"]
                    extra["warn"], extra["yes"] = _tasks.warn(tool, args, ctx), _tasks.yes_label(tool, args, ctx)
                fp = _tasks.fingerprint(tool, args, ctx) if tool in TASK_TOOLS else ""
            except Exception:  # noqa: BLE001 — 카드 하나를 못 만들어도 답은 보인다(깨진 파일 · 지운 대상 …)
                continue
            p = Proposal(id=str(d["id"]), tool=tool, args=args, text=text, made=_time.time(), fp=fp, **extra)
            conv.proposals[p.id] = p
            out.append(p)
        f.unlink(missing_ok=True)
    return out


def ask(ctx, conv: Conversation, text: str, *, now: datetime | None = None, runner=None, attach: str = "",
        attach_kind: str = "photo", keep=(), fixes=(), helper=None, shown: str = "") -> dict:
    """질문 하나 → {"text", "sources", "proposals"}. 이 PC 의 Claude Code CLI(구독 로그인)가 답한다.
    runner: 시험에서 CLI 대신(system, prompt, names, ask_id → CLI 의 json 결과)."""
    from kafa.office import load_name
    text = " ".join(str(text or "").split())[:2000]
    attach = "\n".join(ln.rstrip() for ln in str(attach or "").splitlines() if ln.strip())
    from kafa.security import has_secret
    if has_secret(text) or has_secret(attach):      # 키를 대화로 보내지 않는다 — 대화 기록에 남고 다음 질문마다 다시 간다(키 유출 검토)
        raise AssistantError("AI 키처럼 보이는 글이 있어 보내지 않았습니다 — 키는 관리 › 설정 › AI 칸에만 넣어 주세요. "
                             "이미 다른 곳에 붙여넣으셨다면 키를 새로 만들어 바꾸시는 것이 안전합니다.")
    names = conv.names(ctx, keep=[str(w)[:30] for w in (keep or [])][:10])   # 이 대화의 번호표(대화 동안 같은 번호)
    bare = text                                         # 수임처 이름 자체는 지우고 본다 — '갈비왕 2호점'의 '갈비왕'이 별칭으로 보이지 않게(검토 후속)
    for n in sorted((str(x) for x in (names.to_token or {})), key=len, reverse=True):
        if len(n) >= 2:
            bare = bare.replace(n, "□")
    kept = set(getattr(names, "keep", ()) or ())
    fixes = list(fixes or []) + [f"{w} → {c} · 기억" for w, c in (names.aliases or {}).items()   # 기억한 별칭으로 알아들은 것도 말풍선에(네 번째 써 보기)
                                 if len(w) >= 2 and w not in kept and re.search(rf"(?<![가-힣A-Za-z0-9]){re.escape(w)}", bare)
                                 and not any(str(f).startswith(w + " →") for f in (fixes or []))][:5]
    back = {tok: n for n, tok in (names.to_token or {}).items()}
    for v in sorted(getattr(names, "vendors", ()) or (), key=len, reverse=True):   # 거래처 이름 속 글자는 별칭으로 보지 않는다(검토 후속 — '가나마트'의 '가나')
        if len(v) >= 2:
            bare = bare.replace(v, "□")
    for w, tok in list((conv.retired or {}).items()):   # 다른 요청이 바꿀 수 있어 복사해서 돈다        # 설정에서 지운 별칭 · 옛 이름 — 이 대화에서는 계속 그 수임처로 읽는다(표시는 해 둔다 — 네 번째 확인)
        c = back.get(tok)
        if (c and len(w) >= 2 and w != c and w not in (names.aliases or {}) and w not in kept
                and re.search(rf"(?<![가-힣A-Za-z0-9]){re.escape(w)}", bare) and not any(str(f).startswith(w + " →") for f in fixes)):
            fixes.append(f"{w} → {c} · " + ("옛 이름" if w in (getattr(names, "old", {}) or {}) else "이 대화에서만"))
    if attach:                                       # 화면에서 고친 글도 보내기 전에 한 번 더 가린다(파일 요약은 이미 가린 모양 — 이름 · 번호만 다시)
        nm = names
        attach = (nm.out(attach) if attach_kind == "file" else nm.out(mask_photo(attach, ctx.config_dir)))[:_photo_max(ctx.config_dir)]
    kind = "file" if attach_kind == "file" else "photo"
    if not text and attach:
        text = ("함께 보낸 파일이 무엇인지, 다음에 무엇을 하면 되는지 알려 주세요." if kind == "file"
                else "함께 보낸 사진의 내용을 쉽게 알려 주고, 할 일이 있으면 알려 주세요.")
    if not text:
        raise AssistantError("물어볼 말을 적어 주세요.")
    cfg = settings(ctx.config_dir)
    if not cfg["enabled"]:
        raise AssistantError("업무 비서가 꺼져 있습니다(설정 assistant.enabled).")
    today = (now or datetime.now()).date()
    try:
        office = str(load_name() or "")
    except Exception:  # noqa: BLE001
        office = ""
    system = system_prompt(today, names.out(office), web=cfg["web"], domains=cfg["domains"], rules=cfg["office_rules"])
    ask_id = "a" + uuid.uuid4().hex[:10]
    with conv.lock:
        prompt = _prompt(conv, names, text, attach, kind)
        if helper is False:                          # 화면만 아는 것 — 도우미가 없으면 기초정보 카드 단추가 다르다(네 번째 확인)
            prompt += "\n\n화면 상태: 이 PC 에 kafa 도우미가 없거나 옛 판이다 — 기초정보 카드의 단추는 '열기'가 아니라 '설치 순서 보기'다."
        runner = runner or getattr(ctx, "assistant_runner", None)
        try:
            data = (runner(system, prompt, names, ask_id) if runner
                    else _run_cli(ctx, cfg, system=system, prompt=prompt, names=names, ask_id=ask_id))
            made = _read_proposals(ctx, conv, ask_id)
        finally:
            _drop_ask_dir(ctx, ask_id)
    answer = names.back(str(data.get("result") or "")).strip()
    answer, sources = _split_sources(answer, cfg["domains"])
    answer = re.sub(r"\n{3,}", "\n\n", answer)
    seen, uniq = set(), []
    for s_ in sources:
        if s_["url"] not in seen:
            seen.add(s_["url"])
            uniq.append(dict(s_))
    titles: dict[str, int] = {}                           # 이름이 같은 출처는 (1) · (2)로 가른다(다섯 번째 써 보기 — 같은 이름이 두 번 보였다)
    for s_ in uniq:
        titles[str(s_.get("title") or "")] = titles.get(str(s_.get("title") or ""), 0) + 1
    count: dict[str, int] = {}
    for s_ in uniq:
        t = str(s_.get("title") or "")
        if t and titles[t] > 1:
            count[t] = count.get(t, 0) + 1
            s_["title"] = f"{t} ({count[t]})"
    props = [{"id": p.id, "tool": p.tool, "text": p.text, "verb": p.verb, "level": p.level, "run_at": p.run_at, "warn": p.warn, "yes": p.yes,
              "client": str(p.args.get("client") or "")}              # 화면에만(업로드본 카드 '다시 열기' — 세 번째 써 보기)
             for p in made]
    if not made and _CLAIMED_RE.search(answer):
        answer += "\n(아직 아무것도 바꾸지 않았습니다 — 바꾸는 일은 확인 카드의 단추를 눌러야 됩니다.)"   # '했다고 말하기' 막기(설계 1-3 ⑦)
    from kafa.assistant_ops import problem
    bad = problem(ctx.config_dir)
    if bad:                                           # 설정이 틀려 바꾸는 일을 모두 꺼 둠 — 담당자가 알도록
        answer += f"\n(업무 비서 설정 오류로 바꾸는 일은 꺼 두었습니다 — {bad})"
    what = "파일 요약" if kind == "file" else "사진 글자"
    conv.turns.append({"role": "user", "text": text + (f"\n[{what} {len(attach.splitlines())}줄 함께 보냄]" if attach else ""),
                       **({"fixes": [str(x)[:60] for x in fixes][:10]} if fixes else {}),   # 칩에서 고친 말(화면에만 — AI 에게는 가지 않음)
                       **({"shown": str(shown)[:2000] + (f"\n[{what} {len(attach.splitlines())}줄 함께 보냄]" if attach else "")} if shown else {})})   # 쓴 그대로(말풍선에만 — AI 에게는 가지 않음)
    conv.turns.append({"role": "assistant", "text": answer, "sources": uniq, "proposals": props})
    return {"text": answer, "sources": uniq, "proposals": props}


# 바꾸는 일을 '했다'고 끝맺는 말 — 확인 · 처리 상황을 알리는 '확인했습니다' · '처리했습니다'는 넣지 않는다(검토 후속)
_CLAIMED_RE = re.compile(r"((추가|등록|삭제|예약|변경|취소|적용|저장)(했|하였)습니다|(넣었|옮겼|지웠|바꿨|바꾸었|만들었|고쳤)습니다)"
                         r"\s*[.!]?\s*$")


MAP_SYSTEM = """너는 세무사무실 프로그램 kafa 의 표 양식 도우미다. 담당자가 넣은 표의 '가린 요약'(칸 이름 · 칸 모양 · 가린 표본)을 보고
그 표를 다른 양식으로 바꿀 '칸 대응표'만 정한다. 표의 실제 값은 볼 수 없고, 바꾸기는 담당자 PC 의 프로그램이 한다.
반드시 JSON 하나만 답한다(설명 문장 · 코드 · 수식 금지). 칸은 요약에 나온 이름 'C1', 'C2' … 로만 가리킨다.
모양: {"target": "statement" 또는 "columns",
 "columns": [{"to": 대상 칸 이름, "from": "C번호"}],
 "negate": {"from": "C번호", "equals": [이 값이면 금액을 음수로(취소 · 환불)]} 또는 null,
 "filter": {"from": "C번호", "equals": [이 값인 줄만 남김]} 또는 null,
 "confidence": 0~1, "note": 담당자에게 한 줄(한국어)}
target "statement"(카드사 이용내역 표준 — 개인카드 넣기 · 대행사 조회가 읽는다): to 는 날짜 · 금액 · 가맹점 · 승인번호 · 카드 · 사업자번호 중에서,
날짜 · 금액은 꼭. target "columns"(담당자가 원하는 칸만 고른 새 엑셀): to 는 새 칸 이름, 순서대로. 모르겠으면 그 칸은 빼고 confidence 를 낮춘다."""


def map_columns(ctx, conv: Conversation, summary: str, target: str, request: str = "", *, runner=None) -> dict:
    """양식 바꾸기의 칸 대응만 AI 에게(파일 넣기 3단계). 보내는 것은 화면이 보인 가린 요약(한 번 더 가림) · 바꿀 양식 · 담당자 요청뿐.
    돌려주는 것은 AI 답의 JSON(검사는 kafa/screen/file_ai.validate 가)."""
    from kafa.screen.file_ai import FileAIError, parse_ai
    cfg = settings(ctx.config_dir)
    if not cfg["enabled"]:
        raise AssistantError("업무 비서가 꺼져 있습니다(설정 assistant.enabled).")
    names = conv.names(ctx)
    body = "\n".join(ln.rstrip() for ln in str(summary or "").splitlines() if ln.strip())
    body = names.out(body)[:_photo_max(ctx.config_dir)]   # 요약은 이미 가린 모양 — 이름 · 번호만 다시(칸 설명이 (가림)으로 바뀌지 않게, 검토 후속)
    if not body:
        raise AssistantError("보낼 표 요약이 없습니다.")
    want = "statement" if target != "columns" else "columns"
    req = names.out(" ".join(str(request or "").split())[:500])
    prompt = "\n".join([f"바꿀 양식: {want}", f"담당자 요청: {req or '(없음)'}", "표 요약:", "<<<", body, ">>>"])
    with conv.lock:
        runner = runner or getattr(ctx, "assistant_runner", None)
        ask_id = "m" + uuid.uuid4().hex[:10]
        try:
            data = (runner(MAP_SYSTEM, prompt, names, ask_id) if runner
                    else _run_cli(ctx, {**cfg, "web": False}, system=MAP_SYSTEM, prompt=prompt, names=names, ask_id=ask_id))
        finally:
            _drop_ask_dir(ctx, ask_id)
    try:
        got = parse_ai(names.back(str(data.get("result") or "")))
    except FileAIError as e:
        raise AssistantError(str(e)) from e
    if isinstance(got, dict) and want == "statement":
        got["target"] = "statement"
    return got


def _settle_twins(conv: Conversation, p: Proposal, done: str) -> list[str]:
    """같은 일(같은 도구 · 같은 값)의 다른 열린 카드를 '이미 했습니다'로 닫는다 — 대화에 남은 옛 카드를 다시 눌러 또 처리했다(두 번째 써 보기).
    닫은 카드 id 목록(화면 대화 기록도 같이 고치게)."""
    closed = []
    every = p.tool == "propose_prepare" and not p.args.get("client")   # 모든 수임처 처리는 한 곳 처리 카드도 닫는다(네 번째 써 보기)
    pressed = getattr(p, "pressed", None)
    for q in conv.proposals.values():
        later = pressed is not None and getattr(q, "made", 0) > pressed   # 누른 뒤에 만든 카드(새 파일일 수 있다)는 그대로
        if q is not p and not q.done and q.tool == p.tool and (q.args == p.args or (every and not later)):
            ids = list(conv.proposals)                    # 만든 순서(다시 확인하면 made 가 새로 바뀐다 — 검토 후속)
            where = "아래 카드에서" if ids.index(q.id) < ids.index(p.id) else "위 카드에서"   # 어느 카드인지(네 번째 써 보기)
            q.done, q.refused = done.replace("다른 카드에서", where), True
            closed.append(q.id)
    for t in conv.turns:
        for d in t.get("proposals") or []:
            if d.get("id") in closed:
                d["done"] = conv.proposals[d["id"]].done if d["id"] in conv.proposals else done
    return closed


def add_note(ctx, conv: Conversation, pid: str, text: str) -> dict:
    """화면에서 한 일(카드 → 기존 기능)의 결과 한 줄을 대화에 남긴다 — 다음 질문에서 비서가 결과를 안다(설계 4장 4단계 '시스템 턴').
    그 대화에서 적용한(누른) 화면 실행 카드에만, 한 번만, 300자까지(보낼 때는 다른 글처럼 가린다)."""
    from kafa.assistant_ops import REGISTRY
    p = conv.proposals.get(str(pid))
    op = REGISTRY.get(p.tool) if p is not None else None
    if p is None or op is None or op.run_at != "screen" or not p.done or p.refused:
        raise AssistantError("그 카드의 결과를 적을 수 없습니다.")
    if getattr(p, "noted", False):
        return {"ok": True, "already": True}
    line = " ".join(str(text or "").split())[:300] or "끝났습니다"
    p.noted = True
    failed = (line.startswith(("멈춤", "못 ", "처리하지 못", "처리하지 않", "하지 못", "열지 못", "읽지 못", "묻지 못"))
              or "못 함" in line)                       # 일부만 됨(처리는 함 · AI 묻기는 못 함)도 성공 색으로 보이지 않게(검토 후속)
    opened = line.startswith("확인 창을 열었음")          # 업로드본 — 창만 열었다(만든 것이 아니다, 두 번째 써 보기)
    partial = failed and not line.startswith(("멈춤", "못 ", "처리하지 못", "처리하지 않", "하지 못", "열지 못", "읽지 못", "묻지 못"))
    p.done = ("일부 못 끝남 — " if partial else "못 끝남 — " if failed else "" if opened else "끝남 — ") + line   # 일부만 실패는 노랑(네 번째 써 보기)   # 카드 안에도 결과를('화면에서 합니다'로 남아 하는 중처럼 보였다)
    conv.turns.append({"role": "note", "text": f"{p.text.splitlines()[0]} → {line}", "card": True})   # 비서에게 가는 기록(화면에는 카드 안 결과만)
    if not failed and not opened:                   # 실제로 끝났을 때만 같은 일 카드를 닫는다(실패 · 창만 연 것은 아님 — 검토 후속)
        _settle_twins(conv, p, f"같은 일을 다른 카드에서 이미 했습니다({datetime.now().strftime('%H:%M')})")
    return {"ok": True, "done": p.done, "failed": failed}


_APPLY_GUARD = threading.Lock()                 # 두 번 눌러도 한 번만 — 제안마다 busy 표시를 이 잠금 안에서 본다


def confirm(ctx, conv: Conversation, pid: str, ok: bool = True) -> dict:
    """담당자가 카드 단추를 눌렀다. 유효 시간이 지났으면 거절 · 그 사이 자료가 바뀌었으면 카드를 새로 고쳐 다시 묻고(recheck) ·
    화면 단추가 잠금을 잡는 일이면 비차단으로 잡고(다른 작업 중이면 기다리지 않고 알림) · 결과를 적용 기록에 남긴다(설계 4장 2단계)."""
    import time as _time

    from kafa.assistant_ops import REGISTRY, enabled
    p = conv.proposals.get(str(pid))
    if p is None:
        raise AssistantError("그 제안을 찾지 못했습니다(프로그램을 다시 켜면 제안이 사라집니다) — 다시 말해 주세요.")
    with _APPLY_GUARD:
        if p.done and p.refused:
            raise AssistantError(p.done)
        if p.done:
            return {"ok": True, "message": p.done, "already": True}
        if p.busy:
            raise AssistantError("그 카드는 지금 적용하는 중입니다 — 잠시만 기다려 주세요.")
        if not ok:
            p.done = "취소했습니다"
            return {"ok": True, "message": p.done}
        minutes = settings(ctx.config_dir)["proposal_minutes"]
        if p.made and minutes > 0 and _time.time() - p.made > minutes * 60:
            p.done, p.refused = f"카드를 만든 지 {minutes}분이 지나 적용하지 않았습니다 — 다시 말해 주세요.", True
            _log_apply(ctx, p, p.done, ok=False)
            raise AssistantError(p.done)
        p.busy = True
        p.pressed = _time.time()                       # 누른 때 — 모두 처리로 한 곳 카드를 닫을 때, 그 뒤에 만든 카드는 닫지 않게(검토 후속)
    try:
        if not enabled(p.tool, ctx.config_dir):       # 제안 뒤에 설정에서 끄거나 '사람만'으로 올렸으면 적용하지 않는다
            raise AssistantError("그 일은 지금 설정에서 꺼져 있거나 사람만 하는 일입니다 — 화면에서 직접 해 주세요.")
        if p.tool in TASK_TOOLS:                       # 그 사이 자료가 바뀌었나(파일을 더 넣음 · 계정표가 바뀜 …)
            now_fp = _tasks.fingerprint(p.tool, p.args, ctx)
            if now_fp != p.fp:
                return _recheck(ctx, p)
        op = REGISTRY.get(p.tool)
        lock = getattr(ctx, "lock", None) if op is not None and op.lock else None
        if lock is not None and not lock.acquire(blocking=False):
            raise AssistantError("다른 작업이 진행 중입니다 — 끝난 뒤 다시 눌러 주세요.")
        try:
            p.done = apply(ctx, p)
        finally:
            if lock is not None:
                lock.release()
    except AssistantError as e:
        _log_apply(ctx, p, str(e), ok=False)
        raise
    except Exception as e:  # noqa: BLE001 — 쉬운 말로(설계 0단계)
        from kafa.desk import DeskError
        from kafa.screen.actions import ActionError
        domain = isinstance(e, (ValueError, ActionError, DeskError))       # ScheduleError · TaskError · ActionError · DeskError — 화면에 그대로 보일 말
        settled = isinstance(e, _tasks.TaskError)     # 자료가 그렇다(다시 눌러도 같다) — 잠근다. 파일이 열려 있음 · 인터넷 같은 것은 다시 누를 수 있게(검토 후속)
        msg = (str(e) if domain
               else f"적용하지 못했습니다 — 파일을 쓰지 못했습니다({type(e).__name__}). 잠시 뒤 다시 눌러 주세요." if isinstance(e, OSError)
               else f"적용하지 못했습니다({type(e).__name__}).")
        if settled:                                   # 다시 눌러도 같은 까닭 — 카드 안에 결과로 남기고 잠근다(써 보기 점검: 실패가 화면 맨 위에만 떴다)
            p.done, p.refused = f"못 했습니다 — {msg}", True
        _log_apply(ctx, p, msg, ok=False)
        raise AssistantError(p.done if settled else msg) from e
    finally:
        p.busy = False
    _log_apply(ctx, p, p.done, ok=True)
    if p.run_at == "server":
        _settle_twins(conv, p, f"같은 일을 다른 카드에서 이미 했습니다({datetime.now().strftime('%H:%M')})")
    out = {"ok": True, "message": p.done, **{k: v for k, v in (p.extra or {}).items() if k in ("changed_keys", "reviewed_back")}}
    if p.run_at == "screen":                          # 화면이 허락표(runDirective)로 기존 기능을 부른다 — 등록부에 적은 값만 넘긴다
        keep = (op.args if op is not None else ()) or ()
        out["directive"] = {"screen": p.screen, "args": {k: v for k, v in p.args.items() if k in keep}}
    return out


def _recheck(ctx, p: Proposal) -> dict:
    """지문이 바뀜 — 카드 글 · 등급 · 지문을 지금 자료로 다시 만들어 화면에 돌려준다(적용하지 않음). 대상이 없어졌으면 그만둔다."""
    import time as _time

    from kafa.assistant_ops import card, raise_level
    try:
        args = _tasks.check(p.tool, p.args, ctx)
        text = _tasks.describe(p.tool, args, ctx)
        lvl = raise_level(card(p.tool, ctx.config_dir)["level"], _tasks.level(p.tool, args, ctx))
    except (ValueError, AssistantError) as e:
        p.done, p.refused = f"그 사이 자료가 바뀌어 적용하지 않았습니다 — {e}", True
        raise AssistantError(p.done) from e
    if p.tool == "propose_prepare" and args.get("client") and not _tasks._fresh_count(ctx, args["client"]) \
            and not _tasks._file_count(ctx, args["client"]):
        # 새로 고쳐 보니 할 일이 없다(업로드본을 만들어 받은 파일이 없다) — 다시 누르게 하지 않고 회색으로 닫는다(다섯 번째 써 보기)
        p.done, p.refused = "처리할 것이 없습니다 — 받은 파일이 없습니다(업로드본을 만들어 보관한 곳일 수 있습니다)", True
        _log_apply(ctx, p, p.done, ok=False)
        return {"ok": False, "closed": True, "message": p.done, "done": p.done}
    p.args, p.text, p.level, p.fp, p.made = args, text, lvl, _tasks.fingerprint(p.tool, args, ctx), _time.time()
    p.verb = _tasks.verb(p.tool, args, ctx) or card(p.tool, ctx.config_dir)["verb"]
    p.warn, p.yes = _tasks.warn(p.tool, args, ctx), _tasks.yes_label(p.tool, args, ctx)
    return {"ok": False, "recheck": True, "text": p.text, "level": p.level, "verb": p.verb, "warn": p.warn, "yes": p.yes,
            "message": "그 사이 자료가 바뀌어 카드를 새로 고쳤습니다 — 맞으면 다시 눌러 주세요."}


APPLY_LOG = "업무비서_기록.jsonl"
APPLY_LOG_KEEP = 1000


def _log_apply(ctx, p: Proposal, result: str, *, ok: bool) -> None:
    """적용 기록 — 언제 · 무엇을 · 결과(이 PC 의 _내부 에만, 실명 그대로 — 밖으로 보내지 않는다). 최근 1000줄만 둔다."""
    try:
        f = _paths(ctx).internal / APPLY_LOG
        line = json.dumps({"at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "tool": p.tool, "level": p.level,
                           "args": p.args, "text": p.text, "ok": ok, "result": result}, ensure_ascii=False)
        with open(f, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
        lines = f.read_text(encoding="utf-8").splitlines()
        if len(lines) > APPLY_LOG_KEEP * 1.2:
            f.write_text("\n".join(lines[-APPLY_LOG_KEEP:]) + "\n", encoding="utf-8")
    except OSError:
        pass
