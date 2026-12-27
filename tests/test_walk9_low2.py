"""전체 시스템 아홉 번째 써 보기 — 낮음(화면 전환 · 기능 · 숫자) 고침(2026-12-27). 합성 값만."""
import base64
import runpy
from pathlib import Path

import openpyxl
import pytest

from kafa.desk import Paths, prepare
from kafa.screen import actions as a
from kafa.screen.server import Ctx, sheet_state

ROOT = Path(__file__).resolve().parents[1]
MAKE_DEMO = runpy.run_path(str(ROOT / "tools" / "make_demo.py"))["make_demo"]


@pytest.fixture
def demo(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir()
    from kafa import progress as pg
    monkeypatch.setattr(pg, "default_period", lambda today=None: "2026-11")
    base = tmp_path / "kafa"
    MAKE_DEMO(base)
    Paths(base).ensure()
    prepare(base)
    return Ctx(base=base, opener=lambda p: None), base


# ── 대행사 조회 · 파일로 한꺼번에: 수임처를 고르지 않고 넣어도 카드 · 승인번호를 잇는다 ──

def test_pg_file_without_client_guesses_and_fills_card_and_approval(demo):
    from kafa.lookup import approvals
    from kafa.lookup.cards import add_card
    ctx, base = demo
    add_card("다온인쇄", "9410-1234-5678-9012")                         # 합성 번호
    rows = {r["vendor"]: r for r in sheet_state(ctx)["rows"] if r["client"] == "다온인쇄"}
    kcp = rows["엔에이치엔케이씨피(주)"]
    approvals.put(a._paths(ctx).internal, {kcp["key"]: ("30012345", approvals.fingerprint(kcp["date"], kcp["total"]))})
    raw = (base / "4_업로드본").exists() and None
    src = next((base / "1_받은자료" / "다온인쇄").rglob("*.xlsx"), None) or next(a._paths(ctx).archive.rglob("다온인쇄/**/*.xlsx"))
    st = a.pg_file_load(ctx, "사본.xlsx", base64.b64encode(src.read_bytes()).decode())
    sites = {t["site"] if isinstance(t, dict) else t.site for t in (st.get("targets") or [])}
    assert not st.get("no_approval"), st.get("no_approval")              # 승인번호를 적어 둔 KCP 건은 빼지 않는다
    out = a.pg_file_export(ctx)
    ws = openpyxl.load_workbook(base / "5_대행사조회" / out["result"]).active
    head = [c.value for c in ws[1]]
    cards = [r[head.index("카드")] for r in ws.iter_rows(min_row=2, values_only=True)]
    assert cards and all(cards), cards                                   # 등록 카드 1장 — 칸을 채운다
    assert "9012" in str(cards[0]) and "5678" not in str(cards[0])      # 가린 번호만


def test_pg_file_name_tells_the_client_when_few_rows_match(demo):
    from kafa.lookup.cards import add_card
    ctx, base = demo
    add_card("다온인쇄", "9410-1234-5678-9012")
    add_card("가나상사", "9410-1234-5678-7777")
    p = base / "_t" / "x.xlsx"
    p.parent.mkdir()
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["연도", "일자", "Code", "거래처", "구분", "품명", "공급가액", "세액", "비과세", "합계", "국세청", "업태", "종목",
               "유형", "차변계정", "대변계정", "관리", "전표상태", "사업자등록번호"])
    ws.append(["2026", "11-24", "A", "토스페이먼츠(주)", "일반", "", 50000, 5000, 0, 55000, "공제", "서비스", "전자지급결제대행",
               "카과", "", "", "", "미추천", "333-33-33331"])
    wb.save(p)
    data = base64.b64encode(p.read_bytes()).decode()
    assert a.pg_file_load(ctx, "11월.xlsx", data)["guess"] == ""        # 한 건뿐 — 이름 없이는 짐작하지 않는다
    st = a.pg_file_load(ctx, "(주)다온인쇄_11월 사본.xlsx", data)
    assert st["guess"] == "다온인쇄" and st["client"] == ""
    out = a.pg_file_export(ctx)
    ws = openpyxl.load_workbook(base / "5_대행사조회" / out["result"]).active
    head = [c.value for c in ws[1]]
    assert "9012" in str(next(ws.iter_rows(min_row=2, values_only=True))[head.index("카드")])


# ── 받은 답 적기: 못 맞춰 남겨 둔 답과 견줘 '바뀌었습니다'라고 하지 않는다 ──

def test_first_keyed_answer_is_not_called_a_change(tmp_path, monkeypatch):
    import json
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir()
    base = tmp_path / "kafa"
    MAKE_DEMO(base)
    p = base / "1_받은자료" / "가나상사" / "11월.xlsx"
    wb = openpyxl.load_workbook(p)
    ws = wb.active
    naver = next(list(r) for r in ws.iter_rows(min_row=2, values_only=True) if str(r[3]).startswith("네이버"))
    ws.append(naver)                                                     # 같은 날 · 같은 금액 네이버페이 결제 둘
    wb.save(p)
    Paths(base).ensure()
    prepare(base)
    ctx = Ctx(base=base, opener=lambda p: None)
    keys = [r["key"] for r in sheet_state(ctx)["rows"] if r["client"] == "가나상사" and r["vendor"].startswith("네이버")]
    assert len(keys) == 2
    one = a._app_order_rows(ctx, "가나상사")[0]
    internal = a._paths(ctx).internal
    internal.mkdir(parents=True, exist_ok=True)
    # 수임처 답 넣기에서 못 맞춘 답(건을 모름 — 같은 날 · 금액이 둘이라 어느 건에도 붙지 않았다)
    (internal / a.ANSWERS_FILE).write_text(json.dumps({"answers": [
        {"client": "가나상사", "date": one["date"], "amount": one["amount"], "site": one["site"],
         "merchant": "가짜원두몰", "product": "원두", "file": "답.xlsx", "at": "2026-12-01 09:00"}]}, ensure_ascii=False), encoding="utf-8")
    out = a.pg_answer_add(ctx, "가나상사", [{"key": keys[0], "merchant": "가짜문구", "product": "볼펜"},
                                           {"key": keys[1], "merchant": "가짜원두몰", "product": "원두"}])
    assert out["changed"] == [] and out["attached"] == 2


# ── 받은 답 적기: 붙여넣은 대화 글 ──

def test_parse_reply_drops_speaker_and_splits_bought_sentence():
    from kafa.lookup.ask import parse_reply
    items = [{"date": "2026-11-12", "amount": 16500}, {"date": "2026-11-25", "amount": 55000}]
    got, miss = parse_reply("사장님: 11/12 16,500원 가짜떡집에서 떡 샀어요", items)
    assert not miss and got[0]["merchant"] == "가짜떡집" and got[0]["product"] == "떡"
    got, miss = parse_reply("11/25 55,000원 — 가짜마트, 사무용품", items)
    assert got[0]["merchant"] == "가짜마트" and got[0]["product"] == "사무용품"     # 예전 꼴은 그대로


# ── 홈: 다른 달 줄 · 부가세 셈의 근거 ──

def test_progress_other_months_carry_rows_to_count_left(demo):
    ctx, base = demo
    d = a.progress(ctx, "2026-12")
    other = [x for x in d["other_months"] if x["period"] == "2026-11"]
    assert other, d["other_months"]
    for x in other:
        assert len(x["sheet_reco"]) + len(x["sheet_blank"]) == x["rows"]     # 화면이 확정 표시와 맞춰 남은 건을 센다
        assert x["sheet_pick"] == len(x["sheet_blank"])
        assert all(len(k) == 3 for k in x["sheet_reco"] + x["sheet_blank"])
    for g in d["vat"]:
        assert {"skip_months", "future_months", "future_only"} <= set(g)


# ── 전표 검토: 찾은 가게를 확정하면 대행사 건에도 그 가게 추천 ──

def test_merchant_hint_uses_confirmed_row_even_when_it_kept_the_suggestion(demo):
    from kafa.screen import reviewed_store
    ctx, base = demo
    rows = [{"key": "a.xlsx#2", "file": "a.xlsx", "row": 2, "client": "다온인쇄", "vendor": "토스페이먼츠(주)", "chosen": "", "suggested": "", "date": "2026-11-24", "total": "55000"},
            {"key": "a.xlsx#3", "file": "a.xlsx", "row": 3, "client": "다온인쇄", "vendor": "가짜철물", "chosen": "(판)소모품비", "suggested": "(판)소모품비",
             "date": "2026-11-20", "total": "32000"}]
    found = {"a.xlsx#2": {"merchant": "가짜철물", "bizno": ""}}
    assert a._merchant_hints(ctx, rows, found) == {}                     # 확정 전 추천은 담당자 판단인지 몰라 쓰지 않는다
    reviewed_store.update(a._paths(ctx).internal, {"a.xlsx#3": "2026-11-20|32000"})
    got = a._merchant_hints(ctx, rows, found)
    assert got["a.xlsx#2"]["name"] == "(판)소모품비" and got["a.xlsx#2"]["by"] == "가게 이름"


# ── 이름 바꾸기 · 합치기 뒤 옛 이름 파일 ──

def test_uploads_and_archive_say_old_names(demo):
    ctx, base = demo
    a.add_client_folder(ctx, "가나상사")
    up = a._paths(ctx).uploads / "가나상사" / "2026-11"
    up.mkdir(parents=True, exist_ok=True)
    (up / "옛가나_11월_upload.xls").write_bytes(b"x")
    (up / "가나상사_11월_upload.xls").write_bytes(b"x")
    olds = {u["name"]: u["old_name"] for u in a.list_uploads(ctx) if u["client"] == "가나상사"}
    assert olds == {"옛가나_11월_upload.xls": True, "가나상사_11월_upload.xls": False}
    assert a._archived_names(a._paths(ctx), "가나상사") == {}                 # 보관함 기록이 없으면 빈 것
    assert isinstance(a.client_detail(ctx, "가나상사").get("archived_names"), dict)
