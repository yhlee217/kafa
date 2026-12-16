"""수임처마다 급여 파일 하나 — `~/.kafa/payroll/<수임처>.yaml`(수임처 속성 파일과 같은 폴더 아래, 0600).

    people: {사원코드: {name: 표시 이름, account: 급여 계정 코드, note: 메모}}
    recon:  {YYYY-MM: {payroll: {gross: …}, notice: {…}, withholding: {…}, bank: {…}}}   급여 맞추기(그 수임처 합계만)

사원 이름이 들어 있어 git · 메일 · AI 에 올리지 않는다(CLAUDE.md 보안 제0원칙).
"""
from __future__ import annotations

import os
import re
from pathlib import Path

_BAD = re.compile(r'[\\/:*?"<>|]')


def folder() -> Path:
    from kafa.config_loader import local_clients_path
    return local_clients_path().with_name("payroll")


def path_for(client: str) -> Path:
    return folder() / (_BAD.sub("_", str(client).strip()) + ".yaml")


def _clean(data: dict | None) -> dict:
    data = data or {}
    people = {}
    for code, p in (data.get("people") or {}).items():
        p = p or {}
        acc = p.get("account")
        people[str(code)] = {"name": str(p.get("name") or ""), "account": int(acc) if acc not in (None, "") else None,
                             "note": str(p.get("note") or "")}
    recon = {}
    for month, srcs in (data.get("recon") or {}).items():
        got = {str(s): {str(k): int(v) for k, v in (items or {}).items() if v is not None}
               for s, items in (srcs or {}).items()}
        got = {s: items for s, items in got.items() if items}
        if got:
            recon[str(month)] = got
    return {"people": people, "recon": recon}


def load(client: str) -> dict:
    """그 수임처 급여 파일(없으면 빈 것)."""
    import yaml
    p = path_for(client)
    if not client or not p.exists():
        return {"people": {}, "recon": {}}
    return _clean(yaml.safe_load(p.read_text(encoding="utf-8")))


def save(client: str, data: dict) -> Path | None:
    """저장 — 사원도 맞추기 숫자도 없으면 파일을 지운다."""
    import yaml
    data = _clean(data)
    p = path_for(client)
    if not data["people"] and not data["recon"]:
        p.unlink(missing_ok=True)
        return None
    p.parent.mkdir(parents=True, exist_ok=True)
    head = (f"# {client} 급여 — kafa 가 만든 파일(수임처 상세 › 급여). 사원 이름이 들어 있다. 이 PC 에만 둔다.\n"
            "# git · 메일 · AI 에 올리지 않는다. people: 사원코드 → 급여 계정 · recon: 달마다 급여 맞추기 합계\n")
    doc = {"people": {k: {kk: vv for kk, vv in v.items() if vv not in (None, "")} for k, v in sorted(data["people"].items())},
           "recon": dict(sorted(data["recon"].items()))}
    tmp = p.with_suffix(".tmp")
    tmp.write_text(head + yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, p)
    return p


def remove(client: str) -> dict | None:
    """지운다 — 지운 내용을 돌려준다(휴지통 기록에 남기는 쪽이 쓴다). 없으면 None."""
    p = path_for(client)
    if not p.exists():
        return None
    data = load(client)
    p.unlink(missing_ok=True)
    return data


def rename(old: str, new: str) -> None:
    src, dst = path_for(old), path_for(new)
    if src.exists() and not dst.exists():
        src.rename(dst)


def merge(drop: str, keep: str) -> None:
    """drop 의 사원 · 맞추기 달을 keep 에 — keep 에 이미 있는 사원코드 · 달은 keep 것을 둔다. drop 파일은 지운다."""
    d = load(drop)
    if not d["people"] and not d["recon"]:
        path_for(drop).unlink(missing_ok=True)
        return
    k = load(keep)
    save(keep, {"people": {**d["people"], **k["people"]}, "recon": {**d["recon"], **k["recon"]}})
    path_for(drop).unlink(missing_ok=True)
