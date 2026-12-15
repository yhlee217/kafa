"""위하고 신용카드 매입 자료 받기 — 프로그램의 '위하고에서 자동으로 받기'에서 수임처마다.

예전 감독형 수집기(kafa/fetch/wehago.py — 2026-08 실화면 기록으로 맞춘 것)를 그대로 쓴다:
회계 화면에서 '신용카드'로 들어가(_ensure_ledger_screen) 구분 '2. 매입' · 조회 · 표 우클릭 '엑셀변환'(fetch_one).
그 화면은 기간이 기수 전체(1월~12월)라 **한 해 치가 한 파일**로 온다 — 고른 달만 떼어 넣는 일은 부른 쪽이 한다
(kafa/io_wehago/month_split.py, actions._save_card_month).
"""
from __future__ import annotations

import time
from pathlib import Path


def run_card(page, client: str, dest: Path, cfg: dict, *, sleep=time.sleep, say=None) -> Path | None:
    """그 수임처의 신용카드 매입 엑셀(한 해 치)을 dest 에 받는다. 자료가 없으면 None."""
    from kafa.fetch.plan import DownloadTask
    from kafa.fetch.wehago import NoData, _ensure_ledger_screen, fetch_one, pick_page
    say = say or (lambda _m: None)

    def P():
        try:
            return pick_page(page, cfg, want="ledger")
        except Exception:  # noqa: BLE001
            return page
    _ensure_ledger_screen(P, cfg, sleep, say)
    task = DownloadTask(client=client, period="whole", here=True)      # 수임처를 열고 확인하는 일은 이미 했다
    try:
        return fetch_one(P(), cfg, task, Path(dest), on_step=say, resolve=P, sleep=sleep)
    except NoData as e:
        say(f"자료 없음: {e}")                  # 왜 없다고 봤는지(자료 없음 문구 · 표가 안 그려짐 · 건수 0) — 화면 · 진행 기록에
        return None
