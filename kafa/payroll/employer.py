"""4대보험 회사분 월말 전표(G5) — 담당자가 2025년에 넣던 모양 그대로(docs/domain_notes.md '정리 — 4대보험 회사분 월말 전표').

그 보수 달 말일, 보험마다 전표 하나. 거래처 = 공단, 적요 = 보험 이름.
  대변 미지급금 = 그 보험의 고지액 전체(건강은 건강 · 장기요양 두 줄)
  차변 예수금   = 근로자분(그달 급여 전표에 예수금으로 잡은 금액 — 건강은 장기요양 합쳐 한 줄, 산재는 없음)
  차변 회사분   = 고지액 − 근로자분 → 판관 사람 몫은 (판) 계정, 나머지는 현장(공사 · 제조) 계정
                  건강 · 고용 · 산재는 보험료, 연금은 세금과공과(계정 이름 · 공단 이름은 config/payroll.yaml employer)

금액은 급여 맞추기에 넣은 그 수임처 합계만 쓴다(사람별 금액 없음 — 판관 몫만 따로 칸). 계정 코드는 그 수임처 계정표에서
이름 + 구분으로 **완전히 같은 것만**(people.find_code) — 못 찾으면 그 달은 만들지 않는다(추측 금지).
위하고 일반전표 엑셀올리기 양식은 아직 실습 회사에서 확인 전이라, 파일은 담당자가 보고 넣는 '확인용' 표다.
"""
from __future__ import annotations

import calendar
import re
from pathlib import Path

from kafa.payroll import reconcile, store
from kafa.payroll.people import PayrollError, settings

KINDS = ("health", "pension", "employ", "accident")


def _cfg(config_dir: str | None) -> dict:
    cfg = settings(config_dir).get("employer") or {}
    if not cfg:
        raise PayrollError("설정(config/payroll.yaml)에 employer 가 없습니다.")
    return cfg


def _site_marker(client: str, config_dir: str | None) -> str:
    """판관이 아닌 사원들의 구분 접두 — 하나여야 한다(공사와 제조가 섞이면 나눌 기준이 없어 멈춘다)."""
    from kafa.io_wehago.account_sheet import band_marker
    marks = {band_marker(p["account"]) for p in store.load(client)["people"].values() if p.get("account") is not None}
    site = {m for m in marks if m and m != "(판)"}
    if len(site) > 1:
        raise PayrollError("사원의 계정이 제조 · 공사로 섞여 있어 현장 몫을 어느 계정에 넣을지 정할 수 없습니다 — 담당자께 확인해 주세요.")
    if site:
        return site.pop()
    return "(판)" if "(판)" in marks else ""          # 사원이 모두 판관이면 회사분도 모두 (판) 계정


def _code(client: str, names, marker: str, config_dir: str | None) -> tuple[int, str]:
    from kafa.payroll.people import account_table, find_code
    for n in names:
        c = find_code(client, n, marker, config_dir)
        if c is not None:
            return c, account_table(client, config_dir).get(c, marker + n)
    raise PayrollError(f"이 수임처 계정표에서 '{marker}{names[0]}' 계정을 찾지 못했습니다 — 수임처 상세 › 계정과목을 확인해 주세요.")


def _norm(t: str) -> str:
    return re.sub(r"\s+|\(주\)|㈜|주식회사", "", str(t or ""))


def _trade(trades, names) -> tuple[str, str]:
    """공단 거래처 코드 — 부른 쪽(화면)이 기초정보(거래처등록 일반)에서 넘긴 [{code, name}] 중 이름이 같은 것 하나만.
    못 찾으면 ('', 첫 이름). 기초정보 파일은 화면만 읽고, 이 모듈은 넘겨받기만 한다."""
    want = {_norm(n) for n in names}
    hits = {(str(v.get("code") or ""), str(v.get("name") or "")) for v in (trades or [])
            if isinstance(v, dict) and _norm(v.get("name")) in want and v.get("code")}
    if len(hits) == 1:
        return hits.pop()
    return "", str(names[0])


def _employee(vals: dict, cfg: dict, items) -> tuple[int, str]:
    """그 보험의 근로자분 — 그 보험의 항목이 **모두** 있는 출처 하나에서(급여 전표 예수금이 먼저 — 그 금액을 지워야 하므로,
    없으면 급여자료 공제). 어디에도 다 있지 않으면 (0, '') — 빠진 항목을 0 으로 보지 않는다(2026-12-20 반박 검토)."""
    for src in cfg.get("employee_from") or ["journal", "payroll"]:
        got = vals.get(src) or {}
        if all(i in got for i in items):
            return sum(int(got[i]) for i in items), str(src)
    return 0, ""


def month_end(month: str) -> int:
    y, m = (int(x) for x in month.split("-"))
    return calendar.monthrange(y, m)[1]


def skip_groups(skipped: list[dict]) -> list[dict]:
    """못 만든 보험 → 까닭이 같은 것끼리 [{labels, why, hint, need_people}] (차례 그대로)."""
    out: list[dict] = []
    for x in skipped or []:
        g = next((o for o in out if o["why"] == x.get("why")), None)
        if g is None:
            g = {"labels": [], "why": x.get("why", ""), "hint": "", "need_people": bool(x.get("need_people"))}
            out.append(g)
        g["labels"].append(str(x.get("label") or x.get("kind") or ""))
        if x.get("hint") and x["hint"] not in g["hint"]:
            g["hint"] = x["hint"]
    return out


def skipped_text(skipped: list[dict]) -> str:
    """'① 근로자분이 없습니다(건강보험 · 국민연금 · 고용보험) — … / ② …' — 한 덩어리 글로 세 번 되풀이되던 것(아홉 번째 써 보기 중간)."""
    marks = "①②③④⑤⑥⑦⑧⑨"
    gs = skip_groups(skipped)
    parts = []
    for i, g in enumerate(gs):
        head, _, tail = g["why"].partition(" — ")
        who = " · ".join(g["labels"]) + (f" — {g['hint']}" if g["hint"] else "")
        parts.append((marks[i] + " " if len(gs) > 1 and i < len(marks) else "") + f"{head}({who})" + (f" — {tail}" if tail else ""))
    return " / ".join(parts)


def build(client: str, month, config_dir: str | None = None, trades=None) -> dict:
    """그달 전표들 → {month, day, vouchers: [{kind, label, lines: [{side, code, account, trade_code, trade, memo, amount}]}],
    skipped: [{kind, label, why}], notes, employee_from}. 그달 전체를 못 만들 사정이면 PayrollError."""
    key = reconcile.month_key(month)
    cfg = _cfg(config_dir)
    vals = reconcile.get_month(client, key)
    bill = vals.get("bill") or {}
    if not bill:
        raise PayrollError(f"{key[:4]}년 {int(key[5:])}월 4대보험 고지(전체)를 먼저 넣어 주세요.")
    office = vals.get("office") or {}
    names = cfg.get("names") or {}
    site = _site_marker(client, config_dir)
    liab = _code(client, names.get("payable") or ["미지급금"], "", config_dir)
    wh = _code(client, names.get("withheld") or ["예수금"], "", config_dir)
    vouchers, skipped, notes, used_payroll = [], [], [], []
    no_trade: list[str] = []                           # 거래처 코드를 못 찾은 곳 — 보험마다 같은 줄이 네 번 나왔다(아홉 번째 써 보기 낮음)
    for kind in KINDS:
        spec = (cfg.get("kinds") or {}).get(kind) or {}
        label = str(spec.get("label") or kind)
        bill_parts = [(p, int(bill[p])) for p in (spec.get("bill") or [kind]) if bill.get(p)]
        if not bill_parts:
            skipped.append({"kind": kind, "label": label, "why": "고지액이 없습니다"})
            continue
        total = sum(a for _, a in bill_parts)
        emp_items = list(spec.get("employee") or [])
        worker, emp_src = _employee(vals, cfg, emp_items) if emp_items else (0, "")
        if emp_items and not emp_src:
            # 보험마다 같은 말 — 화면이 한 줄로 묶는다(아홉 번째 써 보기 중간: 같은 문장이 세 번). 건강의 덧말은 따로(hint)
            skipped.append({"kind": kind, "label": label, "need_employee": True,
                            "why": "근로자분이 없습니다 — 위 급여자료의 공제 칸이나 일반전표 예수금 칸을 넣어 주세요",
                            **({"hint": "건강보험은 건강 · 장기요양 둘 다 필요"} if len(emp_items) > 1 else {})})
            continue
        if emp_src == "payroll":
            used_payroll.append(label)
        company = total - worker
        off = int(office.get(kind) or 0)
        if company < 0:
            skipped.append({"kind": kind, "label": label, "why": f"근로자분({worker:,})이 고지액({total:,})보다 큽니다 — 고지 · 공제 숫자를 확인해 주세요"})
            continue
        if off < 0 or off > company:
            skipped.append({"kind": kind, "label": label, "why": f"판관 몫({off:,})이 회사분({company:,})보다 크거나 음수입니다"})
            continue
        if company - off and not site:
            # 메뉴 이름은 '사원'(여덟 번째 써 보기 낮음) — 화면은 같은 까닭을 한 줄로 묶고 [사원 넣기]를 붙인다(need_people)
            skipped.append({"kind": kind, "label": label, "need_people": True,
                            "why": "사원이 없어 회사분 계정(판관 · 현장)을 정하지 못했습니다 — 수임처 상세 › 사원에서 넣어 주세요"})
            continue
        if site == "(판)":                             # 모두 판관 — 판관 몫 칸과 상관없이 회사분 전체를 (판) 한 줄로
            off = 0
        try:
            exp_names = spec.get("account") or ["보험료"]
            exp_off = _code(client, exp_names, "(판)", config_dir) if off else None
            exp_site = _code(client, exp_names, site, config_dir) if company - off else None
        except PayrollError as e:
            skipped.append({"kind": kind, "label": label, "why": str(e)})
            continue
        tcode, tname = _trade(trades, spec.get("trade") or [label])
        memo = str(spec.get("memo") or label)
        part_memo = spec.get("part_memo") or {}            # 대변 줄마다 적요(장기요양 줄이 '건강보험료'였다 — 네 번째 써 보기 낮음)
        line = lambda side, acc, amt, m=None: {"side": side, "code": acc[0], "account": acc[1], "trade_code": tcode, "trade": tname,  # noqa: E731
                                               "memo": m or memo, "amount": int(amt)}
        lines = []
        if worker:
            lines.append(line("차변", wh, worker))
        if exp_off:
            lines.append(line("차변", exp_off, off))
        if exp_site:
            lines.append(line("차변", exp_site, company - off))
        for part, amt in bill_parts:
            lines.append(line("대변", liab, amt, str(part_memo.get(part) or "") or None))
        dr = sum(x["amount"] for x in lines if x["side"] == "차변")
        cr = sum(x["amount"] for x in lines if x["side"] == "대변")
        if dr != cr:                                   # 계산상 늘 같지만, 다르면 만들지 않는다
            skipped.append({"kind": kind, "label": label, "why": f"차변 {dr:,} · 대변 {cr:,} 이 다릅니다"})
            continue
        if not tcode:
            if tname not in no_trade:
                no_trade.append(tname)
        vouchers.append({"kind": kind, "label": label, "total": total, "worker": worker, "company": company,
                         "office": off, "lines": lines})
    if no_trade:
        notes.append(f"거래처 코드를 찾지 못한 곳: {' · '.join(no_trade)} — 위하고에서 넣을 때 고르세요.")
    from kafa.payroll.people import outside_chart
    outside = outside_chart(client, [x["code"] for v in vouchers for x in v["lines"]])
    if outside:                                        # 가져온 계정표에 없는 기본표 계정(여섯 번째 써 보기 낮음: 821 · 817 을 말없이 썼다)
        notes.append(f"이 수임처 계정표에 없는 기본표 계정을 썼습니다({' · '.join(str(c) for c in outside)}) — 위하고에 그 계정이 있는지 확인하고 넣으세요.")
    if site == "(판)" and vouchers:                    # 안내('비워 두면 전부 현장 계정')와 다르게 보이는 까닭(세 번째 써 보기 낮음)
        notes.append("사원이 모두 판관(8xx)이라 회사분을 모두 (판) 계정으로 넣었습니다.")
    if used_payroll:
        notes.append(f"{' · '.join(used_payroll)}: 근로자분을 급여자료 공제로 계산했습니다 — 급여 전표의 예수금과 다르면 예수금 잔액이 남습니다"
                     "(일반전표 칸을 채우면 그 금액으로 계산합니다).")
    return {"month": key, "day": month_end(key), "vouchers": vouchers, "skipped": skipped, "notes": notes,
            "employee_from": "payroll" if used_payroll else ("journal" if vouchers else "")}


def months_between(start, end) -> list[str]:
    a, b = sorted((reconcile.month_key(start), reconcile.month_key(end)))
    out, (y, m) = [], (int(a[:4]), int(a[5:]))
    while f"{y}-{m:02d}" <= b:
        out.append(f"{y}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
        if len(out) > 36:
            raise PayrollError("한 번에 36달까지 만들 수 있습니다.")
    return out


COLUMNS = ["월", "일", "번호", "구분", "계정코드", "계정과목", "거래처코드", "거래처명", "적요", "차변", "대변"]


def write_xlsx(results: list[dict], path: Path) -> Path:
    """확인용 표 — 달 · 보험마다 전표 번호(1부터, 위하고에서 넣으면 새 번호가 붙는다)."""
    from openpyxl import Workbook
    from openpyxl.styles import Font
    wb = Workbook()
    ws = wb.active
    ws.title = "4대보험 회사분"
    ws.append(COLUMNS)
    for c in ws[1]:
        c.font = Font(bold=True)
    for r in results:
        mm = int(r["month"][5:])
        for n, v in enumerate(r["vouchers"], 1):
            for x in v["lines"]:
                ws.append([mm, r["day"], n, x["side"], x["code"], x["account"], x["trade_code"], x["trade"], x["memo"],
                           x["amount"] if x["side"] == "차변" else None, x["amount"] if x["side"] == "대변" else None])
    for col, w in zip("ABCDEFGHIJK", (5, 5, 5, 6, 9, 18, 12, 18, 14, 14, 14)):
        ws.column_dimensions[col].width = w
    for row in ws.iter_rows(min_row=2, min_col=10, max_col=11):
        for c in row:
            c.number_format = "#,##0"
    import os
    import tempfile
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".kafa-", suffix=".xlsx", dir=path.parent)   # 두 번 눌러도 서로의 임시 파일을 건드리지 않게
    os.close(fd)
    try:
        wb.save(tmp)
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)
    return path
