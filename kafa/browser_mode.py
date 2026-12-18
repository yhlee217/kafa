"""자동화 창(Playwright 로 연 Edge) 쓰기 — **기본 끔**(2026-12-17 사용자: "기본적으로 자동화 edge로 열지 않게끔 하자 모든 작업을").

자동화 창을 여는 문은 둘뿐이다 — 위하고 창(kafa/fetch/session.browser_page: 위하고 자동 받기 · 'W 위하고' · 화면 기록 · 예약 실행 ·
kafa-fetch · collect try-type/console)과 대행사 조회 창(kafa/lookup/pg_auto.BrowserSession: 대행사 조회 · kafa-lookup try/probe).
두 문이 여기서 묻고, 꺼져 있으면 열지 않는다. 위하고는 평소 Edge 에서 사람이 연다(콘솔 · 즐겨찾기 단추 길 — 설계
docs/proposals/위하고_반영_2단계_설계.md). 막기를 피하거나 속이는 길(브라우저 이름 · 자동화 표시 숨기기)은 쓰지 않는다.

켜는 곳: 관리 › 설정 › '자동화 창'(이 PC 의 ~/.kafa/browser.yaml — 수임처 속성 옆). 개발 · 명령 창에서는 환경변수
KAFA_AUTOMATION=1(켬) / 0(끔)이 파일보다 먼저다.
"""
from __future__ import annotations

import os
from pathlib import Path

ENV = "KAFA_AUTOMATION"
OFF_MESSAGE = ("자동화 창은 꺼 두었습니다 — 위하고 · 대행사 조회 화면은 평소 Edge 에서 직접 여세요. "
               "꼭 필요하면 관리 › 설정 › '자동화 창'에서 켤 수 있습니다.")


class AutomationOff(RuntimeError):
    """자동화 창이 꺼져 있어 열지 않았다."""


def settings_path() -> Path:
    from kafa.config_loader import local_clients_path
    return local_clients_path().with_name("browser.yaml")


def _env() -> bool | None:
    v = str(os.environ.get(ENV, "")).strip().lower()
    if v in ("1", "true", "on", "yes"):
        return True
    if v in ("0", "false", "off", "no"):
        return False
    return None


def automation_on() -> bool:
    """자동화 창을 열어도 되는지 — 환경변수 → 이 PC 설정 파일 → 기본 끔."""
    env = _env()
    if env is not None:
        return env
    import yaml
    try:
        data = yaml.safe_load(settings_path().read_text(encoding="utf-8")) or {}
    except (OSError, ValueError, yaml.YAMLError):          # 깨진 파일은 기본(끔)으로 — 화면 전체가 실패하지 않게
        return False
    return isinstance(data, dict) and data.get("automation_window") is True


def set_automation(on: bool) -> bool:
    """설정 파일에 남긴다(끄면 파일을 지운다 — 기본이 끔). 지금 적용되는 값을 돌려준다(환경변수가 있으면 그쪽)."""
    import yaml
    p = settings_path()
    if on:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(p.name + ".tmp")
        tmp.write_text("# 자동화 창(Playwright 로 연 Edge) 쓰기 — kafa 프로그램이 만든 파일(관리 › 설정 › 자동화 창)\n"
                       + yaml.safe_dump({"automation_window": True}, allow_unicode=True), encoding="utf-8")
        os.replace(tmp, p)
    else:
        p.unlink(missing_ok=True)
    return automation_on()


def require(what: str = "") -> None:
    """자동화 창을 열기 전에 — 꺼져 있으면 AutomationOff. 명령 창에서 부를 때를 위해 환경변수도 알린다."""
    if not automation_on():
        head = f"{what}: " if what else ""
        raise AutomationOff(f"{head}{OFF_MESSAGE} (명령 창에서는 {ENV}=1)")
