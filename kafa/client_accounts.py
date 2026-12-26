"""수임처별 계정과목 — 같은 코드라도 수임처마다 이름이 다를 수 있다.

위하고(SmartA)는 수임처마다 계정과목명을 고쳐 쓰거나 '회사설정계정과목' 칸(810 · 959 …)에 자기 계정(예: 촬영비)을
만든다. 기본 계정표(config/account_codes.yaml)는 한 회사의 추출본이라 다른 수임처에는 맞지 않을 수 있다
(decisions 2026-08-06 ⑤ · 2026-12-06).

수임처 계정표는 이 PC 의 `~/.kafa/accounts/<수임처>.yaml`(수임처 속성 파일과 같은 폴더)에 둔다 — 계정 이름 · 코드만:

    source: 가져온 파일 이름 · imported_at · kind(smarta/template/simple)
    accounts: {코드: 이름}      그 수임처의 계정표(가져온 것)
    credit: [코드]              대변 쪽 계정(SmartA 추출본의 차대구분이 있을 때만)
    custom: {이름: 코드}        직접 추가한 계정(예: 촬영비: 810)

처리할 때는 `config_loader.using_client(수임처)` 안에서 계정표를 읽는 곳(load_account_codes · load_credit_side_codes)이
기본표 위에 이 표를 겹쳐 돌려준다.
"""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

_BAD = re.compile(r'[\\/:*?"<>|]')
_WS = re.compile(r"\s+")
_cache: dict[str, tuple[float, dict]] = {}


def folder() -> Path:
    from kafa.config_loader import local_clients_path
    return local_clients_path().with_name("accounts")


def path_for(client: str) -> Path:
    return folder() / (_BAD.sub("_", str(client).strip()) + ".yaml")


def _norm(name: str) -> str:
    return _WS.sub("", str(name or ""))


def load(client: str) -> dict | None:
    """그 수임처 계정표(없으면 None). 파일이 바뀌면 다시 읽는다."""
    if not client:
        return None
    p = path_for(client)
    try:
        mtime = p.stat().st_mtime
    except OSError:
        return None
    hit = _cache.get(str(p))
    if hit and hit[0] == mtime:
        return hit[1]
    import yaml
    data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    data = {"source": str(data.get("source") or ""), "imported_at": str(data.get("imported_at") or ""),
            "kind": str(data.get("kind") or ""),
            "accounts": {int(k): str(v) for k, v in (data.get("accounts") or {}).items()},
            "credit": sorted({int(c) for c in (data.get("credit") or [])}),
            "custom": {str(k): int(v) for k, v in (data.get("custom") or {}).items()}}
    _cache[str(p)] = (mtime, data)
    return data


def stamp(client: str) -> float | None:
    """계정표 파일의 바뀐 시각(없으면 None) — 겹친 표를 캐시할 열쇠."""
    try:
        return path_for(client).stat().st_mtime_ns
    except OSError:
        return None


def save(client: str, data: dict) -> Path:
    import yaml
    p = path_for(client)
    p.parent.mkdir(parents=True, exist_ok=True)
    doc = {"source": data.get("source", ""), "imported_at": data.get("imported_at", ""), "kind": data.get("kind", ""),
           "accounts": {int(k): str(v) for k, v in sorted((data.get("accounts") or {}).items())},
           "credit": sorted({int(c) for c in (data.get("credit") or [])}),
           "custom": {str(k): int(v) for k, v in (data.get("custom") or {}).items()}}
    head = (f"# {client} 계정과목 — kafa 가 만든 파일(수임처 상세 › 계정과목). 계정 이름 · 코드만 들어 있다.\n"
            "# accounts: 가져온 계정표 {코드: 이름} · credit: 대변 쪽 코드 · custom: 직접 추가 {이름: 코드}\n")
    p.write_text(head + yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8")
    _cache.pop(str(p), None)
    return p


def import_file(client: str, path: Path, source: str) -> dict:
    """계정표 파일(SmartA 추출본 · 업로드 양식)을 그 수임처 계정표로. 직접 추가한 계정은 남긴다."""
    from kafa.io_wehago.account_sheet import parse_chart
    chart = parse_chart(path)
    old = load(client) or {}
    data = {"source": source, "imported_at": datetime.now().strftime("%Y-%m-%d %H:%M"), "kind": chart["kind"],
            "accounts": chart["accounts"], "credit": chart["credit"], "custom": old.get("custom") or {}}
    save(client, data)
    return {**data, **{k: chart[k] for k in ("rows", "skipped") if k in chart}}   # 읽은 줄 · 뺀 줄 수(저장은 안 함)


def add_custom(client: str, name: str, code: int) -> dict:
    from kafa.io_wehago.account_sheet import band_marker
    name = _norm(name)
    if not name:
        raise ValueError("계정 이름을 적어 주세요")
    code = int(code)
    if not 100 <= code <= 999:
        raise ValueError("계정 코드는 세 자리 숫자입니다(예: 810)")
    if not name.startswith("("):
        name = band_marker(code) + name
    data = load(client) or {"source": "", "imported_at": "", "kind": "", "accounts": {}, "credit": [], "custom": {}}
    data = {**data, "custom": {**{k: v for k, v in data["custom"].items() if v != code}, name: code}}
    save(client, data)
    return data


def remove_custom(client: str, name: str) -> dict | None:
    data = load(client)
    if not data or name not in data["custom"]:
        return data
    data = {**data, "custom": {k: v for k, v in data["custom"].items() if k != name}}
    if not data["accounts"] and not data["custom"]:
        path_for(client).unlink(missing_ok=True)
        _cache.pop(str(path_for(client)), None)
        return None
    save(client, data)
    return data


def remove(client: str) -> dict | None:
    """계정표를 지운다(기본 계정표로 돌아간다) — 지운 내용을 돌려준다(휴지통에 남기는 쪽이 쓴다)."""
    data = load(client)
    p = path_for(client)
    p.unlink(missing_ok=True)
    _cache.pop(str(p), None)
    return data


def rename(old: str, new: str) -> None:
    src, dst = path_for(old), path_for(new)
    if src.exists() and not dst.exists():
        src.rename(dst)
        _cache.pop(str(src), None)


# ── 겹치기 ──

def code_label(name: str, code: int) -> str:
    """같은 이름이 여러 코드일 때 고를 이름 — '(제)외주가공비(534)'."""
    return f"{name}({int(code)})"


def split_same_names(accounts: dict[int, str], base: dict[str, int]) -> dict[int, str]:
    """표 안에서 같은 이름이 여러 코드면(533 · 534 외주가공비) 코드마다 따로 고르게 {코드: 고를 이름}.
    기본표에서 그 이름을 쓰는 코드가 하나면 그 코드는 이름 그대로, 나머지는 이름 뒤에 코드를 붙인다('(제)외주가공비(534)').
    코드가 열쇠 — 한 코드도 빠지지 않는다(일곱 번째 써 보기 중간: 534 가 말없이 사라지고 기본표의 534 도 함께 사라졌다).
    이름만으로는 어느 코드인지 모르니(위하고 자료의 '외주가공비') 이름 그대로는 기본표가 정한 하나에만 둔다."""
    aliases: dict[int, set[str]] = {}
    for n, c in base.items():
        aliases.setdefault(c, set()).add(_norm(n))
    groups: dict[str, list[int]] = {}
    for c, n in accounts.items():
        groups.setdefault(_norm(n), []).append(c)
    out = dict(accounts)
    for key, cs in groups.items():
        if len(cs) < 2:
            continue
        own = [c for c in cs if key in aliases.get(c, set())]
        keep = own[0] if len(own) == 1 else None
        for c in cs:
            if c != keep:
                out[c] = code_label(accounts[c], c)
    return out


def overlay_codes(base: dict[str, int], chart: dict) -> dict[str, int]:
    """기본 {이름: 코드} 위에 수임처 계정표를 겹친다.

    - 수임처가 그 코드를 **다른 이름으로** 쓰면 기본 이름(들)은 그 수임처에서 빼고 수임처 이름을 쓴다(예: 845).
      같은 이름이면 기본 별칭까지 그대로 둔다(다운로드본의 옛 표기도 알아보게).
    - 수임처 표 안에서 같은 이름이 여러 코드면 코드마다 따로 — 이름 뒤에 코드를 붙여 고른다(split_same_names, 2026-12-26).
    - 직접 추가한 계정이 마지막에 이긴다. 기본표에 없는 코드(회사설정 칸)도 그대로 들어간다.
    """
    by_code: dict[int, list[str]] = {}
    for n, c in base.items():
        by_code.setdefault(c, []).append(n)
    imported = split_same_names(chart.get("accounts") or {}, base)
    custom = chart.get("custom") or {}
    renamed = {c for c, n in imported.items()
               if c in by_code and _norm(n) not in {_norm(b) for b in by_code[c]}}
    renamed |= {c for n, c in custom.items() if c in by_code and _norm(n) not in {_norm(b) for b in by_code[c]}}
    out = {n: c for n, c in base.items() if c not in renamed}
    for c, n in imported.items():
        out.pop(n, None)
        out[n] = c                           # 뒤에 넣는다 — 코드 → 이름(표시)은 수임처 이름이 이긴다
    for n, c in custom.items():
        out.pop(n, None)
        out[n] = c
    return out


def taken_code(text: str, base: dict[str, int], mapping: dict[str, int]) -> tuple[int, str] | None:
    """기본표의 계정 이름인데 이 수임처는 그 코드를 다른 이름으로 쓴다 → (코드, 이 수임처 이름). 아니면 None.
    전표 검토가 '이 수임처 계정으로 등록'을 권하던 것 대신 실제 까닭을 말하려고(일곱 번째 써 보기 중간: 830 을 인쇄재료비로 추가하자
    (판)소모품비로 확정한 건이 말없이 풀렸다)."""
    t = _norm(text)
    if not t or any(_norm(n) == t for n in mapping):
        return None
    code = next((c for n, c in base.items() if _norm(n) == t), None)
    if code is None:
        return None
    now = [n for n, c in mapping.items() if c == code]
    return (code, now[-1]) if now else None


def overlay_credit(base: frozenset[int], chart: dict) -> frozenset[int]:
    """대변 쪽 코드 — SmartA 추출본(차대구분)을 가져왔으면 그 표가 정한 코드는 그 표를 따른다."""
    if chart.get("kind") != "smarta":
        return base
    imported = set(chart.get("accounts") or {})
    return frozenset((set(base) - imported) | set(chart.get("credit") or []))


def summary(client: str, base: dict[str, int]) -> dict | None:
    """수임처 상세에 보일 요약 — 기본표와 이름이 다른 계정(renamed) · 기본표에 없는 계정(new) · 직접 추가(custom).
    표 안에서 같은 이름이 여러 코드인 계정은 코드를 붙인 이름으로(split_same_names — 겹친 표와 같은 셈)."""
    data = load(client)
    if not data:
        return None
    aliases: dict[int, set[str]] = {}
    first: dict[int, str] = {}
    for n, c in base.items():
        aliases.setdefault(c, set()).add(_norm(n))
        first.setdefault(c, n)
    renamed, new = [], []
    for c, n in sorted(split_same_names(data["accounts"], base).items()):
        if c not in aliases:
            new.append({"code": c, "name": n})
        elif _norm(n) not in aliases[c]:
            renamed.append({"code": c, "name": n, "base": first[c]})
    return {"source": data["source"], "imported_at": data["imported_at"], "kind": data["kind"],
            "count": len(data["accounts"]), "renamed": renamed, "new": new,
            "custom": [{"name": n, "code": c} for n, c in sorted(data["custom"].items(), key=lambda kv: kv[1])]}


def clients_with_charts(names) -> list[str]:
    return [n for n in sorted(set(names)) if n and path_for(n).exists()]
