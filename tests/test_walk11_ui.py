"""전체 시스템 열한 번째 써 보기 — 높음(화면 · 기능 · 숫자): [확정] 막대가 상세 칸을 덮음 · 띠 걷힘(누른 단추 · 빈 자리) 화면 시험(2026-12-27).
합성 값만(tools/make_demo.py)."""
from tests.test_screen_ui import _go, _open, _prepare, _settled, browser, expect, screen  # noqa: F401 — 같은 화면 시험 틀(browser · screen)

# 상세 칸 · 계정 칸 · 유형 단추 · [확정] 막대의 화면 위치
GEOM = """(() => { const d = document.querySelector('.detail'); const bar = d && d.querySelector('.d-acts');
  const a = document.getElementById('d-acct'); const seg = d && d.querySelector('.seg');
  const r = (x) => x ? [x.getBoundingClientRect().top, x.getBoundingClientRect().bottom] : null;
  return { act: document.activeElement ? document.activeElement.id : '', acct: r(a), field: r(a && a.closest('.field')), seg: r(seg), bar: r(bar), det: r(d) }; })()"""


def _above_bar(g, what):
    return g[what] and g[what][1] <= g["bar"][0] + 1 and g[what][0] >= g["det"][0] - 1


# ── [높음] 아래에 붙은 [확정] 막대가 상세 칸을 덮는다 ──

def test_walk11_ui_high_kcp_from_pg_typing_shows_the_account_field(screen):
    """1280x720 대행사 조회 › [전표 검토에서 보기]로 KCP 건을 열고 83 — 친 글자가 보이는 계정 칸(막대 위)에 들어간다."""
    _prepare(screen)
    p = screen.page
    p.set_viewport_size({"width": 1280, "height": 720})
    _open(screen, "home")
    _go(screen, "dapji", "S.client='다온인쇄'; S.one=true; S.chip='all'")
    k = p.evaluate("(S.rows.find((r) => r.client === '다온인쇄' && /케이씨피/.test(r.vendor)) || {}).key")
    assert k
    _go(screen, "pg")
    p.evaluate(f"openReview('다온인쇄').then(() => jumpTo({k!r}, 'pg'))")
    _settled(screen)
    p.wait_for_timeout(600)
    g = p.evaluate(GEOM)
    assert g["act"] == "d-acct", g
    assert _above_bar(g, "acct"), g                                         # 커서가 있는 칸이 처음부터 보인다
    p.keyboard.type("83")
    p.wait_for_timeout(400)
    g = p.evaluate(GEOM)
    assert _above_bar(g, "acct"), g                                         # 치는 동안에도
    assert p.locator("#d-acct").input_value() == "83"


def test_walk11_ui_high_type_buttons_above_the_bar_right_after_processing(screen):
    """1440x900 처리 직후 첫 건(새벽정육점) — 계정 칸과 유형 단추(카과 · 일반 · 카면)가 [확정] 막대 위에."""
    p = screen.page
    p.set_viewport_size({"width": 1440, "height": 900})
    _open(screen, "home")
    p.evaluate("S.cSel='가나상사'")
    _go(screen, "work")
    p.get_by_role("button", name="처리하기").first.click()
    p.wait_for_function("() => S.route === 'dapji' && !!document.getElementById('d-acct')", timeout=20000)
    _settled(screen)
    p.wait_for_timeout(500)
    g = p.evaluate(GEOM)
    assert g["act"] == "d-acct", g
    assert _above_bar(g, "field"), g
    assert _above_bar(g, "seg"), g


def test_walk11_ui_high_detail_reserves_the_bar_height_for_scrolling(screen):
    """상세 칸은 [확정] 막대 높이만큼 아래 여백을 둔다(scroll-padding) — 칸으로 굴릴 때 막대 뒤를 '보이는 곳'으로 치지 않게."""
    _prepare(screen)
    p = screen.page
    p.set_viewport_size({"width": 1280, "height": 720})
    _open(screen, "home")
    _go(screen, "dapji", "S.client='다온인쇄'; S.one=true; S.chip='all'")
    p.wait_for_timeout(300)
    got = p.evaluate("""(() => { const d = document.querySelector('.detail'), bar = d.querySelector('.d-acts');
        return [parseFloat(getComputedStyle(d).scrollPaddingBottom) || 0, bar.offsetHeight]; })()""")
    assert got[0] >= got[1], got


# ── [중간] 알림 띠가 걷히면서 화면이 뛰고 누른 단추가 반응하지 않는다 ──

def _probe_button(p):
    """#view 맨 위에 시험 단추 — 누른 횟수를 센다."""
    return p.evaluate("""(() => { window._hit = 0; const b = document.createElement('button'); b.type = 'button'; b.id = 'probe-btn';
        b.className = 'btn btn-sec'; b.textContent = '시험 단추'; b.onclick = () => { window._hit++; };
        document.getElementById('view').prepend(b); const r = b.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; })()""")


def test_walk11_ui_high_press_after_old_banner_lands_on_the_button(screen):
    """띠가 뜬 지 4초가 지나 아래 단추를 누르면 — 누른 단추가 듣고, 띠는 누른 뒤에 걷힌다."""
    _open(screen, "intake")
    p = screen.page
    p.evaluate("banner('info', '가상 결과를 넣었습니다', ['한 줄 더']); S.bannerNow._at = Date.now() - 5000")
    x, y = _probe_button(p)
    p.mouse.move(x, y)
    p.mouse.down()
    p.wait_for_timeout(120)                                                 # 누르는 동안 단추가 포인터 밑에서 빠져나가지 않는다
    assert p.evaluate("document.elementFromPoint(%f, %f) && document.elementFromPoint(%f, %f).id" % (x, y, x, y)) == "probe-btn"
    p.mouse.up()
    p.wait_for_timeout(200)
    assert p.evaluate("window._hit") == 1
    expect(p.locator("#banner-wrap .banner")).to_have_count(0)            # 지난 안내 띠는 그 뒤에 걷는다(열 번째 규칙 그대로)


def test_walk11_ui_high_question_banner_survives_an_unrelated_click(screen):
    """단추가 있는 질문 띠('개인카드로 넣을까요?')는 다른 곳을 눌러도 답 없이 사라지지 않는다."""
    _open(screen, "intake")
    p = screen.page
    p.evaluate("""banner('info', "'가상.csv' 파일은 대표자 개인카드 이용내역 같습니다 — 개인카드로 넣을까요?", [],
        [{ label: '개인카드로 넣기', run: () => {} }]); S.bannerNow._at = Date.now() - 5000""")
    x, y = _probe_button(p)
    p.mouse.click(x, y)
    p.wait_for_timeout(300)
    assert p.evaluate("window._hit") == 1
    expect(p.locator("#banner-wrap .banner")).to_contain_text("개인카드로 넣을까요?")


def test_walk11_ui_high_auto_dismiss_waits_while_the_pointer_moves(screen):
    """저절로 걷히는 짧은 띠 — 마우스가 화면 안에서 움직이는 동안 · 단추 위에 있는 동안은 걷지 않고, 멈추면 걷는다."""
    _open(screen, "intake")
    p = screen.page
    p.evaluate("S.quietMs = 400; banner('info', '가상 저장을 마쳤습니다')")
    x, y = _probe_button(p)
    for i in range(8):                                                      # 1.2초 동안 단추 쪽으로 움직인다
        p.mouse.move(x + 40 - i * 5, y + 60 - i * 7)
        p.wait_for_timeout(150)
    p.mouse.move(x, y)                                                      # 단추 위에 멈춤
    p.wait_for_timeout(1500)
    expect(p.locator("#banner-wrap .banner")).to_have_count(1)
    p.mouse.click(x, y)
    p.wait_for_timeout(100)
    assert p.evaluate("window._hit") == 1
    h1 = p.locator("#vh h1").bounding_box()                                 # 단추가 아닌 제목 위로 옮기고 멈춘다
    p.mouse.move(h1["x"] + 5, h1["y"] + 5)
    expect(p.locator("#banner-wrap .banner")).to_have_count(0, timeout=6000)


# ── [중간] 띠가 사라진 자리가 빈칸으로 남는다 ──

def _wrap_h(p):
    return p.evaluate("document.getElementById('banner-wrap').getBoundingClientRect().height")


def test_walk11_ui_high_closed_banner_leaves_no_space_in_review(screen):
    """전표 검토(한 건씩) — 처리 결과 띠를 ✕로 닫으면 자리가 0으로 줄고 커서는 계정 칸에."""
    _prepare(screen)
    p = screen.page
    p.set_viewport_size({"width": 1440, "height": 900})
    _open(screen, "home")
    _go(screen, "dapji", "S.client='가나상사'; S.one=true; S.chip=''")
    p.evaluate("banner('info', '가나상사 — 새 파일 1개를 처리했습니다.', ['한 줄', '두 줄', '세 줄'], [{ label: 'AI 설정', run: () => {} }])")
    assert _wrap_h(p) > 60
    p.locator("#banner-wrap .banner-x").click()
    p.wait_for_timeout(500)
    assert _wrap_h(p) == 0
    assert p.evaluate("document.activeElement && document.activeElement.id") == "d-acct"


def test_walk11_ui_high_table_view_at_1280_has_no_leftover_gap(screen):
    """1280 표로 보기 — 띠가 걷히면(확정 · 다른 띠로 바뀜 없이) 위에 빈 자리가 남지 않는다."""
    _prepare(screen)
    p = screen.page
    p.set_viewport_size({"width": 1280, "height": 720})
    _open(screen, "home")
    _go(screen, "dapji", "S.client='가나상사'; S.one=false; S.chip=''")
    p.evaluate("banner('info', '가나상사 — 새 파일 1개를 처리했습니다.', ['한 줄', '두 줄'])")
    p.evaluate("banner()")
    p.wait_for_timeout(500)
    assert _wrap_h(p) == 0
    p.evaluate("banner('bad', '가상 오류 하나', ['자세한 줄 하나', '둘'])")
    p.evaluate("banner('info', '짧은 띠 하나', [], [{ label: '열기', run: () => {} }])")   # 짧은 띠로 바뀌면 그 띠 높이만큼만
    p.wait_for_timeout(500)
    got = p.evaluate("[document.getElementById('banner-wrap').getBoundingClientRect().height, document.querySelector('#banner-wrap .banner').getBoundingClientRect().bottom - document.getElementById('banner-wrap').getBoundingClientRect().top]")
    assert got[0] <= got[1] + 1, got


# ── [높음] 기능 · 숫자: 해지한 곳 합치기 · 해지 일자 ──
def _focus_text(p):
    return p.evaluate("(document.activeElement && document.activeElement.textContent || '').trim()")


def test_walk11_high_merge_into_ended_client_warns_and_defaults_to_the_active_one(screen):
    """해지한 곳을 남기려 하면 빨간 알림 · 기본 단추는 수임 중인 쪽 남기기 — 누르면 방향을 바꿔 묻는다."""
    from kafa.screen import actions as a
    a.client_info_save(screen.ctx, "가나상사", None, {"engaged": "해지", "terminated_on": "2026-10-31"})
    _open(screen, "clients")
    p = screen.page
    p.evaluate("setTimeout(() => mergeClientsDialog('다온인쇄', '가나상사', true), 0)")
    ask = p.locator(".veil").last
    expect(ask.locator("h2")).to_have_text("해지한 곳을 남기려고 합니다")
    warn = ask.locator(".ended-warn")
    expect(warn).to_contain_text("'가나상사'는 해지한 곳입니다.")
    expect(warn).to_contain_text("수임 중인 '다온인쇄'를 남기세요.")
    assert p.evaluate("getComputedStyle(document.querySelector('.veil:last-of-type .ended-warn')).color") == "rgb(165, 40, 28)"
    assert _focus_text(p) == "'다온인쇄' 남기기"
    ask.get_by_role("button", name="'다온인쇄' 남기기").click()
    sure = p.locator(".veil").last
    expect(sure.locator("h2")).to_contain_text("수임처 합치기 — 가나상사를 다온인쇄로")
    expect(sure.locator(".ended-warn")).to_have_count(0)
    sure.get_by_role("button", name="취소").click()
    assert not screen.errors, screen.errors


def test_walk11_high_merge_pick_puts_the_active_side_first(screen):
    """어느 이름을 남길까요 — 한쪽만 해지면 수임 중인 쪽이 기본(앞) 단추, 해지한 쪽은 '(해지)'."""
    from kafa.screen import actions as a
    a.client_info_save(screen.ctx, "다온인쇄", None, {"engaged": "해지"})
    _open(screen, "clients")
    p = screen.page
    p.evaluate("setTimeout(() => mergePickDialog('가나상사', '다온인쇄', '합치기'), 0)")
    v = p.locator(".veil").last
    if v.locator("h2").inner_text() in ("서로 다른 곳 같습니다", "같은 사업자인지 확인해 주세요"):   # 사업자번호가 비었으면 뒤 제목(열한 번째 써 보기 중간)
        v.get_by_role("button", name="같은 사업자 — 계속").click()
        v = p.locator(".veil").last
    expect(v).to_contain_text("어느 이름을 남길까요?")
    expect(v.locator(".row .btn-pri")).to_have_text("'가나상사' 남기기")
    expect(v).to_contain_text("다온인쇄(해지) — ")
    v.get_by_role("button", name="취소").click()
    assert not screen.errors, screen.errors


def test_walk11_high_end_date_hint_under_the_field(screen):
    """기본 정보 — '해지'로 두고 해지 일자를 비우면 칸 밑에 '비워 두면 올해 말까지 보드에 남깁니다'."""
    _open(screen, "clients")
    p = screen.page
    p.evaluate("basicInfoDialog({ name: '가나상사', client_type: '' }, () => {})")
    v = p.locator(".veil").last
    hint = v.locator(".end-hint")
    expect(hint).to_be_hidden()
    v.locator('select[aria-label="수임 여부"]').select_option("해지")
    expect(hint).to_be_visible()
    expect(hint).to_have_text("해지 일자를 넣어 주세요 — 비워 두면 올해 말까지 보드에 남깁니다.")
    v.locator('input[aria-label="해지 일자"]').fill("2026-11-30")
    expect(hint).to_be_hidden()
    assert not screen.errors, screen.errors
