"""업무 비서 3단계 — 이름 정확도: 대화 동안 번호 고정 · 이름 바꾸기를 따라감 · 두 글자 이름 + 조사 · 보내기 전 되묻기 ·
기억한 별칭 · 카드에 실명과 사업자 끝 4자리(2026-12-21 사용자 '3단계 시작', 설계 3장 3번). 합성 값만."""
from __future__ import annotations

import json
import re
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
    # 겹친 · 더 긴 조사와 법인 표기도(검토 후속 — 그대로 나갔다)
    for t in ("가나에서는 자료", "가나에게 보내", "가나까지", "가나한테는", "가나요?", "가나이다", "가나부터", "주식회사가나", "(주)가나 건"):
        assert "가나" not in n.out(t), t


def test_mentions_ask_for_nicknames_typos_and_shared_words_not_exact_names(ctx):
    clients = assistant._clients(ctx)
    names = assistant.Names(clients)
    m = assistant.mentions("갈비왕 매출 어때?", names)
    assert len(m) == 1 and m[0]["word"] == "갈비왕" and set(m[0]["options"]) == {"갈비왕 본점", "갈비왕 2호점"}
    assert assistant.mentions("서울세무상사 일정", names) == []                 # 정확한 이름 — 그대로 가린다
    assert assistant.mentions("세무 일정 알려 줘", names) == []                # 짧은 흔한 말은 묻지 않는다
    assert assistant.mentions("나라 경제 · 하나 더", assistant.Names(["나라상사", "하나로"])) == []   # 두 글자 낱말은 묻지 않는다
    typo = assistant.mentions("서울세무상서에 연락", names)
    assert typo and typo[0]["options"] == ["서울세무상사"]
    for t, w in (("갈비왕에서는 매출", "갈비왕"), ("갈비왕에게 연락", "갈비왕"), ("서울세무상서까지", "서울세무상서"),
                 ("서울세무상서에게 연락", "서울세무상서"), ("서울세무상서 자료", "서울세무상서")):   # 겹친 조사도 떼고 · 낱말 끝 '서'는 그대로
        got = assistant.mentions(t, names)
        assert got and got[0]["word"] == w, (t, got)
    assert assistant.mentions("수임처3 자료", names) == []                     # 이미 번호
    assistant.save_alias("갈비집", "갈비왕 본점")
    assert assistant.mentions("갈비집 매출", assistant.Names(clients, aliases=assistant.load_aliases())) == []
    assert assistant.mentions("갈비왕 어때", names, stop={"갈비왕"}) == []      # '수임처 아님'으로 기억한 말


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


def test_renamed_name_reused_by_a_new_client_gets_its_own_number(ctx):
    """이름을 바꾼 뒤 옛 이름으로 새 수임처를 만들어도 두 곳이 같은 번호를 갖지 않는다(검토 후속 — 엉뚱한 곳을 가리켰다)."""
    from kafa.screen import actions as a
    from kafa.screen import assistant_actions as AA
    conv = AA._conv(ctx)
    tok = conv.names(ctx).to_token["나라상사"]
    a.rename_client(ctx, "나라상사", "나라상사본점")
    a.client_save(ctx, "나라상사", {}, new=True)
    n = conv.names(ctx)
    assert n.to_token["나라상사본점"] == tok and n.to_token["나라상사"] != tok
    assert len(set(n.to_token.values())) == len(n.to_token)
    assert n.back(tok) == "나라상사본점"


def test_alias_of_a_removed_client_stays_masked_in_earlier_turns(ctx):
    from kafa.screen import actions as a
    from kafa.screen import assistant_actions as AA
    AA.alias(ctx, "갈비집", "갈비왕 본점")
    seen = []

    def runner(system, prompt, names, ask_id):
        seen.append(prompt)
        return {"result": "네", "is_error": False}
    conv = AA._conv(ctx)
    assistant.ask(ctx, conv, "갈비집 이번 달 어때?", runner=runner)
    a.remove_client(ctx, "갈비왕 본점")
    assistant.ask(ctx, conv, "다른 건?", runner=runner)
    assert "갈비집" not in seen[-1]                                          # 앞 대화 글(다시 보냄)에서도 가린다


def test_alias_inside_a_vendor_name_does_not_break_the_vendor_mask(ctx):
    n = assistant.Names(["나라상사"], ["명동갈비집"], aliases={"갈비집": "나라상사"})
    assert n.out("명동갈비집 결제") == "(상호) 결제" and n.out("갈비집 자료") == "수임처1 자료"


def test_not_a_client_is_remembered_and_offsets_are_for_the_screen(ctx):
    from kafa.screen import assistant_actions as AA
    got = AA.mentions(ctx, "😀 갈비왕 매출")["mentions"]
    assert got and (got[0]["start"], got[0]["end"]) == (3, 6)                 # 화면(JS) 글자 단위(이모지는 둘)
    AA.alias(ctx, "갈비왕", "")                                               # '수임처 아님' + 기억
    assert AA.mentions(ctx, "갈비왕 매출")["mentions"] == []


def test_names_file_given_to_the_tool_server_carries_the_conversation_numbers(ctx, monkeypatch):
    """CLI 에 넘기는 names.json(질문 폴더)에 대화 번호표가 실린다 — 도구 서버가 같은 번호로 읽는다(검토 후속: 손으로 쓴 파일이 아니라 실제 쓰는 길)."""
    import subprocess

    from kafa.assistant_mcp import _names
    from kafa.screen import actions as a
    from kafa.screen import assistant_actions as AA
    conv = AA._conv(ctx)
    conv.names(ctx)
    a.client_save(ctx, "가가가상회", {}, new=True)                           # 대화 중에 생겨 이름 순이 아니라 다음 번호
    got = {}

    def fake_run(args, **kw):
        got["names"] = _names(Path(kw["cwd"]))
        return subprocess.CompletedProcess(args, 0, stdout=json.dumps({"result": "네", "is_error": False}), stderr="")
    monkeypatch.setattr(assistant, "find_cli", lambda cfg: "claude")
    monkeypatch.setattr(subprocess, "run", fake_run)
    assistant.ask(ctx, conv, "안녕")
    assert got["names"].to_token == conv.names(ctx).to_token


def test_schedule_ids_are_not_masked_even_with_long_digit_runs():
    """일정 · 예약 id(e/r + 16진 8자리)는 숫자가 이어져도 가리지 않는다 — 가리면 비서가 '그 예약'을 가리킬 수 없다(Windows CI 에서 우연히 드러남)."""
    n = assistant.Names(["나라상사"])
    for i in ("r12345678", "e98765432", "r1234567a"):
        assert n.out(f"예약 {i} 지금") == f"예약 {i} 지금"
    assert n.out("카드 1234567812345678") != "카드 1234567812345678"          # 진짜 번호는 그대로 가린다


def test_spaced_names_are_masked_and_two_letter_starts_are_asked(ctx):
    """띄어 쓴 이름('다온 인쇄')도 가리고, 앞 두 글자만 쓴 줄임('다온 자료')은 되묻는다(써 보기 점검 — 그대로 나갔다)."""
    from kafa.screen import actions as a
    a.client_save(ctx, "다온인쇄", {}, new=True)
    n = assistant.Names(assistant._clients(ctx))
    assert "다온" not in n.out("다온 인쇄 일정 잡아줘") and "서울세무" not in n.out("서울세무 상사 자료")
    # 세 글자 이하 이름은 띄어 쓴 꼴을 맞추지 않는다 — 보통 문장이 수임처로 바뀌지 않게(검토 후속)
    m3 = assistant.Names(["더좋은", "우리집", "이수"])
    assert m3.out("더 좋은 방법, 우리 집 앞 식당, 이 수는 얼마") == "더 좋은 방법, 우리 집 앞 식당, 이 수는 얼마"
    assert assistant.mentions("다온 인쇄 일정", n) == []                      # 가려지는 이름 안의 낱말은 묻지 않는다
    m = assistant.mentions("다온 자료 왔어?", n)
    assert m and m[0]["word"] == "다온" and m[0]["options"] == ["다온인쇄"]
    for t in ("다온은 어때", "다온에서 자료 왔어?"):                          # 조사가 붙은 두 글자 줄임도(검토 후속)
        got = assistant.mentions(t, n)
        assert got and got[0]["word"] == "다온", (t, got)
    assert assistant.mentions("나라 경제 · 하나 더 · 지금 미팅", assistant.Names(["나라상사", "하나로", "지금상회"])) == []


def test_remembered_nickname_inside_another_word_is_masked_and_asked(ctx):
    """기억한 줄임('가나상')은 어디서든 가린다(뒤에 '측 · 건'이 붙어도 — 낱말 끝만 가리면 그대로 나갔다). 다른 가게 이름 속('가나상회')이면
    보내기 전에 되묻고, '수임처 아님'이면 그 낱말만 그대로 보낸다(써 보기 점검 · 검토 후속)."""
    n = assistant.Names(["가나상사"], aliases={"가나상": "가나상사", "김사장": "가나상사"})
    assert n.out("가나상에 연락") == "수임처1에 연락" and "김사장" not in n.out("김사장측 자료 · 김사장꺼")
    assert "가나상" not in n.out("가나상회에서 산 사무용품")
    m = assistant.mentions("가나상회에서 산 사무용품", n)
    assert m and m[0]["word"] == "가나상회" and m[0]["options"] == ["가나상사"] and m[0].get("alias")   # 조사 뗀 낱말로(두 번째 써 보기)
    kept = assistant.Names(["가나상사"], aliases={"가나상": "가나상사"}, keep={"가나상회"})
    assert kept.out("가나상회에서 산 사무용품") == "가나상회에서 산 사무용품" and kept.out("가나상 자료") == "수임처1 자료"
    assert assistant.Names(["가나상사"], keep={"가나상사"}).out("가나상사") == "수임처1"    # 수임처 이름 그대로는 keep 으로 못 뺀다


def test_old_name_after_rename_stays_masked_with_any_suffix(ctx):
    n = assistant.Names(["다온프린트"], fixed={"다온프린트": "수임처1"}, extra={"다온인쇄": "수임처1"})
    assert "다온인쇄" not in n.out("다온인쇄건 처리했어? 다온인쇄측 자료")


def test_remembered_names_can_be_listed_and_removed(ctx):
    from kafa.screen import assistant_actions as AA
    AA.alias(ctx, "갈비집", "갈비왕 본점")
    AA.alias(ctx, "나라님", "")
    got = AA.aliases(ctx)
    assert got["aliases"] == [{"word": "갈비집", "client": "갈비왕 본점"}] and got["not_clients"] == ["나라님"]
    got = AA.alias_remove(ctx, "갈비집")
    assert got["aliases"] == [] and got["not_clients"] == ["나라님"]
    assert AA.alias_remove(ctx, "나라님")["not_clients"] == []


def test_system_prompt_asks_for_numbered_answers_and_direct_buttons():
    t = assistant.system_prompt(__import__("datetime").date(2026, 12, 21))
    assert "번호를 매겨" in t and "되묻지 말고" in t and "아래 단추" in t and "수임처 이름을 알려 주세요" in t


def test_particles_after_real_names_follow_the_last_syllable():
    """수임처N 을 실명으로 되돌릴 때 뒤 조사를 받침에 맞춘다('가나상사은' → '가나상사는', 써 보기 점검)."""
    n = assistant.Names(["가나상사", "다온인쇄", "서울", "가나상점"])
    t = n.back(f"{n.to_token['가나상사']}은 끝, {n.to_token['가나상점']}는 덜, {n.to_token['서울']}으로 가고 {n.to_token['다온인쇄']}과 "
               f"{n.to_token['가나상사']}이번 달")
    assert t == "가나상사는 끝, 가나상점은 덜, 서울로 가고 다온인쇄와 가나상사이번 달"
    tok = n.to_token                                                         # 겹친 조사(로는 · 과의 · 은요)도(검토 후속)
    assert n.back(f"{tok['가나상점']}로는, {tok['다온인쇄']}과의, {tok['가나상사']}은요") == "가나상점으로는, 다온인쇄와의, 가나상사는요"


def test_screen_actions_are_noted_for_the_assistant(ctx):
    """담당자가 화면에서 한 일(전표 검토 지우기 등)은 대화에 한 줄로 — 비서가 '왜 비었는지 모른다'고 하지 않게(써 보기 점검)."""
    from kafa.screen import assistant_actions as AA
    from kafa.screen.server import _screen_note
    conv = AA._conv(ctx)
    _screen_note(ctx, "/api/discard-sheet", {}, {"ok": True})
    _screen_note(ctx, "/api/remove-file", {"client": "나라상사"}, {"ok": True, "preview": True})   # 미리 보기는 아님
    _screen_note(ctx, "/api/save", {}, {"ok": True})                                            # 알릴 일 아님
    assert [t["text"] for t in conv.turns if t["role"] == "note"] == ["담당자가 전표 검토를 지웠습니다(받은 파일은 그대로 — 처리하기를 하면 다시 만듭니다)"]
    AA.alias(ctx, "갈비집", "갈비왕 본점")
    assert "기억했습니다 — '갈비집' → 갈비왕 본점" in conv.turns[-1]["text"]


def test_screen_notes_tell_failures_and_light_routes(ctx):
    """업로드본 만들기가 안 됐으면 '만들지 못했습니다', 파일 지우기(가벼운 길)도 알림(검토 후속)."""
    from kafa.screen import assistant_actions as AA
    from kafa.screen.server import _screen_note
    conv = AA._conv(ctx)
    _screen_note(ctx, "/api/finish", {"client": "나라상사"}, {"ok": False, "failures": ["x"]})
    _screen_note(ctx, "/api/remove-file", {"client": "나라상사"}, {"ok": True})
    notes = [t["text"] for t in conv.turns if t["role"] == "note"]
    assert "만들지 못했습니다" in notes[0] and "넣은 파일 1개를 휴지통으로 옮겼습니다" in notes[1]   # 열 번째 써 보기 중간: '휴지통으로 옮겼습니다'로 맞춤


def test_restore_that_stopped_to_ask_is_not_noted_as_restored(ctx):
    """같은 이름을 묻고 멈춘 되살리기(ask_merge)는 '되살렸습니다'로 적지 않는다(검토 후속 — 비서가 잘못 알았다)."""
    from kafa.screen import assistant_actions as AA
    from kafa.screen.server import _screen_note
    conv = AA._conv(ctx)
    _screen_note(ctx, "/api/trash-restore", {"id": "x"}, {"ok": False, "ask_merge": "나라상사"})
    assert not [t for t in conv.turns if t["role"] == "note"]
    _screen_note(ctx, "/api/trash-restore", {"id": "x"}, {"ok": True, "what": "합성 파일"})
    assert [t["text"] for t in conv.turns if t["role"] == "note"] == ["담당자가 휴지통에서 합성 파일을 되살렸습니다"]   # 열 번째 써 보기 중간: 무엇을 되살렸는지 앞에


def test_held_prepare_result_is_not_shown_as_success(ctx):
    from kafa.assistant_mcp import Server
    from kafa.screen import assistant_actions as AA
    conv = AA._conv(ctx)
    names = conv.names(ctx)
    srv = Server(ctx=ctx, ask_dir=Path(assistant._ask_dir(ctx, "a00000000e5")), ask_id="a00000000e5")
    srv.names = names
    srv.call("propose_prepare", {"client": names.to_token["나라상사"]})
    made = assistant._read_proposals(ctx, conv, "a00000000e5")
    assistant._drop_ask_dir(ctx, "a00000000e5")
    assistant.confirm(ctx, conv, made[0].id)
    r = assistant.add_note(ctx, conv, made[0].id, "처리하지 않았습니다 — 여러 달이 든 파일을 달별로 나누지 못함")
    assert r["failed"] and r["done"].startswith("못 끝남")


def test_cards_explain_what_happens_and_whom(ctx):
    """예약 카드는 무엇이 저절로 일어나는지, 일정 옮기기 · 지우기 카드도 대상 수임처를, 일정 제목에 이름이 있으면 두 번 쓰지 않는다(써 보기 점검)."""
    from kafa import schedule
    from kafa.screen import assistant_actions as AA
    t = assistant._describe("propose_add_run", {"kind": "prepare", "repeat": "monthly", "day": 5, "time": "09:00"}, ctx)
    assert "사람 없이 분류해 전표 검토를 만듭니다" in t and "kafa 가 켜져 있어야 돌아갑니다" in t
    assert re.search(r"첫 실행 (\d{4}년 )?\d{1,2}월 5일\([월화수목금토일]\) 09:00", t)          # 첫 실행 날까지(두 번째 써 보기)
    t = assistant._describe("propose_add_event", {"date": "2027-01-05", "time": "10:00", "title": "나라상사 대표 미팅", "client": "나라상사"}, ctx)
    assert t.count("나라상사") == 1
    ev = schedule.add_event(assistant._paths(ctx).internal, date_="2027-01-05", time_="10:00", title="미팅", client="나라상사")
    sp = assistant.Proposal(id="p1", tool="propose_cancel_event", args={"id": ev["id"]}, text="x")
    assert AA._who(AA._event_client(ctx, sp)).startswith("나라상사")


def test_fixed_words_are_kept_for_the_screen_only(ctx):
    seen = {}

    def runner(system, prompt, names, ask_id):
        seen["prompt"] = prompt
        return {"result": "네", "is_error": False}
    conv = assistant.Conversation()
    assistant.ask(ctx, conv, "나라상사 자료 왔어?", runner=runner, fixes=["나라상서 → 나라상사"])
    assert conv.turns[0]["fixes"] == ["나라상서 → 나라상사"] and "나라상서" not in seen["prompt"]


def test_not_a_client_memory_stops_asking_about_the_shop(ctx):
    """'수임처 아님'으로 기억한 가게는 조사가 달라져도 다시 묻지 않는다 — 조사째 기억해 또 물었다(두 번째 써 보기)."""
    n = assistant.Names(["가나상사"], aliases={"가나상": "가나상사"}, keep={"가나상회"})
    for t in ("가나상회에서 산 볼펜", "가나상회 영수증", "가나상회랑 거래"):
        assert assistant.mentions(t, n) == [], t
        assert "가나상회" in n.out(t)


def test_office_rules_go_into_the_prompt(ctx):
    t = assistant.system_prompt(__import__("datetime").date(2026, 12, 21), rules=["직원이 없는 수임처의 복리후생비는 '확인 · 불공제'"])
    assert "우리 사무실 처리 기준" in t and "복리후생비" in t and "간편결제" in t


def test_keep_word_does_not_hide_longer_typos_and_cores_cut_at_long_particles():
    """'수임처 아님' 짧은 말이 더 긴 줄임 · 오타를 숨기지 않고, 별칭 칩 낱말은 긴 조사부터 뗀다(검토 후속)."""
    n = assistant.Names(["가나상사"], keep={"가나상"})
    assert assistant.mentions("가나상서 자료 왔어?", n)                          # 한 글자 틀린 이름은 그대로 묻는다
    n2 = assistant.Names(["미래요가"], keep={"미래"})
    assert assistant.mentions("미래요 자료", n2)
    n3 = assistant.Names(["다온인쇄소"], aliases={"다온인": "다온인쇄소"})
    assert assistant.mentions("큰다온인에서 샀어", n3)[0]["word"] == "큰다온인"
    assert assistant.mentions("다온인치과에서 샀어", n3)[0]["word"] == "다온인치과"
