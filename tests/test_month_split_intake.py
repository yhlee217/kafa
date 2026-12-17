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
