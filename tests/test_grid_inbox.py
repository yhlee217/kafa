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
    card = [e for e in ev if "결제 카드 1장" in e["text"]]
    assert card and card[0]["kind"] == "cards" and "고객A" in card[0]["text"]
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


def test_undeletable_file_is_not_taken_again(tmp_path, monkeypatch):
    """내려받기 폴더에서 못 지운 파일(백신 · 읽기 전용) — 3초마다 다시 넣지 않고 손으로 지우라고 한 번(검토)."""
    from pathlib import Path
    ctx, dl = _ctx(tmp_path, monkeypatch)
    _file(dl)
    real = Path.unlink
    monkeypatch.setattr(Path, "unlink", lambda self, *a, **k: (_ for _ in ()).throw(PermissionError()) if self.parent == dl else real(self, *a, **k))
    later = time.time() + 5
    assert [gi.scan_once(ctx, now=later) for _ in range(3)] == [1, 0, 0]
    assert sum("지우지 못했습니다" in e["text"] for e in gi.events(ctx)["events"]) == 1


def test_older_read_does_not_overwrite_a_newer_after_table(tmp_path, monkeypatch):
    """Edge 가 '(1)' 을 붙여 이름 차례가 거꾸로여도 읽은 때 차례로 — 옛 표가 새 '고친 뒤'를 덮지 않는다(검토)."""
    import json as _j

    from kafa.desk import prepare
    from tests.test_desk import _done, _xlsx
    ctx, dl = _ctx(tmp_path, monkeypatch)
    src = tmp_path / "3월.xlsx"
    _xlsx(src, [_done()])
    a.save_upload(ctx, "고객A", "3월.xlsx", base64.b64encode(src.read_bytes()).decode())
    prepare(ctx.base)
    _file(dl, name="kafa_위하고표_R (1).json", purpose="compare", period="2026-03", read_at="2026-12-19T05:00:00Z")
    _file(dl, name="kafa_위하고표_R.json", purpose="compare", period="2026-03", read_at="2026-12-19T04:00:00Z")
    assert gi.scan_once(ctx, now=time.time() + 5) == 2
    got = _j.loads((ctx.base / "_내부" / "대조" / "고객A" / "2026-03_고친뒤.json").read_text(encoding="utf-8"))
    assert got["read_at"] == "2026-12-19T05:00:00Z"
    _file(dl, name="kafa_위하고표_old.json", purpose="compare", period="2026-03", read_at="2026-12-19T03:00:00Z")
    gi.scan_once(ctx, now=time.time() + 5)
    assert gi.events(ctx)["events"][-1]["kind"] == "old"


def test_unknown_file_is_retried_when_client_bizno_changes(tmp_path, monkeypatch):
    ctx, dl = _ctx(tmp_path, monkeypatch, bizno="")
    f = _file(dl)
    later = time.time() + 5
    assert gi.scan_once(ctx, now=later) == 0 and f.exists()
    monkeypatch.setattr(a, "clients_overview", lambda ctx: [{"name": "고객A", "bizno": "123-45-67891"}])
    assert gi.scan_once(ctx, now=later) == 1 and not f.exists()          # 사업자번호를 넣으면 저절로 다시 본다


def test_busy_lock_skips_and_no_file_does_not_lock(tmp_path, monkeypatch):
    """처리하기 등이 잠근 동안은 건너뛰고, 넣을 파일이 없으면 잠그지 않는다(화면의 처리하기가 '다른 작업 중'에 걸리지 않게)."""
    ctx, dl = _ctx(tmp_path, monkeypatch)
    assert gi.scan_once(ctx) == 0 and not ctx.lock.locked()
    _file(dl)
    ctx.lock.acquire()
    try:
        assert gi.scan_once(ctx, now=time.time() + 5) == 0
    finally:
        ctx.lock.release()
    assert gi.scan_once(ctx, now=time.time() + 5) == 1
