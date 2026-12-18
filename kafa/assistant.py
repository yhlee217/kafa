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

import json
import re
import threading
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

TOKEN = "수임처"
_TOKEN_RE = re.compile(TOKEN + r"(\d+)(?!\d)")
# 날짜 · 시각은 가리지 않는다 — 2026-12-18 · 2026.12.18 · 2026/12/18(영수증 · 글자 읽기는 점) · 시각(14:23 · 14:23:05)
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
            "web": bool(web.get("enabled", True)),
            "domains": [str(d) for d in (web.get("allowed_domains") or ["law.go.kr", "nts.go.kr"])]}


# ── 이름 가리기 ──

class Names:
    """수임처 이름 ↔ '수임처N'. 번호는 이름 순서로 정해(같은 목록이면 늘 같다) 대화 내내 같다."""

    def __init__(self, clients=(), vendors=()):
        self.clients = sorted({str(c).strip() for c in clients if str(c or "").strip()})
        self.to_token = {c: f"{TOKEN}{i + 1}" for i, c in enumerate(self.clients)}
        self.to_name = {t: c for c, t in self.to_token.items()}
        self.vendors = {str(v).strip() for v in vendors if str(v or "").strip()} - set(self.clients)

    def out(self, text) -> str:
        """밖으로 — 수임처 이름 → 수임처N, 거래처 이름 → (상호), 번호 덩어리 → #."""
        from kafa.security import mask_names, mask_numbers, name_core
        t = str(text or "")
        pairs = []
        for c, tok in self.to_token.items():
            for v in {c, name_core(c)}:
                if len(v) >= 2:
                    pairs.append((v, tok))
        for v, tok in sorted(pairs, key=lambda p: len(p[0]), reverse=True):
            if len(v) == 2:            # 두 글자 이름은 낱말 속이 아닐 때만
                t = re.sub(rf"(?<![가-힣]){re.escape(v)}(?![가-힣])", tok, t)
            else:
                t = t.replace(v, tok)
        t = mask_names(t, self.vendors)
        # 날짜(2026-12-18 · 2026-12) · 시각(10:00)은 번호가 아니다 — 가리지 않게 잠시 빼 두었다가 되돌린다
        keep: list[str] = []

        def hold(m):
            keep.append(m.group(0))
            return f"\x00{len(keep) - 1}\x00"
        t = _DATE_RE.sub(hold, t)
        t = mask_numbers(t)
        return re.sub(r"\x00(\d+)\x00", lambda m: keep[int(m.group(1))], t)

    def back(self, text) -> str:
        """안으로 — 수임처N → 이름(모르는 번호는 그대로)."""
        return _TOKEN_RE.sub(lambda m: self.to_name.get(m.group(0), m.group(0)), str(text or ""))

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
]
CHANGE_TOOLS = {t["name"] for t in TOOLS if t["name"].startswith("propose_")}


def system_prompt(today: date, office: str = "", *, web: bool = True, domains=("law.go.kr", "nts.go.kr")) -> str:
    week = "월화수목금토일"[today.weekday()]
    return (
        f"당신은 한국 세무사 사무실{f'({office})' if office else ''}의 업무 비서다. 오늘은 {today.isoformat()}({week}). "
        "담당자는 나이가 있는 세무사라 짧고 쉬운 한국어 존댓말로 답한다. 표나 긴 목록 대신 몇 줄로.\n"
        "할 수 있는 일:\n"
        "1. 사무실 일정 · 자동 실행 예약을 보고, 넣기 · 옮기기 · 지우기를 제안한다. 바꾸는 일은 반드시 propose_ 도구로 "
        "제안만 만든다 — 담당자가 화면의 단추로 확정한다. '넣었습니다'가 아니라 '넣을까요?'로 말한다. "
        "날짜가 모호하면(다음 주 화요일 등) 오늘 기준으로 계산해 날짜를 분명히 적는다.\n"
        "2. 우리 자료 질문 — office_status · voucher_stats 로 이 PC 에서 센 숫자를 그대로 쓴다. 숫자를 지어내지 않는다.\n"
        + ("3. 세무 · 세법 질문 — WebSearch 는 allowed_domains 를 " + json.dumps(list(domains)) + " 로만 주고 찾는다"
           "(국가법령정보센터 · 국세청). 찾은 근거 조문 · 해석을 들어 답하고, 답 맨 끝에 '출처: 제목 URL' 을 한 줄에 하나씩 적는다. "
           if web else "3. 세무 · 세법 질문 — 아는 범위에서 근거 조문을 들어 답한다. ")
        + "확실하지 않으면 그렇다고 말한다. 세법 답의 끝에는 '참고용 — 최종 판단은 담당자' 를 붙인다.\n"
        "그 밖의 일(파일 읽기 · 명령 실행 · 다른 사이트)은 하지 않는다. 마크다운 표 · 굵은 글씨 없이 평범한 글로 쓴다.\n"
        f"수임처 이름은 개인정보라 '{TOKEN}1' 같은 번호로 바뀌어 보인다. 그 번호를 그대로 쓰면 화면에서 이름으로 돌아간다. "
        "(상호) · # 는 가린 이름 · 번호다 — 알아내려 하지 않는다.\n"
        "kafa 프로그램 사용법: 자료 넣기 → 처리하기 → 전표 검토 → 업로드본 만들기 → 위하고에 올리고 '올렸음 표시'."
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
    db = _paths(ctx).internal / "kafa.db"
    if not db.exists():
        return set()
    from kafa.store.db import VoucherStore
    try:
        with VoucherStore(db) as store:
            return set(store.vendor_names(None))
    except Exception:  # noqa: BLE001
        return set()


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


def call_tool(ctx, names: Names, name: str, args: dict) -> tuple[dict, "Proposal | None"]:
    """MCP 서버가 부르는 도구 하나 → (AI 에게 돌려줄 값 — 이름으로 된 그대로, 만든 제안). 가리기는 부르는 쪽이."""
    real = names.back_value(args or {})                # 수임처N → 이름(이 PC 안에서만)
    if name == "list_schedule":
        return _list_schedule(ctx, real), None
    if name == "office_status":
        return _office_status(ctx, real), None
    if name == "voucher_stats":
        return _voucher_stats(ctx, real), None
    if name in CHANGE_TOOLS:
        _check(name, real, ctx)
        p = Proposal(id="p" + uuid.uuid4().hex[:8], tool=name, args=real, text=_describe(name, real, ctx))
        return {"proposal": p.id, "status": "제안을 화면에 띄웠습니다 — 담당자가 확인 단추를 눌러야 적용됩니다."}, p
    raise AssistantError(f"모르는 도구 {name}")


@dataclass
class Proposal:
    id: str
    tool: str
    args: dict                     # 이름으로 돌린 값(이 PC 안)
    text: str                      # 화면에 보일 한 줄
    done: str = ""                 # 적용한 때(두 번 누르지 않게)


def _describe(tool: str, a: dict, ctx) -> str:
    from kafa import schedule
    if tool == "propose_add_event":
        return f"일정 넣기 — {a.get('date')} {a.get('time') or ''} {a.get('title')}".replace("  ", " ") + (
            f" · {a['client']}" if a.get("client") else "")
    if tool in ("propose_move_event", "propose_cancel_event"):
        ev = next((e for e in schedule.load(_paths(ctx).internal)["events"] if e.get("id") == a.get("id")), None)
        if ev is None:
            raise AssistantError("그 id 의 일정이 없습니다 — list_schedule 로 다시 찾으세요")
        name = f"{ev['date']} {ev.get('time') or ''} {ev['title']}".replace("  ", " ")
        return (f"일정 옮기기 — {name} → {a.get('date')} {a.get('time') or ''}".rstrip()
                if tool == "propose_move_event" else f"일정 지우기 — {name}")
    if tool == "propose_add_run":
        run = {"kind": a.get("kind"), "when": _when_of(a), "clients": a.get("clients") or [], "parts": a.get("parts") or []}
        return "예약 — " + schedule.describe_run(run)
    if tool == "propose_cancel_run":
        run = next((r for r in schedule.load(_paths(ctx).internal)["runs"] if r.get("id") == a.get("id")), None)
        if run is None:
            raise AssistantError("그 id 의 예약이 없습니다 — list_schedule 로 다시 찾으세요")
        return "예약 지우기 — " + schedule.describe_run(run)
    raise AssistantError("모르는 도구")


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
    """담당자가 '확인'을 누른 제안을 적용 → 화면에 보일 한 줄."""
    from kafa import schedule
    internal = _paths(ctx).internal
    a = p.args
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
    raise AssistantError("모르는 제안입니다")


# ── 대화(Claude Code CLI) ──

@dataclass
class Conversation:
    """이 PC 메모리의 대화(글만 — 이름은 원래대로 둔다, 보낼 때마다 다시 가린다)."""
    turns: list = field(default_factory=list)           # [{"role": "user"|"assistant", "text": ..., "sources": [...], "proposals": [...]}]
    proposals: dict = field(default_factory=dict)       # id → Proposal
    lock: threading.Lock = field(default_factory=threading.Lock)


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
    names = Names(_clients(ctx), _vendors(ctx))
    text = names.out(mask_photo("\n".join(got.lines), ctx.config_dir)).strip()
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
            lines.append(("담당자: " if t["role"] == "user" else "비서: ") + names.out(t["text"]))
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
    work = _work_dir(ctx)
    for old in work.glob("*.jsonl"):                     # 지난 질문의 제안 파일(이미 읽었다)
        old.unlink(missing_ok=True)
    (work / "system.txt").write_text(system, encoding="utf-8")
    (work / "names.json").write_text(json.dumps({"clients": names.clients, "vendors": sorted(names.vendors)},
                                                ensure_ascii=False), encoding="utf-8")
    env = {"KAFA_BASE": str(ctx.base), "KAFA_ASK_DIR": str(work), "KAFA_ASK_ID": ask_id,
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
                           cwd=str(work), timeout=cfg["timeout"], env={**os.environ, "NO_COLOR": "1"}, **hidden())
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
    return out


def _read_proposals(ctx, conv: Conversation, ask_id: str) -> list[Proposal]:
    """MCP 서버(kafa/assistant_mcp.py)가 이번 질문에서 만든 제안 — 이 PC 의 파일로 건너온다."""
    f = _work_dir(ctx) / f"{ask_id}.jsonl"
    out = []
    if not f.exists():
        return out
    for line in f.read_text(encoding="utf-8").splitlines():
        try:
            d = json.loads(line)
        except ValueError:
            continue
        p = Proposal(id=str(d["id"]), tool=str(d["tool"]), args=d.get("args") or {}, text=str(d.get("text") or ""))
        conv.proposals[p.id] = p
        out.append(p)
    f.unlink(missing_ok=True)
    return out


def ask(ctx, conv: Conversation, text: str, *, now: datetime | None = None, runner=None, attach: str = "",
        attach_kind: str = "photo") -> dict:
    """질문 하나 → {"text", "sources", "proposals"}. 이 PC 의 Claude Code CLI(구독 로그인)가 답한다.
    runner: 시험에서 CLI 대신(system, prompt, names, ask_id → CLI 의 json 결과)."""
    from kafa.office import load_name
    text = " ".join(str(text or "").split())[:2000]
    attach = "\n".join(ln.rstrip() for ln in str(attach or "").splitlines() if ln.strip())
    if attach:                                       # 화면에서 고친 글도 보내기 전에 한 번 더 가린다(파일 요약은 이미 가린 모양 — 이름 · 번호만 다시)
        nm = Names(_clients(ctx), _vendors(ctx))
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
    names = Names(_clients(ctx), _vendors(ctx))
    today = (now or datetime.now()).date()
    try:
        office = str(load_name() or "")
    except Exception:  # noqa: BLE001
        office = ""
    system = system_prompt(today, names.out(office), web=cfg["web"], domains=cfg["domains"])
    ask_id = "a" + uuid.uuid4().hex[:10]
    with conv.lock:
        prompt = _prompt(conv, names, text, attach, kind)
        runner = runner or getattr(ctx, "assistant_runner", None)
        data = (runner(system, prompt, names, ask_id) if runner
                else _run_cli(ctx, cfg, system=system, prompt=prompt, names=names, ask_id=ask_id))
        made = _read_proposals(ctx, conv, ask_id)
    answer = names.back(str(data.get("result") or "")).strip()
    answer, sources = _split_sources(answer, cfg["domains"])
    answer = re.sub(r"\n{3,}", "\n\n", answer)
    seen, uniq = set(), []
    for s_ in sources:
        if s_["url"] not in seen:
            seen.add(s_["url"])
            uniq.append(s_)
    props = [{"id": p.id, "text": p.text} for p in made]
    what = "파일 요약" if kind == "file" else "사진 글자"
    conv.turns.append({"role": "user", "text": text + (f"\n[{what} {len(attach.splitlines())}줄 함께 보냄]" if attach else "")})
    conv.turns.append({"role": "assistant", "text": answer, "sources": uniq, "proposals": props})
    return {"text": answer, "sources": uniq, "proposals": props}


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
    names = Names(_clients(ctx), _vendors(ctx))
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
        data = (runner(MAP_SYSTEM, prompt, names, ask_id) if runner
                else _run_cli(ctx, {**cfg, "web": False}, system=MAP_SYSTEM, prompt=prompt, names=names, ask_id=ask_id))
    try:
        got = parse_ai(names.back(str(data.get("result") or "")))
    except FileAIError as e:
        raise AssistantError(str(e)) from e
    if isinstance(got, dict) and want == "statement":
        got["target"] = "statement"
    return got


def confirm(ctx, conv: Conversation, pid: str, ok: bool = True) -> dict:
    p = conv.proposals.get(str(pid))
    if p is None:
        raise AssistantError("그 제안을 찾지 못했습니다(프로그램을 다시 켜면 제안이 사라집니다) — 다시 말해 주세요.")
    if p.done:
        return {"ok": True, "message": p.done, "already": True}
    if not ok:
        p.done = "취소했습니다"
        return {"ok": True, "message": p.done}
    from kafa.schedule import ScheduleError
    try:
        p.done = apply(ctx, p)
    except ScheduleError as e:
        raise AssistantError(str(e)) from e
    return {"ok": True, "message": p.done}
