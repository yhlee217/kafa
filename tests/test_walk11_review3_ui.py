"""전체 시스템 열한 번째 써 보기 — 낮음 고침의 반박 검토 뒤 고침 화면 시험(2026-12-27). 합성 값만."""
from tests.test_screen_ui import _open, browser, expect, screen  # noqa: F401 — 같은 화면 시험 틀(browser · screen)


# ── ① 홈 '먼저 할 것' — 부가세 기한은 한 번만 ──

def test_walk11_review3_vat_deadline_shows_once(screen):
    _open(screen, "home")
    p = screen.page
    got = p.evaluate("""(() => {
      const d = { period: '2027-01', current: '2027-01', clients: [], behind: [],
        vat: [{ name: '부가세 2기 확정신고', due: '2027-01-25', days: 5, unfinished: 1, cycle: '' }],
        deadlines: [{ name: '부가세 2기 확정신고', date: '2027-01-25', days: 5, note: '' },
                    { name: '원천세 신고 · 납부', date: '2027-01-11', days: 3, note: '' }] };
      const secs = todoList({}, d);
      const dl = (secs.find(([t]) => t === '신고') || [0, []])[1].map((x) => x.textContent);
      const all = secs.flatMap(([, xs]) => xs.map((x) => x.textContent)).filter((t) => t.includes('부가세 2기 확정신고'));
      return [dl, all.length];
    })()""")
    assert len(got[0]) == 1 and "원천세" in got[0][0]
    assert got[1] == 1
    assert not screen.errors, screen.errors


# ── ② 올림 표시를 푼 뒤 커서 — 같은 줄의 [위하고에 올렸음 표시]로 ──

def test_walk11_review3_unmark_focus_finds_the_renamed_mark_button(screen):
    _open(screen, "home")
    p = screen.page
    got = p.evaluate("""(() => {
      const t = el('table', {}, el('tbody', {},
        el('tr', {}, el('td', { text: '가상상사_a.xls' }), el('td', {}, el('button', { type: 'button', text: '위하고에 올렸음 표시' }))),
        el('tr', {}, el('td', { text: '가상상사_b.xls' }), el('td', {}, el('button', { type: 'button', id: 'w11r3-mark', text: '위하고에 올렸음 표시' })))));
      document.querySelector('#view').append(t);
      const ok = focusBack({ tag: 'BUTTON', id: '', words: '올림 표시 풀기', row: '가상상사_b.xls', veil: false, head: '' });
      const at = document.activeElement && document.activeElement.id;
      t.remove();
      return [ok, at, FOCUS_SWAP['위하고에 올렸음 표시']];
    })()""")
    assert got == [True, "w11r3-mark", "올림 표시 풀기"]


# ── ③ 처리하기 알림 — 앞서 업로드본을 만든 거래 · 다른 파일과 겹친 거래를 따로 ──

def test_walk11_review3_prepare_says_duplicates_truthfully(screen):
    _open(screen, "home")
    p = screen.page
    got = p.evaluate("""[prepDupLines({ dup_skipped: 3, dup_before: 2 }), prepDupLines({ dup_skipped: 2, dup_before: 2 }),
                         prepDupLines({ dup_skipped: 1, dup_before: 0 }), prepDupLines({ dup_skipped: 0 })]""")
    assert got[0] == ["이미 업로드본을 만든 거래 2건은 뺐습니다.", "다른 파일과 겹친 거래 1건은 한 번만 넣었습니다."]
    assert got[1] == ["이미 업로드본을 만든 거래 2건은 뺐습니다."]
    assert got[2] == ["다른 파일과 겹친 거래 1건은 한 번만 넣었습니다."]
    assert got[3] == []


# ── ④ 일부만 겹친 파일 — 처리할 때 빠지는 수 · 다른 수임처와 겹친 수 · 달을 고른 파일 ──

def test_walk11_review3_partial_put_title_counts_what_is_kept(screen):
    _open(screen, "home")
    p = screen.page
    title = p.evaluate("""(() => { S.putBannerEl = null;
      putBanner('', { ok: 1, skip: 0, cancel: 0, grid: 0, months: [], skipNames: [],
                      parts: [{ new: 2, own: 1, other: 3, names: ['가상주유소'] }] }, [], '가상상사');
      return S.bannerNow.textContent; })()""")
    assert "새 거래 2건" in title and "이미 있는 1건은 처리할 때 뺍니다" in title
    assert "다른 수임처와 겹친 3건은 이 수임처에도 들어갑니다" in title
    assert "겹친 4건" not in title


def test_walk11_review3_split_put_drops_pre_split_counts(screen):
    _open(screen, "home")
    p = screen.page
    got = p.evaluate("""(async () => {
      const realApi = api, realSplit = monthSplitDialog, realAsk = askDuplicate;
      let n = 0;
      api = async (path, body) => {
        n++;
        if (n === 1) return { ok: false, duplicate: { rows: 5, new: 2, own: 3, new_names: ['가상약국'], found: [{ client: '가상상사', rows: 3 }] } };
        if (n === 2) return { ok: false, split: { months: [{ month: '2026-10', rows: 3, state: 'open' }, { month: '2026-11', rows: 2, state: 'now' }] } };
        return { ok: true, put: [{ month: '2026-11', new: 2, dup: 0 }], files: ['11월.xlsx'] };
      };
      monthSplitDialog = async () => ['2026-11'];
      askDuplicate = async () => true;
      try {
        const f = new File(['x'], '10-11월.xlsx');
        const k = await putFile('가상상사', f);
        S.monthNotes = [];
        return [k, f._partial];
      } finally { api = realApi; monthSplitDialog = realSplit; askDuplicate = realAsk; }
    })()""")
    assert got == [1, None]


# ── ⑤ 홈 '위하고에 올리기' 줄 단추 이름 ──

def test_walk11_review3_home_upload_row_uses_the_one_name(screen):
    _open(screen, "home")
    p = screen.page
    got = p.evaluate("""(() => {
      const d = { period: '2026-11', current: '2026-11', behind: [], vat: [], deadlines: [],
        clients: [{ client: '가상상사', stage: 'upload', uploads: 1, uploads_done: 0 }] };
      const up = todoList({}, d).find(([t]) => t === '위하고에 올리기')[1][0];
      return [...up.querySelectorAll('button')].map((b) => b.textContent);
    })()""")
    assert "위하고에 올렸음 표시" in got and "올렸음 표시" not in got


# ── ⑨ 합쳐 온 이름으로 찾으면 '(합쳐 온 곳: …)' ──

def test_walk11_review3_client_search_labels_merged_name(screen):
    import json as _json
    p = screen.page

    def fake(route):
        got = route.fetch()
        body = got.json()
        cs = body.get("clients") or []
        if cs:
            cs[0]["former"], cs[0]["merged_from"] = [], ["가상합친곳"]
        if len(cs) > 1:
            cs[1]["former"], cs[1]["merged_from"] = ["가상옛이름"], []
        route.fulfill(response=got, body=_json.dumps(body, ensure_ascii=False), headers={**got.headers, "content-type": "application/json"})
    p.route("**/api/clients", fake)
    try:
        _open(screen, "clients")
        q = p.get_by_role("searchbox", name="수임처 찾기")
        q.fill("가상합친곳")
        expect(p.locator("#view .old-name").first).to_have_text("(합쳐 온 곳: 가상합친곳)")
        q.fill("가상옛이름")
        expect(p.locator("#view .old-name").first).to_have_text("(예전 이름: 가상옛이름)")
    finally:
        p.unroute("**/api/clients")
    assert not screen.errors, screen.errors
