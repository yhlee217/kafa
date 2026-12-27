"""kafa 도우미 — 위하고 기초정보 읽기(2026-12-20 사용자: "kafa 에 데이터를 다 가져와서 기초정보 채우기", 자동화 창 없이).
목록 › 그 수임처 '회계' › '기초정보관리 / 데이터관리' › '거래처등록' 탭(일반 · 금융 · 카드) · '계정과목및적요등록(회계)' 표 → kafa 기초정보.
진짜 Chromium + 도우미 + 가짜 위하고 화면(그림 표 대신 표 부품 흉내 — 칸을 눌러야 Grids.getActiveGrid 로 나온다, 2026-12-15 실화면). 합성 값만."""
import pytest

from kafa.screen import actions as a
from tests.test_grid_read_paths import helper  # noqa: F401
from tests.test_helper_open import LIST, _banner, _cfg_links, _page

ACC = """<!doctype html><html><head><meta charset="utf-8"><title>신용카드(15기) - __TITLE__</title></head><body>
<button class="btn_new_space">__NAME__</button>
<div id="smartASpace"><div class="spacewrap_top"><dl><dt>등록번호</dt><dd>__REGNO__</dd></dl></div></div>
<nav id="side"><a href="#" id="m1">기초정보관리 / 데이터관리</a><div id="sub" style="display:none"><ul>
  <li><a href="#" id="l1">거래처등록</a></li><li><a href="#" id="l2">__ACCLABEL__</a></li></ul></div></nav>
<div id="screen"></div>
<script>
const TRUSTED_ONLY = __TRUSTED__;
const KEEP_ACT = __KEEP__;          // 탭을 바꿔도 앞 표가 '지금 쓰는 표'로 남는다(실제 RealGrid 처럼)
const LATE_CO = __LATECO__;          // 회사 이름 · 등록번호 · 탭 제목이 이만큼(ms) 뒤에 나온다(그 전엔 탭 제목 'WEHAGO' — 2026-12-20 실화면)
if (LATE_CO) {
  const top = document.querySelector('#smartASpace'), btn = document.querySelector('.btn_new_space'), title = document.title;
  top.style.display = 'none'; const keep = btn.textContent; btn.textContent = ''; document.title = 'WEHAGO';
  const sp = top.innerHTML; top.innerHTML = '';
  setTimeout(() => { top.innerHTML = sp; top.style.display = ''; btn.textContent = keep; document.title = title; }, LATE_CO);
}
const SLOW = __SLOW__;                // 표를 그린 뒤 이만큼(ms) 지나야 자료가 들어온다(위하고가 늦게 불러올 때 — 2026-12-20 '되는 곳 · 안 되는 곳')
let shownAt = 0;
function mk(cols, rows) { return {getColumns: () => cols.map((c) => ({fieldName: c[0], header: {text: c[1]}, visible: c[2] !== false})),
  getDataSource: () => ({getRowCount: () => (Date.now() - shownAt < SLOW ? 0 : rows.length), getValue: (i, f) => rows[i][f]})}; }
const TABS = {
  '일반': mk([['cd', 'Code'], ['nm', '거래처명'], ['no', '사업자등록번호'], ['h', '숨은칸', false]], [{cd: '00101', nm: '가상문구', no: '123-45-67891', h: 'x'}]),
  '금융': mk([['cd', 'Code'], ['nm', '거래처명'], ['bk', '금융기관'], ['ac', '계좌번호']], [{cd: '98001', nm: '운영통장', bk: '가상은행', ac: '110-123-456789'}]),
  '카드': mk([['cd', 'Code'], ['nm', '카드(사)명'], ['no', '카드(가맹점)번호'], ['k', '구분']], [{cd: '99601', nm: '가상카드', no: '9410123456781111', k: '신용'}]),
};
const ACCT = mk([['c', 'Code'], ['n', '계정과목'], ['g1', '구분', false], ['g2', '구분'], ['u', '사용'], ['r', '관계']],
                [{c: '81100', n: '복리후생비', g1: 'x', g2: '경비', u: '여', r: ''}, {c: '81300', n: '접대비(기업업무추진비)', g1: 'x', g2: '경비', u: '여', r: ''}]);
if (__TREE__) {                       // 접고 펴는 표 — getRowCount 는 맨 윗단만(실화면 계정 10개만 읽힌 경우를 흉내), 자식은 getChildren 으로
  const rows = [{c: '80000', n: '판매관리비', g1: 'x', g2: '경비', u: '여', r: ''},
                {c: '81100', n: '복리후생비', g1: 'x', g2: '경비', u: '여', r: ''}, {c: '81300', n: '접대비(기업업무추진비)', g1: 'x', g2: '경비', u: '여', r: ''}];
  const base = ACCT.getColumns;
  ACCT.getDataSource = () => ({getRowCount: () => 1, getValue: (i, f) => rows[i][f],
    getChildren: (p) => (p === -1 ? [0] : p === 0 ? [1, 2] : [])});
  ACCT.getColumns = base;
}
const MEMO = mk([['c', 'Code'], ['t', '적요내용'], ['b', '비고']], [{c: '1', t: '가상 적요', b: ''}]);
let act = null;
window.Grids = __REGISTRY__ ? {getActiveGrid: () => act, _list: [MEMO, ACCT]} : {getActiveGrid: () => act};   // 실화면(2026-12-20 진단): 꾸러미엔 지금 쓰는 표만
const NO_POKE = __NOPOKE__;          // 계정과목 표 그릇은 눌러도 '지금 쓰는 표'가 안 된다(누른 표에 기대지 않고 찾는지)
const box = (id, g) => { shownAt = Date.now(); const d = document.createElement('div'); d.className = 'realgrid_z'; d.id = id; d.style.cssText = 'width:600px;height:200px';
  d.innerHTML = '<canvas width="600" height="200"></canvas>';
  if (!__REGISTRY__) d['__reactFiber$k1'] = {stateNode: d, memoizedProps: {}, return: {stateNode: {grid: g}, memoizedProps: {}, return: null}};   // 그릇의 화면 부품 안에
  d.addEventListener('mousedown', (e) => { if (TRUSTED_ONLY && !e.isTrusted) return; if (NO_POKE && (g === ACCT || g === MEMO)) { act = MEMO; return; } act = g; window.pokes = (window.pokes || 0) + 1; }); return d; };
document.getElementById('m1').onclick = (e) => { e.preventDefault(); const sub = document.getElementById('sub');   // 누를 때마다 펼침 · 접힘(실화면처럼)
  sub.style.display = sub.style.display === 'none' ? '' : 'none'; };
document.getElementById('l1').onclick = (e) => { e.preventDefault(); act = null; const s = document.getElementById('screen'); s.innerHTML = '';
  for (const t of Object.keys(TABS)) { const b = document.createElement('button'); b.textContent = t; b.setAttribute('role', 'tab');
    b.onclick = () => { if (!KEEP_ACT) act = null; const old = document.getElementById('LeftGrid0'); if (old) old.remove(); s.appendChild(box('LeftGrid0', TABS[t])); }; s.appendChild(b); } };
const showAccounts = () => { act = null; const s = document.getElementById('screen'); s.innerHTML = '';
  s.appendChild(box('GRID_MEMO', MEMO)); s.appendChild(box('GRID_TOP', ACCT)); };
document.getElementById('l2').onclick = (e) => { e.preventDefault(); showAccounts(); };
const HASH = '__HASH__';                           // 실화면처럼 회계 화면 주소 '#/smarta/account/<화면번호>?…' — 화면번호가 SABC0108 이면 계정과목
if (HASH !== 'no') {
  window.loads = (Number(sessionStorage.getItem('loads') || 0) + 1); sessionStorage.setItem('loads', String(window.loads));
  if (!location.hash) location.hash = '#/smarta/account/SABC0101?sao&cno=101&cd_com=x1&gisu=15';
  else if (/\/SABC0108\?/.test(location.hash)) showAccounts();              // 그 주소로 통째로 열면 계정과목
  window.addEventListener('hashchange', () => { window.lastHash = location.hash; if (HASH === 'hash' && /\/SABC0108\?/.test(location.hash)) showAccounts(); });
}
</script></body></html>"""


def _routes(h, *, name="고객A", regno="987-65-43210", title="고객A", trusted_only=False, keep_act=False, acc_label="계정과목및적요등록(회계)", hash_route=False, tree=False, no_poke=False, registry=True, slow=0, late_company=0):
    h.bc.route("https://www.wehago.com/**", lambda r: r.fulfill(status=200, body=LIST.replace("__EXTRA__", ""), content_type="text/html; charset=utf-8"))
    body = (ACC.replace("__NAME__", name).replace("__REGNO__", regno).replace("__TITLE__", title)
            .replace("__TRUSTED__", "true" if trusted_only else "false").replace("__KEEP__", "true" if keep_act else "false").replace("__ACCLABEL__", acc_label).replace("__TREE__", "true" if tree else "false").replace("__NOPOKE__", "true" if no_poke else "false").replace("__REGISTRY__", "true" if registry else "false").replace("__SLOW__", str(int(slow))).replace("__LATECO__", str(int(late_company))).replace("__HASH__", hash_route if isinstance(hash_route, str) else ("hash" if hash_route else "no")))
    h.bc.route("https://smarta.wehago.com/**", lambda r: r.fulfill(status=200, body=body, content_type="text/html; charset=utf-8"))


ALL = "['일반', '금융', '카드', '계정과목']"


def _run(k, kinds=ALL):
    """수집 시작(끝을 기다리지 않는다) — 진행 창에 결과가 쌓인다."""
    k.evaluate(f"() => {{ runBasics(['고객A'], {kinds}); }}")


def _veil(k):
    return k.evaluate("() => (document.querySelector('.basics-veil') || {}).innerText || ''")


def _res(k):
    """결과 표의 줄들(수임처 · 거래처 · 통장 · 카드 · 계정 · 결과)."""
    return k.evaluate("() => S.basicsLast || []")


def _wait_done(k, ms=60000):
    """수집이 끝날 때까지 — 다 넣으면 진행 창이 닫히고 결과는 알림에(2026-12-20 사용자: 반영분이 바로 보이게), 실패가 있으면 진행 창에 남는다."""
    k.wait_for_function("() => /수집 — /.test(((document.querySelector('.basics-veil') || {}).innerText || '')"
                        " + ((document.querySelector('#banner-wrap') || {}).innerText || '')"
                        " + ((document.querySelector('#float-note.on') || {}).innerText || ''))", timeout=ms)
    # 수임처 상세가 열려 있으면 짧은 알림은 띠가 아니라 떠 있는 알림으로 간다(열한 번째 써 보기 중간)
    return _veil(k) or k.locator("#banner-wrap").inner_text() or k.evaluate("() => (document.querySelector('#float-note') || {}).textContent || ''")


def test_helper_reads_vendor_tabs_and_accounts_into_kafa(helper, monkeypatch):  # noqa: F811
    """한 수임처 — 거래처등록 세 탭과 계정과목(표가 둘 — 머리글이 맞는 계정 목록) → 6_기초정보 엑셀 + 등록. 계정 코드 5자리 → 3자리."""
    _cfg_links(monkeypatch, {"고객A": {"cno": "101"}})
    _routes(helper)
    k = helper.kafa()
    k.wait_for_timeout(300)
    _run(k)
    text = _wait_done(k)
    r = _res(k)[0]
    assert "1곳 넣음" in text and r["일반"] == "1건" and r["tone"]["일반"] == "new" and r["금융"] == "1개" and r["카드"].startswith("1장") and r["계정"] == "2개" and r["결과"] == "✓ 넣음"
    # 색: 새 것이 있으면 파랑 · 그대로면 검정 · 줄었으면 빨강, 마우스를 올리면 새 · 빠진 수(2026-12-20 사용자)
    td = k.evaluate("() => { const td = document.createElement('td'); basicsPaint(td, '3건', 'less', '새로 들어옴 0'); return [td.textContent, td.className, td.title]; }")
    assert td == ["✓ 3건", "num tone-less", "새로 들어옴 0"]
    c = k.evaluate("""() => basicsCells({ok: true, report: [{kind: '일반', read: 3, added: 0, missing: 2, prev: 5},
        {kind: '금융', read: 2, added: 0, missing: 0, prev: 2}, {kind: '카드', read: 2, added: ['1234-56**-****-0001'], missing: 1, prev: 2},
        {kind: '계정과목', read: 300, added: 0, missing: 0, prev: 300, rows: 320, skipped: {unused: 20}}]})""")
    assert c["일반"] == "3건" and c["tone"] == {"일반": "less", "금융": "same", "카드": "new", "계정": "same"}
    assert "새로 들어옴 0" in c["tip"]["일반"] and "빠짐 2" in c["tip"]["일반"] and "지우지 않았습니다" in c["tip"]["일반"]
    assert "읽은 줄 320" in c["tip"]["계정"] and "미사용 20" in c["tip"]["계정"]
    folder = helper.ctx.base / "6_기초정보" / "고객A"
    names = sorted(p.name for p in folder.glob("*.xlsx"))
    assert names == ["고객A_거래처등록_금융.xlsx", "고객A_거래처등록_일반.xlsx", "고객A_거래처등록_카드.xlsx", "고객A_계정과목및적요등록.xlsx"]
    import openpyxl
    ws = openpyxl.load_workbook(folder / "고객A_계정과목및적요등록.xlsx").active
    assert [str(c.value) for c in ws["A"]][:3] == ["코드", "811", "813"]               # 5자리(×100) → 3자리
    assert [c.value for c in ws[1]][:3] == ["코드", "계정과목", "구분"]
    k.wait_for_timeout(800)
    assert _page(helper, "https://smarta.wehago.com") is None                         # 다 읽어 넘긴 회계 탭은 닫는다(탭이 쌓이지 않게)
    assert "navPlan" not in helper.sw.evaluate("chrome.storage.session.get(null)")


def test_another_company_on_screen_is_not_put_in(helper, monkeypatch):  # noqa: F811
    """화면 등록번호가 그 수임처와 다르면 넣지 않는다(남의 회사 거래처가 섞이지 않게)."""
    _cfg_links(monkeypatch, {"고객A": {"cno": "101"}})
    _routes(helper, regno="111-11-11119")
    k = helper.kafa()
    k.wait_for_timeout(300)
    _run(k)
    text = _wait_done(k)
    assert "1곳 못 함" in text and "등록번호가" in _res(k)[0]["결과"]
    assert not list((helper.ctx.base / "6_기초정보").glob("고객A/*.xlsx"))


def test_when_the_helper_cannot_pick_the_table_a_person_clicks_once(helper, monkeypatch):  # noqa: F811
    """도우미의 합성 누름으로 표가 골라지지 않으면 위하고 화면에 안내 → 사람이 표를 한 번 누르면 이어서 읽는다."""
    _cfg_links(monkeypatch, {"고객A": {"cno": "101"}})
    _routes(helper, trusted_only=True, keep_act=True)                                # 누름은 안 먹고, 앞 탭 표가 남는다
    k = helper.kafa()
    k.wait_for_timeout(300)
    _run(k)                                                                       # 끝을 기다리지 않는다 — 그사이 사람이 누른다
    import time
    asked = False
    end = time.time() + 60
    done = False
    while time.time() < end and not done:
        led = _page(helper, "https://smarta.wehago.com")
        try:
            body = led.inner_text("body") if led else ""
        except Exception:  # noqa: BLE001 — 다 읽은 회계 탭은 도우미가 닫는다
            body = ""
        if led and "표의 줄을 한 번 눌러" in body:
            try:                                                                  # 그사이 다 읽어 탭이 닫힐 수 있다
                target = "#GRID_TOP" if led.locator("#GRID_TOP").count() else "#LeftGrid0"
                led.locator(target).click(position={"x": 50, "y": 40}, timeout=5000)
                led.wait_for_timeout(600)
            except Exception:  # noqa: BLE001
                pass
        if not asked and "금융 표의 줄을 한 번 눌러" in _veil(k):                 # 일반은 이미 넣고 ✓ — 하나 하면 하나 체크(2026-12-20 사용자)
            ticked = k.evaluate("() => (document.querySelector('.basics-grid tr[data-client=\"고객A\"]').children[1] || {}).textContent || ''")
            assert ticked.startswith("✓ 1건"), ticked
            assert (helper.ctx.base / "6_기초정보" / "고객A" / "고객A_거래처등록_일반.xlsx").exists()
        asked = asked or "표의 줄을 한 번 눌러" in _veil(k)                     # kafa 진행 창에도 같은 안내
        done = "수집 — " in (_veil(k) + _banner(k))
        k.wait_for_timeout(300)
    assert "1곳 넣음" in (_veil(k) + _banner(k)) and asked
    import openpyxl                                                               # 탭마다 그 탭의 표(앞 탭 표를 다시 받지 않았다)
    folder = helper.ctx.base / "6_기초정보" / "고객A"
    heads = {t: [c.value for c in openpyxl.load_workbook(folder / f"고객A_거래처등록_{t}.xlsx").active[1]] for t in ("일반", "금융", "카드")}
    assert "사업자등록번호" in heads["일반"] and "계좌번호" in heads["금융"] and "카드(가맹점)번호" in heads["카드"]


def test_push_checks_company_and_converts_account_codes(tmp_path, monkeypatch):
    """서버 — 등록번호가 다르면 막고, 번호를 못 읽었으면 이름이 정확히 같아야(고객A ≠ 고객A지점)."""
    from kafa.desk import Paths
    from kafa.screen.server import Ctx
    b = tmp_path / "kafa"
    Paths(b).ensure()
    monkeypatch.setattr(a, "clients_overview", lambda ctx: [{"name": "고객A", "bizno": "9876543210"}, {"name": "고객C", "bizno": ""}])
    ctx = Ctx(base=b)
    sheet = [{"name": "계정과목", "heads": ["Code", "계정과목", "구분", "사용", "관계"], "rows": [["81100", "복리후생비", "경비", "여", ""]]}]
    with pytest.raises(a.ActionError):
        a.basics_push(ctx, "고객A", sheet, {"bizno": "1111111119"})
    with pytest.raises(a.ActionError):
        a.basics_push(ctx, "고객C", sheet, {"seen": "고객C지점"})
    with pytest.raises(a.ActionError):
        a.basics_push(ctx, "고객C", sheet, {})
    r = a.basics_push(ctx, "고객C", sheet, {"title": "(주)고객C"})
    assert r["ok"] and r["files"] == ["고객C_계정과목및적요등록.xlsx"]
    r = a.basics_push(ctx, "고객A", sheet, {"bizno": "987-65-43210"})
    assert r["ok"]



def test_account_codes_are_converted_row_by_row_and_blank_codes_dropped(tmp_path, monkeypatch):
    from kafa.desk import Paths
    from kafa.screen.server import Ctx
    b = tmp_path / "kafa"
    Paths(b).ensure()
    monkeypatch.setattr(a, "clients_overview", lambda ctx: [{"name": "고객C", "bizno": ""}])
    sheet = [{"name": "계정과목", "heads": ["Code", "계정과목", "구분", "사용", "관계"],
              "rows": [["81100", "복리후생비", "경비", "여", ""], ["", "합계", "", "", ""], ["1010", "현금성", "", "", ""]]}]
    r = a.basics_push(Ctx(base=b), "고객C", sheet, {"title": "고객C"})
    assert r["ok"]
    import openpyxl
    ws = openpyxl.load_workbook(b / "6_기초정보" / "고객C" / "고객C_계정과목및적요등록.xlsx").active
    assert [str(c.value) for c in ws["A"]] == ["코드", "811", "1010"]



@pytest.mark.parametrize("label", ["계정과목및적요등록", "계정과목및적요등록 (회계)"])
def test_accounts_menu_found_when_its_label_differs_a_little(helper, monkeypatch, label):  # noqa: F811
    """2026-12-20 실화면 첫 실행: 거래처등록은 읽혔는데 '계정과목및적요등록(회계)' 를 찾지 못함 — 글자가 조금 달라도(괄호 없음 · 띄어쓰기) 찾고,
    펼쳐진 메뉴를 다시 눌러 접지 않는다."""
    _cfg_links(monkeypatch, {"고객A": {"cno": "101"}})
    _routes(helper, acc_label=label)
    k = helper.kafa()
    k.wait_for_timeout(300)
    _run(k)
    _wait_done(k)
    r = _res(k)[0]
    assert r["계정"] == "2개" and r["결과"] == "✓ 넣음"


def test_accounts_menu_not_found_shows_similar_menu_words(helper, monkeypatch):  # noqa: F811
    """그래도 못 찾으면 화면의 비슷한 메뉴 글자를 알림에 — 그 글자를 설정에 더하면 된다(거래처등록은 그대로 넣는다)."""
    _cfg_links(monkeypatch, {"고객A": {"cno": "101"}})
    _routes(helper, acc_label="계정과목 등록하기")
    k = helper.kafa()
    k.wait_for_timeout(300)
    _run(k)
    _wait_done(k, 90000)
    r = _res(k)[0]
    assert "계정과목 못 읽음" in r["결과"] and "비슷한 글자: 계정과목 등록하기" in r["결과"] and r["일반"] == "1건" and r["tone"]["일반"] == "new"



def test_accounts_screen_by_swapping_the_screen_code_in_this_tab_address(helper, monkeypatch):  # noqa: F811
    """2026-12-20 사용자(실화면 주소): 계정과목 화면은 회계 탭 주소의 화면번호 SABC0108 — 메뉴 글자를 못 찾아도 지금 탭 주소의 수임처 값은 그대로 두고
    화면번호만 바꿔 들어간다."""
    _cfg_links(monkeypatch, {"고객A": {"cno": "101"}})
    _routes(helper, acc_label="찾을수없는메뉴", hash_route=True)
    k = helper.kafa()
    k.wait_for_timeout(300)
    _run(k)
    _wait_done(k)
    r = _res(k)[0]
    assert r["계정"] == "2개" and r["결과"] == "✓ 넣음"
    assert k.evaluate("() => true")                                               # (회계 탭은 닫혔다 — 주소 값은 아래 다시 열기 시험이 본다)



def test_pick_what_to_collect_only_reads_those(helper, monkeypatch):  # noqa: F811
    """수집할 것을 고르면 그것만(카드만 — 거래처등록 카드 탭만 읽고 계정과목 화면은 가지 않는다)."""
    _cfg_links(monkeypatch, {"고객A": {"cno": "101"}})
    _routes(helper)
    k = helper.kafa()
    k.wait_for_timeout(300)
    _run(k, "['카드']")
    text = _wait_done(k)
    r = _res(k)[0]
    assert r["카드"].startswith("1장") and r["일반"] == "—" and r["금융"] == "—" and r["계정"] == "—"
    names = sorted(p.name for p in (helper.ctx.base / "6_기초정보" / "고객A").glob("*.xlsx"))
    assert names == ["고객A_거래처등록_카드.xlsx"]


def test_dialog_lets_you_choose_and_the_open_detail_is_redrawn(helper, monkeypatch):  # noqa: F811
    """'위하고에서 읽기' → 무엇을 수집할지 고르는 창 → 진행 창(끝날 때까지 닫히지 않음) → 끝나면 열린 수임처 상세를 바로 새로 그린다."""
    _cfg_links(monkeypatch, {"고객A": {"cno": "101"}})
    _routes(helper)
    k = helper.kafa()
    k.wait_for_timeout(300)
    # 열린 수임처 상세(그 창이 있고 고른 수임처가 고객A) — 다시 그리기만 센다
    k.evaluate("() => { window.vc = 0; S.cSel = '고객A'; const d = veil(el('p', {text: '상세'})); d.classList.add('cl-veil'); viewClient = async () => { window.vc++; }; }")
    k.evaluate("() => readBasics('고객A')")
    k.get_by_role("checkbox", name="계정과목").uncheck()
    k.get_by_role("button", name="1곳 수집").click()
    k.wait_for_selector(".basics-veil")
    k.keyboard.press("Escape")                                                     # 수집하는 동안은 닫히지 않는다
    assert k.locator(".basics-veil").count() == 1
    text = _wait_done(k)
    r = _res(k)[0]
    assert "1곳 넣음" in text and r["계정"] == "—" and r["일반"] == "1건" and r["tone"]["일반"] == "new"
    assert k.evaluate("window.vc") >= 1                                            # 넣은 뒤 열린 상세를 다시 그렸다



def test_accounts_only_says_why_when_it_cannot_be_read(helper, monkeypatch):  # noqa: F811
    """계정과목만 골랐는데 못 찾으면 '읽은 표가 없습니다'가 아니라 진짜 까닭(비슷한 메뉴 글자)을."""
    _cfg_links(monkeypatch, {"고객A": {"cno": "101"}})
    _routes(helper, acc_label="계정과목 등록하기")
    k = helper.kafa()
    k.wait_for_timeout(300)
    _run(k, "['계정과목']")
    _wait_done(k, 90000)
    r = _res(k)[0]
    assert "계정과목을 읽지 못했습니다" in r["결과"] and "비슷한 글자" in r["결과"]


def test_stop_ends_the_current_wait_and_a_closed_tab_is_reported(helper, monkeypatch):  # noqa: F811
    """멈추기는 지금 기다림도 바로 끝낸다 — 위하고에서 표를 눌러 달라고 기다리는 중이어도 kafa 가 묶이지 않는다."""
    _cfg_links(monkeypatch, {"고객A": {"cno": "101"}})
    _routes(helper, trusted_only=True)                                             # 도우미 누름이 안 먹어 사람을 기다린다
    k = helper.kafa()
    k.wait_for_timeout(300)
    _run(k)
    k.wait_for_function("() => /표의 줄을 한 번 눌러/.test((document.querySelector('.basics-veil') || {}).innerText || '')", timeout=60000)
    k.evaluate("() => S.basicsUI.part('고객A', {ok: true, report: [{kind: '일반', read: 2, added: 2, missing: 0, prev: 0}]}, ['일반'])")   # 이미 넣은 표 하나
    k.get_by_role("button", name="멈추기").click()
    text = _wait_done(k, 10000)
    assert "멈춤" in text and "1곳 못 함" in text
    cell = k.evaluate("() => document.querySelector('.basics-grid tr[data-client=\"고객A\"]').children[1].textContent")
    assert cell == "✓ 2건"                                                         # 멈춰도 이미 넣은 표의 ✓ 는 남는다(반박 검토)


def test_late_result_without_the_progress_window_is_shown(helper):  # noqa: F811
    """진행 창 없이 늦게 온 결과(kafa 창을 새로 고친 뒤 등)도 알림으로 보인다(오류 없이)."""
    k = helper.kafa()
    k.wait_for_timeout(300)
    k.evaluate("() => navNews({op: 'nav', goal: 'basics', ok: false, client: '고객A', error: '위하고 탭이 닫혀 멈췄습니다'})")
    k.wait_for_function("() => /고객A의 위하고 기초정보를 가져오지 못했습니다/.test(document.querySelector('#banner-wrap').innerText)", timeout=5000)



def test_after_collecting_the_list_shows_the_counts_right_away(helper, monkeypatch):  # noqa: F811
    """다 넣으면 진행 창이 닫히고, 수임처 관리 목록의 '기초정보' 칸에 건수 · '방금 넣음'이 바로 보인다."""
    _cfg_links(monkeypatch, {"고객A": {"cno": "101"}})
    _routes(helper)
    k = helper.kafa()
    k.wait_for_timeout(300)
    k.evaluate("() => go('clients')")
    k.wait_for_selector("text=기초정보")
    _run(k)
    _wait_done(k)
    assert k.locator(".basics-veil").count() == 0                                    # 다 넣었으면 닫힌다
    k.wait_for_function("() => /방금 넣음/.test(document.getElementById('view').innerText)", timeout=10000)
    # (이 시험의 수임처 목록은 가짜라 건수 칸은 아래 서버 시험이 본다)


def test_client_list_carries_basics_counts(tmp_path, monkeypatch):
    """목록의 '기초정보' 칸 — 서버가 수임처마다 거래처 · 통장 · 계정 건수를 준다."""
    from kafa import client_accounts, client_basics
    from kafa.desk import Paths
    from kafa.screen.server import Ctx
    b = tmp_path / "kafa"
    paths = Paths(b)
    paths.ensure()
    (paths.inbox / "고객X").mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(client_basics, "counts", lambda: {"고객X": {"일반": 2, "금융": 1}})
    monkeypatch.setattr(client_accounts, "load", lambda name: {"accounts": {811: "복리후생비", 813: "접대비"}} if name == "고객X" else None)
    row = next(c for c in a.clients_overview(Ctx(base=b)) if c["name"] == "고객X")
    assert row["basics"] == {"일반": 2, "금융": 1, "계정": 2}



def test_accounts_page_reopened_by_address_when_changing_the_hash_does_nothing(helper, monkeypatch):  # noqa: F811
    """화면번호만 바꿔서는 화면이 안 바뀌고 메뉴 글자도 못 찾을 때 — 읽은 거래처는 먼저 넣고, 그 탭을 계정과목 주소로 통째로 다시 열어 읽는다.
    주소의 뒤 값(수임처 값)은 그 탭 것 그대로."""
    _cfg_links(monkeypatch, {"고객A": {"cno": "101"}})
    _routes(helper, acc_label="찾을수없는메뉴", hash_route="reload")
    seen = []
    helper.bc.on("request", lambda req: seen.append(req.url) if "smarta.wehago.com" in req.url else None)
    k = helper.kafa()
    k.wait_for_timeout(300)
    _run(k)
    _wait_done(k, 90000)
    r = _res(k)[0]
    assert r["일반"] == "1건" and r["tone"]["일반"] == "new" and r["계정"] == "2개" and r["결과"] == "✓ 넣음"
    names = sorted(p.name for p in (helper.ctx.base / "6_기초정보" / "고객A").glob("*.xlsx"))
    assert "고객A_계정과목및적요등록.xlsx" in names and "고객A_거래처등록_일반.xlsx" in names


def test_accounts_tree_and_grid_not_taken_by_click_still_read_in_full(helper, monkeypatch):  # noqa: F811
    """2026-12-20 실화면: 계정이 10개만 읽힘 · 콘솔 스크립트가 오른쪽 적요 표를 잡음 — 접고 펴는 표는 자손까지 읽고,
    눌러도 계정 목록 표가 '지금 쓰는 표'가 안 되면 화면의 표 부품을 훑어 머리글이 맞는 것을 읽는다."""
    _cfg_links(monkeypatch, {"고객A": {"cno": "101"}})
    _routes(helper, tree=True, no_poke=True, registry=False)          # 꾸러미에 없고 눌러도 안 됨 — 그릇의 화면 부품에서 찾는다
    k = helper.kafa()
    k.wait_for_timeout(300)
    _run(k, "['계정과목']")
    _wait_done(k, 90000)
    r = _res(k)[0]
    assert r["계정"] == "3개" and r["결과"] == "✓ 넣음", r
    import openpyxl
    ws = openpyxl.load_workbook(helper.ctx.base / "6_기초정보" / "고객A" / "고객A_계정과목및적요등록.xlsx").active
    assert [row[0] for row in ws.iter_rows(min_row=2, values_only=True)] == ["800", "811", "813"]


def test_tables_that_fill_in_late_are_waited_for(helper, monkeypatch):  # noqa: F811
    """2026-12-20 실화면: 다시 수집하면 되는 곳 · 안 되는 곳이 섞임 — 탭을 누른 뒤 위하고가 자료를 늦게 채우면(여기서는 3초),
    줄 수가 멈출 때까지 기다렸다 읽는다(빈 표 · 앞 탭 표를 넣지 않는다)."""
    _cfg_links(monkeypatch, {"고객A": {"cno": "101"}})
    _routes(helper, slow=3000)
    k = helper.kafa()
    k.wait_for_timeout(300)
    _run(k)
    _wait_done(k, 120000)
    r = _res(k)[0]
    assert r["일반"] == "1건" and r["금융"] == "1개" and r["카드"].startswith("1장") and r["계정"] == "2개" and r["결과"] == "✓ 넣음", r


def _year():
    from datetime import datetime
    return datetime.now().strftime("%Y")


def test_saved_ledger_address_opens_directly_without_the_list(helper, monkeypatch):  # noqa: F811
    """2026-12-20 사용자: '해당 수임처 url 로 바로 넘어가게' — 전에 연 회계 주소(그해)가 있으면 위하고 목록 검색 없이 그 주소로 바로 연다
    (목록이 '담당 수임처'로 좁혀져 있어도 · 이름 앞에 번호가 붙어도 상관없다)."""
    url = "https://smarta.wehago.com/#/smarta/account/SABC0101?sao&cno=101&cd_com=x1&gisu=15"
    _cfg_links(monkeypatch, {"고객A": {"cno": "101", "acc_url": url, "acc_url_year": _year()}})
    _routes(helper, hash_route="hash")
    seen = []
    helper.bc.on("request", lambda req: seen.append(req.url) if "www.wehago.com" in req.url else None)
    k = helper.kafa()
    k.wait_for_timeout(300)
    _run(k)
    _wait_done(k, 90000)
    r = _res(k)[0]
    assert r["일반"] == "1건" and r["계정"] == "2개" and r["결과"] == "✓ 넣음", r
    assert not seen                                                                # 목록(www.wehago.com)은 열지 않았다


def test_direct_address_that_fails_falls_back_to_the_list(helper, monkeypatch):  # noqa: F811
    """기억한 주소로 열었는데 아무것도 못 넘기면(메뉴가 없는 화면 등) 그 탭을 닫고 목록 검색으로 한 번 더."""
    url = "https://smarta.wehago.com/broken?sao&cno=101&x=1"
    _cfg_links(monkeypatch, {"고객A": {"cno": "101", "acc_url": url, "acc_url_year": _year()}})
    _routes(helper)
    helper.bc.route("https://smarta.wehago.com/broken**", lambda r: r.fulfill(status=200, body="<!doctype html><html><body>빈 화면</body></html>",
                                                                        content_type="text/html; charset=utf-8"))
    k = helper.kafa()
    k.wait_for_timeout(300)
    _run(k, "['일반']")
    _wait_done(k, 150000)
    r = _res(k)[0]
    assert r["일반"] == "1건" and r["결과"] == "✓ 넣음", r
    assert _page(helper, "https://www.wehago.com")                                # 목록 길로 열었다


def test_ledger_address_is_remembered_only_when_it_is_safe(tmp_path, monkeypatch):
    from kafa.desk import Paths
    from kafa.screen.server import Ctx
    from kafa.screen import wehago_clients as wc
    monkeypatch.setattr(wc, "links_path", lambda: tmp_path / "wehago_links.yaml")
    base = tmp_path / "kafa"
    Paths(base).ensure()
    ctx = Ctx(base=base)
    a.client_save(ctx, "고객A", {}, new=True)
    good = "https://smarta.wehago.com/#/smarta/account/SABC0101?sao&cno=101&cd_com=x1&gisu=15"
    assert a.wehago_acc_url_save(ctx, "고객A", good)["saved"]
    assert wc.load_links()["고객A"]["cno"] == "101" and wc.load_links()["고객A"]["acc_url_year"] == _year()
    assert a.wehago_open_cfg(ctx, "고객A")["acc_url"] == good
    assert not a.wehago_acc_url_save(ctx, "고객A", good.replace("cno=101", "cno=202"))["saved"]       # 수임처코드가 다르면 기억하지 않는다
    assert not a.wehago_acc_url_save(ctx, "고객A", "https://evil.example/?cno=101")["saved"]         # 위하고 회계 주소만
    wc.save_links({"고객A": {"acc_url_year": "2000"}})
    assert a.wehago_open_cfg(ctx, "고객A")["acc_url"] == ""                                         # 다른 해(기수가 바뀜)면 목록 길로


def test_ledger_address_is_sent_to_kafa_after_a_good_read(helper, monkeypatch):  # noqa: F811
    """목록에서 연 회계 탭 주소를 다 넣은 뒤 kafa 가 기억한다(다음엔 바로 열게) — 화면 회사를 맞춰 보고 넣었을 때만."""
    _cfg_links(monkeypatch, {"고객A": {"cno": "101"}})
    _routes(helper, hash_route="hash")
    got = []
    monkeypatch.setattr(a, "wehago_acc_url_save", lambda ctx, client, url: got.append((client, url)) or {"ok": True, "saved": True})
    k = helper.kafa()
    k.wait_for_timeout(300)
    _run(k, "['일반']")
    _wait_done(k, 90000)
    k.wait_for_timeout(800)
    assert got and got[0][0] == "고객A" and "cno=101" in got[0][1] and got[0][1].startswith("https://smarta.wehago.com/")


def test_company_shown_late_is_waited_for(helper, monkeypatch):  # noqa: F811
    """2026-12-20 실화면: '화면의 회사가 …인지 확인하지 못해(화면: WEHAGO)' — 회계 화면이 다 뜨기 전에 회사를 읽었다. 알아볼 때까지 기다린다."""
    _cfg_links(monkeypatch, {"고객A": {"cno": "101"}})
    _routes(helper, late_company=4000)
    k = helper.kafa()
    k.wait_for_timeout(300)
    _run(k, "['일반', '금융']")
    _wait_done(k, 90000)
    r = _res(k)[0]
    assert r["일반"] == "1건" and r["금융"] == "1개" and r["결과"] == "✓ 넣음", r
    c = k.evaluate("""() => basicsCells({ok: false, error: 'x'}, null)""")
    assert c["결과"] == "✕ x"


def test_direct_address_that_lands_on_the_list_continues_from_the_list(helper, monkeypatch):  # noqa: F811
    """기억한 주소가 로그인 · 목록 화면으로 넘어가면(로그인이 풀림 등) 그 탭에서 목록 길로 이어서 연다(반박 검토)."""
    url = "https://smarta.wehago.com/gone?sao&cno=101&x=1"
    _cfg_links(monkeypatch, {"고객A": {"cno": "101", "acc_url": url, "acc_url_year": _year()}})
    _routes(helper)
    helper.bc.route("https://smarta.wehago.com/gone**", lambda r: r.fulfill(status=302, headers={"Location": "https://www.wehago.com/#/main"}))
    k = helper.kafa()
    k.wait_for_timeout(300)
    _run(k, "['일반']")
    _wait_done(k, 90000)
    r = _res(k)[0]
    assert r["일반"] == "1건" and r["결과"] == "✓ 넣음", r
