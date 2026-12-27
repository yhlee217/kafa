"""전체 시스템 열 번째 써 보기 — 낮음(화면 전환 · 기능 · 숫자) 화면 시험(2026-12-27). 합성 값만(tools/make_demo.py)."""
from tests.test_screen_ui import _go, _open, _prepare, _review, _settled, browser, expect, screen  # noqa: F401 — 같은 화면 시험 틀(browser · screen)


def _home(s):
    _open(s, "home")


def _focus(p):
    return p.evaluate("""(() => { const a = document.activeElement; return a ? { tag: a.tagName, text: (a.textContent || '').trim(),
        cls: a.className || '', ph: a.getAttribute('placeholder') || '', label: a.getAttribute('aria-label') || '',
        inAi: !!a.closest('#set-ai'), pressed: a.getAttribute('aria-pressed') } : null; })()""")


# ── 화면 전환 1: 커서 갈 곳 ──

def test_walk10_low_work_screen_lands_on_the_big_button(screen):
    """작업 화면으로 옮기면 커서가 그 화면의 큰 단추에 — 아무 데도 없었다."""
    _home(screen)
    p = screen.page
    p.evaluate("document.activeElement && document.activeElement.blur(); openWork('가나상사')")
    _settled(screen)
    p.wait_for_timeout(300)
    f = _focus(p)
    assert f and f["tag"] == "BUTTON" and "btn-pri" in f["cls"], f


def test_walk10_low_settings_ai_jump_lands_in_the_ai_card(screen):
    """[AI 설정]으로 오면 AI 칸 안의 첫 칸에 커서 — AI 칸도 흰 카드."""
    _home(screen)
    p = screen.page
    p.evaluate("document.activeElement && document.activeElement.blur()")
    _go(screen, "settings", "S.toAI=true")
    p.wait_for_timeout(300)
    assert _focus(p)["inAi"], _focus(p)
    assert p.evaluate("document.getElementById('set-ai').classList.contains('set-card')")


def test_walk10_low_font_pop_focuses_the_chosen_size(screen):
    """글자 크기 작은 창은 지금 고른 단추에 커서."""
    _home(screen)
    p = screen.page
    p.evaluate("setFontLevel(1); renderNav()")
    p.locator('.rail-b[data-rail="f"]').click()
    f = _focus(p)
    assert f["pressed"] == "true" and f["text"] == "크게", f
    p.keyboard.press("Escape")
    p.evaluate("setFontLevel(0); renderNav()")


def test_walk10_low_schedule_empty_title_focuses_the_title(screen):
    """일정 이름을 비운 채 [넣기] — 오류와 함께 커서가 이름 칸에."""
    _home(screen)
    p = screen.page
    p.evaluate("scheduleDialog(() => {})")
    v = p.locator(".veil").last
    v.get_by_role("button", name="넣기").click()
    expect(v).to_contain_text("일정 이름을 적어 주세요")
    assert _focus(p)["ph"].startswith("예: 가나상사"), _focus(p)


def test_walk10_low_removing_a_run_keeps_the_cursor_in_the_list(screen):
    """비서 칸에서 일정 ✕ → [지우기] 뒤 커서는 다음 줄 ✕ 또는 [직접 넣기]."""
    from datetime import date, timedelta
    from kafa.screen import assistant_actions as AA
    d1 = (date.today() + timedelta(days=1)).isoformat()
    AA.add_event(screen.ctx, {"date": d1, "time": "10:00", "title": "가상 미팅 하나", "client": ""})
    AA.add_event(screen.ctx, {"date": d1, "time": "11:00", "title": "가상 미팅 둘", "client": ""})
    p = screen.page
    p.set_viewport_size({"width": 1600, "height": 900})
    _home(screen)
    p.evaluate("store.set('kafa-asst-shut', false); store.set('kafa-asst-list-shut', false)")
    _home(screen)
    x = p.locator("aside.asst .asst-it .x").first
    x.click()
    p.locator(".veil").last.get_by_role("button", name="지우기").click()
    p.wait_for_timeout(600)
    f = _focus(p)
    assert f and (f["text"] == "✕" or f["text"] == "직접 넣기"), f


# ── 화면 전환 2 · 3 · 4: 전표 검토 ──

def test_walk10_low_empty_account_field_does_not_open_the_list_on_click(screen):
    """빈 계정 칸은 눌러도 목록이 펼쳐지지 않는다 — 글자를 쓰면 펼친다."""
    _prepare(screen)
    _home(screen)
    _go(screen, "dapji", "S.client='가나상사'; S.one=true; S.chip=''")
    p = screen.page
    acct = p.locator("#d-acct")
    acct.fill("")
    acct.click()
    p.wait_for_timeout(200)
    acct.click()
    p.wait_for_timeout(200)
    assert p.evaluate("!document.getElementById('acpop') || document.getElementById('acpop').hidden")
    acct.fill("소모")
    expect(p.locator("#acpop")).to_be_visible()
    size = p.evaluate("parseFloat(getComputedStyle(document.getElementById('acpop')).fontSize)")
    assert size >= 15, size                                  # 본문 크기


def test_walk10_low_enter_before_the_list_finds_the_account(screen):
    """목록이 그려지기 전 Enter — 그 자리에서 후보를 찾아 하나면 넣고, 여럿이면 목록을 연다(거절하지 않는다)."""
    _prepare(screen)
    _home(screen)
    _go(screen, "dapji", "S.client='가나상사'; S.one=true; S.chip=''")
    p = screen.page
    one = p.evaluate("""(() => { const all = acctEntries(S.client); for (const a of all) { const w = unprefixed(a.name).slice(0, 2);
        if (w.length === 2 && acctMatches(S.client, w).length === 1 && !acctMatches(S.client, w).some((x) => bare(x.name) === w)) return [w, a.name]; } return null; })()""")
    assert one, "한 후보만 맞는 두 글자가 없습니다"
    p.evaluate(f"(() => {{ const i = document.getElementById('d-acct'); i.focus(); i.value = {one[0]!r}; }})()")   # 목록 없이 글만(빠르게 친 것처럼)
    p.keyboard.press("Enter")
    p.wait_for_timeout(300)
    assert p.locator("#d-acct").input_value() == one[1]
    assert "저장하지 않았습니다" not in p.locator("#banner-wrap").inner_text()


def test_walk10_low_table_hides_empty_item_column(screen):
    """표로 보기 — 품명이 모두 비었으면 품명 칸을 숨긴다."""
    _prepare(screen)
    _review(screen, "가나상사")
    p = screen.page
    p.evaluate("for (const r of S.rows) r['품명'] = ''; renderDapji()")
    expect(p.locator("#view section.grid.no-item")).to_have_count(1)
    assert not p.locator("#view th.col-item").first.is_visible()


def test_walk10_low_detail_bar_does_not_cover_type_buttons_on_short_screen(screen):
    """1280x720 한 건씩 보기 — 아래 [확정] 막대가 유형 단추를 덮지 않는다."""
    _prepare(screen)
    p = screen.page
    p.set_viewport_size({"width": 1280, "height": 720})
    _home(screen)
    _go(screen, "dapji", "S.client='가나상사'; S.one=true; S.chip=''")
    got = p.evaluate("""(() => { const seg = document.querySelector('.detail .seg'); const bar = document.querySelector('.detail .d-acts');
        if (!seg || !bar) return null; const d = document.querySelector('.detail'); d.scrollTop = 0;
        return [seg.getBoundingClientRect().bottom, bar.getBoundingClientRect().top]; })()""")
    assert got and got[0] <= got[1] + 1, got


# ── 화면 전환 5 · 9 · 10: 수임처 ──

def test_walk10_low_home_new_client_stays_on_home(screen):
    """홈의 [새 수임처]는 홈 위에 창만 — 빈 이름은 화면에서 바로 막는다."""
    _home(screen)
    p = screen.page
    p.evaluate("clientsDo('new')")
    v = p.locator(".veil").last
    expect(v).to_contain_text("새 수임처")
    assert p.evaluate("S.route") == "home"
    calls = p.evaluate("""(() => { window._n = 0; window._realApi = api; window.api = async (path, body, opts) => { window._n++; return window._realApi(path, body, opts); }; return 0; })()""")
    v.get_by_role("button", name="추가").click()
    expect(v).to_contain_text("수임처 이름을 적어 주세요")
    assert p.evaluate("window._n") == calls
    assert _focus(p)["label"] == "수임처 이름"


def test_walk10_low_client_find_none_offers_new_client(screen):
    """찾는 곳이 없으면 [새 수임처로 넣기] — Enter 로 그 단추, 누르면 찾던 이름이 찬 창."""
    _open(screen, "clients")
    p = screen.page
    q = p.locator('#view input[type="search"]').first
    q.fill("없는곳가상")
    p.wait_for_timeout(200)
    q.press("Enter")
    btn = p.locator("#view .new-from-find")
    expect(btn).to_be_focused()
    btn.click()
    v = p.locator(".veil").last
    expect(v.get_by_label("수임처 이름")).to_have_value("없는곳가상")


def test_walk10_low_client_list_header_and_bizno_check(screen):
    """목록 — '기초정보 · 계정' 칸 이름, 검증이 틀린 사업자번호에 노란 '확인'."""
    from kafa import client_info
    client_info.save("가나상사", {"bizno": "123-45-67890"})
    _open(screen, "clients")
    p = screen.page
    expect(p.locator("#view thead")).to_contain_text("기초정보 · 계정")
    row = p.locator("#view tbody tr", has_text="가나상사").first
    expect(row.locator(".biz-check")).to_have_text("확인")


# ── 화면 전환 7 · 8: 들어온 길 · 바로잡을 건 창 ──

def test_walk10_low_crumbs_show_the_way_back_to_review(screen):
    """전표 검토에서 연 대행사 조회 — '가나상사 › 전표 검토 › 대행사 조회', 누르면 그 전표 검토로."""
    _prepare(screen)
    _review(screen, "가나상사")
    p = screen.page
    _go(screen, "pg")
    crumb = p.locator("nav.crumb")
    expect(crumb).to_contain_text("가나상사")
    expect(crumb).to_contain_text("전표 검토")
    expect(crumb).to_contain_text("대행사 조회")
    crumb.get_by_role("button", name="전표 검토").click()
    _settled(screen)
    assert p.evaluate("[S.route, S.client]") == ["dapji", "가나상사"]


def test_walk10_low_fix_list_reuses_one_window(screen):
    """[바로잡을 건]을 두 번 눌러도 창은 하나 — 열었다고 알린다."""
    _home(screen)
    p = screen.page
    p.evaluate("""window._realApi = api; window.api = async (path, body, opts) => {
        if (String(path).startsWith('/api/fix-list')) return { client: '가나상사', period: '2026-11', counts: {}, has_snapshot: false, items: [] };
        return window._realApi(path, body, opts); }; null""")
    before = len(p.context.pages)
    p.evaluate("openFixList('가나상사', '2026-11')")
    expect(p.locator("#float-note")).to_contain_text("바로잡을 건을 새 창으로 열었습니다")
    p.evaluate("openFixList('가나상사', '2026-11')")
    p.wait_for_timeout(300)
    assert len(p.context.pages) == before + 1
    expect(p.locator("#float-note")).to_contain_text("앞으로 가져왔습니다")
    for x in p.context.pages[before:]:
        x.close()


# ── 화면 전환 11 · 13 · 14: 설정 · 진행표 ──

def test_walk10_low_update_result_does_not_push_the_page(screen):
    """[업데이트 확인] 결과 자리는 두 줄 높이로 미리 — 설명은 늘 같은 글, 버전은 해까지."""
    _open(screen, "settings")
    p = screen.page
    out = p.locator(".upd-out")
    h = out.evaluate("(x) => x.offsetHeight")
    line = out.evaluate("(x) => parseFloat(getComputedStyle(x).lineHeight) || parseFloat(getComputedStyle(x).fontSize) * 1.45")
    assert h >= line * 1.9, (h, line)
    expect(p.locator("#set-ver-card")).to_contain_text("보통은 kafa를 켤 때나 쉬는 동안 새 버전을 저절로 받습니다.")


def test_walk10_low_settings_columns_are_balanced(screen):
    """설정 두 칸 — 남는 높이가 옮길 수 있는 가장 작은 카드보다 크지 않다(아주 크게에서도)."""
    p = screen.page
    _open(screen, "settings")
    p.evaluate("setFontLevel(2)")
    _go(screen, "settings")
    got = p.evaluate("""(() => { const cols = [...document.querySelectorAll('#view .cl-grid > .cl-col')];
        if (cols.length !== 2 || cols[0].offsetTop !== cols[1].offsetTop) return null;
        const [a, b] = cols.map((c) => c.offsetHeight); const long = a >= b ? cols[0] : cols[1];
        const movable = [...long.children].slice(1).map((x) => x.offsetHeight + 16);
        return { diff: Math.abs(a - b), min: movable.length ? Math.min(...movable) : 0 }; })()""")
    p.evaluate("setFontLevel(0)")
    if got:
        assert got["min"] == 0 or got["diff"] <= 2 * got["min"] + 4, got


def test_walk10_low_progress_table_text_is_body_size(screen):
    """진행표 글자는 본문 크기 — 꼬리표는 '업로드본을 만든 뒤 체크'."""
    _home(screen)
    p = screen.page
    p.evaluate("progressDialog()")
    v = p.locator(".veil").last
    expect(v.locator("table.prog-t")).to_be_visible()
    size = v.locator("table.prog-t td").first.evaluate("(x) => parseFloat(getComputedStyle(x).fontSize)")
    assert size >= 15, size
    assert "업로드본 뒤" not in v.inner_text()


# ── 기능 · 숫자 ──

def test_walk10_low_one_lookup_fills_known_approval(screen):
    """한 건 조회 — 승인번호가 필요한 곳은 전표 검토에 적어 둔 같은 결제일 · 금액의 번호를 채우고, 없으면 알린다."""
    _home(screen)
    p = screen.page
    site = p.evaluate("api('/api/pg-sites').then((x) => (x.sites.find((s) => s.approval) || {}).name || '')")
    assert site
    p.evaluate("""window._realApi = api; window.api = async (path, body, opts) => {
        if (String(path) === '/api/pg-one') { const r = await window._realApi(path, body, opts); return { ...r, approvals: [{ date: '2026-11-02', amount: 90000, no: '30012345' }] }; }
        return window._realApi(path, body, opts); }; null""")
    p.evaluate(f"S.pgOne = {{ site: {site!r}, date: '2026-11-03', amount: '90,000', approval: '' }}; S.pgTab = 'one'")
    _go(screen, "pg")
    expect(p.locator(".appr-note")).to_contain_text("승인번호가 있어야 찾을 수 있습니다")
    p.get_by_label("결제일").fill("2026-11-02")
    expect(p.get_by_label("승인번호")).to_have_value("30012345")
    expect(p.locator(".appr-note")).to_contain_text("채웠습니다")


def test_walk10_low_office_name_can_be_cleared_when_the_screen_forgot_it(screen):
    """저장된 사무실 이름이 있는데 화면이 모르면(다른 창에서 저장) — 비우고 저장하면 지울지 묻는다."""
    _open(screen, "settings")
    p = screen.page
    p.evaluate("api('/api/office', { name: '가상 세무회계' })")
    p.evaluate("S.office = ''; setTimeout(() => officeSave('', 'float'), 0)")
    v = p.locator(".veil").last
    expect(v).to_contain_text("사무실 이름을 지울까요?")
    v.get_by_role("button", name="취소").click()
    p.evaluate("api('/api/office', { name: '' })")
