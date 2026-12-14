"""위하고 기초정보 가져오기(거래처등록 일반 · 금융 · 카드, 회사등록, 계정과목) — 합성 값만."""
import base64

import openpyxl
import pytest

from kafa import client_basics as cb
from kafa import client_info as ci
from kafa.desk import Paths
from kafa.lookup import cards
from kafa.lookup.pg_auto import order_cards, pay_kind
from kafa.screen import actions as a
from kafa.screen.server import Ctx
from kafa.validate import valid_bizno

CARD_A = "9410123456781111"       # 합성 번호
CARD_B = "9410123456782222"
CARD_HIDDEN = "9410-****-****-3333"     # 앞 6자리가 가려져 쓸 수 없다


def _bizno(seed: int) -> str:
    n = seed
    while True:
        d = f"{n:010d}"
        if valid_bizno(d):
            return d
        n += 1


B1, B2 = _bizno(1234500000), _bizno(2234500000)


def _xlsx(path, rows, title="Sheet1"):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = title
    for r in rows:
        ws.append(r)
    wb.save(path)
    return path


def _ctx(tmp_path):
    base = tmp_path / "kafa"
    Paths(base).ensure()
    ctx = Ctx(base=base)
    a.client_save(ctx, "가상상사", {"client_type": "corporate"}, new=True)
    return ctx


def _send(ctx, *paths):
    return a.basics_import(ctx, "가상상사", [{"filename": p.name, "data": base64.b64encode(p.read_bytes()).decode()}
                                             for p in paths])


def test_card_tab_registers_cards_with_kind(tmp_path):
    ctx = _ctx(tmp_path)
    f = _xlsx(tmp_path / "거래처등록.xlsx", [["거래처등록 — 카드"], ["코드", "카드번호", "카드사", "구분"],
                                           ["99601", CARD_A, "가상카드", "신용카드"], ["99602", CARD_B, "가상카드", "체크카드"],
                                           ["99603", CARD_HIDDEN, "가상카드", "신용카드"]])
    r = _send(ctx, f)
    line = r["report"][0]
    assert line["kind"] == "카드" and len(line["added"]) == 2 and line["unusable"] == 1
    got = {c["number"]: c for c in cards.load_cards()["가상상사"]}
    assert got[CARD_A]["kind"] == "신용" and got[CARD_B]["kind"] == "체크" and got[CARD_A]["code"] == "99601"
    assert r["basics"]["card_kinds"] == {"신용": 1, "체크": 1}
    again = _send(ctx, f)["report"][0]                                     # 두 번 넣어도 겹치지 않는다
    assert again["added"] == [] and again["duplicates"] == 2


def test_card_file_without_known_headers_is_read_by_number_shape(tmp_path):
    ctx = _ctx(tmp_path)
    f = _xlsx(tmp_path / "목록.xlsx", [["번호칸", "이름칸", "결제"], [CARD_A, "법인 1", "미지급비용"], [CARD_B, "법인 2", "보통예금"]])
    line = _send(ctx, f)["report"][0]
    assert line["kind"] == "카드" and len(line["added"]) == 2
    got = {c["number"]: c.get("kind") for c in cards.load_cards()["가상상사"]}
    assert got == {CARD_A: "신용", CARD_B: "체크"}                           # 대변 미지급 → 신용, 보통예금 → 체크


def test_general_and_finance_tabs_are_stored_and_masked(tmp_path):
    ctx = _ctx(tmp_path)
    g = _xlsx(tmp_path / "일반.xlsx", [["코드", "거래처명", "사업자등록번호", "대표자명", "비고칸"],
                                      ["00101", "가상문구", B1, "홍길동", "x"], ["00102", "나상사", B2, "", ""]])
    fin = _xlsx(tmp_path / "금융.xlsx", [["코드", "계좌명", "금융기관", "계좌번호"], ["98001", "운영통장", "가상은행", "123-456-789012"]])
    rep = _send(ctx, g, fin)["report"]
    assert [x["kind"] for x in rep] == ["일반", "금융"]
    assert rep[0]["added"] == 2 and rep[0]["unknown"] == ["비고칸"]          # 못 쓴 칸은 이름만
    s = cb.summary("가상상사")
    assert s["일반"] == 2 and s["금융"] == 1
    assert B1 not in str(s) and "123456789012" not in str(s) and s["finance"][0]["account"].endswith("9012")
    assert cb.registered_name("가상상사", f"{B1[:3]}-{B1[3:5]}-{B1[5:]}") == "가상문구"
    assert cb.registered_name("다른곳", B1) == ""
    _xlsx(g, [["코드", "거래처명", "사업자등록번호"], ["00101", "가상문구(새이름)", B1]])
    assert _send(ctx, g)["report"][0]["updated"] == 1                        # 같은 코드는 새 값으로
    assert cb.registered_name("가상상사", B1) == "가상문구(새이름)"


def test_company_sheet_fills_only_blank_info(tmp_path):
    ctx = _ctx(tmp_path)
    ci.save("가상상사", {"tel": "02-111-1111"})
    f = _xlsx(tmp_path / "회사등록.xlsx", [["사업자등록번호", B1, "대표자명", "홍길동"], ["사업장주소", "가상시 가상로 1"],
                                         ["전화번호", "02-999-9999"]])
    line = _send(ctx, f)["report"][0]
    assert line["kind"] == "회사" and "전화번호" in line["differ"]
    info = ci.get("가상상사")
    assert info["tel"] == "02-111-1111" and info["ceo"] == "홍길동" and info["bizno"]


def test_account_chart_goes_to_client_accounts(tmp_path):
    from kafa import client_accounts
    ctx = _ctx(tmp_path)
    f = _xlsx(tmp_path / "계정.xlsx", [["코드", "계정과목명", "차대구분", "사용여부"], [811, "복리후생비", "차변", "사용"],
                                      [899, "촬영비", "차변", "사용"]], title="계정과목")
    line = _send(ctx, f)["report"][0]
    assert line["kind"] == "계정과목" and line["read"] == 2
    assert 899 in {int(k) for k in client_accounts.load("가상상사")["accounts"]}


def test_unknown_file_reports_header_names_only(tmp_path):
    ctx = _ctx(tmp_path)
    f = _xlsx(tmp_path / "기타.xlsx", [["날짜", "메모"], ["2026-11-01", "아무거나"]])
    line = _send(ctx, f)["report"][0]
    assert line["error"] and "아무거나" not in str(line)


def test_bad_file_type_and_missing_client(tmp_path):
    ctx = _ctx(tmp_path)
    with pytest.raises(a.ActionError):
        a.basics_import(ctx, "가상상사", [{"filename": "x.pdf", "data": ""}])
    with pytest.raises(a.ActionError):
        a.basics_import(ctx, "없는곳", [{"filename": "x.xlsx", "data": ""}])


def test_remove_and_rename_follow_the_client(tmp_path):
    ctx = _ctx(tmp_path)
    _send(ctx, _xlsx(tmp_path / "일반.xlsx", [["코드", "거래처명", "사업자등록번호"], ["00101", "가상문구", B1]]))
    a.rename_client(ctx, "가상상사", "가상상사2")
    assert cb.get("가상상사2")["일반"] and not cb.get("가상상사")
    r = a.remove_client(ctx, "가상상사2")
    assert "위하고 기초정보" in r["removed"] and not cb.get("가상상사2")


def test_sheet_shows_registered_name_for_blank_vendor(tmp_path):
    from types import SimpleNamespace

    from kafa.desk import sheet_row
    from kafa.rules.models import Verdict
    cb.upsert("가상상사", "일반", [{"code": "1", "name": "가상문구", "bizno": B1}])
    src = SimpleNamespace(거래처="", 사업자등록번호=B1, 연도="2026", 일자="11-02", 합계="1000", 업태="", 종목="", 품명="",
                          유형="카과", 차변계정="", 전표상태="", raw_index=3)
    c = SimpleNamespace(skipped=False, source=src, 판정유형=Verdict.UNRESOLVED, needs_review=False, reversal_applied=False,
                        차변계정코드=None, 대변계정코드=None, 추천근거="", 판정근거=[], review_reasons=[], 신뢰도=None, 유형코드=None)
    row = sheet_row("가상상사", "가상상사/11월.xlsx", c, {})
    assert row.vendor == "가상문구 (거래처등록)"


def test_card_order_prefers_hint_then_pay_kind():
    from types import SimpleNamespace
    pool = [{"number": CARD_A, "kind": "신용"}, {"number": CARD_B, "kind": "체크"}, {"number": "9410123456784444"}]
    t = SimpleNamespace(card_hint="", pay="체크")
    assert [c["number"][-4:] for c in order_cards(pool, t)] == ["2222", "4444", "1111"]
    t = SimpleNamespace(card_hint="1111", pay="체크")
    assert order_cards(pool, t)[0]["number"] == CARD_A                       # 이용내역 뒤 4자리가 먼저
    t = SimpleNamespace(card_hint="", pay="")
    assert [c["number"] for c in order_cards(pool, t)] == [c["number"] for c in pool]
    assert pay_kind("미지급비용") == "신용" and pay_kind("보통예금") == "체크" and pay_kind("인출금") == ""


def _download(path, credit):
    from kafa.io_wehago.schema import INPUT_COLUMNS
    row = ["2026", "03-15", "A", "토스페이먼츠", "법인", "", 20000, 2000, 0, 22000, "공제", "", "", "카과", "", credit, "",
           "미추천", "222-22-22227"]
    return _xlsx(path, [INPUT_COLUMNS, row])


def test_pay_kind_reaches_lookup_targets(tmp_path):
    from types import SimpleNamespace

    from kafa.io_wehago.reader import read_download_xlsx
    from kafa.lookup.pg_file import read_rows
    ctx = _ctx(tmp_path)
    folder = ctx.base / "1_받은자료" / "가상상사"
    folder.mkdir(parents=True, exist_ok=True)
    f = _download(folder / "11월.xlsx", "보통예금")
    rows, _ = read_rows(f)
    assert rows[0].pay == "체크"                                             # 대행사 조회 '파일로 한꺼번에'
    ri = read_download_xlsx(f)[0].raw_index
    t = SimpleNamespace(file="가상상사/11월.xlsx", row=ri, pay="")
    gone = SimpleNamespace(file="가상상사/없는파일.xlsx", row=0, pay="")
    a._fill_pay(ctx, [t, gone])                                              # 전표 검토의 대행사 건 — 받은자료 원본의 대변으로
    assert t.pay == "체크" and gone.pay == ""
