"""전체 시스템 열한 번째 써 보기 — 중간(메시지 · 문구) 화면 시험(2026-12-27). 합성 값만(tools/make_demo.py)."""
from tests.test_screen_ui import _go, _open, _prepare, _settled, browser, expect, screen  # noqa: F401 — 같은 화면 시험 틀(browser · screen)


def _with_api(p, fake: str, body: str):
    """api 를 잠깐 가짜로 바꿔 body(async) 를 돌린다 — 화면 글만 보려고."""
    return p.evaluate(f"""(async () => {{ const real = api; api = {fake};
      try {{ {body} }} finally {{ api = real; }} }})()""")


# ── 삭제 · 되살림 알림: 쓰지 않는 낱말 · 빈 것은 빼고, 괄호는 기본 정보 안에만 ──

def test_walk11_mid3_restore_words_are_the_same_everywhere(screen):
    _open(screen, "home")
    p = screen.page
    said = p.evaluate("""restoredSay('가나상회', {parts: '업로드본 · 받은자료 1개 · 조사표 속성 · 기본 정보(대표자 · 사업자등록번호) · 계정과목 · '
      + '사원 1명 · 급여 맞추기 · 급여 전표 1개 · 처리 중간 파일 · 대조표 기록 · AI 지시'})""")
    assert said == ("가나상회를 되살렸습니다 — 업로드본 · 받은자료 1개 · 처리 기준(개인/법인 · 직원) · 기본 정보(대표자 · 사업자등록번호) · "
                    "계정과목 · 사원 1명 · 급여 맞추기 · AI 지시 · 급여 전표 1개 · 대조표 기록")
    # 새 수임처 창 쪽(빈 폴더 · 처리 중간 파일만)도 같은 함수 — 쓸모없는 것은 빠진다
    assert p.evaluate("restoredSay('다온인쇄', {parts: '받은자료 0개(빈 폴더) · 업로드본 1개 · 처리 중간 파일'})") == "다온인쇄를 되살렸습니다 — 업로드본 1개"
    assert p.evaluate("restoredSay('다온인쇄', {parts: '수임처 목록'})") == "다온인쇄를 수임처 목록에 되살렸습니다"
    assert p.evaluate("partWords('조사표 속성(비어 있던 직원 채움)')") == "처리 기준(비어 있던 직원 채움)"
    assert not screen.errors, screen.errors


def test_walk11_mid3_delete_dialog_warns_uploads_not_sent_and_bullets_match(screen):
    _open(screen, "home")
    p = screen.page
    got = _with_api(p, """async () => ({keep: ['업로드본 1개', '받은자료 0개(빈 폴더)', '조사표 속성', '처리 중간 파일'], lost: [], sheet: [], per: [], history: 0,
        unuploaded: [{client: '다온인쇄', period: '2026-11', rows: 5, total: 313000}]})""",
                    "const r = await removeClientText(['다온인쇄'], '다온인쇄를'); return [r.text, r.more.querySelector('.unup-warn').textContent];")
    text, warn = got
    assert "· 휴지통으로(되살릴 수 있음): 업로드본 1개 · 처리 기준(개인/법인 · 직원)" in text
    assert "처리 중간 파일" not in text and "빈 폴더" not in text and "처리 이력" not in text
    assert warn == "올리지 않은 업로드본 1개(11월분 5건 313,000원)도 휴지통으로 갑니다 — 위하고에 올릴 파일이면 먼저 올리세요."
    lines = p.evaluate("""perClientLines([{name: '가상인쇄', files: 1, uploads: 0, sheet: [], more: [], base: [], cards: 0},
      {name: '가상식당', files: 0, uploads: 0, sheet: [], more: [], base: ['조사표 속성'], cards: 0}], {})""")
    assert "  - " not in lines and "   · 가상인쇄 — 휴지통으로: 받은자료 1개" in lines   # 머리표는 '·' 하나로
    assert not screen.errors, screen.errors


# ── 수임처 상세에서 지워도 목록 삭제와 같은 띠 · 처리 이력이 없으면 그 말을 빼고 ──

def test_walk11_mid3_delete_from_detail_leaves_the_same_banner(screen):
    from kafa.screen import actions as a
    a.client_save(screen.ctx, "새봄식당", {"client_type": "individual"}, new=True)
    _open(screen, "home")
    p = screen.page
    _go(screen, "client", "S.cSel = '새봄식당'")
    veil = p.locator(".cl-veil")
    veil.get_by_role("button", name="수임처 삭제").click()
    ask = p.locator(".veil", has=p.locator("h2", has_text="수임처 삭제"))
    expect(ask).to_contain_text("휴지통으로(되살릴 수 있음)")
    expect(ask).not_to_contain_text("조사표 속성")
    ask.get_by_role("button", name="삭제").click()
    _settled(screen)
    band = p.locator("#banner-wrap")
    expect(band).to_contain_text("새봄식당을 휴지통으로 옮겼습니다.")
    expect(band).not_to_contain_text("처리 이력")                                 # 0건인데 '그대로 둡니다'라 하지 않는다
    expect(band.get_by_role("button", name="휴지통 열기")).to_be_visible()
    assert not screen.errors, screen.errors


# ── 합치기: 사업자번호가 비었으면 '달라서'가 아니라 '확인할 수 없어서' ──

def test_walk11_mid3_strangers_ask_tells_the_real_reason(screen):
    _open(screen, "home")
    p = screen.page
    p.evaluate("() => { window._sa = strangersAsk('가나상사', '다온인쇄', []); }")
    box = p.locator(".veil").last
    expect(box.locator("h2")).to_have_text("같은 사업자인지 확인해 주세요")
    expect(box).to_contain_text("이름이 다르고 사업자번호는 두 곳 모두 비어 있습니다 — 같은 사업자인지 확인할 수 없습니다.")
    expect(box).not_to_contain_text("사업자번호도 달라")
    box.get_by_role("button", name="취소").click()
    p.evaluate("() => { window._sa = strangersAsk('가나상사', '다온인쇄', ['다온인쇄']); }")
    expect(p.locator(".veil").last).to_contain_text("사업자번호는 '다온인쇄'에만 있습니다")
    p.locator(".veil").last.get_by_role("button", name="취소").click()
    assert not screen.errors, screen.errors


# ── 해지 안내: 해까지 · 일요일이면 미룬 날 ──

def test_walk11_mid3_final_due_has_year_and_moved_day(screen):
    _open(screen, "home")
    p = screen.page
    f = "{until: '2026-05-31', due: '2026-06-01', moved: true, year: 2025}"
    assert p.evaluate(f"finalDue({f})") == "2026년 6월 1일(월) — 5월 31일이 일요일"
    assert p.evaluate(f"finalYear({f})") == 2025
    assert p.evaluate("finalDue({until: '2027-03-31', due: '2027-03-31', moved: false, year: 2026})") == "2027년 3월 31일(수)"
    assert not screen.errors, screen.errors


# ── 대행사 조회: 수임처 답을 또 넣었을 때 한 줄로 · 빈 목록의 까닭 ──

def test_walk11_mid3_same_answers_again_say_one_thing(screen):
    _open(screen, "home")
    p = screen.page
    r = p.evaluate("""answerSay([{client: '가나상사', filled: 2, attached: 2, memo: 0, unchanged: 2, memo_kept: 0, changed: [], which: []}], [])""")
    assert r["title"] == "가나상사: 이미 넣은 답과 같습니다(2건) — 바꾼 것이 없습니다." and r["items"] == []
    r = p.evaluate("""answerSay([{client: '가나상사', filled: 3, attached: 3, memo: 1, unchanged: 2, memo_kept: 0, changed: [], which: []}], [])""")
    assert "1건을 전표 검토의 같은 건 메모에 적었습니다" in r["title"] and "이미 메모가 있어" not in r["title"]
    assert any("이미 넣은 답과 같은 2건 — 바꾼 것이 없습니다" in x for x in r["items"])
    assert not screen.errors, screen.errors


def test_walk11_mid3_empty_ask_list_tells_why(screen):
    _open(screen, "home")
    p = screen.page
    t = p.evaluate("askEmptyText({uploaded_by: {'다온인쇄': ['2026-11']}, answered_by: {}, answered: 0, chosen_by: {'다온인쇄': 2}}, '다온인쇄')")
    assert "다온인쇄 11월분은 업로드본을 만들었으므로 물어볼 건이 없습니다." in t
    assert "계정을 정한 2건은 빼고 봅니다 — 위 '계정을 정한 건도 포함'을 켜면 보입니다." in t
    t = p.evaluate("askEmptyText({uploaded_by: {}, answered_by: {'가나상사': 3}, answered: 3, chosen_by: {}}, '가나상사')")
    assert t == "가나상사의 간편결제 3건은 모두 답을 받았습니다."
    assert not screen.errors, screen.errors


# ── 전표 검토: 차례가 아닌 달을 다 보면 이번 차례 달로 이끈다 ──

def test_walk11_mid3_done_other_month_leads_back_to_the_turn_month(screen):
    _open(screen, "home")
    p = screen.page
    got = p.evaluate("""(() => { const keep = {rows: S.rows, client: S.client, now: S.revMonthNow, pp: S.progPeriod}; const real = rowState;
      rowState = (r) => r._st;
      S.rows = [{client: '가나상사', date: '2026-12-03', _st: 'done'}, {client: '가나상사', date: '2026-12-04', _st: 'done'},
                {client: '가나상사', date: '2026-11-05', _st: 'todo'}, {client: '가나상사', date: '2026-11-06', _st: 'todo'}];
      S.client = '가나상사'; S.revMonthNow = '2026-12'; S.progPeriod = '2026-11';
      try { const els = revAllDone(); return els.map((e) => e.textContent); }
      finally { rowState = real; S.rows = keep.rows; S.client = keep.client; S.revMonthNow = keep.now; S.progPeriod = keep.pp; } })()""")
    assert got[0] == "가나상사 12월분 2건을 다 봤습니다"
    assert got[1] == "이번 차례 11월분이 2건 남았습니다."
    assert got[2].startswith("11월분 계속 →") and "12월분 업로드본 만들기" in got[2]
    assert not screen.errors, screen.errors


# ── 설정: 칩이 걸러서 안 보이는 것이면 그렇게 말한다 ──

def test_walk11_mid3_account_band_says_it_is_elsewhere(screen):
    _open(screen, "accounts")
    p = screen.page
    box = p.locator("#set-accts")
    box.locator(".chips button", has_text="부채").click()
    box.get_by_label("계정 찾기").fill("복리후생")
    body = box.locator(".acct-t tbody")
    expect(body).to_contain_text("'부채' 안에는 '복리후생'이 없습니다 — 전체에서는")
    body.get_by_role("button", name="전체에서 보기").click()
    expect(body).to_contain_text("(판)복리후생비")
    assert not screen.errors, screen.errors


# ── 홈: [AI 설정] 대신 하는 일을 이름에 ──

def test_walk11_mid3_home_ai_line_names_what_the_button_does(screen):
    _prepare(screen)
    _open(screen, "home")
    p = screen.page
    n = p.evaluate("S.ov.questions")
    if not n:
        p.evaluate("S.ov.questions = 3; S.ov.claude_key = false")
        p.evaluate("sameView(viewHome)")
        _settled(screen)
    strip = p.locator(".batch-strip")
    expect(strip).to_contain_text("AI 키를 넣으면 처리하기 때 저절로 묻습니다")
    expect(strip.get_by_role("button", name="AI 키 넣기")).to_be_visible()
    assert strip.get_by_role("button", name="AI 설정").count() == 0
    assert not screen.errors, screen.errors


# ── 공통: 올림 표시를 없애는 일은 [올림 표시 풀기] 하나 ──

def test_walk11_mid3_unmark_has_one_name(screen):
    _open(screen, "home")
    p = screen.page
    text = p.evaluate("unmarkAllText('가나상사', '2026-11', 2)")
    assert "[올림 표시 풀기]" in text and "'풀기'" not in text
    assert p.evaluate("FOCUS_SWAP['위하고에 올렸음 표시']") == "올림 표시 풀기"
    assert not screen.errors, screen.errors
