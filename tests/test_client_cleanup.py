"""수임처 정리 표시 — 해지 · 폐업한 곳의 마지막 신고 기한, 같은 대표 · 같은 이름 줄기 묶음. 합성 값만."""
from datetime import date

from kafa import client_info as ci
from kafa.desk import Paths
from kafa.screen import actions as a
from kafa.screen.cleanup import final_filing, groups
from kafa.screen.server import Ctx


def test_final_filing_deadline():
    t = date(2026, 12, 13)
    assert final_filing({"engaged": "수임"}, True, today=t) is None
    f = final_filing({"engaged": "해지", "terminated_on": "2026-08-20"}, True, today=t)
    assert f["until"] == "2027-03-31" and f["what"] == "법인세" and not f["past"] and not f["guessed"]
    f = final_filing({"engaged": "해지", "terminated_on": "2025-03-01"}, False, today=t)
    assert f["until"] == "2026-05-31" and f["past"]                      # 신고도 끝남 — 정리해도 됨
    f = final_filing({"engaged": "해지"}, False, today=t)
    assert f["until"] == "2027-05-31" and f["guessed"]                    # 해지 일자가 없으면 올해 해지로
    f = final_filing({"closed": "2026-06-30"}, True, today=t)
    assert f["why"] == "폐업" and f["until"] == "2027-03-31"


def test_groups_same_ceo_or_branch_names():
    names = ["가상식당 1호점", "가상식당 2호점", "가상식당", "가상인쇄[신림동]", "가상인쇄[양재동]", "다른상사", "혼자곳", "외톨이"]
    g = groups([{"name": n} for n in names], {"다른상사": {"ceo": "가대표"}, "혼자곳": {"ceo": "가 대표"}})
    assert g["가상식당 1호점"] == ["가상식당", "가상식당 2호점"]
    assert g["가상인쇄[신림동]"] == ["가상인쇄[양재동]"]
    assert g["다른상사"] == ["혼자곳"] and "외톨이" not in g


def test_clients_overview_and_detail_carry_the_marks(tmp_path):
    base = tmp_path / "kafa"
    Paths(base).ensure()
    ctx = Ctx(base=base)
    for n in ("가상식당 1호점", "가상식당 2호점", "닫은곳"):
        a.client_save(ctx, n, {"client_type": "individual"}, new=True)
    ci.save("닫은곳", {"engaged": "해지", "terminated_on": "2026-08-20"})
    rows = {c["name"]: c for c in a.clients_overview(ctx)}
    assert rows["가상식당 1호점"]["group"] == ["가상식당 2호점"] and rows["닫은곳"]["group"] == []
    assert rows["닫은곳"]["final"]["until"] == "2027-05-31" and rows["가상식당 1호점"]["final"] is None
    d = a.client_detail(ctx, "닫은곳")
    assert d["final"]["what"] == "종합소득세" and d["group"] == []
    assert a.client_detail(ctx, "가상식당 2호점")["group"] == ["가상식당 1호점"]
