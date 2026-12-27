"""전체 시스템 열한 번째 써 보기 — 중간 고침의 반박 검토 뒤 고침 화면 시험(2026-12-27). 합성 값만(tools/make_demo.py)."""
from tests.test_screen_ui import _go, _open, _prepare, _settled, browser, expect, screen  # noqa: F401 — 같은 화면 시험 틀(browser · screen)


# ── [높음] '올렸음 표시' 뒤 커서는 띠의 [올림 표시 풀기] — 단추 글이 아니라 표시로 찾는다 ──

def test_walk11_review2_mark_cursor_finds_undo_by_mark_not_text(screen):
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
    got = p.evaluate("""(() => { const a = document.activeElement; return [a && a.dataset.act, !!(a && a.closest('#banner-wrap')), (a && a.textContent || '').trim()]; })()""")
    assert got == ["unmark", True, "올림 표시 풀기"], got
    # 단추 글을 바꿔도 같은 단추를 찾는다
    p.evaluate("""(() => { const b = S.bannerNow.querySelector('button[data-act=unmark]'); b.textContent = '다른 이름'; document.activeElement.blur(); markLand([]); })()""")
    assert p.evaluate("document.activeElement.dataset.act") == "unmark"
    assert not screen.errors, screen.errors


# ── [중간] 0건 업로드본 — 모두 '올리지 않음'이면 '다른 파일과 같아'라 하지 않는다 ──

def test_walk11_review2_empty_upload_note_tells_the_real_reason(screen):
    _open(screen, "home")
    p = screen.page
    p.evaluate("""showFinish({ ok: true, outcomes: [], failures: [], answered: 0, excluded: 6, uploads: 0,
        empty: [{ file: '11월.xlsx', skipped: 6, dup: 0, ref: 0 }, { file: '12월.xlsx', skipped: 3, dup: 2, ref: 1 }] }, '')""")
    note = p.locator(".veil [data-empty]")
    expect(note).to_contain_text("11월.xlsx — 올릴 거래가 없어 업로드본을 만들지 않았습니다(올리지 않는 건 6건)")
    expect(note).to_contain_text("12월.xlsx — 올릴 거래가 없어 업로드본을 만들지 않았습니다(다른 파일 · 앞 업로드본과 같은 건 2건 · 위하고에서 전표확정한 건 1건)")
    assert "모두 다른 파일과 같아" not in note.inner_text()
    assert not screen.errors, screen.errors


# ── [낮음] 바로잡을 건 — 위하고에서 채운 줄이 남으면 '위하고가 kafa 값과 같습니다'라 하지 않는다 ──

def test_walk11_review2_fix_list_keeps_wehago_filled_rows_to_check(screen):
    _open(screen, "home")
    p = screen.page
    p.evaluate("""window._realApi = api; window.api = async (path, body, opts) => {
        if (String(path).startsWith('/api/fix-list')) return { client: '가나상사', period: '2026-11', has_snapshot: true, source: 'xlsx', read_at: '2026-12-27T10:00:00',
          counts: { fix: 0, acct: 0, type: 0, same: 1, missing: 0, no_kafa: 0, only_after: 0, wehago_filled: 1, skip: 0 }, items: [], missing: [], only_after: [] };
        return window._realApi(path, body, opts); }; null""")
    before = len(p.context.pages)
    p.evaluate("openFixList('가나상사', '2026-11')")
    p.wait_for_timeout(500)
    w = p.context.pages[before]
    body = w.locator("body").inner_text()
    assert "위하고가 kafa 값과 같습니다" not in body, body
    assert "확인할 줄이 남았습니다(위하고에서 채움)" in body, body
    for x in p.context.pages[before:]:
        x.close()
    assert not screen.errors, screen.errors


# ── [낮음] 설정 — AI가 '모름'이라 답한 것은 '채워집니다'에 넣지 않는다 ──

def test_walk11_review2_settings_tells_unknown_answers_apart(screen):
    _open(screen, "home")
    p = screen.page
    p.evaluate("""window._realApi = api; window.api = async (path, body, opts) => {
        if (String(path) === '/api/claude') { const d = await window._realApi(path, body, opts);
          return Object.assign(d, { questions: 1, questions_in_file: 3, answered_in_file: 1, unknown_in_file: 1, decided_in_file: 0 }); }
        return window._realApi(path, body, opts); }; null""")
    p.evaluate("S.toAI = true; viewSettings()")
    _settled(screen)
    expect(p.locator("#view")).to_contain_text("AI 답을 받아 둔 1가지")
    expect(p.locator("#view")).to_contain_text("AI가 '모름'이라 답한 1가지는 채우지 않습니다")
    assert not screen.errors, screen.errors
