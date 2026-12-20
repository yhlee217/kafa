"""전표 검토 건의 승인번호(카드사 이용내역 · 카드사 앱에서 본 번호) — 이 PC 의 _내부/approvals.json 에만.

위하고 다운로드본에는 승인번호가 없다(칸은 있어도 빈다). KCP · KSNET 같은 대행사는 소비자 조회에 승인번호가 꼭 필요해서
(docs/proposals/대행사조회_확장_조사.md) 담당자가 전표 검토에 적거나, 개인카드 넣기 · 처리하기가 이용내역의 승인번호를 남긴다.
열쇠는 전표 검토 건의 키('수임처/파일.xlsx#행')이고, 값에 그 건의 결제일 · 금액(지문)을 함께 둔다 — 같은 이름의 다음 달 파일이 같은 열쇠를
쓰더라도 다른 결제에 붙지 않게(반박 검토 2026-12-20). 승인번호는 거래 식별 번호라 AI 로는 보내지 않는다(화면 · 대행사 조회 화면에만).
"""
from __future__ import annotations

import json
import os
import re
import threading
from pathlib import Path

FILE = "approvals.json"
_LOCK = threading.RLock()


def clean(value) -> str:
    """승인번호 — 숫자 · 영문만(카드사마다 8자리 숫자가 흔하고 영문이 섞이기도 한다), 최대 12자."""
    return re.sub(r"[^0-9A-Za-z]", "", str(value or ""))[:12]


def fingerprint(date, amount) -> str:
    """그 결제의 지문 — 결제일(YYYY-MM-DD) | 금액(원)."""
    from kafa.lookup.statements import normalize_amount, normalize_date
    try:
        amt = int(normalize_amount(amount))
    except (ValueError, TypeError, ArithmeticError):
        amt = 0
    return f"{normalize_date(date)}|{amt}"


def _read(internal: Path) -> dict[str, dict]:
    try:
        data = json.loads((Path(internal) / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out = {}
    for k, v in (data or {}).items():
        rec = v if isinstance(v, dict) else {"no": v}
        no = clean(rec.get("no"))
        if no:
            out[str(k)] = {"no": no, "fp": str(rec.get("fp") or "")}
    return out


def _write(internal: Path, data: dict) -> None:
    p = Path(internal) / FILE
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, p)


def for_rows(internal: Path, rows: list[dict]) -> dict[str, str]:
    """전표 검토 건들({key, date, total})의 승인번호 — 지문(결제일 · 금액)이 맞는 것만."""
    data = _read(internal)
    out = {}
    for r in rows:
        rec = data.get(str(r.get("key") or ""))
        if rec and (not rec["fp"] or rec["fp"] == fingerprint(r.get("date"), r.get("total"))):
            out[r["key"]] = rec["no"]
    return out


def put(internal: Path, items: dict[str, tuple[str, str]], *, overwrite: bool = True) -> int:
    """{키: (승인번호, 지문)} 를 더한다 — 빈 번호면 그 키를 지운다. overwrite=False 면 같은 결제(지문)로 이미 있는 것은 그대로
    (처리하기가 담당자가 적은 것을 덮지 않게). 지문이 다르면(다른 결제가 같은 열쇠를 씀) 새 것으로 바꾼다."""
    with _LOCK:
        cur = _read(internal)
        n = 0
        for k, (no, fp) in items.items():
            k, no = str(k), clean(no)
            old = cur.get(k)
            if not no:
                n += cur.pop(k, None) is not None
            elif overwrite or not old or (old["fp"] and fp and old["fp"] != fp):
                if old != {"no": no, "fp": fp}:
                    cur[k] = {"no": no, "fp": fp}
                    n += 1
        _write(internal, cur)
        return n


def remap(internal: Path, keys: dict[str, str]) -> None:
    """파일을 달별로 나눠 열쇠가 바뀌었을 때(옛 키 → 새 키)."""
    if not keys:
        return
    with _LOCK:
        cur = _read(internal)
        hit = {k: v for k, v in cur.items() if k in keys}
        if not hit:
            return
        for k, v in hit.items():
            cur[keys[k]] = v
            del cur[k]
        _write(internal, cur)


def move_client(internal: Path, old_dir: str, new_dir: str | None) -> None:
    """수임처 이름 바꾸기 · 합치기(받은자료 폴더 old_dir → new_dir) · 삭제(new_dir=None — 그 수임처 것을 지운다)."""
    with _LOCK:
        cur = _read(internal)
        pre = f"{old_dir}/"
        mine = [k for k in cur if k.startswith(pre)]
        if not mine:
            return
        for k in mine:
            v = cur.pop(k)
            if new_dir:
                cur.setdefault(f"{new_dir}/{k[len(pre):]}", v)
        _write(internal, cur)
