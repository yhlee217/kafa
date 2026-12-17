"""자료 넣기 — 달별로 나눠 넣기(사용자 2026-12-17). 합성 자료만."""
import base64

import pytest

from kafa import progress as pg
from kafa.desk import Paths
from kafa.screen import actions as a
from kafa.screen.server import Ctx
from tests.test_desk import _todo, _xlsx


def _file(tmp_path, months):
    rows = []
    for i, m in enumerate(months):
        r = _todo(vendor=f"가게{i}", bizno=f"333-33-3333{i % 10}", 일자=f"{m[5:]}-0{1 + i % 8}", 합계=11000 + i * 1100)
        r[0] = m[:4]
        rows.append(r)
    p = tmp_path / "한해치.xlsx"
    _xlsx(p, rows)
    return base64.b64encode(p.read_bytes()).decode()


def test_multi_month_file_asks_and_puts_only_chosen_months(tmp_path):
    b = tmp_path / "kafa"
    Paths(b).ensure()
    ctx = Ctx(base=b)
    now = pg.default_period()
    data = _file(tmp_path, ["2020-01", now, now])
    r = a.save_upload(ctx, "고객A", "한해치.xlsx", data, period=now)
    assert r["ok"] is False and r["split"]
    st = {m["month"]: (m["state"], m["rows"]) for m in r["split"]["months"]}
    assert st["2020-01"] == ("filed", 1) and st[now] == ("now", 2)
    assert not list((b / "1_받은자료" / "고객A").glob("*.xlsx")) if (b / "1_받은자료" / "고객A").exists() else True   # 묻기만 — 아직 안 넣음
    with pytest.raises(a.ActionError) as e:
        a.save_upload(ctx, "고객A", "한해치.xlsx", data, period=now, months=["2020-01"])
    assert "신고 기간이 지난" in str(e.value)
    r = a.save_upload(ctx, "고객A", "한해치.xlsx", data, period=now, months=[now])
    assert r["ok"] and len(r["files"]) == 1 and r["put"][0]["new"] == 2
    put = list((b / "1_받은자료" / "고객A").glob("*.xlsx"))
    assert [p.name for p in put] == [f"한해치_{now[:4]}년{now[5:]}월.xlsx"]
    r = a.save_upload(ctx, "고객A", "한해치.xlsx", data, period=now, months=[now])   # 같은 파일을 또 — 넣어 둔 건은 뺀다
    assert r["put"][0]["new"] == 0 and r["put"][0]["dup"] == 2 and not r["files"]
    ev = a.compare_state(ctx, "고객A", now)["events"]
    assert ev and ev[0]["how"] == "직접 넣기" and ev[0]["rows"] == 2                         # 수집 기록은 넣은 달만


def test_single_month_file_of_the_processing_month_goes_straight_in(tmp_path):
    b = tmp_path / "kafa"
    Paths(b).ensure()
    now = pg.default_period()
    r = a.save_upload(Ctx(base=b), "고객A", "이번달.xlsx", _file(tmp_path, [now]), period=now)
    assert r["ok"] and not r.get("split")


def test_single_filed_month_file_goes_to_the_dialog_too(tmp_path):
    """신고 기간이 지난 달만 든 파일도 창으로 — 화면이 지금 그 달을 보고 있어도(검토 후속).
    달 없이 오는 넣기(프로그램 안 호출)는 예전대로 바로 넣는다."""
    b = tmp_path / "kafa"
    Paths(b).ensure()
    ctx = Ctx(base=b)
    data = _file(tmp_path, ["2020-01"])
    for period in ("2020-01", pg.default_period()):
        r = a.save_upload(ctx, "고객A", "옛달.xlsx", data, period=period)
        assert r["ok"] is False and r["split"]["months"][0]["state"] == "filed"
    assert not (b / "1_받은자료" / "고객A").exists() or not list((b / "1_받은자료" / "고객A").glob("*.xlsx"))
    assert a.save_upload(ctx, "고객A", "옛달.xlsx", data)["ok"]


def test_multi_month_file_overlapping_another_client_asks_first(tmp_path):
    """여러 달 파일도 다른 수임처에 넣어 둔 자료와 겹치면 먼저 묻는다(수임처를 잘못 골랐을 수 있다 — 검토 후속)."""
    b = tmp_path / "kafa"
    Paths(b).ensure()
    ctx = Ctx(base=b)
    now = pg.default_period()
    assert a.save_upload(ctx, "고객B", "이번달.xlsx", _file(tmp_path, [now, now]), period=now)["ok"]
    data = _file(tmp_path, [now, now, "2020-01"])        # 같은 두 건(가게0 · 가게1) + 옛 달 한 건
    r = a.save_upload(ctx, "고객A", "한해치.xlsx", data, period=now)
    assert r["ok"] is False and r["duplicate"]["found"][0]["client"] == "고객B" and r["duplicate"]["other_client"]
    r = a.save_upload(ctx, "고객A", "한해치.xlsx", data, period=now, force=True)   # 그래도 넣기 → 달 고르기로
    assert r["split"]


def test_reading_uploads_at_the_same_time_does_not_mix(tmp_path):
    """두 넣기가 동시에 와도 서로의 파일을 읽지 않는다 — 요청마다 다른 임시 파일(검토 후속)."""
    import threading
    b = tmp_path / "kafa"
    Paths(b).ensure()
    ctx = Ctx(base=b)
    (tmp_path / "x").mkdir()
    (tmp_path / "y").mkdir()
    one = base64.b64decode(_file(tmp_path / "x", ["2020-01"]))
    two = base64.b64decode(_file(tmp_path / "y", ["2021-05", "2021-05"]))
    bad = []

    def run(raw, n):
        for _ in range(15):
            try:
                if len(a._rows_of_raw(ctx, raw)) != n:
                    bad.append("섞임")
            except Exception as e:  # noqa: BLE001
                bad.append(repr(e))
    ts = [threading.Thread(target=run, args=(one, 1)), threading.Thread(target=run, args=(two, 2))]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert not bad
    assert not list((b / "_내부").glob("_넣기_*"))                                  # 임시 파일은 남지 않는다


def test_no_vat_calendar_blocks_no_month(tmp_path, monkeypatch):
    """신고 달력을 못 읽으면 아무 달도 '신고 기간 지남'으로 막지 않는다(검토 후속)."""
    b = tmp_path / "kafa"
    Paths(b).ensure()
    monkeypatch.setattr(pg, "next_vat", lambda *x, **k: None)
    now = pg.default_period()
    r = a.save_upload(Ctx(base=b), "고객A", "한해치.xlsx", _file(tmp_path, ["2020-01", now]), period=now)
    assert {m["state"] for m in r["split"]["months"]} == {"open", "now"}
