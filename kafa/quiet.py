"""명령 프로그램(git · pip · powershell …)을 창 없이 실행한다.

Windows 에서 kafa-app(창 없는 프로그램)이 콘솔 프로그램을 부르면, 부를 때마다 검은 cmd 창이 떴다 사라진다
(사용자: "cmd 가 꺼졌다 켜졌다를 반복", 2026-12-12). subprocess.run/Popen 에 `**hidden()` 을 붙인다.
Windows 가 아니면 아무것도 붙이지 않는다.
"""
from __future__ import annotations

import subprocess
import sys

CREATE_NO_WINDOW = 0x08000000


def hidden() -> dict:
    if not sys.platform.startswith("win"):
        return {}
    kw: dict = {"creationflags": CREATE_NO_WINDOW}
    info_cls = getattr(subprocess, "STARTUPINFO", None)
    if info_cls is not None:
        si = info_cls()
        si.dwFlags |= getattr(subprocess, "STARTF_USESHOWWINDOW", 1)
        si.wShowWindow = 0                         # SW_HIDE
        kw["startupinfo"] = si
    return kw
