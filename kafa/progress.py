"""이번 달 진행 — 수임처별 단계(자료 → 전표 검토 → 업로드본 → 위하고 올림)와 다가오는 신고 기한.

'위하고에 올림'은 kafa 가 알 수 없어 담당자가 표시한다 — `_내부/progress.json` {기간: {수임처: 표시한 때}}.
신고 기한은 config/calendar.yaml(일반 기한 — 담당자가 고쳐 쓴다, 근거는 docs/domain_notes.md).
"""
from __future__ import annotations

import calendar as _cal
import json
from datetime import date, datetime, timedelta
from pathlib import Path


def default_period(today: date | None = None) -> str:
    """보통 지난달 카드 사용분을 이번 달에 처리한다 — 기본은 지난달."""
    today = today or date.today()
    return (today.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")


# ── 신고 기한 ──

_CAL_CACHE: dict = {}


def _load_calendar(config_dir: str | None) -> dict:
    """config/calendar.yaml — 파일이 바뀌지 않았으면 읽어 둔 것(진행표가 수임처마다 불러 화면이 1초 넘게 걸렸다 — 2026-12-16).
    돌려준 dict 는 고치지 않는다(같은 것을 함께 쓴다)."""
    import yaml
    base = Path(config_dir) if config_dir else Path(__file__).resolve().parents[1] / "config"
    p = base / "calendar.yaml"
    try:
        st = p.stat()
    except OSError:
        return {}
    key = (str(p), st.st_mtime_ns, st.st_size)
    hit = _CAL_CACHE.get(str(p))
    if hit and hit[0] == key:
        return hit[1]
    data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    _CAL_CACHE[str(p)] = (key, data)
    return data


def holiday_names(cfg: dict) -> dict:
    """설정의 공휴일 → {날짜: 이름}. 글자('2027-01-01')로도, {date, name} 으로도 적을 수 있다. 잘못 적은 줄은 건너뛴다."""
    out: dict = {}
    for h in cfg.get("holidays") or []:
        d, name = (h.get("date"), h.get("name") or "") if isinstance(h, dict) else (h, "")
        try:
            out[date.fromisoformat(str(d))] = str(name or "공휴일")
        except (TypeError, ValueError):
            continue
    return out


def _next_open_day(d: date, holidays) -> date:
    while d.weekday() >= 5 or d in holidays:
        d += timedelta(days=1)
    return d


def _candidates(item: dict, start: date, end: date):
    if item.get("monthly"):
        day = int(item["monthly"])
        y, m = start.year, start.month
        while date(y, m, 1) <= end:
            yield date(y, m, min(day, _cal.monthrange(y, m)[1]))
            y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    elif item.get("yearly"):
        mm, dd = (int(x) for x in str(item["yearly"]).split("-"))
        for y in range(start.year, end.year + 1):
            yield date(y, mm, min(dd, _cal.monthrange(y, mm)[1]))


def upcoming(today: date | None = None, *, days: int | None = None, config_dir: str | None = None) -> list[dict]:
    """오늘부터 days 일 안의 기한(주말 · 공휴일이면 다음 날로 미룬 날) — 가까운 순."""
    today = today or date.today()
    cfg = _load_calendar(config_dir)
    days = int(days if days is not None else cfg.get("show_days", 45))
    holidays = set(holiday_names(cfg))
    end = today + timedelta(days=days)
    out = []
    for item in cfg.get("deadlines") or []:
        for due in _candidates(item, today - timedelta(days=7), end):
            moved = _next_open_day(due, holidays)
            if today <= moved <= end:
                out.append({"name": str(item.get("name") or ""), "date": moved.isoformat(), "days": (moved - today).days,
                            "moved": moved != due, "note": str(item.get("note") or "")})
    return sorted(out, key=lambda x: (x["date"], x["name"]))


def month_holidays(year: int, month: int, *, config_dir: str | None = None) -> tuple[list[dict], bool]:
    """그 달 공휴일([{date, name}]) · 그 해 공휴일이 설정에 있는지(없으면 달력이 알린다 — 해마다 넣어야 한다)."""
    names = holiday_names(_load_calendar(config_dir))
    days = [{"date": d.isoformat(), "name": n} for d, n in sorted(names.items()) if d.year == year and d.month == month]
    return days, any(d.year == year for d in names)


def month_deadlines(year: int, month: int, today: date | None = None, *, config_dir: str | None = None) -> list[dict]:
    """그 달의 기한 전부(지난 날 포함) — 달력 보기. 주말 · 공휴일이면 다음 날로 미룬 날, days 는 오늘부터(지났으면 음수)."""
    today = today or date.today()
    cfg = _load_calendar(config_dir)
    holidays = set(holiday_names(cfg))
    first = date(year, month, 1)
    last = date(year, month, _cal.monthrange(year, month)[1])
    out = []
    for item in cfg.get("deadlines") or []:
        for due in _candidates(item, first - timedelta(days=10), last):
            moved = _next_open_day(due, holidays)
            if first <= moved <= last:
                out.append({"name": str(item.get("name") or ""), "date": moved.isoformat(), "days": (moved - today).days,
                            "moved": moved != due, "note": str(item.get("note") or "")})
    return sorted(out, key=lambda x: (x["date"], x["name"]))


# ── 부가세 신고 주기 ──

VAT_CYCLES = ("분기", "반기", "연")


def vat_cycle(profile: dict | None, config_dir: str | None = None) -> tuple[str, bool]:
    """(주기, 자동인가) — 수임처 속성 vat_cycle 이 있으면 그것, 없으면 법인 분기 · 개인 반기(config)."""
    v = str((profile or {}).get("vat_cycle") or "").strip()
    if v in VAT_CYCLES:
        return v, False
    default = ((_load_calendar(config_dir).get("vat") or {}).get("default") or {})
    kind = "corporate" if (profile or {}).get("client_type") == "corporate" else "individual"
    return str(default.get(kind) or ("분기" if kind == "corporate" else "반기")), True


def next_vat(cycle: str, today: date | None = None, *, config_dir: str | None = None) -> dict | None:
    """그 주기에서 오늘 이후 가장 가까운 부가세 신고 — {name, due(주말 · 공휴일이면 미룬 날), days, months[YYYY-MM]}."""
    today = today or date.today()
    cfg = _load_calendar(config_dir)
    holidays = set(holiday_names(cfg))
    best = None
    for item in ((cfg.get("vat") or {}).get("cycles") or {}).get(cycle) or []:
        m1, m2 = (int(x) for x in str(item["months"]).split("-"))
        dm, dd = (int(x) for x in str(item["due"]).split("-"))
        for year in (today.year - 1, today.year):                    # 그 해 months 의 신고
            due_year = year + (1 if dm <= m2 else 0)                  # 기한이 months 보다 앞 달이면 다음 해(2기 확정 → 1월)
            due = _next_open_day(date(due_year, dm, dd), holidays)
            if due < today:
                continue
            if best is None or due < best["due"]:
                best = {"name": str(item.get("name") or ""), "due": due,
                        "months": [f"{year}-{m:02d}" for m in range(m1, m2 + 1)]}
    if best is None:
        return None
    return {**best, "due": best["due"].isoformat(), "days": (best["due"] - today).days}


# ── 위하고 올림 표시 ──

def _marks_path(internal: Path) -> Path:
    return Path(internal) / "progress.json"


def load_marks(internal: Path) -> dict:
    p = _marks_path(internal)
    try:
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    except (OSError, ValueError):
        return {}


def set_mark(internal: Path, period: str, client: str, on: bool) -> dict:
    marks = load_marks(internal)
    month = marks.setdefault(str(period), {})
    if on:
        month[str(client)] = datetime.now().strftime("%Y-%m-%d %H:%M")
    else:
        month.pop(str(client), None)
    if not month:
        marks.pop(str(period), None)
    p = _marks_path(internal)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(marks, ensure_ascii=False, indent=1), encoding="utf-8")
    return marks


# ── 단계 ──

STAGE_ORDER = ("review", "received", "upload", "none", "processed", "done")


def _kr_md(stamp: str) -> str:
    """'2026-12-22 22:42' → '12월 22일(화)'. 모양이 다르면 앞 10자 그대로."""
    try:
        d = date.fromisoformat(str(stamp)[:10])
    except ValueError:
        return str(stamp)[5:10]
    return f"{d.month}월 {d.day}일({'월화수목금토일'[d.weekday()]})"


def stage_of(*, waiting: int, sheet_rows: int, sheet_pick: int, uploads: int, processed: int, marked: str,
             problems: int = 0, readable: int | None = None, unreadable: int = 0, kafa_work: bool = True) -> tuple[str, str]:
    """(단계, 한 줄 설명). 뒤 단계가 앞 단계를 이긴다 — 위하고에 올렸다고 표시했으면 끝.
    unreadable: 읽지 못한 받은 파일 수 — '처리 전'으로 세지 않고 따로 알린다(다섯 번째 써 보기)."""
    if marked:
        if not kafa_work:                         # kafa 기록 없이 '끝'으로만 표시한 달 — kafa 로 올린 것처럼 보였다(다섯 번째 써 보기 낮음)
            return "done", f"끝 — 위하고에서 처리 · {_kr_md(marked)} 표시"   # 괄호가 겹쳤다('(표시 12월 26일(토))' — 여섯 번째 써 보기 낮음)
        return "done", f"끝 — {_kr_md(marked)} 위하고에 올림"   # 괄호가 겹치지 않게 '12월 22일(화) 위하고에 올림'(세 번째 써 보기 낮음)
    if sheet_rows:
        parts = ([f"계정 없음 {sheet_pick}"] if sheet_pick else []) + ([f"고칠 곳 {problems}"] if problems else []) \
            + ([f"읽지 못한 파일 {unreadable}"] if unreadable else [])
        return "review", "전표 검토 — " + (" · ".join(parts) if parts else "업로드본 만들기")
    fresh = waiting if readable is None else readable   # 처리하기가 읽는 파일(.xlsx)만 — 옛 .xls 가 남아 늘 '처리하기'에 묶이지 않게(검토 후속)
    if uploads and fresh:                         # 업로드본을 만든 뒤 새 파일이 왔다 — 처리하기가 먼저(세 번째 써 보기: '업로드 대기'에 머물렀다)
        return "received", f"새 자료 {fresh}개 받음(업로드본 {uploads}개 있음)"   # 단추가 '처리하기' — 글은 되풀이하지 않는다(전체 써 보기 낮음)
    if uploads:
        # 둘 이상이면 수를 밝힌다 — 목록은 '2개 — 모두 올리세요'인데 보드는 '업로드본 있음'뿐이었다(여섯 번째 써 보기 낮음)
        return "upload", (f"업로드본 {uploads}개 — 모두 위하고에 올리기" if uploads > 1 else "업로드본 있음 — 위하고에 올리기")
    if waiting:
        return "received", f"자료 {waiting}개 받음"
    if unreadable:
        return "received", f"읽지 못한 파일 {unreadable}개 — 위하고에서 다시 받아 넣기"
    if processed:
        return "processed", "처리함"
    return "none", "자료 없음"
