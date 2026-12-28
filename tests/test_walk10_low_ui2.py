"""전체 시스템 열 번째 써 보기 — 낮음(메시지 · 문구) 화면 고침(2026-12-27). 합성 자료(tools/make_demo.py)만.

브라우저가 없으면 건너뛴다(tests/test_screen_ui.py 와 같은 기구 — KAFA_SCREEN_TESTS=required 면 실패)."""
import pytest

from tests.test_screen_ui import _go, _open, _prepare, _settled, browser, screen  # noqa: F401 — 기구

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect


def test_walk10_low2_same_order_and_words_everywhere(screen):
    """삭제 창 · 휴지통 줄 · 되살림 알림 — 같은 차례(업로드본 · 전표 검토 · 받은자료 … 기억한 이름), 휴지통 업로드본 줄 이름."""
    _open(screen, "home")
    p = screen.page
    assert p.evaluate("sheetFirst('받은자료 1개 · 기억한 이름 · 대조표 기록 · 전표 검토 5건')") == "전표 검토 5건 · 받은자료 1개 · 대조표 기록 · 기억한 이름"
    assert p.evaluate("sheetFirst('사원 · 급여 맞추기 · 받은자료 1개 · 업로드본 1개')") == "업로드본 1개 · 받은자료 1개 · 사원 · 급여 맞추기"
    assert p.evaluate("upTrashName({client: '다온인쇄', period: '2026-11', together: 2, more_parts: 0, reports: 2})") == "다온인쇄 11월 업로드본(검토 리포트 2개 함께)"
    assert p.evaluate("upTrashName({client: '다온인쇄', period: '2026-11', together: 0})") == "다온인쇄 11월 업로드본"
    assert not screen.errors, screen.errors


def test_walk10_low2_delete_lines_split_trash_and_gone(screen):
    """여러 곳 삭제 창의 곳마다 줄 — '휴지통으로' · '아주 지움'을 나누고, 넣은 것이 없는 곳은 '빈 곳' 대신 무엇이 있는지."""
    _open(screen, "home")
    p = screen.page
    text = p.evaluate("""perClientLines([
      {name: '가상인쇄', files: 1, uploads: 0, sheet: [], more: ['대조표 기록'], base: ['기본 정보'], cards: 2},
      {name: '가상식당', files: 0, uploads: 0, sheet: [], more: [], base: ['조사표 속성', '기본 정보'], cards: 0}], {})""")
    assert "가상인쇄 — 휴지통으로: 받은자료 1개 · 대조표 기록 / 아주 지움: 카드 2장" in text
    assert "가상식당 — 넣은 파일 · 업로드본 없음(처리 기준(개인/법인 · 직원) · 기본 정보만)" in text   # 쓰지 않는 낱말 '조사표 속성' 대신(열한 번째 써 보기 중간)
    assert "빈 곳" not in text
    assert not screen.errors, screen.errors


def test_walk10_low2_finish_count_reads_as_words(screen):
    """업로드본 결과 표 — 계산식 대신 '7건 모두 들어감', 맞음 · 합계는 칸을 나눔."""
    _open(screen, "home")
    p = screen.page
    assert p.evaluate("finishCount({integrity: '대사 OK — 입력 7 = 업로드 7 + 스킵 0', written: 7, skipped: 0})") == "7건 모두 들어감"
    assert p.evaluate("finishCount({integrity: '대사 OK — 입력 9 = 업로드 7 + 스킵 2', written: 7, skipped: 2})") == "9건 중 7건 들어감(뺀 건 2)"
    assert not screen.errors, screen.errors


def test_walk10_low2_empty_table_hides_find_box(screen):
    """빈 표에는 찾기 칸 · '0건'을 숨기고, 줄이 생기면 다시 보인다."""
    _open(screen, "home")
    p = screen.page
    shown = p.evaluate("""(() => { const g = modalGrid({ cols: [{ h: 'a', text: (r) => r }], rows: [] });
      const before = g.querySelector('.mg-h').style.display; g.set(['x']); return [before, g.querySelector('.mg-h').style.display]; })()""")
    assert shown == ["none", ""]
    assert not screen.errors, screen.errors


def test_walk10_low2_copy_fallback_is_a_center_dialog_for_long_text(screen):
    """복사가 안 되면 단추 글자만 바꾸지 않고 다른 복사 단추처럼 가운데 창 — 여러 줄 글은 넓은 칸으로."""
    _open(screen, "home")
    p = screen.page
    p.evaluate("copyFallback('첫 줄\\n둘째 줄', '보낼 글')")
    v = p.locator(".veil").last
    expect(v.locator("h2")).to_have_text("보낼 글 복사")
    expect(v.locator("textarea")).to_have_value("첫 줄\n둘째 줄")
    assert "콘솔(Console)" in p.evaluate("CONSOLE_HOW") and "allow pasting" in p.evaluate("CONSOLE_HOW")
    assert not screen.errors, screen.errors


def test_walk10_low2_trash_hides_guide_when_empty(screen):
    _open(screen, "trash")
    p = screen.page
    expect(p.locator("#view")).to_contain_text("휴지통이 비어 있습니다.")
    expect(p.locator(".trash-how")).to_have_count(0)
    assert not screen.errors, screen.errors


def test_walk10_low2_basics_report_starts_with_file_name(screen):
    """기초정보 가져오기 알림 — 파일 이름을 문장 앞에, '이 파일(…)은 수임처 조사표 같습니다'."""
    _open(screen, "home")
    p = screen.page
    p.evaluate("""basicsReport('다온인쇄', { report: [{ file: '다온_거래처등록일반.xlsx', sheet: 'csv', kind: '일반', read: 2, added: 2, updated: 0, unknown: [] }] })""")
    expect(p.locator("#banner-wrap")).to_contain_text("다온_거래처등록일반.xlsx에서 거래처 2곳을 새로 가져왔습니다.")
    p.evaluate("""basicsReport('다온인쇄', { report: [{ file: '조사표_채움.xlsx', sheet: '수임처', error: '이 파일은 수임처 조사표 같습니다 — 관리 › 수임처 › [조사표 가져오기]로 넣으세요.' },
      { file: '카드.xlsx', sheet: 'csv', kind: '카드', read: 1, added: ['x'], updated: 0, duplicates: 0 }] })""")
    expect(p.locator("#banner-wrap")).to_contain_text("'조사표_채움.xlsx'은 수임처 조사표 같습니다")   # 파일 이름이 주어(열한 번째 써 보기 낮음)
    assert not screen.errors, screen.errors
