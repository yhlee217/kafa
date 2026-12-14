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
    from kafa.config_loader import local_clients_path
    return local_clients_path().with_name("wehago_basics.yaml")


def load_all() -> dict[str, dict]:
    import yaml
    p = basics_path()
    if not p.exists():
        return {}
    data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    return {str(k): dict(v or {}) for k, v in (data.get("clients") or {}).items()}


def _save_all(data: dict[str, dict]) -> None:
    import yaml
    p = basics_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    head = ("# 위하고 기초정보(거래처등록 일반 · 금융) — 거래처 실명 · 사업자번호 · 계좌번호가 들어 있다. 이 PC 에만 둔다.\n"
            "# git · 메일 · 클로드에 올리지 않는다. kafa 처리하기 · 클로드 묻기는 이 파일을 읽지 않는다.\n")
    p.write_text(head + yaml.safe_dump({"clients": {k: v for k, v in data.items() if v}}, allow_unicode=True, sort_keys=True),
                 encoding="utf-8")
    try:
        os.chmod(p, 0o600)
    except OSError:
        pass
    _INDEX.clear()


def get(client: str) -> dict:
    return load_all().get(str(client or "").strip(), {})


def remove(client: str) -> bool:
    data = load_all()
    if data.pop(str(client), None) is None:
        return False
    _save_all(data)
    return True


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
    p = basics_path()
    try:
        stamp = p.stat().st_mtime
    except OSError:
        return ""
    if _INDEX.get("stamp") != stamp:
        idx: dict[tuple[str, str], str] = {}
        for c, rec in load_all().items():
            for v in rec.get("일반") or []:
                if v.get("bizno") and v.get("name"):
                    idx.setdefault((c, v["bizno"]), v["name"])
        _INDEX.clear()
        _INDEX.update({"stamp": stamp, "idx": idx})
    return _INDEX["idx"].get((str(client), digits), "")


# ── 읽기 ──

def read_sheets(path: Path) -> list[tuple[str, list[list[str]]]]:
    """엑셀(.xlsx · .xls) · CSV → [(시트 이름, 행들(글자))]. 빈 행은 뺀다."""
    import pandas as pd
    path = Path(path)
    if path.suffix.lower() == ".csv":
        for enc in ("utf-8-sig", "cp949"):
            try:
                frames = {"csv": pd.read_csv(path, header=None, dtype=str, encoding=enc, keep_default_na=False)}
                break
            except UnicodeDecodeError:
                continue
        else:
            raise BasicsError("CSV 파일의 글자를 읽지 못했습니다.")
    else:
        frames = pd.read_excel(path, sheet_name=None, header=None, dtype=str, keep_default_na=False)
    out = []
    for name, df in frames.items():
        rows = []
        for row in df.itertuples(index=False):
            cells = ["" if str(v).strip().lower() == "nan" else str(v).strip() for v in row]
            if any(cells):
                rows.append(cells)
        out.append((str(name), rows))
    return out


def _bizno(text: str) -> str:
    from kafa.validate import valid_bizno
    d = re.sub(r"\D", "", str(text or ""))
    return d if len(d) == 10 and valid_bizno(d) else ""


def _card_kind(text: str, cfg: dict) -> str:
    t = clean(text)
    for kind, words in (cfg.get("card_kind_words") or {}).items():
        if any(clean(w) and clean(w) in t for w in words or []):
            return str(kind)
    return ""


@dataclass
class Sheet:
    file: str
    sheet: str
    kind: str = ""                       # 카드 · 금융 · 일반 · 회사 · 계정과목 · ''(모름)
    header: int = -1                     # 머리글 줄(없으면 -1)
    cols: dict = field(default_factory=dict)      # 필드 → 칸 번호
    unknown: list = field(default_factory=list)   # 못 쓴 칸 이름(값 아님)
    rows: list = field(default_factory=list)


def _find_header(rows: list[list[str]], alias: dict[str, str]) -> tuple[int, dict, list]:
    best = (-1, {}, [])
    for i, row in enumerate(rows[:_HEADER_SCAN]):
        cols, unknown = {}, []
        for j, cell in enumerate(row):
            c = clean(cell)
            if not c:
                continue
            f = alias.get(c)
            if f and f not in cols:
                cols[f] = j
            elif not f:
                unknown.append(cell)
        if len(cols) >= 2 and len(cols) > len(best[1]):
            best = (i, cols, unknown)
    return best


def _name_kind(*names: str, cfg: dict) -> str:
    for kind in KINDS:
        words = [clean(w) for w in (cfg.get("kind_words") or {}).get(kind) or []]
        for n in names:
            cn = clean(n)
            if any(w and w in cn for w in words):
                return kind
    return ""


def _company_pairs(rows: list[list[str]], calias: dict[str, str]) -> dict[str, str]:
    """회사등록 — '칸 이름 | 값' 모양(한 줄에 여러 쌍도) 또는 머리글 한 줄 + 값 한 줄."""
    out: dict[str, str] = {}
    for row in rows:
        for j, cell in enumerate(row):
            key = calias.get(clean(cell))
            if not key or key in out:
                continue
            val = next((v for v in row[j + 1:] if v and not calias.get(clean(v))), "")
            if val:
                out[key] = val
    if len(out) >= 3:
        return out
    for i, row in enumerate(rows[:_HEADER_SCAN]):          # 머리글 한 줄 + 값 한 줄
        keys = {j: calias[clean(c)] for j, c in enumerate(row) if calias.get(clean(c))}
        if len(keys) >= 3 and i + 1 < len(rows):
            vals = rows[i + 1]
            return {k: vals[j] for j, k in keys.items() if j < len(vals) and vals[j]}
    return out


def classify(file: str, sheet: str, rows: list[list[str]], *, config_dir: str | None = None,
             company_alias: dict[str, str] | None = None) -> Sheet:
    """그 시트가 무엇인지 — 내용(카드번호 · 계좌 · 사업자번호 칸이나 값 모양)을 먼저 보고, 모르면 시트 · 파일 이름으로.
    company_alias: 회사등록 칸 이름(clean) → 기본 정보 키 — 화면이 넘긴다(기본 정보 파일은 화면만 다룬다)."""
    from kafa.lookup.cards import find_numbers
    cfg = settings(config_dir)
    alias = _alias(cfg)
    s = Sheet(file=file, sheet=sheet)
    s.header, s.cols, s.unknown = _find_header(rows, alias)
    data = rows[s.header + 1:] if s.header >= 0 else rows
    named = _name_kind(sheet, file, cfg=cfg)
    cards = sum(1 for r in data if find_numbers("\t".join(r))[0] or find_numbers("\t".join(r))[1])
    biz = sum(1 for r in data if any(_bizno(c) for c in r))
    company = _company_pairs(rows, {clean(k): v for k, v in (company_alias or {}).items()})
    heads = {clean(c) for c in (rows[s.header] if s.header >= 0 else [])}
    if "card_no" in s.cols or (data and cards * 2 >= len(data)):
        s.kind = "카드"
    elif "account_no" in s.cols or "bank" in s.cols:
        s.kind = "금융"
    elif named == "회사" or (len(company) >= 3 and biz <= 1):    # 거래처 목록은 사업자번호가 여러 줄
        s.kind = "회사" if company else ""
    elif named == "계정과목" or ({"코드", "계정코드"} & heads and {"계정과목명", "계정과목", "계정명"} & heads
                                and "bizno" not in s.cols):
        s.kind = "계정과목"
    elif "bizno" in s.cols or (data and biz * 2 >= len(data)) or named == "일반":
        s.kind = "일반"
    else:
        s.kind = named
    if s.kind == "회사":
        s.rows = [company]
        s.unknown = []
    elif s.kind in TABS:
        s.rows = _parse_rows(s, data, cfg)
    return s


def _parse_rows(s: Sheet, data: list[list[str]], cfg: dict) -> list[dict]:
    from kafa.lookup.cards import CardError, find_numbers, normalize_number

    def col(row, f):
        j = s.cols.get(f)
        return row[j].strip() if j is not None and j < len(row) else ""

    out = []
    for row in data:
        line = "\t".join(row)
        if s.kind == "카드":
            raw = col(row, "card_no")
            nums: list[str] = []
            bad = 0
            if raw:
                try:
                    nums = [normalize_number(raw)]
                except CardError:
                    found, bad = find_numbers(raw)
                    nums = [n for n, _ in found]
            if not nums and not raw:
                found, bad = find_numbers(line)
                nums = [n for n, _ in found]
            if not nums:
                if bad or raw:
                    out.append({"bad": True})
                continue
            label = col(row, "name") or col(row, "card_company")
            kind = _card_kind(col(row, "kind"), cfg) or _card_kind(col(row, "account"), cfg) or _card_kind(line, cfg)
            for n in nums:
                out.append({"number": n, "label": label[:30], "kind": kind, "code": col(row, "code")})
        elif s.kind == "일반":
            name = col(row, "name")
            biz = _bizno(col(row, "bizno")) if "bizno" in s.cols else next((b for b in map(_bizno, row) if b), "")
            if not name and not biz:
                continue
            item = {"code": col(row, "code"), "name": name, "bizno": biz}
            if col(row, "ceo"):
                item["ceo"] = col(row, "ceo")
            out.append({k: v for k, v in item.items() if v})
        elif s.kind == "금융":
            acct = re.sub(r"[^\d\-]", "", col(row, "account_no"))
            name, bank = col(row, "name"), col(row, "bank")
            if not acct and not name:
                continue
            out.append({k: v for k, v in {"code": col(row, "code"), "name": name, "bank": bank,
                                         "account_no": acct}.items() if v})
    return out


# ── 등록 ──

def _key(tab: str, item: dict) -> str:
    if item.get("code"):
        return "c:" + item["code"]
    if tab == "일반":
        return "b:" + item["bizno"] if item.get("bizno") else "n:" + clean(item.get("name"))
    return "a:" + re.sub(r"\D", "", item.get("account_no", "")) if item.get("account_no") else "n:" + clean(item.get("name"))


def upsert(client: str, tab: str, items: list[dict]) -> dict:
    """그 탭에 더한다 — 같은 코드(코드가 없으면 사업자번호 · 계좌번호 · 이름)는 새 값으로 바꾼다. 지우지는 않는다."""
    client = str(client or "").strip()
    if not client:
        raise BasicsError("수임처를 골라 주세요.")
    data = load_all()
    rec = data.setdefault(client, {})
    have = {_key(tab, x): i for i, x in enumerate(rec.get(tab) or [])}
    cur = list(rec.get(tab) or [])
    added = updated = 0
    for it in items:
        k = _key(tab, it)
        if k in have:
            if cur[have[k]] != it:
                cur[have[k]] = {**cur[have[k]], **it}
                updated += 1
        else:
            have[k] = len(cur)
            cur.append(it)
            added += 1
    rec[tab] = cur
    rec.setdefault("imported", {})[tab] = datetime.now().strftime("%Y-%m-%d %H:%M")
    _save_all(data)
    return {"added": added, "updated": updated}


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
        for sname, rows in sheets:
            s = classify(fname, sname, rows, config_dir=config_dir, company_alias=company_alias)
            line = {"file": fname, "sheet": sname, "kind": s.kind, "unknown": s.unknown[:20]}
            if s.kind == "카드":
                good = [r for r in s.rows if not r.get("bad")]
                line.update(read=len(good), unusable=len(s.rows) - len(good), **upsert_many(client, good))
            elif s.kind in ("일반", "금융"):
                line.update(read=len(s.rows), **(upsert(client, s.kind, s.rows) if s.rows else {"added": 0, "updated": 0}))
            elif s.kind == "회사":
                if on_company is None:
                    line["error"] = "회사등록은 프로그램 화면에서 가져와 주세요."
                else:
                    line.update(on_company(client, s.rows[0] if s.rows else {}))
            elif s.kind == "계정과목" and not chart_done:
                try:
                    chart = client_accounts.import_file(client, Path(path), fname)
                    line.update(read=len(chart["accounts"]), chart_kind=chart["kind"])
                    chart_done = True
                except ValueError as e:
                    line["error"] = str(e)
            elif s.kind == "계정과목":
                continue
            else:
                line["error"] = "무엇인지 알아보지 못했습니다(거래처등록 일반 · 금융 · 카드, 회사등록, 계정과목 중 아님)."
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
            "imported": rec.get("imported") or {}, "general": gen[:200], "finance": fin[:100]}
