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
    assert got == {CARD_A: None, CARD_B: None}                               # 어느 칸인지 모르면 신용 · 체크를 짐작하지 않는다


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


# ── 2026-12-14 검토에서 나온 것 ──

def test_vendor_list_is_never_taken_as_company_info(tmp_path):
    ctx = _ctx(tmp_path)
    ci.save("가상상사", {"tel": "02-111-1111"})
    f = _xlsx(tmp_path / "거래처등록_일반.xlsx", [["코드", "거래처명", "사업자등록번호", "대표자명", "업태", "종목", "주소", "전화번호"],
                                                ["00101", "가상문구", B1, "홍길동", "도소매", "문구", "가상시 1", "02-000-0000"]])
    line = _send(ctx, f)["report"][0]
    assert line["kind"] == "일반" and line["added"] == 1
    assert ci.get("가상상사") == {"tel": "02-111-1111"}                       # 수임처 기본 정보는 그대로


def test_vendor_list_with_bank_columns_stays_general(tmp_path):
    ctx = _ctx(tmp_path)
    f = _xlsx(tmp_path / "목록.xlsx", [["코드", "거래처명", "사업자등록번호", "은행", "계좌번호"], ["1", "가상문구", B1, "가상은행", "123-45-678"],
                                      ["2", "나상사", B2, "가상은행", "223-45-678"]])
    line = _send(ctx, f)["report"][0]
    assert line["kind"] == "일반" and cb.registered_name("가상상사", B1) == "가상문구"


def test_horizontal_company_sheet_reads_the_value_row(tmp_path):
    ctx = _ctx(tmp_path)
    f = _xlsx(tmp_path / "회사등록.xlsx", [["회사코드", "회사명", "사업자등록번호", "대표자명", "업태", "비고"],
                                         ["1001", "가상상사", B1, "홍길동", "제조", "메모"]])
    line = _send(ctx, f)["report"][0]
    info = ci.get("가상상사")
    assert line["kind"] == "회사" and info["ceo"] == "홍길동" and "비고" not in str(info) and "메모" not in str(info)


def test_company_vertical_does_not_take_the_next_label_as_value(tmp_path):
    ctx = _ctx(tmp_path)
    f = _xlsx(tmp_path / "회사.xlsx", [["사업자등록번호", B1], ["대표자명", "", "업태", "제조"], ["종목", "인쇄"]])
    _send(ctx, f)
    info = ci.get("가상상사")
    assert info.get("ceo") is None and info["biz_type"] == "제조" and info["biz_item"] == "인쇄"


def test_numeric_card_cells_are_not_trusted(tmp_path):
    ctx = _ctx(tmp_path)
    f = _xlsx(tmp_path / "카드.xlsx", [["코드", "카드번호", "카드사"], ["99601", 9410123456781111, "가상카드"], ["99602", CARD_B, "가상카드"]])
    line = _send(ctx, f)["report"][0]
    assert line["unusable"] == 1 and [c["number"] for c in cards.load_cards()["가상상사"]] == [CARD_B]


def test_csv_with_title_row_and_cp949(tmp_path):
    ctx = _ctx(tmp_path)
    f = tmp_path / "거래처등록_일반.csv"
    f.write_bytes(f"거래처등록 일반\n코드,거래처명,사업자등록번호\n00101,가상문구,{B1}\n".encode("cp949"))
    line = _send(ctx, f)["report"][0]
    assert line["kind"] == "일반" and line["added"] == 1
    c = tmp_path / "계정과목.csv"
    c.write_bytes("코드,계정과목명,차대구분\n811,복리후생비,차변\n".encode("utf-8"))
    line = _send(ctx, c)["report"][0]
    assert line["kind"] == "계정과목" and line["read"] == 1 and not line.get("error")   # CSV 계정과목도 받는다(위하고 계정과목 표 읽기 스크립트 — 2026-12-19)


def test_same_vendor_with_or_without_code_is_one_entry():
    cb.upsert("가상상사", "일반", [{"name": "가상문구", "bizno": B1}])
    r = cb.upsert("가상상사", "일반", [{"code": "101", "name": "가상문구", "bizno": B1}])
    assert r["added"] == 0 and r["updated"] == 1 and r["prev"] == 1 and r["missing"] == 0
    r = cb.upsert("가상상사", "일반", [{"code": "00101", "name": "가상문구"}])          # 글자 칸 '00101' = 숫자 칸 101
    assert r["added"] == 0 and len(cb.get("가상상사")["일반"]) == 1


def test_unknown_column_names_never_carry_values(tmp_path):
    ctx = _ctx(tmp_path)
    f = _xlsx(tmp_path / "기타.xlsx", [["날짜", "메모"], ["코드", "거래처", "가상실명상사", "900101-1234567"]])
    line = _send(ctx, f)["report"][0]
    assert "900101" not in str(line)


def test_sheet_name_wins_over_file_name():
    from kafa.client_basics import _name_kind, settings
    cfg = settings()
    assert _name_kind("일반", "거래처등록(일반,금융,카드).xlsx", cfg=cfg) == "일반"
    assert _name_kind("Sheet1", "한빛금융_계정과목.xlsx", cfg=cfg) == "계정과목"
    assert _name_kind("Sheet1", "거래처등록(일반,금융,카드).xlsx", cfg=cfg) == ""


def test_only_screen_and_review_sheet_read_the_basics_file():
    """기초정보(거래처 실명 · 사업자번호 · 계좌번호) — 화면과 전표 검토의 이름 채우기만. 추천 · 클로드는 읽지 않는다."""
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / "kafa"
    users = sorted(f.relative_to(root).as_posix() for f in root.rglob("*.py")
                   if "client_basics" in f.read_text(encoding="utf-8") and f.name != "client_basics.py")
    # recommend/host_picks.py 는 AI 에 보내기 전 가릴 이름(person_and_vendor_names)으로만 읽는다 — 처리 · 추천 결과에는 쓰지 않는다
    assert users and all(u.startswith("screen/") or u in ("desk.py", "assistant.py", "recommend/host_picks.py") for u in users), users
    from tests.test_client_info import _only_in_vendor_mask
    _only_in_vendor_mask(root, "client_basics")                           # 업무 비서는 거래처 이름을 '가리려고'만(보내지 않는다)


def test_wehago_card_export_headers_and_value_shape_note(tmp_path):
    """거래처등록 › 카드 엑셀(2026-12-19 실화면): 머리글 'Code' · '카드(가맹점)번호' · '사용' — 카드로 알아보고 읽는다.
    번호가 가려져 못 쓰면 값 **모양**만 알린다(숫자는 9 — 번호는 보이지 않음)."""
    ctx = _ctx(tmp_path)
    f = _xlsx(tmp_path / "거래처등록_20261219 (4).xlsx", [["Code", "카드(가맹점)번호", "사용"], ["99601", CARD_A, "사용"]])
    line = _send(ctx, f)["report"][0]
    assert line["kind"] == "카드" and len(line["added"]) == 1 and not line.get("error")
    assert cards.load_cards()["가상상사"][0]["code"] == "99601"
    g = _xlsx(tmp_path / "거래처등록_가림.xlsx", [["Code", "카드(가맹점)번호", "사용"], ["99602", "9410-****-****-3333", "사용"]])
    line = _send(ctx, g)["report"][0]
    assert line["kind"] == "카드" and line["unusable"] == 1 and line["shape"] == "9999-****-****-9999" and "3333" not in str(line)


def test_account_list_read_script_csv_becomes_the_client_chart(tmp_path):
    """위하고 계정과목및적요등록 표 읽기 스크립트(kafa/fetch/wehago_accounts.js) — 가짜 표에서 CSV(5자리 → 3자리 코드)를 받고,
    기초정보 가져오기가 그 CSV 를 수임처 계정표로 넣는다."""
    from pathlib import Path

    from tests.test_console_bridge import _browser
    js = (Path(__file__).resolve().parents[1] / "kafa" / "fetch" / "wehago_accounts.js").read_text(encoding="utf-8")
    pw, b = _browser()
    try:
        pg = b.new_page()
        pg.set_content("""<body><script>
  const rows = [{CD: '81100', NM: '복리후생비', GB: '판관', GB2: '', US: '1', RL: ''}, {CD: '52800', NM: '촬영비', GB: '제조', GB2: '', US: '1', RL: ''},
                {CD: '', NM: '', GB: '', GB2: '', US: '', RL: ''}];
  const dp = {getRowCount: () => rows.length, getValue: (r, f) => rows[r][f]};
  const g = {getColumns: () => [{fieldName: 'CD', header: {text: 'Code'}}, {fieldName: 'NM', header: {text: '계정과목'}},
             {fieldName: 'GB2', header: {text: '구분'}, visible: false}, {fieldName: 'GB', header: {text: '구분'}},
             {fieldName: 'US', header: {text: '사용'}}, {fieldName: 'RL', header: {text: '관계'}}], getDataSource: () => dp};
  const memo = {getColumns: () => [{fieldName: 'cd_acctit', header: {text: 'cd_acctit'}}, {fieldName: 'C', header: {text: 'Code'}},
                {fieldName: 'T', header: {text: '적요내용'}}], getDataSource: () => ({getRowCount: () => 1, getValue: () => '1'})};
  window.Grids = {getActiveGrid: () => memo, _all: [memo, g]};   // 2026-12-20 실화면: 지금 쓰는 표가 오른쪽 적요 표 — 머리글로 계정 목록을 찾는다
  window.got = null; const real = URL.createObjectURL;
  URL.createObjectURL = (blob) => { blob.text().then((t) => { window.got = t; }); return 'blob:x'; };
  HTMLAnchorElement.prototype.click = function () { window.fname = this.download; };
</script></body>""")
        pg.evaluate(js)
        pg.wait_for_function("window.got !== null")
        text, fname = pg.evaluate("window.got"), pg.evaluate("window.fname")
    finally:
        b.close()
        pw.stop()
    assert fname.startswith("계정과목및적요등록_") and fname.endswith(".csv")
    assert text.splitlines()[0].lstrip("\ufeff") == "코드,계정과목,구분,사용,관계" and "811,복리후생비,판관" in text and "528,촬영비,제조" in text
    ctx = _ctx(tmp_path)
    f = tmp_path / fname
    f.write_text(text, encoding="utf-8")
    line = _send(ctx, f)["report"][0]
    assert line["kind"] == "계정과목" and line["read"] == 2 and not line.get("error")
    from kafa import client_accounts
    acc = client_accounts.load("가상상사")["accounts"]
    assert set(acc) == {811, 528} and "촬영비" in acc[528]


def test_reread_reports_what_was_there_and_what_is_missing(tmp_path):
    """다시 읽으면 전에 몇 건이었고 이번 표에 없는 것이 몇 건인지(지우지는 않는다) — 화면이 색 · 풍선 글로 보인다(2026-12-20 사용자)."""
    ctx = _ctx(tmp_path)
    g = _xlsx(tmp_path / "일반.xlsx", [["코드", "거래처명", "사업자등록번호"], ["00101", "가상문구", B1], ["00102", "나상사", B2]])
    first = _send(ctx, g)["report"][0]
    assert first["prev"] == 0 and first["missing"] == 0 and first["added"] == 2
    _xlsx(g, [["코드", "거래처명", "사업자등록번호"], ["00101", "가상문구", B1]])
    again = _send(ctx, g)["report"][0]
    assert again["prev"] == 2 and again["missing"] == 1 and again["added"] == 0
    assert cb.summary("가상상사")["일반"] == 2                                  # 빠진 것도 남는다
    c = _xlsx(tmp_path / "카드.xlsx", [["코드", "카드(사)명", "카드번호", "구분"], ["99601", "가상카드", CARD_A, "신용"], ["99602", "나카드", CARD_B, "체크"]])
    _send(ctx, c)
    _xlsx(c, [["코드", "카드(사)명", "카드번호", "구분"], ["99601", "가상카드", CARD_A, "신용"]])
    line = _send(ctx, c)["report"][0]
    assert line["kind"] == "카드" and line["prev"] == 2 and line["missing"] == 1 and line["added"] == []


def test_account_chart_reports_rows_read_and_why_lines_were_left_out(tmp_path):
    """계정과목 — 표에서 읽은 줄 · 계정표에 든 수 · 뺀 줄(코드 없음 · 미사용 · 같은 코드)을 알린다. 다시 읽으면 늘고 준 것."""
    ctx = _ctx(tmp_path)
    head = ["코드", "계정과목명", "차대구분", "사용여부"]
    f = _xlsx(tmp_path / "계정.xlsx", [head, [811, "복리후생비", "차변", "사용"], [813, "접대비", "차변", "사용"], [814, "통신비", "차변", "미사용"],
                                      ["", "합계", "", ""], [811, "복리후생비", "차변", "사용"]], title="계정과목")
    line = _send(ctx, f)["report"][0]
    assert line["read"] == 2 and line["rows"] == 5 and line["added"] == 2 and line["prev"] == 0
    assert line["skipped"] == {"no_code": 1, "unused": 1, "same_code": 1}
    _xlsx(f, [head, [811, "복리후생비", "차변", "사용"], [815, "수도광열비", "차변", "사용"]], title="계정과목")
    line = _send(ctx, f)["report"][0]
    assert line["prev"] == 2 and line["added"] == 1 and line["missing"] == 1 and "skipped" not in line


def test_grid_probe_script_prints_shapes_not_values():
    """위하고 표 진단 스크립트 — 칸 이름 · 줄 수 · 접고 펴는 표의 자손 수 · 짧은 칸 값마다 줄 수만. 이름 같은 긴 값은 찍지 않는다."""
    from pathlib import Path

    from tests.test_console_bridge import _browser
    js = (Path(__file__).resolve().parents[1] / "kafa" / "fetch" / "wehago_grid_probe.js").read_text(encoding="utf-8")
    pw, b = _browser()
    try:
        pg = b.new_page()
        pg.set_content("""<body><div class="realgrid_z" id="GRID_TOP" style="width:300px;height:100px"></div><script>
  const rows = [{CD: '80000', NM: '판매관리비가상이름', US: '1', WHO: '홍길동'}, {CD: '81100', NM: '복리후생비가상이름', US: '1', WHO: '김가상'}, {CD: '81300', NM: '접대비가상이름', US: '0', WHO: '이가'}];
  const dp = {getRowCount: () => 1, getValue: (r, f) => rows[r][f], getChildren: (p) => (p === -1 ? [0] : p === 0 ? [1, 2] : [])};
  const g = {getColumns: () => [{fieldName: 'CD', header: {text: 'Code'}}, {fieldName: 'NM', header: {text: '계정과목'}}, {fieldName: 'US', header: {text: '사용'}}, {fieldName: 'WHO', header: {text: '카드사용자'}}],
             getDataSource: () => dp, getItemCount: () => 1};
  window.Grids = {getActiveGrid: () => g};
  window.logs = []; const old = console.log; console.log = (...a) => { window.logs.push(a.join(' ')); };
</script></body>""")
        pg.evaluate(js)
        text = "\n".join(pg.evaluate("window.logs"))
    finally:
        b.close()
        pw.stop()
    assert "[kafa 진단]" in text and "표 부품: 1개" in text and "줄 1" in text and "맨 윗단 1" in text
    assert "Code=CD" in text and "계정과목=NM" in text and "'사용' 값마다 줄 수: 1×1" in text
    assert "가상이름" not in text and "홍길동" not in text and "김가상" not in text and "이가" not in text


def test_helper_push_does_not_replace_a_chart_with_a_much_smaller_read(tmp_path):
    """도우미가 덜 읽은 계정 목록(2026-12-20 실화면 '10개만')으로 지금 계정표를 덮지 않는다 — 그 표는 넣지 않고 까닭을 결과에."""
    from kafa import client_accounts
    ctx = _ctx(tmp_path)
    full = [[str(c * 100), f"가상계정{c}", "경비", "사용", ""] for c in range(801, 841)]
    heads = ["Code", "계정과목", "구분", "사용", "관계"]
    r = a.basics_push(ctx, "가상상사", [{"name": "계정과목", "heads": heads, "rows": full}], {"name": "가상상사"})
    assert r["report"][0]["read"] == 40 and r["report"][0]["grid_rows"] == 40
    few = full[:10]
    g = [{"name": "일반", "heads": ["Code", "거래처명", "사업자등록번호"], "rows": [["00101", "가상문구", B1]]}]
    r = a.basics_push(ctx, "가상상사", g + [{"name": "계정과목", "heads": heads, "rows": few}], {"name": "가상상사"})
    acc = next(x for x in r["report"] if x["kind"] == "계정과목")
    assert "바꾸지 않았습니다" in acc["error"] and "(40개)" in acc["error"] and "(10개)" in acc["error"]
    assert len(client_accounts.load("가상상사")["accounts"]) == 40                   # 그대로
    assert next(x for x in r["report"] if x["kind"] == "일반")["added"] == 1           # 다른 표는 넣는다
    with pytest.raises(a.ActionError, match="바꾸지 않았습니다"):                      # 계정과목만 보냈으면 오류로
        a.basics_push(ctx, "가상상사", [{"name": "계정과목", "heads": heads, "rows": few}], {"name": "가상상사"})


def test_hand_added_cards_are_not_counted_as_missing_from_wehago():
    """직접 넣은 카드 · 이용내역 카드(거래처 코드 없음)는 위하고 표에 없어도 '빠짐'으로 세지 않는다(반박 검토)."""
    cards.add_card("가상상사", CARD_B, "직접 넣은 카드")
    r = cards.upsert_many("가상상사", [{"number": CARD_A, "label": "가상카드", "code": "99601"}])
    assert r["missing"] == 0 and r["prev"] == 1
    r = cards.upsert_many("가상상사", [])
    assert r["missing"] == 1                                                              # 위하고에서 가져왔던 카드는 센다


@pytest.mark.parametrize("how", ["fiber", "poke"])
def test_account_script_finds_the_left_list_not_in_the_grid_registry(how):
    """2026-12-20 실화면 진단: 표 그릇 Lgrid · R_Top_grid · R_Down_grid, 꾸러미(Grids)에는 '지금 쓰는 표'(적요)만 —
    계정 목록은 그릇의 화면 부품(React)에서 찾거나, 그릇을 눌러 '지금 쓰는 표'로 만들어 읽는다."""
    from pathlib import Path

    from tests.test_console_bridge import _browser
    js = (Path(__file__).resolve().parents[1] / "kafa" / "fetch" / "wehago_accounts.js").read_text(encoding="utf-8")
    pw, b = _browser()
    try:
        pg = b.new_page()
        pg.set_content("""<body><div id="Lgrid" class="realgrid_z" style="width:300px;height:200px"><canvas width="300" height="200"></canvas></div>
<div id="R_Top_grid" class="realgrid_z" style="width:300px;height:100px"></div><script>
  const rows = [{CD: '81100', NM: '복리후생비'}, {CD: '81300', NM: '접대비'}];
  const g = {getColumns: () => [{fieldName: 'CD', header: {text: 'Code'}}, {fieldName: 'NM', header: {text: '계정과목'}}],
             getDataSource: () => ({getRowCount: () => rows.length, getValue: (r, f) => rows[r][f]})};
  const memo = {getColumns: () => [{fieldName: 'C', header: {text: 'Code'}}, {fieldName: 'T', header: {text: '적요내용'}}],
                getDataSource: () => ({getRowCount: () => 1, getValue: () => '1'})};
  let act = memo;
  window.Grids = {getActiveGrid: () => act};
  const box = document.getElementById('Lgrid');
  if ('__HOW__' === 'fiber') box['__reactFiber$x1'] = {stateNode: box, memoizedProps: {}, return: {stateNode: {gridView: g}, memoizedProps: {}, return: null}};
  else box.addEventListener('mousedown', () => { act = g; });
  window.got = null;
  URL.createObjectURL = (blob) => { blob.text().then((t) => { window.got = t; }); return 'blob:x'; };
  HTMLAnchorElement.prototype.click = function () {};
</script></body>""".replace("__HOW__", how))
        pg.evaluate(js)
        pg.wait_for_function("window.got !== null", timeout=5000)
        text = pg.evaluate("window.got")
    finally:
        b.close()
        pw.stop()
    assert "811,복리후생비" in text and "813,접대비" in text


def test_wehago_use_column_zero_is_not_unused(tmp_path):
    """2026-12-20 실화면 진단: 위하고 계정과목 표의 '사용' 칸이 839줄 모두 0 — '0 = 미사용'으로 빼면 계정이 거의 다 빠졌다(한 수임처 10개만).
    0 · 1 은 미사용으로 보지 않고, 미사용 글자만 뺀다. 모든 줄이 미사용 글자면 그 칸은 믿지 않는다."""
    ctx = _ctx(tmp_path)
    heads = ["Code", "계정과목", "구분", "사용", "관계"]
    rows = [[str(c * 100), f"가상계정{c}", "경비", "0" if c % 7 else "1", ""] for c in range(801, 841)]
    r = a.basics_push(ctx, "가상상사", [{"name": "계정과목", "heads": heads, "rows": rows}], {"name": "가상상사"})
    line = r["report"][0]
    assert line["read"] == 40 and "skipped" not in line and line["grid_rows"] == 40
    from kafa.io_wehago.account_sheet import parse_chart
    f = _xlsx(tmp_path / "계정.xlsx", [["코드", "계정과목명", "사용여부"], [811, "복리후생비", "미사용"], [813, "접대비", "미사용"]], title="계정과목")
    assert len(parse_chart(f)["accounts"]) == 2                                   # 모두 미사용이면 그 칸은 믿지 않는다


def test_empty_vendor_tab_is_zero_not_an_error(tmp_path):
    """도우미가 기다리고 다시 읽어도 빈 탭(통장 없는 곳 등) — 오류가 아니라 0, 있던 것은 그대로(2026-12-20 실화면 '읽은 줄이 없습니다')."""
    ctx = _ctx(tmp_path)
    g = {"name": "일반", "heads": ["Code", "거래처명", "사업자등록번호"], "rows": [["00101", "가상문구", B1]]}
    fin = {"name": "금융", "heads": ["Code", "거래처명", "계좌번호"], "rows": []}
    r = a.basics_push(ctx, "가상상사", [g, fin], {"name": "가상상사"})
    lines = {x["kind"]: x for x in r["report"]}
    assert lines["일반"]["added"] == 1 and lines["금융"] == {"file": "", "sheet": "금융", "kind": "금융", "read": 0, "added": 0,
                                                          "updated": 0, "missing": 0, "empty": True}
    assert not any("금융" in f for f in r["files"])
    r = a.basics_push(ctx, "가상상사", [fin, {"name": "카드", "heads": ["Code", "카드(사)명"], "rows": [["", ""]]}], {"name": "가상상사"})
    assert r["ok"] and [x["kind"] for x in r["report"]] == ["금융", "카드"] and r["report"][1]["added"] == []


def test_store_is_json_cached_and_old_yaml_is_moved_once(tmp_path, monkeypatch):
    """2026-12-20 사용자 '로딩이 너무 길어졌다' — 거래처 수천 건이면 YAML 읽기가 수십 초. JSON 으로 두고 파일이 그대로면 다시 읽지 않는다.
    예전 YAML 은 처음 한 번 옮기고 .bak 으로 남긴다."""
    import yaml
    monkeypatch.setattr(cb, "basics_path", lambda: tmp_path / "wehago_basics.json")
    (tmp_path / "wehago_basics.yaml").write_text(yaml.safe_dump({"clients": {"가상상사": {"일반": [{"code": "101", "name": "가상문구", "bizno": B1}]}}},
                                                               allow_unicode=True), encoding="utf-8")
    assert cb.counts() == {"가상상사": {"일반": 1, "금융": 0}}
    assert (tmp_path / "wehago_basics.json").exists() and (tmp_path / "wehago_basics.yaml.bak").exists()
    assert not (tmp_path / "wehago_basics.yaml").exists()
    calls = []
    real = cb.json if hasattr(cb, "json") else None
    import json
    orig = json.loads
    monkeypatch.setattr(json, "loads", lambda *a, **k: calls.append(1) or orig(*a, **k))
    cb.counts(); cb.get("가상상사"); cb.registered_name("가상상사", B1)
    assert not calls                                                              # 그대로면 다시 읽지 않는다
    cb.upsert("가상상사", "금융", [{"code": "98001", "name": "가상통장", "account_no": "123-456"}])
    assert cb.counts()["가상상사"] == {"일반": 1, "금융": 1}
    d = cb.load_all()
    d["가상상사"]["일반"].clear()                                                    # 고쳐 쓸 사본 — 기억해 둔 것은 그대로
    assert cb.counts()["가상상사"]["일반"] == 1 and real is None


def test_concurrent_writers_and_readers_never_lose_other_clients(tmp_path, monkeypatch):
    """여러 일이 동시에 기초정보를 읽고 쓰면(표마다 넘기기 · 화면 새로 그리기) 빈 것을 저장해 다른 수임처 것이 사라질 수 있었다(반박 검토)."""
    import threading
    monkeypatch.setattr(cb, "basics_path", lambda: tmp_path / "wehago_basics.json")
    names = [f"가상{i}" for i in range(8)]
    errors = []

    def writer(n):
        try:
            for j in range(15):
                cb.upsert(n, "일반", [{"code": f"{j:05d}", "name": f"가상거래처{j}"}])
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    def reader():
        for _ in range(200):
            cb.counts(); cb.get("가상0")
    ts = [threading.Thread(target=writer, args=(n,)) for n in names] + [threading.Thread(target=reader) for _ in range(3)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert not errors
    assert cb.counts() == {n: {"일반": 15, "금융": 0} for n in names}


def test_tab_with_names_but_empty_numbers_is_zero_not_an_error(tmp_path):
    """2026-12-20 사용자: 통장 · 카드를 읽었는데 값이 비고 이름만 있으면 아예 못 가져왔다 — 그 칸(카드번호 · 계좌번호)은 알아봤고 값만 비었으면 0건.
    칸 이름을 못 알아본 것 · 번호가 가려진 것은 그대로 까닭을 알린다."""
    ctx = _ctx(tmp_path)
    card = {"name": "카드", "heads": ["Code", "카드(사)명", "카드(가맹점)번호", "구분"], "rows": [["99601", "가상카드", "", ""], ["99602", "나카드", "", ""]]}
    fin = {"name": "금융", "heads": ["Code", "거래처명", "금융기관", "계좌번호"], "rows": [["98001", "", "가상은행", ""]]}   # 계좌번호 · 이름 없이 은행만
    r = a.basics_push(ctx, "가상상사", [card, fin], {"name": "가상상사"})
    lines = {x["kind"]: x for x in r["report"]}
    assert lines["카드"]["empty"] and lines["카드"]["read"] == 0 and lines["카드"]["blank_rows"] == 2 and not lines["카드"].get("error")
    assert lines["금융"]["empty"] and lines["금융"]["read"] == 0 and not lines["금융"].get("error")
    masked = {"name": "카드", "heads": ["Code", "카드(사)명", "카드(가맹점)번호"], "rows": [["99601", "가상카드", "9410-****-****-1111"]]}
    r = a.basics_push(ctx, "가상상사", [masked], {"name": "가상상사"})
    assert r["report"][0].get("unusable") or r["report"][0].get("error")              # 가려진 번호 — 까닭을 알린다(0건으로 덮지 않음)
