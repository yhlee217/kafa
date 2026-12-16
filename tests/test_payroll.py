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
    assert r["status"] == "ok" and r["checked"] == r["total"] == 8
    assert all(x["status"] == "ok" and x["diff"] == 0 for x in r["rows"])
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
    rc.save_month("가나상사", "2026-12", {"payroll": PAY["payroll"], "withholding": {"income_tax": 74350 * 6, "local_tax": 7430 * 6}})
    r = rc.period("가나상사", "2026-12", "2026-07")                       # 거꾸로 골라도
    assert r["start"] == "2026-07" and len(r["months"]) == 6
    st = {x["key"]: x["status"] for x in r["rows"]}
    assert st["income_tax"] == st["local_tax"] == st["net_calc"] == "ok"
    assert [m["month"] for m in rc.months("가나상사")][:2] == ["2026-12", "2026-11"]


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
    assert g["values"]["bank"]["net"] == 2636100 and [s["key"] for s in g["sources"]] == ["payroll", "notice", "withholding", "bank"]
    assert a.payroll_recon_period(ctx, "가나상사", "2026-07", "2026-12")["months"] == ["2026-11"]
    assert a.payroll_person_remove(ctx, "가나상사", "1001")["people"] == []
