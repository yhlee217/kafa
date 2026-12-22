"""수임처별 클로드 지시 — 그 수임처 몫으로 따로 묻고 그 수임처에만 적용 · 이름 · 숫자 가림 · AI 요약 · 상세 화면. 합성 데이터만."""
import base64
import json
import threading

from kafa.recommend import host_picks as hp
from tests.test_claude_auto import FakeClient


def test_note_hides_client_name_and_long_numbers():
    t = hp.clean_note("(주)가나상사는 인테리어 업체. 가나상사 철물은 원재료, 사업자 123-45-67890", "(주)가나상사")
    assert "가나상사" not in t and "123-45-67890" not in t
    assert t.startswith("이 수임처는 인테리어") and "#" in t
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
