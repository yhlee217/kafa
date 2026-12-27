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


def _intake_statuses(ctx) -> set[str]:
    """처리 자료로 바꿔도 되는 전표상태 이름 — 그 밖(확정제외 · 전표확정 · 중복전표 · 모르는 번호)이 그 달에 있으면 그 달을 바꾸지 않는다."""
    from kafa.screen.actions import _wehago_fix_cfg
    got = (_wehago_fix_cfg(ctx).get("grid") or {}).get("intake_statuses")
    return {str(x) for x in (got if got is not None else ["확정가능", "미추천"])}


def _debit_names(ctx, folder: str) -> tuple[dict, int, object]:
    """그 수임처 계정표 {코드: 이름} · 위하고 코드 배수 · 이름 → 코드(그 수임처 계정표로)."""
    from kafa.config_loader import using_client
    from kafa.desk import _names
    from kafa.rules.accounts import map_account_name_to_code
    from kafa.screen.actions import _wehago_fix_cfg
    scale = int(((_wehago_fix_cfg(ctx).get("grid") or {}).get("list") or {}).get("account_code_scale") or 0)
    with using_client(folder):
        names = _names(ctx.config_dir)

    def resolve(n):
        with using_client(folder):
            return getattr(map_account_name_to_code(str(n), config_dir=ctx.config_dir), "value", None)
    return names, scale, resolve


def to_rows(ctx, g: dict, month: str = "", folder: str = "") -> tuple[list, list[str]]:
    """표 읽기 → 다운로드본 모양의 줄들(reader 와 같은 속성 이름) · 못 바꾼 까닭(번호 · 칸 이름만 — 값 없음).
    month 를 주면 그 달 줄만 보고 바꾼다(다른 달의 전표확정 · 중복전표 번호 때문에 이 달을 막지 않게 — 검토).
    차변계정은 위하고 숨은 코드(debit_code ÷ 배수)가 그 수임처 계정표에 있으면 그 이름 — 이름만으로는 (제) · (판)이 갈릴 수 있다(검토)."""
    fields = set(g.get("fields") or [])
    missing = [f for f in NEED if fields and f not in fields]
    if missing:
        return [], [f"표 읽기에 없는 칸: {', '.join(missing)}(즐겨찾기 단추 · 도우미를 새 판으로)"]
    status, nts, types = _labels(ctx)
    allowed = _intake_statuses(ctx)
    names, scale, _resolve = _debit_names(ctx, folder) if folder else ({}, 0, None)
    ym = month.replace("-", "")
    unknown: dict[str, set] = {}
    out = []
    for r in g.get("rows") or []:
        d = re.sub(r"\D", "", str(r.get("date") or ""))
        if len(d) != 8:
            unknown.setdefault("일자", set()).add("?")
            continue
        if ym and not d.startswith(ym):
            continue
        st, nt, ty = _code(r.get("status")), _code(r.get("nts")), _code(r.get("type"))
        for what, code, table in (("전표상태", st, status), ("국세청", nt, nts), ("유형", ty, types)):
            if code not in table:
                unknown.setdefault(what, set()).add(code or "빈칸")
        if st in status and status[st] not in allowed:
            unknown.setdefault("처리 자료로 바꾸지 않는 전표상태", set()).add(status[st])
        debit = str(r.get("debit_name") or "")
        cd = re.sub(r"\D", "", str(r.get("debit_code") or ""))
        if scale and cd and int(cd) % scale == 0 and names.get(int(cd) // scale):
            debit = names[int(cd) // scale]                   # 위하고 코드가 가리키는 그 수임처 계정
        out.append(SimpleNamespace(
            연도=d[:4], 일자=f"{d[4:6]}-{d[6:8]}", code=str(r.get("vendor_code") or ""), 거래처=str(r.get("vendor") or ""), 구분="",
            품명=str(r.get("item") or ""), 공급가액=_num(r.get("supply")), 세액=_num(r.get("vat")), 비과세=_num(r.get("service")),
            합계=_num(r.get("total")), 국세청=nts.get(nt, ""), 업태=str(r.get("bizcond") or ""), 종목=str(r.get("bizcate") or ""),
            유형=types.get(ty, ""), 차변계정=debit, 대변계정=str(r.get("credit_name") or ""), 관리="",
            전표상태=status.get(st, ""), 사업자등록번호=_bizno(r.get("bizno"))))
    if unknown:
        return [], [(f"{k}: {', '.join(sorted(v)[:5])}" if k.startswith("처리 자료로") else f"모르는 {k} 번호 {', '.join('#' + c for c in sorted(v)[:5])}")
                    for k, v in unknown.items()]
    return out, []


PERSONAL_HOW = "개인카드"                   # 대표자 개인카드(위하고에 안 뜸) — 표 읽기와 겹칠 수 없다(검토)
PERSONAL_PREFIX = "개인카드_"


def _excel_file(name: str) -> bool:
    return FILE_MARK not in name and not name.startswith(PERSONAL_PREFIX)


def _has_month(f: Path, month: str) -> bool:
    from kafa.io_wehago.month_split import month_of
    from kafa.io_wehago.reader import read_download_xlsx
    try:
        return any(month_of(r) == month for r in read_download_xlsx(f))
    except Exception:  # noqa: BLE001 — 다른 모양 파일은 보지 않는다
        return False


def _excel_month(ctx, folder: str, month: str) -> str:
    """그 달이 엑셀로 들어온 적이 있나 → 까닭(없으면 ''). 수집 기록(2026-12-17 부터) · 처리 기록 · 받은자료 · **보관함(처리 끝난 원본 — 그 전 것도)**."""
    from kafa.screen import actions as a
    from kafa.wehago_compare import events
    paths = a._paths(ctx)
    got = [e for e in events(paths.internal, folder, month) if e.get("what") == "수집" and e.get("how") != PERSONAL_HOW]
    if any(e.get("how") != GRID_HOW for e in got):
        return "이 달은 엑셀로 넣은 자료가 있습니다"
    for f in a._waiting(paths.inbox / folder):
        if f.suffix.lower() == ".xlsx" and _excel_file(f.name) and _has_month(f, month):
            return "이 달 엑셀이 받은자료에 넣어져 있습니다"
    arch = paths.internal / "_archive" / folder
    if arch.is_dir():
        for f in sorted(arch.glob("*.xlsx")):
            if _excel_file(f.name) and _has_month(f, month):
                return "이 달은 엑셀로 처리한 자료가 있습니다"
    if not got and a.compare_state(ctx, folder, month, self_compare=True).get("has_snapshot"):
        return "이 달은 이미 처리한 자료가 있습니다"
    return ""


def grid_month(ctx, folder: str, month: str) -> bool:
    """그 달을 위하고 표 읽기로 넣은 적이 있나 — 엑셀을 그 달에 또 넣지 않게(자료 넣기가 묻는다)."""
    from kafa.screen import actions as a
    from kafa.wehago_compare import events
    return any(e.get("what") == "수집" and e.get("how") == GRID_HOW for e in events(a._paths(ctx).internal, folder, month))


def put_month(ctx, folder: str, g: dict, month: str) -> dict:
    """그 달 새 건만 받은자료에 → {new, dup, file} 또는 {skip: 까닭}. 잠금은 부르는 쪽(grid_inbox)이 쥐고 있다."""
    from kafa.io_wehago import month_split
    from kafa.io_wehago.reader import read_download_xlsx
    from kafa.jsonstore import load_json
    from kafa.screen import actions as a
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", month or ""):
        return {"skip": "달을 모릅니다"}
    rows, why = to_rows(ctx, g, month, folder)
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


def into_review(ctx, folder: str, g: dict, month: str) -> tuple[str, str, bool]:
    """put_month → (알림 종류, 글, 처리하기를 할까). 처리하기는 부르는 쪽이 **잠금을 놓은 뒤** 따로 한다(prepare_later —
    잠금을 쥔 채 오래 돌면 전표 검토 저장 · 대행사 조회 메모가 막힌다 — 검토)."""
    try:
        r = put_month(ctx, folder, g, month)
    except Exception as e:  # noqa: BLE001 — 결제 카드는 이미 넣었다 — 처리 자료만 못 넣었다고
        return "bad", f"{folder} — 위하고 표를 처리 자료로 바꾸지 못했습니다({type(e).__name__}) — 엑셀로 받아 넣어 주세요.", False
    ym = f"{month[:4]}년 {int(month[5:])}월" if len(month or "") == 7 else month
    if r.get("skip"):
        return "cards", f"{folder} {ym} — 처리 자료로는 넣지 않았습니다: {r['skip']}(결제 카드 · 바로잡을 건에만 씁니다).", False
    if not r.get("new"):
        return "cards", f"{folder} {ym} — 새 건이 없습니다" + (f"(이미 있는 {r['dup']}건)" if r.get("dup") else "") + ".", False
    head = f"{folder} {ym} — 위하고 표에서 새 건 {r['new']}건을 받은자료에 넣었습니다"
    if not auto_prepare(ctx):
        return "review", head + " — '처리하기'를 누르면 전표 검토가 열립니다.", False
    return "cards", head + " — 곧 처리하기를 합니다.", True


def prepare_later(ctx, folder: str, month: str, *, wait: float = 600.0, run=None) -> None:
    """잠금을 놓은 뒤 — 다른 작업(처리하기 · 업로드본 만들기 …)이 끝나기를 기다렸다가 그 수임처만 처리하기 → 알림 '전표 검토 열기'."""
    import time

    from kafa.screen.grid_inbox import _event
    ym = f"{month[:4]}년 {int(month[5:])}월" if len(month or "") == 7 else month
    if not ctx.lock.acquire(timeout=wait):
        _event(ctx, "review", f"{folder} {ym} — 넣은 자료를 처리하지 못했습니다(다른 작업이 길어짐) — '처리하기'를 눌러 주세요.", folder, month)
        return
    try:
        if run is None:
            from kafa.screen.server import run_prepare as run
        t0 = time.time()
        rep = run(ctx, client=folder)
        if isinstance(rep, dict) and rep.get("held"):     # 달별로 나누지 못한 파일이 있어 이 수임처는 처리하지 않았다
            why = "; ".join(f"{x.get('file')} — {x.get('why')}" for x in rep.get("failures") or [])[:300]
            _event(ctx, "review", f"{folder} {ym} — 처리하기는 하지 못했습니다(여러 달 파일을 나누지 못함: {why}) — 확인한 뒤 '처리하기'를 눌러 주세요.", folder, month)
            return
        n = rep.get("rows") if isinstance(rep, dict) else None
        _event(ctx, "review", f"{folder} {ym} — 처리했습니다 — 전표 검토에서 확인하세요" + (f"({n}건)" if isinstance(n, int) else "")
               + (f" · {int(time.time() - t0)}초" if time.time() - t0 >= 10 else "") + ".", folder, month)
    except Exception as e:  # noqa: BLE001 — 넣은 파일은 그대로 — 사람이 처리하기를 누르면 된다
        _event(ctx, "review", f"{folder} {ym} — 처리하기는 하지 못했습니다({type(e).__name__}) — '처리하기'를 눌러 주세요.", folder, month)
    finally:
        ctx.lock.release()
