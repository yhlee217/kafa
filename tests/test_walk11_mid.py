"""전체 시스템 열한 번째 써 보기 — 중간(기능 · 숫자) 고침(2026-12-27). 합성 값만."""
import base64
import json
import runpy
from pathlib import Path

import pytest

from kafa.screen import actions as a
from kafa.screen.server import run_finish, run_prepare, save_changes, sheet_state
from tests.test_walk10 import NEW, OLD, _b64, _build, _ctx, _todo, _ups, _xlsx  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
MAKE_DEMO = runpy.run_path(str(ROOT / "tools" / "make_demo.py"))["make_demo"]


@pytest.fixture
def nov(monkeypatch):
    from kafa import progress as pg
    monkeypatch.setattr(pg, "default_period", lambda today=None: "2026-11")


def _demo(tmp_path):
    from kafa.desk import prepare
    ctx, base = _ctx(tmp_path)
    MAKE_DEMO(base)
    prepare(base)
    return ctx, base


def _rows(ctx):
    return {r["vendor"]: r for r in sheet_state(ctx)["rows"]}


# ── ① 대행사 건 수가 화면마다 다르다 ──

def test_walk11_mid_pg_counts_one_basis_for_chip_home_and_card(tmp_path, nov):
    ctx, _ = _demo(tmp_path)
    rows = _rows(ctx)
    toss, kcp = rows["토스페이먼츠(주)"], rows["엔에이치엔케이씨피(주)"]
    p = a.pg_results(ctx)
    assert sorted(p["todo_open_keys"]) == sorted(p["todo_keys"]) and len(p["todo_open_keys"]) == p["todo_open"] == 2
    assert p["manual_open_keys"] == [kcp["key"]] and p["manual_open"] == 1
    # 작업 화면 카드 — '조회할 건 2(직접 찾을 건 1)'이지 3건이 아니다
    d = a.client_detail(ctx, "다온인쇄")
    assert d["pg_card"] == 2 and d["pg_card_manual"] == 1
    # 토스에 계정을 고르면 — 칩 · 홈 · 카드 모두 조회 1건 + 계정 고름 1건
    save_changes(ctx, [{"file": toss["file"], "row": toss["row"], "chosen": "830"}])
    p = a.pg_results(ctx)
    assert toss["key"] not in p["todo_open_keys"] and len(p["todo_open_keys"]) == p["todo_open"] == 1
    assert p["chosen_keys"] == [toss["key"]] and p["chosen_open"] == 1
    assert a._pg_client_counts(ctx, "다온인쇄") == {"lookup": 1, "manual": 1, "chosen": 1}
    st = a.pg_state(ctx)
    assert {t["key"]: t["chosen"] for t in st["targets"]}[toss["key"]] is True          # 대행사 조회 표도 '계정 고름'
    # KCP 에 승인번호를 적으면 조회할 건으로 — 직접 찾을 건은 0
    a.pg_approval_save(ctx, kcp["key"], "30012345")
    p = a.pg_results(ctx)
    assert kcp["key"] in p["todo_open_keys"] and p["todo_open"] == 2 and p["manual_open"] == 0 and not p["manual_open_keys"]


def test_walk11_mid_pg_file_list_picks_up_a_later_approval(tmp_path, nov):
    ctx, base = _demo(tmp_path)
    kcp = _rows(ctx)["엔에이치엔케이씨피(주)"]
    raw = (base / "1_받은자료" / "다온인쇄" / "11월.xlsx").read_bytes()
    st = a.pg_file_load(ctx, "11월.xlsx", base64.b64encode(raw).decode(), client="다온인쇄")
    assert st["no_approval"]                                         # 승인번호를 적기 전 — KCP 는 '승인번호가 없어 뺀 건'
    a.pg_approval_save(ctx, kcp["key"], "30012345")
    assert not a._pg_file(ctx)["no_approval"]                         # 적은 뒤에는 같은 건의 번호를 끌어다 쓴다


# ── ② 대조표가 위하고에서 채운 줄을 '계정 빈 채로'로 센다 ──

def test_walk11_mid_compare_counts_wehago_filled_apart():
    from kafa.wehago_compare import Line, compare
    before = [Line(idx=0, date="2026-11-25", vendor="가상이니시스", total=132000, acct="", vtype="카과", kafa_acct=None, kafa_type="카과"),
              Line(idx=1, date="2026-11-26", vendor="가상케이씨피", total=44000, acct="", vtype="카과", kafa_acct=None, kafa_type="카과")]
    after = [Line(idx=0, date="2026-11-25", vendor="가상이니시스", total=132000, acct="(판)여비교통비", vtype="카과"),
             Line(idx=1, date="2026-11-26", vendor="가상케이씨피", total=44000, acct="미추천", vtype="카과")]
    r = compare(before, after)
    st = {x["idx"]: x["state"] for x in r.after}
    assert st == {0: "wehago_filled", 1: "no_kafa"}
    assert r.summary["wehago_filled"] == 1 and r.summary["no_kafa"] == 1


def test_walk11_mid_board_blank_count_leaves_out_rows_wehago_filled(tmp_path, nov):
    import openpyxl
    from tests.test_walk10 import _COLS
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {}, new=True)
    _xlsx(base / "1_받은자료" / "가상상사" / "11월.xlsx", OLD)
    run_prepare(ctx)
    got = [r for r in sheet_state(ctx)["rows"] if r["client"] == "가상상사"]
    save_changes(ctx, [{"file": r["file"], "row": r["row"], "chosen": ""} for r in got])
    assert run_finish(ctx, client="가상상사", reviewed=[r["key"] for r in got], period="2026-11")["ok"]
    up = next(iter(_ups(ctx, "가상상사").values()))
    assert up["blank"] == 2
    a.progress_mark(ctx, "가상상사", "2026-11", True)
    card = next(c for c in a.progress(ctx, "2026-11")["clients"] if c["client"] == "가상상사")
    assert "계정 빈 2건" in card["label"]
    # 위하고에서 한 건(가상문구)만 채운 '고친 뒤' 파일
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(_COLS)
    for r in OLD:
        row = list(r)
        if row[3] == "가상문구":
            row[14], row[17] = "(판)소모품비", "확정가능"
        ws.append(row)
    p = tmp_path / "after.xlsx"
    wb.save(p)
    a.compare_after(ctx, "가상상사", "2026-11", "고친뒤.xlsx", base64.b64encode(p.read_bytes()).decode())
    fx = a.fix_list(ctx, "가상상사", "2026-11")["counts"]
    assert fx["wehago_filled"] == 1 and fx["no_kafa"] == 1
    card = next(c for c in a.progress(ctx, "2026-11")["clients"] if c["client"] == "가상상사")
    assert "계정 빈 1건" in card["label"] and "계정 빈 2건" not in card["label"]


# ── ③ 업로드본이 휴지통에 있는데 '모두 마쳤습니다' ──

def test_walk11_mid_trashed_upload_is_on_the_board_as_a_gap(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {}, new=True)
    _build(ctx, base, "가상상사", "11월.xlsx", OLD)
    name = next(iter(_ups(ctx, "가상상사")))
    a.remove_upload(ctx, "가상상사", "2026-11", name)
    card = next(c for c in a.progress(ctx, "2026-11")["clients"] if c["client"] == "가상상사")
    assert card["upload_gap"] and card["upload_gap"]["rows"] == 2      # 화면 '먼저 할 것'이 이 값으로 1번 줄을 만든다(시험: test_walk11_mid_ui)


# ── ④ 거래가 0건인 빈 업로드본 ──

def test_walk11_mid_no_empty_upload_when_every_trade_is_a_duplicate(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {}, new=True)
    _build(ctx, base, "가상상사", "11월.xlsx", OLD)
    assert len(_ups(ctx, "가상상사")) == 1
    assert a.save_upload(ctx, "가상상사", "11월_다시.xlsx", _b64(OLD), period="2026-11", force=True)["ok"]
    run_prepare(ctx)
    res = run_finish(ctx, client="가상상사", reviewed=[], period="2026-11")
    assert res["ok"] and res["uploads"] == 0
    assert res["empty"] and res["empty"][0]["file"] == "11월_다시.xlsx" and res["empty"][0]["skipped"] == 2
    assert len(_ups(ctx, "가상상사")) == 1                              # 머리줄만 있는 업로드본이 생기지 않는다
    assert not list((a._paths(ctx).uploads / "가상상사" / "2026-11").glob("*다시*"))


def test_walk11_mid_restore_asks_when_the_same_file_is_already_in(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {}, new=True)
    raw = _b64(OLD)
    assert a.save_upload(ctx, "가상상사", "11월.xlsx", raw, period="2026-11")["ok"]
    a.remove_waiting(ctx, "가상상사", "11월.xlsx")
    assert a.save_upload(ctx, "가상상사", "11월.xlsx", raw, period="2026-11")["ok"]
    item = next(x for x in a.trash_list(ctx)["items"] if x.get("sub") == "받은자료")
    r = a.trash_restore(ctx, item["id"])
    assert not r["ok"] and r["ask_same"]["name"] == "11월.xlsx" and r["ask_same"]["rows"] == 2
    assert "모두 같습니다" in r["ask_same"]["message"]
    assert [f.name for f in (base / "1_받은자료" / "가상상사").glob("*.xlsx")] == ["11월.xlsx"]   # 묻기만 — 아직 되살리지 않았다
    assert a.trash_restore(ctx, item["id"], same_ok=True)["ok"]
    assert sorted(f.name for f in (base / "1_받은자료" / "가상상사").glob("*.xlsx")) == ["11월 (되살림).xlsx", "11월.xlsx"]


# ── ⑤ 넣은 파일을 되살릴 때 전표 검토가 없으면 새로 만들어 붙인다 ──

def test_walk11_mid_restored_file_brings_its_review_even_without_a_sheet(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {}, new=True)
    a.client_save(ctx, "가상인쇄소", {}, new=True)
    _xlsx(base / "1_받은자료" / "가상상사" / "11월.xlsx", OLD)
    _xlsx(base / "1_받은자료" / "가상인쇄소" / "11월.xlsx", NEW)
    run_prepare(ctx)
    mine = [r for r in sheet_state(ctx)["rows"] if r["client"] == "가상상사"]
    save_changes(ctx, [{"file": r["file"], "row": r["row"], "chosen": "소모품비", "memo": "가상 메모"} for r in mine])
    a.remove_waiting(ctx, "가상상사", "11월.xlsx")
    other = [r for r in sheet_state(ctx)["rows"] if r["client"] == "가상인쇄소"]
    assert run_finish(ctx, client="가상인쇄소", reviewed=[r["key"] for r in other], period="2026-11")["ok"]
    assert sheet_state(ctx)["sheet"] is None                          # 다른 곳 업로드본을 만들며 전표 검토가 옮겨 갔다
    item = next(x for x in a.trash_list(ctx)["items"] if x.get("sub") == "받은자료")
    r = a.trash_restore(ctx, item["id"])
    assert r["ok"] and "전표 검토 2건" in r["say"] and not r.get("note") and r.get("sheet_back")
    back = [x for x in sheet_state(ctx)["rows"] if x["client"] == "가상상사"]
    assert len(back) == 2 and all("소모품비" in x["chosen"] for x in back) and {x["memo"] for x in back} == {"가상 메모"}


# ── ⑥ 업로드본을 만든 뒤 남은 12월분 건의 추천 ──

def test_walk11_mid_left_month_rows_get_the_new_history_after_upload(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {}, new=True)
    nov_row = _todo("가상철물", "666-66-66663", "11-20", 32000)
    dec_row = _todo("가상철물", "666-66-66663", "12-03", 21000)
    _xlsx(base / "1_받은자료" / "가상상사" / "11월.xlsx", [nov_row])
    _xlsx(base / "1_받은자료" / "가상상사" / "12월.xlsx", [dec_row])
    run_prepare(ctx)
    rows = {r["date"][:7]: r for r in sheet_state(ctx)["rows"]}
    assert not rows["2026-12"]["suggested"]
    n = rows["2026-11"]
    save_changes(ctx, [{"file": n["file"], "row": n["row"], "chosen": "830"}])
    res = run_finish(ctx, client="가상상사", reviewed=[n["key"]], period="2026-11")
    assert res["ok"] and res["refreshed"] == 1
    left = [r for r in sheet_state(ctx)["rows"] if r["client"] == "가상상사"]
    assert len(left) == 1 and left[0]["date"].startswith("2026-12")
    assert "소모품비" in left[0]["suggested"]                           # 11월에 확정한 계정으로 — 처리하기를 다시 누르지 않아도


# ── ⑦ '직원 없음'으로 바꾸면 전표 검토를 다시 맞춘다 ──

def test_walk11_mid_staff_change_rematches_the_review(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {"has_employees": True}, new=True)
    _xlsx(base / "1_받은자료" / "가상상사" / "11월.xlsx", OLD)
    run_prepare(ctx)
    r = a.client_save(ctx, "가상상사", {"has_employees": False}, rematch=True)
    assert r["rematched"] == 2
    r = a.client_save(ctx, "가상상사", {"note": "가상 비고"}, rematch=True)
    assert "rematched" not in r                                      # 처리 기준이 아닌 칸은 다시 맞추지 않는다
    st = sheet_state(ctx)
    assert "가상상사" in st["type_restore"]["no_staff"] and "811" in st["type_restore"]["welfare_codes"]


# ── ⑧ AI 지시가 있는 곳은 같은 건을 두 번 묻지 않는다 ──

def test_walk11_mid_prompt_client_is_asked_once_per_row(tmp_path, nov):
    from kafa.recommend.host_picks import KEY_DIR, QUESTION_ROWS, QUESTIONS, ai_dir
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {}, new=True)
    _xlsx(base / "1_받은자료" / "가상상사" / "11월.xlsx", OLD)
    run_prepare(ctx)
    internal = a._paths(ctx).internal
    qs = json.loads((ai_dir(internal) / QUESTIONS).read_text(encoding="utf-8"))["questions"]
    assert qs and not any("@" in q["id"] for q in qs)
    a.client_prompt_save(ctx, "가상상사", "인쇄 건은 소모품비로")
    run_prepare(ctx, client="가상상사")
    qs = json.loads((ai_dir(internal) / QUESTIONS).read_text(encoding="utf-8"))["questions"]
    assert qs and all("@" in q["id"] for q in qs), [q["id"] for q in qs]   # 앞의 일반 질문은 남기지 않는다
    rows = json.loads((internal / KEY_DIR / QUESTION_ROWS).read_text(encoding="utf-8"))
    keys = [k for v in rows.values() for k in v]
    assert len(keys) == len(set(keys))                               # 한 건은 한 질문에만
