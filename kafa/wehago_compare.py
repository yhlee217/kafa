"""위하고 반영 1단계 — 대조표의 줄 잇기와 비교(순수 함수, 이 PC 안에서만).

계획: docs/proposals/위하고_올림_개선_계획.md — 1-3(줄 잇기) · 1-4(대조표) · 5-1(같은 건 예외 D1~D9).

- 고치기 전(처음 수집한 위하고 줄 + 그 줄의 kafa 값)과 고친 뒤(다시 받은 위하고 줄)를 잇는다.
- **같은 건 = 날짜 · 거래처 · 합계**(사용자 2026-12-17). 같은 건이 여럿이면 보조 열쇠(사업자번호 → 품명 → 공급가액 · 세액)로
  1:1 을 정하고(D2), 그래도 못 가르면 kafa 값이 같은 줄끼리 먼저 잇고(값 개수 비교 — D3 · D4), 남는 줄은 한쪽에만(D5 · D6).
- 결제와 취소는 합계 부호가 달라 다른 건(D8). 올리지 않음 · kafa 계정 없음 줄은 따로 표시(D9).
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

_CORP = re.compile(r"\(주\)|\(유\)|\(사\)|㈜|주식회사|유한회사|사단법인|[\s·()（）\[\]]+")


@dataclass
class Line:
    """표 한 줄 — idx 는 그 표 안의 차례(0부터). value = (확정 계정, 확정 유형)."""
    idx: int
    date: str
    vendor: str
    total: int
    acct: str = ""
    vtype: str = ""
    bizno: str = ""
    item: str = ""
    supply: str = ""
    tax: str = ""
    status: str = ""              # 위하고 전표상태(미추천 · 확정가능 · 전표확정 · 중복전표 …)
    kafa_acct: str | None = None  # 고치기 전 줄에만 — kafa 가 정한 값(None = kafa 에 없음)
    kafa_type: str | None = None
    skip: bool = False            # kafa 에서 '올리지 않음'


@dataclass
class Result:
    after: list[dict] = field(default_factory=list)    # 고친 뒤 줄마다: idx · state · kafa · before · same · note
    before: list[dict] = field(default_factory=list)   # 고치기 전 줄마다: idx · fixed · after · state
    summary: dict = field(default_factory=dict)


def vendor_core(name: str) -> str:
    """거래처 알맹이 — 띄어쓰기 · 전각 · 괄호 · 법인 표기를 뗀다(같은 가게를 같게)."""
    return _CORP.sub("", unicodedata.normalize("NFKC", str(name or ""))).lower()


def norm_date(d: str) -> str:
    digits = re.findall(r"\d+", str(d or ""))
    if len(digits) >= 3:
        y, m, dd = digits[0], digits[1], digits[2]
        y = y if len(y) == 4 else ("20" + y[-2:])
        return f"{int(y):04d}-{int(m):02d}-{int(dd):02d}"
    return str(d or "").strip()


def key(line: Line) -> tuple:
    return (norm_date(line.date), vendor_core(line.vendor), int(line.total))


def _same(a: str | None, b: str | None, norm) -> bool:
    return (norm(a) if a is not None else None) == (norm(b) if b is not None else None)


def _default_norm(v):
    return re.sub(r"\s+", "", str(v or ""))


def compare(before: list[Line], after: list[Line], *, norm_acct=None, norm_type=None) -> Result:
    """before(kafa 값이 붙은 처음 줄) ↔ after(다시 받은 줄). norm_acct · norm_type: 계정 · 유형을 같은 모양으로(이름 · 코드 차이)."""
    na = norm_acct or _default_norm
    nt = norm_type or _default_norm
    groups: dict[tuple, tuple[list[Line], list[Line]]] = {}
    for b in before:
        groups.setdefault(key(b), ([], []))[0].append(b)
    for a in after:
        groups.setdefault(key(a), ([], []))[1].append(a)

    pair: dict[int, int] = {}          # after idx → before idx
    mode: dict[int, str] = {}          # after idx → 어떻게 이었나
    gsize: dict[int, tuple[int, int]] = {}
    for _, (bs, as_) in groups.items():
        bs = sorted(bs, key=lambda x: x.idx)
        as_ = sorted(as_, key=lambda x: x.idx)
        for i, a in enumerate(as_):
            gsize[a.idx] = (i + 1, len(as_))
        if len(bs) == 1 and len(as_) == 1:                      # D1
            pair[as_[0].idx] = bs[0].idx
            mode[as_[0].idx] = "one"
            continue
        free_b, free_a = list(bs), list(as_)
        # D2 — 보조 열쇠로 1:1(그 값을 가진 줄이 양쪽에 딱 하나씩일 때만)
        for tb in (lambda x: x.bizno, lambda x: x.item, lambda x: (x.supply, x.tax)):
            vals = {tb(x) for x in free_a} & {tb(x) for x in free_b}
            for v in vals:
                if not v or v == ("", ""):
                    continue
                cb = [x for x in free_b if tb(x) == v]
                ca = [x for x in free_a if tb(x) == v]
                if len(cb) == 1 and len(ca) == 1:
                    pair[ca[0].idx] = cb[0].idx
                    mode[ca[0].idx] = "split"
                    free_b.remove(cb[0])
                    free_a.remove(ca[0])
        if not free_a or not free_b:
            continue
        kafa_vals = {(na(x.kafa_acct), nt(x.kafa_type)) for x in free_b}
        how = "same-value" if len(kafa_vals) == 1 else "count"
        # D3 · D4 — kafa 값과 지금 위하고 값이 같은 줄끼리 먼저(값 개수 비교), 남는 줄은 차례대로
        for a in list(free_a):
            hit = next((b for b in free_b if _same(b.kafa_acct, a.acct, na) and _same(b.kafa_type, a.vtype, nt)), None)
            if hit:
                pair[a.idx] = hit.idx
                mode[a.idx] = how
                free_b.remove(hit)
                free_a.remove(a)
        for a, b in zip(list(free_a), list(free_b)):
            pair[a.idx] = b.idx
            mode[a.idx] = how
            free_a.remove(a)
            free_b.remove(b)
        # 남는 줄은 한쪽에만(D5 · D6) — 아래에서

    by_b = {b.idx: b for b in before}
    used_b = set(pair.values())
    res = Result()
    counts = {"same": 0, "diff": 0, "only_after": 0, "only_before": 0, "skip": 0, "no_kafa": 0, "fixed": 0}
    for a in after:
        n, total = gsize.get(a.idx, (1, 1))
        row = {"idx": a.idx, "same": f"{n}/{total}" if total > 1 else "", "before": None, "kafa": None, "note": ""}
        b = by_b.get(pair.get(a.idx, -1))
        if b is None:
            row["state"] = "only_after"
            row["note"] = "위하고 중복전표" if "중복" in a.status else "kafa 처리 뒤 들어온 줄"
        else:
            row["before"] = b.idx
            row["kafa"] = None if b.kafa_acct is None else [b.kafa_acct, b.kafa_type or ""]
            if b.skip:
                row["state"] = "skip"
                row["note"] = "kafa 에서 올리지 않음 — 전송하지 말 줄"
            elif b.kafa_acct is None or not str(b.kafa_acct).strip():
                row["state"] = "no_kafa"
                row["note"] = "kafa 계정 없음"
            else:
                ok = _same(b.kafa_acct, a.acct, na) and (b.kafa_type is None or _same(b.kafa_type, a.vtype, nt))
                row["state"] = "same" if ok else "diff"
                if not ok:
                    row["diff"] = [k for k, (kv, wv, f) in {"acct": (b.kafa_acct, a.acct, na), "type": (b.kafa_type, a.vtype, nt)}.items()
                                   if kv is not None and not _same(kv, wv, f)]
            if mode.get(a.idx) == "count":
                row["note"] = (row["note"] + " · " if row["note"] else "") + "같은 건 — 값 개수로 비교"
        counts[row["state"]] = counts.get(row["state"], 0) + 1
        res.after.append(row)
    after_of = {v: k for k, v in pair.items()}
    by_a = {a.idx: a for a in after}
    for b in before:
        a = by_a.get(after_of.get(b.idx, -1))
        fixed = bool(a) and not (_same(a.acct, b.acct, na) and _same(a.vtype, b.vtype, nt))
        counts["fixed"] += 1 if fixed else 0
        res.before.append({"idx": b.idx, "after": a.idx if a else None, "fixed": fixed,
                           "state": "only_before" if a is None else "paired"})
        if a is None:
            counts["only_before"] += 1
    counts["groups"] = sum(1 for bs, as_ in groups.values() if max(len(bs), len(as_)) > 1)
    res.summary = counts
    return res


# ── 이 PC 에 남기는 것(_내부/대조) — 처리할 때 줄마다 '위하고 원래 값 · kafa 값', 수집 · 반영 · 다시 받음 기록 ──

SNAP_DIR = "대조"
LOG_FILE = "collect_log.json"


def _snap_path(internal, client: str):
    from pathlib import Path
    from kafa.payroll.store import _BAD
    return Path(internal) / SNAP_DIR / (_BAD.sub("_", str(client).strip()) + ".json")


def snapshot_rows(classified) -> dict:
    """처리 결과(ClassifiedRow) → {'행': {위하고 원래 값 · kafa 값}}. 이 PC 에만 — 이름 · 번호가 든다."""
    out = {}
    for c in classified:
        s = c.source
        if s is None:
            continue
        k_acct = c.대변계정코드 if c.reversal_applied else c.차변계정코드
        out[str(s.raw_index)] = {
            "date": f"{s.연도}-{s.일자}".strip("-"), "vendor": s.거래처, "total": int(s.합계), "bizno": s.사업자등록번호,
            "item": s.품명, "supply": str(s.공급가액), "tax": str(s.세액), "w_acct": s.차변계정 or "", "w_type": s.유형 or "",
            "w_status": s.전표상태 or "", "k_acct": k_acct, "k_type": c.유형코드,
            "skip": bool(c.skipped and not c.reference), "ref": bool(c.reference)}
    return out


def save_snapshot(internal, client: str, file_name: str, classified, stage: str) -> None:
    """수임처 · 파일마다 줄 기록을 남긴다(처리하기 = 'prepare', 업로드본 만들기 = 'finish' — 뒤의 것이 앞의 것을 덮는다)."""
    from datetime import datetime

    from kafa.jsonstore import load_json, save_json
    p = _snap_path(internal, client)
    data = load_json(p, {})
    data[str(file_name)] = {"stage": stage, "at": datetime.now().strftime("%Y-%m-%d %H:%M"), "rows": snapshot_rows(classified)}
    save_json(p, data)


def load_snapshot(internal, client: str) -> dict:
    from kafa.jsonstore import load_json
    return load_json(_snap_path(internal, client), {})


def log_event(internal, client: str, period: str, what: str, how: str = "", rows: int = 0, file: str = "") -> None:
    """수집(직접 넣기 · 개인카드 · 위하고 자동 받기) · 반영 · 다시 받음의 때 — 이름 · 금액 없이(사용자 2026-12-17 '수집 일자 · 시각 기억')."""
    from datetime import datetime
    from pathlib import Path

    from kafa.jsonstore import load_json, save_json
    if not client or not period:
        return
    p = Path(internal) / LOG_FILE
    data = load_json(p, {})
    data.setdefault(str(client), {}).setdefault(str(period), []).append(
        {"what": what, "how": how, "rows": int(rows or 0), "file": Path(str(file or "")).name,
         "at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")})
    save_json(p, data)


def events(internal, client: str, period: str) -> list[dict]:
    from pathlib import Path

    from kafa.jsonstore import load_json
    return list(((load_json(Path(internal) / LOG_FILE, {}).get(str(client)) or {}).get(str(period)) or []))
