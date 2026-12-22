"""업무 비서 0 · 1단계 — 등록부(등급 · 단추 · 실행 자리), 읽기(look)가 이름 · 번호를 내보내지 않는지, 화면 열기 카드(2026-12-21 사용자).
설계 docs/proposals/업무비서_전체지시_설계.md. 합성 값만."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from kafa import assistant, assistant_ops
from kafa.assistant_mcp import Server

ROOT = Path(__file__).resolve().parents[1]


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
    a.client_save(c, "나라식당", {}, new=True)
    # 처리 이력(DB)에 없는 새 거래처 · 두 글자 거래처 · 결제대행사 — 이번 달 처음 본 이름도 가려져야 한다(설계 3장 1번)
    _xlsx(base / "1_받은자료" / "가상상사" / "3월.xlsx", [
        _todo(vendor="새로운가상문구", bizno="555-55-55556", 일자="03-03", 합계=44000),
        _todo(vendor="엔에이치엔케이씨피(주)", bizno="333-33-33336", 일자="03-04", 합계=11000)])
    prepare(base)
    from kafa import client_basics
    client_basics.upsert("가상상사", "일반", [{"code": "00101", "name": "등록만된가상거래처", "bizno": "1234567891"}])
    return c


ASK = "a0000000001"          # 실제 질문 번호 모양(a + 16진 10자리) — 운영처럼 질문 폴더(_work_dir/<번호>/)에 쓴다


def _server(ctx):
    names = assistant.Names(assistant._clients(ctx), assistant._vendors(ctx))
    d = Path(assistant._ask_dir(ctx, ASK))
    srv = Server(ctx=ctx, ask_dir=d, ask_id=ASK)
    srv.names = names
    return srv, names


# ── 등록부 ──

def test_registry_rules_every_op_has_a_level_verb_and_a_known_place():
    html = (ROOT / "kafa" / "screen" / "app.html").read_text(encoding="utf-8")
    block = html[html.index("const DIRECTIVES = {"):html.index("function runDirective")]
    screens = set(re.findall(r"^  (\w+): (?:async )?\(", block, re.M))
    for op in assistant_ops.REGISTRY.values():
        assert op.floor in assistant_ops.LEVELS and op.verb and op.run_at in ("server", "screen")
        if op.run_at == "screen":
            assert op.screen in screens                                   # 화면 허락표와 1:1
    assert screens == {op.screen for op in assistant_ops.REGISTRY.values() if op.run_at == "screen"}   # 허락표에 등록부 밖의 일 없음
    change = {t["name"] for t in assistant.TOOLS if t["name"].startswith("propose_")}
    assert change == set(assistant_ops.REGISTRY)                          # 바꾸는 도구는 모두 등록부에
    js = block[block.index("open:"):]
    for k in assistant_ops.OPEN_SCREENS:
        assert k in js                                                    # 열 수 있는 화면은 허락표가 다 안다
    for t in assistant.TOOLS:                                             # 자유 글을 받는 바꾸는 도구는 일정 이름 · 메모뿐
        if t["name"] in change and t["name"] not in ("propose_add_event",):
            props = t["input_schema"]["properties"]
            # 정해진 낱말 · 모양(pattern) · id/날짜/수임처, 계정 이름은 기본 계정표에 있는 것만(assistant_tasks._known_account)
            assert all(p.get("enum") or (p.get("items") or {}).get("enum") or p.get("pattern")
                       or k in ("id", "date", "time", "day", "client", "clients", "account")
                       for k, p in props.items()), t["name"]


def test_config_can_turn_off_or_raise_but_never_lower(tmp_path):
    cfg = tmp_path / "assistant_actions.yaml"
    cfg.write_text("actions:\n  propose_open: {enabled: false}\n  propose_cancel_event: {level: danger}\n", encoding="utf-8")
    s = assistant_ops.settings(str(tmp_path))
    assert not s["propose_open"]["enabled"] and s["propose_cancel_event"]["level"] == "danger"
    assert "propose_open" not in {t["name"] for t in assistant.tools_for(str(tmp_path))}
    assert assistant_ops.card("propose_cancel_event", str(tmp_path))["level"] == "danger"
    cfg.write_text("actions:\n  propose_add_event: {level: now}\n", encoding="utf-8")
    with pytest.raises(assistant_ops.OpsError):
        assistant_ops.settings(str(tmp_path))                             # 바닥(confirm) 아래로는 못 내린다
    cfg.write_text("actions:\n  delete_everything: {}\n", encoding="utf-8")
    with pytest.raises(assistant_ops.OpsError):
        assistant_ops.settings(str(tmp_path))
    # 한 낱말로 끄기 · enabled 는 true/false 만(문자 'no' 를 켜기로 읽지 않는다)
    cfg.write_text("actions:\n  propose_open: false\n", encoding="utf-8")
    assert not assistant_ops.settings(str(tmp_path))["propose_open"]["enabled"]
    cfg.write_text("actions:\n  propose_open: {enabled: 'no'}\n", encoding="utf-8")
    with pytest.raises(assistant_ops.OpsError):
        assistant_ops.settings(str(tmp_path))
    # '사람만'으로 올린 일은 AI 에게 보이지 않고 제안도 못 한다
    cfg.write_text("actions:\n  propose_cancel_event: {level: human}\n", encoding="utf-8")
    assert "propose_cancel_event" not in {t["name"] for t in assistant.tools_for(str(tmp_path))}
    assert not assistant_ops.enabled("propose_cancel_event", str(tmp_path))


def test_bad_config_keeps_the_assistant_alive_with_changes_off(ctx, tmp_path):
    """설정 하나 틀려도 MCP 가 죽지 않는다 — 읽기 도구는 그대로, 바꾸는 일은 모두 끄고, 답에 알린다(검토 후속)."""
    import shutil
    cfgdir = tmp_path / "cfg"
    shutil.copytree(ROOT / "config", cfgdir)
    (cfgdir / "assistant_actions.yaml").write_text("actions:\n  propose_opn: {enabled: false}\n", encoding="utf-8")
    ctx.config_dir = str(cfgdir)
    srv, _ = _server(ctx)
    listed = {t["name"] for t in srv.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})["result"]["tools"]}
    assert "look" in listed and "list_schedule" in listed and not listed & assistant.CHANGE_TOOLS
    assert srv.call("propose_open", {"screen": "home"}).get("isError")

    def runner(system, prompt, names, ask_id):
        return {"result": "오늘 일정은 없습니다.", "is_error": False}
    r = assistant.ask(ctx, assistant.Conversation(), "오늘 일정?", runner=runner)
    assert "설정 오류" in r["text"] and "propose_opn" in r["text"]


# ── 읽기(look) — 거래처 이름 · 번호가 나가지 않는다 ──

def test_look_returns_counts_and_masks_new_vendors_and_numbers(ctx):
    srv, names = _server(ctx)
    outs = []
    for args in ({"what": "status"}, {"what": "client", "client": names.to_token["가상상사"]}, {"what": "files"},
                 {"what": "review"}, {"what": "uploads"}, {"what": "accounts", "q": "복리"}, {"what": "pg"}, {"what": "trash"}):
        r = srv.call("look", args)
        assert not r.get("isError"), r
        outs.append(r["content"][0]["text"])
    text = "\n".join(outs)
    for bad in ("새로운가상문구", "등록만된가상거래처", "가상상사", "나라식당", "5555555556", "1234567891", "3월.xlsx"):
        assert bad not in text, bad
    assert not re.search(r"\d{6,}", text)                                # 6자리 넘는 번호 덩어리 없음
    review = json.loads(outs[3])["clients"]
    assert review and review[0]["client"].startswith("수임처") and review[0]["rows"] >= 1 and review[0]["pg"] >= 1
    # 이번 달 처음 본 거래처(처리 이력 DB 에 없음)도 질문 글에서 가린다
    assert "새로운가상문구" not in names.out("새로운가상문구 건 어떻게 해?") and "등록만된가상거래처" not in names.out("등록만된가상거래처")
    # 결제대행사는 거래처가 아니라 조회 창구 — 가리지 않는다(가리면 look pg 의 창구가 모두 (상호))
    assert "엔에이치엔케이씨피(주)" not in assistant._vendors(ctx)
    assert all(x["site"] != "(상호)" for x in json.loads(outs[6])["find_by_hand"])
    # 금융 거래처(은행 · 카드사)는 가리지 않는다 — 질문 낱말이 망가지지 않게. 대표자 이름은 가린다
    from kafa import client_basics, client_info
    client_basics.upsert("가상상사", "금융", [{"code": "98001", "name": "가상국민은행"}])
    client_info.save("가상상사", {"ceo": "김가상대"})
    n2 = assistant.Names(assistant._clients(ctx), assistant._vendors(ctx))
    assert "가상국민은행" in n2.out("가상국민은행 이용내역") and "김가상대" not in n2.out("가지급금(김가상대)")


def test_look_hides_clients_not_in_the_list(ctx):
    """지운 수임처의 남은 업로드본 폴더처럼 목록에 없는 이름은 가릴 수 없으니 이름을 싣지 않는다(검토 후속)."""
    from kafa.desk import Paths
    d = Paths(ctx.base).uploads / "목록에없는가상회사" / "2026-03"
    d.mkdir(parents=True)
    (d / "x_upload.xls").write_bytes(b"")
    srv, _ = _server(ctx)
    text = srv.call("look", {"what": "uploads"})["content"][0]["text"]
    assert "목록에없는가상회사" not in text and "목록에 없는 수임처" in text


def test_question_cleanup_leaves_other_folders(ctx):
    """질문 폴더(a… · m… · check)만 지운다 — 양식 바꾸기 결과(업무비서/파일)는 남는다(검토 후속)."""
    import os
    work = Path(assistant._work_dir(ctx))
    keep = work / "파일"
    keep.mkdir()
    (keep / "x.xlsx").write_bytes(b"x")
    old = work / "a00000000ff"
    old.mkdir()
    for p in (keep, old):
        os.utime(p, (1, 1))
    assistant._drop_ask_dir(ctx, "a0000000aaa")
    assert (keep / "x.xlsx").exists() and not old.exists()


def test_look_rejects_unknown_clients(ctx):
    srv, _ = _server(ctx)
    r = srv.call("look", {"what": "client", "client": "수임처99"})
    assert r.get("isError") and "모르는 수임처" in r["content"][0]["text"]


# ── 화면 열기 카드 ──

def test_open_card_is_a_screen_directive_and_needs_a_known_client(ctx):
    srv, names = _server(ctx)
    tok = names.to_token["가상상사"]
    r = srv.call("propose_open", {"screen": "review", "client": tok})
    assert not r.get("isError"), r
    assert srv.call("propose_open", {"screen": "work"}).get("isError")    # 수임처가 꼭 필요한 화면
    assert srv.call("propose_open", {"screen": "client", "client": "수임처99"}).get("isError")
    conv = assistant.Conversation()
    assert (Path(assistant._work_dir(ctx)) / ASK / f"{ASK}.jsonl").exists()   # 운영과 같은 자리(질문 폴더 안)
    made = assistant._read_proposals(ctx, conv, ASK)
    assistant._drop_ask_dir(ctx, ASK)
    assert not (Path(assistant._work_dir(ctx)) / ASK).exists()
    assert len(made) == 1
    p = made[0]
    assert (p.level, p.verb, p.run_at, p.screen) == ("open", "열기", "screen", "open") and "가상상사" in p.text
    out = assistant.confirm(ctx, conv, p.id)
    assert out["directive"] == {"screen": "open", "args": {"screen": "review", "client": "가상상사"}}


def test_claiming_done_without_a_card_gets_a_note(ctx):
    def runner(system, prompt, names, ask_id):
        return {"result": "업로드본을 만들었습니다.", "is_error": False}
    r = assistant.ask(ctx, assistant.Conversation(), "업로드본 만들어 줘", runner=runner)
    assert "아직 아무것도 바꾸지 않았습니다" in r["text"]

    def runner2(system, prompt, names, ask_id):
        return {"result": "3월분은 모두 처리했습니다. 일정도 확인했습니다.", "is_error": False}
    r2 = assistant.ask(ctx, assistant.Conversation(), "3월 다 했어?", runner=runner2)
    assert "아직 아무것도" not in r2["text"]                              # 상황을 알리는 말에는 붙이지 않는다
    assert not list(Path(assistant._work_dir(ctx)).glob("a*/names.json"))  # 질문 폴더 · 실명 목록이 남지 않는다
