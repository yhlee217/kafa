"""찾은 실제 가게로 계정 추천 — 대행사 조회 · 수임처 답으로 찾은 가게를 이 수임처의 처리 이력과 맞춘다. 합성 데이터만."""
import json

from kafa.desk import Paths, finish, prepare
from kafa.screen import actions as a
from kafa.screen.server import Ctx, sheet_state
from tests.test_desk import _done, _set, _todo, _xlsx


def _history_then_agents(tmp_path):
    """2월: 위하고가 '(판)소모품비'로 채운 (주)합성상점(사업자번호 있음) — 업로드본까지 만들어 처리 이력에.
    3월: 토스 · 네이버페이 건(실제 가게 모름)."""
    b = tmp_path / "kafa"
    Paths(b).ensure()
    _xlsx(b / "1_받은자료" / "고객A" / "2월.xlsx", [
        _done(vendor="(주)합성상점", bizno="555-55-55556", 일자="02-03"),
        _done(vendor="(주)합성상점", bizno="555-55-55556", 일자="02-10"), _todo(일자="02-11")])
    prepare(b)
    _set(b, "가나다인쇄소", **{"확정 계정": "도서인쇄비"})
    assert finish(b).result.ok
    _xlsx(b / "1_받은자료" / "고객A" / "3월.xlsx", [
        _todo(vendor="토스페이먼츠(주)", bizno="333-33-33331", 일자="03-10", 합계=55000),
        _todo(vendor="네이버파이낸셜(주)", bizno="333-33-33333", 일자="03-12", 합계=39000),
        _todo(vendor="다날", bizno="333-33-33339", 일자="03-13", 합계=33000)])
    prepare(b)
    ctx = Ctx(base=b)
    keys = {r["vendor"]: r["key"] for r in sheet_state(ctx)["rows"]}
    return b, ctx, keys


def test_found_merchant_is_matched_to_this_clients_history(tmp_path):
    b, ctx, keys = _history_then_agents(tmp_path)
    store = b / "_내부" / "pg_lookup.json"
    store.write_text(json.dumps({
        keys["토스페이먼츠(주)"]: {"status": "찾음", "site": "토스페이먼츠", "date": "2026-03-10", "amount": 55000,
                                 "merchant": "합성상점 본점", "bizno": "555-55-55556"},          # 이름이 달라도 사업자번호로
        keys["다날"]: {"status": "찾음", "site": "다날", "date": "2026-03-13", "amount": 33000,
                     "merchant": "처음보는가게", "bizno": "999-99-99999"}}, ensure_ascii=False), encoding="utf-8")
    (b / "_내부" / "client_answers.json").write_text(json.dumps({"answers": [
        {"client": "고객A", "date": "2026-03-12", "amount": 39000, "site": "네이버파이낸셜",
         "merchant": "합성상점(주)", "product": "복사용지"}]}, ensure_ascii=False), encoding="utf-8")   # 이름만 — 법인 표기를 떼고
    hints = a.pg_results(ctx)["hints"]
    toss = hints[keys["토스페이먼츠(주)"]]
    assert (toss["name"], toss["by"], toss["count"], toss["total"]) == ("(판)소모품비", "사업자번호", 2, 2)
    naver = hints[keys["네이버파이낸셜(주)"]]
    assert (naver["name"], naver["by"]) == ("(판)소모품비", "가게 이름")
    assert keys["다날"] not in hints                                       # 이력에 없는 가게는 추천하지 않는다


def test_other_clients_history_is_not_used(tmp_path):
    b, ctx, keys = _history_then_agents(tmp_path)
    (b / "_내부" / "client_answers.json").write_text(json.dumps({"answers": [
        {"client": "고객A", "date": "2026-03-12", "amount": 39000, "site": "네이버파이낸셜", "merchant": "합성상점"}]},
        ensure_ascii=False), encoding="utf-8")
    import sqlite3
    con = sqlite3.connect(b / "_내부" / "kafa.db")
    con.execute("UPDATE vouchers SET client_id='고객B' WHERE 거래처='(주)합성상점'")       # 그 이력이 다른 수임처 것이면
    con.commit()
    con.close()
    assert a.pg_results(ctx)["hints"] == {}


def test_no_history_db_no_hints(tmp_path):
    b = tmp_path / "kafa"
    Paths(b).ensure()
    _xlsx(b / "1_받은자료" / "고객A" / "3월.xlsx", [_todo(vendor="토스페이먼츠(주)", bizno="333-33-33331", 일자="03-10")])
    prepare(b)
    assert a.pg_results(Ctx(base=b))["hints"] == {}
