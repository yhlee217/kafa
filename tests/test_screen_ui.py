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
    for route in ("home", "intake", "dapji", "pg", "uploads", "clients", "claude"):
        _go(screen, route)
        _assert_not_broken(screen, route)
    _go(screen, "client", "S.cSel = '가나상사'")
    _assert_not_broken(screen, "client")
    expect(screen.page.locator("#vh h1")).to_have_text("가나상사")


def test_prepare_button_opens_the_review(screen):
    _open(screen, "home")
    screen.page.get_by_role("button", name="처리하기").first.click()
    expect(screen.page.locator("#banner-wrap")).to_contain_text("처리했습니다", timeout=20000)
    assert screen.page.evaluate("S.route") == "dapji" and screen.page.locator("tbody tr").count() > 0


def test_review_sort_search_confirm_and_bulk(screen):
    _prepare(screen)
    _open(screen, "dapji")
    p = screen.page
    p.locator("button.chip", has_text="전체").click()
    rows = p.evaluate("S.rows.length")
    assert p.locator("tbody tr").count() == rows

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

    # 찾기 → 보이는 건만 업로드 제외 → '업로드 제외' 보기에서 풀기
    p.locator("#gfind").fill("다온")
    p.wait_for_function("() => visible().length > 0 && visible().every(r => r.client === '다온인쇄')")
    n = p.evaluate("visible().filter(r => !r.exclude).length")
    p.locator(".bulk button", has_text="업로드 제외").click()
    p.locator(".veil .btn-pri").click()
    assert p.evaluate("visible().every(r => r.exclude)")
    expect(p.locator("#save")).to_contain_text("저장됨")
    assert _sheet_cells(screen, "올리지 않음").count("예") == n
    p.locator("button.chip", has_text="업로드 제외").click()
    p.locator(".bulk button", has_text="풀기").click()
    p.locator(".veil .btn-pri").click()
    expect(p.locator("#save")).to_contain_text("저장됨")
    assert _sheet_cells(screen, "올리지 않음").count("예") == 0

    # 거름 지우기 → 일괄 확정 단추는 'N건 확정'(위하고 · 규칙 분류도 확정하므로 '추천'을 붙이지 않는다) → 계정 바꾸기(보이는 건만)
    p.locator("button.chip", has_text="전체").click()
    p.locator(".bulk button", has_text="거름 지우기").click()
    label = p.locator(".bulk button.btn-pri").inner_text()
    assert label.endswith("건 확정") and "추천" not in label
    p.locator("#gfind").fill("가나")
    p.wait_for_function("() => visible().length > 0 && visible().every(r => r.client === '가나상사')")
    p.locator(".bulk button", has_text="계정 바꾸기").click()
    p.locator("#bulk-acct").fill("(판)도서인쇄비")
    p.locator(".veil .btn-pri").click()
    assert p.evaluate("visible().every(r => r.chosen === '(판)도서인쇄비' && rowState(r) === 'done')")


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
    p.get_by_role("button", name="업로드본 만들기").first.click()
    p.locator(".veil .btn-pri").click()                                      # '그대로 만들기' 또는 '만들기'
    expect(p.locator(".veil")).to_contain_text("업로드본을 만들었습니다", timeout=20000)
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
    expect(p.locator("#banner-wrap")).to_contain_text("다시 만들었습니다")
    assert (screen.base / "1_받은자료" / "가나상사").is_dir()

    _go(screen, "client", "S.cSel = '다온인쇄'")
    p.locator("input[type=file][multiple]").set_input_files(str(again))      # '처리 전 파일'의 파일 넣기
    expect(p.locator(".veil")).to_contain_text("이미 있는 자료와 겹칩니다")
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
    p.get_by_role("button", name="계정 추가").click()
    p.get_by_label("계정 이름").fill("촬영비")
    p.get_by_label("계정 코드").fill("810")
    p.locator(".veil .btn-pri").click()
    expect(p.locator("#banner-wrap")).to_contain_text("추가했습니다")
    expect(p.locator("section.card", has_text="직접 추가한 계정")).to_contain_text("810 · (판)촬영비")
    _go(screen, "dapji")
    p.locator("button.chip", has_text="전체").click()
    for client, has in (("가나상사", True), ("다온인쇄", False)):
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
    # 줄 사이 구분선 · 작은 글씨 — 기본 목록처럼 크지 않게
    look = p.evaluate("(() => { const o = document.querySelector('#acpop .ao'); const cs = getComputedStyle(o);"
                      " return [cs.borderBottomStyle, parseFloat(cs.fontSize), o.getBoundingClientRect().height]; })()")
    assert look[0] == "solid" and look[1] <= 14 and look[2] <= 32
    box.fill("복리후생")
    names = p.locator("#acpop .ao .an").all_inner_texts()
    assert names and all("복리후생" in n for n in names)
    box.press("ArrowDown")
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
    s.ctx.updater = Fake()
    s.ctx.code_version = {"commit": "abc1234", "date": "2026-12-06"}
    s.ctx.update_latest = Fake().check()
    s.ctx.restart = lambda: restarted.append(1)
    return Fake, restarted


def test_updates_itself_when_idle_and_waits_while_working(screen):
    fake, restarted = _fake_updates(screen)
    p = screen.page
    _open(screen, "home")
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
    _open(screen, "accounts")
    p = screen.page
    expect(p.locator("#vh h1")).to_have_text("계정과목")
    p.get_by_label("계정 찾기").fill("복리후생")
    expect(p.locator(".acct-t tbody")).to_contain_text("(판)복리후생비")
    p.locator(".chips button", has_text="판관비").click()
    codes = p.eval_on_selector_all(".acct-t tbody tr", "rs => rs.map(r => r.dataset.code)")
    assert codes and all(c.startswith("8") for c in codes)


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
    """홈(시안 B): 급한 것부터 할 일 목록 · 진행 요약 · 다가오는 신고, '수임처별로 보기'는 진행표(시안 A)."""
    _prepare(screen)
    _open(screen, "home")
    p = screen.page
    expect(p.locator("#vh h1")).to_have_text("오늘 할 일")
    p.locator(".todo-side select").select_option("2026-11")                  # 가짜 자료의 달
    todo = p.locator(".todo-card")
    expect(todo).to_contain_text("가나상사 — 계정 없음")
    expect(p.locator(".todo-side", has_text="다가오는 신고")).to_contain_text("원천세")
    expect(todo).to_contain_text("부가세")                                       # 다음 부가세 신고 준비
    p.get_by_role("button", name="수임처별로 보기").first.click()
    table = p.locator(".veil .prog-t")
    expect(table).to_contain_text("전표 검토 — 계정 없음")
    assert table.locator(".mo").count() >= 3                                   # 신고에 들어가는 달 칸
    assert table.locator("input[type=checkbox]").first.is_disabled()        # 업로드본 전에는 표시할 수 없다
    table.get_by_role("button", name="전표 검토").first.click()
    expect(p.locator("#vh h1")).to_have_text("전표 검토")


def test_home_marks_uploaded_clients_done(screen):
    from kafa.desk import finish
    _prepare(screen)
    finish(screen.base)                                                       # 업로드본까지
    _open(screen, "home")
    p = screen.page
    p.locator(".todo-side select").select_option("2026-11")
    p.get_by_role("button", name="올렸음 표시").click()
    p.locator(".veil .btn-pri").click()
    expect(p.locator(".todo-card")).to_contain_text("일을 모두 마쳤습니다")          # 신고 · 설정 안내는 남아도
    expect(p.locator(".todo-card")).not_to_contain_text("위하고에 올리기")
    expect(p.locator(".todo-side .big-n")).to_have_text("2")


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
    expect(card.locator("button").first).to_have_text(re.compile("복사했습니다|글을 선택했습니다"))
    card.get_by_role("button", name="엑셀로 저장").click()
    expect(p.locator("#banner-wrap")).to_contain_text("자료요청_가나상사_")
    assert list((screen.base / "5_대행사조회" / "자료요청").glob("자료요청_가나상사_*.xlsx"))
    p.get_by_label("계정을 이미 고른 건도 포함").check()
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
    screen.ctx.pg_drivers = {"toss": FakeDriver({"9410000000001111": HIT}),
                             "inicis": FakeDriver({}, name="inicis", auto=False)}


def test_review_pg_row_registers_a_card_then_looks_it_up(screen, monkeypatch):
    """전표 검토 상세에서 결제대행사 건 → 카드 등록하고 조회 → 찾은 가게가 근거 · 메모에."""
    _prepare(screen)
    _fake_lookup(screen, monkeypatch)
    _open(screen, "dapji")
    p = screen.page
    expect(p.locator("#pg-chip")).to_have_text("대행사 조회 2건 →")
    p.locator("tbody tr", has_text="토스페이먼츠").click()
    box = p.locator("#pg-box")
    expect(box).to_contain_text("결제대행사(토스페이먼츠) 건")
    box.get_by_role("button", name="카드 등록하고 조회").click()
    veil = p.locator(".veil")
    expect(veil.locator("h2")).to_have_text("사업용 카드 — 다온인쇄")
    veil.get_by_label("카드번호").fill("9410-0000-0000-1111")
    veil.get_by_role("button", name="카드 등록", exact=True).click()
    expect(veil).to_contain_text("9410-****-****-1111")
    veil.get_by_role("button", name="닫기").click()
    expect(p.locator("#banner-wrap")).to_contain_text("대행사 조회가 끝났습니다", timeout=15000)
    expect(p.locator("#pg-box")).to_contain_text("합성상점")
    assert "[대행사 조회 토스페이먼츠] 합성상점 · 합성상품" in _sheet_cells(screen, "메모")
    expect(p.locator("#pg-chip")).to_have_text("대행사 조회 1건 →")           # 이니시스 한 건 남음
    p.locator("#pg-chip").click()
    expect(p.locator(".veil h2")).to_have_text("대행사 조회 1건")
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
    sec = p.locator("section.card", has=p.locator("h3", has_text="사업용 카드"))
    expect(sec).to_contain_text("등록된 카드가 없습니다")
    sec.get_by_role("button", name="카드 등록").click()
    veil = p.locator(".veil")
    veil.get_by_label("카드번호").fill("9410000000001111")
    veil.get_by_label("카드번호").press("Enter")                              # Enter 로도 등록
    expect(veil).to_contain_text("9410-****-****-1111")
    veil.get_by_role("button", name="닫기").click()
    _settled(screen)
    expect(p.locator("section.card", has=p.locator("h3", has_text="사업용 카드"))).to_contain_text("9410-****-****-1111")
    _go(screen, "pg")
    p.get_by_role("button", name="다온인쇄 카드 등록").click()               # 카드 없는 수임처는 대행사 조회에서 바로
    expect(p.locator(".veil h2")).to_have_text("사업용 카드 — 다온인쇄")
    p.locator(".veil").get_by_role("button", name="닫기").click()
    p.locator("#vh").get_by_role("button", name="카드 등록").click()          # 수임처를 골라 등록
    expect(p.locator(".veil").get_by_label("수임처")).to_have_value("다온인쇄")
    p.locator(".veil").get_by_label("수임처").select_option("가나상사")
    expect(p.locator(".veil")).to_contain_text("9410-****-****-1111")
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
    expect(veil.get_by_role("status")).to_contain_text("카드 2장을 등록했습니다 — 이미 있는 1장은 건너뜀")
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
    _go(screen, "dapji")
    p.locator("tbody tr", has_text="엔에이치엔케이씨피").click()
    box = p.locator("#pg-box")
    expect(box).to_contain_text("결제대행사(엔에이치엔한국사이버결제) 건")
    expect(box).to_contain_text("승인번호")
    box.get_by_role("button", name="조회 화면 열기 ↗").click()
    p.wait_for_timeout(300)
    assert opened == ["https://www.kcp.co.kr/viewPaymentParent/viewPayment/"]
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
    _open(screen, "dapji")
    p = screen.page
    p.locator("tbody tr", has_text="엔에이치엔케이씨피").click()
    expect(p.locator("#pg-box")).to_contain_text("대행사 조회(엔에이치엔한국사이버결제 · 파일로 찾음): 합성상점 · 합성상품")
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
    expect(p.locator("#banner-wrap")).to_contain_text("수임처 답 1건을 받았습니다 — 전표 검토의 같은 건에 1건을 붙였습니다(메모 1건)")
    _settled(screen)
    expect(p.locator("#view")).to_contain_text("답을 받은 1건은 목록에서 뺐습니다")
    _go(screen, "dapji")
    p.locator("tbody tr", has_text="네이버파이낸셜").click()
    expect(p.locator("#pg-box")).to_contain_text("수임처 답(네이버페이): 합성문구 · 복사용지")
    assert "[수임처 답 네이버페이] 합성문구 · 복사용지" in _sheet_cells(screen, "메모")
    assert not screen.errors, screen.errors


def test_found_merchant_offers_the_account_from_history(screen, monkeypatch):
    """대행사 조회로 찾은 가게 → '이력: … (판)소모품비' → '이 계정으로' 누르면 확정 계정 칸에, Enter 로 확정."""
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
    _open(screen, "dapji")
    p = screen.page
    p.locator("tbody tr", has_text="토스페이먼츠").click()
    box = p.locator("#pg-box")
    expect(box).to_contain_text("이력: 이 수임처는 이 가게(사업자번호로 찾음)를 '(판)소모품비'(으)로 처리했습니다 — 3건 중 3건")
    box.get_by_role("button", name="이 계정으로").click()
    expect(p.locator("#d-acct")).to_have_value("(판)소모품비")
    p.locator("#d-acct").press("Enter")
    p.wait_for_timeout(1500)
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
    expect(p.locator("#banner-wrap")).to_contain_text("사무실 이름을 '합성 세무회계'(으)로 저장했습니다")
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
    btn = p.locator(".upd button")
    expect(btn).to_have_text("업데이트 확인")
    btn.click()
    expect(btn).to_have_text("최신 버전 ✓")
    assert "최신 버전" not in _banner(screen)
    fake.state = "failed"
    btn.click()
    expect(btn).to_have_text("확인 못 함 — 다시 확인")
    assert "네트워크 없음" in btn.get_attribute("title") and not _banner(screen).strip()
    assert not screen.errors, screen.errors



def _fake_wehago(n=30):
    """위하고 수임처관리 비슷한 가짜 화면 — 왼쪽 목록(스크롤) · 누르면 잠시 뒤 가운데 상세가 바뀐다. 저장 단추는 눌리면 안 된다."""
    items = "".join(f'<div class="it" data-i="{i}"><span class="nm">가상상사{i}</span><span class="cd">{1000 + i}</span></div>' for i in range(n))
    return f"""<html><body style="margin:0;display:flex">
<div style="width:260px"><p class="cnt">{n}건의 수임기업이 조회되었습니다.</p>
<div class="lst" style="height:300px;overflow:auto">{items}</div></div>
<div id="detail" style="flex:1;padding:10px"></div>
<script>
window.saved = false;
const body = (i) => `<table>
<tr><th>사업자등록번호</th><td><input value="${{100 + i}}"><input value="22"><input value="${{String(10000 + i)}}"></td></tr>
<tr><th>대표자명</th><td><input value="대표${{i}}"></td></tr>
<tr><th>주민등록번호</th><td><input value="900101-12345${{String(i).padStart(2, '0')}}"></td></tr>
<tr><th>회사구분</th><td><select><option ${{i % 2 ? '' : 'selected'}}>법인</option><option ${{i % 2 ? 'selected' : ''}}>개인</option></select></td></tr>
<tr><th>업태</th><td>도소매 ${{i}}</td></tr>
<tr><th>수임여부</th><td><label><input type="radio" name="e${{i}}" ${{i === 3 ? '' : 'checked'}}>수임</label><label><input type="radio" name="e${{i}}" ${{i === 3 ? 'checked' : ''}}>해지</label></td></tr>
<tr><th>특이칸</th><td>값</td></tr>
</table><button onclick="window.saved = true">저장</button>`;
const show = (i) => {{ document.getElementById('detail').innerHTML = body(i); }};
document.querySelectorAll('.it').forEach((it) => it.addEventListener('click', () => setTimeout(() => show(+it.dataset.i), 80)));
show(0);
</script></body></html>"""


def test_wehago_console_script_reads_every_client(browser, tmp_path):
    """콘솔 조각: 목록을 차례로 눌러(스크롤 포함) 상세 칸을 읽고 파일로 내려받는다 — 저장 단추는 누르지 않는다."""
    import json
    from kafa.screen import wehago_clients as wc
    page = browser.new_page(viewport={"width": 1200, "height": 700})
    page.set_content(_fake_wehago(30))
    with page.expect_download(timeout=60000) as dl:
        page.evaluate(wc.script())
    path = tmp_path / "out.json"
    dl.value.save_as(path)
    assert dl.value.suggested_filename.startswith("위하고_수임처정보_")
    data = wc.parse(path.read_bytes())
    assert data["expected"] == 30 and data["read"] == 30 and not data["stopped"]
    assert not page.evaluate("window.saved")
    p = wc.plan(data, {"가상상사5": "", "다른곳": ""})
    by = {e.wehago_name: e for e in p.entries}
    assert len(by) == 30 and by["가상상사5"].match == "가상상사5"
    e = by["가상상사7"]
    assert e.fields["bizno"] == "107-22-10007" and e.fields["ceo"] == "대표7" and e.fields["ceo_rrn"] == "900101-1234507"
    assert e.kind == "individual" and by["가상상사8"].kind == "corporate"
    assert e.fields["biz_type"] == "도소매 7" and e.fields["engaged"] == "수임" and by["가상상사3"].closed
    assert "특이칸" in p.unused_labels and "값" not in json.dumps(data["other_labels"], ensure_ascii=False)
    page.close()


def test_wehago_console_script_never_presses_buttons(browser, tmp_path):
    """왼쪽에 단추 줄(신규 · 저장 · 삭제 …)이 있고, 고른 줄에 'on' 이 붙어도 — 수임처 목록만 누른다."""
    from kafa.screen import wehago_clients as wc
    page = browser.new_page(viewport={"width": 1200, "height": 700})
    html = _fake_wehago(8).replace('<div style="width:260px">', '<div style="width:260px"><div class="tb">' + "".join(
        f'<button class="b" onclick="window.pressed.push(\'{t}\')">{t}</button>' for t in ["신규", "저장", "삭제", "엑셀", "인쇄", "새로고침", "권한"]) + "</div>")
    html = html.replace("window.saved = false;", "window.saved = false; window.pressed = [];").replace(
        "it.addEventListener('click', () => setTimeout(() => show(+it.dataset.i), 80))",
        "it.addEventListener('click', () => { document.querySelectorAll('.it').forEach((x) => x.className = 'it'); it.className = 'it on'; setTimeout(() => show(+it.dataset.i), 80); })")
    page.set_content(html)
    with page.expect_download(timeout=60000) as dl:
        page.evaluate(wc.script())
    path = tmp_path / "o.json"
    dl.value.save_as(path)
    assert wc.parse(path.read_bytes())["read"] == 8
    assert page.evaluate("window.pressed") == [] and not page.evaluate("window.saved")
    page.close()


def test_wehago_console_script_reads_two_fields_per_row(browser, tmp_path):
    """위하고처럼 한 줄에 칸이 둘(사업자등록번호 | 값 | 법인등록번호 | 값)이고, 건수가 따로 칸에 있어도(<b>12</b>건의 …)."""
    from kafa.screen import wehago_clients as wc
    items = "".join(f'<li class="it"><a href="#"><span>가상상사{i}</span></a></li>' for i in range(12))
    html = f"""<html><body style="margin:0;display:flex"><div style="width:260px"><p><b>12</b>건의 수임기업이 조회되었습니다.</p>
<ul class="lst">{items}</ul></div><div style="flex:1"><div class="grid" id="detail"></div></div>
<script>
const show = (i) => {{ document.getElementById('detail').innerHTML = `
<div class="r"><div class="th"><span>사업자등록번호</span></div><div class="td"><div class="w"><input value="${{100 + i}}-22-${{10000 + i}}"></div></div>
<div class="th"><span>법인등록번호</span></div><div class="td"><input value="110111-12345${{String(i).padStart(2, '0')}}"></div></div>
<div class="r"><div class="th"><span>대표자명</span></div><div class="td"><span class="v">대표${{i}}</span></div>
<div class="th"><span>업태</span></div><div class="td"><span class="v">도소매</span></div></div>`; }};
document.querySelectorAll('.it').forEach((it, i) => it.addEventListener('click', () => setTimeout(() => show(i), 60)));
show(0);
</script></body></html>"""
    page = browser.new_page(viewport={"width": 1200, "height": 700})
    page.set_content(html)
    with page.expect_download(timeout=60000) as dl:
        page.evaluate(wc.script())
    path = tmp_path / "w.json"
    dl.value.save_as(path)
    data = wc.parse(path.read_bytes())
    assert data["expected"] == 12 and data["read"] == 12
    by = {e.wehago_name: e for e in wc.plan(data, {}).entries}
    e = by["가상상사4"]
    assert e.fields["bizno"] == "104-22-10004" and e.fields["corp_no"] == "110111-1234504"
    assert e.fields["ceo"] == "대표4" and e.fields["biz_type"] == "도소매"
    page.close()


def test_wehago_console_script_dumps_masked_structure_when_values_are_unreadable(browser):
    """칸 이름만 있고 값을 못 읽으면 — 멈추고, 값을 가린 구조를 콘솔에 남긴다(파일은 만들지 않는다)."""
    from kafa.screen import wehago_clients as wc
    items = "".join(f'<li class="it"><span>가상상사{i}</span></li>' for i in range(6))
    html = f"""<html><body style="margin:0;display:flex"><div style="width:260px"><p>6건의 수임기업이 조회되었습니다.</p><ul>{items}</ul></div>
<div style="flex:1"><canvas></canvas><div><span>사업자등록번호</span></div><div><span>대표자명</span></div></div></body></html>"""
    page = browser.new_page(viewport={"width": 1200, "height": 700})
    logs = []
    page.on("console", lambda m: logs.append(m.text))
    page.set_content(html)
    page.evaluate(wc.script())
    expect(page.locator("#kafa-x")).to_contain_text("값을 하나도 읽지 못했습니다", timeout=30000)
    dump = next(t for t in logs if "구조(값은 가림)" in t)
    assert '"사업자등록번호"' in dump and "가상상사" not in dump
    page.close()


def _fake_tricky(n, *, mode):
    """mode=reload: 누르면 상세를 비웠다가 0.7초 뒤 채운다 / slow3: 3번째만 11초 걸린다 / coords: 좌표로 줄을 고르는 그리드."""
    items = "".join(f'<div class="row"><span>가상상사{i}</span></div>' for i in range(n))
    return f"""<html><body style="margin:0;display:flex"><div style="width:260px"><p>{n}건의 수임기업이 조회되었습니다.</p>
<div class="grid" style="position:relative">{items}</div></div><div style="flex:1"><table id="d"></table></div>
<script>
const fill = (i) => {{ document.getElementById('d').innerHTML = `<tr><th>회사명</th><td><input value="가상상사${{i}}"></td><th>홈페이지</th><td><input value="www.x${{i}}.kr"></td></tr>
<tr><th>사업자등록번호</th><td><input value="${{100 + i}}-22-${{10000 + i}}"></td><th>성별</th><td><label><input type="radio" name="g" checked>남</label></td></tr>`; }};
const clear = () => {{ document.querySelectorAll('#d input:not([type=radio])').forEach((x) => x.value = ''); }};
const pick = (i) => {{
  if ('{mode}' === 'reload') {{ clear(); setTimeout(() => fill(i), 700); }}
  else if ('{mode}' === 'slow3' && i === 3) setTimeout(() => fill(i), 11000);
  else setTimeout(() => fill(i), 50);
}};
const rows = [...document.querySelectorAll('.row')];
if ('{mode}' === 'coords') {{
  document.querySelector('.grid').addEventListener('mousedown', (e) => {{
    if (!e.clientY) return;                         // 좌표 없는 클릭은 무시하는 그리드
    const i = rows.findIndex((r) => {{ const b = r.getBoundingClientRect(); return e.clientY >= b.top && e.clientY < b.bottom; }});
    if (i >= 0) pick(i);
  }});
}} else rows.forEach((r, i) => r.addEventListener('click', () => pick(i)));
fill(0);
</script></body></html>"""


@pytest.mark.parametrize("mode", ["reload", "coords"])
def test_wehago_console_script_waits_for_the_right_client(browser, tmp_path, mode):
    """상세를 비웠다 채우는 화면 · 좌표로 고르는 그리드에서도 — 수임처마다 제 값(앞 수임처 값이 섞이지 않게).
    옆 칸 이름(홈페이지 · 성별)이 config 에 없어도 그 값을 가져오지 않는다."""
    from kafa.screen import wehago_clients as wc
    page = browser.new_page(viewport={"width": 1200, "height": 700})
    page.set_content(_fake_tricky(6, mode=mode))
    with page.expect_download(timeout=90000) as dl:
        page.evaluate(wc.script())
    path = tmp_path / "w.json"
    dl.value.save_as(path)
    data = wc.parse(path.read_bytes())
    assert data["read"] == 6 and not data.get("missed")
    for r in data["records"]:
        i = r["item"].replace("가상상사", "")
        assert r["labels"]["회사명"] == f"가상상사{i}" and r["labels"]["사업자등록번호"] == f"{100 + int(i)}-22-{10000 + int(i)}"
    page.close()


def test_wehago_console_script_skips_a_client_that_never_loads(browser, tmp_path):
    from kafa.screen import wehago_clients as wc
    page = browser.new_page(viewport={"width": 1200, "height": 700})
    page.set_content(_fake_tricky(6, mode="slow3"))
    with page.expect_download(timeout=90000) as dl:
        page.evaluate(wc.script())
    path = tmp_path / "w.json"
    dl.value.save_as(path)
    data = wc.parse(path.read_bytes())
    names = {r["labels"]["회사명"] for r in data["records"]}
    assert data["missed"] >= 1 and all(r["item"].replace("가상상사", "") == r["labels"]["회사명"].replace("가상상사", "") for r in data["records"])
    assert "가상상사2" in names and len(names) == data["read"]
    page.close()


def test_wehago_console_script_finds_a_list_whose_rows_repeat_a_label(browser, tmp_path):
    """목록 줄마다 '대표자' · '구분' 같은 글이 되풀이돼도 목록이다(상세 표는 줄마다 칸 이름이 다르다)."""
    from kafa.screen import wehago_clients as wc
    html = _fake_wehago(8).replace('<span class="cd">', '<span class="k">대표자</span><span class="k">구분</span><span class="cd">')
    page = browser.new_page(viewport={"width": 1200, "height": 700})
    page.set_content(html)
    with page.expect_download(timeout=60000) as dl:
        page.evaluate(wc.script())
    path = tmp_path / "w.json"
    dl.value.save_as(path)
    assert wc.parse(path.read_bytes())["read"] == 8
    page.close()


def test_wehago_console_script_reads_card_list_with_buttons_inside(browser, tmp_path):
    """실제 위하고 모양(2026-12-12 사용자가 보낸 가린 구조): 위쪽 단추 묶음(LUX_basic_btn) · 빈 ul.acceptance_list ·
    '…건 조회' 글 · ul.acceptance_list > li.is_linkbtn(고르면 selected) > a.acceptance_card, 카드 안에 작은 단추 — 그 단추는 누르지 않는다."""
    from kafa.screen import wehago_clients as wc
    cards = "".join(f'<li class="is_linkbtn"><a class="acceptance_card"><div class="acceptance_box"><strong>가상상사{i}</strong>'
                    f'<button class="fav" onclick="event.stopPropagation(); window.pressed.push(\'fav{i}\')">★</button></div>'
                    f'<div class="date_box"><span>2020.01.01</span></div><div><span>대표자</span><span>대표{i}</span></div></a></li>' for i in range(10))
    tops = "".join(f'<button class="LUX_basic_btn SAOverConfirm" onclick="window.pressed.push(\'top{i}\')"><span>전체</span><em>{i}</em></button>' for i in range(4))
    html = f"""<html><body style="margin:0;display:flex"><div class="cl_lnb v3" style="width:300px">
<div class="cl_lnb_top"><div class="LUX_basic_btngruop type4">{tops}</div><div class="LUX_basic_btngruop type4">{tops}</div></div>
<div class="cl_lnb_bottom"><ul class="acceptance_list"></ul><p class="search_result_text"><div><em class="point_color">10<span>건</span></em><span>의 수임기업이 조회되었습니다.</span></div></p>
<ul class="acceptance_list" style="height:300px;overflow:auto">{cards}</ul></div></div>
<div style="flex:1"><table id="d"></table></div>
<script>
window.pressed = [];
const fill = (i) => {{ document.getElementById('d').innerHTML = `<tr><th>회사명</th><td>가상상사${{i}}</td><th>사업자등록번호</th><td>${{100 + i}}-22-${{10000 + i}}</td></tr>`; }};
document.querySelectorAll('li.is_linkbtn').forEach((li, i) => li.querySelector('a').addEventListener('click', () => {{
  document.querySelectorAll('li.is_linkbtn').forEach((x) => x.className = 'is_linkbtn'); li.className = 'is_linkbtn selected';
  setTimeout(() => fill(i), 80); }}));
document.querySelector('li.is_linkbtn').className = 'is_linkbtn selected'; fill(0);
</script></body></html>"""
    page = browser.new_page(viewport={"width": 1200, "height": 700})
    page.set_content(html)
    with page.expect_download(timeout=90000) as dl:
        page.evaluate(wc.script())
    path = tmp_path / "w.json"
    dl.value.save_as(path)
    data = wc.parse(path.read_bytes())
    assert data["expected"] == 10 and data["read"] == 10 and page.evaluate("window.pressed") == []
    by = {e.wehago_name: e for e in wc.plan(data, {}).entries}
    assert by["가상상사7"].fields["bizno"] == "107-22-10007"
    page.close()


def _fake_wehago_real(n=24):
    """위하고 수임처관리 실화면 모양(2026-12-12 구조만 본뜸, 값은 모두 가짜): 왼쪽 위 단추 묶음 · 거르기(구분 select) ·
    '…건의 수임기업이 조회' · 스크롤 카드 목록(카드 안에 'T edge 가입요청' 단추와 태그 단추) · 가운데 제목(strong) ·
    기본정보 표(th > div.inbx 칸 이름 / td > div.inbx > span 값, 한 칸에 값 둘)."""
    cards = "".join(
        f'<li id="card{i}" class="{"is_linkbtn selected" if i == 0 else " is_linkbtn"}"><a id="{i}" class="acceptance_card" style="cursor:pointer">'
        f'<div class="acceptance_box"><dl><dt class="blind"></dt><dd class="company_name"><div class="WSC_LUXTooltip"><div>'
        f'<span class="company_name_text">{"(주) " if i % 3 == 0 else ""}가상상사{i}</span></div></div></dd></dl></div>'
        f'<div class="date_box"><dl class="clearfix"><dt class="blind">사업자종류</dt><dd class="company_kind1">{"법인" if i % 2 == 0 else "개인"}</dd>'
        f'<dt class="blind">기간</dt><dd>2026.01.01~2026.12.31</dd></dl></div>'
        f'<div><button id="{i}" type="button" class="right_full_btn" onclick="event.stopPropagation(); window.pressed.push(\'join{i}\')">'
        f'<span class="tedge_logo">T edge</span>가입요청</button><div class="tag_bx is_tag"><button type="button" class="LUX_basic_btn btn_tag"'
        f' onclick="event.stopPropagation(); window.pressed.push(\'tag{i}\')"><span>[109]</span></button></div></div></a></li>' for i in range(n))
    tops = "".join(f'<button type="button" class="LUX_basic_btn SAOverConfirm basic" onclick="window.pressed.push(\'top\')"><span>전체</span><em>{n}</em></button>' for _ in range(4))
    return f"""<html><body style="margin:0"><div class="sao_grid_wrap" style="display:flex">
<div class="sao_fill_box" style="width:307px"><div id="mainCard" class="cl_lnb v3"><div class="cl_lnb_top"><div class="LUX_basic_btngruop type4">{tops}</div>
<div class="select_box"><dl class="select_box_dl"><dt class="blind">구분</dt><dd><select id="gubun"><option>0.전체</option><option>1.법인</option></select></dd></dl></div></div>
<div id="scroll" class="cl_lnb_bottom" style="height:420px;overflow-y:auto"><ul class="acceptance_list"></ul>
<p class="search_result_text"></p><div><em class="point_color">{n}<span>건</span></em><span>의 수임기업이 조회되었습니다.</span></div>
<ul class="acceptance_list">{cards}</ul></div></div></div>
<div id="mainbox" class="sao_fill_box" style="flex:1;padding-left:20px"><div class="company_top_box"><div class="left_text"><strong id="head"></strong></div></div>
<table class="tblarea2"><tbody id="d"></tbody></table></div></div>
<script>
window.pressed = [];
const row = (label, value) => `<tr><th scope="row"><div class="inbx">${{label}}</div></th><td><div class="inbx"><span>${{value}}</span></div></td></tr>`;
const show = (i) => {{
  document.getElementById('head').textContent = (i % 3 === 0 ? '(주) ' : '') + '가상상사' + i;
  document.getElementById('d').innerHTML =
    row('회사구분', i % 2 === 0 ? '법인사업자' : '개인사업자') +
    row('사업자등록번호 <em> / 종사업장번호 </em>', `${{100 + i}}-22-${{10000 + i}}  `) +
    row('대표자이름 /주민등록번호', `대표${{i}} / 900101-12345${{String(i).padStart(2, '0')}}`) +
    row('업태/업종', '서비스외 / 영상물제작외') + row('전화번호', '070 - 1234 - 56' + String(i).padStart(2, '0')) +
    row('휴대전화 번호', '') + row('사업장 주소', '00000 가상시 가상로 ' + i) + row('대표자 주소', '  ') +
    row('개업/폐업 년월일', '2012년 05월 22일') + row('수임기업 담당세무서', '가상 세무서') + row('수임여부', i === 5 ? '해지' : '수임') +
    row('수임 일자', '');
}};
document.querySelectorAll('li.is_linkbtn').forEach((li, i) => li.querySelector('a').addEventListener('click', () => {{
  document.querySelectorAll('li.is_linkbtn').forEach((x) => x.className = ' is_linkbtn'); li.className = 'is_linkbtn selected';
  document.getElementById('d').innerHTML = ''; setTimeout(() => show(i), 300); }}));
show(0);
</script></body></html>"""


def test_wehago_console_script_on_the_real_layout(browser, tmp_path):
    """실화면 모양에서 — 모든 카드를 읽고, '가입요청' · 태그 · 위 단추는 누르지 않고, 한 칸의 두 값을 나눈다."""
    from kafa.screen import wehago_clients as wc
    page = browser.new_page(viewport={"width": 1400, "height": 800})
    page.set_content(_fake_wehago_real(24))
    with page.expect_download(timeout=120000) as dl:
        page.evaluate(wc.script())
    path = tmp_path / "w.json"
    dl.value.save_as(path)
    data = wc.parse(path.read_bytes())
    assert data["expected"] == 24 and data["read"] == 24 and not data.get("missed")
    assert page.evaluate("window.pressed") == []
    p = wc.plan(data, {"가상상사4": ""})
    by = {e.wehago_name: e for e in p.entries}
    e = by["가상상사4"]
    assert e.match == "가상상사4" and e.kind == "corporate"
    assert e.fields["bizno"] == "104-22-10004" and e.fields["ceo"] == "대표4" and e.fields["ceo_rrn"] == "900101-1234504"
    assert e.fields["biz_type"] == "서비스외" and e.fields["biz_item"] == "영상물제작외" and e.fields["tel"] == "070-1234-5604"
    assert e.fields["biz_addr"] == "00000 가상시 가상로 4" and e.fields["opened"] == "2012-05-22" and e.fields["tax_office"] == "가상 세무서"
    assert "ceo_addr" not in e.fields and by["(주) 가상상사3"].fields["bizno"] == "103-22-10003" and by["가상상사5"].closed
    assert by["가상상사7"].kind == "individual"
    page.close()


def test_wehago_console_script_says_why_it_stopped(browser):
    """목록을 못 찾으면 오른쪽 아래 상자에 까닭을 남기고, 닫기를 누를 때까지 둔다."""
    from kafa.screen import wehago_clients as wc
    page = browser.new_page()
    page.set_content("<html><body><p>다른 화면</p></body></html>")
    page.evaluate(wc.script())
    box = page.locator("#kafa-x")
    expect(box).to_contain_text("목록을 찾지 못했습니다")
    page.wait_for_timeout(300)
    box.get_by_role("button", name="닫기").click()
    expect(box).to_have_count(0)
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
    p.get_by_role("button", name="위하고에서 가져오기").click()
    expect(p.locator(".veil")).to_contain_text("콘솔에 붙여넣을 글 복사")
    p.locator(".veil input[type=file]").set_input_files(str(f))
    expect(p.locator(".veil")).to_contain_text("kafa 에 있는 수임처 1곳")
    expect(p.locator(".veil")).to_contain_text("kafa 에 없는 수임처 2곳")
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
    p.get_by_role("button", name="위하고에서 가져오기").click()
    p.locator(".veil input[type=file]").set_input_files(str(f))
    expect(p.locator(".veil")).to_contain_text("kafa 에 없는 수임처 3곳")
    p.locator(".veil").get_by_role("button", name="가져오기").click()
    expect(p.locator("#view")).to_contain_text("새가게3")
    # 둘을 골라 한꺼번에 삭제
    p.get_by_label("새가게1 고르기").check()
    p.get_by_label("새가게2 고르기").check()
    p.get_by_role("button", name="고른 2곳 삭제").click()
    expect(p.locator(".veil")).to_contain_text("2곳")
    p.locator(".veil").get_by_role("button", name="삭제").click()
    expect(p.locator("#banner-wrap")).to_contain_text("수임처 2곳을 삭제했습니다")
    expect(p.locator("#view")).not_to_contain_text("새가게1")
    expect(p.locator("#view")).to_contain_text("새가게3")
    # 가져오기 되돌리기 — 남은 새가게3 도 빠진다
    p.get_by_role("button", name="가져오기 되돌리기").click()
    p.locator(".veil").get_by_role("button", name="되돌리기").click()
    expect(p.locator("#banner-wrap")).to_contain_text("가져오기를 되돌렸습니다")
    expect(p.locator("#view")).not_to_contain_text("새가게3")
    expect(p.locator("#view")).to_contain_text("가나상사")
    assert p.get_by_role("button", name="가져오기 되돌리기").count() == 0
