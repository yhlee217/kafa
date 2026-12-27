"""전체 시스템 열 번째 써 보기 — 중간(기능 · 숫자) 반박 검토 뒤 화면 고침(2026-12-27). 합성 자료(tools/make_demo.py)만.

브라우저가 없으면 건너뛴다(tests/test_screen_ui.py 와 같은 기구 — KAFA_SCREEN_TESTS=required 면 실패)."""
import json

import pytest

from tests.test_screen_ui import (  # noqa: F401 — 기구
    _go,
    _open,
    _prepare,
    _settled,
    browser,
    screen,
)

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect


# ── 다시 처리: '확정 전 고친 N건'은 서버가 센 수 ──

def _reprocess_banner(s, fake):
    p = s.page
    p.route("**/api/prepare", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps(fake)))
    p.evaluate("doPrepare(null, '가나상사')")
    _settled(s)
    text = p.evaluate("S.bannerNow.textContent")
    p.unroute("**/api/prepare")
    return text


def test_walk10_review2_reprocess_open_edits_from_server(screen):
    _prepare(screen)
    _open(screen, "home")
    base = {"ok": True, "client": "가나상사", "files": 1, "new_files": 0, "rows": 3, "unresolved": 3, "by_month": [], "failures": []}
    text = _reprocess_banner(screen, {**base, "kept": 3, "confirmed": {"n": 3, "picked": 1, "asis": 0, "blank": 2, "open_edits": 0}})
    assert "확정 3건은 그대로 돌아왔습니다(직접 고름 1 · 계정 비움 2)" in text
    assert "확정 전 고친" not in text and "이미 고친" not in text
    text = _reprocess_banner(screen, {**base, "kept": 3, "confirmed": {"n": 2, "picked": 1, "asis": 0, "blank": 1, "open_edits": 1}})
    assert "확정 전 고친 1건도 그대로 두었습니다" in text
    text = _reprocess_banner(screen, {**base, "kept": 2, "confirmed": {"n": 0, "picked": 0, "asis": 0, "blank": 0, "open_edits": 2}})
    assert "이미 고친 2건은 그대로 두었습니다" in text
    assert not screen.errors, screen.errors


# ── [카드 등록]: 수임처를 고르면 빈 목록 말이 바뀌고, 고르기 전에는 여러 장 넣기도 막는다 ──

def test_walk10_review2_cards_dialog_follows_the_picked_client(screen):
    _prepare(screen)
    _open(screen, "home")
    p = screen.page
    p.evaluate("""cardsDialog({ name: "", choices: [{ name: "가상빈곳", cards: 0 }, { name: "다온인쇄", cards: 0 }] })""")
    veil = p.locator(".veil")
    expect(veil.locator(".mgrid").last).to_contain_text("카드를 넣을 수임처를 먼저 고르세요")
    veil.locator("summary", has_text="여러 장 한꺼번에").click()
    expect(veil.get_by_label("여러 장 붙여넣기")).to_be_disabled()
    expect(veil.get_by_role("button", name="붙여넣은 번호 등록")).to_be_disabled()
    expect(veil.get_by_role("button", name="파일에서 가져오기")).to_be_disabled()
    expect(veil.get_by_label("여러 장 붙여넣기")).to_have_attribute("placeholder", "카드를 넣을 수임처를 먼저 고르세요")
    p.route("**/api/cards?*", lambda route: route.fulfill(status=200, content_type="application/json", body=json.dumps({"cards": []})))
    veil.locator(".mgrid tr", has_text="가상빈곳").click()
    expect(veil.locator("h2")).to_have_text("사업용 카드 — 가상빈곳")
    expect(veil.locator(".mgrid").last).to_contain_text("등록된 카드가 없습니다")
    expect(veil.locator(".mgrid").last).not_to_contain_text("먼저 고르세요")
    expect(veil.get_by_label("여러 장 붙여넣기")).to_be_enabled()
    expect(veil.get_by_role("button", name="붙여넣은 번호 등록")).to_be_enabled()
    expect(veil.get_by_role("button", name="파일에서 가져오기")).to_be_enabled()
    veil.get_by_role("button", name="닫기").click()
    assert not screen.errors, screen.errors


# ── 조사표: 같은 휴지통 묶음의 예전 이름 줄은 한 번만 묻는다 ──

def test_walk10_review2_survey_trash_ask_says_old_name_rows_go_together(screen):
    _open(screen, "home")
    p = screen.page
    p.evaluate("""() => { window._how = null; surveyTrashAsk({ name: "가상물산", trash: "가상물산", old: false, also: ["가상상사"] }).then((h) => { window._how = h; }); }""")
    veil = p.locator(".veil")
    expect(veil).to_contain_text("'가상상사' 줄도 같은 곳(예전 이름)이라 함께 처리합니다")
    expect(veil.get_by_role("button", name="이 줄들만 빼기")).to_be_visible()
    veil.get_by_role("button", name="휴지통에서 되살려 넣기").click()
    p.wait_for_function("() => window._how === 'restore'")
    assert p.locator(".veil").count() == 0
    assert not screen.errors, screen.errors
