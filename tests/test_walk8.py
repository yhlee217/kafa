"""전체 시스템 여덟 번째 써 보기 — 높음 · 그와 묶인 중간 고침(2026-12-26). 합성 값만."""
import base64
import json
import os
import time

import openpyxl
import pytest

from kafa.desk import Paths
from kafa.screen import actions as a
from kafa.screen.server import Ctx, run_finish, run_prepare, save_changes, sheet_state

_COLS = ["연도", "일자", "Code", "거래처", "구분", "품명", "공급가액", "세액", "비과세",
         "합계", "국세청", "업태", "종목", "유형", "차변계정", "대변계정", "관리",
         "전표상태", "사업자등록번호"]


def _xlsx(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(_COLS)
    for r in rows:
        ws.append(r)
    wb.save(path)


def _todo(vendor, bizno, 일자, 합계):
    return ["2026", 일자, "A", vendor, "법인", "", 합계 - 합계 // 11, 합계 // 11, 0, 합계,
            "공제", "제조", "인쇄", "카과", "", "", "", "미추천", bizno]


def _ctx(tmp_path):
    base = tmp_path / "kafa"
    Paths(base).ensure()
    return Ctx(base=base), base


@pytest.fixture
def nov(monkeypatch):
    from kafa import progress as pg
    monkeypatch.setattr(pg, "default_period", lambda today=None: "2026-11")


def _upload_rows(path):
    import xlrd
    ws = xlrd.open_workbook(str(path)).sheet_by_index(0)
    head = [str(ws.cell_value(0, c)).strip() for c in range(ws.ncols)]
    return [dict(zip(head, ws.row_values(r))) for r in range(1, ws.nrows)]


def _statement(path, rows):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["가상카드 이용내역"])
    ws.append(["이용일자", "가맹점명", "이용금액", "승인번호"])
    for r in rows:
        ws.append(list(r))
    wb.save(path)
    return base64.b64encode(path.read_bytes()).decode()


# ── 높음 ①: 개인카드 건을 카면으로 고르면 만든 세액은 0 으로(전표 검토 · 업로드본) ──

def test_personal_card_tax_free_type_zeroes_generated_vat(tmp_path, nov):
    ctx, _base = _ctx(tmp_path)
    a.add_client_folder(ctx, "가상인쇄")
    b64 = _statement(tmp_path / "이용내역.xlsx", [("2026.11.03", "가상서점", "16,500", "11112222"),
                                                  ("2026.11.04", "가상편의점", "11,000", "22223333")])
    a.personal_card_add(ctx, "가상인쇄", "이용내역.xlsx", b64)
    run_prepare(ctx)
    rows = {r["vendor"]: r for r in sheet_state(ctx)["rows"]}
    book, shop = rows["가상서점"], rows["가상편의점"]
    assert book["gen_vat"] and book["vat"] == "1500" and book["supply"] == "15000"
    # 카면으로 — 저장한 전표 검토의 세액은 0 · 공급가액은 합계, 알림 말
    res = save_changes(ctx, [{"file": book["file"], "row": book["row"], "type_chosen": "카면", "chosen": "도서인쇄비"},
                             {"file": shop["file"], "row": shop["row"], "chosen": "소모품비"}])
    am = res["amounts"][book["key"]]
    assert am["supply"] == 16500 and am["vat"] == 0 and am["free"]
    assert am["note"] == "개인카드라 세액은 프로그램이 나눈 값입니다 — 카면으로 바꿔 세액을 0으로 했습니다"
    got = {r["vendor"]: r for r in sheet_state(ctx)["rows"]}
    assert got["가상서점"]["vat"] == "0" and got["가상서점"]["supply"] == "16500"
    assert shop["key"] not in res["amounts"]                       # 유형을 바꾸지 않은 건은 그대로
    # 다시 카과로 — 10/110 으로 돌아온다
    back = save_changes(ctx, [{"file": book["file"], "row": book["row"], "type_chosen": "카과"}])["amounts"][book["key"]]
    assert (back["supply"], back["vat"], back["free"]) == (15000, 1500, False) and "카과로" in back["note"]
    save_changes(ctx, [{"file": book["file"], "row": book["row"], "type_chosen": "카면"}])
    # 처리하기를 다시 해도(고친 유형은 살아 있다) 전표 검토의 세액은 0
    run_prepare(ctx)
    again = {r["vendor"]: r for r in sheet_state(ctx)["rows"]}["가상서점"]
    assert again["type_chosen"] == "카면" and again["vat"] == "0"
    # 업로드본 — 카면(58) · 공급가액 16,500 · 세액 0, 카과 건은 그대로 10/110
    res = run_finish(ctx, client="가상인쇄", reviewed=[book["key"], shop["key"]], period="2026-11")
    assert res["ok"], res
    xls = next((a._paths(ctx).uploads / "가상인쇄" / "2026-11").glob("*.xls"))
    up = {r["거래처(가맹점명)"] if "거래처(가맹점명)" in r else r.get("거래처"): r for r in _upload_rows(xls)}
    b, s = up["가상서점"], up["가상편의점"]
    assert int(b["유형"]) == 58 and int(b["공급가액"]) == 16500 and int(b["세액"]) == 0
    assert int(s["유형"]) == 57 and int(s["공급가액"]) == 10000 and int(s["세액"]) == 1000


def test_writer_never_writes_generated_vat_with_tax_free_type():
    """업로드본 쓰기에서도 막는다 — 처리 길이 놓쳐도(서버 쪽 가드)."""
    from decimal import Decimal

    from kafa.io_wehago.writer import to_output_row
    from kafa.rules.models import ClassifiedRow, InputRow
    src = InputRow(연도="2026", 일자="11-03", 거래처="가상서점", 공급가액=Decimal(15000), 세액=Decimal(1500),
                   합계=Decimal(16500), 유형="카면", 관리="대표자 개인카드")
    c = ClassifiedRow(source=src)
    c.유형코드 = 58
    out = to_output_row(c)
    assert (int(out.공급가액), int(out.세액)) == (16500, 0)
    c.유형코드 = 57                                                 # 카과면 나눈 값 그대로
    assert (int(to_output_row(c).공급가액), int(to_output_row(c).세액)) == (15000, 1500)
    plain = InputRow(연도="2026", 일자="11-03", 거래처="가상서점", 공급가액=Decimal(15000), 세액=Decimal(1500),
                     합계=Decimal(16500), 유형="카면")
    c2 = ClassifiedRow(source=plain)
    c2.유형코드 = 58                                                # 위하고 자료(세액이 원본에 있다)는 손대지 않는다 — 확인 표시만(VAT-058)
    assert int(to_output_row(c2).세액) == 1500


# ── 높음 ② · 중간 ③: 되돌린 업로드본 — 휴지통에서 되살려도 새 업로드본이 되지 않고, 대조표에 같은 원본이 두 번 쌓이지 않는다 ──

_SEVEN = [("가상문구", "222-22-22227", "11-01", 33000), ("가상정육", "333-33-33336", "11-03", 55000),
          ("가상인쇄", "222-22-22227", "11-05", 22000), ("가상약국", "333-33-33336", "11-08", 5500),
          ("가상철물", "222-22-22227", "11-10", 44000), ("가상서점", "333-33-33336", "11-12", 16500),
          ("가상카페", "222-22-22227", "11-14", 8800)]


def _confirm_all(ctx, client):
    got = [r for r in sheet_state(ctx)["rows"] if r["client"] == client]
    save_changes(ctx, [{"file": r["file"], "row": r["row"], "chosen": "소모품비"} for r in got])
    res = run_finish(ctx, client=client, reviewed=[r["key"] for r in got], period="2026-11")
    assert res["ok"], res
    return res


def _undo_and_rebuild(ctx, base, client="가상상사"):
    a.add_client_folder(ctx, client)
    _xlsx(base / "1_받은자료" / client / "11월.xlsx", [_todo(*x) for x in _SEVEN])
    run_prepare(ctx)
    _confirm_all(ctx, client)
    up = a._paths(ctx).uploads / client / "2026-11"
    first = next(up.glob("*.xls")).name
    a.undo_upload(ctx, client, "2026-11", first)
    run_prepare(ctx)                                               # 되돌린 원본을 다시 처리 · 확정 · 업로드본
    _confirm_all(ctx, client)
    return first


def test_restoring_undone_upload_does_not_come_back_as_a_fresh_upload(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    first = _undo_and_rebuild(ctx, base)
    internal = a._paths(ctx).internal
    up = a._paths(ctx).uploads / "가상상사" / "2026-11"
    for f in up.glob("*.xls"):
        t = time.time() - 120
        os.utime(f, (t, t))
    a.progress_mark(ctx, "가상상사", "2026-11", True)                # 다시 만든 업로드본을 올렸다
    dup_before = (internal / "가상상사" / "_state" / "dup.json").read_text(encoding="utf-8")
    item = next(i for i in a.trash_list(ctx)["items"] if i.get("sub") == "업로드본")
    assert item["kind"] == "되돌린 업로드본" and item["undone"] and item["rows"] == 7
    # 같은 7건이 이미 올린 업로드본에 있다 — 묻고 멈춘다(아무것도 옮기지 않는다)
    ask = a.trash_restore(ctx, item["id"])
    assert not ask["ok"] and ask["ask_overlap"]["rows"] == 7 and ask["ask_overlap"]["marked"]
    assert "같은 7건이 이미 올린 업로드본" in ask["ask_overlap"]["message"]
    assert len(list(up.glob("*.xls"))) == 1
    # 그래도 되살리면 참고용 폴더로 — 올릴 목록 · 진행표에는 없다
    r = a.trash_restore(ctx, item["id"], as_reference=True)
    assert r["ok"] and r["reference"] and "올리지 마세요" in r["note"]
    assert (up / a.REF_UPLOAD_DIR / first).is_file()
    ups = [u for u in a.list_uploads(ctx) if u["display"] == "가상상사"]
    assert len(ups) == 1 and ups[0]["marked"]
    me = next(c for c in a.progress(ctx, "2026-11")["clients"] if c["client"] == "가상상사")
    assert me["stage"] == "done" and me["uploads"] == 1
    # 중복 막기 기록은 그대로
    assert (internal / "가상상사" / "_state" / "dup.json").read_text(encoding="utf-8") == dup_before
    assert not [i for i in a.trash_list(ctx)["items"] if i.get("sub") == "업로드본"]


def test_undone_upload_without_overlap_restores_as_reference(tmp_path, nov):
    """다시 처리하기 전에 되살려도 — 원본이 받은자료로 돌아가 있어 새 업로드본으로 두지 않는다."""
    ctx, base = _ctx(tmp_path)
    a.add_client_folder(ctx, "가상상사")
    _xlsx(base / "1_받은자료" / "가상상사" / "11월.xlsx", [_todo(*x) for x in _SEVEN[:2]])
    run_prepare(ctx)
    _confirm_all(ctx, "가상상사")
    up = a._paths(ctx).uploads / "가상상사" / "2026-11"
    name = next(up.glob("*.xls")).name
    a.undo_upload(ctx, "가상상사", "2026-11", name)
    item = next(i for i in a.trash_list(ctx)["items"] if i.get("sub") == "업로드본")
    r = a.trash_restore(ctx, item["id"])
    assert r["ok"] and r["reference"] and "받은자료로 돌아간 원본" in r["note"]
    assert not [u for u in a.list_uploads(ctx) if u["display"] == "가상상사"]
    # 지운(되돌리기가 아닌) 업로드본은 예전처럼 올릴 목록으로 — 겹치는 업로드본이 없으면
    run_prepare(ctx)
    _confirm_all(ctx, "가상상사")
    made = next(up.glob("*.xls")).name
    a.remove_upload(ctx, "가상상사", "2026-11", made)
    item = next(i for i in a.trash_list(ctx)["items"] if i.get("sub") == "업로드본")
    assert item["kind"] == "업로드본" and not item.get("undone")
    r = a.trash_restore(ctx, item["id"])
    assert r["ok"] and not r.get("reference") and (up / made).is_file()


def test_compare_after_undo_and_rebuild_counts_each_original_once(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    _undo_and_rebuild(ctx, base)
    st = a.compare_state(ctx, "가상상사", "2026-11")
    assert len(st["before"]) == 7 and st["files"] == 1
    # 예전에 이미 두 번 쌓인 기록(되돌리기 전 기록이 '파일@때'로 남은 것)도 읽을 때 한 번만
    from kafa.wehago_compare import _snap_path
    p = _snap_path(a._paths(ctx).internal, "가상상사")
    data = json.loads(p.read_text(encoding="utf-8"))
    data["11월.xlsx@2026-11-30 10:00"] = json.loads(json.dumps(data["11월.xlsx"]))
    p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    st = a.compare_state(ctx, "가상상사", "2026-11", self_compare=True)
    assert len(st["before"]) == 7 and st["files"] == 1
    assert not [x for x in st["after"] if x.get("state") == "kafa_only"]


def test_snapshot_dedupe_keeps_real_repeats_and_other_files():
    """같은 파일 안에서 되풀이된 같은 거래(정기결제) · 다른 파일의 같은 거래는 그대로 센다."""
    from kafa.wehago_compare import snapshot_lines
    row = {"date": "2026-11-03", "vendor": "가상카페", "total": 4400, "bizno": "", "item": ""}
    snap = {"a.xlsx": {"stage": "finish", "at": "2026-12-01 10:00", "rows": {"1": row, "2": dict(row)}},
            "a.xlsx@2026-11-30 10:00": {"stage": "finish", "at": "2026-11-30 10:00", "rows": {"1": row, "2": dict(row)}},
            "b.xlsx": {"stage": "prepare", "at": "2026-12-01 11:00", "rows": {"1": dict(row)}}}
    got = list(snapshot_lines(snap))
    assert sorted(k for k, *_ in got) == ["a.xlsx", "a.xlsx", "b.xlsx"]


def test_classify_settles_generated_vat_for_tax_free_type():
    """처리 길(classify_rows)도 — 리포트 · 처리 이력 · 대조표가 업로드본과 같은 세액을 본다."""
    from decimal import Decimal

    from kafa.cli import classify_rows
    from kafa.rules.models import InputRow
    rows = [InputRow(연도="2026", 일자="11-03", 거래처="가상서점", 공급가액=Decimal(15000), 세액=Decimal(1500),
                     합계=Decimal(16500), 유형=t, 관리="대표자 개인카드", 전표상태="미추천", raw_index=i)
            for i, t in enumerate(("카면", "카과"))]
    got, _ = classify_rows(rows, client_type="individual")
    assert (got[0].source.공급가액, got[0].source.세액) == (Decimal(16500), Decimal(0))
    assert (got[1].source.공급가액, got[1].source.세액) == (Decimal(15000), Decimal(1500))
    assert not any("세액이 있는 카면" in x for x in got[0].review_reasons)
