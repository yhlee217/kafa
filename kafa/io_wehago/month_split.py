"""위하고 신용카드 다운로드본(한 해 치)에서 한 달 치만 떼어 같은 모양의 엑셀로 — '위하고에서 자동으로 받기'용.

머리글은 다운로드본 칸 그대로(schema.INPUT_COLUMNS), 하단 요약행(카드사별 · 합계)은 넣지 않는다(떼어 낸 파일이라 총계가 다르다 —
대사는 '파일이 밝힌 총계'가 없으면 그 검사를 건너뛴다). 겹침은 거래 키(dup_guard.file_keys — 날짜 · 가맹점 · 사업자번호 · 합계 · 품명)로
본다 — 이미 업로드본을 만든 건 · 넣어 둔 처리 전 파일의 건은 빼고 새 건만.
"""
from __future__ import annotations

from decimal import Decimal
from pathlib import Path

from kafa.io_wehago.schema import INPUT_COLUMNS

_FIELD = {"Code": "code"}


def month_of(row) -> str:
    """'2026' + '11-03' → '2026-11'. 모르면 ''."""
    from kafa.lookup.pg_auto import _norm_date
    d = _norm_date(f"{row.연도}-{row.일자}")
    return d[:7] if len(d) >= 7 else ""


def months_in(rows) -> list[str]:
    return sorted({m for m in (month_of(r) for r in rows) if m})


def _no_key(config_dir=None) -> frozenset[str]:
    """처리하기가 중복 키를 매기지 않는 전표상태 — 건너뛰는 것(중복전표 · 담당자제외)과 참고 행(전표확정)."""
    from kafa.config_loader import load_rules
    from kafa.config_loader import reference_statuses
    return frozenset(str(x) for x in (load_rules(config_dir).get("skip_status") or [])) | reference_statuses(config_dir)


def _base(r, no_key=frozenset({"중복전표"})) -> str | None:
    from kafa.dup_guard import make_key
    if (getattr(r, "전표상태", "") or "").strip() in no_key:
        return None
    return make_key(f"{r.연도}-{r.일자}", r.거래처, r.사업자등록번호, r.합계, r.품명)


def pick(rows, month: str, done_keys=frozenset(), waiting_rows=(), *, config_dir=None) -> tuple[list, int, int]:
    """그 달의 행 중 넣을 것 → (넣을 행들, 새 건 수, 이미 있는 건 수).

    처리하기의 중복 막기(dup_guard)는 **파일마다** 같은 건(날짜 · 가맹점 · 사업자번호 · 금액 · 품명)에 #0, #1 … 순번을 새로 매긴다.
    그래서 같은 건이 여럿인데 일부만 이미 있을 때 나머지만 떼어 넣으면, 새 파일에서 그 건이 다시 #0 이 되어 이미 있는 것으로 빠진다.
    → 같은 건 묶음은 **통째로** 넣거나(새 것이 하나라도 있으면 — 이미 있는 것은 처리하기가 #순번으로 알아서 뺀다) 통째로 뺀다(다 있으면).
    참고 행(전표확정) · 건너뛰는 행(중복전표 · 담당자제외)은 키가 없어 새 건으로 세지 않는다 — 새 건이 있어 파일을 만들 때만 함께 넣는다
    (참고 행은 처리 이력에 쌓인다)."""
    from kafa.dup_guard import make_key
    no_key = _no_key(config_dir)
    have: dict[str, int] = {}
    for r in waiting_rows:
        b = _base(r, no_key)
        if b:
            have[b] = have.get(b, 0) + 1

    def done_count(r) -> int:
        n = 0
        while make_key(f"{r.연도}-{r.일자}", r.거래처, r.사업자등록번호, r.합계, r.품명, n) in done_keys:
            n += 1
        return n
    mine = [r for r in rows if month_of(r) == month]
    groups: dict[str, list] = {}
    for r in mine:
        b = _base(r, no_key)
        if b:
            groups.setdefault(b, []).append(r)
    take: set[int] = set()
    new = dup = 0
    for b, rs in groups.items():
        present = min(len(rs), have.get(b, 0) + done_count(rs[0]))
        dup += present
        if present < len(rs):
            new += len(rs) - present
            take |= {id(r) for r in rs}
    if not new:
        return [], 0, dup
    out = [r for r in mine if id(r) in take or _base(r, no_key) is None and (r.전표상태 or "").strip() not in _skip(config_dir)]
    return out, new, dup


def _skip(config_dir=None) -> frozenset[str]:
    from kafa.config_loader import load_rules
    return frozenset(str(x) for x in (load_rules(config_dir).get("skip_status") or []))


def _cell(v):
    if isinstance(v, Decimal):
        return int(v) if v == v.to_integral() else float(v)
    return v


def write(rows, dest: Path) -> Path:
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "신용카드"
    extra = ["승인번호"] if any(getattr(r, "승인번호", "") for r in rows) else []   # 개인카드 넣기가 붙인 칸 — 나눠도 잃지 않게(대행사 조회)
    ws.append(list(INPUT_COLUMNS) + extra)
    for r in rows:
        ws.append([_cell(getattr(r, _FIELD.get(c, c), "")) for c in INPUT_COLUMNS] + [getattr(r, "승인번호", "") for _ in extra])
    Path(dest).parent.mkdir(parents=True, exist_ok=True)
    wb.save(dest)
    return Path(dest)
