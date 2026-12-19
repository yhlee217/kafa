"""위하고 표 읽기 → 받은자료 → 처리하기 → 전표 검토(2026-12-19 사용자: "그걸 자동으로 전표검토로 이어지게 해야하는거 아니야?").

표 읽기 파일(kafa_위하고표_….json)의 줄을 위하고 '신용카드' 다운로드본과 같은 모양(schema.INPUT_COLUMNS)으로 바꿔, 고른 달의 새 건만
1_받은자료/<수임처>/<yyyy>년<mm>월_위하고표.xlsx 로 넣고 그 수임처만 처리하기 — 엑셀을 받지 않아도 전표 검토가 열린다.

번호표(실화면 · 사용자 확인 — 추측 금지): 전표상태 · 국세청은 config/fetch/wehago_fix.yaml grid.status_labels · nts_labels,
유형은 config/rules.yaml vat_type_codes. 모르는 번호가 한 줄이라도 있으면 바꾸지 않는다(확정한 전표를 다시 올리거나 빠뜨리지 않게).

겹침(두 번 올리기)을 막는 차례:
- 그 달을 **엑셀로** 넣었거나(수집 기록의 how 가 표 읽기가 아님 · 받은자료의 표 읽기가 아닌 파일에 그 달 줄) 처리한 기록만 있고 수집 기록이 없으면
  넣지 않는다 — 엑셀과 표 읽기의 같은 거래를 글자까지 같게 맞춰 볼 수 없어서(이름 · 품명 · 번호 표기). 표 읽기로만 넣어 온 달은
  같은 변환이라 거래 키(dup_guard)가 같아 새 건만 더한다(month_split.pick).
- 신고 기간이 지난 달 · '위하고 올림' 표시한 달 · 아직 차례가 아닌 달은 넣지 않는다(자료 넣기와 같은 기준).
"""
from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace

GRID_HOW = "위하고 표 읽기"
FILE_MARK = "_위하고표"                  # 받은자료에 넣은 표 읽기 파일 이름 표시(엑셀로 넣은 파일과 가른다)
NEED = ("date", "vendor", "total", "type", "status", "nts")


def _labels(ctx) -> tuple[dict, dict, dict]:
    from kafa.config_loader import load_rules
    from kafa.screen.actions import _wehago_fix_cfg
    grid = _wehago_fix_cfg(ctx).get("grid") or {}
    status = {str(k): str(v) for k, v in (grid.get("status_labels") or {}).items()}
    nts = {str(k): str(v) for k, v in (grid.get("nts_labels") or {}).items()}
    types = {str(v): str(k) for k, v in (load_rules(ctx.config_dir).get("vat_type_codes") or {}).items()}
    return status, nts, types


def _code(v) -> str:
    s = str(v if v is not None else "").strip()
    return s[:-2] if s.endswith(".0") else s


def _bizno(v) -> str:
    d = re.sub(r"\D", "", str(v or ""))
    return f"{d[:3]}-{d[3:5]}-{d[5:]}" if len(d) == 10 else str(v or "").strip()


def _num(v):
    try:
        f = float(str(v).replace(",", ""))
    except (TypeError, ValueError):
        return 0
    return int(f) if f == int(f) else f


def to_rows(ctx, g: dict) -> tuple[list, list[str]]:
    """표 읽기 → 다운로드본 모양의 줄들(reader 와 같은 속성 이름) · 못 바꾼 까닭(번호 · 칸 이름만 — 값 없음)."""
    fields = set(g.get("fields") or [])
    missing = [f for f in NEED if fields and f not in fields]
    if missing:
        return [], [f"표 읽기에 없는 칸: {', '.join(missing)}(즐겨찾기 단추 · 도우미를 새 판으로)"]
    status, nts, types = _labels(ctx)
    unknown: dict[str, set] = {}
    out = []
    for r in g.get("rows") or []:
        d = re.sub(r"\D", "", str(r.get("date") or ""))
        if len(d) != 8:
            unknown.setdefault("일자", set()).add("?")
            continue
        st, nt, ty = _code(r.get("status")), _code(r.get("nts")), _code(r.get("type"))
        for what, code, table in (("전표상태", st, status), ("국세청", nt, nts), ("유형", ty, types)):
            if code not in table:
                unknown.setdefault(what, set()).add(code or "빈칸")
        out.append(SimpleNamespace(
            연도=d[:4], 일자=f"{d[4:6]}-{d[6:8]}", code=str(r.get("vendor_code") or ""), 거래처=str(r.get("vendor") or ""), 구분="",
            품명=str(r.get("item") or ""), 공급가액=_num(r.get("supply")), 세액=_num(r.get("vat")), 비과세=_num(r.get("service")),
            합계=_num(r.get("total")), 국세청=nts.get(nt, ""), 업태=str(r.get("bizcond") or ""), 종목=str(r.get("bizcate") or ""),
            유형=types.get(ty, ""), 차변계정=str(r.get("debit_name") or ""), 대변계정=str(r.get("credit_name") or ""), 관리="",
            전표상태=status.get(st, ""), 사업자등록번호=_bizno(r.get("bizno"))))
    if unknown:
        return [], [f"모르는 {k} 번호 {', '.join('#' + c for c in sorted(v)[:5])}" for k, v in unknown.items()]
    return out, []


def _excel_month(ctx, folder: str, month: str) -> str:
    """그 달이 엑셀로 들어온 적이 있나 → 까닭(없으면 '')."""
    from kafa.io_wehago.month_split import month_of
    from kafa.io_wehago.reader import read_download_xlsx
    from kafa.screen import actions as a
    from kafa.wehago_compare import events
    paths = a._paths(ctx)
    got = [e for e in events(paths.internal, folder, month) if e.get("what") == "수집"]
    if any(e.get("how") != GRID_HOW for e in got):
        return "이 달은 엑셀로 넣은 자료가 있습니다"
    if not got and a.compare_state(ctx, folder, month, self_compare=True).get("has_snapshot"):
        return "이 달은 이미 처리한 자료가 있습니다(엑셀로 넣은 것)"
    for f in a._waiting(paths.inbox / folder):
        if FILE_MARK in f.stem or f.suffix.lower() != ".xlsx":
            continue
        try:
            if any(month_of(r) == month for r in read_download_xlsx(f)):
                return "이 달 엑셀이 받은자료에 넣어져 있습니다"
        except Exception:  # noqa: BLE001 — 다른 모양 파일(개인카드 변환본 등)은 보지 않는다
            continue
    return ""


def put_month(ctx, folder: str, g: dict, month: str) -> dict:
    """그 달 새 건만 받은자료에 → {new, dup, file} 또는 {skip: 까닭}. 잠금은 부르는 쪽(grid_inbox)이 쥐고 있다."""
    from kafa.io_wehago import month_split
    from kafa.io_wehago.reader import read_download_xlsx
    from kafa.jsonstore import load_json
    from kafa.screen import actions as a
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", month or ""):
        return {"skip": "달을 모릅니다"}
    rows, why = to_rows(ctx, g)
    if why:
        return {"skip": " · ".join(why)}
    if not any(month_split.month_of(r) == month for r in rows):
        return {"skip": f"표에 {month[:4]}년 {int(month[5:])}월 거래가 없습니다"}
    paths = a._paths(ctx)
    tmp = paths.internal / f"_표읽기_{folder}.xlsx"
    month_split.write(rows, tmp)
    try:
        state = next((p["state"] for p in a._month_plan(ctx, folder, tmp.read_bytes(), month) if p["month"] == month), "")
        if state in ("filed", "done", "later"):
            return {"skip": {"filed": "부가세 신고 기간이 지난 달입니다", "done": "이미 위하고에 올렸다고 표시한 달입니다",
                             "later": "아직 처리할 차례가 아닌 달입니다"}[state]}
        why = _excel_month(ctx, folder, month)
        if why:
            return {"skip": why}
        back = read_download_xlsx(tmp)                         # 엑셀로 읽은 것과 같은 모양 — 거래 키(dup_guard)도 같다
    finally:
        tmp.unlink(missing_ok=True)
    inbox = paths.inbox / folder
    done = set(load_json(paths.internal / folder / "_state" / "dup.json", []) or [])
    waiting = []
    for f in a._waiting(inbox):
        try:
            waiting += read_download_xlsx(f)
        except Exception:  # noqa: BLE001
            continue
    out, new, dup = month_split.pick(back, month, done, waiting, config_dir=ctx.config_dir)
    if not new:
        return {"new": 0, "dup": dup}
    y, m = month.split("-")
    dest = inbox / f"{y}년{int(m):02d}월{FILE_MARK}.xlsx"
    n = 2
    while dest.exists():
        dest = inbox / f"{y}년{int(m):02d}월{FILE_MARK} ({n}).xlsx"
        n += 1
    month_split.write(out, dest)
    a._log_collect(paths, folder, {month: new}, GRID_HOW, dest.name)
    return {"new": new, "dup": dup, "file": dest.name}


def auto_prepare(ctx) -> bool:
    from kafa.screen.actions import _wehago_fix_cfg
    return (_wehago_fix_cfg(ctx).get("bridge") or {}).get("auto_prepare", True) is not False


def into_review(ctx, folder: str, g: dict, month: str) -> tuple[str, str]:
    """put_month + 그 수임처만 처리하기 → (알림 종류, 글). 종류: review(전표 검토로 이어짐) · cards(넣지 않음 — 까닭) · bad."""
    try:
        r = put_month(ctx, folder, g, month)
    except Exception as e:  # noqa: BLE001 — 결제 카드는 이미 넣었다 — 처리 자료만 못 넣었다고
        return "bad", f"{folder} — 위하고 표를 처리 자료로 바꾸지 못했습니다({type(e).__name__}) — 엑셀로 받아 넣어 주세요."
    ym = f"{month[:4]}년 {int(month[5:])}월" if len(month or "") == 7 else month
    if r.get("skip"):
        return "cards", f"{folder} {ym} — 처리 자료로는 넣지 않았습니다: {r['skip']}(결제 카드 · 고칠 목록에만 씁니다)."
    if not r.get("new"):
        return "cards", f"{folder} {ym} — 새 건이 없습니다" + (f"(이미 있는 {r['dup']}건)" if r.get("dup") else "") + "."
    head = f"{folder} {ym} — 위하고 표에서 새 건 {r['new']}건을 받은자료에 넣었습니다"
    if not auto_prepare(ctx):
        return "review", head + " — '처리하기'를 누르면 전표 검토가 열립니다."
    try:
        from kafa.screen.server import run_prepare
        rep = run_prepare(ctx, client=folder)
    except Exception as e:  # noqa: BLE001 — 넣은 파일은 그대로 — 사람이 처리하기를 누르면 된다
        return "review", head + f" — 처리하기는 하지 못했습니다({type(e).__name__}): '처리하기'를 눌러 주세요."
    n = rep.get("rows") if isinstance(rep, dict) else None
    return "review", head + " · 처리했습니다 — 전표 검토에서 확인하세요" + (f"({n}건)" if isinstance(n, int) else "") + "."
