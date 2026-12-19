"""내려받기 폴더의 위하고 표 읽기 파일 저절로 넣기(kafa/screen/grid_inbox.py) — 합성 자료만."""
import base64
import json
import time

from kafa.desk import Paths
from kafa.screen import actions as a
from kafa.screen import grid_inbox as gi
from kafa.screen.server import Ctx


def _ctx(tmp_path, monkeypatch, bizno="123-45-67891"):
    b = tmp_path / "kafa"
    Paths(b).ensure()
    dl = tmp_path / "Downloads"
    dl.mkdir()
    ctx = Ctx(base=b, downloads=dl)
    monkeypatch.setattr(a, "clients_overview", lambda ctx: [{"name": "고객A", "bizno": bizno}, {"name": "고객B", "bizno": ""}])
    return ctx, dl


def _file(dl, name="kafa_위하고표_t.json", **kw):
    body = {"kind": "kafa-wehago-grid", "version": 1, "company_bizno": "1234567891", "read_at": "2026-12-19T03:00:00Z", "purpose": "intake",
            "period": "", "rows": [{"date": "20260310", "vendor": "가게", "total": 1100, "card_code": "0000000101"}], **kw}
    p = dl / name
    p.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
    return p


def test_takes_a_read_file_by_company_bizno_and_removes_it(tmp_path, monkeypatch):
    ctx, dl = _ctx(tmp_path, monkeypatch)
    f = _file(dl)
    assert gi.scan_once(ctx, now=time.time()) == 0                       # 막 내려받은 파일은 조금 기다린다
    assert gi.scan_once(ctx, now=time.time() + 5) == 1
    assert not f.exists()                                                # 거래처 이름이 든 파일 — 내려받기 폴더에서 지움
    assert list((ctx.base / "_내부" / "대조" / "고객A").glob("위하고표_*.json"))
    ev = gi.events(ctx)["events"]
    assert ev[-1]["kind"] == "cards" and "고객A" in ev[-1]["text"] and "결제 카드 1장" in ev[-1]["text"]
    assert gi.events(ctx, ev[-1]["id"])["events"] == []


def test_unknown_company_is_left_and_told_once(tmp_path, monkeypatch):
    ctx, dl = _ctx(tmp_path, monkeypatch)
    f = _file(dl, company_bizno="2222222227")
    g = _file(dl, name="kafa_위하고표_x.json")
    g.write_text("{not json", encoding="utf-8")
    later = time.time() + 5
    assert gi.scan_once(ctx, now=later) == 0 and gi.scan_once(ctx, now=later) == 0
    assert f.exists() and g.exists()                                     # 사람이 넣게 그대로
    kinds = [e["kind"] for e in gi.events(ctx)["events"]]
    assert sorted(kinds) == ["bad", "unknown"]                           # 같은 파일에 한 번만


def test_compare_purpose_goes_to_that_months_after_table(tmp_path, monkeypatch):
    """대조표에서 복사한 스크립트(purpose compare) — 그 달 처리 기록이 있으면 대조표 '고친 뒤'로."""
    from kafa.desk import prepare
    from tests.test_desk import _done, _xlsx
    ctx, dl = _ctx(tmp_path, monkeypatch)
    src = tmp_path / "3월.xlsx"
    _xlsx(src, [_done()])
    a.save_upload(ctx, "고객A", "3월.xlsx", base64.b64encode(src.read_bytes()).decode())
    prepare(ctx.base)
    _file(dl, purpose="compare", period="2026-03")
    assert gi.scan_once(ctx, now=time.time() + 5) == 1
    assert (ctx.base / "_내부" / "대조" / "고객A" / "2026-03_고친뒤.json").exists()
    assert gi.events(ctx)["events"][-1]["kind"] == "compare"


def test_off_switch(tmp_path, monkeypatch):
    ctx, dl = _ctx(tmp_path, monkeypatch)
    _file(dl)
    monkeypatch.setattr(gi, "_cfg", lambda ctx: {"auto_import": False})
    assert gi.scan_once(ctx, now=time.time() + 5) == 0
