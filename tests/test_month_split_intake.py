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


def test_split_already_put_file_keeps_review_edits(tmp_path, monkeypatch):
    """이미 넣고 처리한 여러 달 파일을 나눠도 전표 검토의 고친 칸 · 대행사 조회 결과 · 대조표 기록이 새 파일로 따라간다(사용자 2026-12-17)."""
    import json

    from kafa.desk import prepare
    from kafa.lookup.pg_auto import store_path
    from kafa.wehago_compare import load_snapshot
    from tests.test_desk import _set, _sheet
    monkeypatch.setattr(pg, "next_vat", lambda *x, **k: None)          # 날짜에 따라 '신고 기간 지남'이 되지 않게
    b = tmp_path / "kafa"
    Paths(b).ensure()
    ctx = Ctx(base=b)
    now = pg.default_period()
    folder = b / "1_받은자료" / "고객A"
    folder.mkdir(parents=True)
    (folder / "한해치.xlsx").write_bytes(base64.b64decode(_file(tmp_path, ["2020-01", now, now])))
    prepare(b)
    _, _, _, rows = _sheet(b)
    assert {r["파일"] for r in rows} == {"고객A/한해치.xlsx"} and len(rows) == 3
    _set(b, "가게2", 메모="합성 메모", **{"확정 계정": "도서인쇄비"})
    store_path(b).write_text(json.dumps({"고객A/한해치.xlsx#2": {"status": "found", "merchant": "합성상점"}}), encoding="utf-8")

    pv = a.split_waiting(ctx, "고객A", "한해치.xlsx", period=now)
    st = {m["month"]: m for m in pv["split"]["months"]}
    assert st[now]["sheet_rows"] == 2 and st[now]["sheet_edited"] == 1 and st["2020-01"]["sheet_rows"] == 1
    assert (folder / "한해치.xlsx").exists()                                         # 묻기만

    r = a.split_waiting(ctx, "고객A", "한해치.xlsx", months=[now], period=now)
    new = f"한해치_{now[:4]}년{now[5:]}월.xlsx"
    assert r["files"] == [new] and r["sheet_moved"] == 2 and r["sheet_dropped"] == 1
    assert not (folder / "한해치.xlsx").exists() and [p.name for p in folder.glob("*.xlsx")] == [new]
    assert list((b / "_내부" / "휴지통").rglob("*_한해치.xlsx"))                  # 원본은 휴지통
    _, _, _, rows = _sheet(b)
    assert {r["파일"] for r in rows} == {f"고객A/{new}"} and sorted(r["행"] for r in rows) == [0, 1]
    mine = next(x for x in rows if x["거래처"] == "가게2")
    assert mine["메모"] == "합성 메모" and mine["확정 계정"] == "도서인쇄비" and mine["행"] == 1
    assert r["keys"]["고객A/한해치.xlsx#2"] == f"고객A/{new}#1"
    assert set(json.loads(store_path(b).read_text(encoding="utf-8"))) == {f"고객A/{new}#1"}
    snap = load_snapshot(b / "_내부", "고객A")
    assert "한해치.xlsx" not in snap and set(snap[new]["rows"]) == {"0", "1"}
    files = {f["name"]: f for f in a.waiting_files(ctx, "고객A")}
    assert files[new]["processed"] and files[new]["nmonths"] == 1

    prepare(b)                                                                   # 다시 처리해도 고친 칸은 그대로
    _, _, _, rows = _sheet(b)
    mine = next(x for x in rows if x["거래처"] == "가게2")
    assert mine["메모"] == "합성 메모" and mine["확정 계정"] == "도서인쇄비" and len(rows) == 2


def test_split_stops_when_review_sheet_is_open(tmp_path, monkeypatch):
    """전표 검토를 고치지 못하면(엑셀에서 열림) 새 파일을 거두고 원본은 그대로 둔다."""
    from kafa.desk import prepare
    monkeypatch.setattr(pg, "next_vat", lambda *x, **k: None)
    b = tmp_path / "kafa"
    Paths(b).ensure()
    ctx = Ctx(base=b)
    now = pg.default_period()
    folder = b / "1_받은자료" / "고객A"
    folder.mkdir(parents=True)
    (folder / "한해치.xlsx").write_bytes(base64.b64decode(_file(tmp_path, ["2020-01", now])))
    prepare(b)

    def locked(*x, **k):
        raise a.ActionError("전표 검토 파일이 엑셀에서 열려 있습니다.")
    monkeypatch.setattr(a, "_remap_sheet_rows", locked)
    with pytest.raises(a.ActionError):
        a.split_waiting(ctx, "고객A", "한해치.xlsx", months=[now, "2020-01"], period=now)
    assert [p.name for p in folder.glob("*.xlsx")] == ["한해치.xlsx"]


def _processed_two_files(tmp_path, monkeypatch):
    """한 해 치 파일 + 같은 거래가 든 이번 달 파일 — 처리하기 뒤 한 해 치 파일 몫의 줄을 고친다."""
    from kafa.desk import prepare
    from tests.test_desk import _set
    monkeypatch.setattr(pg, "next_vat", lambda *x, **k: None)
    b = tmp_path / "kafa"
    Paths(b).ensure()
    now = pg.default_period()
    folder = b / "1_받은자료" / "고객A"
    folder.mkdir(parents=True)
    (tmp_path / "x").mkdir()
    (folder / "2026카드.xlsx").write_bytes(base64.b64decode(_file(tmp_path, ["2020-01", now, now])))
    (folder / "카드_이번달.xlsx").write_bytes(base64.b64decode(_file(tmp_path / "x", ["2020-01", now, now])))
    prepare(b)
    _set(b, "가게2", 메모="합성 메모", **{"확정 계정": "도서인쇄비"})
    return b, Ctx(base=b), now, folder


def test_split_keeps_edits_of_rows_also_in_another_waiting_file(tmp_path, monkeypatch):
    """다른 처리 전 파일에도 있는 거래라도 이 파일 몫으로 전표 검토에 있으면 빼지 않고 옮긴다(검토 후속)."""
    from kafa.desk import prepare
    from tests.test_desk import _sheet
    b, ctx, now, folder = _processed_two_files(tmp_path, monkeypatch)
    r = a.split_waiting(ctx, "고객A", "2026카드.xlsx", months=[now], period=now)
    assert r["sheet_moved"] == 2 and r["files"]
    prepare(b)
    _, _, _, rows = _sheet(b)
    mine = [x for x in rows if x["거래처"] == "가게2"]
    assert len(mine) == 1 and mine[0]["메모"] == "합성 메모" and mine[0]["확정 계정"] == "도서인쇄비"


def test_split_puts_original_back_when_review_sheet_cannot_be_changed(tmp_path, monkeypatch):
    """원본을 휴지통으로 옮긴 뒤 전표 검토를 못 고치면 원본을 제자리로 · 새 파일은 거둔다. 원본을 못 옮기면 아무것도 안 바뀐다(검토 후속)."""
    from tests.test_desk import _sheet
    b, ctx, now, folder = _processed_two_files(tmp_path, monkeypatch)
    before = sorted(p.name for p in folder.glob("*.xlsx"))
    _, _, _, rows0 = _sheet(b)

    def locked(*x, **k):
        raise a.ActionError("파일이 열려 있습니다.")
    monkeypatch.setattr(a, "_to_trash", locked)
    with pytest.raises(a.ActionError):
        a.split_waiting(ctx, "고객A", "2026카드.xlsx", months=[now], period=now)
    assert sorted(p.name for p in folder.glob("*.xlsx")) == before
    assert _sheet(b)[3] == rows0


def test_split_refuses_with_legacy_review_sheet_or_running_lookup(tmp_path, monkeypatch):
    """옛 형식(.xls) 전표 검토에 이 파일 줄이 있으면 · 대행사 조회 중이면 나누지 않는다(검토 후속)."""
    import os
    import types

    import xlwt
    from tests.test_desk import _sheet
    b, ctx, now, folder = _processed_two_files(tmp_path, monkeypatch)
    ctx.pg_job = types.SimpleNamespace(running=True)
    with pytest.raises(a.ActionError) as e:
        a.split_waiting(ctx, "고객A", "2026카드.xlsx", months=[now], period=now)
    assert "대행사 조회" in str(e.value)
    ctx.pg_job = None
    _, _, head, rows = _sheet(b)
    wb = xlwt.Workbook()
    ws = wb.add_sheet("전표검토")
    for j, h in enumerate(head):
        ws.write(0, j, h)
    for i, r in enumerate(rows, 1):
        for j, h in enumerate(head):
            if r[h] is not None:
                ws.write(i, j, r[h])
    old = b / "3_전표검토" / "전표검토.xlsx"
    xls = old.with_suffix(".xls")
    wb.save(str(xls))
    st = old.stat()
    os.utime(xls, (st.st_atime + 60, st.st_mtime + 60))
    from kafa.desk import find_sheet
    if find_sheet(a._paths(ctx)) != xls:
        old.unlink()
    with pytest.raises(a.ActionError) as e:
        a.split_waiting(ctx, "고객A", "2026카드.xlsx", months=[now], period=now)
    assert "옛 형식" in str(e.value)
    assert (folder / "2026카드.xlsx").exists()


def test_split_moves_keyed_client_answers_and_sets_aside_old_snapshot(tmp_path, monkeypatch):
    """한 건에 붙인 수임처 답의 열쇠도 옮기고, 대조표 기록에 같은 이름의 앞 기록이 있으면 섞지 않고 따로 둔다 · 수집 기록은 남기지 않는다(검토 후속)."""
    import json

    from kafa.wehago_compare import load_snapshot, _save, _snap_path
    b, ctx, now, folder = _processed_two_files(tmp_path, monkeypatch)
    rel = "고객A/2026카드.xlsx"
    (b / "_내부" / "client_answers.json").write_text(json.dumps({"answers": [{"key": f"{rel}#2", "client": "고객A"}]}), encoding="utf-8")
    new = f"2026카드_{now[:4]}년{now[5:]}월.xlsx"
    snap = load_snapshot(b / "_내부", "고객A")
    snap[new] = {"stage": "finish", "at": "2026-10-01 10:00", "rows": {"0": {"date": "옛"}}}
    _save(_snap_path(b / "_내부", "고객A"), snap)
    before = a.compare_state(ctx, "고객A", now)["events"]
    r = a.split_waiting(ctx, "고객A", "2026카드.xlsx", months=[now], period=now)
    got = json.loads((b / "_내부" / "client_answers.json").read_text(encoding="utf-8"))["answers"]
    assert got[0]["key"] == r["keys"][f"{rel}#2"]
    snap = load_snapshot(b / "_내부", "고객A")
    assert snap[f"{new}@2026-10-01 10:00"]["rows"]["0"]["date"] == "옛"
    assert all(v.get("date") != "옛" for v in snap[new]["rows"].values())
    assert a.compare_state(ctx, "고객A", now)["events"] == before


def _drop_in(b, tmp_path, months, name="한해치.xlsx"):
    """탐색기로 받은자료 폴더에 바로 넣은 것처럼 — '자료 넣기'의 달별 나누기를 거치지 않는다."""
    folder = b / "1_받은자료" / "고객A"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_bytes(base64.b64decode(_file(tmp_path, months)))
    return folder


def test_prepare_splits_a_multi_month_file_put_in_the_folder(tmp_path):
    """처리하기 — 여러 달이 든 파일은 먼저 달별로 나눈다. 한 파일을 가장 많은 달 하나로 기록하지 않게
    (2026-12-19 사용자: 1~12월을 넣었는데 8월분으로 잡혔다). 신고 기간이 지난 달은 빼고 알린다."""
    from kafa.screen.server import run_prepare
    b = tmp_path / "kafa"
    Paths(b).ensure()
    ctx = Ctx(base=b)
    now = pg.default_period()
    folder = _drop_in(b, tmp_path, ["2020-01", "2020-01", "2020-01", now])
    r = run_prepare(ctx, auto=False)
    sp = r["split"]["split"]
    assert len(sp) == 1 and sp[0]["file"] == "한해치.xlsx"
    assert sp[0]["kept"] == [{"month": now, "rows": 1, "dup": 0, "marked": False}]
    assert sp[0]["dropped"] == [{"month": "2020-01", "rows": 3, "why": "신고 기간이 지난 달"}]
    assert [p.name for p in folder.glob("*.xlsx")] == [f"한해치_{now[:4]}년{now[5:]}월.xlsx"]
    assert r["files"] == 1 and not r["failures"]
    assert not a.auto_split_waiting(ctx)["split"]                                  # 나눈 뒤엔 한 달짜리 — 다시 나누지 않는다


def test_prepare_trashes_a_file_with_only_filed_months_and_holds_a_client_it_cannot_split(tmp_path, monkeypatch):
    from kafa.screen.server import run_prepare
    b = tmp_path / "kafa"
    Paths(b).ensure()
    ctx = Ctx(base=b)
    folder = _drop_in(b, tmp_path, ["2020-01", "2020-02"])
    r = run_prepare(ctx, auto=False)
    assert r["split"]["split"][0]["kept"] == [] and not list(folder.glob("*.xlsx"))   # 남길 달이 없으면 휴지통으로
    now = pg.default_period()
    _drop_in(b, tmp_path, ["2020-01", now], name="또.xlsx")

    def boom(*_a, **_k):
        raise a.ActionError("전표 검토 파일이 열려 있습니다")
    monkeypatch.setattr(a, "split_waiting", boom)
    r = run_prepare(ctx, auto=False)
    assert r["ok"] is False and r["files"] == 0                                    # 나누지 못하면 그 수임처는 처리하지 않는다
    assert "달별로 나누지 못해" in r["failures"][0]["why"] and (folder / "또.xlsx").exists()


def test_undo_a_mixed_month_upload_puts_the_original_back_for_monthly_processing(tmp_path):
    """한 업로드본에 여러 달이 묶인 것(예전 처리하기 — 2026-12-19 1~12월이 8월분으로) → 되돌리기:
    업로드본은 휴지통, 원본은 받은자료로, 중복 기록은 풀고, 처리 이력은 거래한 달로. 다음 처리하기가 달별로 나눈다."""
    import sqlite3
    from kafa.desk import finish, prepare
    from kafa.jsonstore import load_json
    from tests.test_desk import _done
    b = tmp_path / "kafa"
    Paths(b).ensure()
    ctx = Ctx(base=b)
    now = pg.default_period()
    rows = [_done(vendor=f"가게{i}", bizno=f"111-11-1111{i}", 일자=f"{m[5:]}-0{i + 1}") for i, m in
            enumerate(["2026-03", "2026-03", "2026-03", now])]
    for r, m in zip(rows, ["2026-03", "2026-03", "2026-03", now]):
        r[0] = m[:4]
    folder = b / "1_받은자료" / "고객A"
    _xlsx(folder / "한해치.xlsx", rows)
    prepare(b)                                                     # 예전처럼 나누지 않고 바로(desk 직접)
    rep = finish(b)
    assert rep.result.ok and rep.result.outcomes[0].period == "2026-03"        # 가장 많은 달 하나로 묶였다
    up = [u for u in a.list_uploads(ctx) if u["client"] == "고객A"]
    assert len(up) == 1 and up[0]["months"] == {"2026-03": 3, now: 1}
    assert len(load_json(b / "_내부" / "고객A" / "_state" / "dup.json", [])) == 4
    r = a.undo_upload(ctx, "고객A", up[0]["period"], up[0]["name"])
    assert r["ok"] and r["freed"] == 4 and r["relabeled"] == 1 and (folder / "한해치.xlsx").exists()
    assert not a.list_uploads(ctx)                                               # 업로드본은 휴지통으로
    assert load_json(b / "_내부" / "고객A" / "_state" / "dup.json", []) == []
    con = sqlite3.connect(b / "_내부" / "kafa.db")
    assert dict(con.execute("SELECT period, COUNT(*) FROM vouchers GROUP BY period").fetchall()) == {"2026-03": 3, now: 1}
    con.close()
    sp = a.auto_split_waiting(ctx)["split"][0]                                   # 다음 처리하기 — 달별로(지난 신고 달은 뺀다)
    assert [k["month"] for k in sp["kept"]] == [now] and sp["kept"][0]["rows"] == 1


def test_undo_refuses_a_marked_upload(tmp_path):
    from kafa.desk import finish, prepare
    from tests.test_desk import _done
    b = tmp_path / "kafa"
    Paths(b).ensure()
    ctx = Ctx(base=b)
    _xlsx(b / "1_받은자료" / "고객A" / "3월.xlsx", [_done(), _done(vendor="둘", 일자="04-02")])
    prepare(b)
    finish(b)
    u = a.list_uploads(ctx)[0]
    pg.set_mark(b / "_내부", u["period"], "고객A", True)
    with pytest.raises(a.ActionError) as e:
        a.undo_upload(ctx, "고객A", u["period"], u["name"])
    assert "올렸음" in str(e.value)


def test_processed_multi_month_file_is_left_for_people_and_upload_waits(tmp_path):
    """이미 전표 검토에 있는 여러 달 파일은 저절로 나누지 않는다(고친 칸 · 확정 표시) — 알리고, 업로드본 만들기는 멈춘다."""
    from kafa.desk import prepare
    from kafa.screen.server import run_finish, run_prepare
    b = tmp_path / "kafa"
    Paths(b).ensure()
    ctx = Ctx(base=b)
    now = pg.default_period()
    folder = _drop_in(b, tmp_path, ["2020-01", now, now])
    prepare(b)                                                    # 예전 처리하기(나누지 않음) — 전표 검토에 줄이 생겼다
    r = run_prepare(ctx, auto=False)
    assert not r["split"]["split"] and r["split"]["processed"][0]["file"] == "한해치.xlsx"
    assert (folder / "한해치.xlsx").exists()
    with pytest.raises(a.ActionError) as e:
        run_finish(ctx)
    assert "달별로 나눠" in str(e.value) and "한해치.xlsx" in str(e.value)


def test_nested_multi_month_file_holds_that_client(tmp_path):
    from kafa.screen.server import run_prepare
    b = tmp_path / "kafa"
    Paths(b).ensure()
    ctx = Ctx(base=b)
    now = pg.default_period()
    sub = b / "1_받은자료" / "고객A" / "2026"
    sub.mkdir(parents=True)
    (sub / "한해치.xlsx").write_bytes(base64.b64decode(_file(tmp_path, ["2020-01", now])))
    r = run_prepare(ctx, auto=False)
    assert r["held"] and "바로 아래" in r["failures"][0]["why"] and (sub / "한해치.xlsx").exists()


def test_marked_month_keeps_only_rows_not_yet_uploaded(tmp_path):
    """위하고 올렸음 표시한 달도 통째로 빼지 않는다 — 이미 업로드본을 만든 건만 빼고 늦게 들어온 건은 남긴다."""
    b = tmp_path / "kafa"
    Paths(b).ensure()
    ctx = Ctx(base=b)
    now = pg.default_period()
    pg.set_mark(b / "_내부", now, "고객A", True)
    _drop_in(b, tmp_path, ["2020-01", now, now])
    sp = a.auto_split_waiting(ctx)["split"][0]
    assert sp["kept"] == [{"month": now, "rows": 2, "dup": 0, "marked": True}]


def test_undo_finds_the_right_same_named_original_and_frees_only_its_uploaded_rows(tmp_path):
    """같은 이름의 원본이 보관함에 둘(3월.xlsx · 3월_2.xlsx) — 그 업로드본의 달로 처리 이력에 적힌 쪽을 고른다.
    앞 파일 몫으로 이미 올라가 이번에 빠졌던 건의 중복 기록은 풀지 않는다(다시 처리해도 빠진다)."""
    from kafa.desk import finish, prepare
    from kafa.jsonstore import load_json
    from tests.test_desk import _done
    b = tmp_path / "kafa"
    Paths(b).ensure()
    ctx = Ctx(base=b)
    now = pg.default_period()
    folder = b / "1_받은자료" / "고객A"
    shared = _done(vendor="같은가게", bizno="111-11-11119", 일자="04-02")
    _xlsx(folder / "3월.xlsx", [shared])
    prepare(b)
    assert finish(b).result.ok                                                   # 2026-04 업로드본 · 보관함 3월.xlsx
    later = [_done(vendor=f"가게{i}", bizno=f"222-22-2222{i}", 일자=f"03-0{i + 1}") for i in range(3)]
    last = _done(vendor="이번달", bizno="333-33-33336", 일자=f"{now[5:]}-03")
    last[0] = now[:4]
    _xlsx(folder / "3월.xlsx", later + [shared, last])
    prepare(b)
    assert finish(b).result.outcomes[0].period == "2026-03"                       # 보관함 3월_2.xlsx
    assert (b / "_내부" / "_archive" / "고객A" / "3월_2.xlsx").exists()
    before = set(load_json(b / "_내부" / "고객A" / "_state" / "dup.json", []))
    u = next(x for x in a.list_uploads(ctx) if x["period"] == "2026-03")
    r = a.undo_upload(ctx, "고객A", u["period"], u["name"])
    assert r["file"] == "3월.xlsx" and r["freed"] == 4 and (folder / "3월.xlsx").exists()
    after = set(load_json(b / "_내부" / "고객A" / "_state" / "dup.json", []))
    assert len(before - after) == 4 and len(after) == 1                          # 같은가게(앞 파일 몫)는 그대로
    assert (b / "_내부" / "_archive" / "고객A" / "3월.xlsx").exists()              # 앞 원본은 건드리지 않는다
    assert [x["period"] for x in a.list_uploads(ctx)] == ["2026-04"]


def test_held_client_does_not_drop_top_level_files_and_path_is_shown_once(tmp_path):
    from kafa.screen.server import run_prepare
    b = tmp_path / "kafa"
    Paths(b).ensure()
    ctx = Ctx(base=b)
    now = pg.default_period()
    sub = b / "1_받은자료" / "고객A" / "2026"
    sub.mkdir(parents=True)
    (sub / "한해치.xlsx").write_bytes(base64.b64decode(_file(tmp_path, ["2020-01", now])))
    (b / "1_받은자료" / "고객C.xlsx").write_bytes(base64.b64decode(_file(tmp_path, [now])))   # 맨 위 파일 — 이름이 수임처
    r = run_prepare(ctx, auto=False)
    assert r["files"] == 1 and not r.get("held")                                  # 고객A 만 빠지고 고객C 는 처리
    assert [f["file"] for f in r["failures"]] == ["고객A/2026/한해치.xlsx"]


def test_undo_keeps_rows_the_reviewer_left_out(tmp_path):
    """전표 검토에서 '올리지 않음'으로 뺀 건은 되돌린 뒤 다시 처리해도 빠진다."""
    from kafa.desk import finish, prepare
    from tests.test_desk import _done, _set
    b = tmp_path / "kafa"
    Paths(b).ensure()
    ctx = Ctx(base=b)
    now = pg.default_period()
    last = _done(vendor="이번달", bizno="333-33-33336", 일자=f"{now[5:]}-03")
    last[0] = now[:4]
    rows = [_done(vendor=f"가게{i}", bizno=f"222-22-2222{i}", 일자=f"03-0{i + 1}") for i in range(2)]
    todo = _todo(vendor="뺄가게", bizno="444-44-44440", 일자="03-09")
    _xlsx(b / "1_받은자료" / "고객A" / "섞임.xlsx", rows + [todo, last])
    prepare(b)
    _set(b, "뺄가게", **{"올리지 않음": "예"})
    assert finish(b).result.ok
    u = a.list_uploads(ctx)[0]
    r = a.undo_upload(ctx, "고객A", u["period"], u["name"])
    assert r["kept_out"] == 1
    sp = a.auto_split_waiting(ctx)["split"][0]
    assert [k["month"] for k in sp["kept"]] == [now]                             # 3월은 신고 지난 달로 빠지고(뺄가게 포함)


def test_finish_makes_only_the_chosen_month_and_leaves_the_other_month(tmp_path):
    """처리할 달을 고르면 업로드본은 그 달 파일만 — 다른 달 파일은 받은자료에, 그 달 전표 검토 건은 그대로
    (2026-12-21 사용자: 처리할 달을 11월로 놓았는데 10월 건이 섞였다)."""
    from kafa.desk import find_sheet, read_sheet
    from kafa.screen.server import run_finish, run_prepare
    b = tmp_path / "kafa"
    Paths(b).ensure()
    ctx = Ctx(base=b)
    now = pg.default_period()
    y, m = int(now[:4]), int(now[5:])
    prev = f"{y - (m == 1)}-{(m - 2) % 12 + 1:02d}"
    folder = _drop_in(b, tmp_path, [prev, prev], name="앞달.xlsx")
    _drop_in(b, tmp_path, [now, now, now], name="이번달.xlsx")
    r = run_prepare(ctx, auto=False)
    assert r["files"] == 2 and not r["failures"]
    assert {m["month"] for m in r["by_month"]} == {prev, now}                     # 처리 결과도 달마다(세 번째 써 보기)
    months = {str(x["date"])[:7] for x in read_sheet(find_sheet(Paths(b)))}
    assert months == {prev, now}
    with pytest.raises(a.ActionError) as e:
        run_finish(ctx, period="2099-01")
    assert "받은 자료가 없습니다" in str(e.value) and "다른 달 파일 2개" in str(e.value)
    out = run_finish(ctx, period=now)
    assert out["ok"] and [o["period"] for o in out["outcomes"]] == [now] and out["other_months"] == 1
    assert (folder / "앞달.xlsx").exists() and not (folder / "이번달.xlsx").exists()
    left = read_sheet(find_sheet(Paths(b)))
    assert left and {str(x["date"])[:7] for x in left} == {prev}                    # 앞 달 건은 전표 검토에 그대로


def test_finish_takes_a_late_file_of_an_uploaded_month_where_the_screen_shows_it(tmp_path):
    """이미 '위하고 올림' 표시한 달에 늦게 온 건 — 화면(작업 화면 · 진행표)은 이번 차례 달에 보이니 그 달 업로드본 만들기에 들어간다
    (검토 후속 — 화면엔 보이는데 '그 달 받은 자료가 없습니다'로 만들 수 없었다)."""
    from kafa.screen.server import run_finish
    b = tmp_path / "kafa"
    Paths(b).ensure()
    ctx = Ctx(base=b)
    now = pg.default_period()
    y, m = int(now[:4]), int(now[5:])
    prev = f"{y - (m == 1)}-{(m - 2) % 12 + 1:02d}"
    pg.set_mark(b / "_내부", prev, "고객A", True)
    folder = _drop_in(b, tmp_path, [prev, prev], name="늦게온.xlsx")
    mine, other = a.period_files(ctx, ["고객A"], now)
    assert mine == ["고객A/늦게온.xlsx"] and not other
    assert a.period_files(ctx, ["고객A"], prev)[0] == ["고객A/늦게온.xlsx"]          # 원래 달로 골라도 된다
    from kafa.screen.server import run_prepare
    got = run_prepare(ctx, client="고객A", auto=False)
    # 처리하면 그 달의 '끝' 표시가 풀리고(새 건이 들어왔다) 건은 제 달에 — 업로드본도 그 달로 고른다(여섯 번째 써 보기 높음)
    assert got["unmarked"] == [{"client": "고객A", "period": prev, "rows": 2}]
    assert a.period_files(ctx, ["고객A"], now)[0] == []
    out = run_finish(ctx, client="고객A", period=prev)
    assert out["ok"] and [o["period"] for o in out["outcomes"]] == [prev] and not (folder / "늦게온.xlsx").exists()


def test_prepare_keeps_review_rows_of_a_file_it_cannot_read(tmp_path):
    """받은 파일을 읽지 못하면 그 파일의 앞 전표 검토 건(고친 칸까지)을 그대로 두고, 까닭은 쉬운 말로
    (세 번째 써 보기: 읽지 못한 처리가 '끝남'으로 나오고 고쳐 둔 6건이 사라졌다)."""
    from kafa.desk import find_sheet, read_sheet
    from kafa.screen.server import run_prepare
    b = tmp_path / "kafa"
    Paths(b).ensure()
    ctx = Ctx(base=b)
    now = pg.default_period()
    folder = _drop_in(b, tmp_path, [now, now, now], name="이번달.xlsx")
    _drop_in(b, tmp_path, [now, now, now], name="이번달_겹침.xlsx")                   # 같은 거래 — 앞 파일이 막아 한 번만 들어간다
    first = run_prepare(ctx, client="고객A", auto=False)
    n = first["rows"]
    assert n == 3 and not first["failures"]
    (folder / "이번달.xlsx").write_bytes(b"not an excel file")
    again = run_prepare(ctx, client="고객A", auto=False)
    assert again["failures"] and "엑셀 파일이 아니거나 깨졌습니다" in again["failures"][0]["why"]
    # 이제 그 파일만 붙잡는다 — 그 파일의 앞 건은 그대로(열쇠 그대로), 다른 파일에 새로 들어온 같은 거래는 뺀다(다섯 번째 써 보기 · 검토 후속)
    assert again["held_clients"] == ["고객A"] and again["held_rows"] == n and again["dup_of_held"] == n and again["rows"] == n
    rows = read_sheet(find_sheet(Paths(b)))
    assert len(rows) == n and {r["file"] for r in rows} == {"고객A/이번달.xlsx"}         # 두 번 들어오지 않는다(검토 후속)
    from kafa.screen import actions as a
    files = {f["name"]: f for f in a.waiting_files(ctx, "고객A")}
    # 겹친 건을 뺀 파일은 아직 '처리 전'(그 건을 검토하지 않았다 — 반박 검토), 읽지 못한 파일은 '처리 전'으로 세지 않는다
    assert not files["이번달_겹침.xlsx"]["processed"] and files["이번달.xlsx"]["failed"]
    from kafa.assistant_tasks import _fresh_count
    assert _fresh_count(ctx, "고객A") == 1


def test_unreadable_file_keeps_its_rows_and_edits_until_replaced_with_the_same_name(tmp_path):
    """읽지 못한 파일의 건(고친 칸까지)은 그 열쇠 그대로 남고, 같은 이름으로 다시 받아 덮어 넣으면 고친 칸이 이어진다.
    같은 거래가 겹친 다른 파일 · 한 파일 안의 똑같은 두 거래도 빠지거나 두 번 들어오지 않는다(다섯 번째 검토 후속)."""
    from kafa.desk import find_sheet, read_sheet
    from kafa.screen.server import run_prepare
    import openpyxl
    b = tmp_path / "kafa"
    Paths(b).ensure()
    ctx = Ctx(base=b)
    now = pg.default_period()
    folder = _drop_in(b, tmp_path, [now, now, now], name="이번달.xlsx")
    _drop_in(b, tmp_path, [now, now, now], name="이번달_겹침.xlsx")
    run_prepare(ctx, client="고객A", auto=False)
    sheet = find_sheet(Paths(b))
    wb = openpyxl.load_workbook(sheet)
    ws = wb.active
    head = [c.value for c in ws[1]]
    memo_col = head.index("메모") + 1
    ws.cell(row=2, column=memo_col, value="확인함")
    wb.save(sheet)
    good = (folder / "이번달.xlsx").read_bytes()
    (folder / "이번달.xlsx").write_bytes(b"not an excel file")
    run_prepare(ctx, client="고객A", auto=False)
    rows = read_sheet(find_sheet(Paths(b)))
    assert len(rows) == 3 and sum(1 for r in rows if r["memo"] == "확인함") == 1
    assert {r["file"] for r in rows} == {"고객A/이번달.xlsx"}
    (folder / "이번달.xlsx").write_bytes(good)                       # 같은 이름으로 다시 받아 덮어 넣음
    from kafa.screen import actions as a
    assert not a.failed_files(Paths(b))                              # 바뀐 파일은 더는 '읽지 못함'이 아니다
    run_prepare(ctx, client="고객A", auto=False)
    rows = read_sheet(find_sheet(Paths(b)))
    assert len(rows) == 3 and sum(1 for r in rows if r["memo"] == "확인함") == 1
    assert {r["file"] for r in rows} == {"고객A/이번달.xlsx"}


def test_finish_refuses_while_a_file_is_unreadable_or_changed(tmp_path):
    """읽지 못한 파일 · 처리한 뒤 바뀐 파일이 있는 수임처는 업로드본을 만들지 않는다 — 그 파일 건이 검토 없이 올라가지 않게(반박 검토)."""
    from kafa.screen.server import run_finish, run_prepare
    from kafa.screen import actions as a
    import base64
    b = tmp_path / "kafa"
    Paths(b).ensure()
    ctx = Ctx(base=b)
    now = pg.default_period()
    folder = _drop_in(b, tmp_path, [now, now, now], name="이번달.xlsx")
    good = (folder / "이번달.xlsx").read_bytes()
    run_prepare(ctx, client="고객A", auto=False)
    (folder / "이번달.xlsx").write_bytes(b"not an excel file")
    run_prepare(ctx, client="고객A", auto=False)
    with pytest.raises(a.ActionError, match="읽지 못한 파일"):
        run_finish(ctx, client="고객A")
    out = a.save_upload(ctx, "고객A", "이번달.xlsx", base64.b64encode(good).decode())   # 같은 이름으로 다시 넣으면 덮어 넣는다
    assert out["ok"] and out.get("replaced") and out["file"] == "이번달.xlsx"
    with pytest.raises(a.ActionError, match="처리하기를 먼저"):
        run_finish(ctx, client="고객A")
    run_prepare(ctx, client="고객A", auto=False)
    assert run_finish(ctx, client="고객A")["ok"]


def test_repaired_file_does_not_duplicate_edited_rows_of_the_overlapping_file(tmp_path):
    """깨진 채 처음 넣은 파일을 고쳐 넣으면, 그동안 겹친 다른 파일 건에 고친 칸은 그 거래로 옮겨 한 번만 보인다(반박 검토)."""
    from kafa.desk import find_sheet, read_sheet
    from kafa.screen.server import run_prepare
    import openpyxl
    b = tmp_path / "kafa"
    Paths(b).ensure()
    ctx = Ctx(base=b)
    now = pg.default_period()
    folder = _drop_in(b, tmp_path, [now, now, now], name="이번달.xlsx")
    good = (folder / "이번달.xlsx").read_bytes()
    (folder / "이번달.xlsx").write_bytes(b"not an excel file")
    _drop_in(b, tmp_path, [now, now, now], name="이번달_겹침.xlsx")
    run_prepare(ctx, client="고객A", auto=False)
    sheet = find_sheet(Paths(b))
    wb = openpyxl.load_workbook(sheet)
    ws = wb.active
    head = [c.value for c in ws[1]]
    ws.cell(row=2, column=head.index("메모") + 1, value="확인함")
    wb.save(sheet)
    (folder / "이번달.xlsx").write_bytes(good)
    run_prepare(ctx, client="고객A", auto=False)
    rows = read_sheet(find_sheet(Paths(b)))
    assert len(rows) == 3 and sum(1 for r in rows if r["memo"] == "확인함") == 1


def test_finish_refuses_unprocessed_files_and_excluded_twin_is_not_uploaded(tmp_path):
    """처리하기 전 파일이 있으면 업로드본을 만들지 않고, '올리지 않음'으로 고른 거래는 다른 파일의 같은 거래도 함께 빠진다(반박 검토)."""
    from kafa.desk import find_sheet
    from kafa.screen.server import run_finish, run_prepare
    from kafa.screen import actions as a
    import openpyxl
    import xlrd
    b = tmp_path / "kafa"
    Paths(b).ensure()
    ctx = Ctx(base=b)
    now = pg.default_period()
    _drop_in(b, tmp_path, [now, now, now], name="이번달.xlsx")
    run_prepare(ctx, client="고객A", auto=False)
    sheet = find_sheet(Paths(b))
    wb = openpyxl.load_workbook(sheet)
    ws = wb.active
    head = [c.value for c in ws[1]]
    ws.cell(row=2, column=head.index("올리지 않음") + 1, value="예")
    wb.save(sheet)
    _drop_in(b, tmp_path, [now, now, now], name="이번달_겹침.xlsx")
    with pytest.raises(a.ActionError, match="처리하기를 먼저"):
        run_finish(ctx, client="고객A")
    run_prepare(ctx, client="고객A", auto=False)
    out = run_finish(ctx, client="고객A")
    assert out["ok"]
    written = sum(o["written"] for o in out["outcomes"])
    assert written == 2                                              # 고른 1건은 어느 파일 몫으로도 올라가지 않는다


def test_deleting_the_broken_file_moves_its_edits_to_the_same_transaction_in_another_file(tmp_path):
    """읽지 못한 파일을 지워도 그 건에 고른 '올리지 않음'은 다른 파일에 든 같은 거래로 이어진다 — 지운 뒤 검토 없이 올라가지 않게(반박 검토)."""
    from kafa.desk import find_sheet, read_sheet
    from kafa.screen.server import run_finish, run_prepare
    import openpyxl
    b = tmp_path / "kafa"
    Paths(b).ensure()
    ctx = Ctx(base=b)
    now = pg.default_period()
    folder = _drop_in(b, tmp_path, [now, now, now], name="이번달.xlsx")
    run_prepare(ctx, client="고객A", auto=False)
    sheet = find_sheet(Paths(b))
    wb = openpyxl.load_workbook(sheet)
    ws = wb.active
    head = [c.value for c in ws[1]]
    ws.cell(row=2, column=head.index("올리지 않음") + 1, value="예")
    wb.save(sheet)
    (folder / "이번달.xlsx").write_bytes(b"not an excel file")
    _drop_in(b, tmp_path, [now, now, now], name="이번달_겹침.xlsx")
    run_prepare(ctx, client="고객A", auto=False)
    (folder / "이번달.xlsx").unlink()                                   # 탐색기에서 지움
    run_prepare(ctx, client="고객A", auto=False)
    rows = read_sheet(find_sheet(Paths(b)))
    assert len(rows) == 3 and sum(1 for r in rows if r["exclude"]) == 1
    out = run_finish(ctx, client="고객A")
    assert out["ok"] and sum(o["written"] for o in out["outcomes"]) == 2


def test_hidden_overlap_file_blocks_finish_until_processed_again(tmp_path):
    """읽지 못한 파일의 옛 건과 겹쳐 뺀 건이 있는 파일은 '처리 전' — 깨진 파일을 지운 뒤 처리하기 없이 업로드본을 만들지 않는다.
    거래열쇠로 고친 칸이 이어져 '올리지 않음'은 올라가지 않는다(반박 검토)."""
    from kafa.screen.server import run_finish, run_prepare
    from kafa.screen import actions as a
    from kafa.desk import find_sheet
    import openpyxl
    b = tmp_path / "kafa"
    Paths(b).ensure()
    ctx = Ctx(base=b)
    now = pg.default_period()
    folder = _drop_in(b, tmp_path, [now, now, now], name="이번달.xlsx")
    run_prepare(ctx, client="고객A", auto=False)
    sheet = find_sheet(Paths(b))
    wb = openpyxl.load_workbook(sheet)
    ws = wb.active
    head = [c.value for c in ws[1]]
    assert "거래열쇠" in head
    ws.cell(row=2, column=head.index("올리지 않음") + 1, value="예")
    wb.save(sheet)
    (folder / "이번달.xlsx").write_bytes(b"not an excel file")
    _drop_in(b, tmp_path, [now, now, now, now], name="이번달_겹침.xlsx")
    run_prepare(ctx, client="고객A", auto=False)
    files = {f["name"]: f for f in a.waiting_files(ctx, "고객A")}
    assert not files["이번달_겹침.xlsx"]["processed"]
    (folder / "이번달.xlsx").unlink()
    with pytest.raises(a.ActionError, match="처리하기를 먼저"):
        run_finish(ctx, client="고객A")
    run_prepare(ctx, client="고객A", auto=False)
    out = run_finish(ctx, client="고객A")
    assert out["ok"] and sum(o["written"] for o in out["outcomes"]) == 3
