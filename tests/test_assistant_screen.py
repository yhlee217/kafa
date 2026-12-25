"""업무 비서 4단계 — 화면 실행 카드(처리하기 · AI 자동 묻기 · 기초정보 수집 창 · 위하고 표 읽기 · 업로드본 확인 창).
서버는 '승인됨 + 화면 허락표의 할 일'만 돌려주고, 화면이 기존 단추 기능을 부른다. 결과 한 줄은 대화에 남는다(2026-12-21 사용자 '4단계 시작'). 합성 값만."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from kafa import assistant
from kafa.assistant_mcp import Server

ASK = "a00000000d4"


@pytest.fixture
def ctx(tmp_path):
    from kafa.desk import Paths
    from kafa.screen import actions as a
    from kafa.screen.server import Ctx
    from tests.test_desk import _todo, _xlsx
    base = tmp_path / "kafa"
    Paths(base).ensure()
    c = Ctx(base=base)
    for n in ("가상A", "가상B"):
        a.client_save(c, n, {}, new=True)
    _xlsx(base / "1_받은자료" / "가상A" / "3월.xlsx", [_todo(vendor="가상문구A", bizno="111-11-11119", 업태="도소매", 종목="문구", 일자="03-03", 합계=11000)])
    _xlsx(base / "1_받은자료" / "가상B" / "3월.xlsx", [_todo(vendor="가상공구B", bizno="222-22-22227", 업태="제조", 종목="공구", 일자="03-04", 합계=22000)])
    from kafa.screen.server import run_prepare
    run_prepare(c)                                    # 화면의 처리하기(처리한 파일 기록까지)
    return c


def _card(ctx, conv, tool, args):
    names = conv.names(ctx)
    srv = Server(ctx=ctx, ask_dir=Path(assistant._ask_dir(ctx, ASK)), ask_id=ASK)
    srv.names = names
    r = srv.call(tool, names.out_value(args))
    made = assistant._read_proposals(ctx, conv, ASK)
    assistant._drop_ask_dir(ctx, ASK)
    return r, made


def test_screen_cards_hand_only_listed_values_to_the_screen(ctx):
    ctx.claude_client = object()                                                         # AI 키가 있는 것으로(묻기 카드는 키가 있어야)
    conv = assistant.Conversation()
    _, made = _card(ctx, conv, "propose_prepare", {"client": "가상A"})
    p = made[0]
    assert (p.run_at, p.screen, p.level, p.verb) == ("screen", "prepare", "confirm", "처리하기") and "가상A" in p.text
    out = assistant.confirm(ctx, conv, p.id)
    assert out["directive"] == {"screen": "prepare", "args": {"client": "가상A"}}
    _, made = _card(ctx, conv, "propose_prepare", {})
    assert made[0].level == "danger" and "모든 수임처" in made[0].text                 # 모두 처리하기는 빨강(두 번)
    _, made = _card(ctx, conv, "propose_grid_read", {"client": "가상B", "period": "2026-03", "purpose": "compare"})
    out = assistant.confirm(ctx, conv, made[0].id)
    assert out["directive"] == {"screen": "grid_read", "args": {"client": "가상B", "period": "2026-03", "purpose": "compare"}}
    r, made = _card(ctx, conv, "propose_grid_read", {"client": "가상B", "purpose": "compare"})
    assert r.get("isError") and not made                                               # 대조표는 달이 필요
    for tool, args, screen in (("propose_ai_ask", {}, "ai_ask"), ("propose_basics", {"client": "가상A"}, "basics"),
                               ("propose_finish", {"client": "가상A"}, "finish")):
        _, made = _card(ctx, conv, tool, args)
        assert assistant.confirm(ctx, conv, made[0].id)["directive"]["screen"] == screen
        if tool == "propose_ai_ask":
            assert made[0].level == "danger"                                          # 실제로는 모든 수임처 처리하기 — 빨강
    r, made = _card(ctx, conv, "propose_finish", {"client": "수임처99"})
    assert r.get("isError") and not made


def test_result_line_goes_into_the_conversation_once_and_is_masked_when_sent(ctx):
    conv = assistant.Conversation()
    _, made = _card(ctx, conv, "propose_prepare", {"client": "가상A"})
    with pytest.raises(assistant.AssistantError):
        assistant.add_note(ctx, conv, made[0].id, "끝")                                # 누르기 전에는 적지 않는다
    assistant.confirm(ctx, conv, made[0].id)
    r = assistant.add_note(ctx, conv, made[0].id, "받은 자료 1개 처리 · 확인할 건 1 · 계정 빈 건 1")
    assert r["done"] == "끝남 — 받은 자료 1개 처리 · 확인할 건 1 · 계정 빈 건 1" and made[0].done == r["done"]   # 카드에도 결과
    assert assistant.add_note(ctx, conv, made[0].id, "또")["already"]
    assert [t["role"] for t in conv.turns].count("note") == 1
    seen = {}

    def runner(system, prompt, names, ask_id):
        seen["prompt"] = prompt
        return {"result": "네", "is_error": False}
    assistant.ask(ctx, conv, "어떻게 됐어?", runner=runner)
    assert "화면(담당자가 화면 · 단추로 한 일): " in seen["prompt"] and "확인할 건 1" in seen["prompt"]
    assert "가상A" not in seen["prompt"]                                                 # 결과 줄도 보낼 때 가린다
    _, made = _card(ctx, conv, "propose_account_add", {"client": "가상A", "code": "134", "account": "단기대여금"})
    assert assistant.confirm(ctx, conv, made[0].id)["ok"]                              # 적용까지 된 서버 실행 카드도
    with pytest.raises(assistant.AssistantError):
        assistant.add_note(ctx, conv, made[0].id, "끝")                                # 결과 줄을 받지 않는다(화면 실행만)


def test_one_client_prepare_keeps_other_clients_questions(ctx):
    """설계 3장 13번 확인 — 수임처 하나씩 처리해도 AI 질문 파일에 다른 수임처의 물을 것이 남는다(비서 카드로 한 곳씩 처리해도 잃지 않음)."""
    from kafa.desk import QUESTION_FILE, Paths, prepare
    q = Paths(ctx.base).claude / QUESTION_FILE

    def asks():
        return {(x.get("업태"), x.get("종목")) for x in json.loads(q.read_text(encoding="utf-8"))["questions"]}
    before = asks()
    assert {("도소매", "문구"), ("제조", "공구")} <= before
    prepare(ctx.base, clients={"가상A"})
    assert asks() == before


def test_upload_card_only_for_processed_clients(ctx):
    """처리하지 않은 받은 자료가 있거나 전표 검토에 그 수임처 건이 없으면 업로드본 카드를 만들지 않는다(검토 후속 —
    확인 창이 '전표 0건'으로 열려 검토 없이 업로드본이 될 수 있었다)."""
    from kafa.screen import actions as a
    from tests.test_desk import _todo, _xlsx
    a.client_save(ctx, "가상C", {}, new=True)
    conv = assistant.Conversation()
    r, made = _card(ctx, conv, "propose_finish", {"client": "가상C"})
    assert r.get("isError") and "전표 검토" in r["content"][0]["text"] and not made
    _xlsx(ctx.base / "1_받은자료" / "가상A" / "4월.xlsx", [_todo(vendor="가상문구A", bizno="111-11-11119", 일자="04-03", 합계=5500)])
    r, made = _card(ctx, conv, "propose_finish", {"client": "가상A"})
    assert r.get("isError") and "처리하지 않은" in r["content"][0]["text"] and not made


def test_ai_ask_card_needs_a_key_before_it_reprocesses_everything(ctx):
    """AI 자동 묻기는 서버에서 모든 수임처를 다시 처리한 뒤 묻는다 — 키가 없으면 카드부터 막는다(써 보기 점검)."""
    conv = assistant.Conversation()
    r, made = _card(ctx, conv, "propose_ai_ask", {})
    assert r.get("isError") and "AI 키" in r["content"][0]["text"] and not made


def test_discarding_the_review_sheet_makes_received_files_unprocessed_again(ctx):
    """전표 검토를 지우면 받은 파일은 다시 '처리 전' — 홈 보드가 '자료 없음'으로 보여 같은 파일을 다시 넣게 만들던 것(써 보기 점검)."""
    from kafa.desk import QUESTION_FILE, Paths
    from kafa.screen import actions as a
    paths = a._paths(ctx)
    assert a.processed_files(paths)
    a.discard_sheet(ctx)
    assert not a.processed_files(paths) and not (Paths(ctx.base).claude / QUESTION_FILE).exists()
    row = next(c for c in a.progress(ctx, "2026-03")["clients"] if c["client"] == "가상A")
    assert row["waiting"] >= 1                                                         # 보드에 '처리 전'으로


def test_look_files_separates_already_processed_files(ctx):
    """받은자료 폴더에 남은 처리한 파일을 '처리 안 한 파일'로 세지 않는다(써 보기 점검 — 비서가 '처리 안 함'이라고 했다)."""
    srv = Server(ctx=ctx, ask_dir=Path(assistant._ask_dir(ctx, ASK)), ask_id=ASK)
    srv.names = assistant.Conversation().names(ctx)
    rows = json.loads(srv.call("look", {"what": "files"})["content"][0]["text"])["clients"]
    assert rows and all(r["not_processed"] == 0 and r["already_processed"] >= 1 for r in rows)


def test_prepare_card_tells_no_files_apart_from_already_processed(ctx):
    from kafa.screen import actions as a
    a.client_save(ctx, "가상빈곳", {}, new=True)
    conv = assistant.Conversation()
    _, made = _card(ctx, conv, "propose_prepare", {"client": "가상빈곳"})
    assert "받은 자료가 없습니다" in made[0].text
    _, made = _card(ctx, conv, "propose_prepare", {"client": "가상A"})
    assert "이미 처리한 자료를 다시 읽습니다" in made[0].text


def test_client_screen_discard_removes_only_that_client(ctx):
    """수임처 화면의 '전표 검토 삭제'는 그 수임처 건만 — 모든 수임처가 지워졌다(두 번째 써 보기). 빼기 전 전체를 휴지통에 복사."""
    from kafa.screen import actions as a
    from kafa.screen.server import sheet_state
    r = a.discard_sheet(ctx, "가상A")
    left = {row["client"] for row in sheet_state(ctx)["rows"]}
    assert "가상A" not in left and "가상B" in left and r["sheet_rows"] >= 1
    assert any(i["kind"] for i in a.trash_list(ctx)["items"] if "삭제전" in i.get("name", ""))
    done = a.processed_files(a._paths(ctx))
    assert not any(k.startswith("가상A/") for k in done) and any(k.startswith("가상B/") for k in done)


def test_removed_then_restored_file_comes_back_with_its_review_rows(ctx):
    """파일을 지우면 그 사이에는 '처리 전'(처리 기록을 뺌 — 두 번째 써 보기), 되살리면 그 파일의 전표 검토 건과 함께 '처리함'으로
    돌아온다(네 번째 써 보기 중간 — 전표 검토가 되살릴 수 없게 지워졌다)."""
    from kafa.screen import actions as a
    from kafa.screen.server import sheet_state
    before = len([r for r in sheet_state(ctx)["rows"] if r["client"] == "가상A"])
    a.remove_waiting(ctx, "가상A", "3월.xlsx")
    assert not [r for r in sheet_state(ctx)["rows"] if r["client"] == "가상A"]
    item = next(i for i in a.trash_list(ctx)["items"] if i.get("name") == "3월.xlsx")
    a.trash_restore(ctx, item["id"])
    files = a.waiting_files(ctx, "가상A")
    assert files and files[0]["processed"]
    assert len([r for r in sheet_state(ctx)["rows"] if r["client"] == "가상A"]) == before


def test_client_discard_copy_restores_only_that_client(ctx):
    """'…삭제전' 사본을 되살리면 그 수임처 건만 지금 전표 검토에 다시(다른 수임처는 그대로) — 되살릴 수 없었다(검토 후속)."""
    from kafa.screen import actions as a
    from kafa.screen.server import sheet_state
    before = len([r for r in sheet_state(ctx)["rows"] if r["client"] == "가상A"])
    a.discard_sheet(ctx, "가상A")
    item = next(i for i in a.trash_list(ctx)["items"] if "삭제전" in i.get("name", ""))
    r = a.trash_restore(ctx, item["id"])
    rows = sheet_state(ctx)["rows"]
    assert r["ok"] and len([x for x in rows if x["client"] == "가상A"]) == before and any(x["client"] == "가상B" for x in rows)


def test_failed_screen_result_does_not_close_twin_cards(ctx):
    """처리하기가 실패했거나 업로드본 창만 열었으면 같은 일의 다른 카드는 그대로(검토 후속)."""
    conv = assistant.Conversation()
    _, made = _card(ctx, conv, "propose_prepare", {"client": "가상A"})
    _, made2 = _card(ctx, conv, "propose_prepare", {"client": "가상A"})
    assistant.confirm(ctx, conv, made[0].id)
    assistant.add_note(ctx, conv, made[0].id, "처리하지 못했습니다(다른 작업 중)")
    assert not made2[0].done
    assistant.confirm(ctx, conv, made2[0].id)
    assistant.add_note(ctx, conv, made2[0].id, "받은 자료 1개 처리 · 확인할 건 1")
    _, made3 = _card(ctx, conv, "propose_prepare", {"client": "가상A"})
    assert not made3[0].done                                                         # 끝난 뒤에 새로 만든 카드는 열림


def test_unreadable_file_result_is_a_failure_and_keeps_the_twin_open(ctx):
    """처리하기가 파일을 읽지 못했으면 '못 끝남' — 같은 일 카드는 열어 둔다(세 번째 써 보기: 초록 '끝남'으로 닫혔다)."""
    conv = assistant.Conversation()
    _, made = _card(ctx, conv, "propose_prepare", {"client": "가상A"})
    _, made2 = _card(ctx, conv, "propose_prepare", {"client": "가상A"})
    assistant.confirm(ctx, conv, made[0].id)
    out = assistant.add_note(ctx, conv, made[0].id, "읽지 못했습니다 — 파일 1개(엑셀 파일이 아니거나 깨졌습니다) · 전표 검토 6건은 그대로 두었습니다")
    assert out["failed"] and made[0].done.startswith("못 끝남") and not made2[0].done
    assistant.confirm(ctx, conv, made2[0].id)
    out = assistant.add_note(ctx, conv, made2[0].id, "받은 자료 1개 처리 · 확인할 건 3 · 계정 빈 건 1 · 읽지 못한 파일 1개는 못 함(그 파일 건은 그대로)")
    assert out["failed"]                                                               # 일부만 됨도 성공 색이 아니다


def test_fourth_walk_processed_files_and_stale_prepare_cards(ctx):
    """네 번째 써 보기 — 비서 수임처 보기는 처리 전 · 처리함을 나눠 주고(이미 처리한 곳의 업로드본을 막았다),
    모두 처리하기가 끝나면 한 곳 처리 카드도 닫히며, 자료가 바뀐 뒤 옛 처리하기 카드는 다시 확인한다."""
    import json
    from kafa.screen.server import run_prepare
    from tests.test_desk import _todo, _xlsx
    _xlsx(ctx.base / "1_받은자료" / "가상B" / "4월.xlsx", [_todo(vendor="가상공구B", bizno="222-22-22227", 업태="제조", 종목="공구", 일자="04-04", 합계=33000)])
    conv = assistant.Conversation()
    _, one = _card(ctx, conv, "propose_prepare", {"client": "가상A"})
    _, every = _card(ctx, conv, "propose_prepare", {})
    _, again = _card(ctx, conv, "propose_prepare", {"client": "가상B"})     # 새 파일 1개가 있을 때 만든 카드
    run_prepare(ctx, client="가상B", auto=False)                    # 화면에서 따로 처리함 — 자료가 바뀌었다
    out = assistant.confirm(ctx, conv, again[0].id)
    assert out.get("recheck") and not again[0].done                 # 말없이 다시 처리하지 않고 다시 묻는다
    names = conv.names(ctx)
    look = json.loads(assistant._run_tool(ctx, "look", {"what": "client", "client": names.to_token["가상B"]}, names)[0]) \
        if hasattr(assistant, "_run_tool") else assistant._look(ctx, {"what": "client", "client": "가상B"})
    assert look["files_not_processed"] == 0 and look["files_already_processed"] == 2
    if assistant.confirm(ctx, conv, every[0].id, ok=True).get("recheck"):   # 이 카드도 그 사이 자료가 바뀌었다 — 새 글을 보고 다시 누름
        assistant.confirm(ctx, conv, every[0].id, ok=True)
    assistant.add_note(ctx, conv, every[0].id, "받은 자료 2개 처리 · 확인할 건 3 · 계정 빈 건 1")
    assert one[0].done.startswith(("같은 일을 아래 카드에서 이미 했습니다", "같은 일을 위 카드에서 이미 했습니다"))   # 모두 처리는 한 곳 처리 카드도 닫는다


def test_files_in_the_review_count_as_processed_even_without_the_record(ctx):
    """kafa-desk 처리처럼 처리 기록 없이 전표 검토에만 있는 파일도 '처리함'(받은 파일 보기 · 진행표와 같은 기준 — 검토 후속)."""
    from kafa import assistant_tasks
    from kafa.screen import actions as a
    (a._paths(ctx).internal / a.PROCESSED_FILE).unlink(missing_ok=True)     # 처리 기록이 없는 옛 처리
    assert assistant_tasks._fresh_count(ctx, "가상A") == 0


def test_fourth_walk_medium_server_bits(ctx):
    """네 번째 써 보기 중간 — 읽지 못한 파일은 '처리함'이 아니라 '읽지 못함', 일부만 실패는 '일부 못 끝남',
    열기 카드는 달까지, 설정에서 지운 별칭은 이 대화에서도 잊는다, 대행사 상태는 수임처별 · 3만원 미만."""
    from kafa.screen import actions as a
    from kafa.screen import assistant_actions as AA
    from kafa.screen.server import run_prepare
    (ctx.base / "1_받은자료" / "가상A" / "3월.xlsx").write_bytes(b"not an excel file")
    run_prepare(ctx, client="가상A", auto=False)
    f = a.waiting_files(ctx, "가상A")[0]
    assert f["failed"] and not f["processed"]
    conv = assistant.Conversation()
    _, made = _card(ctx, conv, "propose_prepare", {})
    out = assistant.confirm(ctx, conv, made[0].id)
    if out.get("recheck"):
        assistant.confirm(ctx, conv, made[0].id)
    r = assistant.add_note(ctx, conv, made[0].id, "받은 자료 1개 처리 · 확인할 건 1 · 계정 빈 건 0 · 읽지 못한 파일 1개는 못 함(가상A 전표 검토는 전 그대로)")
    assert r["failed"] and made[0].done.startswith("일부 못 끝남")
    text = assistant._describe("propose_open", {"screen": "review", "client": "가상B", "period": "2026-10"}, ctx)
    assert text.endswith("· 10월분")
    AA.alias(ctx, "가상비", "가상B")
    c2 = AA._conv(ctx)
    c2.names(ctx)
    assert "가상비" in c2.retired
    AA.alias_remove(ctx, "가상비")
    assert "가상비" in c2.retired                       # 이 대화에서는 계속 가린다(앞 대화 글이 가리지 않은 채 가지 않게 — 검토 후속)
    st = a.pg_state(ctx)
    assert "asks_by" in st and "below_min" in st


def test_fourth_recheck_medium_server_bits(ctx):
    """네 번째 확인 중간 — 화면에서 바뀐 처리 카드는 stale, 도우미가 없으면 질문 끝에 '화면 상태', 지운 별칭은 '이 대화에서만' 표시,
    예약 직접 넣기는 줄 글을 돌려준다."""
    from kafa.screen import assistant_actions as AA
    from kafa.screen.server import run_prepare
    conv = AA._conv(ctx)
    _, made = _card(ctx, conv, "propose_prepare", {"client": "가상A"})
    assert made[0].id not in AA.state(ctx)["stale"]
    (ctx.base / "1_받은자료" / "가상A" / "새로.xlsx").write_bytes((ctx.base / "1_받은자료" / "가상A").glob("*.xlsx").__next__().read_bytes())
    run_prepare(ctx, client="가상A", auto=False)
    assert made[0].id in AA.state(ctx)["stale"]
    seen = {}

    def runner(system, prompt, names, ask_id):
        seen["prompt"] = prompt
        return {"result": "네", "session_id": "s"}
    ctx.assistant_runner = runner
    AA.alias(ctx, "가상에이", "가상A")
    conv.names(ctx)
    AA.alias_remove(ctx, "가상에이")
    r = AA.ask(ctx, "가상에이 어때?", helper=False)
    assert "화면 상태: 이 PC 에 kafa 도우미가 없거나" in seen["prompt"]
    assert any("이 대화에서만" in f for f in (conv.turns[-2].get("fixes") or [])) or any("이 대화에서만" in f for t in conv.turns for f in (t.get("fixes") or []))
    assert "가상에이" not in seen["prompt"].split("지금 질문:")[-1]
    out = AA.add_run(ctx, {"kind": "prepare", "repeat": "monthly", "day": 5, "time": "09:00"})
    assert out["text"]
    assert r is not None
