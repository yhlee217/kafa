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
    assert "7건 중 7건이 이미 올린 업로드본" in ask["ask_overlap"]["message"]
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


# ── 검토 뒤 고침(반박 검토) ──

def test_generated_tax_free_row_exempt_purchase_follows_settled_amount():
    """[중간] 카면으로 정한 개인카드 건 — 면세매입액(의제 후보)도 바로잡은 공급가액(= 합계)으로. 15000 이 아니라 16500."""
    from decimal import Decimal

    from kafa.cli import classify_rows
    from kafa.report.vat_summary import build_vat_summary
    from kafa.rules.models import InputRow
    rows = [InputRow(연도="2026", 일자="11-03", 거래처="가상정육", 공급가액=Decimal(15000), 세액=Decimal(1500),
                     합계=Decimal(16500), 유형="카면", 관리="대표자 개인카드", 전표상태="미추천", raw_index=0)]
    got, _ = classify_rows(rows, client_type="individual", profile={"restaurant": True})
    c = got[0]
    assert c.의제대상여부 and c.면세매입액 == Decimal(16500)
    assert build_vat_summary(got).의제대상_면세매입액 == Decimal(16500)


def test_settle_after_classify_recomputes_exempt_purchase():
    """유형이 분류 뒤에 카면이 되어도(나중 정산) 면세매입액이 바로잡은 공급가액을 따른다."""
    from decimal import Decimal

    from kafa.cli import settle_generated_vat
    from kafa.rules.engine import classify_row
    from kafa.rules.models import InputRow
    src = InputRow(연도="2026", 일자="11-03", 거래처="가상정육", 공급가액=Decimal(15000), 세액=Decimal(1500),
                   합계=Decimal(16500), 유형="카면", 관리="대표자 개인카드", 전표상태="미추천")
    c = classify_row(src, client_type="individual")
    assert c.의제대상여부 and c.면세매입액 == Decimal(15000)       # 엔진은 받은 그대로의 공급가액으로 셌다
    assert settle_generated_vat(c)
    assert c.source.공급가액 == Decimal(16500) and c.면세매입액 == Decimal(16500)


def test_generated_vat_upload_uses_sheet_amounts_for_taxed_types():
    """[낮음] 카과 · 일반인 개인카드 건 — 업로드본도 전표 검토가 보이는 10/110 값(받은 파일에 다른 값이 남아 있어도)."""
    from decimal import Decimal

    from kafa.cli import classify_rows
    from kafa.desk import GEN_MARK, SheetRow, settle_sheet_amounts
    from kafa.io_wehago.writer import to_output_row
    from kafa.rules.models import InputRow
    src = InputRow(연도="2026", 일자="11-03", 거래처="가상서점", 공급가액=Decimal(16000), 세액=Decimal(500),
                   합계=Decimal(16500), 유형="카과", 관리="대표자 개인카드", 전표상태="미추천", raw_index=0)
    got, _ = classify_rows([src], client_type="individual")
    out = to_output_row(got[0])
    assert (int(out.공급가액), int(out.세액)) == (15000, 1500)
    sheet = SheetRow(client="가상", date="2026-11-03", vendor="가상서점", supply="16000", vat="500", service="0", total="16500",
                     업태="", 종목="", 품명="", suggested="", basis="", conf="", chosen="", exclude="", memo="", 유형="카과",
                     file="f", row=0, gen=GEN_MARK)
    settle_sheet_amounts(sheet)
    assert (sheet.supply, sheet.vat) == ("15000", "1500")
    for code in (57, 3):                                           # 분류를 거치지 않은 줄도 — 쓰기에서 같은 값
        from kafa.rules.models import ClassifiedRow
        c = ClassifiedRow(source=src)
        c.유형코드 = code
        assert (int(to_output_row(c).공급가액), int(to_output_row(c).세액)) == (15000, 1500)


def test_save_returns_amounts_for_generated_rows_even_when_unchanged(tmp_path, nov):
    """[낮음] 확정 유형을 보낸 개인카드 건은 금액을 늘 돌려준다(바뀌었는지는 changed) — 화면 값이 저장된 값과 같게."""
    ctx, _base = _ctx(tmp_path)
    a.add_client_folder(ctx, "가상인쇄")
    b64 = _statement(tmp_path / "이용내역.xlsx", [("2026.11.03", "가상서점", "16,500", "11112222")])
    a.personal_card_add(ctx, "가상인쇄", "이용내역.xlsx", b64)
    run_prepare(ctx)
    book = sheet_state(ctx)["rows"][0]
    first = save_changes(ctx, [{"file": book["file"], "row": book["row"], "type_chosen": "카면"}])["amounts"][book["key"]]
    assert first["changed"] and first["vat"] == 0
    again = save_changes(ctx, [{"file": book["file"], "row": book["row"], "type_chosen": "카면"}])["amounts"][book["key"]]
    assert not again["changed"] and (again["supply"], again["vat"]) == (16500, 0) and not again["note"]


def _partial_overlap_copy(src_xls, dest_xls, keep: int = 1):
    """휴지통의 업로드본에서 앞 keep 줄만 담은 업로드본(같은 칸) — 일부만 겹치는 지금 업로드본."""
    import xlrd
    import xlwt
    ws = xlrd.open_workbook(str(src_xls)).sheet_by_index(0)
    wb = xlwt.Workbook()
    out = wb.add_sheet("s")
    for r in range(min(ws.nrows, keep + 1)):
        for c, v in enumerate(ws.row_values(r)):
            out.write(r, c, v)
    dest_xls.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(dest_xls))


def _deleted_upload_with_partial_overlap(ctx, base):
    a.add_client_folder(ctx, "가상상사")
    _xlsx(base / "1_받은자료" / "가상상사" / "11월.xlsx", [_todo(*x) for x in _SEVEN])
    run_prepare(ctx)
    _confirm_all(ctx, "가상상사")
    up = a._paths(ctx).uploads / "가상상사" / "2026-11"
    made = next(up.glob("*.xls")).name
    a.remove_upload(ctx, "가상상사", "2026-11", made)
    item = next(i for i in a.trash_list(ctx)["items"] if i.get("sub") == "업로드본")
    trashed = next(p for p in (a._paths(ctx).internal / a.TRASH / "업로드본").rglob("*.xls"))
    _partial_overlap_copy(trashed, up / "다른_upload.xls", keep=1)
    return item, up, made


def test_deleted_upload_with_partial_overlap_offers_both_and_keeps_gap(tmp_path, nov):
    """[중간] 지운(되돌리기 아닌) 업로드본이 한 건만 겹쳐도 — 몇 건 중 몇 건인지 말하고 둘 다 고를 수 있다.
    참고용으로 되살리면 '빠진 건' 기록은 그대로(아직 올리지 않은 건이다)."""
    ctx, base = _ctx(tmp_path)
    item, up, made = _deleted_upload_with_partial_overlap(ctx, base)
    assert a.upload_gaps(ctx)[0]["rows"] == 7
    ask = a.trash_restore(ctx, item["id"])
    o = ask["ask_overlap"]
    assert not ask["ok"] and o["rows"] == 1 and o["total"] == 7 and not o["undone"]
    assert set(o["choices"]) == {"reference", "upload"} and "7건 중 1건" in o["message"]
    r = a.trash_restore(ctx, item["id"], as_reference=True)
    assert r["ok"] and r["reference"] and (up / a.REF_UPLOAD_DIR / made).is_file()
    gaps = a.upload_gaps(ctx)
    assert gaps and gaps[0]["rows"] == 7                           # 빠진 건 기록은 남는다


def test_deleted_upload_with_overlap_can_still_go_back_to_upload_list(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    item, up, made = _deleted_upload_with_partial_overlap(ctx, base)
    r = a.trash_restore(ctx, item["id"], as_upload=True)
    assert r["ok"] and not r.get("reference") and (up / made).is_file()
    assert "1건" in r["note"] and "두 번" in r["note"]
    assert not a.upload_gaps(ctx)


def test_undone_upload_overlap_offers_reference_only(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    _undo_and_rebuild(ctx, base)
    item = next(i for i in a.trash_list(ctx)["items"] if i.get("sub") == "업로드본")
    ask = a.trash_restore(ctx, item["id"])
    assert ask["ask_overlap"]["undone"] and ask["ask_overlap"]["choices"] == ["reference"]
    again = a.trash_restore(ctx, item["id"], as_upload=True)        # 되돌린 업로드본은 올릴 목록으로 되살리지 않는다 — 다시 묻는다
    assert not again["ok"] and again["ask_overlap"]["choices"] == ["reference"]
    r = a.trash_restore(ctx, item["id"], as_reference=True)
    assert r["ok"] and r["reference"]


def test_snapshot_newer_same_name_download_keeps_old_line_for_dup_skipped_repeat():
    """[낮음] 같은 이름의 새 받은 파일에 같은 거래가 두 번(하나는 앞 파일과 같은 거래라 중복으로 빠짐, 하나는 새 거래) —
    앞 기록의 줄과 새 줄 둘 다(위하고에는 두 줄)."""
    from kafa.dup_guard import SKIP_REASON
    from kafa.wehago_compare import snapshot_lines
    row = {"date": "2026-11-03", "vendor": "가상카페", "total": 4400, "bizno": "", "item": ""}
    snap = {"a.xlsx": {"stage": "finish", "at": "2026-12-01 10:00",
                       "rows": {"1": {**row, "skip": True, "skip_reason": SKIP_REASON}, "2": dict(row)}},
            "a.xlsx@2026-11-30 10:00": {"stage": "finish", "at": "2026-11-30 10:00", "rows": {"1": dict(row)}}}
    got = list(snapshot_lines(snap, lambda x: x.get("skip_reason") != SKIP_REASON))
    assert sorted((k, ri) for k, _rec, ri, _x in got) == [("a.xlsx", "2"), ("a.xlsx@2026-11-30 10:00", "1")]


def test_merge_keeps_undone_upload_records_in_trash(tmp_path, nov):
    """[낮음] 합치기 · 이름 바꾸기로 휴지통 업로드본 폴더가 합쳐져도 '되돌린 업로드본' 기록을 합친다(이름이 겹쳐 '(합침)'으로 잃지 않게)."""
    ctx, base = _ctx(tmp_path)
    a.add_client_folder(ctx, "가상상사")
    _xlsx(base / "1_받은자료" / "가상상사" / "11월.xlsx", [_todo(*x) for x in _SEVEN[:2]])
    run_prepare(ctx)
    _confirm_all(ctx, "가상상사")
    up = a._paths(ctx).uploads / "가상상사" / "2026-11"
    a.undo_upload(ctx, "가상상사", "2026-11", next(up.glob("*.xls")).name)
    a.add_client_folder(ctx, "가상상사2")
    other = a._paths(ctx).internal / a.TRASH / "업로드본" / "가상상사2" / "2026-11"
    other.mkdir(parents=True, exist_ok=True)
    (other / "20261101-090000_옛_upload.xls").write_bytes(b"")
    (other / a.UNDONE_UPLOADS).write_text(json.dumps({"20261101-090000": {"name": "옛_upload.xls", "rows": 3, "total": 1}}),
                                         encoding="utf-8")
    a.merge_clients(ctx, "가상상사", "가상상사2", type_ok=True)
    recs = json.loads((other / a.UNDONE_UPLOADS).read_text(encoding="utf-8"))
    assert "20261101-090000" in recs and len(recs) == 2
    assert not list(other.glob("*(합침)*"))
    items = [i for i in a.trash_list(ctx)["items"] if i.get("sub") == "업로드본"]
    assert len(items) == 2 and all(i.get("undone") for i in items)
    mine = next(i for i in items if i.get("rows") == 2)
    r = a.trash_restore(ctx, mine["id"])
    assert r["ok"] and r["reference"]


def test_open_folder_reference_subfolder(tmp_path):
    """[낮음] [참고용 폴더 열기]는 참고용 폴더를 연다 — 정해진 이름만."""
    base = tmp_path / "kafa"
    Paths(base).ensure()
    opened = []
    ctx = Ctx(base=base, opener=opened.append)
    ref = a._paths(ctx).uploads / "가상상사" / "2026-11" / a.REF_UPLOAD_DIR
    ref.mkdir(parents=True)
    a.open_folder(ctx, "upload_ref", "가상상사", "2026-11")
    assert opened[-1] == ref
    a.open_folder(ctx, "upload_ref", "../가상상사", "2026-11")      # 이름만 — 폴더 밖을 가리키지 못한다
    assert opened[-1] == ref


def test_rename_and_delete_restore_keep_undone_upload_record(tmp_path, nov):
    """이름 바꾸기 · 수임처 삭제 뒤 되살리기에도 휴지통의 '되돌린 업로드본' 기록이 따라간다."""
    ctx, base = _ctx(tmp_path)
    a.add_client_folder(ctx, "가상상사")
    _xlsx(base / "1_받은자료" / "가상상사" / "11월.xlsx", [_todo(*x) for x in _SEVEN[:2]])
    run_prepare(ctx)
    _confirm_all(ctx, "가상상사")
    up = a._paths(ctx).uploads / "가상상사" / "2026-11"
    a.undo_upload(ctx, "가상상사", "2026-11", next(up.glob("*.xls")).name)
    a.rename_client(ctx, "가상상사", "가상새상사")
    item = next(i for i in a.trash_list(ctx)["items"] if i.get("sub") == "업로드본")
    assert item["client"] == "가상새상사" and item.get("undone")
    a.remove_client(ctx, "가상새상사")
    grp = next(i for i in a.trash_list(ctx)["items"] if i.get("kind") == "수임처")
    a.trash_restore(ctx, grp["id"])
    item = next(i for i in a.trash_list(ctx)["items"] if i.get("sub") == "업로드본")
    assert item.get("undone")
    r = a.trash_restore(ctx, item["id"])
    assert r["ok"] and r["reference"]


# ── 중간(2026-12-26 여덟 번째 써 보기 — 중간 고침) ──

def test_undo_upload_reopens_rows_confirmed_with_blank_account(tmp_path, nov):
    """[중간] '계정 빈 건' 배지에서 되돌려 다시 처리하면 — 계정을 비운 채 확정한 건만 다시 고를 건으로, 계정을 정해 확정한 건은 그대로."""
    from kafa.screen import reviewed_store
    ctx, base = _ctx(tmp_path)
    a.add_client_folder(ctx, "가상상사")
    _xlsx(base / "1_받은자료" / "가상상사" / "11월.xlsx", [_todo(*x) for x in _SEVEN[:3]])
    run_prepare(ctx)
    got = [r for r in sheet_state(ctx)["rows"] if r["client"] == "가상상사"]
    save_changes(ctx, [{"file": r["file"], "row": r["row"], "chosen": "" if i == 0 else "소모품비"} for i, r in enumerate(got)])
    got = [r for r in sheet_state(ctx)["rows"] if r["client"] == "가상상사"]
    internal = a._paths(ctx).internal
    reviewed_store.update(internal, put={r["key"]: f"{r['date']}|{r['total']}" for r in got})
    res = run_finish(ctx, client="가상상사", reviewed=[r["key"] for r in got], period="2026-11")
    assert res["ok"], res
    up = a._paths(ctx).uploads / "가상상사" / "2026-11"
    r = a.undo_upload(ctx, "가상상사", "2026-11", next(up.glob("*.xls")).name)
    assert r["reopened"] == 1
    marks = reviewed_store.load(internal)
    assert got[0]["key"] not in marks                                 # 계정 빈 채 확정한 건 — 다시 고를 건
    assert all(x["key"] in marks for x in got[1:])                    # 계정을 정해 확정한 건은 그대로 돌아온다


def _chart_case(tmp_path):
    from kafa.screen import reviewed_store
    ctx, base = _ctx(tmp_path)
    a.add_client_folder(ctx, "다온인쇄")
    _xlsx(base / "1_받은자료" / "다온인쇄" / "11월.xlsx",
          [_todo("가상문구", "222-22-22227", "11-05", 22000), _todo("가상종이", "333-33-33336", "11-08", 5500),
           _todo("가상약국", "333-33-33336", "11-09", 3300)])
    run_prepare(ctx)
    rows = sheet_state(ctx)["rows"]
    save_changes(ctx, [{"file": r["file"], "row": r["row"], "chosen": "(판)소모품비" if i < 2 else "(판)복리후생비"} for i, r in enumerate(rows)])
    rows = sheet_state(ctx)["rows"]
    internal = a._paths(ctx).internal
    reviewed_store.update(internal, put={r["key"]: f"{r['date']}|{r['total']}" for r in rows})
    done = a.client_accounts_add(ctx, "다온인쇄", "인쇄재료비", "830", force=True)
    assert done["unconfirmed"] == 2
    return ctx, internal, [r for r in rows if r["chosen"] == "(판)소모품비"], done


def test_removing_the_added_account_restores_only_unchanged_confirms(tmp_path, nov):
    """[중간] 계정을 추가했다가 바로 지워 계정표가 되돌아오면 — 그 추가로 풀린 확정 2건을 다시 확정(값이 그대로일 때만)."""
    from kafa.screen import reviewed_store
    ctx, internal, moved, done = _chart_case(tmp_path)
    assert not any(r["key"] in reviewed_store.load(internal) for r in moved)
    back = a.client_accounts_remove_custom(ctx, "다온인쇄", done["name"])
    assert back["restored"] == 2 and set(back["reviewed_back"]) == {r["key"] for r in moved}
    assert not set(back.get("changed_keys") or []) & {r["key"] for r in moved}   # 화면이 다시 거두지 않게
    marks = reviewed_store.load(internal)
    assert all(marks.get(r["key"]) == f"{r['date']}|{r['total']}" for r in moved)
    assert not (json.loads((internal / a.CHART_UNCONFIRMED).read_text(encoding="utf-8")) or {})   # 기록은 다 썼다


def test_removing_the_added_account_does_not_restore_changed_rows(tmp_path, nov):
    """그 사이 담당자가 고른 계정을 바꾼 건은 되살리지 않는다(짐작하지 않는다) — 바뀌지 않은 건만."""
    from kafa.screen import reviewed_store
    ctx, internal, moved, done = _chart_case(tmp_path)
    save_changes(ctx, [{"file": moved[0]["file"], "row": moved[0]["row"], "chosen": "(판)복리후생비"}])
    back = a.client_accounts_remove_custom(ctx, "다온인쇄", done["name"])
    assert back["restored"] == 1 and list(back["reviewed_back"]) == [moved[1]["key"]]
    marks = reviewed_store.load(internal)
    assert moved[0]["key"] not in marks and moved[1]["key"] in marks


def test_adding_an_unrelated_account_does_not_restore(tmp_path, nov):
    """다른 계정을 더해도 소모품비 830 은 아직 고를 수 없다 — 되살리지 않고 기록은 남긴다."""
    from kafa.screen import reviewed_store
    ctx, internal, moved, done = _chart_case(tmp_path)
    other = a.client_accounts_add(ctx, "다온인쇄", "가상촬영비", "959")
    assert not other.get("restored")
    assert not any(r["key"] in reviewed_store.load(internal) for r in moved)
    assert len(json.loads((internal / a.CHART_UNCONFIRMED).read_text(encoding="utf-8"))) == 2


def _survey_b64(rows):
    import io

    from kafa.clients import COLUMNS, SHEET
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = SHEET
    ws.append(COLUMNS)
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return base64.b64encode(buf.getvalue()).decode()


def test_old_survey_after_rename_asks_instead_of_splitting(tmp_path):
    """[중간] 이름을 바꾼 뒤 예전 조사표를 넣으면 — 새로 더할 곳이 아니라 '예전 이름'으로 알리고, 고른 대로만(묻지 않고 갈라지지 않게)."""
    from kafa import client_info
    from kafa.config_loader import load_clients
    ctx, base = _ctx(tmp_path)
    a.import_survey(ctx, "s.xlsx", _survey_b64([["가상인쇄", "법인", "예", "", ""]]))
    client_info.save("가상인쇄", {"bizno": "222-22-22227"})
    a.rename_client(ctx, "가상인쇄", "가상프린트")
    old = _survey_b64([["가상인쇄", "개인", "아니오", "", ""], ["가상식당", "개인", "예", "", ""]])
    pv = a.import_survey(ctx, "old.xlsx", old, preview=True)
    assert pv["new"] == ["가상식당"] and pv["new_count"] == 1
    assert pv["renamed"][0]["name"] == "가상인쇄" and pv["renamed"][0]["to"] == "가상프린트"
    assert "개인" in pv["renamed"][0]["diff"]
    r = a.import_survey(ctx, "old.xlsx", old)                         # 고르지 않으면 넣지 않는다
    assert r["held_renamed"] == ["가상인쇄(지금 가상프린트)"]
    names = {c["name"] for c in a.clients_overview(ctx)}
    assert "가상인쇄" not in names and {"가상프린트", "가상식당"} <= names
    assert not (base / "1_받은자료" / "가상인쇄").exists()
    load_clients.cache_clear()
    assert load_clients()["clients"]["가상프린트"]["client_type"] == "corporate"
    r = a.import_survey(ctx, "old.xlsx", old, into={"가상인쇄": "가상프린트"})   # 그쪽에 넣기
    assert r["into"] == ["가상인쇄 → 가상프린트"]
    load_clients.cache_clear()
    assert load_clients()["clients"]["가상프린트"]["client_type"] == "individual"
    assert "가상인쇄" not in {c["name"] for c in a.clients_overview(ctx)}


def test_rename_history_follows_chain_and_bizno(tmp_path):
    """두 번 바꿔도 맨 처음 이름이 지금 곳을 가리킨다 — 사업자번호가 맞는 곳이 하나면 그곳. 새 수임처 창도 같은 길(/api/client-renamed)."""
    from kafa import client_info
    ctx, base = _ctx(tmp_path)
    a.add_client_folder(ctx, "가상가")
    client_info.save("가상가", {"bizno": "333-33-33336"})
    a.rename_client(ctx, "가상가", "가상나")
    a.rename_client(ctx, "가상나", "가상다")
    got = a._renamed_to(ctx, ["가상가", "가상나", "가상다", "모르는곳"])
    assert got["가상가"]["to"] == "가상다" and got["가상나"]["to"] == "가상다"
    assert "가상다" not in got and "모르는곳" not in got
    a.rename_client(ctx, "가상다", "가상가")                              # 처음 이름으로 되돌리면 그 이름은 예전 이름이 아니다
    got = a._renamed_to(ctx, ["가상가", "가상나"])
    assert "가상가" not in got and got["가상나"]["to"] == "가상가"


# ── 중간 고침 검토 뒤(2026-12-27 반박 검토 — 84e86f6) ──

def _records(internal):
    p = internal / a.CHART_UNCONFIRMED
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def test_user_unconfirm_wins_over_old_chart_record(tmp_path, nov):
    """[중간] 계정표를 되돌린 길이 기록을 쓰지 않았고(맞추기만) 담당자가 그 건을 확정했다 풀었으면 — 뒤의 상관없는 계정 추가가 되살리지 않는다."""
    from kafa import client_accounts
    from kafa.screen import reviewed_store
    ctx, internal, moved, done = _chart_case(tmp_path)
    client_accounts.remove_custom("다온인쇄", done["name"])            # 기록을 쓰지 않는 길로 계정표가 되돌아왔다
    a.rematch_after_chart(ctx, "다온인쇄")
    k0 = moved[0]["key"]
    fp0 = f"{moved[0]['date']}|{moved[0]['total']}"
    a.reviewed_update(ctx, put={k0: fp0})                               # 담당자가 확정했다가
    a.reviewed_update(ctx, drop=[k0])                                   # 풀었다
    assert k0 not in _records(internal)
    other = a.client_accounts_add(ctx, "다온인쇄", "가상촬영비", "959")
    assert not other.get("restored")
    marks = reviewed_store.load(internal)
    assert k0 not in marks and moved[1]["key"] not in marks             # 지문이 다른 계정표에서 적은 기록은 쓰지 않는다
    assert not _records(internal)


def test_echo_drop_from_screen_keeps_chart_record(tmp_path, nov):
    """화면이 서버가 거둔 표시를 따라 지우는 것(이미 없는 열쇠)은 담당자 뜻이 아니다 — 기록은 그대로 두고 되돌리면 되살린다."""
    ctx, internal, moved, done = _chart_case(tmp_path)
    a.reviewed_update(ctx, drop=[r["key"] for r in moved])
    assert len(_records(internal)) == 2
    back = a.client_accounts_remove_custom(ctx, "다온인쇄", done["name"])
    assert back["restored"] == 2


def test_trash_restore_of_chart_consumes_records(tmp_path, nov):
    """휴지통에서 계정표를 되살려 계정표가 되돌아오면 — 그 자리에서 되살린다(맞추기만 하고 기록을 남기지 않는다)."""
    from kafa.screen import reviewed_store
    ctx, base = _ctx(tmp_path)
    a.add_client_folder(ctx, "다온인쇄")
    a.client_accounts_add(ctx, "다온인쇄", "가상촬영비", "959")         # 처음 표 — 직접 추가한 계정 하나
    _xlsx(base / "1_받은자료" / "다온인쇄" / "11월.xlsx",
          [_todo("가상문구", "222-22-22227", "11-05", 22000), _todo("가상종이", "333-33-33336", "11-08", 5500)])
    run_prepare(ctx)
    rows = sheet_state(ctx)["rows"]
    save_changes(ctx, [{"file": r["file"], "row": r["row"], "chosen": "(판)소모품비"} for r in rows])
    rows = sheet_state(ctx)["rows"]
    internal = a._paths(ctx).internal
    reviewed_store.update(internal, put={r["key"]: f"{r['date']}|{r['total']}" for r in rows})
    a.client_accounts_reset(ctx, "다온인쇄")                             # 처음 표는 휴지통에
    assert a.client_accounts_add(ctx, "다온인쇄", "인쇄재료비", "830", force=True)["unconfirmed"] == 2
    item = next(i for i in a.trash_list(ctx)["items"] if i.get("sub") == "계정과목")
    back = a.trash_restore(ctx, item["id"], replace=True)
    assert set(back.get("reviewed_back") or {}) == {r["key"] for r in rows}
    assert not set(back.get("changed_keys") or []) & {r["key"] for r in rows}
    assert all(r["key"] in reviewed_store.load(internal) for r in rows)
    assert not _records(internal)


def test_chart_records_follow_rename_merge_and_delete(tmp_path, nov):
    """[낮음] 거둔 확정 기록의 열쇠도 이름 바꾸기 · 삭제(휴지통 묶음 — 되살리면 돌아온다)를 따라간다."""
    ctx, internal, moved, done = _chart_case(tmp_path)
    a.rename_client(ctx, "다온인쇄", "다온프린트")
    assert {k.split("/")[0] for k in _records(internal)} == {"다온프린트"}
    back = a.client_accounts_remove_custom(ctx, "다온프린트", done["name"])
    assert back["restored"] == 2                                        # 이름을 바꾼 뒤에도 되살린다
    again = a.client_accounts_add(ctx, "다온프린트", "인쇄재료비", "830", force=True)
    assert again["unconfirmed"] == 2 and len(_records(internal)) == 2
    a.remove_client(ctx, "다온프린트")
    assert not _records(internal)
    grp = next(i for i in a.trash_list(ctx)["items"] if i.get("kind") == "수임처")
    a.trash_restore(ctx, grp["id"])
    assert {k.split("/")[0] for k in _records(internal)} == {"다온프린트"}


def test_chart_records_follow_merge(tmp_path):
    """합치기 — 기록 열쇠도 남기는 쪽 폴더로(전표 검토 건이 없을 때만 합친다 — 기록은 남아 있을 수 있다)."""
    from kafa.jsonstore import save_json
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상가", {"client_type": "individual"}, new=True)
    a.client_save(ctx, "가상나", {"client_type": "individual"}, new=True)
    internal = a._paths(ctx).internal
    save_json(internal / a.CHART_UNCONFIRMED, {"가상가/11월.xlsx#2": {"mark": "x", "fp": "f"}})
    a.merge_clients(ctx, "가상가", "가상나", type_ok=True)
    assert list(_records(internal)) == ["가상나/11월.xlsx#2"]


def test_old_survey_row_does_not_override_current_name_row(tmp_path):
    """[중간] 같은 조사표에 예전 이름 줄 · 지금 이름 줄이 함께 있으면 — 지금 이름 줄이 이기고 예전 줄은 빈 칸만. 미리보기도 그대로 보인다."""
    from kafa import client_info
    from kafa.config_loader import load_clients
    ctx, base = _ctx(tmp_path)
    a.import_survey(ctx, "s.xlsx", _survey_b64([["가상인쇄", "법인", "예", "", ""]]))
    client_info.save("가상인쇄", {"bizno": "222-22-22227"})
    a.rename_client(ctx, "가상인쇄", "가상프린트")
    both = _survey_b64([["가상프린트", "법인", "예", "", ""], ["가상인쇄", "개인", "아니오", "", "가족"]])
    pv = a.import_survey(ctx, "both.xlsx", both, preview=True)
    was = pv["renamed"][0]
    assert was["to"] == "가상프린트" and "개인→법인" in was["conflict"] and "없음→있음" in was["conflict"]
    assert "개인" not in was["diff"] and "가족" in was["diff"]           # 실제로 저장될 값(빈 칸 채움)만
    r = a.import_survey(ctx, "both.xlsx", both, into={"가상인쇄": "가상프린트"})
    assert r["into"] == ["가상인쇄 → 가상프린트"]
    load_clients.cache_clear()
    got = load_clients()["clients"]["가상프린트"]
    assert got["client_type"] == "corporate" and got["has_employees"] is True and got.get("note") == "가족"


def test_restaurant_choice_for_old_name_row_follows_into(tmp_path):
    """[낮음] 미리보기가 예전 이름으로 물은 '음식점 표시 켜기' — 지금 수임처에 넣으면 그곳에 켠다."""
    from kafa.config_loader import load_clients
    ctx, base = _ctx(tmp_path)
    a.import_survey(ctx, "s.xlsx", _survey_b64([["가상분식", "개인", "예", "", ""]]))
    a.rename_client(ctx, "가상분식", "가상김밥")
    old = _survey_b64([["가상분식", "개인", "예", "음식점", ""]])
    pv = a.import_survey(ctx, "old.xlsx", old, preview=True)
    assert pv["restaurant_ask"] == ["가상분식"]
    r = a.import_survey(ctx, "old.xlsx", old, into={"가상분식": "가상김밥"}, restaurant=pv["restaurant_ask"])
    assert r["restaurant_on"] == ["가상김밥"]
    load_clients.cache_clear()
    assert load_clients()["clients"]["가상김밥"].get("restaurant") is True


def test_separate_choice_for_merged_away_name_recreates_it(tmp_path):
    """[낮음] 합쳐서 없어진 이름을 '따로 새로 더하기'로 고르면 — 말없이 빠지지 않고 다시 만든다(확인 창의 셈과 같게)."""
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상가", {"client_type": "individual"}, new=True)
    a.client_save(ctx, "가상나", {"client_type": "individual"}, new=True)
    _xlsx(base / "1_받은자료" / "가상가" / "11월.xlsx", [_todo("가상문구", "222-22-22227", "11-01", 33000)])
    run_prepare(ctx)
    run_finish(ctx)
    a.merge_clients(ctx, "가상가", "가상나", type_ok=True)
    old = _survey_b64([["가상가", "법인", "예", "", ""]])
    pv = a.import_survey(ctx, "old.xlsx", old, preview=True)
    assert pv["renamed"][0]["gone"] is True and pv["renamed"][0]["to"] == "가상나"
    r = a.import_survey(ctx, "old.xlsx", old, separate=["가상가"])
    assert r["clients"] == 1 and not r["skipped_removed"]
    assert "가상가" in {c["name"] for c in a.clients_overview(ctx)}
    assert "가상가" not in a._renamed_to(ctx, ["가상가"])


def test_rename_records_cleaned_on_delete_recreate_and_merge_undo(tmp_path):
    """[낮음] 예전 이름 기록 — 가리키던 곳을 지우면 빼고(되살리면 돌려놓는다), 같은 이름을 새로 만들면 빼고, 합치기를 되돌리면 합치기 전으로.
    합치기는 없어지는 쪽 자신의 사업자번호만 적는다."""
    from kafa import client_info
    from kafa.jsonstore import load_json
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상가", {"client_type": "individual"}, new=True)
    a.rename_client(ctx, "가상가", "가상나")
    a.remove_client(ctx, "가상나")
    assert "가상가" not in (load_json(a._paths(ctx).internal / a.RENAMED_FILE, {}) or {})
    grp = next(i for i in a.trash_list(ctx)["items"] if i.get("kind") == "수임처")
    a.trash_restore(ctx, grp["id"])                                    # 되살리면 기록이 돌아온다
    assert a._renamed_to(ctx, ["가상가"]).get("가상가", {}).get("to") == "가상나"
    a.remove_client(ctx, "가상나")
    a.client_save(ctx, "가상나", {"client_type": "individual"}, new=True)   # 같은 이름의 다른 곳
    assert a._renamed_to(ctx, ["가상가"]) == {}
    a.client_save(ctx, "가상바", {"client_type": "individual"}, new=True)
    a.rename_client(ctx, "가상바", "가상사")
    a.add_client_folder(ctx, "가상바")                                  # 예전 이름으로 새 곳을 만들었다 — 그 이름의 기록은 뺀다
    assert "가상바" not in (load_json(a._paths(ctx).internal / a.RENAMED_FILE, {}) or {})
    # 합치기 — 없어지는 쪽 번호 없음, 남기는 쪽 번호 있음 → '사업자번호가 같은 곳'이라 하지 않는다
    a.client_save(ctx, "가상다", {"client_type": "individual"}, new=True)
    a.client_save(ctx, "가상라", {"client_type": "individual"}, new=True)
    client_info.save("가상라", {"bizno": "333-33-33336"})
    a.rename_client(ctx, "가상다", "가상마")
    a.merge_clients(ctx, "가상마", "가상라", type_ok=True)
    got = a._renamed_to(ctx, ["가상마", "가상다"])
    assert got["가상마"] == {"to": "가상라", "why": "예전 이름이 같은 곳"} and got["가상다"]["to"] == "가상라"
    grp = next(i for i in a.trash_list(ctx)["items"] if i.get("kind") == "수임처" and i.get("kind_label", "").startswith("합침"))
    a.trash_restore(ctx, grp["id"])                                    # 합치기 되돌리기
    data = load_json(a._paths(ctx).internal / a.RENAMED_FILE, {}) or {}
    assert "가상마" not in data and data["가상다"]["to"] == "가상마"
