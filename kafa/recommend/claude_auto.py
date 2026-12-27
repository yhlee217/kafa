"""AI 자동 묻기 — 처리하기가 만든 질문지를 Claude API 로 바로 보내 답을 받는다(사람이 붙여넣지 않게).

- 보내는 것은 수동 방식 때 Claude 앱에 올리던 질문지 그대로다: 업태 · 종목 · 품명(가맹점명 · 긴 숫자는 가림) ·
  유형과 허용 계정 목록. 거래처 · 사업자번호 · 금액은 질문지에 처음부터 없다(host_picks.py).
- 키는 이 PC 에만 둔다(~/.kafa/claude_api_key, 0600). 화면 · 기록에는 앞 · 뒤 몇 글자만 보인다.
  환경변수 ANTHROPIC_API_KEY 가 있으면 그것도 쓴다(등록한 키가 먼저).
- 답은 구조화 출력(JSON 스키마)으로 받고, 검증 · 반영은 수동 방식과 같은 길(merge_answers)로 한다 —
  질문지에 없는 id · 허용되지 않은 계정 · 낮은 확신은 그대로 걸러진다.
- 판단 기준은 docs/cowork_ask.md 의 '판단 기준'(담당자 확인)을 그대로 쓴다.
설정: config/rules.yaml recommend.auto (모델 · effort · 한 번에 묻는 수 · 대체 모델). 기본 Haiku 5.5(사용자 결정 — 요금).
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

KEY_FILE = "claude_api_key"
API_BASE = "https://api.anthropic.com"

ANSWER_SCHEMA = {
    "type": "object",
    "properties": {
        "answers": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "code": {"anyOf": [{"type": "integer"}, {"type": "null"}]},
                    "confidence": {"type": "number"},
                    "why": {"type": "string"},
                },
                "required": ["id", "code", "confidence", "why"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["answers"],
    "additionalProperties": False,
}


class ClaudeKeyError(ValueError):
    """화면에 그대로 보여 줄 말. why — 까닭 갈래(key 키 틀림 · permission 권한/결제 · busy 사용량 한도(잠깐) · network 인터넷 ·
    server AI 쪽 · none 키 없음). 키가 틀렸다고 남기는 것은 key · permission 뿐이다(busy 는 잠시 뒤 다시 — 검토 뒤 고침).
    화면이 실패 글의 '키' 낱말로 갈래를 짐작해, 결제 문제에도 '키를 지우고 다시 등록'이라 했다(여덟 번째 써 보기 낮음)."""

    def __init__(self, message: str = "", why: str = ""):
        super().__init__(message)
        self.why = why


# ── 키 ──

def key_path() -> Path:
    from kafa.config_loader import local_clients_path
    return local_clients_path().with_name(KEY_FILE)


def load_key() -> str | None:
    p = key_path()
    if p.exists():
        k = p.read_text(encoding="utf-8").strip()
        if k:
            return k
    return os.environ.get("ANTHROPIC_API_KEY") or None


def check_key(key: str) -> str:
    """붙여넣은 키의 모양만 본다(저장하지 않음) — 빈칸을 뗀 키. 틀리면 ClaudeKeyError."""
    k = re.sub(r"\s+", "", str(key or ""))
    # 까닭을 나눠 알린다 — 시작 글자 · 쓸 수 없는 글자 · 길이(전체 써 보기 낮음: 짧은 키에 '시작합니다'가 나왔다). 낱말은 'AI 키'
    if not k:                                            # 빈 칸이면 할 일만(아홉 번째 써 보기 낮음)
        raise ClaudeKeyError("AI 키를 붙여넣어 주세요.")
    if not k.startswith("sk-ant-"):
        raise ClaudeKeyError("AI 키는 'sk-ant-'로 시작합니다. 받은 키 전체를 그대로 붙여넣어 주세요.")
    if not re.fullmatch(r"[A-Za-z0-9_\-]+", k):           # 키는 영문 · 숫자 · '-' · '_'만 — 한글 · 빈칸이 섞이면 받지 않는다(전체 써 보기)
        raise ClaudeKeyError("AI 키에 쓸 수 없는 글자(한글 · 빈칸 등)가 섞여 있습니다. 받은 키 그대로 붙여넣어 주세요.")
    if len(k) < 24:
        raise ClaudeKeyError("AI 키가 너무 짧습니다 — 일부만 복사된 것 같습니다. 받은 키 전체를 붙여넣어 주세요.")
    return k


def save_key(key: str) -> str:
    k = check_key(key)
    p = key_path()
    if _in_repo(p):                                   # 저장소 · 작업 폴더 안에는 두지 않는다(올라가거나 함께 복사되지 않게 — 키 유출 검토)
        raise ClaudeKeyError("키를 둘 곳이 프로그램 폴더 안이라 저장하지 않았습니다 — 아드님께 알려 주세요(KAFA_CLIENTS 설정 확인).")
    p.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(p.parent, 0o700)                     # 폴더도 본인만(Windows 는 사용자 폴더 권한 그대로)
    except OSError:
        pass
    # 처음부터 본인만 읽을 수 있는 임시 파일에 쓰고 바꿔 넣는다 — 잠깐이라도 다른 사용자가 읽을 수 있게 만들지 않는다
    tmp = p.with_name(p.name + ".tmp")
    tmp.unlink(missing_ok=True)
    try:
        fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(k)
        os.replace(tmp, p)
    except OSError as e:
        raise ClaudeKeyError("키를 저장하지 못했습니다 — 키 파일을 다른 프로그램이 쓰는 중일 수 있습니다. 잠시 뒤 다시 눌러 주세요.") from e
    finally:
        tmp.unlink(missing_ok=True)                   # 실패해도 키가 든 임시 파일을 남기지 않는다(검토 후속)
    return mask_key(k)


def _in_repo(p: Path) -> bool:
    """그 자리가 kafa 프로그램 폴더(이 저장소) 안인가 — 홈 폴더가 다른 git 저장소인 PC 에서 막히지 않게 이 저장소만 본다(검토 후속)."""
    root = Path(__file__).resolve().parents[2]
    try:
        p.resolve().relative_to(root)
    except ValueError:
        return False
    return True


def remove_key() -> None:
    key_path().unlink(missing_ok=True)
    key_path().with_name(KEY_FILE + ".tmp").unlink(missing_ok=True)


def mask_key(k: str | None) -> str:
    if not k:
        return ""
    return k[:7] + "…" + k[-4:]


def key_status() -> dict:
    saved = key_path().exists()
    k = load_key()
    return {"has_key": bool(k), "masked": mask_key(k), "from": "등록" if saved else ("환경변수" if k else "")}


# ── 묻기 ──

def settings(config_dir: str | None = None) -> dict:
    from kafa.config_loader import load_rules
    cfg = ((load_rules(config_dir).get("recommend") or {}).get("auto") or {})
    fb = str(cfg.get("fallbacks") or "none").strip().lower()
    return {"enabled": bool(cfg.get("enabled", True)), "model": cfg.get("model", "claude-haiku-5-5"),
            "effort": cfg.get("effort", "medium"), "chunk": int(cfg.get("chunk", 60)),
            "max_tokens": int(cfg.get("max_tokens", 16000)),
            "fallbacks": None if fb in ("", "none", "off", "false") else fb}


def judgment_rules() -> str:
    """docs/cowork_ask.md 의 '판단 기준'(담당자 확인 내용) — 수동 방식의 붙여넣을 말과 같은 것."""
    doc = Path(__file__).resolve().parents[2] / "docs" / "cowork_ask.md"
    if not doc.exists():
        return ""
    m = re.search(r"## 판단 기준[^\n]*\n(.*?)(?:\n## |\Z)", doc.read_text(encoding="utf-8"), re.DOTALL)
    return m.group(1).strip() if m else ""


def system_prompt() -> str:
    rules = judgment_rules()
    return (
        "당신은 한국 세무사 사무실의 신용카드 매입 전표 분류를 돕는다. 질문마다 가맹점의 업태 · 종목 · 품명 · "
        "과세유형만 주어진다(거래처 이름 · 사업자번호 · 금액은 일부러 뺐다). 각 질문에 대해 이 카드 결제가 "
        "회계상 어떤 비용(차변계정)인지 accounts 목록에서 하나를 골라 code 에 그 계정코드를 적는다.\n"
        "- 판단이 서지 않으면 code 를 null(모름)로 둔다. 추측으로 채우지 않는다 — 모름은 담당자가 직접 본다.\n"
        "- confidence 는 0~1 로 솔직하게 적는다. 0.5 미만은 적용되지 않는다.\n"
        "- why 는 한국어 한 줄 근거(업종 · 품명 근거).\n"
        "- 모든 질문에 하나씩, 질문의 id 를 그대로 써서 답한다.\n"
        "- 질문에 note 가 있으면 담당자가 그 수임처에 대해 적은 지시다. 그 질문에 한해 판단 기준보다 먼저 따른다.\n"
        + (f"\n판단 기준(담당자 확인):\n{rules}\n" if rules else "")
    )


@dataclass
class AutoResult:
    asked: int = 0
    answered: int = 0
    unknown: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    errors: list = field(default_factory=list)
    answers: list = field(default_factory=list)

    def line(self) -> str:
        s = f"AI(API)에게 {self.asked}가지를 물어 {self.answered}가지 답 · 판단 불가 {self.unknown}가지"
        if self.errors:
            s += f" · 문제 {len(self.errors)}건({self.errors[0]})"
        return s


def _client(key: str):
    try:
        import anthropic
    except ImportError as e:
        raise ClaudeKeyError("AI 연결 기능이 설치되지 않았습니다(pip install -e . 를 다시 해 주세요).") from e
    return anthropic.Anthropic(api_key=key, base_url=API_BASE)   # 보내는 곳 고정 — 남은 ANTHROPIC_BASE_URL 로 키가 가지 않게(키 유출 검토)


def _final_text(response) -> str:
    """응답의 JSON 글 — 대체 모델로 넘어간 경우(fallback 블록) 그 뒤의 글만."""
    text = ""
    for block in response.content:
        if getattr(block, "type", "") == "fallback":
            text = ""
        elif getattr(block, "type", "") == "text":
            text += block.text
    return text


# 보내는 칸 — 이 밖의 칸은 질문지 파일에 있어도 보내지 않는다(손으로 고친 파일 · 옛 파일이어도). 글 칸은 보내기 직전에
# 번호 덩어리를 한 번 더 가린다(보안 제0원칙 — 거래처 · 사업자번호 · 카드번호는 처음부터 질문에 없다).
SENT_QUESTION_KEYS = ("id", "업태", "종목", "품명", "유형")
SENT_ACCOUNT_KEYS = ("code", "name", "used")


def _sent_text(v, names=()) -> str:
    """보내기 직전의 글 — 알려진 상호(names)와 번호 덩어리를 한 번 더 가린다(옛 · 손으로 고친 질문 파일이어도)."""
    from kafa.security import mask_names, mask_numbers
    return mask_numbers(mask_names(" ".join(str(v or "").split()), names))


def outgoing(accounts: list, questions: list, names=()) -> dict:
    """API 로 보낼 본문(질문 · 계정 목록) — 정한 칸만, 글은 다시 가려서. 업태 · 종목은 번호만(업종 낱말이라)."""
    from kafa.security import mask_short_names
    accs = [{k: a[k] for k in SENT_ACCOUNT_KEYS if k in a} for a in accounts if isinstance(a, dict)]
    qs = []
    for q in questions:
        item = {"id": str(q.get("id") or "")}
        for k in SENT_QUESTION_KEYS[1:]:
            item[k] = _sent_text(q.get(k, ""), names if k == "품명" else ())
        if q.get("note"):
            item["note"] = mask_short_names(_sent_text(q["note"], names), names)[:500]
        qs.append(item)
    return {"accounts": accs, "questions": qs}


def _ask_chunk(client, cfg: dict, accounts: list, questions: list, names=()) -> tuple[list, object]:
    payload = outgoing(accounts, questions, names)
    request = dict(
        model=cfg["model"],
        max_tokens=cfg["max_tokens"],
        output_config={"effort": cfg["effort"], "format": {"type": "json_schema", "schema": ANSWER_SCHEMA}},
        system=system_prompt(),
        messages=[{"role": "user", "content": json.dumps(payload, ensure_ascii=False)}],
    )
    if cfg["fallbacks"]:                           # 안전 분류기가 거절하면 다른 모델이 이어서(지원하는 모델만)
        response = client.beta.messages.create(**request, betas=["server-side-fallback-2026-07-01"],
                                               fallbacks=cfg["fallbacks"])
    else:
        response = client.messages.create(**request)
    if response.stop_reason == "refusal":
        raise RuntimeError("AI가 답하지 않았습니다(거절)")
    if response.stop_reason == "max_tokens":
        raise RuntimeError("답이 너무 길어 잘렸습니다")
    data = json.loads(_final_text(response))
    return [a for a in data.get("answers", []) if isinstance(a, dict)], response


def ask(question_file: Path, *, key: str | None = None, client=None, config_dir: str | None = None,
        names=(), only_ids=None) -> AutoResult:
    """질문지(kafa-questions JSON)를 묻고 답을 모은다. 문제가 생긴 묶음은 errors 에 남기고 계속한다.
    names: 보내기 직전에 한 번 더 가릴 상호(이 PC 가 아는 수임처 · 거래처 — host_picks.known_names).
    only_ids: 이 질문들만 묻는다(이미 고른 건만 걸린 질문은 빼고 — 질문 파일은 그대로, 아홉 번째 써 보기 중간)."""
    import anthropic

    cfg = settings(config_dir)
    data = json.loads(Path(question_file).read_text(encoding="utf-8"))
    questions = [q for q in (data.get("questions") or []) if isinstance(q, dict) and q.get("id")]
    if only_ids is not None:
        want = {str(x) for x in only_ids}
        questions = [q for q in questions if str(q.get("id")) in want]
    accounts = data.get("accounts") or []
    res = AutoResult(asked=len(questions))
    if not questions:
        return res
    if client is None:
        k = key or load_key()
        if not k:
            raise ClaudeKeyError("AI 키가 등록되지 않았습니다.")
        client = _client(k)
    size = max(1, cfg["chunk"])
    for i in range(0, len(questions), size):
        try:
            answers, response = _ask_chunk(client, cfg, accounts, questions[i:i + size], names)
        except anthropic.AuthenticationError as e:
            raise ClaudeKeyError("AI 키가 맞지 않습니다. '관리 › 설정'의 AI 칸에서 키를 다시 등록해 주세요.") from e
        except anthropic.PermissionDeniedError as e:
            raise ClaudeKeyError("이 AI 키로는 쓸 수 없습니다(권한 · 결제 확인).") from e
        except anthropic.RateLimitError:
            res.errors.append("사용량 한도 — 잠시 뒤 다시")
            continue
        except anthropic.APIConnectionError:
            res.errors.append("인터넷 연결")
            continue
        except anthropic.APIStatusError as e:
            res.errors.append(f"AI 쪽 오류 {e.status_code}")
            continue
        except (RuntimeError, ValueError) as e:     # 거절 · 잘림 · JSON 깨짐
            res.errors.append(str(e) or type(e).__name__)
            continue
        usage = getattr(response, "usage", None)
        res.input_tokens += int(getattr(usage, "input_tokens", 0) or 0)
        res.output_tokens += int(getattr(usage, "output_tokens", 0) or 0)
        res.answers.extend(answers)
    res.answered = sum(1 for a in res.answers if a.get("code") is not None)
    res.unknown = sum(1 for a in res.answers if a.get("code") is None)
    return res


def test_key(key: str | None = None, *, client=None, config_dir: str | None = None) -> str:
    """연결 시험 — 아주 짧은 요청 하나(세무 자료는 보내지 않는다). 된 모델 이름을 돌려준다."""
    import anthropic
    cfg = settings(config_dir)
    if client is None:
        k = key or load_key()
        if not k:
            raise ClaudeKeyError("AI 키가 등록되지 않았습니다.", "none")
        client = _client(k)
    try:
        r = client.messages.create(model=cfg["model"], max_tokens=64, output_config={"effort": "low"},
                                   messages=[{"role": "user", "content": "연결 시험입니다. '네' 한 글자로만 답하세요."}])
    except anthropic.AuthenticationError as e:
        raise ClaudeKeyError("AI 키가 맞지 않습니다.", "key") from e
    except anthropic.PermissionDeniedError as e:
        raise ClaudeKeyError("이 AI 키로는 쓸 수 없습니다(권한 · 결제 확인).", "permission") from e
    except anthropic.RateLimitError as e:
        raise ClaudeKeyError("요청이 잠깐 많아 AI가 받지 않았습니다 — 잠시 뒤 다시 해 보세요.", "busy") from e
    except anthropic.APIConnectionError as e:
        raise ClaudeKeyError("인터넷에 연결되지 않습니다.", "network") from e
    except anthropic.APIStatusError as e:
        if e.status_code == 402 or (e.status_code == 400 and "credit" in str(getattr(e, "message", "") or e).lower()):
            raise ClaudeKeyError("결제 · 사용 한도 문제로 쓸 수 없습니다 — 결제 정보를 확인해 주세요.", "permission") from e
        raise ClaudeKeyError(f"AI 쪽 오류({e.status_code}) — 잠시 뒤 다시 해 주세요.", "server") from e
    return getattr(r, "model", cfg["model"])


def summarize_note(note: str, *, client=None, config_dir: str | None = None, names=()) -> str:
    """수임처 지시(이름 · 숫자는 이미 가린 글)를 한 줄로 요약 — 상세 화면에 보일 것. 실패하면 ClaudeKeyError."""
    import anthropic
    cfg = settings(config_dir)
    if client is None:
        k = load_key()
        if not k:
            raise ClaudeKeyError("AI 키가 등록되지 않았습니다.")
        client = _client(k)
    try:
        r = client.messages.create(
            model=cfg["model"], max_tokens=1024, output_config={"effort": "low"},
            system=("세무사 사무실 담당자가 수임처 한 곳의 카드 매입 분류 기준을 적은 메모를 한국어 한 줄(60자 안팎)로 "
                    "요약한다. 어떤 결제를 어떤 계정으로 보는지 핵심만, 설명 없이 요약문만 쓴다."),
            messages=[{"role": "user", "content": _sent_text(note, names)[:1000]}])
    except anthropic.AuthenticationError as e:
        raise ClaudeKeyError("AI 키가 맞지 않습니다.") from e
    except anthropic.APIError as e:
        raise ClaudeKeyError(f"요약을 만들지 못했습니다({type(e).__name__}).") from e
    if getattr(r, "stop_reason", "") == "refusal":
        raise ClaudeKeyError("AI가 요약하지 않았습니다.")
    text = "".join(b.text for b in r.content if getattr(b, "type", "") == "text")
    return " ".join(text.split())[:120]
