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


def test_corp_mark_only_names_are_similar_not_branches():
    """법인 표기 · 띄어쓰기만 다른 이름은 '같은 대표의 지점'으로 묶지 않고 '같은 곳인지 확인'으로(두 번째 써 보기)."""
    from kafa.screen.cleanup import same_ceo, similar_names
    names = ["주식회사 가나상사", "가나 상사", "가나상사 2호점"]
    assert groups([{"name": n} for n in names[:2]], {}) == {}            # 둘만이면 지점 묶음이 아니다
    sim = similar_names([{"name": n} for n in names])
    assert sim["가나 상사"] == ["주식회사 가나상사"] and "가나상사 2호점" not in sim
    infos = {"가상식당 1호점": {"ceo": "홍길동"}, "가상식당 2호점": {"ceo": "홍 길동"}}
    assert same_ceo("가상식당 1호점", ["가상식당 2호점"], infos)
    assert not same_ceo("가상식당 1호점", ["가상식당 2호점"], {"가상식당 1호점": {"ceo": "홍길동"}})


def test_undecided_employees_show_as_unknown_until_picked(tmp_path):
    """직원 칸을 정하지 않은 수임처는 '모름(기본 있음)' — 처리는 기본(있음) 그대로, 사람이 고르면 저장(두 번째 써 보기)."""
    from kafa.config_loader import client_profile
    base = tmp_path / "kafa"
    Paths(base).ensure()
    ctx = Ctx(base=base)
    a.client_save(ctx, "새가게", {"client_type": "individual"}, new=True)
    d = a.client_detail(ctx, "새가게")
    assert d["has_employees"] is True and d["employees_known"] is False
    assert {c["name"]: c for c in a.clients_overview(ctx)}["새가게"]["employees"] == "모름 — 있는 것으로 처리"
    assert client_profile("새가게")["has_employees"] is True                 # 처리는 기본값 그대로
    a.client_save(ctx, "새가게", {"note": "비고만 고침"})                       # 다른 칸만 저장해도 정해지지 않는다
    assert a.client_detail(ctx, "새가게")["employees_known"] is False
    a.client_save(ctx, "새가게", {"has_employees": False})
    d = a.client_detail(ctx, "새가게")
    assert d["employees_known"] is True and d["has_employees"] is False


def test_terminated_at_month_end_stays_on_that_months_board(tmp_path):
    """해지 일자가 그 달 말일이면 그 달 보드에 남고 '해지(11월 30일) — 마지막 달' 꼬리표, 다음 달부터는 빠진다(네 번째 써 보기 중간)."""
    base = tmp_path / "kafa"
    Paths(base).ensure()
    ctx = Ctx(base=base)
    for n in ("하늘상사", "다른상사"):
        a.client_save(ctx, n, {"client_type": "corporate"}, new=True)
    ci.save("하늘상사", {"engaged": "해지", "terminated_on": "2026-11-30"})
    nov = {c["client"]: c for c in a.progress(ctx, "2026-11")["clients"]}
    assert "하늘상사" in nov and "해지(11월 30일) — 마지막 달" in nov["하늘상사"]["label"] and nov["하늘상사"]["ending"] == "2026-11"
    oct_ = {c["client"]: c for c in a.progress(ctx, "2026-10")["clients"]}
    assert "해지(11월 30일) — 11월분까지 처리" in oct_["하늘상사"]["label"]   # 이미 지난 해지 일자는 '예정'이라 하지 않는다(아홉 번째 써 보기 중간)
    dec = {c["client"] for c in a.progress(ctx, "2026-12")["clients"]}
    assert "하늘상사" not in dec and "다른상사" in dec
    ci.save("하늘상사", {"engaged": "해지", "terminated_on": ""})                 # 해지 일자를 모르면 올해 말까지 남긴다(열한 번째 써 보기 높음 — 예전에는 뺐다)
    got = {c["client"]: c for c in a.progress(ctx, "2026-11")["clients"]}
    assert "하늘상사" in got and "해지 일자 없음" in got["하늘상사"]["label"]


def test_new_client_type_guessed_from_name_stays_a_guess(tmp_path):
    """새 수임처에서 고르지 않고 이름((주))으로 짐작한 구분은 정한 값으로 저장하지 않는다 — 합치기 미리보기도 '짐작'으로."""
    base = tmp_path / "kafa"
    Paths(base).ensure()
    ctx = Ctx(base=base)
    a.client_save(ctx, "주식회사 가나 상사", {"client_type": "corporate", "client_type_guessed": True}, new=True)
    assert a._client_store()[2]["주식회사 가나 상사"]["client_type_by"] == "name"
    row = next(c for c in a.clients_overview(ctx) if c["name"] == "주식회사 가나 상사")
    assert row["kind_guessed"]
    a.client_save(ctx, "가나상사", {"has_employees": True}, new=True)
    ch = a.merge_preview(ctx, "주식회사 가나 상사", "가나상사")["changes"]
    # 옛 이름으로 짐작한 '법인'은 따라가지 않는다 — 남길 이름으로 다시 짐작하고 정해 달라고 한다(2026-12-26 다섯 번째 써 보기 높음)
    # 알림 문장에 '개인 · 법인'이라는 말이 들어가게 됐다(열 번째 써 보기 낮음) — 법인으로 바꿨다는 말만 없으면 된다
    assert not any("→ 법인" in x or "짐작: 법인" in x for x in ch) and any("이름으로 짐작: 개인" in x for x in ch), ch
    a.client_save(ctx, "주식회사 가나 상사", {"client_type": "corporate"})       # 사람이 고르면 짐작 표시를 뗀다
    assert "client_type_by" not in a._client_store()[2]["주식회사 가나 상사"]
