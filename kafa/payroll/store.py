"""수임처마다 급여 파일 하나 — `~/.kafa/payroll/<수임처>.yaml`(수임처 속성 파일과 같은 폴더 아래, 0600).

    people: {사원코드: {name: 표시 이름, account: 급여 계정 코드, note: 메모}}
    recon:  {YYYY-MM: {payroll: {gross: …}, notice: {…}, withholding: {…}, bank: {…}}}   급여 맞추기(그 수임처 합계만)
    periods: {YYYY-MM~YYYY-MM: {withholding: {…}}}   기간 값(반기 납부 원천세처럼 한 번에 신고한 것)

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


def _int(v) -> int | None:
    """파일의 값 → 정수(손으로 고쳐 숫자가 아니면 None — 그 값만 빠지고 나머지는 읽힌다)."""
    if v is None or isinstance(v, bool):
        return None
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _amounts(srcs) -> dict:
    got = {}
    for s, items in (srcs or {}).items() if isinstance(srcs, dict) else []:
        vals = {str(k): _int(v) for k, v in (items or {}).items()} if isinstance(items, dict) else {}
        vals = {k: v for k, v in vals.items() if v is not None}
        if vals:
            got[str(s)] = vals
    return got


def _clean(data: dict | None) -> dict:
    data = data if isinstance(data, dict) else {}
    people = {}
    for code, p in (data.get("people") or {}).items():
        p = p if isinstance(p, dict) else {}
        people[str(code)] = {"name": str(p.get("name") or ""), "account": _int(p.get("account")),
                             "note": str(p.get("note") or "")}
    recon = {str(m): a for m, a in ((m, _amounts(v)) for m, v in (data.get("recon") or {}).items()) if a}
    periods = {str(m): a for m, a in ((m, _amounts(v)) for m, v in (data.get("periods") or {}).items()) if a}
    return {"people": people, "recon": recon, "periods": periods}


def fill_missing(have: dict, more: dict) -> tuple[dict, int]:
    """have 에 없는 것만 more 에서 채운다 — 사원은 사원코드, 숫자는 달 → 출처 → 항목까지(겹치면 have 값).
    (합친 것, 겹쳐서 버린 값 수)."""
    have, more = _clean(have), _clean(more)
    dropped = 0
    people = dict(have["people"])
    for code, p in more["people"].items():
        if code in people:
            dropped += people[code] != p
        else:
            people[code] = p
    out = {"people": people}
    for part in ("recon", "periods"):
        merged = {m: {s: dict(i) for s, i in v.items()} for m, v in have[part].items()}
        for m, srcs in more[part].items():
            tgt = merged.setdefault(m, {})
            for s, items in srcs.items():
                cur = tgt.setdefault(s, {})
                for k, v in items.items():
                    if k in cur:
                        dropped += cur[k] != v
                    else:
                        cur[k] = v
        out[part] = merged
    return out, dropped


def load(client: str) -> dict:
    """그 수임처 급여 파일(없으면 빈 것)."""
    import yaml
    p = path_for(client)
    if not client or not p.exists():
        return {"people": {}, "recon": {}, "periods": {}}
    return _clean(yaml.safe_load(p.read_text(encoding="utf-8")))


def employee_names(client: str = "") -> set[str]:
    """사원 이름 — client 를 주면 그 수임처, 아니면 이 PC 의 모든 급여 파일. AI · 업무 비서로 보내기 전 가릴 이름으로만 쓴다
    (다섯 번째 써 보기 중간: AI 지시의 사원 실명이 그대로 갔다 — 보안 제0원칙). 못 읽는 파일은 건너뛴다. 두 글자 이상만."""
    import yaml
    if client:
        files = [path_for(client)]
    else:
        try:
            files = sorted(folder().glob("*.yaml"))
        except OSError:
            return set()
    out: set[str] = set()
    for p in files:
        try:
            if not p.exists():
                continue
            data = _clean(yaml.safe_load(p.read_text(encoding="utf-8")))
        except Exception:  # noqa: BLE001 — 깨진 파일은 그것만 빠진다
            continue
        out |= {str((v or {}).get("name") or "").strip() for v in data["people"].values()}
    return {n for n in out if len(n) >= 2}


def save(client: str, data: dict) -> Path | None:
    """저장 — 사원도 맞추기 숫자도 없으면 파일을 지운다."""
    import yaml
    data = _clean(data)
    p = path_for(client)
    if not data["people"] and not data["recon"] and not data["periods"]:
        p.unlink(missing_ok=True)
        return None
    p.parent.mkdir(parents=True, exist_ok=True)
    head = (f"# {client} 급여 — kafa 가 만든 파일(수임처 상세 › 급여). 사원 이름이 들어 있다. 이 PC 에만 둔다.\n"
            "# git · 메일 · AI 에 올리지 않는다. people: 사원코드 → 급여 계정 · recon: 달마다 급여 맞추기 합계\n")
    doc = {"people": {k: {kk: vv for kk, vv in v.items() if vv not in (None, "")} for k, v in sorted(data["people"].items())},
           "recon": dict(sorted(data["recon"].items())), "periods": dict(sorted(data["periods"].items()))}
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


def merge(drop: str, keep: str) -> int:
    """drop 의 사원 · 맞추기 숫자를 keep 에 — keep 에 없는 것만 채운다(같은 달이라도 다른 출처 · 항목은 채움, 겹치면 keep 값).
    drop 파일은 지운다. 겹쳐서 버린 값 수를 돌려준다."""
    if not path_for(drop).exists():
        return 0
    merged, dropped = fill_missing(load(keep), load(drop))
    save(keep, merged)
    path_for(drop).unlink(missing_ok=True)
    return dropped
