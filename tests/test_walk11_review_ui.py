"""전체 시스템 열한 번째 써 보기 — 높음 고침의 반박 검토 뒤 고침 화면 시험(2026-12-27). 합성 값만(tools/make_demo.py)."""
from tests.test_screen_ui import _go, _open, _prepare, _settled, browser, expect, screen  # noqa: F401 — 같은 화면 시험 틀(browser · screen)


# ── [낮음] 폐업한 곳을 남겨도 '보드에 나오지 않습니다'라 하지 않는다 ──

def test_walk11_review_closed_but_engaged_keep_gets_no_board_warning(screen):
    from kafa.screen import actions as a
    a.client_info_save(screen.ctx, "가나상사", None, {"engaged": "수임", "closed": "2026-10-31"})
    _open(screen, "clients")
    p = screen.page
    p.evaluate("setTimeout(() => mergeClientsDialog('다온인쇄', '가나상사', true), 0)")
    v = p.locator(".veil").last
    expect(v.locator("h2")).to_contain_text("수임처 합치기 — 다온인쇄를 가나상사로")   # 묻는 창 없이 바로 마지막 확인
    expect(v.locator(".ended-warn")).to_have_count(0)
    assert "홈 보드에 나오지 않습니다" not in v.inner_text()
    v.get_by_role("button", name="취소").click()
    assert not screen.errors, screen.errors


# ── [중간] 전표 검토에서 띠가 걷힐 때 치던 칸이 막대 뒤로 뛰지 않는다 ──

def test_walk11_review_typing_field_stays_put_while_banner_shrinks(screen):
    _prepare(screen)
    p = screen.page
    p.set_viewport_size({"width": 1280, "height": 720})
    _open(screen, "home")
    _go(screen, "dapji", "S.client='다온인쇄'; S.one=true; S.chip='all'")
    p.evaluate("banner('bad', '가상 오류 하나', ['자세한 줄 하나', '둘', '셋'])")
    p.wait_for_timeout(300)
    p.locator("#d-memo").focus()
    p.keyboard.type("가상 메모")
    p.wait_for_timeout(300)
    got = p.evaluate("""async () => { const d = document.querySelector('.detail'), m = document.getElementById('d-memo'), bar = d.querySelector('.d-acts');
        const out = [[d.scrollTop, m.getBoundingClientRect().bottom, bar.getBoundingClientRect().top]];
        banner();
        for (let i = 0; i < 30; i++) { await new Promise((r) => requestAnimationFrame(r));
          out.push([d.scrollTop, m.getBoundingClientRect().bottom, bar.getBoundingClientRect().top]); }
        await new Promise((r) => setTimeout(r, 300));
        out.push([d.scrollTop, m.getBoundingClientRect().bottom, bar.getBoundingClientRect().top]);
        return out; }""")
    assert got[0][0] > 0, got                                               # 메모 칸까지 굴러 있었다
    assert all(m <= bar + 1 for _, m, bar in got), got                      # 어느 장면에서도 메모 칸이 막대 뒤로 가지 않는다
    gap = got[0][2] - got[0][1]
    assert all(abs((bar - m) - gap) <= 2 and st > 0 for st, m, bar in got), got   # 막대와 사이가 그대로(맨 위로 되굴리지 않는다)
    assert p.evaluate("document.activeElement.id") == "d-memo"
    assert not screen.errors, screen.errors


# ── [낮음] click 없이 끝난 누르기가 남아 나중의 '자세히'가 띠를 걷지 않는다 ──

def test_walk11_review_press_without_click_does_not_drop_banner_later(screen):
    _open(screen, "intake")
    p = screen.page
    p.evaluate("""banner('info', '가상 결과', ['하나', '둘', '셋', '넷', '다섯']); foldBanner(1); S.bannerNow._at = Date.now() - 5000""")
    box = p.evaluate("""(() => { const b = document.createElement('button'); b.type = 'button'; b.id = 'probe-off'; b.disabled = true;
        b.className = 'btn btn-sec'; b.textContent = '꺼진 단추'; document.getElementById('view').prepend(b);
        const r = b.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; })()""")
    p.mouse.click(*box)
    p.wait_for_timeout(200)
    expect(p.locator("#banner-wrap .banner")).to_have_count(1)
    assert p.evaluate("S.dropOnClick") is None
    p.locator("#banner-wrap .fold-t").focus()
    p.keyboard.press("Enter")
    p.wait_for_timeout(300)
    expect(p.locator("#banner-wrap .banner")).to_have_count(1)            # 펼친 자세한 줄이 그대로
    expect(p.locator("#banner-wrap .banner")).to_contain_text("다섯")
    assert not screen.errors, screen.errors
