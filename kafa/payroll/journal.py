"""급여 2단계 — 위하고 일반전표의 그달 급여 전표 합계를 급여 맞추기의 '일반전표(급여 전표)' 칸으로.

위하고에서 kafa/fetch/wehago_payroll_journal.js 가 급여 전표 줄을 모양(쪽 · 계정 · 가린 적요)마다 더한 **합계만** 클립보드에 담고,
담당자가 kafa 급여 맞추기 칸에 붙여 넣는다. 여기서는 그 글을 읽어 줄 → 항목(config/payroll.yaml journal.lines)으로 나눈다.
AI 를 쓰지 않는다. 저장은 급여 맞추기의 '저장하고 맞춰 보기'(reconcile.save_month) — 여기서는 숫자만 돌려준다.
실화면 구조: docs/domain_notes.md 2026-12-19(그달 전표 하나 · 차변 사람마다 급여 · 대변 사람마다 미지급비용 · 예수금 하나에 적요로 항목마다).
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from kafa.payroll.people import settings


class JournalError(ValueError):
    pass


SCRIPT = Path(__file__).resolve().parents[1] / "fetch" / "wehago_payroll_journal.js"


def script(config_dir: str | None = None) -> str:
    """위하고 콘솔에 붙여 넣을 스크립트 — 설정(칸 이름 · 낱말)을 넣어서."""
    cfg = settings(config_dir).get("journal") or {}
    need = ("grid", "side_values", "voucher", "memo_accounts", "memo_words", "memo_anchor_words")
    if any(not cfg.get(k) for k in need):
        raise JournalError("급여 전표 읽기 설정(config/payroll.yaml journal)이 비어 있습니다.")
    body = {k: cfg[k] for k in need}
    return SCRIPT.read_text(encoding="utf-8").replace("__KAFA_CFG__", json.dumps(body, ensure_ascii=False))


def parse(text: str) -> dict:
    """붙여 넣은 글 → 결과 사전. 앞뒤에 다른 글이 섞여도 {...} 한 덩어리를 찾는다."""
    t = str(text or "").strip()
    i, j = t.find("{"), t.rfind("}")
    if i < 0 or j <= i:
        raise JournalError("붙여 넣은 글에서 일반전표 결과를 찾지 못했습니다 — 위하고 콘솔에서 스크립트를 실행한 뒤 바로 붙여 넣어 주세요.")
    try:
        data = json.loads(t[i:j + 1])
    except ValueError as e:
        raise JournalError("일반전표 결과를 읽지 못했습니다 — 한 줄을 통째로 복사해 붙여 넣어 주세요.") from e
    if not isinstance(data, dict) or data.get("kafa") != "payroll-journal" or not isinstance(data.get("lines"), list):
        raise JournalError("kafa 일반전표 읽기 결과가 아닙니다 — 급여 맞추기의 '위하고 일반전표 읽기(복사해 붙여넣기)'로 복사한 글을 쓰세요.")
    return data


def _has(text: str, words) -> bool:
    return any(w and w in text for w in words or [])


def classify(data: dict, config_dir: str | None = None) -> dict:
    """줄 → 항목 합계. 돌려줌: {values: {항목: 원}, other: [{side, name, memo, n, sum}], months, days, vouchers, rows, unbalanced}.
    규칙은 위에서부터 처음 맞는 것(쪽 · 계정 이름 낱말 · 적요 낱말). 맞는 것이 없는 줄은 other — 화면에 그대로 보인다(짐작해 넣지 않는다)."""
    rules = (settings(config_dir).get("journal") or {}).get("lines") or []
    items = set(((settings(config_dir).get("sources") or {}).get("journal") or {}).get("items") or {})
    values: dict[str, int] = {}
    other = []
    for ln in data.get("lines") or []:
        if not isinstance(ln, dict):
            continue
        side, name, memo = str(ln.get("side") or ""), str(ln.get("name") or ""), str(ln.get("memo") or "")
        try:
            amount = int(round(float(ln.get("sum") or 0)))
        except (TypeError, ValueError):
            raise JournalError("일반전표 결과의 금액을 읽지 못했습니다.") from None
        # 한 줄에 여러 항목(예: '갑근세/주민세예수') — 첫 규칙에 몰지 않고 '그 밖의 줄'로(2026-12-19 반박 검토)
        memo_items = {r.get("item") for r in rules if r.get("memo") and (not r.get("side") or r["side"] == side)
                      and (not r.get("account") or _has(name, r["account"])) and _has(memo, r["memo"])
                      and not (r.get("memo_not") and _has(memo, r["memo_not"]))}
        hit = None
        for r in rules if len(memo_items) <= 1 else []:
            if r.get("side") and r["side"] != side:
                continue
            if r.get("account") and not _has(name, r["account"]):
                continue
            if r.get("account_not") and _has(name, r["account_not"]):
                continue
            if r.get("memo") and not _has(memo, r["memo"]):
                continue
            if r.get("memo_not") and _has(memo, r["memo_not"]):
                continue
            hit = r.get("item")
            break
        if hit in items:
            values[hit] = values.get(hit, 0) + amount
        else:
            other.append({"side": "차변" if side == "debit" else "대변" if side == "credit" else "?", "name": name, "memo": memo,
                          "n": int(ln.get("n") or 0), "sum": amount})
    months = [str(m) for m in data.get("months") or [] if re.fullmatch(r"\d{4}-\d{2}", str(m))]
    return {"values": values, "other": other, "months": months, "days": [str(d) for d in data.get("days") or []],
            "vouchers": int(data.get("vouchers") or 0), "rows": int(data.get("rows") or 0), "unbalanced": int(data.get("unbalanced") or 0),
            "skipped": int(data.get("skipped") or 0)}


def read(text: str, month: str = "", config_dir: str | None = None) -> dict:
    """붙여 넣은 글 → 칸에 채울 값 + 알릴 것. month(급여 맞추기에서 보는 달)와 전표 달이 다르면 note."""
    got = classify(parse(text), config_dir)
    notes = []
    if len(got["months"]) > 1:                          # 여러 달 합계는 그달 칸에 넣지 않는다(채우지 않고 멈춤 — 2026-12-19 반박 검토)
        raise JournalError(f"여러 달({', '.join(got['months'])})의 급여 전표가 함께 읽혔습니다 — 위하고 일반전표에서 한 달만 조회해 다시 읽어 주세요.")
    if month and got["months"] and month not in got["months"]:
        raise JournalError(f"읽은 급여 전표의 달({got['months'][0]})이 지금 보는 귀속월({month})과 다릅니다 — 귀속월을 바꾸거나 위하고에서 그 달을 조회해 다시 읽어 주세요.")
    if got["skipped"]:
        notes.append(f"급여 계정 차변은 있지만 예수금 · 미지급 대변이 없는 전표 {got['skipped']}개는 넣지 않았습니다(일용 · 상여를 통장으로 바로 준 전표일 수 있음) — 지급총액 차이가 그 금액이면 그 전표 때문입니다.")
    if got["vouchers"] > 1:
        notes.append(f"급여로 보이는 전표가 {got['vouchers']}개라 모두 더했습니다(상여 · 다른 지급일 전표일 수 있음).")
    if got["unbalanced"]:
        notes.append(f"차변 합과 대변 합이 다른 전표가 {got['unbalanced']}개 있습니다 — 위하고에서 그 전표를 먼저 확인하세요.")
    if got["other"]:
        notes.append("항목으로 나누지 않은 줄: " + " · ".join(f"{o['side']} {o['name']}{' ' + o['memo'] if o['memo'] else ''}({o['n']}줄 {o['sum']:,}원)"
                                                       for o in got["other"]) + " — 맞추기에는 넣지 않았습니다. 차인지급 차이가 이 금액이면 그 줄 때문입니다.")
    return {**got, "notes": notes}
