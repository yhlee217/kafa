"""간편결제 앱 주문내역 → 날짜 · 금액으로 전표 검토의 간편결제 건에 맞추기 — 이 PC 안에서만(2026-12-24 사용자 요청).

카드 내역에는 쿠팡 · 네이버페이 · 카카오페이 같은 **중개 이름만** 남고, 실제 판매자와 상품은 수임처 대표의 앱 주문내역에만 있다.
수임처가 그 주문내역(앱에서 받은 엑셀 · CSV, 화면 캡처, 복사한 글)을 보내 주면 여기서 읽어
카드 결제와 날짜 · 금액으로 맞추고, 화면이 '산 곳 · 산 것'을 수임처 답(_내부/client_answers.json · 메모)으로 적는다.

보안 제0원칙: 주문내역에는 실명 · 상품이 들어 있다 — 이 PC 에서만 읽고(화면 캡처는 kafa/ocr.py 의 이 PC 글자 읽기),
AI 로도 _ai 폴더로도 보내지 않는다. 받은 파일은 읽는 동안만 임시 폴더에 두고 남기지 않는다(actions.pg_orders_preview).

맞추기는 보수적으로 — 같은 금액(환불 건은 취소 · 환불 주문과), 같은 날이 먼저, 없으면 며칠 안(config `match.max_days`).
후보가 **양쪽 모두 하나뿐**일 때만 잇고, 둘 이상이면 '고르기'로 남긴다(짐작하지 않는다). 카드 결제 한 건에는 주문 하나만.
틀린 주문을 붙이지 않는 것이 먼저(2026-12-24 검토 후속) — 앱은 이름으로 정확히(쿠팡 ≠ 쿠팡이츠), 앱을 모르거나 금액 · 취소가 확실하지 않으면
미리 잇지 않고, 산 것은 그 주문의 상품 줄에서만(받는사람 · 주소 · 연락처 줄은 쓰지 않는다 — 없으면 비워 둔다).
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


def _without(text: str, words: list[str]) -> str:
    """글에서 낱말들을 지운다(대소문자 무시) — 취소가 아닌 말('취소철회' · '반품불가')을 지우고 취소 낱말을 보려고."""
    for w in sorted(words, key=len, reverse=True):
        text = re.sub(re.escape(w), " ", str(text or ""), flags=re.I)
    return text


def _detect(text: str, spec: dict) -> str:
    """글에 든 앱 이름 — 하나만 보일 때만. 긴 낱말부터 찾고 찾은 자리는 지운다('쿠팡이츠' 속의 '쿠팡'은 쿠팡이 아니다)."""
    t = _norm(text)
    keys = sorted(((_norm(k), str(app)) for app, ks in (spec.get("apps") or {}).items() for k in (ks or []) if _norm(k)),
                  key=lambda x: len(x[0]), reverse=True)
    found = []
    for key, app in keys:
        if key in t:
            found.append(app)
            t = t.replace(key, "\0")
    found = list(dict.fromkeys(found))
    return found[0] if len(found) == 1 else ""


def detect_app(text: str, config_dir: str | None = None) -> str:
    """글에 든 앱 이름(쿠팡 · 네이버페이 …) — 하나만 보일 때만. 둘 이상이거나 없으면 ''."""
    return _detect(text, _spec(config_dir))


def _canon(name: str, spec: dict) -> str:
    """앱 이름 → 설정의 앱 이름. 설정 이름 · 별칭과 꼭 같거나, 글에서 한 앱으로만 읽히면 그 앱. 모르는 이름은 그대로(정확히 같아야 같은 앱)."""
    n = _norm(name)
    if not n:
        return ""
    for app, keys in (spec.get("apps") or {}).items():
        if n == _norm(app) or any(n == _norm(k) for k in keys or []):
            return str(app)
    return _detect(name, spec) or n


def same_app(a: str, b: str, config_dir: str | None = None) -> bool | None:
    """두 앱 이름이 같은 곳인가 — 설정의 앱 이름으로 **정확히**(쿠팡 ≠ 쿠팡이츠, 'G마켓'과 'G마켓 · 옥션'은 같은 곳).
    어느 한쪽을 모르면 None(막지는 않지만 미리 잇지 않는다 — match_orders)."""
    spec = _spec(config_dir)
    x, y = _canon(a, spec), _canon(b, spec)
    if not x or not y:
        return None
    return x == y


def _status(text: str, spec: dict, *, cell: bool = False) -> str:
    """취소 · 환불 상태 → 'cancel' · 'partial'(부분 취소) · ''.
    cell: 표의 상태 칸(칸 전체가 상태 — 낱말이 들어 있으면). 아니면 글 줄 — '취소완료' 같은 상태 낱말이나 **따로 떨어진** 취소 · 환불 · 반품만
    ('반품불가 특가'처럼 상품 이름 속 낱말은 아니다). 취소를 거둔 말 · 요청뿐인 말('취소철회' · '취소요청')은 지우고 본다."""
    if _has(text, _words(spec, "partial_cancel_words")):
        return "partial"
    t = _without(text, _words(spec, "not_cancel_words"))
    if _has(t, _words(spec, "text_cancel_words")):
        return "cancel"
    words = _words(spec, "cancel_words")
    if cell:
        return "cancel" if _has(t, words) else ""
    if words and re.search(r"(?<![가-힣A-Za-z])(?:" + "|".join(map(re.escape, words)) + r")(?![가-힣A-Za-z])", t):
        return "cancel"
    return ""


# ── 엑셀 · CSV ──
AMOUNT_FIELDS = ("금액", "결제금액", "주문합계")


def find_header(table: list[list], spec: dict) -> tuple[int, dict]:
    """(머리줄 번호, {칸: 열}) — 날짜와 금액(줄 금액 · 결제금액 · 주문합계 중 하나)이 같이 있는 첫 줄. 같은 칸에 맞는 문구가 둘이면 설정에 앞에 적은 것."""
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
        if "날짜" in mapping and any(f in mapping for f in AMOUNT_FIELDS):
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
    """표 → 주문 줄. 금액은 칸마다 따로 둔다(line 줄 금액 · pay 결제금액 · total 주문합계 — 묶을 때 가른다, group_orders).
    병합 셀(한 주문의 둘째 상품 줄부터 날짜 · 주문번호 칸이 빔)은 바로 윗줄의 날짜 · 주문번호를 이어 쓴다 — 상품이 있는 줄만."""
    index, mapping = find_header(table, spec)
    if index < 0:
        raise OrdersError("주문일 · 결제금액 칸을 찾지 못했습니다 — 앱에서 받은 주문 · 결제 내역 엑셀인지 확인해 주세요. "
                          "칸 이름이 다르면 config/lookup/orders.yaml 에 더합니다.")
    above = " ".join(_cell(c) for r in table[:index] for c in r)
    hint = app_hint or _detect(above, spec)
    out = []
    prev: dict | None = None
    merged = 0
    for row in table[index + 1:]:
        def get(field: str) -> str:
            col = mapping.get(field)
            return _cell(row[col]) if col is not None and col < len(row) else ""

        def money(field: str) -> int:
            return int(normalize_amount(get(field))) if field in mapping else 0
        col = mapping["날짜"]
        raw = row[col] if col < len(row) else None
        day, no_year = _date_cell(raw, year)
        product, order_no = get("상품")[:60], get("주문번호")
        line, pay, total = money("금액"), money("결제금액"), money("주문합계")
        group, unsure = "", False
        if not day:
            listing = _has(product, _words(spec, "skip_words"))   # 상품 칸에 '합계' · '배송비' — 상품 줄이 아니다
            if _cell(raw) or listing or prev is None or not product or (order_no and order_no != prev["order_no"]):
                if _cell(raw) or listing:
                    prev = None                        # 합계 줄 · 안내 글 — 이어 쓰기를 끊는다
                continue                               # 빈 줄 · 상품 없는 줄(합계 줄일 수 있다)
            day, no_year, order_no = prev["date"], prev["no_year"], prev["order_no"]
            if not order_no:                           # 주문번호 칸이 없거나 비었다 — 윗줄과 한 묶음으로 보되 미리 잇지 않는다
                if not prev["group"]:
                    merged += 1
                    prev["group"] = prev["row"]["group"] = f"#병합{merged}"
                    prev["row"]["unsure"] = True
                group, unsure = prev["group"], True
        elif not (line or pay or total):
            prev = None
            continue
        state = _status(get("상태"), spec, cell=True)
        r = {"date": day, "no_year": no_year, "line": line, "pay": pay, "total": total,
             "product": product, "merchant": get("판매자")[:60], "order_no": order_no, "group": group,
             "app": _detect(get("앱"), spec) or hint, "unsure": unsure or state == "partial",
             "cancel": line < 0 or pay < 0 or total < 0 or state == "cancel"}
        out.append(r)
        if not group:
            prev = {"date": day, "no_year": no_year, "order_no": order_no, "group": "", "row": r}
    return out


# ── 복사한 글 · 화면 캡처(글자 읽기) ──
_DATES = (  # (모양, 해가 있나, 줄 앞에서만)
    (re.compile(r"(?<!\d)(\d{4})\s*[-./년]\s*(\d{1,2})\s*[-./월]\s*(\d{1,2})\s*일?\.?"), True, False),
    (re.compile(r"(?<![\d.,])(\d{2})\.\s?(\d{1,2})\.\s?(\d{1,2})(?![\d,])\.?"), True, True),       # 26.11.25
    (re.compile(r"(?<!\d)(\d{1,2})\s*월\s*(\d{1,2})\s*일"), False, False),
    (re.compile(r"(?<![\d,.:])(\d{1,2})[-./](\d{1,2})(?![\d:]|[.,]\d)\.?"), False, True))          # 11.25 · 11/25 — 줄 앞에서만('3/4인치'는 날짜가 아니다)
_TIME = re.compile(r"(?:오전|오후|AM|PM|am|pm)?\s*(?<!\d)\d{1,2}:\d{2}(?::\d{2})?")
# 글 · 글자 읽기의 금액 — '원'이 붙었거나 천 단위 쉼표가 있는 것만(맨 숫자는 주문번호 · 전화 · 모델 번호 · 해일 수 있다). 붙여 쓴 '-'만 음수
_MONEY = re.compile(r"(?<![\d,.])(?:(?<![^\s(])([-−]))?(\d{1,3}(?:,\d{3})+|\d{1,9})(?![\d,])(\s*원)?")
_LEAD = re.compile(r"^(?:\d{1,2}[.)]\s+|\[[^\]]*\]\s*|\([^)]*\)\s*|[-·*•▶■▪◆○●]\s*)+")    # 목록 번호 · 카톡 [이름] [오후 2:30] · 글머리
_QTY = re.compile(r"(?:수량\s*[:：]?\s*\d+\s*개?|\d+\s*개(?:입)?\b|[xX×]\s*\d+)")
_ORDER_NO = re.compile(r"주문\s*번호\s*[:：]?\s*([0-9A-Za-z][0-9A-Za-z\-]{3,})")
_PHONE = re.compile(r"(?<![\d,])(?:0\d{1,2}|1[5-9]\d{2})[-.\s)]\s?\d{3,4}(?:[-.\s]\d{4})?(?![\d,])")
_ADDRESS = re.compile(r"[가-힣]+(?:시|도)\s+[가-힣]+(?:구|군|시)\s+\S*[가-힣0-9]+(?:로|길|동|읍|면|리)(?:\s|\d|$)")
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
    """줄의 금액 → (정수, 금액을 뺀 나머지) 또는 None. '원'이 붙었거나 천 단위 쉼표가 있는 것만(맨 숫자는 금액으로 보지 않는다).
    한 줄에 값이 둘 이상이면(정가 35,000원 → 판매가 29,900원) **마지막** 것 — 낸 값. 괄호 안 값('(적립 320원)')은 보지 않는다."""
    hits = []
    for m in _MONEY.finditer(text):
        sign, digits, won = m.group(1), m.group(2), m.group(3)
        if not ("," in digits or won):
            continue
        value = int(digits.replace(",", ""))
        if value == 0:
            continue
        before = text[:m.start()]
        if before.count("(") > before.count(")"):
            continue
        hits.append((-value if sign else value, m))
    if not hits:
        return None
    rest, last = text, 0
    parts = []
    for _, m in hits:
        parts.append(text[last:m.start()])
        last = m.end()
    parts.append(text[last:])
    rest = " ".join(parts)
    return hits[-1][0], rest


def _tidy(text: str, qty: bool = True) -> str:
    """앞뒤 구분 글자 · 겹친 빈칸을 지운다. qty: 금액 줄의 수량('1개' · 'x2')도."""
    text = _QTY.sub(" ", text) if qty else text
    text = re.sub(r"\s+", " ", text).strip()
    return re.sub(r"^[\s,·/|:：—–\-=>→]+|[\s,·/|:：—–\-=>→.。]+$", "", text)


def _label_re(labels: list[str]):
    """사람 · 주소 · 연락처 머리말 — 두 글자 이하 말('주소' · '전화')은 띄어 쓰거나 ':'가 붙을 때만('전화기 거치대'는 상품)."""
    if not labels:
        return None
    longs = [re.escape(w) for w in sorted(labels, key=len, reverse=True) if len(w.replace(" ", "")) > 2]
    shorts = [re.escape(w) for w in sorted(labels, key=len, reverse=True) if len(w.replace(" ", "")) <= 2]
    alt = []
    if longs:
        alt.append(r"(?:" + "|".join(longs) + r")")
    if shorts:
        alt.append(r"(?:" + "|".join(shorts) + r")(?=\s|[:：]|$)")
    return re.compile(r"^\s*(?:" + "|".join(alt) + r")\s*(?:명)?\s*[:：]?\s*(.*)$", re.I)


def _text_orders(lines: list[str], spec: dict, year: int | None, config_dir: str | None) -> list[dict]:
    """줄 글 → 주문 줄. 한 줄에 날짜 · 금액이 다 있으면 그 줄이 주문 하나('11/25 55,000원 다이소, 사무용품').
    날짜만 있는 줄은 묶음의 시작(앱 화면: '2026. 11. 25 주문' 아래 상품 · 금액 줄), 그 아래 금액 줄이 그날의 주문.
    '주문번호' 줄은 그 아랫줄부터 다음 주문번호(또는 날짜)까지의 주문 — 한 날짜 아래 주문이 여럿이어도 섞지 않는다.
    한 주문에 '결제금액' 같은 합계 줄이 있으면 상품 줄들 대신 그 줄 하나(상품은 '첫 상품 외 N건'). 같은 값의 다른 상품 줄은 합치지 않는다.
    산 것은 그 주문 안의 상품 줄에서만 — 받는사람 · 주소 · 연락처 줄은 쓰지 않고, 상품 줄이 없으면 비워 둔다(보안 제0원칙)."""
    totals, skips, ignores = _words(spec, "total_words"), _words(spec, "skip_words"), _words(spec, "ignore_words")
    labels = _words(spec, "merchant_labels")
    not_cancel = _words(spec, "not_cancel_words")
    person = _label_re(_words(spec, "skip_labels"))
    out: list[dict] = []
    block: dict = {}                                    # 날짜 묶음
    seg: dict = {}                                      # 그 안의 주문 하나(주문번호 아래)
    pending: list[str] = []                             # 바로 위의 상품 줄
    skip_next = [False]

    def status_line(text: str) -> str:
        """금액 없는 줄(날짜 줄 · 상태 줄) — '취소완료' · '부분취소' 같은 상태 낱말만(맨 '취소'는 단추 글일 수 있다)."""
        words = _words(spec, "text_cancel_words") + _words(spec, "partial_cancel_words")
        return _status(text, spec) if _has(text, words) else ""

    def new_seg(order_no: str = ""):
        seg.clear()
        seg.update(items=[], totals=[], since=[], cancel=False, partial=False, merchant="", order_no=order_no)

    def close_seg():
        if not seg or not (seg["items"] or seg["totals"]):
            return
        if seg["totals"]:
            rows, seen = [], set()
            for r in seg["totals"]:                     # 같은 주문의 합계 줄 둘('결제금액' · '총 결제금액')만 하나로
                if r["amount"] in seen:
                    continue
                seen.add(r["amount"])
                rows.append(r)
            cancelled = [r for r in seg["items"] if r["cancel"]] if not seg["cancel"] else []
            for r in rows if cancelled else []:
                r["unsure"] = True                      # 상품 하나가 취소된 주문의 합계 — 처음 결제인지 남은 값인지 모른다
            rows += cancelled                           # 취소된 상품은 그 값으로 따로(카드 내역의 환불 건)
        else:
            rows = seg["items"]
            if not seg["cancel"] and any(r["cancel"] for r in rows) and not all(r["cancel"] for r in rows):
                for r in rows:                          # 상품 하나만 취소된 주문 — 남은 상품 값이 처음 결제인지 모른다
                    r["unsure"] = r["unsure"] or not r["cancel"]
        for r in rows:
            r["cancel"] = r["cancel"] or seg["cancel"] or r["amount"] < 0
            r["unsure"] = r.get("unsure", False) or seg["partial"]   # 어느 상품인지 모르는 부분 취소 — 고를 것으로
            r["merchant"] = r["merchant"] or seg["merchant"]
            out.append(r)
        seg["items"], seg["totals"], seg["since"] = [], [], []

    def start(day, no_year):
        close_seg()
        block.update(date=day, no_year=no_year)
        new_seg()
        pending.clear()
        skip_next[0] = False

    for raw in lines:
        line = _LEAD.sub("", str(raw or "").strip()).strip()
        if not line:
            continue
        no = _ORDER_NO.search(line)
        if no:                                          # 주문번호 — 그 아랫줄부터 이 주문(금액으로 읽지 않는다)
            if block:
                if seg["items"] or seg["totals"]:
                    close_seg()
                    new_seg(no.group(1))
                else:
                    seg["order_no"] = no.group(1)
            pending.clear()
            line = _tidy(line[:no.start()] + " " + line[no.end():])
            if not line:
                continue
        found = _find_date(line, year)
        rest = _TIME.sub(" ", found[1] if found else line)
        money = _find_money(rest)
        if found and not money:
            start(found[0], found[2])
            state = status_line(found[1])
            seg["cancel"] = state == "cancel"
            seg["partial"] = state == "partial"
            continue
        if not found and not money:
            if not block:
                continue
            state = status_line(line)
            hit = person.match(line) if person else None
            # 받는사람 · 주소 · 연락처 줄(과 머리말만 있던 줄의 아랫줄)은 건너뛰기만 한다 — 그 위의 상품 줄은 그대로 둔다
            # (2026-12-26 다섯 번째 써 보기 중간: 앱 화면을 복사하면 늘 붙어 오는 이 줄 때문에 '장미 꽃다발'이 말없이 빠졌다)
            if skip_next[0]:
                skip_next[0] = False                    # 머리말만 있던 줄의 아랫줄(이름 · 주소 값)
            elif hit:
                skip_next[0] = not _tidy(hit.group(1))  # 상품이 아니다
            elif _PHONE.search(line) or _ADDRESS.search(line):
                pass
            elif state == "partial":
                seg["partial"] = True
            elif state == "cancel":
                seg["cancel"] = True
            elif any(_norm(line).startswith(_norm(w)) for w in labels):
                seg["merchant"] = _tidy(re.sub(r"^\s*(" + "|".join(map(re.escape, labels)) + r")\s*(?:명)?\s*[:：]?", "", line))[:60]
            elif _has(line, not_cancel) and len(_norm(_without(line, not_cancel))) <= 2:
                pass                                    # '취소요청' · '반품불가' 같은 상태 글
            elif not _has(line, ignores) and not _has(line, skips) and re.search(r"[A-Za-z가-힣]", line):
                pending[:] = [line]
            continue
        skip_next[0] = False
        if found:                                       # 한 줄에 날짜 · 금액 — 그 줄이 주문 하나
            start(found[0], found[2])
        elif not block:
            continue                                    # 날짜를 모르는 금액 줄
        is_total = _has(line, totals)
        if not is_total and _has(line, skips):
            continue
        amount, text = money
        state = _status(text, spec)
        text = _tidy(text)
        for w in (totals if is_total else []):
            text = _tidy(re.sub(re.escape(w), " ", text, flags=re.I))
        merchant, product = "", ""
        if person and person.match(text):
            text = ""                                   # '받는사람 홍길동 12,900원' — 사람 이름은 산 것이 아니다
        if found:
            text = _DROP.sub("", text)
            parts = [p for p in (_tidy(x) for x in _SEP.split(text, maxsplit=1)) if p]
            if len(parts) == 2:
                merchant, product = parts
            elif parts:
                product = parts[0]
        else:
            product = text
        product = _tidy(_without(product, _words(spec, "text_cancel_words") + _words(spec, "partial_cancel_words")))
        row = {"date": block["date"], "no_year": block["no_year"], "amount": amount, "merchant": merchant[:60],
               "order_no": seg["order_no"], "app": _detect(line, spec), "unsure": False,
               "cancel": amount < 0 or state in ("cancel", "partial")}   # 그 상품 줄의 부분 취소 — 그 상품만 취소
        # 묶기(group_orders)는 줄 금액(line) · 주문합계(total)로 — 합계 줄은 주문합계
        row.update(line=0 if is_total else amount, pay=0, total=amount if is_total else 0)
        if is_total:
            names = [r["product"] for r in seg["since"] if r["product"]]
            row["product"] = (product or (f"{names[0]} 외 {len(names) - 1}건" if len(names) > 1 else names[0] if names else
                                          (_tidy(pending[-1], qty=False) if pending else "")))[:60]
            seg["totals"].append(row)
            seg["since"] = []
        else:
            row["product"] = (product or (_tidy(pending[-1], qty=False) if pending else ""))[:60]
            seg["items"].append(row)
            seg["since"].append(row)
        pending.clear()
    close_seg()
    return out


# ── 주문번호로 묶기 ──
def _amount_of(g: list[dict]) -> tuple[int, bool]:
    """한 주문(같은 주문번호 줄들)의 결제 금액 → (금액, 확실하지 않음).
    주문합계가 있으면 그 값 한 번. 결제금액 칸은 값이 모두 같으면(되풀이 · 병합 셀) 한 번, 다르면 더한다 — 줄 금액 칸과 줄마다 같으면 줄 금액이라 더한다.
    줄 금액 칸 없이 값이 모두 같은 여러 줄은 어느 쪽인지 몰라 한 번만 쓰고 '확실하지 않음'. 나머지는 줄 금액을 더한다."""
    totals = [abs(r.get("total") or 0) for r in g if r.get("total")]
    if totals:
        return totals[0], False
    pays = [abs(r.get("pay") or 0) for r in g if r.get("pay")]
    lines = [abs(r.get("line") or 0) for r in g if r.get("line")]
    if pays:
        if len(g) == 1 or len(set(pays)) > 1:
            return sum(pays), False
        if len(pays) < len(g):
            return pays[0], False                       # 둘째 줄부터 빈 칸 — 병합 셀(주문 하나의 값)
        if lines and len(lines) == len(g):
            if all(abs(r.get("line") or 0) == abs(r.get("pay") or 0) for r in g):
                return sum(pays), False                 # 줄 금액과 줄마다 같다 — 줄마다의 값
            return pays[0], False                       # 줄 금액은 다른데 결제금액은 모두 같다 — 주문 하나의 값
        return pays[0], True
    return sum(lines), False


def group_orders(rows: list[dict]) -> list[dict]:
    """같은 주문번호 줄을 하나로(취소 줄은 따로 — 카드 내역에도 환불이 따로 뜬다). 금액은 _amount_of.
    부분 취소(한 주문에 취소 줄 · 그대로인 줄이 같이 있음): 처음 결제는 주문 전체로, 취소는 **취소된 줄의 줄 금액**으로
    (주문합계 · 되풀이된 결제금액은 쓰지 않는다 — 취소된 줄의 값을 모르면 그 취소는 뺀다). 상품은 '첫 상품 외 N건', 판매자가 여럿이면 '첫 판매자 외 N곳'.
    unsure: 미리 잇지 않을 주문(어느 상품인지 모르는 부분 취소 · 금액을 가를 수 없음 · 주문번호 없이 병합된 줄)."""
    groups: dict[tuple, list[dict]] = {}
    whole: dict[str, list[dict]] = {}
    order: list[tuple] = []
    for i, r in enumerate(rows):
        ident = r.get("order_no") or r.get("group") or ""
        k = ("no", ident, bool(r["cancel"])) if ident else ("row", i)
        if k not in groups:
            groups[k] = []
            order.append(k)
        groups[k].append(r)
        if ident:
            whole.setdefault(ident, []).append(r)
    out = []
    for k in order:
        g = groups[k]
        all_rows = whole.get(k[1], g) if k[0] == "no" else g
        cancel = any(r["cancel"] for r in g)
        unsure = any(r.get("unsure") for r in g)
        if len(all_rows) > len(g) and cancel:           # 부분 취소의 취소 — 취소된 줄의 값만
            pays = [abs(r.get("pay") or 0) for r in g if r.get("pay")]
            every = [abs(r.get("pay") or 0) for r in all_rows if r.get("pay")]
            lines = [abs(r.get("line") or 0) for r in g if r.get("line")]
            if lines:
                amount = sum(lines)
            elif pays and not (len(set(every)) == 1 and len(all_rows) > 1):
                amount = sum(pays)
            else:
                continue                                # 취소된 줄의 값을 모른다 — 짐작하지 않는다
        else:
            amount, unknown = _amount_of(all_rows)
            unsure = unsure or unknown
        if not amount:
            continue
        products = [r["product"] for r in g if r.get("product")]
        merchants = list(dict.fromkeys(r["merchant"] for r in g if r.get("merchant")))
        first = min(g, key=lambda r: r["date"])
        out.append({"date": first["date"], "no_year": first.get("no_year", False), "amount": -amount if cancel else amount,
                    "cancel": cancel, "unsure": unsure,
                    "product": (f"{products[0]} 외 {len(products) - 1}건" if len(products) > 1 else products[0] if products else "")[:60],
                    "merchant": (f"{merchants[0]} 외 {len(merchants) - 1}곳" if len(merchants) > 1 else merchants[0] if merchants else "")[:60],
                    "order_no": g[0].get("order_no", ""),
                    "app": next((r["app"] for r in g if r.get("app")), "")})
    return out


# ── 바깥에서 부르는 것 ──
def read_orders(source: str | Path | None = None, config_dir: str | None = None, *, text: str | None = None,
                year: int | None = None, name: str = "") -> OrderList:
    """주문내역 → [{date 'YYYY-MM-DD', amount 정수(취소 · 환불은 음수), cancel, unsure, product, merchant, order_no, app, no_year}].

    source: 파일(.xlsx · .xls · .csv · .pdf · 그림) 경로 — 파일로만 본다. text: 붙여넣은 글(따로 넘긴다 — 글이 우연히 파일 경로 모양이어도
    파일을 열지 않는다). year: 해가 없는 날짜('11.25')에 붙일 해(맞출 때는 카드 결제일에 가까운 해로 다시 본다).
    name: 원래 파일 이름(임시 파일로 읽을 때 — 앱 이름을 알아본다). 못 읽으면 OrdersError."""
    spec = _spec(config_dir)
    out = OrderList()
    if text is not None:
        body = str(text or "")
        out.how = "글"
        out.extend(group_orders(_text_orders(body.splitlines(), spec, year, config_dir)))
        hint = _detect(body, spec)
    else:
        if source is None or not Path(source).is_file():
            raise OrdersError("주문내역 파일을 찾지 못했습니다 — 다시 넣어 주세요.")
        file = Path(source)
        label = name or file.name
        ext = file.suffix.lower()
        hint = _detect(Path(label).stem, spec)
        if ext in {".heic", ".heif"}:
            raise OrdersError("아이폰 사진(HEIC)은 읽지 못합니다 — 화면을 캡처해 PNG · JPG 로 넣어 주세요.")
        if ext not in FILE_EXT:
            raise OrdersError("주문내역 엑셀(.xlsx · .xls) · .csv · PDF · 화면 캡처(PNG · JPG)를 넣어 주세요.")
        if ext in TABLE_EXT:
            out.how = "CSV" if ext == ".csv" else "엑셀"   # CSV 를 '(엑셀)'이라 했다(네 번째 써 보기 낮음)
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
            hint = hint or _detect("\n".join(lines), spec)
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

    같은 금액(부호까지 — 환불 건은 취소 · 환불 주문과) · 앱이 같거나(설정의 앱 이름으로 정확히) 모르는 것 가운데 같은 날이 먼저, 없으면 max_days 안.
    주문 쪽에서도 카드 쪽에서도 **하나뿐**일 때만 잇는다(같은 날 · 같은 금액이 둘이면 고르기로). 이은 건은 빼고 다시 본다 —
    확실히 이은 것만 빼므로 짐작이 되지 않는다. 카드 결제 한 건에는 주문 하나.
    잇지 않고 '고를 것'으로 두는 주문: unsure(group_orders) · 앱을 모르는데 수임처의 간편결제가 여러 앱. 앱을 모르고 결제가 한 앱뿐이면
    잇되 app_unknown(화면이 미리 체크하지 않는다).
    → {matched: [{order, item, app_unknown}], ambiguous: [{order, candidates, why}], unmatched: [order], missing: [item],
       unmatched_apps: [앱 이름(설정 이름, 모르면 '')] — unmatched 와 같은 차례, other_app: [날짜 · 금액이 맞는 결제가 다른 앱이라 잇지 않았나],
       card_apps: 간편결제 건의 앱 이름들(모르는 것은 빼고),
       unmatched_why: [{why, days}] — unmatched 와 같은 차례. why: 'other_app'(날짜 · 금액이 맞는 결제가 다른 앱) · 'taken'(맞는 결제가
       다른 주문과 이어짐) · 'far'(같은 금액 결제가 있지만 날짜가 max_days 넘게 — days 는 가장 가까운 날수) · 'none'(같은 금액 결제가 없음)}.
       '같은 금액의 결제가 없습니다'라고만 했다 — 날짜가 멀거나 다른 주문이 가져간 것이었다(아홉 번째 써 보기 반박 검토 뒤 중간).
    why: 'several'(후보가 여럿) · 'app'(앱을 모름) · 'unsure'(금액 · 취소를 확실히 모름)."""
    spec = _spec(config_dir)
    if max_days is None:
        max_days = int(((spec.get("match") or {}).get("max_days")) or 2)
    sites = [_canon(it.get("site", ""), spec) for it in items]
    multi = len(set(sites)) > 1                         # 모르는 결제수단('')도 다른 앱 하나로 센다
    cand: dict[int, list[tuple[int, int]]] = {}
    unknown: dict[int, set[int]] = {}                   # 주문 i 의 후보 가운데 앱을 모르는 짝
    hold: dict[int, str] = {}
    apps: list[str] = []
    other: set[int] = set()                             # 날짜 · 금액은 맞는데 앱만 달라 잇지 않은 주문 — 화면이 까닭을 바로 말하게
    far: dict[int, int] = {}                            # 같은 금액 · 같은 앱인데 날짜가 먼 결제 — 가장 가까운 날수
    for i, o in enumerate(orders):
        amount = int(o.get("amount") or 0)
        app = _canon(o.get("app", ""), spec)
        apps.append(app)
        found, blind = [], set()
        for j, it in enumerate(items):
            if amount == 0 or int(it.get("amount") or 0) != amount:
                continue
            if app and sites[j] and app != sites[j]:
                gap = _gap(o, it.get("date", ""))
                if gap is not None and gap <= max_days:
                    other.add(i)
                continue                                # 다른 앱(쿠팡 주문 ↔ 쿠팡이츠 결제)
            gap = _gap(o, it.get("date", ""))
            if gap is not None and gap > max_days:
                far[i] = min(gap, far.get(i, gap))
            if gap is not None and gap <= max_days:
                found.append((0 if gap == 0 else 1, j))   # 같은 날 / 며칠 안 — 며칠 안끼리는 가깝고 먼 것을 가리지 않는다
                if not app or not sites[j]:
                    blind.add(j)
        cand[i], unknown[i] = found, blind
        if o.get("unsure"):
            hold[i] = "unsure"
        elif not app and multi:
            hold[i] = "app"
    matched: dict[int, int] = {}
    taken: set[int] = set()
    changed = True
    while changed:
        changed = False
        for i in range(len(orders)):
            if i in matched or i in hold:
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
    out: dict = {"matched": [], "ambiguous": [], "unmatched": [], "missing": [], "unmatched_apps": [], "other_app": [],
                 "unmatched_why": [], "card_apps": sorted({x for x in sites if x})}
    near: set[int] = set()
    for i, o in enumerate(orders):
        if i in matched:
            out["matched"].append({"order": o, "item": items[matched[i]], "app_unknown": matched[i] in unknown[i]})
            continue
        live = sorted(((t, j) for t, j in cand[i] if j not in taken), key=lambda x: (x[0], str(items[x[1]].get("date"))))
        if live:
            near.update(j for _, j in live)
            out["ambiguous"].append({"order": o, "candidates": [items[j] for _, j in live], "why": hold.get(i, "several")})
        else:
            out["unmatched"].append(o)
            out["unmatched_apps"].append(apps[i])
            out["other_app"].append(i in other)
            why = "taken" if cand[i] else "other_app" if i in other else "far" if i in far else "none"
            out["unmatched_why"].append({"why": why, **({"days": far[i]} if why == "far" else {})})
    out["missing"] = [it for j, it in enumerate(items) if j not in taken and j not in near]
    out["max_days"] = max_days
    return out
