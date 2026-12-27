"""위하고 기초정보 가져오기 — 수임처(위하고 회사)마다 회계 › 기초정보에서 내려받은 엑셀을 kafa 에 등록한다.

받는 것(파일 · 시트마다 무엇인지 알아본다 — config/fetch/wehago_basics.yaml):
- 거래처등록 › **카드**  → 사업용 카드(~/.kafa/cards.yaml, 대행사 조회). 신용 · 체크 구분도 — 대행사 조회가 결제 쪽에 맞는 카드부터 넣어 본다.
- 거래처등록 › **일반**  → 거래처 목록(코드 · 이름 · 사업자번호). 위하고 다운로드본에서 거래처 이름이 비어 있는 건을 사업자번호로 찾아
  전표 검토에 등록된 이름으로 보인다.
- 거래처등록 › **금융**  → 통장 목록(코드 · 이름 · 금융기관 · 계좌번호). 지금은 보관 · 보기만(업로드 양식에 대변 거래처 칸이 없다).
- **회사등록**           → 수임처 기본 정보 — 비어 있는 칸만 채우고, 이미 있는 값과 다르면 칸 이름만 알린다(저장은 화면 쪽).
- **계정과목**           → 수임처 계정표(client_accounts.import_file).

저장은 이 PC 에만(~/.kafa/wehago_basics.yaml, 0600) — 거래처 실명 · 사업자번호 · 계좌번호가 들어 있다(CLAUDE.md 보안 제0원칙).
처리하기의 추천 · 클로드 묻기는 이 파일을 읽지 않는다. 화면에는 사업자번호 · 계좌번호를 가려서 보인다.
칸 이름은 아직 실제 내보내기를 보지 못했다 — 모르는 머리글은 '못 쓴 칸'으로 이름만 돌려준다(값은 보지 않는다, 추측 금지).
"""
from __future__ import annotations

import os
import re
import threading
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

TABS = ("일반", "금융", "카드")
KINDS = ("카드", "금융", "일반", "회사", "계정과목")
_HEADER_SCAN = 20                       # 머리글을 찾아볼 위쪽 줄 수


class BasicsError(Exception):
    """화면에 그대로 보여 줄 말."""


# ── 설정 ──

def settings(config_dir: str | None = None) -> dict:
    import yaml
    from kafa.config_loader import _DEFAULT_CONFIG_DIR
    base = Path(config_dir) if config_dir else _DEFAULT_CONFIG_DIR
    p = base / "fetch" / "wehago_basics.yaml"
    return yaml.safe_load(p.read_text(encoding="utf-8")) or {} if p.exists() else {}


def clean(label) -> str:
    """칸 이름 맞추기 — 띄어쓰기 · * · : · 괄호 · 점 · 밑줄 · 하이픈을 뗀다."""
    return re.sub(r"[\s*:：()（）.\[\]_\-·]+", "", str(label or ""))


def _alias(cfg: dict) -> dict[str, str]:
    out = {}
    for fld, words in (cfg.get("columns") or {}).items():
        for w in words or []:
            out.setdefault(clean(w), str(fld))
    return out


# ── 저장소 ──

def basics_path() -> Path:
    """위하고 기초정보 저장 파일 — JSON(2026-12-20 사용자 '로딩이 너무 길어졌다': 거래처가 수천 건씩 쌓이니 YAML 은 읽기 20초 · 쓰기 9초,
    JSON 은 0.1초). 예전 wehago_basics.yaml 은 처음 읽을 때 한 번 옮기고 .bak 으로 남긴다."""
    from kafa.config_loader import local_clients_path
    return local_clients_path().with_name("wehago_basics.json")


def _legacy_path() -> Path:
    return basics_path().with_name("wehago_basics.yaml")


_CACHE: dict = {}                   # 파일이 바뀌지 않았으면 다시 읽지 않는다 — {"stamp": (mtime_ns, size), "text": str, "data": dict}


def _migrate() -> None:
    """예전 YAML 저장소를 JSON 으로 한 번 옮긴다(옛 파일은 .bak — 이 PC 안, 같은 권한)."""
    old = _legacy_path()
    if basics_path().exists() or not old.exists():
        return
    import yaml
    data = yaml.safe_load(old.read_text(encoding="utf-8")) or {}
    _save_all({str(k): dict(v or {}) for k, v in (data.get("clients") or {}).items()})
    try:
        os.replace(old, old.with_name(old.name + ".bak"))
    except OSError:
        pass


_LOCK = threading.RLock()           # 읽기(기억 바꾸기) · 고쳐 쓰기를 한 번에 하나씩 — 사이에 다른 일이 끼면 빈 것을 저장해 전부 지울 수 있었다(반박 검토)


def _locked(fn):
    import functools

    @functools.wraps(fn)
    def run(*a, **k):
        with _LOCK:
            return fn(*a, **k)
    return run


@_locked
def _view() -> dict[str, dict]:
    """읽기 전용 — 기억해 둔 것을 그대로(고치지 말 것). 고칠 때는 load_all()."""
    import json
    _migrate()
    p = basics_path()
    try:
        st = p.stat()
    except OSError:
        _CACHE.clear()                              # 파일이 없으면 기억해 둔 것도 버린다(다른 파일 것을 돌려주지 않게)
        return {}
    stamp = (str(p), st.st_mtime_ns, st.st_size)
    if _CACHE.get("stamp") != stamp:
        text = p.read_text(encoding="utf-8")
        raw = json.loads(text or "{}")
        data = {str(k): dict(v or {}) for k, v in (raw.get("clients") or {}).items()}
        _CACHE.clear()
        _CACHE.update({"stamp": stamp, "text": text, "data": data})
    return _CACHE["data"]


@_locked
def load_all() -> dict[str, dict]:
    """고쳐 쓸 사본(기억해 둔 글에서 새로 — 수천 건이어도 0.1초 안팎). 고쳐 쓰는 쪽은 _LOCK 안에서(upsert · remove · rename)."""
    import json
    if not _view() or not _CACHE.get("text"):
        return {}
    raw = json.loads(_CACHE["text"])
    return {str(k): dict(v or {}) for k, v in (raw.get("clients") or {}).items()}


def counts() -> dict[str, dict[str, int]]:
    """수임처마다 거래처(일반) · 통장(금융) 건수 — 목록 화면용(복사 없이)."""
    return {c: {"일반": len(rec.get("일반") or []), "금융": len(rec.get("금융") or [])} for c, rec in _view().items()}


@_locked
def _save_all(data: dict[str, dict]) -> None:
    import json
    p = basics_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")                   # 쓰다 끊겨도 반쪽 파일이 남지 않게(읽는 쪽이 깨진 파일을 보지 않게)
    body = {"_note": "위하고 기초정보(거래처등록 일반 · 금융) — 거래처 실명 · 사업자번호 · 계좌번호가 들어 있다. 이 PC 에만 둔다. "
                     "git · 메일 · 클로드에 올리지 않는다. kafa 처리하기 · 클로드 묻기는 이 파일을 읽지 않는다.",
            "clients": {k: v for k, v in sorted(data.items()) if v}}
    tmp.write_text(json.dumps(body, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, p)
    try:
        os.chmod(p, 0o600)
    except OSError:
        pass
    _INDEX.clear()
    _CACHE.clear()


def get(client: str) -> dict:
    """그 수임처 기초정보(읽기 전용 — 고치지 말 것)."""
    return _view().get(str(client or "").strip(), {})


@_locked
def remove(client: str) -> bool:
    data = load_all()
    if data.pop(str(client), None) is None:
        return False
    _save_all(data)
    return True


@_locked
def rename(old: str, new: str) -> None:
    data = load_all()
    if old in data and new not in data:
        data[new] = data.pop(old)
        _save_all(data)


_INDEX: dict = {}


def registered_name(client: str, bizno: str) -> str:
    """거래처등록 › 일반에 그 사업자번호로 등록된 이름(없으면 '') — 전표 검토에서 이름 없는 건을 알아보게."""
    digits = re.sub(r"\D", "", str(bizno or ""))
    if len(digits) != 10 or not client:
        return ""
    view = _view()
    stamp = _CACHE.get("stamp")
    if not stamp:
        return ""
    if _INDEX.get("stamp") != stamp:
        idx: dict[tuple[str, str], str] = {}
        for c, rec in view.items():
            for v in rec.get("일반") or []:
                if v.get("bizno") and v.get("name"):
                    idx.setdefault((c, v["bizno"]), v["name"])
        _INDEX.clear()
        _INDEX.update({"stamp": stamp, "idx": idx})
    return _INDEX["idx"].get((str(client), digits), "")


# ── 읽기 ──

NUMERIC_LONG = "#숫자칸"          # 15자리 넘는 숫자가 '숫자' 칸으로 저장된 것 — 엑셀은 15자리까지만 정확해 카드번호로 쓰지 않는다


def _cell(v) -> str:
    """칸 값 → 글자. 숫자 칸은 정수면 소수점 없이. 15자리 넘는 숫자 칸은 끝자리가 틀어져 있을 수 있어 표시를 붙인다."""
    if v is None:
        return ""
    if isinstance(v, bool):
        return str(v)
    if isinstance(v, (int, float)):
        if isinstance(v, float) and (v != v):          # NaN
            return ""
        if isinstance(v, float) and not v.is_integer():
            return str(v)
        d = str(int(v))
        return NUMERIC_LONG + d if len(d) >= 15 else d
    t = str(v).strip()
    return "" if t.lower() == "nan" else t


def _read_csv(path: Path) -> list[list[str]]:
    import csv
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "cp949"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise BasicsError("CSV 파일의 글자를 읽지 못했습니다.")
    return [[c.strip() for c in row] for row in csv.reader(text.splitlines())]   # 줄마다 칸 수가 달라도(제목 줄) 그대로


def read_sheets(path: Path) -> list[tuple[str, list[list[str]]]]:
    """엑셀(.xlsx · .xls) · CSV → [(시트 이름, 행들(글자))]. 빈 행은 뺀다."""
    import pandas as pd
    path = Path(path)
    if path.suffix.lower() == ".csv":
        frames = {"csv": _read_csv(path)}
    else:
        frames = {k: [list(r) for r in df.itertuples(index=False)]
                  for k, df in pd.read_excel(path, sheet_name=None, header=None, dtype=object).items()}
    out = []
    for name, raw_rows in frames.items():
        rows = []
        for row in raw_rows:
            cells = [_cell(v) for v in row]
            if any(cells):
                rows.append(cells)
        out.append((str(name), rows))
    return out


def _bizno(text: str) -> str:
    from kafa.validate import valid_bizno
    t = str(text or "")
    if t.startswith(NUMERIC_LONG):
        return ""
    d = re.sub(r"\D", "", t)
    return d if len(d) == 10 and valid_bizno(d) else ""


def _code(text: str) -> str:
    """거래처 코드 — 글자 칸('00101')과 숫자 칸(101)이 같게(앞 0 을 뗀다). 같은 것인지 맞춰 볼 때(_keys)만."""
    t = str(text or "").strip().replace(NUMERIC_LONG, "")
    return (t.lstrip("0") or "0") if t.isdigit() else t


def _code_shown(text: str) -> str:
    """저장 · 화면용 거래처 코드 — 받은 그대로('00101'). 맞춰 보기는 _code 로 하니 '101'과 같은 것으로 본다(세 번째 써 보기 낮음: 앞 0 이 빠져 보였다)."""
    return str(text or "").strip().replace(NUMERIC_LONG, "")


def _card_kind(text: str, cfg: dict) -> str:
    t = clean(text)
    hits = [str(kind) for kind, words in (cfg.get("card_kind_words") or {}).items()
            if any(clean(w) and clean(w) in t for w in words or [])]
    return hits[0] if len(hits) == 1 else ""            # 둘 다 보이면(신용카드 · 결제계좌 보통예금) 모른다


_VALUEISH = re.compile(r"\d{3,}|[@/]")


def _is_label(cell: str) -> bool:
    """칸 이름처럼 보이나 — 숫자 3자리 이상 · 이메일 · 주소 같은 값은 칸 이름으로 돌려주지 않는다(못 쓴 칸에 값이 섞이지 않게)."""
    return bool(cell) and len(cell) <= 20 and not _VALUEISH.search(cell)


@dataclass
class Sheet:
    file: str
    sheet: str
    kind: str = ""                       # 카드 · 금융 · 일반 · 회사 · 계정과목 · ''(모름)
    header: int = -1                     # 머리글 줄(없으면 -1)
    cols: dict = field(default_factory=dict)      # 필드 → 칸 번호
    unknown: list = field(default_factory=list)   # 못 쓴 칸 이름(값 아님)
    rows: list = field(default_factory=list)
    note: str = ""


def _find_header(rows: list[list[str]], alias: dict[str, str]) -> tuple[int, dict, list]:
    """머리글 줄 — 위쪽 줄 중 별칭이 가장 많이(2개 이상) 맞는 줄. 값처럼 보이는 칸(숫자 · 사업자번호 …)이 있는 줄은 머리글이 아니다."""
    best = (-1, {}, [])
    for i, row in enumerate(rows[:_HEADER_SCAN]):
        if any(c and (_bizno(c) or c.startswith(NUMERIC_LONG) or re.search(r"\d{6,}", c)) for c in row):
            continue
        cols, unknown = {}, []
        for j, cell in enumerate(row):
            c = clean(cell)
            if not c:
                continue
            f = alias.get(c)
            if f and f not in cols:
                cols[f] = j
            elif not f and _is_label(cell):
                unknown.append(cell)
        if len(cols) >= 2 and len(cols) > len(best[1]):
            best = (i, cols, unknown)
    return best


_SPECIFIC = ("계정과목", "회사")          # 이름에서는 이것부터(파일 이름 '한빛금융_계정과목' 은 계정과목)


def _name_kind(*names: str, cfg: dict) -> str:
    """시트 이름 → 파일 이름 순서로. 한 이름에 거래처 탭 말(카드 · 금융 · 일반)이 둘 이상이면 그 이름으로는 정하지 않는다."""
    words = {k: [clean(w) for w in (cfg.get("kind_words") or {}).get(k) or [] if clean(w)] for k in KINDS}
    for n in names:
        cn = clean(n)
        if not cn:
            continue
        for k in _SPECIFIC:
            if any(w in cn for w in words[k]):
                return k
        hits = [k for k in TABS if any(w in cn for w in words[k])]
        if len(hits) == 1:
            return hits[0]
    return ""


def _company_vertical(rows: list[list[str]], calias: dict[str, str], lalias: dict[str, str]) -> dict[str, str]:
    """회사등록 — '칸 이름 | 값' 이 세로로 놓인 모양(한 줄에 여러 쌍도). 값은 칸 이름 바로 옆 칸(비었으면 그다음 한 칸)만,
    그 칸이 또 칸 이름이면 값이 없는 것으로 본다."""
    labels = set(calias) | set(lalias)
    out: dict[str, str] = {}
    for row in rows:
        if sum(1 for c in row if clean(c) in labels) >= 3 and not any(_bizno(c) for c in row):
            continue                                     # 칸 이름만 늘어선 줄(가로 머리글) — 세로 모양이 아니다
        for j, cell in enumerate(row):
            key = calias.get(clean(cell))
            if not key or key in out:
                continue
            for v in row[j + 1:j + 3]:
                if not v:
                    continue
                if clean(v) not in labels:
                    out[key] = v
                break
    return out


def _company_horizontal(rows: list[list[str]], calias: dict[str, str]) -> dict[str, str]:
    """회사등록 — 머리글 한 줄 + 값 **한 줄만**(값 줄이 둘 이상이면 회사 목록이라 쓰지 않는다)."""
    for i, row in enumerate(rows[:_HEADER_SCAN]):
        keys = {j: calias[clean(c)] for j, c in enumerate(row) if calias.get(clean(c))}
        if len(keys) >= 3:
            vals = rows[i + 1:]
            if len(vals) != 1:
                return {}
            return {k: vals[0][j] for j, k in keys.items() if j < len(vals[0]) and vals[0][j]}
    return {}


def _chart_heads(rows: list[list[str]]) -> bool:
    for row in rows[:30]:
        heads = {clean(c) for c in row}
        if heads & {"코드", "계정코드"} and heads & {"계정과목명", "계정과목", "계정명"}:
            return True
    return False


def classify(file: str, sheet: str, rows: list[list[str]], *, config_dir: str | None = None,
             company_alias: dict[str, str] | None = None) -> Sheet:
    """그 시트가 무엇인지 — 내용(카드번호 · 사업자번호 · 계좌 칸이나 값 모양)을 먼저 보고, 모르면 시트 · 파일 이름으로.
    회사등록은 이름이 회사등록이거나 '칸 이름 | 값' 세로 모양일 때만 — 거래처 목록을 회사 정보로 잘못 넣지 않게.
    company_alias: 회사등록 칸 이름 → 기본 정보 키 — 화면이 넘긴다(기본 정보 파일은 화면만 다룬다)."""
    from kafa.lookup.cards import find_numbers
    cfg = settings(config_dir)
    alias = _alias(cfg)
    calias = {clean(k): v for k, v in (company_alias or {}).items()}
    s = Sheet(file=file, sheet=sheet)
    s.header, s.cols, s.unknown = _find_header(rows, alias)
    data = rows[s.header + 1:] if s.header >= 0 else rows
    named = _name_kind(sheet, file, cfg=cfg)
    cards = sum(1 for r in data if any(find_numbers(c)[0] or find_numbers(c)[1] for c in r))
    biz = sum(1 for r in data if any(_bizno(c) for c in r))
    vertical = _company_vertical(rows, calias, alias) if calias else {}
    if named == "계정과목" or (_chart_heads(rows) and "bizno" not in s.cols and "card_no" not in s.cols):
        s.kind = "계정과목"
    elif "card_no" in s.cols or (data and cards * 2 >= len(data)):
        s.kind = "카드"
    elif named == "회사" or (len(vertical) >= 3 and biz <= 1 and s.header < 0):
        s.kind = "회사"
        s.rows = [vertical if len(vertical) >= 3 else _company_horizontal(rows, calias)]
        s.unknown = []
        if not s.rows[0]:
            s.note = "회사등록으로 보이지만 칸을 알아보지 못했습니다(회사가 여러 줄이면 한 회사씩 받아 주세요)."
        return s
    elif "bizno" in s.cols or (data and biz * 2 >= len(data)):
        s.kind = "일반"
    elif "account_no" in s.cols or "bank" in s.cols:
        s.kind = "금융"
    else:
        s.kind = named
    if s.kind in TABS:
        s.rows = _parse_rows(s, data, cfg)
    return s


KEY_FIELD = {"카드": "card_no", "금융": "account_no", "일반": "name"}   # 탭마다 값이 있어야 쓰는 칸 — 이 칸이 다 비면 0건(빈 탭)


def _value_shape(data: list[list[str]], j) -> str:
    """카드번호 칸 값의 **모양**만(숫자 → 9, 글자 → A, * · - 는 그대로) — 왜 못 읽었는지 알리려고. 값(번호)은 보이지 않는다."""
    if j is None:
        return ""
    for row in data:
        v = str(row[j] if j < len(row) else "").strip()
        if v:
            if v.startswith(NUMERIC_LONG):
                return "숫자 칸(15자리 넘는 번호가 깨짐 — 엑셀에서 그 칸을 텍스트로 받아 주세요)"
            return re.sub(r"[A-Za-z가-힣]", "A", re.sub(r"\d", "9", v))[:30]
    return ""


def _parse_rows(s: Sheet, data: list[list[str]], cfg: dict) -> list[dict]:
    from kafa.lookup.cards import CardError, find_numbers, normalize_number

    def col(row, f):
        j = s.cols.get(f)
        return row[j].strip() if j is not None and j < len(row) else ""

    out = []
    for row in data:
        if s.kind == "카드":
            raw = col(row, "card_no")
            cells = [raw] if "card_no" in s.cols else row
            nums: list[str] = []
            bad = 0
            for c in cells:
                if not c:
                    continue
                if c.startswith(NUMERIC_LONG):
                    bad += 1                              # 숫자 칸으로 저장된 카드번호 — 끝자리를 믿을 수 없다
                    continue
                try:
                    nums.append(normalize_number(c))
                except CardError:
                    found, b = find_numbers(c)
                    nums += [n for n, _ in found]
                    bad += b
            if not nums:
                if bad:
                    out.append({"bad": True})
                continue
            label = col(row, "name") or col(row, "card_company")
            kind = _card_kind(col(row, "kind"), cfg) or _card_kind(col(row, "account"), cfg) or _card_kind(label, cfg)
            for n in dict.fromkeys(nums):
                out.append({"number": n, "label": label[:30], "kind": kind, "code": _code(col(row, "code"))})
        elif s.kind == "일반":
            name = col(row, "name")
            biz = _bizno(col(row, "bizno")) if "bizno" in s.cols else next((b for b in map(_bizno, row) if b), "")
            if not name and not biz:
                continue
            item = {"code": _code_shown(col(row, "code")), "name": name, "bizno": biz}
            if col(row, "ceo"):
                item["ceo"] = col(row, "ceo")
            raw_biz = re.sub(r"\D", "", col(row, "bizno")) if "bizno" in s.cols else ""
            if not biz and len(raw_biz) == 10:              # 검증 숫자가 맞지 않는 번호 — 넣지 않되 셈은 알린다(네 번째 써 보기 낮음: 말없이 버렸다)
                item["bad_bizno"] = 1
            out.append({k: v for k, v in item.items() if v})
        elif s.kind == "금융":
            acct = re.sub(r"[^\d\-]", "", col(row, "account_no").replace(NUMERIC_LONG, ""))
            name, bank = col(row, "name"), col(row, "bank")
            if not acct and not name:
                continue
            out.append({k: v for k, v in {"code": _code_shown(col(row, "code")), "name": name, "bank": bank,
                                         "account_no": acct}.items() if v})
    return out


# ── 등록 ──

def _keys(tab: str, item: dict) -> list[str]:
    """같은 것인지 맞춰 볼 열쇠들 — 코드, 그리고 사업자번호(일반) · 계좌번호(금융). 이름은 코드 · 번호가 다 없을 때만."""
    out = []
    if item.get("code"):
        out.append("c:" + _code(item["code"]))
    if tab == "일반" and item.get("bizno"):
        out.append("b:" + item["bizno"])
    if tab == "금융" and item.get("account_no"):
        out.append("a:" + re.sub(r"\D", "", item["account_no"]))
    return out or ["n:" + clean(item.get("name"))]


@_locked
def upsert(client: str, tab: str, items: list[dict]) -> dict:
    """그 탭에 더한다 — 같은 코드(코드가 없으면 사업자번호 · 계좌번호 · 이름)는 새 값으로 바꾼다. 지우지는 않는다."""
    client = str(client or "").strip()
    if not client:
        raise BasicsError("수임처를 골라 주세요.")
    data = load_all()
    rec = data.setdefault(client, {})
    cur = list(rec.get(tab) or [])
    prev = len(cur)
    new_keys = {k for it in items for k in _keys(tab, it)}
    missing = sum(1 for x in cur if not any(k in new_keys for k in _keys(tab, x)))   # 전에 있었는데 이번 읽은 표에 없는 것(지우지는 않는다 — 알리기만)
    have = {k: i for i, x in enumerate(cur) for k in _keys(tab, x)}
    added = updated = 0
    for it in items:
        i = next((have[k] for k in _keys(tab, it) if k in have), None)
        if i is not None:
            merged = {**cur[i], **it}
            same_code = "code" in it and "code" in cur[i] and _code(it["code"]) == _code(cur[i]["code"])
            looks = {**merged, "code": cur[i]["code"]} if same_code else merged   # 앞자리 0만 다른 코드는 바뀐 것으로 세지 않는다(검토 후속)
            if looks != cur[i]:
                cur[i] = merged
                updated += 1
        else:
            i = len(cur)
            cur.append(it)
            added += 1
        for k in _keys(tab, cur[i]):
            have[k] = i
    rec[tab] = cur
    rec.setdefault("imported", {})[tab] = datetime.now().strftime("%Y-%m-%d %H:%M")
    _save_all(data)
    return {"added": added, "updated": updated, "prev": prev, "missing": missing}


def import_files(client: str, files: list[tuple[str, Path]], *, config_dir: str | None = None,
                 company_alias: dict[str, str] | None = None, on_company=None) -> list[dict]:
    """파일들 → 시트마다 알아보고 등록. 시트마다 결과 한 줄({file, sheet, kind, ...}) — 값은 담지 않는다.
    회사등록은 on_company(수임처, {키: 값}) → 결과 dict 로 넘긴다(기본 정보 저장은 화면 쪽 — kafa/screen/actions.py)."""
    from kafa import client_accounts
    from kafa.lookup.cards import upsert_many
    client = str(client or "").strip()
    if not client:
        raise BasicsError("수임처를 골라 주세요.")
    report = []
    for fname, path in files:
        try:
            sheets = read_sheets(path)
        except BasicsError as e:
            report.append({"file": fname, "sheet": "", "kind": "", "error": str(e)})
            continue
        except Exception as e:  # noqa: BLE001 — 엑셀이 아니거나 깨진 파일
            report.append({"file": fname, "sheet": "", "kind": "", "error": f"파일을 읽지 못했습니다({type(e).__name__})."})
            continue
        chart_done = False
        # 수임처 조사표를 넣었으면 시트마다 '모름' 두 줄 대신 어디로 넣을지 한 줄(아홉 번째 써 보기 낮음)
        survey = any(str(x).strip().startswith("직원 있나요") for _n, rs in sheets for r in rs[:3] for x in r)
        survey_said = False
        for sname, rows in sheets:
            s = classify(fname, sname, rows, config_dir=config_dir, company_alias=company_alias)
            line = {"file": fname, "sheet": sname, "kind": s.kind, "unknown": s.unknown[:20]}
            key = KEY_FIELD.get(s.kind)
            data = rows[s.header + 1:] if s.header >= 0 else rows
            if s.kind in TABS and not s.rows and key in s.cols and not any(
                    str(r[s.cols[key]] if s.cols[key] < len(r) else "").strip() for r in data):
                # 그 칸(카드번호 · 계좌번호 · 거래처명)은 알아봤는데 값이 모두 비었다 — 이름만 있는 빈 등록 · 빈 탭이다. 오류가 아니라 0건
                # (2026-12-20 사용자: "값이 비어있고 이름만 적혀 있으면 아예 못 가져온다 — 그냥 0건으로"). 있던 것은 그대로
                line.update(read=0, added=[] if s.kind == "카드" else 0, updated=0, duplicates=0, unusable=0, missing=0, empty=True,
                            blank_rows=sum(1 for r in data if any(str(x).strip() for x in r)))
            elif s.kind in TABS and not s.rows:
                shape = _value_shape(data, s.cols.get("card_no")) if s.kind == "카드" else ""
                line.update(read=0, added=[] if s.kind == "카드" else 0, updated=0, duplicates=0, unusable=0,
                            error=f"{s.kind} 자료로 보이지만 읽은 줄이 없습니다 — " + (
                                f"카드번호 칸의 값 모양이 {shape} 입니다(앞 6자리 · 뒤 4자리가 보여야 씁니다)." if shape
                                else "칸 이름을 알아보지 못했을 수 있습니다."))
            elif s.kind == "카드":
                good = [r for r in s.rows if not r.get("bad")]
                line.update(read=len(good), unusable=len(s.rows) - len(good), **upsert_many(client, good))
                if line["unusable"] and not good:                # 모두 가려진 번호 — 값 모양만 알린다(번호는 보이지 않음)
                    shape = _value_shape(rows[s.header + 1:] if s.header >= 0 else rows, s.cols.get("card_no"))
                    if shape:
                        line["shape"] = shape
            elif s.kind in ("일반", "금융"):
                bad_biz = sum(1 for r in s.rows if r.pop("bad_bizno", 0))
                if bad_biz:
                    line["bad_bizno"] = bad_biz
                line.update(read=len(s.rows), **(upsert(client, s.kind, s.rows) if s.rows else {"added": 0, "updated": 0}))
            elif s.kind == "회사" and s.note:
                line["error"] = s.note
            elif s.kind == "회사":
                if on_company is None:
                    line["error"] = "회사등록은 프로그램 화면에서 가져와 주세요."
                else:
                    line.update(on_company(client, s.rows[0] if s.rows else {}))
            elif s.kind == "계정과목" and not chart_done:
                chart_done = True
                src = Path(path)
                if src.suffix.lower() == ".csv":                  # 위하고 계정과목 표 읽기 스크립트(kafa/fetch/wehago_accounts.js)가 받은 CSV — 엑셀로 바꿔 읽는다
                    import tempfile

                    import openpyxl
                    wb = openpyxl.Workbook()
                    wb.active.title = "계정과목"
                    for r in rows:
                        wb.active.append(r)
                    fd, tmpname = tempfile.mkstemp(suffix=".xlsx")
                    os.close(fd)
                    wb.save(tmpname)
                    src = Path(tmpname)
                try:
                    before = set(((client_accounts.load(client) or {}).get("accounts") or {}))
                    chart = client_accounts.import_file(client, src, fname)
                    now = set(chart["accounts"])
                    line.update(read=len(chart["accounts"]), chart_kind=chart["kind"], prev=len(before),
                                added=len(now - before) if before else len(now), missing=len(before - now),
                                **{k: chart[k] for k in ("rows", "skipped") if chart.get(k)})
                except ValueError as e:
                    line["error"] = str(e) if re.search(r"[가-힣]", str(e)) else "계정과목 표를 읽지 못했습니다."
                except Exception as e:  # noqa: BLE001 — 엑셀이 아니거나 깨진 파일
                    line["error"] = f"계정과목 표를 읽지 못했습니다({type(e).__name__})."
                finally:
                    if src != Path(path):
                        try:
                            src.unlink(missing_ok=True)
                        except OSError:                       # Windows 에서 아직 잡혀 있으면 — 임시 폴더라 남아도 해는 없다
                            pass
            elif s.kind == "계정과목":
                continue
            elif survey:
                if survey_said:
                    continue
                survey_said = True
                line["error"] = "이 파일은 수임처 조사표 같습니다 — 관리 › 수임처 › [조사표 가져오기]로 넣으세요."
            else:
                # 화면은 '이 파일은 '로 시작하면 파일 이름을 앞에 둔다 — "'엉뚱한표.xlsx'는 위하고 … 아닌 것 같습니다"(열한 번째 써 보기 낮음)
                line["error"] = ("이 파일은 위하고 거래처등록(일반 · 금융 · 카드) · 회사등록 · 계정과목 엑셀이 아닌 것 같습니다"
                                 " — 위하고에서 내려받은 파일인지 확인해 주세요.")
            report.append(line)
    return report


# ── 보기(가린 값) ──

def _mask_digits(d: str, keep: int = 4) -> str:
    d = str(d or "")
    return "*" * max(len(d) - keep, 0) + d[-keep:] if d else ""


def summary(client: str) -> dict:
    """수임처 상세에 보일 것 — 탭마다 건수 · 가져온 때 · 목록(사업자번호 · 계좌번호는 가림)."""
    from kafa.lookup.cards import load_cards
    from kafa.security import mask_bizno
    rec = get(client)
    cards = load_cards().get(str(client), [])
    gen = [{"code": v.get("code", ""), "name": v.get("name", ""), "bizno": mask_bizno(v["bizno"]) if v.get("bizno") else ""}
           for v in rec.get("일반") or []]
    fin = [{"code": v.get("code", ""), "name": v.get("name", ""), "bank": v.get("bank", ""),
            "account": _mask_digits(re.sub(r"\D", "", v.get("account_no", "")))} for v in rec.get("금융") or []]
    kinds = {k: sum(1 for c in cards if c.get("kind") == k) for k in ("신용", "체크")}
    return {"일반": len(gen), "금융": len(fin), "카드": len(cards), "card_kinds": kinds,
            "imported": rec.get("imported") or {}, "general": gen[:5000], "finance": fin[:1000]}     # 상세 › 거래처 · 통장 표(찾기 칸이 있어 다 보인다)
