"""바탕화면 'kafa 세무' 아이콘 — 아이콘 파일 · 바로가기 글(따옴표) · setup 이 만들기 · 실제 Windows 에서 만들어지는지.

진짜 바탕화면은 건드리지 않는다(conftest 가 KAFA_DESKTOP 을 임시 폴더로 막는다).
"""
import json
import struct
import sys
import threading
import urllib.request
from pathlib import Path

import pytest

from kafa import app as kapp
from kafa.desk import setup

WIN = sys.platform.startswith("win")


def _ico_sizes(data: bytes) -> set[int]:
    reserved, kind, count = struct.unpack("<HHH", data[:6])
    assert (reserved, kind) == (0, 1)
    return {data[6 + 16 * i] or 256 for i in range(count)}


def test_icon_file_has_the_sizes_windows_uses():
    assert kapp.ICON.exists() and kapp.ICON.name == "kafa.ico"
    assert {16, 32, 48, 256} <= _ico_sizes(kapp.ICON.read_bytes())
    py = (Path(__file__).resolve().parents[1] / "pyproject.toml").read_text(encoding="utf-8")
    assert '"*.ico"' in py                                       # 설치본에도 아이콘이 들어간다


def test_window_gets_the_same_icon(tmp_path):
    from kafa.screen.server import make_server
    srv = make_server(tmp_path / "kafa", port=0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{srv.server_address[1]}/favicon.ico", timeout=10) as r:
            assert r.headers["Content-Type"] == "image/x-icon" and r.read() == kapp.ICON.read_bytes()
    finally:
        srv.shutdown()
        srv.server_close()


def test_shortcut_script_quotes_odd_paths():
    s = kapp.shortcut_script(target=Path(r"C:\Users\O'Neil\kafa-app.exe"), arguments='--base "C:\\내 폴더"',
                             workdir=Path(r"C:\Users\O'Neil"), icon=Path(r"C:\kafa-app\kafa\screen\kafa.ico"))
    assert r"'C:\Users\O''Neil\kafa-app.exe'" in s                         # ' 는 '' 로
    assert "'--base \"C:\\내 폴더\"'" in s
    assert r"'C:\kafa-app\kafa\screen\kafa.ico'" in s and "[KafaLnk.Lnk]::Write(" in s
    assert "\n'@\n" in s                                                  # here-string 끝은 줄 맨 앞
    assert "$d = [Environment]::GetFolderPath('Desktop')" in s                # 명령 인수 자리가 아니라 대입으로
    assert "Join-Path $d 'kafa 세무.lnk'" in s and "Join-Path [" not in s
    s = kapp.shortcut_script(target=Path("a.exe"), arguments="", workdir=Path("."), icon=Path("k.ico"),
                             desktop=Path(r"D:\바탕 화면"))
    assert "$d = 'D:\\바탕 화면'" in s and "GetFolderPath" not in s
    assert "바탕화면 폴더가 없습니다" in s                                  # 없는 폴더는 알아듣게


def test_setup_makes_the_icon_and_keeps_going_when_it_cannot(tmp_path, monkeypatch):
    made = []
    monkeypatch.setattr(kapp, "make_shortcut", lambda base=None: made.append(base) or Path("D:/바탕/kafa 세무.lnk"))
    notes = setup(tmp_path / "kafa", shortcut=True)
    assert made == [tmp_path / "kafa"] and any(n.startswith("바탕화면 아이콘: ") and "lnk" in n for n in notes)
    made.clear()
    setup(tmp_path / "kafa", shortcut=False)
    assert made == []

    def boom(base=None):
        raise SystemExit("kafa-app.exe 가 없습니다")
    monkeypatch.setattr(kapp, "make_shortcut", boom)
    notes = setup(tmp_path / "kafa", shortcut=True)
    assert any("못 만들었습니다(kafa-app.exe 가 없습니다)" in n for n in notes)
    assert (tmp_path / "kafa" / "3_전표검토").is_dir()                       # 폴더는 그대로 만든다


@pytest.mark.skipif(WIN, reason="Windows 가 아닌 곳에서만")
def test_not_windows_says_so():
    with pytest.raises(SystemExit):
        kapp.make_shortcut()


def _read_lnk(path: Path) -> dict:
    """만든 바로가기를 유니코드로 다시 읽는다."""
    body = "\n".join([
        kapp.lnk_type_script(),
        f"$r = [KafaLnk.Lnk]::Read({kapp._ps(path)})",
        "$j = [pscustomobject]@{t=$r[0]; a=$r[1]; i=$r[2]} | ConvertTo-Json -Compress",
        "[IO.File]::WriteAllText($out, $j, $utf8)"])
    return json.loads(kapp.run_powershell(body))


@pytest.mark.skipif(not WIN, reason="Windows 에서만(CI windows-latest)")
def test_shortcut_is_really_made_on_windows(tmp_path):
    desk = tmp_path / "O'Neil 바탕 화면"                     # 한글 · 공백 · 따옴표가 섞인 바탕화면
    desk.mkdir()
    base = tmp_path / "kafa 폴더"
    target = Path(sys.executable)                            # kafa-app.exe 대신(설치 여부와 무관하게)
    lnk = kapp.make_shortcut(base, desktop=desk, target=target)
    assert lnk == desk / "kafa 세무.lnk" and lnk.exists()
    got = _read_lnk(lnk)
    assert Path(got["t"]) == target
    assert got["a"] == f'--base "{base}"'
    assert got["i"].lower() == f"{kapp.ICON},0".lower()
    lnk2 = kapp.make_shortcut(None, desktop=desk, target=target)  # 다시 만들면 새로 쓴다
    assert lnk2 == lnk and _read_lnk(lnk)["a"] == ""


def test_make_shortcut_command_reports_on_console_or_in_a_box(monkeypatch, capsys):
    monkeypatch.setattr(kapp, "make_shortcut", lambda base=None: Path("D:/바탕/kafa 세무.lnk"))
    assert kapp.main(["--make-shortcut"]) == 0
    assert "아이콘을 만들었습니다" in capsys.readouterr().out

    def boom(base=None):
        raise SystemExit("kafa-app.exe 가 없습니다")
    monkeypatch.setattr(kapp, "make_shortcut", boom)
    assert kapp.main(["--make-shortcut"]) == 1
    assert "kafa-app.exe 가 없습니다" in capsys.readouterr().err

    shown = []                                                 # 콘솔 없는 kafa-app.exe — 알림 창으로
    monkeypatch.setattr(sys, "stdout", None)
    kapp.tell("만들었습니다", box=lambda h, msg, title, flags: shown.append((msg, title, flags)))
    kapp.tell("못 만들었습니다", error=True, box=lambda h, msg, title, flags: shown.append((msg, title, flags)))
    assert shown == [("만들었습니다", "kafa 세무", 0x40), ("못 만들었습니다", "kafa 세무", 0x10)]


@pytest.mark.skipif(not WIN, reason="Windows 에서만(CI windows-latest)")
def test_real_desktop_is_found_without_making_anything():
    """바탕화면을 안 줬을 때(아버님 PC 그대로)의 위치 찾기 — 바로가기는 만들지 않고 경로만 본다."""
    body = "\n".join([kapp.desktop_line(None), f"$p = Join-Path $d {kapp._ps(kapp.SHORTCUT_NAME + '.lnk')}",
                      "[IO.File]::WriteAllText($out, $p, $utf8)"])
    got = Path(kapp.run_powershell(body))
    assert got.name == "kafa 세무.lnk" and got.parent.is_dir()


@pytest.mark.skipif(not WIN, reason="Windows 에서만(CI windows-latest)")
def test_missing_desktop_folder_is_said_plainly(tmp_path):
    with pytest.raises(kapp.ShortcutError, match="바탕화면 폴더가 없습니다"):
        kapp.make_shortcut(None, desktop=tmp_path / "없는 바탕화면", target=Path(sys.executable))
