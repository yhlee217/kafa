"""전체 시스템 열 번째 써 보기 — 높음 고침(2026-12-27). 합성 값만."""
import base64
import io

import openpyxl
import pytest

from kafa.desk import Paths
from kafa.screen import actions as a
from kafa.screen.server import Ctx, run_finish, run_prepare, save_changes, sheet_state

_COLS = ["연도", "일자", "Code", "거래처", "구분", "품명", "공급가액", "세액", "비과세",
         "합계", "국세청", "업태", "종목", "유형", "차변계정", "대변계정", "관리",
         "전표상태", "사업자등록번호"]


def _todo(vendor, bizno, 일자, 합계):
    return ["2026", 일자, "A", vendor, "법인", "", 합계 - 합계 // 11, 합계 // 11, 0, 합계,
            "공제", "제조", "인쇄", "카과", "", "", "", "미추천", bizno]


def _xlsx(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(_COLS)
    for r in rows:
        ws.append(r)
    wb.save(path)


def _b64(rows):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(_COLS)
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return base64.b64encode(buf.getvalue()).decode()


def _ctx(tmp_path):
    base = tmp_path / "kafa"
    Paths(base).ensure()
    return Ctx(base=base), base


@pytest.fixture
def nov(monkeypatch):
    from kafa import progress as pg
    monkeypatch.setattr(pg, "default_period", lambda today=None: "2026-11")


OLD = [_todo("가상문구", "222-22-22227", "11-02", 22000), _todo("가상인쇄", "333-33-33336", "11-03", 11000)]
NEW = [_todo("가상주유소", "444-44-44445", "11-10", 55000), _todo("가상약국", "555-55-55554", "11-12", 5500)]


# ── ① 일부만 겹친 파일 — 새 거래 수 · 이름을 알려 준다 ──

def test_partly_overlapping_file_tells_how_many_new_trades(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    assert a.save_upload(ctx, "가상상사", "11월_1차.xlsx", _b64(OLD), period="2026-11")["ok"]
    r = a.save_upload(ctx, "가상상사", "11월_2차.xlsx", _b64(OLD + NEW), period="2026-11")
    assert not r["ok"] and r["duplicate"]["rows"] == 4
    assert r["duplicate"]["new"] == 2
    assert r["duplicate"]["new_names"] == ["가상주유소", "가상약국"]
    # 모두 겹치면 새 거래는 0
    r = a.save_upload(ctx, "가상상사", "11월_다시.xlsx", _b64(OLD), period="2026-11")
    assert r["duplicate"]["new"] == 0 and r["duplicate"]["new_names"] == []
    # 넣으면(새 거래만 들어간다는 말 그대로) 겹친 건은 한 번만
    assert a.save_upload(ctx, "가상상사", "11월_2차.xlsx", _b64(OLD + NEW), period="2026-11", force=True)["ok"]
    run_prepare(ctx)
    assert sorted(r["vendor"] for r in sheet_state(ctx)["rows"]) == ["가상문구", "가상약국", "가상인쇄", "가상주유소"]


def test_new_names_are_short_and_capped(tmp_path, nov):
    ctx, _ = _ctx(tmp_path)
    many = [_todo(f"가상가게{i}호점아주긴이름입니다", f"{i}{i}{i}-11-11111", f"11-{10 + i:02d}", 1100 * (i + 1)) for i in range(7)]
    assert a.save_upload(ctx, "가상상사", "a.xlsx", _b64(OLD), period="2026-11")["ok"]
    r = a.save_upload(ctx, "가상상사", "b.xlsx", _b64(OLD + many), period="2026-11")
    names = r["duplicate"]["new_names"]
    assert r["duplicate"]["new"] == 7 and len(names) == 6 and names[-1] == "외 2곳"
    assert all(len(n) <= 12 for n in names)


# ── ② 비운 계정은 저장되고 업로드본에 계정 없이(담당자비움) ──

def test_emptied_account_goes_out_blank_not_the_old_pick(tmp_path, nov):
    from kafa.config_loader import desk_marks
    ctx, base = _ctx(tmp_path)
    _xlsx(base / "1_받은자료" / "가상상사" / "11월.xlsx", OLD)
    run_prepare(ctx)
    rows = {r["vendor"]: r for r in sheet_state(ctx)["rows"]}
    save_changes(ctx, [{"file": r["file"], "row": r["row"], "chosen": "소모품비"} for r in rows.values()])
    one = rows["가상문구"]
    assert save_changes(ctx, [{"file": one["file"], "row": one["row"], "chosen": ""}])["ok"]
    assert {r["vendor"]: r["chosen"] for r in sheet_state(ctx)["rows"]}["가상문구"] == ""
    res = run_finish(ctx, client="가상상사", reviewed=[r["key"] for r in rows.values()], period="2026-11")
    assert res["ok"], res
    xls = next((a._paths(ctx).uploads / "가상상사" / "2026-11").glob("*.xls"))
    import xlrd
    ws = xlrd.open_workbook(str(xls)).sheet_by_index(0)
    head = [str(ws.cell_value(0, c)).strip() for c in range(ws.ncols)]
    vi = head.index("거래처(가맹점명)" if "거래처(가맹점명)" in head else "거래처")
    up = {str(ws.cell_value(r, vi)): dict(zip(head, ws.row_values(r))) for r in range(1, ws.nrows)}
    assert str(up["가상문구"]["차변계정코드"]).strip() == ""            # 예전 계정(830)이 나가지 않는다
    assert str(up["가상인쇄"]["차변계정코드"]).strip() not in ("", "0")
    assert desk_marks()[1] == "담당자비움"


# ── ③ 합쳤다가 되살리면 옮긴 업로드본을 돌려보낸다 ──

def _build(ctx, base, client, fname, rows):
    _xlsx(base / "1_받은자료" / client / fname, rows)
    run_prepare(ctx)
    got = [r for r in sheet_state(ctx)["rows"] if r["client"] == client]
    save_changes(ctx, [{"file": r["file"], "row": r["row"], "chosen": "소모품비"} for r in got])
    res = run_finish(ctx, client=client, reviewed=[r["key"] for r in got], period="2026-11")
    assert res["ok"], res


def _ups(ctx, display):
    return {u["name"]: u for u in a.list_uploads(ctx) if u["display"] == display and u["period"] == "2026-11"}


def _group(ctx):
    return next(x for x in a.trash_list(ctx)["items"] if x["sub"] == "수임처묶음")


def test_restore_after_merge_sends_moved_uploads_back(tmp_path, nov):
    from kafa import progress as pg
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상물산", {}, new=True)
    a.client_save(ctx, "가상인쇄소", {}, new=True)
    _build(ctx, base, "가상물산", "11월.xlsx", OLD)
    _build(ctx, base, "가상인쇄소", "11월.xlsx", NEW)
    mine = next(iter(_ups(ctx, "가상물산")))
    internal = a._paths(ctx).internal
    pg.save_file_marks(internal, "가상물산", {f"2026-11/{mine}": "2099-01-01 00:00:00"})   # 올렸음 표시도 따라가야 한다
    r = a.merge_clients(ctx, "가상물산", "가상인쇄소", same_ok=True)
    assert r["upload_files"] == 1 and mine in _ups(ctx, "가상인쇄소")
    back = a.trash_restore(ctx, _group(ctx)["id"])
    assert back["ok"]
    assert mine not in _ups(ctx, "가상인쇄소")
    assert mine in _ups(ctx, "가상물산") and _ups(ctx, "가상물산")[mine]["marked"]
    assert "업로드본 1개" in back["parts"]
    assert "업로드본" not in back.get("note", "")                          # '업로드본은 그대로 둡니다'라 하지 않는다
    assert _board(ctx)["가상인쇄소"]["uploads"] == 1


def test_restore_marks_uploads_it_could_not_send_back(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상물산", {}, new=True)
    a.client_save(ctx, "가상인쇄소", {}, new=True)
    _build(ctx, base, "가상물산", "11월.xlsx", OLD)
    mine = next(iter(_ups(ctx, "가상물산")))
    a.merge_clients(ctx, "가상물산", "가상인쇄소", same_ok=True)
    blocker = a._paths(ctx).uploads / "가상물산" / "2026-11" / mine        # 같은 이름이 이미 있다 — 돌려보낼 수 없다
    blocker.parent.mkdir(parents=True, exist_ok=True)
    blocker.write_bytes(b"x")
    back = a.trash_restore(ctx, _group(ctx)["id"])
    assert back["ok"]
    left = _ups(ctx, "가상인쇄소")[mine]
    assert left["foreign"] == "가상물산"
    assert "가상물산에서 합쳐 옴 — 올리지 마세요" in back["note"]
    c = _board(ctx)["가상인쇄소"]
    assert c["uploads"] == 0 and "합쳐 온 업로드본 1개 — 올리지 마세요" in c["foreign_uploads"]


def test_older_merge_without_record_marks_files_by_name(tmp_path, nov):
    import yaml
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상물산", {}, new=True)
    a.client_save(ctx, "가상인쇄소", {}, new=True)
    _build(ctx, base, "가상물산", "11월.xlsx", OLD)
    mine = next(iter(_ups(ctx, "가상물산")))
    assert mine.startswith("가상물산_")
    a.merge_clients(ctx, "가상물산", "가상인쇄소", same_ok=True)
    rec_path = next(a._paths(ctx).internal.rglob(a.GROUP_RECORD))
    rec = yaml.safe_load(rec_path.read_text(encoding="utf-8"))
    rec.pop("uploads_moved", None)                                        # 이 고침 전에 합친 기록
    rec_path.write_text(yaml.safe_dump(rec, allow_unicode=True), encoding="utf-8")
    a.trash_restore(ctx, _group(ctx)["id"])
    assert _ups(ctx, "가상인쇄소")[mine]["foreign"] == "가상물산"          # 옮기지는 않고 표시만


def _board(ctx):
    return {c["client"]: c for c in a.progress(ctx, "2026-11")["clients"]}


def test_merge_record_lists_upload_files(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상물산", {}, new=True)
    a.client_save(ctx, "가상인쇄소", {}, new=True)
    _build(ctx, base, "가상물산", "11월.xlsx", OLD)
    r = a.merge_clients(ctx, "가상물산", "가상인쇄소", same_ok=True)
    assert r["undo"] and "cards" in r
    import yaml
    rec = yaml.safe_load(next(a._paths(ctx).internal.rglob(a.GROUP_RECORD)).read_text(encoding="utf-8"))
    assert any(m["from"].endswith("_upload.xls") for m in rec["uploads_moved"])
