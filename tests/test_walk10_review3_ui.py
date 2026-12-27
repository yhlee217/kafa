"""전체 시스템 열 번째 써 보기 — 중간(화면 · 메시지) 반박 검토 뒤 고침, 화면 시험(2026-12-27). 합성 값만(tools/make_demo.py)."""
from tests.test_screen_ui import _go, _open, _prepare, _settled, browser, expect, screen  # noqa: F401 — 같은 화면 시험 틀(browser · screen)


def _home(s):
    _open(s, "home")


# ── 4 · 5. 알림: 짧은 성공은 앞 경고를 걷고, 할 일 · 경고 줄은 띠로 남는다 ──

def test_walk10_review3_short_notice_clears_the_stale_warning(screen):
    _home(screen)
    p = screen.page
    p.evaluate("banner('bad', '전화번호: 숫자와 - 말고 다른 글자가 있습니다')")
    p.evaluate("veil(el('h2', { text: '합성 창' }), el('div', { class: 'row' }, el('button', { class: 'btn', type: 'button', text: '닫기' })))")
    p.evaluate("banner('bad', '전화번호: 숫자와 - 말고 다른 글자가 있습니다')")
    expect(p.locator(".veil .veil-msg")).to_have_count(1)
    p.evaluate("notice('info', '기본 정보를 저장했습니다.')")
    expect(p.locator("#float-note")).to_contain_text("기본 정보를 저장했습니다")
    expect(p.locator(".veil .veil-msg")).to_have_count(0)
    assert "전화번호" not in p.locator("#banner-wrap").inner_text()


def test_walk10_review3_notice_with_action_lines_stays_as_banner(screen):
    _home(screen)
    p = screen.page
    p.evaluate("notice('info', '가나상사의 계정표를 가져왔습니다.', [noticeItem(recheckNote({ recheck: 3, unconfirmed: 2 }))])")
    b = p.locator("#banner-wrap .banner")
    expect(b).to_contain_text("확정했던 2건 포함")
    p.evaluate("notice('info', '계정표를 가져왔습니다.', [noticeItem(rematchNote({ error: '열려 있음' }), 'warn')])")
    expect(p.locator("#banner-wrap .banner.warn")).to_contain_text("다시 맞추지 못했습니다")
    p.evaluate("notice('info', '3건을 확정했습니다.', [])")
    expect(p.locator("#banner-wrap .banner")).to_have_count(0)                 # 할 일이 없으면 떠 있는 알림만


# ── 6. 건 목록: 고름 · 확정 전이 주의 · 수임처 표에 없음을 가리지 않는다 ──

def test_walk10_review3_picked_row_keeps_its_warning_in_the_queue(screen):
    _prepare(screen)
    _home(screen)
    _go(screen, "dapji", "S.client='가나상사'; S.one=true")
    p = screen.page
    got = p.evaluate("""() => { const r = Object.assign({}, S.rows.find((x) => x.client === '가나상사'),
        { key: 'zz-1', source: '없음', chosen: '(판)소모품비', exclude: false, basis: '확인: 결제대행사' });
      const e = queueFl(r, 'reco', false); return e ? e.textContent : ''; }""")
    assert got.startswith("주의") and "확정 전" in got
    plain = p.evaluate("""() => { const r = Object.assign({}, S.rows.find((x) => x.client === '가나상사'),
        { key: 'zz-2', source: '없음', chosen: '(판)소모품비', exclude: false, basis: '' });
      const e = queueFl(r, 'reco', false); return e ? e.textContent : ''; }""")
    assert plain == "고름 · 확정 전"


# ── 7. 승인번호 칸: 갈 곳 없으면 Tab 을 막지 않고, 다른 실패는 그 까닭 그대로 ──

def _kcp(screen):
    _prepare(screen)
    _open(screen, "home")
    _go(screen, "dapji", "S.client='다온인쇄'; S.one=false")
    p = screen.page
    p.locator("tbody tr", has_text="엔에이치엔케이씨피").click()
    return p, p.locator("#pg-box").get_by_label("승인번호(카드사 앱 · 이용내역)")


def test_walk10_review3_approval_tab_is_not_trapped_on_excluded_rows(screen):
    p, ap = _kcp(screen)
    p.evaluate("$('d-acct').disabled = true")
    ap.click()
    ap.press("Tab")
    assert p.evaluate("document.activeElement.getAttribute('aria-label')") != "승인번호(카드사 앱 · 이용내역)"


def test_walk10_review3_approval_shows_the_real_error(screen):
    p, ap = _kcp(screen)
    p.route("**/api/pg-approval", lambda route: route.fulfill(status=400, content_type="application/json",
                                                              body='{"error": "전표 검토에서 그 건을 찾지 못했습니다 — 화면을 새로 고쳐 주세요."}'))
    ap.fill("30012345")
    ap.press("Tab")
    mark = p.locator("#pg-box .near-mark")
    expect(mark).to_contain_text("찾지 못했습니다")
    assert "숫자만" not in mark.inner_text()
    assert p.evaluate("document.activeElement.id") == "d-acct"                 # 꼴이 틀린 게 아니면 커서를 붙잡지 않는다


# ── 8. 떠 있는 알림이 계정 칸 · 유형 단추를 덮지 않는다 ──

def test_walk10_review3_float_note_never_covers_inputs_or_buttons(screen):
    _home(screen)
    p = screen.page
    p.set_viewport_size({"width": 1280, "height": 720})
    p.evaluate("""() => { const box = el('div', { id: 'zz-box', style: 'position:fixed;left:0;right:0;bottom:0;height:260px;background:#fff;z-index:1' },
        el('input', { id: 'zz-in', style: 'position:absolute;left:300px;width:700px;bottom:150px;height:50px' }),
        el('button', { id: 'zz-b', type: 'button', text: '카과', style: 'position:absolute;left:300px;width:700px;bottom:80px;height:50px' }),
        el('button', { type: 'button', text: '확정', style: 'position:absolute;left:300px;width:700px;bottom:10px;height:50px' }));
      document.body.append(box); }""")
    p.evaluate("floatNote('가나상사 — 확정 유형을 일반으로 바꿨습니다.')")
    hit = p.evaluate("""() => { const n = document.getElementById('float-note').getBoundingClientRect();
      return [...document.querySelectorAll('#zz-box input, #zz-box button')].some((b) => { const r = b.getBoundingClientRect();
        return r.left < n.right && r.right > n.left && r.top < n.bottom && r.bottom > n.top; }); }""")
    assert not hit


# ── 9. 이름 바꾸기 → 합치기 막힘 → [업로드본 만들기]는 이름 바꾸기 창을 닫고 간다 ──

def test_walk10_review3_merge_block_action_closes_rename_dialog(screen):
    _home(screen)
    p = screen.page
    p.route("**/api/client-merge-preview*", lambda route: route.fulfill(status=200, content_type="application/json",
                                                                        body='{"pending": {"가나상사": {"rows": 3}}}'))
    p.evaluate("renameDialog({ name: '가나상사' })")
    expect(p.locator(".veil", has_text="수임처 이름 바꾸기")).to_be_visible()
    p.evaluate("""mergeClientsDialog('가나상사', '다온인쇄', false, () => { document.querySelectorAll('.veil').forEach((v) => {
        if (/수임처 이름 바꾸기/.test(v.textContent)) v.remove(); }); })""")
    btn = p.locator(".veil .veil-msg button", has_text="업로드본 만들기")
    expect(btn).to_be_visible()
    btn.click()
    _settled(screen)
    expect(p.locator(".veil", has_text="수임처 이름 바꾸기")).to_have_count(0)
    assert p.evaluate("S.route") == "work"


# ── 10. 보드 · 부가세 줄: 해지 뒤 달은 '해지 뒤' ──

def test_walk10_review3_skip_words_follow_the_reason(screen):
    _home(screen)
    p = screen.page
    d = {"period": "2026-12", "clients": []}
    after = {"vat": {"months": [{"period": "2026-12", "state": "skip", "skip_why": "after"}]}}
    before = {"vat": {"months": [{"period": "2026-12", "state": "skip", "skip_why": "before"}]}}
    assert p.evaluate("([d, c]) => skipWord(skipWhyOf(d, c))", [d, after]) == "해지 뒤"
    assert p.evaluate("([d, c]) => skipWord(skipWhyOf(d, c))", [d, before]) == "kafa 쓰기 전"
    assert p.evaluate("([d, a, b]) => quietAllText(d, [a, b])", [d, after, before]) == "2곳 모두 확인하지 않는 달입니다(kafa 쓰기 전 1곳 · 해지 뒤 1곳)"
    assert p.evaluate("([d, a]) => quietAllText(d, [a])", [d, after]) == "1곳 모두 해지 뒤 달입니다"
    g = {"skip_months": ["2026-07", "2026-08", "2026-12"], "skip_kinds": ["before", "after"],
         "skip_split": {"before": ["2026-07", "2026-08"], "after": ["2026-12"]}}
    assert p.evaluate("(g) => vatSkipWords(g)", g) == "(kafa 쓰기 전 7 · 8월 · 해지 뒤 12월은 빼고)"


# ── 11. 한 파일에서 연 '올렸음' 창 — [모두 표시]가 표시할 다른 파일의 빈 건도 알린다 ──

def test_walk10_review3_mark_one_file_warns_about_blanks_of_the_others(screen):
    _home(screen)
    p = screen.page
    body = ('{"uploads": [{"client": "가나상사", "period": "2026-11", "name": "A.xls", "rows": 2, "total": 1000, "blank": 0},'
            ' {"client": "가나상사", "period": "2026-11", "name": "B.xls", "rows": 4, "total": 2000, "blank": 3}], "gaps": []}')
    p.route("**/api/uploads", lambda route: route.fulfill(status=200, content_type="application/json", body=body))
    p.evaluate("markAsk('2026-11', { client: '가나상사', file: 'A.xls', uploads: 2, uploads_done: 0 }, async () => {})")
    v = p.locator(".veil", has_text="위하고에 올렸음 표시")
    expect(v).to_contain_text("2개 모두 표시]를 누르면 'B.xls'의 계정이 빈 3건도 '미추천'으로 올라갑니다")


# ── 12. 찾기 안내: 다른 거름이 가린 것이면 그 거름을 말한다 ──

def test_walk10_review3_find_hint_names_the_filter_that_hides(screen):
    _prepare(screen)
    _home(screen)
    _go(screen, "dapji", "S.client='가나상사'; S.one=false")
    p = screen.page
    word = p.evaluate("""() => { S.chip = 'all';
      for (const r of S.rows.filter((x) => x.client === '가나상사' && x.vendor && !flagged(x))) {
        S.find = r.vendor; S.flagOnly = false;
        if (S.rows.filter((x) => inClient(x) && found(x)).every((x) => !flagged(x))) break;
      }
      S.flagOnly = true; renderDapji(); return S.find; }""")
    _settled(screen)
    assert word and p.evaluate("visible().length") == 0
    msg = p.evaluate("emptyHelp().textContent")
    assert "'주의 건만'으로 걸러 보이지 않습니다" in msg and word in msg
    assert "없습니다" not in msg


# ── 13 · 14. 같은 대표 꼬리 · 업로드본 꼬리 ──

def test_walk10_review3_group_tags_and_upload_tags(screen):
    _home(screen)
    p = screen.page
    assert p.evaluate("upTag({ old_name: true, old_prefix: '다온인쇄', client: '가나상사' })") == "다른 이름(다온인쇄)으로 만든 파일"
    assert p.evaluate("upTag({ old_name: true, old_known: true, old_prefix: '가나프린팅', client: '가나상사' })").startswith("예전 이름(가나프린팅)")
