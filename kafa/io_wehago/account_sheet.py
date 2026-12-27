"""업로드 양식의 '계정과목(참고용)' 시트 → 계정명→코드 매핑 자동 생성.

실제 양식(2026-08 확보)은 분류별로 **(코드, 계정과목) 쌍이 가로로 반복**되는 구조다.

    [행 n-1]  자산 |      | 부채 |      | … | 제조 |      | 도급 |      | 판관비 |
    [행 n  ]  코드 | 계정과목 | 코드 | 계정과목 | … (반복)
    [행 n+1]  101  | 현   금  | 251  | 외상매입금 | …

분류가 원가구분이면 다운로드본 표기에 맞춰 접두 마커를 붙인다
(제조→(제) · 도급→(도) · 분양→(분) · 판관비→(판), 자산/부채/매출/영업외는 접두 없음).
담당자 확인(복리후생비 = 제조 511 / 도급 611 / 판관 811)과 일치함을 검증했다.

단순 구조(코드·계정과목 컬럼 1쌍)도 그대로 지원한다. 값을 추측하지 않고
**구조(헤더)** 만 보고 파싱하므로 양식이 바뀌어도 동작한다.
"""
from __future__ import annotations

import re
from pathlib import Path

from kafa.config_loader import load_account_codes

# 컬럼 헤더 탐지 키워드(공백 제거 후 부분일치)
_CODE_KEYS = ("계정코드", "코드")
_NAME_KEYS = ("계정과목", "계정명", "계정")

# 분류(시트 헤더) → 다운로드본 계정명 접두 마커. 원가구분만 마커를 갖는다.
_CATEGORY_MARKER = {"제조": "제", "도급": "도", "분양": "분", "판관비": "판"}

_WS = re.compile(r"\s+")


def _norm(v) -> str:
    """셀 값 → 공백 제거 문자열('현    금' → '현금')."""
    if v is None:
        return ""
    s = str(v).strip()
    return "" if s.lower() == "nan" else _WS.sub("", s)


UNUSED_MARKS = ("미사용", "N", "n", "아니오", "X", "x")     # 계정표 '사용' 칸에서 미사용으로 보는 글자('0' 은 넣지 않는다 — 아래 parse_chart)


def _to_code(v):
    try:
        return int(float(str(v).replace(",", "").strip()))
    except (ValueError, TypeError):
        return None


def _pick(columns, keywords, exclude=None):
    """keywords 우선순위 순으로 가장 구체적인 헤더를 먼저 매칭한다.

    예: '계정코드'를 일반 '코드'보다 먼저 골라, '관리코드' 같은 다른 코드 컬럼 오인을 줄인다.
    """
    norm = [(c, str(c).replace(" ", "")) for c in columns if c != exclude]
    for k in keywords:
        for c, cl in norm:
            if k in cl:
                return c
    return None


def _find_pair_header(raw) -> tuple[int, list[int]] | None:
    """(코드, 계정과목)이 가로로 반복되는 헤더 행을 찾는다 → (행 index, 코드열 목록)."""
    for i in range(min(len(raw), 30)):        # 상단 30행 안에서 탐색
        row = raw.iloc[i]
        cols = [j for j in range(len(row) - 1)
                if _norm(row.iloc[j]) in _CODE_KEYS
                and any(k in _norm(row.iloc[j + 1]) for k in _NAME_KEYS)]
        if cols:
            return i, cols
    return None


def _parse_pairs(raw, header_i: int, code_cols: list[int]) -> dict[str, int]:
    """분류별 (코드, 계정과목) 쌍 반복 구조를 파싱."""
    cat_row = raw.iloc[header_i - 1] if header_i > 0 else None
    mapping: dict[str, int] = {}
    for c in code_cols:
        category = _norm(cat_row.iloc[c]) if cat_row is not None else ""
        marker = _CATEGORY_MARKER.get(category, "")
        prefix = f"({marker})" if marker else ""
        for i in range(header_i + 1, len(raw)):
            row = raw.iloc[i]
            code = _to_code(row.iloc[c])
            name = _norm(row.iloc[c + 1])
            if code is None or not name:
                continue
            mapping[prefix + name] = code
    return mapping


def parse_account_sheet(path: str | Path, sheet_name: str = "계정과목") -> dict[str, int]:
    """양식 .xls/.xlsx 의 계정과목 시트를 읽어 {계정명: 코드} 생성.

    - 시트 선택: 이름에 '계정과목'(또는 sheet_name)이 포함된 시트, 없으면 첫 시트.
    - 분류별 (코드, 계정과목) 쌍이 반복되면 분류 접두((제)/(도)/(분)/(판))를 붙여 매핑.
    - 그런 헤더가 없으면 단순 구조(코드·계정과목 컬럼 1쌍)로 파싱.
    계정명/코드 컬럼을 못 찾으면 ValueError.
    """
    import pandas as pd

    with pd.ExcelFile(path) as xls:                  # 읽고 바로 닫는다(Windows 에서 열린 채면 임시 파일을 못 지운다)
        target = next((s for s in xls.sheet_names
                       if sheet_name in str(s) or "계정과목" in str(s)), None)
        if target is None:
            target = xls.sheet_names[0]
        # 1) 실제 양식: 헤더 위치를 모르므로 원본 그대로 읽어 구조를 찾는다.
        raw = xls.parse(target, dtype=object, header=None)
        df = xls.parse(target, dtype=object)             # 2) 단순 구조 폴백용(첫 행 = 헤더)
    found = _find_pair_header(raw)
    if found:
        header_i, code_cols = found
        mapping = _parse_pairs(raw, header_i, code_cols)
        if mapping:
            return mapping

    # 2) 단순 구조 폴백: 첫 행을 헤더로 보고 컬럼명으로 탐지.
    df.columns = [str(c).strip() for c in df.columns]
    code_col = _pick(df.columns, _CODE_KEYS)
    name_col = _pick(df.columns, _NAME_KEYS, exclude=code_col)
    if name_col is None or code_col is None:
        raise ValueError(
            f"계정과목 시트에서 계정명/코드 컬럼을 찾지 못함: {list(df.columns)}")

    mapping = {}
    for _, r in df.iterrows():
        name = _norm(r[name_col])
        code = _to_code(r[code_col])
        if not name or code is None:
            continue                      # 숫자 아닌 행(소계/구분선 등) 제외
        mapping[name] = code
    return mapping


def band_marker(code: int) -> str:
    """코드 대역 → 원가구분 접두 — 5xx 제조(제) · 6xx 도급(도) · 7xx 분양(분) · 8xx 판관비(판), 그 밖은 없음."""
    return {5: "(제)", 6: "(도)", 7: "(분)", 8: "(판)"}.get(int(code) // 100, "") if 500 <= int(code) < 900 else ""


def _with_marker(code: int, name: str) -> str:
    return name if name.startswith("(") else band_marker(code) + name


def parse_chart(path: str | Path) -> dict:
    """수임처 계정표 파일 → {"kind", "accounts": {코드: 이름}, "credit": [대변 쪽 코드]}.

    받는 것: (1) SmartA '계정과목 및 적요 추출'(코드 · 계정과목명 · 사용여부 · 차대구분 …, kind="smarta"),
    (2) 업로드 양식의 '계정과목(참고용)' 시트(분류별 (코드, 계정과목) 쌍 반복, kind="template"),
    (3) 코드 · 계정과목 열만 있는 표(kind="simple"). 구조(머리글)만 보고 읽는다.
    '회사설정계정과목'(비어 있는 칸) · 미사용 계정은 뺀다. 이름에 원가구분 접두가 없으면 코드 대역으로 붙인다.
    """
    import pandas as pd

    with pd.ExcelFile(path) as xls:                  # 읽고 바로 닫는다(Windows 임시 파일 지우기)
        target = next((s for s in xls.sheet_names if "계정과목" in str(s)), xls.sheet_names[0])
        raw = xls.parse(target, dtype=object, header=None)
    accounts: dict[int, str] = {}
    credit: list[int] = []

    found = _find_pair_header(raw)
    if found and len(found[1]) >= 2:          # 분류별 쌍이 가로로 반복될 때만 양식(한 쌍이면 아래 한 줄 머리글로)
        header_i, code_cols = found
        cat_row = raw.iloc[header_i - 1] if header_i > 0 else None
        for c in code_cols:
            marker = _CATEGORY_MARKER.get(_norm(cat_row.iloc[c]) if cat_row is not None else "", "")
            for i in range(header_i + 1, len(raw)):
                code, name = _to_code(raw.iloc[i].iloc[c]), _norm(raw.iloc[i].iloc[c + 1])
                if code is None or not name or "회사설정" in name:
                    continue
                accounts.setdefault(code, (f"({marker})" if marker else "") + name)
        if accounts:
            return {"kind": "template", "accounts": accounts, "credit": credit}

    # 한 줄 머리글(코드 · 계정과목명 · …) — 위쪽 30행 안에서 찾는다
    for i in range(min(len(raw), 30)):
        heads = [_norm(v) for v in raw.iloc[i]]
        code_col = next((j for j, h in enumerate(heads) if h in ("코드", "계정코드")), None)
        name_col = next((j for j, h in enumerate(heads) if h in ("계정과목명", "계정과목", "계정명")), None)
        if code_col is None or name_col is None:
            continue
        side_col = next((j for j, h in enumerate(heads) if "차대" in h), None)
        use_col = next((j for j, h in enumerate(heads) if "사용" in h), None)
        skipped = {"no_code": 0, "unused": 0, "same_code": 0}       # 뺀 줄 — 읽은 줄 수와 계정 수가 다를 때 까닭을 보이려고(값은 담지 않음)
        unused: list[dict] = []
        blank_n = 0
        blank: list[dict] = []                                  # 코드는 있는데 이름이 빈 · '회사설정계정과목' 자리(열 번째 써 보기 낮음: 말없이 빠졌다)
        # 미사용 표시는 글자로만('0' 은 아님) — 2026-12-20 실화면 진단: 위하고 계정과목 표의 '사용' 칸(yn_acisuse)이 839줄 모두 0 이라
        # '0 = 미사용'으로 빼면 계정이 거의 다 빠졌다(한 수임처 계정 10개만). 그래도 모든 줄이 미사용이면 그 칸은 믿지 않는다.
        if use_col is not None:
            vals = [_norm(raw.iloc[k].iloc[use_col]) for k in range(i + 1, len(raw)) if _to_code(raw.iloc[k].iloc[code_col]) is not None]
            if vals and all(v in UNUSED_MARKS for v in vals):
                use_col = None
        for k in range(i + 1, len(raw)):
            row = raw.iloc[k]
            code, name = _to_code(row.iloc[code_col]), _norm(row.iloc[name_col])
            if code is None or not name or "회사설정" in name:
                skipped["no_code"] += 1
                if code is not None:
                    blank_n += 1                                 # 실제 수 — 보기(blank)는 다섯 줄만(반박 검토: '빈 자리 5줄'이 40줄이었다)
                    if len(blank) < 5:
                        blank.append({"code": code, "name": name})
                continue
            if use_col is not None and _norm(row.iloc[use_col]) in UNUSED_MARKS:
                skipped["unused"] += 1
                if len(unused) < 5:                              # 미리보기 '미사용 1줄(899 잡비)은 뺍니다'(여덟 번째 써 보기 낮음) — 계정 이름은 개인정보가 아니다
                    unused.append({"code": code, "name": name})
                continue
            if code in accounts:
                skipped["same_code"] += 1
            accounts.setdefault(code, _with_marker(code, name))
            if side_col is not None and _norm(row.iloc[side_col]).startswith("대"):
                credit.append(code)
        if accounts:
            return {"kind": "smarta" if side_col is not None else "simple", "accounts": accounts,
                    "credit": sorted(set(credit)), "rows": len(raw) - i - 1,
                    "skipped": {k: v for k, v in skipped.items() if v}, "unused": unused, "blank": blank, "blank_n": blank_n}
    raise ValueError("계정과목 표를 찾지 못했습니다(코드 · 계정과목 머리글이 있는 엑셀인지 확인해 주세요)")


def build_mapping(sheet_path: str | Path | None = None,
                  *, config_dir: str | None = None) -> dict[str, int]:
    """검증된 config 매핑 + (있으면)시트 파싱 매핑을 머지. config 우선."""
    mapping = dict(load_account_codes(config_dir))
    if sheet_path:
        try:
            sheet_map = parse_account_sheet(sheet_path)
        except Exception:                 # noqa: BLE001 — 시트 형식 문제로 전체가 막히지 않게
            sheet_map = {}
        for k, v in sheet_map.items():    # config(검증분)를 우선으로 보강
            mapping.setdefault(k, v)
    return mapping
