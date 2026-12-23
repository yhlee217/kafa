"""수임처 여러 곳 한꺼번에 삭제 · 가져오기 되돌리기(위하고 · 조사표). 합성 값만."""
import base64
import json

import openpyxl
import pytest

from kafa import client_info as ci
from kafa.desk import Paths
from kafa.screen import actions as a
from kafa.screen import wehago_clients as wc
from kafa.screen.server import Ctx


def _ctx(tmp_path):
    base = tmp_path / "kafa"
    Paths(base).ensure()
    return Ctx(base=base), base


def _names(ctx):
    return {c["name"] for c in a.clients_overview(ctx)}


def test_remove_many_clients_and_report_the_ones_it_could_not(tmp_path):
    ctx, base = _ctx(tmp_path)
    for n in ("가상가", "가상나", "가상다"):
        a.client_save(ctx, n, {}, new=True)
    ci.save("가상가", {"bizno": "2222222227"})
    r = a.remove_clients(ctx, ["가상가", "가상나", "없는곳"])
    assert r["removed"] == ["가상가", "가상나"] and len(r["failed"]) == 1
    assert _names(ctx) == {"가상다"} and "가상가" not in ci.load_all()
    with pytest.raises(a.ActionError):
        a.remove_clients(ctx, ["없는곳"])


def test_undo_wehago_import_removes_added_clients_and_restores_info(tmp_path):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {"client_type": "individual"}, new=True)
    ci.save("가상상사", {"tel": "02-111-1111"})
    data = {"source": wc.SOURCE, "version": 1, "expected": 2, "records": [
        {"item": "가상상사", "labels": {"사업자등록번호": "2222222227", "전화번호": "02-999-9999"}},
        {"item": "새가게", "labels": {"사업자등록번호": "3333333336", "회사구분": "법인"}}]}
    b64 = base64.b64encode(json.dumps(data, ensure_ascii=False).encode()).decode()
    a.wehago_clients_import(ctx, "w.json", b64)
    assert _names(ctx) == {"가상상사", "새가게"} and ci.get("가상상사")["tel"] == "02-999-9999"
    assert a.import_undo_state()["added"] == 1
    r = a.import_undo(ctx)
    assert r["removed"] == 1 and r["kind"] == "위하고"
    assert _names(ctx) == {"가상상사"} and ci.get("가상상사") == {"tel": "02-111-1111"}
    assert a.import_undo_state() is None
    with pytest.raises(a.ActionError):
        a.import_undo(ctx)


def test_undo_survey_import(tmp_path):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "있던곳", {"client_type": "corporate"}, new=True)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["수임처 이름", "개인/법인", "직원 있나요?", "업종(선택)", "비고(선택)"])
    ws.append(["있던곳", "개인", "없음", "", ""])
    ws.append(["새곳", "법인", "있음", "", ""])
    p = tmp_path / "s.xlsx"
    wb.save(p)
    a.import_survey(ctx, "s.xlsx", base64.b64encode(p.read_bytes()).decode())
    kinds = {c["name"]: c["kind"] for c in a.clients_overview(ctx)}
    assert kinds == {"있던곳": "개인", "새곳": "법인"}
    a.import_undo(ctx)
    kinds = {c["name"]: c["kind"] for c in a.clients_overview(ctx)}
    assert kinds == {"있던곳": "법인"}


def _prepared(tmp_path):
    """가짜 자료로 처리하기까지 — 전표 검토 · 처리 중간 파일이 생긴다."""
    import runpy
    from pathlib import Path
    from kafa.desk import prepare
    base = tmp_path / "kafa"
    runpy.run_path(str(Path(__file__).resolve().parents[1] / "tools" / "make_demo.py"))["make_demo"](base)
    prepare(base)
    return Ctx(base=base), base


def test_remove_client_clears_what_it_left_behind(tmp_path):
    import json as _json
    from kafa.desk import find_sheet, read_sheet, Paths as _P
    from kafa.progress import load_marks, set_mark
    ctx, base = _prepared(tmp_path)
    p = _P(base)
    name = "가나상사"
    assert any(r["client"] == name for r in read_sheet(find_sheet(p)))
    (p.uploads / name / "2026-11").mkdir(parents=True, exist_ok=True)
    (p.uploads / name / "2026-11" / "a_upload.xls").write_bytes(b"x")
    set_mark(p.internal, "2026-11", name, True)
    (p.internal / "client_answers.json").write_text(_json.dumps({"answers": [{"client": name, "date": "2026-11-01", "amount": 1, "site": "x", "file": "답.xlsx"}]}, ensure_ascii=False), encoding="utf-8")
    r = a.remove_client(ctx, name)
    assert not any(row["client"] == name for row in read_sheet(find_sheet(p)))        # 전표 검토 건도 뺐다
    assert not (p.uploads / name).exists() and not (p.internal / name).exists()
    assert name not in str(load_marks(p.internal))
    assert _json.loads((p.internal / "client_answers.json").read_text(encoding="utf-8"))["answers"] == []
    assert any(x.startswith("전표 검토") for x in r["removed"]) and "업로드본" in r["removed"]
    assert name not in _names(ctx)


def test_imports_do_not_bring_back_a_removed_client(tmp_path):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "지운곳", {}, new=True)
    a.remove_client(ctx, "지운곳")
    data = {"source": wc.SOURCE, "version": 2, "expected": 2, "records": [
        {"name": "지운곳", "data": {"no_biz": "2222222227"}}, {"name": "새곳", "data": {"no_biz": "3333333336"}}]}
    b64 = base64.b64encode(json.dumps(data, ensure_ascii=False).encode()).decode()
    prev = a.wehago_clients_preview(ctx, "w.json", b64)
    assert prev["removed"] == ["지운곳"] and [x["name"] for x in prev["new"]] == ["새곳"]
    a.wehago_clients_import(ctx, "w.json", b64)
    assert _names(ctx) == {"새곳"}
    a.client_save(ctx, "지운곳", {}, new=True)                    # '새 수임처'로는 다시 만들 수 있다
    assert "지운곳" in _names(ctx)


def test_removed_client_is_scrubbed_from_the_import_undo(tmp_path):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "있던곳", {}, new=True)
    ci.save("있던곳", {"ceo_rrn": "9001011234567"})
    data = {"source": wc.SOURCE, "version": 2, "expected": 1, "records": [{"name": "새곳", "data": {"no_biz": "3333333336"}}]}
    a.wehago_clients_import(ctx, "w.json", base64.b64encode(json.dumps(data, ensure_ascii=False).encode()).decode())
    a.remove_client(ctx, "있던곳")
    a.import_undo(ctx)
    assert "있던곳" not in _names(ctx) and "있던곳" not in ci.load_all()


def test_removing_a_waiting_file_drops_its_sheet_rows(tmp_path):
    from kafa.desk import find_sheet, read_sheet, Paths as _P
    ctx, base = _prepared(tmp_path)
    p = _P(base)
    rows = read_sheet(find_sheet(p))
    f = rows[0]["file"]
    client, fname = f.split("/", 1)
    n = sum(1 for r in rows if r["file"] == f)
    r = a.remove_waiting(ctx, client, fname)
    assert r["sheet_rows"] == n and not any(x["file"] == f for x in read_sheet(find_sheet(p)))


def test_discard_sheet_also_trashes_other_saved_copies(tmp_path):
    from kafa.desk import find_sheet, Paths as _P
    ctx, base = _prepared(tmp_path)
    p = _P(base)
    import shutil as _sh
    _sh.copy(p.sheet, p.sheet.with_suffix(".xls"))
    a.discard_sheet(ctx)
    assert find_sheet(p) is None


def test_restored_client_files_are_unprocessed_again(tmp_path):
    """수임처를 지우면 그 수임처 파일의 처리 기록도 빠진다 — 휴지통에서 되살리면 '처리 전'으로 보여 [처리하기]가 나온다(세 번째 써 보기 높음)."""
    import json as _json
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상가", {}, new=True)
    folder = base / "1_받은자료" / "가상가"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "11월.xlsx").write_bytes(b"x")
    a.record_processed(Paths(base), [folder / "11월.xlsx"])
    assert "가상가/11월.xlsx" in a.processed_files(Paths(base))
    a.remove_clients(ctx, ["가상가"])
    assert "가상가/11월.xlsx" not in _json.loads((Paths(base).internal / a.PROCESSED_FILE).read_text(encoding="utf-8") or "{}")
