"""업무 비서 3단계 — 이름 정확도: 대화 동안 번호 고정 · 이름 바꾸기를 따라감 · 두 글자 이름 + 조사 · 보내기 전 되묻기 ·
기억한 별칭 · 카드에 실명과 사업자 끝 4자리(2026-12-21 사용자 '3단계 시작', 설계 3장 3번). 합성 값만."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from kafa import assistant


@pytest.fixture
def ctx(tmp_path):
    from kafa.desk import Paths
    from kafa.screen import actions as a
    from kafa.screen.server import Ctx
    base = tmp_path / "kafa"
    Paths(base).ensure()
    c = Ctx(base=base)
    for n in ("나라상사", "갈비왕 본점", "갈비왕 2호점", "서울세무상사", "가나"):
        a.client_save(c, n, {}, new=True)
    return c


def test_numbers_stay_fixed_for_the_conversation_and_follow_a_rename(ctx):
    from kafa.screen import actions as a
    from kafa.screen import assistant_actions as AA
    conv = AA._conv(ctx)
    first = dict(conv.names(ctx).to_token)
    a.client_save(ctx, "가가가상회", {}, new=True)                           # 이름 순으로 맨 앞 — 그래도 앞 번호는 그대로
    n2 = conv.names(ctx)
    assert all(n2.to_token[c] == t for c, t in first.items())
    assert n2.to_token["가가가상회"] == f"수임처{len(first) + 1}"
    tok = n2.to_token["나라상사"]
    a.rename_client(ctx, "나라상사", "나라상사본점")
    n3 = conv.names(ctx)
    assert n3.to_token["나라상사본점"] == tok                                 # 같은 번호를 새 이름이 잇는다
    assert n3.out("나라상사 자료") == f"{tok} 자료"                           # 앞 대화 글의 옛 이름도 계속 가린다
    assert n3.back(tok) == "나라상사본점"
    assistant_reset = AA.reset(ctx)
    assert assistant_reset is not None and not AA._conv(ctx).tokens         # 새 대화에서만 다시 매김


def test_two_letter_names_are_masked_with_particles_but_not_inside_words(ctx):
    n = assistant.Names(["가나"])
    assert n.out("가나에서 온 것, 가나는, 가나안 땅") == "수임처1에서 온 것, 수임처1는, 가나안 땅"


def test_mentions_ask_for_nicknames_typos_and_shared_words_not_exact_names(ctx):
    clients = assistant._clients(ctx)
    m = assistant.mentions("갈비왕 매출 어때?", clients)
    assert len(m) == 1 and m[0]["word"] == "갈비왕" and set(m[0]["options"]) == {"갈비왕 본점", "갈비왕 2호점"}
    assert assistant.mentions("서울세무상사 일정", clients) == []                # 정확한 이름 — 그대로 가린다
    assert assistant.mentions("세무 일정 알려 줘", clients) == []               # 짧은 흔한 말은 묻지 않는다
    typo = assistant.mentions("서울세무상서에 연락", clients)
    assert typo and typo[0]["options"] == ["서울세무상사"]
    assert assistant.mentions("수임처3 자료", clients) == []                    # 이미 번호
    assistant.save_alias("갈비집", "갈비왕 본점")
    assert assistant.mentions("갈비집 매출", clients, assistant.load_aliases()) == []


def test_remembered_nickname_is_masked_in_what_is_sent_and_follows_client_changes(ctx):
    from kafa.screen import actions as a
    from kafa.screen import assistant_actions as AA
    AA.alias(ctx, "갈비집", "갈비왕 본점")
    seen = {}

    def runner(system, prompt, names, ask_id):
        seen["prompt"] = prompt
        return {"result": "네", "is_error": False}
    assistant.ask(ctx, AA._conv(ctx), "갈비집 이번 달 어때?", runner=runner)
    assert "갈비집" not in seen["prompt"] and "갈비왕" not in seen["prompt"]
    a.rename_client(ctx, "갈비왕 본점", "갈비왕 1호점")
    assert assistant.load_aliases()["갈비집"] == "갈비왕 1호점"                 # 별칭이 이름 바꾸기를 따라간다
    a.remove_client(ctx, "갈비왕 1호점")
    assert "갈비집" not in assistant.load_aliases()                           # 지운 수임처의 별칭은 없앤다
    with pytest.raises(assistant.AssistantError):
        AA.alias(ctx, "아무개", "없는가상회사")


def test_mcp_uses_the_same_numbers_as_the_conversation(ctx):
    from kafa.assistant_mcp import _names
    from kafa.screen import actions as a
    from kafa.screen import assistant_actions as AA
    conv = AA._conv(ctx)
    conv.names(ctx)
    a.client_save(ctx, "가가가상회", {}, new=True)
    n = conv.names(ctx)
    d = Path(assistant._ask_dir(ctx, "a00000000c3"))
    (d / "names.json").write_text(json.dumps({"clients": n.clients, "vendors": [], "tokens": {**n.old, **n.to_token},
                                              "aliases": n.aliases}, ensure_ascii=False), encoding="utf-8")
    m = _names(d)
    assert m.to_token == n.to_token                                           # 도구 결과 · 카드 값이 같은 번호로 오간다
    assistant._drop_ask_dir(ctx, "a00000000c3")


def test_card_shows_real_name_and_last_four_of_the_business_number(ctx):
    from kafa import client_info
    from kafa.assistant_mcp import Server
    from kafa.screen import assistant_actions as AA
    client_info.save("서울세무상사", {"bizno": "2222222227"})

    def runner(system, prompt, names, ask_id):
        srv = Server(ctx=ctx, ask_dir=assistant._ask_dir(ctx, ask_id), ask_id=ask_id)
        srv.names = names
        srv.call("propose_open", {"screen": "client", "client": names.to_token["서울세무상사"]})
        return {"result": "열까요?", "is_error": False}
    ctx.assistant_runner = runner
    r = AA.ask(ctx, "서울세무상사 상세 열어 줘")
    assert r["proposals"][0]["who"] == "서울세무상사 · 사업자 끝 2227"
    assert AA.state(ctx)["turns"][-1]["proposals"][0]["who"].endswith("2227")   # 다시 그려도 보인다
    got = AA.mentions(ctx, "서울세무상서 열어")["mentions"]
    assert got[0]["options"] == [{"name": "서울세무상사", "tail": "2227"}]
