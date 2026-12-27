"""급여 맞추기 — 수임처마다 그달(귀속월) 합계를 네 곳(급여자료 · 4대보험 고지 · 원천세 신고 · 통장)에서 넣고 서로 맞춰 본다.

어디를 무엇과 맞출지는 config/payroll.yaml(sources · checks)에 둔다. 금액은 그 수임처 합계만 — 사원별 금액은 두지 않는다.
원천세를 반기에 한 번 신고하는 수임처는 그 신고 금액을 **기간 값**(periods, 설정 period_sources)으로 넣고 기간 합계로 맞춘다 —
달 칸에 넣으면 그달 급여 공제와 비교돼 늘 '차이'로 보인다. 기간 합계는 맞춰 보는 두 쪽이 **같은 달들**을 넣었을 때만 맞춘다.
"""
from __future__ import annotations

import re

from kafa.payroll import store
from kafa.payroll.people import PayrollError, settings

_MONTH = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])$")


def month_key(text) -> str:
    t = str(text or "").strip().replace(".", "-").replace("/", "-")
    m = re.match(r"^(\d{4})-?(\d{1,2})$", t)
    if m:
        t = f"{m.group(1)}-{int(m.group(2)):02d}"
    if not _MONTH.match(t):
        raise PayrollError("귀속월을 2026-11 처럼 골라 주세요.")
    return t


def parse_amount(value) -> int | None:
    """'1,234,000' · '1234000원' · '-5,000' → 정수. 빈 칸은 None. 숫자가 아니면 PayrollError."""
    if value is None:
        return None
    if isinstance(value, bool):
        raise PayrollError("금액은 숫자로 적어 주세요.")
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if value != int(value):
            raise PayrollError("금액은 원 단위 정수로 적어 주세요.")
        return int(value)
    t = re.sub(r"[\s,원₩]", "", str(value))
    if not t:
        return None
    if not re.fullmatch(r"-?\d{1,15}", t):
        raise PayrollError(f"'{value}' 는 금액으로 읽지 못했습니다 — 숫자만 적어 주세요.")
    return int(t)


def _sources(config_dir: str | None) -> dict:
    return settings(config_dir).get("sources") or {}


def clean_values(values: dict, config_dir: str | None = None) -> dict:
    """화면에서 온 값 → {출처: {항목: 정수}} — 설정에 없는 출처 · 항목은 버리고, 빈 칸은 뺀다."""
    out = {}
    for src, spec in _sources(config_dir).items():
        got = {}
        for item, label in (spec.get("items") or {}).items():
            try:
                v = parse_amount(((values or {}).get(src) or {}).get(item))
            except PayrollError as e:
                raise PayrollError(f"{spec.get('label', src)} · {label}: {e}") from None
            if v is not None:
                got[item] = v
        if got:
            out[src] = got
    return out


def _side(spec: dict, values: dict) -> int | None:
    """한쪽 값 — 더할 항목은 모두 있어야 하고, 뺄 항목(minus)은 그 출처에 값이 하나라도 있으면 없는 것을 0 으로."""
    total = 0
    for src, items in spec.items():
        if src == "minus":
            continue
        have = values.get(src) or {}
        if any(i not in have for i in items):
            return None
        total += sum(have[i] for i in items)
    minus = spec.get("minus") or {}
    if minus and not any(i in (values.get(src) or {}) for src, items in minus.items() for i in items):
        return None                                   # 뺄 것(공제)을 하나도 안 넣었으면 아직 모른다 — 0 으로 보지 않는다
    for src, items in minus.items():
        have = values.get(src) or {}
        total -= sum(have.get(i, 0) for i in items)
    return total


def _srcs(spec: dict) -> set[str]:
    return {k for k in spec if k != "minus"} | set((spec.get("minus") or {}).keys())


def check(values: dict, config_dir: str | None = None, coverage: dict | None = None) -> dict:
    """맞춰 보기 — rows[{key, label, left, right, diff, status: ok|diff|wait, note}], status(전체): ok|diff|wait|empty.
    coverage({출처: 넣은 달 집합}, 기간 합계일 때): 맞춰 보는 출처들의 달이 서로 다르면 맞추지 않고 '자료 기다림'."""
    cfg = settings(config_dir)
    tol = abs(int(cfg.get("tolerance_won") or 0))
    rows = []
    for c in cfg.get("checks") or []:
        left, right = _side(c.get("left") or {}, values), _side(c.get("right") or {}, values)
        note = ""
        if coverage is not None and left is not None and right is not None:
            used = {s: coverage.get(s, set()) for s in _srcs(c.get("left") or {}) | _srcs(c.get("right") or {})}
            allm = set().union(*used.values()) if used else set()
            short = {s: sorted(allm - m) for s, m in used.items() if allm - m}
            if short:
                left = right = None
                note = "넣은 달이 서로 다릅니다 — " + " · ".join(
                    f"{_label(cfg, s)} {', '.join(m[5:].lstrip('0') + '월' for m in ms)} 없음" for s, ms in short.items())
        if left is None or right is None:
            status, diff = "wait", None
        else:
            diff = left - right
            status = "ok" if abs(diff) <= tol else "diff"
            if status == "diff" and c.get("diff_note"):   # 무엇이 다른지 그 줄의 말로(config checks[].diff_note — 열 번째 써 보기 낮음)
                note = str(c["diff_note"]).replace("{diff}", f"{abs(diff):,}")
        rows.append({"key": c.get("key"), "label": c.get("label", c.get("key")), "left": left, "right": right,
                     "diff": diff, "status": status, "note": note,
                     # 어느 자료의 값인지 — 표 머리 '앞 · 뒤' 대신 칸마다(전체 써 보기 낮음). 두 칸이 같은 자료면 config left_from 으로 가른다
                     "left_from": str(c.get("left_from") or _from(cfg, c.get("left") or {})),
                     "right_from": str(c.get("right_from") or _from(cfg, c.get("right") or {}))})
    done = [r for r in rows if r["status"] != "wait"]
    overall = ("empty" if not any(values.values()) else "wait" if not done else
               "diff" if any(r["status"] == "diff" for r in done) else "ok")
    return {"rows": rows, "status": overall, "checked": len(done), "total": len(rows)}


def _from(cfg: dict, spec: dict) -> str:
    """값을 낸 자료 이름(괄호 설명은 떼고) — '급여자료' · '4대보험 고지'."""
    return " · ".join(dict.fromkeys(re.sub(r"\s*\(.*?\)", "", _label(cfg, s)) for s in sorted(_srcs(spec))))


def _label(cfg: dict, src: str) -> str:
    return str(((cfg.get("sources") or {}).get(src) or {}).get("label") or src)


def get_month(client: str, month) -> dict:
    return store.load(client)["recon"].get(month_key(month), {})


def save_month(client: str, month, values: dict, config_dir: str | None = None) -> dict:
    """그달 숫자 저장(모두 비우면 그달을 지운다) → 맞춰 본 결과."""
    if not str(client or "").strip():
        raise PayrollError("수임처를 골라 주세요.")
    key = month_key(month)
    clean = clean_values(values, config_dir)
    data = store.load(client)
    if clean:
        data["recon"][key] = clean
    else:
        data["recon"].pop(key, None)
    store.save(client, data)
    return {"month": key, "values": clean, **check(clean, config_dir)}


def months(client: str, config_dir: str | None = None) -> list[dict]:
    """넣어 둔 달 — 최근 달부터 [{month, status, checked, total}]."""
    out = []
    for m, vals in sorted(store.load(client)["recon"].items(), reverse=True):
        r = check(vals, config_dir)
        out.append({"month": m, "status": r["status"], "checked": r["checked"], "total": r["total"]})
    return out


def period_key(start, end) -> str:
    a, b = month_key(start), month_key(end)
    return f"{min(a, b)}~{max(a, b)}"


def period_sources(config_dir: str | None = None) -> list[str]:
    return [str(x) for x in (settings(config_dir).get("period_sources") or [])]


def save_period(client: str, start, end, values: dict, config_dir: str | None = None) -> dict:
    """기간 값 저장(반기 원천세처럼 그 기간을 한 번에 신고한 것 — 설정 period_sources 의 출처만) → 기간 합계로 맞춘 결과."""
    if not str(client or "").strip():
        raise PayrollError("수임처를 골라 주세요.")
    key = period_key(start, end)
    allowed = set(period_sources(config_dir))
    clean = {s: v for s, v in clean_values(values, config_dir).items() if s in allowed}
    data = store.load(client)
    if clean:
        data["periods"][key] = clean
    else:
        data["periods"].pop(key, None)
    store.save(client, data)
    return period(client, start, end, config_dir)


def period(client: str, start, end, config_dir: str | None = None) -> dict:
    """기간 합계로 맞추기 — 항목마다 그 기간에 넣은 달의 합. 기간 값(save_period)이 있으면 그 출처는 기간 값을 쓴다.
    맞춰 보는 두 쪽이 서로 다른 달들을 넣었으면 그 줄은 '자료 기다림'(넣은 달이 다르다고 note)."""
    key = period_key(start, end)
    a, b = key.split("~")
    data = store.load(client)
    recon = data["recon"]
    used = sorted(m for m in recon if a <= m <= b)
    total: dict = {}
    coverage: dict = {}
    for m in used:
        for src, items in recon[m].items():
            coverage.setdefault(src, set()).add(m)
            for item, v in items.items():
                total.setdefault(src, {})
                total[src][item] = total[src].get(item, 0) + v
    fixed = data["periods"].get(key, {})
    every = set(used)                                 # 기간에 한 번 신고한 값 — 달 칸의 합 대신, 그 기간에 넣은 모든 달을 덮는다
    for src, items in fixed.items():
        total[src] = dict(items)
        coverage[src] = every
    return {"start": a, "end": b, "months": used, "values": total, "period_values": fixed,
            **check(total, config_dir, coverage)}
