"""전체 시스템 열한 번째 써 보기 — 낮음(화면 전환 · 기능 · 숫자) 화면 시험(2026-12-27). 합성 값만(tools/make_demo.py)."""
from tests.test_screen_ui import _go, _open, _prepare, _settled, browser, expect, screen  # noqa: F401 — 같은 화면 시험 틀(browser · screen)


def _with_api(p, fake: str, body: str):
    """api 를 잠깐 가짜로 바꿔 body(async) 를 돌린다 — 화면 글만 보려고."""
    return p.evaluate(f"""(async () => {{ const real = api; api = {fake};
      try {{ {body} }} finally {{ api = real; }} }})()""")


# ── 화면 전환: 떠 있는 알림은 창이 뜨거나 화면을 옮기면 걷는다 ──

def test_walk11_low_float_note_leaves_when_a_dialog_opens_or_screen_moves(screen):
    _open(screen, "home")
    p = screen.page
    p.evaluate("floatNote('복사했습니다.')")
    expect(p.locator("#float-note.on")).to_be_visible()
    p.evaluate("(() => { askOk('확인', '그래도 할까요?', '하기'); })()")
    expect(p.locator("#float-note.on")).to_have_count(0)
    p.keyboard.press("Escape")
    p.evaluate("floatNote('저장했습니다.')")
    expect(p.locator("#float-note.on")).to_be_visible()
    _go(screen, "settings")
    expect(p.locator("#float-note.on")).to_have_count(0)
    assert not screen.errors, screen.errors


def test_walk11_low_old_error_band_leaves_when_a_dialog_opens(screen):
    _open(screen, "home")
    p = screen.page
    p.evaluate("banner('bad', '파일을 넣지 못했습니다.'); S.bannerNow._at = Date.now() - 10000;")
    p.evaluate("(() => { askOk('주문내역', '맞춰 볼까요?', '맞춰 보기'); })()")
    expect(p.locator("#banner-wrap .banner")).to_have_count(0)
    p.keyboard.press("Escape")
    # 단추가 있는 오류 띠 · 방금 낸 띠는 남긴다(할 일이 있다 · 창을 여는 까닭)
    p.evaluate("banner('bad', '키를 확인해 주세요.', [], [{label: 'AI 설정', run: () => {}}]); S.bannerNow._at = Date.now() - 10000;")
    p.evaluate("(() => { askOk('확인', '그래도 할까요?', '하기'); })()")
    expect(p.locator("#banner-wrap .banner")).to_contain_text("키를 확인해 주세요.")
    p.keyboard.press("Escape")
    p.evaluate("banner('bad', '방금 난 오류');")
    p.evaluate("(() => { askOk('확인', '그래도 할까요?', '하기'); })()")
    expect(p.locator("#banner-wrap .banner")).to_contain_text("방금 난 오류")


def test_walk11_low_pg_crumb_says_all_when_no_client_is_picked(screen):
    _open(screen, "home")
    p = screen.page
    got = p.evaluate("""(() => { const was = [S.route, S.viaReview, S.pgClient];
      S.route = 'pg'; S.viaReview = { client: '다온인쇄' };
      S.pgClient = '다온인쇄'; const one = crumbs().textContent;
      S.pgClient = ''; const came = crumbs().textContent;
      S.pgAll = true; const all = crumbs().textContent;
      [S.route, S.viaReview, S.pgClient] = was; S.pgAll = false; return [one, all, came]; })()""")
    assert "다온인쇄" in got[2] and got[2].endswith("대행사 조회")             # 막 들어왔을 때는 들어온 길 그대로
    assert "다온인쇄" in got[0] and got[0].endswith("대행사 조회")
    assert "다온인쇄" not in got[1] and got[1].endswith("대행사 조회(전체)")


# ── 홈: 예약 줄은 바로 고치기 창 · 달력 칩 · 기한 줄 ──

def test_walk11_low_run_row_opens_the_edit_dialog_with_delete(screen):
    from kafa.screen import assistant_actions as AA
    got = AA.add_run(screen.ctx, {"kind": "prepare", "date": "2099-01-05", "time": "14:00", "clients": ["가나상사"]})
    _open(screen, "home")
    p = screen.page
    p.evaluate(f"runInfo({{ id: {got['run']['id']!r}, text: '가나상사 처리하기' }}, () => {{}})")
    v = p.locator(".veil").last
    expect(v.locator("h2")).to_have_text("예약 고치기")
    expect(v.get_by_role("button", name="이 예약 지우기")).to_be_visible()
    expect(p.locator(".veil")).to_have_count(1)                                  # 정보 창이 먼저 겹치지 않는다
    assert not screen.errors, screen.errors


def test_walk11_low_calendar_says_dates_open_the_add_dialog(screen):
    _open(screen, "home")
    p = screen.page
    p.evaluate("calendarDialog('', S.vat)")
    v = p.locator(".cal-veil")
    expect(v).to_contain_text("날짜를 누르면 그날 일정 · 예약을 넣습니다")
    # 목록 높이는 줄 수와 상관없이 같다 — 칸이 출렁이지 않게
    h = p.evaluate("(() => { const b = document.querySelector('.cal-veil .cal-list'); return b.style.height; })()")
    assert h == "" or h.endswith("px")
    assert not screen.errors, screen.errors


# ── 휴지통: 관리 메뉴로 열면 커서 · 지운 줄은 밝히고 [되살리기]에 ──

def test_walk11_low_empty_trash_lands_on_the_folder_button(screen):
    _open(screen, "home")
    p = screen.page
    p.evaluate("document.activeElement && document.activeElement.blur()")
    _open(screen, "trash")
    _settled(screen)
    rows = p.locator("tr[data-trash]")
    if rows.count():
        expect(rows.first.get_by_role("button").first).to_be_focused()
    else:
        expect(p.locator("#vh").get_by_role("button", name="휴지통 폴더 열기")).to_be_focused()


# ── 설정: 기억한 이름 줄의 [지우기]는 줄 끝에 ──

def test_walk11_low_alias_delete_button_stays_on_the_line(screen):
    _open(screen, "home")
    p = screen.page
    got = _with_api(p, """async () => ({ aliases: [{ word: '바다', client: '바다횟집아주긴이름수임처본점' }], not_clients: [] })""",
                    """const box = await aliasCard(); document.querySelector('#view').append(box);
                    const li = box.querySelector('li.al-row'); const b = li.querySelector('button');
                    return [getComputedStyle(li).display, li.lastElementChild === b, getComputedStyle(b).flexShrink];""")
    assert got == ["flex", True, "0"]


# ── 관리 작은 창: 메뉴 이름은 꺾지 않는다 ──

def test_walk11_low_menu_names_do_not_wrap(screen):
    _open(screen, "home")
    p = screen.page
    p.locator('.rail-b[data-rail="m"]').click()
    pop = p.locator(".rail-pop")
    names = pop.locator(".mi .mi-n")
    expect(names.first).to_be_visible()
    assert set(p.evaluate("[...document.querySelectorAll('.rail-pop .mi .mi-n')].map((x) => getComputedStyle(x).whiteSpace)")) == {"nowrap"}
    assert "대행사 조회" in p.evaluate("[...document.querySelectorAll('.rail-pop .mi .mi-n')].map((x) => x.textContent)")


# ── 수임처 관리: 조사표 가져오기 — 음식점은 미리보기 창 안 체크칸 · 다른 가져오기 전 되돌리기 알림 ──

def test_walk11_low_undo_lose_line_names_the_previous_import(screen):
    _open(screen, "home")
    p = screen.page
    t = p.evaluate("undoLoseLine({ kind: '조사표', at: '2026-12-27 14:49:00' }).textContent")
    assert t.startswith("이 가져오기를 하면 앞의 조사표 가져오기(") and t.endswith("는 되돌릴 수 없습니다.")
    assert p.evaluate("undoLoseLine(null)") is None


# ── 기능: 계정 고르기 첫 줄 '미리 밝힘'은 고른 줄과 다르게 · 별칭으로 코드도움에서도 찾는다 ──

def test_walk11_low_autocomplete_first_row_looks_unpicked(screen):
    _prepare(screen)
    _open(screen, "home")
    _go(screen, "dapji", "S.client='가나상사'; S.one=true")
    p = screen.page
    acct = p.locator("#d-acct")
    acct.fill("")
    acct.type("복리")
    first = p.locator("#acpop .ao").first
    expect(first).to_have_class(__import__("re").compile(r"ao-auto"))
    p.keyboard.press("ArrowDown")
    expect(p.locator("#acpop .ao.ao-auto")).to_have_count(0)


def test_walk11_low_bulk_account_code_enter_applies_once(screen):
    _prepare(screen)
    _open(screen, "home")
    _go(screen, "dapji", "S.client='가나상사'; S.one=false; S.chip='all'")
    p = screen.page
    keys = p.evaluate("visible().filter((r) => !r.exclude).slice(0, 2).map((r) => r.key)")
    p.evaluate(f"S.checked = new Set({keys!r}); renderDapji();")
    code = p.evaluate("""(() => { for (let c = 830; c < 1000; c++) { const n = nameOfCode(S.client, String(c));
      if (n && namesFor(S.client).includes(n) && exactAcct(S.client, String(c)) === n) return String(c); } return ''; })()""")
    assert code
    p.evaluate("bulkSet(checkedRows(), 'chosen')")
    inp = p.locator("#bulk-acct")
    inp.fill(code)
    inp.press("Enter")
    expect(p.locator(".veil")).to_have_count(0)                     # 한 번에 바뀐다
    expect(p.locator("#banner-wrap")).to_contain_text("2건")


def test_walk11_low_upload_result_close_leaves_the_next_client_way(screen):
    """업로드본 결과 창 [닫기] 뒤 작업 화면 ④ 밑에 '다음 수임처: ○○ 검토 →'(창의 '다음:' 단추가 사라졌다)."""
    _prepare(screen)
    _open(screen, "dapji")
    p = screen.page
    p.get_by_role("button", name="업로드본 만들기").first.click()
    p.locator(".veil [data-make]").click()
    expect(p.locator(".veil")).to_contain_text("업로드본을 만들었습니다", timeout=20000)
    expect(p.locator(".veil").get_by_role("button", name="다음: 다온인쇄 검토 →")).to_be_visible()
    p.locator(".veil").get_by_role("button", name="닫기").click()
    note = p.locator("#view .work-next")
    expect(note).to_have_text("다음 수임처: 다온인쇄 검토 →")
    note.get_by_role("button").click()
    _settled(screen)
    assert p.evaluate("[S.route, S.client]") == ["dapji", "다온인쇄"]
