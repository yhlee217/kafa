"""수임처 정리 표시 — 해지 · 폐업한 곳은 언제까지 신고해야 하는지, 같은 대표의 여러 사업장은 묶음으로.

담당자(2026-12-13 통화, docs/domain_notes.md): 해지했어도 올해 것까지는 신고해 줘야 한다(법인세는 다음 해 3월, 개인은 5월).
같은 대표가 사업자를 여러 개(1~5호점) 둔 곳은 올해까지 따로 신고하고, 내년에도 살아 있으면 주사업자로 한꺼번에 부가세 신고.
기본 정보(client_info — 이 PC 화면만 읽는다)의 수임 여부 · 해지 일자 · 폐업 일자 · 대표자로 정한다. 기준은 config `client_cleanup`.
"""
from __future__ import annotations

import re
from datetime import date

from kafa.config_loader import load_rules


def settings(config_dir: str | None = None) -> dict:
    return dict(load_rules(config_dir).get("client_cleanup") or {})


def _d(text: str) -> date | None:
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", str(text or ""))
    if not m:
        return None
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def final_filing(info: dict, corporate: bool, *, today: date | None = None, config_dir: str | None = None) -> dict | None:
    """해지 · 폐업한 수임처의 마지막 신고 기한. 해지 · 폐업이 아니면 None.
    기준일 = 해지 일자 > 폐업 일자 > (없으면) 올해. 그 해의 다음 해 법인세(법인) · 종합소득세(개인) 기한까지."""
    today = today or date.today()
    ended = info.get("engaged") == "해지" or bool(info.get("closed"))
    if not ended:
        return None
    base = _d(info.get("terminated_on")) or _d(info.get("closed"))
    guessed = base is None
    year = (base or today).year
    mmdd = str((settings(config_dir).get("final_filing") or {}).get("corporate" if corporate else "individual")
               or ("03-31" if corporate else "05-31"))
    mm, dd = (int(x) for x in mmdd.split("-"))
    until = date(year + 1, mm, dd)
    # 주말 · 공휴일이면 다음 날(config/calendar.yaml 의 기한과 같은 규칙 — 열한 번째 써 보기 중간: 일요일인 5월 31일을 그대로 적었다)
    from kafa.progress import _load_calendar, _next_open_day, holiday_names
    try:
        due = _next_open_day(until, set(holiday_names(_load_calendar(config_dir))))
    except Exception:  # noqa: BLE001 — 달력을 못 읽으면 주말만
        due = _next_open_day(until, set())
    what = "법인세" if corporate else "종합소득세"
    return {"until": until.isoformat(), "due": due.isoformat(), "moved": due != until, "year": year,
            "past": today > due, "what": what, "guessed": guessed,
            "why": "폐업" if info.get("closed") and info.get("engaged") != "해지" else "해지"}


def _base_name(name: str, pattern: str) -> str:
    s = re.sub(r"\[[^\]]*\]|\([^)]*\)|㈜|주식회사", "", str(name or ""))
    s = re.sub(pattern, "", s.strip()) if pattern else s
    return re.sub(r"\s+", "", s)


def groups(clients: list[dict], infos: dict[str, dict], *, config_dir: str | None = None) -> dict[str, list[str]]:
    """같은 대표(기본 정보의 대표자 이름) 또는 같은 이름 줄기(1호점 · 2호점 · 지점)의 수임처끼리 묶는다 → {이름: [같은 묶음의 다른 이름]}.
    법인 표기 · 띄어쓰기만 다른 이름('주식회사 가나상사' ↔ '가나 상사')은 지점이 아니라 같은 곳일 수 있어 묶지 않는다 — similar_names
    (두 번째 써 보기: 이름만 비슷한 두 곳을 '같은 대표의 여러 사업장'이라 단정했다)."""
    from kafa.config_loader import client_name_core
    pattern = str(settings(config_dir).get("name_suffix") or r"(\d+\s*호?점|\d+|지점|본점|점)$")
    names = [c["name"] for c in clients]
    parent = {n: n for n in names}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def join(keyed: dict[str, list[str]]):
        for members in keyed.values():
            for other in members[1:]:
                ra, rb = find(members[0]), find(other)
                if ra != rb:
                    parent[rb] = ra
    by_ceo: dict[str, list[str]] = {}
    by_stem: dict[str, list[str]] = {}
    for n in names:
        ceo = re.sub(r"\s+", "", str((infos.get(n) or {}).get("ceo") or ""))
        if len(ceo) >= 2:
            by_ceo.setdefault(ceo, []).append(n)
        stem = _base_name(n, pattern)
        if len(stem) >= 2 and stem != re.sub(r"\s+", "", n) and stem.lower() != client_name_core(n):   # 호점 · 지점 · [동네]가 붙은 이름만(법인 표기만 다른 것은 빼고)
            by_stem.setdefault(stem, []).append(n)
    for n in names:                                                   # 줄기 그대로인 본점 이름도 같은 줄기 묶음에
        stem = re.sub(r"\s+", "", re.sub(r"\[[^\]]*\]|\([^)]*\)|㈜|주식회사", "", n))
        if stem in by_stem and n not in by_stem[stem]:
            by_stem[stem].append(n)
    join(by_ceo)
    join(by_stem)
    out: dict[str, list[str]] = {}
    buckets: dict[str, list[str]] = {}
    for n in names:
        buckets.setdefault(find(n), []).append(n)
    for members in buckets.values():
        if len(members) >= 2:
            for n in members:
                out[n] = sorted(m for m in members if m != n)
    return out


def same_ceo(name: str, others: list[str], infos: dict[str, dict]) -> bool:
    """묶음 안에 대표자 이름이 같은 곳이 있나 — '같은 대표'라고 말할 근거(없으면 이름만 비슷한 지점 짐작)."""
    key = lambda n: re.sub(r"\s+", "", str((infos.get(n) or {}).get("ceo") or ""))
    me = key(name)
    return len(me) >= 2 and bool(others) and all(key(o) == me for o in others)   # 묶음 모두가 같은 대표일 때만(섞인 묶음을 '같은 대표'라 하지 않게 — 검토 후속)


def similar_names(clients: list[dict]) -> dict[str, list[str]]:
    """법인 표기 · 띄어쓰기 · 기호만 다른 이름 → {이름: [다른 이름]} — 같은 곳인지 사람이 확인할 것(합치기)."""
    from kafa.config_loader import client_name_core
    by: dict[str, list[str]] = {}
    for c in clients:
        k = client_name_core(c["name"])
        if len(k) >= 2:
            by.setdefault(k, []).append(c["name"])
    return {n: sorted(m for m in ms if m != n) for ms in by.values() if len(ms) >= 2 for n in ms}
