"""Windows — kafa 창을 작업 표시줄에서 'Edge' 가 아니라 'kafa 세무' 로(2026-12-16 사용자: 우클릭하면 Edge 가 보인다).

kafa 창은 Edge 앱 창(msedge --app=…)이라 작업 표시줄이 Edge 무리로 묶고, 우클릭 목록에 Microsoft Edge · 새 창 ·
InPrivate 창이 보인다. 창이 뜨면 그 창의 셸 속성(AppUserModelID · 다시 열기 명령 · 이름 · 아이콘)을 kafa 것으로 바꾼다 —
작업 표시줄이 kafa 를 따로 묶고, 우클릭에는 'kafa 세무'(누르면 kafa-app.exe)만 보인다. 고정하면 kafa-app.exe 가 고정된다.
Windows 가 아니거나 실패하면 아무것도 하지 않는다(창은 그대로 뜬다).
"""
from __future__ import annotations

import sys
import threading
import time
import uuid

APP_ID = "kafa.desk.app"
TITLE = "kafa 세무"
_FMT = "{9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3}"       # PKEY_AppUserModel_* 의 fmtid
PID_RELAUNCH_COMMAND, PID_RELAUNCH_ICON, PID_RELAUNCH_NAME, PID_ID = 2, 3, 4, 5
IID_IPROPERTYSTORE = "{886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99}"
VT_LPWSTR = 31


def _com():
    import ctypes
    from ctypes import wintypes

    class GUID(ctypes.Structure):
        _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD),
                    ("Data4", ctypes.c_ubyte * 8)]

    class PROPERTYKEY(ctypes.Structure):
        _fields_ = [("fmtid", GUID), ("pid", wintypes.DWORD)]

    class PROPVARIANT(ctypes.Structure):                 # vt + 예약 3칸 + 값(문자열 포인터) — 크기를 맞추는 빈 칸 하나
        _fields_ = [("vt", wintypes.USHORT), ("r1", wintypes.WORD), ("r2", wintypes.WORD), ("r3", wintypes.WORD),
                    ("pwszVal", ctypes.c_wchar_p), ("pad", ctypes.c_void_p)]

    def guid(text: str) -> GUID:
        u = uuid.UUID(text)
        g = GUID(u.time_low, u.time_mid, u.time_hi_version)
        for i, b in enumerate(u.bytes[8:]):
            g.Data4[i] = b
        return g
    return ctypes, wintypes, GUID, PROPERTYKEY, PROPVARIANT, guid


def set_window_identity(hwnd: int, *, app_id: str, relaunch: str, name: str, icon: str) -> None:
    """창 하나의 셸 속성을 바꾼다(SHGetPropertyStoreForWindow → IPropertyStore.SetValue · Commit)."""
    ctypes, wintypes, GUID, PROPERTYKEY, PROPVARIANT, guid = _com()
    ctypes.windll.ole32.CoInitialize(None)
    store = ctypes.c_void_p()
    iid = guid(IID_IPROPERTYSTORE)
    fn = ctypes.windll.shell32.SHGetPropertyStoreForWindow
    fn.argtypes = [wintypes.HWND, ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p)]
    fn.restype = ctypes.HRESULT
    fn(hwnd, ctypes.byref(iid), ctypes.byref(store))
    vtbl = ctypes.cast(ctypes.cast(store, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
    set_value = ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, ctypes.POINTER(PROPERTYKEY),
                                   ctypes.POINTER(PROPVARIANT))(vtbl[6])
    commit = ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p)(vtbl[7])
    release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtbl[2])
    fmt = guid(_FMT)
    try:
        # 다시 열기 속성을 먼저, ID 를 마지막에(ID 가 바뀔 때 작업 표시줄이 속성을 읽는다)
        for pid, value in ((PID_RELAUNCH_COMMAND, relaunch), (PID_RELAUNCH_NAME, name),
                           (PID_RELAUNCH_ICON, icon), (PID_ID, app_id)):
            pv = PROPVARIANT(VT_LPWSTR, 0, 0, 0, value, None)
            set_value(store, ctypes.byref(PROPERTYKEY(fmt, pid)), ctypes.byref(pv))
        commit(store)
    finally:
        release(store)


def relaunch_command() -> tuple[str, str]:
    """(다시 열기 명령, 아이콘) — 콘솔 없는 kafa-app.exe 가 있으면 그것, 없으면 파이썬으로."""
    from pathlib import Path
    exe = Path(sys.executable).parent / "kafa-app.exe"
    ico = Path(__file__).resolve().parent / "screen" / "kafa.ico"
    cmd = f'"{exe}"' if exe.exists() else f'"{sys.executable}" -m kafa.app'
    return cmd, f"{ico},0"


def brand_app_window(*, wait: float = 20.0, title: str = TITLE, finder=None, setter=None, sleep=time.sleep) -> threading.Thread:
    """kafa 창(제목 'kafa 세무' 인 브라우저 창)이 뜨면 kafa 로 묶는다 — 뒤에서(창 열기를 기다리지 않게)."""
    def find():
        from kafa.winfocus import BROWSER_CLASSES, _windows
        return [h for h, (c, t) in _windows().items() if c in BROWSER_CLASSES and t.strip() == title]
    finder = finder or find
    setter = setter or set_window_identity

    def work():
        cmd, icon = relaunch_command()
        done: set = set()
        end = time.monotonic() + wait
        while time.monotonic() < end:
            try:
                hwnds = [h for h in finder() if h not in done]
            except Exception:  # noqa: BLE001
                hwnds = []
            for h in hwnds:
                try:
                    setter(h, app_id=APP_ID, relaunch=cmd, name=title, icon=icon)
                    done.add(h)
                except Exception:  # noqa: BLE001 — 못 바꿔도 창은 그대로
                    done.add(h)
            if done:
                return
            sleep(0.3)
    t = threading.Thread(target=work, daemon=True)
    t.start()
    return t


def edge_path():
    """이 PC 의 msedge.exe(없으면 None) — kafa 창(app.py)과 같은 곳에서 찾는다."""
    import os
    from pathlib import Path
    env = os.environ
    for root in (env.get("ProgramFiles(x86)"), env.get("ProgramFiles"), env.get("LOCALAPPDATA")):
        if root:
            exe = Path(root) / r"Microsoft\Edge\Application\msedge.exe"
            if exe.exists():
                return exe
    return None


def open_in_edge(url: str, *, popen=None, find=None) -> bool:
    """위하고 같은 바깥 화면을 **평소 Edge 의 보통 탭**으로 연다(--app 아님 · 자동화 아님 · 기본 프로필). 기본 브라우저가 크롬이어도
    kafa 창(Edge)과 같은 프로필에 즐겨찾기 단추 · 도우미 · 사이트 허용이 남게(설계 docs/proposals/위하고_반영_2단계_설계.md 2-4 C).
    Windows 가 아니거나 Edge 가 없으면 False(부르는 쪽이 기본 브라우저로)."""
    if not sys.platform.startswith("win") and popen is None:
        return False
    exe = (find or edge_path)()
    if not exe:
        return False
    import subprocess
    try:
        (popen or subprocess.Popen)([str(exe), url])
    except OSError:
        return False
    return True

