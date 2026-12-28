"""전체 시스템 열한 번째 써 보기 — 중간(기능 · 숫자) 화면 시험(2026-12-27). 합성 값만(tools/make_demo.py)."""
from tests.test_screen_ui import _go, _open, _prepare, _settled, browser, expect, screen  # noqa: F401 — 같은 화면 시험 틀(browser · screen)


def _key(p, client, vendor):
    return p.evaluate(f"(S.rows.find((r) => r.client === {client!r} && r.vendor.includes({vendor!r})) || {{}}).key")


# ── 대행사 건 수 — 칩 · 창 · 작업 화면 카드가 홈과 같은 기준 ──

def test_walk11_mid_pg_chip_leaves_out_rows_with_a_chosen_account(screen):
    from kafa.screen.server import save_changes, sheet_state
    _prepare(screen)
    toss = next(r for r in sheet_state(screen.ctx)["rows"] if r["vendor"].startswith("토스"))
    save_changes(screen.ctx, [{"file": toss["file"], "row": toss["row"], "chosen": "830"}])
    _open(screen, "home")
    _go(screen, "dapji", "S.client='다온인쇄'; S.one=false; S.chip='all'")
    p = screen.page
    expect(p.locator("#pg-chip")).to_have_text("대행사 조회 1건 →")           # 홈 '대행사 조회 1건 · 계정 고름 · 가게 미기입 1건'과 같게
    p.locator("#pg-chip").click()
    veil = p.locator(".veil").last
    expect(veil.locator("h2")).to_contain_text("대행사 조회 1건")
    expect(veil).to_contain_text("계정을 고른 1건(가게 미기입)은 이 수에서 뺐습니다")
    expect(veil.locator("li")).to_have_count(1)
    veil.get_by_role("button", name="취소").click()
    assert not screen.errors, screen.errors


def test_walk11_mid_work_card_counts_like_the_chip(screen):
    _prepare(screen)
    _open(screen, "home")
    p = screen.page
    p.evaluate("openWork('다온인쇄')")
    _settled(screen)
    expect(p.locator("#view")).to_contain_text("카드를 등록하면 대행사 건 2건을 조회할 수 있습니다(1건은 직접 찾을 건)")
    expect(p.locator("#view")).not_to_contain_text("대행사 건 3건")
    assert not screen.errors, screen.errors


# ── 업로드본이 휴지통에 있으면 '모두 마쳤습니다'가 아니다 ──

def test_walk11_mid_home_first_names_the_trashed_upload(screen):
    from kafa.desk import finish
    from kafa.screen import actions as a
    _prepare(screen)
    finish(screen.base)
    ctx = screen.ctx
    ups = {u["display"]: u for u in a.list_uploads(ctx) if u["period"] == "2026-11"}
    a.remove_upload(ctx, "가나상사", "2026-11", ups["가나상사"]["name"])
    a.progress_mark(ctx, "다온인쇄", "2026-11", True)
    _open(screen, "home")
    p = screen.page
    p.locator("#vh select.pick-sel").select_option("2026-11")
    _settled(screen)
    first = p.locator(".todo-card")
    expect(first).not_to_contain_text("모두 마쳤습니다")
    expect(first).to_contain_text("가나상사 업로드본이 휴지통에 있습니다")
    expect(first.get_by_role("button", name="휴지통 열기")).to_have_count(1)
    assert not screen.errors, screen.errors


# ── 직원 없는 곳의 복리후생비 ──

def test_walk11_mid_no_staff_welfare_is_marked_in_detail_and_confirm(screen):
    from kafa.screen import actions as a
    _prepare(screen)
    a.client_save(screen.ctx, "다온인쇄", {"has_employees": False}, rematch=True)
    _open(screen, "home")
    _go(screen, "dapji", "S.client='다온인쇄'; S.one=true; S.chip='all'")
    p = screen.page
    k = _key(p, "다온인쇄", "고운꽃집")
    p.evaluate(f"S.sel = {k!r}; renderDapji()")
    acct = p.locator("#d-acct")
    acct.fill("811")
    acct.press("Enter")                                   # 코드 + Enter — 바로 확정
    p.wait_for_function("(k) => S.reviewed.has(k)", arg=k)
    p.evaluate("(k) => jumpTo(k)", k)
    expect(p.locator("#d-tag [data-nostaff]")).to_contain_text("직원 없는 곳의 복리후생비 — 공제로 두지 마세요")
    p.evaluate("doFinish(null, '다온인쇄')")
    veil = p.locator(".veil")
    expect(veil.locator("[data-nostaff]")).to_contain_text("직원 없는 곳의 복리후생비 1건 — 공제로 두지 마세요: 고운꽃집")
    veil.get_by_role("button", name="취소").click()
    assert not screen.errors, screen.errors


# ── 칩 숫자와 목록 줄 수 ──

def test_walk11_mid_list_head_counts_like_the_chip(screen):
    _prepare(screen)
    _open(screen, "home")
    _go(screen, "dapji", "S.client='가나상사'; S.one=true; S.chip='pick'")
    p = screen.page
    k = p.evaluate("visible().find((r) => !r.exclude).key")
    p.evaluate(f"S.sel = {k!r}; renderDapji()")
    p.locator("#d-ex").click()
    p.wait_for_function("(k) => S.rows.find((r) => r.key === k).exclude", arg=k)
    expect(p.locator(f'.queue .q[data-key="{k}"] .fl')).to_have_text("올리지 않음")   # 흐리게 남긴다(되돌릴 수 있게)
    chip = p.locator("button.chip", has_text="계정 없음").locator(".num").inner_text()
    n = int(chip.split("+")[0].strip())
    expect(p.locator(".qh")).to_contain_text(f"{n}건 · ")
    expect(p.locator(".qh")).to_contain_text("흐린 1건은 다른 칸으로 갑니다")
    assert not screen.errors, screen.errors


# ── 같은 파일이 이미 있으면 되살리기 전에 묻는다 ──

def test_walk11_mid_restore_same_file_asks_first(screen):
    from kafa.screen import actions as a
    ctx = screen.ctx
    raw = (screen.base / "1_받은자료" / "다온인쇄" / "11월.xlsx").read_bytes()
    a.remove_waiting(ctx, "다온인쇄", "11월.xlsx")
    (screen.base / "1_받은자료" / "다온인쇄" / "11월.xlsx").write_bytes(raw)
    _open(screen, "trash")
    p = screen.page
    p.locator("tr[data-sub='받은자료']").first.get_by_role("button", name="되살리기").click()
    veil = p.locator(".veil").last
    expect(veil.locator("h2")).to_have_text("같은 파일이 이미 있습니다")
    expect(veil).to_contain_text("모두 같습니다")
    veil.get_by_role("button", name="되살리지 않기").click()
    expect(p.locator("tr[data-sub='받은자료']")).to_have_count(1)             # 휴지통에 그대로
    assert sorted(f.name for f in (screen.base / "1_받은자료" / "다온인쇄").glob("*.xlsx")) == ["11월.xlsx"]
    assert not screen.errors, screen.errors
