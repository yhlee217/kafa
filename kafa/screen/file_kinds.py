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
    "pg_answers": {"label": "수임처 답 넣기", "client": False},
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
    """글(파일 이름 · 요청서 제목) 안의 수임처 이름 — 가장 긴 것. 없으면 ''."""
    text = str(text or "")
    hit = [c for c in clients if c and c in text]
    return max(hit, key=len) if hit else ""


def _wehago_card(path: Path, clients) -> dict | None:
    if path.suffix.lower() != ".xlsx":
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


def _answers(path: Path, clients) -> dict | None:
    if path.suffix.lower() not in (".xlsx", ".xls"):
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
    from kafa.clients import COLUMNS, _template_rows, parse_template
    try:
        rows = _template_rows(path)
        head = [str(c or "").strip() for c in (rows[0] if rows else [])]
        if head[:3] != COLUMNS[:3]:                       # 조사표는 머리줄로만 — 아무 엑셀이나 조사표로 보지 않게
            return None
        got = parse_template(path)
    except Exception:  # noqa: BLE001
        return None
    return {"kind": "survey", "label": "수임처 속성 조사표", "rows": len(got), "lines": [f"수임처 {len(got)}곳"],
            "targets": [_target("survey", True)]}


def _statement(path: Path, clients, config_dir) -> dict | None:
    suffix = path.suffix.lower()
    try:
        if suffix == ".pdf":
            from kafa.personal_card import read_pdf
            rows = read_pdf(path)
        elif suffix in TABLE_EXT:
            from kafa.lookup.statements import read_statement
            rows = read_statement(path, config_dir=config_dir)
        else:
            return None
    except Exception:  # noqa: BLE001
        return None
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


def _basics(path: Path, clients, config_dir) -> dict | None:
    if path.suffix.lower() not in TABLE_EXT:
        return None
    from kafa.client_basics import TABS, classify, read_sheets
    try:
        sheets = read_sheets(path)
    except Exception:  # noqa: BLE001
        return None
    kinds = []
    for name, rows in sheets:
        try:
            s = classify(path.name, name, rows, config_dir=config_dir)
        except Exception:  # noqa: BLE001
            continue
        if s.kind in TABS or s.kind in ("회사", "계정과목"):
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
            "targets": [], "guide": "관리 › 수임처 › '위하고에서 가져오기'에서 넣어 주세요(무엇이 바뀌는지 먼저 보여 줍니다)."}


def _upload_xls(path: Path) -> dict | None:
    if path.suffix.lower() != ".xls":
        return None
    from kafa.io_wehago.schema import OUTPUT_HEADERS
    try:
        import xlrd
        sh = xlrd.open_workbook(str(path)).sheet_by_index(0)
        head = [str(c).strip() for c in sh.row_values(0)] if sh.nrows else []
    except Exception:  # noqa: BLE001
        return None
    if head[:len(OUTPUT_HEADERS)] != OUTPUT_HEADERS:
        return None
    return {"kind": "upload_xls", "label": "kafa 가 만든 업로드본", "rows": max(sh.nrows - 1, 0), "lines": [f"{max(sh.nrows - 1, 0)}줄"],
            "targets": [], "guide": "위하고 '신용카드 매입 엑셀 업로드'에 올리는 파일입니다 — 올리기는 위하고에서 직접 합니다."}


def detect(path: str | Path, *, clients=(), config_dir: str | None = None) -> dict:
    """파일 → {kind, label, rows, months, lines, client_hint, targets[{id, label, client, primary}], ask, guide}.
    사진 · 스캔은 kind 'scan'(화면이 글자 읽기로 — 개인카드 넣기도 함께 제안). 모르면 kind 'unknown'."""
    path = Path(path)
    suffix = path.suffix.lower()
    clients = [str(c) for c in clients or [] if c]
    got = None
    if suffix in IMAGE_EXT:
        got = {"kind": "scan", "label": "사진 · 스캔", "lines": [], "targets": [_target("personal_card")]}
    else:
        for step in (lambda: _wehago_card(path, clients), lambda: _answers(path, clients), lambda: _survey(path, clients),
                     lambda: _statement(path, clients, config_dir), lambda: _basics(path, clients, config_dir),
                     lambda: _wehago_clients(path), lambda: _upload_xls(path)):
            got = step()
            if got:
                break
        if got is None and suffix == ".pdf":           # 글자가 없는 PDF(스캔) — 사진처럼
            got = {"kind": "scan", "label": "PDF(스캔)", "lines": [], "targets": [_target("personal_card")]}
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
