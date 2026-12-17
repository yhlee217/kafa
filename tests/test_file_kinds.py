"""업무 비서 '파일 넣기' 1단계 — 이 PC 에서 파일 종류 알아보기(kafa/screen/file_kinds.py). 합성 자료만."""
import base64
import json

import openpyxl
import pytest

from kafa.screen import file_kinds as fk
from kafa.desk import Paths
from kafa.screen import assistant_actions as asst
from kafa.screen.server import Ctx
from tests.test_desk import _todo, _xlsx


def _sheet(path, rows, title="Sheet1"):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = title
    for r in rows:
        ws.append(r)
    wb.save(path)
    return path


def test_wehago_card_download_goes_to_intake_and_finds_client_in_file_name(tmp_path):
    p = tmp_path / "가나상사_2026카드.xlsx"
    _xlsx(p, [_todo(일자="10-03"), _todo(vendor="라마바약국", 일자="11-05", 합계=5500)])
    got = fk.detect(p, clients=["가나", "가나상사", "다온인쇄"])
    assert got["kind"] == "wehago_card" and got["rows"] == 2 and got["months"] == {"2026-10": 1, "2026-11": 1}
    assert [t["id"] for t in got["targets"]] == ["upload"] and got["client_hint"] == "가나상사"   # 가장 긴 이름
    one = tmp_path / "11월.xlsx"
    _xlsx(one, [_todo(일자="11-05")])
    assert [t["id"] for t in fk.detect(one)["targets"]] == ["upload", "compare_after"]   # 한 달이면 대조표 '고친 뒤'도


def test_answers_survey_and_upload_file_are_told_apart(tmp_path):
    from kafa.clients import write_template
    from kafa.io_wehago.schema import OUTPUT_HEADERS
    from kafa.lookup.ask import TITLE_TAIL
    ans = _sheet(tmp_path / "답.xlsx", [[f"다온인쇄{TITLE_TAIL}"], [], ["결제일", "결제처", "금액", "결제수단", "카드", "실제 구입처", "무엇을 구입"],
                                         ["2026-11-03", "네이버", 32000, "네이버페이", "", "합성마트", "사무용품"],
                                         ["2026-11-05", "쿠팡", 9900, "쿠팡", "", "", ""]])
    got = fk.detect(ans, clients=["다온인쇄"])
    assert got["kind"] == "pg_answers" and got["rows"] == 1 and got["client_hint"] == "다온인쇄"
    sv = write_template(tmp_path / "조사표.xlsx", ["가나상사", "다온인쇄"])
    assert fk.detect(sv)["kind"] == "survey"
    plain = _sheet(tmp_path / "아무표.xlsx", [["이름", "메모"], ["가나상사", "아무 글"]])   # 첫 칸만 보는 조사표 읽기에 걸리지 않게
    assert fk.detect(plain)["kind"] == "unknown"
    import xlwt
    wb = xlwt.Workbook()
    ws = wb.add_sheet("s")
    for j, h in enumerate(OUTPUT_HEADERS):
        ws.write(0, j, h)
    ws.write(1, 0, "2026-11-03")
    wb.save(str(tmp_path / "업로드.xls"))
    up = fk.detect(tmp_path / "업로드.xls")
    assert up["kind"] == "upload_xls" and not up["targets"] and "직접" in up["guide"]


def test_card_statement_offers_personal_card_and_pg_file(tmp_path):
    p = tmp_path / "이용내역.csv"
    p.write_text("이용일,가맹점명,이용금액\n2026-11-03,합성상점,12000\n2026-11-04,합성상점,-12000\n", encoding="utf-8")
    got = fk.detect(p)
    assert got["kind"] == "statement" and got["rows"] == 2 and "취소 1건" in got["lines"][0]
    assert [t["id"] for t in got["targets"]] == ["personal_card", "pg_file"] and got["ask"]
    assert not any(t["primary"] for t in got["targets"])                      # 매번 묻는다(기본안)


def test_basics_wehago_clients_scan_and_unknown(tmp_path):
    from tests.test_client_basics import B1, B2, CARD_A
    from kafa.screen.wehago_clients import SOURCE
    g = _sheet(tmp_path / "거래처등록.xlsx", [["코드", "거래처명", "사업자등록번호"], ["001", "합성상사", B1], ["002", "합성마트", B2]])
    assert fk.detect(g)["kind"] == "basics" and "거래처등록 일반" in fk.detect(g)["lines"][0]
    c = _sheet(tmp_path / "카드.xlsx", [["코드", "카드번호", "카드사"], ["1", CARD_A, "가상카드"]])
    assert fk.detect(c)["kind"] == "basics"
    j = tmp_path / "위하고_수임처정보.json"
    j.write_text(json.dumps({"source": SOURCE, "records": [{}, {}]}), encoding="utf-8")
    w = fk.detect(j)
    assert w["kind"] == "wehago_clients" and w["rows"] == 2 and not w["targets"]
    (tmp_path / "사진.jpg").write_bytes(b"\xff\xd8fake")
    assert fk.detect(tmp_path / "사진.jpg")["kind"] == "scan"
    (tmp_path / "깨짐.xlsx").write_bytes(b"not a workbook")
    assert fk.detect(tmp_path / "깨짐.xlsx")["kind"] == "unknown"


def test_assistant_file_api_reads_in_a_temp_folder_and_lists_clients(tmp_path):
    b = tmp_path / "kafa"
    Paths(b).ensure()
    (b / "1_받은자료" / "가나상사").mkdir(parents=True)
    ctx = Ctx(base=b)
    p = tmp_path / "가나상사_11월.xlsx"
    _xlsx(p, [_todo(일자="11-05")])
    r = asst.file(ctx, p.name, base64.b64encode(p.read_bytes()).decode())
    assert r["kind"] == "wehago_card" and r["client_hint"] == "가나상사" and "가나상사" in r["clients"]
    assert not list((b / "1_받은자료" / "가나상사").iterdir())                    # 알아보기만 — 넣지 않는다
    from kafa.assistant import AssistantError
    with pytest.raises(AssistantError):
        asst.file(ctx, "실행.exe", base64.b64encode(b"x").decode())
