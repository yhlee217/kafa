"""수임처별 클로드 지시 — 그 수임처 몫으로 따로 묻고 그 수임처에만 적용 · 이름 · 숫자 가림 · AI 요약 · 상세 화면. 합성 데이터만."""
import base64
import json
import threading

import pytest

from kafa.recommend import host_picks as hp
from tests.test_claude_auto import FakeClient


def test_note_hides_client_name_and_long_numbers():
    t = hp.clean_note("(주)가나상사는 인테리어 업체. 가나상사 철물은 원재료, 사업자 123-45-67890", "(주)가나상사")
    assert "가나상사" not in t and "123-45-67890" not in t
    assert t.startswith("이 수임처는 인테리어") and "(번호)" in t and "#" not in t   # 번호 자리는 '(번호)'(열 번째 써 보기 낮음)
    assert hp.client_scope("가나상사", "a") != hp.client_scope("가나상사", "b")      # 지시가 바뀌면 새로 묻는다
    assert hp.client_scope("가나상사", "a  b") == hp.client_scope("가나상사", "a b")


def test_scoped_recommender_uses_only_that_clients_answers():
    from kafa.recommend.recommender import Recommendation
    from kafa.rules.models import InputRow

    class NoPrimary:
        def recommend_for(self, row):
            return Recommendation(None, 0.0, "추천 없음", resolved=False)
    row = InputRow(연도="2026", 일자="03-15", 거래처="합성가게", 업태="제조", 종목="인쇄", 품명="", 유형="카과")
    feats = hp.make_features(업태="제조", 종목="인쇄", 품명="", 유형="카과", 거래처="합성가게")
    sig = hp.pick_signature(feats)
    names = hp.account_names()
    code = next(iter(names))
    picks = {sig: {"code": code, "confidence": 0.9, "why": "전체 답"}}
    glob = hp.HostPickRecommender(picks, NoPrimary())
    assert glob.recommend_for(row).resolved
    scoped = hp.HostPickRecommender(picks, NoPrimary(), scope="sabc")
    assert not scoped.recommend_for(row).resolved                       # 다른 수임처(전체) 답은 쓰지 않는다
    picks[hp.scoped_key(sig, "sabc")] = {"code": code, "confidence": 0.9, "why": "이 수임처 답"}
    assert "이 수임처 답" in scoped.recommend_for(row).basis


def test_screen_client_prompt_detail_and_scoped_questions(tmp_path):
    from kafa.screen.server import make_server
    from tests.test_app import _call, _todo, _xlsx_bytes
    srv = make_server(tmp_path / "kafa", port=0, opener=lambda p: None)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        for c in ("가나상사", "다라식당"):
            assert _call(url + "/api/client-add", {"client": c, "fields": {"client_type": "individual"}})[0] == 200
        # 키가 없으면 요약 대신 앞부분(가린 글)
        code, r = _call(url + "/api/client-prompt", {"client": "가나상사", "prompt": "가나상사는 인쇄 외주가 많음 — 인쇄는 외주가공비"})
        assert code == 200 and r["prompt"].startswith("가나상사") and r["prompt_summary"].startswith("이 수임처는")
        assert r["message"] and "요약" in r["message"]
        fake = FakeClient()
        srv.kafa_ctx.claude_client = fake
        code, r = _call(url + "/api/client-prompt", {"client": "가나상사", "prompt": "가나상사는 인쇄 외주가 많음 — 인쇄는 외주가공비"})
        assert r["prompt_summary"] == "네" and not r["message"]                     # AI 요약(가짜 클로드)
        assert "가나상사" not in json.dumps(fake.calls[-1]["messages"], ensure_ascii=False)
        data = base64.b64encode(_xlsx_bytes(tmp_path, [_todo()])).decode()
        for c in ("가나상사", "다라식당"):
            _call(url + "/api/upload", {"client": c, "filename": "3월.xlsx", "data": data, "force": True})   # 두 곳에 같은 자료(시험용)
        fake.calls.clear()
        code, r = _call(url + "/api/prepare", {})
        assert code == 200 and r["auto"]["asked"] == 2                         # 같은 업종이지만 지시가 있는 곳은 따로
        sent = json.loads(fake.calls[0]["messages"][0]["content"])["questions"]
        scoped = [q for q in sent if "@" in q["id"]]
        assert len(scoped) == 1 and scoped[0]["note"].startswith("이 수임처는") and "가나상사" not in json.dumps(sent, ensure_ascii=False)
        assert "note" in fake.calls[0]["system"]
        code, st = _call(url + "/api/state")
        assert all(row["suggested"] for row in st["rows"]) and r["ai_filled"] == 2
        code, d = _call(url + "/api/client?client=" + "%EA%B0%80%EB%82%98%EC%83%81%EC%82%AC")
        assert code == 200 and [f["name"] for f in d["files"]] == ["3월.xlsx"]
        assert {k: d["sheet"][k] for k in ("rows", "pick", "reco", "excl")} == {"rows": 1, "pick": 0, "reco": 1, "excl": 0}
        assert d["history"]["vouchers"] == 0 and d["uploads"] == []
        code, r = _call(url + "/api/client-prompt", {"client": "가나상사", "prompt": ""})
        assert r["prompt"] == "" and r["prompt_summary"] == ""                  # 비우면 지운다
        assert _call(url + "/api/client-prompt", {"client": "없는곳", "prompt": "x"})[0] == 400
    finally:
        srv.shutdown()
        srv.server_close()


def test_client_prompt_hides_ceo_and_basics_vendor_names(tmp_path, monkeypatch):
    """AI 지시 요약에 대표자 실명 · 기초정보 거래처 상호가 남지 않는다(전체 써 보기 두 번째 — 보안 제0원칙)."""
    from kafa import client_basics, client_info
    from kafa.desk import Paths
    from kafa.screen import actions as a
    from kafa.screen.server import Ctx
    b = tmp_path / "kafa"
    Paths(b).ensure()
    ctx = Ctx(base=b)
    a.client_save(ctx, "가상상사", {"client_type": "individual"}, new=True)
    client_info.save("가상상사", {"ceo": "홍길동"})
    client_basics.upsert("가상상사", "일반", [{"code": "101", "name": "한빛가상인쇄"}])
    r = a.client_prompt_save(ctx, "가상상사", "대표 홍길동 · 거래처 한빛가상인쇄는 외주가공비")
    assert "홍길동" not in r["prompt_summary"] and "한빛가상인쇄" not in r["prompt_summary"]


def test_processing_note_hides_ceo_and_basics_names(tmp_path):
    """처리하기 때 질문지 · 자동 묻기로 가는 지시도 대표자 · 기초정보 거래처 이름을 가린다(검토 후속 — 요약만 가렸다)."""
    from kafa import client_basics, client_info
    client_info.save("가상상사", {"ceo": "홍길동"})
    client_basics.upsert("가상상사", "일반", [{"code": "101", "name": "한빛가상인쇄"}])
    client_basics.upsert("가상상사", "금융", [{"code": "201", "name": "보통예금"}])
    names = hp.known_names("가상상사")
    note = hp.clean_note("대표 홍길동 · 거래처 한빛가상인쇄는 외주가공비, 체크카드는 보통예금", "가상상사", names=names)
    assert "홍길동" not in note and "한빛가상인쇄" not in note and "보통예금" in note
    assert "홍길동" in hp.known_names("")                    # 모든 수임처를 가릴 때(자동 묻기)도


def test_prompt_masks_names_from_every_client_and_unknown_name_shapes(tmp_path):
    """AI 지시 — 다른 수임처의 대표 · 받은 파일 · 전표 검토 거래처까지 가리고, 목록에 없는 이름 모양도 가린다.
    화면에는 실제로 보낼 가린 글만(전체 시스템 네 번째 써 보기 중간 — 보안 제0원칙). 합성 이름만."""
    import base64 as b64

    from kafa import client_info as ci
    from kafa.desk import Paths
    from kafa.screen import actions as a
    from kafa.screen.server import Ctx
    from tests.test_trash import _sheet_with, _wehago_bytes
    base = tmp_path / "kafa"
    Paths(base).ensure()
    ctx = Ctx(base=base)
    fake = FakeClient()
    ctx.claude_client = fake
    for c in ("가상인쇄", "나상회"):
        a.client_save(ctx, c, {"client_type": "individual"}, new=True)
    ci.save("나상회", {"ceo": "합성대표"})                                       # 다른 수임처의 대표
    a.save_upload(ctx, "나상회", "11월.xlsx", b64.b64encode(_wehago_bytes("파일속가게")).decode(), force=True)
    _sheet_with(ctx, base, "나상회", "나상회/11월.xlsx")                          # 전표 검토 거래처 '합성가게'
    text = "합성대표 식대는 복리후생비. 파일속가게 · 합성가게는 소모품비, 소망철물은 원재료, 대표 홍길동 출장은 여비교통비"
    r = a.client_prompt_save(ctx, "가상인쇄", text)
    sent = json.dumps(fake.calls[-1]["messages"], ensure_ascii=False)
    for w in ("합성대표", "파일속가게", "합성가게", "소망철물", "홍길동"):
        assert w not in sent and w not in r["prompt_sent"] and w not in r["prompt_summary"], w
    assert set(r["prompt_guessed"]) == {"소망철물", "홍길동"}                    # 목록에 없어 모양으로 찾은 것 — 화면이 다시 적어 달라고
    assert "복리후생비" in r["prompt_sent"] and "(상호)" in r["prompt_sent"] and "(사람)" in r["prompt_sent"]
    assert r["prompt"] == text                                                 # 원문은 이 PC 에만 그대로


@pytest.mark.parametrize("text, name", [
    ("홍길동대표 식대", "홍길동"),
    ("식대는 홍길동대표 개인", "홍길동"),
    ("홍길동 대표는 접대비", "홍길동"),
    ("김철수 사장님이 쓴 건은 복리후생비", "김철수"),
    ("대표 홍길동 출장은 여비교통비", "홍길동"),
    ("대표 이영도 식대", "이영도"),
    ("직원 박영희 식대", "박영희"),
    ("홍길동대표는 접대비, 홍길동 개인 건은 가지급금", "홍길동"),
    ("소망철물점에서 산 건 소모품비", "소망철물점"),
    ("소망철물은 원재료", "소망철물"),
    ("한빛가구점 구입은 비품", "한빛가구점"),
    ("세븐편의점 간식은 복리후생비", "세븐편의점"),
    ("하나마트에서 산 것", "하나마트"),
    ("김밥천국식당은 복리후생비", "김밥천국식당"),
])
def test_note_guard_masks_every_guessed_name(text, name):
    """모양으로 찾은 이름은 보내는 글에서 실제로 빠진다 — 자리 말이 붙어도 · 조사가 붙어도 · '점'으로 끝나도
    (전체 시스템 네 번째 써 보기 중간 검토 후속: '홍길동대표'는 찾았다고 하고 그대로 갔다 — 보안 제0원칙). 합성 이름만."""
    sent, guessed = hp.clean_note_report(text, "테스트상사")
    assert name in guessed
    for w in guessed:
        assert w not in sent, (text, sent)
    assert name not in sent and ("(사람)" in sent or "(상호)" in sent)


@pytest.mark.parametrize("text", [
    "공장 직원 식대는 (제)복리후생비",
    "배달 기사 유류대",
    "주방 직원 회식",
    "신규 직원 교육비",
    "대표이사 식대",
    "구내식당 식대",
    "정규직 직원 식대",
])
def test_note_guard_keeps_ordinary_words(text):
    """성씨 글자로 시작하는 흔한 낱말('공장' · '유류대')은 이름으로 가리지 않는다 — 지시의 뜻이 사라졌다(검토 후속)."""
    sent, guessed = hp.clean_note_report(text, "테스트상사")
    assert sent == text and guessed == []
