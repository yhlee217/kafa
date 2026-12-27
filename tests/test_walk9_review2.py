"""전체 시스템 아홉 번째 — 중간(화면 · 메시지) · 낮음 고침의 반박 검토 뒤 고침(2026-12-27). 합성 값만."""
import base64
import runpy
from pathlib import Path

import openpyxl
import pytest

from kafa.desk import Paths, prepare
from kafa.lookup.pg_file import FileRow
from kafa.screen import actions as a
from kafa.screen.server import Ctx, sheet_state

ROOT = Path(__file__).resolve().parents[1]
MAKE_DEMO = runpy.run_path(str(ROOT / "tools" / "make_demo.py"))["make_demo"]


def _ctx(tmp_path):
    base = tmp_path / "kafa"
    Paths(base).ensure()
    return Ctx(base=base), base


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir()


@pytest.fixture
def demo(tmp_path, monkeypatch, home):
    from kafa import progress as pg
    monkeypatch.setattr(pg, "default_period", lambda today=None: "2026-11")
    base = tmp_path / "kafa"
    MAKE_DEMO(base)
    Paths(base).ensure()
    prepare(base)
    return Ctx(base=base, opener=lambda p: None), base


# ── 중간 ①: 자리 말 겹침 줄이기가 보통 글을 먹지 않는다 ──

@pytest.mark.parametrize("text", [
    "가상오일(주) 주유비는 차량유지비로",
    "(판) 판매촉진비는 판매촉진비로",
    "(제) 제조경비는 그대로",
    "(주)주유소 영수증",
])
def test_masked_note_keeps_ordinary_parenthesis_words(text):
    from kafa.recommend.host_picks import clean_note_report
    sent, _ = clean_note_report(text, "가상상사")
    assert sent == text


def test_masked_note_still_collapses_the_doubled_role_word():
    from kafa.recommend.host_picks import clean_note_report
    sent, _ = clean_note_report("가상길동 대표가 산 커피는 접대비", "가상상사", people={"가상길동": "(대표)"})
    assert sent == "(대표)가 산 커피는 접대비"
    sent, _ = clean_note_report("가상길동 대표이사가 산 커피", "가상상사", people={"가상길동": "(대표)"})
    assert "(대표)이사" not in sent                                        # 뒤에 낱말이 이어지면 줄이지 않는다


# ── 중간 ②: 파일 이름보다 카드 — 카드사 이름은 수임처 이름이 아니다 ──

def test_file_name_does_not_win_over_cards_of_another_client(tmp_path, home, monkeypatch):
    from kafa.lookup import cards
    ctx, _ = _ctx(tmp_path)
    a.client_save(ctx, "(주)하나", {"client_type": "corporate"}, new=True)
    a.client_save(ctx, "새봄식당", {"client_type": "individual"}, new=True)
    monkeypatch.setattr(cards, "load_cards", lambda: {"새봄식당": [{"number": "9410000000001111"}]})
    rows = [FileRow(row=1, date="2026-11-03", amount=11000, vendor="가짜가게", card_hint="1111")]
    who, note = a._rows_client_guess(ctx, rows, "하나카드_이용내역_11월.xlsx")
    assert who == "새봄식당" and note == ""                               # 카드사 이름은 수임처 이름이 아니다 — 카드 주인
    assert a._file_name_client(ctx, "하나카드_이용내역_11월.xlsx") == ""
    who, note = a._rows_client_guess(ctx, rows, "(주)하나_11월.xlsx")
    assert who == "" and "골라 주세요" in note and "새봄식당" in note       # 이름과 카드가 다르면 짐작하지 않는다
    who, note = a._rows_client_guess(ctx, [FileRow(row=1, date="2026-11-03", amount=11000, vendor="가짜가게")], "(주)하나_11월.xlsx")
    assert who == "(주)하나" and note == ""                               # 카드가 없으면 파일 이름
    monkeypatch.setattr(cards, "load_cards", lambda: {"(주)하나": [{"number": "9410000000001111"}]})
    assert a._rows_client_guess(ctx, rows, "(주)하나_11월.xlsx") == ("(주)하나", "")


def test_pg_file_entry_keeps_note_and_does_not_link_on_conflict(tmp_path, home, monkeypatch):
    from kafa.lookup import cards
    ctx, _ = _ctx(tmp_path)
    a.client_save(ctx, "(주)하나", {"client_type": "corporate"}, new=True)
    monkeypatch.setattr(cards, "load_cards", lambda: {"새봄식당": [{"number": "9410000000001111"}]})
    rows = [FileRow(row=1, date="2026-11-03", amount=11000, vendor="토스페이먼츠(주)", card_hint="1111")]
    f = a._pg_file_entry(ctx, "(주)하나_11월.xlsx", "카드사 이용내역", rows, "")
    assert f["guess"] == "" and "골라 주세요" in f["guess_note"]
    assert all(t.client == "" for t in f["targets"])
    assert a._file_found_in_sheet(ctx, f, [{"key": t.key, "date": t.date, "amount": t.amount, "site": t.site, "status": ""}
                                           for t in f["targets"]]) == {}


# ── 중간 ③: 맞지 않은 주문은 까닭을 건마다 ──

def _item(key, date, amount, site="네이버페이"):
    return {"key": key, "date": date, "amount": amount, "site": site}


def test_unmatched_orders_say_why():
    from kafa.lookup.orders import match_orders
    orders = [{"date": "2026-11-03", "amount": 5000, "app": "네이버페이"},      # 같은 금액 없음
              {"date": "2026-11-03", "amount": 7000, "app": "네이버페이"},      # 같은 금액이 열흘 뒤
              {"date": "2026-11-05", "amount": 9000, "app": "네이버페이"},      # 이 결제는 같은 날 주문이 가져감
              {"date": "2026-11-04", "amount": 9000, "app": "네이버페이"}]
    items = [_item("k1", "2026-11-13", 7000), _item("k2", "2026-11-05", 9000)]
    res = match_orders(orders, items, max_days=2)
    why = {(o["date"], o["amount"]): w for o, w in zip(res["unmatched"], res["unmatched_why"])}
    assert why[("2026-11-03", 5000)] == {"why": "none"}
    assert why[("2026-11-03", 7000)] == {"why": "far", "days": 10}
    assert why[("2026-11-04", 9000)] == {"why": "taken"}
    assert res["max_days"] == 2


def test_orders_match_action_carries_reasons(demo, monkeypatch):
    from kafa.lookup import orders as od
    ctx, _ = demo
    monkeypatch.setattr(od, "match_orders", lambda got, items, **k: {
        "matched": [], "ambiguous": [], "missing": [], "card_apps": ["네이버페이"], "max_days": 2,
        "unmatched": [{"date": "2026-11-03", "amount": 7000}, {"date": "2026-11-04", "amount": 5000}],
        "unmatched_apps": ["", ""], "other_app": [False, False],
        "unmatched_why": [{"why": "far", "days": 10}, {"why": "none"}]})
    client = next(r["client"] for r in sheet_state(ctx)["rows"] if r["client"] and a._app_order_rows(ctx, r["client"]))
    r = a.pg_orders_preview(ctx, client, text="2026.11.03 가짜가게 7,000원")
    assert r["unmatched_why"] == {"far": 1, "none": 1} and r["max_days"] == 2
    assert r["unmatched_orders"][0]["why"] == "far" and r["unmatched_orders"][0]["days"] == 10


# ── 낮음 ⑤: 가져오기 되돌리기로 지운 곳 — 돌아온 것을 그대로 ──

def test_restore_after_import_undo_lists_what_came_back(tmp_path, home):
    ctx, _ = _ctx(tmp_path)
    p = tmp_path / "s.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["수임처 이름", "개인/법인", "직원 있나요?", "업종(선택)", "비고(선택)"])
    ws.append(["새봄식당", "개인", "없음", "", ""])
    wb.save(p)
    a.import_survey(ctx, "s.xlsx", base64.b64encode(p.read_bytes()).decode())
    a.import_undo(ctx)
    grp = next(i for i in a.trash_list(ctx)["items"] if i.get("kind") == "수임처")
    r = a.trash_restore(ctx, grp["id"])
    note = r["note"]
    # 열 번째 써 보기 중간: 돌아온 것은 머리 줄(parts)에만, 알림 줄은 돌아오지 않은 것만 — '가져올 때 넣은 것만'은 실제와 반대였다
    assert "가져올 때 넣은 것만" not in note
    assert "조사표 속성" in r["parts"] and "받은자료 폴더만" not in note
    assert "기본 정보" not in note                                          # 기본 정보가 없던 곳 — 다시 적으라 하지 않는다


# ── 낮음 ⑥: 업로드본 되살리기 — 나눈 업로드본과 검토 리포트를 따로 ──

def test_upload_restore_counts_parts_and_reports_apart(tmp_path):
    import xlwt
    ctx, base = _ctx(tmp_path)
    a.add_client_folder(ctx, "가상상사")
    d = base / "4_업로드본" / "가상상사" / "2026-11"
    d.mkdir(parents=True)
    for n in ("가상상사_11월_upload_part01.xls", "가상상사_11월_upload_part02.xls"):
        wb = xlwt.Workbook(encoding="cp949")
        ws = wb.add_sheet("업로드")
        ws.write(0, 0, "거래일자")
        ws.write(0, 1, "합계")
        ws.write(1, 0, "20261102")
        ws.write(1, 1, 11000)
        wb.save(str(d / n))
    (d / "가상상사_11월_upload_review.txt").write_text("x", encoding="utf-8")
    (d / "가상상사_11월_upload_review.csv").write_text("x", encoding="utf-8")
    a.remove_upload(ctx, "가상상사", "2026-11", "가상상사_11월_upload_part01.xls")
    it = next(x for x in a.trash_list(ctx)["items"] if x["sub"] == "업로드본")
    r = a.trash_restore(ctx, it["id"])
    assert "나머지 업로드본 1개 · 검토 리포트 2개도" in r["say"], r["say"]


# ── 낮음 ⑦: 찾은 가게 추천 — 지난번과 이번 전표 검토를 따로 센다 ──

def test_merchant_hint_counts_past_and_now_apart(demo, monkeypatch):
    from kafa.screen import reviewed_store
    from kafa.store import db as dbmod
    ctx, _ = demo
    rows = [{"key": "a.xlsx#2", "file": "a.xlsx", "row": 2, "client": "다온인쇄", "vendor": "토스페이먼츠(주)", "chosen": "", "suggested": "",
             "date": "2026-11-24", "total": "55000"}]
    for i in (3, 4):
        rows.append({"key": f"a.xlsx#{i}", "file": "a.xlsx", "row": i, "client": "다온인쇄", "vendor": "가짜철물",
                     "chosen": "(판)소모품비", "suggested": "", "date": f"2026-11-2{i}", "total": "32000"})
    reviewed_store.update(a._paths(ctx).internal, {"a.xlsx#3": "2026-11-23|32000", "a.xlsx#4": "2026-11-24|32000"})
    monkeypatch.setattr(dbmod.VoucherStore, "seed_records", lambda self, client: [("가짜철물", "", 830)])
    (a._paths(ctx).internal / "kafa.db").touch(exist_ok=True)
    got = a._merchant_hints(ctx, rows, {"a.xlsx#2": {"merchant": "가짜철물", "bizno": ""}})["a.xlsx#2"]
    assert (got["past_total"], got["past"], got["now_total"], got["now"]) == (1, 1, 2, 2), got
    assert got["total"] == 3 and got["count"] == 3


# ── 낮음 ⑧: 같은 달 환불로 취소된 간편결제는 세지 않는다 · 처리하기 전이면 그렇게 ──

def test_app_orders_skip_refund_pairs():
    from kafa.lookup.pg_file import app_order_rows, app_orders
    nv = "네이버파이낸셜(주)"
    rows = [FileRow(row=1, date="2026-11-03", amount=33000, vendor=nv),
            FileRow(row=2, date="2026-11-15", amount=-33000, vendor=nv),
            FileRow(row=3, date="2026-11-20", amount=12000, vendor=nv)]
    assert sum(app_orders(rows).values()) == 1
    assert [r.row for r, _ in app_order_rows(rows)] == [3]


def test_pg_file_state_says_whether_app_orders_are_in_the_sheet(demo):
    ctx, _ = demo
    nv = "네이버파이낸셜(주)"
    rows = [FileRow(row=1, date="2026-10-03", amount=4321, vendor=nv)]
    ctx.pg_file = a._pg_file_entry(ctx, "x.xlsx", "카드사 이용내역", rows, "")
    assert a.pg_file_state(ctx)["app_order_in_sheet"] == 0                # 전표 검토에 없는 건 — 처리하기 뒤에 물을 수 있다
    sheet = next(r for r in sheet_state(ctx)["rows"] if r["vendor"] == nv)
    from kafa.lookup.statements import normalize_amount, normalize_date
    rows = [FileRow(row=1, date=normalize_date(sheet["date"]), amount=int(normalize_amount(sheet["total"])), vendor=nv)]
    ctx.pg_file = a._pg_file_entry(ctx, "y.xlsx", "카드사 이용내역", rows, sheet["client"])
    assert a.pg_file_state(ctx)["app_order_in_sheet"] == 1


# ── 낮음 ⑨: 부가세 줄 — 확인 안 함 달은 수임처마다 ──

def test_vat_skip_months_are_per_client(tmp_path, home, monkeypatch):
    from kafa import client_info as ci
    from kafa import progress as pg
    monkeypatch.setattr(pg, "default_period", lambda today=None: "2026-11")
    ctx, _ = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {"client_type": "corporate"}, new=True)
    g = a.progress(ctx, "2026-11")["vat"][0]
    assert g["clients"] == 1 and g["skip_months"] == ["2026-10"]            # 한 곳이면 그 곳의 달
    a.client_save(ctx, "나라인쇄", {"client_type": "corporate"}, new=True)
    ci.save("나라인쇄", {"engaged": "해지", "terminated_on": "2026-11-15"})
    g = a.progress(ctx, "2026-11")["vat"][0]
    assert g["clients"] == 2 and g["skip_months"] == []                    # 여러 곳을 합친 달을 모두의 것처럼 적지 않는다
    assert g["skip_kinds"] == ["before", "after"]
    assert g["skip_by"] == {"가상상사": ["2026-10"], "나라인쇄": ["2026-10", "2026-12"]}
