"""대행사 조회 — 파일로 한꺼번에. 위하고 신용카드 다운로드본이나 카드사 이용내역 엑셀을 넣으면
그 안의 결제대행사 건(조회기가 있는 곳)을 모두 조회하고, 결과를 엑셀로 남긴다.

- 위하고 다운로드본: 연도 · 일자 · 거래처 · 합계 칸(kafa/io_wehago/reader.py).
- 카드사 이용내역: 헤더 문구는 config/lookup/statements.yaml(날짜 · 금액 · 가맹점 · 카드). 카드 칸에 뒤 4자리가
  있으면 그 카드부터 넣어 본다.
파일과 결과 엑셀은 kafa 폴더의 5_대행사조회/ 에만 둔다(이 PC 밖으로 나가지 않는다).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path

FOLDER = "5_대행사조회"


class PgFileError(ValueError):
    """화면에 그대로 보여 줄 말."""


@dataclass
class FileRow:
    row: int
    date: str           # YYYY-MM-DD
    amount: int
    vendor: str
    card_hint: str = ""
    approval: str = ""      # 카드사 이용내역의 승인번호(위하고 파일엔 없다)
    pay: str = ""           # 신용 · 체크(위하고 파일의 대변 — 미지급 · 보통예금)


def _int(v) -> int:
    try:
        return int(Decimal(str(v).replace(",", "").strip() or "0"))
    except (InvalidOperation, ValueError):
        return 0


def read_rows(path: Path, *, config_dir: str | None = None) -> tuple[list[FileRow], str]:
    """파일 → (줄들, 어떤 파일로 읽었나). 둘 다 아니면 PgFileError."""
    from kafa.io_wehago.reader import InputFormatError, read_download_xlsx
    from kafa.lookup.pg_auto import _norm_date, pay_kind
    from kafa.lookup.statements import read_statement
    path = Path(path)
    if path.suffix.lower() in (".xlsx", ".xls"):
        try:
            rows = read_download_xlsx(path)
            return [FileRow(row=i + 1, date=_norm_date(f"{r.연도}-{r.일자}"), amount=_int(r.합계),
                            vendor=r.거래처 or "", pay=pay_kind(r.대변계정)) for i, r in enumerate(rows)], "위하고 신용카드 파일"
        except InputFormatError:
            pass
        except Exception as e:  # noqa: BLE001 — 깨진 엑셀
            raise PgFileError(f"파일을 읽지 못했습니다({type(e).__name__}).") from e
    try:
        rows = read_statement(path, config_dir=config_dir)
    except ValueError as e:
        raise PgFileError("위하고 신용카드 파일도, 카드사 이용내역도 아닌 것 같습니다 — 날짜 · 금액 · 가맹점 칸이 "
                          "있는 엑셀을 넣어 주세요.") from e
    out = []
    for i, r in enumerate(rows):
        digits = re.sub(r"[^0-9]", "", r.카드 or "")
        out.append(FileRow(row=i + 1, date=r.날짜, amount=_int(r.금액), vendor=r.가맹점 or "",
                           card_hint=digits[-4:] if len(digits) >= 4 else "",
                           approval=re.sub(r"[^0-9A-Za-z]", "", r.승인번호 or "")))
    return out, "카드사 이용내역"


def targets_from_rows(rows: list[FileRow], name: str, *, client: str = "",
                      config_dir: str | None = None) -> list:
    """조회기가 있는 대행사 건 — 금액 큰 순(환불 · 0원은 뺀다). 금액 하한은 두지 않는다(넣은 파일 전부).
    승인번호가 꼭 필요한 곳(KCP · 웰컴)은 승인번호가 있는 줄(카드사 이용내역)만."""
    return _split(rows, name, client=client, config_dir=config_dir)[0]


def no_approval(rows: list[FileRow], *, config_dir: str | None = None) -> dict[str, int]:
    """승인번호가 없어 뺀 건 {대행사: 건수} — 위하고 파일로 넣으면 KCP · 웰컴 건은 여기로 간다."""
    return _split(rows, "", config_dir=config_dir)[1]


def app_orders(rows: list[FileRow], *, config_dir: str | None = None) -> dict[str, int]:
    """카드번호로 조회할 수 없는 간편결제 건 {앱 이름: 건수} — '파일로 한꺼번에'가 '조회할 건 0건'만 말했다(아홉 번째 써 보기 낮음)."""
    from kafa.lookup.ask import display_name
    out: dict[str, int] = {}
    for r, site in app_order_rows(rows, config_dir=config_dir):
        k = display_name(site, config_dir=config_dir)
        out[k] = out.get(k, 0) + 1
    return out


def app_order_rows(rows: list[FileRow], *, config_dir: str | None = None) -> list[tuple[FileRow, str]]:
    """간편결제 결제 건 [(줄, 창구)] — 같은 달 같은 금액 환불로 취소된 결제는 뺀다(확인 요청과 같은 기준: lookup/ask.collect_rows —
    같은 창구 · 같은 금액 · 같은 달 · 환불보다 앞선 가장 가까운 결제와 하나씩 짝). 물어봐야 살 게 없다(반박 검토 뒤 낮음)."""
    from kafa.lookup.stage2 import APP_ORDER, route_for
    got: list[tuple[FileRow, str]] = []
    for r in rows:
        route, site = route_for(r.vendor, config_dir=config_dir)
        if route == APP_ORDER and r.amount != 0:
            got.append((r, str(site.get("창구", ""))))
    paired: set[int] = set()
    for i, (n, site) in enumerate(got):
        if n.amount >= 0:
            continue
        cand = [j for j, (p, s2) in enumerate(got) if j not in paired and p.amount == -n.amount and s2 == site
                and str(p.date)[:7] == str(n.date)[:7] and str(p.date) <= str(n.date)]
        if cand:
            j = max(cand, key=lambda x: str(got[x][0].date))
            paired.update((i, j))
    return [(r, site) for i, (r, site) in enumerate(got) if r.amount > 0 and i not in paired]


def _split(rows, name, *, client="", config_dir=None):
    from kafa.lookup.pg_auto import DRIVERS, Target
    from kafa.lookup.stage2 import PG_PAGE, route_for
    out, skipped = [], {}
    for r in rows:
        route, site = route_for(r.vendor, config_dir=config_dir)
        if route != PG_PAGE or not site.get("driver") or r.amount <= 0 or len(r.date) != 10:
            continue
        driver = DRIVERS.get(str(site["driver"]))
        if driver is not None and driver.needs_approval and not r.approval:
            skipped[site["창구"]] = skipped.get(site["창구"], 0) + 1
            continue
        out.append(Target(key=f"{FILE_KEY}{name}#{r.row}", file=name, row=r.row, client=client, date=r.date,
                          amount=r.amount, vendor=r.vendor, site=site["창구"], driver=str(site["driver"]),
                          auto=bool(site.get("자동")), card_hint=r.card_hint, approval=r.approval, pay=r.pay))
    out.sort(key=lambda t: -t.amount)
    return out, skipped


FILE_KEY = "파일:"


def link_file_results(sheet_rows: list[dict], results: dict, *, config_dir: str | None = None) -> dict:
    """파일로 한꺼번에 찾은 결과를 전표 검토의 같은 건에 잇는다 → {전표 검토 행 키: 결과(+ from = 파일 결과 키)}.

    같은 건 = 같은 날짜 · 같은 금액 · 같은 대행사 창구(카드 내역의 이름과 위하고 거래처 이름은 표기가 달라도 창구로 맞춘다) ·
    같은 수임처(파일을 조회할 때 수임처를 골랐으면). 그런 건이 **딱 하나**일 때만 잇는다 — 둘 이상이면 어느 건인지 모르니 두지 않는다
    (실측: 수임처 + 날짜 + 금액 유일 99.7%, domain_notes). 올리지 않기로 한 건은 뺀다."""
    from kafa.lookup.pg_auto import FOUND, _amount, _norm_date
    from kafa.lookup.stage2 import PG_PAGE, route_for
    found = [(k, r) for k, r in results.items() if str(k).startswith(FILE_KEY) and r.get("status") == FOUND]
    if not found:
        return {}
    by_day: dict[tuple, list[dict]] = {}
    for row in sheet_rows:
        if row.get("exclude"):
            continue
        route, site = route_for(row.get("vendor", ""), config_dir=config_dir)
        if route != PG_PAGE:
            continue
        by_day.setdefault((_norm_date(row.get("date")), abs(_amount(row.get("total"))), site.get("창구", "")), []).append(row)
    out: dict[str, dict] = {}
    taken: set[str] = set()
    for k, rec in found:
        cands = by_day.get((str(rec.get("date") or ""), abs(int(rec.get("amount") or 0)), str(rec.get("site") or "")), [])
        if rec.get("client"):
            cands = [c for c in cands if c.get("client") == rec["client"]]
        if len(cands) != 1 or cands[0]["key"] in taken:
            continue
        taken.add(cands[0]["key"])
        out[cands[0]["key"]] = {**rec, "from": k}
    return out


def sheet_candidates(items: list[tuple], sheet_rows: list[dict], *, config_dir: str | None = None) -> dict[str, list[dict]]:
    """파일의 줄 → 전표 검토에서 같은 날짜 · 금액 · 창구인 건 모두(수임처 가리지 않고) — 수임처를 고르지 않고 넣은 파일이
    어느 수임처 것인지 짐작할 때만(actions._file_client_guess). 맞는 건이 없는 줄은 빠진다."""
    from kafa.lookup.pg_auto import _amount, _norm_date
    from kafa.lookup.stage2 import PG_PAGE, route_for
    by_day: dict[tuple, list[dict]] = {}
    for row in sheet_rows:
        if row.get("exclude"):
            continue
        route, site = route_for(row.get("vendor", ""), config_dir=config_dir)
        if route != PG_PAGE:
            continue
        by_day.setdefault((_norm_date(row.get("date")), abs(_amount(row.get("total"))), site.get("창구", "")), []).append(row)
    out: dict[str, list[dict]] = {}
    for key, date, amount, site in items:
        cands = by_day.get((str(date or ""), abs(int(amount or 0)), str(site or "")), [])
        if cands:
            out[key] = cands
    return out


def match_sheet(items: list[tuple], sheet_rows: list[dict], *, client: str = "",
                config_dir: str | None = None) -> dict[str, str]:
    """파일의 줄 → 전표 검토의 같은 건 {파일 줄 열쇠: 전표 검토 행 키}. items = [(열쇠, 결제일, 금액, 대행사 창구)].
    link_file_results 와 같은 기준(같은 날짜 · 금액 · 창구 · 수임처, 딱 하나일 때만) — 전표 검토에서 이미 찾은 가게 ·
    적어 둔 승인번호를 '파일로 한꺼번에'가 잇게(다섯 번째 써 보기 낮음)."""
    from kafa.lookup.pg_auto import _amount, _norm_date
    from kafa.lookup.stage2 import PG_PAGE, route_for
    by_day: dict[tuple, list[dict]] = {}
    for row in sheet_rows:
        if row.get("exclude") or (client and row.get("client") != client):
            continue
        route, site = route_for(row.get("vendor", ""), config_dir=config_dir)
        if route != PG_PAGE:
            continue
        by_day.setdefault((_norm_date(row.get("date")), abs(_amount(row.get("total"))), site.get("창구", "")), []).append(row)
    out: dict[str, str] = {}
    taken: set[str] = set()
    for key, date, amount, site in items:
        cands = by_day.get((str(date or ""), abs(int(amount or 0)), str(site or "")), [])
        if len(cands) != 1 or cands[0]["key"] in taken:
            continue
        taken.add(cands[0]["key"])
        out[key] = cands[0]["key"]
    return out


def fill_approvals(rows: list[FileRow], sheet_rows: list[dict], approvals: dict[str, str], *, client: str = "",
                   config_dir: str | None = None) -> int:
    """승인번호가 빈 파일 줄에 전표 검토의 같은 건에 적어 둔 승인번호를 넣는다(KCP · 웰컴 건이 '승인번호가 없어 뺀 건'이 되지 않게). 넣은 수."""
    from kafa.lookup.stage2 import PG_PAGE, route_for
    items = []
    for r in rows:
        if r.approval:
            continue
        route, site = route_for(r.vendor, config_dir=config_dir)
        if route == PG_PAGE:
            items.append((r.row, r.date, r.amount, site.get("창구", "")))
    hit = match_sheet(items, sheet_rows, client=client, config_dir=config_dir)
    n = 0
    for r in rows:
        k = hit.get(r.row)
        if k and approvals.get(k):
            r.approval = approvals[k]
            n += 1
    return n


def _as_date(v):
    """'2026-11-24' → date(엑셀 날짜 칸). 모양이 다르면 그대로."""
    from datetime import date
    try:
        return date.fromisoformat(str(v)[:10]) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(v)[:10]) else v
    except ValueError:
        return v


def result_path(base: Path, name: str) -> Path:
    return Path(base) / FOLDER / f"{Path(name).stem}_조회결과.xlsx"


def _card_for(t, cards_masked: dict) -> str:
    """조회 전 줄의 '카드' 칸 — 그 수임처에 등록한 카드가 하나면 그 카드, 여럿이면 카드 내역의 끝자리와 맞는 카드(가린 번호만).
    모르면 빈칸(여덟 번째 써 보기 낮음: 카드 1장을 등록했는데 칸이 비었다)."""
    have = list(cards_masked.get(str(getattr(t, "client", "") or ""), []) or [])
    if len(have) == 1:
        return have[0]
    hint = "".join(ch for ch in str(getattr(t, "card_hint", "") or "") if ch.isdigit())[-4:]
    hits = [m for m in have if hint and m.replace("-", "").endswith(hint)]
    return hits[0] if len(hits) == 1 else ""


def write_results(base: Path, name: str, targets: list, results: dict, live: dict | None = None,
                  cards_masked: dict | None = None) -> Path:
    """조회 결과 엑셀 — 원래 줄 · 결제일 · 대행사 · 금액 · 상태 · 찾은 가게 · 상품 · 사업자번호 · 카드(가림).
    cards_masked: {수임처: [가린 카드번호]} — 아직 조회하지 않은 줄에도 쓸 카드를 적는다."""
    import openpyxl
    from openpyxl.styles import Font, PatternFill

    from kafa.lookup.cards import mask_any
    live = live or {}
    try:                                         # 대행사 이름은 화면과 같은 모양(표시) — '케이지이니시스' 대신 'KG이니시스'(네 번째 써 보기 중간)
        from kafa.config_loader import load_pg_sites
        sites = (((load_pg_sites() or {}).get("routes") or {}).get("pg_page") or {}).get("sites") or {}
        shown = {str(k): str((v or {}).get("표시") or k) for k, v in sites.items()}
    except Exception:  # noqa: BLE001 — 설정을 못 읽으면 저장된 이름 그대로
        shown = {}
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "대행사 조회"
    head = ["원래 줄", "결제일", "카드 내역의 이름", "대행사", "금액", "상태", "찾은 가게", "상품", "사업자번호",
            "카드", "승인번호", "비고"]   # 승인번호 — 화면에는 보이는데 엑셀에서 빠졌다(KCP · KSNET 조회에 필요, 일곱 번째 써 보기 낮음)
    ws.append(head)
    for c in ws[1]:
        c.font = Font(bold=True)
        c.fill = PatternFill("solid", fgColor="E1EFEC")
    for t in sorted(targets, key=lambda x: x.row):
        rec = dict(results.get(t.key) or {})
        if rec and (rec.get("date") != t.date or rec.get("amount") != t.amount):
            rec = {}
        rec.update({k: v for k, v in (live.get(t.key) or {}).items() if v and k != "skeleton"})
        ws.append([t.row, _as_date(t.date), t.vendor, shown.get(t.site, t.site), t.amount, rec.get("status") or "대기",
                   rec.get("merchant", ""), rec.get("product", ""), rec.get("bizno", ""),
                   mask_any(rec.get("card", "") or _card_for(t, cards_masked or {})), str(getattr(t, "approval", "") or ""), rec.get("note", "")])
        ws.cell(ws.max_row, 5).number_format = "#,##0"
        if not isinstance(ws.cell(ws.max_row, 2).value, str):
            ws.cell(ws.max_row, 2).number_format = "yyyy-mm-dd"   # 날짜 칸으로(여섯 번째 써 보기 낮음: 글자였다)
    for col, w in zip("ABCDEFGHIJKL", (8, 11, 24, 14, 11, 10, 24, 28, 14, 21, 12, 40)):
        ws.column_dimensions[col].width = w
    ws.freeze_panes = "A2"
    out = result_path(base, name)
    out.parent.mkdir(parents=True, exist_ok=True)
    try:
        wb.save(out)
    except PermissionError as e:
        raise PgFileError("결과 엑셀이 열려 있습니다. 닫은 뒤 다시 눌러 주세요.") from e
    return out
