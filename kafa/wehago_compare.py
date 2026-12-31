"""위하고 반영 1단계 — 대조표의 줄 잇기와 비교(순수 함수, 이 PC 안에서만).

계획: docs/proposals/위하고_올림_개선_계획.md — 1-3(줄 잇기) · 1-4(대조표) · 5-1(같은 건 예외 D1~D9).

- 고치기 전(처음 수집한 위하고 줄 + 그 줄의 kafa 값)과 고친 뒤(다시 받은 위하고 줄)를 잇는다.
- **같은 건 = 날짜 · 거래처 · 합계**(사용자 2026-12-17). 같은 건이 여럿이면 보조 열쇠(사업자번호 → 품명 → 공급가액 · 세액)로
  1:1 을 정하고(D2), 그래도 못 가르면 kafa 값이 같은 줄끼리 먼저 잇고(값 개수 비교 — D3 · D4), 남는 줄은 한쪽에만(D5 · D6).
- 결제와 취소는 합계 부호가 달라 다른 건(D8). 올리지 않음 · kafa 계정 없음 줄은 따로 표시(D9).
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

_CORP = re.compile(r"\(주\)|\(유\)|\(사\)|㈜|주식회사|유한회사|사단법인|[\s·()（）\[\]]+")


@dataclass
class Line:
    """표 한 줄 — idx 는 그 표 안의 차례(0부터). value = (확정 계정, 확정 유형)."""
    idx: int
    date: str
    vendor: str
    total: int
    acct: str = ""
    vtype: str = ""
    bizno: str = ""
    item: str = ""
    supply: str = ""
    tax: str = ""
    status: str = ""              # 위하고 전표상태(미추천 · 확정가능 · 전표확정 · 중복전표 …)
    kafa_acct: str | None = None  # 고치기 전 줄에만 — kafa 가 정한 값(None = kafa 에 없음)
    kafa_type: str | None = None
    skip: bool = False            # kafa 에서 '올리지 않음'
    pos: int = 0                  # 위하고 표 읽기에서 화면 줄 차례(1부터, 0 = 모름) — 고칠 목록을 화면 순서대로
    mpos: int = 0                 # 그 달 줄 안에서의 차례(위하고에서 그 달만 조회했을 때)
    kept: bool = False            # 고치기 전 줄 — 확정하지 않은 추천을 그대로 올린 줄('추천그대로')
    seq: str = ""                 # 위하고 줄 번호(sq_sbook — 다시 조회해도 그대로)


@dataclass
class Result:
    after: list[dict] = field(default_factory=list)    # 고친 뒤 줄마다: idx · state · kafa · before · same · note
    before: list[dict] = field(default_factory=list)   # 고치기 전 줄마다: idx · fixed · after · state
    summary: dict = field(default_factory=dict)


def vendor_core(name: str) -> str:
    """거래처 알맹이 — 띄어쓰기 · 전각 · 괄호 · 법인 표기를 뗀다(같은 가게를 같게)."""
    return _CORP.sub("", unicodedata.normalize("NFKC", str(name or ""))).lower()


def norm_date(d: str) -> str:
    digits = re.findall(r"\d+", str(d or ""))
    if len(digits) >= 3:
        y, m, dd = digits[0], digits[1], digits[2]
        y = y if len(y) == 4 else ("20" + y[-2:])
        return f"{int(y):04d}-{int(m):02d}-{int(dd):02d}"
    return str(d or "").strip()


def _digits(v) -> str:
    return re.sub(r"\D", "", str(v or ""))


def _amt(v) -> str:
    """금액 모양 맞추기 — '4,091' · '4091.0' · 4091 을 같게(엑셀 · 위하고 표 읽기)."""
    s = str(v if v is not None else "").replace(",", "").strip()
    if not s:
        return ""
    try:
        return str(int(round(float(s))))
    except ValueError:
        return s


def key(line: Line) -> tuple:
    return (norm_date(line.date), vendor_core(line.vendor), int(line.total))


_BAND = re.compile(r"\((?:판|제|도|관|분)\)")


class AcctKey:
    """계정 비교 열쇠 — 둘 다 코드로 알 수 있으면 코드로, 한쪽이라도 모르면 '(판)' 같은 표시를 뗀 이름으로(위하고가 '도서인쇄비'처럼 적은 것)."""
    __slots__ = ("code", "core")

    def __init__(self, code, name):
        self.code = code
        self.core = re.sub(r"\s+", "", _BAND.sub("", str(name or "")))

    def __eq__(self, other):
        if not isinstance(other, AcctKey):
            return NotImplemented
        if self.code is not None and other.code is not None:
            return self.code == other.code
        return self.core == other.core

    def __hash__(self):
        return hash(self.core)


def _same(a: str | None, b: str | None, norm) -> bool:
    return (norm(a) if a is not None else None) == (norm(b) if b is not None else None)


def _default_norm(v):
    return re.sub(r"\s+", "", str(v or ""))


def compare(before: list[Line], after: list[Line], *, norm_acct=None, norm_type=None) -> Result:
    """before(kafa 값이 붙은 처음 줄) ↔ after(다시 받은 줄). norm_acct · norm_type: 계정 · 유형을 같은 모양으로(이름 · 코드 차이)."""
    na = norm_acct or _default_norm
    nt = norm_type or _default_norm
    groups: dict[tuple, tuple[list[Line], list[Line]]] = {}
    for b in before:
        groups.setdefault(key(b), ([], []))[0].append(b)
    for a in after:
        groups.setdefault(key(a), ([], []))[1].append(a)

    pair: dict[int, int] = {}          # after idx → before idx
    mode: dict[int, str] = {}          # after idx → 어떻게 이었나
    gsize: dict[int, tuple[int, int]] = {}
    uneven: set[int] = set()           # 같은 건의 줄 수가 양쪽이 달라 어느 줄이 kafa 줄인지 모르는 after idx
    for _, (bs, as_) in groups.items():
        bs = sorted(bs, key=lambda x: x.idx)
        as_ = sorted(as_, key=lambda x: x.idx)
        for i, a in enumerate(as_):
            gsize[a.idx] = (i + 1, len(as_))
        if len(bs) == 1 and len(as_) == 1:                      # D1
            pair[as_[0].idx] = bs[0].idx
            mode[as_[0].idx] = "one"
            continue
        free_b, free_a = list(bs), list(as_)
        # D2 — 보조 열쇠로 1:1(그 값을 가진 줄이 양쪽에 딱 하나씩일 때만)
        for tb in (lambda x: _digits(x.bizno), lambda x: x.item, lambda x: (_amt(x.supply), _amt(x.tax))):   # 모양만 다른 같은 값(하이픈 · 4091.0)은 같게
            vals = {tb(x) for x in free_a} & {tb(x) for x in free_b}
            for v in vals:
                if not v or v == ("", ""):
                    continue
                cb = [x for x in free_b if tb(x) == v]
                ca = [x for x in free_a if tb(x) == v]
                if len(cb) == 1 and len(ca) == 1:
                    pair[ca[0].idx] = cb[0].idx
                    mode[ca[0].idx] = "split"
                    free_b.remove(cb[0])
                    free_a.remove(ca[0])
        if not free_a or not free_b:
            continue
        kafa_vals = {(na(x.kafa_acct), nt(x.kafa_type)) for x in free_b}
        how = "same-value" if len(kafa_vals) == 1 else "count"
        if len(free_a) != len(free_b):
            uneven.update(a.idx for a in free_a)
        # D3 · D4 — kafa 값과 지금 위하고 값이 같은 줄끼리 먼저(값 개수 비교), 남는 줄은 차례대로
        for a in list(free_a):
            hit = next((b for b in free_b if _same(b.kafa_acct, a.acct, na) and _same(b.kafa_type, a.vtype, nt)), None)
            if hit:
                pair[a.idx] = hit.idx
                mode[a.idx] = how
                free_b.remove(hit)
                free_a.remove(a)
        for a, b in zip(list(free_a), list(free_b)):
            pair[a.idx] = b.idx
            mode[a.idx] = how
            free_a.remove(a)
            free_b.remove(b)
        # 남는 줄은 한쪽에만(D5 · D6) — 아래에서

    by_b = {b.idx: b for b in before}
    used_b = set(pair.values())
    res = Result()
    counts = {"same": 0, "diff": 0, "only_after": 0, "only_before": 0, "skip": 0, "no_kafa": 0, "wehago_filled": 0, "fixed": 0}
    _NO_ACCT = ("", "미추천", "-", "—")                    # 위하고가 계정을 비운 줄의 표기
    for a in after:
        n, total = gsize.get(a.idx, (1, 1))
        row = {"idx": a.idx, "same": f"{n}/{total}" if total > 1 else "", "before": None, "kafa": None, "note": ""}
        b = by_b.get(pair.get(a.idx, -1))
        if b is None:
            row["state"] = "only_after"
            row["note"] = ("위하고 중복전표" if "중복" in a.status
                           else "kafa 처리 뒤 들어온 줄(위하고 중복전표일 수 있음)" if a.status.startswith("#") else "kafa 처리 뒤 들어온 줄")
        else:
            row["before"] = b.idx
            if a.idx in uneven:
                row["unsure"] = True
            row["kafa"] = None if b.kafa_acct is None else [b.kafa_acct, b.kafa_type or ""]
            if b.skip:
                row["state"] = "skip"
                row["note"] = "kafa 에서 올리지 않음 — 전송하지 말 줄"
            elif (b.kafa_acct is None or not str(b.kafa_acct).strip()) and b.kafa_type and not _same(b.kafa_type, a.vtype, nt):
                # 계정은 비었어도 유형을 바꿔 올린 줄(카과 → 일반 · 불공제) — 신고 금액이 바뀌니 고칠 줄로(세 번째 써 보기 중간)
                row["state"] = "diff"
                row["kafa"] = ["", b.kafa_type]
                row["diff"] = ["type"]
                row["note"] = "kafa 계정 없음 — 유형만 바꿈"
            elif (b.kafa_acct is None or not str(b.kafa_acct).strip()) and str(a.acct or "").strip() not in _NO_ACCT:
                # kafa 는 비워 올렸고 위하고에서 계정을 채운 줄 — '계정 빈 채로'가 아니라 확인할 줄(열한 번째 써 보기 중간: 채운 줄까지 빈 줄로 셌다)
                row["state"] = "wehago_filled"
                row["note"] = "kafa 계정 없음 — 위하고에서 채움(확인)"
            elif b.kafa_acct is None or not str(b.kafa_acct).strip():
                row["state"] = "no_kafa"
                row["note"] = "kafa 계정 없음"
            else:
                ok = _same(b.kafa_acct, a.acct, na) and (b.kafa_type is None or _same(b.kafa_type, a.vtype, nt))
                row["state"] = "same" if ok else "diff"
                if not ok:
                    row["diff"] = [k for k, (kv, wv, f) in {"acct": (b.kafa_acct, a.acct, na), "type": (b.kafa_type, a.vtype, nt)}.items()
                                   if kv is not None and not _same(kv, wv, f)]
            if mode.get(a.idx) == "count":
                row["note"] = (row["note"] + " · " if row["note"] else "") + "같은 건 — 값 개수로 비교"
        counts[row["state"]] = counts.get(row["state"], 0) + 1
        res.after.append(row)
    after_of = {v: k for k, v in pair.items()}
    by_a = {a.idx: a for a in after}
    for b in before:
        a = by_a.get(after_of.get(b.idx, -1))
        fixed = bool(a) and not (_same(a.acct, b.acct, na) and _same(a.vtype, b.vtype, nt))
        counts["fixed"] += 1 if fixed else 0
        res.before.append({"idx": b.idx, "after": a.idx if a else None, "fixed": fixed,
                           "state": "only_before" if a is None else "paired"})
        if a is None:
            counts["only_before"] += 1
    counts["groups"] = sum(1 for bs, as_ in groups.values() if max(len(bs), len(as_)) > 1)
    res.summary = counts
    return res


# ── 이 PC 에 남기는 것(_내부/대조) — 처리할 때 줄마다 '위하고 원래 값 · kafa 값', 수집 · 반영 · 다시 받음 기록 ──

SNAP_DIR = "대조"
LOG_FILE = "collect_log.json"
_LOCK = __import__("threading").Lock()      # 넣기 · 자동 받기 · 처리하기가 한꺼번에 써도 기록이 서로 지우지 않게


def _save(p, obj) -> None:
    """한 번에 바꾼다(반쯤 쓴 파일을 남기지 않게)."""
    import json
    import os
    from pathlib import Path
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False), "utf-8")
    os.replace(tmp, p)


def _snap_path(internal, client: str):
    from pathlib import Path
    from kafa.payroll.store import _BAD
    return Path(internal) / SNAP_DIR / (_BAD.sub("_", str(client).strip()) + ".json")


def snapshot_rows(classified) -> dict:
    """처리 결과(ClassifiedRow) → {'행': {위하고 원래 값 · kafa 값}}. 이 PC 에만 — 이름 · 번호가 든다."""
    from kafa.config_loader import desk_marks
    kept = desk_marks()[0]
    out = {}
    for c in classified:
        s = c.source
        if s is None:
            continue
        k_acct = c.대변계정코드 if c.reversal_applied else c.차변계정코드
        out[str(s.raw_index)] = {
            "date": f"{s.연도}-{s.일자}".strip("-"), "vendor": s.거래처, "total": int(s.합계), "bizno": s.사업자등록번호,
            "item": s.품명, "supply": str(s.공급가액), "tax": str(s.세액), "w_acct": s.차변계정 or "", "w_type": s.유형 or "",
            "w_status": s.전표상태 or "", "k_acct": k_acct, "k_type": c.유형코드,
            "skip": bool(c.skipped and not c.reference), "skip_reason": c.skip_reason or "", "ref": bool(c.reference),
            "kept": (s.전표상태 or "").strip() == kept}
    return out


def save_snapshot(internal, client: str, file_name: str, classified, stage: str) -> None:
    """수임처 · 파일마다 줄 기록을 남긴다(처리하기 = 'prepare', 업로드본 만들기 = 'finish' — 뒤의 것이 앞의 것을 덮는다)."""
    from datetime import datetime

    from kafa.jsonstore import load_json
    rows = snapshot_rows(classified)
    with _LOCK:
        p = _snap_path(internal, client)
        data = load_json(p, {})
        prev = data.get(str(file_name))
        # 되돌린 업로드본의 원본(undo_upload — 'undone')을 다시 처리하면 같은 원본이다 — 앞 기록을 따로 남기지 않고 바꾼다
        # (여덟 번째 써 보기 중간: 같은 원본이 대조표에 두 번 쌓여 '위하고에 없는 건 6건'이 나왔다)
        if prev and stage == "prepare" and prev.get("stage") == "finish":
            # 같은 이름의 새 파일(앞 파일은 업로드본을 만들고 보관함으로 갔다) — 앞 파일 기록은 다른 열쇠로 남긴다
            data[f"{file_name}@{prev.get('at', '')}"] = prev
            prev = None
        if prev and stage == "finish":
            # 업로드본 만들기는 담당자가 정한 값을 줄에 얹은 뒤 처리한다 — '위하고 원래 값'은 처리하기 때 남긴 것을 그대로
            for ri, r in rows.items():
                old = (prev.get("rows") or {}).get(ri)
                if old:
                    r.update({k: old.get(k, r[k]) for k in ("w_acct", "w_type", "w_status")})
        data[str(file_name)] = {"stage": stage, "at": datetime.now().strftime("%Y-%m-%d %H:%M"), "rows": rows}
        _save(p, data)


def mark_undone(internal, client: str, file_name: str) -> bool:
    """업로드본 되돌리기 — 그 원본이 받은자료로 돌아갔다. 줄 기록은 지우지 않고(다시 처리하기 전에도 대조표에 위하고 줄이 보이게)
    'undone' 으로 적어, 다시 처리하면 같은 열쇠의 새 기록으로 바뀌게 한다(save_snapshot). 바꿨으면 True."""
    from kafa.jsonstore import load_json
    with _LOCK:
        p = _snap_path(internal, client)
        data = load_json(p, {})
        rec = data.get(str(file_name))
        if not rec or rec.get("stage") == "undone":
            return False
        rec["stage"] = "undone"
        _save(p, data)
    return True


def base_name(snap_key: str) -> str:
    """줄 기록 열쇠 → 받은 파일 이름('파일.xlsx@2026-11-30 10:00' · '@되살림' · '@옛 수임처' → '파일.xlsx')."""
    return str(snap_key).split("@", 1)[0]


def _fingerprint(x: dict) -> tuple:
    return (norm_date(x.get("date")), vendor_core(x.get("vendor") or ""), int(x.get("total") or 0),
            _digits(x.get("bizno")), str(x.get("item") or "").strip())


def snapshot_lines(snap: dict, keep=None):
    """줄 기록의 (열쇠, 기록, 행, 줄) — 같은 받은 파일 이름의 기록끼리는 같은 거래(날짜 · 거래처 · 합계 · 사업자번호 · 품명)의
    같은 차례(그 기록 안에서 몇 번째로 나온 것인지 — 거르기 전 차례)를 한 번만. 새 기록(열쇠에 '@'가 없는 것, 그다음 늦게 적힌 것)이 먼저 —
    되돌리기 · 다시 처리로 앞 기록이 '파일@때'로 남았어도 같은 원본을 두 번 세지 않는다(여덟 번째 써 보기 중간).
    keep(줄): 거를 것(다른 파일 몫으로 빠진 줄 · 다른 달). 거른 줄도 차례는 차지하지만 자리를 가져가지 않는다 — 같은 이름의 새 받은 파일에서
    앞 파일과 같은 거래라 중복으로 빠진 첫째 줄의 자리는 앞 기록의 그 줄이 채운다(검토 뒤 고침: 새 파일의 진짜 둘째 줄이 앞 줄을 지워
    위하고 두 줄이 대조표에 한 줄이었다)."""
    order = sorted(snap.items(), key=lambda kv: (base_name(kv[0]), "@" in kv[0], _neg(str((kv[1] or {}).get("at") or "")), kv[0]))
    taken: set[tuple] = set()
    for key, rec in order:
        nth: dict[tuple, int] = {}
        base = base_name(key)
        for ri, x in ((rec or {}).get("rows") or {}).items():
            fp = (base, _fingerprint(x))
            nth[fp] = nth.get(fp, 0) + 1
            if keep is not None and not keep(x):
                continue
            slot = (fp, nth[fp])
            if slot in taken:
                continue                                    # 같은 파일의 다른(새) 기록에 이미 있는 줄
            taken.add(slot)
            yield key, rec, ri, x


def _neg(text: str) -> tuple:
    """늦은 때가 먼저 오게 — 글자 하나하나를 뒤집은 값."""
    return tuple(-ord(ch) for ch in text)


def load_snapshot(internal, client: str) -> dict:
    from kafa.jsonstore import load_json
    return load_json(_snap_path(internal, client), {})


def log_event(internal, client: str, period: str, what: str, how: str = "", rows: int = 0, file: str = "") -> None:
    """수집(직접 넣기 · 개인카드 · 위하고 자동 받기) · 반영 · 다시 받음의 때 — 이름 · 금액 없이(사용자 2026-12-17 '수집 일자 · 시각 기억')."""
    from datetime import datetime
    from pathlib import Path

    from kafa.jsonstore import load_json
    if not client or not period:
        return
    with _LOCK:
        p = Path(internal) / LOG_FILE
        data = load_json(p, {})
        data.setdefault(str(client), {}).setdefault(str(period), []).append(
            {"what": what, "how": how, "rows": int(rows or 0), "file": Path(str(file or "")).name,
             "at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")})
        _save(p, data)


def log_finish(internal, client: str, classified, file: str) -> None:
    """반영(업로드본 만들기)을 그 파일에 든 달마다 — 수집과 같게."""
    months: dict[str, int] = {}
    for c in classified:
        s = c.source
        if s is not None:
            m = norm_date(f"{s.연도}-{s.일자}".strip("-"))[:7]
            if len(m) == 7:
                months[m] = months.get(m, 0) + 1
    for m, n in months.items():
        log_event(internal, client, m, "반영", how="업로드본 만들기", rows=n, file=file)


def move_rows(internal, client: str, old_name: str, moved: dict) -> None:
    """이미 넣은 파일을 달별로 나눌 때 — 그 파일의 줄 기록을 새 파일 · 새 행으로 옮긴다(moved: 원래 행 → (새 파일 이름, 새 행)).
    옮길 곳이 없는 줄(고르지 않은 달)은 버린다."""
    from kafa.jsonstore import load_json
    with _LOCK:
        p = _snap_path(internal, client)
        data = load_json(p, {})
        rec = data.pop(str(old_name), None)
        if not rec:
            return
        fresh: set = set()
        for ri, row in (rec.get("rows") or {}).items():
            try:
                to = moved.get(int(ri))
            except ValueError:
                to = None
            if not to:
                continue
            nf, ni = to
            if nf not in fresh:
                old_rec = data.pop(nf, None)
                if old_rec:                     # 같은 이름의 앞 기록(업로드본을 만들고 보관함으로 간 파일)은 다른 열쇠로 남긴다(검토 후속)
                    data[f"{nf}@{old_rec.get('at', '')}"] = old_rec
                data[nf] = {"stage": rec.get("stage"), "at": rec.get("at"), "rows": {}}
                fresh.add(nf)
            data[nf]["rows"][str(ni)] = row
        _save(p, data)


def merge_snapshot_file(src, dest, tag: str = "되살림") -> int:
    """휴지통의 줄 기록(src)을 지금 기록(dest)에 합친다 — 지금 것이 이기고, 겹치는 열쇠의 옛 것은 '열쇠@tag'로 함께 둔다(move_client 와
    같은 식 — 여섯 번째 써 보기 검토 뒤: 지금 기록이 있으면 휴지통 기록이 통째로 지워졌다). 옮긴 열쇠 수. src 는 지운다."""
    from pathlib import Path

    from kafa.jsonstore import load_json
    src, dest = Path(src), Path(dest)
    with _LOCK:
        a = load_json(src, {})
        b = load_json(dest, {}) if dest.exists() else {}
        n = 0
        for k, v in (a or {}).items():
            key = k
            if key in b:
                if b[key] == v:
                    continue
                key = f"{k}@{tag}"
                i = 2
                while key in b:
                    key = f"{k}@{tag}{i}"
                    i += 1
            b[key] = v
            n += 1
        _save(dest, b)
        src.unlink(missing_ok=True)
    return n


def move_client(internal, old: str, new: str, merge: bool = False) -> None:
    """수임처 이름 바꾸기 · 합치기 — 줄 기록 · 고친 뒤 파일 · 수집 기록을 따라 옮긴다."""
    import shutil
    from pathlib import Path

    from kafa.jsonstore import load_json
    internal = Path(internal)
    with _LOCK:
        po, pn = _snap_path(internal, old), _snap_path(internal, new)
        if po.exists():
            a = load_json(po, {})
            b = load_json(pn, {}) if pn.exists() else {}
            for k, v in a.items():
                b[k if k not in b else f"{k}@{old}"] = v
            _save(pn, b)
            po.unlink()
        do, dn = internal / SNAP_DIR / po.stem, internal / SNAP_DIR / pn.stem
        if do.is_dir():
            dn.mkdir(parents=True, exist_ok=True)
            for f in do.iterdir():
                if not (dn / f.name).exists():
                    shutil.move(str(f), str(dn / f.name))
            shutil.rmtree(do, ignore_errors=True)
        lp = internal / LOG_FILE
        log = load_json(lp, {})
        if old in log:
            mine = log.setdefault(new, {})
            for m, evs in log.pop(old).items():
                mine[m] = sorted(mine.get(m, []) + evs, key=lambda e: e.get("at", ""))
            _save(lp, log)


def events(internal, client: str, period: str) -> list[dict]:
    from pathlib import Path

    from kafa.jsonstore import load_json
    return list(((load_json(Path(internal) / LOG_FILE, {}).get(str(client)) or {}).get(str(period)) or []))
