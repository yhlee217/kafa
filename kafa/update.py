"""kafa 프로그램 자동 업데이트 — CI 를 통과한 배포본(stable 브랜치)을 받아 적용한다.

배포 흐름(CI/CD): PR 병합 → main → CI 테스트(우분투 · Windows) 통과 → CI 가 그 커밋을 stable 로 올림 →
kafa 프로그램이 켜질 때(또는 메뉴의 '업데이트') stable 을 받아 적용.

- 설치가 git clone + 편집 설치(pip install -e)라 코드는 git 으로 바꾸면 바로 반영된다.
- 필요한 패키지(pyproject 의 dependencies)가 바뀌었으면 그 패키지만 설치한다 — kafa 자체를 다시 설치하지
  않으므로 켜져 있는 kafa-app.exe 를 건드리지 않는다(“다른 프로세스가 사용 중” 오류가 나지 않는다).
- 건드리지 않는 경우: git 설치가 아님 · 고친 파일이 있음 · main/stable 이 아닌 브랜치 · 앞으로만 갈 수 없음 ·
  인터넷이 안 됨. 그때는 이유만 남기고 그대로 켠다.
- 받은 내용(커밋 제목)은 kafa 폴더 _내부/update.json 에 남겨 화면에 '이번 업데이트'로 보인다.
설정: config/update.yaml.
"""
from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

TRACKED = ("main", "stable")


@dataclass
class UpdateInfo:
    state: str = "skip"            # skip · uptodate · available · updated · failed
    reason: str = ""
    current: str = ""              # 지금 커밋(짧은 것)
    latest: str = ""               # 배포본 커밋
    behind: int = 0
    subjects: list = field(default_factory=list)
    deps_installed: list = field(default_factory=list)
    at: str = ""
    offline: bool = False          # skip 중 확인 자체를 못 한 것(인터넷 · git 오류) — 아니면 일부러 쉰 것(개발 브랜치 · 고친 파일 …)


def settings(config_dir: str | None = None) -> dict:
    import yaml
    base = Path(config_dir) if config_dir else Path(__file__).resolve().parents[1] / "config"
    p = base / "update.yaml"
    cfg = (yaml.safe_load(p.read_text(encoding="utf-8")) or {}) if p.exists() else {}
    import os
    off = bool(os.environ.get("KAFA_NO_UPDATE"))          # 시험 · 개발 중에는 끈다(conftest)
    return {"enabled": bool(cfg.get("enabled", True)) and not off, "remote": str(cfg.get("remote", "origin")),
            "branch": str(cfg.get("branch", "stable")), "fetch_timeout": float(cfg.get("fetch_timeout", 20)),
            "check_every": float(cfg.get("check_every_minutes", 30)) * 60,
            "require_in": str(cfg.get("require_in", "main") or ""),
            "hold_words": [str(w) for w in (cfg.get("hold_words") or ["claude_api_key", "ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL"])]}


def repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _git(root: Path, *args, timeout: float = 30) -> str:
    from kafa.quiet import hidden
    out = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True,
                         encoding="utf-8", errors="replace", timeout=timeout, check=True, **hidden())
    return out.stdout.strip()


def _deps(text: str) -> list[str]:
    import tomllib
    try:
        return list(tomllib.loads(text).get("project", {}).get("dependencies") or [])
    except tomllib.TOMLDecodeError:
        return []


_VERSION_CACHE: dict[str, tuple] = {}


def _head_stamp(root: Path):
    """지금 커밋을 가리키는 것(.git/HEAD 와 그 ref 의 내용) — 같으면 버전도 같다. 읽을 수 없으면 None."""
    g = Path(root) / ".git"
    try:
        head = (g / "HEAD").read_text(encoding="utf-8").strip()
        if head.startswith("ref: "):
            ref = g / head[5:]
            tip = ref.read_text(encoding="utf-8").strip() if ref.exists() else (g / "packed-refs").stat().st_mtime_ns
            return head, tip
        return head, ""
    except OSError:
        return None


def version(root: Path | None = None) -> dict:
    """화면에 보일 버전 — 커밋 앞 7자리와 날짜. git 설치가 아니면 빈 값.
    화면이 몇 분마다 묻는다 — 커밋이 그대로면 git 을 다시 부르지 않는다(부를 때마다 Windows 에서 창이 깜박였다)."""
    root = root or repo_root()
    stamp = _head_stamp(root)
    hit = _VERSION_CACHE.get(str(root))
    if stamp is not None and hit is not None and hit[0] == stamp:
        return dict(hit[1])
    try:
        sha, date = _git(root, "log", "-1", "--format=%h|%cs", timeout=10).split("|")
        out = {"commit": sha, "date": date}
    except (OSError, subprocess.SubprocessError, ValueError):
        return {"commit": "", "date": ""}
    if stamp is not None:
        _VERSION_CACHE[str(root)] = (stamp, out)
    return dict(out)


def check(root: Path | None = None, *, config_dir: str | None = None) -> UpdateInfo:
    """배포본에 새 커밋이 있는지만 본다(받지 않음)."""
    root = root or repo_root()
    cfg = settings(config_dir)
    info = UpdateInfo(at=datetime.now().strftime("%m-%d %H:%M"))
    if not cfg["enabled"]:
        info.reason = "자동 업데이트가 꺼져 있습니다"
        return info
    if not (root / ".git").exists():
        info.reason = "git 으로 받은 설치가 아닙니다"
        return info
    try:
        branch = _git(root, "rev-parse", "--abbrev-ref", "HEAD", timeout=10)
        if branch not in TRACKED:
            info.reason = f"개발 브랜치({branch})라 업데이트하지 않습니다"
            return info
        if _git(root, "status", "--porcelain", "--untracked-files=no", timeout=15):
            info.reason = "고친 파일이 있어 업데이트하지 않습니다"
            return info
        _git(root, "fetch", "--quiet", cfg["remote"], cfg["branch"], timeout=cfg["fetch_timeout"])
        ref = f"{cfg['remote']}/{cfg['branch']}"
        info.current = _git(root, "rev-parse", "--short", "HEAD")
        info.latest = _git(root, "rev-parse", "--short", ref)
        info.behind = int(_git(root, "rev-list", "--count", f"HEAD..{ref}") or 0)
        ahead = int(_git(root, "rev-list", "--count", f"{ref}..HEAD") or 0)
        if info.behind == 0:
            info.state = "uptodate"
        elif ahead:
            info.state, info.reason = "skip", "배포본과 갈라져 있어 업데이트하지 않습니다"
        else:
            info.state = "available"
            info.subjects = [s for s in _git(root, "log", "--format=%s", f"HEAD..{ref}").splitlines() if s][:20]
            why = _hold(root, cfg, ref)
            if why:
                info.state, info.reason = "skip", why
    except subprocess.TimeoutExpired:
        info.state, info.reason, info.offline = "skip", "인터넷이 느려 업데이트를 확인하지 못했습니다", True
    except (OSError, subprocess.SubprocessError) as e:
        info.state, info.reason, info.offline = "skip", f"업데이트를 확인하지 못했습니다({type(e).__name__})", True
    return info


def _hold(root: Path, cfg: dict, ref: str) -> str:
    """저절로 받지 않을 까닭(없으면 '') — 2026-12-22 키 유출 검토:
    ① 배포본이 main 에 없는 커밋이면(stable 에 바로 올린 것 — CI 승격이 아니다) 받지 않는다.
    ② 키를 다루는 코드(claude_api_key · ANTHROPIC_ …)가 바뀌는 업데이트는 사람이 확인한 뒤 받는다(시험 파일 · 문서는 빼고)."""
    main = cfg.get("require_in") or ""
    if main:
        try:
            _git(root, "fetch", "--quiet", cfg["remote"], main, timeout=cfg["fetch_timeout"])
            _git(root, "merge-base", "--is-ancestor", ref, f"{cfg['remote']}/{main}")
        except subprocess.CalledProcessError:
            return "배포본에 main 을 거치지 않은 변경이 있어 저절로 받지 않습니다 — 아드님께 알려 주세요"
    words = cfg.get("hold_words") or []
    if words:
        diff = _git(root, "diff", f"HEAD..{ref}", "--", "*.py", ":(exclude)tests/*", timeout=60)
        added = [ln for ln in diff.splitlines() if ln.startswith("+") and not ln.startswith("+++")]
        if any(w in ln for ln in added for w in words):
            return "AI 키를 다루는 코드가 바뀌는 업데이트라 저절로 받지 않습니다 — 아드님께 확인을 부탁해 주세요"
    return ""


def _pending_file(root: Path) -> Path:
    """설치하지 못한 새 패키지 — 코드는 이미 받아 다음 확인에서 pyproject 가 '바뀌지 않음'이 되므로 따로 적어 두고 다시 시도한다."""
    return root / ".git" / "kafa-pending-deps.json"


def _retry_pending(root: Path, pip=None) -> None:
    f = _pending_file(root)
    try:
        pending = json.loads(f.read_text(encoding="utf-8")) if f.exists() else []
    except (OSError, ValueError):
        pending = []
    if not pending:
        return
    try:
        (pip or _pip_install)(pending)
        f.unlink(missing_ok=True)
    except (OSError, subprocess.SubprocessError):
        pass                                                   # 다음에 또


def apply(root: Path | None = None, *, config_dir: str | None = None, pip=None) -> UpdateInfo:
    """새 배포본이 있으면 앞으로 감기(fast-forward)로 받고, 바뀐 패키지만 설치한다. 앞서 설치하지 못한 패키지는 먼저 다시 시도한다."""
    root = root or repo_root()
    if (root / ".git").is_dir():
        _retry_pending(root, pip)
    info = check(root, config_dir=config_dir)
    if info.state != "available":
        return info
    cfg = settings(config_dir)
    ref = f"{cfg['remote']}/{cfg['branch']}"
    try:
        before = (root / "pyproject.toml").read_text(encoding="utf-8") if (root / "pyproject.toml").exists() else ""
        _git(root, "merge", "--ff-only", "--quiet", ref, timeout=60)
        after = (root / "pyproject.toml").read_text(encoding="utf-8") if (root / "pyproject.toml").exists() else ""
        new = sorted(set(_deps(after)) - set(_deps(before)))
        if new:
            try:
                (pip or _pip_install)(new)
            except (OSError, subprocess.SubprocessError):
                _pending_file(root).write_text(json.dumps(new, ensure_ascii=False), encoding="utf-8")   # 다음에 다시
                raise
            info.deps_installed = new
        info.state, info.current = "updated", _git(root, "rev-parse", "--short", "HEAD")
    except (OSError, subprocess.SubprocessError) as e:
        info.state, info.reason = "failed", f"업데이트를 적용하지 못했습니다({type(e).__name__})"
    return info


def _pip_install(packages: list[str]) -> None:
    from kafa.quiet import hidden
    subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", *packages],
                   capture_output=True, text=True, timeout=600, check=True, **hidden())


def record(base: Path, info: UpdateInfo) -> None:
    """적용한 업데이트를 _내부/update.json 에 남긴다(화면의 '이번 업데이트')."""
    if info.state != "updated":
        return
    p = Path(base) / "_내부" / "update.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(asdict(info), ensure_ascii=False, indent=1), encoding="utf-8")


def last_update(base: Path) -> dict | None:
    p = Path(base) / "_내부" / "update.json"
    try:
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
    except ValueError:
        return None
