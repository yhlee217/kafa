"""전체 시스템 열 번째 써 보기 — 중간(기능 · 숫자) 화면 고침(2026-12-27). 합성 자료(tools/make_demo.py)만.

브라우저가 없으면 건너뛴다(tests/test_screen_ui.py 와 같은 기구 — KAFA_SCREEN_TESTS=required 면 실패)."""
import json
from types import SimpleNamespace

import pytest

from tests.test_screen_ui import _go, _open, _prepare, _settled, browser, screen  # noqa: F401 — 기구

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect


def _review_daon(s):
    _open(s, "home")
    _go(s, "dapji", "S.client='다온인쇄'; S.one=false; S.chip=''")


# ── ③ 다시 처리: 확정이 살아난 수 · 받은 답을 그대로 둔 간편결제 · 주의 ──

def test_walk10_mid_reprocess_says_confirmed_back(screen):
    _prepare(screen)
    _open(screen, "home")
    p = screen.page
    fake = {"ok": True, "client": "가나상사", "files": 1, "new_files": 0, "rows": 6, "unresolved": 1, "by_month": [], "kept": 4,
            "confirmed": {"n": 5, "picked": 4, "asis": 1, "blank": 0}, "claude_notes": ["AI 답 반영: 계정 2건 · 안 씀 1건"], "failures": []}
    p.route("**/api/prepare", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps(fake)))
    p.evaluate("doPrepare(null, '가나상사')")
    _settled(screen)
    text = p.evaluate("S.bannerNow.textContent")
    assert "확정 5건은 그대로 돌아왔습니다(직접 고름 4 · 추천 그대로 1)" in text
    assert "이미 고친" not in text
    assert "AI 답 반영: 계정 2건 · 안 씀 1건" in text and "AI 답 반영: AI 답 반영" not in text
    assert not screen.errors, screen.errors


def test_walk10_mid_answered_simple_pay_is_not_flagged(screen):
    _prepare(screen)
    _review_daon(screen)
    p = screen.page
    row = {"key": "x#1", "basis": "확인: 간편결제 — 실제 가게를 알 수 없습니다", "memo": "[수임처 답 2026-12-27] 푸른문구", "chosen": "", "client": "가나상사"}
    assert p.evaluate("(r) => flagged(r)", row) is False
    assert p.evaluate("(r) => flagged(r)", {**row, "memo": ""}) is True
    p.evaluate("S.reviewed.add('x#2')")
    assert p.evaluate("(r) => flagged(r)", {**row, "key": "x#2", "memo": "", "chosen": "소모품비"}) is False   # 확정이 살아난 건
    assert not screen.errors, screen.errors


# ── ④ 찾은 가게를 적은 뒤 그 가게를 확정하면 대행사 건에 추천이 붙는다 ──

def test_walk10_mid_found_store_hint_after_confirming_store(screen):
    _prepare(screen)
    _review_daon(screen)
    p = screen.page
    p.locator("tbody tr", has_text="엔에이치엔케이씨피").click()
    box = p.locator("#pg-box")
    box.get_by_role("button", name="찾은 가게 적기").click()
    veil = p.locator(".veil")
    veil.get_by_label("찾은 가게").fill("고운꽃집")
    veil.get_by_role("button", name="적기").click()
    expect(p.locator("#pg-box")).to_contain_text("고운꽃집")
    p.locator("tbody tr", has_text="고운꽃집").click()
    acct = p.locator("#d-acct")
    acct.fill("811")
    acct.press("Enter")                                   # 코드 + Enter 는 바로 확정
    p.wait_for_function("() => [...S.reviewed].some((k) => (S.rows.find((r) => r.key === k) || {}).vendor === '고운꽃집')")
    p.locator("tbody tr", has_text="엔에이치엔케이씨피").click()
    expect(p.locator("#pg-box")).to_contain_text("복리후생비", timeout=6000)
    expect(p.locator("#pg-box").get_by_role("button", name="이 계정으로 확정")).to_be_visible()
    expect(p.locator("#d-tag")).to_contain_text("이번 검토에서 같은 가게 확정")   # 근거가 이번 검토의 확정이면 그렇게(열한 번째 써 보기 낮음: '이력 추천')
    assert not screen.errors, screen.errors


# ── ⑤ [카드 등록]은 보던 수임처로 · 모든 수임처면 고르지 않고 ──

def test_walk10_mid_card_register_opens_on_the_client_in_view(screen):
    _prepare(screen)
    _open(screen, "home")
    p = screen.page
    _go(screen, "pg", "S.pgClient='다온인쇄'; S.pgTab='sheet'")
    expect(p.locator("#view")).to_contain_text("다온인쇄 건만 보는 중")
    p.locator("#vh").get_by_role("button", name="카드 등록").click()
    veil = p.locator(".veil")
    expect(veil.locator("h2")).to_have_text("사업용 카드 — 다온인쇄")
    expect(veil.locator(".mgrid tr.on")).to_contain_text("다온인쇄")
    veil.get_by_role("button", name="닫기").click()
    p.evaluate("S.pgClient = ''; viewPg()")
    _settled(screen)
    p.locator("#vh").get_by_role("button", name="카드 등록").click()
    veil = p.locator(".veil")
    expect(veil.locator("h2")).to_have_text("사업용 카드")
    expect(veil.get_by_label("카드번호")).to_be_disabled()
    expect(veil).to_contain_text("카드를 넣을 수임처를 먼저 고르세요")
    veil.locator(".row").get_by_role("button", name="카드 등록").click()
    expect(veil.locator("p.note[role=status]")).to_contain_text("카드를 넣을 수임처를 먼저 고르세요")
    veil.get_by_role("button", name="닫기").click()
    assert not screen.errors, screen.errors


# ── ⑥ AI 답 넣기: 넣는 자리에서 나눠 알린다 ──

def test_walk10_mid_answer_paste_message_splits_counts(screen):
    _open(screen, "settings")
    p = screen.page
    r = {"asked": 6, "got": 4, "fill": 2, "unknown": 0, "bad_code": 1, "low": 1, "stray": 1, "min_confidence": 0.5}
    assert p.evaluate("(r) => aiAnswerSay(r)", r) == (
        "질문 6개 중 4개의 답을 받았습니다 — 채울 답 2개 · 계정표에 없는 코드 1개 · 확신이 낮아(0.5 미만) 안 쓰는 답 1개."
        " 질문에 없는 번호의 답 1개는 버렸습니다. [AI 답 채우기]를 누르면 전표 검토에 채워집니다. 안 쓰는 답의 질문은 물을 것에 남습니다.")
    assert not screen.errors, screen.errors


# ── ⑦ 연결되지 않는 키는 저장하지 않고 칸 밑 한 줄로 ──

def test_walk10_mid_bad_key_is_not_saved_and_says_so_under_the_field(screen, tmp_path, monkeypatch):
    import anthropic
    import httpx2 as httpx
    monkeypatch.setenv("KAFA_CLIENTS", str(tmp_path / "keyhome" / "c.yaml"))
    req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    e = anthropic.AuthenticationError("x", response=httpx.Response(401, request=req), body=None)
    screen.ctx.claude_client = SimpleNamespace(messages=SimpleNamespace(create=lambda **k: (_ for _ in ()).throw(e)))
    _open(screen, "settings")
    p = screen.page
    p.evaluate("store.set('kafa-ai-key-test', null); S.toAI = true; viewSettings()")
    _settled(screen)
    p.get_by_label("AI 키", exact=True).fill("sk-ant-NOT-A-REAL-KEY-0000-aaaaaaaaaa")
    p.get_by_role("button", name="키 등록").click()
    msg = p.locator("p[role=alert]", has_text="저장하지 않았습니다")
    expect(msg).to_contain_text("이 키로는 AI에 연결되지 않아 저장하지 않았습니다")
    expect(msg).to_contain_text("…aaaa")
    expect(p.locator("#banner-wrap")).not_to_contain_text("등록했지만")
    from kafa.recommend import claude_auto as ca
    assert not ca.key_status()["has_key"]
    screen.ctx.claude_client = None
    assert not screen.errors, screen.errors


# ── ⑧ 위하고 수임처 가져오기: 낯선 곳은 묻고, 바뀌는 칸을 보인다 ──

def test_walk10_mid_wehago_preview_asks_strangers_and_lists_changes(screen):
    _open(screen, "clients")
    p = screen.page
    pv = {"ok": True, "expected": 2, "read": 2, "stopped": False, "unnamed": 0, "duplicate": 0,
          "matched": [{"name": "새봄식당", "wehago": "(주)푸른상사", "how": "사업자번호", "fields": 5, "doubt": "이름이 다름 · 개인 · 법인도 다름",
                       "changes": ["대표자 이름 김가나→김푸른", "수임 여부 해지→수임", "해지 일자 지움"]},
                      {"name": "가나상사", "wehago": "가나상사", "how": "이름", "fields": 3, "doubt": "", "changes": ["사업장 주소"]}],
          "new": [], "filled": {}, "unused": {}, "warnings": 0, "masked": 0, "missed": 0, "ambiguous": [], "removed": []}
    sent = {}

    def imp(route):
        sent.update(json.loads(route.request.post_data))
        route.fulfill(status=200, content_type="application/json", body=json.dumps(
            {"ok": True, "filled": 1, "added": 0, "kind_set": 0, "closed_left": 0, "not_added": 0, "differ": [], "failed": [], "held": ["새봄식당"]}))
    p.route("**/api/wehago-clients-preview", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps(pv)))
    p.route("**/api/wehago-clients-import", imp)
    p.evaluate("wehagoClientsDialog()")
    veil = p.locator(".veil")
    veil.locator("input[type=file]").set_input_files(files=[{"name": "w.json", "mimeType": "application/json", "buffer": b"{}"}])
    expect(veil).to_contain_text("정말 같은 곳입니까?")
    expect(veil).to_contain_text("kafa '새봄식당' ↔ 위하고 '(주)푸른상사'")
    expect(veil).to_contain_text("바뀌는 칸: 대표자 이름 김가나→김푸른, 수임 여부 해지→수임, 해지 일자 지움")
    expect(veil).to_contain_text("가나상사 — 사업장 주소")
    box = veil.locator(".warnbox input[type=checkbox]")
    expect(box).not_to_be_checked()                      # 기본으로 뺀다
    veil.get_by_role("button", name="가져오기", exact=True).click()
    expect(p.locator("#banner-wrap")).to_contain_text("같은 곳인지 몰라 손대지 않은 곳: 새봄식당")
    assert sent["same_ok"] == []
    assert not screen.errors, screen.errors


# ── ⑨ 수임처 계정표에 없는 계정 ──

def test_walk10_mid_outside_client_chart_tag_and_finish_line(screen):
    from kafa import client_accounts
    client_accounts.save("다온인쇄", {"accounts": {830: "소모품비", 811: "복리후생비", 813: "접대비"}, "source": "SmartA"})
    _prepare(screen)
    _review_daon(screen)
    p = screen.page
    key = p.evaluate("S.rows.find((r) => r.vendor === '소망철물').key")
    p.locator("tbody tr", has_text="소망철물").click()
    acct = p.locator("#d-acct")
    acct.fill("822")
    acct.press("Enter")                                   # 코드 + Enter — 기본표의 822(수임처 표에는 없음)
    p.wait_for_function("(k) => S.reviewed.has(k)", arg=key)
    p.evaluate("(k) => jumpTo(k)", key)
    expect(p.locator("#d-tag")).to_contain_text("수임처 표에 없음")
    assert p.evaluate("(k) => { const r = S.rows.find((x) => x.key === k); const e = queueFl(r, rowState(r), false); return e ? e.textContent : ''; }", key) == "수임처 표에 없음"
    p.evaluate("doFinish(null, '다온인쇄')")
    veil = p.locator(".veil")
    expect(veil.locator("[data-outside]")).to_contain_text("1건이 이 수임처 계정표에 없는 계정입니다(822)")
    veil.get_by_role("button", name="취소").click()
    assert not screen.errors, screen.errors


# ── ⑩ 조사표: 휴지통에 있는 예전 이름 ──

def test_walk10_mid_survey_asks_about_trashed_old_name(screen):
    _open(screen, "clients")
    p = screen.page
    pv = {"ok": True, "preview": True, "clients": 2, "new": ["새봄식당"], "new_count": 1, "renamed": [], "changed": [], "changed_count": 0,
          "changed_detail": [], "issues": [], "skipped_removed": [], "restaurant_ask": [], "name_only": 0, "emp_conflict": [],
          "trashed": [{"name": "가나상사", "trash": "가나물산", "id": "수임처묶음/x", "old": True}]}
    sent = {}

    def handle(route):
        body = json.loads(route.request.post_data)
        if body.get("preview"):
            return route.fulfill(status=200, content_type="application/json", body=json.dumps(pv))
        sent.update(body)
        route.fulfill(status=200, content_type="application/json", body=json.dumps(
            {"ok": True, "clients": 2, "new_names": ["새봄식당"], "changed_names": [], "same_count": 1, "individual": 1, "corporate": 1,
             "employees": 1, "no_employees": 1, "issues": 0, "skipped_removed": [], "name_only": 0, "industry_filled": 0,
             "restaurant_on": [], "held_renamed": [], "into": [], "held_trash": [], "restored": ["가나물산"]}))
    p.route("**/api/import-survey", handle)
    p.locator("#vh input[type=file]").first.set_input_files(files=[{"name": "조사표.xlsx", "mimeType": "application/octet-stream", "buffer": b"x"}])
    ask = p.locator(".veil", has_text="휴지통에 있는 곳입니다")
    expect(ask).to_contain_text("'가나상사'는 휴지통에 있는 '가나물산'의 예전 이름입니다")
    for name in ("가져오기 멈추기", "이 줄만 빼기", "따로 새로 더하기", "휴지통에서 되살려 넣기"):
        expect(ask.get_by_role("button", name=name)).to_be_visible()
    ask.get_by_role("button", name="휴지통에서 되살려 넣기").click()
    ok = p.locator(".veil", has_text="조사표 가져오기")
    expect(ok).to_contain_text("가나상사 → '가나물산' 되살려 넣음")
    ok.get_by_role("button", name="가져오기").click()
    expect(p.locator("#banner-wrap")).to_contain_text("휴지통에서 되살려 넣었습니다: 가나물산")
    assert sent["trash"] == {"가나상사": "restore"}
    assert not screen.errors, screen.errors


# ── ⑪ 처리 이력: 네 칸의 합이 건수 · 없는 값은 0 ──

def test_walk10_mid_history_columns_are_zero_not_blank(screen):
    _open(screen, "home")
    p = screen.page
    hist = {"vouchers": 7, "periods": 1, "latest": "2026-11", "father": 0,
            "months": [{"period": "2026-11", "vouchers": 7, "father": 0, "recommended": 1, "wehago": 1, "unresolved": 5,
                        "deduct": 2, "nondeduct": 0, "ingested": "2026-12-27 10:00:00"}]}

    def detail(route):
        resp = route.fetch()
        data = resp.json()
        data["history"] = hist
        route.fulfill(response=resp, body=json.dumps(data))
    p.route("**/api/client?*", detail)
    _go(screen, "client", "S.cSel = '가나상사'")
    p.locator(".cl-veil .cl-tabs [data-tab=hist]").click()
    panel = p.locator(".cl-veil [data-panel=hist]")
    for h in ("담당자가 정함", "추천 그대로", "위하고가 채움", "계정 없음"):
        expect(panel.locator("th", has_text=h)).to_be_visible()
    cells = panel.locator("tbody tr").first.locator("td")
    expect(cells.nth(2)).to_have_text("0")
    expect(cells.nth(3)).to_have_text("1")
    expect(cells.nth(4)).to_have_text("1")
    expect(cells.nth(5)).to_have_text("5")
    assert not screen.errors, screen.errors
