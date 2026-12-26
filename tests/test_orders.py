"""간편결제 앱 주문내역 → 날짜 · 금액으로 간편결제 건에 맞추기(kafa/lookup/orders.py · actions.pg_orders_*). 합성 데이터만."""
import base64
import csv
import json

import openpyxl
import pytest

from kafa.lookup.orders import OrdersError, match_orders, read_orders, same_app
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
    # 부분 반품: 처음 결제는 주문 전체(카드에는 33,500원 결제 뒤 1,500원 환불), 반품은 그 줄의 값만(2026-12-24 검토 후속)
    assert [(o["date"], o["amount"], o["product"], o["merchant"], o["app"]) for o in got] == [
        ("2026-03-03", 33500, "합성 볼펜 외 1건", "합성스토어 외 1곳", "네이버페이"),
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
    got = read_orders(text=text, year=2026)
    assert got.how == "글"
    assert [(o["date"], o["amount"], o["merchant"], o["product"]) for o in got] == [
        ("2026-03-03", 32000, "합성문구", "합성 볼펜"), ("2026-03-05", 17000, "합성카페", "아메리카노"),
        ("2026-03-09", -8800, "", "합성 케이크"), ("2026-03-10", 3000, "", "합성 가위")]
    assert [o["no_year"] for o in got] == [False, True, True, False]


def test_app_screen_copy_in_blocks_uses_the_order_total():
    text = ("쿠팡 주문목록\n2026. 3. 3 주문\n배송완료\n합성 볼펜 10개입\n12,000원 1개\n합성 공책\n20,000원 1개\n총 결제금액 32,000원\n"
            "반품 신청\n2026. 3. 9 주문\n취소완료\n합성 컵\n8,800원\n2026. 3. 10 주문\n주문번호 20260310123456\n합성 가위\n3,000원\n배송비 2,500원\n")
    got = read_orders(text=text, year=2026)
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
    res = match_orders([_order("2026-03-05", -17000, "취소한 것", app="카카오페이"), _order("2026-03-03", 32000, app="쿠팡")], items)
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
def _abc_orders(tmp_path, apps=True):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["주문 번호", "주문일시", "상품명", "판매자명", "상품금액", "총결제금액", "주문상태"] + (["결제수단"] if apps else []))
    for r, app in ((["N-1", "2026-03-03", "합성 볼펜", "합성문구", 32000, 32000, "구매확정"], "네이버페이"),
                   (["K-1", "2026-03-05", "합성 커피", "합성카페", 17000, 17000, "결제완료"], "카카오페이"),
                   (["K-2", "2026-03-09", "합성 케이크", "합성카페", 8800, 8800, "취소완료"], "카카오페이"),
                   (["X-9", "2026-03-15", "다른 카드로 산 것", "", 1234, 1234, ""], "")):
        ws.append(r + ([app] if apps else []))
    path = tmp_path / "주문.xlsx"
    wb.save(path)
    return path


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
    # 앱을 모르는 파일(결제수단 칸 · 앱 이름 없음) — 고객A 는 두 앱이라 하나도 미리 잇지 않는다
    blind = a.pg_orders_preview(ctx, "고객A", "주문.xlsx", _b64(_abc_orders(tmp_path, apps=False)))
    assert not blind["matched"] and [(x["order"]["amount"], x["why"]) for x in blind["ambiguous"]] == [
        (32000, "app"), (17000, "app"), (-8800, "app")]
    with pytest.raises(a.ActionError):
        a.pg_orders_preview(ctx, "고객A", "", "", "  ")
    with pytest.raises(a.ActionError):
        a.pg_orders_preview(ctx, "고객A", "주문.docx", _b64(src))
    with pytest.raises(a.ActionError):
        a.pg_orders_preview(ctx, "고객A", "", "", "안녕하세요\n잘 지내시죠")      # 주문 줄이 없다


def test_apply_writes_answers_with_keys_and_memo_but_not_accounts(tmp_path):
    b, ctx = _base(tmp_path)
    # 앱을 모르는 글 · 고객A 는 네이버페이 · 카카오페이 둘 — 후보가 하나여도 '고를 것'(앱을 모름)으로, 담당자가 고른 것만 적는다
    r = a.pg_orders_preview(ctx, "고객A", "", "", "3/3 32,000원 합성문구, 합성 볼펜\n3/9 8,800원 환불 합성카페, 합성 케이크")
    assert not r["matched"] and [x["why"] for x in r["ambiguous"]] == ["app", "app"]
    assert all(len(x["candidates"]) == 1 for x in r["ambiguous"])
    picks = [{"key": x["candidates"][0]["key"], "merchant": x["order"]["merchant"], "product": x["order"]["product"]} for x in r["ambiguous"]]
    keep = {x["key"]: (x.get("chosen"), x.get("type_chosen")) for x in sheet_state(ctx)["rows"]}
    done = a.pg_orders_apply(ctx, "고객A", picks)
    assert (done["filled"], done["attached"], done["memo"], done["replaced"]) == (2, 2, 2, 0)
    saved = _answers(b)
    assert {x["file"] for x in saved} == {"주문내역"} and {x["key"] for x in saved} == {p["key"] for p in picks}
    assert all(x["date"] in ("2026-03-03", "2026-03-09") for x in saved)    # 날짜 · 금액은 카드 결제 것
    memo = {x["key"]: x["memo"] for x in sheet_state(ctx)["rows"]}
    assert memo[picks[0]["key"]] == "[수임처 답 네이버페이] 합성문구 · 합성 볼펜"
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


# ── 검토 후속(2026-12-24): 틀린 주문을 붙이지 않는다 · 상품이 아닌 글을 산 것으로 쓰지 않는다 ──
def _csv(tmp_path, name, rows):
    p = tmp_path / name
    with p.open("w", encoding="utf-8-sig", newline="") as fh:
        csv.writer(fh).writerows(rows)
    return p


def _text(t):
    return [(o["date"], o["amount"], o["product"], o["order_no"], o["unsure"]) for o in read_orders(text=t, year=2026)]


def test_apps_are_compared_exactly_not_by_part_of_the_name():
    assert same_app("쿠팡", "쿠팡이츠") is False and same_app("쿠팡이츠", "쿠팡이츠") is True
    assert same_app("G마켓", "G마켓 · 옥션") is True and same_app("", "쿠팡") is None
    res = match_orders([_order("2026-11-25", 15000, app="쿠팡")], [_card("e", "2026-11-25", 15000, "쿠팡이츠")])
    assert not res["matched"] and not res["ambiguous"] and len(res["unmatched"]) == 1
    from kafa.lookup.orders import detect_app
    assert detect_app("쿠팡이츠 주문내역") == "쿠팡이츠" and detect_app("쿠팡 · 쿠팡이츠") == ""   # 둘 다 보이면 모른다


def test_unknown_app_is_never_pre_checked_and_is_held_when_the_client_has_several_apps():
    one = match_orders([_order("2026-11-25", 15000)], [_card("c", "2026-11-25", 15000, "쿠팡")])
    assert one["matched"] and one["matched"][0]["app_unknown"] is True       # 한 앱뿐 — 잇되 화면이 미리 체크하지 않는다
    known = match_orders([_order("2026-11-25", 15000, app="쿠팡")], [_card("c", "2026-11-25", 15000, "쿠팡")])
    assert known["matched"][0]["app_unknown"] is False
    two = match_orders([_order("2026-11-25", 15000)],
                       [_card("c", "2026-11-25", 15000, "쿠팡"), _card("n", "2026-11-20", 9900, "네이버페이")])
    assert not two["matched"] and two["ambiguous"][0]["why"] == "app" and [c["key"] for c in two["ambiguous"][0]["candidates"]] == ["c"]


def test_unknown_app_order_in_a_file_does_not_cross_into_another_apps_payment(tmp_path):
    p = _csv(tmp_path, "주문내역.csv", [["주문일자", "상품명", "결제금액"], ["2026-11-25", "합성 볼펜", "15000"]])
    got = read_orders(p)
    assert got[0]["app"] == ""
    items = [_card("np", "2026-11-25", 15000, "네이버페이"), _card("cp", "2026-11-03", 7000, "쿠팡")]
    res = match_orders(got, items, max_days=2)
    assert not res["matched"] and res["ambiguous"][0]["why"] == "app"


def test_order_amount_repeated_on_every_line_is_used_once(tmp_path):
    # 결제금액이 주문 하나의 값으로 줄마다 되풀이 — 더하지 않는다. 줄 금액 칸이 없어 어느 쪽인지 모르면 미리 잇지 않는다
    p = _csv(tmp_path, "쿠팡.csv", [["주문번호", "주문일자", "상품명", "결제금액"],
                                     ["A1", "2026-11-25", "볼펜", "30000"], ["A1", "2026-11-25", "노트", "30000"]])
    assert [(o["amount"], o["unsure"]) for o in read_orders(p)] == [(30000, True)]
    assert not match_orders(read_orders(p), [_card("c", "2026-11-25", 30000)])["matched"]
    # 줄 금액(상품금액)은 다르고 결제금액만 같다 — 주문 하나의 값, 확실
    p = _csv(tmp_path, "쿠팡2.csv", [["주문번호", "주문일자", "상품명", "상품금액", "결제금액"],
                                      ["A1", "2026-11-25", "볼펜", "20000", "30000"], ["A1", "2026-11-25", "노트", "10000", "30000"]])
    assert [(o["amount"], o["unsure"]) for o in read_orders(p)] == [(30000, False)]
    # 줄 금액과 줄마다 같다 — 줄마다의 값이라 더한다
    p = _csv(tmp_path, "쿠팡3.csv", [["주문번호", "주문일자", "상품명", "상품금액", "결제금액"],
                                      ["A1", "2026-11-25", "볼펜", "15000", "15000"], ["A1", "2026-11-25", "볼펜", "15000", "15000"]])
    assert [(o["amount"], o["unsure"]) for o in read_orders(p)] == [(30000, False)]


def test_partial_cancel_uses_the_cancelled_lines_own_amount_never_the_order_total(tmp_path):
    p = _csv(tmp_path, "쿠팡.csv", [["주문번호", "주문일자", "상품명", "상품금액", "총결제금액", "주문상태"],
                                     ["A1", "2026-11-25", "볼펜", "20000", "30000", "배송완료"],
                                     ["A1", "2026-11-25", "노트", "10000", "30000", "취소완료"]])
    assert [(o["amount"], o["product"]) for o in read_orders(p)] == [(30000, "볼펜"), (-10000, "노트")]
    # 취소된 줄의 값이 없다(되풀이된 결제금액뿐) — 그 취소는 짐작하지 않고 뺀다
    p = _csv(tmp_path, "쿠팡2.csv", [["주문번호", "주문일자", "상품명", "결제금액", "주문상태"],
                                      ["A1", "2026-11-25", "볼펜", "32000", "배송완료"],
                                      ["A1", "2026-11-25", "공책", "32000", "취소완료"]])
    assert [o["amount"] for o in read_orders(p)] == [32000]


def test_merged_cells_carry_the_date_and_order_number_down(tmp_path):
    p = _csv(tmp_path, "쿠팡.csv", [["주문번호", "주문일자", "상품명", "상품금액"],
                                     ["A1", "2026-11-25", "볼펜", "10000"], ["", "", "노트", "5000"],
                                     ["", "", "", "15000"], ["", "", "합계", "15000"]])   # 상품 없는 줄 · 합계 줄은 잇지 않는다
    assert [(o["amount"], o["product"], o["order_no"], o["unsure"]) for o in read_orders(p)] == [(15000, "볼펜 외 1건", "A1", False)]
    # 주문번호 칸이 없으면 한 묶음으로 보되 미리 잇지 않는다
    p = _csv(tmp_path, "쿠팡2.csv", [["주문일자", "상품명", "상품금액"], ["2026-11-25", "볼펜", "10000"], ["", "노트", "5000"],
                                      ["2026-11-26", "가위", "3000"]])
    assert [(o["date"], o["amount"], o["unsure"]) for o in read_orders(p)] == [("2026-11-25", 15000, True), ("2026-11-26", 3000, False)]


def test_status_words_flip_only_real_cancels(tmp_path):
    p = _csv(tmp_path, "쿠팡.csv", [["주문번호", "주문일자", "상품명", "결제금액", "주문상태"],
                                     ["A1", "2026-11-25", "볼펜", "12900", "취소철회"], ["A2", "2026-11-25", "공책", "5000", "취소요청"],
                                     ["A3", "2026-11-26", "가위", "3000", "취소완료"], ["A4", "2026-11-26", "풀", "2000", "부분취소"]])
    assert [(o["amount"], o["unsure"]) for o in read_orders(p)] == [(12900, False), (5000, False), (-3000, False), (2000, True)]
    assert _text("11/25 합성상회, 반품불가 특가 볼펜 12,900원") == [("2026-11-25", 12900, "반품불가 특가 볼펜", "", False)]
    assert _text("2026.11.25 주문\n취소요청\n합성 볼펜\n12,900원") == [("2026-11-25", 12900, "합성 볼펜", "", False)]
    assert _text("3월 9일 8,800원 환불 - 합성 케이크")[0][1] == -8800


def test_partial_cancel_in_text_does_not_flip_the_whole_order():
    # 따로 떨어진 '부분취소' — 어느 상품인지 모른다: 뒤집지 않고 고를 것으로
    assert _text("2026.11.25 주문\n합성 볼펜 20,000원\n합성 노트 10,000원\n부분취소\n") == [
        ("2026-11-25", 20000, "합성 볼펜", "", True), ("2026-11-25", 10000, "합성 노트", "", True)]
    # 그 상품 줄에 있으면 그 상품만
    got = _text("2026.11.25 주문\n합성 볼펜 20,000원\n합성 노트 10,000원 부분취소\n")
    assert [(a, p, u) for _, a, p, _, u in got] == [(20000, "합성 볼펜", True), (-10000, "합성 노트", False)]
    res = match_orders(read_orders(text="2026.11.25 주문\n합성 볼펜 20,000원\n합성 노트 10,000원\n부분취소\n", year=2026),
                       [_card("a", "2026-11-25", 20000), _card("b", "2026-11-25", 10000)])
    assert not res["matched"] and {x["why"] for x in res["ambiguous"]} == {"unsure"}


def test_same_price_items_are_not_merged_and_order_numbers_split_orders():
    assert _text("2026.11.25 주문\n합성 볼펜 9,900원\n합성 공책 9,900원") == [
        ("2026-11-25", 9900, "합성 볼펜", "", False), ("2026-11-25", 9900, "합성 공책", "", False)]
    assert _text("2026.11.25\n주문번호 11111111111\n합성 볼펜\n12,900원\n주문번호 22222222222\n합성 공책\n5,000원") == [
        ("2026-11-25", 12900, "합성 볼펜", "11111111111", False), ("2026-11-25", 5000, "합성 공책", "22222222222", False)]
    # 합계 줄('결제금액')은 그 주문의 상품 줄들 대신 하나
    assert _text("2026.11.25 주문\n합성 볼펜\n12,000원\n합성 공책\n20,000원\n결제금액 32,000원") == [
        ("2026-11-25", 32000, "합성 볼펜 외 1건", "", False)]


def test_text_amounts_need_won_or_commas_and_take_the_paid_price():
    assert _text("2026.11.25 주문\nLG 그램 2024\n1,890,000원") == [("2026-11-25", 1890000, "LG 그램 2024", "", False)]
    assert _text("2026.11.25 주문\n합성 볼펜\n고객센터 1577-7011\n12,900원") == [("2026-11-25", 12900, "합성 볼펜", "", False)]   # 연락처 줄은 건너뛰기만
    assert _text("2026.11.25 주문\n주문번호 2026-1125-0001\n합성 볼펜\n12,900원") == [
        ("2026-11-25", 12900, "합성 볼펜", "2026-1125-0001", False)]
    assert _text("2026.11.25 주문\n주문번호 111111\n합성 볼펜\n12,900원") == [("2026-11-25", 12900, "합성 볼펜", "111111", False)]
    assert _text("2026.11.25 주문\n합성 볼펜\n35,000원 29,900원\n") == [("2026-11-25", 29900, "합성 볼펜", "", False)]
    assert _text("2026.11.25 주문\n합성 볼펜 12900\n") == []                    # 맨 숫자는 금액이 아니다


def test_people_addresses_and_phones_are_never_the_product():
    # 보안 제0원칙 — 산 것은 AI 질문의 품명으로 갈 수 있다. 상품 줄이 없으면 비워 둔다
    for t in ("2026.11.25 주문\n받는사람 홍길동\n12,900원",
              "2026.11.25 주문\n받는사람\n홍길동\n12,900원",
              "2026.11.25 주문\n수령인: 홍길동\n12,900원",
              "2026.11.25 주문\n서울시 강남구 합성로 123\n12,900원",
              "2026.11.25 주문\n010-1234-5678\n12,900원",
              "2026.11.25 주문\n받는사람 홍길동 12,900원"):
        assert [(a, p) for _, a, p, _, _ in _text(t)] == [(12900, "")], t
    # 사람 · 주소 줄은 건너뛰기만 — 그 위의 상품 줄은 남는다(2026-12-26 다섯 번째 써 보기 중간: 앱 화면을 복사하면 늘 붙어 온다)
    for t in ("2026.11.25 주문\n합성 볼펜\n배송지\n합성동 아파트\n12,900원",
              "2026.11.12 결제완료\n판매자 합성플라워\n합성 꽃다발\n받는 사람 가짜\n배송지 합성시 합성로 1\n010-0000-0000\n총 결제금액 15,800원",
              "2026.11.25 주문\n합성 볼펜\n받는사람\n홍길동\n12,900원"):
        assert [p for _, _, p, _, _ in _text(t)] in (["합성 볼펜"], ["합성 꽃다발"]), t
    assert _text("2026.11.25 주문\n전화기 거치대\n12,900원")[0][2] == "전화기 거치대"   # 머리말과 비슷한 상품은 그대로


def test_pasted_text_is_never_opened_as_a_file(tmp_path):
    secret = _csv(tmp_path, "쿠팡.csv", [["주문일자", "상품명", "결제금액"], ["2026-11-25", "합성 볼펜", "15000"]])
    got = read_orders(text=str(secret))
    assert got.how == "글" and not got
    with pytest.raises(OrdersError):
        read_orders(str(tmp_path / "없는파일.xlsx"))
    _, ctx = _base(tmp_path)
    with pytest.raises(a.ActionError):
        a.pg_orders_preview(ctx, "고객A", "", "", str(secret))       # 주문 줄이 없다 — 파일을 열지 않았다


def test_preview_shows_a_prior_answer_and_apply_does_not_silently_replace_it(tmp_path):
    from tests.test_pg_ask import _row
    b, ctx = _base(tmp_path)
    key = _row(ctx, "네이버파이낸셜(주)")["key"]
    a.pg_answer_add(ctx, "고객A", [{"key": key, "merchant": "수임처가 답한 가게", "product": "답한 물건"}])
    memo0 = {x["key"]: x["memo"] for x in sheet_state(ctx)["rows"]}[key]
    r = a.pg_orders_preview(ctx, "고객A", "", "", "네이버페이\n3/4 32,000원 다른가게, 다른 물건")   # 하루 차이 주문
    m = r["matched"][0]
    assert m["key"] == key and m["prior"] == {"merchant": "수임처가 답한 가게", "product": "답한 물건", "file": "직접 적음"}
    # 체크하지 않은 채(replace 없이) 오면 바꾸지 않는다
    with pytest.raises(a.ActionError, match="이미 받은 답"):
        a.pg_orders_apply(ctx, "고객A", [{"key": key, "merchant": "다른가게", "product": "다른 물건"}])
    assert {x["key"]: x["memo"] for x in sheet_state(ctx)["rows"]}[key] == memo0
    assert [(x["merchant"], x["file"]) for x in _answers(b)] == [("수임처가 답한 가게", "직접 적음")]
    # 담당자가 체크했으면 바꾸고 몇 건 바꿨는지 알린다
    done = a.pg_orders_apply(ctx, "고객A", [{"key": key, "merchant": "다른가게", "product": "다른 물건", "replace": True}])
    assert (done["replaced"], done["kept_prior"]) == (1, 0) and done["changed"]
    assert {x["key"]: x["memo"] for x in sheet_state(ctx)["rows"]}[key] == "[수임처 답 네이버페이] 다른가게 · 다른 물건"
    # 같은 답이면 바꾼 것이 아니다
    again = a.pg_orders_apply(ctx, "고객A", [{"key": key, "merchant": "다른가게", "product": "다른 물건"}])
    assert (again["replaced"], again["unchanged"]) == (0, 1)
