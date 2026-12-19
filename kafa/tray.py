"""알림 영역(작업 표시줄 오른쪽 아래) kafa 아이콘 — 창을 닫아도 kafa 가 남아 있고, 아이콘 메뉴로 열기 · 다시 시작 · 끝내기.

2026-12-19 사용자: "작업관리자 우측 하단에 옵션으로 남을 수 있게". 창을 닫으면 10분 뒤 저절로 꺼지던 것은 아이콘이 있는 동안 하지 않는다
(끄려면 아이콘 › 끝내기). 아이콘을 못 띄우면(Windows 가 아님 · pystray 가 없음) 예전처럼 창을 닫으면 꺼진다.
pystray 는 Windows 에서만 설치한다(pyproject — sys_platform 표시). 메뉴는 kafa/app.py 가 넘긴 함수만 부른다.
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

log = logging.getLogger("kafa.app")
ICON = Path(__file__).resolve().parent / "screen" / "kafa.ico"
TITLE = "kafa 세무 — 창을 닫아도 여기에 남습니다(우클릭: 열기 · 다시 시작 · 끝내기)"


class Tray:
    """띄운 아이콘 — stop() 으로 내린다(프로그램이 끝날 때 · 다시 시작할 때 아이콘이 남지 않게)."""

    def __init__(self, icon):
        self.icon = icon

    def notify(self, message: str, title: str = "kafa") -> None:
        try:
            self.icon.notify(message, title)
        except Exception:  # noqa: BLE001 — 알림을 못 띄워도 그만
            log.info("알림 영역 알림을 띄우지 못함")

    def stop(self) -> None:
        try:
            self.icon.stop()
        except Exception:  # noqa: BLE001 — 이미 내려갔다
            pass


def menu_items(open_window, restart, quit_app) -> list[tuple[str, object, bool]]:
    """(글, 할 일, 두 번 눌렀을 때의 기본) — 시험에서 그대로 본다."""
    return [("kafa 열기", open_window, True), ("다시 시작", restart, False), ("끝내기", quit_app, False)]


def start(open_window, restart, quit_app, *, platform: str | None = None, loader=None) -> Tray | None:
    """아이콘을 띄운다 → Tray, 못 띄우면 None(창을 닫으면 꺼지는 예전 방식).
    loader: 시험용 — pystray 대신 (Icon, Menu, MenuItem, Image.open) 넷을 돌려준다."""
    if not (platform or sys.platform).startswith("win") and loader is None:
        return None
    try:
        if loader is not None:
            Icon, Menu, MenuItem, open_image = loader()
        else:
            import pystray
            from PIL import Image
            Icon, Menu, MenuItem, open_image = pystray.Icon, pystray.Menu, pystray.MenuItem, Image.open
        image = open_image(str(ICON))

        def act(fn):
            def run(icon=None, item=None):
                try:
                    fn()
                except Exception:  # noqa: BLE001 — 메뉴 하나가 실패해도 아이콘은 남는다
                    log.exception("알림 영역 메뉴 실패")
            return run

        menu = Menu(*[MenuItem(text, act(fn), default=default) for text, fn, default in menu_items(open_window, restart, quit_app)])
        icon = Icon("kafa", image, TITLE, menu)
        icon.run_detached()
        log.info("알림 영역 아이콘을 띄움")
        return Tray(icon)
    except Exception as e:  # noqa: BLE001 — 없으면 예전처럼
        log.info("알림 영역 아이콘을 띄우지 못함: %s", type(e).__name__)
        return None
