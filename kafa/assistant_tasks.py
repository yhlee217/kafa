"""업무 비서 2단계 — 가벼운 제안(서버 실행): 계정 추가 · 지우기, 자료요청서, 휴지통 되살리기, 4대보험 전표 엑셀,
기다리는 예약 지금 하기, AI 키 시험(설계 docs/proposals/업무비서_전체지시_설계.md 4장 2단계, 2026-12-21 사용자 '2단계 시작').

비서(AI)는 카드를 띄울 뿐이고, 담당자가 단추를 누르면 화면 단추가 쓰는 **같은 함수**(kafa/screen/actions.py)를 부른다.
일마다 넷: check(만들기 전 값 검사 — 틀리면 AI 에게 되돌림) · describe(카드 글 — 서버가 실명으로) ·
fingerprint(만들 때의 자료 모양 — 누를 때 바뀌었으면 다시 확인) · run(적용 → 화면에 보일 한 줄).
받는 값은 수임처 · 코드 · 달 · 휴지N · 예약 id 같은 정해진 모양뿐 — 자유 글 칸은 두지 않는다(계정 이름만 한글 · 영문 · 숫자 2~20자,
어느 계정표에도 없으면 카드에 '처음 보는 이름').
"""
from __future__ import annotations

import hashlib
import json
import re

MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
TRASH_TOKEN = "휴지"


class TaskError(ValueError):
    """값이 틀림 · 대상이 없음 — AI 에게 되돌리거나 화면에 그대로 보일 말."""


def _bare(name: str) -> str:
    """'(판)복리후생비' · '복리 후생비' → '복리후생비'(앞 표시 · 칸 떼기)."""
    return re.sub(r"^\([^)]*\)", "", re.sub(r"\s+", "", str(name or "")))


def _client(ctx, c) -> str:
    from kafa.assistant import _known_client
    return _known_client(ctx, c, need=True)


def _digest(v) -> str:
    return hashlib.sha1(json.dumps(v, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:16]


# ── 계정 ──

def _code(v) -> int:
    s = str(v if v is not None else "").strip()
    if not re.fullmatch(r"\d{3}", s):
        raise TaskError("계정 코드는 세 자리 숫자입니다(예: 134)")
    return int(s)


ACCOUNT_NAME_RE = re.compile(r"^[가-힣A-Za-z0-9()·]{2,20}$")


def _account_name(account: str) -> str:
    """계정 이름 — 한글 · 영문 · 숫자 · 괄호 2~20자만(계정 이름은 개인정보가 아니다, 설계 2-9). 가린 값은 앞에서 막는다."""
    want = _bare(account)
    if not ACCOUNT_NAME_RE.match(want):
        raise TaskError("계정 이름은 한글 · 영문 · 숫자 2~20자로(예: 주주임원단기대여금)")
    return want


def _is_known_name(ctx, client: str, name: str) -> bool:
    """기본 계정표 · 그 수임처 계정표 · 다른 수임처 계정표(사무실에서 이미 쓰는 이름) 중 어디에 있나(없으면 카드에 '처음 보는 이름').
    다른 수임처 것까지 보는 것은 두 번째 써 보기 — 흔한 계정(주주임원단기대여금)에도 '처음 보는 이름'이 붙었다."""
    from kafa.config_loader import _base_account_codes
    names = {_bare(n) for n in _base_account_codes(ctx.config_dir)} | {_bare(n) for n in _chart_codes(ctx, client)}
    if name in names:
        return True
    from kafa import client_accounts
    from kafa.assistant import _clients
    for other in _clients(ctx):
        chart = client_accounts.load(other) or {}
        if name in {_bare(v) for v in (chart.get("accounts") or {}).values()} | {_bare(k) for k in (chart.get("custom") or {})}:
            return True
    return False


# 자산 · 부채 · 자본 쪽으로 보이는 이름(코드 대역이 비용이면 앞 표시 (판) 등이 붙는다 — 카드에서 먼저 알린다, 두 번째 써 보기)
_BS_NAME_RE = re.compile(r"(대여금|예금|적금|미수금|미지급금|차입금|선급금|선수금|가지급금|가수금|예수금|충당금|보증금|자본금|사채|미수수익|선급비용|미지급비용)$")


def _band_note(code: int, name: str) -> str:
    """비용 대역(5~8xx) 코드에 자산 · 부채 이름을 넣으면 카드에 한 줄(앞 표시가 붙는 까닭 · 코드 확인)."""
    from kafa.io_wehago.account_sheet import band_marker
    mark = band_marker(int(code))
    if mark and not name.startswith("(") and _BS_NAME_RE.search(name):
        return (f"\n({code}번은 비용 자리라 이름 앞에 {mark}{_j(mark, '이')} 붙습니다 — {name}{_j(name, '은')} 보통 자산 · 부채 계정이니 코드를 확인해 주세요)")
    return ""


_NEUTRAL = {"이": "이(가)", "가": "이(가)", "은": "은(는)", "는": "은(는)", "을": "을(를)", "를": "을(를)", "으로": "(으)로", "로": "(으)로"}
# 숫자 끝의 받침(화면 josa 와 같다): 0영 1일 2이 3삼 4사 5오 6육 7칠 8팔 9구 — 받침 없음은 0, ㄹ 은 8
_DIGIT_JONG = [21, 8, 0, 16, 0, 0, 1, 8, 8, 0]


def _j(word: str, particle: str) -> str:
    """받침에 맞춘 조사 — 끝의 괄호 · 따옴표는 떼고 본다('(판)' → 판). 숫자면 읽는 소리로, 영문 등 모르면 '이(가)'처럼(검토 후속)."""
    from kafa.assistant import _josa
    w = re.sub(r"[\s'\"’”)\]]+$", "", str(word or ""))
    w = w[:-1] if w.endswith("(") else w
    if w.startswith("(") and w[1:2]:
        w = w[1:]
    ch = w[-1:] if w else ""
    if "가" <= ch <= "힣":
        return _josa(w, particle)
    if ch.isdigit():
        jong = _DIGIT_JONG[int(ch)]
        if particle in ("으로", "로"):
            return "로" if jong in (0, 8) else "으로"
        pair = {"이": ("이", "가"), "가": ("이", "가"), "은": ("은", "는"), "는": ("은", "는"), "을": ("을", "를"), "를": ("을", "를")}.get(particle)
        return (pair[0] if jong else pair[1]) if pair else particle
    return _NEUTRAL.get(particle, particle)


def _near_names(ctx, name: str, skip_code: int | None = None) -> str:
    """처음 보는 이름이면 비슷한 기본 계정 셋까지(세 번째 써 보기). 뜻이 겹치는 글자 묶음(두 글자)이 많은 것부터,
    자산 · 부채로 보이는 이름이면 비용 대역(5~8xx)은 빼고(네 번째 써 보기 — 801 임원급여가 들어가고 137 주.임.종단기채권이 빠졌다)."""
    from kafa.config_loader import _base_account_codes
    clean = lambda n: re.sub(r"[.\s·]", "", _bare(n))
    want = clean(name)
    grams = {want[i:i + 2] for i in range(len(want) - 1)}
    bs = bool(_BS_NAME_RE.search(want))
    person = bool(re.search(r"주주|임원|종업원|직원|사원", want))   # 사람을 뜻하는 말 — 주.임.종(137) 같은 계정을 먼저(다섯 번째 써 보기)
    scored = []
    for n, c in _base_account_codes(ctx.config_dir).items():
        c = int(c)
        if (bs and 500 <= c < 900) or (skip_code is not None and c == skip_code):   # 바꾸려는 코드 자신은 후보가 아니다
            continue
        g = {clean(n)[i:i + 2] for i in range(len(clean(n)) - 1)}
        hit = len(grams & g) + (3 if person and bs and re.search(r"주\.?임\.?종|임원|종업원", n) else 0)   # 대여금 · 채권처럼 자산 · 부채 이름일 때만(검토 후속)
        if hit >= 2 or (hit and len(want) <= 4):
            scored.append((-hit, 0 if 800 <= c < 900 else 1, c, n))   # 같으면 (판) 8xx 먼저 — 카드 매입은 보통 판관비(검토 후속)
    picks, seen = [], set()
    for _, _, c, n in sorted(scored):
        if _bare(n) in seen:                             # (제)(도)(분) 같은 이름은 하나만
            continue
        seen.add(_bare(n))
        picks.append(f"{c}\u00a0{n}")   # 코드와 이름이 줄에서 갈라지지 않게
        if len(picks) == 3:
            break
    return (" · 비슷한 기본 계정: " + ", ".join(picks)) if picks else ""


def _chart_codes(ctx, client: str) -> dict[str, int]:
    """그 수임처가 지금 쓰는 계정표(기본 + 가져온 표 + 직접 추가) — 이름 → 코드."""
    from kafa.config_loader import load_account_codes, using_client
    with using_client(client):
        return dict(load_account_codes(ctx.config_dir))


def _same_code(ctx, client: str, code: int, account: str) -> str:
    """그 코드를 이미 다른 이름이 쓰고 있으면 그 이름(덮어쓰기 — 빨간 카드)."""
    codes = _chart_codes(ctx, client)
    same = sorted({n for n, c in codes.items() if c == code and n.startswith("(")} or {n for n, c in codes.items() if c == code})
    if same and not any(_bare(n) == _bare(account) for n in same):
        return same[0]
    return ""


def _stored(code: int, name: str) -> str:
    """계정표에 저장될 이름(코드 대역의 원가구분 앞 표시 — 811 → '(판)…') — 카드에서부터 그대로 보인다(써 보기 점검)."""
    from kafa.io_wehago.account_sheet import band_marker
    return name if name.startswith("(") else band_marker(int(code)) + name


def _after_remove(ctx, client: str, code: int) -> str:
    """직접 추가한 계정을 지우면 그 코드가 무엇이 되나 — 가져온 계정표 → 기본 계정표 순(없으면 '')."""
    from kafa import client_accounts
    from kafa.config_loader import _base_account_codes
    chart = client_accounts.load(client) or {}
    imported = chart.get("accounts") or {}                 # 가져온 계정표는 {코드: 이름}(검토 후속 — 거꾸로 읽어 카드가 깨졌다)
    for k, v in imported.items():
        try:
            if int(k) == code and str(v).strip():
                return str(v)
        except (TypeError, ValueError):
            continue
    base = _base_account_codes(ctx.config_dir)              # 기본 계정표는 {이름: 코드}
    hit = sorted({n for n, c in base.items() if int(c) == code and str(n).startswith("(")} or {n for n, c in base.items() if int(c) == code})
    return hit[0] if hit else ""


def _custom_by_code(client: str, code: int) -> str:
    from kafa import client_accounts
    chart = client_accounts.load(client) or {}
    return next((n for n, c in (chart.get("custom") or {}).items() if int(c) == code), "")


# ── 휴지통 ──

def trash_items(ctx) -> list[dict]:
    """되살릴 수 있는 것 — 오래된 것부터. 번호(휴지NNNN)는 항목마다 정해진 값(휴지통 안 자리에서 만든 네 자리)이라 다른 것을 되살리거나
    지워도 밀리지 않는다(검토 후속 — 자리 순번이면 '휴지3'이 다른 것을 가리켰다). 겹치면 다음 수로."""
    from kafa.screen import actions as A
    items = [x for x in A.trash_list(ctx).get("items") or [] if x.get("restorable")]
    items.sort(key=lambda x: (str(x.get("when") or ""), str(x.get("id") or "")))
    used: set[int] = set()
    out = []
    for x in sorted(items, key=lambda x: str(x.get("id") or "")):      # 번호는 id 순으로 정해 같은 휴지통이면 늘 같다
        n = int(hashlib.sha1(str(x.get("id") or "").encode("utf-8")).hexdigest()[:8], 16) % 9000 + 1000
        while n in used:
            n = n + 1 if n < 9999 else 1000
        used.add(n)
        out.append({**x, "token": f"{TRASH_TOKEN}{n}"})
    order = {x["id"]: i for i, x in enumerate(items)}
    return sorted(out, key=lambda x: order[x["id"]])


def _trash_item(ctx, token) -> dict:
    t = str(token or "").strip()
    hit = next((x for x in trash_items(ctx) if x["token"] == t), None)
    if hit is None:
        raise TaskError(f"휴지통에 {t or '그것'}이(가) 없습니다 — look trash 로 다시 찾으세요")
    return hit


def _trash_by_id(ctx, id_: str) -> dict | None:
    return next((x for x in trash_items(ctx) if x["id"] == id_), None)


# ── 자료요청서 · 예약 ──

def _ask_count(ctx, client: str) -> int:
    from kafa.screen import actions as A
    c = next((x for x in A._ask_clients(ctx)[0] if x.수임처 == client), None)
    return len(c.항목) if c else 0


def _pg_count(ctx, client: str) -> int:
    """전표 검토의 그 수임처 결제대행사 건(대행사 조회 대상) 수."""
    from kafa.lookup.stage2 import PG_PAGE, route_for
    from kafa.screen.server import sheet_state
    return sum(1 for r in sheet_state(ctx)["rows"] if r.get("client") == client and not r.get("exclude")
               and route_for(r.get("vendor", ""), config_dir=ctx.config_dir)[0] == PG_PAGE)


def _need_key(ctx) -> None:
    """AI API 키가 있나(자동 묻기 설정과 상관없이 — 키 시험 · 지금 묻기는 키만 있으면 된다, 검토 후속)."""
    from kafa.recommend.claude_auto import load_key
    if getattr(ctx, "claude_client", None) is None and not load_key():
        raise TaskError("AI 키가 등록되지 않았습니다 — 키 넣기는 사람만 합니다. "
                        "관리 › 설정의 AI 칸을 propose_open(screen='ai')로 열어 드리세요")


def _run(ctx, id_) -> dict:
    from kafa import schedule
    from kafa.assistant import _paths
    run = next((r for r in schedule.load(_paths(ctx).internal)["runs"] if r.get("id") == str(id_ or "")), None)
    if run is None:
        raise TaskError("그 id 의 예약이 없습니다 — list_schedule 로 다시 찾으세요")
    return run


def _months(a: dict) -> tuple[str, str]:
    f, t = str(a.get("from") or "").strip(), str(a.get("to") or a.get("from") or "").strip()
    if not (MONTH_RE.match(f) and MONTH_RE.match(t)):
        raise TaskError("달은 YYYY-MM 으로(예: 2026-07)")
    if t < f:
        raise TaskError("끝 달이 시작 달보다 앞입니다")
    if (int(t[:4]) - int(f[:4])) * 12 + int(t[5:]) - int(f[5:]) > 11:
        raise TaskError("한 번에 12달까지만")
    return f, t


# ── 일마다 넷: check · describe · fingerprint · run ──

def check(tool: str, a: dict, ctx) -> dict:
    """제안을 만들기 전 검사 — 고친 값(이름으로)을 돌려준다. 틀리면 TaskError(AI 에게 되돌림)."""
    if tool == "propose_account_add":
        client = _client(ctx, a.get("client"))
        code, name = _code(a.get("code")), _account_name(a.get("account"))
        now = {_bare(n) for n, c in _chart_codes(ctx, client).items() if c == code}
        if _bare(name) in now:                    # 이미 그렇게 되어 있다 — 같은 카드를 또 누르게 하지 않는다(두 번째 써 보기)
            raise TaskError(f"{code}은 이미 '{name}'입니다 — 바꿀 것이 없습니다")
        return {"client": client, "code": code, "account": name}
    if tool == "propose_account_remove":
        client = _client(ctx, a.get("client"))
        code = _code(a.get("code"))
        if not _custom_by_code(client, code):
            raise TaskError(f"{code} 은(는) 직접 추가한 계정이 아닙니다 — 직접 추가한 것만 지울 수 있습니다")
        return {"client": client, "code": code}
    if tool == "propose_request_sheet":
        client = _client(ctx, a.get("client"))
        if not _ask_count(ctx, client):
            pg = _pg_count(ctx, client)
            raise TaskError("자료요청서에는 카드번호로 조회할 수 없는 간편결제(네이버페이 · 카카오페이 · 쿠팡 …) 건 중 계정을 아직 안 고른 것만 "
                            "올립니다 — 지금 그런 건이 없습니다." + (f" 결제대행사 건 {pg}건은 요청서 대상이 아니라 '대행사 조회'에서 "
                                                                    "조회하는 건입니다(조회 화면을 열어 드리세요)." if pg else ""))
        return {"client": client}
    if tool == "propose_trash_restore":
        # 앱에서 다시 볼 때는 MCP 가 고른 실제 항목(id)으로 — 그 사이 휴지 번호가 밀려도 다른 것을 가리키지 않게
        hit = _trash_by_id(ctx, str(a["id"])) if a.get("id") else _trash_item(ctx, a.get("item"))
        if hit is None:
            raise TaskError("휴지통에서 그것이 없어졌습니다 — 다시 찾아 주세요")
        return {"item": hit["token"], "id": hit["id"]}
    if tool == "propose_payroll_entries":
        client = _client(ctx, a.get("client"))
        f, t = _months(a)
        from kafa.payroll import store
        recon = store.load(client)["recon"]
        if not any(f <= m <= t and (v or {}).get("bill") for m, v in recon.items()):
            raise TaskError(f"{f}~{t} 에 4대보험 고지 금액을 넣은 달이 없어 만들 수 없습니다 — 수임처 상세 › 급여 › 급여 맞추기에서 "
                            "고지(전체)를 먼저 넣어야 합니다. 그 화면을 propose_open(screen='payroll', client)로 열어 드리세요")
        return {"client": client, "from": f, "to": t}
    if tool == "propose_run_now":
        from kafa import schedule
        run = _run(ctx, a.get("id"))
        if run.get("kind") == "collect":
            try:
                schedule._need_automation(schedule.COLLECT_OFF_NOW)
            except schedule.ScheduleError as e:
                raise TaskError(str(e)) from e
        if not run.get("pending"):                    # 화면도 기다리는 예약에만 '지금 하기'를 보인다(이미 한 예약을 또 하지 않게)
            raise TaskError("그 예약은 기다리는 중이 아닙니다 — 지금 할 것이 없습니다(밀린 예약만 지금 할 수 있습니다)")
        return {"id": run["id"]}
    if tool == "propose_key_test":
        _need_key(ctx)
        return {}
    # 4단계 — 화면 실행
    if tool == "propose_prepare":
        c = str(a.get("client") or "").strip()
        return {"client": _client(ctx, c) if c else ""}
    if tool == "propose_ai_ask":
        _need_key(ctx)                             # 키가 없으면 처리하기를 다 돌린 뒤에야 '못 함'이 됐다(써 보기 점검) — 카드 전에 막는다
        return {}
    if tool == "propose_basics":
        return {"client": _client(ctx, a.get("client"))}
    if tool == "propose_finish":
        client = _client(ctx, a.get("client"))
        _finish_ready(ctx, client)
        return {"client": client}
    if tool == "propose_grid_read":
        purpose = str(a.get("purpose") or "intake")
        if purpose not in ("intake", "compare"):
            raise TaskError("purpose 는 intake(결제 카드 — 대행사 조회) · compare(대조표)")
        period = str(a.get("period") or "").strip()
        if period and not MONTH_RE.match(period):
            raise TaskError("달은 YYYY-MM 으로")
        if purpose == "compare" and not period:
            raise TaskError("대조표는 달(period)이 필요합니다")
        return {"client": _client(ctx, a.get("client")), "period": period, "purpose": purpose}
    raise TaskError("모르는 일")


def _fresh_count(ctx, client: str) -> int:
    """그 수임처의 아직 처리하지 않은 받은 자료 수(처리하기가 읽은 뒤 바뀌지 않은 파일은 뺀다)."""
    from kafa.screen import actions as A
    from kafa.screen.server import sheet_state
    paths = A._paths(ctx)
    folder = paths.inbox / A._client_dir_name(client)
    # 처리한 파일 기록 또는 전표 검토에 줄이 있는 파일 — 받은 파일 보기 · 진행표와 같은 기준(검토 후속: kafa-desk 처리분을 '처리 전'으로 셌다)
    done = (A.processed_files(paths) | {str(r.get("file") or "") for r in sheet_state(ctx)["rows"]}) - A.changed_files(paths) - A.hidden_files(paths)
    bad = A.failed_files(paths)                        # 읽지 못한 파일은 '처리 전'이 아니다(따로 센다 — 다섯 번째 써 보기)
    return len([f for f in (A._waiting(folder) if folder.is_dir() else [])
                if f"{folder.name}/{f.name}" not in done and f"{folder.name}/{f.name}" not in bad])


def _prepared_at(ctx, client: str) -> str:
    from kafa.jsonstore import load_json
    from kafa.screen import actions as A
    return str((load_json(A._paths(ctx).internal / "prepared_at.json", {}) or {}).get(A._client_dir_name(client), ""))


def _file_count(ctx, client: str) -> int:
    """그 수임처 받은자료 폴더의 파일 수(처리한 것 포함)."""
    from kafa.screen import actions as A
    folder = A._paths(ctx).inbox / A._client_dir_name(client)
    return len(A._waiting(folder)) if folder.is_dir() else 0


def _file_lines(ctx, client: str, most: int = 4) -> str:
    """처리하기 카드에 보일 받은 파일 — '이름(12-20)' · 처리한 것은 '(12-19 · 처리함)'. 화면 카드에만(AI 에게 가지 않는다)."""
    from datetime import datetime as _dt

    from kafa.screen import actions as A
    paths = A._paths(ctx)
    folder = paths.inbox / A._client_dir_name(client)
    if not folder.is_dir():
        return ""
    done = A.processed_files(paths)
    bad = A.failed_files(paths)
    got = []
    for f in A._waiting(folder):
        try:                                           # 그 사이 옮겨지거나 지워진 파일은 건너뛴다(검토 후속)
            got.append((f, f.stat().st_mtime))
        except OSError:
            continue
    got.sort(key=lambda x: x[1], reverse=True)
    fs = [f for f, _ in got]
    out = [f"{f.name}({_dt.fromtimestamp(t).strftime('%m-%d')}"
           + (" · 읽지 못함" if f"{folder.name}/{f.name}" in bad else " · 처리함" if f"{folder.name}/{f.name}" in done else "") + ")"
           for f, t in got[:most]]
    return " · ".join(out) + (f" 외 {len(fs) - most}개" if len(fs) > most else "")


def _finish_ready(ctx, client: str) -> None:
    """업로드본 카드는 처리하기를 마친 수임처만 — 처리하지 않은 받은 자료가 있거나 전표 검토에 그 수임처 건이 없으면 만들지 않는다
    (그대로 두면 확인 창이 '전표 0건'으로 열리고, 만들기를 누르면 검토 없이 위하고 1차 분류 그대로 업로드본이 된다 — 검토 후속)."""
    from kafa.screen import actions as A
    from kafa.screen.server import sheet_state
    fresh = _fresh_count(ctx, client)               # 처리하기가 읽은 뒤 바뀌지 않은 파일(작업 화면의 '새 자료'와 같은 기준)
    if fresh:
        raise TaskError(f"처리하지 않은 받은 자료가 {fresh}개 있습니다 — 업로드본은 처리한 뒤에 만들 수 있습니다. "
                        "담당자에게 한 줄로 그렇게 말하고 처리하기(propose_prepare) 단추만 띄우세요")
    if not any(r.get("client") == client for r in sheet_state(ctx)["rows"]):
        raise TaskError("전표 검토에 그 수임처 건이 없습니다 — 처리하기를 먼저 하거나, 위하고가 모두 정한 곳이면 수임처 작업 화면에서 직접 만드세요")


def level(tool: str, a: dict, ctx) -> str:
    """그 값 때문에 올라가는 등급(없으면 '') — 같은 코드를 다른 계정이 쓰고 있으면 덮어쓰기라 빨강(설계 2-9)."""
    if tool == "propose_account_add" and _same_code(ctx, a["client"], int(a["code"]), a["account"]):
        return "danger"
    if tool == "propose_prepare" and not a.get("client"):        # 모든 수임처 — 한 단계 올림(설계 1-4 ⑥)
        return "danger"
    return ""


def warn(tool: str, a: dict, ctx) -> str:
    """빨간 카드를 처음 눌렀을 때 카드 안에 붉게 보일 '무엇이 바뀌나'(두 번째 누를 때 다시 알도록 — 써 보기 점검)."""
    if tool == "propose_account_add":
        old = _same_code(ctx, a["client"], int(a["code"]), a["account"])
        if old:
            new = _stored(int(a["code"]), a["account"])
            return f"{a['code']}번 '{old}'{_j(old, '이')} '{new}'{_j(new, '으로')} 바뀝니다 — 전표 검토의 추천도 새 계정표로 다시 맞춥니다"
    if tool == "propose_prepare" and not a.get("client"):
        return ("모든 수임처의 받은 자료를 다시 읽습니다 — 고치신 칸은 그대로 두고, 손대지 않은 추천은 새로 바뀔 수 있습니다. "
                "받은 자료가 없는 곳(업로드본을 만들어 보관한 곳 등)은 건너뜁니다")
    if tool == "propose_ai_ask":
        return "모든 수임처를 다시 처리한 뒤 AI 에게 묻습니다(쓴 만큼 요금) — 고치신 칸은 그대로 둡니다"
    return ""


def yes_label(tool: str, a: dict, ctx) -> str:
    """빨간 카드 두 번째 단추 글자."""
    return {"propose_account_add": "네, 바꿉니다", "propose_prepare": "네, 모두 다시 처리합니다",
            "propose_ai_ask": "네, 묻습니다"}.get(tool, "네, 합니다")


def verb(tool: str, a: dict, ctx) -> str:
    """그 값 때문에 바뀌는 단추 글자(없으면 '' — 등록부 그대로). 같은 코드를 덮어쓰면 '넣기'가 아니라 '바꾸기'."""
    if tool == "propose_account_add" and _same_code(ctx, a["client"], int(a["code"]), a["account"]):
        return "바꾸기"
    return ""


def describe(tool: str, a: dict, ctx) -> str:
    if tool == "propose_account_add":
        old = _same_code(ctx, a["client"], int(a["code"]), a["account"])
        new_note = ("" if _is_known_name(ctx, a["client"], a["account"]) else "\n(처음 보는 이름 — 글자를 확인해 주세요" + _near_names(ctx, a["account"], int(a["code"]) if str(a.get("code") or "").isdigit() else None) + ")") \
            + _band_note(int(a["code"]), a["account"])
        stored = _stored(int(a["code"]), a["account"])
        if old:                                   # 덮어쓰기 — 제목부터 '바꾸기', 지금 / 바뀐 뒤를 두 줄로(써 보기 점검)
            return (f"계정 바꾸기 — {a['client']} {a['code']}\n지금: {old}\n바뀐 뒤: {stored}" + new_note)
        return f"계정 추가 — {a['client']}: {a['code']} {stored}" + new_note
    if tool == "propose_account_remove":
        back = _after_remove(ctx, a["client"], int(a["code"]))
        return (f"계정 지우기 — {a['client']}: {a['code']} {_custom_by_code(a['client'], int(a['code']))}(직접 추가한 것)\n"
                + (f"지우면 {a['code']}번은 {back}{_j(back, '으로')} 돌아갑니다" if back else f"지우면 {a['code']}번은 비게 됩니다"))
    if tool == "propose_request_sheet":
        return f"자료요청서 만들기 — {a['client']} · 물어볼 결제 {_ask_count(ctx, a['client'])}건"
    if tool == "propose_trash_restore":
        x = _trash_by_id(ctx, a["id"]) or {}
        where = " ".join(s for s in (str(x.get("client") or ""), str(x.get("period") or "")) if s)
        # 카드(화면)에는 파일 이름까지 — 같은 때 지운 것끼리 구별하게. AI 에게는 가지 않는다(look 은 이름을 주지 않는다)
        return (f"휴지통 되살리기 — {x.get('kind') or ''}{' · ' + where if where else ''} · '{x.get('name') or ''}' · "
                f"{x.get('when') or ''} 지움")
    if tool == "propose_payroll_entries":
        span = a["from"] if a["from"] == a["to"] else f"{a['from']}~{a['to']}"
        return f"4대보험 회사분 전표 엑셀 — {a['client']} {span}"
    if tool == "propose_run_now":
        from kafa import schedule
        return "예약 지금 하기 — " + schedule.describe_run(_run(ctx, a["id"]))
    if tool == "propose_key_test":
        return "AI 키 시험 — 설정의 AI 자동 묻기 키가 맞는지"
    if tool == "propose_prepare":
        # 첫 줄(제목)만 굵게, 설명은 그 아래 작은 글씨로(두 번째 써 보기 — 4~5줄이 한 덩어리였다). 받은 파일 이름 · 날은 화면 카드에만
        if not a["client"]:
            return ("처리하기 — 모든 수임처\n받은 자료를 전부 다시 읽습니다\n"
                    "누르면 이 화면에서 처리하고, 결과는 이 칸에 적습니다")
        n = _fresh_count(ctx, a["client"])
        have = _file_count(ctx, a["client"])
        files = _file_lines(ctx, a["client"])
        return (f"처리하기 — {a['client']}\n"
                + (f"받은 자료 {n}개를 분류해 전표 검토를 만듭니다" if n
                   else "이미 처리한 자료를 다시 읽습니다 — 고친 칸은 그대로" if have
                   else "받은 자료가 없습니다 — 먼저 자료를 넣어야 합니다")   # 없음과 처리함을 가른다(검토 후속)
                + (f"\n받은 파일: {files}" if files else "")
                + "\n누르면 처리한 뒤 전표 검토 화면으로 갑니다(검토할 건이 없거나 읽지 못하면 그 수임처 작업 화면) · 결과는 이 칸에 적습니다")
    if tool == "propose_ai_ask":
        return "AI 자동 묻기 — 모든 수임처를 다시 처리하며 처음 보는 가맹점을 AI 에 묻고 전표 검토에 채움(이름 · 번호 없는 특징만 보냄)"
    if tool == "propose_basics":
        return (f"기초정보 수집 창 열기 — {a['client']}\n위하고 거래처등록 · 계정과목을 읽습니다\n"
                "Edge 에 kafa 도우미가 설치돼 있어야 합니다(없으면 설치 순서를 보여 드립니다)")
    if tool == "propose_grid_read":
        what = f"{a['period']} 대조표" if a["purpose"] == "compare" else "결제 카드(대행사 조회)"
        return (f"위하고 표 읽기 — {a['client']} → {what}\n읽기만 합니다 — 위하고는 바꾸지 않습니다\n"
                "Edge 의 위하고 신용카드 화면에서 표 줄을 한 번 눌러 주셔야 할 수 있습니다(안내가 뜹니다)")
    if tool == "propose_finish":
        return (f"업로드본 만들기 — {a['client']}\n확인 창에서 '만들기'(빈 계정이 있으면 '그대로 만들기')를 누르면 만듭니다\n"
                "누르면 전표 검토 화면으로 갑니다 · 결과는 이 칸에 적습니다")
    raise TaskError("모르는 일")


def fingerprint(tool: str, a: dict, ctx) -> str:
    """만들 때의 자료 모양 — 누를 때 다르면 다시 확인(설계 3장 10번). 바뀐 줄 알 필요가 없는 일은 ''."""
    try:
        if tool in ("propose_account_add", "propose_account_remove"):
            from kafa import client_accounts
            return _digest([client_accounts.load(a["client"]), level(tool, a, ctx)])
        if tool == "propose_request_sheet":
            return _digest(_ask_count(ctx, a["client"]))
        if tool == "propose_trash_restore":
            return _digest(bool(_trash_by_id(ctx, a["id"])))
        if tool == "propose_payroll_entries":
            from kafa.payroll import store
            recon = store.load(a["client"])["recon"]
            return _digest(sorted(m for m, v in recon.items() if a["from"] <= m <= a["to"] and (v or {}).get("bill")))
        if tool in ("propose_prepare", "propose_finish"):
            # 받은 자료 · 전표 검토가 바뀌었으면(모두 처리했거나 업로드본을 만들었다) 다시 확인 — 옛 카드가 말없이 다시 처리했다(네 번째 써 보기)
            from kafa.screen.server import sheet_state
            if a.get("client"):
                rows = sum(1 for r in sheet_state(ctx)["rows"] if r.get("client") == a["client"])
                from kafa.screen import actions as A
                # 그 수임처를 처리한 때 — 화면에서 다시 처리만 해도 바뀐 것으로(다섯 번째 써 보기). 전표 검토 파일 시각은 모든 수임처 · 칸 하나 고침에도 바뀌어 쓰지 않는다(검토 후속)
                return _digest([_fresh_count(ctx, a["client"]), _file_count(ctx, a["client"]), rows, _prepared_at(ctx, a["client"])])
            from kafa.screen import actions as A
            return _digest(sorted(str(p) for p in A.processed_files(A._paths(ctx))))
        if tool == "propose_run_now":
            r = _run(ctx, a["id"])
            return _digest([r.get("kind"), r.get("when"), r.get("clients"), r.get("enabled", True), r.get("pending"), r.get("last_run")])
    except TaskError:
        return "gone"
    return ""


def run(tool: str, a: dict, ctx, *, level: str = "confirm") -> tuple[str, dict]:
    """적용 → (화면에 보일 한 줄 — 실명 그대로, 화면에만 보이고 AI 에게는 가지 않는다, 화면에 넘길 것).
    계정 덮어쓰기는 카드가 빨강(level=danger)이었을 때만 — 그 사이 다른 카드가 같은 코드를 넣었으면 덮지 않고 다시 묻는다(검토 후속)."""
    from kafa.screen import actions as A
    if tool in ("propose_account_add", "propose_account_remove"):
        if tool == "propose_account_add":
            old = _same_code(ctx, a["client"], int(a["code"]), a["account"]) if level == "danger" else ""
            r = A.client_accounts_add(ctx, a["client"], a["account"], a["code"], force=level == "danger")
            if not r.get("ok"):
                raise TaskError("그 사이 같은 코드에 다른 계정이 들어왔습니다 — 다시 말해 주세요")
            head = (f"바꿨습니다 — {r['code']}: {old} → {r['name']}" if old else f"계정을 넣었습니다 — {r['code']} {r['name']}")
        else:
            name = _custom_by_code(a["client"], int(a["code"]))
            if not name:
                raise TaskError("그 계정이 이미 없습니다")
            r = A.client_accounts_remove_custom(ctx, a["client"], name)
            back = _after_remove(ctx, a["client"], int(a["code"]))
            head = f"계정을 지웠습니다 — {a['code']} {name}" + (f" · {a['code']}번은 이제 {back}" if back else "")
        n = r.get("rematched") or 0
        tail = (f" · 전표 검토 {n}건의 추천을 새 계정표로 다시 맞췄습니다(고르신 칸은 그대로)" if n else
                " · 처리하지 않은 새 자료가 있어 전표 검토는 처리하기 때 맞춥니다" if r.get("pending") else
                " · 다른 작업 중이라 전표 검토는 다시 맞추지 못했습니다(처리하기를 누르면 맞춰집니다)" if r.get("busy") else "")
        return head + tail, {"changed_keys": r.get("changed_keys") or []}
    if tool == "propose_request_sheet":
        r = A.pg_request_export(ctx, a["client"])
        return f"자료요청서를 만들었습니다 — {r['file']}(5_대행사조회 › 자료요청)", {}   # 파일 이름을 앞에(다섯 번째 써 보기 — 중간에서 끊겼다)
    if tool == "propose_trash_restore":
        r = A.trash_restore(ctx, a["id"])
        if r.get("ask_merge"):                                # 같은 이름 수임처가 있다 — 합칠지는 휴지통 화면에서 묻는다(말없이 합치지 않게)
            raise TaskError(f"지금 같은 이름의 수임처({r['ask_merge']})가 있어 되살리지 않았습니다 — 관리 › 휴지통에서 [되살리기]를 누르면 합칠지 묻습니다")
        if r.get("ask_overlap"):                              # 같은 거래가 지금 다른 업로드본에 있다 — 두 번 올라갈 수 있어 휴지통 화면에서 묻는다
            o = r["ask_overlap"]
            how = ("참고용으로 되살릴지, 그래도 올릴 목록으로 되살릴지 묻습니다" if "upload" in (o.get("choices") or [])
                   else "참고용으로 되살릴지 묻습니다")
            raise TaskError(f"{o['message']} 관리 › 휴지통에서 [되살리기]를 누르면 {how}")
        if r.get("reference"):
            return f"참고용으로 되살렸습니다 — {r.get('what') or ''} · {r.get('note') or ''}".rstrip(" ·—"), {}
        return f"되살렸습니다 — {r.get('what') or ''}".rstrip(" —"), {"reviewed_back": r.get("reviewed_back") or {}}
    if tool == "propose_payroll_entries":
        r = A.payroll_employer(ctx, a["client"], a["from"], a["to"])
        made, missing, failed = len(r.get("results") or []), len(r.get("missing") or []), len(r.get("failed") or [])
        if not made:
            raise TaskError(f"만든 달이 없습니다 — 고지를 넣지 않은 달 {missing} · 못 만든 달 {failed}(급여 맞추기에서 확인)")
        return (f"4대보험 전표 엑셀을 만들었습니다 — {made}달 · {r.get('file_name') or ''}"
                + (f" (고지 없는 달 {missing})" if missing else "") + (f" (못 만든 달 {failed})" if failed else "")), {}
    if tool == "propose_run_now":
        from kafa.screen import assistant_actions as AA
        return str(AA.run_now(ctx, a["id"]).get("message") or "예약을 했습니다"), {}
    if tool == "propose_key_test":
        r = A.claude_key_test(ctx)
        return f"키가 맞습니다 — {r.get('model') or ''}".rstrip(" —"), {}
    raise TaskError("모르는 일")


TOOLS = (
    {"name": "propose_account_add",
     "description": "수임처 계정표에 계정 하나를 넣는 카드를 띄운다(담당자가 '넣기'를 눌러야 들어간다). account 는 계정 이름 "
                    "(한글 · 영문 · 숫자 2~20자, 담당자가 말한 그대로). 같은 코드를 다른 계정이 쓰고 있으면 빨간 카드(바꾸기)가 된다. "
                    "look accounts 로 코드 · 이름을 먼저 확인한다.",
     "input_schema": {"type": "object", "additionalProperties": False, "required": ["client", "code", "account"],
                      "properties": {"client": {"type": "string", "description": "수임처N"},
                                     "code": {"type": "string", "pattern": "^[0-9]{3}$"},
                                     "account": {"type": "string", "pattern": "^[가-힣A-Za-z0-9()·]{2,20}$", "description": "계정 이름(예: 주주임원단기대여금)"}}}},
    {"name": "propose_account_remove",
     "description": "수임처 계정표에서 직접 추가한 계정 하나를 지우는 카드(가져온 계정표 · 기본 계정은 지우지 않는다). "
                    "지우면 그 코드는 가져온 계정표 → 기본 계정표의 계정으로 돌아간다(카드에 적힌다).",
     "input_schema": {"type": "object", "additionalProperties": False, "required": ["client", "code"],
                      "properties": {"client": {"type": "string"}, "code": {"type": "string", "pattern": "^[0-9]{3}$"}}}},
    {"name": "propose_request_sheet",
     "description": "그 수임처에 보낼 자료요청서 엑셀(간편결제 · 대행사 건 — 어디서 산 것인지 묻는 표)을 만드는 카드. 보내기는 담당자가 한다.",
     "input_schema": {"type": "object", "additionalProperties": False, "required": ["client"],
                      "properties": {"client": {"type": "string"}}}},
    {"name": "propose_trash_restore",
     "description": "휴지통의 하나를 원래 자리로 되살리는 카드. item 은 look trash 의 휴지NNNN(이 대화에서 본 번호 그대로).",
     "input_schema": {"type": "object", "additionalProperties": False, "required": ["item"],
                      "properties": {"item": {"type": "string", "pattern": "^휴지[0-9]+$"}}}},
    {"name": "propose_payroll_entries",
     "description": "4대보험 회사분 월말 전표 확인용 엑셀(7_급여전표)을 만드는 카드 — 급여 맞추기에 고지를 넣은 달만 만든다. 급여 숫자는 보지 않는다.",
     "input_schema": {"type": "object", "additionalProperties": False, "required": ["client", "from"],
                      "properties": {"client": {"type": "string"},
                                     "from": {"type": "string", "pattern": "^[0-9]{4}-[0-9]{2}$"},
                                     "to": {"type": "string", "pattern": "^[0-9]{4}-[0-9]{2}$"}}}},
    {"name": "propose_run_now",
     "description": "기다리는 자동 실행 예약(밀린 것 — 프로그램이 꺼져 있었거나 다른 작업 중이었던 것)을 지금 하는 카드. id 는 list_schedule 의 auto_runs 에서.",
     "input_schema": {"type": "object", "additionalProperties": False, "required": ["id"],
                      "properties": {"id": {"type": "string"}}}},
    {"name": "propose_key_test",
     "description": "설정의 AI 자동 묻기 키(API 키)가 맞는지 시험하는 카드. 키 자체는 보지도 넣지도 않는다(키 넣기는 사람만).",
     "input_schema": {"type": "object", "additionalProperties": False, "properties": {}}},
    # 4단계 — 화면 실행 카드(누르면 화면이 기존 단추 기능을 부른다 — 확인 창 · 진행 표시가 그대로)
    {"name": "propose_prepare",
     "description": "처리하기 카드 — 받은 자료를 분류해 전표 검토를 만든다. client 를 주면 그 수임처만(다른 곳의 고친 칸은 그대로), "
                    "비우면 모든 수임처(빨간 카드 — 두 번 눌러야). 담당자가 누르면 화면이 처리하고 결과는 대화에 한 줄로 남는다.",
     "input_schema": {"type": "object", "additionalProperties": False, "properties": {"client": {"type": "string"}}}},
    {"name": "propose_ai_ask",
     "description": "AI 자동 묻기 카드 — 모든 수임처 처리하기를 다시 하면서 처음 보는 가맹점을 AI API 로 묻고 전표 검토에 채운다(키가 있을 때, "
                    "이름 · 번호 없는 특징만). 모든 수임처라 빨간 카드(두 번 눌러야).",
     "input_schema": {"type": "object", "additionalProperties": False, "properties": {}}},
    {"name": "propose_basics",
     "description": "기초정보 수집 창을 여는 카드 — 그 수임처의 위하고 거래처등록 · 계정과목을 kafa 도우미로 읽는 창(시작은 담당자가 창에서).",
     "input_schema": {"type": "object", "additionalProperties": False, "required": ["client"],
                      "properties": {"client": {"type": "string"}}}},
    {"name": "propose_grid_read",
     "description": "위하고 신용카드 표 읽기 카드(읽기만 — 위하고는 바꾸지 않는다). purpose: intake(결제 카드 — 대행사 조회) · "
                    "compare(그 달 대조표의 '고친 뒤' — period 필요).",
     "input_schema": {"type": "object", "additionalProperties": False, "required": ["client"],
                      "properties": {"client": {"type": "string"}, "period": {"type": "string", "pattern": "^[0-9]{4}-[0-9]{2}$"},
                                     "purpose": {"type": "string", "enum": ["intake", "compare"]}}}},
    {"name": "propose_finish",
     "description": "업로드본 만들기 카드 — 누르면 그 수임처 전표 검토로 가서 업로드본 만들기 확인 창을 연다(고칠 곳이 있으면 그 건으로). "
                    "처리하기를 마친 수임처만(처리하지 않은 자료가 있으면 먼저 처리하기). 만드는 것은 확인 창에서 담당자가. 위하고에 올리는 것은 사람만.",
     "input_schema": {"type": "object", "additionalProperties": False, "required": ["client"],
                      "properties": {"client": {"type": "string"}}}},
)
