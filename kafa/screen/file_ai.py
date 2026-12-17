"""업무 비서 '파일 넣기' 3단계 — 모르는 표의 가린 요약 · 양식 바꾸기(칸 대응은 AI, 바꾸기는 이 PC — 설계 docs/proposals/업무비서_파일넣기_설계.md ④⑤).

- summary: 표를 이 PC 에서 읽어 칸 이름 · 칸 모양 · 가린 표본만 글로(보내는 것은 화면이 먼저 보이고 담당자가 '보내기'를 눌렀을 때만).
- validate: AI 가 돌려준 칸 대응표(JSON)를 정해진 칸 · 정해진 바꾸는 법만 남기고 나머지는 버린다(코드 · 수식은 받지 않는다).
- convert: 대응표를 원본 전체에 적용해 새 엑셀(카드사 이용내역 표준 모양 — 개인카드 넣기 · 대행사 조회가 읽는다 / 칸만 골라 새 엑셀).
- 같은 칸 모양은 대응표를 _내부/업무비서/양식.json 에 기억해 다음부터 AI 에게 묻지 않는다.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

TARGETS = ("statement", "columns")
STATEMENT_FIELDS = ("날짜", "금액", "가맹점", "승인번호", "카드", "사업자번호")
STATEMENT_NEED = ("날짜", "금액")
HOWS = ("copy", "date", "amount")            # 칸 하나 → 그대로 · 날짜로 · 금액(원 정수)으로
MEMORY_FILE = "양식.json"


class FileAIError(Exception):
    pass


def settings(config_dir: str | None = None) -> dict:
    from kafa.config_loader import load_rules
    cfg = ((load_rules(config_dir).get("assistant") or {}).get("file")) or {}
    return {"sample_rows": max(0, int(cfg.get("sample_rows", 3))), "categorical_max": int(cfg.get("categorical_max", 5)),
            "categorical_len": int(cfg.get("categorical_len", 6)), "max_rows": int(cfg.get("max_rows", 50000)),
            "safe_values": {str(v) for v in (cfg.get("safe_values") or [])},
            "statement_headers": dict(cfg.get("statement_headers") or {"날짜": "이용일", "가맹점": "가맹점명", "금액": "이용금액",
                                                                       "승인번호": "승인번호", "카드": "카드번호", "사업자번호": "사업자번호"})}


# ── 표 읽기 ──

def _cell(v) -> str:
    import datetime as _dt
    if v is None:
        return ""
    if isinstance(v, (_dt.datetime, _dt.date)):
        return v.strftime("%Y-%m-%d") if not isinstance(v, _dt.datetime) or (v.hour, v.minute) == (0, 0) else v.strftime("%Y-%m-%d %H:%M")
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


def read_table(path: str | Path, max_rows: int = 50000) -> tuple[list[str], list[list[str]], bool]:
    """첫 시트 → (머리줄, 줄들, 잘림). 머리줄은 앞 12줄 중 날짜 · 금액 칸이 있는 줄(이용내역 별칭), 없으면 글 칸이 가장 많은 줄."""
    from kafa.lookup.statements import find_header
    path = Path(path)
    suffix = path.suffix.lower()
    rows: list[list] = []
    cut = False
    if suffix == ".xlsx":
        from openpyxl import load_workbook
        wb = load_workbook(path, read_only=True, data_only=True)
        try:
            for i, r in enumerate(wb[wb.sheetnames[0]].iter_rows(values_only=True)):
                if i >= max_rows + 12:
                    cut = True
                    break
                rows.append(list(r))
        finally:
            wb.close()
    elif suffix == ".xls":
        import xlrd
        book = xlrd.open_workbook(str(path))
        sh = book.sheet_by_index(0)
        n = min(sh.nrows, max_rows + 12)
        cut = sh.nrows > n

        def val(c):                                   # 옛 엑셀의 날짜 칸은 일련번호로 온다 — 날짜로(검토 후속)
            if c.ctype == xlrd.XL_CELL_DATE:
                try:
                    return xlrd.xldate.xldate_as_datetime(c.value, book.datemode)
                except Exception:  # noqa: BLE001
                    return c.value
            return c.value
        rows = [[val(c) for c in sh.row(i)] for i in range(n)]
    elif suffix == ".csv":
        from kafa.lookup.statements import _rows_of
        rows = _rows_of(path)
        cut = len(rows) > max_rows + 12
        rows = rows[:max_rows + 12]
    else:
        raise FileAIError("엑셀(.xlsx · .xls) · CSV 만 바꿀 수 있습니다.")
    table = [[_cell(c) for c in r] for r in rows]
    head_i, _ = find_header(table)
    if head_i < 0:
        # 머리줄 짐작 — 날짜 · 금액 · 번호가 없고 글 칸이 둘 이상인 줄만(데이터 줄의 이름을 칸 이름으로 보내지 않게 — 검토 후속).
        # 그런 줄 다음에 데이터(날짜 · 금액이 있는 줄)가 와야 한다. 없으면 머리줄 없는 표 — (칸1) · (칸2) …로 부르고 모든 줄을 쓴다
        def labelish(r):
            cells = [c for c in r if c]
            return len(cells) >= 2 and all(_kind(c) == "text" and len(c) <= 30 for c in cells)

        def dataish(r):
            return any(_kind(c) in ("date", "amount") for c in r if c)
        cand = [i for i in range(min(12, len(table))) if labelish(table[i])
                and any(dataish(r) for r in table[i + 1:i + 4])]
        head_i = cand[0] if cand else -1
    width = max([len(r) for r in table[max(head_i, 0):max(head_i, 0) + 200]] + [0])
    if head_i >= 0:
        head = [h or f"(칸{j + 1})" for j, h in enumerate(table[head_i] + [""] * (width - len(table[head_i])))]
    else:
        head = [f"(칸{j + 1})" for j in range(width)]
    if not head:
        raise FileAIError("표에서 칸을 찾지 못했습니다.")
    body = [(r + [""] * (width - len(r)))[:width] for r in table[head_i + 1:] if any(c for c in r)]
    return head, body[:max_rows], cut or len(body) > max_rows


def signature(head: list[str]) -> str:
    return hashlib.sha256("\x1f".join(h.strip() for h in head).encode("utf-8")).hexdigest()[:16]


# ── 칸 모양 · 가린 요약 ──

# 값 전체가 날짜(와 시각)일 때만 — '2026-12-01 홍길동 회식' 같은 글은 날짜가 아니다(검토 후속: 그대로 보내지 않게)
_DATE = re.compile(r"^(\d{4}[-./]\d{1,2}[-./]\d{1,2}\.?|\d{8}|\d{1,2}[-./]\d{1,2})( \d{1,2}:\d{2}(:\d{2})?)?$")
_TIME = re.compile(r"^\d{1,2}:\d{2}(:\d{2})?$")
_AMOUNT = re.compile(r"^\(?-?[\d,]+(\.\d+)?\)?원?$")


def _real_date(v: str) -> bool:
    """날짜 모양이어도 실제로 있을 수 있는 날짜일 때만(8자리 승인번호 · 번호를 날짜로 보고 그대로 보내지 않게)."""
    d = re.findall(r"\d+", v)
    if len(d) == 1 and len(d[0]) == 8:
        d = [d[0][:4], d[0][4:6], d[0][6:]]
    if len(d) >= 3:
        y, m, dd = int(d[0]), int(d[1]), int(d[2])
        return 2000 <= y <= 2099 and 1 <= m <= 12 and 1 <= dd <= 31
    if len(d) == 2:
        return 1 <= int(d[0]) <= 12 and 1 <= int(d[1]) <= 31
    return False


def _kind(v: str) -> str:
    if not v:
        return "blank"
    if _DATE.fullmatch(v.strip()) and _real_date(v):
        return "date"
    if _TIME.match(v):
        return "time"
    if _AMOUNT.match(v.replace(" ", "")):
        return "amount"
    return "text"


def shapes(head: list[str], body: list[list[str]], cfg: dict) -> list[dict]:
    out = []
    for j, _ in enumerate(head):
        vals = [r[j] for r in body[:2000]]
        filled = [v for v in vals if v]
        kinds: dict[str, int] = {}
        for v in filled:
            k = _kind(v)
            kinds[k] = kinds.get(k, 0) + 1
        main = max(kinds, key=kinds.get) if kinds else "blank"
        distinct = sorted({v for v in filled})
        cat = (main == "text" and 0 < len(distinct) <= cfg["categorical_max"]
               and all(len(v) <= cfg["categorical_len"] for v in distinct))
        neg = sum(1 for v in filled if _kind(v) == "amount" and (v.startswith("-") or v.startswith("(")))
        avg = round(sum(len(v) for v in filled) / len(filled), 1) if filled else 0
        out.append({"kind": main, "filled": len(filled), "rows": len(vals), "negatives": neg, "avg_len": avg,
                    "values": distinct if cat else [], "distinct": len(distinct)})
    return out


_KIND_KO = {"date": "날짜", "time": "시각", "amount": "금액", "text": "글", "blank": "빈칸"}


def _labels(shape: dict, safe: set) -> dict[str, str]:
    """구분 칸의 값 → 보낼 이름 — 안전한 낱말(설정 safe_values)은 그대로, 그 밖은 (값1) · (값2) …(사람 · 가게 이름일 수 있다)."""
    out, n = {}, 0
    for v in shape["values"]:
        if v in safe:
            out[v] = v
        else:
            n += 1
            out[v] = f"(값{n})"
    return out


def _mask_value(v: str, shape: dict, labels: dict) -> str:
    k = _kind(v)
    if k == "blank":
        return ""
    if k in ("date", "time"):
        return v
    if k == "amount":
        return "-#" if v.startswith("-") or v.startswith("(") else "#"
    if v in labels:
        return labels[v]
    return "(글)"


def summary(path: str | Path, *, names, config_dir: str | None = None, samples: bool = True) -> dict:
    """표 → {head(이 PC 화면용 원래 칸 이름), rows, cut, sig, shapes, text(보낼 가린 글), guess(별칭으로 짐작한 대응)}."""
    cfg = settings(config_dir)
    head, body, cut = read_table(path, cfg["max_rows"])
    sh = shapes(head, body, cfg)
    labels = [_labels(s, cfg["safe_values"]) for s in sh]
    lines = [f"표 1개 · 칸 {len(head)}개 · {len(body)}줄" + (" (앞부분만 읽음)" if cut else "")]
    for j, (h, s) in enumerate(zip(head, sh)):
        bits = [_KIND_KO[s["kind"]]]
        if s["kind"] == "amount" and s["negatives"]:
            bits.append(f"음수 {s['negatives']}줄")
        if s["kind"] == "text":
            bits.append(f"평균 {s['avg_len']}자")
        if s["values"]:
            bits.append("값: " + " · ".join(labels[j][v] for v in s["values"]))
        elif s["kind"] == "text":
            bits.append(f"값 {s['distinct']}가지")
        if s["filled"] < s["rows"]:
            bits.append(f"빈칸 {s['rows'] - s['filled']}줄")
        lines.append(f"C{j + 1} {names.out(h)}: " + ", ".join(bits))
    n = cfg["sample_rows"] if samples else 0
    if n and body:
        lines.append(f"가린 표본 {min(n, len(body))}줄(글은 (글), 금액 · 번호는 #):")
        for r in body[:n]:
            lines.append(" | ".join(_mask_value(v, s, lb) for v, s, lb in zip(r, sh, labels)))
    # 되돌리기 표(이 PC 화면에만): 칸 번호 → {보낸 이름: 원래 값}
    back = {str(j): {b: v for v, b in lb.items() if b != v} for j, lb in enumerate(labels) if any(b != v for v, b in lb.items())}
    return {"head": head, "rows": len(body), "cut": cut, "sig": signature(head), "shapes": sh,
            "text": "\n".join(lines), "guess": guess(head, config_dir), "labels": back}


def unlabel(mapping: dict, labels: dict) -> dict:
    """AI 답의 (값N) → 원래 값(이 PC 에서). labels: 칸 번호(0부터, 글자) → {(값N): 원래 값}."""
    for key in ("negate", "filter"):
        x = mapping.get(key)
        if isinstance(x, dict) and isinstance(x.get("from_index"), int):
            table = (labels or {}).get(str(x["from_index"])) or {}
            x["equals"] = [table.get(v, v) for v in x.get("equals") or []]
    return mapping


def guess(head: list[str], config_dir: str | None = None) -> dict:
    """AI 없이 — 카드사 이용내역 칸 별칭(config/lookup/statements.yaml)으로 짐작한 대응. 날짜 · 금액이 다 있으면 AI 를 부를 필요가 없다."""
    from kafa.lookup.statements import _alias_map
    aliases = _alias_map(config_dir)
    cols, seen = [], set()
    for j, h in enumerate(head):
        field = aliases.get(re.sub(r"[\s()（）_\-]", "", h))
        if field in STATEMENT_FIELDS and field not in seen:
            seen.add(field)
            cols.append({"to": field, "from_index": j, "how": "date" if field == "날짜" else "amount" if field == "금액" else "copy"})
    return {"target": "statement", "columns": cols, "negate": None, "filter": None, "source": "guess",
            "complete": all(f in seen for f in STATEMENT_NEED)}


# ── 대응표 검사 ──

def _col(v, width: int) -> int | None:
    """AI 가 쓰는 칸 이름 'C3'(1부터) → 2(0부터). 범위 밖 · 모양이 다르면 None."""
    m = re.fullmatch(r"[Cc]?(\d+)", str(v).strip()) if v not in (None, "") else None
    if not m:
        return None
    j = int(m.group(1)) - 1
    return j if 0 <= j < width else None


def validate(raw: dict, width: int) -> dict:
    """AI · 화면이 준 대응표 → 정해진 것만. 칸은 'C번호'(1부터) 또는 화면이 보내는 0부터 번호(from_index)."""
    if not isinstance(raw, dict):
        raise FileAIError("칸 대응표 모양이 아닙니다.")
    target = raw.get("target") if raw.get("target") in TARGETS else "statement"
    cols = []
    seen = set()
    for c in raw.get("columns") or []:
        if not isinstance(c, dict):
            continue
        j = c.get("from_index") if isinstance(c.get("from_index"), int) and 0 <= c["from_index"] < width else _col(c.get("from"), width)
        to = str(c.get("to") or "").strip()[:40]
        how = c.get("how") if c.get("how") in HOWS else "copy"
        if j is None or not to:
            continue
        if target == "statement":
            if to not in STATEMENT_FIELDS or to in seen:
                continue
            how = "date" if to == "날짜" else "amount" if to == "금액" else "copy"
        seen.add(to)
        cols.append({"to": to, "from_index": j, "how": how})
    neg = raw.get("negate")
    negate = None
    if isinstance(neg, dict):
        j = neg.get("from_index") if isinstance(neg.get("from_index"), int) and 0 <= neg["from_index"] < width else _col(neg.get("from"), width)
        vals = [str(v).strip()[:200] for v in (neg.get("equals") or []) if str(v).strip()][:50]
        if j is not None and vals:
            negate = {"from_index": j, "equals": vals}
    flt = raw.get("filter")
    keep = None
    if isinstance(flt, dict):
        j = flt.get("from_index") if isinstance(flt.get("from_index"), int) and 0 <= flt["from_index"] < width else _col(flt.get("from"), width)
        vals = [str(v).strip()[:200] for v in (flt.get("equals") or []) if str(v).strip()][:200]
        if j is not None and vals:
            keep = {"from_index": j, "equals": vals}
    if target == "statement" and not all(any(c["to"] == f for c in cols) for f in STATEMENT_NEED):
        missing = [f for f in STATEMENT_NEED if not any(c["to"] == f for c in cols)]
        raise FileAIError(f"{' · '.join(missing)} 칸을 골라 주세요.")
    if target == "columns" and not cols:
        raise FileAIError("새 엑셀에 넣을 칸을 하나 이상 골라 주세요.")
    try:
        conf = max(0.0, min(1.0, float(raw.get("confidence", 0) or 0)))
    except (TypeError, ValueError):
        conf = 0.0
    return {"target": target, "columns": cols, "negate": negate, "filter": keep, "confidence": conf,
            "note": str(raw.get("note") or "")[:300]}


def parse_ai(text: str) -> dict:
    """AI 답 글 → 첫 JSON 덩어리."""
    t = str(text or "")
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", t, re.S)
    blob = m.group(1) if m else t[t.find("{"): t.rfind("}") + 1] if "{" in t and "}" in t else ""
    try:
        return json.loads(blob)
    except ValueError as e:
        raise FileAIError("AI 답에서 칸 대응표를 읽지 못했습니다 — 직접 골라 주세요.") from e


# ── 바꾸기 ──

def convert(path: str | Path, mapping: dict, out_dir: str | Path, *, config_dir: str | None = None) -> dict:
    """대응표를 원본 전체에 적용 → 새 엑셀. {file, rows, total, cancels, months, bad[{line, why}], cut}."""
    from decimal import Decimal

    import openpyxl

    from kafa.lookup.statements import normalize_amount, normalize_date
    cfg = settings(config_dir)
    head, body, cut = read_table(path, cfg["max_rows"])
    m = validate(mapping, len(head))
    keep = m["filter"]
    out_rows, bad = [], []
    total, cancels, months = Decimal(0), 0, {}
    for i, r in enumerate(body, start=1):
        if keep and r[keep["from_index"]] not in keep["equals"]:
            continue
        if m["target"] == "columns":
            out_rows.append([r[c["from_index"]] for c in m["columns"]])
            continue
        got = {c["to"]: r[c["from_index"]] for c in m["columns"]}
        day = normalize_date(got.get("날짜"))
        amt = normalize_amount(got.get("금액"))
        if not day or amt == 0:
            bad.append({"line": i, "why": "날짜 없음" if not day else "금액 없음"})
            continue
        if m["negate"] and r[m["negate"]["from_index"]] in m["negate"]["equals"] and amt > 0:
            amt = -amt
        total += amt
        cancels += amt < 0
        months[day[:7]] = months.get(day[:7], 0) + 1
        out_rows.append([day, got.get("가맹점", ""), int(amt) if amt == amt.to_integral() else float(amt),
                         got.get("승인번호", ""), got.get("카드", ""), got.get("사업자번호", "")])
    if not out_rows:
        raise FileAIError("바꾼 줄이 없습니다 — 칸 대응 · 거르기를 확인해 주세요."
                          + (f"(날짜 · 금액이 없는 줄 {len(bad)}줄)" if bad else ""))
    wb = openpyxl.Workbook()
    ws = wb.active

    def put(row):                                     # '=' 로 시작하는 글이 엑셀 수식이 되지 않게 글로 고정(검토 후속)
        ws.append(row)
        for c in ws[ws.max_row]:
            if isinstance(c.value, str) and c.value.startswith("="):
                c.data_type = "s"
    if m["target"] == "columns":
        ws.title = "바꾼 표"
        put([c["to"] for c in m["columns"]])
    else:
        ws.title = "이용내역"
        names = cfg["statement_headers"]
        put([names.get(f, f) for f in ("날짜", "가맹점", "금액", "승인번호", "카드", "사업자번호")])
    for r in out_rows:
        put(r)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = re.sub(r"[\\/:*?\"<>|]", "_", Path(path).stem)[:60]
    dest = out_dir / f"{stem}_{'이용내역' if m['target'] == 'statement' else '바꾼표'}.xlsx"
    n = 2
    while dest.exists():
        dest = out_dir / f"{stem}_{'이용내역' if m['target'] == 'statement' else '바꾼표'} ({n}).xlsx"
        n += 1
    wb.save(dest)
    if m["target"] == "statement":                 # 개인카드 넣기 · 대행사 조회가 같은 건수로 읽는지 확인
        from kafa.lookup.statements import read_statement
        back = read_statement(dest, config_dir=config_dir)
        if len(back) != len(out_rows):
            raise FileAIError("바꾼 파일을 다시 읽으니 건수가 다릅니다 — 칸 대응을 확인해 주세요.")
    return {"file": dest, "target": m["target"], "sig": signature(head), "rows": len(out_rows), "total": str(total), "cancels": cancels,
            "months": dict(sorted(months.items())), "bad": bad[:200], "bad_count": len(bad), "cut": cut, "mapping": m}


# ── 기억 ──

def _memory(internal: Path) -> Path:
    return Path(internal) / "업무비서" / MEMORY_FILE


def remembered(internal: Path, sig: str) -> dict | None:
    from kafa.jsonstore import load_json
    got = (load_json(_memory(internal), {}) or {}).get(sig)
    return got if isinstance(got, dict) else None


def remember(internal: Path, sig: str, mapping: dict) -> None:
    from kafa.jsonstore import load_json
    p = _memory(internal)
    data = load_json(p, {}) or {}
    data[sig] = {k: mapping[k] for k in ("target", "columns", "negate", "filter") if k in mapping}
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(p)


def forget(internal: Path, sig: str | None = None) -> int:
    from kafa.jsonstore import load_json
    p = _memory(internal)
    data = load_json(p, {}) or {}
    n = len(data) if sig is None else int(sig in data)
    data = {} if sig is None else {k: v for k, v in data.items() if k != sig}
    if p.exists():
        p.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return n
