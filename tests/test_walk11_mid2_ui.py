"""전체 시스템 열한 번째 써 보기 — 중간(화면 전환) 화면 시험(2026-12-27).

보드 칸 바닥 · '아래에 N곳 더' 다시 세기 · '올렸음 표시' 뒤 커서 · 진행표 창 넘침 · 상세가 굴러 열림 · 대행사 조회 탭 ·
관리 › 업로드본 › 대조표 돌아갈 길 · 글자 크기와 설정 자리 · 수임처 목록 칸 폭 · 수임처 상세 왼쪽 칸 · 결과 알림.
합성 값만(tools/make_demo.py).
"""
import shutil

from tests.test_screen_ui import _go, _open, _prepare, _settled, browser, expect, screen  # noqa: F401 — 같은 화면 시험 틀(browser · screen)

MORE = ["새길주유", "도담식품", "라온상회", "마루공방", "바다수산", "사랑꽃집", "아름치과", "자연농원"]


def _ten(s):
    """수임처 10곳 — 데모 가나상사 파일을 다른 이름으로 베낀다(합성 값)."""
    src = s.base / "1_받은자료" / "가나상사"
    for nm in MORE:
        shutil.copytree(src, s.base / "1_받은자료" / nm)


BOARD = """(() => { const b = document.querySelector('.view.home .board'); const v = document.getElementById('view');
  const cols = [...b.querySelectorAll('.bcol')].map((c) => { const r = c.getBoundingClientRect(); const tag = c.querySelector(':scope > .bmore');
    const edge = r.bottom - (tag ? tag.offsetHeight : 0);
    const cut = [...c.querySelectorAll('.bcard')].filter((x) => x.style.display !== 'none' && x.getBoundingClientRect().bottom > edge + 2).length;
    return { col: c.dataset.col, bottom: r.bottom, cut, tag: tag ? tag.textContent : '', tagBottom: tag ? tag.getBoundingClientRect().bottom : 0 }; });
  return { inner: innerHeight, viewBottom: v.getBoundingClientRect().bottom, boardBottom: b.getBoundingClientRect().bottom, scroll: v.scrollHeight - v.clientHeight, cols }; })()"""


# ── 홈: 보드 칸 바닥이 화면 밖으로 나간다 ──

def test_walk11_mid2_board_bottom_stays_on_screen_when_a_banner_grows(screen):
    """결과 띠가 보드를 밀거나 '자세히'로 늘어나도 칸 바닥('더' 줄)은 화면 안 — 칸 높이를 다시 잡는다."""
    _ten(screen)
    p = screen.page
    p.set_viewport_size({"width": 1440, "height": 900})
    _open(screen, "home")
    p.evaluate("store.set('kafa-first-shut', true); sameView(viewHome)")
    _settled(screen)
    p.evaluate("banner('info', '가상 처리 결과입니다', ['가나상사 — 4건', '다온인쇄 — 5건', '새길주유 — 4건', '도담식품 — 4건'], [{ label: '검토 계속', run: () => {} }])")
    p.wait_for_timeout(400)
    g = p.evaluate(BOARD)
    assert g["boardBottom"] <= g["viewBottom"] + 1, g
    assert all(c["bottom"] <= g["inner"] + 1 for c in g["cols"]), g
    p.evaluate("for (let i = 0; i < 4; i++) bannerAdd('가상 줄 ' + i)")                   # 띠가 더 커진다
    p.wait_for_timeout(400)
    g = p.evaluate(BOARD)
    assert g["boardBottom"] <= g["viewBottom"] + 1, g
    assert all(c["bottom"] <= g["inner"] + 1 for c in g["cols"]), g
    tagged = [c for c in g["cols"] if c["tag"]]
    assert tagged and all(c["tagBottom"] <= g["inner"] + 1 for c in tagged), g
    assert all("곳 더" in c["tag"] and "있습니다" not in c["tag"] for c in tagged if c["tag"] != "↓ 아래로 굴려 보세요"), g   # '↓ 8곳 더'로 짧게
    assert not screen.errors, screen.errors


def test_walk11_mid2_board_columns_shrink_when_the_first_card_is_long(screen):
    """'먼저 할 것'을 편 채 할 일이 많아도 칸은 남은 자리(최소 260px)만큼만 — 바닥이 1152px까지 내려가지 않는다. 먼저 할 것은 저절로 접지 않는다."""
    _ten(screen)
    p = screen.page
    p.set_viewport_size({"width": 1440, "height": 900})
    _open(screen, "home")
    p.evaluate("store.set('kafa-first-shut', false); sameView(viewHome)")
    _settled(screen)
    assert not p.evaluate("document.querySelector('.todo-card').classList.contains('shut')")
    room = p.evaluate("homeRoom(document.querySelector('.view.home .board'))")
    hs = p.evaluate("[...document.querySelectorAll('.view.home .board .bcol')].map((c) => c.getBoundingClientRect().height)")
    assert all(h <= max(260, room) + 2 for h in hs), (room, hs)
    assert not screen.errors, screen.errors


# ── 홈: 보드 위 내용이 바뀌어도 '아래에 N곳 더'를 다시 센다 ──

def test_walk11_mid2_more_tag_recounts_when_settings_unfold(screen):
    """'먼저 할 것'을 편 채 '설정 N가지 더'를 누르면 칸이 낮아진다 — 잘린 카드가 생긴 칸에는 바로 '더' 줄."""
    p = screen.page
    p.set_viewport_size({"width": 1440, "height": 900})
    _open(screen, "home")
    p.evaluate("store.set('kafa-first-shut', false); sameView(viewHome)")
    _settled(screen)
    more = p.locator(".todo-card button.link", has_text="설정")
    if more.count():
        more.first.click()
    else:                                                                    # 설정 줄이 없으면 '먼저 할 것'에 줄을 더해 보드를 민다
        p.evaluate("document.querySelector('.todo-card').append(...[1,2,3,4,5].map(() => el('p', { text: '가상 줄', style: 'height:40px' })))")
    p.wait_for_timeout(400)
    g = p.evaluate(BOARD)
    assert all(not c["cut"] or c["tag"] for c in g["cols"]), g
    assert not screen.errors, screen.errors


# ── 홈 · 작업 화면: '올렸음 표시' 뒤 커서 ──

def _focus(p):
    return p.evaluate("""(() => { const a = document.activeElement; return { text: (a && a.textContent || '').trim(), banner: !!(a && a.closest('#banner-wrap')),
      card: a && a.closest('.bcard') ? a.closest('.bcard').dataset.client : '' }; })()""")


def test_walk11_mid2_mark_uploaded_puts_cursor_on_undo_and_shows_the_card(screen):
    """[올렸음 표시] 뒤 커서는 띠의 [올림 표시 풀기], 옮겨 간 카드는 화면 안으로 굴려 밝힌다. 되돌린 뒤에는 그 카드 단추에 — 화면 안에서."""
    from kafa.desk import finish
    _prepare(screen)
    finish(screen.base)
    p = screen.page
    p.set_viewport_size({"width": 1440, "height": 900})
    _open(screen, "home")
    p.locator("#vh select.pick-sel").select_option("2026-11")
    _settled(screen)
    card = p.locator(".bcol[data-col=ready] .bcard").first
    who = card.get_attribute("data-client")
    card.get_by_role("button", name="위하고에 올렸음 표시").click()
    p.locator(".veil .btn-pri").click()
    _settled(screen)
    p.wait_for_timeout(400)
    f = _focus(p)
    assert f["banner"] and f["text"] == "올림 표시 풀기", f
    moved = p.locator(f".bcol[data-col=done] .bcard[data-client='{who}']")
    expect(moved).to_be_in_viewport()
    p.keyboard.press("Enter")                                               # [올림 표시 풀기]
    _settled(screen)
    p.wait_for_timeout(400)
    f = _focus(p)
    assert f["card"] == who, f
    expect(p.locator(f".bcard[data-client='{who}'] .btn").first).to_be_in_viewport()
    assert not screen.errors, screen.errors


def test_walk11_mid2_work_screen_mark_puts_cursor_on_undo(screen):
    """작업 화면 ④ [위하고에 올렸음 표시] 뒤 커서는 띠의 [올림 표시 풀기] — 맨 위 ①칸 단추가 아니다."""
    from kafa.desk import finish
    _prepare(screen)
    finish(screen.base)
    p = screen.page
    _open(screen, "home")
    _go(screen, "work", "S.cSel='가나상사'")
    p.get_by_role("button", name="위하고에 올렸음 표시").first.click()
    p.locator(".veil .btn-pri").click()
    _settled(screen)
    p.wait_for_timeout(400)
    f = _focus(p)
    assert f["banner"] and f["text"] == "올림 표시 풀기", f
    assert not screen.errors, screen.errors


# ── 홈: 진행표 창이 넘친다 ──

PROG = """(() => { const box = document.querySelector('.veil .box'); const t = box.querySelector('table.prog-t'); const sc = t.closest('.scroll');
  const td = t.querySelector('tbody td'); const tdF = parseFloat(getComputedStyle(td).fontSize);
  const badge = t.querySelector('tbody .badge'), btn = t.querySelector('tbody .btn');
  const close = [...box.querySelectorAll('button')].find((b) => b.textContent.trim() === '닫기');
  return { inner: [innerWidth, innerHeight], scRight: sc.getBoundingClientRect().right, over: sc.scrollWidth - sc.clientWidth,
    btns: [...t.querySelectorAll('tbody .btn')].map((b) => b.getBoundingClientRect().right), tdF,
    badgeF: badge ? parseFloat(getComputedStyle(badge).fontSize) : tdF, btnF: btn ? parseFloat(getComputedStyle(btn).fontSize) : tdF,
    closeBottom: close.getBoundingClientRect().bottom, boxBottom: box.getBoundingClientRect().bottom }; })()"""


def test_walk11_mid2_progress_table_fits_its_window(screen):
    """진행표 — 표가 창 안에 들어와 줄 끝 단추가 다 보이고, 칩 · 단추 글자는 본문 크기, [닫기]는 창 바닥(1280x720에서도)."""
    _prepare(screen)
    _ten(screen)
    p = screen.page
    for w, h in ((1440, 900), (1280, 720)):
        p.set_viewport_size({"width": w, "height": h})
        _open(screen, "home")
        p.locator(".board-h button", has_text="수임처별로 보기").click()
        expect(p.locator(".veil table.prog-t")).to_have_count(1)
        p.wait_for_timeout(300)
        g = p.evaluate(PROG)
        assert g["over"] <= 1, g
        assert g["btns"] and max(g["btns"]) <= g["scRight"] + 1, g
        assert g["badgeF"] >= g["tdF"] - 0.5 and g["btnF"] >= g["tdF"] - 0.5, g
        assert g["closeBottom"] <= min(g["inner"][1], g["boxBottom"]) + 1, g
        p.locator(".veil button", has_text="닫기").last.click()
    assert not screen.errors, screen.errors


# ── 전표 검토: 건을 새로 누르면 상세가 굴러 있는 채로 열린다 ──

def test_walk11_mid2_review_row_opens_detail_at_the_top(screen):
    """1440x900 다온인쇄 — 목록에서 대행사 건(KCP · 이니시스 · 토스)을 눌러도 상세는 맨 위부터, 계정 칸 · 유형 단추는 [확정] 막대 위."""
    _prepare(screen)
    p = screen.page
    p.set_viewport_size({"width": 1440, "height": 900})
    _open(screen, "home")
    _go(screen, "dapji", "S.client='다온인쇄'; S.one=true; S.chip='all'")
    n = p.locator(".queue button.q").count()
    assert n >= 5
    for i in range(n):
        p.locator(".queue button.q").nth(i).click()
        p.wait_for_timeout(450)
        g = p.evaluate("""(() => { const d = document.querySelector('.detail'), bar = d.querySelector('.d-acts').getBoundingClientRect().top;
          const seg = d.querySelector('.seg'), f = document.getElementById('d-acct').closest('.field');
          return { st: d.scrollTop, seg: seg ? seg.getBoundingClientRect().bottom : 0, field: f.getBoundingClientRect().bottom, bar,
            client: d.innerText.includes('수임처: 다온인쇄'), v: S.rows.find((r) => r.key === S.sel).vendor }; })()""")
        assert g["st"] <= 1, g
        assert g["field"] <= g["bar"] + 1 and g["seg"] <= g["bar"] + 1, g
        assert g["client"], g
    assert not screen.errors, screen.errors


# ── 대행사 조회: 누른 탭과 보이는 내용이 다르다 ──

def test_walk11_mid2_pg_tab_click_beats_a_slow_refresh(screen):
    """2초마다 새로 읽는 일이 늦게 와도 — 그 사이 누른 탭의 내용을 덮지 않는다."""
    _prepare(screen)
    p = screen.page
    _open(screen, "home")
    _go(screen, "pg", "S.pgTab='sheet'")
    p.evaluate("""(() => { window._realApi = api; window.api = async (path, body, opts) => {
        if (path === '/api/pg' && body === undefined) await new Promise((ok) => setTimeout(ok, 700));
        return window._realApi(path, body, opts); }; })()""")
    p.evaluate("setTimeout(() => quietly(viewPg).catch(() => {}), 0)")         # 늦게 오는 새로 읽기(전표 검토 건)
    p.wait_for_timeout(50)
    p.locator("#view .seg button", has_text="파일로 한꺼번에").click()
    p.wait_for_timeout(1300)
    assert p.evaluate("S.pgTab") == "file"
    expect(p.locator("#view .seg button[aria-pressed=true]")).to_have_text("파일로 한꺼번에")
    expect(p.locator("#vh")).not_to_contain_text("카드 내역에 결제대행사 이름만 찍힌 건")
    p.evaluate("(() => { window.api = window._realApi; })()")
    assert not screen.errors, screen.errors


# ── 업로드본: 관리 › 업로드본 › 대조표에서 돌아갈 길 ──

def test_walk11_mid2_compare_from_manage_uploads_has_the_way_back(screen):
    """관리 › 업로드본에서 [대조표] — 위치 줄 '관리 › 업로드본 › 가나상사 대조표', 막대는 '관리'. '업로드본'을 누르면 관리 › 업로드본."""
    from kafa.desk import finish
    _prepare(screen)
    finish(screen.base)
    p = screen.page
    _open(screen, "home")
    _go(screen, "uploads", "S.viaManageNext = true")
    expect(p.locator("#vh .crumb")).to_contain_text("관리")
    p.locator("#view button", has_text="대조표").first.click()
    _settled(screen)
    assert p.evaluate("S.route") == "compare"
    crumb = p.locator("#vh .crumb")
    expect(crumb).to_contain_text("관리")
    expect(crumb).to_contain_text("업로드본")
    expect(crumb).to_contain_text("대조표")
    assert p.evaluate("document.querySelector('#nav button[data-rail=m]').getAttribute('aria-current')") == "page"
    assert p.evaluate("document.querySelector('#nav .brand').getAttribute('aria-current')") is None
    crumb.get_by_role("button", name="업로드본").click()
    _settled(screen)
    assert p.evaluate("S.route") == "uploads" and p.evaluate("S.viaManage")
    expect(p.locator("#vh .crumb")).to_contain_text("관리")
    assert not screen.errors, screen.errors


# ── 설정: 글자 크기를 바꾸면 맨 위로 돌아간다 ──

TOPCARD = """(() => { const v = document.getElementById('view'); const bar = document.querySelector('.set-jumps');
  const y = Math.max(v.getBoundingClientRect().top, bar ? bar.getBoundingClientRect().bottom : 0) + 60;
  const e = document.elementFromPoint(v.getBoundingClientRect().left + v.clientWidth / 2, y);
  const sec = e && e.closest('section[id], section.card');
  return { sec: sec ? (sec.id || (sec.querySelector('h2, h3') || {}).textContent) : '', st: v.scrollTop }; })()"""


def test_walk11_mid2_font_size_keeps_the_settings_place(screen):
    """설정 › 기본 계정과목 › [부채]에서 막대 [글자 크기] › [보통] · 설정 안 글자 크기 단추 — 보던 계정표 자리 그대로."""
    p = screen.page
    p.set_viewport_size({"width": 1440, "height": 900})
    _open(screen, "settings")
    p.wait_for_timeout(500)
    p.locator(".set-jumps button", has_text="기본 계정과목").click()
    p.wait_for_timeout(1000)
    p.locator("#set-accts button", has_text="부채").first.click()
    p.wait_for_timeout(1200)
    before = p.evaluate(TOPCARD)
    assert before["sec"] == "set-accts", before
    p.locator("#nav button[data-rail=f]").click()
    p.locator(".rail-pop button", has_text="보통").click()
    p.wait_for_timeout(900)
    after = p.evaluate(TOPCARD)
    assert after["sec"] == "set-accts", (before, after)
    seg = p.locator("#view .seg[aria-label='글자 크기'] button", has_text="아주 크게")
    if seg.count():
        p.evaluate("document.querySelector('#set-accts').scrollIntoView(); document.getElementById('view').scrollTop += 400")
        p.wait_for_timeout(300)
        b2 = p.evaluate(TOPCARD)
        seg.first.dispatch_event("click")
        p.wait_for_timeout(900)
        a2 = p.evaluate(TOPCARD)
        assert a2["sec"] == b2["sec"] == "set-accts", (b2, a2)
    p.evaluate("setFontLevel(1)")
    assert not screen.errors, screen.errors


# ── 수임처 관리: 목록 칸 폭이 들썩인다 ──

LIST = """(() => { const t = document.querySelector('#view .card.list table'); const sc = t.closest('.scroll');
  return { ths: [...t.querySelectorAll('thead th')].map((th) => Math.round(th.getBoundingClientRect().width)),
    right: sc.getBoundingClientRect().right, over: sc.scrollWidth - sc.clientWidth,
    btns: [...t.querySelectorAll('tbody .btn')].map((b) => b.getBoundingClientRect().right),
    rowH: [...t.querySelectorAll('tbody tr')].map((r) => r.getBoundingClientRect().height),
    emp: [...t.querySelectorAll('tbody tr')].map((r) => (r.children[4] || {}).innerText || ''),
    vhTops: [...new Set([...document.querySelectorAll('#vh .btn')].map((b) => Math.round(b.getBoundingClientRect().top)))] }; })()"""


def test_walk11_mid2_client_list_columns_stay_put(screen):
    """1280 — 칸 폭은 고정: 찾는 곳이 없어도 머리 칸이 그대로, 직원 '모름'은 짧게(풍선에 자세히), 단추는 표 안, 되돌리기는 위 단추 줄에 끼지 않는다."""
    from kafa.screen import actions as a
    a.client_info_save(screen.ctx, "다온인쇄", None, {"engaged": "해지", "terminated_on": "2026-10-31"})   # 해지 꼬리표가 붙은 줄
    p = screen.page
    p.set_viewport_size({"width": 1280, "height": 800})
    _open(screen, "clients")
    p.evaluate("""(() => { window._realApi = api; window.api = async (path, body, opts) => { const r = await window._realApi(path, body, opts);
        if (path === '/api/clients' && body === undefined) r.undo = { kind: '조사표', at: '2026-12-27 10:00' }; return r; }; })()""")
    _go(screen, "clients")
    g = p.evaluate(LIST)
    assert g["over"] <= 1 and max(g["btns"]) <= g["right"] + 1, g
    assert all(len(x.split("\n")[0]) <= 12 for x in g["emp"]), g             # '모름(있음으로)'
    assert max(g["rowH"]) < 100, g
    assert len(g["vhTops"]) == 1, g                                          # 위 단추는 한 줄
    expect(p.locator("#view .toolbar")).to_contain_text("가져오기 되돌리기")
    p.locator("#view input[type=search]").fill("없는이름")
    p.wait_for_timeout(200)
    g2 = p.evaluate(LIST)
    assert all(abs(a - b) <= 1 for a, b in zip(g["ths"], g2["ths"])), (g["ths"], g2["ths"])
    p.evaluate("(() => { window.api = window._realApi; })()")
    assert not screen.errors, screen.errors


# ── 수임처 관리: 상세 왼쪽 칸이 되감기고 결과 띠가 내용을 민다 ──

def test_walk11_mid2_client_detail_keeps_left_scroll_and_short_results_float(screen):
    """1280x720 상세 — 다시 그려도 왼쪽 칸 굴림은 그대로. 짧은 결과는 아래 가운데 떠 있는 알림(창 안을 밀지 않음), 해지 안내는 머리 한 줄 꼬리표."""
    from kafa.screen import actions as a
    a.client_info_save(screen.ctx, "가나상사", None, {"engaged": "해지", "terminated_on": "2026-10-31"})
    p = screen.page
    p.set_viewport_size({"width": 1280, "height": 720})
    _open(screen, "clients")
    _go(screen, "client", "S.cSel='가나상사'")
    expect(p.locator(".cl-veil h2")).to_have_text("가나상사")
    head = p.locator(".cl-veil .cl-head")
    expect(head.locator(".final-tag")).to_have_count(1)
    assert head.locator(".final-tag").evaluate("(e) => e.getBoundingClientRect().height") < 40
    assert head.locator(".warnbox").count() == 0
    p.evaluate("(() => { const t = document.querySelector('.cl-veil .cl-top'); t.scrollTop = t.scrollHeight; })()")
    top0 = p.evaluate("document.querySelector('.cl-veil .cl-top').scrollTop")
    body0 = p.evaluate("document.querySelector('.cl-veil .cl-body').getBoundingClientRect().top")
    p.evaluate("viewClient()")
    p.wait_for_timeout(500)
    assert abs(p.evaluate("document.querySelector('.cl-veil .cl-top').scrollTop") - top0) <= 2
    p.evaluate("banner('info', '가상 계정을 넣었습니다')")
    p.wait_for_timeout(200)
    assert p.locator(".cl-veil .veil-msg").count() == 0
    assert abs(p.evaluate("document.querySelector('.cl-veil .cl-body').getBoundingClientRect().top") - body0) <= 1
    note = p.locator("#float-note")
    expect(note).to_contain_text("가상 계정을 넣었습니다")
    r = note.bounding_box()
    assert r["y"] + r["height"] >= 720 * 0.8, r                              # 아래쪽(가운데 y≈570 아님)
    assert not screen.errors, screen.errors
