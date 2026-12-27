"""이번 달 진행 — 수임처별 단계(자료 → 전표 검토 → 업로드본 → 위하고 올림)와 다가오는 신고 기한.

'위하고에 올림'은 kafa 가 알 수 없어 담당자가 표시한다 — `_내부/progress.json` {기간: {수임처: 표시한 때}}.
업로드본마다의 표시는 `_내부/<수임처 폴더>/_state/upload_marks.json` {"기간/파일": 표시한 때} — 달 표시가 풀려도(새 자료)
이미 올린 파일은 '올렸음'으로 남는다(일곱 번째 써 보기 높음). 수임처 폴더 안에 두어 이름 바꾸기 · 삭제 · 되살리기를 따라간다.
kafa 가 업로드본을 만든 때는 같은 곳 upload_builds.json — 표시한 뒤 다시 만든 파일만 '올렸음'이 풀린다(파일 시각으로 보지 않는다).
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
                            "moved": moved != due, "was": due.isoformat(), "note": str(item.get("note") or "")})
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
                            "moved": moved != due, "was": due.isoformat(), "note": str(item.get("note") or "")})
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


# ── 끝 표시에 붙인 한 마디(일곱 번째 써 보기 낮음: 대조표 다름이 남은 채 '그래도 끝으로' 한 곳) ──
# `_내부/progress_notes.json` {기간: {수임처: {"at": 표시한 때, "text": 한 마디}}} — 표시한 때가 지금 표시와 같을 때만 보인다
# (표시를 풀었다 다시 하면 옛 말이 붙지 않게).

def _notes_path(internal: Path) -> Path:
    return Path(internal) / "progress_notes.json"


def load_mark_notes(internal: Path) -> dict:
    p = _notes_path(internal)
    try:
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    except (OSError, ValueError):
        return {}


def set_mark_note(internal: Path, period: str, client: str, text: str) -> None:
    notes = load_mark_notes(internal)
    month = notes.setdefault(str(period), {})
    stamp = str((load_marks(internal).get(str(period)) or {}).get(str(client)) or "")
    if text and stamp:
        month[str(client)] = {"at": stamp, "text": str(text)}
    else:
        month.pop(str(client), None)
    if not month:
        notes.pop(str(period), None)
    p = _notes_path(internal)
    if not notes and not p.exists():
        return
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(notes, ensure_ascii=False, indent=1), encoding="utf-8")


def mark_note(notes: dict, marks: dict, period: str, client: str) -> str:
    """지금 끝 표시에 붙은 한 마디(표시한 때가 같을 때만)."""
    n = (notes.get(str(period)) or {}).get(str(client)) or {}
    stamp = str((marks.get(str(period)) or {}).get(str(client)) or "")
    return str(n.get("text") or "") if stamp and n.get("at") == stamp else ""


# ── 업로드본마다의 '위하고에 올림' 표시(일곱 번째 써 보기 높음) ──
# 예전에는 달 하나로만 표시해, 새 자료로 달 표시가 풀리면 이미 올린 파일까지 '올리세요'로 돌아갔다(같은 전표가 두 번 올라갈 뻔).

FILE_MARKS = "upload_marks.json"


def file_marks_path(internal: Path, folder: str) -> Path:
    return Path(internal) / str(folder) / "_state" / FILE_MARKS


def load_file_marks(internal: Path, folder: str) -> dict:
    """{"기간/파일": 표시한 때(초까지)}. 못 읽으면 빈 것."""
    p = file_marks_path(internal, folder)
    try:
        data = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    except (OSError, ValueError):
        return {}
    return {str(k): str(v) for k, v in data.items() if isinstance(v, str) and v} if isinstance(data, dict) else {}


def save_file_marks(internal: Path, folder: str, marks: dict) -> None:
    p = file_marks_path(internal, folder)
    if not marks and not p.exists():
        return
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(dict(sorted(marks.items())), ensure_ascii=False, indent=1), encoding="utf-8")


def _file_time(p: Path) -> str:
    return datetime.fromtimestamp(Path(p).stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S")


# kafa 가 업로드본을 만든 때 — {"기간/파일": 만든 때(초까지)}. '표시한 뒤 kafa 가 같은 이름으로 다시 만들었나'를 파일 시각(mtime)이 아니라
# 이 기록으로 본다(일곱 번째 써 보기 검토 뒤: 엑셀에서 열어 다시 저장만 해도 '올렸음'이 풀려 같은 전표를 또 올릴 뻔했다)
FILE_BUILDS = "upload_builds.json"


def file_builds_path(internal: Path, folder: str) -> Path:
    return Path(internal) / str(folder) / "_state" / FILE_BUILDS


def load_file_builds(internal: Path, folder: str) -> dict:
    p = file_builds_path(internal, folder)
    try:
        data = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    except (OSError, ValueError):
        return {}
    return {str(k): str(v) for k, v in data.items() if isinstance(v, str) and v} if isinstance(data, dict) else {}


def save_file_builds(internal: Path, folder: str, builds: dict) -> None:
    p = file_builds_path(internal, folder)
    if not builds and not p.exists():
        return
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(dict(sorted(builds.items())), ensure_ascii=False, indent=1), encoding="utf-8")


def note_file_builds(internal: Path, folder: str, period: str, names) -> None:
    """업로드본을 만들었다(desk.finish) — 그 파일들을 지금 만든 것으로 적는다."""
    names = [Path(str(n)).name for n in names or []]
    if not names:
        return
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    builds = load_file_builds(internal, folder)
    builds.update({f"{period}/{n}": now for n in names})
    save_file_builds(internal, folder, builds)


def kept_mark(key: str, fmarks: dict, builds: dict | None = None) -> str:
    """파일 표시가 아직 그 파일 것인가 — 표시한 뒤 kafa 가 같은 이름으로 다시 만들었으면 아니다(만든 기록이 표시보다 뒤).
    만든 기록이 없는(예전) 파일은 표시를 그대로 믿는다 — 파일 시각은 엑셀이 다시 저장해도 바뀐다."""
    stamp = fmarks.get(key) or ""
    if not stamp:
        return ""
    built = (builds or {}).get(key, "")
    return stamp if not built or built <= stamp else ""


def file_mark(p: Path, period: str, fmarks: dict, month_stamp: str = "", builds: dict | None = None) -> str:
    """그 업로드본을 '위하고에 올림'으로 표시한 때 — 아니면 ''.
    - 파일 표시가 있으면 그것(표시한 뒤 kafa 가 같은 이름으로 다시 만든 파일은 아니다 — builds: 만든 기록, kept_mark)
    - 그 달에 파일 표시가 하나도 없는 예전 기록이면 달 표시로 — 표시하기 전에 만든 파일만(표시 뒤에 만든 새 파일은 '올렸음'이 아니다:
      일곱 번째 써 보기 중간 — 대조표로 끝낸 달에 만든 업로드본이 '올렸음'으로 보였다). 만든 때는 만든 기록, 없으면(예전 파일) 파일 시각"""
    key = f"{period}/{Path(p).name}"
    if not Path(p).is_file():
        return ""
    if fmarks.get(key):
        return kept_mark(key, fmarks, builds)
    if month_stamp and not any(k.startswith(f"{period}/") for k in fmarks):
        try:
            made = (builds or {}).get(key) or _file_time(p)
        except OSError:
            return ""
        return month_stamp if made[:16] <= str(month_stamp)[:16] else ""
    return ""


# 합쳤다가 휴지통에서 되살린 곳의 업로드본을 돌려보내지 못했다 — 남긴 쪽 위하고에 올리면 안 된다(열 번째 써 보기 높음).
# {"기간/파일": {"from": 원래 수임처, "size": 크기, "sha": 내용 지문}} — 지문이 맞는 그 파일에만 붙는다(반박 검토: 이름으로만 적어 같은 이름의
# 다른 파일이 '올리지 마세요'로 빠졌다). 지문 없는 예전 기록은 이름으로
FOREIGN_UPLOADS = "upload_foreign.json"
_SIG_CACHE: dict[tuple, dict] = {}


def load_foreign(internal: Path, folder: str) -> dict:
    p = Path(internal) / str(folder) / "_state" / FOREIGN_UPLOADS
    try:
        data = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    except (OSError, ValueError):
        return {}
    return {str(k): v for k, v in data.items() if isinstance(v, dict) and v.get("from")} if isinstance(data, dict) else {}


def save_foreign(internal: Path, folder: str, data: dict) -> None:
    p = Path(internal) / str(folder) / "_state" / FOREIGN_UPLOADS
    if not data and not p.exists():
        return
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(dict(sorted(data.items())), ensure_ascii=False, indent=1), encoding="utf-8")


def file_sig(p: Path) -> dict:
    """파일 내용 지문 {size, sha} — 옮기거나 이름이 바뀌어도 같은 파일인지 본다. 못 읽으면 빈 것."""
    import hashlib
    try:
        st = Path(p).stat()
        key = (str(p), st.st_mtime_ns, st.st_size)
        if key not in _SIG_CACHE:
            _SIG_CACHE[key] = {"size": st.st_size, "sha": hashlib.sha256(Path(p).read_bytes()).hexdigest()[:24]}
        return dict(_SIG_CACHE[key])
    except OSError:
        return {}


def same_file(p: Path, entry: dict) -> bool:
    """기록(size · sha)이 그 파일인가 — 기록에 지문이 없으면(예전) 판단하지 않고 True."""
    if not isinstance(entry, dict) or "sha" not in entry:
        return True
    sig = file_sig(p)
    return bool(sig) and sig.get("size") == entry.get("size") and sig.get("sha") == entry.get("sha")


def foreign_entry(p: Path, frm: str) -> dict:
    return {"from": str(frm), **file_sig(p)}


def foreign_from(p: Path, period: str, data: dict) -> str:
    """그 업로드본이 남의 것으로 표시됐으면 원래 수임처 — 아니면 ''."""
    entry = (data or {}).get(f"{period}/{Path(p).name}")
    if not isinstance(entry, dict) or not entry.get("from") or not Path(p).is_file():
        return ""
    return str(entry["from"]) if same_file(p, entry) else ""


def month_files(uploads: Path, folder: str, period: str, internal: Path | None = None) -> list[Path]:
    """그 달 업로드본. internal 을 주면 남의 업로드본(합쳐 왔다가 돌려보내지 못한 것)은 뺀다 — 올릴 것 · 올렸음 표시에 세지 않게."""
    d = Path(uploads) / str(folder) / str(period)
    got = sorted(f for f in d.glob("*.xls") if f.is_file()) if d.is_dir() else []
    if internal is not None and got:
        foreign = load_foreign(internal, folder)
        if foreign:
            got = [f for f in got if not foreign_from(f, period, foreign)]
    return got


def freeze_file_marks(internal: Path, uploads: Path, folder: str, period: str, month_stamp: str) -> None:
    """표시를 바꾸기 전에(달 표시를 풀거나 · 다시 표시하거나 · 수임처를 합치기 전에) — 예전(달로만 표시) 기록의 '올렸음' 파일을
    파일 표시로 남긴다."""
    fm = load_file_marks(internal, folder)
    if any(k.startswith(f"{period}/") for k in fm) or not month_stamp:
        return
    builds = load_file_builds(internal, folder)
    got = {f"{period}/{f.name}": (month_stamp if len(month_stamp) > 16 else f"{month_stamp[:16]}:59")
           for f in month_files(uploads, folder, period, internal) if file_mark(f, period, fm, month_stamp, builds)}
    if got:
        save_file_marks(internal, folder, {**fm, **got})


def mark_files(internal: Path, uploads: Path, folder: str, period: str, on: bool, names=None, month_stamp: str = "") -> list[str]:
    """그 달 업로드본을 '올렸음'으로(on — 아직 표시 없는 파일만 지금 시각으로, 새로 표시한 파일 이름들만 돌려준다) 또는 풀기
    (names 가 있으면 그 파일만, None 이면 그 달 모두 — 표시할 때도 같다). month_stamp: 그 달 표시 — 예전(달로만 표시) 기록이면 먼저 파일 표시로 남긴다
    (검토 뒤 고침: 이미 올린 파일까지 새로 표시한 것으로 돌려줘 [되돌리기]가 그 파일들을 풀었다)."""
    if month_stamp:
        freeze_file_marks(internal, uploads, folder, period, month_stamp)
    fm = load_file_marks(internal, folder)
    builds = load_file_builds(internal, folder)
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    done = []
    if on:
        pick = None if names is None else {Path(str(n)).name for n in names}   # 그 파일만(업로드본 목록의 한 줄 — 아홉 번째 써 보기 중간)
        for f in month_files(uploads, folder, period, internal):     # 남의 업로드본은 '올렸음'으로 찍지 않는다(반박 검토)
            k = f"{period}/{f.name}"
            if (pick is None or f.name in pick) and not file_mark(f, period, fm, "", builds):
                fm[k] = now
                done.append(f.name)
    else:
        pick = None if names is None else {Path(str(n)).name for n in names}
        for k in list(fm):
            if k.startswith(f"{period}/") and (pick is None or k[len(period) + 1:] in pick):
                fm.pop(k)
                done.append(k[len(period) + 1:])
    save_file_marks(internal, folder, fm)
    return done


# ── 단계 ──

STAGE_ORDER = ("review", "received", "upload", "none", "processed", "done")


def kr_day(d, today: date | None = None) -> str:
    """날짜 한 모양 — '12월 22일(화)', 올해가 아니면 '2027년 1월 25일(월)'. 화면 krDay · assistant.kr_day · schedule 이 같은 규칙
    (일곱 번째 써 보기 낮음: 화면마다 해를 붙이는 규칙이 달랐다). 모르면 그대로."""
    try:
        d = d if isinstance(d, date) else date.fromisoformat(str(d)[:10])
    except (TypeError, ValueError):
        return str(d or "")
    year = f"{d.year}년 " if d.year != (today or date.today()).year else ""
    return f"{year}{d.month}월 {d.day}일({'월화수목금토일'[d.weekday()]})"


def _kr_md(stamp: str) -> str:
    """'2026-12-22 22:42' → '12월 22일(화)'(올해가 아니면 해까지). 모양이 다르면 앞 10자 그대로."""
    try:
        d = date.fromisoformat(str(stamp)[:10])
    except ValueError:
        return str(stamp)[5:10]
    return kr_day(d)


def stage_of(*, waiting: int, sheet_rows: int, sheet_pick: int, uploads: int, processed: int, marked: str,
             problems: int = 0, readable: int | None = None, unreadable: int = 0, kafa_work: bool = True,
             uploads_done: int = 0) -> tuple[str, str]:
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
    if uploads and uploads_done:                  # 이미 올린 파일이 있다 — 새 파일만(일곱 번째 써 보기 높음: 모두 '올리세요'로 돌아갔다)
        left = max(0, uploads - uploads_done)
        return "upload", (f"업로드본 {uploads}개 중 {left}개 남음 — 새 파일만 위하고에 올리기" if left
                          else f"업로드본 {uploads}개 모두 올림 — '위하고에 올렸음 표시'만 남음")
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
