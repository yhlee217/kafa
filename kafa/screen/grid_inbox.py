"""위하고 표 읽기 파일 저절로 넣기 — 내려받기 폴더의 kafa_위하고표_*.json 을 kafa 가 가져간다(2026-12-19 사용자: "json을 자동으로 넣게끔").

콘솔 스크립트(kafa/fetch/wehago_read.js)가 받은 파일을 사람이 끌어다 놓지 않게 — 켜져 있는 동안 몇 초마다 본다.
- 수임처는 파일 안의 '열린 회사 사업자번호'로 찾는다(등록된 수임처 하나와 맞을 때만). 못 찾으면 그대로 두고 화면에 한 번 알린다.
- 어디에 넣을지는 스크립트를 복사한 곳(파일의 purpose): 대조표(compare) → 그 달 대조표 '고친 뒤'(그 달 처리 기록이 있을 때),
  그 밖(자료 넣기 · 대행사 조회) → 그 수임처 결제 카드 Code(_내부/대조/<수임처>/위하고표_<읽은 때>.json).
- 가져간 파일은 내려받기 폴더에서 지운다(거래처 이름이 들어 있다 — kafa 안 _내부 에만).
위하고 페이지가 kafa 로 직접 보내는 길은 쓰지 않는다(로컬 네트워크 허용 창 · kafa 서버를 바깥에 여는 일 — 설계 3-1).
"""
from __future__ import annotations

import logging
import os
import re
import time
from pathlib import Path

log = logging.getLogger("kafa.screen")
PATTERN = "kafa_위하고표_*.json"
KEEP = 50                                   # 화면 알림으로 남겨 둘 소식 수
EVERY = 3.0
SETTLE = 1.0                                # 내려받는 중일 수 있어 이만큼 지난 파일만


def _cfg(ctx) -> dict:
    from kafa.screen.actions import _wehago_fix_cfg
    return (_wehago_fix_cfg(ctx).get("bridge") or {})


def downloads_dir(ctx) -> Path:
    if ctx.downloads:
        return Path(ctx.downloads)
    d = str(_cfg(ctx).get("downloads") or "").strip()
    return Path(os.path.expandvars(os.path.expanduser(d))) if d else Path.home() / "Downloads"


def _event(ctx, kind: str, text: str, client: str = "", period: str = "") -> None:
    seq = (ctx.grid_events[-1]["id"] if ctx.grid_events else 0) + 1
    ctx.grid_events.append({"id": seq, "kind": kind, "text": text, "client": client, "period": period, "at": time.strftime("%H:%M")})
    del ctx.grid_events[:-KEEP]


def events(ctx, after: int = 0) -> dict:
    """화면이 몇 초마다 묻는다 — after 뒤의 소식."""
    return {"events": [e for e in ctx.grid_events if e["id"] > after]}


def scan_once(ctx, now: float | None = None) -> int:
    """한 번 훑기 → 넣은 파일 수. 넣지 못한 파일은 그대로 두고 같은 파일(이름 · 바뀐 때)에는 한 번만 알린다."""
    from kafa.screen import actions as a
    if _cfg(ctx).get("auto_import", True) is False:
        return 0
    d = downloads_dir(ctx)
    if not d.is_dir():
        return 0
    now = time.time() if now is None else now
    done = 0
    for f in sorted(d.glob(PATTERN)):
        try:
            st = f.stat()
        except OSError:
            continue
        if not f.is_file() or now - st.st_mtime < SETTLE or st.st_size > a.MAX_FILE:
            continue
        mark = (st.st_mtime, st.st_size)
        if ctx.grid_seen.get(f.name) == mark:
            continue                                        # 앞에서 넣지 못한 그대로의 파일
        try:
            raw = f.read_bytes()
            d_ = a._read_grid_json(raw)
        except (OSError, a.ActionError):
            ctx.grid_seen[f.name] = mark
            _event(ctx, "bad", f"'{f.name}' 을 위하고 표 읽기 파일로 읽지 못했습니다 — 콘솔 스크립트를 다시 붙여 넣어 받아 주세요.")
            continue
        theirs = re.sub(r"\D", "", str(d_.get("company_bizno") or ""))
        hits = [c["name"] for c in a.clients_overview(ctx) if theirs and re.sub(r"\D", "", str(c.get("bizno") or "")) == theirs]
        if len(hits) != 1:
            ctx.grid_seen[f.name] = mark
            _event(ctx, "unknown", (f"'{f.name}' — 열린 회사 사업자번호가 등록된 수임처와 맞지 않아 넣지 않았습니다. "
                                    "관리 › 수임처 상세에 사업자번호를 넣거나, 자료 넣기에서 그 수임처 줄에 끌어다 놓으세요.")
                   if not hits or not theirs else f"'{f.name}' — 같은 사업자번호의 수임처가 둘 이상이라 넣지 않았습니다(관리 › 수임처에서 확인).")
            continue
        folder = a._client_dir_name(hits[0])
        period = str(d_.get("period") or "")
        try:
            if d_.get("purpose") == "compare" and re.fullmatch(r"\d{4}-\d{2}", period) \
                    and a.compare_state(ctx, folder, period, self_compare=True).get("has_snapshot"):
                a._compare_after_grid(ctx, folder, period, f.name, raw)
                _event(ctx, "compare", f"{folder} {period[:4]}년 {int(period[5:])}월 대조표의 '고친 뒤'로 위하고 표를 넣었습니다.", folder, period)
            else:
                r = a._save_grid_read(ctx, folder, raw, d_)
                _event(ctx, "cards", f"{folder} — 위하고 표 {r['rows']}줄 · 결제 카드 {r['cards_in_file']}장(등록 카드와 맞는 것 "
                                     f"{r['cards_matched']}장)을 대행사 조회에 씁니다.", folder, period)
        except a.ActionError as e:
            ctx.grid_seen[f.name] = mark
            _event(ctx, "bad", f"'{f.name}' — {e}", folder, period)
            continue
        try:
            f.unlink()                                      # 거래처 이름이 든 파일 — kafa 안에만 둔다
        except OSError:
            log.info("위하고 표 읽기 파일을 지우지 못함(열려 있음?)")
        ctx.grid_seen.pop(f.name, None)
        done += 1
    return done


def loop(ctx, *, every: float = EVERY, sleep=time.sleep) -> None:
    while True:
        try:
            scan_once(ctx)
        except Exception:  # noqa: BLE001 — 한 번 깨져도 계속 본다
            log.exception("위하고 표 읽기 파일 넣기 실패")
        sleep(every)
