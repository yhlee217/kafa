"""기록한 순서대로 다시 하기 — 사람이 한 번 받은 동작(클릭 · 다운로드)을 수임처마다 되풀이한다.

위하고 기초정보 화면(거래처등록 일반 · 금융 · 카드, 회사등록, 계정과목)의 selector 는 아무도 짐작해 넣지 않는다.
사람이 프로그램이 연 창에서 **한 수임처**의 엑셀을 직접 받으면(record_steps), 그 클릭들을 구조로 남겨 두고
(어느 요소 · 그 글자 · 다운로드가 일어난 단계), 다른 수임처에서 같은 순서로 다시 누른다(replay).

남기는 것: 요소의 태그 · id · class 경로 · 보이는 글자(회사명 · 사업자번호 · 긴 숫자는 지움 — inspect._safe_text) · 다운로드 표시.
입력값은 남기지 않는다(검색어에 실명이 들어갈 수 있다). 로그인 · 비밀번호는 다루지 않는다.
"""
from __future__ import annotations

import re
import time
from pathlib import Path

from kafa.fetch.inspect import _frames_of, _pages, _safe_text
from kafa.fetch.record import drain, install


class ReplayFailed(RuntimeError):
    """기록한 단계를 화면에서 찾지 못했다 — 화면이 바뀌었으면 다시 기록한다."""


_MASKED = "‹"
_DYNAMIC_ID = re.compile(r"\d{3,}|[0-9a-f]{8,}", re.I)   # 숫자 · 해시가 섞인 id 는 그때그때 바뀐다


def clean_step(e: dict, where: str = "") -> dict | None:
    """기록기가 넘긴 클릭 하나 → 남길 단계. 입력(change)은 남기지 않는다."""
    if e.get("type") != "click":
        return None
    text = _safe_text(str(e.get("text") or "").strip())
    attrs = {}
    for m in re.finditer(r'([\w:-]+)="([^"]*)"', str(e.get("attrs") or "")):
        k, v = m.group(1), m.group(2)
        if k in ("id", "class", "title", "aria-label", "name", "type", "role") and _MASKED not in _safe_text(v):
            attrs[k] = v[:50]
    return {"tag": str(e.get("tag") or "")[:20], "path": str(e.get("path") or "")[:160],
            "text": "" if _MASKED in text else text[:40], "attrs": attrs, "where": where, "download": False}


def record_steps(page, *, should_stop, on_event=None, seconds: float = 900.0, interval: float = 1.0,
                 sleep=time.sleep, now=time.monotonic) -> tuple[list[dict], list]:
    """사람이 받는 동안 클릭을 단계로 모은다 — should_stop() 이 참이 되거나 시간이 다 되면 끝.
    (단계들, 받은 파일 다운로드 객체들) — 다운로드 바로 앞 단계에 download=True."""
    say = on_event or (lambda _m: None)
    steps: list[dict] = []
    downloads: list = []
    hooked: set[int] = set()
    deadline = now() + seconds
    while now() < deadline and not should_stop():
        for pi, pg in enumerate(_pages(page)):
            if id(pg) not in hooked:
                hooked.add(id(pg))
                try:
                    pg.on("download", downloads.append)
                except Exception:  # noqa: BLE001 — 이벤트를 못 붙여도 기록은 계속
                    pass
            for fi, fr in enumerate(_frames_of(pg)):
                install(fr)
                for e in drain(fr):
                    st = clean_step(e, f"{pi}:{fi}")
                    if st:
                        steps.append(st)
                        say(f"{len(steps)}. {st['text'] or st['tag']}")
        while len([s for s in steps if s["download"]]) < len(downloads) and steps:
            last = next((s for s in reversed(steps) if not s["download"]), None)
            if last is None:
                break
            last["download"] = True                       # 이 클릭 바로 뒤에 파일이 내려왔다
            say(f"파일 받음 — {len(downloads)}개")
        sleep(interval)
    return steps, downloads


def trim(steps: list[dict]) -> list[dict]:
    """마지막 다운로드 뒤의 클릭은 버린다(받고 나서 창을 닫는 등)."""
    last = max((i for i, s in enumerate(steps) if s.get("download")), default=-1)
    return steps[:last + 1]


def _css_ok(sel: str) -> bool:
    return bool(sel) and not any(ch in sel for ch in "‹›\"'\\")


def selectors(step: dict) -> list[str]:
    """그 단계를 다시 찾을 후보들 — 바뀌지 않을 id, 글자, 마지막 경로 순서."""
    out = []
    fixed = step.get("selector")                    # 다듬을 때 사람(또는 클로드)이 적어 넣은 selector 가 먼저
    out += [str(x) for x in (fixed if isinstance(fixed, list) else [fixed]) if x]
    tag = step.get("tag") or "*"
    sid = (step.get("attrs") or {}).get("id", "")
    if sid and not _DYNAMIC_ID.search(sid) and re.fullmatch(r"[\w-]+", sid):
        out.append(f"#{sid}")
    text = step.get("text") or ""
    if text and len(text) <= 30 and '"' not in text:
        out.append(f'{tag}:text-is("{text}")')
        out.append(f':is(button, a, li, span, div, td):text-is("{text}")')
    for k in ("title", "aria-label"):
        v = (step.get("attrs") or {}).get(k, "")
        if v and '"' not in v:
            out.append(f'{tag}[{k}="{v}"]')
    path = step.get("path") or ""
    if _css_ok(path) and not _DYNAMIC_ID.search(path):
        out.append(path)
    return list(dict.fromkeys(out))


def _find(page, step: dict):
    """모든 탭 · 프레임에서(나중에 열린 탭부터) 보이는 첫 요소 — (탭, 프레임, 요소) 또는 None."""
    cands = selectors(step)
    for pg in reversed(_pages(page)):
        for fr in _frames_of(pg):
            for sel in cands:
                try:
                    el = fr.query_selector(sel)
                    if el is not None and (not hasattr(el, "is_visible") or el.is_visible()):
                        return pg, fr, el
                except Exception:  # noqa: BLE001 — 잘못된 selector · 로딩 중
                    continue
    return None


def replay(page, steps: list[dict], dest_dir: Path, *, timeout_ms: int = 20000, gap: float = 1.0,
           should_stop=lambda: False, on_step=None, sleep=time.sleep, now=time.monotonic) -> list[Path]:
    """기록한 단계를 차례로 누르고, 다운로드 단계에서 받은 파일을 dest_dir 에 저장한다. 받은 파일들을 돌려준다."""
    say = on_step or (lambda _m: None)
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    saved: list[Path] = []
    for i, step in enumerate(steps, start=1):
        if should_stop():
            break
        deadline = now() + timeout_ms / 1000
        hit = None
        while hit is None:
            hit = _find(page, step)
            if hit is not None or now() >= deadline or should_stop():
                break
            sleep(0.5)
        if hit is None:
            err = ReplayFailed(f"{i}번째 단계('{step.get('text') or step.get('tag')}')를 화면에서 찾지 못했습니다 — "
                               "화면이 바뀌었으면 '화면 기록'을 다시 해 주세요.")
            err.step = step
            raise err
        pg, _fr, el = hit
        say(f"{i}/{len(steps)} {step.get('text') or step.get('tag')}")
        if step.get("hover"):                         # 마우스를 올려야 펼쳐지는 메뉴
            try:
                el.hover()
                sleep(0.3)
            except Exception:  # noqa: BLE001
                pass
        if step.get("download"):
            with pg.expect_download(timeout=timeout_ms) as dl:
                el.click()
            name = Path(str(getattr(dl.value, "suggested_filename", "") or f"받은파일{i}.xlsx")).name
            dest = dest_dir / f"{len(saved) + 1:02d}_{name}"
            dl.value.save_as(str(dest))
            saved.append(dest)
        else:
            el.click()
        sleep(float(step.get("wait") or 0) + gap)       # 다음 화면이 늦게 뜨면 기록 파일에 wait(초)를 적는다
    return saved
