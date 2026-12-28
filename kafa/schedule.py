"""사무실 일정 · 자동 실행 예약 — 이 PC 의 `_내부/schedule.json` 한 파일(레포 밖, 수임처 이름이 들어간다).

- 일정(events): 담당자가 적어 두는 사무실 일 — {id, date, time, title, client, memo, created}.
  신고 기한(config/calendar.yaml)과 함께 홈 '다가오는 신고' · 달력에 보인다.
- 자동 실행 예약(runs): 프로그램이 켜져 있는 동안 정한 때에 스스로 하는 일.
  kind: prepare(처리하기 — 사람 없이 돈다) · collect(위하고 자동 받기 — 위하고 창을 열고, 로그인은 사람이).
  when: {"repeat": "monthly", "day": 16, "time": "09:00"} 또는 {"repeat": "once", "date": "2026-12-20", "time": "09:00"}.
  clients: [] 이면 모든 수임처. parts: collect 의 받을 것(cards · basics).
- 프로그램이 꺼져 있던 동안의 예약은 켜질 때 따라잡는다(catch_up_days 안 — 너무 지난 것은 건너뛰고 기록만).
업무 비서(kafa/assistant.py)와 화면의 일정 · 예약 목록이 이 모듈만 거쳐 바꾼다.
"""
from __future__ import annotations

import calendar as _cal
import re
import threading
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path

FILE = "schedule.json"
KINDS = {"prepare": "처리하기", "collect": "위하고 자동 받기"}
PARTS = ("cards", "basics")
CATCH_UP_DAYS = 7
_LOCK = threading.Lock()


class ScheduleError(ValueError):
    """화면에 그대로 보여 줄 말."""


def _path(internal) -> Path:
    return Path(internal) / FILE


def load(internal) -> dict:
    from kafa.jsonstore import load_json
    data = load_json(_path(internal), {}) or {}
    return {"events": [e for e in data.get("events") or [] if isinstance(e, dict)],
            "runs": [r for r in data.get("runs") or [] if isinstance(r, dict)]}


def _save(internal, data: dict) -> None:
    from kafa.jsonstore import save_json
    save_json(_path(internal), data)


def _new_id(prefix: str) -> str:
    return prefix + uuid.uuid4().hex[:8]


# ── 값 고르기 ──

def _date(v) -> str:
    s = str(v or "").strip()
    try:
        return date.fromisoformat(s).isoformat()
    except ValueError as e:
        raise ScheduleError(f"날짜는 2026-12-20 처럼 적어 주세요('{s}').") from e


def _time(v, *, required: bool = False) -> str:
    s = str(v or "").strip()
    if not s:
        if required:
            raise ScheduleError("시간을 09:00 처럼 적어 주세요.")
        return ""
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", s)
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        raise ScheduleError(f"시간은 09:00 처럼 적어 주세요('{s}').")
    return f"{int(m.group(1)):02d}:{m.group(2)}"


def _text(v, limit: int = 200) -> str:
    return " ".join(str(v or "").split())[:limit]


# ── 일정 ──

def add_event(internal, *, date_: str, title: str, time_: str = "", client: str = "", memo: str = "") -> dict:
    title = _text(title, 120)
    if not title:
        raise ScheduleError("일정 이름을 적어 주세요.")
    ev = {"id": _new_id("e"), "date": _date(date_), "time": _time(time_), "title": title,
          "client": _text(client, 80), "memo": _text(memo, 500), "created": datetime.now().strftime("%Y-%m-%d %H:%M")}
    with _LOCK:
        data = load(internal)
        data["events"].append(ev)
        _save(internal, data)
    return ev


def _find(items: list, id_: str, what: str) -> dict:
    for x in items:
        if x.get("id") == id_:
            return x
    raise ScheduleError(f"그 {what}을 찾지 못했습니다(이미 지웠을 수 있습니다).")   # 일정 · 예약 — 둘 다 받침이 있다


def remove_event(internal, id_: str) -> dict:
    with _LOCK:
        data = load(internal)
        ev = _find(data["events"], str(id_), "일정")
        data["events"] = [e for e in data["events"] if e is not ev]
        _save(internal, data)
    return ev


def update_event(internal, id_: str, *, date_: str, title: str, time_: str = "", client: str = "") -> dict:
    """넣은 일정 고치기 — 날짜 · 시간 · 이름 · 수임처(메모 · 만든 때는 그대로)."""
    title = _text(title, 120)
    if not title:
        raise ScheduleError("일정 이름을 적어 주세요.")
    with _LOCK:
        data = load(internal)
        ev = _find(data["events"], str(id_), "일정")
        ev.update(date=_date(date_), time=_time(time_), title=title, client=_text(client, 80))
        _save(internal, data)
    return ev


def move_event(internal, id_: str, *, date_: str, time_: str | None = None) -> dict:
    with _LOCK:
        data = load(internal)
        ev = _find(data["events"], str(id_), "일정")
        ev["date"] = _date(date_)
        if time_ is not None:
            ev["time"] = _time(time_)
        _save(internal, data)
    return ev


def rename_client(internal, old: str, new: str, changed: dict | None = None) -> int:
    """수임처 이름 바꾸기 · 합치기를 따라간다 — 예약의 수임처 목록과 일정의 수임처(아홉 번째 써 보기 중간: 예약이 옛 이름 그대로라
    그날 없는 이름으로 처리를 불러 '파일 0개'로만 남았다). 합치기는 두 이름이 하나로(겹치면 하나만). 바꾼 예약 · 일정 수.
    changed 를 주면 바꾼 것을 적는다 {runs: {id: [전, 뒤]}, events: [id]} — 합치기를 되돌릴 때 undo_rename 이 그것만 되돌린다."""
    old, new = str(old or "").strip(), _text(new, 80)
    if not old or not new or old == new:
        return 0
    with _LOCK:
        data = load(internal)
        n = 0
        for r in data["runs"]:
            cl = list(r.get("clients") or [])
            if old in cl:
                r["clients"] = sorted({new if c == old else c for c in cl})
                n += 1
                if changed is not None and r.get("id"):
                    changed.setdefault("runs", {})[r["id"]] = [cl, list(r["clients"])]
        for e in data["events"]:
            if e.get("client") == old:
                e["client"] = new
                n += 1
                if changed is not None and e.get("id"):
                    changed.setdefault("events", []).append(e["id"])
        if n:
            _save(internal, data)
    return n


def undo_rename(internal, old: str, new: str, changed: dict, counts: dict | None = None) -> int:
    """rename_client 가 적은 것만 되돌린다(합치기 되돌리기) — 그 뒤 사람이 수임처를 고친 예약 · 일정, 지운 것은 그대로. 되돌린 수.
    counts 를 주면 {runs, events} 로 나눠 적는다 — 돌아온 것만 말하게(열 번째 써 보기 낮음: 일정은 그대로인데 '예약 · 일정')."""
    old, new = str(old or "").strip(), str(new or "").strip()
    runs, events = (changed or {}).get("runs") or {}, set((changed or {}).get("events") or [])
    if not old or not (runs or events):
        return 0
    with _LOCK:
        data = load(internal)
        n = 0
        nr = ne = 0
        for r in data["runs"]:
            was = runs.get(r.get("id"))
            if isinstance(was, list) and len(was) == 2 and list(r.get("clients") or []) == list(was[1]):
                r["clients"] = list(was[0])
                nr += 1
        for e in data["events"]:
            if e.get("id") in events and e.get("client") == new:
                e["client"] = old
                ne += 1
        n = nr + ne
        if counts is not None:
            counts.update(runs=nr, events=ne)
        if n:
            _save(internal, data)
    return n


def uses_client(internal, names) -> dict:
    """그 수임처(들)를 쓰는 예약 · 일정 수 — 삭제 확인 창에 적는다. {runs, events}."""
    want = {str(n or "").strip() for n in (names or []) if str(n or "").strip()}
    data = load(internal)
    return {"runs": sum(1 for r in data["runs"] if want & set(r.get("clients") or [])),
            "events": sum(1 for e in data["events"] if e.get("client") in want)}


def events_between(internal, start: date, end: date) -> list[dict]:
    """start ≤ 날짜 ≤ end 인 일정 — 날짜 · 시간 순."""
    out = []
    for e in load(internal)["events"]:
        try:
            d = date.fromisoformat(str(e.get("date")))
        except ValueError:
            continue
        if start <= d <= end:
            out.append(e)
    return sorted(out, key=lambda e: (e["date"], e.get("time") or "99:99", e.get("title") or ""))


# ── 자동 실행 예약 ──

def _when(when: dict) -> dict:
    when = dict(when or {})
    rep = str(when.get("repeat") or "").strip()
    t = _time(when.get("time"), required=True)
    if rep == "monthly":
        try:
            day = int(when.get("day"))
        except (TypeError, ValueError) as e:
            raise ScheduleError("매달 며칠에 할지 적어 주세요(1~31).") from e
        if not 1 <= day <= 31:
            raise ScheduleError("매달 며칠은 1~31 사이로 적어 주세요.")
        out = {"repeat": "monthly", "day": day, "time": t}
        if when.get("from"):                       # 시작하는 날 — 달력에서 누른 날부터(다섯 번째 써 보기 중간: 1월 27일을 눌렀는데 내일 돌았다)
            out["from"] = _date(when.get("from"))
        return out
    if rep == "once":
        return {"repeat": "once", "date": _date(when.get("date")), "time": t}
    raise ScheduleError("예약은 '매달' 또는 '한 번'만 됩니다.")


# 2026-12-19 사용자: 자동화 창은 아예 쓰지 않는다 — '켤 수 있다'는 안내는 하지 않고 위하고에서 받아 넣는 길만 알린다
COLLECT_OFF = "위하고 자동 받기는 쓰지 않아 예약할 수 없습니다 — 위하고(평소 Edge)에서 엑셀을 받아 '자료 넣기'로 넣으세요."


COLLECT_OFF_NOW = "위하고 자동 받기는 쓰지 않습니다 — 위하고(평소 Edge)에서 엑셀을 받아 '자료 넣기'로 넣으세요."


def _need_automation(message: str = COLLECT_OFF) -> None:
    """위하고 자동 받기 예약 — 자동화 창이 꺼져 있으면(기본, kafa/browser_mode.py) 받지 않는다(업무 비서 제안 길도)."""
    from kafa.browser_mode import automation_on
    if not automation_on():
        raise ScheduleError(message)


def add_run(internal, *, kind: str, when: dict, clients=None, parts=None, now: datetime | None = None) -> dict:
    if kind not in KINDS:
        raise ScheduleError("예약할 수 있는 일은 처리하기 · 위하고 자동 받기뿐입니다.")
    if kind == "collect":
        _need_automation()
    w = _when(when)
    if w["repeat"] == "once" and _at(w["date"], w["time"]) <= (now or datetime.now()):
        raise ScheduleError("이미 지난 때입니다 — 앞으로의 날짜 · 시간을 골라 주세요.")
    ps = [p for p in (parts or PARTS) if p in PARTS] if kind == "collect" else []
    if kind == "collect" and not ps:
        raise ScheduleError("받을 것을 골라 주세요(신용카드 매입 · 기초정보).")
    run = {"id": _new_id("r"), "kind": kind, "when": w,
           "clients": sorted({_text(c, 80) for c in (clients or []) if _text(c, 80)}),
           "parts": ps, "enabled": True, "created": (now or datetime.now()).strftime("%Y-%m-%d %H:%M"),
           "last_due": "", "last_run": "", "last_result": "", "pending": ""}
    with _LOCK:
        data = load(internal)
        data["runs"].append(run)
        _save(internal, data)
    return run


def remove_run(internal, id_: str) -> dict:
    with _LOCK:
        data = load(internal)
        run = _find(data["runs"], str(id_), "예약")
        data["runs"] = [r for r in data["runs"] if r is not run]
        _save(internal, data)
    return run


def update_run(internal, id_: str, **fields) -> dict:
    with _LOCK:
        data = load(internal)
        run = _find(data["runs"], str(id_), "예약")
        run.update(fields)
        _save(internal, data)
    return run


def _stamp(at: datetime) -> str:
    return at.strftime("%Y-%m-%d %H:%M")


def outstanding(run: dict, now: datetime, *, catch_up_days: int = CATCH_UP_DAYS) -> str:
    """아직 하지 않은 지난 차례 — 'YYYY-MM-DD HH:MM'(기다리는 것 · 예정 때가 지났는데 아직 돌지 않은 것), 없으면 ''.
    due_runs 와 같은 기준(만든 때 · 지난번 처리한 때 뒤, 너무 지난 것은 빼고)."""
    if not run.get("enabled", True):
        return ""
    if run.get("pending"):
        return str(run["pending"])
    try:
        at = last_due(run, now)
    except (KeyError, TypeError, ValueError):
        return ""
    if at is None or now - at > timedelta(days=catch_up_days):
        return ""
    s = _stamp(at)
    if (run.get("last_due") and s <= str(run["last_due"])) or (run.get("created") and s < str(run["created"])):
        return ""
    return s


def edit_run(internal, id_: str, *, kind: str, when: dict, clients=None, parts=None, now: datetime | None = None) -> dict:
    """예약 고치기 — 무엇을 · 언제 · 어느 수임처를 바꾼다(네 번째 써 보기 낮음: 지우고 다시 넣어야 했다).
    - 때가 그대로면(수임처 · 받을 것만 고침) 만든 때 · 지난번 · 기다리는 차례를 그대로 둔다 — 기다리던 이번 차례가 사라지지 않게(검토 후속).
    - 때를 바꾸면 만든 때를 지금으로 — 바꾼 때가 이미 지났어도 따라잡아 바로 돌지 않게(due_runs 는 만든 때 앞의 예정을 건너뛴다).
      다만 옛 때로 이미 지났는데 아직 하지 않은 이번 달 차례가 있고 새 때로는 그 달에 돌지 않으면 '기다리는 예약'(pending)으로 남겨
      홈 '지금 하기'로 보이게 한다(조용히 건너뛰지 않게). 돌려준 값의 'kept' 가 그 차례다.
    - 한 번 예약은 고치면 다시 켠다(enabled) — 이미 돈 한 번 예약을 앞날로 옮겨도 돌지 않았다(검토 후속)."""
    if kind not in KINDS:
        raise ScheduleError("예약할 수 있는 일은 처리하기 · 위하고 자동 받기뿐입니다.")
    if kind == "collect":
        _need_automation()
    w = _when(when)
    now = now or datetime.now()
    if w["repeat"] == "once" and _at(w["date"], w["time"]) <= now:
        raise ScheduleError("이미 지난 때입니다 — 앞으로의 날짜 · 시간을 골라 주세요.")
    ps = [p for p in (parts or PARTS) if p in PARTS] if kind == "collect" else []
    if kind == "collect" and not ps:
        raise ScheduleError("받을 것을 골라 주세요(신용카드 매입 · 기초정보).")
    cl = sorted({_text(c, 80) for c in (clients or []) if _text(c, 80)})
    with _LOCK:
        data = load(internal)
        run = _find(data["runs"], str(id_), "예약")
        old_when = run.get("when") or {}
        kept = ""
        if old_when == w and run.get("kind") == kind and w["repeat"] == "monthly":
            run.update({"kind": kind, "when": w, "parts": ps, "clients": cl})   # 때 그대로 — 기다리는 차례 · 만든 때 그대로(저절로 다시 돈다)
        else:
            left = outstanding(run, now) if old_when.get("repeat") == "monthly" and run.get("kind") == kind else ""
            if left:
                probe = {"when": w, "enabled": True}
                nxt = next_due(probe, now)
                if nxt is not None and _stamp(nxt)[:7] == left[:7]:   # 새 때로 그 달에 돈다 — 따로 남기지 않는다
                    left = ""
            run.update({"kind": kind, "when": w, "parts": ps, "clients": cl,
                        "created": _stamp(now), "last_due": "", "pending": left,
                        **({"last_result": f"{left} 차례는 아직 하지 않았습니다 — 홈 '지금 하기'로 할 수 있습니다"} if left else {}),
                        **({"enabled": True} if w["repeat"] == "once" else {})})
            kept = left
        _save(internal, data)
    return {**run, "kept": kept}


def _at(d: str, t: str) -> datetime:
    return datetime.fromisoformat(f"{d}T{t or '00:00'}")


def _monthly_at(year: int, month: int, day: int, t: str) -> datetime:
    return _at(date(year, month, min(day, _cal.monthrange(year, month)[1])).isoformat(), t)


def _from(w: dict) -> datetime | None:
    """매달 예약의 시작하는 날(그날 0시) — 없으면 None."""
    try:
        return datetime.fromisoformat(str(w["from"])[:10]) if w.get("from") else None
    except (TypeError, ValueError):
        return None


def last_due(run: dict, now: datetime) -> datetime | None:
    """now 이전(같은 때 포함)의 가장 최근 예정 때."""
    w = run.get("when") or {}
    if w.get("repeat") == "once":
        at = _at(w["date"], w["time"])
        return at if at <= now else None
    if w.get("repeat") == "monthly":
        at = _monthly_at(now.year, now.month, int(w["day"]), w["time"])
        if at > now:
            y, m = (now.year - 1, 12) if now.month == 1 else (now.year, now.month - 1)
            at = _monthly_at(y, m, int(w["day"]), w["time"])
        start = _from(w)
        return None if start and at < start else at
    return None


def next_due(run: dict, now: datetime) -> datetime | None:
    """now 다음의 예정 때(꺼 둔 예약 · 끝난 한 번은 None)."""
    if not run.get("enabled", True):
        return None
    w = run.get("when") or {}
    if w.get("repeat") == "once":
        at = _at(w["date"], w["time"])
        return at if at > now and not run.get("last_due") else None
    if w.get("repeat") == "monthly":
        start = _from(w)
        base = max(now, start - timedelta(microseconds=1)) if start else now
        at = _monthly_at(base.year, base.month, int(w["day"]), w["time"])
        if at <= base:
            y, m = (base.year + 1, 1) if base.month == 12 else (base.year, base.month + 1)
            at = _monthly_at(y, m, int(w["day"]), w["time"])
        return at
    return None


def due_runs(internal, now: datetime | None = None, *, catch_up_days: int = CATCH_UP_DAYS) -> list[tuple[dict, datetime, bool]]:
    """지금 할 예약 — [(예약, 예정 때, 너무 지났나)]. 예정 때가 만든 때 · 지난번 처리한 때보다 뒤인 것만.
    너무 지난 것(catch_up_days 넘게)은 하지 않고 건너뛴 것으로 기록하게 stale=True 로 돌려준다."""
    now = now or datetime.now()
    out = []
    for run in load(internal)["runs"]:
        if not run.get("enabled", True) or run.get("kind") not in KINDS:
            continue
        try:
            at = last_due(run, now)
        except (KeyError, TypeError, ValueError):
            continue
        if at is None:
            continue
        floor = str(run.get("last_due") or "")
        created = str(run.get("created") or "")
        if floor and at.strftime("%Y-%m-%d %H:%M") <= floor:
            continue
        if created and at.strftime("%Y-%m-%d %H:%M") < created:
            continue
        out.append((run, at, now - at > timedelta(days=catch_up_days)))
    return out


def describe_when(w: dict) -> str:
    if w.get("repeat") == "monthly":
        start = _from(w)
        from kafa.progress import kr_day                # 날짜 모양 하나(일곱 번째 써 보기 낮음)
        since = (f" ({kr_day(start.date())}부터)" if start and start.date() > date.today() else "")
        return f"매달 {w.get('day')}일 {w.get('time')}{since}"
    if w.get("repeat") == "once":                      # 카드 · 일정 상자와 같은 날짜 모양(다섯 번째 써 보기 — '2027-01-01'만 옛 모양이었다)
        try:
            from kafa.progress import kr_day
            day = kr_day(date.fromisoformat(str(w.get("date"))[:10]))
        except (TypeError, ValueError):
            day = str(w.get("date") or "")
        return f"한 번 {day} {w.get('time')}"
    return ""


def run_phrase(run: dict) -> str:
    """'2027년 1월 5일(화) 14:00 · 한 번 · 가나상사 처리하기' / '매달 31일 09:00 · 가나상사 처리하기' — 지우기 확인 · 알림 · 고치기 창 ·
    직접 하신 일 기록이 같은 말(열 번째 써 보기 중간 · 낮음: 넣을 때 · 지울 때 · 고치기 창이 서로 다른 꼴이었다).
    일정과 같은 '날짜 시각 · 수임처 · 내용' 꼴(열한 번째 써 보기 낮음)."""
    from kafa.progress import kr_day
    w = run.get("when") or {}
    who = ", ".join(run.get("clients") or []) or "모든 수임처"
    what = KINDS.get(run.get("kind"), run.get("kind") or "")
    when = (f"매달 {w.get('day')}일 {w.get('time')}" if w.get("repeat") == "monthly"
            else f"{kr_day(w.get('date'))} {w.get('time') or ''}".strip() + " · 한 번")
    return f"{when} · {who} {what}".strip()


def event_phrase(ev: dict) -> str:
    """'2027년 1월 5일(화) 15:00 · 가나상사 · 세무서 방문' — 예약과 같은 '날짜 시각 · 수임처 · 내용' 꼴(열한 번째 써 보기 낮음:
    '세무서 방문(서류 지참)(가나상사)'처럼 괄호가 겹쳤다). 수임처가 제목에 들어 있으면 수임처는 빼고."""
    from kafa.progress import kr_day
    title, client = str(ev.get("title") or "").strip(), str(ev.get("client") or "")
    when = f"{kr_day(ev.get('date'))}{' ' + ev['time'] if ev.get('time') else ''}"
    return " · ".join(x for x in (when, client if client and client not in title else "", title) if x)


def describe_run(run: dict) -> str:
    who = ", ".join(run.get("clients") or []) or "모든 수임처"
    what = KINDS.get(run.get("kind"), run.get("kind"))
    if run.get("kind") == "collect":
        what += "(" + " · ".join({"cards": "신용카드", "basics": "기초정보"}[p] for p in run.get("parts") or PARTS) + ")"
    return f"{describe_when(run.get('when') or {})} — {what} · {who}"


def view(internal, now: datetime | None = None, *, days: int = 60) -> dict:
    """화면 · 업무 비서가 보는 목록 — 오늘부터 days 일 안 일정과 모든 예약(다음 때 · 마지막 결과)."""
    now = now or datetime.now()
    today = now.date()
    events = events_between(internal, today - timedelta(days=1), today + timedelta(days=days))
    runs = []
    for r in load(internal)["runs"]:
        try:
            nxt = next_due(r, now)
            text = describe_run(r)
        except (KeyError, TypeError, ValueError):
            continue
        runs.append({**r, "text": text, "next": nxt.strftime("%Y-%m-%d %H:%M") if nxt else ""})
    for e in events:
        e["days"] = (date.fromisoformat(e["date"]) - today).days
    return {"events": events, "runs": runs}
