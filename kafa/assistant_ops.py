"""업무 비서가 할 수 있는 일의 등록부 — 무엇을 · 어느 등급으로 · 어디서 실행하는지(설계 docs/proposals/업무비서_전체지시_설계.md).

등급(낮은 것부터): now(바로 — 읽기) · open(바로, 열기 단추 — 화면을 옮김) · confirm(카드 단추로 확인) ·
danger(확인 · 빨강 — 되돌리기 어려운 일) · human(사람만 — 비서는 그 화면을 열어 주기만).
등급의 바닥(floor)은 이 코드가 정한다. 설정(config/assistant_actions.yaml)으로는 끄거나 더 엄하게만 바꿀 수 있고,
더 느슨하게 바꾸는 값은 읽을 때 오류로 막는다(2026-12-21 사용자 '0 1단계 시작', 설계 1-3 · 1-4).

실행 자리: server(이 프로그램이 확인 뒤 바로 — 일정 · 예약) · screen(서버는 '승인됨 + 할 일'만 돌려주고 화면의 허락표 runDirective 가
기존 기능을 부른다 — 확인 창 · 진행 표시 · 잠금이 그대로).
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

LEVELS = ("now", "open", "confirm", "danger", "human")
LEVEL_TEXT = {"now": "바로", "open": "열기", "confirm": "확인", "danger": "확인 · 빨강", "human": "사람만"}


@dataclass(frozen=True)
class Op:
    id: str                 # 도구 이름(propose_ …) 그대로
    floor: str              # 코드가 정한 가장 낮은 등급
    verb: str               # 카드 단추 글자
    run_at: str             # server · screen
    screen: str = ""        # run_at == screen 일 때 화면 허락표(runDirective)의 이름
    what: str = ""          # 사람에게 보일 설명(설정 · 점검 화면)
    args: tuple = ()        # run_at == screen — 화면 허락표에 넘길 값 이름(이것만 넘긴다)
    lock: bool = False      # 적용할 때 앱 잠금(ctx.lock)을 비차단으로 잡나 — 화면에서 그 단추가 잠금을 잡는 길(heavy)이면 같게.
                            # 안에서 스스로 잠그는 일(계정 바꾸기 → 전표 검토 다시 맞추기 · 예약 지금 하기)은 False(같은 잠금을 두 번 잡지 않게)


REGISTRY: dict[str, Op] = {op.id: op for op in (
    Op("propose_add_event", "confirm", "넣기", "server", what="사무실 일정 넣기"),
    Op("propose_move_event", "confirm", "옮기기", "server", what="일정 옮기기"),
    Op("propose_cancel_event", "confirm", "지우기", "server", what="일정 지우기"),
    Op("propose_add_run", "confirm", "예약하기", "server", what="자동 실행 예약"),
    Op("propose_cancel_run", "confirm", "지우기", "server", what="자동 실행 예약 지우기"),
    Op("propose_open", "open", "열기", "screen", screen="open", args=("screen", "client", "period"),
       what="kafa 화면 열기(홈 · 자료 넣기 · 전표 검토 · 수임처 …)"),
    # 2단계 — 가벼운 제안(서버 실행, kafa/assistant_tasks.py). 화면 단추가 부르는 같은 함수
    Op("propose_account_add", "confirm", "넣기", "server", what="수임처 계정표에 계정 넣기(같은 코드를 덮어쓰면 빨강)"),
    Op("propose_account_remove", "confirm", "지우기", "server", what="직접 추가한 계정 지우기"),
    Op("propose_request_sheet", "confirm", "만들기", "server", what="수임처 자료요청서 엑셀 만들기"),
    Op("propose_trash_restore", "confirm", "되살리기", "server", what="휴지통에서 되살리기", lock=True),
    Op("propose_payroll_entries", "confirm", "만들기", "server", what="4대보험 회사분 전표 엑셀 만들기"),
    Op("propose_run_now", "confirm", "지금 하기", "server", what="자동 실행 예약 지금 하기"),
    Op("propose_key_test", "confirm", "시험", "server", what="AI 자동 묻기 키 시험"),
    # 4단계 — 화면 실행(화면 단추가 부르는 기존 함수 — 확인 창 · 진행 표시 · 잠금(409)이 그대로). 모든 수임처 처리하기는 빨강
    Op("propose_prepare", "confirm", "처리하기", "screen", screen="prepare", args=("client",), what="처리하기(한 곳 · 모두)"),
    # AI 자동 묻기는 서버에서 '모든 수임처 처리하기 + 묻기'(run_prepare auto) — 모두 처리하기와 같은 빨강(검토 후속)
    Op("propose_ai_ask", "danger", "묻기", "screen", screen="ai_ask", what="AI 자동 묻기(모든 수임처 처리하기와 함께)"),
    Op("propose_basics", "open", "열기", "screen", screen="basics", args=("client",), what="기초정보 수집 창 열기(도우미)"),
    Op("propose_grid_read", "confirm", "읽기", "screen", screen="grid_read", args=("client", "period", "purpose"),
       what="위하고 표 읽기(도우미 — 읽기만)"),
    Op("propose_finish", "confirm", "열기", "screen", screen="finish", args=("client",), what="업로드본 만들기 확인 창 열기"),
)}

# 비서가 하지 않는 일 — 사람만(그 화면을 열어 주기까지만). 시스템 프롬프트 · 점검에 쓴다(설계 1-4 ②)
HUMAN_ONLY = (
    "위하고 로그인 · 저장 · 전송 · 업로드",
    "대행사 조회 화면의 보안문자",
    "카드번호 · 주민번호 · 사업자번호 · 승인번호 · API 키 · 급여 숫자 넣기",
    "'위하고에 올렸음' 표시",
    "새 수임처 만들기 · 수임처 삭제 · 카드 지우기",
)

# 화면 열기(propose_open)가 갈 수 있는 곳 — 화면 허락표와 1:1(tests 가 맞춰 본다)
OPEN_SCREENS = {
    "home": "홈", "work": "수임처 작업", "intake": "자료 넣기", "review": "전표 검토", "pg": "대행사 조회",
    "uploads": "업로드본", "compare": "대조표", "clients": "수임처 관리", "client": "수임처 상세", "settings": "설정", "trash": "휴지통",
    "ai": "설정 › AI 칸(AI 키 · 자동 묻기)", "assistant_settings": "설정 › 업무 비서(기억한 이름)",
    "payroll": "수임처 상세 › 급여 맞추기",
}
NEEDS_CLIENT = {"work", "client", "payroll"}            # 수임처를 꼭 받는 곳(전표 검토 · 대조표는 없으면 전체)


class OpsError(ValueError):
    """설정이 잘못됨(등급을 내리는 값 등)."""


def _cfg_path(config_dir: str | None) -> Path:
    return Path(config_dir or Path(__file__).resolve().parents[1] / "config") / "assistant_actions.yaml"


def settings(config_dir: str | None = None) -> dict[str, dict]:
    """{도구 이름: {"enabled": bool, "level": 등급}} — 설정은 끄거나 등급을 올리기만. 내리는 값 · 모르는 등급 · 모르는 일은 오류.
    `propose_open: false` 처럼 한 낱말로 적으면 끄기/켜기로 읽는다. enabled 는 true/false 만(문자 'no' 를 켜기로 읽지 않게)."""
    import yaml
    try:
        raw = yaml.safe_load(_cfg_path(config_dir).read_text(encoding="utf-8")) or {}
    except OSError:
        raw = {}
    except yaml.YAMLError as e:
        raise OpsError(f"config/assistant_actions.yaml 을 읽지 못했습니다({type(e).__name__})") from e
    acts = (raw.get("actions") if isinstance(raw, dict) else None) or {}
    if not isinstance(acts, dict):
        raise OpsError("config/assistant_actions.yaml: actions 는 '일 이름: 설정' 모양이어야 합니다")
    unknown = set(acts) - set(REGISTRY)
    if unknown:
        raise OpsError(f"config/assistant_actions.yaml: 모르는 일 {', '.join(sorted(map(str, unknown)))}")
    out = {}
    for op in REGISTRY.values():
        c = acts.get(op.id)
        if c is None:
            c = {}
        elif isinstance(c, bool):
            c = {"enabled": c}
        elif not isinstance(c, dict):
            raise OpsError(f"config/assistant_actions.yaml {op.id}: true · false 또는 enabled · level 로 적어 주세요")
        on = c.get("enabled", True)
        if not isinstance(on, bool):
            raise OpsError(f"config/assistant_actions.yaml {op.id}: enabled 는 true 또는 false")
        lvl = str(c.get("level") or op.floor)
        if lvl not in LEVELS:
            raise OpsError(f"config/assistant_actions.yaml {op.id}: 모르는 등급 '{lvl}'")
        if LEVELS.index(lvl) < LEVELS.index(op.floor):
            raise OpsError(f"config/assistant_actions.yaml {op.id}: 등급을 '{op.floor}' 아래로 내릴 수 없습니다")
        out[op.id] = {"enabled": on, "level": lvl}
    return out


def problem(config_dir: str | None = None) -> str:
    """설정 오류 한 줄(없으면 '') — 화면 · 비서 답에 알린다."""
    try:
        settings(config_dir)
        return ""
    except OpsError as e:
        return str(e)


def safe_settings(config_dir: str | None = None) -> dict[str, dict]:
    """설정이 잘못돼도 비서는 살아 있게 — 그때는 바꾸는 일을 모두 끈다(끄려다 틀린 값이 '모두 켜기'가 되지 않게).
    읽기 도구(일정 · 진행 · look)는 그대로. 오류는 problem() 으로 알린다(검토 후속 — 설정 하나 틀리면 MCP 가 죽었다)."""
    try:
        return settings(config_dir)
    except OpsError:
        return {op.id: {"enabled": False, "level": op.floor} for op in REGISTRY.values()}


def card(tool: str, config_dir: str | None = None) -> dict:
    """제안 카드에 붙일 것 — 등급 · 단추 글자 · 실행 자리 · 화면 이름(서버가 정한다 — AI 가 정하지 않는다)."""
    op = REGISTRY.get(tool)
    if op is None:
        raise OpsError(f"모르는 일 {tool}")
    s = safe_settings(config_dir)[tool]
    return {"level": s["level"], "verb": op.verb, "run_at": op.run_at, "screen": op.screen}


def raise_level(a: str, b: str) -> str:
    """둘 중 높은 등급(값 때문에 올라가는 등급을 더할 때 — 내려가지는 않는다)."""
    return max(a or "confirm", b or "confirm", key=LEVELS.index)


def enabled(tool: str, config_dir: str | None = None) -> bool:
    """AI 에게 보이고 제안할 수 있나 — 끈 일 · '사람만'(human)으로 올린 일은 아니다(사람만 하는 일은 비서가 그 화면을 여는 데까지)."""
    if tool not in REGISTRY:
        return False
    s = safe_settings(config_dir)[tool]
    return s["enabled"] and s["level"] != "human"
