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
