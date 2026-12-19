"""kafa 프로그램 실행기 — 바탕화면 아이콘이 부르는 것(콘솔 창·배치 파일 없음).

    kafa-app [--base 폴더] [--port 8765] [--no-window] [--no-update]
    kafa-app --make-shortcut          바탕화면에 'kafa 세무' 아이콘을 만든다(Windows)

- 이미 떠 있으면(같은 포트에 kafa 가 있으면) 새로 띄우지 않고 창만 다시 연다.
- 창은 Edge(없으면 Chrome)의 앱 창 모드로 연다 — 주소창 없는 프로그램 창. 둘 다 없으면 기본 브라우저.
- 창을 닫으면 화면의 신호(/api/ping)가 끊기고, 10분 뒤 프로그램이 스스로 꺼진다(절전에서 깨어나면 다시 기다린다).
- 콘솔이 없으니 문제는 kafa 폴더의 _내부/kafa-app.log 에 남긴다(거래처 이름은 쓰지 않는다).
- 켜질 때 배포본(CI 를 통과한 stable)에 새 버전이 있으면 받아 적용한 뒤 켠다(kafa/update.py).
  켜져 있는 동안 화면의 '업데이트'를 누르면 받아서 프로그램을 다시 시작한다(창은 그대로).

[project.gui-scripts] 의 kafa-app 은 Windows 에서 콘솔 없이 뜨는 kafa-app.exe 가 된다.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

DEFAULT_PORT = 8765
IDLE_SECONDS = 600         # 창을 닫은 뒤 이만큼 신호가 없으면 끈다(절전 · 창 최소화로 신호가 늦어도 꺼지지 않게 넉넉히)
FIRST_SECONDS = 600        # 창이 끝내 안 열려 신호가 한 번도 없으면 이만큼 뒤에 끈다
SHORTCUT_NAME = "kafa 세무"

log = logging.getLogger("kafa.app")


def find_running(port: int, timeout: float = 1.0) -> dict | None:
    """그 포트에 이미 kafa 프로그램이 떠 있으면 그 정보를, 아니면 None."""
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/ping")
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read() or b"{}")
        return data if data.get("app") == "kafa" else None
    except (OSError, ValueError):
        return None


def should_stop(now: float, started: float, last_ping: float, *,
                idle: float = IDLE_SECONDS, first: float = FIRST_SECONDS) -> bool:
    """끌 때인가 — 신호가 있다가 끊겼거나, 처음부터 한 번도 없었거나."""
    if last_ping:
        return now - last_ping > idle
    return now - started > first


def resumed_from_sleep(now: float, last_tick: float, step: float) -> bool:
    """감시가 한참 멈췄다(컴퓨터가 잠들었다 깨어남) — 그동안 신호가 없던 건 창을 닫아서가 아니다."""
    return now - last_tick > step * 6


def _app_browsers() -> list[Path]:
    env = os.environ
    roots = [env.get("ProgramFiles(x86)"), env.get("ProgramFiles"), env.get("LOCALAPPDATA")]
    rel = [r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe"]
    return [Path(root) / r for r in rel for root in roots if root]


def open_window(url: str) -> str:
    """프로그램 창을 연다. 어떻게 열었는지 돌려준다(기록용)."""
    if sys.platform.startswith("win"):
        for exe in _app_browsers():
            if exe.exists():
                subprocess.Popen([str(exe), f"--app={url}", "--start-maximized"])
                try:                                   # 작업 표시줄에서 Edge 가 아니라 'kafa 세무' 로(kafa/winapp.py)
                    from kafa.winapp import brand_app_window
                    brand_app_window()
                except Exception:  # noqa: BLE001
                    pass
                return exe.stem
    webbrowser.open(url)
    return "browser"


def _setup_log(base: Path) -> None:
    """콘솔이 없으니 kafa 폴더의 _내부/kafa-app.log 에 남긴다(화면 서버의 예기치 못한 오류 포함)."""
    target = base / "_내부" / "kafa-app.log"
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        handler = logging.FileHandler(target, encoding="utf-8")
    except OSError:
        return
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    for name in ("kafa.app", "kafa.screen"):
        lg = logging.getLogger(name)
        lg.setLevel(logging.INFO)
        if not any(getattr(h, "baseFilename", None) == handler.baseFilename for h in lg.handlers):
            lg.addHandler(handler)


def spawn_again(base: Path, port: int) -> None:
    """업데이트 뒤 다시 시작 — 창은 열어 두고(화면이 다시 붙는다) 프로그램만 새로 띄운다. 콘솔 창 없이."""
    flags = 0
    if sys.platform.startswith("win"):
        flags = 0x00000008 | 0x00000200 | 0x08000000   # DETACHED_PROCESS · NEW_PROCESS_GROUP · NO_WINDOW
    subprocess.Popen([sys.executable, "-m", "kafa.app", "--base", str(base), "--port", str(port),
                      "--no-window", "--no-update"], creationflags=flags, close_fds=True)


def watch_updates(ctx, updater, *, first: float = 60.0, every: float | None = None, sleep=time.sleep) -> None:
    """켜져 있는 동안에도 새 버전을 확인한다 — 창을 계속 열어 두면(절전 뒤에도 켜져 있다) 켜질 때 업데이트가 영영 안 돈다.
    받지는 않고 결과만 둔다(ctx.update_latest) — 적용은 화면이 하던 일이 없을 때 한다(/api/update-apply)."""
    if every is None:
        every = updater.settings()["check_every"] if hasattr(updater, "settings") else 1800.0
    sleep(first)
    while True:
        try:
            ctx.update_latest = updater.check()
            log.info("업데이트 확인: %s", ctx.update_latest.state)
        except Exception:  # noqa: BLE001 — 확인을 못 해도 프로그램은 계속
            log.exception("업데이트 확인 실패")
        sleep(max(60.0, every))


def restart_running(port: int, want: str, *, wait: float = 30.0, step: float = 0.5) -> bool:
    """떠 있는 kafa 가 옛 코드면(디스크 커밋과 다름 — 업데이트 · git 으로 바꾼 뒤) 다시 시작시키고, 새 코드(want 커밋)로 뜰 때까지 기다린다."""
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/restart", data=b"{}", method="POST",
                                     headers={"Content-Type": "application/json", "X-Kafa": "1"})
        with urllib.request.urlopen(req, timeout=5):
            pass
    except (OSError, ValueError):                            # 다시 시작할 수 없게 켠 것(kafa-desk screen 등) — 창만 연다
        return False
    end = time.time() + wait
    while time.time() < end:
        time.sleep(step)
        now = find_running(port, timeout=1.0)
        if now is not None and now.get("commit") == want:     # 내려가는 옛 것이 아니라 새로 뜬 것
            return True
    return False


def run(base=None, *, port: int = DEFAULT_PORT, window: bool = True, opener=open_window,
        idle: float = IDLE_SECONDS, first: float = FIRST_SECONDS, ready=None,
        update: bool = True, updater=None, spawn=spawn_again, tray=None) -> int:
    """프로그램을 띄우고 끝날 때까지 돈다 — 알림 영역 아이콘이 있으면 아이콘 › 끝내기까지, 없으면 창이 닫힐 때까지.

    update: 켜기 전에 배포본(stable)을 받아 적용(updater 는 시험용으로 바꿔 끼운다 — 기본 kafa.update).
    tray: 알림 영역 아이콘을 띄우는 함수(open, restart, quit) → 아이콘 또는 None. kafa-app(main)은 kafa.tray.start, 없으면 아이콘 없음.
    """
    from kafa.desk import base_dir

    base = base_dir(base)
    _setup_log(base)
    running = find_running(port)
    if running is not None:
        from kafa.update import version
        disk = (version() or {}).get("commit")
        if running.get("commit") and disk and running["commit"] != disk:   # 옛 코드로 떠 있다(창만 다시 열면 '없는 주소입니다')
            log.info("이미 떠 있지만 옛 코드 — 다시 시작시킨다")
            restart_running(port, disk)
        else:
            log.info("이미 떠 있음 — 창만 다시 연다")
        if window:
            opener(f"http://127.0.0.1:{port}/")
        return 0
    import kafa.update as default_updater
    updater = updater or default_updater
    started_update = None
    if update:
        started_update = updater.apply()
        log.info("업데이트: %s %s", started_update.state, started_update.reason)
        updater.record(base, started_update)
    from kafa.screen.server import make_server        # 업데이트한 코드로 화면을 띄운다
    if find_running(port) is not None:               # 업데이트를 받는 사이 다른 kafa 가 먼저 떴다(아이콘을 두 번 누름) — 그 창만
        log.info("업데이트 사이 다른 kafa 가 떴음 — 창만 연다")
        if window:
            opener(f"http://127.0.0.1:{port}/")
        return 0
    try:
        srv = make_server(base, port=port)
    except OSError:
        if find_running(port) is not None:           # 그 포트는 kafa 가 쓰고 있다 — 둘째 kafa 를 띄우지 않는다(둘이 영영 남지 않게)
            log.info("다른 kafa 가 이미 그 포트에 — 창만 연다")
            if window:
                opener(f"http://127.0.0.1:{port}/")
            return 0
        srv = make_server(base, port=0)               # 다른 프로그램이 그 포트를 쓰고 있다 — 빈 포트로
    ctx = srv.kafa_ctx
    ctx.updater = updater
    ctx.update_info = started_update
    restart = {"wanted": False}

    def want_restart():
        restart["wanted"] = True
        threading.Thread(target=srv.shutdown, daemon=True).start()

    ctx.restart = want_restart
    url = f"http://127.0.0.1:{srv.server_address[1]}/"
    log.info("시작 %s", url)
    held = {}

    def guarded(what, fn):
        # 알림 영역 메뉴의 끝내기 · 다시 시작 — 하던 일(처리하기 · 예약 실행 · 대행사 조회 …)이 있으면 끊지 않고 알리기만
        def go():
            from kafa.screen.actions import busy_reason
            why = busy_reason(ctx)
            if why:
                log.info("알림 영역 %s — 작업 중이라 하지 않음", what)
                tell_ = getattr(held.get("icon"), "notify", None)
                if tell_:
                    tell_(f"{why} — 끝난 뒤 다시 눌러 주세요.", f"kafa {what}")
                return
            log.info("알림 영역 아이콘 › %s", what)
            fn()
        return go
    # 알림 영역 아이콘 — kafa-app(main)이 kafa.tray.start 를 넘긴다(시험 · 개발용 run 은 아이콘 없이 예전처럼)
    icon = tray(lambda: opener(url), guarded("다시 시작", want_restart),
                guarded("끝내기", lambda: threading.Thread(target=srv.shutdown, daemon=True).start())) if tray else None
    held["icon"] = icon
    ctx.tray = icon is not None                      # 창을 닫아도 남는다 — 끄기는 아이콘 › 끝내기

    def watchdog():
        step = min(5.0, idle / 3)
        last_tick = time.time()
        while True:
            time.sleep(step)
            now = time.time()
            if resumed_from_sleep(now, last_tick, step) and ctx.last_ping:
                # 컴퓨터가 잠들었다 깨어났다 — 그동안 신호가 없던 건 창을 닫아서가 아니다. 화면이 다시 신호를 보낼 시간을 준다
                log.info("절전에서 깨어남 — 기다린다")
                ctx.last_ping = now
            last_tick = now
            if not ctx.tray and should_stop(now, ctx.started, ctx.last_ping, idle=idle, first=first):
                log.info("창이 닫혀 끝냄")
                srv.shutdown()
                return

    threading.Thread(target=watchdog, daemon=True).start()
    if update and hasattr(updater, "check"):
        threading.Thread(target=watch_updates, args=(ctx, updater), daemon=True).start()
    from kafa.screen.scheduler import loop as schedule_loop     # 자동 실행 예약(켜져 있는 동안 30초마다)
    threading.Thread(target=schedule_loop, args=(ctx,), daemon=True).start()
    from kafa.screen.grid_inbox import loop as grid_loop        # 내려받기 폴더의 위하고 표 읽기 파일 저절로 넣기(몇 초마다)
    threading.Thread(target=grid_loop, args=(ctx,), daemon=True).start()
    if window:
        threading.Timer(0.3, lambda: log.info("창: %s", opener(url))).start()
    if ready is not None:
        ready(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
        if icon is not None:
            icon.stop()                                  # 다시 시작하면 새 프로그램이 새 아이콘을 띄운다(둘이 남지 않게)
    if restart["wanted"]:
        log.info("업데이트 — 다시 시작")
        spawn(base, srv.server_address[1])
    return 0


ICON = Path(__file__).resolve().parent / "screen" / "kafa.ico"   # 화면 로고와 같은 모양(tools/make_icon.py)


def _ps(text) -> str:
    """PowerShell 작은따옴표 문자열 — 안의 ' 는 '' 로(이름에 ' 가 있는 사용자 폴더도 안전하게)."""
    return "'" + str(text).replace("'", "''") + "'"


# 바로가기(.lnk)를 유니코드로 쓰고 읽는 Windows 기본 기능(IShellLinkW) — WScript.Shell 은 시스템 코드페이지로
# 저장해서 코드페이지 밖 글자가 '?' 로 깨진다(영문 Windows 의 한글 경로 등). PowerShell 이 그 자리에서 컴파일한다.
_LNK_CS = r"""
using System;
using System.Runtime.InteropServices;
using System.Runtime.InteropServices.ComTypes;
using System.Text;
namespace KafaLnk {
  [ComImport, Guid("000214F9-0000-0000-C000-000000000046"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
  interface IShellLinkW {
    void GetPath([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder f, int c, IntPtr fd, uint fl);
    void GetIDList(out IntPtr p);
    void SetIDList(IntPtr p);
    void GetDescription([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder s, int c);
    void SetDescription([MarshalAs(UnmanagedType.LPWStr)] string s);
    void GetWorkingDirectory([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder s, int c);
    void SetWorkingDirectory([MarshalAs(UnmanagedType.LPWStr)] string s);
    void GetArguments([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder s, int c);
    void SetArguments([MarshalAs(UnmanagedType.LPWStr)] string s);
    void GetHotkey(out short k);
    void SetHotkey(short k);
    void GetShowCmd(out int c);
    void SetShowCmd(int c);
    void GetIconLocation([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder s, int c, out int i);
    void SetIconLocation([MarshalAs(UnmanagedType.LPWStr)] string s, int i);
    void SetRelativePath([MarshalAs(UnmanagedType.LPWStr)] string s, uint r);
    void Resolve(IntPtr h, uint f);
    void SetPath([MarshalAs(UnmanagedType.LPWStr)] string s);
  }
  [ComImport, Guid("00021401-0000-0000-C000-000000000046")] class CShellLink {}
  public static class Lnk {
    public static void Write(string path, string target, string args, string dir, string icon, string desc) {
      IShellLinkW l = (IShellLinkW)new CShellLink();
      l.SetPath(target); l.SetArguments(args); l.SetWorkingDirectory(dir);
      l.SetIconLocation(icon, 0); l.SetDescription(desc);
      ((IPersistFile)l).Save(path, true);
    }
    public static string[] Read(string path) {
      IShellLinkW l = (IShellLinkW)new CShellLink();
      ((IPersistFile)l).Load(path, 0);
      StringBuilder t = new StringBuilder(1024), a = new StringBuilder(4096), i = new StringBuilder(1024);
      int n;
      l.GetPath(t, t.Capacity, IntPtr.Zero, 0);
      l.GetArguments(a, a.Capacity);
      l.GetIconLocation(i, i.Capacity, out n);
      return new string[] { t.ToString(), a.ToString(), i.ToString() + "," + n };
    }
  }
}
"""


def lnk_type_script() -> str:
    """PowerShell 에 KafaLnk 형식을 들인다(here-string — 닫는 '@ 는 줄 맨 앞)."""
    return "Add-Type -TypeDefinition @'" + _LNK_CS + "'@"


def desktop_line(desktop: Path | None = None) -> str:
    """$d 에 바탕화면 폴더를 넣는 PowerShell 한 줄. 안 주면 그 사용자의 실제 바탕화면(OneDrive 포함).

    대입문으로 둔다 — `Join-Path [Environment]::GetFolderPath(...)` 처럼 명령 인수 자리에 식을 그대로 쓰면
    PowerShell 이 낱말 여러 개로 읽는다(개발 PC 에서 '위치 매개 변수를 찾을 수 없습니다'로 실패, 2026-12-05).
    """
    return f"$d = {_ps(desktop)}" if desktop else "$d = [Environment]::GetFolderPath('Desktop')"


def shortcut_script(*, target: Path, arguments: str, workdir: Path, icon: Path,
                    desktop: Path | None = None) -> str:
    """바로가기를 만드는 PowerShell 글(run_powershell 이 감싼다). 바탕화면을 안 주면 실제 바탕화면(OneDrive 포함)."""
    return "\n".join([
        lnk_type_script(),
        desktop_line(desktop),
        ("if (-not $d -or -not (Test-Path -LiteralPath $d -PathType Container)) "
         "{ throw ('바탕화면 폴더가 없습니다: ' + $d) }"),
        f"$p = Join-Path $d {_ps(SHORTCUT_NAME + '.lnk')}",
        f"[KafaLnk.Lnk]::Write($p, {_ps(target)}, {_ps(arguments)}, {_ps(workdir)}, {_ps(icon)}, 'kafa')",
        "[IO.File]::WriteAllText($out, $p, $utf8)",
    ])


class ShortcutError(RuntimeError):
    """PowerShell 이 바로가기를 못 만든 이유(화면 · setup 출력에 그대로)."""


def run_powershell(body: str) -> str:
    """PowerShell 을 돌려 $out 파일에 쓴 결과를 돌려준다.

    한글 · 공백 · 따옴표가 섞여도 깨지지 않게 글은 -EncodedCommand(UTF-16) 로 넘기고, 결과와 오류는 콘솔
    인코딩을 거치지 않도록 임시 파일(UTF-8)로 받는다. 실패하면 ShortcutError.
    """
    import base64
    import tempfile
    fd, out = tempfile.mkstemp(prefix="kafa-ps-", suffix=".txt")
    os.close(fd)
    script = "\n".join([
        "$ErrorActionPreference = 'Stop'",
        f"$out = {_ps(out)}",
        "$utf8 = New-Object Text.UTF8Encoding $false",
        "try {", body,
        "} catch { [IO.File]::WriteAllText($out, 'ERR:' + $_.Exception.Message, $utf8); exit 1 }",
    ])
    enc = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    try:
        from kafa.quiet import hidden
        proc = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", enc],
                              capture_output=True, text=True, errors="replace", check=False, **hidden())
        text = Path(out).read_text(encoding="utf-8").replace("\ufeff", "").strip()
    finally:
        Path(out).unlink(missing_ok=True)
    if proc.returncode or text.startswith("ERR:"):
        why = text[4:].strip() if text.startswith("ERR:") else (proc.stderr or "").strip()[-300:]
        raise ShortcutError(why or f"PowerShell 종료 코드 {proc.returncode}")
    return text


def make_shortcut(base=None, *, desktop=None, target=None) -> Path:
    """바탕화면에 'kafa 세무' 아이콘(콘솔 없는 kafa-app.exe, kafa 아이콘)을 만든다. Windows 전용.

    desktop 을 안 주면 환경변수 KAFA_DESKTOP, 그것도 없으면 실제 바탕화면(테스트는 KAFA_DESKTOP 로 막는다).
    이미 있으면 새로 쓴다.
    """
    if not sys.platform.startswith("win"):
        raise SystemExit("바탕화면 아이콘은 Windows 에서만 만듭니다.")
    target = Path(target) if target else Path(sys.executable).parent / "kafa-app.exe"
    if not target.exists():
        raise SystemExit(f"kafa-app.exe 가 없습니다: {target} — pip install -e . 를 다시 해 주세요.")
    desktop = desktop or os.environ.get("KAFA_DESKTOP") or None
    args = f'--base "{Path(base).expanduser()}"' if base else ""
    out = run_powershell(shortcut_script(target=target, arguments=args, workdir=Path.home(), icon=ICON,
                                         desktop=Path(desktop) if desktop else None))
    return Path(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="kafa-app", description="kafa 세무 업무 프로그램")
    ap.add_argument("--base", default=None, help="kafa 폴더(기본: 홈 폴더의 kafa)")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--no-window", action="store_true", help="창을 열지 않는다(시험용)")
    ap.add_argument("--no-update", action="store_true", help="켜기 전에 업데이트하지 않는다")
    ap.add_argument("--make-shortcut", action="store_true", help="바탕화면 아이콘 만들기(Windows)")
    args = ap.parse_args(argv)
    if args.make_shortcut:
        try:
            tell(f"바탕화면에 'kafa 세무' 아이콘을 만들었습니다.\n{make_shortcut(args.base)}")
            return 0
        except (SystemExit, OSError, RuntimeError) as e:     # RuntimeError: ShortcutError
            tell(f"바탕화면 아이콘을 만들지 못했습니다.\n{e}", error=True)
            return 1
    from kafa.tray import start as tray
    return run(args.base, port=args.port, window=not args.no_window, update=not args.no_update, tray=tray)


def tell(message: str, *, error: bool = False, box=None) -> None:
    """결과를 알린다. 콘솔이 있으면 찍고, 없으면(kafa-app.exe — 콘솔 없는 창 프로그램) 알림 창으로."""
    if sys.stdout is not None:
        print(message, file=sys.stderr if error else sys.stdout)
        return
    log.info(message)
    if box is None and sys.platform.startswith("win"):
        import ctypes
        box = ctypes.windll.user32.MessageBoxW
    if box is not None:
        box(None, message, "kafa 세무", 0x10 if error else 0x40)   # 오류 · 알림 표시


if __name__ == "__main__":
    sys.exit(main())
