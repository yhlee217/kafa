"""대표자 개인카드 — 카드사 이용내역(엑셀 · PDF) → 위하고 다운로드본 모양 → 처리하기. 합성 값만."""
import base64
from decimal import Decimal

import openpyxl
import pytest

from kafa import personal_card as pc


def statement_xlsx(path, rows=None):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["가상카드 이용내역"])
    ws.append(["조회기간 2026.11.01 ~ 2026.11.30"])
    ws.append(["이용일자", "가맹점명", "이용금액", "승인번호"])
    for r in rows or [("2026.11.03", "가상편의점", "11,000", "12345678"), ("2026-11-05", "가상식당", "33000", "22223333"),
                      ("20261107", "가상문구", "-5,500", "33334444")]:
        ws.append(list(r))
    wb.save(path)
    return path


def simple_pdf(lines):
    """글자가 들어 있는 아주 작은 PDF(영문 · 숫자만) — 시험용."""
    content = "BT /F1 10 Tf 40 800 Td 14 TL " + " ".join(f"({t}) Tj T*" for t in lines) + " ET"
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
            f"<< /Length {len(content)} >>\nstream\n{content}\nendstream", "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offs = "%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n" + "".join(f"{o:010d} 00000 n \n" for o in offs)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n"
    return out.encode("latin-1")


def test_split_vat():
    assert pc.split_vat(Decimal(11000), Decimal(10)) == (Decimal(10000), Decimal(1000))
    assert pc.split_vat(Decimal(1234), Decimal(10)) == (Decimal(1122), Decimal(112))
    assert pc.split_vat(Decimal(-5500), Decimal(10)) == (Decimal(-5000), Decimal(-500))


def test_statement_to_download_shape_and_processing(tmp_path):
    from kafa.cli import classify_rows
    from kafa.io_wehago.reader import read_download_xlsx
    rows = pc.read_card_file(statement_xlsx(tmp_path / "s.xlsx"))
    out = pc.convert(rows, tmp_path / "개인카드_s.xlsx")
    assert out.rows == 3 and out.cancels == 1 and out.total == Decimal(38500) and out.months == ["2026-11"]
    got = read_download_xlsx(out.path)
    assert [(r.연도, r.일자, r.거래처, int(r.공급가액), int(r.세액), int(r.합계)) for r in got] == [
        ("2026", "11-03", "가상편의점", 10000, 1000, 11000), ("2026", "11-05", "가상식당", 30000, 3000, 33000),
        ("2026", "11-07", "가상문구", -5000, -500, -5500)]
    assert all(r.유형 == "카과" and r.전표상태 == "미추천" and r.관리 == "대표자 개인카드" for r in got)
    corp, _ = classify_rows(list(got), client_type="corporate")
    assert all(c.needs_review and any("대표자 개인카드" in x for x in c.review_reasons) for c in corp)
    assert any("대변" in x for x in corp[0].review_reasons)                 # 법인 — 대변은 담당자 확인 전
    indiv, _ = classify_rows(list(got), client_type="individual")
    assert not any("대변" in x for x in indiv[0].review_reasons) and indiv[0].대변계정코드 == 338


def test_pdf_statement(tmp_path):
    p = tmp_path / "s.pdf"
    p.write_bytes(simple_pdf(["Card Statement 2026.11", "2026.11.03 GS25 Store 11,000 12345678",
                              "11.05 Cafe One 4,500", "11/07 Cancel Shop -2,200", "Total 13,300"]))
    rows = pc.read_card_file(p)
    assert [(r.날짜, r.가맹점, int(r.금액)) for r in rows] == [
        ("2026-11-03", "GS25 Store", 11000), ("2026-11-05", "Cafe One", 4500), ("2026-11-07", "Cancel Shop", -2200)]


def test_scanned_pdf_without_ocr_is_refused_with_a_reason(tmp_path, monkeypatch):
    from kafa import ocr
    p = tmp_path / "scan.pdf"
    p.write_bytes(simple_pdf([]))
    with pytest.raises(pc.PersonalCardError, match="글자가 없는 PDF"):
        pc.read_pdf(p)
    monkeypatch.setattr(ocr, "pick_engine", lambda config_dir=None: None)       # 글자 읽기를 쓸 수 없는 PC
    with pytest.raises(pc.PersonalCardError, match="글자가 없는 스캔 · 사진.*카드사 엑셀"):
        pc.read_card_file(p)


def test_screen_action_adds_the_converted_file_and_keeps_the_original(tmp_path):
    from kafa.desk import Paths, prepare
    from kafa.screen import actions as a
    from kafa.screen.server import Ctx
    base = tmp_path / "kafa"
    Paths(base).ensure()
    ctx = Ctx(base=base)
    raw = statement_xlsx(tmp_path / "11월 이용내역.xlsx").read_bytes()
    b64 = base64.b64encode(raw).decode()
    pv = a.personal_card_add(ctx, "가상법인", "11월 이용내역.xlsx", b64, preview=True)
    assert pv["rows"] == 3 and pv["cancels"] == 1 and pv["sample"][0]["vendor"] == "가상편의점"
    assert not (base / "1_받은자료" / "가상법인").exists()                 # 미리보기는 아무것도 넣지 않는다
    r = a.personal_card_add(ctx, "가상법인", "11월 이용내역.xlsx", b64)
    assert r["ok"] and r["file"] == "개인카드_11월 이용내역.xlsx"
    assert (base / "_내부" / "개인카드원본" / "가상법인" / "11월 이용내역.xlsx").exists()
    assert not pv.get("duplicate")
    pv2 = a.personal_card_add(ctx, "가상법인", "11월 이용내역.xlsx", b64, preview=True)   # 미리보기에서도 겹친다고(네 번째 써 보기 낮음)
    assert pv2["duplicate"] and pv2["duplicate"]["found"][0]["file"] == "개인카드_11월 이용내역.xlsx"
    again = a.personal_card_add(ctx, "가상법인", "11월 이용내역.xlsx", b64)       # 같은 이용내역을 또 넣으면 겹친다고
    assert again.get("duplicate")
    prepare(base)
    from kafa.screen.server import sheet_state
    rows = sheet_state(ctx)["rows"]
    assert len(rows) == 3 and all("대표자 개인카드" in x["basis"] for x in rows)
    assert {x["type_suggested"] for x in rows} == {"카과"}
    with pytest.raises(a.ActionError):
        a.personal_card_add(ctx, "가상법인", "x.docx", b64)
