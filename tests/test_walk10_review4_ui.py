"""전체 시스템 열 번째 써 보기 — 낮음 고침의 반박 검토 뒤 고침, 화면 시험(2026-12-27). 합성 값만(tools/make_demo.py)."""
import json

from tests.test_screen_ui import _go, _open, _prepare, _settled, browser, expect, screen  # noqa: F401 — 같은 화면 시험 틀(browser · screen)


def _home(s):
    _open(s, "home")


# ── 1. 여러 곳 삭제 창: 아주 지워지는 것은 '아주 지움' 뒤에 ──

def test_walk10_review4_delete_lines_put_lost_items_after_gone(screen):
    _home(screen)
    p = screen.page
    text = p.evaluate("""perClientLines([
      {name: '가상상사', files: 1, uploads: 0, sheet: [], more: ['대조표 기록'], lost: ['적어 둔 승인번호'], base: [], cards: 1},
      {name: '가상식당', files: 0, uploads: 0, sheet: [], more: [], lost: ['위하고 기초정보(위하고에서 다시 가져올 수 있습니다)'], base: ['기본 정보'], cards: 0}], {})""")
    assert "가상상사 — 휴지통으로: 받은자료 1개 · 대조표 기록 / 아주 지움: 카드 1장 · 적어 둔 승인번호" in text
    assert "가상식당 — 넣은 파일 · 업로드본 없음(기본 정보만) / 아주 지움: 위하고 기초정보(위하고에서 다시 가져올 수 있습니다)" in text
    assert "휴지통으로: 위하고 기초정보" not in text and "휴지통으로: 적어 둔" not in text


# ── 2. AI 지시 편집 창: 번호는 '(번호)'로 ──

def test_walk10_review4_prompt_dialog_says_numbers_become_bunho(screen):
    _home(screen)
    p = screen.page
    p.evaluate("promptDialog({ name: '가나상사', prompt: '' }, () => {})")
    v = p.locator(".veil").last
    expect(v).to_contain_text("긴 번호는 '(번호)'로 가려서 보냅니다")
    assert "# 으로" not in v.inner_text()


# ── 3. 유형 바꾸기: 계정 없는 건은 '확정'이라 하지 않는다 ──

def test_walk10_review4_bulk_type_does_not_claim_confirm_for_blank_accounts(screen):
    _prepare(screen)
    _home(screen)
    _go(screen, "dapji", "S.client='가나상사'; S.one=false; S.chip='all'")
    p = screen.page
    if not p.evaluate("S.hasType"):
        return
    k1, k2 = p.evaluate("visible().filter((r) => !r.exclude).slice(0, 2).map((r) => r.key)")
    p.evaluate(f"""(() => {{ S.bulkApplying = true; for (const k of [{k1!r}, {k2!r}]) {{ const r = S.rows.find((x) => x.key === k);
      setField(r, 'chosen', ''); setField(r, 'type_chosen', '카과'); S.reviewed.delete(k); }}
      S.bulkApplying = false; banner(); S.checked = new Set([{k1!r}, {k2!r}]); renderDapji(); }})()""")
    p.evaluate("bulkSet(checkedRows(), 'type_chosen')")
    veil = p.locator(".veil").last
    veil.locator('.seg button[data-t="카과"]').click()
    # 확정하지 않는다는 말은 누르기 전에 창에서(열한 번째 써 보기 낮음: 누른 뒤에야 말했다)
    expect(veil).to_contain_text("계정이 빈 2건은 유형만 바꾸고 확정하지 않습니다")
    veil.get_by_role("button", name="2건 바꾸기").click()
    _settled(screen)
    said = p.evaluate("(document.getElementById('banner-wrap').innerText || '') + ' ' + ((document.getElementById('float-note') || {}).innerText || '')")
    assert "바꾼 건 없음" in said and "이미 카과" in said, said
    assert "· 확정" not in said and "확정으로 표시했습니다" not in said, said
    assert not p.evaluate(f"S.reviewed.has({k1!r}) || S.reviewed.has({k2!r})")


# ── 4 · 7. 계정표 가져오기: CSV 로도 직접 추가를 지우고, 지운 결과 · 실패를 그대로 알린다 ──

def _accounts_box(p):
    p.evaluate("""(() => { const small = (t, f) => el('button', { class: 'btn btn-sec btn-sm', type: 'button', text: t, onclick: f });
      const box = accountsActions({ name: '가나상사', accounts: null }, small, () => {});
      box.id = 'zz-acc'; document.getElementById('view').append(box); })()""")


def _routes(p, remove_ok=True):
    calls = []
    pv = {"chart": True, "count": 2, "custom_n": 1, "custom_over": [{"name": "(판)식대", "code": 811, "imported": "(판)복리후생비"}]}
    p.route("**/api/client-accounts-preview", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(pv)))
    p.route("**/api/basics-import", lambda r: r.fulfill(status=200, content_type="application/json",
                                                        body=json.dumps({"report": [{"kind": "계정과목", "file": "가상_계정.csv", "read": 2}]})))

    def remove(route):
        calls.append(route.request.post_data)
        if remove_ok:
            route.fulfill(status=200, content_type="application/json", body=json.dumps({"ok": True, "recheck": 3, "unconfirmed": 3}))
        else:
            route.fulfill(status=400, content_type="application/json", body=json.dumps({"error": "계정표 파일을 쓰지 못했습니다"}))
    p.route("**/api/client-accounts-remove", remove)
    return calls


def _import_csv(p):
    p.locator("#zz-acc input[type=file]").set_input_files({"name": "가상_계정.csv", "mimeType": "text/csv", "buffer": "코드,계정과목명\n811,복리후생비\n".encode()})
    v = p.locator(".veil", has_text="계정표 가져오기")
    v.locator(".custom-over input").check()
    v.get_by_role("button", name="가져오기").click()
    p.wait_for_timeout(400)


def test_walk10_review4_csv_import_also_drops_the_ticked_custom(screen):
    _home(screen)
    p = screen.page
    calls = _routes(p)
    _accounts_box(p)
    _import_csv(p)
    assert len(calls) == 1 and "(판)식대" in json.loads(calls[0])["name"]
    wrap = p.locator("#banner-wrap")
    expect(wrap).to_contain_text("직접 추가한 811 (판)식대는 지웠습니다")
    expect(wrap).to_contain_text("확정했던 3건 포함")


def test_walk10_review4_failed_custom_removal_is_reported(screen):
    _home(screen)
    p = screen.page
    _routes(p, remove_ok=False)
    _accounts_box(p)
    _import_csv(p)
    wrap = p.locator("#banner-wrap")
    expect(wrap).to_contain_text("지우지 못했습니다")
    expect(wrap).to_contain_text("계정표 파일을 쓰지 못했습니다")
    assert "는 지웠습니다" not in wrap.inner_text()


# ── 6. 한 건 조회: 채운 승인번호는 맞는 건이 없어지면 지운다 · 수임처가 다르면 채우지 않는다 ──

def _pg_one(screen, approvals, client=""):
    _home(screen)
    p = screen.page
    site = p.evaluate("api('/api/pg-sites').then((x) => (x.sites.find((s) => s.approval) || {}).name || '')")
    assert site
    rows = [dict(x, site=site) for x in approvals]
    p.evaluate("""(rows) => { window._realApi = window._realApi || api; window.api = async (path, body, opts) => {
        if (String(path) === '/api/pg-one') { const r = await window._realApi(path, body, opts); return { ...r, approvals: rows }; }
        if (String(path) === '/api/pg-sites') { const r = await window._realApi(path, body, opts);
          return { ...r, clients: [{ name: '가나상사', cards: [] }, { name: '다온인쇄', cards: [] }] }; }
        return window._realApi(path, body, opts); }; }""", rows)
    card = client + "|" if client else "direct"
    p.evaluate(f"S.pgCard = {card!r}; S.pgOne = {{ site: {site!r}, date: '2026-11-02', amount: '90,000', approval: '' }}; S.pgTab = 'one'")
    _go(screen, "pg")
    return p


def test_walk10_review4_auto_approval_is_cleared_when_nothing_matches(screen):
    p = _pg_one(screen, [{"date": "2026-11-02", "amount": 90000, "client": "가나상사", "no": "30012345"}], "가나상사")
    ap = p.get_by_label("승인번호")
    expect(ap).to_have_value("30012345")
    amt = p.get_by_label("금액")
    amt.fill("")
    amt.type("91000")
    expect(ap).to_have_value("")
    expect(p.locator(".appr-note")).to_contain_text("승인번호가 있어야 찾을 수 있습니다")
    assert "채웠습니다" not in p.locator(".appr-note").inner_text()


def test_walk10_review4_auto_approval_needs_one_row_of_that_client(screen):
    rows = [{"date": "2026-11-02", "amount": 90000, "client": "가나상사", "no": "30012345"},
            {"date": "2026-11-02", "amount": 90000, "client": "다온인쇄", "no": ""}]
    p = _pg_one(screen, rows, "다온인쇄")
    expect(p.get_by_label("승인번호")).to_have_value("")                   # 다온인쇄 건에는 번호가 없다
    p = _pg_one(screen, rows, "")
    expect(p.get_by_label("승인번호")).to_have_value("")                   # 카드번호를 직접 넣으면(수임처를 모름) 둘 중 어느 건인지 모른다
    p = _pg_one(screen, rows, "가나상사")
    expect(p.get_by_label("승인번호")).to_have_value("30012345")


# ── 8. 모두 처리하기 뒤 — 다른 칸에 쓰는 중이면 커서를 가져가지 않는다 ──

def test_walk10_review4_prepare_does_not_steal_focus_from_typing(screen):
    _home(screen)
    p = screen.page
    p.evaluate("""(() => { const i = el('input', { id: 'zz-typing', style: 'position:fixed;left:10px;top:10px;z-index:99' });
      document.body.append(i); i.focus(); i.value = '쓰는 중'; })()""")
    p.evaluate("doPrepare(null)")
    expect(p.locator("#banner-wrap")).to_contain_text("처리했습니다", timeout=20000)
    p.wait_for_timeout(300)
    assert p.evaluate("document.activeElement && document.activeElement.id") == "zz-typing"


# ── 9. 홈 한꺼번에 할 일: 담당자가 계정을 고른 건은 '계정 고름' ──

def test_walk10_review4_home_strip_says_picked_not_confirmed(screen):
    _prepare(screen)
    p = screen.page

    def pg(route):
        resp = route.fetch()
        body = resp.json()
        body.update(todo_open=0, manual_open=0, chosen_open=1)
        route.fulfill(response=resp, body=json.dumps(body))
    p.route("**/api/pg-results*", pg)
    _home(screen)
    strip = p.locator(".batch-strip")
    expect(strip).to_contain_text("계정 고름 · 가게 미기입 1건")
    assert "확정함" not in strip.inner_text()
