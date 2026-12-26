"""대행사 조회 — 카드번호 보관(가림)·대상 고르기·결과 읽기·조회 순서·화면 API. 합성 데이터만.

실제 조회 화면은 열지 않는다(가짜 브라우저·가짜 조회기). 카드번호는 테스트용 가짜 번호.
"""
import base64
import json
import threading
import time

import pytest

from kafa.lookup import cards, pg_auto
from kafa.lookup.pg_auto import (
    CHECK,
    FAILED,
    FOUND,
    HUMAN,
    NEED_CARD,
    NONE,
    Driver,
    LookupJob,
    Target,
    load_results,
    masked_skeleton,
    memo_line,
    parse_result,
    run_one,
    targets_from_sheet,
)
from kafa.lookup.stage2 import PG_PAGE, route_for

CARD_A = "9410000000001111"        # 가짜 번호
CARD_B = "9410000000002222"


# ── 카드번호 ──

def test_card_number_is_cleaned_masked_and_kept_local(tmp_path):
    assert cards.normalize_number("9410-0000 0000-1111") == CARD_A
    assert cards.normalize_number("941000******1111") == "941000******1111"
    for bad in ("1234", "9410**0000001111", "941000000000****", "abcd000000001111"):
        with pytest.raises(cards.CardError):
            cards.normalize_number(bad)
    assert cards.mask(CARD_A) == "9410-****-****-1111"
    got = cards.add_card("가나상사", "9410-0000-0000-1111", "법인카드")
    assert got == {"masked": "9410-****-****-1111", "label": "법인카드", "full": True}
    with pytest.raises(cards.CardError):
        cards.add_card("가나상사", CARD_A)                          # 같은 카드 두 번
    cards.add_card("가나상사", "941000******2222")
    listed = cards.masked_list("가나상사")
    assert [c["masked"] for c in listed] == ["9410-****-****-1111", "9410-****-****-2222"]
    assert listed[1]["full"] is False
    assert CARD_A not in json.dumps(listed)                         # 화면에 가는 것엔 번호가 없다
    path = cards.cards_path()
    assert path.name == "cards.yaml" and "_home" in str(path)       # 레포 밖(테스트는 임시 홈)
    cards.remove_card("가나상사", 0)
    assert [c["number"] for c in cards.candidates("가나상사")] == ["941000******2222"]
    with pytest.raises(cards.CardError):
        cards.remove_card("가나상사", 5)
    cards.remove_card("가나상사", 0)
    assert cards.load_cards() == {}


# ── 대상 ──

def test_aliases_route_to_the_right_lookup_page():
    assert route_for("KG이니시스")[1]["driver"] == "inicis"
    assert route_for("(주) 다날")[1]["driver"] == "danal"
    assert route_for("토스페이먼츠(주)")[1]["driver"] == "toss"
    assert route_for("나이스페이먼츠 주식회사")[1]["driver"] == "nicepay"
    route, site = route_for("NHN KCP")
    assert route == PG_PAGE and site["driver"] == "kcp" and pg_auto.needs_approval(site)   # KCP 는 승인번호가 있어야


def _row(key, vendor, total, client="가나상사", date="2026-03-15", memo=""):
    f, r = key.split("#")
    return {"key": key, "file": f, "row": int(r), "client": client, "date": date,
            "vendor": vendor, "total": total, "memo": memo}


def test_targets_are_pg_rows_with_a_lookup_page_biggest_first():
    rows = [_row("a#1", "토스페이먼츠", "55,000"), _row("a#2", "KG이니시스", 120000),
            _row("a#3", "NHN KCP", 90000), _row("a#4", "토스페이먼츠", 10000),
            _row("a#5", "가나다인쇄소", 99000), _row("a#6", "(주)다날", -40000),
            _row("a#7", "다날", 33000, date="20260316")]
    got = targets_from_sheet(rows)
    assert [t.key for t in got] == ["a#2", "a#1", "a#7"]             # KCP·소액·환불·일반 가게는 뺀다
    assert got[0].auto is False and got[1].auto is True
    assert got[2].date == "2026-03-16" and got[1].amount == 55000
    assert [t.key for t in targets_from_sheet(rows, top_n=1)] == ["a#2"]


# ── 결과 읽기 ──

def test_result_text_is_read_by_labels_not_by_position():
    before = "카드 결제내역 조회\n조회된 내역이 없으면 고객센터로"
    found = before + "\n결제 내역\n상점명 합성상점\n상품명\n합성상품 1개\n결제금액 55,000원"
    out = parse_result(found, 55000, before=before)
    assert (out.status, out.merchant, out.product) == (FOUND, "합성상점", "합성상품 1개")
    assert parse_result(before + "\n조회된 내역이 없습니다", 55000, before=before).status == NONE
    assert parse_result(before, 55000, before=before).status == CHECK   # 안내문의 '없으면'은 보지 않는다
    out = parse_result(before + "\n승인 55,000원 정상", 55000, before=before)
    assert out.status == CHECK and "가게 이름" in out.note
    assert memo_line({"site": "토스페이먼츠", "merchant": "합성상점", "product": ""}) == "[대행사 조회 토스페이먼츠] 합성상점"
    assert memo_line({"site": "다날"}) == ""


def test_debug_skeleton_hides_names_and_numbers():
    sk = masked_skeleton("상점명 합성상점\n결제금액 55,000원\n카드번호 9410-****-****-1111")
    assert "합성상점" not in sk and "55,000" not in sk and "1111" not in sk
    assert "상점명" in sk and "99,999원" in sk


# ── 조회 순서(가짜 브라우저) ──

FORM = "카드 결제내역 조회\n카드번호 금액 결제일\n조회된 내역이 없으면 고객센터로"


class FakePage:
    def __init__(self, sess):
        self.sess, self.text, self.closed, self.number = sess, "", False, ""
        self.context = self

    @property
    def pages(self):
        return [self]

    def goto(self, url, **kw):
        self.text = FORM

    def wait_for_timeout(self, ms):
        pass

    def inner_text(self, sel):
        return self.text

    def close(self):
        self.closed = True


class FakeSession:
    def __init__(self):
        self.pages = []

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def new_page(self):
        p = FakePage(self)
        self.pages.append(p)
        return p


class FakeDriver(Driver):
    """카드번호별로 정해 둔 결과를 보여 주는 조회기."""
    url = "about:blank"

    def __init__(self, answers, name="toss", auto=True, boom=False):
        self.answers, self.name, self.auto, self.boom = answers, name, auto, boom
        self.filled = []

    def fill(self, page, t, number):
        if self.boom:
            raise TimeoutError("칸이 없다")
        self.filled.append((t.key, number))
        page.number = number

    def submit(self, page):
        page.text = FORM + "\n" + self.answers.get(page.number, "조회된 내역이 없습니다")

    def after_human(self, page):                 # 사람이 보안문자를 풀고 나면 조회를 누른다
        self.submit(page)
        return True


@pytest.fixture
def fast(monkeypatch):
    real = pg_auto._cfg
    monkeypatch.setattr(pg_auto, "_cfg", lambda cd=None: {**real(cd), "wait_auto_seconds": 0.3,
                                                          "wait_human_seconds": 0.3})


def _t(key="a.xlsx#3", client="가나상사", driver="toss", amount=55000, memo=""):
    f, r = key.split("#")
    return Target(key=key, file=f, row=int(r), client=client, date="2026-03-15", amount=amount,
                  vendor="토스페이먼츠", site="토스페이먼츠", driver=driver, auto=True, memo=memo)


HIT = "상점명 합성상점\n상품명 합성상품\n결제금액 55,000원"


def test_tries_each_card_until_found_and_writes_the_memo_once(tmp_path, fast):
    cards.add_card("가나상사", CARD_A)
    cards.add_card("가나상사", CARD_B)
    drv = FakeDriver({CARD_B: HIT})
    found = []
    job = LookupJob(base=tmp_path, targets=[_t()], drivers={"toss": drv}, session_factory=FakeSession,
                    on_found=lambda t, rec: found.append(memo_line(rec)))
    job.run()
    assert [n for _, n in drv.filled] == [CARD_A, CARD_B]             # 첫 카드는 없음 → 다음 카드
    snap = job.snapshot()["a.xlsx#3"]
    assert (snap["status"], snap["merchant"], snap["product"]) == (FOUND, "합성상점", "합성상품")
    rec = load_results(tmp_path)["a.xlsx#3"]
    assert rec["card"] == "9410-****-****-2222" and rec["date"] == "2026-03-15"
    assert CARD_B not in json.dumps(load_results(tmp_path))          # 기록엔 가린 번호만
    assert found == ["[대행사 조회 토스페이먼츠] 합성상점 · 합성상품"]
    assert job.message.startswith("다 했습니다") and not job.running


def test_no_card_none_and_partial_cards(tmp_path, fast):
    cards.add_card("가나상사", "941000******1111")                     # 앞 6·뒤 4자리만
    toss, danal = FakeDriver({}), FakeDriver({}, name="danal")
    danal.can_use = pg_auto.DanalDriver().can_use
    job = LookupJob(base=tmp_path, targets=[_t("a#1"), _t("a#2", driver="danal"), _t("a#3", client="없는곳")],
                    drivers={"toss": toss, "danal": danal}, session_factory=FakeSession)
    job.run()
    snap = job.snapshot()
    assert snap["a#1"]["status"] == NEED_CARD                        # 토스는 전체 번호가 있어야
    assert snap["a#2"]["status"] == NONE and danal.filled == [("a#2", "941000******1111")]
    assert snap["a#3"]["status"] == NEED_CARD
    assert load_results(tmp_path)["a#2"]["status"] == NONE


def test_broken_page_is_recorded_masked_and_stop_works(tmp_path, fast):
    cards.add_card("가나상사", CARD_A)
    job = LookupJob(base=tmp_path, targets=[_t()], drivers={"toss": FakeDriver({}, boom=True)},
                    session_factory=FakeSession)
    job.run()
    assert job.snapshot()["a.xlsx#3"]["status"] == FAILED
    dbg = list((tmp_path / "_내부" / "pg_debug").glob("toss-*.txt"))
    assert dbg and CARD_A not in dbg[0].read_text(encoding="utf-8")
    job = LookupJob(base=tmp_path, targets=[_t()], drivers={"toss": FakeDriver({CARD_A: HIT})},
                    session_factory=FakeSession)
    job.stop = True
    job.run()
    assert job.message == "멈췄습니다" and job.snapshot()["a.xlsx#3"]["status"] == "대기"


def test_captcha_sites_wait_for_the_person(tmp_path, fast):
    drv = FakeDriver({CARD_A: HIT}, name="inicis", auto=False)
    page, seen = FakePage(None), []
    out = run_one(drv, page, _t(driver="inicis"), CARD_A, on_human=lambda: seen.append(HUMAN))
    assert seen == [HUMAN] and out.status == FOUND and out.merchant == "합성상점"


def test_missing_browser_says_so(tmp_path, monkeypatch):
    class NoBrowser:
        def __enter__(self):
            raise RuntimeError("조회 기능이 설치되지 않았습니다(pip install -e . 를 다시 해 주세요).")

        def __exit__(self, *a):
            return False
    cards.add_card("가나상사", CARD_A)
    job = LookupJob(base=tmp_path, targets=[_t()], session_factory=NoBrowser)
    job.run()
    assert "설치되지 않았습니다" in job.message and not job.running


def test_closed_browser_stops_and_leaves_the_rest_waiting(tmp_path, fast):
    """조회 창을 닫으면 '실패'로 줄줄이 끝내지 않고 멈춘다 — 남은 건은 대기, 다시 누르면 이어서(사용성 점검 6차)."""
    class TargetClosedError(Exception):
        pass

    class ClosingSession(FakeSession):
        def new_page(self):
            if self.pages:
                raise TargetClosedError("Target page, context or browser has been closed")
            return super().new_page()
    cards.add_card("가나상사", CARD_A)
    job = LookupJob(base=tmp_path, targets=[_t("a#1", amount=90000), _t("a#2"), _t("a#3", amount=40000)],
                    drivers={"toss": FakeDriver({CARD_A: HIT})}, session_factory=ClosingSession)
    job.run()
    snap = job.snapshot()
    assert snap["a#1"]["status"] == FOUND
    assert snap["a#2"]["status"] == snap["a#3"]["status"] == "대기"          # 실패로 남지 않는다
    assert "창이 닫혀" in job.message and "TargetClosed" not in job.message and not job.running

    class TabClosing(FakeDriver):                          # 이 건의 창(탭)만 닫았다 — 다음 건은 계속
        def fill(self, page, t, number):
            if t.key == "c#1":
                raise TargetClosedError("Page.wait_for_timeout: Target page, context or browser has been closed")
            super().fill(page, t, number)
    job = LookupJob(base=tmp_path, targets=[_t("c#1", amount=90000), _t("c#2")],
                    drivers={"toss": TabClosing({CARD_A: HIT})}, session_factory=FakeSession)
    job.run()
    snap = job.snapshot()
    assert snap["c#1"]["status"] == "대기" and snap["c#2"]["status"] == FOUND and job.message.startswith("다 했습니다")

    class Boom(FakeDriver):
        def fill(self, page, t, number):
            raise ValueError("selector #x not found")
    job = LookupJob(base=tmp_path, targets=[_t("b#1")], drivers={"toss": Boom({})}, session_factory=FakeSession)
    job.run()
    s = job.snapshot()["b#1"]
    assert s["status"] == FAILED and "ValueError" not in s["note"] and "selector" not in s["note"]   # 오류 이름은 화면에 내지 않는다
    assert "실패 1" in job.message


# ── 화면 API ──

def test_screen_cards_and_lookup_flow(tmp_path, fast):
    from kafa.screen.server import make_server
    from tests.test_app import _call, _todo, _xlsx_bytes

    base = tmp_path / "kafa"
    srv = make_server(base, port=0, opener=lambda p: None)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        rows = [_todo(vendor="토스페이먼츠"), _todo(vendor="가나다인쇄소", day="03-16"),
                _todo(vendor="KG이니시스", day="03-17")]
        rows[0][6], rows[0][7], rows[0][9] = 50000, 5000, 55000
        rows[2][6], rows[2][7], rows[2][9] = 109090, 10910, 120000
        data = base64.b64encode(_xlsx_bytes(tmp_path, rows)).decode()
        assert _call(url + "/api/upload", {"client": "고객A", "filename": "3월.xlsx", "data": data})[0] == 200
        assert _call(url + "/api/prepare", {})[0] == 200
        code, st = _call(url + "/api/pg")
        assert code == 200 and st["sheet"] and st["missing_cards"] == ["고객A"]
        assert [(t["site"], t["amount"], t["status"], t["cards"]) for t in st["targets"]] == [
            ("케이지이니시스", 120000, "대기", 0), ("토스페이먼츠", 55000, "대기", 0)]   # 금액 큰 순, 인쇄소는 뺀다
        assert st["labels"]["케이지이니시스"] == "KG이니시스"                  # 화면 이름은 따로(열쇠 · 메모는 그대로 — 7차)

        code, r = _call(url + "/api/pg-start", {})
        assert code == 400 and "카드번호가 등록된 수임처가 없습니다" in r["error"]   # 카드 없는 수임처는 시작하지 않는다(6차)
        code, r = _call(url + "/api/card-add", {"client": "고객A", "number": "1234", "label": ""})
        assert code == 400 and "15~16자리" in r["error"]
        code, r = _call(url + "/api/card-add", {"client": "고객A", "number": CARD_A, "label": "법인"})
        assert code == 200 and r["masked"] == "9410-****-****-1111" and CARD_A not in json.dumps(r)
        code, c = _call(url + "/api/cards?client=" + "%EA%B3%A0%EA%B0%9DA")
        assert [x["masked"] for x in c["cards"]] == ["9410-****-****-1111"] and CARD_A not in json.dumps(c)
        code, cl = _call(url + "/api/clients")
        assert next(x for x in cl["clients"] if x["name"] == "고객A")["cards"] == 1

        ctx = srv.kafa_ctx
        ctx.pg_session = FakeSession
        ctx.pg_drivers = {"inicis": FakeDriver({CARD_A: HIT.replace("55,000", "120,000")}, name="inicis", auto=False),
                          "toss": FakeDriver({})}
        code, r = _call(url + "/api/pg-start", {})
        assert code == 200 and r["count"] == 2 and r["skipped_clients"] == []
        for _ in range(100):
            if not (ctx.pg_job and ctx.pg_job.running):
                break
            time.sleep(0.05)
        code, st = _call(url + "/api/pg")
        t, toss = st["targets"]
        assert (t["status"], t["merchant"], t["cards"]) == (FOUND, "합성상점", 1) and not st["missing_cards"]
        assert toss["status"] == NONE and st["message"].startswith("다 했습니다")
        code, s = _call(url + "/api/state")
        memo = next(x["memo"] for x in s["rows"] if x["key"] == t["key"])
        assert memo == "[대행사 조회 케이지이니시스] 합성상점 · 합성상품"   # 답지 메모에 붙었다
        code, res = _call(url + "/api/pg-results")
        assert res["results"][t["key"]]["status"] == FOUND
        code, r = _call(url + "/api/pg-start", {})
        assert code == 200 and r["count"] == 1                          # 찾은 건은 다시 안 한다(토스만)
        for _ in range(100):
            if not ctx.pg_job.running:
                break
            time.sleep(0.05)
        code, r = _call(url + "/api/pg-start", {"keys": ["없는#1"]})
        assert code == 400 and "조회할 건이 없습니다" in r["error"]
        assert _call(url + "/api/card-remove", {"client": "고객A", "index": 0})[0] == 200
        assert _call(url + "/api/card-remove", {"client": "고객A", "index": 0})[0] == 400
    finally:
        srv.shutdown()
        srv.server_close()



def test_review_info_and_a_picked_row_ignores_the_amount_floor(tmp_path, fast):
    """전표 검토 상세의 '이 건 대행사 조회' — 3만원 아래라도 고른 건은 조회하고, 한꺼번에는 3만원 이상만 센다."""
    from kafa.desk import Paths, prepare
    from kafa.screen import actions as a
    from kafa.screen.server import Ctx, sheet_state
    from tests.test_desk import _todo, _xlsx

    b = tmp_path / "kafa"
    Paths(b).ensure()
    _xlsx(b / "1_받은자료" / "고객A" / "3월.xlsx", [
        _todo(vendor="토스페이먼츠(주)", bizno="333-33-33331", 일자="03-10", 합계=55000),
        _todo(vendor="토스페이먼츠(주)", bizno="333-33-33331", 일자="03-11", 합계=12000),
        _todo(vendor="네이버파이낸셜(주)", bizno="333-33-33333", 일자="03-12", 합계=39000),
        _todo()])
    prepare(b)
    ctx = Ctx(base=b)
    keys = {r["date"][-5:]: r["key"] for r in sheet_state(ctx)["rows"]}
    info = a.pg_results(ctx)
    assert set(info["rows"]) == {keys["03-10"], keys["03-11"]}                 # 작은 건도 상세에는 조회 칸이 뜬다
    assert {g["status"] for g in info["rows"].values()} == {"대기"} and {g["cards"] for g in info["rows"].values()} == {0}
    assert info["todo"] == 1 and info["todo_missing_cards"] == ["고객A"]      # 한꺼번에는 3만원 이상만
    assert info["asks"] == [keys["03-12"]] and not info["running"]

    cards.add_card("고객A", CARD_A)
    ctx.pg_session = FakeSession
    ctx.pg_drivers = {"toss": FakeDriver({CARD_A: HIT.replace("55,000", "12,000")})}
    assert a.pg_start(ctx, [keys["03-11"]])["count"] == 1
    for _ in range(100):
        if not ctx.pg_job.running:
            break
        time.sleep(0.05)
    info = a.pg_results(ctx)
    got = info["rows"][keys["03-11"]]
    assert (got["status"], got["merchant"], got["cards"]) == (FOUND, "합성상점", 1)
    assert info["todo"] == 1 and info["todo_missing_cards"] == []
    memo = next(r["memo"] for r in sheet_state(ctx)["rows"] if r["key"] == keys["03-11"])
    assert memo == "[대행사 조회 토스페이먼츠] 합성상점 · 합성상품"

# ── 한 건 시험(kafa-lookup try) ──

def _ns(**kw):
    import argparse
    base = {"site": "토스페이먼츠", "date": "20261201", "amount": 55000, "client": None, "show": False, "base": None,
                "config_dir": None}
    base.update(kw)
    return argparse.Namespace(**base)


def test_try_one_lookup_hides_names_unless_asked(tmp_path, fast, capsys):
    from kafa.lookup.pg_try import main_try
    drv = FakeDriver({CARD_A: HIT})
    code = main_try(_ns(base=str(tmp_path)), ask_secret=lambda _: CARD_A, session_factory=FakeSession,
                    drivers={"toss": drv}, wait=lambda _: "")
    out = capsys.readouterr().out
    assert code == 0 and "결과: 찾음" in out and "가게 이름: 읽음" in out
    assert "합성상점" not in out and CARD_A not in out and "9410-****-****-1111" in out
    assert "상점명" in out                                            # 가린 화면 구조는 보인다
    assert list((tmp_path / "_내부" / "pg_debug").glob("toss-*.txt"))
    assert drv.filled == [("try#0", CARD_A)]
    code = main_try(_ns(show=True), ask_secret=lambda _: CARD_A, session_factory=FakeSession,
                    drivers={"toss": drv}, wait=lambda _: "")
    assert code == 0 and "가게: 합성상점" in capsys.readouterr().out


def test_try_one_lookup_refuses_what_it_cannot_do(fast, capsys):
    from kafa.lookup.pg_try import main_try
    kw = {"ask_secret": lambda _: CARD_A, "session_factory": FakeSession, "drivers": {"toss": FakeDriver({})},
              "wait": lambda _: ""}
    assert main_try(_ns(site="가나다인쇄소"), **kw) == 2
    assert main_try(_ns(site="NHN KCP"), **kw) == 2
    assert main_try(_ns(date="12월"), **kw) == 2
    assert main_try(_ns(), **{**kw, "ask_secret": lambda _: "1234"}) == 2
    assert main_try(_ns(client="없는곳"), **kw) == 2
    assert main_try(_ns(), **kw) == 1                                 # 없음 → 종료코드 1
    assert "결과: 없음" in capsys.readouterr().out
    cards.add_card("가나상사", CARD_B)
    assert main_try(_ns(client="가나상사"), **{**kw, "drivers": {"toss": FakeDriver({CARD_B: HIT})}}) == 0


# ── 파일로 한꺼번에 · 한 건(화면) ──

def _wait_job(ctx):
    for _ in range(200):
        if not (ctx.pg_job and ctx.pg_job.running):
            return
        time.sleep(0.03)


def test_file_rows_from_wehago_download_or_card_statement(tmp_path):
    from kafa.lookup.pg_file import read_rows, targets_from_rows
    from tests.test_app import _todo, _xlsx_bytes
    rows = [_todo(vendor="토스페이먼츠(주)"), _todo(vendor="가나다인쇄소", day="03-16"), _todo(vendor="(주)다날", day="03-17")]
    rows[2][9] = 9900                                               # 소액도 넣은 파일이면 조회한다
    w = tmp_path / "위하고.xlsx"
    w.write_bytes(_xlsx_bytes(tmp_path, rows))
    got, kind = read_rows(w)
    assert kind == "위하고 신용카드 파일" and [(r.row, r.date, r.amount) for r in got][:1] == [(1, "2026-03-15", 22000)]
    ts = targets_from_rows(got, "위하고.xlsx", client="가나상사")
    assert [(t.site, t.amount, t.key) for t in ts] == [("토스페이먼츠", 22000, "파일:위하고.xlsx#1"),
                                                      ("다날", 9900, "파일:위하고.xlsx#3")]
    assert ts[0].client == "가나상사"
    c = tmp_path / "이용내역.csv"
    c.write_text("카드 이용내역\n이용일자,이용카드,가맹점명,이용금액\n2026.11.20,본인 9410-****-****-2222,KG이니시스,132000\n"
                 "2026.11.21,본인 9410-****-****-1111,가나식당,8000\n", encoding="utf-8")
    got, kind = read_rows(c)
    assert kind == "카드사 이용내역" and got[0].card_hint == "2222" and got[0].date == "2026-11-20"
    ts = targets_from_rows(got, "이용내역.csv")
    assert len(ts) == 1 and ts[0].driver == "inicis" and ts[0].card_hint == "2222"
    bad = tmp_path / "메모.csv"
    bad.write_text("아무,글\n1,2\n", encoding="utf-8")
    from kafa.lookup.pg_file import PgFileError
    with pytest.raises(PgFileError):
        read_rows(bad)


def test_card_matching_the_statement_goes_first(tmp_path, fast):
    cards.add_card("가나상사", CARD_A)
    cards.add_card("가나상사", CARD_B)
    drv = FakeDriver({CARD_B: HIT})
    t = _t()
    t.card_hint = "2222"
    LookupJob(base=tmp_path, targets=[t], drivers={"toss": drv}, session_factory=FakeSession).run()
    assert [n for _, n in drv.filled] == [CARD_B]                     # 뒤 4자리가 맞는 카드부터 — 한 번에 찾음


def test_screen_file_batch_and_single_lookup(tmp_path, fast):
    import openpyxl

    from kafa.screen.server import make_server
    from tests.test_app import _call, _todo, _xlsx_bytes
    base = tmp_path / "kafa"
    srv = make_server(base, port=0, opener=lambda p: None)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}"
    ctx = srv.kafa_ctx
    try:
        code, sites = _call(url + "/api/pg-sites")
        assert {s["name"] for s in sites["sites"]} == {"토스페이먼츠", "케이지이니시스", "나이스페이먼츠", "다날",
                                                       "스마트로", "한국신용카드결제", "페이레터", "갤럭시아머니트리",
                                                       "엔에이치엔한국사이버결제", "웰컴페이먼츠"}
        assert _call(url + "/api/pg-file")[1]["file"] is None
        code, r = _call(url + "/api/pg-file-start", {"client": "고객A"})
        assert code == 400 and "파일을 넣어" in r["error"]
        rows = [_todo(vendor="토스페이먼츠"), _todo(vendor="가나다인쇄소", day="03-16"), _todo(vendor="다날", day="03-17")]
        data = base64.b64encode(_xlsx_bytes(tmp_path, rows)).decode()
        code, st = _call(url + "/api/pg-file-load", {"filename": "C:\\받은\\11월.xlsx", "data": data})
        assert code == 200 and st["file"] == "11월.xlsx" and st["rows"] == 3 and len(st["targets"]) == 2
        assert (base / "5_대행사조회" / "받은파일" / "11월.xlsx").exists()
        assert _call(url + "/api/pg-file-load", {"filename": "a.pdf", "data": data})[0] == 400
        code, r = _call(url + "/api/pg-file-start", {})
        assert code == 400 and "카드번호" in r["error"]

        ctx.pg_session = FakeSession
        ctx.pg_drivers = {"toss": FakeDriver({CARD_A: HIT.replace("55,000", "22,000")}), "danal": FakeDriver({}, name="danal")}
        code, r = _call(url + "/api/pg-file-start", {"number": "9410-0000-0000-1111"})   # 바로 친 번호 — 저장 안 함
        assert code == 200 and r["count"] == 2
        _wait_job(ctx)
        assert cards.load_cards() == {}                               # 바로 친 카드번호는 남지 않는다
        code, st = _call(url + "/api/pg-file")
        assert [t["status"] for t in st["targets"]] == [FOUND, NONE] and st["result"] == "11월_조회결과.xlsx"
        assert st["targets"][0]["skeleton"] and "합성상점" not in st["targets"][0]["skeleton"]
        ws = openpyxl.load_workbook(base / "5_대행사조회" / "11월_조회결과.xlsx").active
        got = [[c.value for c in r] for r in ws.iter_rows(min_row=2)]
        assert str(got[0][1])[:10] == "2026-03-15"                  # 결제일은 엑셀 날짜 칸(여섯 번째 써 보기 낮음 — 글자였다)
        assert got[0][:1] + got[0][2:8] == [1, "토스페이먼츠", "토스페이먼츠", 22000, FOUND, "합성상점", "합성상품"]
        assert got[0][9] == "9410-****-****-1111" and got[1][5] == NONE
        assert CARD_A not in json.dumps(got, ensure_ascii=False, default=str)
        assert _call(url + "/api/pg-file-export", {})[0] == 200
        assert _call(url + "/api/open", {"what": "pg"})[0] == 200

        code, r = _call(url + "/api/pg-one-start", {"site": "토스페이먼츠", "date": "", "amount": "1", "number": CARD_A})
        assert code == 400 and "결제일" in r["error"]
        code, r = _call(url + "/api/pg-one-start", {"site": "가나다인쇄소", "date": "2026-03-15", "amount": "1", "number": CARD_A})
        assert code == 400
        code, r = _call(url + "/api/pg-one-start", {"site": "토스페이먼츠", "date": "2026-03-15", "amount": "22,000"})
        assert code == 400 and "카드" in r["error"]
        code, r = _call(url + "/api/pg-one-start", {"site": "토스페이먼츠", "date": "2026-03-15", "amount": "22,000", "number": CARD_A})
        assert code == 200 and r["auto"]
        _wait_job(ctx)
        code, one = _call(url + "/api/pg-one")
        assert (one["status"], one["merchant"], one["card"]) == (FOUND, "합성상점", "9410-****-****-1111")
        assert not any(k.startswith("한건") for k in load_results(base))  # 한 건 조회는 기록에 남기지 않는다
        cards.add_card("고객A", CARD_B)
        code, r = _call(url + "/api/pg-one-start", {"site": "토스페이먼츠", "date": "2026-03-15", "amount": "22000",
                                                     "client": "고객A", "card_index": "5"})
        assert code == 400 and "그 카드" in r["error"]
        code, r = _call(url + "/api/pg-one-start", {"site": "토스페이먼츠", "date": "2026-03-15", "amount": "22000",
                                                     "client": "고객A", "card_index": "0"})
        assert code == 200
        _wait_job(ctx)
        assert _call(url + "/api/pg-one")[1]["status"] == NONE
    finally:
        srv.shutdown()
        srv.server_close()


def test_job_is_running_until_the_result_file_is_written(tmp_path, fast):
    """끝난 것으로 보일 때는 결과(on_done)가 이미 다 쓰여 있다 — 반쯤 쓴 엑셀을 읽지 않게."""
    seen = []
    cards.add_card("가나상사", CARD_A)
    job = LookupJob(base=tmp_path, targets=[_t()], drivers={"toss": FakeDriver({CARD_A: HIT})},
                    session_factory=FakeSession, on_done=lambda j: seen.append(j.running))
    job.run()
    assert seen == [True] and not job.running


@pytest.mark.parametrize("vendor", ["(주)케이지이니시스", "주식회사 케이지이니시스", "케이지이니시스(주)", "㈜케이지이니시스",
                                    "(주)KG이니시스", "KG 이니시스", "케이지 이니시스"])
def test_inicis_name_variants_are_lookup_targets(vendor):
    """카드 내역의 이니시스 표기는 여러 가지다 — 모두 결제대행사로 보고 이니시스 조회 대상으로 넣는다."""
    from kafa.lookup.pg_auto import targets_from_sheet
    from kafa.rules.agents import agent_of
    assert agent_of(vendor)[0] == "결제대행"
    (t,) = targets_from_sheet([{"vendor": vendor, "date": "2026-11-25", "total": "132000", "client": "가",
                                "key": "f#1", "file": "f", "row": 1}])
    assert t.driver == "inicis" and not t.auto                             # 보안문자는 사람이


def test_naver_pay_is_found_in_the_app_order_not_by_card_lookup():
    """네이버파이낸셜(네이버페이)은 카드번호로 조회하는 공개 화면이 없다 — 수임처 계정의 결제내역으로만(app_order)."""
    from kafa.lookup.pg_auto import targets_from_sheet
    from kafa.lookup.stage2 import APP_ORDER, route_for
    from kafa.rules.agents import agent_of
    for vendor in ("네이버파이낸셜 주식회사", "네이버파이낸셜(주)"):
        assert agent_of(vendor)[0] == "결제대행"
        assert route_for(vendor)[0] == APP_ORDER
        assert targets_from_sheet([{"vendor": vendor, "date": "2026-11-25", "total": "132000", "client": "가",
                                    "key": "f#1", "file": "f", "row": 1}]) == []


# ── 카드 여러 장 한꺼번에(붙여넣기 · 위하고 거래처등록 카드 목록 같은 표) ──

def test_find_numbers_in_pasted_text_and_names():
    pairs, bad = cards.find_numbers("9410-0000-0000-1111 신한 법인\n9410 0000 0000 2222\t국민\t001\t사용\n"
                                    "1234-****-****-5678 가려진 것\n3700-000000-12345 아멕스\n"
                                    "사업자 123-45-67890 · 전화 010-1234-5678\n9410-00**-****-3333")
    assert pairs == [("9410000000001111", "신한 법인"), ("9410000000002222", "국민 사용"),
                     ("370000000012345", "아멕스"), ("941000******3333", "")]
    assert bad == 1                                                     # 앞 6자리가 가려진 번호는 쓸 수 없다


def test_card_import_from_a_table_file_skips_duplicates(tmp_path):
    import openpyxl

    from kafa.desk import Paths
    from kafa.screen import actions as a
    from kafa.screen.server import Ctx
    b = tmp_path / "kafa"
    Paths(b).ensure()
    ctx = Ctx(base=b)
    cards.add_card("고객A", CARD_A, "이미 있음")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["코드", "카드번호", "카드명", "카드사", "사용"])            # 합성 — 칸 이름은 보지 않는다
    ws.append(["99601", "9410-0000-0000-1111", "법인카드", "신한카드", "여"])
    ws.append(["99602", "9410000000002222", "체크카드", "국민카드", "여"])
    ws.append(["99603", "1234-****-****-5678", "가린 것", "", "부"])
    buf = tmp_path / "카드.xlsx"
    wb.save(buf)
    data = base64.b64encode(buf.read_bytes()).decode()
    r = a.card_import(ctx, "고객A", "C:\\받은\\카드.xlsx", data)
    assert r["added"] == ["9410-****-****-2222"] and r["duplicates"] == 1 and r["unusable"] == 1
    assert [c["label"] for c in cards.masked_list("고객A")] == ["이미 있음", "체크카드 국민카드 여"]
    csv_bytes = "카드번호,카드명\n9410-0000-0000-3333,주유카드\n".encode("cp949")
    r = a.card_import(ctx, "고객A", "카드.csv", base64.b64encode(csv_bytes).decode())
    assert r["added"] == ["9410-****-****-3333"]
    with pytest.raises(a.ActionError):
        a.card_import(ctx, "고객A", "카드.pdf", data)
    with pytest.raises(a.ActionError) as e:
        a.card_add_many(ctx, "고객A", "1234-****-****-5678")
    assert "가려진 번호 1개" in str(e.value)
    r = a.card_add_many(ctx, "고객B", "9410-0000-0000-4444 신한\n9410-0000-0000-4444 신한")
    assert r["added"] == ["9410-****-****-4444"] and r["duplicates"] == 1
    assert CARD_A not in json.dumps(r)                                    # 화면에 가는 것엔 번호가 없다


# ── 2026-12-12 대행사 늘리기 — 스마트로 · KOCES · 페이레터 · 빌게이트, 조회기 없는 곳은 '조회 화면 열기' ──

@pytest.mark.parametrize("vendor, site, driver", [
    ("(주)스마트로", "스마트로", "smartro"), ("한국신용카드결제(주)", "한국신용카드결제", "koces"),
    ("페이레터(주)", "페이레터", "payletter"), ("갤럭시아머니트리(주)", "갤럭시아머니트리", "billgate"),
    ("엔에이치엔케이씨피(주)", "엔에이치엔한국사이버결제", "kcp"), ("웰컴페이먼츠(주)", "웰컴페이먼츠", "welcome"),
    ("주식회사 케이지모빌리언스", "케이지모빌리언스", None),
    ("(주)다우데이타", "키움페이", None), ("헥토파이낸셜(주)", "헥토파이낸셜", None), ("(주)케이에스넷", "KSNET", None)])
def test_new_agents_route_to_their_lookup_page(vendor, site, driver):
    route, s = route_for(vendor)
    assert route == PG_PAGE and s["창구"] == site and s.get("driver") == driver
    assert driver is None or driver in pg_auto.DRIVERS
    assert s["주소"].startswith("https://")


def test_drivers_say_whether_a_person_is_needed():
    d = pg_auto.DRIVERS
    assert d["smartro"].auto and d["koces"].auto                         # 보안문자 없음 — 끝까지 프로그램이
    assert not d["payletter"].auto and not d["billgate"].auto            # 보안문자 — 사람이


def test_sites_without_a_driver_are_opened_for_a_person(tmp_path):
    from kafa.desk import Paths, prepare
    from kafa.screen import actions as a
    from kafa.screen.server import Ctx, sheet_state
    from tests.test_desk import _todo, _xlsx
    b = tmp_path / "kafa"
    Paths(b).ensure()
    _xlsx(b / "1_받은자료" / "고객A" / "3월.xlsx", [
        _todo(vendor="엔에이치엔케이씨피(주)", bizno="333-33-33336", 일자="03-03", 합계=44000),
        _todo(vendor="(주)다우데이타", bizno="333-33-33337", 일자="03-04", 합계=11000),
        _todo(vendor="(주)스마트로", bizno="333-33-33338", 일자="03-05", 합계=33000)])
    prepare(b)
    opened = []
    ctx = Ctx(base=b, opener=opened.append)
    keys = {r["vendor"]: r["key"] for r in sheet_state(ctx)["rows"]}
    info = a.pg_results(ctx)
    assert set(info["manual"]) == {keys["엔에이치엔케이씨피(주)"], keys["(주)다우데이타"]}
    kcp = info["manual"][keys["엔에이치엔케이씨피(주)"]]
    assert kcp["site"] == "엔에이치엔한국사이버결제" and "승인번호" in " ".join(kcp["inputs"])
    assert info["rows"][keys["(주)스마트로"]]["site"] == "스마트로"     # 조회기가 있는 곳은 '이 건 대행사 조회'
    counts = a.pg_state(ctx)["manual"]
    assert [(x["site"], x["count"], x["amount"]) for x in counts] == [("엔에이치엔한국사이버결제", 1, 44000), ("키움페이", 1, 11000)]
    a.pg_open_site(ctx, "키움페이")
    assert opened == ["https://www.kiwoompay.co.kr/main/payment_history"]
    with pytest.raises(a.ActionError):
        a.pg_open_site(ctx, "없는대행사")


def test_all_text_reads_result_frames_too():
    class F:
        def __init__(self, t):
            self.t = t

        def inner_text(self, sel):
            return self.t

    class P(F):
        def __init__(self):
            super().__init__("조회 화면")
            self.frames = [self, F("상점명 합성상점")]
            self.context = self
            self.pages = [self]

    assert pg_auto._all_text(P()) == "조회 화면\n상점명 합성상점"


def test_probe_saves_field_shapes_only(tmp_path):
    from types import SimpleNamespace

    from kafa.lookup.pg_try import main_probe

    class Frame:
        url = "https://www.kiwoompay.co.kr/main/payment_history"

        def evaluate(self, js):
            return [{"tag": "input", "type": "text", "id": "cardNo", "name": "", "visible": True, "maxlength": 16}]

    class Page:
        url = Frame.url

        def __init__(self):
            self.main_frame = Frame()
            self.frames = [self.main_frame]
            self.context = SimpleNamespace(pages=[self])

        def goto(self, url, **kw):
            self.went = url

        def title(self):
            return "결제내역 조회"

    class Sess:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def new_page(self):
            return Page()

    args = SimpleNamespace(site="키움페이", base=str(tmp_path), config_dir=None)
    assert main_probe(args, session_factory=Sess, wait=lambda: "") == 0
    saved = list((tmp_path / "_내부" / "pg_debug").glob("구조_키움페이_*.json"))
    data = json.loads(saved[0].read_text(encoding="utf-8"))
    assert data["pages"][0]["fields"] == [{"tag": "input", "type": "text", "id": "cardNo", "visible": True, "maxlength": 16}]
    assert main_probe(SimpleNamespace(site="처음보는회사", base=str(tmp_path), config_dir=None), session_factory=Sess) == 2


# ── KCP · 웰컴 반자동 — 승인번호가 있는 건(카드사 이용내역 · 한 건 조회)만 ──

def test_statement_approval_numbers_open_kcp_and_welcome(tmp_path):
    from kafa.lookup.pg_file import no_approval, read_rows, targets_from_rows
    c = tmp_path / "이용내역.csv"
    c.write_text("카드 이용내역\n이용일자,이용카드,가맹점명,이용금액,승인번호\n"
                 "2026.11.20,본인 9410-****-****-2222,엔에이치엔케이씨피(주),44000,30012345\n"
                 "2026.11.21,본인 9410-****-****-2222,웰컴페이먼츠(주),22000,30054321\n"
                 "2026.11.22,본인 9410-****-****-2222,엔에이치엔케이씨피(주),11000,\n", encoding="utf-8-sig")
    rows, kind = read_rows(c)
    assert kind == "카드사 이용내역" and [r.approval for r in rows] == ["30012345", "30054321", ""]
    ts = targets_from_rows(rows, "이용내역.csv")
    assert [(t.driver, t.approval, t.amount) for t in ts] == [("kcp", "30012345", 44000), ("welcome", "30054321", 22000)]
    assert no_approval(rows) == {"엔에이치엔한국사이버결제": 1}            # 승인번호 없는 KCP 건은 뺀다


def test_sheet_rows_need_approval_so_kcp_stays_manual():
    rows = [_row("a.xlsx#3", "엔에이치엔케이씨피(주)", "44000"), _row("a.xlsx#4", "토스페이먼츠", "55000")]
    assert [t.driver for t in targets_from_sheet(rows)] == ["toss"]        # 위하고 자료엔 승인번호가 없다


def test_assist_driver_tries_each_card_when_unknown_and_tells_what_to_type(tmp_path, fast):
    cards.add_card("가나상사", CARD_A)
    cards.add_card("가나상사", CARD_B)

    class Assist(FakeDriver):
        assist = True
        needs_approval = True

    drv = Assist({}, name="welcome", auto=False)
    seen = []
    t = _t(driver="welcome")
    t.approval = "30054321"
    job = LookupJob(base=tmp_path, targets=[t], drivers={"welcome": drv}, session_factory=FakeSession)
    orig = job._set

    def spy(key, **kw):
        if kw.get("status") == pg_auto.HUMAN:
            seen.append(kw.get("note"))
        orig(key, **kw)

    job._set = spy
    job.run()
    # 어느 카드인지 모른다(뒤 4자리가 없다) — 카드마다 창을 새로 열어 차례로, 안내에 몇 번째인지
    assert len(drv.filled) == 2
    assert seen == [f"창에 넣을 것 — 카드 앞 6 · 뒤 4(1/2장째): {CARD_A[:6]}…{CARD_A[-4:]} / 승인번호 30054321 / 날짜 2026-03-15 / 금액 55,000원",
                    f"창에 넣을 것 — 카드 앞 6 · 뒤 4(2/2장째): {CARD_B[:6]}…{CARD_B[-4:]} / 승인번호 30054321 / 날짜 2026-03-15 / 금액 55,000원"]


def test_assist_driver_uses_only_the_matching_card(tmp_path, fast):
    cards.add_card("가나상사", CARD_A)
    cards.add_card("가나상사", CARD_B)

    class Assist(FakeDriver):
        assist = True
        needs_approval = True

    drv = Assist({}, name="welcome", auto=False)
    seen = []
    t = _t(driver="welcome")
    t.approval, t.card_hint = "30054321", CARD_B[-4:]
    job = LookupJob(base=tmp_path, targets=[t], drivers={"welcome": drv}, session_factory=FakeSession)
    orig = job._set

    def spy(key, **kw):
        if kw.get("status") == pg_auto.HUMAN:
            seen.append(kw.get("note"))
        orig(key, **kw)

    job._set = spy
    job.run()
    assert len(seen) == 1 and CARD_B[-4:] in seen[0] and "장째" not in seen[0]       # 뒤 4자리가 맞는 카드 한 장만


def test_one_lookup_asks_for_the_approval_number_where_needed(tmp_path):
    from kafa.desk import Paths
    from kafa.screen import actions as a
    from kafa.screen.server import Ctx
    b = tmp_path / "kafa"
    Paths(b).ensure()
    ctx = Ctx(base=b)
    with pytest.raises(a.ActionError) as e:
        a.pg_one_start(ctx, "엔에이치엔한국사이버결제", "2026-11-20", "44000", number=CARD_A)
    assert "승인번호" in str(e.value)
    sites = {s["name"]: s for s in a.pg_sites(ctx)["sites"]}
    assert sites["엔에이치엔한국사이버결제"]["approval"] and not sites["토스페이먼츠"]["approval"]


# ── 파일로 한꺼번에 찾은 결과 → 전표 검토의 같은 건 ──

def _srow(key, vendor, total, client="고객A", date="2026-03-03", exclude=False):
    f, r = key.split("#")
    return {"key": key, "file": f, "row": int(r), "client": client, "date": date, "vendor": vendor,
            "total": total, "exclude": exclude}


def _frec(site="엔에이치엔한국사이버결제", amount=44000, date="2026-03-03", client="고객A", status=FOUND):
    return {"status": status, "site": site, "date": date, "amount": amount, "client": client,
            "merchant": "합성상점", "product": "합성상품"}


def test_link_file_results_only_to_a_single_matching_row():
    from kafa.lookup.pg_file import link_file_results
    rows = [_srow("a.xlsx#1", "엔에이치엔케이씨피(주)", "44000"),                 # 표기가 달라도 창구(KCP)로 맞춘다
            _srow("a.xlsx#2", "엔에이치엔케이씨피(주)", "44000", client="고객B"),
            _srow("a.xlsx#3", "토스페이먼츠(주)", "44000"),                        # 다른 대행사
            _srow("a.xlsx#4", "엔에이치엔케이씨피(주)", "12000", date="2026-03-05"),
            _srow("a.xlsx#5", "엔에이치엔케이씨피(주)", "12000", date="2026-03-05")]  # 같은 건이 둘 — 잇지 않는다
    res = {"파일:이용내역.csv#1": _frec(), "파일:이용내역.csv#2": _frec(amount=12000, date="2026-03-05"),
           "파일:이용내역.csv#3": _frec(status=NONE), "a.xlsx#9": _frec()}
    got = link_file_results(rows, res)
    assert list(got) == ["a.xlsx#1"] and got["a.xlsx#1"]["from"] == "파일:이용내역.csv#1"
    any_client = link_file_results(rows, {"파일:x#1": _frec(client="")})
    assert any_client == {}                                                # 수임처를 모르면 고객A · 고객B 둘 — 잇지 않는다
    rows[1]["exclude"] = True
    assert list(link_file_results(rows, {"파일:x#1": _frec(client="")})) == ["a.xlsx#1"]


def test_file_lookup_result_lands_on_the_review_row(tmp_path, fast):
    from kafa.desk import Paths, prepare
    from kafa.screen import actions as a
    from kafa.screen.server import Ctx, sheet_state
    from tests.test_desk import _todo, _xlsx
    b = tmp_path / "kafa"
    Paths(b).ensure()
    _xlsx(b / "1_받은자료" / "고객A" / "3월.xlsx", [
        _todo(vendor="엔에이치엔케이씨피(주)", bizno="333-33-33336", 일자="03-03", 합계=44000),
        _todo(vendor="토스페이먼츠(주)", bizno="333-33-33331", 일자="03-04", 합계=55000)])
    prepare(b)
    ctx = Ctx(base=b)
    keys = {r["vendor"]: r["key"] for r in sheet_state(ctx)["rows"]}
    cards.add_card("고객A", CARD_A)
    csv_text = ("카드 이용내역\n이용일자,이용카드,가맹점명,이용금액,승인번호\n"
                "2026.03.03,9410-****-****-1111,NHN KCP,44000,30012345\n"
                "2026.03.04,9410-****-****-1111,토스페이먼츠,55000,30054321\n")
    a.pg_file_load(ctx, "이용내역.csv", base64.b64encode(csv_text.encode("utf-8-sig")).decode())
    ctx.pg_session = FakeSession
    ctx.pg_drivers = {"kcp": FakeDriver({CARD_A: HIT.replace("55,000", "44,000")}, name="kcp", auto=False),
                      "toss": FakeDriver({CARD_A: HIT})}
    assert a.pg_file_start(ctx, client="고객A")["count"] == 2
    for _ in range(200):
        if not ctx.pg_job.running:
            break
        time.sleep(0.05)
    memo = {r["vendor"]: r["memo"] for r in sheet_state(ctx)["rows"]}
    assert memo["엔에이치엔케이씨피(주)"] == "[대행사 조회 엔에이치엔한국사이버결제] 합성상점 · 합성상품"
    assert memo["토스페이먼츠(주)"] == "[대행사 조회 토스페이먼츠] 합성상점 · 합성상품"
    info = a.pg_results(ctx)
    assert info["results"][keys["엔에이치엔케이씨피(주)"]]["merchant"] == "합성상점"   # KCP(이번 달 전표로는 못 하는 곳)도
    assert info["rows"][keys["토스페이먼츠(주)"]]["status"] == FOUND and info["rows"][keys["토스페이먼츠(주)"]]["linked"]
    assert info["todo"] == 0                                               # 파일로 찾은 건은 다시 조회하지 않는다
    assert a.pg_file_state(ctx)["linked"] == 2
    with pytest.raises(a.ActionError):
        a.pg_start(ctx)


# ── 위하고 카드 Code 로 결제 카드부터(2026-12-19 아드님: 카드사_Code 는 카드마다 고유 — 거래처등록 › 카드의 코드) ──

def test_card_code_puts_the_paying_card_first(tmp_path, fast):
    cards.upsert_many("가나상사", [{"number": CARD_A, "label": "", "kind": "", "code": "00101"},
                                   {"number": CARD_B, "label": "", "kind": "", "code": "00102"}])
    t = _t()
    t.card_code = "0000000102"                                        # 앞 0 은 같게
    drv = FakeDriver({CARD_A: HIT, CARD_B: HIT})
    LookupJob(base=tmp_path, targets=[t], drivers={"toss": drv}, session_factory=FakeSession).run()
    assert [n for _, n in drv.filled] == [CARD_B]                     # 결제한 카드로 바로 찾음
    t2 = _t(driver="inicis")
    t2.card_code = "101"
    assert [c["number"] for c in pg_auto.order_cards(cards.candidates("가나상사"), t2)] == [CARD_A, CARD_B]


def test_grid_read_file_gives_each_pg_row_its_card(tmp_path, fast, monkeypatch):
    """대행사 조회 › 위하고 표 넣기(결제 카드) — 열린 회사 사업자번호로 수임처를 찾아 두고, 조회 표에 '결제 카드 앎', 조회는 그 카드부터."""
    import base64
    import json

    from kafa.desk import Paths, prepare
    from kafa.screen import actions as a
    from kafa.screen.server import Ctx, sheet_state
    from tests.test_desk import _todo, _xlsx
    b = tmp_path / "kafa"
    Paths(b).ensure()
    _xlsx(b / "1_받은자료" / "고객A" / "3월.xlsx", [_todo(vendor="토스페이먼츠(주)", bizno="333-33-33331", 일자="03-10", 합계=55000),
                                                  _todo(vendor="토스페이먼츠(주)", bizno="333-33-33331", 일자="03-11", 합계=44000)])
    prepare(b)
    ctx = Ctx(base=b)
    cards.upsert_many("고객A", [{"number": CARD_A, "label": "", "kind": "", "code": "101"}, {"number": CARD_B, "label": "", "kind": "", "code": "102"}])
    monkeypatch.setattr(a, "clients_overview", lambda ctx: [{"name": "고객A", "bizno": "123-45-67891"}])
    rows = [{"date": "20260310", "vendor": "토스페이먼츠(주)", "total": 55000, "card_code": "0000000102"},
            {"date": "20260311", "vendor": "토스페이먼츠", "total": 44000, "card_code": ""}]
    body = {"kind": "kafa-wehago-grid", "version": 1, "company_bizno": "1234567891", "rows": rows}
    data = base64.b64encode(json.dumps(body, ensure_ascii=False).encode()).decode()
    with pytest.raises(a.ActionError, match="수임처를 찾지 못했습니다"):
        a.wehago_grid_put(ctx, "kafa_위하고표_t.json",
                          base64.b64encode(json.dumps({**body, "company_bizno": "2222222227"}).encode()).decode())
    r = a.wehago_grid_put(ctx, "kafa_위하고표_t.json", data)
    assert (r["client"], r["rows"], r["cards_in_file"], r["cards_matched"], r["cards_registered"]) == ("고객A", 2, 1, 1, 2)
    keys = {r["date"][-5:]: r["key"] for r in sheet_state(ctx)["rows"]}
    st = {x["key"]: x for x in a.pg_state(ctx)["targets"]}
    assert st[keys["03-10"]]["card_known"] is True and st[keys["03-11"]]["card_known"] is False
    assert "card_code" not in st[keys["03-10"]]
    ctx.pg_session = FakeSession
    drv = FakeDriver({CARD_A: HIT, CARD_B: HIT})
    ctx.pg_drivers = {"toss": drv}
    a.pg_start(ctx, [keys["03-10"]])
    for _ in range(100):
        if not ctx.pg_job.running:
            break
        time.sleep(0.05)
    assert [n for _, n in drv.filled] == [CARD_B]


def test_same_code_on_two_cards_does_not_narrow_the_human_site(tmp_path, fast):
    """재발급 등으로 같은 Code 카드가 둘이면 보안문자 곳에서도 한 장으로 줄이지 않는다(검토)."""
    cards.upsert_many("가나상사", [{"number": CARD_A, "label": "", "kind": "", "code": "99601"},
                                   {"number": CARD_B, "label": "", "kind": "", "code": "99601"}])
    t = _t(driver="inicis")
    t.card_code = "0000099601"
    drv = FakeDriver({CARD_B: HIT}, name="inicis")
    drv.assist = True
    LookupJob(base=tmp_path, targets=[t], drivers={"inicis": drv}, session_factory=FakeSession).run()
    assert [n for _, n in drv.filled] == [CARD_A, CARD_B]


def test_intake_takes_the_grid_read_file_as_card_codes(tmp_path, monkeypatch):
    """자료 넣기에 위하고 표 읽기 파일(json)도 — 처리할 자료가 아니라 그 수임처의 결제 카드로(2026-12-19 사용자: 수집할 때 그 정보도).
    열린 회사 사업자번호가 그 수임처와 다르면 넣지 않는다."""
    import base64
    import json

    from kafa.desk import Paths
    from kafa.screen import actions as a
    from kafa.screen.server import Ctx
    b = tmp_path / "kafa"
    Paths(b).ensure()
    ctx = Ctx(base=b)
    cards.upsert_many("고객A", [{"number": CARD_A, "label": "", "kind": "", "code": "101"}])
    monkeypatch.setattr(a, "clients_overview", lambda ctx: [{"name": "고객A", "bizno": "123-45-67891"}])
    body = {"kind": "kafa-wehago-grid", "version": 1, "company_bizno": "1234567891", "read_at": "2026-12-19T02:04:00Z",
            "rows": [{"date": "20260310", "vendor": "토스페이먼츠", "total": 55000, "card_code": "0000000101"},
                     {"date": "20260311", "vendor": "가게", "total": 1100, "card_code": "0000000102"}]}
    enc = lambda d: base64.b64encode(json.dumps(d, ensure_ascii=False).encode()).decode()   # noqa: E731
    r = a.save_upload(ctx, "고객A", "kafa_위하고표_t.json", enc({**body, "company_bizno": "2222222227"}))
    assert r["grid"] and not r["checked"] and r["why"] == "differs"         # 사람이 고른 줄을 믿는다 — 넣고 알리기만(2026-12-19 사용자)
    r = a.save_upload(ctx, "고객A", "kafa_위하고표_t.json", enc(body))
    assert r["grid"] and r["checked"] and (r["rows"], r["cards_in_file"], r["cards_matched"]) == (2, 2, 1)
    assert not list((b / "1_받은자료").rglob("*.json"))                       # 받은자료(처리할 자료)에는 넣지 않는다
    assert a._grid_card_index(ctx, "고객A")[("2026-03-10", "토스페이먼츠", 55000)] == "0000000101"


def test_intake_grid_read_follows_the_chosen_row_and_trash_takes_it(tmp_path, monkeypatch):
    """사람이 고른 수임처 줄을 믿는다(2026-12-19 사용자 — 예전엔 다른 수임처 번호면 거절) · 수임처를 지우면 대조 · 표 읽기도 휴지통으로(검토)."""
    import base64
    import json

    from kafa.desk import Paths
    from kafa.screen import actions as a
    from kafa.screen.server import Ctx
    b = tmp_path / "kafa"
    Paths(b).ensure()
    ctx = Ctx(base=b)
    a.client_save(ctx, "고객B", {"client_type": "corporate"}, new=True)
    real = a.clients_overview
    monkeypatch.setattr(a, "clients_overview", lambda ctx: [{"name": "고객A", "bizno": "123-45-67891"}, {"name": "고객B", "bizno": ""}])
    body = {"kind": "kafa-wehago-grid", "version": 1, "company_bizno": "1234567891",
            "rows": [{"date": "20260310", "vendor": "가게", "total": 1100, "card_code": "101"}]}
    enc = lambda d: base64.b64encode(json.dumps(d, ensure_ascii=False).encode()).decode()   # noqa: E731
    r = a.save_upload(ctx, "고객B", "kafa_위하고표_t.json", enc(body))        # 다른 수임처 번호여도 고른 줄대로(2026-12-19 사용자)
    assert r["grid"] and not r["checked"] and r["why"] == "differs"          # 화면 번호는 고객A 것 — 고른 줄대로 넣고 다르다고
    r = a.save_upload(ctx, "고객B", "kafa_위하고표_t.json", enc({**body, "company_bizno": ""}))
    assert r["why"] == "no_client_bizno"
    monkeypatch.setattr(a, "clients_overview", real)
    assert (b / "_내부" / "대조" / "고객B").is_dir()
    a.remove_client(ctx, "고객B")
    assert not (b / "_내부" / "대조" / "고객B").exists()
    assert a._grid_card_index(ctx, "고객B") == {}
    it = next(x for x in a.trash_list(ctx)["items"] if "고객B" in x.get("name", ""))
    a.trash_restore(ctx, it["id"])                                         # 되살리면 대조 · 표 읽기도 돌아온다
    assert list((b / "_내부" / "대조" / "고객B").glob("위하고표_*.json"))


def test_manual_pg_row_takes_an_approval_number_and_a_found_store(tmp_path):
    """2026-12-20 대행사 조회 확장 2단계 — 승인번호가 꼭 필요한 대행사 건(KCP)에 승인번호를 적고(이 PC 에만), 조회 화면에서 직접 찾은 가게를
    그 건에 적으면 메모 '[직접 찾음 …]'와 오른쪽 칸 · 계정 추천으로 이어진다. 날짜 · 금액만 같은 다른 대행사 건에는 붙지 않는다."""
    from kafa.desk import Paths, prepare
    from kafa.lookup import approvals
    from kafa.screen import actions as a
    from kafa.screen.server import Ctx, sheet_state
    from tests.test_desk import _todo, _xlsx
    b = tmp_path / "kafa"
    Paths(b).ensure()
    _xlsx(b / "1_받은자료" / "고객A" / "3월.xlsx", [
        _todo(vendor="엔에이치엔케이씨피(주)", bizno="333-33-33336", 일자="03-03", 합계=44000),
        _todo(vendor="엔에이치엔케이씨피(주)", bizno="333-33-33336", 일자="03-03", 합계=44000)])
    prepare(b)
    ctx = Ctx(base=b)
    k1, k2 = [r["key"] for r in sheet_state(ctx)["rows"]]
    with pytest.raises(a.ActionError):
        a.pg_approval_save(ctx, "없는#1", "12345678")
    with pytest.raises(a.ActionError):
        a.pg_approval_save(ctx, k1, "12")                                  # 너무 짧다
    assert a.pg_approval_save(ctx, k1, "1234-5678")["approval"] == "12345678"
    info = a.pg_results(ctx)
    assert info["approvals"] == {k1: "12345678"} and k1 in info["manual"]
    a.pg_answer_add(ctx, "고객A", [{"key": k1, "merchant": "가상가게", "product": "가상상품"}])
    info = a.pg_results(ctx)
    assert info["answers"][k1]["merchant"] == "가상가게" and info["answers"][k1]["self"] and k2 not in info["answers"]
    memo = {r["key"]: r["memo"] for r in sheet_state(ctx)["rows"]}
    assert memo[k1].startswith("[직접 찾음 ") and "가상가게" in memo[k1] and not memo[k2]
    a.pg_approval_save(ctx, k1, "")                                        # 지우기
    assert approvals._read(b / "_내부") == {}


def test_personal_card_keeps_the_approval_number_for_pg_lookup(tmp_path):
    """개인카드 넣기가 이용내역의 승인번호를 버리지 않는다 — 다운로드본 뒤 한 칸에 두고, 처리하기가 이 PC 의 승인번호 저장소에 남긴다."""
    from decimal import Decimal

    import openpyxl

    from kafa.desk import Paths, prepare
    from kafa.lookup import approvals
    from kafa.lookup.statements import StatementRow
    from kafa.personal_card import convert
    from kafa.screen.server import Ctx, sheet_state
    b = tmp_path / "kafa"
    Paths(b).ensure()
    dest = b / "1_받은자료" / "고객A" / "개인카드_3월.xlsx"
    convert([StatementRow(날짜="2026-03-03", 금액=Decimal(44000), 가맹점="엔에이치엔케이씨피(주)", 승인번호="87654321")], dest)
    head = [c.value for c in openpyxl.load_workbook(dest).active[1]]
    assert head[-1] == "승인번호" and len(head) == 20
    prepare(b)
    rows = sheet_state(Ctx(base=b))["rows"]
    key = rows[0]["key"]
    assert approvals.for_rows(b / "_내부", rows)[key] == "87654321"
    fp = approvals.fingerprint(rows[0]["date"], rows[0]["total"])
    approvals.put(b / "_내부", {key: ("11112222", fp)})                    # 담당자가 고친 것은
    prepare(b)
    assert approvals.for_rows(b / "_내부", rows)[key] == "11112222"        # 다시 처리해도 덮지 않는다
    # 같은 열쇠(같은 이름 파일 · 같은 행)를 다른 결제가 쓰면 붙지 않는다(반박 검토)
    assert approvals.for_rows(b / "_내부", [{**rows[0], "total": "1,000"}]) == {}


def test_approval_survives_month_split_and_follows_rename_and_removal(tmp_path):
    """두 달에 걸친 개인카드 이용내역 — 처리하기 전 달별로 나눠도 승인번호 칸을 잃지 않는다. 수임처 이름 바꾸기를 따라가고 삭제하면 지운다(반박 검토)."""
    from decimal import Decimal

    from kafa.desk import Paths
    from kafa.lookup import approvals
    from kafa.lookup.statements import StatementRow
    from kafa.personal_card import convert
    from kafa.screen import actions as a
    from kafa.screen.server import Ctx, run_prepare, sheet_state
    b = tmp_path / "kafa"
    Paths(b).ensure()
    ctx = Ctx(base=b)
    a.client_save(ctx, "고객A", {}, new=True)
    from datetime import date, timedelta
    d2 = date.today().replace(day=3)
    d1 = d2 - timedelta(days=7)                                              # 지난달 · 이번 달(신고 기간 안)
    convert([StatementRow(날짜=d1.isoformat(), 금액=Decimal(33000), 가맹점="엔에이치엔케이씨피(주)", 승인번호="11110000"),
             StatementRow(날짜=d2.isoformat(), 금액=Decimal(44000), 가맹점="엔에이치엔케이씨피(주)", 승인번호="22220000")],
            b / "1_받은자료" / "고객A" / "개인카드_이용내역.xlsx")
    run_prepare(ctx, client="고객A")                                         # 처리하기 전 두 달을 나눈다
    rows = sheet_state(ctx)["rows"]
    got = approvals.for_rows(b / "_내부", rows)
    assert sorted(got.values()) == ["11110000", "22220000"] and all("월" in k for k in got)
    a.rename_client(ctx, "고객A", "고객B")
    rows = sheet_state(ctx)["rows"]
    assert sorted(approvals.for_rows(b / "_내부", rows).values()) == ["11110000", "22220000"]
    a.remove_client(ctx, "고객B")
    assert approvals._read(b / "_내부") == {}


def test_found_store_counts_as_found_and_feeds_the_hint(tmp_path):
    """'찾은 가게 적기'를 한 건은 조회 표에서도 '찾음'(찾은 가게 · 상품) · 조회할 N건에서 빠지고(두 번째 써 보기),
    이번 전표 검토에서 담당자가 직접 고른 같은 가게의 계정이 추천으로 이어진다(처리 이력이 없어도)."""
    from kafa.desk import Paths, prepare
    from kafa.screen import actions as a
    from kafa.screen.server import Ctx, sheet_state
    from tests.test_desk import _todo, _xlsx
    b = tmp_path / "kafa"
    Paths(b).ensure()
    _xlsx(b / "1_받은자료" / "고객A" / "3월.xlsx", [_todo(vendor="토스페이먼츠", bizno="444-44-44444", 일자="03-03", 합계=55000)])
    prepare(b)
    ctx = Ctx(base=b)
    k = sheet_state(ctx)["rows"][0]["key"]
    before = a.pg_results(ctx)
    assert k in before["rows"] and before["rows"][k]["status"] != "찾음"
    a.pg_answer_add(ctx, "고객A", [{"key": k, "merchant": "가상철물", "product": "못"}])
    info = a.pg_results(ctx)
    g = info["rows"][k]
    assert g["status"] == "찾음" and g["merchant"] == "가상철물" and g.get("answered")
    assert before["todo"] >= 1 and info["todo"] == before["todo"] - 1         # 홈 · 전표 검토의 '대행사 조회 N건'에서 빠진다
    st = a.pg_state(ctx)
    t = next(x for x in st["targets"] if x["key"] == k)
    assert t["status"] == "찾음" and t["product"] == "못"
    rows = [{"key": "f#2", "client": "고객A", "vendor": "토스페이먼츠"},
            {"key": "f#3", "client": "고객A", "vendor": "가상 철물", "chosen": "(판)소모품비", "suggested": ""},
            {"key": "f#4", "client": "고객A", "vendor": "가상철물", "chosen": "(판)복리후생비", "suggested": "(판)복리후생비"}]   # 추천 그대로는 쓰지 않는다
    h = a._merchant_hints(ctx, rows, {"f#2": {"merchant": "가상철물", "bizno": ""}})
    assert h["f#2"]["name"] == "(판)소모품비" and h["f#2"]["count"] == 1
