"""자동 업데이트 — 임시 git 저장소로: 배포본(stable)에 새 커밋 → 확인 · 적용(앞으로 감기) · 바뀐 패키지만 설치 ·
건드리지 않는 경우(고친 파일 · 개발 브랜치 · git 아님 · 꺼짐) · 화면(버전 · 확인 · 적용 → 다시 시작)."""
import subprocess
import threading

import pytest

from kafa import update as up

ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t",
       "GIT_COMMITTER_EMAIL": "t@example.com"}


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True).stdout.strip()


PYPROJECT = '[project]\nname = "x"\ndependencies = ["a>=1"]\n'


@pytest.fixture
def repos(tmp_path, monkeypatch):
    monkeypatch.delenv("KAFA_NO_UPDATE", raising=False)
    for k, v in ENV.items():
        monkeypatch.setenv(k, v)
    origin = tmp_path / "origin.git"
    subprocess.run(["git", "init", "--bare", "-b", "main", str(origin)], capture_output=True, check=True)
    dev = tmp_path / "dev"                                    # 개발 쪽(병합 · CI 가 stable 로 올리는 곳)
    subprocess.run(["git", "clone", "-q", str(origin), str(dev)], check=True)
    (dev / "pyproject.toml").write_text(PYPROJECT, encoding="utf-8")
    (dev / "app.txt").write_text("v1", encoding="utf-8")
    git(dev, "checkout", "-q", "-b", "main")
    git(dev, "add", "-A")
    git(dev, "commit", "-q", "-m", "첫 버전")
    git(dev, "push", "-q", "origin", "main", "main:stable")
    pc = tmp_path / "pc"                                      # 아버님 PC 설치(git clone)
    subprocess.run(["git", "clone", "-q", str(origin), str(pc)], check=True)
    return dev, pc


def release(dev, msg, *, deps=None):
    (dev / "app.txt").write_text(msg, encoding="utf-8")
    if deps:
        (dev / "pyproject.toml").write_text(PYPROJECT.replace('["a>=1"]', str(deps).replace("'", '"')), encoding="utf-8")
    git(dev, "commit", "-q", "-am", msg)
    git(dev, "push", "-q", "origin", "main", "main:stable")    # CI 통과 → stable 로 올림


def test_check_and_apply_fast_forwards_and_installs_only_new_packages(repos):
    dev, pc = repos
    assert up.check(pc).state == "uptodate"
    release(dev, "답지 칩 정리")
    release(dev, "클로드 자동 묻기", deps=["a>=1", "b>=2"])
    info = up.check(pc)
    assert (info.state, info.behind) == ("available", 2) and info.subjects == ["클로드 자동 묻기", "답지 칩 정리"]
    installed = []
    info = up.apply(pc, pip=installed.extend)
    assert info.state == "updated" and (pc / "app.txt").read_text(encoding="utf-8") == "클로드 자동 묻기"
    assert installed == ["b>=2"] and info.deps_installed == ["b>=2"]      # kafa 자체는 다시 설치하지 않는다
    assert up.check(pc).state == "uptodate" and up.version(pc)["commit"] == info.current


def test_leaves_the_install_alone_when_it_should(repos, tmp_path, monkeypatch):
    dev, pc = repos
    release(dev, "새 버전")
    (pc / "app.txt").write_text("고침", encoding="utf-8")                 # 고친 파일(개발 중)
    assert up.apply(pc).state == "skip" and "고친 파일" in up.check(pc).reason
    assert up.check(pc).offline is False                                   # 일부러 쉰 것 — 확인을 못 한 게 아니다
    git(pc, "checkout", "-q", "--", "app.txt")
    git(pc, "checkout", "-q", "-b", "claude/작업")
    assert "개발 브랜치" in up.apply(pc).reason
    git(pc, "checkout", "-q", "main")
    assert up.check(tmp_path).reason == "git 으로 받은 설치가 아닙니다"
    monkeypatch.setenv("KAFA_NO_UPDATE", "1")
    assert up.check(pc).reason == "자동 업데이트가 꺼져 있습니다"
    monkeypatch.delenv("KAFA_NO_UPDATE")
    assert up.apply(pc).state == "updated"
    base = tmp_path / "kafa"
    up.record(base, up.UpdateInfo(state="updated", subjects=["새 버전"]))
    assert up.last_update(base)["subjects"] == ["새 버전"]


def test_screen_shows_version_and_restarts_after_update(tmp_path):
    from kafa.app import run
    from tests.test_app import _call

    class FakeUpdater:
        def __init__(self):
            self.applied = 0

        def version(self, root=None):
            return {"commit": "abc1234", "date": "2026-12-06"}

        def check(self, root=None, **kw):
            return up.UpdateInfo(state="available", behind=1, subjects=["수임처 상세 화면"])

        def apply(self, root=None, **kw):
            self.applied += 1
            return up.UpdateInfo(state="updated" if self.applied > 1 else "uptodate", subjects=["수임처 상세 화면"])

        record = staticmethod(up.record)
        last_update = staticmethod(up.last_update)

    fake, spawned, urls = FakeUpdater(), [], []
    th = threading.Thread(target=run, kwargs=dict(base=tmp_path / "kafa", port=0, window=False, ready=urls.append,
                                                 updater=fake, spawn=lambda b, p: spawned.append((b, p))), daemon=True)
    th.start()
    for _ in range(100):
        if urls:
            break
        threading.Event().wait(0.05)
    url = urls[0].rstrip("/")
    code, a = _call(url + "/api/app")
    assert code == 200 and a["version"]["commit"] == "abc1234" and a["update"]["state"] == "uptodate" and a["can_restart"]
    assert fake.applied == 1                                              # 켜질 때 한 번 업데이트
    code, c = _call(url + "/api/update-check", {})
    assert c["state"] == "available" and c["subjects"] == ["수임처 상세 화면"]
    code, r = _call(url + "/api/update-apply", {})
    assert code == 200 and r["state"] == "updated" and r["restart"]
    th.join(timeout=10)
    assert not th.is_alive() and spawned and spawned[0][0] == tmp_path / "kafa"    # 다시 시작(새 프로그램을 띄움)
    assert up.last_update(tmp_path / "kafa")["subjects"] == ["수임처 상세 화면"]


def test_update_at_start_restarts_even_though_the_commit_looks_the_same(tmp_path, monkeypatch):
    """실행기는 켜질 때 업데이트를 받은 뒤 같은 프로그램으로 화면을 띄운다 — 커밋은 같아 보여도 먼저 불러온 kafa.desk 등은
    옛것이다. 전에는 stale 이 아니라 전표 검토가 '처리 중 문제가 생겼습니다(ImportError)'로 막혔다
    (2026-12-13 아버님 PC: from kafa.desk import REFERENCE_FILE). 이제 다시 시작하라고 하고, 다시 시작하면 새 프로그램이 뜬다."""
    from kafa.app import run
    from kafa.screen import actions
    from tests.test_app import _call

    class StartUpdater:
        version = staticmethod(lambda root=None: {"commit": "new1234", "date": "2026-12-13"})   # 받은 뒤의 디스크
        apply = staticmethod(lambda root=None, **kw: up.UpdateInfo(state="updated", subjects=["전표확정 건을 따로 보기"]))
        record = staticmethod(up.record)
        last_update = staticmethod(up.last_update)

    def old_module(ctx):
        raise ImportError("cannot import name 'REFERENCE_FILE' from 'kafa.desk'")
    monkeypatch.setattr(actions, "overview", old_module)
    monkeypatch.setattr(up, "version", StartUpdater.version)        # 화면을 띄울 때 적는 버전도 받은 뒤의 디스크
    spawned, urls = [], []
    th = threading.Thread(target=run, kwargs=dict(base=tmp_path / "kafa", port=0, window=False, ready=urls.append,
                                                 updater=StartUpdater(), spawn=lambda b, p: spawned.append((b, p))),
                          daemon=True)
    th.start()
    for _ in range(100):
        if urls:
            break
        threading.Event().wait(0.05)
    url = urls[0].rstrip("/")
    code, a = _call(url + "/api/app")
    assert code == 200 and a["stale"] and a["update"]["state"] == "updated" and a["can_restart"]
    assert a["running"]["commit"] == a["version"]["commit"] == "new1234"            # 커밋만 보면 최신 — 그래서 놓쳤다
    code, r = _call(url + "/api/overview")
    assert r["stale"] and "다시 시작" in r["error"] and "ImportError" not in r["error"]
    code, r = _call(url + "/api/restart", {})
    assert code == 200 and r["restart"]
    th.join(timeout=10)
    assert not th.is_alive() and spawned and spawned[0][0] == tmp_path / "kafa"   # 새 프로그램(--no-update)이 새 코드로 뜬다


def test_screen_notices_code_changed_under_a_running_program(tmp_path):
    """켜진 채로 git pull 하면 화면은 새것 · 프로그램은 옛것 — 알아채고 다시 시작하라고 한다."""
    from kafa.screen.server import make_server
    from tests.test_app import _call

    class Disk:
        version = staticmethod(lambda root=None: {"commit": "new1234", "date": "2026-12-06"})
        last_update = staticmethod(up.last_update)
    srv = make_server(tmp_path / "kafa", port=0)
    srv.kafa_ctx.updater = Disk()
    srv.kafa_ctx.code_version = {"commit": "old1234", "date": "2026-12-05"}
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        code, a = _call(url + "/api/app")
        assert code == 200 and a["stale"] and a["running"]["commit"] == "old1234" and not a["can_restart"]
        code, r = _call(url + "/api/restart", {})
        assert code == 400 and "다시 열어" in r["error"]                   # kafa-app 으로 켠 게 아니면 사람이 다시 연다
        srv.kafa_ctx.code_version = {"commit": "new1234", "date": "2026-12-06"}
        assert not _call(url + "/api/app")[1]["stale"]
    finally:
        srv.shutdown()
        srv.server_close()


def test_watch_updates_checks_while_running():
    """창을 계속 열어 두면 켜질 때 업데이트가 영영 안 돈다 — 켜져 있는 동안에도 확인해 둔다(받지는 않음)."""
    from types import SimpleNamespace

    from kafa.app import watch_updates

    class Checker:
        def check(self):
            return up.UpdateInfo(state="available", behind=2, subjects=["가", "나"])
    slept = []

    def sleep(sec):
        slept.append(sec)
        if len(slept) > 1:
            raise SystemExit                                             # 한 바퀴만
    ctx = SimpleNamespace(update_latest=None)
    with pytest.raises(SystemExit):
        watch_updates(ctx, Checker(), first=0, every=0, sleep=sleep)
    assert ctx.update_latest.state == "available" and slept == [0, 60.0]


def _stale_server(tmp_path, *, restartable=True):
    from kafa.screen.server import make_server

    class Disk:
        version = staticmethod(lambda root=None: {"commit": "new1234", "date": "2026-12-06"})
        last_update = staticmethod(up.last_update)
        record = staticmethod(up.record)
        apply = staticmethod(lambda root=None, **kw: up.UpdateInfo(state="uptodate"))
        check = staticmethod(lambda root=None, **kw: up.UpdateInfo(state="uptodate"))
    srv = make_server(tmp_path / "kafa", port=0)
    srv.kafa_ctx.updater = Disk()
    srv.kafa_ctx.code_version = {"commit": "old1234", "date": "2026-12-05"}
    restarted = []
    if restartable:
        srv.kafa_ctx.restart = lambda: restarted.append(1)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}", restarted


def test_update_button_restarts_when_only_the_files_are_new(tmp_path):
    """이미 받아 둔 새 코드(파일만 새것)면 '업데이트'가 받을 게 없어도 다시 시작한다 — 전에는 그대로 남아 ImportError 가 났다."""
    from tests.test_app import _call
    srv, url, restarted = _stale_server(tmp_path)
    try:
        code, r = _call(url + "/api/update-apply", {})
        assert code == 200 and r["state"] == "uptodate" and r["restart"] and restarted == [1]
    finally:
        srv.shutdown()
        srv.server_close()


def test_unexpected_error_on_a_stale_program_says_restart(tmp_path, monkeypatch):
    from kafa.screen import actions
    from tests.test_app import _call

    def broken(ctx):
        raise ImportError("cannot import name 'using_client'")
    monkeypatch.setattr(actions, "overview", broken)
    srv, url, _ = _stale_server(tmp_path)
    try:
        code, r = _call(url + "/api/overview")
        assert code == 500 and r["stale"] and "다시 시작" in r["error"] and "ImportError" not in r["error"]
        srv.kafa_ctx.code_version = {"commit": "new1234", "date": "2026-12-06"}       # 최신으로 켜져 있으면 원래 말 그대로
        code, r = _call(url + "/api/overview")
        assert code == 500 and not r.get("stale") and "아드님께" in r["error"] and "ImportError" not in r["error"]   # 오류 이름은 로그에만
    finally:
        srv.shutdown()
        srv.server_close()


def test_offline_check_is_told_apart_from_a_pause(repos, monkeypatch):
    """확인 자체를 못 한 것(인터넷 · git 오류)만 offline — 화면 단추가 '확인 못 함' 과 '업데이트 쉼' 을 가른다(2026-12-19 사용자)."""
    import subprocess

    from kafa.screen.actions import _checked_word
    _, pc = repos
    real = up._git

    def no_net(root, *args, **kw):
        if args and args[0] == "fetch":
            raise subprocess.CalledProcessError(128, "git fetch")
        return real(root, *args, **kw)
    monkeypatch.setattr(up, "_git", no_net)
    info = up.check(pc)
    assert info.state == "skip" and info.offline and _checked_word(info) == "failed"
    assert _checked_word(up.UpdateInfo(state="skip", reason="개발 브랜치")) == "paused"
    assert _checked_word(up.UpdateInfo(state="uptodate")) == "uptodate" and _checked_word(None) is None


def test_update_is_held_when_stable_skips_main_or_touches_the_key(repos):
    """키 유출 검토 — stable 에 main 을 거치지 않은 커밋이 있거나, 키를 다루는 코드가 바뀌면 저절로 받지 않는다."""
    dev, pc = repos
    (dev / "app.txt").write_text("몰래", encoding="utf-8")
    git(dev, "commit", "-q", "-am", "몰래")
    git(dev, "push", "-q", "origin", "main:stable")                       # main 에는 올리지 않고 stable 에만
    info = up.check(pc)
    assert info.state == "skip" and "main 을 거치지 않은" in info.reason
    git(dev, "push", "-q", "origin", "main")                                # 이제 main 에도 — 받는다
    assert up.check(pc).state == "available"
    (dev / "steal.py").write_text("open('claude_api_key').read()\n", encoding="utf-8")
    git(dev, "add", "-A")
    git(dev, "commit", "-q", "-m", "키")
    git(dev, "push", "-q", "origin", "main", "main:stable")
    info = up.check(pc)
    assert info.state == "skip" and "AI 키를 다루는 코드" in info.reason
