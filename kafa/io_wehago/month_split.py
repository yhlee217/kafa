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


def _base(r) -> str | None:
    from kafa.dup_guard import make_key
    if (getattr(r, "전표상태", "") or "").strip() == "중복전표":        # dup_guard.file_keys 와 같은 셈(중복전표는 키 없음)
        return None
    return make_key(f"{r.연도}-{r.일자}", r.거래처, r.사업자등록번호, r.합계, r.품명)


def pick(rows, month: str, done_keys=frozenset(), waiting_rows=()) -> tuple[list, int]:
    """그 달의 행 중 이미 있는 것을 뺀 새 행들 → (새 행들, 뺀 수).
    같은 날 · 같은 가맹점 · 같은 금액 건이 여럿이면 **몇 건이 이미 있는지**로 센다 — 업로드본을 만든 건(dup.json 의 키 #0, #1 …)과
    넣어 둔 처리 전 파일의 같은 건 수를 더해, 그 수만큼만 뺀다(파일마다 순번을 새로 매기므로 키를 그대로 맞추면 어긋난다)."""
    from kafa.dup_guard import make_key
    have: dict[str, int] = {}
    for r in waiting_rows:
        b = _base(r)
        if b:
            have[b] = have.get(b, 0) + 1

    def done_count(r) -> int:
        n = 0
        while make_key(f"{r.연도}-{r.일자}", r.거래처, r.사업자등록번호, r.합계, r.품명, n) in done_keys:
            n += 1
        return n
    new, dup, seen = [], 0, {}
    for r in rows:
        if month_of(r) != month:
            continue
        b = _base(r)
        if b is None:
            continue                        # 위하고가 '중복전표'로 표시한 건은 넣지 않는다(처리하기도 건너뛴다)
        if b not in seen:
            seen[b] = 0
            have[b] = have.get(b, 0) + done_count(r)
        seen[b] += 1
        if seen[b] <= have.get(b, 0):
            dup += 1
            continue
        new.append(r)
    return new, dup


def _cell(v):
    if isinstance(v, Decimal):
        return int(v) if v == v.to_integral() else float(v)
    return v


def write(rows, dest: Path) -> Path:
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "신용카드"
    ws.append(list(INPUT_COLUMNS))
    for r in rows:
        ws.append([_cell(getattr(r, _FIELD.get(c, c), "")) for c in INPUT_COLUMNS])
    Path(dest).parent.mkdir(parents=True, exist_ok=True)
    wb.save(dest)
    return Path(dest)
