"""전체 시스템 열한 번째 써 보기 — 중간(메시지 · 문구) 서버 쪽(2026-12-27). 합성 값만."""
import json
from datetime import date

import pytest

from kafa.desk import QUESTION_FILE
from kafa.screen import actions as a
from kafa.screen.server import run_finish, run_prepare, save_changes
from tests.test_walk10_mid import _ctx, _todo, _xlsx


@pytest.fixture
def nov(monkeypatch):
    from kafa import progress as pg
    monkeypatch.setattr(pg, "default_period", lambda today=None: "2026-11")


def _questions(base):
    return json.loads((base / "2_AI" / QUESTION_FILE).read_text(encoding="utf-8"))["questions"]


# ── 설정: 물을 것에서 빠진 까닭을 나눠 센다(방금 받은 AI 답 ≠ 이미 정한 것) ──

def test_walk11_mid3_answered_and_decided_are_counted_apart(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {"client_type": "corporate"}, new=True)
    _xlsx(base / "1_받은자료" / "가상상사" / "11월.xlsx",
          [_todo("가상정비", "222-22-22227", "11-02", 22000, "서비스", "정비"),
           _todo("가상철물", "333-33-33336", "11-03", 11000, "소매", "철물"),
           _todo("가상커피", "444-44-44445", "11-04", 5500, "음식", "커피")])
    run_prepare(ctx)
    qs = [q["id"] for q in _questions(base)]
    assert len(qs) == 3
    st = a.claude_state(ctx)
    assert (st["questions"], st["questions_in_file"], st["answered_in_file"], st["decided_in_file"]) == (3, 3, 0, 0)
    a.save_claude_answer(ctx, json.dumps({"answers": [{"id": qs[0], "code": 822, "confidence": 0.8},
                                                      {"id": qs[1], "code": 830, "confidence": 0.8}]}))
    st = a.claude_state(ctx)
    assert (st["questions"], st["answered_in_file"], st["decided_in_file"]) == (1, 2, 0)   # 방금 받은 2가지는 '이미 정한 것'이 아니다
    ov = a.overview(ctx)
    assert ov["ai_answers"] == 2                                    # 홈 [모두 처리하기]가 '답을 채웁니다'로 묻는다


def test_walk11_mid3_overview_says_whether_a_key_is_in(tmp_path, monkeypatch):
    from kafa.recommend import claude_auto
    ctx, _ = _ctx(tmp_path)
    assert a.overview(ctx)["claude_key"] is False
    monkeypatch.setattr(claude_auto, "load_key", lambda *x, **k: "sk-가짜")
    assert a.overview(ctx)["claude_key"] is True


# ── 대행사 조회: 빈 목록의 까닭 — 계정을 정해 뺀 건 수 ──

def test_walk11_mid3_ask_list_counts_rows_left_out_because_chosen(tmp_path):
    from tests.test_pg_ask import _base, _row
    _, ctx = _base(tmp_path)
    assert a.pg_requests(ctx)["chosen_by"] == {}
    naver = _row(ctx, "네이버파이낸셜(주)")
    assert save_changes(ctx, [{"file": naver["file"], "row": naver["row"], "chosen": "소모품비"}])["ok"]
    r = a.pg_requests(ctx)
    assert r["chosen_by"] == {"고객A": 1}
    assert a.pg_requests(ctx, include_chosen=True)["chosen_by"] == {}


# ── 수임처 삭제: 처리 이력이 없으면 '그대로 둡니다'라 하지 않게 수를 돌려준다 ──

def test_walk11_mid3_remove_tells_how_much_history_stays(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상식당", {"client_type": "individual"}, new=True)
    assert a.remove_client(ctx, "가상식당")["history"] == 0
    a.client_save(ctx, "가상상사", {"client_type": "corporate"}, new=True)
    _xlsx(base / "1_받은자료" / "가상상사" / "11월.xlsx", [_todo("가상정비", "222-22-22227", "11-02", 22000)])
    run_prepare(ctx, client="가상상사")
    assert run_finish(ctx, client="가상상사", reviewed=[], period="2026-11")["ok"]
    assert a.remove_client(ctx, "가상상사")["history"] >= 1


def test_walk11_mid3_delete_preview_lists_uploads_not_sent(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {"client_type": "corporate"}, new=True)
    _xlsx(base / "1_받은자료" / "가상상사" / "11월.xlsx",
          [_todo("가상정비", "222-22-22227", "11-02", 22000), _todo("가상철물", "333-33-33336", "11-03", 11000)])
    run_prepare(ctx, client="가상상사")
    assert run_finish(ctx, client="가상상사", reviewed=[], period="2026-11")["ok"]
    p = a.remove_preview(ctx, ["가상상사"])
    assert p["unuploaded"] == [{"client": "가상상사", "period": "2026-11", "rows": 2, "total": 33000}]
    a.progress_mark(ctx, "가상상사", "2026-11", True)
    assert a.remove_preview(ctx, ["가상상사"])["unuploaded"] == []


# ── 해지 안내: 기한은 연도 · 쉬는 날을 넘긴 날로, 남은 일이 있으면 정리를 권하지 않는다 ──

def test_walk11_mid3_final_filing_moves_off_sunday_and_has_year():
    from kafa.screen.cleanup import final_filing
    f = final_filing({"engaged": "해지", "terminated_on": "2025-06-30"}, False, today=date(2026, 12, 27))
    assert f["until"] == "2026-05-31"                              # 정한 날짜는 그대로(예전 시험)
    assert f["due"] == "2026-06-01" and f["moved"] is True and f["year"] == 2025
    assert f["past"] is True


def test_walk11_mid3_ended_client_with_files_left_is_not_ready_to_clean(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상회", {"client_type": "individual"}, new=True)
    a.client_info_save(ctx, "가상상회", None, {"engaged": "해지", "terminated_on": "2025-06-30"})
    _xlsx(base / "1_받은자료" / "가상상회" / "11월.xlsx", [_todo("가상정비", "222-22-22227", "11-02", 22000)])
    c = next(x for x in a.clients_overview(ctx) if x["name"] == "가상상회")
    assert c["final"]["past"] and c["final"]["left"] == "처리하지 않은 파일 1개"
    assert a.client_detail(ctx, "가상상회")["final"]["left"] == "처리하지 않은 파일 1개"


# ── 합치기: 사업자번호가 있는 곳만 — 둘 다 비었으면 '달라서'라 하지 않는다 ──

def test_walk11_mid3_merge_preview_tells_who_has_a_bizno(tmp_path):
    ctx, _ = _ctx(tmp_path)
    for n in ("가상물산", "가상인쇄"):
        a.client_save(ctx, n, {"client_type": "corporate"}, new=True)
    assert a.merge_preview(ctx, "가상물산", "가상인쇄")["biz_known"] == []
    a.client_info_save(ctx, "가상인쇄", None, {"bizno": "123-45-67891"})
    assert a.merge_preview(ctx, "가상물산", "가상인쇄")["biz_known"] == ["가상인쇄"]


# ── 되살림 알림: 없는 것은 빼고, 있는 것(사원 · 급여 맞추기 · AI 지시 · 급여 전표 수)은 넣는다 ──

def test_walk11_mid3_restore_parts_name_what_came_back(tmp_path):
    from kafa.payroll import store as payroll_store
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상회", {"client_type": "corporate"}, new=True)
    a.client_prompt_save(ctx, "가상상회", "식대는 복리후생비로")
    a.client_info_save(ctx, "가상상회", None, {"ceo": "가상대표"})
    payroll_store.save("가상상회", {"people": {"E1": {"name": "가상직원", "account": 802}},
                                   "recon": {"2026-11": {"급여자료": {"총지급": 3000000}}}})
    pay = base / a.PAYROLL_FOLDER / "가상상회"
    pay.mkdir(parents=True)
    (pay / "4대보험회사분_2026-11.xlsx").write_bytes(b"x")
    a.remove_client(ctx, "가상상회")
    it = next(x for x in a.trash_list(ctx)["items"] if x["kind"] == "수임처")
    assert not any(x.startswith("업로드본") for x in it["labels"])     # 업로드본이 없는 곳에 '업로드본'이라 하지 않는다
    back = a.trash_restore(ctx, it["id"])
    said = str(back.get("parts") or back.get("what") or "")
    assert "사원 1명" in said and "급여 맞추기" in said and "AI 지시" in said and "급여 전표 1개" in said
    assert "기본 정보(대표자)" in said and "포함" not in said
    assert "업로드본" not in said and "급여 전표 폴더" not in said
