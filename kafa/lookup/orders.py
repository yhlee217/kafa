"""간편결제 앱 주문내역 → 날짜 · 금액으로 전표 검토의 간편결제 건에 맞추기 — 이 PC 안에서만(2026-12-24 사용자 요청).

카드 내역에는 쿠팡 · 네이버페이 · 카카오페이 같은 **중개 이름만** 남고, 실제 판매자와 상품은 수임처 대표의 앱 주문내역에만 있다.
수임처가 그 주문내역(앱에서 받은 엑셀 · CSV, 화면 캡처, 복사한 글)을 보내 주면 여기서 읽어
카드 결제와 날짜 · 금액으로 맞추고, 화면이 '산 곳 · 산 것'을 수임처 답(_내부/client_answers.json · 메모)으로 적는다.

보안 제0원칙: 주문내역에는 실명 · 상품이 들어 있다 — 이 PC 에서만 읽고(화면 캡처는 kafa/ocr.py 의 이 PC 글자 읽기),
AI 로도 _ai 폴더로도 보내지 않는다. 받은 파일은 읽는 동안만 임시 폴더에 두고 남기지 않는다(actions.pg_orders_preview).

맞추기는 보수적으로 — 같은 금액(환불 건은 취소 · 환불 주문과), 같은 날이 먼저, 없으면 며칠 안(config `match.max_days`).
후보가 **양쪽 모두 하나뿐**일 때만 잇고, 둘 이상이면 '고르기'로 남긴다(짐작하지 않는다). 카드 결제 한 건에는 주문 하나만.
머리줄 문구 · 낱말은 config/lookup/orders.yaml — 각 앱의 실제 내보내기 모양은 아직 확인 전이라 받는 대로 거기에 더한다.
"""
from __future__ import annotations

import re
from datetime import date as _date
from datetime import datetime, timedelta
from pathlib import Path

from kafa.config_loader import load_order_spec
from kafa.lookup.statements import _cell, _rows_of, normalize_amount, normalize_date
from kafa.ocr import IMAGE_EXT

TABLE_EXT = {".xlsx", ".xlsm", ".xls", ".csv"}
FILE_EXT = TABLE_EXT | {".pdf"} | IMAGE_EXT


class OrdersError(ValueError):
    """담당자에게 그대로 보여 줄 문장."""


class OrderList(list):
    """읽은 주문 줄 — how: 어떻게 읽었나(엑셀 · 글 · 글자 읽기)."""
    how: str = ""


def _spec(config_dir: str | None) -> dict:
    return load_order_spec(config_dir) or {}


def _words(spec: dict, name: str) -> list[str]:
    return [str(w) for w in (spec.get(name) or []) if str(w).strip()]


def _norm(text: object) -> str:
    """비교용 — 공백 · 괄호 · 밑줄 · 붙임표 · 가운뎃점을 지우고 소문자로."""
    return re.sub(r"[\s()（）\[\]_\-·・.]", "", str(text or "")).lower()


def _has(text: str, words: list[str]) -> bool:
    t = str(text or "").lower()
    return any(w.lower() in t for w in words)


def detect_app(text: str, config_dir: str | None = None) -> str:
    """글에 든 앱 이름(쿠팡 · 네이버페이 …) — 하나만 보일 때만. 둘 이상이거나 없으면 ''."""
    t = _norm(text)
    found = []
    for app, keys in (_spec(config_dir).get("apps") or {}).items():
        if any(_norm(k) and _norm(k) in t for k in keys or []):
            found.append(str(app))
    # '쿠팡이츠'에는 '쿠팡'도 들어 있다 — 더 긴 이름에 들어가는 짧은 이름은 뺀다
    found = [a for a in found if not any(a != b and _norm(a) in _norm(b) for b in found)]
    return found[0] if len(found) == 1 else ""


def same_app(a: str, b: str) -> bool:
    """두 앱 이름이 같은 곳인가 — 어느 한쪽을 모르면 막지 않는다('G마켓'과 'G마켓 · 옥션'은 같은 곳)."""
    x, y = _norm(a), _norm(b)
    return not x or not y or x in y or y in x


# ── 엑셀 · CSV ──
def find_header(table: list[list], spec: dict) -> tuple[int, dict]:
    """(머리줄 번호, {칸: 열}) — 날짜와 금액(또는 주문합계)이 같이 있는 첫 줄. 같은 칸에 맞는 문구가 둘이면 설정에 앞에 적은 것."""
    alias: dict[str, tuple[str, int]] = {}
    for field, names in (spec.get("columns") or {}).items():
        for rank, name in enumerate(names or []):
            alias.setdefault(_norm(name), (str(field), rank))
    for index, row in enumerate(table[:int(spec.get("header_scan_rows", 15))]):
        best: dict[str, tuple[int, int]] = {}
        for col, cell in enumerate(row):
            hit = alias.get(_norm(_cell(cell)))
            if hit and (hit[0] not in best or hit[1] < best[hit[0]][0]):
                best[hit[0]] = (hit[1], col)
        mapping = {f: c for f, (_, c) in best.items()}
        if "날짜" in mapping and ("금액" in mapping or "주문합계" in mapping):
            return index, mapping
    return -1, {}


def _date_cell(value: object, year: int | None) -> tuple[str, bool]:
    """날짜 칸 → ('YYYY-MM-DD', 해가 없어 짐작했나). 엑셀 날짜 · 날짜 숫자(옛 엑셀) · 글('2026.11.25' · '11.25' · '11월 25일')."""
    if isinstance(value, datetime) or isinstance(value, _date):
        return f"{value.year:04d}-{value.month:02d}-{value.day:02d}", False
    if isinstance(value, (int, float)) and not isinstance(value, bool) and 20000 < float(value) < 80000:
        d = datetime(1899, 12, 30) + timedelta(days=float(value))     # 옛 엑셀(.xls)의 날짜 숫자
        return d.date().isoformat(), False
    found = normalize_date(value)
    if found:
        return found, False
    hit = _find_date(_cell(value), year, anywhere=True)
    return (hit[0], hit[2]) if hit else ("", False)


def _table_orders(table: list[list], spec: dict, year: int | None, app_hint: str, config_dir: str | None) -> list[dict]:
    index, mapping = find_header(table, spec)
    if index < 0:
        raise OrdersError("주문일 · 결제금액 칸을 찾지 못했습니다 — 앱에서 받은 주문 · 결제 내역 엑셀인지 확인해 주세요. "
                          "칸 이름이 다르면 config/lookup/orders.yaml 에 더합니다.")
    above = " ".join(_cell(c) for r in table[:index] for c in r)
    hint = app_hint or detect_app(above, config_dir)
    cancel = _words(spec, "cancel_words")
    out = []
    for row in table[index + 1:]:
        def get(field: str) -> str:
            col = mapping.get(field)
            return _cell(row[col]) if col is not None and col < len(row) else ""
        col = mapping["날짜"]
        day, no_year = _date_cell(row[col] if col < len(row) else None, year)
        if not day:
            continue                                   # 합계 줄 · 빈 줄 · 안내 글
        total = int(normalize_amount(get("주문합계"))) if "주문합계" in mapping else 0
        amount = int(normalize_amount(get("금액"))) if "금액" in mapping else 0
        if not (total or amount):
            continue
        out.append({"date": day, "no_year": no_year, "amount": amount, "total": total,
                    "product": get("상품")[:60], "merchant": get("판매자")[:60], "order_no": get("주문번호"),
                    "app": detect_app(get("앱"), config_dir) or hint,
                    "cancel": amount < 0 or total < 0 or _has(get("상태"), cancel)})
    return out


# ── 복사한 글 · 화면 캡처(글자 읽기) ──
_DATES = (  # (모양, 해가 있나, 줄 앞에서만)
    (re.compile(r"(?<!\d)(\d{4})\s*[-./년]\s*(\d{1,2})\s*[-./월]\s*(\d{1,2})\s*일?\.?"), True, False),
    (re.compile(r"(?<![\d.,])(\d{2})\.\s?(\d{1,2})\.\s?(\d{1,2})(?![\d,])\.?"), True, True),       # 26.11.25
    (re.compile(r"(?<!\d)(\d{1,2})\s*월\s*(\d{1,2})\s*일"), False, False),
    (re.compile(r"(?<![\d,.:])(\d{1,2})[-./](\d{1,2})(?![\d:]|[.,]\d)\.?"), False, True))          # 11.25 · 11/25 — 줄 앞에서만('3/4인치'는 날짜가 아니다)
_TIME = re.compile(r"(?:오전|오후|AM|PM|am|pm)?\s*(?<!\d)\d{1,2}:\d{2}(?::\d{2})?")
_MONEY = re.compile(r"(?<![\d,.])(?:(?<![^\s(])([-−]))?(\d{1,3}(?:,\d{3})+|\d{3,8})(?![\d,])(\s*원)?")   # 붙여 쓴 '-'만 음수('가게 - 8,800원'은 아니다)
_LEAD = re.compile(r"^(?:\d{1,2}[.)]\s+|\[[^\]]*\]\s*|\([^)]*\)\s*|[-·*•▶■▪◆○●]\s*)+")    # 목록 번호 · 카톡 [이름] [오후 2:30] · 글머리
_QTY = re.compile(r"(?:수량\s*[:：]?\s*\d+\s*개?|\d+\s*개(?:입)?\b|[xX×]\s*\d+)")
_ORDER_NO = re.compile(r"주문\s*번호\s*[:：]?\s*([0-9A-Za-z\-]{6,})")
_SEP = re.compile(r"\s*[,·|]\s*|\s+[-/—–]\s+")
_DROP = re.compile(r"^(?:환불|취소|반품|결제|구매|주문)(?:\s*[-:：]\s*|\s+)")     # '환불 - 합성카페'의 앞말


def _find_date(line: str, year: int | None, anywhere: bool = False):
    """줄의 날짜 → ('YYYY-MM-DD', 날짜를 뺀 나머지, 해를 짐작했나) 또는 None. 짧은 모양(11.25)은 줄 앞에 있을 때만."""
    for pat, has_year, lead_only in _DATES:
        m = pat.search(line)
        if not m or (lead_only and not anywhere and line[:m.start()].strip()):
            continue
        g = m.groups()
        if has_year:
            y = int(g[0]) + (2000 if len(g[0]) == 2 else 0)
            mo, d = int(g[1]), int(g[2])
        else:
            y, mo, d = (year or _date.today().year), int(g[0]), int(g[1])
        try:
            day = _date(y, mo, d)
        except ValueError:
            continue
        return day.isoformat(), (line[:m.start()] + " " + line[m.end():]), not has_year
    return None


def _find_money(text: str):
    """줄의 금액 → (정수, 금액을 뺀 나머지) 또는 None. 쉼표 · '원'이 붙은 것이 먼저, 맨 숫자는 글자가 바로 붙지 않은 것만(500ml)."""
    plain = None
    for m in _MONEY.finditer(text):
        sign, digits, won = m.group(1), m.group(2), m.group(3)
        value = int(digits.replace(",", ""))
        if value == 0:
            continue
        value = -value if sign else value
        if "," in digits or won:
            return value, text[:m.start()] + " " + text[m.end():]
        after = text[m.end():m.end() + 1]
        if plain is None and not re.match(r"[A-Za-z가-힣%]", after):
            plain = (value, text[:m.start()] + " " + text[m.end():])
    return plain


def _tidy(text: str, qty: bool = True) -> str:
    """앞뒤 구분 글자 · 겹친 빈칸을 지운다. qty: 금액 줄의 수량('1개' · 'x2')도."""
    text = _QTY.sub(" ", text) if qty else text
    text = re.sub(r"\s+", " ", text).strip()
    return re.sub(r"^[\s,·/|:：—–\-=>→]+|[\s,·/|:：—–\-=>→.。]+$", "", text)


def _text_orders(lines: list[str], spec: dict, year: int | None, config_dir: str | None) -> list[dict]:
    """줄 글 → 주문 줄. 한 줄에 날짜 · 금액이 다 있으면 그 줄이 주문 하나('11/25 55,000원 다이소, 사무용품').
    날짜만 있는 줄은 묶음의 시작(앱 화면: '2026. 11. 25 주문' 아래 상품 · 금액 줄), 그 아래 금액 줄이 그날의 주문.
    묶음에 '결제금액' 같은 합계 줄이 있으면 상품 줄들 대신 그 줄 하나(상품은 '첫 상품 외 N건')."""
    cancel, text_cancel = _words(spec, "cancel_words"), _words(spec, "text_cancel_words")
    totals, skips, ignores = _words(spec, "total_words"), _words(spec, "skip_words"), _words(spec, "ignore_words")
    labels = _words(spec, "merchant_labels")
    out: list[dict] = []
    block: dict = {}
    pending: list[str] = []

    def flush():
        if not block:
            return
        rows = block["totals"] or block["items"]
        seen: dict[tuple, dict] = {}
        for r in rows:                                  # 같은 묶음의 같은 금액 줄(상품 줄 · 결제금액 줄)은 하나로
            k = (r["date"], r["amount"])
            if k in seen:
                seen[k]["product"] = seen[k]["product"] or r["product"]
                seen[k]["merchant"] = seen[k]["merchant"] or r["merchant"]
                continue
            seen[k] = r
        for r in seen.values():
            r["cancel"] = r["cancel"] or block["cancel"] or r["amount"] < 0
            r["merchant"] = r["merchant"] or block["merchant"]
            r["order_no"] = r["order_no"] or block["order_no"]
            out.append(r)
        block.clear()

    def start(day, no_year):
        flush()
        block.update(date=day, no_year=no_year, items=[], totals=[], since=[], cancel=False, merchant="", order_no="")
        pending.clear()

    for raw in lines:
        line = _LEAD.sub("", str(raw or "").strip()).strip()
        if not line:
            continue
        found = _find_date(line, year)
        rest = _TIME.sub(" ", found[1] if found else line)
        money = _find_money(rest)
        if found and not money:
            start(found[0], found[2])
            if _has(line, text_cancel):
                block["cancel"] = True
            continue
        if not found and not money:
            if not block:
                continue
            no = _ORDER_NO.search(line)
            if no:
                block["order_no"] = no.group(1)
            elif _has(line, text_cancel):
                block["cancel"] = True
            elif any(_norm(line).startswith(_norm(w)) for w in labels):
                block["merchant"] = _tidy(re.sub(r"^\s*(" + "|".join(map(re.escape, labels)) + r")\s*(?:명)?\s*[:：]?", "", line))[:60]
            elif not _has(line, ignores) and not _has(line, skips) and re.search(r"[A-Za-z가-힣]", line):
                pending.append(line)
            continue
        if found:                                       # 한 줄에 날짜 · 금액 — 그 줄이 주문 하나
            start(found[0], found[2])
        elif not block:
            continue                                    # 날짜를 모르는 금액 줄
        is_total = _has(line, totals)
        if not is_total and _has(line, skips):
            continue
        amount, text = money
        text = _tidy(text)
        for w in (totals if is_total else []):
            text = _tidy(re.sub(re.escape(w), " ", text, flags=re.I))
        merchant, product = "", ""
        if found:
            text = _DROP.sub("", text)
            parts = [p for p in (_tidy(x) for x in _SEP.split(text, maxsplit=1)) if p]
            if len(parts) == 2:
                merchant, product = parts
            elif parts:
                product = parts[0]
        else:
            product = text
        row = {"date": block["date"], "no_year": block["no_year"], "amount": amount, "total": 0, "merchant": merchant[:60],
               "order_no": "", "app": detect_app(line, config_dir), "cancel": amount < 0 or _has(line, cancel)}
        if is_total:
            names = [r["product"] for r in block["since"] if r["product"]]
            row["product"] = (product or (f"{names[0]} 외 {len(names) - 1}건" if len(names) > 1 else names[0] if names else
                                          (pending[-1] if pending else "")))[:60]
            block["totals"].append(row)
            block["since"] = []
        else:
            row["product"] = (product or (_tidy(pending[-1], qty=False) if pending else ""))[:60]
            block["items"].append(row)
            block["since"].append(row)
        pending.clear()
    flush()
    return out


# ── 주문번호로 묶기 ──
def group_orders(rows: list[dict]) -> list[dict]:
    """같은 주문번호 줄을 하나로(취소 줄은 따로 — 카드 내역에도 환불이 따로 뜬다). 금액은 주문합계 칸이 있으면 그 값 한 번, 없으면 더한다.
    상품은 '첫 상품 외 N건', 판매자가 여럿이면 '첫 판매자 외 N곳'."""
    groups: dict[tuple, list[dict]] = {}
    order: list[tuple] = []
    for i, r in enumerate(rows):
        k = ("no", r["order_no"], bool(r["cancel"])) if r.get("order_no") else ("row", i)
        if k not in groups:
            groups[k] = []
            order.append(k)
        groups[k].append(r)
    out = []
    for k in order:
        g = groups[k]
        total = next((abs(r["total"]) for r in g if r.get("total")), 0)
        amount = total or sum(abs(r["amount"]) for r in g)
        if not amount:
            continue
        cancel = any(r["cancel"] for r in g)
        products = [r["product"] for r in g if r.get("product")]
        merchants = list(dict.fromkeys(r["merchant"] for r in g if r.get("merchant")))
        first = min(g, key=lambda r: r["date"])
        out.append({"date": first["date"], "no_year": first.get("no_year", False), "amount": -amount if cancel else amount,
                    "cancel": cancel,
                    "product": (f"{products[0]} 외 {len(products) - 1}건" if len(products) > 1 else products[0] if products else "")[:60],
                    "merchant": (f"{merchants[0]} 외 {len(merchants) - 1}곳" if len(merchants) > 1 else merchants[0] if merchants else "")[:60],
                    "order_no": g[0].get("order_no", ""),
                    "app": next((r["app"] for r in g if r.get("app")), "")})
    return out


# ── 바깥에서 부르는 것 ──
def read_orders(source: str | Path, config_dir: str | None = None, *, year: int | None = None, name: str = "") -> OrderList:
    """주문내역 → [{date 'YYYY-MM-DD', amount 정수(취소 · 환불은 음수), cancel, product, merchant, order_no, app, no_year}].

    source: 파일(.xlsx · .xls · .csv · .pdf · 그림) 경로, 또는 붙여넣은 글. year: 해가 없는 날짜('11.25')에 붙일 해(맞출 때는
    카드 결제일에 가까운 해로 다시 본다). name: 원래 파일 이름(임시 파일로 읽을 때 — 앱 이름을 알아본다). 못 읽으면 OrdersError."""
    spec = _spec(config_dir)
    is_file = isinstance(source, Path) or ("\n" not in str(source) and len(str(source)) < 400 and Path(str(source)).is_file())
    out = OrderList()
    if not is_file:
        text = str(source or "")
        out.how = "글"
        out.extend(group_orders(_text_orders(text.splitlines(), spec, year, config_dir)))
        hint = detect_app(text, config_dir)
    else:
        file = Path(source)
        label = name or file.name
        ext = file.suffix.lower()
        hint = detect_app(Path(label).stem, config_dir)
        if ext in {".heic", ".heif"}:
            raise OrdersError("아이폰 사진(HEIC)은 읽지 못합니다 — 화면을 캡처해 PNG · JPG 로 넣어 주세요.")
        if ext not in FILE_EXT:
            raise OrdersError("주문내역 엑셀(.xlsx · .xls) · .csv · PDF · 화면 캡처(PNG · JPG)를 넣어 주세요.")
        if ext in TABLE_EXT:
            out.how = "엑셀"
            out.extend(group_orders(_table_orders(_rows_of(file), spec, year, hint, config_dir)))
        else:
            lines: list[str] = []
            if ext == ".pdf":
                from kafa.personal_card import PersonalCardError, _pdf_lines
                try:
                    lines = _pdf_lines(file)
                except PersonalCardError as e:
                    raise OrdersError(str(e).replace(file.name, label)) from e
                out.how = "PDF"
            has_text = bool("".join(lines).strip())
            if not has_text or not _text_orders(lines, spec, year, config_dir):
                from kafa import ocr                    # 화면 캡처 · 스캔 PDF — 이 PC 의 글자 읽기(밖으로 보내지 않는다)
                try:
                    res = ocr.read(file, config_dir=config_dir)
                    lines, out.how = res.lines, "글자 읽기"
                except ocr.OcrError as e:
                    if not has_text:                    # 글자가 있는 PDF 는 읽은 글 그대로(주문 줄이 없다고 알린다)
                        raise OrdersError(str(e).replace(file.name, label)) from e
            out.extend(group_orders(_text_orders(lines, spec, year, config_dir)))
            hint = hint or detect_app("\n".join(lines), config_dir)
    for r in out:
        r["app"] = r["app"] or hint
    return out


def _gap(order: dict, card_date: str) -> int | None:
    """주문일과 카드 결제일 사이 날수. 해를 짐작한 주문은 카드 결제일에 가장 가까운 해로(12월 주문 · 1월 결제)."""
    try:
        cd = _date.fromisoformat(str(card_date)[:10])
        od = _date.fromisoformat(str(order["date"])[:10])
    except ValueError:
        return None
    if not order.get("no_year"):
        return abs((od - cd).days)
    gaps = []
    for y in (cd.year - 1, cd.year, cd.year + 1):
        try:
            gaps.append(abs((od.replace(year=y) - cd).days))
        except ValueError:                              # 2월 29일
            continue
    return min(gaps) if gaps else None


def match_orders(orders: list[dict], items: list[dict], *, max_days: int | None = None,
                 config_dir: str | None = None) -> dict:
    """주문 ↔ 카드 결제(items = [{key, date, amount(환불 음수), site}]).

    같은 금액(부호까지 — 환불 건은 취소 · 환불 주문과) · 앱이 맞거나 모르는 것 가운데 같은 날이 먼저, 없으면 max_days 안.
    주문 쪽에서도 카드 쪽에서도 **하나뿐**일 때만 잇는다(같은 날 · 같은 금액이 둘이면 고르기로). 이은 건은 빼고 다시 본다 —
    확실히 이은 것만 빼므로 짐작이 되지 않는다. 카드 결제 한 건에는 주문 하나.
    → {matched: [{order, item}], ambiguous: [{order, candidates}], unmatched: [order], missing: [item]}."""
    if max_days is None:
        max_days = int(((_spec(config_dir).get("match") or {}).get("max_days")) or 2)
    cand: dict[int, list[tuple[int, int]]] = {}
    for i, o in enumerate(orders):
        amount = int(o.get("amount") or 0)
        found = []
        for j, it in enumerate(items):
            if amount == 0 or int(it.get("amount") or 0) != amount or not same_app(o.get("app", ""), it.get("site", "")):
                continue
            gap = _gap(o, it.get("date", ""))
            if gap is not None and gap <= max_days:
                found.append((0 if gap == 0 else 1, j))   # 같은 날 / 며칠 안 — 며칠 안끼리는 가깝고 먼 것을 가리지 않는다
        cand[i] = found
    matched: dict[int, int] = {}
    taken: set[int] = set()
    changed = True
    while changed:
        changed = False
        for i in range(len(orders)):
            if i in matched:
                continue
            live = [(t, j) for t, j in cand[i] if j not in taken]
            if not live:
                continue
            tier = min(t for t, _ in live)
            best = [j for t, j in live if t == tier]
            if len(best) != 1:
                continue
            j = best[0]
            rivals = [(t, i2) for i2 in range(len(orders)) if i2 not in matched for t, j2 in cand[i2] if j2 == j]
            top = min(t for t, _ in rivals)
            if top < tier or [i2 for t, i2 in rivals if t == top] != [i]:
                continue
            matched[i], changed = j, True
            taken.add(j)
    out: dict = {"matched": [], "ambiguous": [], "unmatched": [], "missing": []}
    near: set[int] = set()
    for i, o in enumerate(orders):
        if i in matched:
            out["matched"].append({"order": o, "item": items[matched[i]]})
            continue
        live = sorted(((t, j) for t, j in cand[i] if j not in taken), key=lambda x: (x[0], str(items[x[1]].get("date"))))
        if live:
            near.update(j for _, j in live)
            out["ambiguous"].append({"order": o, "candidates": [items[j] for _, j in live]})
        else:
            out["unmatched"].append(o)
    out["missing"] = [it for j, it in enumerate(items) if j not in taken and j not in near]
    return out
