"""전체 시스템 열 번째 써 보기 — 중간(화면 전환 · 메시지 명확성) 화면 시험(2026-12-27). 합성 값만(tools/make_demo.py)."""
from tests.test_screen_ui import _go, _open, _prepare, _settled, browser, expect, screen  # noqa: F401 — 같은 화면 시험 틀(browser · screen)


def _home(s):
    _open(s, "home")


# ── 화면 전환 ──

def test_walk10_midui_calendar_keeps_focus_on_the_nav_button(screen):
    """달력에서 [다음 달]을 누르면 다시 그린 뒤에도 커서가 [다음 달]에 — Enter 를 두 번 눌러 달력이 닫히지 않게."""
    _home(screen)
    p = screen.page
    p.evaluate("calendarDialog()")
    v = p.locator(".veil.cal-veil")
    expect(v).to_be_visible()
    v.get_by_role("button", name="다음 달").focus()
    p.keyboard.press("Enter")
    p.wait_for_timeout(300)
    p.keyboard.press("Enter")
    p.wait_for_timeout(300)
    expect(p.locator(".veil.cal-veil")).to_be_visible()
    assert p.evaluate("document.activeElement.getAttribute('aria-label')") == "다음 달"


def test_walk10_midui_deleting_a_run_asks_with_cancel_first(screen):
    """예약 지우기 — 되돌릴 수 없는 일이라 확인 창의 첫 커서는 [취소], 지우면 어떤 예약을 지웠는지 떠 있는 알림으로."""
    from kafa.screen import assistant_actions as AA
    got = AA.add_run(screen.ctx, {"kind": "prepare", "date": "2099-01-05", "time": "14:00", "clients": ["가나상사"]})
    _home(screen)
    p = screen.page
    p.evaluate(f"runInfo({{ id: {got['run']['id']!r}, text: '가나상사 처리하기' }}, () => {{}})")
    p.locator(".veil").last.get_by_role("button", name="이 예약 지우기").click()
    ask = p.locator(".veil").last
    expect(ask).to_contain_text("예약을 지울까요?")
    expect(ask.get_by_role("button", name="취소")).to_be_focused()
    ask.get_by_role("button", name="지우기").click()
    expect(p.locator("#float-note")).to_contain_text("예약을 지웠습니다")
    expect(p.locator("#float-note")).to_contain_text("가나상사 처리하기")


def test_walk10_midui_short_results_float_and_banners_keep_height(screen):
    """짧은 결과 알림(단추 없음)은 아래 가운데 떠 있는 알림 하나로 — 띠를 밀어 넣지 않는다."""
    _home(screen)
    p = screen.page
    before = p.locator("#banner-wrap").inner_text()
    p.evaluate("notice('info', '계정을 추가했습니다.')")
    expect(p.locator("#float-note")).to_contain_text("계정을 추가했습니다")
    assert p.locator("#banner-wrap").inner_text() == before
    assert not p.evaluate("document.getElementById('float-note').classList.contains('corner')")


# ── 메시지 명확성 ──

def test_walk10_midui_find_inside_a_chip_says_where_it_is(screen):
    """찾기는 고른 칩 안에서만 — 칩에 없으면 '확정'에는 없다고 · 다른 칩 몇 건인지 · [전체에서 보기]."""
    _prepare(screen)
    _home(screen)
    _go(screen, "dapji", "S.client='가나상사'; S.one=false; S.chip='done'; S.find='도담'")
    p = screen.page
    view = p.locator("#view")
    expect(view).to_contain_text("'확정'에는 '도담'이 없습니다")
    view.get_by_role("button", name="전체에서 보기").click()
    _settled(screen)
    assert p.evaluate("S.chip") == "all"


def test_walk10_midui_merge_window_counts_like_the_list(screen):
    """합치기 첫 창 — 업로드본 · 보관함 · 받은자료 · 전표 검토를 목록과 같은 말로, 있는 것만."""
    _open(screen, "clients")
    p = screen.page
    p.evaluate("""window._realApi = api; window.api = async (path, body, opts) => {
        if (String(path).startsWith('/api/client-merge-preview')) return { sizes: {
            '가나상사': { files: 1, history: 7, inbox: 0, archive: 1, uploads: 1, sheet: 0 },
            '다온인쇄': { files: 1, history: 0, inbox: 1, archive: 0, uploads: 0, sheet: 5 } }, pending: {} };
        return window._realApi(path, body, opts); }; null""")
    p.evaluate("setTimeout(() => mergePickDialog('가나상사', '다온인쇄', '고른 2곳 합치기'), 0)")
    pick = p.locator(".veil").last
    expect(pick).to_contain_text("업로드본 1개 · 보관함 1개 · 처리 이력 7건")
    expect(pick).to_contain_text("받은자료 1개 · 전표 검토 5건")
    expect(pick).not_to_contain_text("넣은 파일")
    pick.get_by_role("button", name="취소").click()
    p.evaluate("window.api = window._realApi; null")


def test_walk10_midui_same_ceo_words_and_upload_tags(screen):
    """같은 대표 — 상대가 해지한 곳이면 '한꺼번에 신고'를 권하지 않고, 사업자번호로 알 수 없으면 '대표 이름만 같습니다'.
    업로드본 꼬리표 — 합쳐 온 파일과 예전 이름으로 만든 파일을 가른다."""
    _home(screen)
    p = screen.page
    assert p.evaluate("sameCeoSay({ group: ['가'], group_ended: ['가'], group_ceo: true })") == ""
    assert p.evaluate("sameCeoSay({ group: ['가'], group_ended: [], group_ceo: true })") == "대표 이름만 같습니다 — 같은 사업자인지 확인해 주세요"
    assert "주사업자" in p.evaluate("sameCeoSay({ group: ['가'], group_ended: [], group_ceo: true, group_same_biz: true })")
    assert p.evaluate("upTag({ merged_from: '가나물산', old_name: true })") == "가나물산에서 합쳐 옴"
    # '예전 이름'은 이 수임처의 예전 이름으로 알려진 것만(old_known — 반박 검토 뒤 바꿈: tests/test_walk10_review3_ui.py)
    assert p.evaluate("upTag({ old_name: true, old_known: true, old_prefix: '가나프린팅', client: '가나상사' })") == "예전 이름(가나프린팅)으로 만든 파일 — 지금 이름 가나상사"


def test_walk10_midui_reread_head_and_months_span(screen):
    """새 파일 없이 다시 처리 — 머리 줄은 '받은 파일 N개(수임처 M곳)를 다시 읽었습니다', 빠진 달은 '7~10월'처럼 묶는다."""
    _home(screen)
    p = screen.page
    head = p.evaluate("rereadHead({ files: 9, read_count: 9, read_clients: 9 }, 0)")
    assert head.startswith("받은 파일 9개(수임처 9곳)를 다시 읽었습니다")
    assert p.evaluate("monthsSpan(['2026-07', '2026-08', '2026-09', '2026-10'])") == "7~10월"
