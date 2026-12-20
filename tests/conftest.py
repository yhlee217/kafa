"""테스트 공통 — 개발자 PC 의 실제 운영 파일을 건드리지 않게 막는다.

- 수임처 속성(~/.kafa/clients.yaml) 대신 임시 파일
- 바탕화면 'kafa 세무' 아이콘(kafa-desk setup · kafa-app --make-shortcut) 대신 임시 폴더
- 클로드 API 키(~/.kafa/claude_api_key · ANTHROPIC_API_KEY) — 임시 홈이라 없고, 환경변수도 지운다
- 자동 업데이트(kafa/update.py) — KAFA_NO_UPDATE 로 끈다(개발 PC 에서 시험이 저장소를 git merge 하지 않게)
- 일반 브라우저에 켜진 위하고 창(kafa/winfocus) — 시험 PC 에 위하고 탭이 열려 있어도 보지 않는다
  (아버님 PC 설치 시험에서 수집 시험 4개가 '일반 브라우저로 켜져 있습니다'로 멈춘 것, 2026-12-20). 창을 넣는 시험은 ctx.plain_wehago 로
- kafa-run 기본 폴더(~/kafa-inbox, ~/kafa-out)와 설정(~/.kafa/run.json) 대신 임시 폴더
  (안 막으면 테스트가 실제 ~/kafa-out/_ai 의 질문지를 덮어쓰고 답지를 가져간다)
"""
import pytest


@pytest.fixture(autouse=True)
def _isolated_home_files(tmp_path, monkeypatch):
    from kafa import run_cli
    from kafa.config_loader import load_clients
    home = tmp_path / "_home"
    monkeypatch.setenv("KAFA_CLIENTS", str(home / ".kafa" / "clients.yaml"))
    (home / "Desktop").mkdir(parents=True, exist_ok=True)      # 바탕화면 아이콘도 진짜 바탕화면 대신
    monkeypatch.setenv("KAFA_DESKTOP", str(home / "Desktop"))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)   # 시험이 진짜 클로드 API 를 부르지 않게
    monkeypatch.setenv("KAFA_NO_UPDATE", "1")                 # 시험이 이 저장소를 업데이트(git merge)하지 않게
    monkeypatch.setenv("KAFA_AUTOMATION", "1")                # 자동화 창(기본 끔) — 가짜 창을 쓰는 예전 시험은 켠 채로. 끔은 test_browser_mode 가
    from kafa.screen import actions as _actions
    monkeypatch.setattr(_actions, "_plain_wehago",
                        lambda ctx: list(ctx.plain_wehago[0]()) if ctx.plain_wehago is not None else [])
    monkeypatch.setattr(run_cli, "SETTINGS", home / ".kafa" / "run.json")
    monkeypatch.setattr(run_cli, "DEFAULT_INBOX", home / "kafa-inbox")
    monkeypatch.setattr(run_cli, "DEFAULT_OUT", home / "kafa-out")
    load_clients.cache_clear()
    yield
    load_clients.cache_clear()
