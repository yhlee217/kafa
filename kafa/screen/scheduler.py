"""자동 실행 예약을 실제로 돌린다 — 프로그램이 켜져 있는 동안 30초마다(kafa/app.py 가 띄운다).

- 처리하기(prepare): 사람 없이 돈다. 다른 작업이 진행 중이면(화면에서 누른 처리하기 · 업로드본 만들기) 다음 차례로 미룬다.
- 위하고 자동 받기(collect): 위하고 창을 연다 — 로그인(이메일 인증)은 사람이 해야 해서 창이 열려 있을 때만
  (화면이 최근에 살아 있다고 알렸을 때) 연다. 아니면 '기다리는 예약'으로 남겨 홈 '먼저 할 것'에 '지금 하기'로 보인다.
- 꺼져 있던 동안의 예약은 켜질 때 한 번 따라잡는다(7일 안). 그보다 오래된 것은 건너뛴 것으로 적는다.
예약 · 결과는 kafa/schedule.py 의 schedule.json 에 남는다(마지막 때 · 결과 한 줄).
"""
from __future__ import annotations

import logging
import time
from datetime import datetime

log = logging.getLogger("kafa.scheduler")
EVERY = 30.0
SCREEN_ALIVE = 120.0          # 화면이 이만큼 안에 신호를 보냈으면 창이 열려 있는 것으로 본다


def _stamp(at: datetime) -> str:
    return at.strftime("%Y-%m-%d %H:%M")


def _prepare(ctx, run: dict) -> str:
    from kafa.screen.server import run_prepare
    clients = run.get("clients") or []
    lines = []
    for c in clients or [""]:
        r = run_prepare(ctx, client=c)
        if r.get("failures"):
            lines.append(f"{c or '전체'}: 문제 {len(r['failures'])}건")
        lines.append(f"{c + ' ' if c else ''}파일 {r.get('files', 0)}개 · {r.get('rows', 0)}행"
                     + (f" · 계정 없음 {r['unresolved']}" if r.get("unresolved") else ""))
    return " / ".join(lines)


def run_now(ctx, run: dict, *, now: datetime | None = None, at: datetime | None = None) -> str:
    """예약 하나를 지금 한다 → 결과 한 줄. 할 수 없으면(다른 작업 중 · 창이 닫혀 있음) RuntimeError — 기다리는 예약으로 남는다."""
    from kafa import schedule
    from kafa.screen import actions as a
    now = now or datetime.now()
    internal = a._paths(ctx).internal
    kind = run.get("kind")
    if kind == "prepare":
        if not ctx.lock.acquire(blocking=False):
            raise RuntimeError("다른 작업이 진행 중")
        try:
            result = _prepare(ctx, run)
        finally:
            ctx.lock.release()
    elif kind == "collect":
        r = a.collect_start(ctx, run.get("clients") or None, run.get("parts") or None, "")
        if r.get("plain"):                                 # 일반 브라우저의 위하고 — 사람 없이 닫지 않는다
            raise RuntimeError("위하고가 일반 브라우저로 켜져 있음 — 홈에서 '지금 하기'를 눌러 주세요")
        result = (f"켜져 있던 위하고 창에서 {r['count']}곳을 받습니다" if r.get("reused")
                  else f"위하고 창을 열었습니다 — 로그인하면 {r['count']}곳을 받습니다")
    else:
        raise RuntimeError("모르는 예약")
    schedule.update_run(internal, run["id"], last_run=_stamp(now), last_result=result, pending="",
                        last_due=_stamp(at) if at else run.get("last_due", ""),
                        **({"enabled": False} if (run.get("when") or {}).get("repeat") == "once" else {}))
    log.info("예약 실행 %s: %s", run["id"], result)
    return result


def tick(ctx, now: datetime | None = None) -> list[str]:
    """지금 할 예약을 한다 → 한 일의 줄들(기록 · 시험용)."""
    from kafa import schedule
    from kafa.screen import actions as a
    now = now or datetime.now()
    internal = a._paths(ctx).internal
    done = []
    for run, at, stale in schedule.due_runs(internal, now):
        if stale:
            schedule.update_run(internal, run["id"], last_due=_stamp(at), pending="",
                                last_result=f"{_stamp(at)} 예약은 프로그램이 꺼져 있어 건너뜀")
            done.append(f"{run['id']} 건너뜀")
            continue
        if run.get("kind") == "collect" and not a._automation():
            # 자동화 창이 꺼져 있으면(기본) 위하고 자동 받기 예약은 하지 않고 이번 차례를 넘긴다 — '기다림'으로 남기거나
            # 7일 뒤 '프로그램이 꺼져 있어 건너뜀'으로 잘못 적지 않게
            schedule.update_run(internal, run["id"], last_due=_stamp(at), pending="",
                                last_result=f"{_stamp(at)} 자동화 창을 꺼 두어 건너뜀 — 위하고에서 받아 자료 넣기로(관리 › 설정에서 켤 수 있음)")
            done.append(f"{run['id']} 건너뜀(자동화 창 꺼짐)")
            continue
        if run.get("kind") == "collect" and not (ctx.last_ping and time.time() - ctx.last_ping < SCREEN_ALIVE):
            if run.get("pending") != _stamp(at):
                schedule.update_run(internal, run["id"], pending=_stamp(at))
            continue                                       # 창이 닫혀 있다 — 홈에서 '지금 하기'
        try:
            done.append(run_now(ctx, run, now=now, at=at))
        except Exception as e:  # noqa: BLE001 — 다음 차례에 다시(다른 작업 중 · 위하고 창이 이미 열림)
            if run.get("pending") != _stamp(at):
                schedule.update_run(internal, run["id"], pending=_stamp(at), last_result=f"기다림 — {e}")
            log.info("예약 미룸 %s: %s", run.get("id"), e)
    return done


def loop(ctx, *, every: float = EVERY, sleep=time.sleep, first: float = 15.0) -> None:
    sleep(first)
    while True:
        try:
            tick(ctx)
        except Exception:  # noqa: BLE001 — 예약이 깨져도 프로그램은 계속
            log.exception("예약 확인 실패")
        sleep(every)
