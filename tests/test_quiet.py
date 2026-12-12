"""명령 프로그램을 창 없이 — Windows 에서 kafa-app 이 git · pip · powershell 을 부를 때마다 검은 창이 깜박이던 것."""
import subprocess

from kafa import update
from kafa.quiet import CREATE_NO_WINDOW, hidden


def test_hidden_only_on_windows(monkeypatch):
    monkeypatch.setattr("sys.platform", "linux")
    assert hidden() == {}
    monkeypatch.setattr("sys.platform", "win32")
    assert hidden()["creationflags"] == CREATE_NO_WINDOW


def test_git_and_pip_run_without_a_window(monkeypatch, tmp_path):
    seen = []

    def fake_run(cmd, **kw):
        seen.append((cmd[0] if cmd[0] != update.sys.executable else "python", kw.get("creationflags")))
        return subprocess.CompletedProcess(cmd, 0, stdout="abc1234|2026-12-12", stderr="")

    monkeypatch.setattr("sys.platform", "win32")
    monkeypatch.setattr(update.subprocess, "run", fake_run)
    update._git(tmp_path, "status")
    update._pip_install(["pyyaml"])
    assert seen == [("git", CREATE_NO_WINDOW), ("python", CREATE_NO_WINDOW)]


def test_version_asks_git_only_when_the_commit_moves(monkeypatch, tmp_path):
    g = tmp_path / ".git"
    (g / "refs" / "heads").mkdir(parents=True)
    (g / "HEAD").write_text("ref: refs/heads/stable\n", encoding="utf-8")
    ref = g / "refs" / "heads" / "stable"
    ref.write_text("a" * 40 + "\n", encoding="utf-8")
    calls = []

    def fake_git(root, *args, timeout=30):
        calls.append(args)
        return f"{len(calls):07d}|2026-12-12"

    monkeypatch.setattr(update, "_git", fake_git)
    update._VERSION_CACHE.clear()
    first = update.version(tmp_path)
    assert update.version(tmp_path) == first and len(calls) == 1          # 화면이 몇 분마다 물어도 git 은 한 번
    ref.write_text("b" * 40 + "\n", encoding="utf-8")                      # 업데이트로 커밋이 바뀌면
    assert update.version(tmp_path) != first and len(calls) == 2
    update._VERSION_CACHE.clear()
