"""수임처에게 보낼 자료요청서 — 앱 주문내역은 본인만 볼 수 있다.

쿠팡·네이버페이·카카오페이 건은 실판매자와 품목이 **그 앱의 주문내역**에 남는다.
데이터 질은 제일 좋은데 수임처 대표 개인 계정이라 세무대리인이 볼 수 없다.
그래서 조회하는 대신 **물어본다** — 날짜·금액을 적어 주고 채워 달라고 한다.

승인번호가 필요 없다. 본인은 자기 주문목록에서 날짜·금액으로 바로 찾는다.
그래서 1단계(카드사 이용내역)를 기다릴 것 없이 지금 바로 보낼 수 있다.

**수임처마다 파일을 따로 낸다.** 한 파일에 여러 수임처를 담으면 남의 거래내역이
보인다 — 이건 편의 문제가 아니라 지켜야 할 선이다.
"""
from __future__ import annotations

import csv
import re
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

from kafa.config_loader import load_pg_sites
from kafa.lookup.merge import FOUND
from kafa.lookup.statements import normalize_amount
from kafa.lookup.stage2 import APP_ORDER, PG_PAGE, route_for

_UNSAFE = re.compile(r'[\\/:*?"<>|]+')


@dataclass
class Ask:
    """수임처에게 물어볼 한 건."""
    거래일자: str = ""
    금액: Decimal = Decimal(0)
    창구: str = ""
    안내: str = ""
    대행사: str = ""
    이름: str = ""          # 수임처에게 보일 이름(네이버파이낸셜 → 네이버페이) — pg_sites.yaml app_order 이름
    열쇠: str = ""          # 전표 검토의 거래열쇠(해시 — 원문 없음). 요청서 숨은 칸에 넣어 되받을 때 그 건에 잇는다(아홉 번째 써 보기 중간)

    @property
    def 구분(self) -> str:
        return "환불" if self.금액 < 0 else "결제"


@dataclass
class ClientAsk:
    """수임처 한 곳에 보낼 요청서."""
    번호: str = ""
    수임처: str = ""
    항목: list[Ask] = field(default_factory=list)
    파일: Path | None = None

    @property
    def 건수(self) -> int:
        return len(self.항목)

    @property
    def 금액합(self) -> Decimal:
        return sum((abs(a.금액) for a in self.항목), Decimal(0))

    @property
    def 기간(self) -> str:
        days = sorted(a.거래일자 for a in self.항목 if a.거래일자)
        return f"{days[0]} ~ {days[-1]}" if days else ""


def _safe(name: str) -> str:
    return _UNSAFE.sub("_", (name or "수임처").strip()) or "수임처"


def display_name(창구: str, *, config_dir: str | None = None) -> str:
    """창구 → 수임처에게 보일 이름(앱 이름). 표에 없으면 그대로. 보일 이름을 넣어도 그대로 돌려준다(되받은 답 맞추기)."""
    names = ((load_pg_sites(config_dir) or {}).get("routes", {}).get(APP_ORDER, {}).get("이름") or {})
    return str(names.get(창구) or 창구 or "")


def collect(source_csv: str | Path, *, config_dir: str | None = None) -> list[ClientAsk]:
    """의뢰 목록(또는 1단계 결과)에서 '수임처에게 물어야 하는 건'만 모은다."""
    with Path(source_csv).open(encoding="utf-8-sig", newline="") as fh:
        return collect_rows(list(csv.DictReader(fh)), config_dir=config_dir)


def collect_rows(rows, *, config_dir: str | None = None) -> list[ClientAsk]:
    """행들(client_id · 번호 · 수임처 · 거래일자 · 합계 · 대행사/거래처 · 결과)에서 '수임처에게 물어야 하는 건'만 모은다.
    프로그램 대행사 조회 화면은 지금 전표 검토의 행을 이 모양으로 넘긴다(screen/actions.pg_requests)."""
    spec = (load_pg_sites(config_dir) or {}).get("routes", {}).get(APP_ORDER, {})
    안내표 = spec.get("안내") or {}

    골라낸: list[tuple[str, str, str, Ask]] = []
    for row in rows:
        if row.get("결과") == FOUND:
            continue                      # 1단계에서 이미 풀린 건은 묻지 않는다
        대행사 = row.get("대행사") or row.get("거래처") or ""
        경로, site = route_for(대행사, config_dir=config_dir)
        if 경로 != APP_ORDER:
            continue
        창구 = site.get("창구", "")
        key = row.get("client_id") or row.get("수임처") or row.get("번호") or ""
        골라낸.append((key, row.get("번호", ""), row.get("수임처", ""), Ask(
            거래일자=row.get("거래일자", ""),
            금액=normalize_amount(row.get("합계", "")),
            창구=창구, 안내=str(안내표.get(창구, "")), 대행사=대행사,
            이름=display_name(창구, config_dir=config_dir), 열쇠=str(row.get("열쇠") or ""))))

    # 결제와 취소가 짝을 이뤄 순액이 0인 건은 묻지 않는다 — 물어봐야 살 게 없다. 같은 달 안이면 날짜가 달라도(며칠 뒤 반품) 짝으로
    # 본다(전체 써 보기: 11-03 결제 · 11-15 환불을 둘 다 물었다). 하나씩만 짝짓는다(같은 금액 두 번 결제 · 한 번 환불이면 하나는 남는다).
    상쇄_번호: set[int] = set()
    for i, (k, _, _, a) in enumerate(골라낸):
        if a.금액 >= 0:
            continue
        cand = [j for j, (k2, _, _, b) in enumerate(골라낸)
                if j not in 상쇄_번호 and b.금액 > 0 and k2 == k and b.대행사 == a.대행사 and b.금액 == -a.금액
                and str(b.거래일자)[:7] == str(a.거래일자)[:7] and str(b.거래일자) <= str(a.거래일자)]
        if cand:                                       # 가장 가까운 앞 결제와 짝(검토 후속 — 먼저 나온 것과 짝지으면 엉뚱한 건을 물었다)
            j = max(cand, key=lambda x: str(골라낸[x][3].거래일자))
            상쇄_번호.update((i, j))

    per: dict[str, ClientAsk] = {}
    for n, (key, 번호, 수임처, a) in enumerate(골라낸):
        if a.금액 == 0 or n in 상쇄_번호:
            continue
        entry = per.get(key)
        if entry is None:
            entry = per[key] = ClientAsk(번호=번호, 수임처=수임처)
        entry.항목.append(a)

    out = sorted(per.values(), key=lambda c: -c.건수)
    for c in out:
        # 앱마다 한 번 묶고 그 안에서 날짜 순 — 묶음 차례는 그 앱의 첫 결제일(화면의 보낼 글과 같은 차례 · 여섯 번째 써 보기 낮음)
        first: dict[str, str] = {}
        for a in c.항목:
            first[a.창구] = min(first.get(a.창구, str(a.거래일자)), str(a.거래일자))
        c.항목.sort(key=lambda a: (first[a.창구], a.창구, str(a.거래일자)))
    return out


TITLE_TAIL = " — 카드 결제 내역 확인 요청"      # 요청서 첫 줄 '<수임처> — …' — 되받을 때 수임처를 여기서 읽는다
KEY_HEAD = "kafa 열쇠"     # 요청서의 숨은 칸 — 전표 검토 거래열쇠(해시). 되받을 때 같은 날 같은 금액 건을 가른다(아홉 번째 써 보기 중간)


def _as_date(text):
    """'2026-11-05' → date(엑셀 날짜 칸). 못 읽으면 글 그대로."""
    from datetime import date as _d
    try:
        y, m, d = str(text or "")[:10].split("-")
        return _d(int(y), int(m), int(d))
    except (ValueError, TypeError):
        return text


def read_answers(path: str | Path, blanks: list | None = None) -> tuple[str, list[dict]]:
    """수임처가 채워 보낸 자료요청서 → (수임처, [{date, amount, site, merchant, product}]).

    우리가 보낸 양식(_write_xlsx)을 그대로 읽는다 — 첫 줄 제목의 수임처, '결제일 … 실제 구입처 · 무엇을 구입' 머리줄 아래 줄들.
    두 칸이 다 빈 줄(아직 안 채운 건)은 뺀다 — blanks 를 주면 그 줄을 {date, amount, site} 로 담는다(화면이 '답이 빈 1건은 그대로'라고
    알리게 — 열한 번째 써 보기 낮음). 양식이 아니면 ValueError."""
    from kafa.lookup.statements import normalize_date
    rows = _sheet_rows(Path(path))
    first = str((rows[0][0] if rows and rows[0] else "") or "")
    client = first.split(TITLE_TAIL)[0].strip() if TITLE_TAIL in first else ""
    head = next((i for i, r in enumerate(rows)
                 if "결제일" in [str(c or "").strip() for c in r] and "실제 구입처" in [str(c or "").strip() for c in r]), None)
    if head is None:
        raise ValueError("자료요청서 양식이 아닙니다('결제일 … 실제 구입처 · 무엇을 구입' 머리줄이 없음)")
    col = {str(c or "").strip(): i for i, c in enumerate(rows[head])}

    def cell(r, name):
        i = col.get(name)
        return r[i] if i is not None and i < len(r) else None

    out = []
    for r in rows[head + 1:]:
        merchant = str(cell(r, "실제 구입처") or "").strip()
        product = str(cell(r, "무엇을 구입") or "").strip()
        date = normalize_date(cell(r, "결제일"))
        if not (merchant or product) or not date:
            if date and blanks is not None:
                blanks.append({"date": date, "amount": int(normalize_amount(cell(r, "금액"))), "site": str(cell(r, "결제수단") or "").strip()})
            continue
        tx = str(cell(r, KEY_HEAD) or "").strip()
        out.append({"date": date, "amount": int(normalize_amount(cell(r, "금액"))),
                    "site": str(cell(r, "결제수단") or "").strip(), "merchant": merchant[:60], "product": product[:60],
                    **({"tx": tx[:80]} if tx else {})})
    return client, out


def _sheet_rows(path: Path) -> list[list]:
    """요청서 첫 시트('자료요청')의 줄들 — .xlsx 는 openpyxl, 옛 엑셀로 다시 저장해 보낸 .xls 는 xlrd(날짜 칸은 날짜로)."""
    if path.suffix.lower() == ".xls":
        import xlrd
        wb = xlrd.open_workbook(str(path))
        names = wb.sheet_names()
        ws = wb.sheet_by_name("자료요청") if "자료요청" in names else wb.sheet_by_index(0)
        out = []
        for r in range(ws.nrows):
            row = []
            for c in range(ws.ncols):
                cell = ws.cell(r, c)
                if cell.ctype == xlrd.XL_CELL_DATE:
                    row.append(xlrd.xldate_as_datetime(cell.value, wb.datemode))
                elif cell.ctype == xlrd.XL_CELL_NUMBER and float(cell.value).is_integer():
                    row.append(int(cell.value))
                else:
                    row.append(cell.value)
            out.append(row)
        return out
    from openpyxl import load_workbook
    wb = load_workbook(path, data_only=True, read_only=True)
    ws = wb["자료요청"] if "자료요청" in wb.sheetnames else wb.active
    rows = [list(r) for r in ws.iter_rows(values_only=True)]
    wb.close()
    return rows


_DATE_PATS = (re.compile(r"(?<!\d)(\d{4})\s*[-./년]\s*(\d{1,2})\s*[-./월]\s*(\d{1,2})\s*일?"),
              re.compile(r"(?<!\d)(\d{1,2})\s*월\s*(\d{1,2})\s*일"),
              re.compile(r"(?<![\d,.:])(\d{1,2})[-./](\d{1,2})(?![\d:]|[.,]\d)"))   # 11/25 · 11.25 — 붙여 쓴 것만(목록 번호 '1. 11/25' 를 날짜로 읽지 않게)
_LEAD = re.compile(r"^(?:\d{1,2}[.)]\s+|\[[^\]]*\]\s*|\([^)]*\)\s*)+")      # 목록 번호 · 카톡 [이름] [오후 2:30]
_DROP = re.compile(r"^(?:환불|취소|결제|구매|주문)\s*(?:[-:：]\s*|\s+)")
_AMOUNT = re.compile(r"(?<![\d,])(\d{1,3}(?:,\d{3})+|\d{3,})(?![\d,])\s*원?")
_SEP = re.compile(r"\s*[,·|]\s*|\s+[-/]\s+")          # 빗금은 띄어 쓴 것만('3/4인치'는 나누지 않는다)
_WHO = re.compile(r"^[^\d\s:：]{0,6}님\s*[:：]\s*")   # 대화 글의 앞 '사장님: ' — 말한 사람(아홉 번째 써 보기 낮음). '다이소: …'는 가게일 수 있어 '…님'만
# '가짜떡집에서 떡 샀어요' — 산 곳 · 산 것으로 나눈다(쉼표 없이 쓴 말)
_BOUGHT = re.compile(r"^(?P<m>.+?)에서\s*(?P<p>.*?)\s*(?:(?:을|를)\s*)?(?:(?:샀|구입했|구매했|주문했|시켰)(?:어요|습니다|음|어|다|요)?)?[\s.!~]*$")


def parse_reply(text: str, items: list[dict]) -> tuple[list[dict], list[str]]:
    """문자 · 카톡으로 받은 답('11/25 55,000원 — 다이소, 사무용품')을 물어본 건에 잇는다.

    items = [{date: 'YYYY-MM-DD', amount: 정수(환불은 음수), ...}]. 줄마다 날짜(월 · 일)와 금액(부호 없이)이 같은 건이
    **딱 하나**일 때만 잇는다. 남은 글을 쉼표 · 가운뎃점 · 빗금으로 나눠 앞은 산 곳, 뒤는 산 것.
    → ([{**item, merchant, product, line}], 잇지 못한 줄)."""
    got, miss, used = [], [], set()
    for raw in str(text or "").splitlines():
        line = raw.strip().lstrip("-·*•▶■ ").strip()
        if not line:
            continue
        md = None
        rest = _WHO.sub("", _LEAD.sub("", line))
        for pat in _DATE_PATS:
            m = pat.search(rest)
            if m:
                g = m.groups()
                md = (int(g[-2]), int(g[-1]))
                rest = rest[:m.start()] + " " + rest[m.end():]
                break
        am = _AMOUNT.search(rest)
        amount = int(am.group(1).replace(",", "")) if am else None
        if am:
            rest = rest[:am.start()] + " " + rest[am.end():]
        if md is None or amount is None:
            miss.append(line)
            continue
        cands = [i for i, it in enumerate(items) if i not in used and abs(int(it.get("amount") or 0)) == amount
                 and str(it.get("date") or "")[5:10] == f"{md[0]:02d}-{md[1]:02d}"]
        if len(cands) != 1:
            miss.append(line)
            continue
        rest = re.sub(r"\s+", " ", rest).strip()
        rest = re.sub(r"^[\s,·/|:：—–\-=>→]+|[\s.。]+$", "", rest)
        rest = re.sub(r"^(?:은|는|이|가)\s+", "", rest)
        rest = _DROP.sub("", rest)
        parts = [p.strip(" :：—–-") for p in _SEP.split(rest, maxsplit=1) if p.strip(" :：—–-")]
        bought = _BOUGHT.match(parts[0]) if len(parts) == 1 else None
        if bought and bought.group("m").strip():
            parts = [bought.group("m").strip(), *([bought.group("p").strip()] if bought.group("p").strip() else [])]
        if not parts:
            miss.append(line)
            continue
        used.add(cands[0])
        got.append({**items[cands[0]], "merchant": parts[0][:60], "product": (parts[1] if len(parts) > 1 else "")[:60], "line": line})
    return got, miss


def _answer_index(sheet_rows: list[dict], config_dir: str | None = None) -> dict:
    """수임처 · 날짜 · 금액 · 결제수단 → 간편결제 건들."""
    from kafa.lookup.statements import normalize_date
    by: dict[tuple, list[dict]] = {}
    for row in sheet_rows:
        if row.get("exclude"):
            continue
        경로, site = route_for(row.get("vendor", ""), config_dir=config_dir)
        if 경로 not in (APP_ORDER, PG_PAGE):
            continue
        key = (row.get("client", ""), normalize_date(row.get("date")), int(normalize_amount(row.get("total", ""))),
               display_name(site.get("창구", ""), config_dir=config_dir))
        by.setdefault(key, []).append(dict(row, _pg=경로 == PG_PAGE))
    return by


def _answer_cands(by: dict, a: dict, config_dir: str | None = None) -> list[dict]:
    return by.get((a.get("client", ""), a.get("date", ""), int(a.get("amount") or 0),
                   display_name(a.get("site", ""), config_dir=config_dir)), [])


def link_answers(sheet_rows: list[dict], answers: list[dict], *, config_dir: str | None = None) -> dict:
    """받은 답을 전표 검토의 같은 건에 잇는다 → {전표 검토 행 키: 답}. 같은 수임처 · 날짜 · 금액(환불은 음수) · 결제수단(창구)인
    간편결제 건이 **딱 하나**일 때만(둘 이상이면 어느 건인지 몰라 두지 않는다). 올리지 않기로 한 건은 뺀다.
    요청서 숨은 칸의 거래열쇠(tx)가 있는 답은 날짜 · 금액 · 결제수단이 같은 건 가운데 그 열쇠의 건에 — 같은 날 같은 금액이
    둘이어도 잇는다(아홉 번째 써 보기 중간). 금액을 고쳐 적은 답은 열쇠가 있어도 잇지 않는다.
    열쇠의 건이 지금 없으면(올리지 않기로 했거나 업로드본으로 간 건) 날짜 · 금액이 같은 다른 건에 잇지 않는다 — gone_answers(반박 검토)."""
    by = _answer_index(sheet_rows, config_dir)
    out: dict[str, dict] = {}
    for a in answers:                     # 뒤의(새) 답이 앞의 답을 이긴다 — 쌓인 순서가 받은 순서
        cands = _answer_cands(by, a, config_dir)
        hit = [c for c in cands if not c["_pg"] and a.get("tx") and str(c.get("tx") or "") == str(a["tx"])] if not a.get("key") else []
        if hit:
            out[hit[0]["key"]] = a
            continue
        if _tx_gone(cands, a):
            continue
        mine = [c for c in cands if a.get("key") and c["key"] == a["key"]]   # 화면에서 그 건에 적은 답
        if mine:
            out[mine[0]["key"]] = a
        elif not a.get("key"):
            apps = [c for c in cands if not c["_pg"]]   # 결제대행사 건(직접 찾아 적은 가게)은 그 건에 적은 답만 — 날짜 · 금액만으로 잇지 않는다
            if len(apps) == 1:
                out[apps[0]["key"]] = a
    return out


def _tx_gone(cands: list[dict], a: dict) -> bool:
    """요청서 숨은 열쇠가 있는 답인데 날짜 · 금액 · 결제수단이 같은 건 가운데 그 열쇠의 건이 없다 — 그 거래는 지금 전표 검토에 없다.
    전표 검토 건에 열쇠가 하나도 없으면(예전 전표 검토 · 처리 전 미리 붙이기) 알 수 없으니 아니라고 본다."""
    if a.get("key") or not a.get("tx"):
        return False
    apps = [c for c in cands if not c["_pg"]]
    return any(c.get("tx") for c in apps) and not any(str(c.get("tx") or "") == str(a["tx"]) for c in apps)


def gone_answers(sheet_rows: list[dict], answers: list[dict], linked: dict, *, config_dir: str | None = None) -> list[dict]:
    """잇지 못한 답 가운데 요청서 숨은 열쇠의 건이 지금 전표 검토에 없는 것(올리지 않기로 했거나 업로드본으로 갔다) —
    날짜 · 금액이 같은 다른 건에 붙이지 않았다고 따로 알린다 [{date, amount, site, merchant, product}]."""
    by = _answer_index(sheet_rows, config_dir)
    used = {id(v) for v in linked.values()}
    return [{k: a.get(k) for k in ("date", "amount", "site", "merchant", "product")}
            for a in answers if id(a) not in used and _tx_gone(_answer_cands(by, a, config_dir), a)]


def ambiguous_answers(sheet_rows: list[dict], answers: list[dict], linked: dict, *, config_dir: str | None = None) -> list[dict]:
    """잇지 못한 답 가운데 같은 날 · 같은 금액 · 같은 결제수단 건이 둘 이상이라 어느 건인지 모르는 것 — 담당자가 골라 적게
    [{date, amount, site, merchant, product, count}]."""
    by = _answer_index(sheet_rows, config_dir)
    used = {id(v) for v in linked.values()}
    out = []
    for a in answers:
        if id(a) in used or a.get("key"):
            continue
        cands = _answer_cands(by, a, config_dir)
        apps = [c for c in cands if not c["_pg"]]
        if len(apps) > 1 and not _tx_gone(cands, a):
            out.append({k: a.get(k) for k in ("date", "amount", "site", "merchant", "product")} | {"count": len(apps)})
    return out


def answer_line(a: dict) -> str:
    """전표 검토 메모에 적을 한 줄."""
    head = "직접 찾음" if a.get("self") else "수임처 답"          # 결제대행사 조회 화면에서 직접 찾아 적은 가게 / 수임처가 답한 것
    return f"[{head} {a.get('site', '')}] " + " · ".join(p for p in (a.get("merchant"), a.get("product")) if p)


_WEEK = "월화수목금토일"


def _kr_day(text: str) -> str:
    """'2026-11-08' → '11월 8일(일)'. 모양이 다르면 그대로."""
    from datetime import date as _date
    try:
        d = _date.fromisoformat(str(text).strip()[:10])
    except ValueError:
        return str(text)
    return f"{d.month}월 {d.day}일({_WEEK[d.weekday()]})"


def _kr_period(text: str) -> str:
    """'2026-11-08 ~ 2026-11-20' → '11월 8일(일) ~ 11월 20일(금)', 같은 날이면 하루만."""
    a, _, b = str(text or "").partition(" ~ ")
    if not b or a.strip() == b.strip():
        return _kr_day(a)
    return f"{_kr_day(a)} ~ {_kr_day(b)}"


def _write_xlsx(client: ClientAsk, path: Path, office: str = "") -> None:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = "자료요청"

    제목 = ws.cell(row=1, column=1, value=f"{client.수임처}{TITLE_TAIL}")
    제목.font = Font(size=14, bold=True)
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=7)

    # 그 수임처 건에 있는 결제수단만 · 날짜는 '11월 8일(일)'(두 번째 써 보기 낮음 — 없는 '쿠팡'이 적히고 '2026-11-08 ~ 2026-11-08')
    창구들 = list(dict.fromkeys((a.이름 or a.창구) for a in client.항목 if (a.이름 or a.창구)))
    안내문 = [
        f"기간 {_kr_period(client.기간)} / {client.건수}건 / 합계 {int(client.금액합):,}원",
        "",
        "카드 사용 내역에 결제처가 " + (", ".join("'" + n + "'" for n in 창구들) + "처럼 결제 서비스 이름" if 창구들 else "결제 서비스 이름")
        + "으로만 표시되어,",
        "실제로 어디서 무엇을 사셨는지 저희가 알 수 없는 결제입니다.",
        ("각 앱의" if len({a.창구 for a in client.항목}) > 1 else f"{client.항목[0].이름 if client.항목 else ''} 앱의") + " 주문 · 결제 내역에서 아래 날짜 · 금액의 결제를 찾아 노란 칸 두 개만 채워 보내 주세요.",
        "금액이 큰 건부터 채우셔도 되고, 찾지 못한 건은 비워 두셔도 됩니다. 구분이 '환불'인 줄은 결제를 취소한 건입니다.",
    ] + ([f"보낸 곳: {office}"] if office else [])
    for i, line in enumerate(안내문, start=2):
        cell = ws.cell(row=i, column=1, value=line)
        if i == 2:
            cell.font = Font(bold=True)
        ws.merge_cells(start_row=i, start_column=1, end_row=i, end_column=7)

    head_row = len(안내문) + 3
    headers = ["결제일", "구분", "금액", "결제수단", "어디서 찾나",
               "실제 구입처", "무엇을 구입"]
    fill = PatternFill("solid", fgColor="E8EDF3")
    thin = Side(style="thin", color="B9C4D0")
    for col, name in enumerate(headers, start=1):
        c = ws.cell(row=head_row, column=col, value=name)
        c.font = Font(bold=True)
        c.fill = fill
        c.alignment = Alignment(horizontal="center")
        c.border = Border(bottom=thin, top=thin, left=thin, right=thin)

    답칸 = PatternFill("solid", fgColor="FFF9E6")
    for offset, item in enumerate(client.항목, start=1):
        r = head_row + offset
        일자 = ws.cell(row=r, column=1, value=_as_date(item.거래일자))
        if not isinstance(일자.value, str):                # 날짜 칸으로 두고 보이는 모양은 화면과 같게 '11월 5일(목)'(다섯 번째 써 보기 낮음)
            일자.number_format = 'm"월" d"일"(aaa)'
        구분 = ws.cell(row=r, column=2, value=item.구분)
        if item.구분 == "환불":
            구분.font = Font(color="B03A2E", bold=True)
        금액 = ws.cell(row=r, column=3, value=int(item.금액))
        금액.number_format = "#,##0;[Red]-#,##0"
        ws.cell(row=r, column=4, value=item.이름 or item.창구)
        ws.cell(row=r, column=5, value=item.안내)
        for col in (6, 7):
            blank = ws.cell(row=r, column=col, value="")
            blank.fill = 답칸
            blank.border = Border(left=thin, right=thin, bottom=thin)
        if item.열쇠:
            ws.cell(row=r, column=len(headers) + 1, value=item.열쇠)

    for col, width in enumerate([12, 7, 12, 16, 46, 26, 30], start=1):
        ws.column_dimensions[get_column_letter(col)].width = width
    if any(item.열쇠 for item in client.항목):           # 숨은 칸 — 사람이 볼 칸이 아니다
        ws.cell(row=head_row, column=len(headers) + 1, value=KEY_HEAD)
        ws.column_dimensions[get_column_letter(len(headers) + 1)].hidden = True
    ws.freeze_panes = ws.cell(row=head_row + 1, column=1)

    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)


def build_requests(source_csv: str | Path, out_dir: str | Path, *,
                   config_dir: str | None = None) -> list[ClientAsk]:
    """수임처마다 자료요청서 한 부씩 + 담당자용 발송 목록. 사무실 이름(이 PC 의 ~/.kafa/office.yaml)이 있으면 '보낸 곳'에."""
    from kafa.office import load_name
    office = load_name()
    clients = collect(source_csv, config_dir=config_dir)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    for i, c in enumerate(clients, start=1):
        번호 = (c.번호 or str(i)).strip() or str(i)
        name = f"자료요청_{번호.zfill(3)}_{_safe(c.수임처)}.xlsx"
        c.파일 = out / name
        _write_xlsx(c, c.파일, office)

    with (out / "발송목록.csv").open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["번호", "수임처", "건수", "금액합", "기간", "파일"])
        for c in clients:
            w.writerow([c.번호, c.수임처, c.건수, int(c.금액합), c.기간,
                        c.파일.name if c.파일 else ""])
    return clients
