"""간편결제 앱 주문내역 → 날짜 · 금액으로 간편결제 건에 맞추기(kafa/lookup/orders.py · actions.pg_orders_*). 합성 데이터만."""
import base64
import csv
import json

import openpyxl
import pytest

from kafa.lookup.orders import OrdersError, match_orders, read_orders
from kafa.screen import actions as a
from kafa.screen.server import sheet_state
from tests.test_pg_ask import _base


def _orders_xlsx(path, rows, title="쿠팡 주문목록 (2026-03-01 ~ 2026-03-31)"):
    wb = openpyxl.Workbook()
    ws = wb.active
    if title:
        ws.append([title])
        ws.append([])
    ws.append(["주문 번호", "주문일시", "상품명", "판매자명", "상품금액", "총결제금액", "주문상태"])
    for r in rows:
        ws.append(r)
    wb.save(path)
    return path


def _b64(path):
    return base64.b64encode(path.read_bytes()).decode()


def _answers(b):
    return json.loads((b / "_내부" / "client_answers.json").read_text(encoding="utf-8"))["answers"]


# ── 읽기 ──
def test_excel_header_aliases_group_by_order_number_and_cancel_rows(tmp_path):
    p = _orders_xlsx(tmp_path / "쿠팡_주문목록.xlsx", [
        ["A-1001", "2026-03-03 14:03", "합성 볼펜", "합성문구", 12000, 32000, "배송완료"],
        ["A-1001", "2026-03-03 14:03", "합성 공책", "합성문구", 20000, 32000, "배송완료"],   # 주문합계는 줄마다 되풀이 — 한 번만
        ["A-1002", "2026-03-09", "합성 컵", "합성상점", 8800, 8800, "취소완료"],
        ["A-1003", "2026-03-10", "합성 가위", "", 3000, None, "배송완료"],
        [None, "합계", None, None, 43800, None, None]])                                     # 합계 줄은 뺀다
    got = read_orders(p)
    assert got.how == "엑셀"
    assert [(o["date"], o["amount"], o["product"], o["merchant"], o["order_no"], o["app"]) for o in got] == [
        ("2026-03-03", 32000, "합성 볼펜 외 1건", "합성문구", "A-1001", "쿠팡"),
        ("2026-03-09", -8800, "합성 컵", "합성상점", "A-1002", "쿠팡"),
        ("2026-03-10", 3000, "합성 가위", "", "A-1003", "쿠팡")]


def test_items_without_order_total_are_summed_and_partial_cancel_is_its_own_order(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["상품주문번호", "결제일", "상품명", "스토어명", "결제금액", "처리상태"])
    ws.append(["N-1", "2026.03.03", "합성 볼펜", "합성스토어", 12000, "구매확정"])
    ws.append(["N-1", "2026.03.03", "합성 공책", "다른스토어", 20000, "구매확정"])
    ws.append(["N-1", "2026.03.04", "합성 자", "다른스토어", 1500, "반품"])
    ws.append(["", "2026.03.05", "합성 풀", "합성스토어", 2500, ""])
    path = tmp_path / "네이버페이_결제내역.xlsx"
    wb.save(path)
    got = read_orders(path)
    assert [(o["date"], o["amount"], o["product"], o["merchant"], o["app"]) for o in got] == [
        ("2026-03-03", 32000, "합성 볼펜 외 1건", "합성스토어 외 1곳", "네이버페이"),
        ("2026-03-04", -1500, "합성 자", "다른스토어", "네이버페이"),
        ("2026-03-05", 2500, "합성 풀", "합성스토어", "네이버페이")]


def test_csv_in_cp949_with_other_header_words(tmp_path):
    path = tmp_path / "orders.csv"
    with path.open("w", encoding="cp949", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["카카오페이 결제내역"])
        w.writerow(["거래일시", "사용처", "내용", "결제금액", "구분"])
        w.writerow(["2026-03-05 09:10:00", "합성카페", "아메리카노", "17,000원", "결제"])
        w.writerow(["2026-03-09 10:00:00", "합성카페", "케이크", "8,800", "결제취소"])
    got = read_orders(path)
    assert [(o["date"], o["amount"], o["merchant"], o["product"], o["app"]) for o in got] == [
        ("2026-03-05", 17000, "합성카페", "아메리카노", "카카오페이"), ("2026-03-09", -8800, "합성카페", "케이크", "카카오페이")]


def test_unknown_table_says_so(tmp_path):
    wb = openpyxl.Workbook()
    wb.active.append(["이름", "전화"])
    wb.active.append(["가나", "010"])
    wb.save(tmp_path / "x.xlsx")
    with pytest.raises(OrdersError):
        read_orders(tmp_path / "x.xlsx")


def test_pasted_text_in_many_date_shapes():
    text = ("1. 2026.03.03 합성문구, 합성 볼펜 32,000원\n"
            "3.5 17,000원 합성카페 / 아메리카노\n"
            "3월 9일 8,800원 환불 - 합성 케이크\n"
            "2026-03-10 14:03 3,000원 합성 가위\n"
            "합계 60,800원\n"
            "안녕하세요 대표입니다")
    got = read_orders(text, year=2026)
    assert got.how == "글"
    assert [(o["date"], o["amount"], o["merchant"], o["product"]) for o in got] == [
        ("2026-03-03", 32000, "합성문구", "합성 볼펜"), ("2026-03-05", 17000, "합성카페", "아메리카노"),
        ("2026-03-09", -8800, "", "합성 케이크"), ("2026-03-10", 3000, "", "합성 가위")]
    assert [o["no_year"] for o in got] == [False, True, True, False]


def test_app_screen_copy_in_blocks_uses_the_order_total():
    text = ("쿠팡 주문목록\n2026. 3. 3 주문\n배송완료\n합성 볼펜 10개입\n12,000원 1개\n합성 공책\n20,000원 1개\n총 결제금액 32,000원\n"
            "반품 신청\n2026. 3. 9 주문\n취소완료\n합성 컵\n8,800원\n2026. 3. 10 주문\n주문번호 20260310123456\n합성 가위\n3,000원\n배송비 2,500원\n")
    got = read_orders(text, year=2026)
    assert [(o["date"], o["amount"], o["product"], o["app"]) for o in got] == [
        ("2026-03-03", 32000, "합성 볼펜 10개입 외 1건", "쿠팡"), ("2026-03-09", -8800, "합성 컵", "쿠팡"),
        ("2026-03-10", 3000, "합성 가위", "쿠팡")]
    assert got[2]["order_no"] == "20260310123456"


def test_screenshot_is_read_by_the_local_ocr(tmp_path, monkeypatch):
    from kafa import ocr
    seen = []

    def fake(path, config_dir=None):
        seen.append(path)
        return ocr.Result(lines=["2026.03.03 합성 볼펜 32,000원", "2026.03.07 합성 의자 27,500원"], engine="tesseract", pages=1)
    monkeypatch.setattr(ocr, "read", fake)
    img = tmp_path / "캡처.png"
    img.write_bytes(b"\x89PNG fake")
    got = read_orders(img)
    assert got.how == "글자 읽기" and seen and [(o["date"], o["amount"]) for o in got] == [("2026-03-03", 32000), ("2026-03-07", 27500)]


# ── 맞추기 ──
def _card(key, date, amount, site="쿠팡"):
    return {"key": key, "date": date, "amount": amount, "site": site}


def _order(date, amount, product="합성", app="", no_year=False):
    return {"date": date, "amount": amount, "product": product, "merchant": "", "app": app, "no_year": no_year}


def test_same_day_first_then_window_and_each_card_once():
    items = [_card("a", "2026-03-03", 9900), _card("b", "2026-03-05", 9900), _card("c", "2026-03-20", 5000)]
    res = match_orders([_order("2026-03-03", 9900, "볼펜"), _order("2026-03-04", 9900, "공책")], items, max_days=2)
    # 볼펜은 같은 날 a, 공책은 a 가 빠진 뒤 며칠 안의 b 하나
    assert [(m["order"]["product"], m["item"]["key"]) for m in res["matched"]] == [("볼펜", "a"), ("공책", "b")]
    assert not res["ambiguous"] and [i["key"] for i in res["missing"]] == ["c"]
    far = match_orders([_order("2026-03-10", 9900)], items, max_days=2)
    assert not far["matched"] and len(far["unmatched"]) == 1                 # 창 밖은 잇지 않는다


def test_ties_are_never_guessed():
    two_cards = [_card("a", "2026-03-07", 9900), _card("b", "2026-03-07", 9900)]
    res = match_orders([_order("2026-03-07", 9900)], two_cards)
    assert not res["matched"] and [c["key"] for c in res["ambiguous"][0]["candidates"]] == ["a", "b"]
    res = match_orders([_order("2026-03-07", 9900, "볼펜"), _order("2026-03-07", 9900, "공책")], two_cards[:1])
    assert not res["matched"] and len(res["ambiguous"]) == 2                 # 주문 둘에 결제 하나 — 어느 주문인지 모른다
    res = match_orders([_order("2026-03-06", 9900)], [_card("a", "2026-03-05", 9900), _card("b", "2026-03-08", 9900)])
    assert not res["matched"] and len(res["ambiguous"][0]["candidates"]) == 2   # 며칠 안끼리는 가깝다고 고르지 않는다


def test_refund_matches_only_a_cancelled_order_and_other_apps_are_kept_apart():
    items = [_card("pay", "2026-03-05", 17000, "카카오페이"), _card("back", "2026-03-05", -17000, "카카오페이"),
             _card("np", "2026-03-03", 32000, "네이버페이")]
    res = match_orders([_order("2026-03-05", -17000, "취소한 것"), _order("2026-03-03", 32000, app="쿠팡")], items)
    assert [(m["order"]["product"], m["item"]["key"]) for m in res["matched"]] == [("취소한 것", "back")]
    assert len(res["unmatched"]) == 1                                         # 쿠팡 주문은 네이버페이 결제에 잇지 않는다
    assert match_orders([_order("2026-03-03", 32000, app="네이버페이")], items)["matched"][0]["item"]["key"] == "np"
    assert match_orders([_order("2026-03-03", 32000, app="G마켓")], [_card("g", "2026-03-03", 32000, "G마켓 · 옥션")])["matched"]


def test_order_without_year_takes_the_year_nearest_the_card():
    res = match_orders([_order("2027-12-31", 5000, no_year=True)], [_card("a", "2026-12-31", 5000)])
    assert res["matched"][0]["item"]["key"] == "a"
    res = match_orders([_order("2026-01-01", 5000, no_year=True)], [_card("a", "2025-12-31", 5000)], max_days=2)
    assert res["matched"]                                                    # 12월 31일 결제 · 1월 1일 주문


# ── 화면 쪽(actions) ──
def _abc_orders(tmp_path):
    return _orders_xlsx(tmp_path / "주문.xlsx", [
        ["N-1", "2026-03-03", "합성 볼펜", "합성문구", 32000, 32000, "구매확정"],
        ["K-1", "2026-03-05", "합성 커피", "합성카페", 17000, 17000, "결제완료"],
        ["K-2", "2026-03-09", "합성 케이크", "합성카페", 8800, 8800, "취소완료"],
        ["X-9", "2026-03-15", "다른 카드로 산 것", "", 1234, 1234, ""]], title="")


def test_preview_matches_and_keeps_nothing_on_disk(tmp_path):
    b, ctx = _base(tmp_path)
    before = sorted(p for p in b.rglob("*") if p.is_file())
    src = _abc_orders(tmp_path)
    r = a.pg_orders_preview(ctx, "고객A", "주문.xlsx", _b64(src))
    assert (r["how"], r["orders"], r["unmatched"]) == ("엑셀", 4, 1)
    assert [(m["date"], m["amount"], m["site"], m["merchant"], m["product"]) for m in r["matched"]] == [
        ("2026-03-03", 32000, "네이버페이", "합성문구", "합성 볼펜"),
        ("2026-03-05", 17000, "카카오페이", "합성카페", "합성 커피"),
        ("2026-03-09", -8800, "카카오페이", "합성카페", "합성 케이크")]
    assert not r["ambiguous"] and [c["amount"] for c in r["missing_cards"]] == [-17000]
    assert sorted(p for p in b.rglob("*") if p.is_file()) == before          # 받은 파일 · 결과를 남기지 않는다
    with pytest.raises(a.ActionError):
        a.pg_orders_preview(ctx, "고객A", "", "", "  ")
    with pytest.raises(a.ActionError):
        a.pg_orders_preview(ctx, "고객A", "주문.docx", _b64(src))
    with pytest.raises(a.ActionError):
        a.pg_orders_preview(ctx, "고객A", "", "", "안녕하세요\n잘 지내시죠")      # 주문 줄이 없다


def test_apply_writes_answers_with_keys_and_memo_but_not_accounts(tmp_path):
    b, ctx = _base(tmp_path)
    r = a.pg_orders_preview(ctx, "고객A", "", "", "3/3 32,000원 합성문구, 합성 볼펜\n3/9 8,800원 환불 합성카페, 합성 케이크")
    assert len(r["matched"]) == 2
    keep = {x["key"]: (x.get("chosen"), x.get("type_chosen")) for x in sheet_state(ctx)["rows"]}
    done = a.pg_orders_apply(ctx, "고객A", [{"key": m["key"], "merchant": m["merchant"], "product": m["product"]} for m in r["matched"]])
    assert (done["filled"], done["attached"], done["memo"]) == (2, 2, 2)
    saved = _answers(b)
    assert {x["file"] for x in saved} == {"주문내역"} and {x["key"] for x in saved} == {m["key"] for m in r["matched"]}
    assert all(x["date"] in ("2026-03-03", "2026-03-09") for x in saved)    # 날짜 · 금액은 카드 결제 것
    memo = {x["key"]: x["memo"] for x in sheet_state(ctx)["rows"]}
    assert memo[r["matched"][0]["key"]] == "[수임처 답 네이버페이] 합성문구 · 합성 볼펜"
    assert {x["key"]: (x.get("chosen"), x.get("type_chosen")) for x in sheet_state(ctx)["rows"]} == keep   # 계정 · 유형은 그대로
    assert a.pg_requests(ctx)["answered"] == 2


def test_apply_refuses_other_clients_unknown_and_twice_picked_rows(tmp_path):
    _, ctx = _base(tmp_path)
    mine = a._app_order_rows(ctx, "고객A")[0]["key"]
    other = a._app_order_rows(ctx, "고객B")[0]["key"]
    pg = next(x["key"] for x in a._app_order_rows(ctx, "고객A", with_pg=True) if x.get("pg"))
    for items in ([{"key": other, "merchant": "x"}], [{"key": pg, "merchant": "x"}], [{"key": "없는#1", "merchant": "x"}],
                  [{"key": mine, "merchant": " ", "product": ""}]):
        with pytest.raises(a.ActionError):
            a.pg_orders_apply(ctx, "고객A", items)
    with pytest.raises(a.ActionError, match="두 번"):
        a.pg_orders_apply(ctx, "고객A", [{"key": mine, "merchant": "x"}, {"key": mine, "merchant": "y"}])


def test_two_same_payments_are_left_to_choose(tmp_path):
    from kafa.desk import Paths, prepare
    from kafa.screen.server import Ctx
    from tests.test_desk import _todo, _xlsx
    b = tmp_path / "kafa"
    Paths(b).ensure()
    _xlsx(b / "1_받은자료" / "고객A" / "3월.xlsx", [
        _todo(vendor="쿠팡(주)", bizno="333-33-33335", 업태="도소매", 종목="전자상거래", 일자="03-07", 합계=9900),
        _todo(vendor="쿠팡(주)", bizno="333-33-33335", 업태="도소매", 종목="전자상거래", 일자="03-07", 합계=9900)])
    prepare(b)
    ctx = Ctx(base=b)
    r = a.pg_orders_preview(ctx, "고객A", "", "", "쿠팡\n2026.03.07 합성 볼펜 9,900원\n2026.03.07 합성 공책 9,900원")
    assert not r["matched"] and len(r["ambiguous"]) == 2
    assert all(len(x["candidates"]) == 2 for x in r["ambiguous"])
    k1, k2 = (c["key"] for c in r["ambiguous"][0]["candidates"])
    done = a.pg_orders_apply(ctx, "고객A", [{"key": k1, "product": "합성 볼펜"}, {"key": k2, "product": "합성 공책"}])
    assert (done["attached"], done["memo"]) == (2, 2)
