"""Windows — kafa 가 연 탐색기 창을 앞으로(2026-12-16 사용자: 폴더를 열면 kafa 창 뒤에 떠서 열린 줄 몰랐다).

kafa 프로그램(콘솔 없는 kafa-app)은 앞에 있는 창(Edge 앱 창)의 프로세스가 아니라서, 연 창이 Windows 의
'다른 프로그램이 앞 창을 빼앗지 못하게' 규칙에 걸려 뒤에 뜬다. 그래서 연 뒤 새 탐색기 창을 찾아
Alt 키를 한 번 눌렀다 뗀 것으로 치고(그 규칙이 풀린다) 앞으로 가져온다. Windows 가 아니면 아무것도 하지 않는다.
"""
from __future__ import annotations

import sys
import threading
import time

EXPLORER_CLASSES = ("CabinetWClass", "ExploreWClass")


def _windows() -> dict[int, tuple[str, str]]:
    """보이는 최상위 창 {hwnd: (클래스, 제목)}."""
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    out: dict[int, tuple[str, str]] = {}
    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def each(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            cls = ctypes.create_unicode_buffer(64)
            user32.GetClassNameW(hwnd, cls, 64)
            title = ctypes.create_unicode_buffer(260)
            user32.GetWindowTextW(hwnd, title, 260)
            out[int(hwnd)] = (cls.value, title.value)
        return True
    user32.EnumWindows(proc(each), 0)
    return out


def bring_to_front(hwnd: int) -> bool:
    import ctypes
    user32 = ctypes.windll.user32
    VK_MENU, KEYUP, SW_RESTORE = 0x12, 0x0002, 9
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    user32.keybd_event(VK_MENU, 0, 0, 0)               # Alt 를 눌렀다 뗀 것으로 — 앞 창 바꾸기를 허락받는다
    user32.keybd_event(VK_MENU, 0, KEYUP, 0)
    ok = bool(user32.SetForegroundWindow(hwnd))
    user32.BringWindowToTop(hwnd)
    return ok


def _explorers(wins: dict) -> dict:
    return {h: t for h, (c, t) in wins.items() if c in EXPLORER_CLASSES}


def open_folder_front(path, *, wait: float = 4.0) -> None:
    """폴더를 탐색기로 열고, 뜨면 앞으로. 찾지 못해도(다른 이름 · 느린 PC) 열기는 된다."""
    import os
    if not sys.platform.startswith("win"):
        raise RuntimeError("Windows 전용")
    name = os.path.basename(str(path).rstrip("\\/")) or str(path)
    before = set(_explorers(_windows()))
    os.startfile(str(path))

    def follow():
        end = time.time() + wait
        while time.time() < end:
            time.sleep(0.15)
            try:
                now = _explorers(_windows())
            except Exception:  # noqa: BLE001
                return
            new = [h for h in now if h not in before]
            pick = next((h for h in new if now[h] == name), None) or (new[0] if new else None)
            if pick is None and time.time() > end - wait / 2:          # 이미 열려 있던 같은 폴더 창을 다시 쓴 경우
                pick = next((h for h, t in now.items() if t == name), None)
            if pick is not None:
                try:
                    bring_to_front(pick)
                except Exception:  # noqa: BLE001
                    pass
                return
    threading.Thread(target=follow, daemon=True).start()


# ── 일반 브라우저에 켜진 위하고 ──

BROWSER_CLASSES = ("Chrome_WidgetWin_1", "MozillaWindowClass")      # Edge · Chrome · 웨일 · 파이어폭스의 창


BROWSER_PROCESSES = ("msedge.exe", "chrome.exe", "whale.exe", "firefox.exe", "brave.exe", "opera.exe")


def _process_name(hwnd: int) -> str:
    """창을 만든 프로그램의 파일 이름(소문자) — 모르면 ''."""
    import ctypes
    from ctypes import wintypes
    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    h = kernel32.OpenProcess(0x1000, False, pid.value)          # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(520)
        n = wintypes.DWORD(520)
        if not kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
            return ""
        return buf.value.replace("/", "\\").rsplit("\\", 1)[-1].lower()
    finally:
        kernel32.CloseHandle(h)


def browser_windows(words, processes=BROWSER_PROCESSES, *, exclude=("Claude",), wins=None, proc=None) -> list[tuple[int, str]]:
    """제목에 words 중 하나가 든 **브라우저 프로그램**의 창 [(hwnd, 제목)] — 지금 보이는 탭의 제목만 알 수 있다.
    창 종류(Chrome_WidgetWin_1)만으로는 안 된다: Claude · 슬랙 · VS Code 같은 앱도 같은 종류라, 제목에 'Wehago' 가 든 Claude 대화 창을
    위하고 창으로 알고 닫은 일이 있다(2026-12-16). 그래서 창을 만든 프로그램 이름(msedge.exe …)까지 본다. Windows 가 아니면 []."""
    if wins is None and not sys.platform.startswith("win"):
        return []
    # 제목 글자는 대소문자까지 그대로 본다 — 위하고 화면의 제목은 'WEHAGO'. 'Wehago 세션 - Claude' 같은 브라우저 탭(claude.ai)은
    # 걸리지 않게 하고, exclude 글자가 든 제목은 아예 보지 않는다(2026-12-16 검토)
    words = [str(w) for w in words or () if str(w).strip()]
    skip = [str(x).lower() for x in exclude or () if str(x).strip()]
    allowed = {str(x).lower() for x in processes or ()}
    proc = proc or _process_name
    try:
        wins = wins if wins is not None else _windows()
    except Exception:  # noqa: BLE001
        return []
    out = []
    for h, (c, t) in wins.items():
        if c not in BROWSER_CLASSES or not any(w in t for w in words) or any(x in t.lower() for x in skip):
            continue
        try:
            name = proc(h)
        except Exception:  # noqa: BLE001 — 프로그램을 모르면 닫지 않는다
            continue
        if name in allowed:
            out.append((h, t))
    return out


def close_windows(hwnds) -> int:
    """창 닫기(사람이 ✕ 를 누른 것과 같다 — 그 브라우저 창의 다른 탭도 닫힌다). 닫으라고 보낸 수."""
    if not sys.platform.startswith("win"):
        return 0
    import ctypes
    WM_CLOSE = 0x0010
    n = 0
    for h in hwnds:
        if ctypes.windll.user32.PostMessageW(int(h), WM_CLOSE, 0, 0):
            n += 1
    return n
