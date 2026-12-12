"""사무실 정보(보내는 사람) — 수임처에 보내는 글 · 자료요청서에 넣는 사무실 이름. **이 PC 에만** 둔다.

저장 위치는 수임처 속성 옆(~/.kafa/office.yaml — 레포 밖). 처리 · 추천 · 클로드는 읽지 않는다(보낼 글을 만드는 화면만).
"""
from __future__ import annotations

from pathlib import Path

MAX_NAME = 40


def office_path() -> Path:
    from kafa.config_loader import local_clients_path
    return local_clients_path().with_name("office.yaml")


def load_name() -> str:
    import yaml
    p = office_path()
    try:
        data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    except (OSError, ValueError):
        return ""
    return str((data or {}).get("name") or "").strip()[:MAX_NAME]


def save_name(name: str) -> str:
    """사무실 이름을 저장한다(빈 값이면 지운다). 저장한 이름을 돌려준다."""
    import yaml
    name = " ".join(str(name or "").split())[:MAX_NAME]
    p = office_path()
    if not name:
        p.unlink(missing_ok=True)
        return ""
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("# 수임처에 보내는 글 · 자료요청서에 넣는 사무실 이름 — kafa 프로그램이 만든 파일\n"
                 + yaml.safe_dump({"name": name}, allow_unicode=True), encoding="utf-8")
    return name
