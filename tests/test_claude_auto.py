"""클로드 자동 묻기 — 키 보관 · 요청 모양(보내는 것은 질문지 특징뿐) · 답 받기 · 실패 처리 · 화면 흐름.

진짜 클로드 API 는 부르지 않는다(가짜 client). 합성 데이터만.
"""
import base64
import json
import threading
from types import SimpleNamespace

import anthropic
import httpx2
import pytest

from kafa.recommend import claude_auto as ca

KEY = "sk-ant-api03-" + "x" * 40


def _resp(answers, *, stop="end_turn", fallback=False, inp=100, out=50):
    blocks = []
    if fallback:
        blocks += [SimpleNamespace(type="text", text='{"answers": [{"id": "잘못'), SimpleNamespace(type="fallback")]
    blocks.append(SimpleNamespace(type="text", text=json.dumps({"answers": answers}, ensure_ascii=False)))
    return SimpleNamespace(content=blocks, stop_reason=stop, model="claude-opus-5-5",
                           usage=SimpleNamespace(input_tokens=inp, output_tokens=out))


class FakeClient:
    """요청을 기록하고, 질문마다 정해 둔 계정으로 답한다."""

    def __init__(self, code=826, *, error=None, stop="end_turn", fallback=False):
        self.calls, self.code, self.error, self.stop, self.fallback = [], code, error, stop, fallback
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=lambda **kw: self._create(kw, beta=True)))
        self.messages = SimpleNamespace(create=lambda **kw: self._create(kw, beta=False))

    def _create(self, kw, *, beta):
        self.calls.append({**kw, "_beta": beta})
        if self.error:
            raise self.error
        if not (kw.get("output_config") or {}).get("format"):        # 연결 시험
            return SimpleNamespace(model=kw["model"], content=[SimpleNamespace(type="text", text="네")])
        qs = json.loads(kw["messages"][0]["content"])["questions"]
        return _resp([{"id": q["id"], "code": self.code, "confidence": 0.8, "why": "인쇄 업종"} for q in qs],
                     stop=self.stop, fallback=self.fallback)


def _err(cls, status):
    return cls("x", response=httpx2.Response(status, request=httpx2.Request("POST", "https://api.anthropic.com")), body=None)


def _qfile(tmp_path, n=3):
    q = {"kind": "kafa-questions", "accounts": [{"code": 826, "name": "(판)도서인쇄비"}],
         "questions": [{"id": f"q{i}", "업태": "제조", "종목": "인쇄", "품명": "", "유형": "카과", "rows": 2} for i in range(n)]}
    p = tmp_path / "q.json"
    p.write_text(json.dumps(q, ensure_ascii=False), encoding="utf-8")
    return p


def test_key_is_kept_on_this_pc_and_shown_masked():
    assert ca.key_status() == {"has_key": False, "masked": "", "from": ""}
    with pytest.raises(ca.ClaudeKeyError):
        ca.save_key("abc")
    assert ca.save_key("  " + KEY + "\n") == "sk-ant-…xxxx"
    p = ca.key_path()
    assert p.name == "claude_api_key" and "_home" in str(p) and p.read_text(encoding="utf-8") == KEY
    st = ca.key_status()
    assert st["has_key"] and st["from"] == "등록" and KEY not in json.dumps(st)
    ca.remove_key()
    assert not ca.key_status()["has_key"]


def test_request_sends_only_question_features(tmp_path):
    fake = FakeClient()
    res = ca.ask(_qfile(tmp_path), client=fake)
    assert (res.asked, res.answered, res.unknown, res.errors) == (3, 3, 0, [])
    kw = fake.calls[0]
    assert kw["model"] == "claude-haiku-5-5" and kw["output_config"]["effort"] == "medium"   # 사용자 결정 — 요금
    assert kw["output_config"]["format"]["type"] == "json_schema"
    assert not kw["_beta"] and "fallbacks" not in kw and "betas" not in kw    # Haiku 5.5 는 대체 모델이 없다
    sent = json.loads(kw["messages"][0]["content"])
    assert set(sent["questions"][0]) == {"id", "업태", "종목", "품명", "유형"}     # 건수 등 다른 것은 보내지 않는다
    assert "판단 기준" in kw["system"]                                          # docs/cowork_ask.md 의 기준
    assert res.input_tokens == 100 and res.output_tokens == 50


def test_chunks_fallbacks_and_failures(tmp_path, monkeypatch):
    real = ca.settings
    monkeypatch.setattr(ca, "settings", lambda cd=None: {**real(cd), "chunk": 2})
    fake = FakeClient()
    assert ca.ask(_qfile(tmp_path, 5), client=fake).answered == 5 and len(fake.calls) == 3
    monkeypatch.setattr(ca, "settings", lambda cd=None: {**real(cd), "chunk": 2, "model": "claude-opus-5-5",
                                                         "fallbacks": "default"})
    fb = FakeClient(fallback=True)
    assert ca.ask(_qfile(tmp_path), client=fb).answered == 3                     # 대체 모델의 답만 읽는다
    assert fb.calls[0]["_beta"] and fb.calls[0]["fallbacks"] == "default"       # 지원하는 모델에서만 켠다
    monkeypatch.setattr(ca, "settings", lambda cd=None: {**real(cd), "chunk": 2})
    r = ca.ask(_qfile(tmp_path), client=FakeClient(code=None))
    assert (r.answered, r.unknown) == (0, 3)
    r = ca.ask(_qfile(tmp_path), client=FakeClient(stop="refusal"))
    assert r.answered == 0 and "거절" in r.errors[0]
    r = ca.ask(_qfile(tmp_path), client=FakeClient(error=_err(anthropic.RateLimitError, 429)))
    assert r.answered == 0 and "한도" in r.errors[0]
    with pytest.raises(ca.ClaudeKeyError, match="키가 맞지"):
        ca.ask(_qfile(tmp_path), client=FakeClient(error=_err(anthropic.AuthenticationError, 401)))
    with pytest.raises(ca.ClaudeKeyError, match="등록되지"):
        ca.ask(_qfile(tmp_path))                                   # 키도 client 도 없으면
    assert ca.test_key(client=FakeClient()) == "claude-haiku-5-5"


def test_prepare_asks_claude_automatically_when_a_key_is_registered(tmp_path):
    from kafa.screen.server import make_server
    from tests.test_app import _call, _todo, _xlsx_bytes
    srv = make_server(tmp_path / "kafa", port=0, opener=lambda p: None)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        data = base64.b64encode(_xlsx_bytes(tmp_path, [_todo(), _todo(day="03-16")])).decode()
        _call(url + "/api/upload", {"client": "고객A", "filename": "3월.xlsx", "data": data})
        code, k = _call(url + "/api/claude-key")
        assert code == 200 and not k["has_key"] and not k["auto"]
        code, r = _call(url + "/api/prepare", {})                  # 키가 없으면 예전처럼 묻지 않는다
        assert r["auto"] is None and r["questions"] == 1 and r["ai_filled"] == 0

        fake = FakeClient()
        srv.kafa_ctx.claude_client = fake
        code, r = _call(url + "/api/prepare", {})
        assert code == 200 and r["auto"]["answered"] == 1 and r["ai_filled"] == 2 and r["questions"] == 0
        assert any("반영" in n for n in r["claude_notes"])
        code, k = _call(url + "/api/claude-key")
        assert k["auto"] and k["last"]["asked"] == 1 and k["last"]["tokens"]["input"] == 100    # 마지막 자동 묻기
        assert _call(url + "/api/overview")[1]["claude_auto"]
        sent = json.dumps(fake.calls[0]["messages"], ensure_ascii=False)
        assert "가나다인쇄소" not in sent and "222-22-22227" not in sent      # 거래처 · 사업자번호는 안 나간다
        code, st = _call(url + "/api/state")
        assert all(row["suggested"] for row in st["rows"])
        code, r = _call(url + "/api/claude-auto", {})               # 물을 것이 없으면 묻지 않는다
        assert code == 200 and r["auto"] is None

        assert _call(url + "/api/claude-key-save", {"key": "nope"})[0] == 400
        code, r = _call(url + "/api/claude-key-save", {"key": KEY})
        assert code == 200 and r["masked"] == "sk-ant-…xxxx" and KEY not in json.dumps(r)
        code, k = _call(url + "/api/claude-key")
        assert k["has_key"] and k["auto"] and k["from"] == "등록"
        assert _call(url + "/api/claude-key-test", {})[1]["model"] == "claude-haiku-5-5"
        srv.kafa_ctx.claude_client = FakeClient(error=_err(anthropic.AuthenticationError, 401))
        code, r = _call(url + "/api/claude-key-test", {})
        assert code == 400 and "키가 맞지" in r["error"]
        assert _call(url + "/api/claude-key-remove", {})[0] == 200 and not ca.key_status()["has_key"]
    finally:
        srv.shutdown()
        srv.server_close()


def test_key_file_is_private_and_not_inside_a_repo(tmp_path, monkeypatch):
    """키 유출 검토 — 키 파일은 처음부터 본인만(0600), 저장소 안이면 저장하지 않는다, 보내는 곳은 고정."""
    import os
    import stat
    ca.save_key(KEY)
    p = ca.key_path()
    if os.name != "nt":
        assert stat.S_IMODE(p.stat().st_mode) == 0o600
    assert not p.with_name(p.name + ".tmp").exists()
    from pathlib import Path
    repo = Path(ca.__file__).resolve().parents[2]                           # kafa 프로그램 폴더(이 저장소) 안이면 거부
    monkeypatch.setenv("KAFA_CLIENTS", str(repo / "_tmp_never" / "clients.yaml"))
    with pytest.raises(ca.ClaudeKeyError):
        ca.save_key(KEY)
    assert ca.API_BASE == "https://api.anthropic.com"
