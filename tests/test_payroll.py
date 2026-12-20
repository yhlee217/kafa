"""급여 — 사원별 급여 계정표 · 급여 맞추기(kafa/payroll/). 합성 값만(사원 이름 · 금액은 지어낸 것)."""
import os
import stat

import pytest

from kafa import client_accounts as ca
from kafa.payroll import people as pp
from kafa.payroll import reconcile as rc
from kafa.payroll import store


@pytest.fixture
def ctx(tmp_path):
    from kafa.desk import Paths
    from kafa.screen.server import Ctx
    base = tmp_path / "kafa"
    Paths(base).ensure()
    return Ctx(base=base)


# ── 사원별 급여 계정표 ──

def test_person_account_must_exist_in_that_clients_chart():
    pp.save_person("가나상사", "1001", "가나다", "802 (판)직원급여")
    pp.save_person("가나상사", "1002", "", "504")                        # 코드만 적어도
    got = {p["code"]: p for p in pp.people("가나상사")}
    assert got["1001"]["account"] == 802 and got["1001"]["band"] == "판관" and not got["1001"]["problem"]
    assert got["1002"]["account_name"] == "(제)임금" and got["1002"]["band"] == "제조"
    with pytest.raises(pp.PayrollError, match="계정표에 없는"):
        pp.save_person("가나상사", "1003", "", "806")                    # 계정표에 없는 코드는 저장하지 않는다
    with pytest.raises(pp.PayrollError, match="급여 계정을"):
        pp.save_person("가나상사", "1003", "", "")
    with pytest.raises(pp.PayrollError, match="이미 있습니다"):
        pp.save_person("가나상사", "1002", "", "802")
    assert pp.account_for("가나상사", "1002") == (504, "(제)임금")
    assert pp.account_for("가나상사", "없음") is None


def test_client_chart_decides_the_account_and_a_vanished_code_is_flagged():
    ca.add_custom("다라건설", "현장인건비", 690)                           # 그 수임처만의 계정
    pp.save_person("다라건설", "7", "", "690")
    assert pp.people("다라건설")[0]["account_name"] == "(도)현장인건비"
    with pytest.raises(pp.PayrollError):
        pp.save_person("가나상사", "7", "", "690")                       # 다른 수임처에는 없는 계정
    ca.remove_custom("다라건설", "(도)현장인건비")
    p = pp.people("다라건설")[0]
    assert p["problem"] and "690" in p["problem"]                       # 계정표에서 사라지면 화면에 표시
    assert pp.account_for("다라건설", "7") is None


def test_change_code_remove_and_missing_people():
    pp.save_person("가나상사", "1001", "가나다", "802")
    pp.save_person("가나상사", "2001", "가나다", "802", old_code="1001")   # 사원코드 고치기
    assert [p["code"] for p in pp.people("가나상사")] == ["2001"]
    assert pp.missing("가나상사", ["2001", "2002", "2002", ""]) == ["2002"]   # 새로 들어온 사람만
    assert pp.remove_person("가나상사", "2001") and not pp.remove_person("가나상사", "2001")
    assert not store.path_for("가나상사").exists()                     # 비면 파일도 지운다


def test_salary_accounts_show_salary_like_accounts_first():
    got = pp.salary_accounts("가나상사")
    codes = [c for c, _, _ in got]
    assert 802 in codes and 504 in codes and 604 in codes
    assert all(500 <= c < 900 for c in codes) and codes[0] // 100 == 8      # 판관부터
    assert all(any(w in n for w in ("급여", "임금", "잡급", "상여")) for _, n, _ in got)


def test_find_code_exact_name_and_band_only():
    assert pp.find_code("가나상사", "보험료", "(판)") == 821
    assert pp.find_code("가나상사", "보험료", "(제)") == 521
    assert pp.find_code("가나상사", "보험", "(판)") is None              # 부분일치는 안 받는다
    assert pp.find_code("가나상사", "인적용역비", "(판)") is None         # 기본표에 없는 이름 — 추측하지 않는다
    ca.add_custom("다라건설", "인적용역비", 841)
    assert pp.find_code("다라건설", "인적용역비", "(판)") == 841


def test_payroll_file_is_private():
    pp.save_person("가나상사", "1001", "가나다", "802")
    p = store.path_for("가나상사")
    assert p.parent.name == "payroll" and p.parent.parent == ca.folder().parent   # ~/.kafa/payroll/
    if os.name == "posix":
        assert stat.S_IMODE(p.stat().st_mode) == 0o600
    assert "AI 에 올리지 않는다" in p.read_text(encoding="utf-8")


# ── 급여 맞추기 ──

PAY = {"payroll": {"gross": "3,000,000", "pension": "135,000", "health": "106,350", "care": "13,770", "employ": "27,000",
                   "income_tax": "74,350", "local_tax": "7,430", "net": "2,636,100"},
       "notice": {"pension": 135000, "health": 106350, "care": 13770, "employ": 27000},
       "withholding": {"income_tax": "74,350", "local_tax": "7,430"},
       "bank": {"net": "2636100원"}}


def test_everything_matches():
    r = rc.save_month("가나상사", "2026-11", PAY)
    assert r["status"] == "ok" and r["checked"] == 8 and r["total"] == 16      # 일반전표(급여 전표) 8가지는 넣지 않아 기다림
    assert all(x["status"] == "ok" and x["diff"] == 0 for x in r["rows"] if not x["key"].startswith("j_"))
    assert rc.get_month("가나상사", "2026.11")["payroll"]["gross"] == 3000000


def test_a_difference_is_shown_with_the_amount():
    vals = {**PAY, "notice": {**PAY["notice"], "health": 106000}, "bank": {"net": 2630000}}
    r = rc.save_month("가나상사", "2026-11", vals)
    bad = {x["key"]: x["diff"] for x in r["rows"] if x["status"] == "diff"}
    assert r["status"] == "diff" and bad == {"health": 350, "bank": 6100}


def test_missing_sources_wait_instead_of_failing():
    r = rc.save_month("가나상사", "2026-10", {"payroll": PAY["payroll"]})
    st = {x["key"]: x["status"] for x in r["rows"]}
    assert st["net_calc"] == "ok" and st["pension"] == "wait" and st["bank"] == "wait"
    assert r["status"] == "ok" and r["checked"] == 1                       # 맞춰 본 것은 맞음, 나머지는 자료 기다림
    r = rc.save_month("가나상사", "2026-09", {"notice": PAY["notice"]})
    assert r["status"] == "wait" and r["checked"] == 0
    # 공제 일부가 없는 곳(장기요양 없음)은 0 으로 보고 검산
    pay = {k: v for k, v in PAY["payroll"].items() if k != "care"}
    pay["net"] = "2,649,870"
    assert rc.save_month("가나상사", "2026-08", {"payroll": pay})["rows"][0]["status"] == "ok"


def test_bad_input_and_clearing_a_month():
    with pytest.raises(pp.PayrollError, match="급여자료.*지급총액"):
        rc.save_month("가나상사", "2026-11", {"payroll": {"gross": "삼백만"}})
    with pytest.raises(pp.PayrollError, match="귀속월"):
        rc.save_month("가나상사", "2026-13", PAY)
    rc.save_month("가나상사", "2026-11", PAY)
    rc.save_month("가나상사", "2026-11", {"payroll": {"gross": ""}, "weird": {"x": 1}})   # 모두 비우면 그달을 지운다
    assert rc.months("가나상사") == [] and not store.path_for("가나상사").exists()


def test_period_totals_for_half_year_withholding():
    """반기에 한 번 신고하는 곳 — 달마다는 원천세가 비어도, 기간 합계로 맞춘다."""
    for m in ("2026-07", "2026-08", "2026-09", "2026-10", "2026-11", "2026-12"):
        rc.save_month("가나상사", m, {"payroll": PAY["payroll"]})
    r = rc.save_period("가나상사", "2026-12", "2026-07",                  # 거꾸로 골라도 — 반기 신고 금액은 기간 값으로
                       {"withholding": {"income_tax": 74350 * 6, "local_tax": 7430 * 6}, "payroll": {"gross": 1}})
    assert r["start"] == "2026-07" and len(r["months"]) == 6
    assert r["period_values"] == {"withholding": {"income_tax": 446100, "local_tax": 44580}}   # 기간 값은 원천세만
    st = {x["key"]: x["status"] for x in r["rows"]}
    assert st["income_tax"] == st["local_tax"] == st["net_calc"] == "ok"
    assert all(m["status"] == "ok" for m in rc.months("가나상사"))       # 달마다는 '차이'로 보이지 않는다
    assert rc.period("가나상사", "2026-07", "2026-12")["period_values"]   # 다시 열어도 기간 값
    rc.save_period("가나상사", "2026-07", "2026-12", {})                 # 비우면 지운다
    assert not rc.period("가나상사", "2026-07", "2026-12")["period_values"]


def test_period_compares_only_the_same_months():
    """고지를 7~11월만 넣고 12월은 아직 — 기간 합계에서 국민연금 등은 '차이'가 아니라 '자료 기다림'(넣은 달이 다름)."""
    for m in ("2026-07", "2026-08", "2026-09", "2026-10", "2026-11"):
        rc.save_month("가나상사", m, PAY)
    rc.save_month("가나상사", "2026-12", {"payroll": PAY["payroll"]})
    r = rc.period("가나상사", "2026-07", "2026-12")
    row = {x["key"]: x for x in r["rows"]}
    assert row["pension"]["status"] == "wait" and "12월 없음" in row["pension"]["note"]
    assert row["net_calc"]["status"] == "ok" and not row["net_calc"]["note"]


def test_no_deductions_entered_means_wait_not_diff():
    r = rc.check(rc.clean_values({"payroll": {"gross": 3000000, "net": 2700000}}))
    assert {x["key"]: x["status"] for x in r["rows"]}["net_calc"] == "wait"


def test_merge_and_restore_fill_only_what_is_missing():
    keep = {"people": {"1": {"name": "가", "account": 802}}, "recon": {"2026-11": {"payroll": {"gross": 100, "net": 100}}}}
    drop = {"people": {"1": {"name": "다른", "account": 801}, "2": {"name": "나", "account": 802}},
            "recon": {"2026-11": {"payroll": {"gross": 999}, "notice": {"pension": 5}}, "2026-10": {"bank": {"net": 1}}}}
    got, dropped = store.fill_missing(keep, drop)
    assert set(got["people"]) == {"1", "2"} and got["people"]["1"]["account"] == 802     # 겹친 사원은 남는 쪽
    assert got["recon"]["2026-11"] == {"payroll": {"gross": 100, "net": 100}, "notice": {"pension": 5}}   # 같은 달 다른 출처는 채움
    assert got["recon"]["2026-10"] == {"bank": {"net": 1}} and dropped == 2


def test_hand_edited_file_does_not_break_reading():
    p = store.path_for("가나상사")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("people: {'1': {account: abc, name: 가}}\nrecon: {'2026-11': {payroll: {gross: 1백, net: 5}}}\n", encoding="utf-8")
    d = store.load("가나상사")
    assert d["people"]["1"]["account"] is None and d["recon"]["2026-11"] == {"payroll": {"net": 5}}


def test_tolerance_from_settings(tmp_path):
    import shutil
    from pathlib import Path
    cfg = tmp_path / "cfg"
    shutil.copytree(Path(__file__).resolve().parents[1] / "config", cfg)
    p = cfg / "payroll.yaml"
    p.write_text(p.read_text(encoding="utf-8").replace("tolerance_won: 0", "tolerance_won: 10"), encoding="utf-8")
    vals = {**PAY, "notice": {**PAY["notice"], "health": 106340}}
    assert rc.check(rc.clean_values(vals), str(cfg))["status"] == "ok"
    assert rc.check(rc.clean_values(vals))["status"] == "diff"


# ── 수임처 이름 바꾸기 · 합치기 · 삭제 · 휴지통 ──

def test_follows_rename_merge_delete_and_restore(ctx):
    from kafa.screen import actions as a
    a.client_save(ctx, "갈비왕", {}, new=True)
    a.client_save(ctx, "[(109)] 갈비왕", {}, new=True)
    pp.save_person("[(109)] 갈비왕", "1", "가", "802")
    pp.save_person("[(109)] 갈비왕", "2", "나", "802")
    pp.save_person("갈비왕", "2", "나(keep)", "801")
    rc.save_month("[(109)] 갈비왕", "2026-11", PAY)
    a.merge_clients(ctx, "[(109)] 갈비왕", "갈비왕")
    got = {p["code"]: p for p in pp.people("갈비왕")}
    assert set(got) == {"1", "2"} and got["2"]["account"] == 801          # 겹친 사원은 남기는 쪽 것
    assert rc.months("갈비왕")[0]["month"] == "2026-11"
    assert not store.path_for("[(109)] 갈비왕").exists()
    a.rename_client(ctx, "갈비왕", "갈비왕 본점")
    assert len(pp.people("갈비왕 본점")) == 2 and not store.path_for("갈비왕").exists()
    a.remove_client(ctx, "갈비왕 본점")
    assert not store.path_for("갈비왕 본점").exists()
    it = next(x for x in a.trash_list(ctx)["items"] if x["name"] == "갈비왕 본점")
    a.trash_restore(ctx, it["id"])
    assert len(pp.people("갈비왕 본점")) == 2 and rc.months("갈비왕 본점")


def test_screen_actions(ctx):
    from kafa.screen import actions as a
    a.client_save(ctx, "가나상사", {}, new=True)
    r = a.payroll_person_save(ctx, "가나상사", "1001", "가나다", "802 (판)직원급여")
    assert r["ok"] and r["people"][0]["account"] == 802
    assert a.client_detail(ctx, "가나상사")["payroll"]["people"][0]["code"] == "1001"
    with pytest.raises(a.ActionError, match="계정표에 없는"):
        a.payroll_person_save(ctx, "가나상사", "1002", "", "806")
    with pytest.raises(a.ActionError, match="수임처를 찾지"):
        a.payroll_person_save(ctx, "없는곳", "1", "", "802")
    r = a.payroll_recon_save(ctx, "가나상사", "2026-11", PAY)
    assert r["status"] == "ok" and r["months"][0]["status"] == "ok"
    g = a.payroll_recon(ctx, "가나상사", "2026-11")
    assert g["values"]["bank"]["net"] == 2636100 and [s["key"] for s in g["sources"]] == ["payroll", "notice", "withholding", "bank", "journal", "bill", "office"]
    assert a.payroll_recon_period(ctx, "가나상사", "2026-07", "2026-12")["months"] == ["2026-11"]
    assert a.payroll_person_remove(ctx, "가나상사", "1001")["people"] == []


def test_unreadable_payroll_file_stops_delete_and_merge_before_anything_is_removed(ctx):
    from kafa import client_info as ci
    from kafa.screen import actions as a
    a.client_save(ctx, "가나", {}, new=True)
    a.client_save(ctx, "[(1)] 가나", {}, new=True)
    ci.save("가나", {"ceo": "가대표"})
    p = store.path_for("가나")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("people: [깨진\n", encoding="utf-8")                      # 손으로 고쳐 YAML 이 깨진 파일
    with pytest.raises(a.ActionError, match="급여 파일을 읽지 못해 지우지"):
        a.remove_client(ctx, "가나")
    assert ci.get("가나") == {"ceo": "가대표"}                              # 아무것도 지우지 않았다
    with pytest.raises(a.ActionError, match="합치지 않았습니다"):
        a.merge_clients(ctx, "[(1)] 가나", "가나")


def test_progress_shows_each_clients_payroll_month_without_amounts(tmp_path):
    """홈 · 작업 화면의 급여 칸 — 그달 상태와 사원 수만(금액 · 이름은 내보내지 않는다, 계획 C2)."""
    from kafa.desk import Paths
    from kafa.screen import actions as a
    from kafa.screen.server import Ctx
    base = tmp_path / "kafa"
    Paths(base).ensure()
    for n in ("가나상사", "다라식당", "마바상회"):
        (base / "1_받은자료" / n).mkdir(parents=True)
    rc.save_month("가나상사", "2026-11", {**PAY, "bank": {"net": 2630000}})       # 통장과 6,100원 차이
    rc.save_month("다라식당", "2026-11", PAY)
    got = {c["client"]: c["payroll"] for c in a.progress(Ctx(base=base), "2026-11")["clients"]}
    assert got["가나상사"] == {"status": "diff", "people": 0} and got["다라식당"]["status"] == "ok"
    assert got["마바상회"] is None                                                     # 급여를 넣은 적 없음
    assert a.progress(Ctx(base=base), "2026-10")["clients"][0]["payroll"]["status"] == "empty"
    assert "2630000" not in str(got) and "3000000" not in str(got)
