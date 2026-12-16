"""같은 수임처의 다른 이름('[(109)] 갈비왕' ↔ '갈비왕') 맞추기 · 합치기, 카드 중복 막기 — 합성 값만(2026-12-16 사용자)."""
import json

import pytest

from kafa import client_info as ci
from kafa.clients import name_key, strip_code_prefix
from kafa.lookup import cards
from kafa.screen import wehago_clients as wc


def test_code_prefix_is_ignored_when_matching_but_corp_marks_stay_in_the_name():
    assert strip_code_prefix("[(109)] 갈비왕") == "갈비왕"
    assert strip_code_prefix("(109) 갈비왕") == "갈비왕" and strip_code_prefix("[109]갈비왕") == "갈비왕"
    assert strip_code_prefix("(주)갈비왕") == "(주)갈비왕"          # 법인 표기는 이름의 일부
    assert strip_code_prefix("[중요]") == "[중요]"                   # 떼면 비는 것은 그대로
    assert name_key("[(109)] 갈비왕") == name_key("갈비왕") == name_key("(주) 갈비왕")
    assert name_key("갈비왕 2호점") != name_key("갈비왕")


def test_wehago_import_matches_bracketed_name_and_fills_the_bizno():
    rec = {"item": "[(109)] 갈비왕  111-11-11119", "labels": {"사업자등록번호": "1111111119", "회사구분": "개인"}}
    p = wc.plan({"source": wc.SOURCE, "version": 1, "expected": 1, "read": 1, "records": [rec]}, {"갈비왕": ""})
    assert len(p.entries) == 1
    e = p.entries[0]
    assert e.match == "갈비왕" and e.how == "이름" and e.fields["bizno"] == "111-11-11119"
    p = wc.plan({"source": wc.SOURCE, "version": 1, "expected": 1, "read": 1, "records": [rec]}, {})
    assert p.entries[0].wehago_name == "갈비왕"                     # 새 수임처로 더할 때도 코드 표시 없이


@pytest.fixture
def ctx(tmp_path):
    from kafa.desk import Paths
    from kafa.screen.server import Ctx
    base = tmp_path / "kafa"
    Paths(base).ensure()
    return Ctx(base=base)


def test_survey_names_map_to_the_existing_client(ctx):
    from kafa.screen import actions as a
    a.client_save(ctx, "갈비왕", {}, new=True)
    got = a._same_names(ctx, {"[(109)] 갈비왕": {"client_type": "individual"}, "[(110)] 새식당": {"has_employees": False}})
    assert got == {"갈비왕": {"client_type": "individual"}, "새식당": {"has_employees": False}}


def test_merge_moves_everything_and_fills_blank_info(ctx):
    from kafa.screen import actions as a
    a.client_save(ctx, "갈비왕", {"client_type": "individual"}, new=True)
    a.client_save(ctx, "[(109)] 갈비왕", {}, new=True)
    ci.save("갈비왕", {"ceo": "가대표"})
    ci.save("[(109)] 갈비왕", {"bizno": "111-11-11119", "ceo": "다른이름"})
    cards.add_card("갈비왕", "941012******1111", "신한")
    cards.add_card("[(109)] 갈비왕", "9410123456781111", "")
    (ctx.base / "1_받은자료" / "[(109)] 갈비왕" / "11월.xlsx").write_bytes(b"x")
    assert a.duplicate_clients(ctx) == [{"keep": "갈비왕", "drop": "[(109)] 갈비왕"}]
    r = a.merge_clients(ctx, "[(109)] 갈비왕", "갈비왕")
    assert r["ok"] and r["files"] == 1
    info = ci.get("갈비왕")
    assert info["bizno"] == "111-11-11119" and info["ceo"] == "가대표"     # 빈 칸만 채웠다(있던 값은 그대로)
    assert ci.get("[(109)] 갈비왕") == {}
    assert [c["number"] for c in cards.load_cards()["갈비왕"]] == ["9410123456781111"]   # 같은 카드 하나(전체 번호)
    assert (ctx.base / "1_받은자료" / "갈비왕" / "11월.xlsx").exists()
    assert not (ctx.base / "1_받은자료" / "[(109)] 갈비왕").exists()
    names = [c["name"] for c in a.clients_overview(ctx)]
    assert "갈비왕" in names and "[(109)] 갈비왕" not in names and a.duplicate_clients(ctx) == []


def test_merge_refuses_different_bizno(ctx):
    from kafa.screen import actions as a
    a.client_save(ctx, "갈비왕", {}, new=True)
    a.client_save(ctx, "[(109)] 갈비왕", {}, new=True)
    ci.save("갈비왕", {"bizno": "111-11-11119"})
    ci.save("[(109)] 갈비왕", {"bizno": "222-22-22227"})
    assert a.duplicate_clients(ctx) == []                                 # 다른 사업자 — 같은 것으로 보지 않는다
    with pytest.raises(a.ActionError, match="사업자등록번호"):
        a.merge_clients(ctx, "[(109)] 갈비왕", "갈비왕")


def test_merge_moves_history_without_doubling(ctx):
    from kafa.screen import actions as a
    from kafa.store.db import VoucherStore
    a.client_save(ctx, "갈비왕", {}, new=True)
    a.client_save(ctx, "[(109)] 갈비왕", {}, new=True)
    db = ctx.base / "_내부" / "kafa.db"
    with VoucherStore(db) as s:
        for client in ("[(109)] 갈비왕", "갈비왕"):
            s._conn.execute("INSERT INTO vouchers(voucher_key, client_id, period, 거래일자, 거래처, 합계) VALUES(?,?,?,?,?,?)",
                            (client + "k", client, "2026-11", "2026-11-03", "가상식자재", "11000"))
        s._conn.execute("INSERT INTO vouchers(voucher_key, client_id, period, 거래일자, 거래처, 합계) VALUES(?,?,?,?,?,?)",
                        ("x", "[(109)] 갈비왕", "2026-11", "2026-11-04", "가상주유소", "55000"))
        s._conn.commit()
        s.rename_client("갈비왕", "갈비왕2")                              # 키를 이름으로 다시 계산해 두고
        s.rename_client("갈비왕2", "갈비왕")
    a.merge_clients(ctx, "[(109)] 갈비왕", "갈비왕")
    with VoucherStore(db) as s:
        rows = s._conn.execute("SELECT client_id, 거래처 FROM vouchers ORDER BY 거래처").fetchall()
    assert rows == [("갈비왕", "가상식자재"), ("갈비왕", "가상주유소")]     # 같은 거래는 한 번만


# ── 카드 중복 ──

def test_same_card_and_dedupe():
    assert cards.same_card("9410123456781111", "941012******1111")
    assert not cards.same_card("9410123456781111", "9410129999991111")   # 둘 다 전체 번호면 달라야 다른 카드
    assert not cards.same_card("941012******1111", "941012******2222")
    got = cards.dedupe([{"number": "941012******1111", "label": "신한"},
                        {"number": "9410123456781111", "label": "", "kind": "체크"},
                        {"number": "9410123456781111"}])
    assert got == [{"number": "9410123456781111", "label": "신한", "kind": "체크"}]


def test_add_paths_never_store_the_same_card_twice():
    cards.add_card("가상상사", "941012******1111", "신한")
    r = cards.add_card("가상상사", "9410-1234-5678-1111")               # 가린 번호의 전체 번호 — 바꿔 넣는다
    assert r.get("upgraded") and [c["number"] for c in cards.load_cards()["가상상사"]] == ["9410123456781111"]
    with pytest.raises(cards.CardError):
        cards.add_card("가상상사", "941012******1111")
    r = cards.add_many("가상상사", [("9410123456781111", "x"), ("941012******1111", "y"), ("9410999999992222", "국민")])
    assert r["duplicates"] == 2 and len(r["added"]) == 1
    r = cards.upsert_many("가상상사", [{"number": "941012******1111", "label": "", "kind": "신용"}])
    assert len(cards.load_cards()["가상상사"]) == 2


def test_duplicates_already_in_the_file_are_cleaned_on_load_and_save():
    p = cards.cards_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    import yaml
    p.write_text(yaml.safe_dump({"cards": {"가상상사": [{"number": "9410123456781111", "label": "a"},
                                                        {"number": "9410123456781111", "label": "a"},
                                                        {"number": "941012******1111", "label": "b"}]}}, allow_unicode=True),
                 encoding="utf-8")
    assert len(cards.load_cards()["가상상사"]) == 1
    assert [c["masked"] for c in cards.masked_list("가상상사")] == ["9410-****-****-1111"]
    cards.save_cards(cards.load_cards())
    assert len(yaml.safe_load(p.read_text(encoding="utf-8"))["cards"]["가상상사"]) == 1


_ = json
