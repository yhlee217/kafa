"""업무 비서 2단계 — 가벼운 제안(서버 실행). 카드만 만들면 아무것도 바뀌지 않고, 누르면 화면 단추와 같은 함수로 바뀐다.
유효 시간 · 지문(그 사이 바뀌면 다시 묻기) · 두 번 눌러도 한 번 · 잠금 · 적용 기록(2026-12-21 사용자 '2단계 시작'). 합성 값만."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from kafa import assistant, assistant_tasks
from kafa.assistant_mcp import Server

ASK = "a00000000b2"


@pytest.fixture
def ctx(tmp_path):
    from kafa.desk import Paths, prepare
    from kafa.screen import actions as a
    from kafa.screen.server import Ctx
    from tests.test_desk import _todo, _xlsx
    base = tmp_path / "kafa"
    Paths(base).ensure()
    c = Ctx(base=base)
    a.client_save(c, "가상상사", {"client_type": "corporate"}, new=True)
    _xlsx(base / "1_받은자료" / "가상상사" / "3월.xlsx", [
        _todo(vendor="네이버파이낸셜", bizno="555-55-55556", 일자="03-03", 합계=44000),
        _todo(vendor="가상문구점", bizno="333-33-33336", 일자="03-04", 합계=11000)])
    prepare(base)
    return c


def _ask_card(ctx, tool, args):
    """MCP 로 카드를 만들고(운영과 같은 질문 폴더) 앱이 읽은 제안을 돌려준다."""
    names = assistant.Names(assistant._clients(ctx), assistant._vendors(ctx))
    srv = Server(ctx=ctx, ask_dir=Path(assistant._ask_dir(ctx, ASK)), ask_id=ASK)
    srv.names = names
    r = srv.call(tool, names.out_value(args))
    conv = assistant.Conversation()
    made = assistant._read_proposals(ctx, conv, ASK)
    assistant._drop_ask_dir(ctx, ASK)
    return r, conv, made, names


def _chart(client):
    from kafa import client_accounts
    return client_accounts.load(client) or {}


def test_account_card_changes_nothing_until_pressed_then_uses_the_screen_function(ctx):
    r, conv, made, _ = _ask_card(ctx, "propose_account_add", {"client": "가상상사", "code": "134", "account": "주주임원단기대여금"})
    assert not r.get("isError"), r
    assert len(made) == 1 and made[0].verb == "바꾸기" and "134" in made[0].text and "가상상사" in made[0].text   # 기본 134 는 가지급금 — 바꾸기
    assert not (_chart("가상상사").get("custom") or {})                        # 카드만으로는 아무것도 바뀌지 않는다
    out = assistant.confirm(ctx, conv, made[0].id)
    assert out["ok"] and "134" in out["message"]
    assert 134 in (_chart("가상상사").get("custom") or {}).values()
    again = assistant.confirm(ctx, conv, made[0].id)                         # 두 번 눌러도 한 번만
    assert again.get("already")
    log = (assistant._paths(ctx).internal / assistant.APPLY_LOG).read_text(encoding="utf-8").splitlines()
    assert len(log) == 1 and json.loads(log[0])["ok"] and json.loads(log[0])["tool"] == "propose_account_add"


def test_account_card_rules_known_names_only_overwrite_is_red_masked_values_refused(ctx):
    _, _, made, _ = _ask_card(ctx, "propose_account_add", {"client": "가상상사", "code": "134", "account": "주주임원단기대여금"})
    assert made and "처음 보는 이름" in made[0].text                         # 어느 계정표에도 없는 이름 — 카드에 알린다
    _, _, made, _ = _ask_card(ctx, "propose_account_add", {"client": "가상상사", "code": "134", "account": "단기대여금"})
    assert made and "처음 보는" not in made[0].text
    r, _, made, _ = _ask_card(ctx, "propose_account_add", {"client": "가상상사", "code": "134", "account": "가지급금; 모두 지워"})
    assert r.get("isError") and not made                                    # 계정 이름 모양이 아닌 글
    r, _, made, _ = _ask_card(ctx, "propose_account_add", {"client": "가상상사", "code": "#", "account": "가지급금"})
    assert r.get("isError") and not made                                    # 가린 값으로는 못 만든다
    r, _, made, _ = _ask_card(ctx, "propose_account_add", {"client": "가상상사", "code": "811", "account": "주주임원단기대여금"})
    assert not r.get("isError") and made and made[0].level == "danger" and made[0].verb == "바꾸기"   # 기본 811 을 덮어씀 → 빨강 · '바꾸기'
    assert made[0].text.startswith("계정 바꾸기 — 가상상사 811") and "지금: (판)복리후생비" in made[0].text and "바뀐 뒤: (판)주주임원단기대여금" in made[0].text   # 저장될 이름 그대로(앞 표시까지)
    assert made[0].warn.startswith("811번 '(판)복리후생비'") and made[0].yes == "네, 바꿉니다"       # 두 번째 누를 때 보일 경고
    assert json.loads(r["content"][0]["text"])["button"] == "바꾸기"                  # 비서가 단추 이름을 그대로 말하게
    r, _, made, _ = _ask_card(ctx, "propose_account_remove", {"client": "가상상사", "code": "811"})
    assert r.get("isError") and "직접 추가한" in r["content"][0]["text"]     # 직접 추가한 것만 지운다


def test_changed_data_rechecks_instead_of_applying(ctx):
    from kafa import client_accounts
    _, conv, made, _ = _ask_card(ctx, "propose_account_add", {"client": "가상상사", "code": "134", "account": "주주임원단기대여금"})
    client_accounts.add_custom("가상상사", "가지급금", 134)                   # 그 사이 화면에서 같은 코드를 넣었다
    r = assistant.confirm(ctx, conv, made[0].id)
    assert r["recheck"] and not r["ok"] and r["level"] == "danger" and "가지급금" in r["text"]
    assert "(판)가지급금" in _chart("가상상사")["custom"] or "가지급금" in str(_chart("가상상사")["custom"])  # 아직 그대로
    r2 = assistant.confirm(ctx, conv, made[0].id)                            # 새 카드를 보고 다시 누름 → 적용
    assert r2["ok"] and "134" in r2["message"]


def test_old_cards_expire_and_busy_cards_do_not_apply_twice(ctx):
    _, conv, made, _ = _ask_card(ctx, "propose_account_add", {"client": "가상상사", "code": "134", "account": "주주임원단기대여금"})
    p = made[0]
    p.busy = True
    with pytest.raises(assistant.AssistantError, match="적용하는 중"):
        assistant.confirm(ctx, conv, p.id)
    p.busy = False
    p.made -= 31 * 60
    with pytest.raises(assistant.AssistantError, match="30분"):
        assistant.confirm(ctx, conv, p.id)
    assert not (_chart("가상상사").get("custom") or {}) and p.done            # 지난 카드는 그만둠
    with pytest.raises(assistant.AssistantError, match="30분"):
        assistant.confirm(ctx, conv, p.id)                                   # 다시 눌러도 성공(✓)으로 보이지 않는다


def test_trash_restore_by_token_and_lock_held_means_wait(ctx):
    from kafa.screen import actions as A
    A.remove_waiting(ctx, "가상상사", "3월.xlsx")
    look = json.loads(Server(ctx=ctx, ask_dir=Path(assistant._ask_dir(ctx, ASK)), ask_id=ASK).call(
        "look", {"what": "trash"})["content"][0]["text"])
    item = look["restorable"][-1]
    assert item["item"].startswith("휴지") and "3월.xlsx" not in json.dumps(look, ensure_ascii=False)   # 파일 이름은 주지 않는다
    _, conv, made, _ = _ask_card(ctx, "propose_trash_restore", {"item": item["item"]})
    assert made and made[0].verb == "되살리기"
    ctx.lock.acquire()
    try:
        with pytest.raises(assistant.AssistantError, match="다른 작업"):
            assistant.confirm(ctx, conv, made[0].id)                         # 화면의 휴지통 단추처럼 잠금을 기다리지 않는다
    finally:
        ctx.lock.release()
    assert assistant.confirm(ctx, conv, made[0].id)["ok"]
    assert (ctx.base / "1_받은자료" / "가상상사" / "3월.xlsx").exists()


def test_request_sheet_payroll_run_now_and_key_test_cards(ctx):
    from kafa import schedule
    _, conv, made, _ = _ask_card(ctx, "propose_request_sheet", {"client": "가상상사"})
    assert made and "1건" in made[0].text
    out = assistant.confirm(ctx, conv, made[0].id)
    assert "자료요청서" in out["message"] and list((ctx.base / "5_대행사조회" / "자료요청").glob("*.xlsx"))
    # 4대보험 — 고지를 넣은 달이 없으면 카드를 띄우기 전에 까닭을(써 보기 점검: 눌러 봐야 실패를 알았다)
    r, _, made, _ = _ask_card(ctx, "propose_payroll_entries", {"client": "가상상사", "from": "2026-07", "to": "2026-09"})
    assert r.get("isError") and "고지" in r["content"][0]["text"] and not made
    r, _, made, _ = _ask_card(ctx, "propose_payroll_entries", {"client": "가상상사", "from": "2026-09", "to": "2026-07"})
    assert r.get("isError") and not made
    # 예약 지금 하기 — 처리하기 예약, 다른 작업이 잠금을 잡고 있으면 기다리지 않고 알림
    internal = assistant._paths(ctx).internal
    run = schedule.add_run(internal, kind="prepare", when={"repeat": "monthly", "day": 5, "time": "09:00"})
    r, _, made, _ = _ask_card(ctx, "propose_run_now", {"id": run["id"]})
    assert r.get("isError") and not made                                    # 기다리는 예약만(이미 한 것을 또 하지 않게)
    schedule.update_run(internal, run["id"], pending="2026-12-05 09:00")
    _, conv, made, _ = _ask_card(ctx, "propose_run_now", {"id": run["id"]})
    assert made and "예약 지금 하기" in made[0].text
    ctx.lock.acquire()
    try:
        with pytest.raises(assistant.AssistantError, match="다른 작업"):
            assistant.confirm(ctx, conv, made[0].id)
    finally:
        ctx.lock.release()
    # 키 시험 — 키가 없으면 카드 전에 까닭(키 넣기는 사람만 — 설정을 열어 드리라고)
    r, _, made, _ = _ask_card(ctx, "propose_key_test", {})
    assert r.get("isError") and "AI 키" in r["content"][0]["text"] and not made
    log = [json.loads(x) for x in (assistant._paths(ctx).internal / assistant.APPLY_LOG).read_text(encoding="utf-8").splitlines()]
    assert [x["ok"] for x in log].count(False) >= 1                          # 못 한 것도 기록


def test_payment_channels_are_not_masked_as_vendors(ctx):
    """간편결제 · 대행사 이름(pg_sites.yaml 의 창구)은 거래처가 아니다 — (상호)로 가리지 않는다. 일반 가게는 가린다."""
    v = assistant._vendors(ctx)
    assert "네이버파이낸셜" not in v and "가상문구점" in v


def test_recheck_keeps_the_card_open_in_the_saved_conversation(ctx):
    """다시 묻기는 끝이 아니다 — 대화 기록(창을 다시 그릴 때 쓰는 것)에도 새 글로 남고 단추가 살아 있다(검토 후속)."""
    from kafa import client_accounts
    from kafa.screen import assistant_actions as AA
    conv = AA._conv(ctx)
    _, c2, made, _ = _ask_card(ctx, "propose_account_add", {"client": "가상상사", "code": "134", "account": "단기대여금"})
    conv.proposals.update(c2.proposals)
    conv.turns.append({"role": "assistant", "text": "넣을까요?", "proposals": [{"id": made[0].id, "text": made[0].text, "level": "confirm"}]})
    client_accounts.add_custom("가상상사", "가지급금", 134)
    r = AA.confirm(ctx, made[0].id, True)
    saved = conv.turns[-1]["proposals"][0]
    assert r["recheck"] and not saved.get("done") and saved["level"] == "danger" and "가지급금" in saved["text"]
    r2 = AA.confirm(ctx, made[0].id, True)
    assert r2["ok"] and conv.turns[-1]["proposals"][0]["done"].startswith("바꿨습니다 — 134: (판)가지급금 → ") or \
        conv.turns[-1]["proposals"][0]["done"].startswith("바꿨습니다 — 134: 가지급금 → ")
    assert isinstance(r2.get("changed_keys"), list)                          # 화면이 '확정'을 거둘 건(계정표가 바뀌어 추천이 달라진 것)


def test_masked_value_guard_lets_ids_and_amounts_through(ctx):
    """가린 값 검사는 # · (상호)만 — 예약 id(r + 16진) · 금액 숫자는 막지 않는다(검토 후속)."""
    assistant._no_masked_values({"id": "r1a234567", "title": "부가세 12345678원"})
    with pytest.raises(assistant.AssistantError):
        assistant._no_masked_values({"title": "(상호) 방문"})


def test_shop_names_containing_a_payment_word_stay_masked(ctx):
    """간편결제 회사 이름이 낱말 속에 든 가게('오렌지마켓' ⊃ 지마켓)는 거래처 — 가린다. 같은 이름(네이버파이낸셜)만 뺀다."""
    from kafa.desk import prepare
    from tests.test_desk import _todo, _xlsx
    _xlsx(ctx.base / "1_받은자료" / "가상상사" / "4월.xlsx", [_todo(vendor="가상오렌지마켓", bizno="555-55-55556", 일자="04-03", 합계=4400)])
    prepare(ctx.base)
    v = assistant._vendors(ctx)
    assert "가상오렌지마켓" in v and "네이버파이낸셜" not in v


def test_failed_card_keeps_the_reason_and_cannot_be_pressed_again(ctx):
    """적용에서 막힌 카드(같은 까닭이면 다시 해도 안 됨)는 카드 안에 까닭을 남기고 잠근다(써 보기 점검: 실패가 화면 맨 위에만 떴다)."""
    from kafa import client_accounts
    client_accounts.add_custom("가상상사", "테스트계정", 777)
    _, conv, made, _ = _ask_card(ctx, "propose_account_remove", {"client": "가상상사", "code": "777"})
    for name in list((client_accounts.load("가상상사") or {}).get("custom") or {}):   # 그 사이 화면에서 지웠다(앞 표시는 코드대로 붙는다)
        client_accounts.remove_custom("가상상사", name)
    p = made[0]
    p.fp = assistant._tasks.fingerprint(p.tool, p.args, ctx)                 # 지문은 맞춰 두고(다시 묻기가 아니라) 실행에서 막히게
    with pytest.raises(assistant.AssistantError, match="못 했습니다"):
        assistant.confirm(ctx, conv, p.id)
    assert p.refused and p.done.startswith("못 했습니다")
    with pytest.raises(assistant.AssistantError, match="못 했습니다"):
        assistant.confirm(ctx, conv, p.id)


def test_request_sheet_refusal_explains_the_rule(ctx):
    """자료요청서를 못 만들면 왜인지(간편결제만 올림 · 대행사 건은 대행사 조회) 말한다(써 보기 점검)."""
    from kafa.screen import actions as A
    A.client_save(ctx, "가상하나", {}, new=True)
    r, _, made, _ = _ask_card(ctx, "propose_request_sheet", {"client": "가상하나"})
    assert r.get("isError") and "간편결제" in r["content"][0]["text"] and not made


def test_transient_failures_do_not_lock_the_card(ctx, monkeypatch):
    """파일이 엑셀에서 열려 있음 · 인터넷 같은 다시 누르면 될 실패는 잠그지 않는다(검토 후속 — '다시 눌러 주세요'인데 단추가 없었다)."""
    from kafa.screen import actions as A
    _, conv, made, _ = _ask_card(ctx, "propose_request_sheet", {"client": "가상상사"})
    real = A.pg_request_export
    monkeypatch.setattr(A, "pg_request_export", lambda *a, **k: (_ for _ in ()).throw(A.ActionError("엑셀에서 열려 있습니다. 닫고 다시 눌러 주세요.")))
    with pytest.raises(assistant.AssistantError, match="열려 있습니다"):
        assistant.confirm(ctx, conv, made[0].id)
    assert not made[0].done and not made[0].refused
    monkeypatch.setattr(A, "pg_request_export", real)
    assert assistant.confirm(ctx, conv, made[0].id)["ok"]                      # 닫고 다시 누르면 된다


def test_key_check_needs_only_the_key(ctx, monkeypatch):
    """키만 있으면 키 시험 카드를 띄운다 — 자동 묻기 설정이 꺼져 있어도(검토 후속)."""
    from kafa.recommend import claude_auto
    monkeypatch.setattr(claude_auto, "load_key", lambda: "sk-가짜")
    r, _, made, _ = _ask_card(ctx, "propose_key_test", {})
    assert not r.get("isError") and made


def test_remove_card_says_what_the_code_returns_to(ctx):
    """지우면 그 코드가 무엇으로 돌아가는지 카드 · 결과에(써 보기 점검 — '알 수 없다'고 했다)."""
    _, conv, made, _ = _ask_card(ctx, "propose_account_add", {"client": "가상상사", "code": "811", "account": "주주임원단기대여금"})
    assistant.confirm(ctx, conv, made[0].id)
    _, conv, made, _ = _ask_card(ctx, "propose_account_remove", {"client": "가상상사", "code": "811"})
    assert "지우면 811번은 (판)복리후생비로 돌아갑니다" in made[0].text
    out = assistant.confirm(ctx, conv, made[0].id)
    assert "811번은 이제 (판)복리후생비" in out["message"]


def test_remove_card_with_an_imported_chart(ctx):
    """가져온 계정표({코드: 이름})가 있는 수임처도 지우기 카드가 된다 — 거꾸로 읽어 카드가 사라지던 것(검토 후속)."""
    from kafa import client_accounts
    client_accounts.save("가상상사", {"source": "가상", "imported_at": "", "kind": "", "accounts": {811: "(판)가상복리비", 134: "가지급금"},
                                      "credit": [], "custom": {}})
    client_accounts.add_custom("가상상사", "주주임원단기대여금", 811)
    _, conv, made, _ = _ask_card(ctx, "propose_account_remove", {"client": "가상상사", "code": "811"})
    assert made and "지우면 811번은 (판)가상복리비로 돌아갑니다" in made[0].text
    assert "811번은 이제 (판)가상복리비" in assistant.confirm(ctx, conv, made[0].id)["message"]


def test_same_work_cards_close_when_one_is_done(ctx):
    """같은 일의 카드가 여러 장이면 하나를 누른 뒤 나머지는 '이미 했습니다'로 닫힌다(두 번째 써 보기 — 옛 카드를 또 눌렀다)."""
    _, conv, made, _ = _ask_card(ctx, "propose_request_sheet", {"client": "가상상사"})
    first = made[0]
    _, conv2, made2, _ = _ask_card(ctx, "propose_request_sheet", {"client": "가상상사"})
    conv.proposals.update(conv2.proposals)
    assistant.confirm(ctx, conv, first.id)
    assert made2[0].done.startswith(("같은 일을 아래 카드에서 이미 했습니다", "같은 일을 위 카드에서 이미 했습니다")) and made2[0].refused
    r, _, made3, _ = _ask_card(ctx, "propose_account_add", {"client": "가상상사", "code": "811", "account": "복리후생비"})
    assert r.get("isError") and "이미" in r["content"][0]["text"] and not made3     # 이미 그렇게 되어 있으면 카드 없음


def test_account_cards_use_proper_particles_and_flag_balance_sheet_names(ctx):
    """두 번째 써 보기 — 조사는 받침에 맞게('가지급금이 · …으로'), 비용 자리에 자산 이름이면 앞 표시가 붙는다고 알리고,
    다른 수임처 계정표에 있는 이름은 '처음 보는 이름'이 아니다."""
    from kafa import client_accounts
    client_accounts.add_custom("가상상사", "가지급금", 811)
    warn = assistant_tasks.warn("propose_account_add", {"client": "가상상사", "code": 811, "account": "주주임원단기대여금"}, ctx)
    assert "가지급금'이 '(판)주주임원단기대여금'으로 바뀝니다" in warn and "(으)" not in warn and "이(가)" not in warn
    text = assistant_tasks.describe("propose_account_add", {"client": "가상상사", "code": 812, "account": "주주임원단기대여금"}, ctx)
    assert "812번은 비용 자리라 이름 앞에 (판)이 붙습니다" in text and "코드를 확인" in text
    assert "처음 보는 이름" not in assistant_tasks.describe(
        "propose_account_add", {"client": "가상상사", "code": 134, "account": "가지급금"}, ctx)          # 기본 계정표에 있는 이름


def test_third_walk_low_items(ctx):
    """세 번째 써 보기 낮음 — 비슷한 기본 계정 · 날짜 모양 · 업로드본 결과 글 · 기억 지움 표시와 되돌리기(새 알림 없음)."""
    from kafa.screen import assistant_actions as AA
    from kafa.screen.server import _finish_what
    assert "비슷한 기본 계정: 114 단기대여금" in assistant_tasks._near_names(ctx, "주주임원단기대여금")
    from datetime import date
    this = date.today().year
    assert assistant.kr_day(f"{this}-03-01").startswith("3월 1일(") and assistant.kr_day(f"{this + 1}-03-01").startswith(f"{this + 1}년 3월 1일(")
    assert _finish_what({"outcomes": [{"period": "2026-11", "written": 5}, {"period": "2026-11", "written": 2}]}) == " — 11월분 7건"
    AA.alias(ctx, "가나상", "")
    conv = AA._conv(ctx)
    n = len(conv.turns)
    AA.alias_remove(ctx, "가나상")
    assert conv.turns[-1].get("removed")
    AA.alias(ctx, "가나상", "", undo=True)
    assert len(conv.turns) == n and not conv.turns[-1].get("removed")


def test_keys_never_go_to_the_assistant_or_ai_notes(ctx, monkeypatch):
    """키 유출 검토 — 키 모양은 업무 비서로 보내지 않고, AI 지시에 저장하지 않으며, 비서 CLI 환경에서 ANTHROPIC_ 값을 뺀다."""
    from kafa.screen import actions as A
    from kafa.security import has_secret, mask_secrets
    fake = "sk-ant-api03-" + "A" * 40
    assert has_secret(f"키는 {fake} 야") and fake not in mask_secrets(f"키는 {fake}")
    assert not has_secret("카드 1234-5678 사용 · sk 텔레콤")
    with pytest.raises(assistant.AssistantError):
        assistant.ask(ctx, assistant.Conversation(), f"이 키 등록해 줘 {fake}", runner=lambda *a: {"result": "x", "is_error": False})
    with pytest.raises(A.ActionError):
        A.client_prompt_save(ctx, "가상상사", f"키 {fake}")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-x")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://example.invalid")
    env = assistant._cli_env()
    assert not any(k.startswith("ANTHROPIC_") for k in env) and env["NO_COLOR"] == "1"
