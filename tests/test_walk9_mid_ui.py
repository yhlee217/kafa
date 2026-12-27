"""전체 시스템 아홉 번째 써 보기 — 중간(화면 전환 · 메시지 명확성) 서버 쪽 고침(2026-12-27). 합성 값만."""
import base64

import openpyxl
import pytest

from kafa.desk import Paths
from kafa.screen import actions as a
from kafa.screen.server import Ctx


def _ctx(tmp_path):
    base = tmp_path / "kafa"
    Paths(base).ensure()
    return Ctx(base=base), base


def _b64(p):
    return base64.b64encode(p.read_bytes()).decode()


def _survey(p, rows):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["수임처 이름", "개인/법인", "직원 있나요?", "업종(선택)", "비고(선택)"])
    for r in rows:
        ws.append(list(r))
    wb.save(p)
    return p


# ── 영어 개발 오류 대신 한국어(계정과목 가져오기) ──

def test_account_import_of_a_non_excel_file_says_what_to_put(tmp_path):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {"client_type": "corporate"}, new=True)
    with pytest.raises(a.ActionError) as e:
        a.client_accounts_import(ctx, "가상상사", "계정.xlsx", base64.b64encode(b"this is not excel").decode())
    msg = str(e.value)
    assert msg == a.NOT_CHART_MSG and "SmartA" in msg and "engine" not in msg


# ── 주문내역: 맞지 않은 까닭을 앱으로 ──

def test_orders_report_other_app_when_date_and_amount_match():
    from kafa.lookup import orders as od
    orders = [{"date": "2026-11-08", "amount": 39000, "app": "쿠팡", "merchant": "가상가게", "product": "의자"},
              {"date": "2026-11-20", "amount": 12000, "app": "쿠팡", "merchant": "가상가게", "product": "펜"}]
    items = [{"key": "k1", "date": "2026-11-08", "amount": 39000, "site": "네이버파이낸셜"}]
    res = od.match_orders(orders, items)
    assert not res["matched"] and len(res["unmatched"]) == 2
    assert res["unmatched_apps"] == ["쿠팡", "쿠팡"] and res["other_app"] == [True, False]
    assert res["card_apps"] == ["네이버페이"]


# ── 4대보험 회사분: 못 만든 까닭을 ①② 로 ──

def test_employer_skip_reasons_are_grouped():
    from kafa.payroll import employer as em
    sk = [{"kind": "health", "label": "건강보험", "need_employee": True, "why": "근로자분이 없습니다 — 위 급여자료의 공제 칸이나 일반전표 예수금 칸을 넣어 주세요",
           "hint": "건강보험은 건강 · 장기요양 둘 다 필요"},
          {"kind": "pension", "label": "국민연금", "need_employee": True, "why": "근로자분이 없습니다 — 위 급여자료의 공제 칸이나 일반전표 예수금 칸을 넣어 주세요"},
          {"kind": "accident", "label": "산재보험", "need_people": True, "why": "사원이 없어 회사분 계정(판관 · 현장)을 정하지 못했습니다 — 수임처 상세 › 사원에서 넣어 주세요"}]
    gs = em.skip_groups(sk)
    assert [g["labels"] for g in gs] == [["건강보험", "국민연금"], ["산재보험"]] and gs[1]["need_people"]
    text = em.skipped_text(sk)
    assert text.startswith("① 근로자분이 없습니다(건강보험 · 국민연금 — 건강보험은 건강 · 장기요양 둘 다 필요)")
    assert " / ② 사원이 없어 회사분 계정(판관 · 현장)을 정하지 못했습니다(산재보험)" in text
    assert text.count("근로자분이 없습니다") == 1


# ── 수임처 삭제 창: 휴지통 줄과 같은 셈 · 업로드본 수 ──

def test_remove_preview_counts_like_the_trash_row(tmp_path):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {"client_type": "corporate"}, new=True)
    p = Paths(base)
    (p.inbox / "가상상사").mkdir(parents=True, exist_ok=True)   # 빈 받은자료 폴더 — 창에 없고 휴지통에만 있었다
    up = p.uploads / "가상상사" / "2026-11"
    up.mkdir(parents=True)
    for i in range(3):
        (up / f"가상상사_{i}_upload.xls").write_bytes(b"x")
    pv = a.remove_preview(ctx, ["가상상사"])
    assert pv["keep"][:2] == ["업로드본 3개", "받은자료 0개(빈 폴더)"]   # 늘 개수로(열 번째 써 보기 낮음)
    assert pv["per"][0]["uploads"] == 3 and pv["history"] == 0


# ── 조사표 가져오기: 결과도 미리보기와 같은 셈 ──

def test_survey_result_counts_new_changed_same(tmp_path):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상가", {"client_type": "corporate", "has_employees": True}, new=True)
    a.client_save(ctx, "가상나", {"client_type": "individual", "has_employees": True}, new=True)
    p = _survey(tmp_path / "s.xlsx", [("가상가", "법인", "있음", "", ""), ("가상나", "법인", "있음", "", ""), ("새봄식당", "개인", "없음", "", "")])
    pv = a.import_survey(ctx, "s.xlsx", _b64(p), preview=True)
    r = a.import_survey(ctx, "s.xlsx", _b64(p))
    assert r["new_names"] == pv["new"] == ["새봄식당"]
    assert r["changed_names"] == pv["changed"] == ["가상나"]
    assert r["same_count"] == 1 and r["clients"] == 3


# ── 휴지통: 가져오기 되돌리기로 지운 곳은 알림을 나눈다 ──

def test_restore_of_import_undo_removal_says_why(tmp_path):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "있던곳", {"client_type": "corporate"}, new=True)
    p = _survey(tmp_path / "s.xlsx", [("새봄식당", "개인", "없음", "", "")])
    a.import_survey(ctx, "s.xlsx", _b64(p))
    a.import_undo(ctx)
    grp = next(i for i in a.trash_list(ctx)["items"] if i.get("kind") == "수임처")
    r = a.trash_restore(ctx, grp["id"])
    # 열 번째 써 보기 중간: 돌아온 것은 머리 줄(parts)이 말하고 알림 줄은 돌아오지 않은 것만 — '가져올 때 넣은 것만'은 실제와 반대였다
    assert "가져올 때 넣은 것만" not in r["note"] and "조사표 속성" in r["parts"]
    assert "지울 때 남기지 않아" not in r["note"]


# ── 홈: 지난 해지 일자는 '예정'이 아니다 ──

def test_past_termination_is_not_called_planned(tmp_path):
    from kafa import client_info as ci
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "하늘상사", {"client_type": "corporate"}, new=True)
    ci.save("하늘상사", {"engaged": "해지", "terminated_on": "2026-12-20"})
    nov = {c["client"]: c for c in a.progress(ctx, "2026-11")["clients"]}
    lab = nov["하늘상사"]["label"]
    assert "12월 20일" in lab and "12월분까지 처리" in lab


# ── 같은 대표: 사업자번호가 같은 곳(지점)만 '사업장 N곳' ──

def test_same_ceo_group_marks_same_business_only(tmp_path):
    from kafa import client_info as ci
    ctx, base = _ctx(tmp_path)
    for n in ("다온프린트", "푸른상사"):
        a.client_save(ctx, n, {"client_type": "corporate"}, new=True)
    ci.save("다온프린트", {"ceo": "김다온", "bizno": "111-81-11112"})
    ci.save("푸른상사", {"ceo": "김다온", "bizno": "222-81-22224"})
    rows = {c["name"]: c for c in a.clients_overview(ctx)}
    assert rows["다온프린트"]["group"] == ["푸른상사"]
    assert rows["다온프린트"]["group_ceo"] and not rows["다온프린트"]["group_same_biz"]   # 화면 꼬리표는 '대표 같음'(사업장 2곳이 아니라)
