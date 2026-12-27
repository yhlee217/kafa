"""전체 시스템 열한 번째 써 보기 — 낮음(메시지 · 문구) 화면 시험(2026-12-27). 합성 값만(tools/make_demo.py)."""
from tests.test_screen_ui import _go, _open, _prepare, _settled, browser, expect, screen  # noqa: F401 — 같은 화면 시험 틀(browser · screen)


def test_walk11_low2_josa_reads_abbreviations_by_letter(screen):
    """'KCP은(는) 승인번호가 …' — 대문자 약자는 글자 소리로 조사를 고른다."""
    _open(screen, "home")
    p = screen.page
    assert p.evaluate("josa('KCP', '은/는')") == "는"
    assert p.evaluate("josa('KCP', '이/가')") == "가"
    assert p.evaluate("josa('PM', '은/는')") == "은"                # M(엠) — 받침 있음
    assert p.evaluate("josa('가상인쇄', '은/는')") == "는"
    assert not screen.errors, screen.errors


def test_walk11_low2_processing_result_lines_do_not_repeat(screen):
    """처리 결과 — '전표 검토 21건 — 21건 남음(…)'처럼 같은 수를 두 번 쓰지 않고, AI 답 두 줄을 한 줄로."""
    _open(screen, "home")
    p = screen.page
    line = p.evaluate("reviewLeftLine(21, {sheet_pick: 20, sheet_reco: [['k', 'f', false]]})")
    assert line == "전표 검토 21건 남음(계정 없음 20 · 추천 검토 1)"
    got = p.evaluate("aiFillLines(2, ['AI 답 반영: 계정 2건 · 안 씀 2건', '다른 말'])")
    assert got == ["AI 답으로 채운 건 2건 — 받은 답: 계정 2건 · 안 씀 2건", "다른 말"]
    assert not screen.errors, screen.errors


def test_walk11_low2_schedule_phrase_and_calendar_names(screen):
    """일정 · 예약 한 꼴('날짜 시각 · 수임처 · 내용'), 달력 칩도 '부가세 2기 확정신고'."""
    _open(screen, "home")
    p = screen.page
    ev = p.evaluate("evPhrase({date: '2026-12-01', title: '세무서 방문(서류 지참)', client: '가상상사'})")
    assert ev.endswith("· 가상상사 · 세무서 방문(서류 지참)") and "(가상상사)" not in ev
    run = p.evaluate("runPhrase({kind: 'prepare', clients: ['가상상사'], when: {repeat: 'once', date: '2026-12-28', time: '09:00'}})")
    assert run.endswith("09:00 · 한 번 · 가상상사 처리하기")
    assert p.evaluate("calShort('부가세 2기 확정신고')") == "부가세 2기 확정신고"
    assert p.evaluate("calShort('부가세 1기 예정신고(법인)')") == "부가세 1기 예정신고"
    assert not screen.errors, screen.errors


def test_walk11_low2_update_words_follow_the_reason(screen):
    """업데이트 — '꺼 두었습니다'라 했는데 끈 적이 없었다. 까닭에 맞는 한 줄, 가족 말투('아드님께')."""
    _open(screen, "home")
    p = screen.page
    assert p.evaluate("updPausedSay({check_reason: '시험용 판'})").startswith("이 PC는 시험용 판이라")
    assert p.evaluate("updPausedSay({check_reason: '자동 업데이트가 꺼져 있음'})") == "이 PC는 자동 업데이트가 꺼져 있습니다 — 아드님께 켜 달라고 해 주세요."
    assert p.evaluate("updPausedSay({})") == "이 PC는 새 버전을 저절로 받지 않습니다 — 아드님께 알려 주세요."
    assert p.evaluate("(S.updAt = '', updLastSay())") == "마지막 확인: —"
    assert not screen.errors, screen.errors


def test_walk11_low2_words_are_one_name(screen):
    """같은 것을 다르게 부르던 말 — 올리지 않음 · W 작은 창의 평소 Edge · 도우미 안내 끝말."""
    _open(screen, "home")
    p = screen.page
    assert p.evaluate("STATE.excl.name") == "올리지 않음"
    auto = p.evaluate("AUTO_OFF_TXT")
    assert "평소 Edge" in auto and "[자료 넣기]로 넣고" in auto and "평소 브라우저" not in auto
    off = p.evaluate("HELPER_OFF")
    assert off.endswith("아래 단추로 설치 순서를 보세요.") and "[설치 순서 보기]" not in off
    assert not screen.errors, screen.errors


def test_walk11_low2_other_months_line_uses_dot_and_short_left(screen):
    """홈 '다른 달' — 전각 '／' 대신 ' · ', 괄호 속 세부는 풍선, 단추는 '[12월분 보기]'."""
    _open(screen, "home")
    p = screen.page
    got = p.evaluate("""(() => { const n = otherMonths({period: '2026-11', current: '2026-11', other_months: [
        {period: '2026-10', client: '가상여행', rows: 2, sheet_reco: [], sheet_pick: 2},
        {period: '2026-12', client: '가상수산', rows: 1, sheet_reco: [], sheet_pick: 1}]});
      return [n.textContent, [...n.querySelectorAll('span[title]')].map((s) => s.title)]; })()""")
    text, tips = got
    assert "／" not in text and "[10월분 보기] · 가상수산" in text and "(계정 없음" not in text
    assert any("계정 없음 2" in t for t in tips)
    assert not screen.errors, screen.errors


def test_walk11_low2_answers_blank_line_and_recon_diff(screen):
    """빈 답 건을 말하고 · 급여 맞추기 차이는 무엇이 얼마나 다른지 한 문장으로."""
    _open(screen, "home")
    p = screen.page
    items = p.evaluate("answerSaid({client: '', blank: ['11월 15일(일) 네이버페이 15,000원']}, [])")
    assert items == ["답이 빈 1건(11월 15일(일) 네이버페이 15,000원)은 그대로 남겼습니다."]
    say = p.evaluate("reconDiffSay({label: '지방소득세', left: 12030, right: 12000, left_from: '급여자료', right_from: '원천세 신고'})")
    assert say == "원천세 신고의 지방소득세가 급여자료보다 30원 적습니다 — 두 자료의 금액을 다시 보세요."
    assert not screen.errors, screen.errors


def test_walk11_low2_basics_report_words(screen):
    """기초정보 — 모르는 파일은 파일 이름을 앞에, 카드가 모두 이미 있으면 '새 카드는 없습니다'."""
    _open(screen, "home")
    p = screen.page
    p.evaluate("""basicsReport('가상상사', {report: [
        {file: '엉뚱한표.xlsx', sheet: 'Sheet', error: '이 파일은 위하고 거래처등록(일반 · 금융 · 카드) · 회사등록 · 계정과목 엑셀이 아닌 것 같습니다 — 위하고에서 내려받은 파일인지 확인해 주세요.'},
        {file: '카드.xlsx', sheet: 'Sheet', kind: '카드', read: 2, added: [], updated: 0, duplicates: 2}]})""")
    band = p.locator("#banner-wrap")
    expect(band).to_contain_text("'엉뚱한표.xlsx'는 위하고 거래처등록(일반 · 금융 · 카드)")
    expect(band).to_contain_text("카드.xlsx: 새 카드는 없습니다 — 2장 모두 이미 등록돼 있습니다.")
    expect(band).not_to_contain_text("이미 있음 2장")
    assert not screen.errors, screen.errors


def test_walk11_low2_month_pick_puts_this_turn_first(screen):
    """볼 달 — 이번 차례(11월분)를 맨 위에 '(이번 차례)'로, 12월분이 먼저 오지 않게."""
    _open(screen, "home")
    p = screen.page
    texts = p.evaluate("""(() => { S.progPeriod = '2026-11'; S.revMonthNow = '2026-11';
      const n = monthPick({'2026-12': 2, '2026-11': 5, '2026-10': 1});
      return [...n.querySelectorAll('option')].map((o) => o.textContent); })()""")
    assert texts[0] == "2026년 11월분 (이번 차례) · 5건" and texts[1].startswith("2026년 10월분") and texts[2].startswith("2026년 12월분")
    assert not screen.errors, screen.errors


def test_walk11_low2_all_done_screen_has_one_big_button(screen):
    """다 끝난 전표 검토 — [업로드본 만들기]가 셋(위 막대 · 끝 안내 · 목록 위)이었다. 끝 안내가 보이면 큰 단추 하나만 강조."""
    _prepare(screen)
    _open(screen, "home")
    _go(screen, "dapji", "S.client='가나상사'; S.one=false; S.chip='all'")
    p = screen.page
    p.evaluate("""() => { S.rows.filter((r) => r.client === S.client).forEach((r) => { if (!r.chosen) r.chosen = '복리후생비'; S.reviewed.add(r.key); });
      S.sel = null; S.chip = 'pick'; renderDapji(); }""")
    expect(p.locator(".detail.all-done")).to_be_visible()
    expect(p.locator("#view .btn-pri", has_text="업로드본 만들기")).to_have_count(1)
    expect(p.locator(".grid").get_by_role("button", name="업로드본 만들기")).to_have_count(0)
    assert not screen.errors, screen.errors
