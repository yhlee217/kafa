"""프로그램 화면을 진짜 브라우저(Chromium)로 눌러 본다 — 합성 자료(tools/make_demo.py)만.

화면 코드(app.html)는 파이썬 시험이 못 잡는다: 함수를 잘못 지워 화면이 '불러오는 중…'에 멈추거나, 서버가 주지 않는 칸을
읽다 깨지는 일이 있었다(decisions 2026-12-06). 여기서 주요 화면 · 흐름을 눌러 보고 화면 오류(pageerror)가 없는지 본다.

브라우저가 없으면 건너뛴다(Windows 시험 · 개발 PC). CI 의 'screen' 작업은 Chromium 을 받아 KAFA_SCREEN_TESTS=required 로
돌린다 — 그때는 브라우저를 못 띄우면 실패한다.
"""
import os
import re
import runpy
import shutil
import threading
from pathlib import Path
from types import SimpleNamespace

import openpyxl
import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

ROOT = Path(__file__).resolve().parents[1]
MAKE_DEMO = runpy.run_path(str(ROOT / "tools" / "make_demo.py"))["make_demo"]
SHEET = ("3_전표검토", "전표검토.xlsx")
BROKEN = ("화면을 그리다 문제가", "옛 버전", "Cannot read", "is not defined", "is not a function")


@pytest.fixture(scope="module")
def browser():
    pw = None
    try:
        pw = sync_api.sync_playwright().start()
        b = pw.chromium.launch()
    except Exception as e:  # noqa: BLE001
        if pw is not None:
            pw.stop()
        if os.environ.get("KAFA_SCREEN_TESTS") == "required":
            raise
        pytest.skip(f"브라우저를 띄우지 못해 화면 시험을 건너뜁니다: {e}")
    yield b
    b.close()
    pw.stop()


@pytest.fixture
def screen(tmp_path, browser):
    from kafa.screen.server import make_server
    base = tmp_path / "kafa"
    MAKE_DEMO(base)
    srv = make_server(base, port=0, opener=lambda p: None)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    page = browser.new_page(viewport={"width": 1440, "height": 860})
    page.set_default_timeout(8000)
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    s = SimpleNamespace(base=base, url=f"http://127.0.0.1:{srv.server_address[1]}/", page=page, errors=errors,
                        ctx=srv.kafa_ctx)
    yield s
    page.close()
    srv.shutdown()
    srv.server_close()
    assert not errors, f"화면 오류: {errors}"


def _prepare(s):
    from kafa.desk import prepare
    prepare(s.base)


def _open(s, route):
    s.page.goto(s.url + "#" + route)
    _settled(s)


def _go(s, route, before=""):
    s.page.evaluate(f"{before}; go('{route}')" if before else f"go('{route}')")
    _settled(s)


def _review(s, client):
    """전표 검토는 수임처 하나씩 — 그 수임처를 골라 표로 연다."""
    _open(s, "home")
    _go(s, "dapji", f"S.client={client!r}; S.one=false; S.chip=''")


def _settled(s):
    s.page.wait_for_function("() => !document.querySelector('#view > .loading')")
    s.page.wait_for_timeout(150)


def _banner(s) -> str:
    return s.page.locator("#banner-wrap").inner_text()


def _assert_not_broken(s, where):
    text = _banner(s)
    assert not any(w in text for w in BROKEN), f"{where}: {text}"
    assert s.page.locator("#view").inner_text().strip(), f"{where}: 화면이 비었습니다"


def _sheet_cells(s, column):
    ws = openpyxl.load_workbook(s.base.joinpath(*SHEET))["전표검토"]
    head = [c.value for c in ws[1]]
    i = head.index(column)
    return [r[i].value for r in ws.iter_rows(min_row=2)]


def test_every_screen_draws_without_errors(screen):
    _prepare(screen)
    _open(screen, "home")
    for route in ("home", "intake", "dapji", "pg", "uploads", "clients", "settings", "claude"):
        _go(screen, route)
        _assert_not_broken(screen, route)
    _go(screen, "client", "S.cSel = '가나상사'")
    _assert_not_broken(screen, "client")
    expect(screen.page.locator(".cl-veil h2")).to_have_text("가나상사")          # 수임처 상세는 모달(수임처 목록 위)
    assert screen.page.evaluate("S.route") == "clients"


def test_prepare_button_opens_the_review(screen):
    _open(screen, "home")
    screen.page.get_by_role("button", name="처리하기").first.click()
    expect(screen.page.locator("#banner-wrap")).to_contain_text("처리했습니다", timeout=20000)
    # 모두 처리하기 — 첫 수임처 표 대신 홈에서 수임처별로(사용성 점검 4차)
    expect(screen.page.locator("#banner-wrap")).to_contain_text("가나상사 — 새 파일 1개 처리")   # 수임처마다 한 줄(열한 번째 써 보기 낮음)
    assert screen.page.evaluate("S.route") == "home"
    expect(screen.page.locator(".bcol[data-col=review] .bcard")).not_to_have_count(0)


def test_review_sort_search_confirm_and_bulk(screen):
    _prepare(screen)
    _review(screen, "다온인쇄")
    p = screen.page
    p.locator("button.chip", has_text="전체").click()
    rows = p.evaluate("S.rows.filter(r => r.client === '다온인쇄').length")
    assert p.locator("tbody tr").count() == rows                              # 수임처 하나씩 — 그 수임처 건만

    # 머리글 정렬 — 합계는 처음 누르면 큰 것부터, 한 번 더 누르면 반대
    p.locator(".th-sort[data-k=amount]").click()
    expect(p.locator("th[aria-sort=descending]")).to_contain_text("합계")
    totals = p.evaluate("visible().map(r => Number(String(r.total).replace(/,/g, '')))")
    assert totals == sorted(totals, reverse=True)
    p.locator(".th-sort[data-k=amount]").click()
    expect(p.locator("th[aria-sort=ascending]")).to_contain_text("합계")

    # 한 건 확정(Enter)
    p.locator("tbody tr").first.click()
    key = p.evaluate("S.sel")
    p.locator("#d-acct").fill("소모품비")
    p.keyboard.press("Enter")
    assert p.evaluate(f"S.reviewed.has({key!r})")
    assert p.evaluate(f"S.rows.find(r => r.key === {key!r}).chosen") == "(판)소모품비"   # 맨 위 그 계정 이름 그대로(네 번째 써 보기 높음)

    # '소모품'(172 자산 계정과 이름이 같음)은 목록이 열리면 맨 위(비용 계정)를 미리 밝혀 두고, 첫 Enter 에 그 계정을 넣기만 한다(확정은 한 번 더 Enter)
    _settled(screen)
    nxt = p.evaluate("(() => { const r = visible().find(x => !S.reviewed.has(x.key) && !x.exclude); S.sel = r.key; renderDapji(); return r.key; })()")
    _settled(screen)
    p.locator("#d-acct").fill("소모품")
    lit = p.evaluate("(() => { const o = document.querySelector('#acpop .ao[aria-selected=true]'); return o ? o.textContent : ''; })()")
    assert "소모품비" in lit                                                    # 여덟 번째 써 보기 낮음 — 첫 줄을 미리 밝힌다
    p.keyboard.press("Enter")
    assert not p.evaluate(f"S.reviewed.has({nxt!r})") and p.locator("#d-acct").input_value() == "(판)소모품비"

    # 일괄은 체크한 건만 — 체크가 없으면 일괄 단추가 없다
    assert p.locator(".bulk button", has_text="올리지 않음").count() == 0
    # 머리 칸으로 보이는 건 모두 고르기 → 업로드 제외 → '업로드 제외' 보기에서 골라 풀기
    n = p.evaluate("visible().filter(r => !r.exclude).length")
    p.get_by_label("보이는 건 모두 고르기").check()
    p.locator(".bulk button", has_text="올리지 않음").click()
    p.locator(".veil .btn-pri").click()
    assert p.evaluate("visible().every(r => r.exclude)") and p.evaluate("S.checked.size") == 0   # 바꾼 뒤 고르기는 풀린다
    expect(p.locator("#save")).to_contain_text("저장됨")
    assert _sheet_cells(screen, "올리지 않음").count("예") == n
    p.locator("button.chip", has_text="올리지 않음").click()
    p.get_by_label("보이는 건 모두 고르기").check()
    p.locator(".bulk button", has_text="올리지 않음 풀기").click()
    p.locator(".veil .btn-pri").click()
    expect(p.locator("#save")).to_contain_text("저장됨")
    assert _sheet_cells(screen, "올리지 않음").count("예") == 0

    # 찾기 → 찾기 지우기 → 다른 수임처로 → 두 줄만 체크(Shift 로 사이까지) → 'N건 확정'('추천'을 붙이지 않는다) → 계정 바꾸기는 고른 건만
    p.locator("button.chip", has_text="전체").click()
    p.locator("#gfind").fill("꽃")
    p.wait_for_function("() => visible().length === 1")
    p.locator(".bulk button", has_text="찾기 지우기").click()
    p.evaluate("pickClient('가나상사'); S.chip = 'all'; renderDapji()")
    p.wait_for_function("() => visible().length > 2 && visible().every(r => r.client === '가나상사')")
    boxes = p.locator("tbody tr input.pick")
    boxes.nth(0).check()
    boxes.nth(2).click(modifiers=["Shift"])
    picked = p.evaluate("[...S.checked]")
    assert picked == p.evaluate("visible().slice(0, 3).map(r => r.key)")
    if p.locator(".bulk button.btn-pri").count():
        label = p.locator(".bulk button.btn-pri").inner_text()
        assert label.endswith("건 확정") and "추천" not in label
    p.locator(".bulk button", has_text="계정 바꾸기").click()
    p.locator("#bulk-acct").fill("(판)도서인쇄비")
    p.locator(".veil .btn-pri").click()
    changed = p.evaluate("S.rows.filter(r => r.chosen === '(판)도서인쇄비' && rowState(r) === 'done').map(r => r.key)")
    assert sorted(changed) == sorted(picked)                                   # 체크한 3건만


def test_problem_row_is_marked_and_finish_jumps_to_it(screen):
    _prepare(screen)
    path = screen.base.joinpath(*SHEET)
    wb = openpyxl.load_workbook(path)
    ws = wb["전표검토"]
    head = [c.value for c in ws[1]]
    ws.cell(3, head.index("확정 계정") + 1).value = "262"                  # 대변 쪽 계정을 엑셀에서 적었다
    wb.save(path)
    _open(screen, "dapji")
    p = screen.page
    expect(p.locator(".chip.fix")).to_contain_text("고칠 곳 1건")
    p.get_by_role("button", name="업로드본 만들기").first.click()
    expect(p.locator(".veil")).to_contain_text("먼저 고칠 곳이 1건")
    p.get_by_role("button", name="첫 건으로 이동").click()
    assert p.evaluate("document.activeElement.id") == "d-acct"
    assert p.evaluate("S.rows.find(r => r.key === S.sel).chosen") == "262"
    expect(p.locator(".detail .warnbox")).to_contain_text("대변 쪽 계정")


def test_finish_makes_the_upload(screen):
    _prepare(screen)
    _open(screen, "dapji")
    p = screen.page
    c0 = p.evaluate("S.client")
    p.get_by_role("button", name="업로드본 만들기").first.click()
    p.locator(".veil [data-make]").click()                                    # '그대로 만들기' 또는 '만들기'
    expect(p.locator(".veil")).to_contain_text("업로드본을 만들었습니다", timeout=20000)
    # 그 수임처 건이 다 빠졌으면 뒤 화면은 그 수임처 작업 화면(④) — 말없이 다른 수임처 전표 검토로 바뀌었다(아홉 번째 써 보기 중간).
    # 남은 건이 있으면 보던 전표 검토 그대로(여덟 번째 써 보기 낮음)
    route, sel = p.evaluate("[S.route, S.cSel]")
    assert route == "dapji" or (route == "work" and sel == c0)
    p.locator(".veil").get_by_role("button", name="업로드본 목록 보기").click()
    _settled(screen)
    assert p.evaluate("S.route") == "uploads"
    assert list(screen.base.joinpath("4_업로드본").rglob("*.xls"))


def test_missing_folder_and_duplicate_file(screen, tmp_path):
    _prepare(screen)
    p = screen.page
    again = tmp_path / "다시" / "11월.xlsx"                                  # 넣어 둔 파일을 또 넣는다
    again.parent.mkdir()
    shutil.copy(next(screen.base.joinpath("1_받은자료", "다온인쇄").glob("*.xlsx")), again)
    shutil.rmtree(screen.base / "1_받은자료" / "가나상사")                   # 탐색기에서 지웠다
    _open(screen, "clients")
    expect(p.locator("tbody")).to_contain_text("폴더 없음")
    _go(screen, "client", "S.cSel = '가나상사'")
    _assert_not_broken(screen, "폴더 없는 수임처 상세")
    p.get_by_role("button", name="폴더 다시 만들기").click()
    expect(p.locator("#float-note")).to_contain_text("다시 만들었습니다")   # 상세 창의 짧은 결과는 떠 있는 알림(열한 번째 써 보기 중간)
    assert (screen.base / "1_받은자료" / "가나상사").is_dir()

    _go(screen, "client", "S.cSel = '다온인쇄'")
    p.locator("section.card", has=p.locator("h3", has_text=re.compile(r"^받은자료"))).locator("input[type=file]").set_input_files(str(again))      # '처리 전 파일'의 파일 넣기
    expect(p.locator(".veil").last).to_contain_text("이미 있는 자료와 겹칩니다")
    p.get_by_role("button", name="넣지 않기").click()
    expect(p.locator("#banner-wrap")).to_contain_text("넣지 않았습니다")
    assert len(list(screen.base.joinpath("1_받은자료", "다온인쇄").glob("*.xlsx"))) == 1


def test_old_program_is_told_in_korean(screen, monkeypatch):
    from kafa.screen import actions
    real = actions.client_detail
    monkeypatch.setattr(actions, "client_detail",
                        lambda ctx, name: {k: v for k, v in real(ctx, name).items() if k != "info_fields"})
    _open(screen, "clients")
    screen.page.evaluate("S.cSel = '가나상사'; go('client')")
    expect(screen.page.locator("#banner-wrap")).to_contain_text("옛 버전")
    assert screen.page.evaluate("S.route") == "clients"


def test_client_account_is_added_and_offered_only_for_that_client(screen):
    _prepare(screen)
    p = screen.page
    _open(screen, "clients")
    _go(screen, "client", "S.cSel = '가나상사'")
    p.locator(".cl-veil .cl-tabs [data-tab=accounts]").click()
    p.get_by_role("button", name="계정 추가").click()
    p.get_by_label("계정 이름").fill("촬영비")
    p.get_by_label("계정 코드").fill("810")
    p.locator(".veil").last.locator(".btn-pri").click()
    expect(p.locator("#float-note")).to_contain_text("추가했습니다")      # 짧은 결과는 떠 있는 알림 하나로(열 번째 써 보기 중간)
    panel = p.locator(".cl-veil [data-panel=accounts]")
    expect(panel).to_contain_text("직접 추가한 계정 1개")
    expect(panel.locator("table.wgrid tbody tr", has_text="(판)촬영비")).to_contain_text("810")
    _go(screen, "dapji")
    for client, has in (("가나상사", True), ("다온인쇄", False)):
        p.evaluate(f"pickClient({client!r}); S.chip = 'all'; renderDapji()")
        key = p.evaluate(f"S.rows.find(r => r.client === {client!r}).key")
        box = p.locator(f'tbody tr[data-key="{key}"] input.acct')
        box.fill("촬영")
        expect(p.locator("#acpop")).to_be_visible()
        if has:
            expect(p.locator("#acpop .ao").first).to_contain_text("810")
            expect(p.locator("#acpop .ao").first).to_contain_text("(판)촬영비")
        else:
            expect(p.locator("#acpop")).to_contain_text("맞는 계정이 없습니다")
        box.press("Escape")
        expect(p.locator("#acpop")).to_be_hidden()


def test_account_box_finds_by_code_prefix_and_name(screen):
    """확정 계정 칸: 5 → 5로 시작하는 코드, 52 → 52로 시작하는 코드(코드 순). 글자면 이름 일부. ↑↓ · Enter 로 넣는다."""
    _prepare(screen)
    p = screen.page
    _open(screen, "dapji")
    p.locator("button.chip", has_text="전체").click()
    box = p.locator("tbody input.acct:not([disabled])").first
    box.click()
    box.fill("5")
    expect(p.locator("#acpop")).to_be_visible()
    codes = p.locator("#acpop .ao .ac").all_inner_texts()
    assert codes and all(c.startswith("5") for c in codes)
    assert codes == sorted(codes, key=int)
    box.fill("52")
    codes = p.locator("#acpop .ao .ac").all_inner_texts()
    assert codes and all(c.startswith("52") for c in codes)
    # 줄 사이 구분선 · 본문 크기(열 번째 써 보기 낮음: 목록 글자가 작았다) — 줄은 낮게
    look = p.evaluate("(() => { const o = document.querySelector('#acpop .ao'); const cs = getComputedStyle(o);"
                      " return [cs.borderBottomStyle, parseFloat(cs.fontSize), o.getBoundingClientRect().height, parseFloat(getComputedStyle(document.body).fontSize)]; })()")
    assert look[0] == "solid" and look[1] == look[3] and look[2] <= 34, look
    box.fill("복리후생")
    names = p.locator("#acpop .ao .an").all_inner_texts()
    assert names and all("복리후생" in n for n in names)
    expect(p.locator("#acpop .ao").first).to_have_attribute("aria-selected", "true")   # 글자로 찾으면 첫 줄을 미리 밝힌다(여덟 번째 써 보기 낮음)
    box.press("ArrowDown")
    box.press("ArrowUp")
    expect(p.locator("#acpop .ao").first).to_have_attribute("aria-selected", "true")
    picked = names[0]
    box.press("Enter")                                   # 목록에서 고른 Enter 는 넣기만 — 다음 줄로 가지 않는다
    expect(p.locator("#acpop")).to_be_hidden()
    assert box.input_value() == picked
    assert p.evaluate("document.activeElement === document.querySelector('tbody input.acct:not([disabled])')")
    key = p.evaluate("document.querySelector('tbody input.acct:not([disabled])').closest('tr').dataset.key")
    assert p.evaluate(f"S.rows.find(r => r.key === {key!r}).chosen") == picked


def _fake_updates(s):
    """새 버전이 있다고 하는 가짜 업데이터 · 다시 시작(진짜로 끄지 않는다 — 화면이 다시 붙는 것만 본다)."""
    from kafa import update as up

    class Fake:
        applied = 0
        version = staticmethod(lambda root=None: {"commit": "abc1234", "date": "2026-12-06"})
        last_update = staticmethod(up.last_update)
        record = staticmethod(up.record)

        def check(self, root=None, **kw):
            return up.UpdateInfo(state="available", behind=2, subjects=["가 고침", "나 고침"])

        def apply(self, root=None, **kw):
            Fake.applied += 1
            return up.UpdateInfo(state="updated", subjects=["가 고침", "나 고침"])
    restarted = []

    def restart():                     # 다시 뜬 프로그램은 업데이트 없이 켜진다(--no-update) — 이 프로그램이 받은 기록이 없다
        restarted.append(1)
        s.ctx.update_info = None
    s.ctx.updater = Fake()
    s.ctx.code_version = {"commit": "abc1234", "date": "2026-12-06"}
    s.ctx.update_latest = Fake().check()
    s.ctx.restart = restart
    return Fake, restarted


def test_updates_itself_when_idle_and_waits_while_working(screen):
    fake, restarted = _fake_updates(screen)
    p = screen.page
    _open(screen, "home")
    expect(p.locator('.rail-b[data-rail="u"] .dot')).to_have_count(1)          # 왼쪽 막대 '업데이트'에 파란 점
    p.locator('.rail-b[data-rail="u"]').click()                                # 누르면 옆 작은 창에 단추
    expect(p.locator(".upd button")).to_contain_text("새 버전 업데이트")
    p.evaluate("S.busy = true; S.lastTick = 0; updateTick()")                # 일하는 중 — 미룬다(단추에만 보임)
    p.wait_for_timeout(500)
    expect(p.locator(".upd button")).to_contain_text("새 버전 업데이트")
    assert p.locator("#update-bar").count() == 0 and "새 버전" not in _banner(screen)   # 화면 위에 따로 알리지 않는다
    assert fake.applied == 0
    p.evaluate("S.busy = false; S.lastInput = 0; S.lastTick = 0; updateTick()")   # 3분 넘게 손대지 않음 — 저절로
    expect(p.locator("#banner-wrap")).to_contain_text("새 버전으로 업데이트했습니다 (2가지)", timeout=15000)
    assert fake.applied == 1 and restarted == [1]


def test_stale_program_restarts_instead_of_import_error(screen, monkeypatch):
    from kafa.screen import actions
    _, restarted = _fake_updates(screen)
    screen.ctx.update_latest = None
    screen.ctx.code_version = {"commit": "old0000", "date": "2026-12-05"}     # 파일은 새것 · 프로그램은 옛것
    _open(screen, "home")
    expect(screen.page.locator("#vh")).to_be_visible()
    for _ in range(50):                                                    # 화면을 열면 저절로 다시 시작한다
        if restarted:
            break
        screen.page.wait_for_timeout(100)
    assert restarted


def test_update_at_start_restarts_and_then_says_what_changed(screen):
    """켜질 때 받은 업데이트(같은 프로그램 안) — 커밋은 같아 보여도 다시 시작하고, 다시 뜬 화면이 무엇이 바뀌었는지 알린다.
    전에는 다시 시작하지 않아 전표 검토가 '처리 중 문제가 생겼습니다(ImportError)'로 막혔다(2026-12-13 아버님 PC)."""
    from kafa import update as up
    _, restarted = _fake_updates(screen)
    screen.ctx.update_latest = None
    screen.ctx.update_info = up.UpdateInfo(state="updated", subjects=["전표확정 건을 따로 보기"])
    _open(screen, "home")
    expect(screen.page.locator("#banner-wrap")).to_contain_text("새 버전으로 업데이트했습니다 (1가지)", timeout=15000)
    assert restarted == [1]


def test_code_help_and_registering_an_unknown_code(screen):
    """위하고가 수임처 계정을 숫자(810)로 채운 행 — 고칠 곳으로 가서 이름을 넣어 등록하면 풀린다. F2 코드도움으로 고르기."""
    _prepare(screen)
    path = screen.base.joinpath(*SHEET)
    wb = openpyxl.load_workbook(path)
    ws = wb["전표검토"]
    head = [c.value for c in ws[1]]
    client = ws.cell(2, head.index("수임처") + 1).value
    ws.cell(2, head.index("확정 계정") + 1).value = "810"
    wb.save(path)
    _open(screen, "dapji")
    p = screen.page
    p.get_by_role("button", name="업로드본 만들기").first.click()
    p.get_by_role("button", name="첫 건으로 이동").click()
    assert p.evaluate("document.activeElement.id") == "d-reg"                # 등록 칸으로
    p.keyboard.type("촬영비")
    p.get_by_role("button", name="이 수임처 계정으로 등록").click()
    expect(p.locator("#banner-wrap")).to_contain_text("등록했습니다")
    expect(p.locator(".chip.fix")).to_have_count(0)                         # 다시 읽은 전표 검토에 고칠 곳이 없다
    assert p.evaluate(f"S.rows.filter(r => r.client === {client!r} && r.chosen === '(판)촬영비').length") == 1

    # 다른 건에서 F2 → 코드도움 → 찾기 → 고르기
    p.locator("button.chip", has_text="전체").click()
    p.locator("tbody tr").nth(2).click()
    p.locator("#d-acct").focus()
    p.keyboard.press("F2")
    expect(p.locator(".veil")).to_contain_text("계정과목 코드도움")
    p.keyboard.type("830")
    p.keyboard.press("Enter")
    expect(p.locator("#d-acct")).to_have_value("(판)소모품비")


def test_accounts_screen_lists_and_filters(screen):
    """기본 계정과목은 설정 안에(2026-12-17 사용자 — 관리에 '계정과목' 탭을 따로 두지 않는다). 예전 주소 #accounts 는 그 칸으로."""
    _open(screen, "accounts")
    p = screen.page
    expect(p.locator("#vh h1")).to_have_text("설정")
    box = p.locator("#set-accts")
    expect(box.locator("h2")).to_have_text("기본 계정과목")
    box.get_by_label("계정 찾기").fill("복리후생")
    expect(box.locator(".acct-t tbody")).to_contain_text("(판)복리후생비")
    box.locator(".chips button", has_text="판관비").click()
    codes = box.locator(".acct-t tbody tr").evaluate_all("rs => rs.map(r => r.dataset.code)")
    assert codes and all(c.startswith("8") for c in codes)
    p.locator('.rail-b[data-rail="m"]').click()
    expect(p.locator(".rail-pop")).not_to_contain_text("계정과목")              # 관리 메뉴엔 없다
    p.keyboard.press("Escape")
    _go(screen, "client", "S.cSel = '가나상사'")                               # 수임처 계정표는 수임처 상세에서
    p.locator(".cl-veil .cl-tabs [data-tab=accounts]").click()                # 왼쪽 메뉴 › 계정과목 — 그 자리의 표
    panel = p.locator(".cl-veil [data-panel=accounts]")
    expect(panel.locator("table.wgrid tbody tr").first).to_be_visible()
    expect(panel.locator("table.wgrid tbody")).to_contain_text("복리후생비")
    assert not screen.errors, screen.errors


def test_typing_a_code_and_enter_fills_the_name_and_moves_down(screen):
    """확정 계정 칸에 코드를 치고 Enter — 그 코드의 계정 이름이 들어가고 다음 줄 확정 계정 칸으로."""
    _prepare(screen)
    _open(screen, "dapji")
    p = screen.page
    p.locator("button.chip", has_text="전체").click()
    first, second = p.locator("tbody tr input.acct").nth(0), p.locator("tbody tr input.acct").nth(1)
    first.click()
    first.fill("830")
    p.keyboard.press("Enter")
    expect(first).to_have_value("(판)소모품비")
    assert p.evaluate("document.activeElement === document.querySelectorAll('tbody tr input.acct')[1]")
    keys = p.evaluate("visible().map(r => r.key)")
    assert p.evaluate("S.sel") == keys[1]                                    # 다음 줄이 골라졌다
    second.fill("810")                                                       # 계정표에 없는 코드(회사설정 칸) — 그 자리에
    p.keyboard.press("Enter")
    expect(p.locator("#banner-wrap")).to_contain_text("계정표에 없습니다")
    assert p.evaluate("document.activeElement === document.querySelectorAll('tbody tr input.acct')[1]")
    second.fill("811")
    p.keyboard.press("Enter")
    expect(second).to_have_value("(판)복리후생비")
    expect(p.locator("#save")).to_contain_text("저장됨")
    cells = _sheet_cells(screen, "확정 계정")
    assert "(판)소모품비" in cells and "(판)복리후생비" in cells

    # 상세 칸에 코드 + Enter(확정)
    p.locator("tbody tr").nth(3).click()
    p.locator("#d-acct").fill("826")
    key = p.evaluate("S.sel")
    p.keyboard.press("Enter")
    assert p.evaluate(f"S.rows.find(r => r.key === {key!r}).chosen") == "(판)도서인쇄비"
    assert p.evaluate(f"S.reviewed.has({key!r})")


def test_home_todo_list_and_progress_board(screen):
    """홈(2026-12-14 개편): 먼저 할 것 · 한꺼번에 할 일 · 다가오는 신고(오른쪽 업무 비서 칸), 아래 수임처 보드(단계별 칸 · 카드마다 다음 할 일).
    '수임처별로 보기'는 그대로 진행표."""
    _prepare(screen)
    _open(screen, "home")
    p = screen.page
    expect(p.locator("#vh h1")).to_have_text("오늘 할 일")
    p.locator("#vh select.pick-sel").select_option("2026-11")                 # 가짜 자료의 달
    _settled(screen)
    expect(p.locator(".todo-card")).to_contain_text("부가세")                    # 다음 부가세 신고 준비
    expect(p.locator("aside.asst .asst-list")).to_contain_text("원천세")              # 다가오는 신고는 업무 비서 칸 목록에
    expect(p.locator(".batch-strip")).to_contain_text(re.compile(r"간편결제\([^)·]+\) 1건"))   # 한꺼번에 할 일 — 한 줄 띠(그 건의 결제수단만)
    review = p.locator(".bcol[data-col=review]")
    expect(review.locator(".bcard[data-client='가나상사']")).to_contain_text("계정 없음")
    p.get_by_role("button", name="수임처별로 보기").first.click()
    table = p.locator(".veil .prog-t")
    expect(table).to_contain_text("전표 검토 — 6건 남음(계정 없음 5 · 추천 검토 1)")   # 카드 · 할 일과 같은 꼴(다섯 번째 써 보기 낮음)
    assert table.locator(".mo").count() >= 3                                   # 신고에 들어가는 달 칸
    assert table.locator("input[type=checkbox]").first.is_disabled()        # 업로드본 전에는 표시할 수 없다
    p.get_by_role("button", name="닫기").click()
    _settled(screen)
    # 카드의 단추 = 그 곳의 다음 할 일 — 검토 계속은 그 수임처의 한 건씩 보기
    p.locator(".bcol[data-col=review] .bcard[data-client='가나상사']").get_by_role("button", name="검토 계속").click()
    _settled(screen)
    expect(p.locator("#vh h1")).to_have_text("가나상사 · 전표 검토")
    expect(p.locator(".queue .q")).to_have_count(screen.page.evaluate("visible().length"))
    expect(p.locator(".detail.one #d-acct")).to_be_visible()
    expect(p.locator("#vh .crumb")).to_contain_text("가나상사")
    # 간편결제 건 — 그 자리에서 이 건만의 보낼 글, 글 안에서 화살표는 줄 이동(다른 건으로 넘어가지 않는다)
    p.locator(".queue .q", has_text="네이버파이낸셜").click()
    box = p.locator(".detail.one .ask-in textarea")
    expect(box).to_contain_text("39,000원")
    key = p.evaluate("S.sel")
    p.locator(".detail.one .ask-in summary").click()                         # 보낼 글은 접혀 있다(다섯 번째 써 보기 중간)
    box.click()
    box.press("ArrowUp")
    assert p.evaluate("S.sel") == key
    # '표로 보기' — 그 수임처 건만(모든 수임처 보기는 없다), 수임처 칸에 'null' 이 찍히지 않는다
    p.get_by_role("button", name="표로 보기").click()
    assert p.locator("tbody tr[data-key]").count() > 0 and p.locator(".queue").count() == 0
    assert "null" not in p.locator("tbody").inner_text()
    assert p.evaluate("[...new Set(visible().map(r => r.client))]") == ["가나상사"]
    assert p.locator("#cs option", has_text="모든 수임처").count() == 0


def test_home_marks_uploaded_clients_done(screen):
    from kafa.desk import finish
    _prepare(screen)
    finish(screen.base)                                                       # 업로드본까지
    _open(screen, "home")
    p = screen.page
    p.locator("#vh select.pick-sel").select_option("2026-11")
    _settled(screen)
    ready = p.locator(".bcol[data-col=ready]")
    expect(ready.locator(".bcard")).to_have_count(2)
    ready.locator(".bcard").first.get_by_role("button", name="위하고에 올렸음 표시").click()
    p.locator(".veil .btn-pri").click()
    _settled(screen)
    expect(p.locator(".bcol[data-col=done] .bcard")).to_have_count(1)
    p.locator(".bcol[data-col=ready] .bcard").first.get_by_role("button", name="위하고에 올렸음 표시").click()
    p.locator(".veil .btn-pri").click()
    _settled(screen)
    expect(p.locator(".todo-card")).to_contain_text("일을 모두 마쳤습니다")          # 신고 · 설정 안내는 남아도
    expect(p.locator(".board-h .big-n")).to_have_text("2")


def test_client_work_screen_and_manage_tabs(screen):
    """수임처 작업(그 달 4칸) · 위 띠의 지금 위치 · 관리 탭(수임처 · 설정 · 휴지통)."""
    p = screen.page
    _open(screen, "home")
    p.locator(".bcard[data-client='가나상사'] .nm").click()
    _settled(screen)
    expect(p.locator("#vh h1")).to_have_text("가나상사")
    steps = p.locator(".steps-w > li")
    expect(steps).to_have_count(4)
    expect(steps.nth(0)).to_have_class(re.compile(r"\bdone\b"))                # 넣은 파일이 있다
    expect(steps.nth(1)).to_have_class(re.compile(r"\bnow\b"))                 # 처리하기 차례
    expect(steps.nth(1)).to_contain_text("다른 수임처는 그대로")
    expect(steps.nth(3).get_by_role("button", name="업로드본 만들기")).to_be_disabled()
    expect(p.locator("#vh .crumb")).to_have_count(0)                          # 한 단계 화면은 큰 제목과 같은 말이라 비운다 · '홈'은 쓰지 않는다 — 왼쪽 K 단추가 홈(2026-12-23)
    assert p.locator("#nav .brand .ic").inner_text().strip() == "K"
    p.locator("#nav").get_by_role("button", name="관리").click()               # 왼쪽 막대 '관리' → 옆 작은 창의 메뉴
    expect(p.locator(".rail-pop")).to_be_visible()
    p.locator(".rail-pop").get_by_role("menuitem", name=re.compile("^수임처")).click()   # 대행사 조회 설명에 '수임처에 확인 요청'이 들어가(열 번째 써 보기 낮음) 앞에서 맞춘다
    _settled(screen)
    expect(p.locator(".rail-pop")).to_have_count(0)
    expect(p.locator("#subnav button[aria-current=page]")).to_have_text("수임처")
    p.locator("#subnav").get_by_role("button", name="설정").click()
    _settled(screen)
    expect(p.locator("#vh h1")).to_have_text("설정")
    p.get_by_label("사무실 이름").fill("합성 세무회계")
    p.get_by_label("사무실 이름").press("Enter")
    expect(p.locator("#float-note")).to_contain_text("합성 세무회계")          # 설정의 짧은 성공 알림은 떠 있는 알림(여덟 번째 써 보기 낮음)
    expect(p.locator("#subnav")).not_to_contain_text("계정과목")              # 기본 계정과목은 설정 안에(2026-12-17)
    expect(p.locator("#set-accts h2")).to_have_text("기본 계정과목")
    p.locator("#subnav").get_by_role("button", name="휴지통").click()
    _settled(screen)
    expect(p.locator("#vh h1")).to_have_text("휴지통")
    p.locator("#nav .brand").click()
    _settled(screen)
    expect(p.locator("#vh h1")).to_have_text("오늘 할 일")


def test_home_first_run_without_clients(tmp_path, browser):
    """처음 — 수임처가 하나도 없으면 '모두 마쳤습니다'가 아니라 처음 시작 안내."""
    import threading
    from kafa.screen.server import make_server
    srv = make_server(tmp_path / "kafa", port=0, opener=lambda p: None)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    page = browser.new_page(viewport={"width": 1440, "height": 860})
    try:
        page.goto(f"http://127.0.0.1:{srv.server_address[1]}/#home")
        expect(page.locator(".todo-card")).to_contain_text("처음 시작하시면")
        expect(page.locator(".todo-card")).not_to_contain_text("모두 마쳤습니다")
    finally:
        page.close()
        srv.shutdown()
        srv.server_close()

def test_pg_client_request_bundle(screen):
    """네이버페이 등은 카드번호로 조회할 수 없다 — 수임처마다 보낼 글 · 엑셀을 만든다(그 수임처 건만)."""
    _prepare(screen)
    _open(screen, "pg")
    p = screen.page
    expect(p.locator("#view")).to_contain_text("수임처에 물어볼 결제 1건(1곳)")
    p.get_by_role("button", name="수임처에 확인 요청으로").click()
    _settled(screen)
    card = p.locator("section[data-ask='가나상사']")
    expect(card).to_contain_text("네이버페이")                              # 회사 이름(네이버파이낸셜)이 아니라 앱 이름
    expect(card).to_contain_text("39,000")
    assert p.locator("section[data-ask]").count() == 1                      # 다온인쇄의 토스 · 이니시스는 카드번호로 조회
    msg = card.locator("textarea").input_value()
    assert "11월 8일 39,000원" in msg and "pay.naver.com" in msg and "다온인쇄" not in msg
    card.get_by_role("button", name="보낼 글 복사").click()
    # 복사가 안 되면(시험 브라우저) 다른 복사 단추처럼 가운데 창(열 번째 써 보기 낮음)
    fb = p.locator(".veil", has_text="자동으로 복사하지 못했습니다")
    expect(card.locator("button", has_text="복사했습니다").or_(fb)).to_be_visible()
    if fb.count():
        expect(fb.locator("textarea")).to_have_value(msg)
        fb.get_by_role("button", name="닫기").click()
    card.get_by_role("button", name="자료요청서 엑셀 만들기").click()   # 어디서나 한 이름(열한 번째 써 보기 낮음)
    expect(p.locator("#banner-wrap")).to_contain_text("자료요청_가나상사_")
    assert list((screen.base / "5_대행사조회" / "자료요청").glob("자료요청_가나상사_*.xlsx"))
    p.get_by_label("계정을 정한 건도 포함(확정했거나 직접 고른 건)").check()
    _settled(screen)
    expect(p.locator("section[data-ask='가나상사']")).to_be_visible()
    assert not screen.errors, screen.errors


def _fake_lookup(screen, monkeypatch):
    """진짜 브라우저 · 대행사 화면 대신 정해 둔 답 — 합성 카드번호로 합성상점이 나온다."""
    from kafa.lookup import pg_auto
    from tests.test_pg_auto import HIT, FakeDriver, FakeSession
    real = pg_auto._cfg
    monkeypatch.setattr(pg_auto, "_cfg", lambda cd=None: {**real(cd), "wait_auto_seconds": 0.3, "wait_human_seconds": 0.3})
    screen.ctx.pg_session = FakeSession
    screen.ctx.pg_drivers = {"toss": FakeDriver({"9410000000091111": HIT}),
                             "inicis": FakeDriver({}, name="inicis", auto=False)}


def test_review_pg_row_registers_a_card_then_looks_it_up(screen, monkeypatch):
    """전표 검토 상세에서 결제대행사 건 → 카드 등록하고 조회 → 찾은 가게가 근거 · 메모에."""
    _prepare(screen)
    _fake_lookup(screen, monkeypatch)
    _review(screen, "다온인쇄")
    p = screen.page
    expect(p.locator("#pg-chip")).to_have_text("대행사 조회 2건 →")
    p.locator("tbody tr", has_text="토스페이먼츠").click()
    box = p.locator("#pg-box")
    expect(box).to_contain_text("결제대행사(토스페이먼츠) 건")
    box.get_by_role("button", name="카드 등록하고 조회").click()
    veil = p.locator(".veil")
    expect(veil.locator("h2")).to_have_text("사업용 카드 — 다온인쇄")
    veil.get_by_label("카드번호").fill("9410-0000-0009-1111")
    veil.get_by_role("button", name="카드 등록", exact=True).click()
    expect(veil).to_contain_text("9410-****-****-1111")
    veil.get_by_role("button", name="닫기").click()
    expect(p.locator("#banner-wrap")).to_contain_text("대행사 조회가 끝났습니다", timeout=15000)
    expect(p.locator("#pg-box")).to_contain_text("합성상점")
    assert "[대행사 조회 토스페이먼츠] 합성상점 · 합성상품" in _sheet_cells(screen, "메모")
    expect(p.locator("#pg-chip")).to_have_text("대행사 조회 1건 →")           # 이니시스 한 건 남음
    p.locator("#pg-chip").click()
    expect(p.locator(".veil h2")).to_contain_text("대행사 조회 1건")
    p.locator(".veil").get_by_role("button", name="취소").click()
    assert not screen.errors, screen.errors


def test_review_app_order_row_goes_to_client_request(screen):
    _prepare(screen)
    _open(screen, "dapji")
    p = screen.page
    p.locator("tbody tr", has_text="네이버파이낸셜").click()
    p.locator("#pg-box").get_by_role("button", name="수임처에 확인 요청 →").click()
    _settled(screen)
    expect(p.locator("section[data-ask='가나상사']")).to_contain_text("네이버페이")
    assert not screen.errors, screen.errors


def test_client_detail_and_pg_screen_register_cards(screen):
    _prepare(screen)
    _open(screen, "home")
    _go(screen, "client", "S.cSel = '가나상사'")
    p = screen.page
    p.locator(".cl-veil .cl-tabs [data-tab=cards]").click()
    sec = p.locator(".cl-veil [data-panel=cards]")
    expect(sec).to_contain_text("등록된 카드가 없습니다")
    sec.get_by_role("button", name="카드 등록").click()
    veil = p.locator(".veil").last                                            # 수임처 상세 모달 위의 카드 창
    veil.get_by_label("카드번호").fill("9410000000091111")
    veil.get_by_label("카드번호").press("Enter")                              # Enter 로도 등록
    expect(veil).to_contain_text("9410-****-****-1111")
    veil.get_by_role("button", name="닫기").click()
    _settled(screen)
    expect(p.locator(".cl-veil [data-panel=cards]")).to_contain_text("9410-****-****-1111")   # 다시 그려도 카드 표 그대로
    _go(screen, "pg")
    p.get_by_role("button", name="다온인쇄 카드 등록").click()               # 카드 없는 수임처는 대행사 조회에서 바로
    expect(p.locator(".veil h2")).to_have_text("사업용 카드 — 다온인쇄")
    p.locator(".veil").get_by_role("button", name="닫기").click()
    p.locator("#vh").get_by_role("button", name="카드 등록").click()          # 수임처를 골라 등록
    veil = p.locator(".veil")                                                # 수임처는 표에서 고른다(찾기 칸으로 거르기)
    expect(veil.locator(".mgrid tr.on")).to_have_count(0)                    # 모든 수임처를 보는 중이면 짐작해 고르지 않는다(열 번째 써 보기 중간)
    expect(veil).to_contain_text("카드를 넣을 수임처를 먼저 고르세요")
    veil.get_by_label("수임처 찾기").fill("가나")
    expect(veil.locator(".mgrid").first.locator("tbody tr")).to_have_count(1)
    veil.locator(".mgrid tbody tr", has_text="가나상사").click()
    expect(veil.locator("h2")).to_have_text("사업용 카드 — 가나상사")
    expect(veil).to_contain_text("9410-****-****-1111")
    veil.get_by_label("카드 찾기 — 번호 끝자리 · 카드 이름").fill("2222")    # 카드 목록도 찾기
    expect(veil).to_contain_text("찾는 것이 없습니다")
    p.locator(".veil").get_by_role("button", name="닫기").click()
    assert not screen.errors, screen.errors


def test_cards_dialog_takes_many_numbers_at_once(screen):
    _prepare(screen)
    _open(screen, "pg")
    p = screen.page
    p.get_by_role("button", name="다온인쇄 카드 등록").click()
    veil = p.locator(".veil")
    veil.locator("summary", has_text="여러 장 한꺼번에").click()
    veil.get_by_label("여러 장 붙여넣기").fill("9410-0000-0000-1111 신한 법인\n9410-0000-0000-2222 국민 체크\n9410-0000-0000-1111")
    veil.get_by_role("button", name="붙여넣은 번호 등록").click()
    expect(veil.locator("p.note[role=status]")).to_contain_text("카드 2장을 등록했습니다 — 이미 있는 1장은 건너뜀")
    expect(veil).to_contain_text("9410-****-****-2222")
    veil.get_by_role("button", name="닫기").click()
    _settled(screen)
    assert "카드번호가 없는 수임처" not in p.locator("#view").inner_text()
    assert not screen.errors, screen.errors


def test_agent_without_a_driver_offers_its_lookup_page(screen):
    """조회기가 없는 대행사(KCP — 승인번호가 필요) — 대행사 조회에 건수, 전표 검토 상세에 '조회 화면 열기'."""
    _prepare(screen)
    opened = []
    screen.ctx.opener = opened.append
    _open(screen, "pg")
    p = screen.page
    expect(p.locator("#view")).to_contain_text("프로그램이 조회하지 못하는 대행사 건 1건")
    _go(screen, "dapji", "S.client='다온인쇄'; S.one=false")
    p.locator("tbody tr", has_text="엔에이치엔케이씨피").click()
    box = p.locator("#pg-box")
    expect(box).to_contain_text("결제대행사(KCP) 건")
    expect(box).to_contain_text("승인번호")
    box.get_by_role("button", name="조회 화면 열기 ↗").click()
    p.wait_for_timeout(300)
    assert opened == ["https://www.kcp.co.kr/viewPaymentParent/viewPayment/"]
    # 2026-12-20 대행사 조회 확장 2단계 — 넣을 값(결제일 · 금액)과 승인번호 칸, 찾은 가게 적기
    expect(box).to_contain_text("넣을 값: 결제일")
    ap = box.get_by_label("승인번호(카드사 앱 · 이용내역)")
    ap.fill("1234 5678")
    ap.press("Enter")
    expect(box.locator(".near-mark")).to_contain_text("적었습니다")          # 띠 대신 칸 옆 짧은 표시 — 커서는 계정 칸으로(여덟 번째 써 보기 낮음)
    assert p.evaluate("document.activeElement.id") == "d-acct"
    expect(ap).to_have_value("12345678")
    box.get_by_role("button", name="찾은 가게 적기").click()
    veil = p.locator(".veil")
    veil.get_by_label("찾은 가게").fill("합성가게")
    veil.get_by_role("button", name="적기").click()
    expect(p.locator("#pg-box")).to_contain_text("직접 찾음(KCP): 합성가게")
    assert any(str(m or "").startswith("[직접 찾음 ") and "합성가게" in str(m) for m in _sheet_cells(screen, "메모"))
    assert not screen.errors, screen.errors


def test_one_lookup_shows_the_approval_field_only_where_needed(screen):
    _open(screen, "pg")
    p = screen.page
    p.get_by_role("button", name="한 건 조회").click()
    _settled(screen)
    expect(p.get_by_label("승인번호")).to_be_hidden()
    p.get_by_label("대행사").select_option("엔에이치엔한국사이버결제")
    expect(p.get_by_label("승인번호")).to_be_visible()
    p.get_by_label("대행사").select_option("토스페이먼츠")
    expect(p.get_by_label("승인번호")).to_be_hidden()
    assert not screen.errors, screen.errors


def test_review_shows_a_result_found_by_file(screen):
    """'파일로 한꺼번에'(카드사 이용내역)로 찾은 KCP 결과가 전표 검토의 같은 건(수임처 · 날짜 · 금액 · 대행사)에 보인다."""
    import json
    _prepare(screen)
    store = screen.base / "_내부" / "pg_lookup.json"
    store.parent.mkdir(parents=True, exist_ok=True)
    store.write_text(json.dumps({"파일:이용내역.csv#1": {
        "status": "찾음", "site": "엔에이치엔한국사이버결제", "date": "2026-11-26", "amount": 44000, "client": "다온인쇄",
        "merchant": "합성상점", "product": "합성상품"}}, ensure_ascii=False), encoding="utf-8")
    _review(screen, "다온인쇄")
    p = screen.page
    p.locator("tbody tr", has_text="엔에이치엔케이씨피").click()
    expect(p.locator("#pg-box")).to_contain_text("대행사 조회(KCP · 파일로 찾음): 합성상점 · 합성상품")
    assert not screen.errors, screen.errors


def test_client_answers_are_put_back_into_the_review(screen, tmp_path):
    """수임처가 채워 보낸 자료요청서 → '수임처 답 넣기' → 전표 검토의 그 건에 답이 보인다."""
    from kafa.screen import actions as a
    _prepare(screen)
    r = a.pg_request_export(screen.ctx, "가나상사")
    path = screen.base / "5_대행사조회" / "자료요청" / r["file"]
    wb = openpyxl.load_workbook(path)
    ws = wb.active
    head = next(i for i, row in enumerate(ws.iter_rows(values_only=True), start=1) if row and row[0] == "결제일")
    ws.cell(row=head + 1, column=6, value="합성문구")
    ws.cell(row=head + 1, column=7, value="복사용지")
    answered = tmp_path / r["file"]
    wb.save(answered)
    _open(screen, "pg")
    p = screen.page
    p.get_by_role("button", name="수임처에 확인 요청").first.click()
    _settled(screen)
    p.locator("#vh input[type=file]").set_input_files(str(answered))
    expect(p.locator("#banner-wrap")).to_contain_text(re.compile(r"1건\(\d+월 \d+일\(.\) .*원\)에 수임처 답을 적었습니다"))   # 어느 건인지(아홉 번째 써 보기 낮음)
    _settled(screen)
    expect(p.locator("#view")).to_contain_text("답을 받은 1건은 목록에서 뺐습니다")
    _go(screen, "dapji")
    p.locator("tbody tr", has_text="네이버파이낸셜").click()
    expect(p.locator("#pg-box")).to_contain_text("수임처 답(네이버페이)으로 확인함: 합성문구 · 복사용지")
    assert "[수임처 답 네이버페이] 합성문구 · 복사용지" in _sheet_cells(screen, "메모")
    # 수임처가 문자로 고쳐 보냄 — '답 고치기'로 적으면 프로그램이 쓴 메모도 새 답으로, 무엇이 바뀌었는지 알린다
    p.locator("#pg-box").get_by_role("button", name="답 고치기").click()
    dlg = p.locator(".veil").last
    dlg.get_by_placeholder("산 곳").fill("합성마트")
    dlg.get_by_role("button", name="저장").click()
    expect(p.locator("#banner-wrap")).to_contain_text("답이 바뀌었습니다")
    expect(p.locator("#banner-wrap")).to_contain_text("합성문구 · 복사용지 → 합성마트 · 복사용지")
    expect(p.locator("#pg-box")).to_contain_text("수임처 답(네이버페이)으로 확인함: 합성마트 · 복사용지")
    assert "[수임처 답 네이버페이] 합성마트 · 복사용지" in _sheet_cells(screen, "메모")
    assert not screen.errors, screen.errors


def test_reply_by_text_message_fills_the_answer(screen):
    """문자 · 카톡으로 받은 답 — '받은 답 적기'에 붙여넣으면 날짜 · 금액으로 그 건을 찾아 칸을 채우고, 저장하면 전표 검토에 붙는다."""
    from kafa.screen import actions as a
    _prepare(screen)
    row = a._app_order_rows(screen.ctx, "가나상사")[0]
    m, d = int(row["date"][5:7]), int(row["date"][8:10])
    _open(screen, "pg")
    p = screen.page
    p.get_by_role("button", name="수임처에 확인 요청").first.click()
    _settled(screen)
    p.locator("[data-ask='가나상사']").get_by_role("button", name="전화 · 문자로 들은 답 적기").click()
    dlg = p.locator(".veil").last
    dlg.get_by_label("받은 문자 붙여넣기").fill(f"대표입니다\n{m}/{d} {abs(row['amount']):,}원 — 합성문구, 복사용지")
    dlg.get_by_role("button", name="붙여넣은 글로 칸 채우기").click()
    expect(dlg).to_contain_text("1건을 채웠습니다")
    expect(dlg).not_to_contain_text("찾지 못한 줄")                          # 날짜 · 금액이 없는 인사 줄은 세지 않는다(열 번째 써 보기 낮음)
    dlg.get_by_role("button", name="저장").click()
    expect(p.locator("#banner-wrap")).to_contain_text(f"1건({m}월 {d}일")          # 어느 건인지(여덟 번째 써 보기 낮음)
    expect(p.locator("#banner-wrap")).to_contain_text(f"{abs(row['amount']):,}원)에 수임처 답을 적었습니다.")
    assert any(str(v or "").startswith("[수임처 답 ") and "합성문구 · 복사용지" in str(v) for v in _sheet_cells(screen, "메모"))
    assert not screen.errors, screen.errors


def test_app_order_history_is_matched_and_written(screen):
    """앱 주문내역 넣기 — 복사한 주문내역을 붙여넣고 '맞춰 보기' → 맞은 건은 미리 골라져 있고, '적기'로 전표 검토 메모에 붙는다."""
    from kafa.screen import actions as a
    _prepare(screen)
    row = a._app_order_rows(screen.ctx, "가나상사")[0]
    p = screen.page
    # 전표 검토 한 건씩 보기의 간편결제 건에도 같은 단추
    _open(screen, "home")
    _go(screen, "dapji", "S.client='가나상사'; S.one=true; S.chip=''")
    p.locator(".queue .q", has_text="네이버파이낸셜").click()
    p.locator(".detail.one .ask-in").get_by_role("button", name="주문내역 넣기").click()
    expect(p.locator(".veil").last).to_contain_text("주문내역 넣기 — 가나상사")
    p.locator(".veil").last.get_by_role("button", name="취소").click()
    _open(screen, "pg")
    p.get_by_role("button", name="수임처에 확인 요청").first.click()
    _settled(screen)
    p.locator("[data-ask='가나상사']").get_by_role("button", name="주문내역 넣기").click()
    dlg = p.locator(".veil").last
    expect(dlg).to_contain_text("간편결제 앱(네이버페이 · 쿠팡 등)의 주문 · 결제 내역")
    lines = f"{row['date'].replace('-', '.')} 합성문구, 복사용지 {abs(row['amount']):,}원\n{row['date'].replace('-', '.')} 다른 카드 1,234원"
    # 앱을 모르는 글 — 맞춰도 미리 체크하지 않는다(검토 후속)
    dlg.get_by_label("복사한 주문내역 붙여넣기").fill(lines)
    dlg.get_by_role("button", name="맞춰 보기").click()
    expect(dlg).to_contain_text("맞춘 것 1건 · 고를 것 0건 · 카드 결제와 맞지 않은 주문 1건")
    expect(dlg).to_contain_text("앱을 모름 — 확인 후 체크")
    expect(dlg.locator("input[type=checkbox]")).not_to_be_checked()
    # 앱 이름이 보이는 글 — 미리 체크
    dlg.get_by_label("복사한 주문내역 붙여넣기").fill("네이버페이 결제내역\n" + lines)
    dlg.get_by_role("button", name="맞춰 보기").click()
    expect(dlg.locator("input[type=checkbox]")).to_be_checked()
    expect(dlg).not_to_contain_text("앱을 모름")
    dlg.get_by_role("button", name="적기").click()
    expect(p.locator("#banner-wrap")).to_contain_text("건에 산 곳(합성문구) · 산 것(복사용지)을 적었습니다")   # 한 건이면 어느 건 · 무엇을 한 문장으로(열한 번째 써 보기 낮음)
    assert any(str(v or "").startswith("[수임처 답 ") and "합성문구 · 복사용지" in str(v) for v in _sheet_cells(screen, "메모"))
    # 이미 답이 있는 건 — 받은 답을 보이고 미리 체크하지 않는다. 체크해서 적으면 바꾼 건수를 알린다
    _settled(screen)
    p.evaluate("ordersDialog('가나상사', null)")          # 그 수임처에 물을 건이 남지 않아 카드가 없다 — 창만 바로 연다
    dlg = p.locator(".veil").last
    dlg.get_by_label("복사한 주문내역 붙여넣기").fill(f"네이버페이\n{row['date'].replace('-', '.')} 다른문구, 다른 용지 {abs(row['amount']):,}원")
    dlg.get_by_role("button", name="맞춰 보기").click()
    expect(dlg).to_contain_text("전에 받은 답: 합성문구 · 복사용지 — 바꾸려면 체크")
    box = dlg.locator("input[type=checkbox]")
    expect(box).not_to_be_checked()
    box.check()
    dlg.get_by_role("button", name="적기").click()
    ask = p.locator(".veil").last                                           # 받은 답을 바꾸기 전에 전 답 → 새 답을 묻는다(일곱 번째 써 보기 낮음)
    expect(ask).to_contain_text("전 답: 합성문구 · 복사용지")
    ask.get_by_role("button", name="바꾸기").click()
    expect(p.locator("#banner-wrap")).to_contain_text("전에 받은 답 1건을 바꿨습니다")
    assert any("다른문구 · 다른 용지" in str(v or "") for v in _sheet_cells(screen, "메모"))
    assert not screen.errors, screen.errors


def test_found_merchant_offers_the_account_from_history(screen, monkeypatch):
    """대행사 조회로 찾은 가게 → '이력: … (판)소모품비' → '이 계정으로 확정'을 누르면 그 계정으로 바로 확정."""
    import json

    from kafa.screen import actions as a
    _prepare(screen)
    store = screen.base / "_내부" / "pg_lookup.json"
    from kafa.screen.server import sheet_state
    toss = next(r for r in sheet_state(screen.ctx)["rows"] if r["vendor"] == "토스페이먼츠(주)")
    store.write_text(json.dumps({toss["key"]: {"status": "찾음", "site": "토스페이먼츠", "date": "2026-11-24", "amount": 55000,
                                                "merchant": "합성상점", "bizno": "555-55-55556"}}, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(a, "_merchant_hints", lambda ctx, rows, found: {
        k: {"code": 830, "name": "(판)소모품비", "count": 3, "total": 3, "by": "사업자번호", "merchant": f["merchant"]}
        for k, f in found.items()})
    _review(screen, "다온인쇄")
    p = screen.page
    p.locator("tbody tr", has_text="토스페이먼츠").click()
    box = p.locator("#pg-box")
    expect(box).to_contain_text("지난번 이 가게 3건을 모두 '(판)소모품비'로 처리했습니다")
    box.get_by_role("button", name="이 계정으로 확정").click()                # 누르면 바로 확정(여덟 번째 써 보기 낮음 — 넣기만 하고 옮기면 사라졌다)
    p.wait_for_timeout(1500)
    assert p.evaluate(f"S.reviewed.has({toss['key']!r})")
    assert "(판)소모품비" in _sheet_cells(screen, "확정 계정")
    assert not screen.errors, screen.errors


def test_office_name_is_saved_and_used_in_the_message(screen):
    _prepare(screen)
    _open(screen, "pg")
    p = screen.page
    p.get_by_role("button", name="수임처에 확인 요청").first.click()
    _settled(screen)
    p.get_by_label("사무실 이름").fill("합성 세무회계")
    p.get_by_label("사무실 이름").press("Enter")
    expect(p.locator("#banner-wrap")).to_contain_text("사무실 이름을 저장했습니다 — '합성 세무회계'")   # 조사 없는 문장(2026-12-23)
    _settled(screen)
    msg = p.locator("section[data-ask='가나상사'] textarea").input_value()
    assert msg.startswith("안녕하세요. 합성 세무회계입니다.")
    assert not screen.errors, screen.errors


def test_update_state_shows_only_on_the_button(screen):
    """최신이면 단추에 '최신 버전 ✓' — 화면 위에 '최신 버전입니다'를 따로 띄우지 않는다. 확인하지 못하면 단추에."""
    from kafa import update as up

    class Fake:
        state = "uptodate"

        def version(self):
            return {"commit": "abc1234", "date": "2026-12-12"}

        def check(self):
            return up.UpdateInfo(state=self.state, reason="네트워크 없음" if self.state == "failed" else "")

        def last_update(self, base):
            return None

    fake = Fake()
    screen.ctx.updater = fake
    screen.ctx.code_version = {"commit": "abc1234", "date": "2026-12-12"}
    _open(screen, "home")
    p = screen.page
    p.locator('.rail-b[data-rail="u"]').click()
    btn = p.locator(".upd button")
    expect(btn).to_have_text("업데이트 확인")
    btn.click()
    expect(btn).to_have_text("최신 버전 ✓")
    assert "최신 버전" not in _banner(screen)
    fake.state = "failed"
    btn.click()
    expect(btn).to_have_text("확인 못 함 — 업데이트 확인")
    assert "네트워크 없음" in btn.get_attribute("title") and not _banner(screen).strip()
    assert not screen.errors, screen.errors



def _fake_wehago_react(n=30, *, page_size=12):
    """위하고 수임처관리 모양(카드 목록) + 화면 부품 상태(React 15 처럼 카드 요소에 붙은 _currentElement._owner._instance.state).
    목록은 page_size 씩 보이고 스크롤을 끝까지 내리면 더 불러온다(cardInfoData 가 늘어난다). 값은 모두 가짜."""
    return f"""<html><body style="margin:0;display:flex">
<div style="width:300px"><div><em class="point_color">{n}<span>건</span></em><span>의 수임기업이 조회되었습니다.</span></div>
<div id="scroll" style="height:300px;overflow-y:auto"><ul class="acceptance_list" id="ul"></ul></div></div>
<div style="flex:1"></div>
<script>
window.pressed = [];
const all = Array.from({{length: {n}}}, (_, i) => ({{
  cno: 1000000 + i, code: 2000000 + i, cno_ent: String(30000000 + i), project_no: 1000000 + i,
  nm_krcom: (i % 3 === 0 ? '(주) ' : '') + '가상상사' + i, no_biz: String(1002210000 + i), nm_ceo: '대표' + i,
  no_ceosoc: '900101-1******', cd_biztyp: '921304', nm_bizcond: '서비스외', nm_item: '영상물제작외',
  tel_com1: '070', tel_com2: '1234', tel_com3: String(5600 + i), zip_com: '00000', add_com1: '가상시 가상로', add_com2: String(i) + '층',
  ty_addtax: i % 5 === 0 ? 2 : 1, yn_private: i % 2, secret_other: 'x' }}));
const owner = {{ _instance: {{ state: {{ cardInfoData: [], total: {n} }} }} }};
let shown = 0;
const more = () => {{
  const ul = document.getElementById('ul');
  const next = all.slice(shown, shown + {page_size});
  owner._instance.state = {{ ...owner._instance.state, cardInfoData: all.slice(0, shown + next.length) }};
  next.forEach((d, k) => {{
    const i = shown + k;
    const li = document.createElement('li'); li.className = 'is_linkbtn';
    li.innerHTML = `<a id="${{i}}" class="acceptance_card"><div class="acceptance_box"><span class="company_name_text">${{d.nm_krcom}}</span></div>
      <div class="date_box"><dd class="company_kind${{d.yn_private ? 2 : 1}}">${{d.yn_private ? '개인' : '법인'}}</dd></div>
      <button class="right_full_btn" onclick="window.pressed.push('join')">가입요청</button></a>`;
    const a = li.querySelector('a');
    a.addEventListener('click', () => window.pressed.push('card'));
    a.__reactInternalInstance$x = {{ _currentElement: {{ props: {{ id: i }}, _owner: owner }} }};
    ul.appendChild(li);
  }});
  shown += next.length;
}};
more();
document.getElementById('scroll').addEventListener('scroll', (e) => {{
  const s = e.target; if (s.scrollTop + s.clientHeight >= s.scrollHeight - 2) setTimeout(more, 100);
}});
</script></body></html>"""


def test_wehago_console_reads_the_whole_list_in_one_go(browser, tmp_path):
    """콘솔 한 번에 읽기: 카드를 누르지 않고(가입요청도) 화면 데이터에서 — 목록이 덜 불려 있으면 스크롤만 내려 다 불러온다.
    config 에 적힌 칸만 담는다(그 밖의 칸은 파일에 없다)."""
    import json
    from kafa.screen import wehago_clients as wc
    page = browser.new_page(viewport={"width": 1200, "height": 700})
    page.set_content(_fake_wehago_react(30))
    with page.expect_download(timeout=60000) as dl:
        page.evaluate(wc.script())
    path = tmp_path / "w.json"
    dl.value.save_as(path)
    data = wc.parse(path.read_bytes())
    assert data["version"] == 2 and data["expected"] == 30 and data["read"] == 30
    assert page.evaluate("window.pressed") == []
    assert "secret_other" not in json.dumps(data)
    p = wc.plan(data, {"가상상사4": ""})
    by = {e.wehago_name: e for e in p.entries}
    e = by["가상상사4"]
    assert e.match == "가상상사4" and e.kind == "corporate" and e.fields["bizno"] == "100-22-10004"
    assert e.fields["tel"] == "070-1234-5604" and e.fields["tax_type"] == "일반과세" and e.links["cno_ent"] == "30000004"
    assert by["가상상사7"].kind == "individual" and by["(주) 가상상사15"].fields["tax_type"] == "간이과세"
    expect(page.locator("#kafa-x")).to_contain_text("30 / 30곳을 읽어")
    page.close()


def test_wehago_console_says_so_outside_the_client_screen(browser):
    from kafa.screen import wehago_clients as wc
    page = browser.new_page()
    page.set_content("<html><body><p>다른 화면</p></body></html>")
    page.evaluate(wc.script())
    expect(page.locator("#kafa-x")).to_contain_text("화면 데이터를 찾지 못했습니다")
    page.locator("#kafa-x").get_by_role("button", name="닫기").click()
    expect(page.locator("#kafa-x")).to_have_count(0)
    page.close()


def test_wehago_import_dialog(screen, tmp_path):
    import json
    from kafa.screen import wehago_clients as wc
    p = screen.page
    data = {"source": wc.SOURCE, "version": 1, "expected": 3, "read": 3, "stopped": False, "records": [
        {"item": "가나상사", "labels": {"사업자등록번호": "2222222227", "대표자명": "가대표", "수임여부": "수임"}},
        {"item": "새가게", "labels": {"사업자등록번호": "3333333336", "회사구분": "개인", "수임여부": "수임"}},
        {"item": "닫은가게", "labels": {"수임여부": "해지"}}]}
    f = tmp_path / "위하고_수임처정보_20261212.json"
    f.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    _open(screen, "clients")
    p.get_by_role("button", name="위하고 수임처 목록 가져오기").click()
    expect(p.locator(".veil")).to_contain_text("콘솔에 붙여넣을 글 복사")
    p.locator(".veil input[type=file]").set_input_files(str(f))
    expect(p.locator(".veil")).to_contain_text("kafa에 있는 수임처 1곳")
    expect(p.locator(".veil")).to_contain_text("kafa에 없는 수임처 2곳")
    expect(p.locator(".veil")).to_contain_text("해지 1곳")
    p.locator(".veil").get_by_role("button", name="가져오기").click()
    expect(p.locator("#banner-wrap")).to_contain_text("있던 수임처 1곳 기본 정보 채움 · 새 수임처 1곳 추가")
    expect(p.locator("#view")).to_contain_text("새가게")
    expect(p.locator("#view")).not_to_contain_text("닫은가게")


def test_clients_bulk_delete_and_import_undo(screen, tmp_path):
    """수임처 삭제는 수임처 관리에서 — 골라서 한꺼번에. 자료 넣기에는 삭제 단추가 없다. 위하고 가져오기는 되돌릴 수 있다."""
    import json
    from kafa.screen import wehago_clients as wc
    p = screen.page
    _open(screen, "intake")
    expect(p.locator("#view")).to_contain_text("가나상사")
    assert p.locator("#view button", has_text="수임처 삭제").count() == 0
    data = {"source": wc.SOURCE, "version": 1, "expected": 3, "read": 3, "records": [
        {"item": n, "labels": {"수임여부": "수임"}} for n in ("새가게1", "새가게2", "새가게3")]}
    f = tmp_path / "위하고_수임처정보_20261212.json"
    f.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    _open(screen, "clients")
    p.get_by_role("button", name="위하고 수임처 목록 가져오기").click()
    p.locator(".veil input[type=file]").set_input_files(str(f))
    expect(p.locator(".veil")).to_contain_text("kafa에 없는 수임처 3곳")
    p.locator(".veil").get_by_role("button", name="가져오기").click()
    expect(p.locator("#view")).to_contain_text("새가게3")
    # 둘을 골라 한꺼번에 삭제
    p.get_by_label("새가게1 고르기").check()
    p.get_by_label("새가게2 고르기").check()
    p.get_by_role("button", name="고른 2곳 삭제").click()
    expect(p.locator(".veil")).to_contain_text("2곳")
    p.locator(".veil").get_by_role("button", name="삭제").click()
    expect(p.locator("#banner-wrap")).to_contain_text("수임처 2곳을 휴지통으로 옮겼습니다")
    expect(p.locator("#view")).not_to_contain_text("새가게1")
    expect(p.locator("#view")).to_contain_text("새가게3")
    # 가져오기 되돌리기 — 남은 새가게3 도 빠진다
    p.get_by_role("button", name="가져오기 되돌리기").click()
    p.locator(".veil").get_by_role("button", name="되돌리기").click()
    expect(p.locator("#banner-wrap")).to_contain_text("가져오기를 되돌렸습니다")
    expect(p.locator("#view")).not_to_contain_text("새가게3")
    expect(p.locator("#view")).to_contain_text("가나상사")
    assert p.get_by_role("button", name="가져오기 되돌리기").count() == 0



def test_confirmed_rows_open_in_their_own_list(screen):
    """전표 검토의 '전표확정 N건' — 위하고에서 이미 확정한 건을 읽기 전용 표로."""
    from tests.test_reference_view import make_file
    make_file(screen.base, client="가나상사", name="참고.xlsx")
    _prepare(screen)
    p = screen.page
    _open(screen, "dapji")
    btn = p.get_by_role("button", name="전표확정 2건")
    btn.click()
    expect(p.locator(".veil")).to_contain_text("위하고에서 전표확정한 2건")
    expect(p.locator(".veil")).to_contain_text("확정가게")
    expect(p.locator(".veil")).to_contain_text("(판)소모품비")
    assert p.locator(".veil tbody input").count() == 0                   # 읽기 전용(위의 찾기 칸만)
    p.locator(".veil").get_by_label("찾기 — 거래처 · 계정 · 업종").fill("확정가게")   # 표 + 찾기(2026-12-16)
    expect(p.locator(".veil .mgrid tbody tr")).to_have_count(1)
    p.locator(".veil").get_by_role("button", name="닫기").click()
    expect(p.locator("tbody")).not_to_contain_text("확정가게")


def test_personal_card_from_intake(screen, tmp_path):
    """자료 넣기의 '개인카드 넣기' — 건수 · 합계를 먼저 보이고, 넣으면 처리 전 파일이 하나 는다."""
    from tests.test_personal_card import statement_xlsx
    p = screen.page
    f = statement_xlsx(tmp_path / "11월 이용내역.xlsx")
    _open(screen, "intake")
    row = p.locator("tr", has_text="다온인쇄")
    with p.expect_file_chooser() as fc:
        row.get_by_role("button", name="개인카드 넣기").click()
    fc.value.set_files(str(f))
    expect(p.locator(".veil")).to_contain_text("이용 3건(취소 1건)")
    expect(p.locator(".veil")).to_contain_text("가상편의점")
    p.locator(".veil").get_by_role("button", name="넣기").click()
    expect(p.locator("#banner-wrap")).to_contain_text("대표자 개인카드 3건을 넣었습니다")
    assert (screen.base / "1_받은자료" / "다온인쇄" / "개인카드_11월 이용내역.xlsx").exists()


def test_clients_cleanup_marks_and_filters(screen):
    """수임처 관리 — 해지한 곳은 '신고 ~까지', 같은 대표 · 지점은 '사업장 N곳', 칩으로 거르면 대표 칸이 수임처 앞에."""
    from kafa import client_info as ci
    from kafa.screen import actions as a
    from kafa.screen.server import Ctx
    ctx = Ctx(base=screen.base)
    for n in ("가상식당 1호점", "가상식당 2호점"):
        a.client_save(ctx, n, {}, new=True)
    ci.save("다라식당", {"engaged": "해지", "terminated_on": "2026-08-20"})
    ci.save("가상식당 1호점", {"ceo": "홍길동"})
    p = screen.page
    _open(screen, "clients")
    expect(p.locator("tr", has_text="가상식당 1호점")).to_contain_text("지점 이름 2곳(확인)")   # 대표자가 한쪽에만 — '같은 대표'라 단정하지 않는다(두 번째 써 보기)
    expect(p.locator("tr", has_text="다라식당")).to_contain_text("해지")
    p.locator("button.chip", has_text="같은 대표 · 지점").click()
    expect(p.locator("tbody")).not_to_contain_text("다라식당")
    expect(p.locator("tbody")).to_contain_text("가상식당 2호점")
    expect(p.locator("thead th").nth(1)).to_have_text("대표")              # 대표 칸이 수임처 앞에
    expect(p.locator("tbody tr", has_text="가상식당 2호점").locator("td").nth(1)).to_have_text("홍길동")
    p.locator("button.chip", has_text="해지 · 폐업").click()
    expect(p.locator("tbody")).to_contain_text("다라식당")
    expect(p.locator("tbody")).not_to_contain_text("가상식당")
    p.locator("tbody tr", has_text="다라식당").locator("td.vend").click()
    expect(p.locator(".cl-veil .final-tag")).to_contain_text("년 것까지 신고")   # 머리 한 줄 꼬리표, 자세한 말은 풍선(열한 번째 써 보기 중간)
    assert "까지는 신고해 줘야 합니다" in p.locator(".cl-veil .final-tag").get_attribute("title")


def test_clients_list_scrolls_inside(screen):
    """수임처가 많으면 목록 표가 안에서 스크롤된다(2026-12-16: 표가 잘린 채 스크롤이 안 됐다) — 찾기 칸은 위에 남는다."""
    from kafa.screen import actions as a
    from kafa.screen.server import Ctx
    ctx = Ctx(base=screen.base)
    for i in range(60):
        a.client_save(ctx, f"가상상회{i:02d}", {}, new=True)
    p = screen.page
    _open(screen, "clients")
    box = p.locator(".card.list .scroll")
    expect(p.locator("tbody")).to_contain_text("가상상회59")
    assert box.evaluate("e => e.scrollHeight > e.clientHeight + 50")
    box.evaluate("e => { e.scrollTop = e.scrollHeight; }")
    p.locator("tbody tr", has_text="가상상회59").scroll_into_view_if_needed()
    expect(p.locator("tbody tr", has_text="가상상회59")).to_be_in_viewport()
    expect(p.locator("input[type=search]")).to_be_in_viewport()


def test_one_client_is_processed_and_uploaded_alone(screen):
    """수임처 하나씩 — 작업 화면의 처리하기 · 업로드본 만들기는 그 수임처만(다른 수임처 행은 전표 검토에 그대로)."""
    import openpyxl
    p = screen.page
    _open(screen, "home")
    p.locator(".bcard[data-client='가나상사'] .nm").click()
    _settled(screen)
    p.locator(".steps-w > li").nth(1).get_by_role("button", name="처리하기").click()
    expect(p.locator("#banner-wrap")).to_contain_text("가나상사 — 새 파일 1개를 처리했습니다")   # 새 파일 · 다시 맞춘 파일을 나눠(전체 써 보기 낮음)
    _settled(screen)
    assert {r["client"] for r in p.evaluate("S.rows")} == {"가나상사"}           # 다온인쇄는 아직 처리하지 않았다
    sheet = screen.base / "3_전표검토" / "전표검토.xlsx"
    wb = openpyxl.load_workbook(sheet)
    ws = wb["전표검토"]
    head = [c.value for c in ws[1]]
    for r in ws.iter_rows(min_row=2):
        r[head.index("확정 계정")].value = "(판)소모품비"
    wb.save(sheet)
    p.evaluate("S.cSel='가나상사'")
    _go(screen, "work")
    step4 = p.locator(".steps-w > li").nth(3)
    step4.get_by_role("button", name="업로드본 만들기").click()
    expect(p.locator(".veil h2")).to_contain_text(re.compile(r"가나상사 (\d{4}년 \d+월분 )?업로드본을 만들까요\?"))   # 제목에 달(열 번째 써 보기 중간)
    p.locator(".veil .btn-pri").click()
    expect(p.locator(".veil h2")).to_contain_text("업로드본을 만들었습니다")
    assert list((screen.base / "4_업로드본" / "가나상사").rglob("*_upload.xls"))
    assert not (screen.base / "4_업로드본" / "다온인쇄").exists()
    assert (screen.base / "1_받은자료" / "다온인쇄" / "11월.xlsx").exists()


def test_upcoming_deadlines_open_as_a_calendar(screen):
    """업무 비서 칸의 달력 그림 단추 → 달력(신고 기한 · 사무실 일정) — 앞 · 뒤 달로 넘긴다."""
    from kafa import schedule
    from datetime import date
    schedule.add_event(screen.base / "_내부", date_=date.today().isoformat(), time_="10:00", title="가상 미팅")
    p = screen.page
    _open(screen, "home")
    p.locator("aside.asst").get_by_role("button", name="달력으로 보기").click()
    expect(p.locator(".veil.cal-veil .cal-d.today")).to_contain_text("10:00 가상 미팅")
    box = p.locator(".veil.cal-veil")
    expect(box.locator(".cal .cal-d.today")).to_have_count(1)
    title = box.locator("h2").inner_text()
    box.get_by_role("button", name="다음 달").click()
    expect(p.locator(".veil.cal-veil h2")).not_to_have_text(title)
    expect(p.locator(".veil.cal-veil .cal-d.today")).to_have_count(0)
    p.locator(".veil.cal-veil").get_by_role("button", name="이번 달").click()
    expect(p.locator(".veil.cal-veil h2")).to_have_text(title)
    p.locator(".veil.cal-veil").get_by_role("button", name="닫기").click()
    expect(p.locator(".veil")).to_have_count(0)
    p.evaluate("calendarDialog('2027-02', [])")                               # 공휴일 이름이 날짜 칸에
    expect(p.locator(".veil.cal-veil .cal-d.sun", has_text="대체공휴일(설날)")).to_have_count(1)
    p.evaluate("calendarDialog('2030-01', [])")                               # 그 해 공휴일이 설정에 없으면 알린다
    expect(p.locator(".veil.cal-veil .warnbox")).to_contain_text("2030년 공휴일이 설정에 없습니다")


def test_registered_card_rows_are_looked_up_after_processing(screen, monkeypatch):
    """카드가 등록된 결제대행사 건(보안문자 없는 곳)은 처리하기 뒤에 저절로 조회해 메모에 붙인다."""
    _fake_lookup(screen, monkeypatch)
    p = screen.page
    _open(screen, "home")
    p.evaluate("api('/api/card-add', { client: '다온인쇄', number: '9410-0000-0009-1111', label: '' })")
    p.wait_for_timeout(300)
    p.get_by_role("button", name="모두 처리하기").click()
    expect(p.locator("#banner-wrap")).to_contain_text("저절로 조회", timeout=20000)
    expect(p.locator("#banner-wrap")).to_contain_text("대행사 조회가 끝났습니다", timeout=20000)
    assert "[대행사 조회 토스페이먼츠] 합성상점 · 합성상품" in _sheet_cells(screen, "메모")
    _go(screen, "dapji", "S.client='다온인쇄'; S.one=false; S.chip=''")      # 모두 처리하기는 홈에 머문다 — 전표 검토를 열어 본다
    p.locator("tbody tr", has_text="토스페이먼츠").click()
    expect(p.locator("#pg-box")).to_contain_text("합성상점")


def test_trash_lists_deleted_files_and_restores_them(screen):
    """관리 › 휴지통(빨간 탭) — 지운 파일이 보이고 '되살리기'로 원래 자리로. 위 띠의 글자 크기 · 관리는 그림 단추."""
    p = screen.page
    _open(screen, "home")
    p.evaluate("api('/api/remove-file', { client: '가나상사', filename: '11월.xlsx' })")
    p.wait_for_timeout(300)
    assert not (screen.base / "1_받은자료" / "가나상사" / "11월.xlsx").exists()
    assert p.locator("#nav").get_by_role("button", name="휴지통").count() == 0      # 위 띠에는 없다
    p.locator("#nav").get_by_role("button", name="글자 크기").click()           # 글자 크기 — 옆 작은 창에서 보통 · 크게
    pop = p.locator(".rail-pop")
    pop.get_by_role("button", name="보통").click()
    assert not p.evaluate("document.documentElement.classList.contains('big')")
    expect(pop.get_by_role("button", name="보통")).to_have_attribute("aria-pressed", "true")
    pop.get_by_role("button", name="크게", exact=True).click()               # '아주 크게'도 있다(전체 써 보기 낮음)
    assert p.evaluate("document.documentElement.classList.contains('big')")
    p.keyboard.press("Escape")                                                 # Esc 로 닫고 막대 단추로 돌아간다
    expect(p.locator(".rail-pop")).to_have_count(0)
    assert p.evaluate("document.activeElement.dataset.rail") == "f"
    p.keyboard.press("Enter")                                                  # 글쇠로 열면 커서가 작은 창 안에
    expect(p.locator(".rail-pop")).to_be_visible()
    assert p.evaluate("!!document.activeElement.closest('.rail-pop')")
    p.evaluate("veil(el('h2', { text: '시험' }))")                             # 가운데 창이 뜨면 작은 창은 닫힌다
    expect(p.locator(".rail-pop")).to_have_count(0)
    p.evaluate("document.querySelector('.veil').remove()")
    p.locator("#nav").get_by_role("button", name="관리").click()
    p.keyboard.press("ArrowDown")                                              # 메뉴는 위아래 화살표로
    expect(p.locator(".rail-pop [role=menuitem]").nth(1)).to_be_focused()
    p.keyboard.press("Escape")
    p.locator("#nav").get_by_role("button", name="관리").click()
    p.locator(".rail-pop").get_by_role("menuitem", name="휴지통").click()
    _settled(screen)
    expect(p.locator("#vh .crumb")).to_contain_text("관리")
    expect(p.locator("#vh h1")).to_have_text("휴지통")
    row = p.locator("tbody tr", has_text="11월.xlsx")
    expect(row).to_contain_text("가나상사")
    row.get_by_role("button", name="되살리기").click()
    expect(p.locator("#banner-wrap")).to_contain_text("되살렸습니다")
    assert (screen.base / "1_받은자료" / "가나상사" / "11월.xlsx").exists()
    expect(p.locator("tbody")).to_contain_text("휴지통이 비어 있습니다")


def test_client_detail_imports_wehago_basics(screen, tmp_path):
    """수임처 상세 › 위하고 기초정보 › 가져오기 — 거래처등록 카드 · 일반 엑셀을 한꺼번에 넣으면 알아보고 등록한다."""
    import openpyxl
    _prepare(screen)
    _open(screen, "home")
    _go(screen, "client", "S.cSel = '가나상사'")
    p = screen.page
    expect(p.locator(".cl-veil h2")).to_have_text("가나상사")
    files = []
    for name, rows in (("카드.xlsx", [["코드", "카드번호", "카드사", "구분"], ["99601", "9410000000001111", "가상카드", "체크"]]),
                       ("일반.xlsx", [["코드", "거래처명", "사업자등록번호"], ["00101", "가상문구", "222-22-22227"]])):
        wb = openpyxl.Workbook()
        for r in rows:
            wb.active.append(r)
        wb.save(tmp_path / name)
        files.append(str(tmp_path / name))
    glance = p.locator(".cl-veil .cl-row[data-go=general]")                    # 개요 › 한눈에
    expect(glance).to_contain_text("0곳")
    p.locator(".cl-veil .cl-tabs [data-tab=general]").click()
    p.locator(".cl-veil [data-panel=general] input[type=file]").set_input_files(files)
    expect(p.locator("#banner-wrap")).to_contain_text("위하고 기초정보를 가져왔습니다")
    expect(p.locator("#banner-wrap")).to_contain_text("카드.xlsx에서 카드 1장을 새로 가져왔습니다")   # 문장으로(네 번째 써 보기 낮음), 파일 이름은 앞에(열 번째 써 보기 낮음)
    _settled(screen)
    expect(p.locator(".cl-veil [data-panel=general] table.wgrid tbody tr")).to_have_count(1)
    p.locator(".cl-veil .cl-tabs [data-tab=cards]").click()
    row = p.locator(".cl-veil [data-panel=cards] table.wgrid tbody tr")
    expect(row).to_contain_text("9410-****-****-1111")
    expect(row).to_contain_text("가상카드")
    expect(row).to_contain_text("체크")
    p.locator(".cl-veil .cl-tabs [data-tab=home]").click()
    expect(p.locator(".cl-veil .cl-row[data-go=cards]")).to_contain_text("체크 1")
    assert not screen.errors, screen.errors


def test_client_detail_top_buttons_show_grids(screen, tmp_path):
    """수임처 상세 위 작은 단추 — 기초정보(거래처 · 통장 · 카드) · 계정과목 · 급여(사원 · 급여 맞추기) · AI 지시 · 처리 이력을
    누르면 그 자리에서 표(.wgrid)로. 수정 뒤 다시 그려도 고른 단추가 남는다(합성 값)."""
    import openpyxl
    _prepare(screen)
    _open(screen, "home")
    _go(screen, "client", "S.cSel = '가나상사'")
    p = screen.page
    files = []
    for name, rows in (("카드.xlsx", [["코드", "카드번호", "카드사", "구분"], ["99601", "9410000000001111", "가상카드", "체크"]]),
                       ("일반.xlsx", [["코드", "거래처명", "사업자등록번호"], ["00101", "가상문구", "222-22-22227"],
                                      ["00102", "가상철물", ""]])):
        wb = openpyxl.Workbook()
        for r in rows:
            wb.active.append(r)
        wb.save(tmp_path / name)
        files.append(str(tmp_path / name))
    tabs = p.locator(".cl-veil .cl-tabs")
    tabs.locator("[data-tab=finance]").click()
    p.locator(".cl-veil [data-panel=finance] input[type=file]").set_input_files(files)
    expect(p.locator("#banner-wrap")).to_contain_text("위하고 기초정보를 가져왔습니다")
    _settled(screen)
    tabs.locator("[data-tab=home]").click()
    expect(tabs.locator("[data-tab=home]")).to_have_attribute("aria-pressed", "true")
    expect(tabs.locator("[data-tab=general]")).to_contain_text("2")              # 단추 옆 건수

    tabs.locator("[data-tab=general]").click()
    grid = p.locator(".cl-veil [data-panel=general] table.wgrid")
    expect(grid.locator("tbody tr")).to_have_count(2)
    expect(grid.locator("tbody tr").first).to_contain_text("가상문구")
    expect(grid.locator("tbody tr").first).not_to_contain_text("222-22-22227")    # 사업자번호는 가려서
    p.locator(".cl-veil [data-panel=general] .mg-q").fill("철물")
    expect(grid.locator("tbody tr")).to_have_count(1)

    tabs.locator("[data-tab=cards]").click()
    row = p.locator(".cl-veil [data-panel=cards] table.wgrid tbody tr")
    expect(row).to_have_count(1)
    expect(row).to_contain_text("99601")                                          # 위하고 카드 Code
    expect(row).to_contain_text("9410-****-****-1111")

    tabs.locator("[data-tab=finance]").click()
    expect(p.locator(".cl-veil [data-panel=finance]")).to_contain_text("가져온 통장이 없습니다")

    tabs.locator("[data-tab=accounts]").click()
    acc = p.locator(".cl-veil [data-panel=accounts] table.wgrid tbody tr")
    expect(acc.filter(has_text="복리후생비").first).to_be_visible()
    p.locator(".cl-veil [data-panel=accounts]").get_by_role("button", name="계정 추가").click()
    dlg = p.locator(".veil").last
    dlg.get_by_label("계정 이름").fill("촬영비")
    dlg.get_by_label("계정 코드").fill("810")
    dlg.get_by_label("계정 코드").press("Enter")
    expect(p.locator(".veil")).to_have_count(1)
    _settled(screen)
    mine = p.locator(".cl-veil [data-panel=accounts] table.wgrid tbody tr", has_text="촬영비")
    expect(mine).to_have_class(re.compile(r"\bacc-own\b"))                      # 기본과 다른 줄은 색이 다르고 무엇이 다른지(2026-12-20 사용자)
    expect(mine).to_contain_text("직접 추가")
    sec = p.locator(".cl-veil [data-panel=accounts]")
    expect(sec.locator(".acc-legend")).to_contain_text("직접 추가 1")
    sec.locator(".acc-legend").get_by_label("기본과 다른 것만").check()
    expect(sec.locator("table.wgrid tbody tr")).to_have_count(1)
    sec.locator(".acc-legend").get_by_label("기본과 다른 것만").uncheck()
    mine.get_by_role("button", name="지우기").click()                              # 직접 추가한 계정은 하나씩 뺄 수 있다(창 제목과 한 낱말 — 열한 번째 써 보기 낮음)
    p.locator(".veil").last.get_by_role("button", name="지우기").click()
    expect(p.locator(".cl-veil [data-panel=accounts] table.wgrid tbody tr", has_text="촬영비")).to_have_count(0)

    tabs.locator("[data-tab=people]").click()
    panel = p.locator(".cl-veil [data-panel=people]")
    panel.get_by_role("button", name="사원 추가").click()
    dlg = p.locator(".veil").last
    dlg.get_by_label("사원코드").fill("1001")
    dlg.get_by_label("급여 계정").fill("504")
    dlg.get_by_label("급여 계정").press("Enter")
    ask = p.locator(".veil", has_text="직원 있음으로 정할까요?")                 # 첫 사원 — 처리 기준의 직원을 정하지 않았으면 묻는다(네 번째 써 보기 낮음)
    ask.get_by_role("button", name="지금 정하지 않기").click()
    expect(p.locator(".veil")).to_have_count(1)
    _settled(screen)
    expect(tabs.locator("[data-tab=people]")).to_have_attribute("aria-pressed", "true")   # 다시 그려도 사원 표 그대로
    expect(p.locator(".cl-veil [data-panel=people] table.wgrid tbody tr")).to_contain_text("504 (제)임금")

    tabs.locator("[data-tab=recon]").click()
    expect(p.locator(".cl-veil [data-panel=recon]")).to_contain_text("아직 맞춰 본 달이 없습니다")

    tabs.locator("[data-tab=prompt]").click()
    expect(p.locator(".cl-veil [data-panel=prompt]")).to_contain_text("분류 기준이 아직 없습니다")

    tabs.locator("[data-tab=hist]").click()
    expect(p.locator(".cl-veil [data-panel=hist] .stat")).to_be_visible()
    expect(p.locator(".cl-veil [data-panel=hist] table.wgrid")).to_be_visible()

    tabs.locator("[data-tab=home]").click()
    expect(p.locator(".cl-veil .cl-grid")).to_be_visible()
    p.locator(".cl-veil .cl-row[data-go=prompt]").click()                         # 개요 › 한눈에 줄을 누르면 그 메뉴로
    expect(tabs.locator("[data-tab=prompt]")).to_have_attribute("aria-pressed", "true")
    p.locator(".cl-veil .cl-body").evaluate("b => b.scrollTop = 400")
    x = p.locator(".cl-veil .cl-x")
    expect(x).to_be_in_viewport()                                                 # 닫기는 오른쪽 위 X 하나 — 내려도 그 자리
    x.click()
    expect(p.locator(".cl-veil")).to_have_count(0)
    _go(screen, "client", "S.cSel = '가나상사'")                                   # 다시 열면 개요부터
    expect(p.locator(".cl-veil .cl-tabs [data-tab=home]")).to_have_attribute("aria-pressed", "true")
    assert not screen.errors, screen.errors


def test_intake_collects_wehago_basics_with_a_fake_window(screen, monkeypatch):
    """자료 넣기 › 위하고에서 자동으로 받기 — 로그인 뒤 수임처마다 기초정보를 받아 등록한다(가짜 창)."""
    from kafa import collect
    from tests.test_collect import FakeWehago, Session, _fast_cfg, fake_basics
    monkeypatch.setattr(collect, "_cfg", lambda *_a: _fast_cfg())
    monkeypatch.setattr("kafa.fetch.basics_script.run_basics", fake_basics)
    monkeypatch.setattr("kafa.fetch.card_script.run_card", lambda *_a, **_k: None)
    screen.ctx.collect_session = Session(FakeWehago())
    _open(screen, "intake")
    p = screen.page
    sec = p.locator("section.card", has=p.locator("h3", has_text="위하고에서 자동으로 받기"))
    expect(sec).to_contain_text("6_기초정보")
    expect(sec.get_by_role("checkbox", name="신용카드 매입")).to_be_checked()
    expect(sec.get_by_label("받을 달")).to_have_value(re.compile(r"^\d{4}-\d{2}$"))
    sec.get_by_role("button", name=re.compile("모두 받기")).click()
    p.locator(".veil").get_by_role("button", name="시작").click()
    expect(sec).to_contain_text("다 받았습니다", timeout=15000)
    expect(sec).to_contain_text("받음")
    assert not screen.errors, screen.errors


def test_confirm_marks_survive_finishing_another_client_and_reach_the_history(screen):
    """확정 표시는 건마다 남는다 — 다른 수임처 업로드본을 먼저 만들어도(전표 검토가 다시 쓰여도) 사라지지 않고,
    업로드본 만들기가 그 목록을 받아 확정한 건만 담당자 판단(전표상태 담당자확정)으로 남긴다(2026-12-15)."""
    import sqlite3
    _prepare(screen)
    _review(screen, "가나상사")
    p = screen.page
    key = p.evaluate("(S.rows.find(r => r.client === '가나상사' && r.chosen && !r.exclude && !r.problem) || {}).key")
    assert key
    p.evaluate(f"S.reviewed.add({key!r}); saveReviewed()")
    other = p.evaluate("[...new Set(S.rows.map(r => r.client))].find(c => c !== '가나상사')")
    assert other
    r = p.evaluate(f"api('/api/finish', {{ client: {other!r}, reviewed: [...S.reviewed] }})")
    assert r["ok"]
    _review(screen, "가나상사")                                     # 전표 검토가 다른 수임처 행만 빠진 채 다시 읽힌다
    assert p.evaluate(f"S.reviewed.has({key!r})")
    r = p.evaluate("api('/api/finish', { client: '가나상사', reviewed: [...S.reviewed] })")
    assert r["ok"]
    con = sqlite3.connect(screen.base / "_내부" / "kafa.db")
    try:
        mine = con.execute("SELECT 전표상태, COUNT(*) FROM vouchers WHERE client_id='가나상사' "
                           "AND 전표상태 IN ('담당자확정','추천그대로') GROUP BY 전표상태").fetchall()
    finally:
        con.close()
    assert dict(mine).get("담당자확정") == 1                       # 확정한 한 건만 담당자 판단


def test_collect_can_be_stopped_from_any_screen(screen, monkeypatch):
    """받는 동안 위 띠에 '위하고 받는 중 · 수집 중단' — 다른 화면에서도 멈춘다(2026-12-15 사용자)."""
    from kafa import collect
    from tests.test_collect import FakeWehago, Session, _fast_cfg
    monkeypatch.setattr(collect, "_cfg", lambda *_a: _fast_cfg())
    screen.ctx.collect_session = Session(FakeWehago(login_after=10 ** 9))      # 로그인을 끝내지 않은 채 기다린다
    _open(screen, "intake")
    p = screen.page
    sec = p.locator("section.card", has=p.locator("h3", has_text="위하고에서 자동으로 받기"))
    sec.get_by_role("button", name="이 수임처만 받기").click()
    pill = p.locator("#vh [role=status]")
    expect(pill).to_contain_text("위하고 받는 중", timeout=8000)
    _go(screen, "home")
    expect(pill).to_contain_text("위하고 받는 중")
    pill.get_by_role("button", name="수집 중단").click()
    expect(pill).to_have_count(0, timeout=10000)
    assert screen.ctx.collect_job.stop and not screen.ctx.collect_job.running
    assert screen.ctx.collect_job.message.startswith("멈췄습니다")
    assert not screen.errors, screen.errors


def test_type_cell_takes_a_name_or_code_and_enter_moves_down(screen):
    """확정 유형 칸도 확정 계정과 같게 — 이름이나 코드(57 → 카과 · 3 → 일반)를 치고 Enter, 다음 줄 유형 칸으로. 모르는 말은 되돌린다."""
    _prepare(screen)
    _open(screen, "dapji")
    p = screen.page
    p.locator("button.chip", has_text="전체").click()
    if not p.evaluate("S.hasType"):
        pytest.skip("이 전표 검토에는 확정 유형 칸이 없다")
    first, second = p.locator("tbody tr input.ty").nth(0), p.locator("tbody tr input.ty").nth(1)
    code, name = ("57", "카과") if first.input_value() != "카과" else ("3", "일반")   # 지금 값과 다른 유형으로
    first.click()
    first.fill(code)
    p.keyboard.press("Enter")
    expect(first).to_have_value(name)
    expect(p.locator("#save")).to_contain_text("저장됨")
    assert p.evaluate("document.activeElement === document.querySelectorAll('tbody tr input.ty')[1]")
    second.fill("99")
    p.keyboard.press("Enter")
    expect(p.locator("#banner-wrap")).to_contain_text("없습니다")
    assert p.evaluate("document.activeElement === document.querySelectorAll('tbody tr input.ty')[1]")   # 그 자리에
    second.fill("57")
    p.keyboard.press("Enter")
    expect(second).to_have_value("카과")
    assert name in _sheet_cells(screen, "확정 유형")


def test_review_screen_fits_the_window_even_with_many_rows(screen):
    """건이 많아도 창 전체는 내려가지 않는다 — 표 · 상세 칸 안에서만 스크롤(2026-12-16: 줄마다 있던 읽어 주는 글이 표 밖을 기준으로 놓여
    창이 끝없이 내려갔다)."""
    _prepare(screen)
    _review(screen, "가나상사")
    p = screen.page
    p.evaluate("const base = S.rows.slice(); for (let i = 0; i < 60; i++) for (const r of base) S.rows.push({...r, key: r.key + '_' + i}); renderDapji()")
    _settled(screen)
    assert p.evaluate("document.documentElement.scrollHeight") <= p.evaluate("innerHeight") + 2
    box = p.evaluate("(() => { const s = document.querySelector('.grid .scroll'); return [s.clientHeight, s.scrollHeight]; })()")
    assert box[1] > box[0] > 200                                             # 표 안에서 스크롤
    # 2026-12-20 사용자: 칸을 누르면 표가 위로 끌려감 — 아래로 내린 뒤 보통 칸(거래처)을 눌러도 그 자리, 그 줄이 골라진다
    p.evaluate("document.querySelector('.grid .scroll').scrollTop = 900")
    before = p.evaluate("document.querySelector('.grid .scroll').scrollTop")
    key = p.evaluate("""(() => { const s = document.querySelector('.grid .scroll').getBoundingClientRect();
      const tr = [...document.querySelectorAll('.grid tbody tr')].find((t) => { const r = t.getBoundingClientRect(); return r.top > s.top + 60 && r.bottom < s.bottom - 10; });
      tr.querySelector('td').click(); return tr.dataset.key; })()""")
    assert p.evaluate("S.sel") == key
    assert abs(p.evaluate("document.querySelector('.grid .scroll').scrollTop") - before) < 5
    p.evaluate("renderDapji()")                                               # 다시 그려도 보던 자리 그대로
    assert abs(p.evaluate("document.querySelector('.grid .scroll').scrollTop") - before) < 40


def test_app_is_fixed_to_the_window_and_board_columns_scroll_inside(screen):
    """앱은 창 크기에 고정 — 홈의 수임처 보드는 칸마다 안에서 스크롤, 위(먼저 할 것 · 다가오는 신고)는 그대로 보인다(2026-12-16 사용자)."""
    _open(screen, "home")
    p = screen.page
    p.evaluate("for (const col of document.querySelectorAll('.bcol')) { const c = col.querySelector('.bcard'); if (c) for (let i = 0; i < 15; i++) col.append(c.cloneNode(true)); }")
    assert p.evaluate("document.documentElement.scrollHeight") <= p.evaluate("innerHeight") + 2
    cols = p.evaluate("[...document.querySelectorAll('.bcol')].map(c => [c.clientHeight, c.scrollHeight])")
    assert any(sh > ch for ch, sh in cols)                                    # 카드가 많은 칸은 그 안에서 스크롤
    col = p.locator(".bcol").filter(has=p.locator(".bcard")).first
    col.evaluate("c => { c.scrollTop = c.scrollHeight; }")
    expect(p.locator(".home-top")).to_be_in_viewport()                        # 위는 그대로
    for route in ("intake", "clients", "settings"):
        _go(screen, route)
        assert p.evaluate("document.documentElement.scrollHeight") <= p.evaluate("innerHeight") + 2
        expect(p.locator("#nav")).to_be_in_viewport()


def test_home_assistant_panel_asks_confirms_and_lists(screen):
    """홈 오른쪽 업무 비서 — 위 목록(일정 · 신고 · 예약)과 대화가 한 칸. 제안은 '넣기'를 눌러야 들어가고 목록에 바로 보인다.
    CLI 대신 runner 를 끼운다 — 보낸 글에 수임처 이름이 없어야 한다."""
    from kafa.assistant_mcp import Server
    seen = {}

    def runner(system, prompt, names, ask_id):
        from kafa import assistant
        seen["prompt"] = prompt
        srv = Server(ctx=screen.ctx, ask_dir=assistant._work_dir(screen.ctx), ask_id=ask_id)
        srv.names = names
        srv.call("propose_add_event", {"date": "2099-01-05", "time": "15:00", "title": "수임처1 대표 미팅", "client": "수임처1"})
        return {"result": "2099-01-05 15:00 수임처1 대표 미팅을 넣을까요?", "is_error": False}
    screen.ctx.assistant_runner = runner
    p = screen.page
    _open(screen, "home")
    panel = p.locator("aside.asst")
    expect(panel).to_contain_text("다가오는 일정 · 신고 · 예약")
    expect(panel.get_by_role("button", name="달력으로 보기")).to_be_visible()
    panel.locator("textarea").fill("가나상사 대표 미팅 잡아줘")
    panel.get_by_role("button", name="보내기").click()
    expect(panel.locator(".asst-log")).to_contain_text("가나상사 대표 미팅을 넣을까요?")
    assert "가나상사" not in seen["prompt"]
    panel.locator(".prop").get_by_role("button", name="넣기").click()
    expect(panel.locator(".prop")).to_contain_text("일정을 넣었습니다")
    from kafa import schedule
    assert [e["title"] for e in schedule.load(screen.base / "_내부")["events"]] == ["가나상사 대표 미팅"]
    # 직접 넣기 — 자동 실행 예약
    panel.get_by_role("button", name="직접 넣기").click()
    p.locator(".veil").get_by_role("button", name="자동 실행 예약").click()
    p.locator(".veil").get_by_label("며칠").select_option("16")                  # 며칠은 오늘 날짜로 미리 골라 있다(다섯 번째 써 보기) — '16일' 고르기(전체 써 보기 낮음)
    p.locator(".veil").get_by_role("button", name="넣기", exact=True).click()
    expect(panel.locator(".asst-list")).to_contain_text("매달 16일 · 모든 수임처 처리하기")   # 일정 · 예약은 '때 · 누구 · 무엇' 한 꼴(열한 번째 써 보기 낮음)
    # 예약 줄을 누르면 바로 고치기 창 — 값을 채워 열리고 고친 대로 바뀐다(네 번째 써 보기 낮음: 지우고 다시 넣어야 했다 · 열한 번째 써 보기 낮음: 정보 창 없이 바로)
    panel.locator(".asst-list .asst-it", has_text="매달 16일").first.click()
    expect(p.locator(".veil h2")).to_have_text("예약 고치기")
    expect(p.locator(".veil").get_by_label("며칠")).to_have_value("16")
    p.locator(".veil").get_by_label("며칠").select_option("20")
    p.locator(".veil").get_by_role("button", name="고치기").click()
    expect(p.locator("#banner-wrap")).to_contain_text("예약을 고쳤습니다")
    runs = schedule.load(screen.base / "_내부")["runs"]
    assert len(runs) == 1 and runs[0]["when"]["day"] == 20
    # 달력에 사무실 일정도
    panel.get_by_role("button", name="달력으로 보기").click()
    expect(p.locator(".veil h2")).to_contain_text("신고 기한 · 일정")


def test_review_shows_only_one_month_with_a_month_picker(screen):
    """전표 검토는 한 달 건만 — 여러 달이 있으면 위에 '볼 달' 고르기, 업로드본도 그 달 파일만(2026-12-21 사용자: 10월 · 11월이 섞였다)."""
    _prepare(screen)
    p = screen.page
    _open(screen, "home")
    client = p.evaluate("() => S.prog.clients.find((c) => c.sheet_rows > 2).client")
    _go(screen, "dapji", f"S.client={client!r}; S.one=false; S.chip=''")
    n = p.evaluate("() => S.rows.filter((r) => r.client === S.client).length")
    p.evaluate("() => { S.rows.filter((r) => r.client === S.client).slice(0, 2).forEach((r) => { r.date = '2020-01-15'; }); renderDapji(); }")
    pick = p.get_by_label("볼 달")
    expect(pick.locator("option")).to_have_count(2)
    expect(p.locator(".strip .prog strong")).to_contain_text(f"/ {n - 2}건")
    expect(p.locator("#vh")).to_contain_text("남은 2건")
    pick.select_option("2020-01")
    expect(p.locator(".strip .prog strong")).to_contain_text("/ 2건")
    assert p.evaluate("() => finishPeriod()") == "2020-01"
    assert not screen.errors, screen.errors


def test_review_header_names_the_month_of_the_rows_left(screen):
    """한 달 건만 남은 수임처 — 머리 글은 그 건의 달, 홈의 처리할 달과 다르면 한 줄로 알린다(세 번째 써 보기: '11월분'이라 쓰고 10월 건을 보였다)."""
    _prepare(screen)
    p = screen.page
    _open(screen, "home")
    client = p.evaluate("() => S.prog.clients.find((c) => c.sheet_rows > 0).client")
    _go(screen, "dapji", f"S.client={client!r}; S.one=false; S.chip=''")
    p.evaluate("() => { S.rows.filter((r) => r.client === S.client).forEach((r) => { r.date = '2020-01-' + r.date.slice(8); }); renderDapji(); }")
    expect(p.locator("#vh")).to_contain_text("2020년 1월분")
    expect(p.locator(".month-note")).to_contain_text("2020년 1월분 건을 보입니다")
    expect(p.get_by_label("볼 달")).to_have_count(0)
    assert p.evaluate("() => finishPeriod()") == "2020-01"
    assert not screen.errors, screen.errors


def test_prepare_all_partial_failure_is_yellow_not_red(screen):
    """모두 처리하기에서 한 곳만 읽지 못하면 노란 '일부' 띠(전부 실패처럼 빨강이 아니게 — 네 번째 확인)."""
    _open(screen, "home")
    p = screen.page
    p.evaluate("() => banner('warn', '받은 자료 1개를 처리했습니다. 읽지 못한 파일 1개', ['x'])")
    b = p.locator("#banner-wrap .banner")
    expect(b).to_have_class(re.compile(r"\bwarn\b"))
    assert "rgb(255, 247, 224)" == b.evaluate("(e) => getComputedStyle(e).backgroundColor")
    assert not screen.errors, screen.errors


def test_review_empty_chip_points_to_what_is_left(screen):
    """고른 칸이 비면 남은 칸 단추 · 다 봤으면 업로드본 만들기(네 번째 써 보기 — '0건'만 보였다)."""
    _prepare(screen)
    _review(screen, "가나상사")
    p = screen.page
    # 추천을 받은 것처럼(출처 '이력') — 직접 고른(출처 없음) 건은 열 번째 써 보기 중간부터 '계정 없음' 칩에 남는다
    p.evaluate("() => { S.one = false; S.chip = 'pick'; S.rows.filter((r) => r.client === S.client).forEach((r) => { if (!r.chosen) { r.chosen = r.suggested || '복리후생비'; if (r.source === '없음') r.source = '이력'; } }); renderDapji(); }")
    grid = p.locator(".grid")
    expect(grid).to_contain_text("에 남은 건이 없습니다")
    grid.get_by_role("button", name="모두 보기").click()
    expect(p.locator(".grid tbody tr").first).to_be_visible()
    p.evaluate("() => { S.chip = 'pick'; S.rows.filter((r) => r.client === S.client).forEach((r) => S.reviewed.add(r.key)); renderDapji(); }")
    expect(grid.get_by_role("button", name="업로드본 만들기")).to_be_visible()
    assert not screen.errors, screen.errors


def test_review_detail_does_not_keep_another_clients_row(screen):
    """표 보기에서 다른 수임처로 바꾸면 오른쪽 상세에 앞 수임처 건이 남지 않는다 — 남으면 다른 수임처 건을 확정할 수 있었다(써 보기 점검)."""
    _prepare(screen)
    p = screen.page
    _open(screen, "dapji")
    clients = p.evaluate("() => [...new Set(S.rows.map((r) => r.client))]")
    assert len(clients) >= 2, clients
    a, b = clients[0], clients[1]
    p.evaluate(f"() => {{ S.client = {a!r}; S.one = false; S.sel = S.rows.find((r) => r.client === {a!r}).key; renderDapji(); }}")
    expect(p.locator("aside.detail")).to_contain_text(f"수임처: {a}")
    p.evaluate(f"() => {{ S.client = {b!r}; S.one = false; renderDapji(); }}")
    expect(p.locator("aside.detail")).not_to_contain_text(f"수임처: {a}")
    assert not screen.errors, screen.errors


def test_assistant_asks_which_client_before_sending(screen):
    """업무 비서 3단계 — 수임처 이름이 한 글자 틀리면 보내기 전에 어느 곳인지 묻고, 고른 곳의 번호로 가려 보낸다(틀린 말도 안 나감)."""
    seen = {}

    def runner(system, prompt, names, ask_id):
        seen["prompt"] = prompt
        return {"result": "네, 보겠습니다.", "is_error": False}
    screen.ctx.assistant_runner = runner
    p = screen.page
    _open(screen, "home")
    panel = p.locator("aside.asst")
    panel.locator("textarea").fill("가나상서 자료 어때?")
    panel.get_by_role("button", name="보내기").click()
    chips = panel.locator(".asst-chips")
    expect(chips).to_contain_text("'가나상서' — 어느 곳인가요?")
    assert "prompt" not in seen                                                # 고르기 전에는 보내지 않는다
    chips.get_by_role("button", name=re.compile("^가나상사")).click()
    expect(panel.locator(".ai").last).to_contain_text("네, 보겠습니다.")
    assert "가나상서" not in seen["prompt"] and "가나상사" not in seen["prompt"] and "수임처" in seen["prompt"]
    assert not screen.errors, screen.errors


def test_assistant_prepare_card_runs_the_screen_button_and_notes_the_result(screen):
    """업무 비서 4단계 — '처리하기' 카드를 누르면 화면의 처리하기(기존 단추 기능)가 돌고, 결과 한 줄이 대화에 남는다.
    허락표에 없는 이름은 하지 않는다."""
    from kafa import assistant
    from kafa.assistant_mcp import Server
    client = assistant._clients(screen.ctx)[0]

    def runner(system, prompt, names, ask_id):
        srv = Server(ctx=screen.ctx, ask_dir=assistant._ask_dir(screen.ctx, ask_id), ask_id=ask_id)
        srv.names = names
        r = srv.call("propose_prepare", {"client": names.to_token[client]})
        assert not r.get("isError"), r
        return {"result": "처리할까요?", "is_error": False}
    screen.ctx.assistant_runner = runner
    p = screen.page
    _open(screen, "home")
    panel = p.locator("aside.asst")
    panel.locator("textarea").fill("처리해 줘")
    panel.get_by_role("button", name="보내기").click()
    card = panel.locator(".prop")
    expect(card).to_contain_text(f"처리하기 — {client}")
    card.get_by_role("button", name="처리하기").click()
    expect(p.locator("#banner-wrap .banner").first).to_be_visible(timeout=30000)      # 기존 처리하기가 돌았다(결과 알림)
    p.wait_for_function("() => !(S.asstJobs || []).length", timeout=30000)
    turns = screen.ctx.assistant.turns
    assert turns[-1]["role"] == "note" and f"처리하기 — {client}" in turns[-1]["text"] and "→" in turns[-1]["text"]
    p.evaluate("() => runDirective({ screen: 'rm_everything', args: {} })")
    expect(p.locator("#banner-wrap")).to_contain_text("비서가 모르는 일")
    assert not screen.errors, screen.errors


def test_assistant_red_card_needs_two_presses(screen):
    """업무 비서 2단계 — 같은 코드를 다른 계정이 쓰고 있으면 빨간 카드. 처음 누르면 '정말 …?'로 바뀌고 한 번 더 눌러야 들어간다."""
    from kafa import assistant
    from kafa.assistant_mcp import Server
    client = assistant._clients(screen.ctx)[0]

    def runner(system, prompt, names, ask_id):
        srv = Server(ctx=screen.ctx, ask_dir=assistant._ask_dir(screen.ctx, ask_id), ask_id=ask_id)
        srv.names = names
        r = srv.call("propose_account_add", {"client": names.to_token[client], "code": "811", "account": "주주임원단기대여금"})
        assert not r.get("isError"), r
        return {"result": "넣을까요?", "is_error": False}
    screen.ctx.assistant_runner = runner
    p = screen.page
    _open(screen, "home")
    panel = p.locator("aside.asst")
    panel.locator("textarea").fill("811 에 주주임원단기대여금 넣어 줘")
    panel.get_by_role("button", name="보내기").click()
    card = panel.locator(".prop")
    expect(card).to_contain_text("계정 바꾸기")
    expect(card).to_contain_text("바뀐 뒤: (판)주주임원단기대여금")
    expect(card).to_have_class(re.compile("danger"))                            # 카드째 빨강(써 보기 점검)
    yes = card.get_by_role("button", name="바꾸기")
    expect(yes).to_have_class(re.compile("btn-danger"))
    yes.click()
    expect(card.get_by_role("button", name="네, 바꿉니다")).to_be_visible()      # 아직 안 들어감
    expect(card.locator(".warn-line")).to_contain_text("811번")                  # 무엇이 바뀌는지 카드 안에 붉게(써 보기 점검)
    from kafa import client_accounts
    assert not (client_accounts.load(client) or {}).get("custom")
    card.get_by_role("button", name="네, 바꿉니다").click()
    expect(card.locator(".ok")).to_contain_text("바꿨습니다 — 811")
    p.evaluate("() => S.asstPanels.forEach((x) => x.box.isConnected && x.draw())")   # 다시 그려도 끝난 카드에 단추가 다시 생기지 않는다(검토 후속)
    expect(panel.locator(".prop", has_text="바꿨습니다").get_by_role("button")).to_have_count(0)
    assert 811 in (client_accounts.load(client) or {}).get("custom", {}).values()
    assert not screen.errors, screen.errors


def test_assistant_open_card_moves_to_the_screen(screen):
    """업무 비서 1단계 — 비서가 '열기' 카드를 띄우고, 담당자가 '열기'를 누르면 그 화면으로(저절로 옮기지 않는다). 단추 글자는 서버가 정한 것."""
    from kafa.assistant_mcp import Server

    def runner(system, prompt, names, ask_id):
        from kafa import assistant
        srv = Server(ctx=screen.ctx, ask_dir=assistant._ask_dir(screen.ctx, ask_id), ask_id=ask_id)   # 운영과 같은 질문 폴더
        srv.names = names
        srv.call("propose_open", {"screen": "intake"})
        return {"result": "자료 넣기 화면을 열까요?", "is_error": False}
    screen.ctx.assistant_runner = runner
    p = screen.page
    _open(screen, "home")
    panel = p.locator("aside.asst")
    panel.locator("textarea").fill("자료 넣는 화면 열어 줘")
    panel.get_by_role("button", name="보내기").click()
    card = panel.locator(".prop")
    expect(card).to_contain_text("화면 열기 — 자료 넣기")
    card.get_by_role("button", name="열기").click()
    expect(p.locator("#vh h1")).to_have_text("자료 넣기")
    assert not screen.errors, screen.errors


def test_assistant_low_items_second_walk(screen):
    """두 번째 써 보기 낮음 — 빈 칸 보내기는 칸 위 빨간 글씨 · 흐린 단추, 접기 글자, 처리할 달 단추, 카드 제목만 굵게,
    기억 지우기 되돌리기, 급여 맞추기 열기 카드는 그 칸으로."""
    from kafa import assistant
    from kafa.assistant_mcp import Server
    client = assistant._clients(screen.ctx)[0]

    def runner(system, prompt, names, ask_id):
        srv = Server(ctx=screen.ctx, ask_dir=assistant._ask_dir(screen.ctx, ask_id), ask_id=ask_id)
        srv.names = names
        r = srv.call("propose_open", {"screen": "payroll", "client": names.to_token[client]})
        assert not r.get("isError"), r
        srv.call("propose_prepare", {"client": names.to_token[client]})
        return {"result": "열까요?", "is_error": False}
    screen.ctx.assistant_runner = runner
    p = screen.page
    _open(screen, "home")
    panel = p.locator("aside.asst")
    send = panel.get_by_role("button", name="보내기")
    expect(send).to_have_class(re.compile("dim"))
    send.click()
    expect(panel.locator(".asst-hint")).to_have_text("물어볼 것을 먼저 적어 주세요")
    panel.locator("textarea").fill("급여 화면")
    expect(panel.locator(".asst-hint")).to_be_hidden()
    expect(send).not_to_have_class(re.compile("dim"))
    per = p.evaluate("() => S.prog.period")
    expect(panel.locator(".qs")).to_contain_text(f"{int(per[5:])}월분 처리 건수")
    send.click()
    card = panel.locator(".prop", has_text="급여 맞추기")
    expect(card.locator("strong")).to_have_text(f"화면 열기 — {client} › 급여 맞추기")
    prep = panel.locator(".prop", has_text="처리하기")
    expect(prep.locator("strong")).to_have_text(f"처리하기 — {client}")      # 제목만 굵게
    expect(prep.locator(".sub").first).to_be_visible()
    card.get_by_role("button", name="열기").click()
    expect(p.locator('.cl-tabs [data-tab="recon"]')).to_have_attribute("aria-pressed", "true")
    expect(p.locator(".veil:not(.cl-veil)")).to_have_count(1)                     # 맞추기 창까지 바로 열린다(네 번째 써 보기)
    p.keyboard.press("Escape")
    p.locator(".cl-veil .cl-x, .cl-veil [aria-label='닫기']").first.click()
    panel.get_by_role("button", name="업무 비서 칸 접기").click()
    expect(p.locator("aside.asst").get_by_role("button", name="업무 비서 열기")).to_be_visible()   # 접힌 띠는 '‹ 비서'(전체 써 보기 낮음)
    assert not screen.errors, screen.errors


def test_assistant_home_job_notice_goes_into_its_card(screen):
    """홈에서 '처리하기 — 모든 수임처' 카드를 누르면 결과 알림은 위쪽 띠가 아니라 그 카드의 '자세히'로(두 번째 써 보기),
    끝난 카드에 단추가 다시 생기지 않고, 다른 단추의 알림은 예전처럼 띠에(검토 후속)."""
    from kafa import assistant
    from kafa.assistant_mcp import Server

    def runner(system, prompt, names, ask_id):
        srv = Server(ctx=screen.ctx, ask_dir=assistant._ask_dir(screen.ctx, ask_id), ask_id=ask_id)
        srv.names = names
        r = srv.call("propose_prepare", {})
        assert not r.get("isError"), r
        return {"result": "모두 처리할까요?", "is_error": False}
    screen.ctx.assistant_runner = runner
    p = screen.page
    _open(screen, "home")
    panel = p.locator("aside.asst")
    panel.locator("textarea").fill("모두 처리해 줘")
    panel.get_by_role("button", name="보내기").click()
    card = panel.locator(".prop", has_text="처리하기 — 모든 수임처")
    yes = card.get_by_role("button").first
    yes.click()
    card.get_by_role("button").first.click()                                     # 빨간 카드 — 두 번
    p.wait_for_function("() => !(S.asstJobs || []).length", timeout=60000)
    done = panel.locator(".prop", has_text="처리하기 — 모든 수임처")
    expect(done.locator("details summary")).to_have_text("자세히")
    expect(done.get_by_role("button")).to_have_count(0)
    expect(p.locator("#banner-wrap .banner")).to_have_count(0)
    done.locator("details summary").click()
    expect(done.locator("details")).to_contain_text("파일")   # '새 파일 N개를 처리했습니다'(아홉 번째 써 보기 중간 — 자료/파일이 섞였다)
    p.evaluate("() => banner('info', '다른 단추 알림')")                           # 다른 알림은 띠에
    expect(p.locator("#banner-wrap")).to_contain_text("다른 단추 알림")
    assert not screen.errors, screen.errors


def test_assistant_added_event_stays_visible_when_the_list_folds(screen):
    """일정이 4줄 넘게 있어도 비서 카드로 방금 넣은 일정은 '더 보기' 안에 숨지 않는다(세 번째 써 보기)."""
    from kafa import assistant, schedule
    from kafa.assistant_mcp import Server
    from datetime import date, timedelta
    internal = screen.base / "_내부"
    day = lambda n: (date.today() + timedelta(days=n)).isoformat()                 # 목록은 45일 안 일정만 보인다
    for i in range(5):
        schedule.add_event(internal, date_=day(i + 1), time_="09:00", title=f"가상 회의{i}")
    late = day(20)

    def runner(system, prompt, names, ask_id):
        srv = Server(ctx=screen.ctx, ask_dir=assistant._ask_dir(screen.ctx, ask_id), ask_id=ask_id)
        srv.names = names
        srv.call("propose_add_event", {"date": late, "time": "10:00", "title": "법인세 미리 상담"})
        return {"result": "넣을까요?", "is_error": False}
    screen.ctx.assistant_runner = runner
    p = screen.page
    _open(screen, "home")
    panel = p.locator("aside.asst")
    panel.locator("textarea").fill("1월 20일 10시 법인세 미리 상담 일정 넣어줘")
    panel.get_by_role("button", name="보내기").click()
    panel.locator(".prop").get_by_role("button", name="넣기").click()
    expect(panel.locator(".asst-it.new")).to_contain_text("법인세 미리 상담")
    # 물으면 상자가 접힌다 — 접혀도 방금 넣은 줄 하나는 보인다(다섯 번째 써 보기: 접기가 듣지 않았다)
    expect(panel.locator(".asst-list .lh button").first).to_contain_text("▸")
    p.evaluate("viewHome()")                                                     # 홈을 다시 그려도 방금 넣은 줄은 남는다(네 번째 써 보기)
    expect(p.locator("aside.asst .asst-it.new")).to_contain_text("법인세 미리 상담")
    assert not screen.errors, screen.errors


def test_assistant_remembered_name_delete_can_be_undone(screen):
    from kafa import assistant
    assistant.save_not_client("가나상")
    p = screen.page
    _open(screen, "home")
    _go(screen, "settings")
    box = p.locator("section.card", has_text="업무 비서가 기억한 이름")
    box.get_by_role("button", name="지우기").click()
    expect(box).to_contain_text("'가나상'을 지웠습니다")
    box.get_by_role("button", name="되돌리기").click()
    expect(box).to_contain_text("'가나상' — 수임처가 아닌 말로 기억함")
    assert "가나상" in assistant.load_not_clients()
    assert not screen.errors, screen.errors


def test_wehago_button_asks_twice_before_closing_a_plain_browser(screen):
    """위 띠 파란 'Wehago' — 일반 브라우저에 위하고가 켜져 있으면 ① 알림(진행 · 취소) ② 닫힘 경고(닫고 진행 · 취소) 뒤에만 닫고 연다."""
    class Page:
        url = "https://www.wehago.com/#/main"

        def is_closed(self):
            return False

        def bring_to_front(self):
            pass

    class Session:
        def __call__(self):
            return self

        def __enter__(self):
            return Page()

        def __exit__(self, *exc):
            return False
    closed = []
    screen.ctx.collect_session = Session()
    screen.ctx.plain_wehago = (lambda: [] if closed else [(7, "WEHAGO")], lambda hs: closed.extend(hs) or len(hs))
    p = screen.page
    _open(screen, "home")
    rail = p.locator('.rail-b[data-rail="w"]')
    expect(rail).to_contain_text("위하고")

    class Btn:                                                              # 왼쪽 막대 '위하고' → 옆 작은 창의 '위하고 창 열기'
        def click(self):
            rail.click()
            b = p.locator(".rail-pop .btn-wehago")
            expect(b).to_be_visible()
            b.click()
    btn = Btn()
    btn.click()
    expect(p.locator(".veil h2")).to_have_text("위하고가 일반 브라우저로 켜져 있습니다")
    p.locator(".veil").get_by_role("button", name="취소").click()          # 취소하면 아무것도 닫지 않는다
    assert not closed
    btn.click()
    p.locator(".veil").get_by_role("button", name="진행").click()
    expect(p.locator(".veil h2")).to_have_text("지금 브라우저가 닫힙니다")
    expect(p.locator(".veil")).to_contain_text("· WEHAGO")                    # 닫힐 창의 제목을 보여 준다
    p.locator(".veil").get_by_role("button", name="닫고 진행").click()
    expect(p.locator("#banner-wrap")).to_contain_text("위하고 창을 엽니다")
    assert closed == [7]
    btn.click()                                                            # 이미 떠 있으면 앞으로만
    expect(p.locator("#banner-wrap")).to_contain_text("켜져 있는 위하고 창을 앞으로")
    screen.ctx.wehago.close()


def test_clients_with_a_code_prefix_offer_merge(screen):
    """'[(109)] 갈비왕' 과 '갈비왕' — 수임처 관리 위에 같은 수임처로 보인다고 알리고 '합치기'로 하나로(2026-12-16 사용자)."""
    from kafa import client_info as ci
    from kafa.screen import actions as a
    a.client_save(screen.ctx, "갈비왕", {}, new=True)
    a.client_save(screen.ctx, "[(109)] 갈비왕", {}, new=True)
    ci.save("[(109)] 갈비왕", {"bizno": "111-11-11119"})
    p = screen.page
    _open(screen, "clients")
    box = p.locator(".warnbox", has_text="같은 수임처로 보이는 이름 1쌍")
    expect(box).to_contain_text("[(109)] 갈비왕 → 갈비왕")
    box.get_by_role("button", name="합치기").click()
    p.locator(".veil").get_by_role("button", name="합치기").click()
    expect(p.locator("#banner-wrap")).to_contain_text("'[(109)] 갈비왕'을 '갈비왕'으로 합쳤습니다")
    expect(p.locator(".warnbox", has_text="같은 수임처로 보이는")).to_have_count(0)
    expect(p.locator("tbody tr", has_text="갈비왕")).to_contain_text("111-11-11119")


def test_assistant_panel_width_can_be_changed_and_is_remembered(screen):
    p = screen.page
    _open(screen, "home")
    panel = p.locator("aside.asst")
    w0 = panel.evaluate("e => e.offsetWidth")
    grip = panel.get_by_role("separator", name="업무 비서 너비 — 끌거나 ←/→")
    box = grip.bounding_box()
    p.mouse.move(box["x"] + 3, box["y"] + box["height"] / 2)
    p.mouse.down()
    p.mouse.move(box["x"] - 120, box["y"] + box["height"] / 2, steps=5)          # 왼쪽으로 끌면 넓어진다
    p.mouse.up()
    w1 = panel.evaluate("e => e.offsetWidth")
    assert w1 >= w0 + 100
    grip.focus()
    p.keyboard.press("ArrowRight")                                               # 글쇠로도(→ 좁게)
    assert panel.evaluate("e => e.offsetWidth") == w1 - 30
    _open(screen, "home")                                                        # 다시 열어도 그 너비
    assert p.locator("aside.asst").evaluate("e => e.offsetWidth") == w1 - 30
    p.locator("aside.asst .asst-grip").dblclick()                               # 두 번 누르면 처음 너비
    assert p.locator("aside.asst").evaluate("e => e.offsetWidth") == 350


def test_ai_settings_live_in_the_settings_tab(screen):
    """관리 탭에 'AI' 는 없고, 설정 안에 AI(처음 보는 가맹점 묻기) 칸 — 예전 주소 #claude 도 그리로(2026-12-16 사용자)."""
    p = screen.page
    _open(screen, "settings")
    expect(p.locator("#subnav")).not_to_contain_text("AI")
    expect(p.locator("#set-ai")).to_contain_text("AI — 처음 보는 가맹점의 계정 묻기")
    expect(p.locator("#set-ai")).to_contain_text("AI 키")
    _open(screen, "claude")
    assert p.evaluate("S.route") == "settings"
    expect(p.locator("#subnav button[aria-current=page]")).to_have_text("설정")
    expect(p.locator("aside.asst")).to_have_count(0)
    _open(screen, "home")
    assert "구독" not in p.locator("aside.asst").inner_text()                  # 업무 비서 칸의 안내 글은 뺐다


def test_loading_card_is_short_first_then_explains_when_slow(screen):
    """화면 전환 로딩(시안 C · 2026-12-16 사용자): 짧으면 '○○ 여는 중…'만, 2초가 넘으면 하는 일 · 걸린 시간, 20초가 넘으면 볼 것 · 홈으로."""
    p = screen.page
    _open(screen, "home")
    p.evaluate("""() => { const real = performance.now.bind(performance); window.__off = 0;
      performance.now = () => real() + window.__off;
      const v = document.createElement('div'); v.id = 'ld-test'; document.body.append(v);
      v.append(loadingView('dapji', '가나상사 전표 검토')); }""")
    card = p.locator("#ld-test .ld-card")
    expect(card).to_contain_text("가나상사 전표 검토 여는 중…")
    assert not card.locator(".ld-what").is_visible() and "long" not in card.get_attribute("class")
    p.evaluate("window.__off = 3000")
    expect(card).to_have_class(re.compile(r"\blong\b"))
    expect(card.locator(".ld-what")).to_contain_text("전표 검토 엑셀을 읽고")
    expect(card.locator(".ld-what")).to_contain_text("초째")
    assert not card.get_by_role("button", name="홈으로").is_visible()
    p.evaluate("window.__off = 21000")
    expect(card).to_have_class(re.compile(r"\blate\b"))
    expect(card.locator(".ld-hint")).to_contain_text("엑셀에서 열려 있으면 닫아")
    expect(card.get_by_role("button", name="홈으로")).to_be_visible()
    p.evaluate("document.getElementById('ld-test').remove()")


def test_put_data_only_for_open_vat_months_and_auto_collect_button(screen):
    """[자료 넣기]는 이번 차례 달과 이번 부가세 신고에 들어가는 지난 달에만(이미 신고한 기간 · 아직 안 나온 달은 없음).
    수임처 작업 '① 자료 넣기'에 [위하고에서 자동 받기] — 그 수임처 · 그 달 신용카드 매입만(2026-12-16 사용자)."""
    import json as _json
    p = screen.page
    _open(screen, "home")
    d = p.evaluate("api('/api/progress?period=' + encodeURIComponent(document.querySelector('#vh select.pick-sel').value))")
    c = d["clients"][0]
    months = [m["period"] for m in (c["vat"] or {}).get("months", []) if m["state"] != "future"]
    past_open = next((m for m in months if m != d["current"]), None)
    y, mo = (int(x) for x in d["current"].split("-"))
    closed = f"{y if mo > 6 else y - 1}-{'05' if mo > 6 else '11'}"            # 이미 신고가 끝난 기간의 달
    assert closed not in months
    p.evaluate(f"S.progPeriod = '{closed}'; viewHome()")
    _settled(screen)
    expect(p.locator("#view")).to_contain_text("kafa 기록이 없는 수임처")               # 이미 신고한 지난 달 — 기록 없는 곳은 한 줄로(전체 써 보기)
    assert p.locator(".bcol[data-col=wait]").get_by_role("button", name="자료 넣기").count() == 0
    assert past_open, months                                                  # 가짜 자료: 분기 · 반기 모두 이번 신고에 지난 달이 있다
    p.evaluate(f"S.progPeriod = '{past_open}'; viewHome()")
    _settled(screen)
    expect(p.locator(f".bcard[data-client='{c['client']}']").get_by_role("button", name="자료 넣기")).to_be_visible()
    sent = []

    def fake(route):
        sent.append(_json.loads(route.request.post_data or "{}"))
        route.fulfill(status=200, content_type="application/json",
                      body=_json.dumps({"ok": True, "count": 1, "month": sent[-1].get("month"), "parts": ["cards"], "reused": True}))
    p.route("**/api/collect-start", fake)
    p.evaluate(f"S.progPeriod = '{d['current']}'")
    p.evaluate(f"openWork('{c['client']}')")
    _settled(screen)
    p.locator(".steps-w > li").nth(0).get_by_role("button", name="위하고에서 자동 받기").click()
    expect(p.locator("#banner-wrap")).to_contain_text("신용카드 매입을 받아")
    assert sent and sent[0]["clients"] == [c["client"]] and sent[0]["parts"] == ["cards"] and sent[0]["month"] == d["current"]


def test_client_detail_opens_as_a_modal_over_the_work_screen(screen):
    """수임처 작업 › 처리 기준 '상세 정보' — 화면을 옮기지 않고 모달로, 닫으면 보던 화면 그대로(2026-12-16 사용자:
    누르면 한 번 제자리로 돌아오는 것처럼 보였다). 고친 게 있으면 닫을 때 보던 화면도 새로. 자료 넣기에는 Wehago 단추가 없다."""
    _prepare(screen)
    _open(screen, "home")
    _go(screen, "work", "S.cSel = '가나상사'")
    p = screen.page
    p.locator("section.card", has=p.locator("h3", has_text="처리 기준")).get_by_role("button", name="상세 정보").click()
    modal = p.locator(".cl-veil")
    expect(modal.locator("h2")).to_have_text("가나상사")
    assert p.evaluate("S.route") == "work" and p.evaluate("location.hash") == "#work"
    expect(p.locator("#vh h1")).to_have_text("가나상사")                       # 뒤의 화면은 그대로
    p.keyboard.press("Escape")                                                # Esc 로 닫힘
    expect(modal).to_have_count(0)
    p.locator("#vh").get_by_role("button", name="상세 정보").click()          # 위 한 줄의 '상세 정보'도 같은 모달
    expect(modal.locator("h2")).to_have_text("가나상사")
    modal.locator("section.card", has=p.locator("h3", has_text="처리 기준")).get_by_role("button", name="수정").click()
    dlg = p.locator(".veil").last
    dlg.get_by_role("button", name="없음").first.click()
    dlg.locator(".btn-pri").click()
    expect(p.locator(".veil")).to_have_count(1)
    expect(modal.locator("section.card", has=p.locator("h3", has_text="처리 기준"))).to_contain_text("없음")   # 모달 안에서 바로
    modal.get_by_role("button", name="닫기").click()
    _settled(screen)
    expect(modal).to_have_count(0)
    expect(p.locator("#vh .sub")).to_contain_text("직원 없음")                 # 닫을 때 작업 화면도 새로
    _go(screen, "intake")
    assert p.locator("#vh").get_by_role("button", name="Wehago").count() == 0  # 자동 받기가 있고 왼쪽 막대에도 있으니 뺐다
    assert not screen.errors, screen.errors


def test_payroll_people_and_reconcile_in_client_detail(screen):
    """수임처 상세 › 급여 — 사원별 급여 계정을 넣고, 급여 맞추기에서 그달 합계를 넣으면 맞는지 본다(합성 값)."""
    _prepare(screen)
    _open(screen, "clients")
    _go(screen, "client", "S.cSel = '가나상사'")
    p = screen.page
    p.locator(".cl-veil .cl-tabs [data-tab=people]").click()
    sec = p.locator(".cl-veil [data-panel=people]")
    sec.get_by_role("button", name="사원 추가").click()
    dlg = p.locator(".veil").last
    dlg.get_by_label("사원코드").fill("1001")
    dlg.get_by_label("사원 이름").fill("가상직원")
    dlg.get_by_label("급여 계정").fill("806")                               # 계정표에 없는 코드 — 저장하지 않고 알림
    dlg.get_by_role("button", name="추가").click()
    expect(dlg.locator(".warnbox")).to_contain_text("계정표에 없는")
    dlg.get_by_label("급여 계정").fill("504")
    dlg.get_by_label("급여 계정").press("Enter")
    p.locator(".veil", has_text="직원 있음으로 정할까요?").get_by_role("button", name="직원 있음으로").click()   # 첫 사원 — 직원 유무를 같이 정한다(네 번째 써 보기 낮음)
    expect(p.locator(".veil")).to_have_count(1)
    sec = p.locator(".cl-veil [data-panel=people]")
    expect(sec.locator("tbody tr")).to_contain_text("504 (제)임금")
    expect(sec.locator("tbody tr")).to_contain_text("제조")
    p.locator(".cl-veil .cl-tabs [data-tab=recon]").click()
    p.locator(".cl-veil [data-panel=recon]").get_by_role("button", name="맞추기 열기").click()
    dlg = p.locator(".veil").last
    expect(dlg.locator("h2")).to_have_text("가나상사 — 급여 맞추기")
    _pick_month(dlg, "귀속월", "2026-11")                                     # 해 · 달 두 칸(다섯 번째 써 보기 낮음)
    expect(dlg.locator(".recon-f[data-month='2026-11']")).to_have_count(1)
    p.wait_for_function("() => document.querySelector('.recon-f').dataset.month === '2026-11' && !window.__reconLoading")
    vals = {"급여자료(그달 합계) 지급총액": "3000000", "급여자료(그달 합계) 국민연금": "135000", "급여자료(그달 합계) 차인지급액": "2865000",
            "4대보험 고지(근로자분만) 국민연금": "135000", "통장(급여 이체) 급여 이체 합계": "2,860,000"}
    for label, v in vals.items():
        dlg.get_by_label(label, exact=True).fill(v)
    dlg.get_by_role("button", name="저장하고 맞춰 보기").click()
    t = dlg.locator(".recon-t").first
    expect(t.locator("tr[data-key=net_calc]")).to_contain_text("✓ 맞음")
    expect(t.locator("tr[data-key=pension]")).to_contain_text("✓ 맞음")
    expect(t.locator("tr[data-key=bank]")).to_contain_text("5,000")           # 차인지급액 ↔ 통장 — 차이 금액
    expect(t.locator("tr[data-key=health]")).to_contain_text("자료 기다림")
    expect(dlg).to_contain_text("2026년 11월분 차이 있음")
    box = dlg.get_by_label("급여자료(그달 합계) 지급총액", exact=True)
    box.fill("3,000,000.00")                                                  # 소수점 — 3억으로 바꾸지 않고 저장 때 알린다
    box.blur()
    expect(box).to_have_value("3,000,000.00")
    dlg.get_by_role("button", name="저장하고 맞춰 보기").click()
    expect(dlg.locator(".warnbox")).to_contain_text("금액으로 읽지 못했습니다")
    box.fill("3000000")
    p.keyboard.press("Escape")                                                # 저장하지 않은 숫자 — 먼저 묻는다
    ask = p.locator(".veil").last
    expect(ask.locator("h2")).to_have_text("저장하지 않은 숫자")
    p.keyboard.press("Escape")                                                # Esc = 취소 — 급여 맞추기 창은 그대로
    expect(p.locator(".veil")).to_have_count(2)
    dlg.get_by_role("button", name="저장하고 맞춰 보기").click()
    expect(t.locator("tr[data-key=bank]")).to_contain_text("5,000")
    dlg.locator("summary", has_text="기간 합계로 맞추기").click()             # 반기 원천세는 기간 값으로
    dlg.get_by_label("기간 원천세 신고(근로소득) 소득세", exact=True).fill("0")
    dlg.get_by_role("button", name="기간 값 저장하고 맞춰 보기").click()
    expect(dlg.locator(".recon-period")).to_contain_text("넣어 둔 달 1개(2026년 11월분)")
    p.keyboard.press("Escape")                                                # 닫으면 상세의 급여 칸에도 그달 표시
    expect(p.locator(".veil")).to_have_count(1)
    row = p.locator(".cl-veil [data-panel=recon] table.wgrid tbody tr").first      # 닫으면 급여 맞추기 표에도 그달
    expect(row).to_contain_text("2026년 11월분")
    expect(row).to_contain_text("차이 있음")
    assert not screen.errors, screen.errors


def _pick_month(dlg, label, ym):
    """달 고르기(해 · 달 두 칸 — yearMonthPick)."""
    y, m = ym.split("-")
    dlg.get_by_label(f"{label} 해", exact=True).select_option(y)
    dlg.get_by_label(f"{label} 달", exact=True).select_option(m)


def _saved(s):
    """화면이 고친 것을 다 저장할 때까지."""
    s.page.wait_for_function("() => !S.dirty.size && !S.saving", timeout=8000)


def test_review_detail_edits_are_saved_without_confirm(screen):
    """상세 칸에서 고친 계정 · 유형 · 메모는 '확정' 없이 다른 건으로 가도 남는다(2026-12-16 사용성 점검 H1)."""
    _prepare(screen)
    _review(screen, "가나상사")
    p = screen.page
    rows = p.evaluate("visible().map(r => r.key)")
    p.locator(f'tbody tr[data-key="{rows[0]}"] td.vend').click()
    acct = p.locator(".detail #d-acct")
    acct.fill("소모품비")
    acct.press("Tab")
    other = [t for t in p.evaluate("S.types") if t != p.evaluate(f"S.rows.find(r => r.key === {rows[0]!r}).type_chosen")][0]
    p.locator(".detail .seg button", has_text=other).click()
    p.locator(".detail #d-memo").fill("가상 메모")
    p.locator(f'tbody tr[data-key="{rows[1]}"] td.vend').click()        # 확정하지 않고 다른 건으로
    _saved(screen)
    _review(screen, "가나상사")                                            # 다시 열어도(엑셀에서 다시 읽음)
    r = p.evaluate(f"S.rows.find(r => r.key === {rows[0]!r})")
    assert r["chosen"].endswith("소모품비") and r["type_chosen"] == other and r["memo"] == "가상 메모"
    assert rows[0] not in p.evaluate("[...S.reviewed]")                   # 확정 표시는 하지 않았다
    assert not screen.errors, screen.errors


def test_unpicked_text_is_not_saved_when_leaving_the_account_field(screen):
    """계정 칸에 '소모'만 두고 벗어나거나 [확정]을 눌러도 첫 후보를 저장하지 않는다 — 빨간 칸으로 남고, 목록에서 고르면 저장(네 번째 써 보기 중간)."""
    _prepare(screen)
    _review(screen, "가나상사")
    p = screen.page
    key = p.evaluate("(S.rows.filter(inClient).find(r => !r.chosen && !r.exclude) || {}).key")
    assert key, "합성 자료에 계정 없는 건이 있어야 한다"
    p.evaluate(f"S.chip = 'all'; S.sel = {key!r}; renderDapji()")
    acct = p.locator(".detail #d-acct")
    acct.fill("소모")
    acct.press("Escape")                                                  # 목록만 닫는다
    acct.press("Tab")                                                     # 칸을 벗어남
    expect(p.locator(".detail #d-acct")).to_have_class(re.compile(r"\berr\b"))
    _settled(screen)
    assert p.evaluate(f"S.rows.find(r => r.key === {key!r}).chosen") == ""
    p.locator(".detail").get_by_role("button", name="확정", exact=True).click()
    assert key not in p.evaluate("[...S.reviewed]") and p.evaluate(f"S.rows.find(r => r.key === {key!r}).chosen") == ""
    acct = p.locator(".detail #d-acct")
    acct.fill("소모")
    acct.press("ArrowDown")
    acct.press("Enter")                                                   # 목록에서 고른 것은 저장
    _settled(screen)
    got = p.evaluate(f"S.rows.find(r => r.key === {key!r}).chosen")
    assert "소모" in got and got.startswith("(")
    assert not screen.errors, screen.errors


def test_code_help_pick_of_a_non_top_account_confirms(screen):
    """F2 코드도움에서 고른 계정은 맨 위 줄이 아니어도 저장 · 확정된다 — '172 소모품'이 (판)소모품비에 밀려 빨갛게 거절됐다(검토 후속)."""
    _prepare(screen)
    _review(screen, "가나상사")
    p = screen.page
    key = p.evaluate("(S.rows.filter(inClient).find(r => !r.chosen && !r.exclude) || {}).key")
    assert key, "합성 자료에 계정 없는 건이 있어야 한다"
    p.evaluate(f"S.chip = 'all'; S.sel = {key!r}; renderDapji()")
    _settled(screen)
    p.locator(".detail #d-acct").focus()
    p.keyboard.press("F2")
    expect(p.locator(".veil")).to_contain_text("계정과목 코드도움")
    p.keyboard.type("172")
    p.keyboard.press("Enter")
    expect(p.locator(".detail #d-acct")).to_have_value("소모품")
    expect(p.locator(".detail #d-acct")).not_to_have_class(re.compile(r"\berr\b"))
    _saved(screen)
    assert p.evaluate(f"S.rows.find(r => r.key === {key!r}).chosen") == "소모품"
    p.locator(".detail").get_by_role("button", name="확정", exact=True).click()
    assert key in p.evaluate("[...S.reviewed]")
    assert not screen.errors, screen.errors


def test_exact_account_name_that_is_not_the_top_hit_is_saved(screen):
    """계정 이름과 똑같이 친 글자('원재료' 153)는 맨 위 줄((제)원재료비)이 아니어도 저장된다. 저장된 값은 다시 고르지 않아도 확정되고,
    표 칸에서도 받는다(검토 후속 — 맨 위가 아니면 거절해 수정이 말없이 사라졌다). 이름 일부('소모')는 여전히 저장하지 않는다."""
    _prepare(screen)
    _review(screen, "가나상사")
    p = screen.page
    keys = p.evaluate("S.rows.filter(inClient).filter(r => !r.chosen && !r.exclude).map(r => r.key)")
    assert len(keys) >= 2, "합성 자료에 계정 없는 건이 둘 있어야 한다"
    key, other = keys[0], keys[1]
    p.evaluate(f"S.chip = 'all'; S.sel = {key!r}; renderDapji()")
    _settled(screen)
    acct = p.locator(".detail #d-acct")
    acct.fill("원재료")
    acct.press("Escape")
    acct.press("Tab")
    _saved(screen)
    assert p.evaluate(f"S.rows.find(r => r.key === {key!r}).chosen") == "원재료"
    p.evaluate(f"S.sel = {key!r}; renderDapji()")                          # 다시 연 건 — 저장된 값 그대로 확정
    _settled(screen)
    p.locator(".detail").get_by_role("button", name="확정", exact=True).click()
    assert key in p.evaluate("[...S.reviewed]")
    expect(p.locator(".detail #d-need")).not_to_contain_text("저장하지 않았습니다")
    # 표 칸: 똑같은 이름은 저장, 이름 일부는 저장하지 않는다
    cell = p.locator(f'tbody tr[data-key="{other}"] input.acct')
    cell.fill("원재료")
    cell.press("Escape")
    cell.press("Tab")
    _saved(screen)
    assert p.evaluate(f"S.rows.find(r => r.key === {other!r}).chosen") == "원재료"
    cell = p.locator(f'tbody tr[data-key="{other}"] input.acct')
    cell.fill("소모")
    cell.press("Escape")
    cell.press("Tab")
    _saved(screen)
    assert p.evaluate(f"S.rows.find(r => r.key === {other!r}).chosen") == "원재료"
    assert not screen.errors, screen.errors


def test_blank_confirm_does_not_save_leftover_unpicked_text(screen):
    """'계정 비워 두고 확정'은 칸에 남은 고르지 않은 글자('소모')를 저장하지 않고 빈 계정으로 확정한다(검토 후속)."""
    _prepare(screen)
    _review(screen, "가나상사")
    p = screen.page
    key = p.evaluate("(S.rows.filter(inClient).find(r => !r.chosen && !r.exclude) || {}).key")
    p.evaluate(f"S.chip = 'all'; S.sel = {key!r}; renderDapji()")
    _settled(screen)
    acct = p.locator(".detail #d-acct")
    acct.fill("소모")
    acct.press("Escape")
    acct.press("Tab")
    expect(p.locator(".detail #d-acct")).to_have_class(re.compile(r"\berr\b"))
    p.locator(".detail").get_by_role("button", name="계정 비워 두고 확정").click()
    assert key in p.evaluate("[...S.reviewed]")
    _saved(screen)
    assert p.evaluate(f"S.rows.find(r => r.key === {key!r}).chosen") == ""
    assert not screen.errors, screen.errors


def test_table_edit_then_detail_confirm_keeps_the_account(screen):
    """표 칸에 계정을 넣고 오른쪽 '확정' — 넣은 계정이 지워지지 않는다(H2). 칩 숫자 · 줄 색도 바로 바뀐다."""
    _prepare(screen)
    _review(screen, "가나상사")
    p = screen.page
    key = p.evaluate("(S.rows.filter(inClient).find(r => !r.chosen && !r.exclude) || {}).key")
    assert key, "합성 자료에 계정 없는 건이 있어야 한다"
    p.evaluate("S.chip = 'all'; renderDapji()")
    box = p.locator(f'tbody tr[data-key="{key}"] input.acct')
    before = int(p.locator('.chips .chip[data-tone="warn"] .num').inner_text())
    box.click()
    box.fill("소모품비")
    box.press("Tab")
    expect(p.locator(".detail #d-acct")).to_have_value("(판)소모품비")      # 상세 칸도 같은 값 — 맨 위 줄 그 계정 이름으로(네 번째 써 보기 중간)
    # '계정 없음' 칩 숫자 — 직접 고른(확정 전) 건은 '계정 없음 N + 고름 M'으로 센다(열 번째 써 보기 중간: '추천 검토'에 섞였다)
    expect(p.locator('.chips .chip[data-tone="warn"] .num')).to_have_text(f"{before - 1} + 고름 1")
    expect(p.locator(f'tbody tr[data-key="{key}"] td.pickc')).not_to_have_class(re.compile(r"lane-warn"))
    p.locator(".detail").get_by_role("button", name="확정", exact=True).click()
    _saved(screen)
    r = p.evaluate(f"S.rows.find(r => r.key === {key!r})")
    assert r["chosen"] == "(판)소모품비" and key in p.evaluate("[...S.reviewed]")   # 저장한 정식 이름으로 바뀐다(세 번째 써 보기 중간 — '도서'로 남았다)
    assert not screen.errors, screen.errors


def test_bad_cell_does_not_block_other_saves_and_leaving_asks(screen):
    """한 칸이 틀려도 다른 고친 것은 저장되고(H3), 저장 못 한 칸이 있으면 나갈 때 묻는다. 그 건의 확정 표시는 뗀다."""
    _prepare(screen)
    _review(screen, "가나상사")
    p = screen.page
    k1, k2 = p.evaluate("visible().slice(0, 2).map(r => r.key)")
    p.locator(f'tbody tr[data-key="{k1}"] td.vend').click()
    p.locator(".detail #d-memo").fill("남아야 할 메모")
    p.locator(".detail #d-memo").press("Tab")
    p.locator(f'tbody tr[data-key="{k2}"] td.vend').click()
    acct = p.locator(".detail #d-acct")
    acct.fill("없는계정가나다")
    p.locator(".detail").get_by_role("button", name="확정", exact=True).click()
    p.wait_for_function(f"() => S.errs.has({k2!r})", timeout=8000)
    # 한 번만 — 상세 칸 아래 상자가 말하면 위 띠는 띄우지 않는다(열한 번째 써 보기 낮음: 띠와 상자가 같은 말을 했다)
    expect(p.locator(".detail")).to_contain_text("계정표에 없")
    expect(p.locator("#banner-wrap")).not_to_contain_text("계정표에 없어 저장하지 않았습니다")
    expect(p.locator(".detail #d-acct")).to_have_class(re.compile(r"\berr\b"))   # 거절된 칸은 빨갛게
    assert k2 not in p.evaluate("[...S.reviewed]")                       # 저장 못 한 건은 확정으로 보이지 않는다
    p.locator("#nav .brand").click()                                       # 홈으로 — 저장 못 한 칸이 있다고 묻는다
    ask = p.locator(".veil").last
    expect(ask.locator("h2")).to_have_text("저장하지 못한 칸이 있습니다")
    p.keyboard.press("Escape")                                             # 취소 — 전표 검토에 그대로
    expect(p.locator(".veil")).to_have_count(0)
    assert p.evaluate("S.route") == "dapji" and p.evaluate("location.hash") == "#dapji"
    p.locator("#nav .brand").click()
    p.locator(".veil").last.get_by_role("button", name="버리고 나가기").click()
    _settled(screen)
    assert p.evaluate("S.route") == "home"
    _review(screen, "가나상사")
    assert p.evaluate(f"S.rows.find(r => r.key === {k1!r}).memo") == "남아야 할 메모"   # 다른 고친 것은 저장됐다
    assert not screen.errors, screen.errors


def test_one_by_one_opens_with_cursor_in_account_and_type_keys_need_alt(screen):
    """한 건씩 보기를 열면 계정 칸에 커서 — 바로 친 숫자는 계정 칸으로(유형이 몰래 바뀌지 않는다, H4). 유형은 Alt+숫자로, 바꾸면 알림."""
    _prepare(screen)
    _open(screen, "home")
    _go(screen, "dapji", "S.client='가나상사'; S.one=true; S.chip=''")
    p = screen.page
    expect(p.locator(".detail.one #d-acct")).to_be_focused()
    key = p.evaluate("S.sel")
    t0 = p.evaluate(f"S.rows.find(r => r.key === {key!r}).type_chosen")
    p.keyboard.type("3")
    expect(p.locator(".detail.one #d-acct")).to_have_value(re.compile("3$"))
    assert p.evaluate(f"S.rows.find(r => r.key === {key!r}).type_chosen") == t0
    want = p.evaluate("S.types[2]")
    p.keyboard.press("Alt+3")
    p.wait_for_function(f"() => S.rows.find(r => r.key === {key!r}).type_chosen === {want!r}")
    if want != t0:
        expect(p.locator("#float-note")).to_contain_text(f"'{want}'")   # 떠 있는 알림(아홉 번째 써 보기 중간 — 띠가 화면을 밀었다)
    expect(p.locator(".detail .keys")).to_contain_text("Alt")
    assert not screen.errors, screen.errors


def test_empty_account_is_not_confirmed_unless_asked(screen):
    """계정이 빈 건은 '확정'으로 확정되지 않는다 — '계정 비워 두고 확정'을 따로 눌러야(H5). 업로드 전 경고에 그 건도 센다."""
    _prepare(screen)
    _open(screen, "home")
    _go(screen, "dapji", "S.client='가나상사'; S.one=true; S.chip='pick'")
    p = screen.page
    key = p.evaluate("S.sel")
    assert not p.evaluate(f"S.rows.find(r => r.key === {key!r}).chosen")
    p.keyboard.press("Enter")                                              # 빈 계정에서 Enter — 확정하지 않는다
    expect(p.locator("#d-need")).to_contain_text("계정을 먼저 골라 주세요")
    assert key not in p.evaluate("[...S.reviewed]")
    p.locator(".detail").get_by_role("button", name="계정 비워 두고 확정").click()
    assert key in p.evaluate("[...S.reviewed]")
    _saved(screen)
    p.locator("#vh").get_by_role("button", name="업로드본 만들기").click()
    expect(p.locator(".veil").last).to_contain_text("'계정 비워 두고 확정'한 건")
    p.locator(".veil").last.get_by_role("button", name="취소").click()
    assert not screen.errors, screen.errors


def test_detail_edit_shows_in_table_and_table_enter_does_not_revert(screen):
    """상세에서 고친 계정 · 유형 · 제외가 표 칸에도 보이고, 표 칸에서 Enter 해도 옛 값으로 돌아가지 않는다(검토 1)."""
    _prepare(screen)
    _review(screen, "가나상사")
    p = screen.page
    p.evaluate("S.chip = 'all'; renderDapji()")
    key = p.evaluate("(S.rows.filter(inClient).find(r => !r.chosen && !r.exclude) || {}).key")
    p.locator(f'tbody tr[data-key="{key}"] td.vend').click()
    p.locator(".detail #d-acct").fill("소모품비")
    p.locator(".detail #d-acct").press("Tab")
    cell = p.locator(f'tbody tr[data-key="{key}"] input.acct')
    expect(cell).to_have_value(re.compile("소모품비"))
    other = p.evaluate(f"S.types.find(t => t !== S.rows.find(r => r.key === {key!r}).type_chosen)")
    p.locator(".detail .seg button", has_text=other).click()
    expect(p.locator(f'tbody tr[data-key="{key}"] input.ty')).to_have_value(other)
    cell.click()
    cell.press("Enter")                                                     # 같은 값 Enter — 다음 줄로만
    _saved(screen)
    r = p.evaluate(f"S.rows.find(r => r.key === {key!r})")
    assert r["chosen"].endswith("소모품비") and r["type_chosen"] == other
    p.locator(f'tbody tr[data-key="{key}"] td.vend').click()
    p.locator(".detail #d-ex").check()                                       # 상세에서 제외 → 표의 제외 칸도
    expect(p.locator(f'tbody tr[data-key="{key}"] td.c input[type=checkbox]')).to_be_checked()
    assert not screen.errors, screen.errors


def test_bad_account_is_not_resent_and_does_not_steal_the_cursor(screen):
    """틀린 계정이 남아 있어도 다른 건의 메모를 이어 쓸 수 있다 — 다시 보내 다시 그리며 커서를 빼앗지 않는다(검토 2).
    틀린 계정 건을 업로드 제외로 바꾸면 그 오류는 풀린다(검토 3). 계정을 비우면 '비워 두고 확정' 단추가 생긴다(검토 6)."""
    _prepare(screen)
    _review(screen, "가나상사")
    p = screen.page
    k1, k2 = p.evaluate("visible().slice(0, 2).map(r => r.key)")
    p.locator(f'tbody tr[data-key="{k1}"] td.vend').click()
    p.locator(".detail #d-acct").fill("없는계정가나다")
    p.locator(".detail #d-acct").press("Tab")
    p.wait_for_function(f"() => S.stuck.has({k1!r})", timeout=8000)
    p.locator(f'tbody tr[data-key="{k2}"] td.vend').click()
    memo = p.locator(".detail #d-memo")
    memo.click()
    memo.type("첫 부분")
    p.wait_for_timeout(1600)                                                # 메모 자동 저장 + 저장이 한 번 돈다
    memo.type(" 이어서")
    expect(memo).to_be_focused()
    expect(memo).to_have_value("첫 부분 이어서")
    memo.press("Tab")
    _saved(screen)
    assert p.evaluate(f"S.rows.find(r => r.key === {k2!r}).memo") == "첫 부분 이어서"
    p.locator(f'tbody tr[data-key="{k1}"] td.c input[type=checkbox]').check()   # 틀린 계정 건을 업로드 제외로
    _saved(screen)
    assert not p.evaluate(f"S.stuck.has({k1!r}) || S.errs.has({k1!r})")
    p.locator(f'tbody tr[data-key="{k2}"] td.vend').click()
    p.locator(".detail #d-acct").fill("")
    p.locator(".detail #d-acct").press("Tab")
    expect(p.locator(".detail #d-blank")).to_be_visible()                   # 비우면 '계정 비워 두고 확정'
    p.locator(".detail #d-acct").fill("소모품비")
    p.locator(".detail #d-acct").press("Tab")
    expect(p.locator(".detail #d-blank")).to_be_hidden()
    _saved(screen)
    p.locator("#nav .brand").click()                                        # 남은 오류 없음 — 묻지 않고 나간다
    _settled(screen)
    assert p.evaluate("S.route") == "home" and p.locator(".veil").count() == 0
    assert not screen.errors, screen.errors


def test_discard_with_a_bad_cell_does_not_ask(screen):
    """틀린 칸이 남은 채 '전표 검토 삭제' — 삭제 뒤 '저장하지 못한 칸' 창이 뜨지 않는다(검토 5)."""
    _prepare(screen)
    _review(screen, "가나상사")
    p = screen.page
    k = p.evaluate("visible()[0].key")
    p.locator(f'tbody tr[data-key="{k}"] td.vend').click()
    p.locator(".detail #d-acct").fill("없는계정가나다")
    p.locator(".detail #d-acct").press("Tab")
    p.wait_for_function(f"() => S.stuck.has({k!r})", timeout=8000)
    p.locator("#vh").get_by_role("button", name="전표 검토 삭제").click()
    p.locator(".veil").last.get_by_role("button", name="전표 검토 삭제").click()
    _settled(screen)
    expect(p.locator("#banner-wrap")).to_contain_text("전표 검토를 지웠습니다")
    assert p.evaluate("S.route") == "home" and p.locator(".veil").count() == 0
    assert not screen.errors, screen.errors


def test_held_review_marks_bind_type_and_count_the_same_everywhere(screen):
    """지운 전표 검토의 묶어 둔 '확정' 표시(검토 후속) — 유형까지 묶어, 다시 처리해 유형이 추천으로 돌아오면 확정이 아니다.
    홈 보드 셈(recoLeft)도 전표 검토와 같은 셈이고, 다른 수임처를 확정해도(saveReviewed) 묶어 둔 표시는 지워지지 않는다."""
    _prepare(screen)
    _review(screen, "가나상사")
    p = screen.page
    k = p.evaluate("S.rows.find((r) => r.client === '가나상사' && r.chosen && !r.exclude).key")
    # 확정한 뒤 지움 — 그때 유형은 고친 값('일반'이 아니면 '일반', 맞으면 '카과')
    got = p.evaluate("""(k) => { const r = S.rows.find((x) => x.key === k); const orig = r.type_chosen;
      S.reviewed.add(k); saveReviewed(); const typ = orig === '일반' ? '카과' : '일반';
      r.type_chosen = typ; holdReviewed([r]); const held = store.get(REVIEWED_KEY, {})[k];
      r.type_chosen = orig; return { held, orig, typ, now: loadReviewed().has(k), left: k in (store.get(REVIEWED_KEY, {}) || {}) }; }""", k)
    assert got["held"].startswith("?") and got["held"].endswith("|" + got["typ"])
    assert got["now"] is False and got["left"] is False                   # 유형이 돌아왔다 — 확정으로 돌아오지 않고 표시도 버린다
    # 같은 값이면 확정으로 — 홈 보드 셈도 같게(서버가 보낸 묶음 모양이 화면 heldFp 와 같다)
    held = p.evaluate("(k) => { const r = S.rows.find((x) => x.key === k); S.reviewed.add(k); saveReviewed(); holdReviewed([r]); return heldFp(r); }", k)
    prog = p.evaluate("(k) => api('/api/progress?period=' + encodeURIComponent(S.rows.find((x) => x.key === k).date.slice(0, 7)))", k)
    c = next(x for x in prog["clients"] if x["client"] == "가나상사")
    hit = [e for e in c["sheet_reco"] if e[0] == k]
    assert hit and hit[0][2] == held                                       # 서버가 보낸 묶음 모양 = 화면 heldFp
    assert p.evaluate("(c) => recoLeft(c)", c) == len(c["sheet_reco"]) - 1  # 홈 셈도 확정으로(전표 검토와 같게)
    # 다른 수임처 줄만 남은 화면에서 저장해도 묶어 둔 표시는 남는다
    p.evaluate("(k) => { S.rows = S.rows.filter((r) => r.key !== k); saveReviewed(); }", k)
    assert p.evaluate("(k) => store.get(REVIEWED_KEY, {})[k]", k) == held
    assert p.evaluate("(k) => markDone(store.get(REVIEWED_KEY, {})[k], 'x|y', null)", k) is False   # 묶어 둔 표시는 지문만으로는 확정이 아니다


def test_schedule_edit_keeps_a_client_list_it_cannot_show(screen):
    """예약 고치기 — 여러 수임처(업무 비서가 넣은 것) · 이름을 바꾼 곳 목록은 고르기에 '(그대로: …)'로 두고, 때만 고쳐도 그 목록 그대로(검토 후속:
    '모든 수임처'로 넓어져 사람 없는 처리하기가 모든 곳을 돌았다)."""
    from datetime import datetime

    from kafa import schedule
    internal = screen.base / "_내부"
    run = schedule.add_run(internal, kind="prepare", when={"repeat": "monthly", "day": 16, "time": "09:00"},
                           clients=["가나상사", "없는상회"], now=datetime(2026, 12, 1, 8, 0))
    p = screen.page
    _open(screen, "home")
    panel = p.locator("aside.asst")
    panel.locator(".asst-list .asst-it", has_text="매달 16일").first.click()
    p.locator(".veil").get_by_role("button", name="고치기").click()
    who = p.locator(".veil").get_by_label("어느 수임처")
    expect(who.locator("option:checked")).to_have_text("(그대로: 가나상사, 없는상회)")
    expect(p.locator(".veil .warnbox")).to_contain_text("목록에 없는 수임처: 없는상회")   # 그날 처리할 파일이 없다(아홉 번째 써 보기 중간)
    p.locator(".veil").get_by_label("며칠").select_option("20")
    p.locator(".veil").get_by_role("button", name="고치기").click()
    expect(p.locator("#banner-wrap")).to_contain_text("예약을 고쳤습니다")
    got = next(r for r in schedule.load(internal)["runs"] if r["id"] == run["id"])
    assert got["when"]["day"] == 20 and got["clients"] == ["가나상사", "없는상회"]


def test_dialogs_escape_enter_focus_and_errors_inside(screen):
    """가운데 창 공통(사용성 점검 2차) — Enter = 기본 단추, 오류는 그 창 안에도, Tab 은 창 안에서만, 닫으면 커서 제자리,
    알림 닫기 단추, 영어 오류 이름은 빼고, '프로그램이 꺼져 있습니다'는 Esc 로 안 닫힘."""
    _prepare(screen)
    _open(screen, "clients")
    p = screen.page
    opener = p.locator("#vh").get_by_role("button", name="새 수임처")
    opener.focus()
    opener.click()
    dlg = p.locator(".veil").last
    name = dlg.get_by_label("수임처 이름")
    expect(name).to_be_focused()                                            # 열면 커서가 창 안으로
    name.fill("가나상사")                                                    # 이미 있는 이름 — 오류
    name.press("Enter")                                                      # Enter = 기본 단추(추가)
    expect(dlg.locator(".warnbox[role=alert]")).to_contain_text("수임처가 이미 있습니다")   # 오류가 창 안에만 한 번(전체 써 보기 낮음)
    expect(p.locator("#banner-wrap .banner")).to_have_count(0)
    for _ in range(12):                                                      # Tab 은 창 안에서만 돈다
        p.keyboard.press("Tab")
        assert p.evaluate("!!document.activeElement.closest('.veil')")
    p.keyboard.press("Escape")
    expect(p.locator(".veil")).to_have_count(0)
    expect(opener).to_be_focused()                                           # 닫으면 연 단추로
    p.evaluate("banner('bad', '시험 알림')")
    p.locator("#banner-wrap .banner-x").click()                              # 알림 닫기
    expect(p.locator("#banner-wrap .banner")).to_have_count(0)
    assert p.evaluate("plain('위하고 창을 열지 못했습니다(TargetClosedError)')") == "위하고 창을 열지 못했습니다"
    assert p.evaluate("plain('ValueError: invalid literal')") == "invalid literal"
    p.evaluate("programDown()")
    p.keyboard.press("Escape")
    expect(p.locator(".veil h2")).to_have_text("kafa 프로그램이 꺼져 있습니다")   # Esc 로 닫히지 않는다
    assert not screen.errors, screen.errors


def test_escape_on_duplicate_question_keeps_putting_the_rest(screen, tmp_path):
    """파일 여러 개를 넣다가 '겹칩니다' 창을 Esc 로 닫으면 그 파일만 빼고 나머지는 넣는다(H10 — 전에는 '넣는 중'에서 멈췄다)."""
    import shutil
    _open(screen, "clients")
    p = screen.page
    src = next(screen.base.joinpath("1_받은자료", "다온인쇄").glob("*.xlsx"))
    dup = tmp_path / "다시" / "11월.xlsx"
    dup.parent.mkdir()
    shutil.copy(src, dup)
    other = tmp_path / "다른" / "12월 개인카드.xlsx"
    other.parent.mkdir()
    shutil.copy(next(screen.base.joinpath("1_받은자료", "가나상사").glob("*.xlsx")), other)
    _go(screen, "client", "S.cSel = '다온인쇄'")
    sec = p.locator(".cl-veil section.card", has=p.locator("h3", has_text=re.compile(r"^받은자료")))
    sec.locator("input[type=file]").set_input_files([str(dup), str(other)])
    asked = 0
    for _ in range(2):                                                       # 두 파일 다 겹친다 — 창마다 Esc(= 넣지 않기)로 이어 간다
        ask = p.locator(".veil h2", has_text="자료와 겹칩니다")                # 두 번째는 다른 수임처(가나상사) 자료 — '다른 수임처 자료와 겹칩니다' 
        expect(ask).to_have_count(1)
        p.keyboard.press("Escape")
        asked += 1
        p.wait_for_timeout(300)
    expect(p.locator("#banner-wrap")).to_contain_text("파일 2개는 넣지 않았습니다")   # 멈추지 않고 끝까지
    expect(p.locator(".veil")).to_have_count(1)                              # 수임처 상세 창만 남는다
    assert not screen.errors, screen.errors


def test_slow_old_screen_does_not_cover_the_new_one(screen):
    """화면이 느릴 때 다른 화면으로 가면, 늦게 온 옛 화면이 지금 화면을 덮지 않는다."""
    _open(screen, "home")
    p = screen.page
    import time

    def slow(route):
        time.sleep(1.5)
        route.continue_()
    p.route("**/api/clients", slow)
    p.evaluate("go('clients')")
    p.wait_for_timeout(200)
    p.evaluate("go('settings')")
    p.wait_for_timeout(2500)
    expect(p.locator("#vh h1")).to_have_text("설정")
    assert p.evaluate("S.route") == "settings"
    assert not screen.errors, screen.errors


def test_leaving_a_slow_screen_does_not_freeze_buttons(screen):
    """'처리하기'가 전표 검토를 여는 동안 다른 화면으로 가도 단추가 먹통이 되지 않는다(S.busy 가 풀린다 — 2차 검토)."""
    _open(screen, "home")
    p = screen.page
    import time

    def slow(route):
        time.sleep(1.5)
        route.continue_()
    p.route("**/api/state", slow)
    p.evaluate("busy(null, '', async () => { await go('dapji'); })")
    p.wait_for_timeout(300)
    p.evaluate("go('home')")
    p.wait_for_function("() => !S.busy", timeout=5000)
    p.wait_for_timeout(1800)                                                # 늦게 온 전표 검토가 홈을 덮지 않는다
    expect(p.locator("#vh h1")).to_have_text("오늘 할 일")
    assert p.evaluate("S.route") == "home"
    assert not screen.errors, screen.errors


def test_enter_moves_to_the_next_field_and_submits_on_the_last(screen):
    """칸이 여럿인 창에서 Enter 는 다음 칸으로(더존 · 위하고처럼), 마지막 칸에서 기본 단추(2차 검토)."""
    _open(screen, "home")
    p = screen.page
    panel = p.locator(".asst")
    panel.get_by_role("button", name="직접 넣기").click()
    dlg = p.locator(".veil").last
    first = dlg.locator("input:visible").first
    first.focus()
    p.keyboard.press("Enter")
    expect(p.locator(".veil")).to_have_count(1)                             # 저장하지 않고
    assert p.evaluate("document.activeElement !== null && document.activeElement.closest('.veil') !== null")
    assert not p.evaluate("document.activeElement.isSameNode(document.querySelector('.veil input'))")   # 다음 칸으로 옮겼다
    assert not screen.errors, screen.errors


def test_message_stays_inside_client_detail_after_refresh_and_tab_reaches_summary(screen):
    """수임처 상세에서 한 일의 알림이 다시 그려도 창 안에 남고, 접힌 묶음(summary) 뒤로도 Tab 이 간다(2차 검토)."""
    _prepare(screen)
    _open(screen, "clients")
    _go(screen, "client", "S.cSel = '가나상사'")
    p = screen.page
    p.locator(".cl-veil .cl-tabs [data-tab=accounts]").click()
    sec = p.locator(".cl-veil [data-panel=accounts]")
    sec.get_by_role("button", name="계정 추가").click()
    dlg = p.locator(".veil").last
    dlg.get_by_label("계정 이름").fill("촬영비")
    dlg.get_by_label("계정 코드").fill("810")
    dlg.get_by_label("계정 코드").press("Enter")
    expect(p.locator(".veil")).to_have_count(1)
    p.wait_for_timeout(600)
    expect(p.locator("#float-note")).to_contain_text("추가했습니다")    # 다시 그려도 남는다 — 짧은 결과는 떠 있는 알림(열 번째 써 보기 중간: 창 안 띠가 내용을 밀었다)
    p.locator(".cl-veil .cl-tabs [data-tab=cards]").click()
    sec = p.locator(".cl-veil [data-panel=cards]")
    sec.get_by_role("button", name=re.compile("카드 (등록|관리)")).click()
    dlg = p.locator(".veil").last
    reached = set()
    for _ in range(14):
        p.keyboard.press("Tab")
        reached.add(p.evaluate("document.activeElement.tagName + ':' + (document.activeElement.textContent || '').trim().slice(0, 8)"))
    assert any(x.startswith("SUMMARY") for x in reached) and any("닫기" in x for x in reached)   # summary 뒤 단추까지
    assert not screen.errors, screen.errors


def test_round3_new_client_type_account_confirm_and_last_month(screen, monkeypatch):
    """새 수임처 — 기본값 없이 이름의 (주)로 법인(H8). 계정 추가 — 있는 코드면 한 번 더 묻기(H7). 홈 — 덜 끝난 지난 달(H6)."""
    from kafa import progress as pg
    _prepare(screen)
    _open(screen, "clients")
    p = screen.page
    p.locator("#vh").get_by_role("button", name="새 수임처").click()
    dlg = p.locator(".veil").last
    seg = dlg.locator(".seg").first
    expect(seg.locator("button[aria-pressed=true]")).to_have_count(0)       # 기본값 없음
    dlg.get_by_label("수임처 이름").fill("(주)가상물산")
    expect(seg.get_by_role("button", name="법인")).to_have_attribute("aria-pressed", "true")
    p.keyboard.press("Escape")
    _go(screen, "client", "S.cSel = '가나상사'")
    p.locator(".cl-veil .cl-tabs [data-tab=accounts]").click()
    sec = p.locator(".cl-veil [data-panel=accounts]")
    sec.get_by_role("button", name="계정 추가").click()
    dlg = p.locator(".veil").last
    dlg.get_by_label("계정 이름").fill("촬영비")
    dlg.get_by_label("계정 코드").fill("811")
    dlg.get_by_role("button", name="추가").click()
    expect(dlg.locator(".warnbox")).to_contain_text("이미")                  # 바로 덮어쓰지 않는다
    expect(p.locator(".veil")).to_have_count(2)
    p.keyboard.press("Escape")
    p.keyboard.press("Escape")
    monkeypatch.setattr(pg, "default_period", lambda today=None: "2026-12")   # 달이 넘어갔다 — 11월 전표 검토가 남아 있다
    _go(screen, "home", "S.progPeriod = ''")
    item = p.locator(".todo", has_text="덜 끝난 수임처").first
    expect(item).to_contain_text("2026년 11월분이 덜 끝난 수임처")
    item.get_by_role("button", name=re.compile("11월분 보기")).click()
    _settled(screen)
    assert p.evaluate("S.progPeriod") == "2026-11"
    assert not screen.errors, screen.errors


def test_round4_home_layout_and_prepare_flow(screen):
    """4차 — 좁은 창에서도 보드 다섯 칸이 다 보이고, 먼저 할 것은 접히며, 보드 위 수임처 찾기, 넣은 파일이 없으면 빈 전표 검토로 가지 않는다."""
    p = screen.page
    from kafa.screen import actions as a
    for i in range(6):                                                       # 7곳 넘으면 보드 위에 찾기 칸
        a.client_save(screen.ctx, f"합성상회{i}", {}, new=True)
    p.set_viewport_size({"width": 1280, "height": 720})
    _open(screen, "home")
    cols = p.evaluate("[...document.querySelectorAll('.board .bcol')].map(c => { const r = c.getBoundingClientRect(); return r.right <= innerWidth + 1 && r.width > 80; })")
    assert len(cols) == 5 and all(cols)                                      # 마감 칸까지 화면 안
    # 낮은 화면(720)에서는 '먼저 할 것'을 접은 채 연다(열 번째 써 보기 중간) — 펴고 접기는 그대로
    expect(p.locator(".todo-card.shut")).to_have_count(1)
    p.locator(".todo-card").get_by_role("button", name="펼치기").click()
    _settled(screen)
    expect(p.locator(".todo-card.shut")).to_have_count(0)
    p.locator(".todo-card").get_by_role("button", name="접기").click()
    _settled(screen)
    expect(p.locator(".todo-card.shut")).to_have_count(1)
    p.locator(".board-find").fill("가나")                                     # 보드 위 수임처 찾기
    assert p.evaluate("[...document.querySelectorAll('.bcard')].filter(c => c.style.display !== 'none').map(c => c.dataset.client)") == ["가나상사"]
    expect(p.locator(".bcol[data-col=wait] h3 .n")).to_have_text("0")      # 칸 숫자도 거른 수
    p.locator(".board-find").fill("")
    for d in (screen.base / "1_받은자료").iterdir():                          # 넣은 파일이 하나도 없으면
        for f in d.iterdir():
            f.unlink()
    p.locator("#vh").get_by_role("button", name="모두 처리하기").click()
    expect(p.locator("#banner-wrap")).to_contain_text("처리할 자료가 없습니다")
    assert p.evaluate("S.route") == "home"
    assert not screen.errors, screen.errors


def test_round4_finish_from_work_returns_to_work(screen):
    """작업 화면에서 업로드본을 만들면 작업 화면으로 돌아와 ④가 보인다(전에는 업로드본 목록으로 넘어갔다)."""
    _prepare(screen)
    _open(screen, "home")
    _go(screen, "work", "S.cSel = '가나상사'")
    p = screen.page
    p.evaluate("S.rows = []")
    keys = p.evaluate("(async () => { const st = await api('/api/state'); return st.rows.filter(r => r.client === '가나상사').map(r => ({file: r.file, row: r.row, chosen: r.chosen || '소모품비'})); })()")
    p.evaluate(f"api('/api/save', {{ changes: {keys!r} }})")
    _go(screen, "work", "S.cSel = '가나상사'")
    btn = p.locator(".steps-w").get_by_role("button", name="업로드본 만들기")
    expect(btn).to_be_enabled()
    btn.click()
    dlg = p.locator(".veil").last
    dlg.locator(".btn-pri").click()
    expect(p.locator(".veil h2")).to_contain_text("업로드본을 만들었습니다", timeout=20000)
    assert p.evaluate("S.route") == "work"
    expect(p.locator(".veil")).to_contain_text("④의 [위하고에 올렸음 표시]")
    expect(p.locator(".veil")).to_contain_text("직접 고르거나 확정")              # 결과는 셈 기준 하나로 나눠(두 번째 써 보기) · 확인 창과 같은 말(여섯 번째)
    expect(p.locator(".veil")).not_to_contain_text("고친 계정")
    p.keyboard.press("Escape")
    # ④ 올림 표시도 업로드본 목록 · 보드와 같은 확인 창을 거친다(두 번째 써 보기: 이 칸만 바로 마감했다).
    # 업로드 대기면 주 단추(아홉 번째 써 보기 낮음 — 진한 단추가 [대조표]였다)
    mark = p.locator(".steps-w li[data-step='4']").get_by_role("button", name="위하고에 올렸음 표시")
    expect(mark).to_have_class(re.compile("btn-pri"))
    expect(p.locator(".steps-w li[data-step='4']").get_by_role("button", name="대조표")).to_have_class(re.compile("btn-sec"))
    mark.click()                                                          # 바로 표시하지 않고 확인 창이 뜬다
    expect(p.locator(".veil h2")).to_contain_text("위하고에 올렸음 표시")
    p.locator(".veil").last.get_by_role("button", name="취소").click()
    assert not p.evaluate("(async () => (await api('/api/progress')).clients.find(c => c.client === '가나상사').marked)()")
    # 업로드본을 지우면 ④에 '휴지통 열기'(여섯 번째 써 보기 낮음 — 이름대로)(두 번째 써 보기: 누를 것이 없었다)
    up = p.evaluate("(async () => (await api('/api/uploads')).uploads.find(u => (u.display || u.client) === '가나상사'))()")
    p.evaluate(f"api('/api/remove-upload', {{ client: {up['client']!r}, period: {up['period']!r}, name: {up['name']!r} }})")
    _go(screen, "work", "S.cSel = '가나상사'")
    step4 = p.locator(".steps-w li[data-step='4']")
    expect(step4).to_contain_text("업로드본이 없습니다")
    expect(step4.get_by_role("button", name="휴지통 열기")).to_be_visible()
    assert not screen.errors, screen.errors


def test_round4_review_fixes(screen):
    """4차 검토 — 업로드본 만들기를 취소하면 돌아갈 곳을 잊는다 · 개인카드 단추 위에 놓은 파일은 위하고 자료로 넣지 않는다 ·
    진행표 체크 뒤 그 줄 단계도 새로 · .xls 만 있으면 그렇게 알린다."""
    _prepare(screen)
    _open(screen, "home")
    _go(screen, "work", "S.cSel = '가나상사'")
    p = screen.page
    p.evaluate("finishFrom('가나상사', null, 'work')")
    _settled(screen)
    p.locator(".veil").last.get_by_role("button", name="취소").click()
    assert p.evaluate("S.finishBack") is None                                 # 취소하면 잊는다
    _go(screen, "work", "S.cSel = '가나상사'")
    before = sorted(f.name for f in (screen.base / "1_받은자료" / "가나상사").iterdir())
    p.evaluate("""(() => { const dt = new DataTransfer(); dt.items.add(new File(['x'], '삼성카드_이용내역.xlsx'));
      const b = [...document.querySelectorAll('.steps-w button')].find(x => x.textContent.includes('개인카드'));
      b.dispatchEvent(new DragEvent('drop', { dataTransfer: dt, bubbles: true })); })()""")
    expect(p.locator("#banner-wrap")).to_contain_text("개인카드 넣기")
    assert sorted(f.name for f in (screen.base / "1_받은자료" / "가나상사").iterdir()) == before   # 넣지 않았다
    assert not screen.errors, screen.errors


def test_round5_intake_checks(screen, tmp_path):
    """5차 — 위하고 자료가 아닌 엑셀은 넣지 않고, 처리한 파일을 지울 때 전표 검토 건수를 먼저 알리며,
    다른 수임처 자료면 그렇게 말하고, 자료 넣기에서 넣은 파일 이름 · 사업자번호 찾기 · 폴더 만들기 알림."""
    import openpyxl
    _prepare(screen)
    _open(screen, "intake")
    p = screen.page
    junk = tmp_path / "메모.xlsx"                                            # 엑셀이지만 위하고 자료가 아니다
    wb = openpyxl.Workbook(); wb.active.append(["이름", "금액"]); wb.active.append(["가", 1]); wb.save(junk)
    row = p.locator("tbody tr", has_text="가나상사")
    row.locator("input[type=file][multiple]").set_input_files(str(junk))
    expect(p.locator("#banner-wrap")).to_contain_text("위하고 '신용카드' 화면에서 받은 엑셀이 아닙니다")
    assert not (screen.base / "1_받은자료" / "가나상사" / "메모.xlsx").exists()
    row.locator("input[type=file][multiple]").set_input_files(str(junk))  # 같은 파일을 다시 골라도 돈다
    expect(p.locator("#banner-wrap")).to_contain_text("넣지 못했습니다")
    row.locator("button.badge").click()                                      # 넣은 파일 이름 보기
    expect(row).to_contain_text("11월.xlsx")
    expect(row).to_contain_text("처리함")
    p.get_by_label("새 수임처 이름").fill("봄날상회")
    p.get_by_label("새 수임처 이름").press("Enter")
    expect(p.locator("#banner-wrap")).to_contain_text("봄날상회 폴더를 만들었습니다")
    _go(screen, "client", "S.cSel = '가나상사'")
    sec = p.locator(".cl-veil section.card", has=p.locator("h3", has_text=re.compile(r"^받은자료")))
    sec.locator(".filerow", has_text="11월.xlsx").get_by_role("button", name="삭제").click()
    ask = p.locator(".veil").last
    expect(ask).to_contain_text("전표 검토")                                 # 함께 빠질 건수를 먼저 알린다
    expect(ask).to_contain_text("휴지통으로(파일과 함께 되살림): 이 파일로 만든 전표 검토")   # 전표 검토도 파일과 함께 휴지통에(네 번째 써 보기 중간)
    expect(ask).not_to_contain_text("언제든 되살릴 수 있습니다")
    p.keyboard.press("Escape")
    assert (screen.base / "1_받은자료" / "가나상사" / "11월.xlsx").exists()
    assert not screen.errors, screen.errors


def test_round6_uploads_list_and_mark(screen):
    """6차 — 업로드본 목록에 건수 · 합계 · 위하고 올림, 한 곳이면 확인만 하고 표시, 관리 메뉴에서 대행사 조회 · 업로드본."""
    _prepare(screen)
    _open(screen, "dapji")
    p = screen.page
    p.get_by_role("button", name="업로드본 만들기").first.click()
    p.locator(".veil [data-make]").click()
    expect(p.locator(".veil")).to_contain_text("업로드본을 만들었습니다", timeout=20000)
    p.keyboard.press("Escape")
    _go(screen, "uploads")
    head = p.locator("thead").inner_text()
    assert "건수" in head and "합계" in head and "위하고" in head
    row = p.locator("tbody tr").first
    expect(row).to_contain_text("건")
    name = row.locator("td").nth(2).inner_text()
    assert name.split("_")[0] == row.locator("td").first.inner_text()      # 파일 이름 앞에 수임처
    row.get_by_role("button", name="올렸음 표시").click()
    ask = p.locator(".veil").last
    expect(ask).to_contain_text("전송까지 하셨나요")                          # 한 곳이면 고르기 없이 확인만
    assert ask.locator("input[type=checkbox]").count() == 0
    ask.get_by_role("button", name="올렸음 표시").click()
    expect(p.locator("#banner-wrap")).to_contain_text("'위하고에 올림'으로 표시했습니다")
    expect(p.locator("tbody tr").first.locator(".badge.b-ok")).to_have_text("올렸음")
    assert p.evaluate("S.route") == "uploads"
    p.locator('.rail-b[data-rail="m"]').click()
    p.get_by_role("menuitem", name="대행사 조회").click()
    _settled(screen)
    assert p.evaluate("S.route") == "pg"
    assert not screen.errors, screen.errors


def test_client_list_checkbox_cells_stay_table_cells(screen):
    """수임처 목록의 체크박스 칸이 카드용 '.c' 규칙에 걸려 상자로 그려지지 않는다(2026-12-16 사용자 화면)."""
    _open(screen, "clients")
    p = screen.page
    for sel in ("thead th.c", "tbody td.c"):
        got = p.evaluate(f"(() => {{ const x = getComputedStyle(document.querySelector('{sel}')); return [x.display, x.paddingTop]; }})()")
        assert got[0] == "table-cell" and got[1] != "18px", (sel, got)
    p.screenshot(path=str(screen.base / "clients.png"))
    assert not screen.errors, screen.errors


def test_payroll_month_on_home_and_work_screen(screen):
    """급여 맞추기 차이가 홈 '여러 수임처 한꺼번에'에 '급여 차이 N곳'으로, 수임처 작업 화면 곁 칸에 그달 상태로(계획 C2)."""
    from kafa.payroll import reconcile as rc
    _prepare(screen)
    p = screen.page
    _open(screen, "home")
    period = p.evaluate("(async () => (await api('/api/progress')).period)()")
    rc.save_month("가나상사", period, {"payroll": {"gross": 3000000, "pension": 135000, "net": 2865000},
                                     "notice": {"pension": 130000}})                   # 국민연금 5,000원 차이
    _go(screen, "home")                                                                 # 다시 그린다
    strip = p.locator(".batch-strip")
    expect(strip).to_contain_text("급여 차이 1곳")
    strip.get_by_role("button", name="보기").click()
    dlg = p.locator(".veil").last
    expect(dlg).to_contain_text("차이 있음 1곳")
    dlg.get_by_role("button", name="작업 화면").click()
    _settled(screen)
    card = p.locator("[data-payroll]")
    expect(card).to_contain_text("차이 있음")
    card.get_by_role("button", name="맞추기 열기").click()
    expect(p.locator(".veil").last).to_contain_text("급여 맞추기")
    p.keyboard.press("Escape")
    _go(screen, "home")
    p.locator(".batch-strip").get_by_role("button", name="보기").click()
    p.locator(".veil").last.locator("tbody tr", has_text="가나상사").locator("td").first.click()   # 줄을 누르면 그달 급여 맞추기까지
    _settled(screen)
    expect(p.locator(".veil").last).to_contain_text("급여 맞추기")
    assert p.evaluate("S.route") == "work"
    assert not screen.errors, screen.errors


def test_assistant_photo_shows_masked_text_before_sending(screen, tmp_path):
    """업무 비서 '사진' — 이 PC 에서 글자로 읽고 가린 글을 먼저 보여 주고, 보내기를 눌러야 질문과 함께 간다(사진은 보내지 않는다)."""
    from kafa.ocr import Result
    seen = {}
    screen.ctx.ocr_reader = lambda path, config_dir=None: Result(lines=["가나상사 귀하", "123-45-67890", "합계 55,000원"], engine="t", pages=1)

    def runner(system, prompt, names, ask_id):
        seen["prompt"] = prompt
        return {"result": "수임처1 앞으로 온 영수증입니다.", "is_error": False}
    screen.ctx.assistant_runner = runner
    photo = tmp_path / "영수증.jpg"
    photo.write_bytes(b"\xff\xd8fake")
    p = screen.page
    _open(screen, "home")
    panel = p.locator("aside.asst")
    panel.locator("input[type=file]").set_input_files(str(photo))
    assert "prompt" not in seen
    panel.get_by_role("button", name="글자로 읽어 질문에 붙이기").click()        # 읽기는 누를 때만(넣기만 하려는 사진이 질문에 붙지 않게)
    box = panel.get_by_label("함께 보낼 사진 글자")
    expect(box).to_be_visible()
    assert "가나상사" not in box.input_value() and "123-45-67890" not in box.input_value()
    expect(panel.locator(".asst-att")).to_contain_text("사진 글자 3줄")
    assert "prompt" not in seen                                                # 보내기 전에는 아무것도 안 간다
    panel.get_by_label("업무 비서에게 묻기").fill("이거 무슨 영수증이야?")
    panel.get_by_role("button", name="보내기").click()
    expect(panel.locator(".asst-log")).to_contain_text("가나상사 앞으로 온 영수증입니다.")
    expect(panel.locator(".asst-log")).to_contain_text("[사진 글자 3줄 함께 보냄]")
    assert "<<<" in seen["prompt"] and "가나상사" not in seen["prompt"]
    expect(panel.locator(".asst-att")).to_be_hidden()
    assert not screen.errors, screen.errors


def test_assistant_photo_text_is_kept_when_sending_fails(screen, tmp_path):
    """보내기가 실패하면 사진 글을 입력 칸 위에 되돌린다(다시 읽지 않게 — 검토)."""
    from kafa.assistant import AssistantError
    from kafa.ocr import Result
    screen.ctx.ocr_reader = lambda path, config_dir=None: Result(lines=["합계 55,000원"], engine="t", pages=1)

    def runner(system, prompt, names, ask_id):
        raise AssistantError("잠시 연결이 끊겼습니다")
    screen.ctx.assistant_runner = runner
    photo = tmp_path / "a.jpg"
    photo.write_bytes(b"\xff\xd8fake")
    p = screen.page
    _open(screen, "home")
    panel = p.locator("aside.asst")
    panel.locator("input[type=file]").set_input_files(str(photo))
    panel.get_by_role("button", name="글자로 읽어 질문에 붙이기").click()
    expect(panel.get_by_label("함께 보낼 사진 글자")).to_have_value("합계 55,000원")
    expect(panel.locator(".asst-att")).to_contain_text("처음 보는 가게 · 사람 이름은 남아 있을 수 있습니다")
    panel.get_by_label("함께 보낼 사진 글자").fill("합계 55,000원 (고침)")
    panel.get_by_role("button", name="보내기").click()
    expect(panel.locator(".asst-log")).to_contain_text("사진 글은 입력 칸 위에 그대로 두었습니다")
    expect(panel.get_by_label("함께 보낼 사진 글자")).to_have_value("합계 55,000원 (고침)")
    assert not screen.errors, screen.errors


def test_in_screen_loading_shows_while_waiting(screen, monkeypatch):
    """화면 안 로딩(사용자 2026-12-17) — 같은 화면을 다시 읽는 동안 그 자리에 '○○ 중…' 막, 느린 일은 위 한 줄에 '처리 중…'."""
    import time

    from kafa.screen import actions as a
    _prepare(screen)
    _open(screen, "home")
    p = screen.page
    real = a.progress
    monkeypatch.setattr(a, "progress", lambda ctx, period="": (time.sleep(1.5), real(ctx, period))[1])
    options = p.locator("select[aria-label='처리할 달'] option").evaluate_all("os => os.map(o => o.value)")
    p.locator("select[aria-label='처리할 달']").select_option(options[-1])
    expect(p.locator("#view .area-busy")).to_be_visible(timeout=3000)
    expect(p.locator("#view .area-busy")).to_contain_text("불러오는 중")
    expect(p.locator("#vh-pill .wait-pill")).to_contain_text("처리 중")
    expect(p.locator("#view .area-busy")).to_have_count(0, timeout=8000)
    expect(p.locator("#vh-pill .wait-pill")).to_have_count(0)
    # 공통 도우미 — 0.3초가 지나면 보이고, 끝나면 걷힌다(짧은 일은 깜박이지 않게 늦게 나타남)
    p.evaluate("() => { window.__w = withArea($('view'), '거르는 중…', () => new Promise(r => setTimeout(r, 900))); }")   # 기다리지 않고
    expect(p.locator("#view > .area-busy")).to_contain_text("거르는 중")
    p.evaluate("window.__w")
    expect(p.locator("#view > .area-busy")).to_have_count(0, timeout=3000)
    # 내려 본 화면에서도 막은 지금 보이는 부분에(검토) — 막의 위치가 스크롤 자리와 같다
    p.evaluate("() => { const v = $('view'); v.append(Object.assign(document.createElement('div'), { style: 'height:3000px' })); v.scrollTop = 900;"
               " window.__w = withArea(v, '보이는 곳', () => new Promise(r => setTimeout(r, 900))); }")
    top = p.evaluate("() => { const v = $('view'); const o = v.querySelector(':scope > .area-busy'); return [o.offsetTop, v.scrollTop]; }")
    assert top[0] == top[1], top
    p.evaluate("window.__w")
    # 모르는 주소는 홈으로(가운데 안내 카드에 멈추지 않게 — 검토)
    p.evaluate("location.hash = '#없는화면'")
    expect(p.locator("#vh h1")).to_have_text("오늘 할 일", timeout=8000)
    assert not screen.errors, screen.errors


def test_compare_screen_before_after_tables(screen, tmp_path):
    """위하고 반영 1단계 대조표 — 처리한 달의 고치기 전 표, 고친 뒤 파일을 넣으면 같으면 녹색 · 다르면 노란색(가짜 자료)."""
    import shutil

    _prepare(screen)
    src = next(screen.base.joinpath("1_받은자료", "가나상사").glob("*.xlsx"))
    wb = openpyxl.load_workbook(src)
    ws = wb.active
    head = [c.value for c in ws[1]]
    ai, si = head.index("차변계정"), head.index("전표상태")
    for row in ws.iter_rows(min_row=2):
        if row[si].value == "미추천":
            row[ai].value = "(판)소모품비"                          # 위하고에서 한 줄을 고쳤다
            row[si].value = "확정가능"
            break
    after = tmp_path / "다시받음.xlsx"
    wb.save(after)
    p = screen.page
    _open(screen, "home")
    period = p.evaluate("(async () => (await api('/api/progress')).period)()")
    p.evaluate(f"openCompare('가나상사', {period!r})")
    _settled(screen)
    expect(p.locator("#vh h1")).to_have_text("대조표 — 가나상사")
    expect(p.locator("#view")).to_contain_text("위하고 — 고치기 전")
    expect(p.locator("#view .strip")).to_contain_text("받은 자료 기준")                # 수집 기록이 없으면(2026-12-23 — 전에는 '전표 수집 기록 없음')
    p.evaluate("() => { Object.defineProperty(navigator, 'clipboard', {value: {writeText: async (t) => { window.copied = t; }}}); }")
    p.locator("#vh").get_by_role("button", name="위하고 표 읽기", exact=True).click()   # S1 — 읽기만(도우미가 없으면 단추 안내 + 콘솔 스크립트 복사)
    expect(p.locator("#banner-wrap")).to_contain_text("위하고에서 표를 읽어 주세요")
    expect(p.locator("#banner-wrap")).to_contain_text("대조표의 '고친 뒤'로")
    assert "kafa-wehago-grid" in p.evaluate("window.copied") and "가나상사" not in p.evaluate("window.copied")
    assert screen.ctx.grid_intent["가나상사"]["purpose"] == "compare"            # 즐겨찾기 단추로 읽은 파일을 이 대조표로
    with p.expect_popup() as pop:                                                # S2 — 고칠 목록(새 창, 인쇄)
        p.locator("#vh").get_by_role("button", name="바로잡을 건").click()
    fix = pop.value
    expect(fix.locator("h1").first).to_contain_text("바로잡을 건 — 가나상사")
    expect(fix.locator("body")).to_contain_text("지금 위하고: 처음 받은 자료")
    expect(fix.get_by_role("button", name="인쇄")).to_be_visible()
    fix.close()
    p.locator("#vh input[type=file]").set_input_files(str(after))
    expect(p.locator("#view")).to_contain_text("위하고 — 고친 뒤", timeout=10000)
    expect(p.locator(".cmp-t tr.cmp-ok").first).to_be_visible()
    expect(p.locator(".cmp-t tr.cmp-diff").first).to_be_visible()
    expect(p.locator(".cmp-t .cmp-tag", has_text="고침")).not_to_have_count(0)
    p.locator("#view .chip", has_text="같음(녹색)").click()
    expect(p.locator(".cmp-t tr.cmp-diff")).to_have_count(0)
    assert not screen.errors, screen.errors


def test_review_table_shows_item_name_short_with_hover(screen):
    """전표 검토 표에 품명 칸(사용자 2026-12-17) — 없으면 흐린 '—', 있으면 짧게 · 마우스를 올리면 전체."""
    _prepare(screen)
    _review(screen, "가나상사")
    p = screen.page
    expect(p.locator(".grid thead")).to_contain_text("품명")
    # 품명이 모두 비면 칸을 숨긴다(열 번째 써 보기 낮음: 줄마다 '—'뿐이었다) — 하나라도 있으면 칸이 보이고 빈 줄은 흐린 '—'
    if p.evaluate("S.rows.every((r) => !String(r['품명'] || '').trim())"):
        expect(p.locator("#view section.grid.no-item")).to_have_count(1)
    p.evaluate("S.rows[0]['품명'] = '아주 긴 합성 품명 사무용품 묶음 상자 열두 개'; renderDapji()")
    cell = p.locator(".grid tbody td.item.none").first
    expect(cell).to_be_visible()
    assert cell.get_attribute("title") == "품명 없음"
    long = p.locator(".grid tbody td.item:not(.none)").first
    expect(long).to_have_attribute("title", "품명: 아주 긴 합성 품명 사무용품 묶음 상자 열두 개")
    assert not screen.errors, screen.errors


def test_multi_month_file_dialog_defaults_to_processing_month(screen, tmp_path):
    """여러 달이 든 파일을 넣으면 달별로 — 처리할 달만 골라진 채, 신고 기간이 지난 달은 고를 수 없다(사용자 2026-12-17)."""
    from kafa import progress as pg
    from tests.test_desk import _todo, _xlsx
    now = pg.default_period()
    rows = []
    for i, m in enumerate(["2020-01", now]):
        r = _todo(vendor=f"합성가게{i}", bizno=f"444-44-4444{i}", 일자=f"{m[5:]}-0{1 + i}", 합계=13200 + i * 1100)
        r[0] = m[:4]
        rows.append(r)
    f = tmp_path / "한해치.xlsx"
    _xlsx(f, rows)
    p = screen.page
    _open(screen, "intake")
    p.evaluate(f"S.progPeriod = {now!r}")
    put = p.locator("tbody tr", has_text="가나상사").locator("input[type=file][multiple]")
    put.set_input_files(str(f))
    dlg = p.locator(".veil").last
    expect(dlg.locator("h2")).to_contain_text("달별로 나눠 넣기")
    dlg.get_by_role("button", name="취소").click()                    # 취소는 '겹침'이 아니라 취소로 알린다(검토 후속)
    expect(p.locator("#banner-wrap")).to_contain_text("취소한 파일 1개", timeout=8000)
    expect(p.locator("#banner-wrap")).not_to_contain_text("겹치")
    put.set_input_files(str(f))
    dlg = p.locator(".veil").last
    expect(dlg.locator("h2")).to_contain_text("달별로 나눠 넣기")
    old = dlg.get_by_label("2020년 1월분 넣기")
    expect(old).to_be_disabled()
    expect(dlg.locator("tbody")).to_contain_text("신고 기간 지남")
    expect(dlg.get_by_label(f"{now[:4]}년 {int(now[5:])}월분 넣기")).to_be_checked()
    dlg.get_by_role("button", name="고른 달 넣기").click()
    expect(p.locator("#banner-wrap")).to_contain_text("달별로 나눠 넣음", timeout=8000)
    assert any(x.name.startswith("한해치_") for x in screen.base.joinpath("1_받은자료", "가나상사").glob("*.xlsx"))
    assert not screen.errors, screen.errors


def test_split_already_put_multi_month_file_from_client_detail(screen, tmp_path):
    """이미 넣은 여러 달 파일 — 수임처 상세에 '여러 달' 표시와 '달별로 나누기', 고른 달로 나누면 원본은 휴지통(사용자 2026-12-17)."""
    from kafa import progress as pg
    from tests.test_desk import _todo, _xlsx
    now = pg.default_period()
    rows = []
    for i, m in enumerate(["2020-01", now, now]):
        r = _todo(vendor=f"합성나눔{i}", bizno=f"555-55-5555{i}", 일자=f"{m[5:]}-0{1 + i}", 합계=15400 + i * 1100)
        r[0] = m[:4]
        rows.append(r)
    folder = screen.base / "1_받은자료" / "가나상사"
    _xlsx(folder / "예전한해치.xlsx", rows)
    p = screen.page
    _open(screen, "clients")
    p.evaluate(f"S.progPeriod = {now!r}")
    _go(screen, "client", "S.cSel = '가나상사'")
    row = p.locator(".cl-veil .filerow", has_text="예전한해치.xlsx")
    expect(row).to_contain_text("여러 달(2)")
    row.get_by_role("button", name="달별로 나누기").click()
    dlg = p.locator(".veil", has=p.locator("h2", has_text="달별로 나누기")).last
    expect(dlg.locator("thead")).to_contain_text("전표 검토")
    expect(dlg.get_by_label("2020년 1월분 넣기")).to_be_disabled()
    dlg.get_by_role("button", name="고른 달로 나누기").click()
    expect(p.locator("#banner-wrap")).to_contain_text("달별로 나눴습니다", timeout=8000)
    names = [x.name for x in folder.glob("예전한해치*.xlsx")]
    assert names == [f"예전한해치_{now[:4]}년{now[5:]}월.xlsx"], names
    expect(p.locator(".cl-veil .filerow", has_text="예전한해치_")).to_have_count(1)
    assert not screen.errors, screen.errors


def test_assistant_file_card_puts_a_wehago_file_where_it_belongs(screen, tmp_path):
    """업무 비서 '파일' — 무엇인지 이 PC 에서 알아보고(AI 없음) 넣을 곳 카드를 보인다. 누르면 자료 넣기와 같은 길로 들어간다(2026-12-17 1단계)."""
    from kafa import progress as pg
    from tests.test_desk import _todo, _xlsx
    now = pg.default_period()
    r = _todo(vendor="합성비서가게", bizno="666-66-66661", 일자=f"{now[5:]}-03", 합계=17600)
    r[0] = now[:4]
    f = tmp_path / "가나상사_이번달.xlsx"
    _xlsx(f, [r])
    called = []
    screen.ctx.assistant_runner = lambda *x, **k: called.append(1) or {"result": "", "is_error": False}
    p = screen.page
    _open(screen, "home")
    p.evaluate(f"S.progPeriod = {now!r}")
    panel = p.locator("aside.asst")
    expect(panel.get_by_role("button", name="파일")).to_be_visible()
    panel.get_by_label("업무 비서에게 묻기").fill("쓰던 질문")                    # 홈이 다시 그려져도 남아야 한다
    panel.locator("input[type=file]").set_input_files(str(f))
    log = panel.locator(".asst-log")
    expect(log).to_contain_text("위하고 '신용카드' 다운로드본")
    expect(log).to_contain_text("AI에게 보내지 않았습니다")
    expect(panel.get_by_label("넣을 수임처")).to_have_value("가나상사")            # 파일 이름에서 찾음
    log.get_by_role("button", name="자료 넣기").click()
    expect(log).to_contain_text("가나상사에 파일 1개를 넣었습니다", timeout=8000)
    assert (screen.base / "1_받은자료" / "가나상사" / f.name).exists()
    nxt = log.locator(".prop", has_text="다음 할 일")                            # 2단계 — 진행표로 정한 다음 할 일(AI 없음)
    expect(nxt).to_contain_text(f"가나상사 · {now[:4]}년 {int(now[5:])}월분")
    expect(nxt).to_contain_text("'처리하기'를 누르면")
    expect(p.locator("aside.asst").get_by_label("업무 비서에게 묻기")).to_have_value("쓰던 질문")
    assert not called                                                           # AI 는 부르지 않았다
    import openpyxl
    unk = tmp_path / "아무표.xlsx"
    wb = openpyxl.Workbook()
    wb.active.append(["이름", "메모"])
    wb.save(unk)
    panel.locator("input[type=file]").set_input_files(str(unk))
    expect(log).to_contain_text("알아보지 못한 파일")
    nxt.get_by_role("button", name="처리하기").click()                        # 다음 할 일 단추 — 그 일을 바로 한다
    expect(p).to_have_url(re.compile(r"#(dapji|work)"), timeout=20000)
    assert not screen.errors, screen.errors


def test_assistant_next_steps_follow_the_board_and_new_files_first(screen):
    """파일 넣기 2단계 — 다음 할 일은 홈 보드와 같은 판단, 다만 처리 전 파일이 있으면 '처리하기'가 먼저(검토 후속). 달은 넣은 달 중 건수가 가장 많은 달."""
    p = screen.page
    _open(screen, "home")
    got = p.evaluate("""() => {
      const n = (c) => nextSteps({ target: "upload", client: "가나상사", period: "2026-11", c, d: { period: "2026-11" } }).map(([t, b]) => [t, b && b[0]]);
      return {
        upload_new: n({ client: "가나상사", stage: "upload", waiting: 1, sheet_rows: 0, sheet_pick: 0, problems: 0, label: "업로드본 있음" })[0],
        upload: n({ client: "가나상사", stage: "upload", waiting: 0, sheet_rows: 0, sheet_pick: 0, problems: 0, label: "업로드본 있음" })[0],
        review: n({ client: "가나상사", stage: "review", waiting: 0, sheet_rows: 3, sheet_pick: 2, problems: 0, label: "" })[0],
        ready: n({ client: "가나상사", stage: "review", waiting: 0, sheet_rows: 3, sheet_pick: 0, problems: 0, label: "" })[0],
        prep: n({ client: "가나상사", stage: "received", waiting: 1, sheet_rows: 0, sheet_pick: 0, problems: 0, label: "" })[0],
        missing: n(null)[0],
        period: [filePeriod({ "2026-10": 3, "2026-11": 5 }), filePeriod({}), filePeriod(undefined)],
      };
    }""")
    assert got["upload_new"][1] == "처리하기" and "처리 전 파일 1개" in got["upload_new"][0]
    assert got["upload"][1] == "위하고에 올렸음 표시" and got["review"][1] == "검토 계속"
    assert got["ready"][1] == "업로드본 만들기" and got["prep"][1] == "처리하기" and "찾지 못했습니다" in got["missing"][0]
    assert got["period"] == ["2026-11", "", ""]
    assert not screen.errors, screen.errors


def test_assistant_convert_unknown_table_with_ai_mapping_then_put_as_personal_card(screen, tmp_path):
    """파일 넣기 3단계 — 모르는 표: 양식 바꾸기 창에서 AI 에게 칸 대응을 묻고(가린 요약만) 이 PC 에서 바꿔 개인카드로 넣는다."""
    import json
    from tests.test_file_ai import _odd
    seen = []

    def runner(system, prompt, names, ask_id):
        seen.append(prompt)
        return {"result": json.dumps({"target": "statement", "columns": [{"to": "날짜", "from": "C1"}, {"to": "가맹점", "from": "C2"},
                                                                         {"to": "금액", "from": "C3"}],
                                      "negate": {"from": "C4", "equals": ["취소"]}, "confidence": 0.8, "note": "합성 표"}), "is_error": False}
    screen.ctx.assistant_runner = runner
    f = _odd(tmp_path / "거래내역_정리본.xlsx")
    p = screen.page
    _open(screen, "home")
    panel = p.locator("aside.asst")
    panel.locator("input[type=file]").set_input_files(str(f))
    log = panel.locator(".asst-log")
    expect(log).to_contain_text("알아보지 못한 파일")
    log.get_by_role("button", name="양식 바꾸기").click()
    dlg = p.locator(".veil", has=p.locator("h2", has_text="양식 바꾸기")).last
    expect(dlg).to_contain_text("칸 5개 · 4줄")
    dlg.locator("summary", has_text="AI에게 칸 대응 묻기").click()
    preview = dlg.get_by_label("AI에게 보낼 표 요약")
    assert "가나상사" not in preview.input_value() and "김합성" not in preview.input_value()
    assert not seen                                                              # 누르기 전에는 아무것도 안 간다
    dlg.get_by_role("button", name="AI에게 칸 대응 묻기").click()
    expect(dlg.locator("p[role=status]")).to_contain_text("확신 80%")
    assert seen and "가나상사" not in seen[0] and "12,000" not in seen[0]
    expect(dlg.get_by_label("금액(꼭)")).to_have_value("2")
    dlg.get_by_role("button", name="바꾸기", exact=True).click()
    expect(dlg).to_contain_text("3건 · 합계 3,500원 · 취소 2건")
    expect(dlg).to_contain_text("못 바꾼 줄 1줄")
    dlg.get_by_label("개인카드로 넣을 수임처").select_option("가나상사")
    dlg.get_by_role("button", name="개인카드로 넣기").click()
    p.locator(".veil", has=p.locator("h2", has_text="대표자 개인카드 넣기")).get_by_role("button", name="넣기", exact=True).click()
    expect(p.locator("#banner-wrap")).to_contain_text("대표자 개인카드 3건을 넣었습니다", timeout=8000)
    assert list((screen.base / "1_받은자료" / "가나상사").glob("개인카드_*"))
    assert not screen.errors, screen.errors


def test_assistant_asks_ai_what_an_unknown_table_is_with_the_masked_summary_first(screen, tmp_path):
    from tests.test_file_ai import _odd
    seen = []
    screen.ctx.assistant_runner = lambda system, prompt, names, ask_id: seen.append(prompt) or {"result": "카드 이용내역으로 보입니다.", "is_error": False}
    f = _odd(tmp_path / "모르는표.xlsx")
    p = screen.page
    _open(screen, "home")
    panel = p.locator("aside.asst")
    panel.locator("input[type=file]").set_input_files(str(f))
    panel.locator(".asst-log").get_by_role("button", name="AI에게 무엇인지 묻기").click()
    box = panel.get_by_label("함께 보낼 파일 요약")
    expect(box).to_be_visible()
    expect(panel.locator(".asst-att")).to_contain_text("파일 요약")
    assert "가나상사" not in box.input_value() and not seen
    panel.get_by_role("button", name="보내기").click()
    expect(panel.locator(".asst-log")).to_contain_text("카드 이용내역으로 보입니다.")
    expect(panel.locator(".asst-log")).to_contain_text("파일 요약")
    assert "함께 보낸 파일 요약" in seen[0] and "가나상사" not in seen[0]
    assert not screen.errors, screen.errors


def test_automation_window_off_by_default(screen, monkeypatch):
    """자동화 창은 쓰지 않는다(2026-12-18 · 12-19 사용자) — 켜는 법 · 꺼 두었다는 안내 없이 평소 Edge 에서 받아 넣기 + kafa 도우미 안내."""
    monkeypatch.delenv("KAFA_AUTOMATION", raising=False)         # conftest 가 켜 둔 것을 지우면 기본(끔)
    _prepare(screen)
    _open(screen, "home")
    p = screen.page
    expect(p.locator("#view")).to_contain_text("kafa 도우미를 Edge에 한 번 설치해 주세요")   # 먼저 할 것 › 설정
    p.locator('.rail-b[data-rail="w"]').click()
    expect(p.locator(".rail-pop")).to_contain_text("평소 Edge로 위하고를 엽니다")   # 알림과 같은 말(열한 번째 써 보기 낮음)
    p.locator(".rail-pop").get_by_role("button", name="위하고 열기").click()
    expect(p.locator("#float-note")).to_contain_text("평소 Edge로 위하고를 열었습니다.")   # 떠 있는 한 줄(여덟 번째 써 보기 낮음)
    expect(p.locator("#banner-wrap")).not_to_contain_text("평소 Edge로 위하고")
    assert screen.ctx.wehago is None                                          # 자동화 창은 만들지도 않음
    _go(screen, "work", "S.ov = null; S.cSel = '가나상사'")                    # 바로 #work 로 연 것처럼(S.ov 없음)
    expect(p.get_by_role("button", name="위하고에서 자동 받기")).to_have_count(0)
    expect(p.locator("#view").get_by_role("button", name="위하고 표 읽기")).to_be_visible()
    _go(screen, "intake")
    expect(p.locator("#view")).to_contain_text("위하고에서 받기")
    expect(p.locator("#view")).to_contain_text("기초정보")
    _go(screen, "pg")
    expect(p.locator("#view")).to_contain_text("대행사 조회는 평소 Edge에서 직접 찾습니다")
    assert "끝까지 조회합니다" not in p.locator("#view").inner_text()            # 프로그램이 조회한다는 옛 설명 없음
    p.get_by_role("button", name="한 건 조회").click()
    expect(p.locator("#view").get_by_role("button", name="조회 화면 열기 ↗")).to_have_count(1)   # 넣을 값 밑 하나만(열한 번째 써 보기 낮음: 위 줄에도 있어 둘이었다)
    p.get_by_role("button", name="파일로 한꺼번에").click()
    expect(p.locator("#vh")).to_contain_text("건마다 '조회 화면 열기 ↗'로")        # 제목 줄에 한 번만(여섯 번째 써 보기 낮음: 아래 띠가 같은 말을 되풀이했다)
    expect(p.locator("#vh").get_by_role("button", name="조회 시작")).to_have_count(0)
    p.evaluate("S.pgTab = 'sheet'")
    _go(screen, "settings")
    expect(p.locator("section.card", has=p.locator("h3", has_text="자동화 창"))).to_have_count(0)   # 켜는 칸 없음
    expect(p.locator("#view")).to_contain_text("① kafa 도우미(Edge 확장) — 권장")
    for where in ("home", "intake", "pg", "settings"):
        _go(screen, where)
        text = p.locator("body").inner_text()
        assert "켤 수 있습니다" not in text and "'자동화 창'" not in text and "자동화 창을 꺼" not in text, where

def test_intake_takes_a_grid_read_file(screen, tmp_path):
    """자료 넣기 수임처 줄에 위하고 표 읽기 파일(json) — 넣은 파일로 세지 않고 결제 카드로 둔다는 안내(2026-12-19 사용자)."""
    import json
    f = tmp_path / "kafa_위하고표_t.json"
    f.write_text(json.dumps({"kind": "kafa-wehago-grid", "version": 1, "company_bizno": "",
                             "rows": [{"date": "20261103", "vendor": "합성가게", "total": 1100, "card_code": "0000000101"}]}, ensure_ascii=False),
                 encoding="utf-8")
    p = screen.page
    _open(screen, "intake")
    expect(p.locator("#vh").get_by_role("button", name="위하고 표 읽기", exact=True)).to_be_visible()
    p.locator("tbody tr", has_text="가나상사").locator("input[type=file][multiple]").set_input_files(str(f))
    expect(p.locator("#banner-wrap")).to_contain_text("위하고 표 읽기 1개 — 결제 카드 코드를 넣었습니다", timeout=8000)
    expect(p.locator("#banner-wrap")).to_contain_text("결제 카드 1장")
    expect(p.locator("#banner-wrap")).not_to_contain_text("넣지 않았습니다")
    expect(p.locator("#banner-wrap")).not_to_contain_text("거래 달 안내")
    assert not screen.errors, screen.errors


def test_auto_imported_grid_read_shows_a_banner(screen, tmp_path):
    """내려받기 폴더의 위하고 표 읽기 파일을 kafa 가 저절로 넣으면 화면에 알림(몇 초마다 소식을 묻는다)."""
    import json
    import time

    from kafa.screen import grid_inbox as gi
    _open(screen, "home")
    p = screen.page
    p.wait_for_timeout(500)                                                  # 처음 소식 묻기(앞 소식 건너뛰기)
    dl = tmp_path / "Downloads"
    dl.mkdir()
    screen.ctx.downloads = dl
    biz = next((c.get("bizno") for c in __import__("kafa.screen.actions", fromlist=["x"]).clients_overview(screen.ctx) if c.get("bizno")), "")
    (dl / "kafa_위하고표_t.json").write_text(json.dumps({"kind": "kafa-wehago-grid", "version": 1, "company_bizno": biz or "9999999999",
                                                        "purpose": "intake", "rows": [{"date": "20261103", "vendor": "합성", "total": 1100}]}),
                                             encoding="utf-8")
    gi.scan_once(screen.ctx, now=time.time() + 5)
    expect(p.locator("#banner-wrap")).to_contain_text("위하고 표 읽기 —", timeout=10000)
    assert not screen.errors, screen.errors


def test_read_grid_without_helper_shows_the_button_way(screen):
    """도우미가 없으면 '위하고 표 읽기'는 즐겨찾기 단추 안내 — 설정에 단추 · 도우미 설치 칸(2026-12-19 사용자: 붙여 넣지 않게)."""
    p = screen.page
    _open(screen, "intake")
    p.locator("#vh").get_by_role("button", name="위하고 표 읽기", exact=True).click()
    expect(p.locator("#banner-wrap")).to_contain_text("위하고에서 표를 읽어 주세요")
    expect(p.locator("#banner-wrap")).to_contain_text("즐겨찾기 막대의 'kafa 표 읽기'")
    _open(screen, "settings")
    card = p.locator("section.card", has_text="위하고 표 읽기")
    expect(card.locator("a", has_text="kafa 표 읽기")).to_have_attribute("href", re.compile(r"^javascript:"))
    expect(card).to_contain_text("① kafa 도우미(Edge 확장) — 권장")
    expect(card).to_contain_text("② 즐겨찾기 단추 'kafa 표 읽기' — 도우미를 쓸 수 없을 때")
    expect(card).to_contain_text("압축을 푼 항목 로드")
    card.get_by_role("button", name="단추 만들기(Edge에서 열기)").click()
    expect(p.locator("#float-note")).to_contain_text("'단추 만들기' 화면을 열었습니다")   # 떠 있는 알림은 늘 아래 가운데 한 곳(열 번째 써 보기 중간 — 예전 오른쪽 아래)
    assert not screen.errors, screen.errors


def test_update_button_tells_a_pause_from_a_failure(screen):
    """개발 브랜치 · 고친 파일로 일부러 쉬는 것은 '업데이트 쉼', 확인을 못 한 것만 '확인 못 함'(2026-12-19 사용자)."""
    from kafa import update as up
    fake, _ = _fake_updates(screen)
    p = screen.page
    screen.ctx.updater.check = lambda root=None, **kw: up.UpdateInfo(state="skip", reason="개발 브랜치(HEAD)라 업데이트하지 않습니다")
    screen.ctx.update_latest = screen.ctx.updater.check()
    _open(screen, "home")
    p.locator('.rail-b[data-rail="u"]').click()
    expect(p.locator(".upd button")).to_have_text("업데이트 확인")                  # 쉬는 까닭은 작은 창에 한 줄로(2026-12-23)
    # 열한 번째 써 보기 낮음 — 끈 적이 없는데 '꺼 두었습니다'라 했다. 까닭은 한 줄 풍선으로, 단추 풍선은 버전 날짜 · 누르면 할 일만
    expect(p.locator(".rail-pop .upd-why")).to_contain_text("이 PC는 새 버전을 저절로 받지 않습니다 — 아드님께 알려 주세요.")
    assert "개발 브랜치" in p.locator(".rail-pop .upd-why").get_attribute("title")
    assert "누르면 새 버전이 있는지 다시 봅니다" in p.locator(".upd button").get_attribute("title")
    screen.ctx.updater.check = lambda root=None, **kw: up.UpdateInfo(state="skip", reason="인터넷이 느려 업데이트를 확인하지 못했습니다", offline=True)
    p.locator(".upd button").click()
    expect(p.locator(".upd button")).to_have_text("확인 못 함 — 업데이트 확인")
    assert fake.applied == 0


def test_unknown_grid_table_is_picked_from_the_banner_and_intake(screen, tmp_path):
    """어느 수임처인지 모르는 위하고 표 — 알림의 '수임처 골라 넣기' · 자료 넣기의 기다리는 표 칸에서 수임처를 골라 넣는다(2026-12-19 사용자)."""
    import json
    import time

    from kafa.screen import grid_inbox as gi
    p = screen.page
    dl = tmp_path / "Downloads"
    dl.mkdir()
    screen.ctx.downloads = dl
    _open(screen, "intake")
    p.wait_for_timeout(500)
    f = dl / "kafa_위하고표_20261101-20261130_1.json"
    f.write_text(json.dumps({"kind": "kafa-wehago-grid", "version": 1, "company_bizno": "", "purpose": "button",
                             "rows": [{"date": "20261103", "vendor": "합성", "total": 1100, "card_code": "0000000101"}]}), encoding="utf-8")
    gi.scan_once(screen.ctx, now=time.time() + 5)
    btn = p.locator("#banner-wrap").get_by_role("button", name="수임처 골라 넣기")
    expect(btn).to_be_visible(timeout=10000)
    expect(p.locator("#view")).to_contain_text("어느 수임처인지 모르는 위하고 표 1개")
    btn.click()
    dlg = p.locator(".veil")
    expect(dlg).to_contain_text("어느 수임처의 위하고 표인가요?")
    dlg.locator("tbody tr", has_text="가나상사").click()
    expect(p.locator("#banner-wrap")).to_contain_text("가나상사에 위하고 표를 넣었습니다", timeout=8000)
    assert not f.exists()
    expect(p.locator("#view")).not_to_contain_text("어느 수임처인지 모르는 위하고 표")
    assert "null" not in p.locator("#view").inner_text()                     # 기다리는 표가 없을 때 빈 칸(검토 — 'null' 글자)
    assert not screen.errors, screen.errors


def test_payroll_journal_paste_fills_the_journal_box(screen):
    """급여 맞추기 › 일반전표(급여 전표) — 위하고 콘솔 결과를 붙여 넣으면 칸이 채워지고, 저장하면 급여자료와 맞춰 본다(급여 2단계, 합성 값)."""
    import json as _json
    _prepare(screen)
    _open(screen, "clients")
    _go(screen, "client", "S.cSel = '가나상사'")
    p = screen.page
    p.locator(".cl-veil .cl-tabs [data-tab=recon]").click()
    p.locator(".cl-veil [data-panel=recon]").get_by_role("button", name="맞추기 열기").click()
    dlg = p.locator(".veil").last
    _pick_month(dlg, "귀속월", "2026-11")                                     # 해 · 달 두 칸(다섯 번째 써 보기 낮음)
    p.wait_for_function("() => document.querySelector('.recon-f').dataset.month === '2026-11' && !window.__reconLoading")
    dlg.get_by_label("급여자료(그달 합계) 지급총액", exact=True).fill("5500000")
    result = {"kafa": "payroll-journal", "v": 1, "months": ["2026-11"], "days": ["30"], "vouchers": 1, "rows": 9, "unbalanced": 0,
              "lines": [{"side": "debit", "code": "50400", "name": "급여", "memo": "직원급여 미지급", "sum": 5500000, "n": 2},
                        {"side": "credit", "code": "25400", "name": "예수금", "memo": "갑근세예수", "sum": 200000, "n": 1},
                        {"side": "credit", "code": "26200", "name": "미지급비용", "memo": "급여○", "sum": 4960000, "n": 2},
                        {"side": "debit", "code": "13100", "name": "선급금", "memo": "○", "sum": 1000, "n": 1}]}
    box = dlg.get_by_label("일반전표 결과 붙여 넣기")
    box.fill(_json.dumps(result, ensure_ascii=False))
    box.press("Enter")
    expect(dlg.get_by_label("일반전표(급여 전표) 차변 급여 합", exact=True)).to_have_value("5,500,000")
    expect(dlg.get_by_label("일반전표(급여 전표) 갑근세 예수", exact=True)).to_have_value("200,000")
    expect(dlg).to_contain_text("선급금")                                         # 나누지 않은 줄은 알린다
    dlg.get_by_role("button", name="저장하고 맞춰 보기").click()
    expect(dlg.locator(".recon-t tr[data-key=j_gross]").first).to_contain_text("✓ 맞음")
    assert not screen.errors, screen.errors


def test_payroll_employer_vouchers_from_recon_dialog(screen):
    """급여 맞추기 › 4대보험 회사분 월말 전표 만들기 — 고지(전체) · 일반전표 예수금을 넣고 만들면 보험마다 전표가 보이고 파일이 생긴다(합성 값)."""
    _prepare(screen)
    _open(screen, "clients")
    p = screen.page
    p.evaluate("""async () => {
      for (const [code, acc] of [['1', '802'], ['2', '603']])
        await fetch('/api/payroll-person-save', {method: 'POST', headers: {'Content-Type': 'application/json', 'X-Kafa': '1'},
          body: JSON.stringify({client: '가나상사', code, name: '', account: acc})});
    }""")
    _go(screen, "client", "S.cSel = '가나상사'")
    p.locator(".cl-veil .cl-tabs [data-tab=recon]").click()
    p.locator(".cl-veil [data-panel=recon]").get_by_role("button", name="맞추기 열기").click()
    dlg = p.locator(".veil").last
    _pick_month(dlg, "귀속월", "2026-11")                                     # 해 · 달 두 칸(다섯 번째 써 보기 낮음)
    p.wait_for_function("() => document.querySelector('.recon-f').dataset.month === '2026-11' && !window.__reconLoading")
    bill = "4대보험 고지(전체 — 회사분 포함)"
    for label, v in [("국민연금", "1200000"), ("건강보험", "1000000"), ("장기요양보험", "130000"), ("고용보험", "250000"), ("산재보험", "90000")]:
        dlg.get_by_label(f"{bill} {label}", exact=True).fill(v)
    for label, v in [("국민연금 예수", "600000"), ("의료(건강)보험 예수", "500000"), ("장기요양보험 예수", "65000"), ("고용보험 예수", "110000")]:
        dlg.get_by_label(f"일반전표(급여 전표) {label}", exact=True).fill(v)
    dlg.locator("details.recon-employer summary").click()
    dlg.get_by_role("button", name="회사분 전표 만들기").click()
    p.get_by_role("button", name="저장하고 만들기").click()                 # 넣은 숫자를 먼저 저장
    out = dlg.locator(".emp-out")
    expect(out).to_contain_text("4대보험회사분_2026-11.xlsx")
    expect(out.locator("tr.emp-first")).to_have_count(4)                    # 보험마다 전표 하나
    expect(out).to_contain_text("621")
    _pick_month(dlg, "귀속월", "2026-12")                                   # 달을 바꾸면 회사분 전표 달도 따라간다
    p.wait_for_function("() => document.querySelector('.recon-f').dataset.month === '2026-12' && !window.__reconLoading")
    for what in ("회사분 전표 시작 달", "회사분 전표 끝 달"):
        expect(dlg.get_by_label(f"{what} 해")).to_have_value("2026")
        expect(dlg.get_by_label(f"{what} 달")).to_have_value("12")
    assert not screen.errors, screen.errors


def test_progress_month_can_be_marked_done_in_wehago(screen):
    """진행표의 달 칸 — 그 달 보드 보기 또는 '위하고에서 끝냄 표시' · 풀기, 보기 설명에 회색 '위하고에서 처리'(두 번째 써 보기)."""
    _prepare(screen)
    _open(screen, "home")
    p = screen.page
    d = p.evaluate("api('/api/progress')")
    hit = next(((c["client"], m["period"]) for c in d["clients"] for m in (c["vat"] or {}).get("months", [])
                if m["state"] in ("none", "skip")), None)
    assert hit, "가짜 자료에 자료 없는 달이 있어야 한다"
    who, per = hit
    p.get_by_role("button", name="수임처별로 보기").first.click()
    table = p.locator(".veil .prog-t")
    expect(p.locator(".veil").first).to_contain_text("위하고에서 처리(kafa 쓰기 전 달")
    row = table.locator("tr", has=p.locator("button.link", has_text=who))
    row.locator(f"button.mo[title^='{int(per[:4])}년 {int(per[5:])}월분']").click()
    dlg = p.locator(".veil").last
    expect(dlg).to_contain_text("끝냈으면 '끝'으로 표시")   # 쓰기 전 달은 '덜 끝난 수에서 빠집니다' 대신 '진행표에 ✓로 남습니다'(열한 번째 써 보기 중간)
    dlg.get_by_role("button", name="위하고에서 끝냄 표시").click()
    expect(p.locator(".veil .prog-t").locator("xpath=ancestor::*[contains(@class,'box')]")).to_contain_text("위하고에서 처리)'으로 표시했습니다")   # 진행표 창 안에만(다섯 번째 써 보기 중간)
    got = p.evaluate(f"(async () => (await api('/api/progress?period={per}')).clients.find(c => c.client === {who!r}).marked)()")
    assert got
    p.evaluate(f"api('/api/progress-mark', {{ client: {who!r}, period: {per!r}, on: false }})")   # 되돌려 둔다
    assert not screen.errors, screen.errors


def test_search_without_match_says_so_and_account_list_closes(screen):
    """찾기에 맞는 건이 없으면 '남은 건이 없습니다'가 아니라 찾기 말 그대로, 상세도 비운다. 칸이 다시 그려지면 계정 목록 상자는 닫힌다(세 번째 써 보기 중간)."""
    _prepare(screen)
    _review(screen, "가나상사")
    p = screen.page
    p.evaluate("() => { S.one = false; S.chip = 'all'; renderDapji(); }")
    p.locator(".grid tbody tr td.vend").first.click()
    acct = p.locator(".detail #d-acct")
    acct.click()
    acct.fill("소모")
    expect(p.locator("#acpop")).to_be_visible()
    p.evaluate("() => { const i = $('d-acct'); if (i) { i.focus(); i.value = '소모'; acOpen(i, S.client); } renderDapji(); }")
    expect(p.locator("#acpop")).to_be_hidden()                               # 빠진 칸의 목록이 왼쪽 위에 남지 않는다
    p.evaluate("() => { S.find = '없는거래처'; renderDapji(); }")
    grid = p.locator(".grid")
    expect(grid).to_contain_text("'없는거래처'에 맞는 건이 없습니다")
    assert p.evaluate("S.sel") is None
    grid.get_by_role("button", name="찾기 지우기").click()
    expect(p.locator(".grid tbody tr").first).to_be_visible()
    assert not screen.errors, screen.errors


def test_guessed_company_type_opens_unpressed(screen):
    """이름으로 짐작한 회사구분은 기본 정보 창에서 눌리지 않은 채 'kafa 짐작'으로 — 사람이 누른 것만 저장(세 번째 써 보기 중간)."""
    p = screen.page
    _open(screen, "home")
    p.evaluate("api('/api/client-add', { client: '가상상회', fields: {} })")
    p.evaluate("basicInfoDialog({ name: '가상상회', client_type: 'individual' }, () => {})")
    dlg = p.locator(".veil").last
    expect(dlg).to_contain_text("프로그램 짐작: 개인")
    expect(dlg.locator(".seg button[aria-pressed='true']")).to_have_count(0)
    assert not screen.errors, screen.errors



def test_walk5_picked_row_stays_in_the_chip_list_and_trash_name_is_asked(screen):
    """다섯 번째 써 보기 중간 — '계정 없음' 칩에서 고른 건은 다른 건으로 옮겨도 흐리게 남아 ↑로 돌아간다.
    휴지통에 같은 이름의 수임처가 있으면 새로 만들기 전에 묻는다."""
    _prepare(screen)
    _review(screen, "가나상사")
    p = screen.page
    p.evaluate("() => { S.one = true; S.chip = 'pick'; renderDapji(); }")
    _settled(screen)
    key = p.evaluate("() => { const v = visible(); select(v[0].key); return v[0].key; }")
    p.evaluate("() => { const r = S.rows.find((x) => x.key === S.sel); setField(r, 'chosen', '(판)소모품비'); }")
    p.evaluate("() => { const v = visible(); select(v[1].key); renderDapji(); }")
    _settled(screen)
    assert p.evaluate(f"visible().some((r) => r.key === {key!r})")
    expect(p.locator(f".queue .q[data-key='{key}']")).to_contain_text("고름 · 확정 전")
    p.keyboard.press("ArrowUp")
    assert p.evaluate("S.sel") == key
    # 휴지통에 같은 이름 — 새로 만들기 전에 묻는다
    from kafa.screen import actions as a
    from kafa.screen.server import Ctx
    a.client_save(Ctx(base=screen.base), "가상삭제상사", {}, new=True)
    a.remove_client(Ctx(base=screen.base), "가상삭제상사")
    _open(screen, "clients")
    p.evaluate("newClientDialog()")
    p.locator(".veil input[type=text]").first.fill("가상삭제상사")
    p.locator(".veil").last.get_by_role("button", name="추가").click()
    expect(p.locator(".veil").last).to_contain_text("휴지통에 같은 이름이 있습니다")
    p.locator(".veil").last.get_by_role("button", name="취소").click()
    assert "가상삭제상사" not in {c["name"] for c in a.clients_overview(Ctx(base=screen.base))}
    assert not screen.errors, screen.errors


def test_walk5_review_fixes_month_pick_font_fold_and_manage_flag(screen):
    """다섯 번째 써 보기 검토 — 해만 바꾸면 달이 넘어가지 않는다 · '아주 크게'는 펼쳐 있던 비서 칸만 접고 풀면 전 값으로 ·
    관리 메뉴 표시는 이동이 취소돼도 남지 않는다."""
    p = screen.page
    _open(screen, "home")
    got = p.evaluate("""() => {
      const box = yearMonthPick('시험', '2026-11'); document.body.append(box);
      let n = 0; box.addEventListener('change', () => { n += 1; });
      const [y, m] = box.querySelectorAll('select');
      y.value = '2025'; y.dispatchEvent(new Event('change'));
      const afterYear = [n, box.value, m.value];
      m.value = '11'; m.dispatchEvent(new Event('change'));
      const out = { afterYear, afterMonth: [n, box.value] }; box.remove(); return out; }""")
    assert got["afterYear"] == [0, "2026-11", ""] and got["afterMonth"] == [1, "2025-11"]
    shut = p.evaluate("""() => {
      localStorage.removeItem('kafa-asst-shut'); localStorage.removeItem('kafa-asst-autoshut');
      setFontLevel(0); const open0 = !asstShut();
      setFontLevel(2); const folded = asstShut();
      setFontLevel(0); return [open0, folded, localStorage.getItem('kafa-asst-shut'), localStorage.getItem('kafa-asst-autoshut')]; }""")
    if shut[0]:
        assert shut[1] is True and shut[2] is None and shut[3] is None   # 저장하지 않았던 값은 저장하지 않은 채로
    p.evaluate("S.viaManageNext = true; S.route = 'dapji'; S.sheet = null")
    p.evaluate("go('home')")
    _settled(screen)
    assert p.evaluate("S.viaManageNext") is False
    assert not screen.errors, screen.errors


def test_walk6_same_vendor_apply_moves_only_the_account(screen):
    """'같은 거래처 모두 적용'은 계정만 — 다른 건의 유형(세액 없는 건의 '일반')은 그대로(여섯 번째 써 보기 높음)."""
    _prepare(screen)
    _review(screen, "가나상사")
    got = screen.page.evaluate("""async () => {
      const rows = S.rows.filter((x) => x.client === '가나상사' && inMonth(x) && !x.exclude).slice(0, 2);
      rows[1].vendor = rows[0].vendor; rows[1].type_chosen = '일반'; rows[0].type_chosen = '카과';
      S.sel = rows[0].key; renderDapji();
      await confirmRow(rows[0], { chosen: rows[0].chosen || '소모품비', type: '카과', memo: rows[0].memo || '', exclude: false, all: true, blank: false });
      return { chosen: [rows[0].chosen, rows[1].chosen], type: rows[1].type_chosen, done: S.reviewed.has(rows[1].key) };
    }""")
    assert got["chosen"][0] == got["chosen"][1] and got["type"] == "일반" and got["done"]
    expect(screen.page.locator("#banner-wrap")).to_contain_text("유형은 건마다 그대로")


def test_walk6_reviewed_marks_survive_a_fresh_browser(screen):
    """'확정' 표시는 이 PC 파일에 — 브라우저 저장소를 비우고 다시 열어도 남고, 옛 저장소 값은 한 번 옮긴다(여섯 번째 써 보기 중간)."""
    _prepare(screen)
    _review(screen, "가나상사")
    p = screen.page
    key = p.evaluate("() => { const r = S.rows.find((x) => x.client === '가나상사' && x.chosen && !x.exclude) || S.rows[0]; S.reviewed.add(r.key); saveReviewed(); return r.key; }")
    p.wait_for_function("(k) => api('/api/reviewed').then((d) => k in d.marks)", arg=key)
    p.evaluate("localStorage.clear(); localStorage.setItem('kafa-reviewed-rows', JSON.stringify({'옛/옛.xlsx#1': '2026-11-01|100'}))")
    p.reload()                                                    # 브라우저를 새로 켠 것처럼
    _settled(screen)
    _review(screen, "가나상사")
    assert p.evaluate("(k) => S.reviewed.has(k)", key)
    marks = p.evaluate("api('/api/reviewed').then((d) => d.marks)")
    assert key in marks and marks.get("옛/옛.xlsx#1") == "2026-11-01|100"
    assert p.evaluate("localStorage.getItem('kafa-reviewed-rows')") is None


def test_walk7_table_keys_only_reach_the_row_with_the_cursor(screen):
    """표로 보기 — 다른 줄 체크 상자에서 친 숫자 · Enter 는 오른쪽에 열린 확정 건의 유형을 바꾸거나 다시 확정하지 않는다.
    확정한 건의 유형을 바꾸고 다시 확정하면 먼저 묻는다(일곱 번째 써 보기 높음)."""
    _prepare(screen)
    _open(screen, "home")
    _go(screen, "dapji", "S.client='가나상사'; S.one=false; S.chip='all'")
    p = screen.page
    keys = p.evaluate("visible().map((r) => r.key)")
    k0, k1, k2 = keys[1], keys[0], keys[2]
    p.locator(f'tr[data-key="{k0}"] td.vend').click()
    p.locator("#d-acct").fill("830")
    p.keyboard.press("Enter")                                       # 소모품비 — 유형을 고를 수 있는 계정(접대비는 '일반'만 — 일곱 번째 써 보기 중간), 확정
    p.wait_for_function("(k) => S.reviewed.has(k)", arg=k0)
    p.locator(f'tr[data-key="{k0}"] td.vend').click()
    t0 = p.evaluate("(k) => S.rows.find((r) => r.key === k).type_chosen", k0)
    p.locator(f'tr[data-key="{k1}"] input.pick').click()
    p.locator(f'tr[data-key="{k2}"] input.pick').click()
    expect(p.locator(f'tr[data-key="{k2}"] input.pick')).to_be_focused()   # 커서는 누른 체크 상자에 남는다
    p.keyboard.type("811")
    p.keyboard.press("Enter")
    p.wait_for_timeout(300)
    assert p.evaluate("(k) => S.rows.find((r) => r.key === k).type_chosen", k0) == t0
    assert p.evaluate("S.sel") == k0
    expect(p.locator(".veil")).to_have_count(0)
    # 오른쪽 상세에서 유형을 바꾸고 다시 확정 — 묻는다, '유형 되돌리기'면 그 전 유형 · 확정 그대로
    other = p.evaluate("(t) => S.types.find((x) => x !== t)", t0)
    p.locator(f'.detail .seg button[data-t="{other}"]').click()
    p.locator("#d-ok").click()
    ask = p.locator(".veil").last
    expect(ask.locator("h2")).to_have_text("확정한 건의 유형이 바뀝니다")
    expect(ask).to_contain_text(f"{t0} → {other}")
    ask.get_by_role("button", name="유형 되돌리기").click()
    p.wait_for_function("([k, t]) => S.rows.find((r) => r.key === k).type_chosen === t", arg=[k0, t0])
    assert p.evaluate("(k) => S.reviewed.has(k)", k0)
    # 바꾸고 다시 확정을 고르면 바뀐 유형으로
    p.locator(f'.detail .seg button[data-t="{other}"]').click()
    p.locator("#d-ok").click()
    p.locator(".veil").last.get_by_role("button", name=re.compile("다시 확정")).click()
    p.wait_for_function("([k, t]) => S.rows.find((r) => r.key === k).type_chosen === t && S.typeAtConfirm.get(k) === t", arg=[k0, other])
    assert not screen.errors, screen.errors


def test_walk7_table_row_click_keeps_keys_on_that_row(screen):
    """표로 보기 — 줄의 칸을 누르면(커서가 바탕으로 가도) Enter · Alt+숫자가 그 건에 듣는다. 줄 고르기 체크 상자에서는 여전히
    듣지 않는다(검토 뒤 고침 7)."""
    _prepare(screen)
    _open(screen, "home")
    _go(screen, "dapji", "S.client='가나상사'; S.one=false; S.chip='all'")
    p = screen.page
    keys = p.evaluate("visible().filter((r) => !r.exclude).map((r) => r.key)")
    k0, k1 = keys[0], keys[1]
    p.locator(f'tr[data-key="{k0}"] td.vend').click()
    p.wait_for_function("(k) => S.sel === k", arg=k0)
    assert p.evaluate("document.activeElement === document.body || !document.activeElement.closest('tr[data-key], .detail')")
    want = p.evaluate("(k) => { const r = S.rows.find((x) => x.key === k); return S.types.find((t) => t !== r.type_chosen); }", k0)
    idx = p.evaluate("(t) => S.types.indexOf(t) + 1", want)
    p.keyboard.press(f"Alt+{idx}")
    p.wait_for_function("([k, t]) => S.rows.find((r) => r.key === k).type_chosen === t", arg=[k0, want])
    if not p.evaluate("(k) => !!S.rows.find((r) => r.key === k).chosen", k0):
        p.evaluate("(k) => { const r = S.rows.find((x) => x.key === k); setField(r, 'chosen', '(판)소모품비'); renderDapji(); }", k0)
        p.locator(f'tr[data-key="{k0}"] td.vend').click()
    p.keyboard.press("Enter")
    p.wait_for_function("(k) => S.reviewed.has(k)", arg=k0)
    # 다른 줄 체크 상자에 커서가 있으면 숫자 · Enter 는 듣지 않는다
    sel = p.evaluate("S.sel")
    before = p.evaluate("(k) => S.rows.find((r) => r.key === k).type_chosen", sel)
    p.locator(f'tr[data-key="{k1}"] input.pick').click()
    expect(p.locator(f'tr[data-key="{k1}"] input.pick')).to_be_focused()
    p.keyboard.press("Alt+1")
    p.keyboard.press("Enter")
    p.wait_for_timeout(300)
    assert p.evaluate("(k) => S.rows.find((r) => r.key === k).type_chosen", sel) == before
    expect(p.locator(".veil")).to_have_count(0)
    assert not screen.errors, screen.errors


def test_walk7_one_by_one_enter_on_detail_checkbox_confirms(screen):
    """한 건씩 보기 — '업로드 제외' 체크 상자를 누른 뒤 Enter 는 예전처럼 확정(다음 건)으로(검토 뒤 고침 8)."""
    _prepare(screen)
    _open(screen, "home")
    _go(screen, "dapji", "S.client='가나상사'; S.one=true; S.chip='all'")
    p = screen.page
    k = p.evaluate("S.sel")
    assert k
    p.locator("#d-ex").click()
    expect(p.locator("#d-ex")).to_be_focused()
    p.keyboard.press("Enter")
    p.wait_for_function("(k) => S.reviewed.has(k) && S.rows.find((r) => r.key === k).exclude", arg=k)
    assert p.evaluate("S.sel") != k
    assert p.evaluate("keyAtSel(document.querySelector('#d-ex') || document.body)") is True
    assert not screen.errors, screen.errors


def test_walk7_bulk_confirm_remembers_the_type(screen):
    """일괄 확정한 건도 확정한 때의 유형을 적어 둔다 — 유형을 바꿔 다시 확정하면 묻는다(검토 뒤 고침 9)."""
    _prepare(screen)
    _open(screen, "home")
    _go(screen, "dapji", "S.client='가나상사'; S.one=false; S.chip='all'")
    p = screen.page
    keys = p.evaluate("""() => { S.typeAtConfirm = new Map(); const reco = S.rows.filter((r) => r.client === '가나상사' && rowState(r) === 'reco');
      bulkConfirm(reco); return reco.map((r) => r.key); }""")
    assert keys
    p.locator(".veil").last.locator(".btn-pri").click()
    p.wait_for_function("(ks) => ks.every((k) => S.reviewed.has(k) && S.typeAtConfirm.has(k))", arg=keys)
    assert not screen.errors, screen.errors


def test_walk7_upload_marks_stay_per_file(screen):
    """이미 '올렸음'으로 표시한 업로드본은 새 업로드본이 생겨도 그대로 — 목록 배지는 '중 1개 남음 — 새 파일만',
    올렸음 표시 창은 이미 올린 파일을 그대로 둔다고 말한다(일곱 번째 써 보기 높음)."""
    import time
    from kafa import progress as pg
    from kafa.desk import finish
    _prepare(screen)
    finish(screen.base)
    from kafa.screen.actions import _paths
    paths = _paths(screen.ctx)
    up = paths.uploads / "가나상사"
    first = sorted(up.rglob("*.xls"))[0]
    period = first.parent.name
    old = time.time() - 300
    os.utime(first, (old, old))
    pg.set_mark(paths.internal, period, "가나상사", True)
    pg.mark_files(paths.internal, paths.uploads, "가나상사", period, True)
    newer = first.with_name(first.stem + "_추가.xls")
    shutil.copy(first, newer)                                                 # 새 업로드본(지금 시각)
    pg.set_mark(paths.internal, period, "가나상사", False)                     # 새 자료로 달 표시가 풀린 것처럼
    _open(screen, "uploads")
    p = screen.page
    n = len(list(first.parent.glob("*.xls")))
    row_old = p.locator("tbody tr", has_text=first.name).first
    row_new = p.locator("tbody tr", has_text=newer.name)
    expect(row_old.locator(".badge.b-ok")).to_have_text("올렸음")
    expect(row_new.get_by_role("button", name="올렸음 표시")).to_be_visible()
    expect(row_new).to_contain_text(f"{n}개 중 {n - (n - 1)}개 남음 — 이 파일을 올리세요")
    expect(row_old).to_contain_text("위하고에 올림 — 다시 올리지 마세요")              # 올린 줄에는 '남음 — 새 파일만'을 붙이지 않는다(여덟 번째 써 보기 중간)
    row_new.get_by_role("button", name="올렸음 표시").click()
    ask = p.locator(".veil").last
    expect(ask).to_contain_text(f"이미 올린 {n - 1}개는 그대로")
    ask.get_by_role("button", name="올렸음 표시").click()
    _settled(screen)
    expect(p.locator("tbody tr", has_text=newer.name).locator(".badge.b-ok")).to_have_text("올렸음")
    p.locator("#banner-wrap").get_by_role("button", name="올림 표시 풀기").click()   # 푸는 것은 방금 표시한 새 파일만(이름은 [올림 표시 풀기] 하나 — 열한 번째 써 보기 중간)
    p.wait_for_timeout(400)
    _settled(screen)
    expect(p.locator("tbody tr", has_text=newer.name).get_by_role("button", name="올렸음 표시")).to_be_visible()
    expect(p.locator("tbody tr", has_text=first.name).first.locator(".badge.b-ok")).to_have_text("올렸음")
    # 업로드본 만들기 확인 창에 넣는 줄 — 이미 올린 파일은 다시 올리지 말라고
    said = p.evaluate("(per) => alreadyUp(['가나상사'], [per]).then((x) => x.el ? x.el.textContent : '')", period)
    assert f"이미 올린 업로드본 {n - 1}개는 다시 올리지 마세요" in said
    assert not screen.errors, screen.errors


# ── 일곱 번째 써 보기 중간 ──

def test_walk7_mid_home_calendar_reachable_when_first_card_folds(screen):
    """1280x720 · 아주 크게 — '먼저 할 것'이 접히고 업무 비서도 접혀도 달력 · 직접 넣기가 제목 줄에 남는다."""
    _prepare(screen)
    p = screen.page
    p.set_viewport_size({"width": 1280, "height": 720})
    _open(screen, "home")
    p.evaluate("localStorage.removeItem('kafa-first-shut'); setFontLevel(2); viewHome()")
    _settled(screen)
    card = p.locator(".todo-card")
    expect(card).to_have_class(re.compile("shut"))
    cal = card.locator("h3 button[data-cal]")
    expect(cal).to_be_visible()
    cal.click()
    expect(p.locator(".veil.cal-veil h2")).to_contain_text("신고 기한")
    p.evaluate("setFontLevel(0)")
    assert not screen.errors, screen.errors


def test_walk7_mid_compare_header_count_matches_cells_at_1280(screen):
    """1280 대조표 — 보이는 머리 칸 수와 보이는 줄 칸 수가 같다(품명을 숨기면 머리줄도 함께)."""
    _prepare(screen)
    p = screen.page
    p.set_viewport_size({"width": 1280, "height": 720})
    _open(screen, "home")
    period = p.evaluate("(async () => (await api('/api/progress')).period)()")
    p.evaluate(f"openCompare('가나상사', {period!r})")
    _settled(screen)
    expect(p.locator(".cmp-t").first).to_be_visible()
    got = p.evaluate("""() => [...document.querySelectorAll('.cmp-t')].map((t) => {
      const vis = (x) => getComputedStyle(x).display !== 'none';
      const th = [...t.querySelectorAll('thead th')].filter(vis).length;
      const tr = [...t.querySelectorAll('tbody tr')].find((r) => r.children.length > 1);
      return [th, tr ? [...tr.children].filter(vis).length : th]; })""")
    assert got and all(h == c for h, c in got), got
    assert not screen.errors, screen.errors


def test_walk7_mid_nondeductible_account_keeps_type_general(screen):
    """접대비 건에 카과를 고르면 업로드본처럼 '일반'으로 두고 까닭을 말한다. 업로드본 확인 창은 유형이 바뀌어 나가는 건을 센다."""
    _prepare(screen)
    _open(screen, "home")
    _go(screen, "dapji", "S.client='가나상사'; S.one=true; S.chip='all'")
    p = screen.page
    name = p.evaluate("S.accounts.map((a) => a.name || a).find((n) => String(n).includes('접대비') && String(n).startsWith('(판)'))")
    k = p.evaluate("S.sel")
    p.evaluate(f"(() => {{ const r = S.rows.find((x) => x.key === {k!r}); setField(r, 'chosen', {name!r}); renderDapji(); }})()")
    p.locator('.detail .seg button[data-t="카과"]').click()
    p.wait_for_function("(k) => S.rows.find((r) => r.key === k).type_chosen === '일반'", arg=k)
    expect(p.locator('.detail .seg button[data-t="일반"]')).to_have_attribute("aria-pressed", "true")
    expect(p.locator("#banner-wrap")).to_contain_text("업로드본에는 유형 '일반'")
    # 예전에 저장된 '접대비 · 카과' 건 — 업로드본 확인 창이 센다
    p.evaluate(f"(() => {{ const r = S.rows.find((x) => x.key === {k!r}); r.type_chosen = '카과'; }})()")
    p.evaluate("setTimeout(() => doFinish(null, '가나상사'), 0)")
    expect(p.locator(".veil [data-typeflip]")).to_contain_text("유형이 바뀌어 나가는 건 1건")
    p.locator(".veil").last.get_by_role("button", name="취소").click()
    assert not screen.errors, screen.errors


def test_walk7_mid_excluded_row_is_called_excluded_and_skipped(screen):
    """업로드에서 뺀 건 — 목록에는 '업로드 제외', 묻기 칸은 뺀 까닭, '확정 → 다음 건'은 뺀 건을 건너뛴다."""
    _prepare(screen)
    _open(screen, "home")
    _go(screen, "dapji", "S.client='가나상사'; S.one=true; S.chip='pick'")
    p = screen.page
    vis = p.evaluate("visible().map((r) => [r.key, r.vendor])")
    i = next(n for n, (_, v) in enumerate(vis) if v.startswith("네이버"))
    assert 0 < i < len(vis) - 1, vis
    nk, prev = vis[i][0], vis[i - 1][0]
    p.evaluate(f"S.sel = {nk!r}; renderDapji()")
    p.locator("#d-ex").click()
    p.wait_for_function("(k) => S.rows.find((r) => r.key === k).exclude", arg=nk)
    expect(p.locator(f'.queue .q[data-key="{nk}"] .fl')).to_have_text("올리지 않음")
    expect(p.locator("#d-askin")).to_contain_text("업로드에서 뺀 건이라")
    p.evaluate(f"S.sel = {prev!r}; renderDapji()")
    p.locator("#d-acct").fill("830")
    p.keyboard.press("Enter")
    p.wait_for_function("(k) => S.reviewed.has(k)", arg=prev)
    assert p.evaluate("S.sel") not in (nk, prev)
    assert not screen.errors, screen.errors


def test_walk7_mid_table_unknown_account_cell_turns_red(screen):
    """표로 보기 — 계정표에 없는 이름을 치고 Tab: 그 계정 칸 테두리가 빨갛고, 오른쪽 배지는 '계정 없음 · 저장 안 됨'."""
    _prepare(screen)
    _open(screen, "home")
    _go(screen, "dapji", "S.client='다온인쇄'; S.one=false; S.chip='all'")
    p = screen.page
    k = p.evaluate("visible().find((r) => !r.exclude).key")
    cell = p.locator(f'tr[data-key="{k}"] input.acct')
    cell.click()
    cell.fill("커피값")
    p.keyboard.press("Tab")
    p.wait_for_function("(k) => S.errs.has(k)", arg=k, timeout=8000)
    expect(cell).to_have_class(re.compile(r"\berr\b"))
    expect(p.locator("#d-tag")).to_contain_text("계정 없음 · 저장 안 됨")
    assert not screen.errors, screen.errors


@pytest.mark.parametrize("level", [0, 2])
def test_walk7_mid_focused_account_stays_above_the_confirm_bar(screen, level):
    """1280x720(보통 · 아주 크게) — 커서를 둔 계정 칸은 늦게 채워지는 대행사 칸에 밀려도 [확정] 줄 위에 보인다."""
    _prepare(screen)
    p = screen.page
    p.set_viewport_size({"width": 1280, "height": 720})
    _open(screen, "home")
    p.evaluate(f"setFontLevel({level})")
    _go(screen, "dapji", "S.client='다온인쇄'; S.one=true; S.chip='all'")
    for k in p.evaluate("visible().map((r) => r.key)"):
        p.evaluate(f"S.sel = {k!r}; renderDapji(); const a = $('d-acct'); a && a.focus({{preventScroll: true}})")
        p.wait_for_timeout(700)
        top, bottom, bar = p.evaluate("""() => { const a = $('d-acct'), b = document.querySelector('.detail .d-acts');
          const i = a.getBoundingClientRect(); return [i.top, i.bottom, b.getBoundingClientRect().top]; }""")
        assert bottom <= bar + 1 and top >= 0, (k, top, bottom, bar)
    p.evaluate("setFontLevel(0)")
    assert not screen.errors, screen.errors


def test_walk7_mid_upload_blank_badge_shows_the_rows(screen):
    """업로드본 목록의 '계정 빈 건' 배지 — 누르면 날짜 · 거래처 · 금액과 위하고에서 채우라는 실제 길."""
    _prepare(screen)
    from kafa.screen.server import run_finish
    res = run_finish(screen.ctx, client="다온인쇄")
    assert res["ok"], res
    _open(screen, "uploads")
    p = screen.page
    badge = p.locator("button.badge", has_text=re.compile(r"계정 빈 \d+건")).first   # 홈 · 확인 창과 같은 '계정 빈 N건'(열한 번째 써 보기 낮음)
    expect(badge).to_be_visible()
    badge.click()
    v = p.locator(".veil").last
    expect(v).to_contain_text("위하고 신용카드 화면에서")
    expect(v.locator(".dl-row").first).to_contain_text("원")
    v.get_by_role("button", name="닫기").click()
    assert not screen.errors, screen.errors


def test_walk7_mid_prepare_banner_counts_like_the_board(screen):
    """모두 처리하기 알림의 수임처별 줄 — 보드 카드와 같은 'N건 남음(계정 없음 a · 추천 검토 b)'(같은 함수)."""
    _open(screen, "home")
    p = screen.page
    p.get_by_role("button", name="처리하기").first.click()
    expect(p.locator("#banner-wrap")).to_contain_text("처리했습니다", timeout=20000)
    text = p.evaluate("document.querySelector('#banner-wrap').textContent")
    for c in ("가나상사", "다온인쇄"):                                             # 수임처마다 한 줄(열한 번째 써 보기 낮음)
        word = p.evaluate(f"leftWord(S.prog.clients.find((x) => x.client === {c!r}))")
        assert "건 남음(" in word
        assert f"{c} — 새 파일 1개 처리 · 11월분 {word}" in text, (c, word, text)
    assert not screen.errors, screen.errors


def test_walk7_mid_merge_with_different_types_asks_first(screen):
    """사람이 정한 개인 · 법인이 다른 두 곳 — '같은 사업자가 맞나요?'를 따로 묻고, 끝난 알림은 채운 칸 · 되돌리는 길을 말한다."""
    from kafa import client_info as ci
    from kafa.screen import actions as a
    a.client_save(screen.ctx, "가상푸른", {"client_type": "individual"}, new=True)
    a.client_save(screen.ctx, "가상한빛", {"client_type": "corporate"}, new=True)
    ci.save("가상한빛", {"bizno": "220-81-62517"})
    _open(screen, "clients")
    p = screen.page
    p.evaluate("setTimeout(() => mergeClientsDialog('가상한빛', '가상푸른'), 0)")   # 창을 기다리는 약속 — 시험이 묶이지 않게
    ask = p.locator(".veil").last
    expect(ask.locator("h2")).to_have_text("같은 사업자가 맞나요?")
    expect(ask).to_contain_text("법인")
    ask.get_by_role("button", name="같은 사업자 — 계속").click()
    sure = p.locator(".veil").last
    expect(sure.locator("h2")).to_have_text("수임처 합치기 — 가상한빛을 가상푸른으로")
    expect(sure).to_contain_text("휴지통")
    sure.get_by_role("button", name="합치기").click()
    expect(p.locator("#banner-wrap")).to_contain_text("합쳤습니다")
    text = p.evaluate("document.querySelector('#banner-wrap').textContent")
    assert "사업자등록번호" in text and "휴지통" in text, text
    assert not screen.errors, screen.errors


# ── 아홉 번째 써 보기 높음(화면) ──

def test_walk9_progress_check_asks_first_and_keeps_the_row(screen):
    """진행표 '위하고 올림' 체크 — 보드와 같은 확인 창을 거치고, 창을 연 동안 줄 순서는 그대로, 그 줄에 '방금 표시함 · 풀기'."""
    from kafa.desk import finish
    _prepare(screen)
    finish(screen.base)                                                       # 업로드본까지
    _open(screen, "home")
    p = screen.page
    p.locator("#vh select.pick-sel").select_option("2026-11")
    _settled(screen)
    p.get_by_role("button", name="수임처별로 보기").first.click()
    table = p.locator(".veil .prog-t")
    expect(table.locator("tbody tr")).to_have_count(2)
    names = lambda: table.locator("tbody tr td:first-child").all_inner_texts()   # noqa: E731
    before = names()
    who = before[0]
    marked = lambda: p.evaluate(f"(async () => (await api('/api/progress?period=2026-11')).clients.find(c => c.client === {who!r}).marked)()")   # noqa: E731
    box = table.get_by_label(f"{who} 위하고에 올림")
    box.click()
    ask = p.locator(".veil").last
    expect(ask).to_contain_text(f"{who} 2026년 11월분을 위하고")
    expect(ask).to_contain_text("전송까지 하셨나요")
    expect(box).not_to_be_checked()                                          # 묻는 동안은 비워 둔다
    ask.get_by_role("button", name="취소").click()
    expect(box).not_to_be_checked()
    assert not marked()
    box.click()
    p.locator(".veil").last.get_by_role("button", name="올렸음 표시").click()
    row = table.locator("tr", has=p.locator("button.link", has_text=who))
    expect(row.locator(".just-mark")).to_contain_text("방금 표시함")
    assert marked()
    assert names() == before                                                 # 맨 아래로 가지 않는다
    row.locator(".just-mark").get_by_role("button", name="올림 표시 풀기").click()
    expect(row.locator(".just-mark")).to_have_count(0)
    assert not marked() and names() == before
    box = table.get_by_label(f"{who} 위하고에 올림")
    box.click()
    p.locator(".veil").last.get_by_role("button", name="올렸음 표시").click()
    expect(row.locator(".just-mark")).to_be_visible()
    table.get_by_label(f"{who} 위하고에 올림").click()                        # 풀기도 묻는다
    expect(p.locator(".veil").last.locator("h2")).to_have_text("'위하고에 올림' 표시 풀기")
    p.locator(".veil").last.get_by_role("button", name="취소").click()
    assert marked()
    assert not screen.errors, screen.errors


def test_walk9_merge_of_different_places_asks_first(screen):
    """이름도 사업자번호도 다른 두 곳 — '정말 같은 사업자입니까?'를 먼저, 창마다 커서는 [취소], 되돌릴 수 없는 것을 굵게 앞에, 같은 달 파일이 겹친다고."""
    _open(screen, "clients")
    p = screen.page
    p.evaluate("setTimeout(() => mergePickDialog('가나상사', '다온인쇄', '고른 2곳 합치기'), 0)")
    ask = p.locator(".veil").last
    expect(ask.locator("h2")).to_have_text("같은 사업자인지 확인해 주세요")         # 두 곳 모두 사업자번호가 비었다 — '달라서'가 아니다(열한 번째 써 보기 중간)
    expect(ask).to_contain_text("사업자번호는 두 곳 모두 비어 있습니다")
    expect(ask).to_contain_text("정말 같은 사업자입니까?")
    expect(ask.get_by_role("button", name="취소")).to_be_focused()
    ask.get_by_role("button", name="같은 사업자 — 계속").click()
    pick = p.locator(".veil").last
    expect(pick).to_contain_text("어느 이름을 남길까요?")
    expect(pick.get_by_role("button", name="취소")).to_be_focused()
    pick.locator(".btn-pri").click()
    sure = p.locator(".veil").last
    expect(sure.locator("h2")).to_contain_text("수임처 합치기 — ")
    expect(sure).not_to_contain_text("정말 같은 사업자입니까?")                  # 이미 답했다 — 두 번 묻지 않는다
    bold = sure.locator("p").first
    expect(bold).to_have_text("되살리면 돌아오는 것: 이름 · 기본 정보 · 처리 기준 · 업로드본 · 처리 이력 · 보관함 원본")   # 돌아오는 것 · 안 돌아오는 것을 두 줄로(열한 번째 써 보기 중간)
    expect(sure.locator("p").nth(1)).to_contain_text("돌아오지 않는 것: 받은자료 · 카드")
    assert p.evaluate("getComputedStyle(document.querySelectorAll('.veil')[document.querySelectorAll('.veil').length - 1].querySelector('.box p')).fontWeight") == "700"
    expect(sure).to_contain_text("11월분 파일이 2개가 됩니다")
    expect(sure.get_by_role("button", name="취소")).to_be_focused()
    sure.get_by_role("button", name="취소").click()
    assert {c["name"] for c in p.evaluate("api('/api/clients')")["clients"]} >= {"가나상사", "다온인쇄"}
    assert not screen.errors, screen.errors


def test_walk9_work_step1_says_not_yet_for_a_future_month(screen):
    """작업 화면 ① — 앞으로 올 달은 '아직 차례가 아닙니다'와 이번 차례 화면으로 가는 단추, 지난 신고 기간만 '이미 신고한 기간'."""
    _open(screen, "home")
    p = screen.page
    _go(screen, "work", "S.cSel = '가나상사'; S.progPeriod = '2026-12'")
    step1 = p.locator('.steps-w li[data-step="1"]')
    expect(step1).to_contain_text("12월분은 아직 차례가 아닙니다")
    expect(step1).to_contain_text("1월에 처리합니다")
    expect(step1).not_to_contain_text("이미 신고한")
    assert step1.locator(".sw").inner_text() in ("아직 차례 아님", "넣은 자료 있음")
    step1.get_by_role("button", name="11월분 화면으로").click()
    _settled(screen)
    expect(p.locator('.steps-w li[data-step="1"] .dropzone')).to_be_visible()
    _go(screen, "work", "S.cSel = '가나상사'; S.progPeriod = '2026-03'")       # 개인 1기(1~6월) — 기한이 지난 신고 기간
    step1 = p.locator('.steps-w li[data-step="1"]')
    expect(step1).to_contain_text("3월분은 이미 신고한 기간의 달입니다")
    expect(step1).not_to_contain_text("아직 차례")
    assert not screen.errors, screen.errors


# ── 아홉 번째 써 보기 중간(기능 · 숫자, 화면) ──

def test_walk9_mid_board_counts_unchecked_in_total(screen):
    """보드 머리 · 막대 · 칸 숫자 — 확인 안 함도 전체 수에 넣고 따로 밝힌다('1 / 1곳 끝'에 막대가 꽉 찼는데 칸에 카드가 남았다)."""
    from kafa.screen import actions as a
    a.progress_mark(screen.ctx, "가나상사", "2026-10", True)                 # 10월: 가나상사는 끝, 다온인쇄는 kafa 를 쓰기 전 달(확인 안 함)
    _open(screen, "home")
    p = screen.page
    p.locator("#vh select.pick-sel").select_option("2026-10")
    _settled(screen)
    expect(p.locator("#view")).to_contain_text("2곳 중 1곳 끝 · 1곳은 kafa 쓰기 전")   # 열 번째 써 보기 중간: '그중'이 헷갈렸다
    width = p.evaluate("(() => { const i = document.querySelector('.mk-bar i'); return i ? i.style.width : ''; })()")
    assert width == "50%", width
    col = p.locator(".bcol", has=p.locator(".bcard[data-client='다온인쇄']"))
    expect(col.locator("h3 .n")).to_have_text("1")                           # 칸 안 카드 수 그대로
    assert not screen.errors, screen.errors


def test_walk9_mid_other_month_file_keeps_card_and_groups_in_step1(screen):
    """업로드본까지 만든 11월분에 12월 거래 파일 — 카드는 '업로드 대기' · [위하고에 올렸어요] 그대로 배지만, 작업 화면 ①은 '다른 달'로 묶는다."""
    import openpyxl
    from kafa.desk import finish
    _prepare(screen)
    finish(screen.base)
    path = screen.base / "1_받은자료" / "가나상사" / "12월.xlsx"
    wb = openpyxl.Workbook()
    wb.active.append(MAKE_DEMO.__globals__["COLUMNS"])
    wb.active.append(MAKE_DEMO.__globals__["_row"]("새벽정육점", "111-11-11111", "도소매", "식육", "12-03", 22000))
    wb.save(path)
    _open(screen, "home")
    p = screen.page
    p.locator("#vh select.pick-sel").select_option("2026-11")
    _settled(screen)
    card = p.locator(".bcol[data-col=ready] .bcard[data-client='가나상사']")
    expect(card).to_contain_text("12월분 새 파일 1개 — 처리 전")
    expect(card.get_by_role("button", name="위하고에 올렸음 표시")).to_be_visible()
    _go(screen, "work", "S.cSel = '가나상사'; S.progPeriod = '2026-11'")
    step1 = p.locator('.steps-w li[data-step="1"]')
    other = step1.locator(".other-month")
    expect(other).to_contain_text("다른 달 파일 1개")
    expect(other.locator(".filerow")).to_contain_text("12월.xlsx")
    assert not screen.errors, screen.errors


def test_walk9_mid_client_chart_shows_differences_first(screen):
    """계정 몇 개짜리 수임처 표를 가져오면 — '기본과 다른 것만'이 켜진 채로, 볼 줄(이름이 다름)이 맨 위에."""
    from kafa import client_accounts
    client_accounts.save("가나상사", {"source": "가상계정표.xlsx", "kind": "simple",
                                     "accounts": {811: "복리후생비", 830: "사무용품비", 826: "도서인쇄비"}})
    _open(screen, "home")
    _go(screen, "client", "S.cSel = '가나상사'")
    p = screen.page
    p.locator(".cl-veil .cl-tabs [data-tab=accounts]").click()
    sec = p.locator(".cl-veil [data-panel=accounts]")
    box = sec.locator(".acc-legend").get_by_label("기본과 다른 것만")
    expect(box).to_be_checked()
    rows = sec.locator("table.wgrid tbody tr")
    expect(rows.filter(has_text="사무용품비")).to_have_count(1)
    assert rows.count() < 20                                                  # '수임처 표에 없음' 줄은 빠진다
    expect(rows.filter(has_text="기본 계정표에만 있음")).to_have_count(0)   # 칩 이름(열한 번째 써 보기 낮음: '수임처 표에 없음')
    box.uncheck()
    expect(rows.first).not_to_contain_text("기본 계정표에만 있음")                   # 다 보여도 볼 줄이 맨 위
    assert not screen.errors, screen.errors


def test_walk9_mid_merge_window_says_pending_review_first(screen):
    """전표 검토 건이 남은 쪽은 합치기 첫 창에서 바로 알리고 그쪽을 없애는 단추는 막는다(합치기를 누른 뒤에야 막혔다)."""
    _prepare(screen)
    _open(screen, "clients")
    p = screen.page
    p.evaluate("setTimeout(() => mergePickDialog('가나상사', '다온인쇄', '고른 2곳 합치기'), 0)")
    p.locator(".veil").last.get_by_role("button", name="같은 사업자 — 계속").click()
    pick = p.locator(".veil").last
    expect(pick.locator(".warnbox")).to_have_count(2)
    expect(pick).to_contain_text("'다온인쇄'를 남기면 '가나상사'의 전표 검토")
    expect(pick).to_contain_text("남아 있어 합칠 수 없습니다")
    for name in ("가나상사", "다온인쇄"):
        expect(pick.get_by_role("button", name=f"'{name}' 남기기")).to_be_disabled()
    pick.get_by_role("button", name="가나상사 업로드본 만들기").click()
    _settled(screen)
    assert p.evaluate("S.route") == "work" and p.evaluate("S.cSel") == "가나상사"
    assert not screen.errors, screen.errors


def test_walk9_mid_rebuttal_merge_mark_schedule_words(screen):
    """반박 검토 뒤 — 합치기 첫 창은 없어질 쪽만 알리고 다른 [남기기]는 눌린다 · 한 파일 올렸음 창의 경고 단추는 '이 파일만' 그대로 ·
    해지한 수임처는 '목록에 없는 수임처'가 아니다."""
    _open(screen, "clients")
    p = screen.page
    p.evaluate("""window._realApi = api; window.api = async (path, body, opts) => {
        if (String(path).startsWith('/api/client-merge-preview')) return { sizes: {}, pending: { '가나상사': { rows: 3, done: 1 } } };
        if (String(path).startsWith('/api/uploads')) return { uploads: [], gaps: [{ client: '가나상사', period: '2026-11', rows: 2, total: 1000 }] };
        return window._realApi(path, body, opts); }; null""")
    p.evaluate("setTimeout(() => mergePickDialog('가나상사', '다온인쇄', '고른 2곳 합치기'), 0)")
    pick = p.locator(".veil").last
    expect(pick.locator(".warnbox")).to_have_count(1)
    expect(pick.locator(".warnbox")).to_contain_text("'다온인쇄'를 남기면 '가나상사'의 전표 검토 3건(확정 1)이 남아 있어 합칠 수 없습니다")
    expect(pick.get_by_role("button", name="'다온인쇄' 남기기")).to_be_disabled()
    expect(pick.get_by_role("button", name="'가나상사' 남기기")).to_be_enabled()
    pick.get_by_role("button", name="취소").click()
    p.evaluate("markAsk('2026-11', { client: '가나상사', file: '가나상사_11월_upload.xls', uploads: 2, uploads_done: 0 }, () => {})")
    one = p.locator(".veil").last
    expect(one.get_by_role("button", name="그래도 이 파일만 표시")).to_be_visible()
    one.get_by_role("button", name="취소").click()
    p.evaluate("window.api = window._realApi; null")
    p.evaluate("""S.prog = { clients: [{ client: '가나상사', engaged: '해지' }, { client: '다온인쇄' }] };
        scheduleDialog(null, { run: { id: 'r1', kind: 'prepare', when: { repeat: 'monthly', day: 3, time: '09:00' }, clients: ['가나상사', '다온인쇄'], missing: [] } })""")
    box = p.locator(".veil").last
    expect(box).to_contain_text("해지한 수임처: 가나상사")
    expect(box).not_to_contain_text("목록에 없는 수임처")
    assert not screen.errors, screen.errors


# ── 아홉 번째 써 보기 낮음 — 화면 전환 · 기능 ──

def test_walk9_low_home_moves_stay_put(screen):
    """홈 — K 를 다시 눌러도 하얗게 깜박이지 않고, [이번 차례로]는 늘 그 자리, 처리 전 카드는 [처리하고 검토하기], 진행표 찾기 Enter."""
    _open(screen, "home")
    p = screen.page
    expect(p.locator(".bcard").get_by_role("button", name="처리하고 검토하기").first).to_be_visible()
    now = p.get_by_role("button", name=re.compile(r"^이번 차례\("))
    expect(now).to_be_disabled()                                         # 이번 차례를 보는 중이면 꺼 둔 채 자리에 남는다
    p.evaluate("window._ld = 0; new MutationObserver(() => { if (document.querySelector('#view > .loading')) window._ld++; })"
               ".observe(document.getElementById('view'), { childList: true })")
    p.locator(".rail-b.brand").click()
    p.wait_for_timeout(700)
    assert p.evaluate("window._ld") == 0 and p.evaluate("S.route") == "home"
    expect(p.locator(".home-wrap")).to_be_visible()
    p.evaluate("progressDialog(S.progPeriod || '')")
    q = p.locator(".veil .mg-q")
    q.fill("다온")
    q.press("Enter")
    _settled(screen)
    assert p.evaluate("[S.route, S.cSel]") == ["work", "다온인쇄"]
    assert not screen.errors, screen.errors


def test_walk9_low_review_all_done_and_pg_heads(screen):
    """전표 검토를 다 확정하면 오른쪽 가운데에 큰 [업로드본 만들기]. 대행사 조회는 탭마다 머리에 [카드 등록]."""
    _prepare(screen)
    _open(screen, "home")
    _go(screen, "dapji", "S.client='다온인쇄'; S.one=true; S.chip='all'")
    p = screen.page
    p.evaluate("(() => { for (const r of S.rows) if (r.client === '다온인쇄') S.reviewed.add(r.key); S.sel = null; S.chip = 'reco'; renderDapji(); })()")   # 마지막 건을 확정하면 고른 칩이 빈다
    box = p.locator(".detail.all-done")
    expect(box).to_contain_text("모두 확정했습니다")
    expect(box.get_by_role("button", name="업로드본 만들기")).to_be_visible()
    for tab in ("sheet", "ask", "file", "one"):
        _go(screen, "pg", f"S.pgTab = {tab!r}")
        expect(p.get_by_role("button", name="카드 등록").first).to_be_visible()
    assert not screen.errors, screen.errors


def test_walk9_low_settings_update_note_and_chip_memory(screen):
    """설정 — [업데이트 확인] 결과는 단추 아래 한 줄(설명은 그대로), 기본 계정과목 칩은 다시 그려도 그대로 · 칸 너비 고정."""
    _open(screen, "settings")
    p = screen.page
    why = p.locator("#set-ver-card p.note").first.inner_text()
    acct = p.locator("#set-accts")
    acct.get_by_role("button", name=re.compile("판관비")).first.click()
    w1 = acct.locator("table.acct-t th").nth(1).bounding_box()["width"]
    acct.get_by_role("button", name="전체").first.click()
    w2 = acct.locator("table.acct-t th").nth(1).bounding_box()["width"]
    assert abs(w1 - w2) < 1                                              # 칩을 바꿔도 칸 너비가 같다
    acct.get_by_role("button", name=re.compile("판관비")).first.click()
    _go(screen, "settings")
    expect(p.locator("#set-accts .chip[aria-pressed=true]")).to_contain_text("판관비")
    assert p.locator("#set-ver-card p.note").first.inner_text() == why
    assert not screen.errors, screen.errors


def test_walk9_low_calendar_note_floats_over_the_window(screen):
    """창이 떠 있을 때의 일정 · 예약 알림은 창 위 떠 있는 알림으로 — 홈 띠에 나와 창 뒤에 가렸다."""
    _open(screen, "home")
    p = screen.page
    p.evaluate("veil(el('h2', { text: '시험 창' }))")
    p.evaluate("minorBanner('12월 5일(토) 시험 일정을 고쳤습니다.', [])")
    expect(p.locator("#float-note")).to_contain_text("시험 일정을 고쳤습니다")
    expect(p.locator("#banner-wrap")).not_to_contain_text("시험 일정을 고쳤습니다")
    assert not screen.errors, screen.errors


def test_walk9_low_account_add_shows_the_row_and_wehago_way_back(screen):
    """수임처 계정 추가 뒤 넣은 줄로 굴려 밝힌다. 위하고에서 가져오기 › [설치 순서 보기]에서 돌아갈 단추."""
    _open(screen, "home")
    p = screen.page
    p.evaluate("S.clOpenTab = { client: '가나상사', tab: 'accounts' }; openClient('가나상사')")
    _settled(screen)
    p.get_by_role("button", name="계정 추가").first.click()
    p.locator(".veil").last.get_by_label("계정 이름").fill("가짜촬영비")
    free = p.evaluate("api('/api/account-chart?client=' + encodeURIComponent('가나상사')).then((d) => {"
                      " const has = new Set(d.rows.map((r) => Number(r.code))); for (let n = 899; n > 800; n--) if (!has.has(n)) return String(n); })")
    p.locator(".veil").last.get_by_label("계정 코드").fill(free)
    p.locator(".veil").last.get_by_role("button", name="추가", exact=True).click()
    row = p.locator(".wgrid tr.just-added", has_text="가짜촬영비")
    expect(row).to_be_in_viewport()
    _go(screen, "settings", "S.toExt = 'wehago'")
    back = p.get_by_role("button", name="← 수임처 정보 가져오기로 돌아가기")
    expect(back).to_be_visible()

def test_walk9_low_bulk_type_with_nothing_changed_says_why(screen):
    """여러 건 유형 바꾸기 — 바뀐 건이 없으면 '바꿨습니다'가 아니라 건마다 까닭(아홉 번째 써 보기 낮음). 표 위에는 테두리 뜻을 한 번."""
    _prepare(screen)
    _open(screen, "home")
    _go(screen, "dapji", "S.client='가나상사'; S.one=false; S.chip='all'")
    p = screen.page
    if p.evaluate("S.hasType"):
        expect(p.locator(".grid-h")).to_contain_text("테두리 칸 = 위하고와 다르게 고친 칸")
    name = p.evaluate("S.accounts.map((a) => a.name || a).find((n) => String(n).includes('접대비') && String(n).startsWith('(판)'))")
    k1, k2 = p.evaluate("visible().filter((r) => !r.exclude).slice(0, 2).map((r) => r.key)")
    p.evaluate(f"""(() => {{ S.bulkApplying = true; const a = S.rows.find((x) => x.key === {k1!r}), b = S.rows.find((x) => x.key === {k2!r});
      setField(a, 'chosen', {name!r}); setField(a, 'type_chosen', '일반'); setField(b, 'chosen', '(판)소모품비'); setField(b, 'type_chosen', '카과');
      S.bulkApplying = false; banner(); S.checked = new Set([a.key, b.key]); renderDapji(); }})()""")
    p.evaluate("bulkSet(checkedRows(), 'type_chosen')")
    veil = p.locator(".veil").last
    veil.locator('.seg button[data-t="카과"]').click()
    veil.get_by_role("button", name="2건 바꾸기").click()
    wrap = p.locator("#banner-wrap")
    expect(wrap).to_contain_text("바꾼 건 없음 — ")
    expect(wrap).to_contain_text("이미 카과")
    expect(wrap).to_contain_text("일반으로 둠")
    expect(wrap).not_to_contain_text("바꿨습니다")
    _open(screen, "intake")
    expect(p.locator("#view")).to_contain_text("이미 넣었거나 업로드본을 만든 거래는 넣을 때 알려 드리고 빼 둡니다")

# ── 아홉 번째 써 보기 중간(화면 전환 · 메시지) ──

def test_walk9_mid_type_revert_says_reverted_in_a_floating_note(screen):
    """유형을 바꿨다 되돌리면 '되돌렸습니다'(앞 알림 '바꿨습니다'가 남지 않는다) — 띠가 아니라 떠 있는 알림."""
    _prepare(screen)
    _open(screen, "home")
    _go(screen, "dapji", "S.client='가나상사'; S.one=true; S.chip='all'")
    p = screen.page
    key = p.evaluate("S.sel")
    t0 = p.evaluate(f"S.rows.find(r => r.key === {key!r}).type_chosen || S.rows.find(r => r.key === {key!r}).type_suggested")
    other = p.evaluate(f"S.types.find((t) => t !== {t0!r})")
    p.locator(f'.detail .seg button[data-t="{other}"]').click()
    expect(p.locator("#float-note")).to_contain_text(f"'{other}'")
    p.locator(f'.detail .seg button[data-t="{t0}"]').click()
    expect(p.locator("#float-note")).to_contain_text("되돌렸습니다")
    expect(p.locator("#banner-wrap")).not_to_contain_text("바꿨습니다")
    assert not screen.errors, screen.errors


def test_walk9_mid_plain_korean_for_clipboard_and_excel_errors(screen):
    """영어 개발 오류(클립보드 · 엑셀 형식)는 한국어로 — 무엇을 하면 되는지까지."""
    _open(screen, "home")
    p = screen.page
    got = p.evaluate("plain(\"Failed to execute 'writeText' on 'Clipboard': Write permission denied.\")")
    assert got.startswith("복사하지 못했습니다") and "Clipboard" not in got
    got = p.evaluate("plain('Excel file format cannot be determined, you must specify an engine manually.')")
    assert "엑셀 파일이 아니거나" in got
    assert p.evaluate("pcardWhy({ gen_vat: true, type_chosen: '카면', basis: '' })") == "대표자 개인카드 건입니다 — 카면으로 두어 세액은 넣지 않습니다(세액 0)."
    assert not screen.errors, screen.errors


def test_walk9_mid_reprocessed_uploaded_file_says_nothing_to_upload(screen):
    """이미 업로드본을 만든 거래뿐인 파일을 다시 처리 — '위하고가 모두 정했다 · 업로드본 만들기를 누르라'가 아니라 올릴 것이 없다고, [이 파일 지우기]."""
    import json as _json
    _prepare(screen)
    _open(screen, "home")
    p = screen.page
    fake = {"ok": True, "client": "가나상사", "files": 1, "new_files": 1, "rows": 0, "unresolved": 0, "by_month": [], "dup_skipped": 5,
            "settled": 0, "read_files": ["다시넣음.xlsx"], "failures": []}
    p.route("**/api/prepare", lambda route: route.fulfill(status=200, content_type="application/json", body=_json.dumps(fake)))
    p.evaluate("doPrepare(null, '가나상사')")
    head = p.locator("#banner-wrap .banner").first
    expect(head).to_contain_text("5건 모두 이미 업로드본을 만든 거래라 뺐습니다 — 올릴 것이 없습니다")
    expect(head).not_to_contain_text("위하고가 모두 정했습니다")
    expect(head.get_by_role("button", name="이 파일 지우기")).to_be_visible()
    assert not screen.errors, screen.errors


def test_walk9_mid_process_head_is_plain_and_unmark_is_its_own_line(screen):
    """처리 결과 머리 줄 — '새 파일 N개를 처리했습니다. 앞서 처리한 파일은 그대로 두었습니다(고른 계정 유지).' 끝 표시는 둘째 줄."""
    import json as _json
    _prepare(screen)
    _open(screen, "home")
    p = screen.page
    fake = {"ok": True, "client": "가나상사", "files": 2, "new_files": 1, "rows": 1, "unresolved": 0, "by_month": [], "kept": 3,
            "unmarked": [{"client": "가나상사", "period": "2026-10", "rows": 1}], "failures": []}
    p.route("**/api/prepare", lambda route: route.fulfill(status=200, content_type="application/json", body=_json.dumps(fake)))
    p.evaluate("doPrepare(null, '가나상사')")
    head = p.locator("#banner-wrap .banner strong").first
    expect(head).to_contain_text("가나상사 — 새 파일 1개를 처리했습니다. 앞서 처리한 파일은 그대로 두었습니다(고른 계정 유지).")
    text = head.inner_text()
    assert "\n가나상사 10월분의 끝 표시를 풀었습니다 — 새 거래를 위하고에 올려 주세요." in text and "다시 읽" not in text
    assert "이미 고친 3건은 그대로 두었습니다" in p.evaluate("S.bannerNow.textContent")
    assert not screen.errors, screen.errors


def test_walk9_mid_survey_result_matches_preview_words(screen):
    """조사표 가져오기 결과 — 미리보기와 같은 '새로 · 바뀐 곳 · 그대로'(파일 줄 합계는 아래 줄)."""
    _open(screen, "clients")
    p = screen.page
    r = {"clients": 4, "new_names": ["새봄식당"], "changed_names": ["다온인쇄"], "same_count": 2, "individual": 3, "corporate": 1, "employees": 3, "no_employees": 1}
    assert p.evaluate("(r) => surveyDone(r)", r) == "조사표를 가져왔습니다 — 새로 1곳(새봄식당) · 바뀐 곳 1곳(다온인쇄) · 그대로 2곳."
    assert "개인 3 / 법인 1" in p.evaluate("(r) => surveyFileLine(r)[0]", r)
    assert not screen.errors, screen.errors


def test_walk9_mid_clients_route_focuses_search(screen):
    """관리 › 수임처에 들어오면 찾기 칸에 커서(아무 데도 없었다)."""
    _open(screen, "home")
    p = screen.page
    _go(screen, "clients")
    expect(p.get_by_role("searchbox", name="수임처 찾기")).to_be_focused()
    assert not screen.errors, screen.errors


def test_walk9_mid_calendar_close_button_stays_put_at_1280(screen):
    """달력 — 1280×720 · 아주 크게에서도 [닫기]가 화면 안에, 달을 넘겨도 같은 자리."""
    p = screen.page
    p.set_viewport_size({"width": 1280, "height": 720})
    _open(screen, "home")
    p.evaluate("calendarDialog('', S.vat)")
    box = p.locator(".veil.cal-veil .box")
    expect(box).to_be_visible()
    close = box.get_by_role("button", name="닫기")
    y1 = close.bounding_box()["y"]
    assert y1 + close.bounding_box()["height"] <= 720
    box.get_by_role("button", name="다음 달").click()
    p.wait_for_timeout(300)
    close = p.locator(".veil.cal-veil .box").last.get_by_role("button", name="닫기")
    assert abs(close.bounding_box()["y"] - y1) < 2
    assert not screen.errors, screen.errors


def test_walk9_mid_back_reopens_client_detail_and_home_scroll(screen):
    """상세(계정과목 칸)에서 [전표 검토에서 보기] 뒤 뒤로 — 그 상세 · 칸이 다시 열린다. 홈 보드 칸 굴림은 돌아오면 그대로, 들어간 카드는 밝힌다."""
    from kafa.screen import actions as a
    from kafa.screen.server import Ctx
    _prepare(screen)
    p = screen.page
    _open(screen, "clients")
    p.locator("tbody tr", has_text="가나상사").locator("td.vend").click()
    p.locator(".cl-veil .cl-tabs [data-tab=accounts]").click()
    p.locator(".cl-veil").get_by_role("button", name="전표 검토에서 보기").first.click()
    _settled(screen)
    assert p.evaluate("S.route") == "dapji"
    p.go_back()
    _settled(screen)
    expect(p.locator(".cl-veil .cl-tabs [data-tab=accounts]")).to_have_attribute("aria-pressed", "true")
    p.keyboard.press("Escape")
    ctx = Ctx(base=screen.base)
    for i in range(8):
        a.client_save(ctx, f"가상상회{i}", {}, new=True)
    p.set_viewport_size({"width": 1280, "height": 720})
    _open(screen, "home")
    col = p.evaluate("[...document.querySelectorAll('.board .bcol')].find(c => c.scrollHeight > c.clientHeight + 5)?.dataset.col")
    assert col
    p.evaluate(f"document.querySelector('.board .bcol[data-col={col}]').scrollTop = 9999")
    p.wait_for_timeout(300)                                                   # '더 ↓' 줄이 걷힌 뒤의 끝 자리
    top = p.evaluate(f"document.querySelector('.board .bcol[data-col={col}]').scrollTop")
    name = p.evaluate(f"[...document.querySelectorAll('.board .bcol[data-col={col}] .bcard')].pop().dataset.client")
    p.evaluate(f"openWork({name!r})")
    _settled(screen)
    p.go_back()
    _settled(screen)
    back = p.evaluate(f"(() => {{ const c = document.querySelector('.board .bcol[data-col={col}]'); return [c.scrollTop, c.scrollHeight - c.clientHeight]; }})()")
    assert back[0] > 0 and abs(back[0] - top) <= 2                          # 맨 위로 돌아가지 않는다
    assert not screen.errors, screen.errors


def test_walk9_mid_rename_puts_cursor_on_the_new_title(screen):
    """이름 바꾸기 뒤 커서는 새 이름 제목에 — '파일 넣기'에 놓여 Enter 한 번에 파일 고르기 창이 열렸다."""
    p = screen.page
    _open(screen, "clients")
    p.locator("tbody tr", has_text="가나상사").locator("td.vend").click()
    p.locator(".cl-veil").get_by_role("button", name="이름 바꾸기").click()
    p.locator(".veil").last.locator("input").first.fill("가나상회")
    p.keyboard.press("Enter")
    for _ in range(3):
        p.wait_for_timeout(400)
        if p.evaluate("document.querySelectorAll('.veil').length") > 1:
            p.keyboard.press("Enter")
    p.wait_for_function("() => document.activeElement && document.activeElement.tagName === 'H2'")
    assert p.evaluate("document.activeElement.textContent") == "가나상회"
    assert not screen.errors, screen.errors


# ── 일곱 번째 써 보기 중간 — 검토 뒤 고침 ──

def test_walk7_fix_select_all_then_keys_do_not_reach_the_open_row(screen):
    """머리 체크 상자(모두 고르기) · '고르기 풀기' 뒤에는 커서가 바탕이어도 친 숫자 · Enter 가 오른쪽에 열린 건에 가지 않는다."""
    _prepare(screen)
    _open(screen, "home")
    _go(screen, "dapji", "S.client='가나상사'; S.one=false; S.chip='all'")
    p = screen.page
    keys = p.evaluate("visible().filter((r) => !r.exclude).map((r) => r.key)")
    k0 = keys[0]
    p.locator(f'tr[data-key="{k0}"] td.vend').click()
    other = p.evaluate("S.types[1]")
    p.locator(f'.detail .seg button[data-t="{other}"]').click()
    p.locator("#d-acct").fill("830")
    p.keyboard.press("Enter")
    p.wait_for_function("(k) => S.reviewed.has(k)", arg=k0)
    p.locator(f'tr[data-key="{k0}"] td.vend').click()
    p.wait_for_function("(k) => S.sel === k", arg=k0)
    t0 = p.evaluate("(k) => S.rows.find((r) => r.key === k).type_chosen", k0)
    assert t0 and t0 != p.evaluate("S.types[0]")
    p.locator("thead input.pick").click()                            # 모두 고르기
    p.wait_for_function("() => S.checked && S.checked.size > 0")
    p.keyboard.type("811")
    p.keyboard.press("Enter")
    p.wait_for_timeout(300)
    assert p.evaluate("(k) => S.rows.find((r) => r.key === k).type_chosen", k0) == t0
    expect(p.locator(".veil")).to_have_count(0)
    p.get_by_role("button", name="고르기 풀기").click()               # 다시 그린 뒤에도
    p.wait_for_function("() => !S.checked.size")
    p.keyboard.type("1")
    p.keyboard.press("Enter")
    p.wait_for_timeout(300)
    assert p.evaluate("(k) => S.rows.find((r) => r.key === k).type_chosen", k0) == t0
    expect(p.locator(".veil")).to_have_count(0)
    assert p.evaluate("S.sel") == k0
    # 그 줄 칸을 다시 누르면 다시 듣는다
    p.locator(f'tr[data-key="{k0}"] td.vend').click()
    assert p.evaluate("keyAtSel(document.body)") is True
    assert not screen.errors, screen.errors


def test_walk7_low_fix_scrolling_the_grid_keeps_the_selected_row_listening(screen):
    """줄 칸을 누른 뒤 표를 내려 보거나(스크롤 칸 · 빈 곳을 눌러도) Enter 는 고른 줄을 확정한다. 체크 상자는 여전히 막는다."""
    _prepare(screen)
    _open(screen, "home")
    _go(screen, "dapji", "S.client='가나상사'; S.one=false; S.chip='all'")
    p = screen.page
    k = p.evaluate("visible().find((r) => !r.exclude && r.chosen && !S.reviewed.has(r.key)).key")
    p.locator(f'tr[data-key="{k}"] td.vend').click()
    p.wait_for_function("(k) => S.sel === k && S.keyRow === k", arg=k)
    p.evaluate("document.querySelector('.grid .scroll').scrollTop = 120")
    p.locator(".grid .scroll").dispatch_event("pointerdown")         # 스크롤 막대 · 줄 아래 빈 곳
    assert p.evaluate("S.keyRow") == k
    assert p.evaluate("keyAtSel(document.querySelector('.grid .scroll'))") is True   # 커서가 스크롤 칸으로 가도
    p.locator("thead input.pick").dispatch_event("pointerdown")      # 머리 체크 상자는 여전히 막는다
    assert p.evaluate("S.keyRow") == ""
    p.locator(f'tr[data-key="{k}"] td.vend').click()
    p.wait_for_function("(k) => S.keyRow === k", arg=k)
    p.locator(".grid .scroll").dispatch_event("pointerdown")
    p.evaluate("document.activeElement && document.activeElement.blur && document.activeElement.blur()")
    p.keyboard.press("Enter")
    p.wait_for_function("(k) => S.reviewed.has(k)", arg=k)
    assert not screen.errors, screen.errors


def test_walk7_fix_nondeductible_account_on_a_confirmed_row_does_not_ask_type(screen):
    """확정한 건의 계정을 접대비로 바꿔 유형이 '일반'이 되면 다시 확정할 때 '유형 되돌리기'를 묻지 않는다(되돌릴 수 없는 유형)."""
    _prepare(screen)
    _open(screen, "home")
    _go(screen, "dapji", "S.client='가나상사'; S.one=true; S.chip='all'")
    p = screen.page
    name = p.evaluate("S.accounts.map((a) => a.name || a).find((n) => String(n).includes('접대비') && String(n).startsWith('(판)'))")
    k = p.evaluate("visible().find((r) => !r.exclude).key")
    p.evaluate(f"""(() => {{ S.sel = {k!r}; const r = S.rows.find((x) => x.key === {k!r}); setField(r, 'chosen', '(판)소모품비');
      setField(r, 'type_chosen', '카과'); S.reviewed.add(r.key); typeConfirmed(r); renderDapji();
      setField(r, 'chosen', {name!r}); renderDapji(); }})()""")
    p.wait_for_function("(k) => S.rows.find((r) => r.key === k).type_chosen === '일반'", arg=k)
    p.locator("#d-ok").click()
    p.wait_for_function("(k) => S.typeAtConfirm.get(k) === '일반'", arg=k)
    expect(p.locator(".veil")).to_have_count(0)
    assert p.evaluate("(k) => S.reviewed.has(k)", k)
    assert not screen.errors, screen.errors


def test_walk7_fix_unexcluding_restores_the_queue_label(screen):
    """한 건씩 보기 — '업로드 제외'를 풀면 목록 표시도 처음 그릴 때와 같게('업로드 제외'가 남지 않는다)."""
    _prepare(screen)
    _open(screen, "home")
    _go(screen, "dapji", "S.client='가나상사'; S.one=true; S.chip='pick'")
    p = screen.page
    k = p.evaluate("visible().find((r) => !r.exclude).key")
    p.evaluate(f"S.sel = {k!r}; renderDapji()")
    p.locator("#d-ex").click()
    expect(p.locator(f'.queue .q[data-key="{k}"] .fl')).to_have_text("올리지 않음")
    p.locator("#d-ex").click()
    p.wait_for_function("(k) => !S.rows.find((r) => r.key === k).exclude", arg=k)
    label = lambda: p.evaluate(f"(document.querySelector('.queue .q[data-key=\"{k}\"] .fl') || {{}}).textContent || ''")   # noqa: E731
    now = label()
    assert now != "올리지 않음"
    p.evaluate("renderDapji()")
    assert label() == now                                               # 처음 그릴 때와 같은 표시
    assert not screen.errors, screen.errors


def test_walk7_fix_bulk_type_reports_nondeductible_rows_once(screen):
    """여러 건 유형을 카과로 — 접대비 건은 '일반'으로 두고 띠 하나에 따로 센다."""
    _prepare(screen)
    _open(screen, "home")
    _go(screen, "dapji", "S.client='가나상사'; S.one=false; S.chip='all'")
    p = screen.page
    name = p.evaluate("S.accounts.map((a) => a.name || a).find((n) => String(n).includes('접대비') && String(n).startsWith('(판)'))")
    k1, k2 = p.evaluate("visible().filter((r) => !r.exclude).slice(0, 2).map((r) => r.key)")
    p.evaluate(f"""(() => {{ S.bulkApplying = true; const a = S.rows.find((x) => x.key === {k1!r}), b = S.rows.find((x) => x.key === {k2!r});
      setField(a, 'chosen', {name!r}); setField(a, 'type_chosen', '일반'); setField(b, 'chosen', '(판)소모품비'); setField(b, 'type_chosen', '일반');
      S.bulkApplying = false; banner(); S.checked = new Set([a.key, b.key]); renderDapji(); }})()""")
    p.evaluate("bulkSet(checkedRows(), 'type_chosen')")
    veil = p.locator(".veil").last
    veil.locator('.seg button[data-t="카과"]').click()
    veil.get_by_role("button", name="2건 바꾸기").click()
    expect(p.locator("#banner-wrap")).to_contain_text(re.compile(r"1건은 접대비[^ ]*라 유형을 '일반'으로 두었습니다"))
    text = p.evaluate("document.querySelector('#banner-wrap').textContent")
    assert "1건" in text and "고를 수 없어" not in text, text                 # 건마다 띠는 띄우지 않는다
    assert p.evaluate("(k) => S.rows.find((r) => r.key === k).type_chosen", k1) == "일반"
    assert p.evaluate("(k) => S.rows.find((r) => r.key === k).type_chosen", k2) == "카과"
    assert not screen.errors, screen.errors


def test_walk8_fix_personal_card_tax_free_type_zeroes_vat_on_screen(screen, tmp_path):
    """개인카드 건을 카면으로 — 저장하면 세액 0 · 공급가액 = 합계로 바뀌고 까닭을 알린다(여덟 번째 써 보기 높음)."""
    import base64

    from kafa.screen import actions as a
    from tests.test_personal_card import statement_xlsx
    raw = statement_xlsx(tmp_path / "이용내역.xlsx", [("2026.11.03", "가상서점", "16,500", "11112222")]).read_bytes()
    a.personal_card_add(screen.ctx, "다온인쇄", "이용내역.xlsx", base64.b64encode(raw).decode())
    _prepare(screen)
    _open(screen, "home")
    _go(screen, "dapji", "S.client='다온인쇄'; S.one=true; S.chip='all'")
    p = screen.page
    k = p.evaluate("S.rows.find((r) => r.gen_vat && r.vendor === '가상서점').key")
    p.evaluate(f"(() => {{ S.sel = {k!r}; renderDapji(); const r = S.rows.find((x) => x.key === {k!r}); setField(r, 'type_chosen', '카면'); saveNow(); }})()")
    expect(p.locator("#banner-wrap")).to_contain_text("개인카드라 세액은 프로그램이 나눈 값입니다 — 카면으로 바꿔 세액을 0으로 했습니다")
    assert "면세(카면)가 맞나요" not in _banner(screen)
    assert p.evaluate("(k) => S.rows.find((r) => r.key === k).vat", k) == "0"
    expect(p.locator(f'.amounts[data-amt="{k}"]')).to_contain_text("공급가액 16,500")
    assert 0 in [v for v, f in zip(_sheet_cells(screen, "세액"), _sheet_cells(screen, "거래처")) if f == "가상서점"]
    assert not screen.errors, screen.errors


def test_walk8_fix_restoring_undone_upload_asks_and_keeps_it_out_of_the_list(screen):
    """되돌린 업로드본을 휴지통에서 되살리기 — 같은 거래가 다시 만든 업로드본에 있으면 묻고, 되살리면 참고용 폴더로(여덟 번째 써 보기 높음)."""
    from kafa.screen import actions as a
    from tests.test_walk8 import _SEVEN, _confirm_all, _todo, _xlsx
    ctx = screen.ctx
    a.add_client_folder(ctx, "가상상사")
    _xlsx(screen.base / "1_받은자료" / "가상상사" / "11월.xlsx", [_todo(*x) for x in _SEVEN[:3]])
    from kafa.screen.server import run_prepare
    run_prepare(ctx, client="가상상사")
    _confirm_all(ctx, "가상상사")
    up = a._paths(ctx).uploads / "가상상사" / "2026-11"
    a.undo_upload(ctx, "가상상사", "2026-11", next(up.glob("*.xls")).name)
    run_prepare(ctx, client="가상상사")
    _confirm_all(ctx, "가상상사")
    _open(screen, "trash")
    p = screen.page
    row = p.locator("tr", has_text="되돌린 업로드본")
    expect(row).to_have_count(1)
    row.get_by_role("button", name="되살리기").click()
    veil = p.locator(".veil").last
    expect(veil).to_contain_text("3건 중 3건이 지금 있는 업로드본")
    expect(veil.get_by_role("button", name="그래도 올릴 목록으로 되살리기")).to_have_count(0)   # 되돌린 업로드본은 참고용만
    veil.get_by_role("button", name="참고용으로 되살리기").click()
    expect(p.locator("#banner-wrap")).to_contain_text("참고용 폴더에 되살렸습니다")
    expect(p.locator("#banner-wrap")).to_contain_text("올리지 마세요")
    assert len([u for u in a.list_uploads(ctx) if u["display"] == "가상상사"]) == 1
    assert (up / a.REF_UPLOAD_DIR).is_dir()
    # [참고용 폴더 열기]는 참고용 폴더를 연다(검토 뒤 고침 — 올릴 업로드본 폴더가 열렸다)
    opened = []
    ctx.opener = opened.append
    p.locator("#banner-wrap").get_by_role("button", name="참고용 폴더 열기").click()
    p.wait_for_function("() => document.body.textContent.includes('참고용(올리지 마세요) 폴더를')")
    assert opened and opened[-1] == up / a.REF_UPLOAD_DIR
    assert not screen.errors, screen.errors


def test_walk8_review_deleted_upload_partial_overlap_offers_both(screen):
    """지운 업로드본이 한 건만 겹쳐도 — 몇 건 중 몇 건인지 보이고 [참고용] · [그래도 올릴 목록] 둘 다(검토 뒤 고침)."""
    from kafa.screen import actions as a
    from tests.test_walk8 import _SEVEN, _confirm_all, _partial_overlap_copy, _todo, _xlsx
    ctx = screen.ctx
    a.add_client_folder(ctx, "가상상사")
    _xlsx(screen.base / "1_받은자료" / "가상상사" / "11월.xlsx", [_todo(*x) for x in _SEVEN[:3]])
    from kafa.screen.server import run_prepare
    run_prepare(ctx, client="가상상사")
    _confirm_all(ctx, "가상상사")
    up = a._paths(ctx).uploads / "가상상사" / "2026-11"
    made = next(up.glob("*.xls")).name
    a.remove_upload(ctx, "가상상사", "2026-11", made)
    trashed = next(x for x in (a._paths(ctx).internal / a.TRASH / "업로드본").rglob("*.xls"))
    _partial_overlap_copy(trashed, up / "다른_upload.xls", keep=1)
    _open(screen, "trash")
    p = screen.page
    p.locator("tr", has_text="가상상사 11월 업로드본").get_by_role("button", name="되살리기").click()   # 줄 이름은 '수임처 달 업로드본', 파일 이름은 풍선(열 번째 써 보기 낮음)
    veil = p.locator(".veil").last
    expect(veil).to_contain_text("3건 중 1건")
    veil.get_by_role("button", name="그래도 올릴 목록으로 되살리기").click()
    warn = p.locator(".veil").last
    expect(warn).to_contain_text("두 번 들어갑니다")
    warn.get_by_role("button", name="알겠습니다 — 되살리기").click()
    expect(p.locator("#banner-wrap")).to_contain_text("되살렸습니다")
    expect(p.locator("#banner-wrap")).to_contain_text("겹친 건을 지우세요")
    assert (up / made).is_file()
    assert not screen.errors, screen.errors


def test_walk8_review_show_amounts_with_same_type_resent(screen, tmp_path):
    """저장하는 사이 같은 유형을 다시 고쳐도(계정을 바꾸며 같은 유형) 서버가 돌려준 금액을 화면에 — 저장된 값과 같게(검토 뒤 고침)."""
    import base64

    from kafa.screen import actions as a
    from tests.test_personal_card import statement_xlsx
    raw = statement_xlsx(tmp_path / "이용내역.xlsx", [("2026.11.03", "가상서점", "16,500", "11112222")]).read_bytes()
    a.personal_card_add(screen.ctx, "다온인쇄", "이용내역.xlsx", base64.b64encode(raw).decode())
    _prepare(screen)
    _open(screen, "home")
    _go(screen, "dapji", "S.client='다온인쇄'; S.one=true; S.chip='all'")
    p = screen.page
    k = p.evaluate("S.rows.find((r) => r.gen_vat && r.vendor === '가상서점').key")
    # 보낸 것은 카면, 그 사이 다시 카면(같은 값)이 dirty 에 — 예전에는 금액을 건너뛰어 화면 세액이 1,500 으로 남았다
    p.evaluate(f"""(() => {{ const r = S.rows.find((x) => x.key === {k!r}); r.type_chosen = '카면';
      const sending = new Map([[{k!r}, {{ file: r.file, row: r.row, type_chosen: '카면' }}]]);
      S.dirty.set({k!r}, {{ file: r.file, row: r.row, type_chosen: '카면' }});
      showAmounts({{ [{k!r}]: {{ supply: 16500, vat: 0, free: true, changed: true, note: '' }} }}, sending);
      S.dirty.delete({k!r}); }})()""")
    assert p.evaluate("(k) => S.rows.find((r) => r.key === k).vat", k) == "0"
    assert p.evaluate("(k) => S.rows.find((r) => r.key === k).supply", k) == "16500"
    # 다른 유형으로 또 바꿨으면 건너뛴다(다음 저장이 맞춘다)
    p.evaluate(f"""(() => {{ const r = S.rows.find((x) => x.key === {k!r}); r.type_chosen = '카면';
      const sending = new Map([[{k!r}, {{ file: r.file, row: r.row, type_chosen: '카면' }}]]);
      S.dirty.set({k!r}, {{ file: r.file, row: r.row, type_chosen: '카과' }});
      showAmounts({{ [{k!r}]: {{ supply: 1, vat: 1, free: true, changed: true, note: '' }} }}, sending);
      S.dirty.delete({k!r}); }})()""")
    assert p.evaluate("(k) => S.rows.find((r) => r.key === k).vat", k) == "0"
    assert not screen.errors, screen.errors


# ── 여덟 번째 써 보기 — 중간 ──

def test_walk8_mid_calendar_list_visible_on_short_window_and_opens_at_top(screen):
    """1280x720 · 아주 크게에서도 달력 아래 목록 높이가 0이 아니고, 창은 맨 위(제목 · 달 넘기기)부터 열린다."""
    p = screen.page
    _open(screen, "home")
    for w, h, lv in ((1280, 720, 0), (1280, 720, 2), (1440, 900, 2)):
        p.set_viewport_size({"width": w, "height": h})
        p.evaluate(f"document.documentElement.classList.toggle('big', {lv} >= 1); document.documentElement.classList.toggle('huge', {lv} >= 2)")
        p.evaluate("calendarDialog('2027-01', [])")
        p.wait_for_function("() => document.querySelector('.cal-veil .cal-list')")
        p.wait_for_timeout(150)
        got = p.evaluate("""() => { const l = document.querySelector('.cal-veil .cal-list'), b = document.querySelector('.cal-veil .box');
          return { h: l.getBoundingClientRect().height, top: b.scrollTop, more: document.querySelector('.cal-veil .cal-more').hidden || l.clientHeight > 24 } }""")
        assert got["h"] > 60 and got["top"] == 0 and got["more"], (w, h, lv, got)
        p.get_by_role("button", name="다음 달").click()                          # 달을 넘겨도 맨 위
        p.wait_for_timeout(300)
        assert p.evaluate("document.querySelector('.cal-veil .box').scrollTop") == 0
        p.evaluate("document.querySelectorAll('.veil').forEach((v) => v.remove())")
    assert not screen.errors, screen.errors


def test_walk8_mid_unmarked_month_is_in_the_banner_head(screen):
    """끝 표시를 푼 일은 처리 결과 알림 머리 줄에(노랑) — '자세히'를 펼치지 않아도."""
    import json as _json
    _prepare(screen)
    p = screen.page
    _open(screen, "home")
    fake = {"ok": True, "client": "가나상사", "files": 1, "new_files": 1, "rows": 1, "unresolved": 0, "by_month": [],
            "unmarked": [{"client": "가나상사", "period": "2026-10", "rows": 1}], "failures": []}
    p.route("**/api/prepare", lambda route: route.fulfill(status=200, content_type="application/json", body=_json.dumps(fake)))
    p.evaluate("doPrepare(null, '가나상사')")
    head = p.locator("#banner-wrap .banner strong").first
    expect(head).to_contain_text("가나상사 10월분의 끝 표시를 풀었습니다")
    assert p.evaluate("S.bannerNow && S.bannerNow._kind") == "warn"
    assert not screen.errors, screen.errors


def test_walk8_mid_deleted_event_leaves_home_upcoming_line(screen):
    """달력에서 일정을 지우면 홈 '다가오는 일정' 줄에서도 바로 빠진다(비서 칸이 접혀 있을 때)."""
    import datetime as _dt
    from kafa.screen import assistant_actions as asst
    day = (_dt.date.today() + _dt.timedelta(days=3)).isoformat()
    asst.add_event(screen.ctx, {"date": day, "title": "가상세무서방문"})
    p = screen.page
    p.goto(screen.url + "#home")
    p.evaluate("localStorage.setItem('kafa-asst-shut', 'true')")
    _open(screen, "home")
    expect(p.locator(".near-soon")).to_contain_text("가상세무서방문")
    p.evaluate(f"calendarDialog('{day[:7]}', [])")
    p.locator(".cal-veil .cal-list .dl-row", has_text="가상세무서방문").click()   # 6주짜리 달은 낮은 칸의 꼬리표를 'N건'으로 줄인다 — 아래 목록의 줄은 늘 있다
    p.get_by_role("button", name="이 일정 지우기").click()
    p.locator(".veil").last.get_by_role("button", name="지우기").click()
    expect(p.locator(".near-soon")).not_to_contain_text("가상세무서방문")
    assert not screen.errors, screen.errors


def test_walk8_mid_other_month_file_banner_matches_step_one(screen):
    """다른 달 파일만 넣은 알림 — '지금 처리해 두면 … 고를 수 있습니다'(그 달에 해도 됨), '다 넣었으면 처리하세요'라고 하지 않는다."""
    p = screen.page
    _open(screen, "home")
    p.evaluate("S.progPeriod = ''; S.prog = Object.assign({}, S.prog || {}, { current: '2026-11' })")
    p.evaluate("putBanner('가나상사', { ok: 1, skip: 0, cancel: 0, grid: 0, months: ['2026-12'] }, [], '가나상사')")
    head = p.locator("#banner-wrap .banner strong").first
    expect(head).to_contain_text("지금 처리해 두면 전표 검토에서 12월을 고를 수 있습니다(11월분은 그대로)")
    assert "다 넣었으면" not in head.inner_text()
    assert not screen.errors, screen.errors


def test_walk8_mid_detail_pin_and_type_line_above_confirm(screen):
    """상세가 굴러가도 위에 거래처 · 날짜 · 금액 한 줄. 1280x720 대행사 건은 계정 칸과 유형 줄이 함께 [확정] 줄 위에."""
    _prepare(screen)
    p = screen.page
    p.set_viewport_size({"width": 1280, "height": 720})
    _open(screen, "home")
    _go(screen, "dapji", "S.client='다온인쇄'; S.one=true; S.chip='all'")
    k = p.evaluate("(S.rows.find((r) => r.client === '다온인쇄' && /이니시스/.test(r.vendor)) || {}).key")
    assert k
    p.evaluate(f"S.sel = {k!r}; renderDapji(); document.getElementById('d-acct').focus()")
    p.wait_for_timeout(400)
    # 열 번째 써 보기 중간: 건을 새로 연 때는 맨 위 줄이 먼저(계정 칸만 맞춤) — 유형 줄까지 함께는 그 건에서 계정 칸으로 다시 올 때
    st0 = p.evaluate("document.querySelector('.detail').scrollTop")
    p.wait_for_timeout(2100)
    p.evaluate("document.getElementById('d-acct').blur(); document.getElementById('d-acct').focus()")
    p.wait_for_timeout(400)
    got = p.evaluate("""() => { const d = document.querySelector('.detail'), seg = d.querySelector('.seg'), bar = d.querySelector('.d-acts');
      return { pair: d.dataset.pair, seg: seg.getBoundingClientRect().bottom, bar: bar.getBoundingClientRect().top, st: d.scrollTop,
               pin: d.querySelector('.d-pin').classList.contains('on'), acct: document.getElementById('d-acct').getBoundingClientRect().top,
               top: d.getBoundingClientRect().top } }""")
    assert got["pair"] == "1" and got["seg"] <= got["bar"] + 1, got
    assert st0 <= got["st"], (st0, got)                                       # 새로 연 때는 덜 굴린다(맨 위 줄 먼저)
    assert got["acct"] >= got["top"], got                                     # 계정 칸 위는 숨지 않는다
    if got["st"] > 0:
        assert got["pin"], got                                                # 굴러 있으면 거래처 한 줄이 보인다
        expect(p.locator(".detail .d-pin")).to_contain_text("132,000원")
    assert not screen.errors, screen.errors


def test_walk8_mid_same_vendor_nondeduct_names_changed_types(screen):
    """같은 거래처 모두 적용 + 불공제 계정 — '모두 일반으로 했습니다(… 카과 → 일반)', '건마다 그대로'를 함께 말하지 않는다."""
    _prepare(screen)
    _review(screen, "가나상사")
    p = screen.page
    p.evaluate("""() => {
      const rows = S.rows.filter((x) => x.client === '가나상사' && inMonth(x) && !x.exclude).slice(0, 2);
      rows[1].vendor = rows[0].vendor; rows[1].type_chosen = '카과'; rows[0].type_chosen = '카과';
      S.sel = rows[0].key; renderDapji();
      const nd = (S.nondeduct || ['접대비'])[0];
      const acct = acctEntries('가나상사').find((a) => a.name.includes(nd)).name;
      window._done = false;
      confirmRow(rows[0], { chosen: acct, type: '카과', memo: rows[0].memo || '', exclude: false, all: true, blank: false }).then(() => { window._done = true; });
    }""")
    p.wait_for_function("() => window._done", timeout=8000)
    b = p.locator("#banner-wrap")
    expect(b).to_contain_text("모두 유형을 '일반'으로 했습니다(")
    expect(b).to_contain_text("카과 → 일반")
    assert "건마다 그대로" not in _banner(screen)
    assert not screen.errors, screen.errors


def test_walk8_review_same_vendor_nondeduct_sets_every_row_general(screen):
    """검토 뒤 — 같은 거래처 모두 적용 + 불공제 계정: 계정이 이미 그 계정이던 건 · 유형이 빈 건도 '일반'으로(알림이 말한 대로), 알림은 바꾼 건만 센다."""
    _prepare(screen)
    _review(screen, "가나상사")
    p = screen.page
    got = p.evaluate("""() => {
      const rows = S.rows.filter((x) => x.client === '가나상사' && inMonth(x) && !x.exclude).slice(0, 3);
      if (rows.length < 3) return { n: rows.length };
      const nd = (S.nondeduct || ['접대비'])[0];
      const acct = acctEntries('가나상사').find((a) => a.name.includes(nd)).name;
      rows[1].vendor = rows[0].vendor; rows[2].vendor = rows[0].vendor;
      rows[0].type_chosen = '카과'; rows[1].type_chosen = '카과'; rows[1].chosen = acct; rows[2].type_chosen = '';
      S.sel = rows[0].key; renderDapji();
      window._done = false;
      confirmRow(rows[0], { chosen: acct, type: '카과', memo: rows[0].memo || '', exclude: false, all: true, blank: false }).then(() => { window._done = true; });
      return { n: 3, keys: rows.map((x) => x.key) };
    }""")
    assert got["n"] == 3, got
    p.wait_for_function("() => window._done", timeout=8000)
    types = p.evaluate(f"{got['keys']!r}.map((k) => S.rows.find((x) => x.key === k).type_chosen)")
    assert types == ["일반", "일반", "일반"], types
    b = p.locator("#banner-wrap")
    expect(b).to_contain_text("3건 모두 유형을 '일반'으로 했습니다(바꾼 3건:")
    assert not screen.errors, screen.errors


def test_walk8_mid_uploads_list_fits_1280_and_marked_row_says_do_not_reupload(screen):
    """같은 달 업로드본 둘(하나 올림) — 1280 에서 표가 옆으로 굴러가지 않고, 아래 안내는 '아직 안 올린 것만'."""
    from kafa import progress as pg
    from kafa.desk import finish
    from kafa.screen.actions import _paths
    _prepare(screen)
    finish(screen.base)
    paths = _paths(screen.ctx)
    first = sorted((paths.uploads / "가나상사").rglob("*.xls"))[0]
    period = first.parent.name
    import time
    old = time.time() - 300
    os.utime(first, (old, old))
    pg.mark_files(paths.internal, paths.uploads, "가나상사", period, True)
    shutil.copy(first, first.with_name(first.stem + "_추가.xls"))                # 새 업로드본(아직 안 올림)
    p = screen.page
    p.set_viewport_size({"width": 1280, "height": 720})
    _open(screen, "uploads")
    assert p.evaluate("(() => { const s = document.querySelector('.card.list .scroll'); return s.scrollWidth <= s.clientWidth + 1; })()")
    expect(p.locator("#view")).to_contain_text("같은 달에 여럿이면 아직 안 올린 것만 올리세요")
    assert "모두 올려야 합니다" not in p.locator("#view").inner_text()
    assert not screen.errors, screen.errors


def test_walk8_mid_survey_old_name_asks_three_ways(screen):
    """조사표의 예전 이름 — 그쪽에 넣기 · 넣지 않기 · 따로 새로 더하기를 묻는다."""
    p = screen.page
    _open(screen, "clients")
    p.evaluate("() => { window._got = null; surveyRenamedAsk({ name: '가상인쇄', to: '가상프린트', why: '이름을 바꾼 곳', diff: '법인→개인' }).then((x) => { window._got = x; }); }")
    veil = p.locator(".veil").last
    expect(veil).to_contain_text("'가상인쇄'는 지금 '가상프린트'입니다")
    expect(veil).to_contain_text("법인→개인")
    veil.get_by_role("button", name="이 줄만 빼기").click()
    p.wait_for_function("() => window._got === 'skip'")
    assert not screen.errors, screen.errors



def test_walk8_review_survey_old_name_shows_conflict_and_recreate(screen):
    """검토 뒤 — 같은 조사표에 지금 이름 줄도 있으면 그 줄이 이긴다고 보이고, 합쳐서 없앤 이름은 '따로 새로 더하기'가 다시 만든다고 말한다."""
    p = screen.page
    _open(screen, "clients")
    p.evaluate("() => { window._got = null; surveyRenamedAsk({ name: '가상인쇄', to: '가상프린트', why: '이름을 바꾼 곳', diff: '비고 가족', conflict: '개인→법인', gone: true }).then((x) => { window._got = x; }); }")
    veil = p.locator(".veil").last
    expect(veil).to_contain_text("조사표에 '가상프린트' 줄도 있어 그 줄 값을 씁니다 — 이 줄과 다른 칸: 개인→법인")
    expect(veil).to_contain_text("'가상인쇄'를 새 수임처로 다시 만듭니다")
    veil.get_by_role("button", name="따로 새로 더하기").click()
    p.wait_for_function("() => window._got === 'separate'")
    assert not screen.errors, screen.errors


# ── 여덟 번째 써 보기 낮음 ──

def test_walk8_low_calendar_deadline_chip_lights_its_row(screen):
    """달력의 기한 꼬리표를 누르면 새 일정 넣기 창이 아니라 아래 목록의 그 줄을 밝힌다. 해가 다른 달은 목록 날짜에 해까지."""
    p = screen.page
    _open(screen, "home")
    p.evaluate("calendarDialog('2027-01', [])")
    p.wait_for_function("() => document.querySelector('.cal-veil .cal-list .dl-row[data-dl]')")
    chip = p.locator(".cal-veil .cal-i").first
    chip.click()
    p.wait_for_timeout(300)
    assert p.locator(".veil").count() == 1                                    # 일정 넣기 창이 열리지 않는다
    expect(p.locator(".cal-veil .cal-list .dl-row.lit")).to_have_count(1)
    expect(p.locator(".cal-veil .cal-list")).to_contain_text("2027년 1월")
    assert not screen.errors, screen.errors


def test_walk8_low_manage_tabs_follow_the_small_window(screen):
    """관리 탭 줄은 수임처 · 설정 · 대행사 조회 · 업로드본 · 휴지통 — 업로드본에서도 지금 탭이 밝혀진다."""
    p = screen.page
    _open(screen, "home")
    _go(screen, "uploads", "S.viaManageNext = true")                         # 관리 메뉴에서 연 것(홈 머리 단추로 오면 홈 화면 — 아홉 번째 써 보기 낮음)
    names = [x.strip() for x in p.locator("#subnav button").all_inner_texts()]
    assert names == ["수임처", "설정", "대행사 조회", "업로드본", "휴지통"], names
    expect(p.locator("#subnav button[aria-current=page]")).to_have_text("업로드본")
    assert not screen.errors, screen.errors


def test_walk8_low_office_name_empty_says_so_and_trims(screen):
    """빈 칸 [저장]은 '사무실 이름을 적어 주세요', 저장하면 칸에 다듬은 이름 · 글자 수(떠 있는 알림 — 오른쪽 아래)."""
    p = screen.page
    _open(screen, "settings")
    card = p.locator("#set-office-card")
    card.get_by_role("button", name="저장").click()
    expect(p.locator("#float-note")).to_contain_text("사무실 이름을 적어 주세요")
    card.get_by_label("사무실 이름").fill("  합성   세무회계  ")
    card.get_by_role("button", name="저장").click()
    expect(p.locator("#float-note")).to_contain_text("사무실 이름을 저장했습니다")
    expect(card.get_by_label("사무실 이름")).to_have_value("합성 세무회계")
    expect(card).to_contain_text("7/40")
    assert p.locator("#banner-wrap .banner").count() == 0                     # 띠가 내용을 밀지 않는다
    assert not screen.errors, screen.errors


def test_walk8_low_settings_jump_focuses_inside_and_draws_inside(screen):
    """바로 가기 '업무 비서'를 누르면 커서가 그 칸으로(바로 가기 단추에 남지 않는다), 밝힘은 안쪽 테두리."""
    p = screen.page
    _open(screen, "settings")
    p.locator(".set-jumps").get_by_role("button", name="업무 비서").click()
    p.wait_for_timeout(500)
    assert p.evaluate("document.activeElement.closest('#set-asst') !== null")
    assert p.evaluate("getComputedStyle(document.querySelector('#set-asst')).outlineOffset") == "-3px"
    assert not screen.errors, screen.errors


def test_walk8_low_ai_key_permission_error_does_not_say_delete_key(screen):
    """결제 · 권한으로 실패하면 '키가 맞지 않습니다 — 지우고 다시 등록'이 아니라 '이 키로는 쓸 수 없습니다 — 결제 · 사용 한도'."""
    p = screen.page
    _open(screen, "settings")
    p.evaluate("store.set('kafa-ai-key-test', { masked: 'sk-ant-…xxxx', ok: false, why: 'permission', msg: 'x' })")
    html = p.evaluate("claudeKeyCard({ has_key: true, masked: 'sk-ant-…xxxx', from: '등록' }, { questions: 0 }).innerText")
    assert "이 키로는 쓸 수 없습니다" in html and "결제 · 사용 한도" in html and "지우고 다시 등록" not in html
    p.evaluate("store.set('kafa-ai-key-test', { masked: 'sk-ant-…xxxx', ok: false, why: 'key', msg: 'x' })")
    html = p.evaluate("claudeKeyCard({ has_key: true, masked: 'sk-ant-…xxxx', from: '등록' }, { questions: 0 }).innerText")
    assert "키가 맞지 않습니다" in html
    p.evaluate("store.set('kafa-ai-key-test', null)")
    assert not screen.errors, screen.errors


def test_walk8_low_upload_result_close_stays_and_client_name_opens_work(screen):
    """업로드본 결과 창 [닫기]는 그 수임처 자리(건이 다 빠졌으면 작업 화면 ④ — 아홉 번째 써 보기 중간), [업로드본 목록 보기]가 따로.
    목록의 수임처 이름을 누르면 작업 화면."""
    _prepare(screen)
    _open(screen, "dapji")
    p = screen.page
    c0 = p.evaluate("S.client")
    p.get_by_role("button", name="업로드본 만들기").first.click()
    p.locator(".veil [data-make]").click()
    expect(p.locator(".veil")).to_contain_text("업로드본을 만들었습니다", timeout=20000)
    p.locator(".veil").get_by_role("button", name="닫기").click()
    route, sel = p.evaluate("[S.route, S.cSel]")
    assert route == "dapji" or (route == "work" and sel == c0)
    _go(screen, "uploads")
    p.locator("tbody tr").first.locator("td").first.get_by_role("button").click()
    _settled(screen)
    assert p.evaluate("S.route") == "work"
    assert not screen.errors, screen.errors



# ── 여덟 번째 써 보기 낮음 — 검토 뒤 고침(2026-12-27) ──

def test_walk8_low_fix_approval_tab_selects_account_and_junk_is_not_confirmed(screen):
    """승인번호 칸에서 Tab — 계정 칸 글을 골라 둔다(코드를 치면 바뀐다). 계정표에 없는 글자('826(판)지급수수료')는 Enter 로 확정하지 않는다."""
    _prepare(screen)
    _open(screen, "home")
    _go(screen, "dapji", "S.client='다온인쇄'; S.one=false")
    p = screen.page
    p.locator("tbody tr", has_text="엔에이치엔케이씨피").click()
    key = p.evaluate("S.sel")
    p.evaluate("$('d-acct').value = '(판)지급수수료'")
    ap = p.locator("#pg-box").get_by_label("승인번호(카드사 앱 · 이용내역)")
    ap.click()
    ap.press("Tab")
    assert p.evaluate("document.activeElement.id") == "d-acct"
    start, end, n = p.evaluate("(() => { const a = $('d-acct'); return [a.selectionStart, a.selectionEnd, a.value.length]; })()")
    assert start == 0 and end == n and n > 0
    p.keyboard.type("826")
    expect(p.locator("#d-acct")).to_have_value("826")
    acct = p.locator("#d-acct")
    acct.fill("826(판)지급수수료")
    acct.press("Enter")
    expect(acct).to_have_class(re.compile(r"\berr\b"))
    expect(p.locator("#d-need")).to_contain_text("계정표에 없어 저장하지 않았습니다")
    assert not p.evaluate(f"S.reviewed.has({key!r})")
    assert p.evaluate(f"S.rows.find(r => r.key === {key!r}).chosen") != "826(판)지급수수료"
    assert not screen.errors, screen.errors


def test_walk8_low_fix_first_arrow_down_stays_on_the_first_candidate(screen):
    """글자로 찾으면 첫 줄을 미리 밝히고, 첫 ↓ 는 그 첫 줄에 머문다 — '치기 → ↓ → Enter'가 둘째 후보를 넣었다."""
    _prepare(screen)
    p = screen.page
    _open(screen, "dapji")
    p.locator("button.chip", has_text="전체").click()
    box = p.locator("tbody input.acct:not([disabled])").first
    box.click()
    box.fill("복리후생")
    names = [n.split(" → ")[-1] for n in p.locator("#acpop .ao .an").all_inner_texts()]
    assert len(names) >= 2
    box.press("ArrowDown")
    expect(p.locator("#acpop .ao").first).to_have_attribute("aria-selected", "true")
    expect(p.locator("#acpop .ao").nth(1)).to_have_attribute("aria-selected", "false")
    box.press("ArrowDown")
    expect(p.locator("#acpop .ao").nth(1)).to_have_attribute("aria-selected", "true")
    box.press("ArrowUp")
    box.press("Enter")
    assert box.input_value() == names[0]
    assert not screen.errors, screen.errors


def test_walk8_low_fix_finish_does_not_draw_review_over_another_screen(screen):
    """'만드는 중…'에 다른 화면으로 가면 그 화면은 그대로 두고 결과 창만 — 전표 검토 표가 업로드본 화면 위에 그려졌다."""
    import time
    _prepare(screen)
    _open(screen, "dapji")
    p = screen.page

    def slow(route):
        time.sleep(1.5)
        route.continue_()
    p.route("**/api/finish", slow)
    p.get_by_role("button", name="업로드본 만들기").first.click()
    p.locator(".veil [data-make]").click()
    p.wait_for_timeout(200)
    p.evaluate("go('uploads')")
    expect(p.locator(".veil")).to_contain_text("업로드본을 만들었습니다", timeout=20000)
    p.wait_for_timeout(300)
    assert p.evaluate("S.route") == "uploads"
    expect(p.locator("#vh h1")).to_have_text("업로드본")
    assert not screen.errors, screen.errors


def test_walk8_low_fix_people_button_opens_people_tab_and_stops_on_cancel(screen):
    """4대보험 회사분 [사원 넣기] — 상세의 급여 맞추기 칸에서 열었어도 사원 칸으로. 저장 안 한 숫자 물음에서 취소면 그대로 머문다."""
    import json as _json
    _prepare(screen)
    _open(screen, "clients")
    _go(screen, "client", "S.cSel = '가나상사'")
    p = screen.page
    p.route("**/api/payroll-employer", lambda route: route.fulfill(status=200, content_type="application/json", body=_json.dumps({
        "ok": True, "file_name": "", "missing": [], "failed": [], "results": [{"month": "2026-11", "day": 30, "vouchers": [], "notes": [],
        "skipped": [{"kind": "health", "label": "건강", "need_people": True, "why": "사원이 없어 회사분을 넣을 계정을 정하지 못했습니다"}]}]})))
    p.locator(".cl-veil .cl-tabs [data-tab=recon]").click()
    p.locator(".cl-veil [data-panel=recon]").get_by_role("button", name="맞추기 열기").click()
    dlg = p.locator(".veil").last
    expect(dlg.locator("h2")).to_have_text("가나상사 — 급여 맞추기")
    p.wait_for_function("() => document.querySelector('.recon-f') && document.querySelector('.recon-f').children.length && !window.__reconLoading")
    dlg.locator("summary", has_text="4대보험 회사분").click()
    dlg.get_by_role("button", name="회사분 전표 만들기").click()
    people = dlg.get_by_role("button", name="사원 넣기")
    expect(people).to_be_visible()
    dlg.get_by_label("급여자료(그달 합계) 지급총액", exact=True).fill("1000")
    p.evaluate("document.querySelector('.cl-veil .cl-body').dataset.probe = '1'")
    people.click()
    ask = p.locator(".veil").last
    expect(ask.locator("h2")).to_have_text("저장하지 않은 숫자")
    p.keyboard.press("Escape")                                                # 취소 — 급여 맞추기 그대로, 상세도 다시 그리지 않는다
    p.wait_for_timeout(600)
    expect(dlg.locator("h2")).to_have_text("가나상사 — 급여 맞추기")
    assert p.evaluate("!!document.querySelector('.cl-veil .cl-body[data-probe]')")
    people.click()
    p.locator(".veil").last.get_by_role("button", name="저장하지 않고 넘어가기").click()
    expect(p.locator(".cl-veil .cl-tabs [data-tab=people]")).to_have_attribute("aria-pressed", "true")
    expect(p.locator(".cl-veil [data-panel=people]")).to_be_visible()
    assert not screen.errors, screen.errors


def test_walk8_low_fix_key_register_uses_server_why(screen, tmp_path, monkeypatch):
    """키 등록 뒤 연결 시험 결과도 [연결 시험]과 같은 갈래 — 결제 · 권한이면 '이 키로는 쓸 수 없습니다', 사용량 한도는 '키 틀림'으로 남기지 않는다."""
    import anthropic
    import httpx2 as httpx
    monkeypatch.setenv("KAFA_CLIENTS", str(tmp_path / "keyhome" / "c.yaml"))
    req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")

    def fake(cls, code):
        e = cls("x", response=httpx.Response(code, request=req), body=None)
        return SimpleNamespace(messages=SimpleNamespace(create=lambda **k: (_ for _ in ()).throw(e)))
    p = screen.page
    for cls, code, ok, why in ((anthropic.PermissionDeniedError, 403, False, "permission"), (anthropic.RateLimitError, 429, None, "busy")):
        screen.ctx.claude_client = fake(cls, code)
        _open(screen, "settings")
        p.evaluate("store.set('kafa-ai-key-test', null)")
        p.evaluate("S.toAI = true; viewSettings()")
        _settled(screen)
        if p.get_by_role("button", name="키 지우기").count():
            p.get_by_role("button", name="키 지우기").click()
            p.locator(".veil").last.get_by_role("button", name="지우기").click()
            _settled(screen)
        p.get_by_label("AI 키", exact=True).fill("sk-ant-" + "a" * 60)
        p.get_by_role("button", name="키 등록").click()
        p.wait_for_function("() => (store.get('kafa-ai-key-test', null) || {}).why")
        got = p.evaluate("store.get('kafa-ai-key-test', null)")
        assert got["ok"] is ok and got["why"] == why, got
        _settled(screen)
        card = p.locator(".card", has_text="자동으로 묻기")
        if why == "permission":
            expect(card.locator("h3")).to_contain_text("이 키로는 쓸 수 없습니다")
            expect(card).not_to_contain_text("지우고 다시 등록")
        else:
            expect(card.locator("h3")).to_contain_text("켜져 있음")
            expect(p.locator("#banner-wrap")).to_contain_text("잠시 뒤 다시 해 보세요")
    screen.ctx.claude_client = None
    from kafa.recommend import claude_auto as ca
    ca.remove_key()
    assert not screen.errors, screen.errors


def test_walk8_low_fix_schedule_notice_does_not_replace_banner_with_added_lines(screen):
    """일정 · 예약 알림 띠에 결과 줄 · 단추가 붙은 뒤 온 예약 알림은 그 띠를 덮지 않고 떠 있는 알림으로."""
    _open(screen, "uploads")
    p = screen.page
    p.evaluate("minorBanner('예약을 넣었습니다', [])")
    p.evaluate("bannerAdd('대행사 조회 결과: 합성가게 찾음')")
    p.evaluate("minorBanner('예약을 고쳤습니다', [])")
    expect(p.locator("#banner-wrap")).to_contain_text("대행사 조회 결과: 합성가게 찾음")
    expect(p.locator("#float-note")).to_contain_text("예약을 고쳤습니다")
    p.evaluate("banner()")
    p.evaluate("minorBanner('예약을 넣었습니다', [])")
    p.evaluate("minorBanner('예약을 고쳤습니다', [])")                          # 아무것도 붙지 않은 앞 예약 알림은 그대로 바꾼다
    expect(p.locator("#banner-wrap")).to_contain_text("예약을 고쳤습니다")
    expect(p.locator("#banner-wrap")).not_to_contain_text("예약을 넣었습니다")
    assert not screen.errors, screen.errors


def test_walk8_low_fix_upload_name_link_keeps_month_after_reload_and_says_so(screen):
    """업로드본 목록의 수임처 이름 — 보는 달을 바꾸면 홈과 같은 규칙으로 남기고(새로 고쳐도 그대로) 바뀐 달을 알린다."""
    _open(screen, "home")
    p = screen.page
    cur = p.evaluate("S.prog.current")
    p.evaluate("progMonthSet('2026-01', true)")
    expect(p.locator("#float-note")).to_contain_text("2026년 1월분")
    assert p.evaluate("sess.get('kafa-prog-period', '')") == "2026-01"
    p.reload()
    _settled(screen)
    assert p.evaluate("S.progPeriod") == "2026-01"
    p.evaluate(f"progMonthSet({cur!r}, false)")
    assert p.evaluate("sess.get('kafa-prog-period', null)") == ""            # 이번 차례 달은 ''(차례를 따라간다)
    assert not screen.errors, screen.errors


def test_walk9_high_entertainment_then_welfare_restores_type(screen):
    """접대비(813)를 골라 유형이 '일반'이 된 건을 복리후생비로 다시 고르면 바꾸기 전 유형으로 돌아오고 알린다. 직접 고른 일반은 그대로."""
    _prepare(screen)
    _open(screen, "home")
    _go(screen, "dapji", "S.client='가나상사'; S.one=true; S.chip='all'")
    p = screen.page
    names = p.evaluate("""(() => { const all = S.accounts.map((a) => a.name || a);
      return [all.find((n) => String(n).includes('접대비') && String(n).startsWith('(판)')), all.find((n) => String(n).includes('복리후생비') && String(n).startsWith('(판)'))]; })()""")
    # 세액 있는 건 — 세액 없는 카과는 계정 규칙이 없어도 일반(DED-008)이라 돌리지 않는다(아래, 반박 검토 뒤 고침)
    k = p.evaluate("visible().find((r) => !r.exclude && amountNum(r.vat) > 0).key")
    p.evaluate(f"""(() => {{ S.sel = {k!r}; const r = S.rows.find((x) => x.key === {k!r}); setField(r, 'type_chosen', '카과');
      setField(r, 'chosen', {names[0]!r}); renderDapji(); }})()""")
    p.wait_for_function("(k) => S.rows.find((r) => r.key === k).type_chosen === '일반'", arg=k)
    p.evaluate(f"(() => {{ const r = S.rows.find((x) => x.key === {k!r}); setField(r, 'chosen', {names[1]!r}); }})()")
    p.wait_for_function("(k) => S.rows.find((r) => r.key === k).type_chosen === '카과'", arg=k)
    expect(p.locator("#float-note")).to_contain_text("공제 계정이라 유형을 카과로 되돌렸습니다")
    expect(p.locator('.detail .seg button[data-t="카과"]')).to_have_attribute("aria-pressed", "true")
    # 담당자가 직접 일반을 고른 건은 그대로
    p.evaluate(f"""(() => {{ const r = S.rows.find((x) => x.key === {k!r}); setField(r, 'chosen', {names[0]!r});
      setField(r, 'type_chosen', '일반'); setField(r, 'chosen', {names[1]!r}); }})()""")
    assert p.evaluate("(k) => S.rows.find((r) => r.key === k).type_chosen", k) == "일반"
    assert p.evaluate("(k) => S.rows.find((r) => r.key === k).type_prev", k) == p.evaluate("S.typeMine")
    # 세액 없는 건 — 공제 계정으로 다시 골라도 일반 그대로, 까닭을 말한다
    z = p.evaluate("(S.rows.find((r) => r.client === '가나상사' && !r.exclude && !amountBlank(r) && amountNum(r.vat) === 0 && amountNum(r.total) > 0) || {}).key")
    assert z
    p.evaluate(f"""(() => {{ S.sel = {z!r}; const r = S.rows.find((x) => x.key === {z!r}); r.type_prev = '카과'; r.type_chosen = '일반';
      setField(r, 'chosen', {names[1]!r}); }})()""")
    assert p.evaluate("(k) => S.rows.find((r) => r.key === k).type_chosen", z) == "일반"
    expect(p.locator("#float-note")).to_contain_text("세액이 없어 유형은 '일반' 그대로 둡니다")
    p.evaluate("saveNow()")
    p.wait_for_function("() => !S.dirty.size && !S.saving")
    assert not screen.errors, screen.errors


def test_walk9_high_exempt_with_tax_asks_and_zeroes_only_on_click(screen):
    """세액 있는 건을 카면으로 — 띠가 묻고, [세액 0으로 올리기]를 눌러야 세액 0. 업로드본 확인 창은 남은 건을 센다."""
    _prepare(screen)
    _open(screen, "home")
    _go(screen, "dapji", "S.client='가나상사'; S.one=true; S.chip='all'")
    p = screen.page
    k = p.evaluate("(S.rows.find((r) => r.client === '가나상사' && !r.exclude && !r.gen_vat && amountNum(r.vat) > 0) || {}).key")
    assert k
    vat = p.evaluate("(k) => S.rows.find((r) => r.key === k).vat", k)
    p.evaluate(f"(() => {{ S.sel = {k!r}; renderDapji(); }})()")
    p.locator('.detail .seg button[data-t="카면"]').click()
    # 상세 상자가 같은 말 · 단추를 보이면 띠는 띄우지 않는다(열한 번째 써 보기 낮음: 띠와 상자가 같은 말을 했다)
    expect(p.locator("#d-zero")).to_contain_text("면세 물품만이면")
    expect(p.locator("#banner-wrap")).not_to_contain_text("면세 물품만이면")
    p.evaluate("saveNow()")
    p.wait_for_function("() => !S.dirty.size && !S.saving")
    assert p.evaluate("(k) => S.rows.find((r) => r.key === k).vat", k) == vat      # 저절로 바꾸지 않는다
    p.evaluate("setTimeout(() => doFinish(null, '가나상사'), 0)")
    expect(p.locator(".veil [data-taxedex]")).to_contain_text("카면인데 세액이 있는 건 1건")
    p.locator(".veil").last.get_by_role("button", name="취소").click()
    p.locator("#d-zero").get_by_role("button", name="세액 0으로 올리기").click()
    p.wait_for_function("(k) => S.rows.find((r) => r.key === k).vat === '0'", arg=k)
    expect(p.locator("#d-zero")).to_contain_text("세액 0원으로 올립니다")
    expect(p.locator("#banner-wrap")).to_contain_text("세액을 0원으로 했습니다")
    p.locator("#d-zero").get_by_role("button", name="세액 되돌리기").click()
    p.wait_for_function("([k, v]) => S.rows.find((r) => r.key === k).vat === v", arg=[k, vat])
    assert not screen.errors, screen.errors


def test_walk9_review_fix_zero_vat_waits_for_server_and_old_sheet_keeps_it(screen):
    """[세액 0으로 올리기] — 서버가 받아 금액을 돌려준 뒤에만 '세액 0원으로 올립니다'. 받지 않으면 그 전 그대로 두고 알린다.
    이번 고침 전에 만든 전표 검토(숨김 칸 없음)도 저장하며 칸을 더해 그대로 된다(반박 검토)."""
    import json as _json

    import openpyxl
    from kafa.desk import PREV_COL, ZERO_COL, find_sheet
    from kafa.screen import server
    _prepare(screen)
    sheet = find_sheet(server._paths(screen.ctx))
    wb = openpyxl.load_workbook(sheet)
    ws = wb.active
    for name in (ZERO_COL, PREV_COL):
        ws.delete_cols(next(c.column for c in ws[1] if c.value == name))
    wb.save(sheet)
    server._WB_CACHE.clear()
    _open(screen, "home")
    _go(screen, "dapji", "S.client='가나상사'; S.one=true; S.chip='all'")
    p = screen.page
    k = p.evaluate("(S.rows.find((r) => r.client === '가나상사' && !r.exclude && !r.gen_vat && amountNum(r.vat) > 0) || {}).key")
    assert k
    vat = p.evaluate("(k) => S.rows.find((r) => r.key === k).vat", k)
    p.evaluate(f"(() => {{ S.sel = {k!r}; renderDapji(); }})()")
    p.locator('.detail .seg button[data-t="카면"]').click()
    p.evaluate("saveNow()")
    p.wait_for_function("() => !S.dirty.size && !S.saving")
    # 서버가 금액을 돌려주지 않은 저장 — 화면은 세액 그대로 · 다시 묻고 · 알린다
    p.route("**/api/save", lambda route: route.fulfill(status=200, content_type="application/json",
                                                     body=_json.dumps({"ok": True, "errors": [], "saved": 1, "names": {}, "amounts": {}})))
    p.locator("#d-zero").get_by_role("button", name="세액 0으로 올리기").click()
    expect(p.locator("#d-zero")).not_to_contain_text("세액 0원으로 올립니다")
    p.evaluate("saveNow()")
    p.wait_for_function("() => !S.dirty.size && !S.saving")
    expect(p.locator("#banner-wrap")).to_contain_text("세액을 0원으로 바꾸지 못했습니다")
    expect(p.locator("#d-zero").get_by_role("button", name="세액 0으로 올리기")).to_be_visible()
    assert p.evaluate("(k) => { const r = S.rows.find((x) => x.key === k); return [r.vat, !!r.zero_vat, r.zeroPending]; }", k) == [vat, False, 0]
    p.unroute("**/api/save")
    # 예전 전표 검토라도 서버가 칸을 더해 받아들인다
    p.locator("#d-zero").get_by_role("button", name="세액 0으로 올리기").click()
    p.wait_for_function("(k) => S.rows.find((r) => r.key === k).vat === '0'", arg=k)
    expect(p.locator("#d-zero")).to_contain_text("세액 0원으로 올립니다")
    assert next(r for r in server.sheet_state(screen.ctx)["rows"] if r["key"] == k)["zero_vat"] == vat
    assert not screen.errors, screen.errors


# ── 아홉 번째 — 중간 화면 · 낮음 반박 검토 뒤 고침 ──

def test_walk9_review2_hint_and_vat_words(screen):
    """찾은 가게 추천은 지난번 · 이번 전표 검토를 따로, 부가세 줄의 확인 안 함 달은 한 곳일 때만 달로."""
    _open(screen, "home")
    p = screen.page
    h = {"name": "(판)소모품비", "count": 3, "total": 3, "now": 2, "now_total": 2, "past": 1, "past_total": 1}
    assert p.evaluate("(h) => hintCounts(h)", h) == "지난번 1건 · 이번 전표 검토 2건 모두 '(판)소모품비'로 처리했습니다"
    assert p.evaluate("(h) => hintCounts(h)", {**h, "now": 0, "now_total": 0, "past": 3, "past_total": 3}) == "지난번 이 가게 3건을 모두 '(판)소모품비'로 처리했습니다"
    assert p.evaluate("(h) => hintCounts(h)", {**h, "now": 3, "now_total": 3, "past": 0, "past_total": 0}) == "이번 전표 검토에서 이 가게를 '(판)소모품비'로 확정했습니다"
    assert p.evaluate("(g) => vatSkipWords(g)", {"skip_months": [], "skip_kinds": ["before", "after"]}) == "(kafa 쓰기 전 달 · 해지 뒤 달은 빼고)"
    assert "10월" in p.evaluate("(g) => vatSkipWords(g)", {"skip_months": ["2026-10"], "skip_kinds": ["before"]})
    assert not screen.errors, screen.errors


def test_walk9_review2_account_focus_is_for_its_own_client(screen):
    """전표 검토에서 추가한 계정 코드가 다른 수임처 계정표의 같은 코드 줄을 밝히지 않는다."""
    _open(screen, "home")
    p = screen.page
    p.evaluate("S.acctFocus = { client: '다른곳', code: '101', at: Date.now() }; S.clOpenTab = { client: '가나상사', tab: 'accounts' }; openClient('가나상사')")
    _settled(screen)
    p.wait_for_function("() => document.querySelectorAll('.wgrid tbody tr').length > 0")
    p.wait_for_timeout(200)
    expect(p.locator(".wgrid tr.just-added")).to_have_count(0)
    assert p.evaluate("S.acctFocus") is None
    assert not screen.errors, screen.errors


def test_walk9_review2_unmatched_orders_say_why_and_employer_hint(screen):
    """주문내역 — 맞지 않은 까닭을 건마다('이 달' 없이). 4대보험 회사분 — 일부만 만든 달에도 건강보험 덧말."""
    import json as _json
    _prepare(screen)
    _open(screen, "home")
    p = screen.page
    res = {"client": "가나상사", "how": "글", "orders": 2, "cards": 1, "matched": [], "ambiguous": [], "unmatched": 2,
           "unmatched_orders": [{"date": "2026-11-03", "amount": 7000, "merchant": "가짜가게", "product": "", "app": "", "order_no": "", "why": "far", "days": 10},
                                {"date": "2026-11-04", "amount": 5000, "merchant": "가짜가게", "product": "", "app": "", "order_no": "", "why": "none"}],
           "unmatched_apps": {}, "unmatched_other_app": 0, "unmatched_why": {"far": 1, "none": 1}, "max_days": 2,
           "card_apps": ["네이버페이"], "missing": 0, "missing_cards": []}
    p.route("**/api/pg-orders-preview", lambda route: route.fulfill(status=200, content_type="application/json", body=_json.dumps(res)))
    p.evaluate("ordersDialog('가나상사', null)")
    dlg = p.locator(".veil").last
    dlg.get_by_label("복사한 주문내역 붙여넣기").fill("2026.11.03 가짜가게 7,000원")
    dlg.get_by_role("button", name="맞춰 보기").click()
    summ = dlg.locator("summary", has_text="카드 결제와 맞지 않은 주문 2건")
    expect(summ).to_contain_text("1건은 같은 금액 결제가 없습니다")
    expect(summ).to_contain_text("1건은 같은 금액 결제가 있지만 날짜가 2일 넘게 떨어져 있습니다")
    expect(summ).not_to_contain_text("이 달")
    summ.click()
    expect(dlg).to_contain_text("같은 금액 결제가 10일 떨어져 있음")
    p.keyboard.press("Escape")
    p.evaluate("document.querySelectorAll('.veil').forEach((v) => v.remove())")
    p.route("**/api/payroll-employer", lambda route: route.fulfill(status=200, content_type="application/json", body=_json.dumps({
        "ok": True, "file_name": "", "missing": [], "failed": [], "results": [{"month": "2026-11", "day": 30, "notes": [],
        "vouchers": [{"kind": "pension", "label": "국민연금", "lines": [{"side": "차변", "code": "817", "account": "세금과공과", "trade_code": "", "trade": "", "memo": "", "amount": 1000},
                                                                      {"side": "대변", "code": "253", "account": "미지급금", "trade_code": "", "trade": "", "memo": "", "amount": 1000}]}],
        "skipped": [{"kind": "health", "label": "건강보험", "need_employee": True, "why": "근로자분이 없습니다 — 위 급여자료의 공제 칸이나 일반전표 예수금 칸을 넣어 주세요",
                     "hint": "건강보험은 건강 · 장기요양 둘 다 필요"}]}]})))
    _go(screen, "client", "S.cSel = '가나상사'")
    p.locator(".cl-veil .cl-tabs [data-tab=recon]").click()
    p.locator(".cl-veil [data-panel=recon]").get_by_role("button", name="맞추기 열기").click()
    emp = p.locator(".veil").last
    p.wait_for_function("() => document.querySelector('.recon-f') && document.querySelector('.recon-f').children.length && !window.__reconLoading")
    emp.locator("summary", has_text="4대보험 회사분").click()
    emp.get_by_role("button", name="회사분 전표 만들기").click()
    expect(emp.locator(".note", has_text="만들지 않음")).to_contain_text("건강 · 장기요양 둘 다 필요")
    assert not screen.errors, screen.errors


def test_walk9_review2_pg_file_guess_note_and_app_order_pointer(screen):
    """파일로 한꺼번에 — 파일 이름과 카드가 다르면 그렇게 말하고, 간편결제가 전표 검토에 아직 없으면 '처리하기를 한 뒤'."""
    import json as _json
    _open(screen, "home")
    p = screen.page
    st = {"file": "(주)하나_11월.xlsx", "kind": "카드사 이용내역", "rows": 3, "client": "", "guess": "",
          "guess_note": "파일 이름은 '(주)하나' 같은데 카드는 '새봄식당' 것입니다 — 어느 수임처 파일인지 골라 주세요.",
          "targets": [], "no_approval": [], "app_order": [{"site": "네이버페이", "count": 2}], "app_order_in_sheet": 0,
          "result": "", "running": False, "message": "", "labels": {}, "ready": True, "automation": False, "files": [], "linked": 0}
    p.route("**/api/pg-file", lambda route: route.fulfill(status=200, content_type="application/json", body=_json.dumps(st)))
    _go(screen, "pg", "S.pgTab = 'file'")
    expect(p.locator(".pg-guess-note")).to_contain_text("어느 수임처 파일인지 골라 주세요")
    note = p.locator(".pg-app-order")
    expect(note).to_contain_text("간편결제 2건(네이버페이)은 카드번호로 조회할 수 없습니다 — 처리하기를 한 뒤 [수임처에 확인 요청]에서 물어볼 수 있습니다")
    expect(note.get_by_role("button", name="수임처에 확인 요청")).to_have_count(0)
    assert not screen.errors, screen.errors


# ── 열 번째 써 보기 — 높음 ──

def _partial_copy(src, dest, new):
    """넣어 둔 파일에 새 거래를 덧붙인 사본(일부만 겹친 파일) — 합성 값만."""
    wb = openpyxl.load_workbook(src)
    ws = wb.active
    head = [c.value for c in ws[1]]
    last = [c.value for c in ws[ws.max_row]]
    for i, (vendor, bizno, total) in enumerate(new):
        row = list(last)
        row[head.index("거래처")] = vendor
        row[head.index("사업자등록번호")] = bizno
        row[head.index("합계")] = total
        row[head.index("일자")] = f"11-{27 + i:02d}"
        ws.append(row)
    dest.parent.mkdir(parents=True, exist_ok=True)
    wb.save(dest)


def test_walk10_high_partial_overlap_puts_new_trades_by_default(screen, tmp_path):
    """일부만 겹친 파일 — 창이 새 거래 수 · 이름을 말하고 기본 단추는 [넣기(새 거래 N건만 들어갑니다)]. 넣지 않기를 고르면 알림이 빠진 새 거래 수를."""
    _open(screen, "clients")
    p = screen.page
    folder = screen.base / "1_받은자료" / "다온인쇄"
    src = next(folder.glob("*.xlsx"))
    two = tmp_path / "a" / "다온인쇄_11월_2차.xlsx"
    _partial_copy(src, two, [("가상주유소", "444-44-44445", 55000), ("가상약국", "555-55-55554", 5500)])
    _go(screen, "client", "S.cSel = '다온인쇄'")
    sec = p.locator(".cl-veil section.card", has=p.locator("h3", has_text=re.compile(r"^받은자료")))
    sec.locator("input[type=file]").first.set_input_files(str(two))
    ask = p.locator(".veil").last
    expect(ask).to_contain_text("새 거래 2건: 가상주유소 · 가상약국")
    put = ask.get_by_role("button", name="넣기(새 거래 2건만 들어갑니다)")
    expect(put).to_be_focused()
    p.keyboard.press("Enter")
    expect(p.locator("#banner-wrap")).to_contain_text("넣었습니다")
    assert len(list(folder.glob("*.xlsx"))) == 2
    # 또 일부만 겹친 파일 — 이번엔 넣지 않기를 고른다
    three = tmp_path / "b" / "다온인쇄_11월_3차.xlsx"
    _partial_copy(src, three, [("가상철물", "666-66-66663", 33000)])
    sec.locator("input[type=file]").first.set_input_files(str(three))
    ask = p.locator(".veil").last
    expect(ask).to_contain_text("새 거래 1건: 가상철물")
    ask.get_by_role("button", name="넣지 않기").click()
    expect(p.locator("#banner-wrap")).to_contain_text("새 거래 1건도 넣지 않았습니다")
    assert len(list(folder.glob("*.xlsx"))) == 2
    # 모두 겹치면 예전처럼 [넣지 않기]가 기본
    sec.locator("input[type=file]").first.set_input_files(str(two))
    ask = p.locator(".veil").last
    expect(ask).to_contain_text("모든 거래가 이미 있습니다")
    expect(ask.get_by_role("button", name="넣지 않기")).to_be_focused()
    expect(ask).not_to_contain_text("새 거래")
    p.keyboard.press("Escape")
    assert not screen.errors, screen.errors


def test_walk10_high_cleared_account_is_saved_in_detail_and_table(screen):
    """계정 칸을 비우고 떠나면 비운 것을 저장 — 확정 표시를 떼서 '계정 없음', 코드 표시도 지우고 저장 줄에 '계정을 비웠습니다'.
    change 가 오지 않는 길(칸 값이 바뀐 채 떠남)에서도. 업로드본 확인 창은 빈 계정으로 센다. 표로 보기도 같다."""
    from kafa.screen import server
    _prepare(screen)
    _open(screen, "home")
    _go(screen, "dapji", "S.client='가나상사'; S.one=true; S.chip='all'")
    p = screen.page
    k = p.evaluate("(S.rows.find((r) => r.client === '가나상사' && !r.exclude && r.chosen && codeOfName(r.client, r.chosen)) || {}).key")
    assert k
    p.evaluate(f"(() => {{ S.sel = {k!r}; S.reviewed.add({k!r}); saveReviewed(); renderDapji(); }})()")
    a = p.locator("#d-acct")
    orig = p.evaluate("(k) => S.rows.find((r) => r.key === k).chosen", k)
    expect(p.locator("#d-code")).not_to_have_text("")
    a.click()
    p.keyboard.press("Control+a"); p.keyboard.press("Backspace")
    # 써 보기에서 본 모양 — 칸은 비었는데 change 가 오지 않는다
    p.evaluate("$('d-acct').addEventListener('change', (e) => e.stopImmediatePropagation(), true)")
    p.keyboard.press("Tab")
    p.wait_for_function("(k) => S.rows.find((r) => r.key === k).chosen === '' && !S.dirty.size && !S.saving", arg=k)
    expect(p.locator("#d-code")).to_have_text("")
    assert p.evaluate("(k) => rowState(S.rows.find((r) => r.key === k))", k) == "pick"
    expect(p.locator("#save")).to_contain_text("계정을 비웠습니다")
    assert next(r for r in server.sheet_state(screen.ctx)["rows"] if r["key"] == k)["chosen"] == ""
    # 업로드본 확인 창 — 빈 계정 경고에 센다
    blank0 = p.evaluate("S.rows.filter((r) => r.client === '가나상사' && !r.exclude && !r.chosen).length")
    p.evaluate("setTimeout(() => doFinish(null, '가나상사'), 0)")
    expect(p.locator(".veil .warnbox").first).to_contain_text(f"계정이 비어 있는 {blank0}건")
    p.locator(".veil").last.get_by_role("button", name="취소").click()
    # 계정 칸의 숫자 하나 + Enter(유형 바꾸기)는 계정을 비우지 않는다
    k2 = p.evaluate(f"(visible().find((r) => !r.exclude && r.key !== {k!r}) || {{}}).key")
    assert k2
    p.evaluate(f"(() => {{ const r = S.rows.find((x) => x.key === {k2!r}); if (!r.chosen) setField(r, 'chosen', {orig!r}); S.sel = {k2!r}; renderDapji(); }})()")
    p.wait_for_function("() => !S.dirty.size && !S.saving")
    was = p.evaluate("(k) => S.rows.find((r) => r.key === k).chosen", k2)
    assert was
    a.click(); a.fill("2"); p.keyboard.press("Enter")
    expect(a).to_have_value(was)
    p.keyboard.press("Tab")
    p.wait_for_function("() => !S.dirty.size && !S.saving")
    assert p.evaluate("(k) => S.rows.find((r) => r.key === k).chosen", k2) == was
    # 표로 보기
    _go(screen, "dapji", "S.client='가나상사'; S.one=false; S.chip='all'")
    k3 = p.evaluate("(visible().find((r) => !r.exclude && r.chosen) || {}).key")
    assert k3
    cell = p.locator(f'tr[data-key="{k3}"] input.acct')
    cell.click()
    p.keyboard.press("Control+a"); p.keyboard.press("Backspace")
    p.evaluate(f"document.querySelector('tr[data-key=\"{k3}\"] input.acct').addEventListener('change', (e) => e.stopImmediatePropagation(), true)")
    p.keyboard.press("Tab")
    p.wait_for_function("(k) => S.rows.find((r) => r.key === k).chosen === '' && !S.dirty.size && !S.saving", arg=k3)
    assert next(r for r in server.sheet_state(screen.ctx)["rows"] if r["key"] == k3)["chosen"] == ""
    assert not screen.errors, screen.errors


def test_walk10_high_foreign_upload_is_red_and_not_counted(screen):
    """합쳤다가 되살린 곳의 업로드본을 돌려보내지 못했으면 — 업로드본 목록 · 보드에 빨갛게 '○○에서 합쳐 옴 — 올리지 마세요', '모두 올리기' 셈에서 뺀다.
    합친 뒤 알림은 되살리면 무엇이 돌아오고 무엇이 남는지 그대로."""
    import json as _json
    _open(screen, "home")
    p = screen.page
    per = p.evaluate("S.progPeriod || S.prog.period")
    up = screen.base / "4_업로드본" / "다온인쇄" / per
    up.mkdir(parents=True, exist_ok=True)
    (up / "다온인쇄_11월_upload.xls").write_bytes(b"x")
    (up / "가나물산_11월_upload.xls").write_bytes(b"x")
    state = screen.base / "_내부" / "다온인쇄" / "_state"
    state.mkdir(parents=True, exist_ok=True)
    (state / "upload_foreign.json").write_text(_json.dumps({f"{per}/가나물산_11월_upload.xls": {"from": "가나물산"}}, ensure_ascii=False), encoding="utf-8")
    _go(screen, "uploads")
    row = p.locator("tr", has_text="가나물산_11월_upload.xls")
    expect(row.locator("[data-foreign]")).to_have_text("가나물산에서 합쳐 옴 — 올리지 마세요")
    expect(row.get_by_role("button", name="올렸음 표시")).to_have_count(0)
    expect(p.locator("#view")).not_to_contain_text("모두 올리세요")
    _go(screen, "home")
    card = p.locator('.bcard[data-client="다온인쇄"]')
    expect(card.locator("[data-foreign]")).to_contain_text("가나물산에서 합쳐 온 업로드본 1개 — 올리지 마세요")
    expect(card).not_to_contain_text("모두 위하고에 올리기")
    words = p.evaluate("mergeUndoWords('가나물산', '다온인쇄', { upload_files: 1, inbox_files: 1, history: 7, undo_back: ['이름 · 기본 정보 · 처리 기준', '계정과목'] })")
    # 돌아오는 것은 기록대로(계정과목 등 — 반박 검토 낮음: '…만'이라 해 빠졌다), 같은 이름이 있으면 표시만 남는다는 것도
    assert words == ("합치기는 모두 되돌릴 수 없습니다 — 휴지통에서 '가나물산'을 되살리면 이름 · 기본 정보 · 처리 기준 · 계정과목 · 업로드본 1개가 "
                     "'가나물산'으로 돌아오고, 받은자료 1개 · 처리 이력 7건은 '다온인쇄'에 남습니다. "
                     "업로드본은 '가나물산'에 같은 이름 파일이 있으면 '다온인쇄'에 '올리지 마세요' 표시만 남깁니다.")
    assert not screen.errors, screen.errors


def test_walk10_review_type_digit_keeps_account_filled_without_redraw(screen):
    """계정 칸의 숫자 하나 + Enter(유형 바꾸기) — 다시 그리지 않고 채운 계정(표 · 업로드 제외 풀기)이어도 그 계정을 지우지 않는다(반박 검토 높음)."""
    from kafa.screen import server
    _prepare(screen)
    _open(screen, "home")
    _go(screen, "dapji", "S.client='가나상사'; S.one=true; S.chip='all'")
    p = screen.page
    k = p.evaluate("(S.rows.find((r) => r.client === '가나상사' && !r.exclude && r.chosen && codeOfName(r.client, r.chosen)) || {}).key")
    assert k
    name = p.evaluate("(k) => S.rows.find((r) => r.key === k).chosen", k)
    p.evaluate(f"(() => {{ const r = S.rows.find((x) => x.key === {k!r}); setField(r, 'chosen', ''); S.sel = {k!r}; renderDapji(); }})()")
    p.wait_for_function("() => !S.dirty.size && !S.saving")
    a = p.locator("#d-acct")
    expect(a).to_have_value("")
    # 다시 그리지 않고 계정을 채운다(표에서 고른 것처럼 — 커서는 상세 칸 밖) — 상세 칸은 syncDetail 로 값만 바뀐다
    p.evaluate(f"(() => {{ document.activeElement && document.activeElement.blur(); const r = S.rows.find((x) => x.key === {k!r}); setField(r, 'chosen', {name!r}); }})()")
    p.wait_for_function("() => !S.dirty.size && !S.saving")
    expect(a).to_have_value(name)
    a.click(); a.fill("2"); p.keyboard.press("Enter")
    expect(a).to_have_value(name)
    p.keyboard.press("Tab")
    p.wait_for_function("() => !S.dirty.size && !S.saving")
    assert p.evaluate("(k) => S.rows.find((r) => r.key === k).chosen", k) == name
    assert next(r for r in server.sheet_state(screen.ctx)["rows"] if r["key"] == k)["chosen"] == name
    assert not screen.errors, screen.errors


def test_walk10_review_cleared_confirmed_row_stays_in_done_chip(screen):
    """'확정' 칩에서 확정한 줄의 계정을 비워도 고치던 줄이 목록에서 사라지지 않는다(반박 검토 낮음)."""
    _prepare(screen)
    _open(screen, "home")
    _go(screen, "dapji", "S.client='가나상사'; S.one=false; S.chip='all'")
    p = screen.page
    k = p.evaluate("(visible().find((r) => !r.exclude && r.chosen) || {}).key")
    assert k
    p.evaluate(f"(() => {{ S.reviewed.add({k!r}); saveReviewed(); S.chip = 'done'; S.sel = {k!r}; renderDapji(); }})()")
    assert p.evaluate(f"visible().some((r) => r.key === {k!r})")
    p.evaluate(f"(() => {{ setField(S.rows.find((x) => x.key === {k!r}), 'chosen', ''); renderDapji(); }})()")
    p.wait_for_function("() => !S.dirty.size && !S.saving")
    assert p.evaluate(f"visible().some((r) => r.key === {k!r})")
    expect(p.locator(f'tr[data-key="{k}"]')).to_have_count(1)
    assert not screen.errors, screen.errors


def test_walk10_review_personal_card_other_client_defaults_to_skip(screen):
    """개인카드 미리보기 — 대부분 다른 수임처 자료와 겹치면 [넣지 않기]가 기본(넣기 창과 같게, 반박 검토 중간)."""
    _open(screen, "home")
    p = screen.page
    p.evaluate("""(() => {
      window._realApi = api;
      api = async (path, body) => path === '/api/personal-card' && body && body.preview
        ? { ok: true, rows: 30, cancels: 0, total: '300000', months: ['2026-11'], ocr: false, pages: 0, sample: [],
            duplicate: { rows: 30, new: 5, new_names: ['가상가게'], other_any: true, other_client: true,
                         found: [{ kind: 'done', client: '가나상사', rows: 25 }] } }
        : window._realApi(path, body);
      window._pc = putPersonalCard('다온인쇄', new File(['x'], '이용내역.xlsx'));
    })()""")
    box = p.locator(".veil").last
    expect(box).to_contain_text("대부분 다른 수임처 자료에 있는 거래입니다")
    expect(box.get_by_role("button", name="넣지 않기")).to_be_focused()
    p.keyboard.press("Enter")
    expect(p.locator("#banner-wrap")).to_contain_text("새 거래 5건도 넣지 않았습니다")
    p.evaluate("() => { api = window._realApi; }")
    assert not screen.errors, screen.errors
