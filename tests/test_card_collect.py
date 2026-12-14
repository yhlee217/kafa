"""위하고 신용카드 매입 자동 받기 — 한 해 치에서 고른 달 · 새 건만 받은자료에(합성 값만)."""
import json

import pytest

import openpyxl

from kafa.desk import Paths
from kafa.io_wehago import month_split
from kafa.io_wehago.reader import read_download_xlsx
from kafa.io_wehago.schema import INPUT_COLUMNS
from kafa.screen import actions as a
from kafa.screen.server import Ctx


def _row(day, vendor, total, status="미추천"):
    return ["2026", day, "A", vendor, "법인", "", total - total // 11, total // 11, 0, total, "공제", "도매", "문구",
            "카과", "", "미지급비용", "", status, "222-22-22227"]


YEAR = [_row("10-30", "가상문구", 11000), _row("11-02", "가상문구", 22000), _row("11-02", "가상문구", 22000),
        _row("11-15", "나상사", 33000), _row("11-20", "다상점", 44000, status="중복전표"), _row("12-01", "가상문구", 55000)]


def _year_file(path, rows=YEAR):
    wb = openpyxl.Workbook()
    wb.active.append(list(INPUT_COLUMNS))
    for r in rows:
        wb.active.append(r)
    wb.save(path)
    return path


def test_pick_and_write_keep_the_download_shape(tmp_path):
    rows = read_download_xlsx(_year_file(tmp_path / "y.xlsx"))
    assert month_split.months_in(rows) == ["2026-10", "2026-11", "2026-12"]
    out, new, dup = month_split.pick(rows, "2026-11")
    assert len(out) == 3 and new == 3 and dup == 0                 # 위하고 '중복전표'는 넣지 않는다
    back = read_download_xlsx(month_split.write(out, tmp_path / "m.xlsx"))
    assert [(r.일자, r.거래처, int(r.합계)) for r in back] == [(r.일자, r.거래처, int(r.합계)) for r in out]
    from kafa.dup_guard import file_keys
    again, new, dup = month_split.pick(rows, "2026-11", set(file_keys(back)))
    assert again == [] and new == 0 and dup == 3
    half = read_download_xlsx(month_split.write(out[1:2], tmp_path / "half.xlsx"))     # 같은 건 둘 중 하나만 넣어 둔 경우
    again, new, dup = month_split.pick(rows, "2026-11", waiting_rows=half)
    # 같은 건 묶음은 통째로 넣는다(처리하기가 파일마다 #순번을 새로 매기므로 — 이미 있는 하나는 처리하기가 뺀다)
    assert [(r.일자, r.거래처) for r in again] == [("11-02", "가상문구"), ("11-02", "가상문구"), ("11-15", "나상사")]
    assert new == 2 and dup == 1


def _ctx(tmp_path):
    base = tmp_path / "kafa"
    Paths(base).ensure()
    ctx = Ctx(base=base)
    a.client_save(ctx, "가상상사", {"client_type": "corporate"}, new=True)
    return ctx, base


def test_save_card_month_skips_processed_and_waiting_rows(tmp_path):
    ctx, base = _ctx(tmp_path)
    folder = base / "1_받은자료" / "가상상사"
    folder.mkdir(parents=True, exist_ok=True)
    _year_file(folder / "11월_손으로.xlsx", [_row("11-15", "나상사", 33000)])            # 넣어 둔 처리 전 파일
    from kafa.dup_guard import file_keys
    done = file_keys(read_download_xlsx(_year_file(tmp_path / "done.xlsx", [_row("11-02", "가상문구", 22000)])))
    st = base / "_내부" / "가상상사" / "_state"
    st.mkdir(parents=True)
    (st / "dup.json").write_text(json.dumps(done), encoding="utf-8")                   # 이미 업로드본을 만든 건
    note = a._save_card_month(ctx, "가상상사", _year_file(tmp_path / "y.xlsx"), "2026-11")
    assert note == "신용카드 11월 새 건 1건(이미 있는 2건은 처리하기가 뺌)"
    got = read_download_xlsx(folder / "2026년11월_위하고.xlsx")
    assert [(r.일자, r.거래처) for r in got] == [("11-02", "가상문구"), ("11-02", "가상문구")]
    assert a._save_card_month(ctx, "가상상사", tmp_path / "y.xlsx", "2026-11") == "신용카드 11월 새 건 없음(이미 있는 3건)"
    assert not (folder / "2026년11월_위하고 (2).xlsx").exists()
    with pytest.raises(a.ActionError, match="기수"):
        a._save_card_month(ctx, "가상상사", tmp_path / "y.xlsx", "2025-12")                # 받은 자료에 그 해가 없다


def test_second_identical_charge_survives_processing(tmp_path):
    """같은 날 · 같은 가맹점 · 같은 금액 건이 나중에 하나 더 올라와도 처리하기(중복 막기)를 거쳐 업로드본에 들어간다."""
    from kafa.pipeline.runner import run_pipeline
    ctx, base = _ctx(tmp_path)
    folder = base / "1_받은자료" / "가상상사"
    one = [_row("11-02", "가상문구", 22000)]
    a._save_card_month(ctx, "가상상사", _year_file(tmp_path / "y1.xlsx", one), "2026-11")
    r1 = run_pipeline(base / "1_받은자료", base / "_내부", client_type="corporate")
    assert sum(o.written for o in r1.outcomes) == 1
    for f in folder.glob("*.xlsx"):
        f.unlink()                                                      # 업로드본을 만든 파일은 보관함으로 간 셈
    two = one + [_row("11-02", "가상문구", 22000), _row("11-02", "가상문구", 22000, status="전표확정")]
    note = a._save_card_month(ctx, "가상상사", _year_file(tmp_path / "y2.xlsx", two), "2026-11")
    assert note.startswith("신용카드 11월 새 건 1건")
    r2 = run_pipeline(base / "1_받은자료", base / "_내부", client_type="corporate")
    assert sum(o.written for o in r2.outcomes) == 1 and sum(o.dup for o in r2.outcomes) == 1


def test_reference_rows_alone_do_not_make_new_files(tmp_path):
    ctx, base = _ctx(tmp_path)
    ref = [_row("11-05", "가상문구", 11000, status="전표확정")]
    assert a._save_card_month(ctx, "가상상사", _year_file(tmp_path / "y.xlsx", ref), "2026-11") == "신용카드 11월 새 건 없음"
    assert not list((base / "1_받은자료" / "가상상사").glob("*위하고*"))


def test_collect_start_runs_cards_then_basics(tmp_path, monkeypatch):
    from kafa import collect
    from tests.test_collect import FakeWehago, Session, _fast_cfg, _wait, fake_basics
    monkeypatch.setattr(collect, "_cfg", lambda *_a: _fast_cfg())
    monkeypatch.setattr("kafa.fetch.basics_script.run_basics", fake_basics)

    def fake_card(pg, name, dest, cfg, **_kw):
        return _year_file(dest)
    monkeypatch.setattr("kafa.fetch.card_script.run_card", fake_card)
    base = tmp_path / "kafa"
    Paths(base).ensure()
    ctx = Ctx(base=base)
    a.client_save(ctx, "가상상사", {"client_type": "corporate"}, new=True)
    pg = FakeWehago()
    ctx.collect_session = Session(pg)
    r = a.collect_start(ctx, ["가상상사"], ["cards", "basics"], "2026-11")
    assert r["parts"] == ["cards", "basics"]
    _wait(ctx)
    st = a.collect_state(ctx)["clients"][0]
    assert st["status"] == "받음" and "신용카드 11월 새 건 3건" in st["note"] and st["files"] == 1
    assert (base / "1_받은자료" / "가상상사" / "2026년11월_위하고.xlsx").exists()
    assert len(pg.opened) == 2                                                     # 일마다 수임처를 새로 연다
    import pytest
    with pytest.raises(a.ActionError):
        a.collect_start(ctx, ["가상상사"], ["cards"], "2026-13")


def test_waiting_file_and_new_file_process_together_without_loss(tmp_path):
    """넣어 둔 파일에 같은 건 하나, 위하고에서 둘 — 같이 처리해도 두 건 모두 업로드본에(하나도 빠지지 않고, 두 번 들어가지도 않고)."""
    from kafa.pipeline.runner import run_pipeline
    ctx, base = _ctx(tmp_path)
    folder = base / "1_받은자료" / "가상상사"
    folder.mkdir(parents=True, exist_ok=True)
    b = _row("11-02", "가상문구", 22000)
    _year_file(folder / "11월_손으로.xlsx", [b])
    note = a._save_card_month(ctx, "가상상사", _year_file(tmp_path / "y.xlsx", [b, list(b)]), "2026-11")
    assert note.startswith("신용카드 11월 새 건 1건")
    r = run_pipeline(base / "1_받은자료", base / "_내부", client_type="corporate")
    assert sum(o.written for o in r.outcomes) == 2 and sum(o.dup for o in r.outcomes) == 1
