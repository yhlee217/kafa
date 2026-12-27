"""업무 비서 '파일 넣기' 1단계 — 넣은 파일이 무엇인지 이 PC 에서 알아본다(AI 없음, 설계 docs/proposals/업무비서_파일넣기_설계.md).

이미 있는 읽기 기능을 엄격한 것부터 차례로 시도한다 — 알아본 종류 · 건수 · 달 · 수임처 단서와 '넣을 곳'(화면의 기존 넣기 기능)만 돌려준다.
파일 내용(거래처 · 번호)은 돌려주지 않는다 — 화면이 보이는 것은 종류 · 건수 · 달 · 수임처 이름(이 PC 의 수임처 목록)뿐이다.
"""
from __future__ import annotations

from pathlib import Path

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".heic", ".heif"}
TABLE_EXT = {".xlsx", ".xls", ".csv"}
FILE_EXT = TABLE_EXT | IMAGE_EXT | {".pdf", ".json"}

# 넣을 곳 — 화면이 같은 이름의 기존 넣기 기능을 부른다. client: 수임처를 골라야 하는지
TARGETS = {
    "upload": {"label": "자료 넣기", "client": True},
    "compare_after": {"label": "대조표 '고친 뒤' 파일로", "client": True},
    "personal_card": {"label": "개인카드 넣기", "client": True},
    "pg_file": {"label": "대행사 조회 › 파일로 한꺼번에", "client": False},
    "pg_answers": {"label": "채운 요청서 파일 넣기", "client": False},
    "survey": {"label": "수임처 조사표 가져오기", "client": False},
    "basics": {"label": "위하고 기초정보 가져오기", "client": True},
}


def _target(tid: str, primary: bool = False) -> dict:
    return {"id": tid, **TARGETS[tid], "primary": primary}


def _months(rows, month_of) -> dict[str, int]:
    out: dict[str, int] = {}
    for r in rows:
        m = month_of(r)
        if m:
            out[m] = out.get(m, 0) + 1
    return dict(sorted(out.items()))


def _client_in(text: str, clients) -> str:
    """글(파일 이름 · 요청서 제목) 안의 수임처 이름 — 이름 앞뒤에 다른 글자(한글 · 영문)가 붙어 있으면 아니다('대성정밀'은 '대성'이 아님,
    '가나상사_11월' · '가나상사11월'은 가나상사). 다른 수임처 이름의 일부면 긴 쪽만. 서로 다른 둘이 맞으면 모른다(''). 검토 후속."""
    import re
    text = str(text or "")
    hit = []
    for c in clients:
        if c and re.search(r"(?<![가-힣A-Za-z])" + re.escape(c) + r"(?![가-힣A-Za-z])", text):
            hit.append(c)
    hit = [c for c in hit if not any(c != o and c in o for o in hit)]
    return hit[0] if len(hit) == 1 else ""


def _peek(path: Path, n: int = 12) -> list[list[str]]:
    """첫 시트의 앞 줄들만(가볍게) — 머리줄로 종류를 가를 때. 못 읽으면 []."""
    suffix = path.suffix.lower()
    try:
        if suffix == ".xlsx":
            from openpyxl import load_workbook
            wb = load_workbook(path, read_only=True, data_only=True)
            try:
                ws = wb[wb.sheetnames[0]]
                rows = [list(r) for r in ws.iter_rows(max_row=n, values_only=True)]
            finally:
                wb.close()
        elif suffix == ".xls":
            import xlrd
            sh = xlrd.open_workbook(str(path), on_demand=True).sheet_by_index(0)
            rows = [sh.row_values(i) for i in range(min(n, sh.nrows))]
        elif suffix == ".csv":
            from kafa.lookup.statements import _rows_of
            rows = _rows_of(path)[:n]
        else:
            return []
    except Exception:  # noqa: BLE001
        return []
    return [[str(c).strip() if c is not None else "" for c in r] for r in rows]


def _has_head(rows, names, need: int) -> bool:
    names = set(names)
    return any(len(names & set(r)) >= need for r in rows)


BASICS_MAX_BYTES = 5 * 1024 * 1024        # 위하고 기초정보 내려받기는 작다 — 큰 표는 시트마다 다 읽지 않는다(느려지지 않게, 검토 후속)


def _wehago_card(path: Path, clients, head) -> dict | None:
    from kafa.io_wehago.schema import INPUT_COLUMNS
    if path.suffix.lower() != ".xlsx" or not _has_head(head[:1], INPUT_COLUMNS, 5):   # 머리줄이 맞을 때만 다 읽는다
        return None
    from kafa.io_wehago.month_split import month_of
    from kafa.io_wehago.reader import read_download_xlsx
    try:
        rows = read_download_xlsx(path)
    except Exception:  # noqa: BLE001 — 위하고 다운로드본이 아니다
        return None
    if not rows:
        return None
    months = _months(rows, month_of)
    targets = [_target("upload", True)]
    if len(months) == 1:
        targets.append(_target("compare_after"))
    return {"kind": "wehago_card", "label": "위하고 '신용카드' 다운로드본", "rows": len(rows), "months": months,
            "lines": [f"{len(rows)}건"], "targets": targets}


def _answers(path: Path, clients, head) -> dict | None:
    if path.suffix.lower() not in (".xlsx", ".xls") or not _has_head(head, ("결제일", "실제 구입처"), 2):
        return None
    from kafa.lookup.ask import read_answers
    try:
        who, got = read_answers(path)
    except Exception:  # noqa: BLE001
        return None
    return {"kind": "pg_answers", "label": "자료요청서 답(수임처가 채워 보낸 것)", "rows": len(got),
            "lines": [f"채운 답 {len(got)}건"], "client_hint": _client_in(who, clients) or str(who or ""),
            "targets": [_target("pg_answers", True)]}


def _survey(path: Path, clients) -> dict | None:
    if path.suffix.lower() not in (".xlsx", ".xls"):
        return None
    from kafa.clients import COLUMNS, parse_template
    head = (_peek(path, 1) or [[]])[0]
    if head[:3] != COLUMNS[:3]:                           # 조사표는 머리줄로만 — 아무 엑셀이나 조사표로 보지 않게
        return None
    try:
        got = parse_template(path)
    except Exception:  # noqa: BLE001
        return None
    return {"kind": "survey", "label": "수임처 속성 조사표", "rows": len(got), "lines": [f"수임처 {len(got)}곳"],
            "targets": [_target("survey", True)]}


def _statement(path: Path, clients, config_dir, head) -> dict | None:
    suffix = path.suffix.lower()
    if suffix not in TABLE_EXT:
        return None
    try:
        from kafa.lookup.statements import find_header, read_statement
        if find_header(head, config_dir)[0] < 0:           # 앞 줄에 날짜 · 금액 칸이 없으면 다 읽지 않는다
            return None
        rows = read_statement(path, config_dir=config_dir)
    except Exception:  # noqa: BLE001
        return None
    return _statement_of(rows, suffix)


def _pdf(path: Path) -> dict | None:
    """PDF — 글자가 있는 카드 명세서면 이용내역, 글자가 없으면(스캔) 사진처럼, 글자는 있는데 명세서가 아니면 모름(검토 후속)."""
    from kafa.personal_card import PersonalCardError, read_pdf
    try:
        rows = read_pdf(path)
    except PersonalCardError:
        return _scan("PDF(스캔)")
    except Exception:  # noqa: BLE001
        return None
    return _statement_of(rows, ".pdf") if rows else None


def _scan(label: str, heic: bool = False) -> dict:
    if heic:
        return {"kind": "scan", "label": label, "lines": [], "targets": [],
                "guide": "아이폰 사진(HEIC)은 읽지 못합니다 — 사진 앱에서 JPG 로 보내거나 화면을 캡처해 넣어 주세요."}
    return {"kind": "scan", "label": label, "lines": [], "targets": [_target("personal_card")],
            "guide": "카드 이용내역 사진이면 개인카드로 넣을 수 있습니다. 다른 사진은 글자로 읽어 질문에 붙일 수 있습니다(누를 때만)."}


def _statement_of(rows, suffix: str) -> dict | None:
    if not rows:
        return None
    months = _months(rows, lambda r: str(r.날짜 or "")[:7])
    cancels = sum(1 for r in rows if r.금액 < 0)
    targets = [_target("personal_card")]
    if suffix in TABLE_EXT:
        targets.append(_target("pg_file"))
    # 개인카드 넣기 · 대행사 조회 둘 다 될 수 있다 — 매번 묻는다(사용자 2026-12-17 기본안): 먼저 고른 것 없이 둘 다 보인다
    return {"kind": "statement", "label": "카드사 이용내역", "rows": len(rows), "months": months,
            "lines": [f"{len(rows)}건" + (f"(취소 {cancels}건)" if cancels else "")], "targets": targets,
            "ask": "개인카드(대표자 카드 — 홈택스에 안 뜸)로 넣을지, 대행사 건의 실제 가게를 찾는 데 쓸지 골라 주세요."}


def _sheet_heads(path: Path, n: int = 12) -> list[tuple[str, list[list[str]]]]:
    """시트마다 앞 줄들만(가볍게)."""
    suffix = path.suffix.lower()
    out = []
    try:
        if suffix == ".xlsx":
            from openpyxl import load_workbook
            wb = load_workbook(path, read_only=True, data_only=True)
            try:
                for name in wb.sheetnames:
                    out.append((name, [list(r) for r in wb[name].iter_rows(max_row=n, values_only=True)]))
            finally:
                wb.close()
        elif suffix == ".xls":
            import xlrd
            book = xlrd.open_workbook(str(path), on_demand=True)
            for i in range(book.nsheets):
                sh = book.sheet_by_index(i)
                out.append((sh.name, [sh.row_values(j) for j in range(min(n, sh.nrows))]))
        else:
            out.append((path.stem, _peek(path, n)))
    except Exception:  # noqa: BLE001
        return []
    return [(name, [[str(c).strip() if c is not None else "" for c in r] for r in rows]) for name, rows in out]


def _basics_like(path: Path, config_dir) -> bool:
    """시트 앞 줄만 보고 기초정보일 수 있는지 — 그때만 시트를 다 읽는다(큰 표가 느려지지 않게, 검토 후속)."""
    from kafa.client_basics import TABS, classify
    for name, rows in _sheet_heads(path):
        try:
            s = classify(path.name, name, rows, config_dir=config_dir)
        except Exception:  # noqa: BLE001
            continue
        if s.kind in ("회사", "계정과목") or (s.kind in TABS and s.header >= 0
                                               and any(k in s.cols for k in ("bizno", "card_no", "account_no", "bank"))):
            return True
    return False


def _basics(path: Path, clients, config_dir) -> dict | None:
    if path.suffix.lower() not in TABLE_EXT or path.stat().st_size > BASICS_MAX_BYTES or not _basics_like(path, config_dir):
        return None
    from kafa.client_basics import TABS, classify, read_sheets
    from kafa.lookup.statements import find_header
    try:
        sheets = read_sheets(path)
    except Exception:  # noqa: BLE001
        return None
    kinds = []
    for name, rows in sheets:
        try:
            s = classify(path.name, name, rows, config_dir=config_dir)
            dated = find_header(rows, config_dir)[0] >= 0      # 날짜 · 금액 칸이 있는 표는 거래 내역이지 기초정보가 아니다
        except Exception:  # noqa: BLE001
            continue
        # 값 모양만으로는 기초정보로 보지 않는다 — 칸 이름으로 사업자번호 · 카드번호 · 계좌 칸을 찾았을 때만(회사등록 · 계정과목은 그대로).
        # 다시 저장한 위하고 신용카드 파일 · 연도 없는 이용내역이 거래처 · 카드로 들어가지 않게(검토 후속)
        keyed = s.header >= 0 and any(k in s.cols for k in ("bizno", "card_no", "account_no", "bank"))
        if s.kind in ("회사", "계정과목") or (s.kind in TABS and keyed and not dated):
            kinds.append(s.kind)
    if not kinds:
        return None
    names = {"일반": "거래처등록 일반", "금융": "거래처등록 금융", "카드": "거래처등록 카드", "회사": "회사등록", "계정과목": "계정과목"}
    return {"kind": "basics", "label": "위하고 기초정보", "lines": [" · ".join(dict.fromkeys(names.get(k, k) for k in kinds))],
            "targets": [_target("basics", True)]}


def _wehago_clients(path: Path) -> dict | None:
    if path.suffix.lower() != ".json":
        return None
    from kafa.screen.wehago_clients import parse
    try:
        items = parse(path.read_bytes())["records"]
    except Exception:  # noqa: BLE001 — 위하고에서 내려받은 수임처 파일이 아니다
        return None
    return {"kind": "wehago_clients", "label": "위하고 수임처관리 내보내기", "rows": len(items), "lines": [f"{len(items)}곳"],
            "targets": [], "guide": "관리 › 수임처 › '위하고 수임처 목록 가져오기'로 넣어 주세요(무엇이 바뀌는지 먼저 보여 줍니다)."}


def _kafa_own(path: Path, head) -> dict | None:
    """kafa 가 만든 파일(업로드본 · 전표 검토) — 이용내역 읽기가 거래일자 · 합계 칸을 보고 받아들이기 전에 먼저 가른다(검토 후속)."""
    from kafa.desk import COLUMNS as SHEET_COLUMNS
    from kafa.io_wehago.schema import OUTPUT_HEADERS
    if head and head[0][:len(OUTPUT_HEADERS)] == OUTPUT_HEADERS:
        return {"kind": "upload_xls", "label": "kafa 가 만든 업로드본", "targets": [],
                "guide": "위하고 '신용카드 매입 엑셀 업로드'에 올리는 파일입니다 — 올리기는 위하고에서 직접 합니다."}
    from kafa.io_wehago.schema import INPUT_COLUMNS
    own = [c for c in SHEET_COLUMNS if c not in INPUT_COLUMNS]   # 위하고 다운로드본과 같은 칸(공급가액 · 세액 …)은 빼고 센다
    if _has_head(head[:1], ("확정 계정", "파일", "행", "추천 계정"), 4) or _has_head(head[:1], own, 6):
        return {"kind": "kafa_sheet", "label": "kafa 전표 검토 엑셀", "targets": [],
                "guide": "kafa 가 만든 전표 검토 파일입니다 — 고치기는 '전표 검토' 화면에서 합니다(다시 넣지 않습니다)."}
    return None


def _wehago_like(head) -> dict | None:
    """위하고 신용카드 칸이 보이는데 읽지 못한 파일(다시 저장한 .xls · 칸이 빠짐 · 위에 제목 줄) — 다른 곳에 넣지 않고 다시 받게."""
    from kafa.io_wehago.schema import INPUT_COLUMNS
    if not _has_head(head, INPUT_COLUMNS, 5):
        return None
    return {"kind": "wehago_card_bad", "label": "위하고 '신용카드' 파일로 보이지만 읽지 못함", "targets": [],
            "guide": "위하고 신용카드 화면에서 엑셀(.xlsx)로 다시 받아, 고치지 않은 그대로 넣어 주세요."}


def detect(path: str | Path, *, clients=(), config_dir: str | None = None) -> dict:
    """파일 → {kind, label, rows, months, lines, client_hint, targets[{id, label, client, primary}], ask, guide}.
    사진 · 스캔은 kind 'scan'(화면이 글자 읽기로 — 개인카드 넣기도 함께 제안). 모르면 kind 'unknown'."""
    path = Path(path)
    suffix = path.suffix.lower()
    clients = [str(c) for c in clients or [] if c]
    got = None
    if suffix in IMAGE_EXT:
        got = _scan("사진 · 스캔", heic=suffix in (".heic", ".heif"))
    elif suffix == ".pdf":
        got = _pdf(path)
    elif suffix == ".json":
        got = _wehago_clients(path)
    else:
        head = _peek(path)
        for step in (lambda: _wehago_card(path, clients, head), lambda: _kafa_own(path, head), lambda: _wehago_like(head),
                     lambda: _answers(path, clients, head), lambda: _survey(path, clients),
                     lambda: _statement(path, clients, config_dir, head), lambda: _basics(path, clients, config_dir)):
            got = step()
            if got:
                break
    if got is None:
        got = {"kind": "unknown", "label": "알아보지 못한 파일", "lines": [], "targets": [],
               "guide": "kafa 가 아는 자료(위하고 신용카드 · 카드사 이용내역 · 자료요청서 답 · 조사표 · 위하고 기초정보)가 아닙니다."}
    got.setdefault("rows", 0)
    got.setdefault("months", {})
    got.setdefault("client_hint", "")
    if not got["client_hint"]:
        got["client_hint"] = _client_in(path.stem, clients)
    elif got["client_hint"] not in clients:
        got["client_hint"] = _client_in(got["client_hint"], clients)
    return got
