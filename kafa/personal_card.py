"""대표자 개인카드 — 홈택스에 안 뜨는 카드의 이용내역을 위하고 다운로드본 모양으로 바꿔 받은자료에 넣는다.

담당자는 대표가 개인 카드로 쓴 것을 카드사 엑셀 · PDF 로 받아 손으로 바꿔 넣었다(2026-12-13 통화, docs/domain_notes.md).
여기서는 이용내역(엑셀 · CSV · 글자가 들어 있는 PDF)을 읽어(kafa/lookup/statements.py 의 칸 별칭 그대로) 위하고 '신용카드'
다운로드본과 같은 칸의 엑셀로 만들어 1_받은자료/<수임처>/ 에 둔다 — 그다음은 위하고 자료와 똑같이 처리하기 · 전표 검토 · 업로드본.
- 이용내역에는 세액이 없다 → 합계를 config `personal_card.vat_rate` 로 나눠 공급가액 · 세액을 넣고 유형은 카과로 둔다.
  전표 검토에 확인 표시가 붙어 담당자가 건마다 카과 · 일반 · 카면을 고른다(담당자 확인 — 2026-12-13 사용자).
- 관리 칸에 표시(`personal_card.marker`)를 적어 처리하기가 개인카드 건인 줄 안다(업로드본에는 나가지 않는 칸).
- 법인 대표 개인카드의 대변(상대계정)은 [보류] — 담당자 확인 전이라 비워 두고 확인 표시(`personal_card.credit_account`).
- 사진 · 스캔(글자 없는 PDF · 그림 파일)은 이 PC 의 글자 읽기(kafa/ocr.py — Windows 내장, 밖으로 안 보냄)로 읽는다.
  글자 읽기는 숫자를 틀릴 수 있어 관리 칸 표시를 따로(`personal_card.ocr.marker`) 두고 전표 검토에 '원본과 맞춰 보세요' 확인 표시.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from kafa.config_loader import load_rules
from kafa.lookup.statements import StatementRow, normalize_amount, read_statement
from kafa.ocr import IMAGE_EXT, OcrError

DOWNLOAD_HEAD = ["연도", "일자", "Code", "거래처", "구분", "품명", "공급가액", "세액", "비과세", "합계", "국세청", "업태",
                 "종목", "유형", "차변계정", "대변계정", "관리", "전표상태", "사업자등록번호"]
FILE_EXT = {".xlsx", ".xls", ".xlsm", ".csv", ".pdf"} | IMAGE_EXT


class PersonalCardError(ValueError):
    pass


def settings(config_dir: str | None = None) -> dict:
    return dict(load_rules(config_dir).get("personal_card") or {})


# ── PDF(글자가 들어 있는 명세서) ──
_YMD = re.compile(r"(?<!\d)(20\d{2})[./\-년\s]{1,2}(\d{1,2})[./\-월\s]{1,2}(\d{1,2})일?(?!\d)")
_YYMD = re.compile(r"(?<!\d)(\d{2})[./\-](\d{1,2})[./\-](\d{1,2})(?![\d,])")
_MD = re.compile(r"(?<!\d)(\d{1,2})[./\-](\d{1,2})(?![\d,./\-])")
_MONEY = re.compile(r"(?<![\d.])-?\d{1,3}(?:,\d{3})+(?![\d])|(?<![\d.,])-?\d{3,7}(?![\d,])")
_SKIP = ("합계", "소계", "총계", "이월", "결제하실", "청구금액", "납부", "포인트", "할인", "연회비", "이자", "수수료",
         "결제일", "결제금액", "출금", "조회기간", "이용기간")
_YEAR = re.compile(r"(?<!\d)(20\d{2})\s*(?:년\s*(?:(\d{1,2})\s*월)?|[./\-]\s*(\d{1,2})(?![\d./\-]))")
_LEAD = re.compile(r"\d{1,3}\.?|No\.?|취소|해외")          # 날짜 앞에 올 수 있는 것 — 순번 · 표시 하나
_TIME = re.compile(r"^\d{1,2}:\d{2}(?::\d{2})?\s*")


@dataclass
class ReadResult:
    rows: list
    how: str = "표"            # 표(엑셀 · CSV) · 글자(PDF 글자) · 글자 읽기(스캔 · 사진)
    engine: str = ""
    pages: int = 0

    @property
    def ocr(self) -> bool:
        return self.how == "글자 읽기"


def _pdf_lines(path: Path) -> list[str]:
    try:
        from pypdf import PdfReader
    except ImportError as e:                       # 설치가 덜 됐다
        raise PersonalCardError("PDF 를 읽는 부품(pypdf)이 없습니다. 프로그램을 업데이트한 뒤 다시 해 주세요.") from e
    try:
        reader = PdfReader(str(path))
        text = "\n".join((p.extract_text() or "") for p in reader.pages)
    except Exception as e:  # noqa: BLE001 — 깨진 · 암호 걸린 PDF
        raise PersonalCardError(f"{path.name}: PDF 를 열지 못했습니다(암호가 걸렸거나 깨진 파일).") from e
    return [" ".join(line.split()) for line in text.splitlines() if line.strip()]


def _date_at(line: str):
    """줄 맨 앞(또는 앞의 짧은 순번 · 표시 하나 뒤)의 날짜."""
    m = _YMD.match(line) or _YYMD.match(line) or _MD.match(line)
    if m:
        return m, line
    head, _, rest = line.partition(" ")
    if rest and _LEAD.fullmatch(head):
        m = _YMD.match(rest) or _YYMD.match(rest) or _MD.match(rest)
        if m:
            return m, rest
    return None, line


def parse_lines(lines: list[str], source: str) -> list[StatementRow]:
    """명세서 글자 줄 → 이용 건. 줄마다 '날짜 … 가맹점 … 금액'(카드사마다 모양이 달라 넓게)."""
    years = Counter(m.group(1) for line in lines for m in _YMD.finditer(line))
    bill_month = 0                                  # 머리에서 연도를 잡았을 때 그 달 — 그보다 늦은 달의 이용은 지난해(1월 명세서의 12월 이용)
    if not years:                                   # 날짜가 월 · 일뿐이면 머리의 '2026년 12월' · '2026.12' 에서
        heads = [(m.group(1), int(m.group(2) or m.group(3) or 0)) for line in lines for m in _YEAR.finditer(line)]
        years = Counter(y for y, _ in heads)
        if years:
            top = years.most_common(1)[0][0]
            bill_month = max((mo for y, mo in heads if y == top and 1 <= mo <= 12), default=0)
    year = years.most_common(1)[0][0] if years else ""
    out: list[StatementRow] = []
    for line in lines:
        if any(w in line for w in _SKIP):
            continue
        full = line
        m, line = _date_at(line)
        if not m:
            continue
        g = m.groups()
        if len(g) == 3:
            y = g[0] if len(g[0]) == 4 else ("20" + g[0])
            mo, d = g[1], g[2]
        else:
            if not year:
                continue
            y, mo, d = year, g[0], g[1]
            if bill_month and int(mo) > bill_month:
                y = str(int(year) - 1)
        try:
            if not (1 <= int(mo) <= 12 and 1 <= int(d) <= 31):
                continue
        except ValueError:
            continue
        rest = _TIME.sub("", line[m.end():].strip())
        money = list(_MONEY.finditer(rest))
        if not money:
            continue
        first = money[0]
        merchant = rest[:first.start()].strip(" -·|")
        if not merchant or re.fullmatch(r"[\d\s,.\-*]+", merchant):
            continue
        amount = normalize_amount(first.group(0))
        if amount == 0:
            continue
        if any(w in full for w in ("취소", "환불", "반품")) and amount > 0:
            amount = -amount
        out.append(StatementRow(날짜=f"{int(y):04d}-{int(mo):02d}-{int(d):02d}", 금액=amount, 가맹점=merchant[:60], 출처=source))
    return out


def read_pdf(path: str | Path) -> list[StatementRow]:
    """카드 명세서 PDF(글자가 들어 있는 것). 글자가 없으면(스캔) PersonalCardError — 글자 읽기는 read_card 가."""
    file = Path(path)
    lines = _pdf_lines(file)
    if not "".join(lines).strip():
        raise PersonalCardError(f"{file.name}: 글자가 없는 PDF(사진 · 스캔)입니다.")
    return parse_lines(lines, file.name)


def read_scan(path: str | Path, *, config_dir: str | None = None) -> ReadResult:
    """스캔 PDF · 사진 → 이 PC 의 글자 읽기(kafa/ocr.py) → 이용 건."""
    from kafa import ocr
    file = Path(path)
    try:
        res = ocr.read(file, config_dir=config_dir)
    except OcrError as e:
        raise PersonalCardError(str(e)) from e
    return ReadResult(rows=parse_lines(res.lines, file.name), how="글자 읽기", engine=res.engine, pages=res.pages)


def read_card(path: str | Path, *, config_dir: str | None = None) -> ReadResult:
    """카드사 이용내역(엑셀 · CSV · PDF · 사진) → 이용 건과 읽은 방법."""
    file = Path(path)
    ext = file.suffix.lower()
    if ext in {".heic", ".heif"}:
        raise PersonalCardError("아이폰 사진(HEIC)은 읽지 못합니다 — 사진을 JPG 로 보내거나 화면을 캡처해 넣어 주세요.")
    if ext not in FILE_EXT:
        raise PersonalCardError("카드사 이용내역 엑셀(.xlsx · .xls) · .csv · PDF · 사진(JPG · PNG)을 넣어 주세요.")
    if ext in IMAGE_EXT:
        res = read_scan(file, config_dir=config_dir)
    elif ext == ".pdf":
        lines = _pdf_lines(file)
        rows = parse_lines(lines, file.name) if "".join(lines).strip() else []
        if rows:
            res = ReadResult(rows=rows, how="글자")
        elif not "".join(lines).strip():            # 글자가 없는 PDF — 스캔본
            res = read_scan(file, config_dir=config_dir)
        else:                                       # 글자가 조금 있는 스캔본(스캐너 앱의 표시 · 쪽 번호) — 글자 읽기로 다시
            try:
                res = read_scan(file, config_dir=config_dir)
            except PersonalCardError as e:
                raise PersonalCardError(f"{file.name}: 이용 건을 하나도 찾지 못했습니다 — 날짜 · 가맹점 · 금액이 보이는 이용내역인지 "
                                        f"확인해 주세요. (스캔본이라 글자 읽기도 해 봤지만: {e})") from e
    else:
        try:
            res = ReadResult(rows=read_statement(file, config_dir=config_dir))
        except ValueError as e:
            raise PersonalCardError(str(e)) from e
    if not res.rows:
        hint = " 글자 읽기로 읽었는데 날짜 · 금액 줄을 찾지 못했습니다 — 더 밝고 반듯하게 찍은 사진이나 카드사 엑셀로 넣어 주세요." \
            if res.ocr else " 날짜 · 가맹점 · 금액이 보이는 이용내역인지 확인해 주세요."
        raise PersonalCardError(f"{file.name}: 이용 건을 하나도 찾지 못했습니다 —" + hint)
    return res


def read_card_file(path: str | Path, *, config_dir: str | None = None) -> list[StatementRow]:
    return read_card(path, config_dir=config_dir).rows


@dataclass
class Converted:
    path: Path
    rows: int = 0
    cancels: int = 0
    total: Decimal = Decimal(0)
    months: list = field(default_factory=list)


def split_vat(total: Decimal, rate: Decimal) -> tuple[Decimal, Decimal]:
    """합계 → (공급가액, 세액). 세율 rate(%)로 — 원 단위 반올림, 세액 = 합계 - 공급가액."""
    supply = (total * Decimal(100) / (Decimal(100) + rate)).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    return supply, total - supply


def markers(config_dir: str | None = None) -> tuple[str, str]:
    """(관리 칸 표시, 글자 읽기로 읽은 건의 표시)."""
    cfg = settings(config_dir)
    base = str(cfg.get("marker") or "대표자 개인카드")
    return base, str((cfg.get("ocr") or {}).get("marker") or f"{base}(글자 읽기)")


def is_generated(mark, config_dir: str | None = None) -> bool:
    """관리 칸이 개인카드 표시인가 — 세액을 kafa 가 합계에서 나눠 만든 건(이용내역에는 세액이 없다)."""
    return str(mark or "").strip() in markers(config_dir)


def no_vat_types(config_dir: str | None = None) -> set[str]:
    """세액이 없는 유형(config `personal_card.no_vat_types` — 카면). 개인카드 건을 이 유형으로 고르면 세액 0 · 공급가액 = 합계."""
    return {str(t).strip() for t in (settings(config_dir).get("no_vat_types") or ["카면"]) if str(t).strip()}


def amounts_for(total, service, type_label: str, config_dir: str | None = None) -> tuple[Decimal, Decimal]:
    """개인카드 건의 (공급가액, 세액) — 세액 없는 유형(카면)이면 (합계 - 비과세, 0), 아니면 처음 넣을 때처럼 합계를 세율로 나눈 값.
    세액이 없는 유형 → 세액 0 말고 다른 세금 규칙은 두지 않는다(docs/decisions.md 2026-12-26 여덟 번째 써 보기 — 높음)."""
    def dec(v) -> Decimal:
        try:
            return Decimal(str(v).replace(",", "").strip() or 0)
        except Exception:  # noqa: BLE001
            return Decimal(0)
    total, service = dec(total), dec(service)
    if str(type_label or "").strip() in no_vat_types(config_dir):
        return total - service, Decimal(0)
    supply, tax = split_vat(total - service, Decimal(str(settings(config_dir).get("vat_rate", 10))))
    return supply, tax


def settled_amounts(src, type_label: str, config_dir: str | None = None) -> tuple[Decimal, Decimal] | None:
    """개인카드 건(src.관리 표시 — 세액은 kafa 가 나눈 값)의 유형(type_label)에 맞는 (공급가액, 세액) — 받은 값과 다를 때만, 아니면 None.
    세액 없는 유형(카면)이면 (합계 - 비과세, 0), 다른 유형이면 합계를 세율로 나눈 값 — 전표 검토(desk.settle_sheet_amounts ·
    화면 저장)와 같은 셈(amounts_for). 받은 파일에 다른 값이 남아 있어도 업로드본은 전표 검토가 보이는 값으로(검토 뒤 고침)."""
    if src is None or not str(type_label or "").strip() or not is_generated(getattr(src, "관리", ""), config_dir):
        return None
    supply, tax = amounts_for(src.합계, getattr(src, "비과세", 0), str(type_label).strip(), config_dir)
    try:
        if Decimal(str(src.세액 or 0)) == tax and Decimal(str(src.공급가액 or 0)) == supply:
            return None
    except Exception:  # noqa: BLE001
        pass
    return supply, tax


def amounts_for_code(src, type_code, config_dir: str | None = None) -> tuple[Decimal, Decimal] | None:
    """settled_amounts 를 유형 코드로 — 처리하기 · 업로드본 만들기(cli.settle_generated_vat)와 업로드본 쓰기
    (io_wehago.writer.to_output_row)가 함께 쓴다. 모르는 코드면 None(받은 값 그대로)."""
    if type_code in (None, ""):
        return None
    codes = load_rules(config_dir).get("vat_type_codes") or {}
    label = next((str(k) for k, v in codes.items() if str(v) == str(type_code)), "")
    return settled_amounts(src, label, config_dir)


def convert(rows: list[StatementRow], dest: Path, *, config_dir: str | None = None, ocr: bool = False) -> Converted:
    """이용내역 → 위하고 다운로드본 모양 엑셀(받은자료에 둘 파일). ocr 이면 관리 칸에 글자 읽기 표시."""
    import openpyxl
    cfg = settings(config_dir)
    rate = Decimal(str(cfg.get("vat_rate", 10)))
    marker = markers(config_dir)[1 if ocr else 0]
    vtype = str(cfg.get("default_type") or "카과")
    credit = str(cfg.get("credit_account") or "")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(DOWNLOAD_HEAD + ["승인번호"])   # 위하고 양식 뒤에 한 칸 — 대행사(KCP · KSNET) 조회에 승인번호가 필요하다(처리하기가 이 PC 에만 남긴다)
    res = Converted(path=dest)
    months: set[str] = set()
    for r in sorted(rows, key=lambda x: (x.날짜, x.가맹점)):
        y, m, d = r.날짜.split("-")
        supply, tax = split_vat(r.금액, rate)
        ws.append([y, f"{m}-{d}", "", r.가맹점, "", "", int(supply), int(tax), 0, int(r.금액), "", "", "",
                   vtype, "", credit, marker, "미추천", r.사업자번호 or "", r.승인번호 or ""])
        res.rows += 1
        res.cancels += 1 if r.금액 < 0 else 0
        res.total += r.금액
        months.add(f"{y}-{m}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    wb.save(dest)
    res.months = sorted(months)
    return res
