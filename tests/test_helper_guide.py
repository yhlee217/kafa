"""위하고 화면 안내 · 손 편집 기록(kafa/extension/wehago_guide.js) — 위하고 자료를 바꾸지 않는다. 가짜 위하고 화면 · 합성 값만."""
import base64
import json
import re
from pathlib import Path

import pytest

from kafa.screen import actions as a
from tests.test_grid_read_paths import helper  # noqa: F401 — 도우미를 넣은 Chromium

ROOT = Path(__file__).resolve().parents[1]
ENGINE = (ROOT / "kafa" / "extension" / "wehago_guide.js").read_text(encoding="utf-8")
SECRET = ("가상상사", "나상사", "다상사", "55,000", "55000", "5500", "1234567890", "소모품비", "0101", "0102", "0103")


def _row(seq, vendor, total, vtype, code, status="1", date="20260310"):
    vat = round(total / 11)
    return {"sq_sbook": seq, "da_sbook": date, "nm_trade": vendor, "mn_mnam": total - vat, "mn_vat": vat, "mn_service": 0, "mn_total": total,
            "ty_mth2": vtype, "cd_acctit_cha": code, "nm_acctit_cha": "소모품비" if code else "미추천", "ty_jungstat": status, "bisocial_no": "1234567890"}


# 사람이 고치는 것을 흉내 내는 가짜 화면 — human(줄, 칸, 값, 저장?) 이 표 값을 바꾸고 위하고처럼 PUT 을 보낸다. 도우미가 표에 쓰면 window.wrote
PAGE = """<title>신용카드(14기) - (주)합성회사</title><body><canvas id="c" width="300" height="100"></canvas><canvas id="j" width="300" height="60"></canvas>
<button id="bulk">일괄변경</button><input id="f"><script>
  const rows = %s; let cur = null, act = null;
  const wrote = (k) => () => { window.wrote = k; };
  const mk = (name, data, cols) => { const dp = {getRowCount: () => data().length, getValue: (r, f) => data()[r][String(f).toLowerCase()], getRowState: () => 'none',
      getFields: () => Object.keys(data()[0] || {}).map((f) => ({fieldName: f.toUpperCase()})), setValue: wrote('dp.setValue'), onRowUpdated() {}};
    return {getColumns: () => cols.map(([f, t]) => ({fieldName: f, header: {text: t}})), getDataSource: () => dp, getItemCount: () => data().length, getDataRow: (i) => i,
      getCurrent: () => cur && {dataRow: cur[0], itemIndex: cur[0], fieldName: cur[1]}, setValue: wrote('setValue'), setCurrent: wrote('setCurrent'), commit: wrote('commit'),
      showEditor: wrote('showEditor'), setEditValue: wrote('setEditValue'), onCellEdited() { window.edited = (window.edited || 0) + 1; return 'kept'; }}; };
  const list = mk('list', () => rows, [['sq_sbook', '번호'], ['da_sbook', '일자'], ['nm_trade', '거래처'], ['mn_total', '합계'], ['ty_mth2', '유형'], ['nm_acctit_cha', '차변계정']]);
  const jr = () => cur ? [{ty_gubn: '3', cd_acctit: rows[cur[0]].cd_acctit_cha, mn_bungae1: rows[cur[0]].mn_mnam, mn_bungae2: 0}, {ty_gubn: '4', cd_acctit: '26200', mn_bungae1: 0, mn_bungae2: rows[cur[0]].mn_total}] : [{ty_gubn: '', cd_acctit: ''}];
  const jour = mk('j', jr, [['ty_gubn', '구분'], ['cd_acctit', 'Code']]);
  window.Grids = {getActiveGrid: () => act};
  document.getElementById('c').addEventListener('pointerdown', () => { act = list; });
  document.getElementById('j').addEventListener('pointerdown', () => { act = jour; });
  window.clickRow = (i, f) => { cur = [i, f || 'ty_mth2']; for (const t of ['pointerdown', 'pointerup']) document.getElementById('c').dispatchEvent(new PointerEvent(t, {bubbles: true, composed: true})); };
  window.clickJournal = () => { for (const t of ['pointerdown', 'pointerup']) document.getElementById('j').dispatchEvent(new PointerEvent(t, {bubbles: true, composed: true})); };
  window.human = (i, ch, save) => { Object.assign(rows[i], ch); window.kept = list.onCellEdited(); if (save) { const x = new XMLHttpRequest();
      x.open(save === 'DELETE' ? 'DELETE' : 'PUT', '/smarta/saac0105/9876/' + rows[i].sq_sbook); x.setRequestHeader('X-Row', String(i)); x.send(JSON.stringify(ch)); } };
</script></body>"""


def _items(*x):
    return [{"seq": s, "type": t, "acct": c, "acct_name": n, "same": ""} for s, t, c, n in x]


@pytest.fixture
def scr(tmp_path):
    """가짜 위하고 — 새로 고치면 '서버' 값(state.rows)으로 다시. PUT 은 state.save 일 때만 서버에 남는다."""
    pw_api = pytest.importorskip("playwright.sync_api")
    pw = pw_api.sync_playwright().start()
    try:
        b = pw.chromium.launch(args=["--no-proxy-server", "--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1"])
    except Exception:  # noqa: BLE001
        pw.stop()
        pytest.skip("Chromium 없음")
    pg = b.new_page()

    class S:
        rows = [_row("0101", "가상상사", 55000, "3", "83000"), _row("0102", "나상사", 11000, "57", "", "5"), _row("0103", "다상사", 5500, "57", "83000")]
        save, status, title, page = True, 200, "(주)합성회사", pg

        def cfg(self):
            from kafa.screen.server import Ctx
            return a.wehago_guide_cfg(Ctx(base=tmp_path / "kafa"))

        def ask(self, cmd, data):
            return pg.evaluate("""([cmd, data]) => new Promise((done) => { window.addEventListener('kafa-guide-result', (e) => done(JSON.parse(e.detail).out), {once: true});
                window.dispatchEvent(new CustomEvent('kafa-guide', {detail: JSON.stringify({id: 'x', cmd, data})})); })""", [cmd, data])

        def guide(self, items, **co):
            return self.ask("guide", {"cfg": self.cfg(), "period": "2026-03", "items": items, "company": {"name": "(주)합성회사", "bizno": "", "fiscal": "", **co}})

        def text(self):
            return pg.evaluate("() => { const h = document.getElementById('kafa-guide'); return h ? h.shadowRoot.querySelector('.b').innerText : ''; }")

        def wait(self, want):
            pg.wait_for_function("(w) => { const h = document.getElementById('kafa-guide'); return h && h.shadowRoot.querySelector('.b').innerText.includes(w); }", arg=want, timeout=6000)
            return self.text()

        def press(self, label):
            pg.evaluate("(t) => [...document.getElementById('kafa-guide').shadowRoot.querySelectorAll('button')].find((b) => b.textContent === t).click()", label)

        def reload(self):
            pg.goto("https://smarta.wehago.com/acc/card")

    s = S()

    def route(r):
        q = r.request
        if q.method != "GET":
            if s.save and q.method == "PUT" and "x-row" in q.headers:
                s.rows[int(q.headers["x-row"])].update(json.loads(q.post_data))
            return r.fulfill(status=s.status, body="{}", content_type="application/json")
        return r.fulfill(status=200, body=(PAGE % json.dumps(s.rows, ensure_ascii=False)).replace("(주)합성회사", s.title), content_type="text/html; charset=utf-8")
    pg.route("https://smarta.wehago.com/**", route)
    pg.add_init_script("document.addEventListener('DOMContentLoaded', () => {" + ENGINE + "});")
    s.reload()
    yield s
    assert pg.evaluate("window.wrote") is None                      # 어떤 시험에서도 도우미가 표에 쓰지 않는다
    b.close()
    pw.stop()


def test_engine_has_no_way_to_write():
    for bad in ("setValue", "setEditValue(", "showEditor(", ".commit(", "setCurrent(", "checkItem(", "checkRow(", "onCellEdited(", ".click()", "dispatchEvent(new KeyboardEvent"):
        assert bad not in ENGINE, bad


def test_guide_walks_a_person_through_and_confirms_only_after_reload(scr):
    p = scr.page
    assert scr.guide(_items(("0101", 57, None, ""), ("0102", None, 811, "(판)복리후생비")))["ok"]
    assert "줄을 한 번 눌러" in scr.text()
    p.evaluate("clickRow(2)")
    t = scr.wait("유형 일반 → 카과(57)")
    assert "가상상사" in t and "55,000원" in t and "위로 2줄" in t
    p.evaluate("clickRow(0)")
    scr.wait("누른 줄이 맞습니다")
    p.evaluate("human(0, {ty_mth2: '57'}, true)")
    assert "고침(확인 전) 1" in scr.wait("저장 요청 나감")
    assert p.evaluate("window.kept") == "kept"                      # 위하고 처리는 그대로 돈다
    p.evaluate("clickRow(1, 'nm_acctit_cha')")
    scr.wait("차변 미추천 → 811 (판)복리후생비")
    scr.save = False                                                # 저장 요청 없이 화면만 바뀐 경우
    p.evaluate("human(1, {cd_acctit_cha: '81100'}, false)")
    scr.wait("저장 요청은 아직 못 봤습니다")
    scr.reload()
    scr.wait("줄을 한 번 눌러")                                      # 새로 고쳐도 이어진다
    p.evaluate("clickRow(2)")
    t = scr.wait("확인됨 1")
    assert "남음 1" in t and "앞서 고친 값이 저장되지 않았습니다" in t
    kept = p.evaluate("sessionStorage.getItem('kafa_guide')")
    assert not [v for v in SECRET[:7] if v in kept]                 # 기억에 거래처 · 금액 · 사업자번호 없음


def test_guide_stops_for_another_company_and_warns_on_damage(scr):
    p = scr.page
    it = _items(("0103", 3, None, ""))
    assert scr.guide(it, name="(주)다른회사")["reason"] == "company"
    assert scr.guide(it)["ok"]
    p.evaluate("clickRow(2)")
    scr.wait("유형 카과 → 일반(3)")
    p.evaluate("human(2, {ty_mth2: '3', cd_acctit_cha: ''}, 'DELETE')")
    t = scr.wait("차변계정이 비었습니다")
    assert "삭제 요청이 나갔습니다" in t and "유형 일반(3) — 맞음" in t
    p.evaluate("document.title = '신용카드(14기) - (주)남의회사'")
    t = scr.wait("신용카드 화면이 아닙니다")
    assert "다상사" not in t
    scr.press("끝내기")
    assert scr.text() == "" and p.evaluate("sessionStorage.getItem('kafa_guide')") is None


def test_failed_save_is_not_called_saved(scr):
    scr.status, scr.save = 500, False
    assert scr.guide(_items(("0101", 57, None, "")))["ok"]
    scr.page.evaluate("clickRow(0)")
    scr.wait("누른 줄이 맞습니다")
    scr.page.evaluate("human(0, {ty_mth2: '57'}, true)")
    scr.wait("저장 요청이 실패했습니다")


def test_hand_record_tells_order_without_values(scr):
    p = scr.page
    assert scr.ask("record", {"cfg": scr.cfg()})["ok"]
    p.evaluate("clickRow(0)")
    scr.wait("기록 중")
    p.wait_for_timeout(1700)
    p.click("#f")
    p.keyboard.type("57so")
    p.keyboard.press("Enter")
    p.evaluate("human(0, {ty_mth2: '57', cd_acctit_cha: '81100'}, true)")
    p.wait_for_timeout(1700)
    p.evaluate("clickJournal()")
    p.wait_for_timeout(1700)
    scr.reload()
    p.evaluate("clickRow(0)")
    p.wait_for_timeout(300)
    p.evaluate("clickJournal()")
    p.wait_for_timeout(1700)
    p.evaluate("() => { Object.defineProperty(navigator, 'clipboard', {value: {writeText: (t) => { window.copied = t; return Promise.resolve(); }}, configurable: true}); }")
    scr.press("기록 복사")
    p.wait_for_function("window.copied")
    log = p.evaluate("window.copied")
    for want in ("목록 표 누름", "자판: 숫자×2 · 글자×2 · Enter", "위하고 처리 목록.onCellEdited", "요청 PUT /smarta/saac0105/#/{줄 A 번호}", "응답 200 json",
                 "유형 3→57", "차변 코드 83000→81100", "분개 줄 A: [구분 3 계정 81100 차변 공급가액 대변 0]", "유형 남음 · 차변 남음 · 상태 남음 · 금액 남음", "고친 뒤 본 것과 같음"):
        assert want in log, (want, log)
    assert not [v for v in SECRET if v in log] and not re.search(r"9876|합성회사", log)


def test_after_stop_the_page_is_as_before(scr):
    p = scr.page
    p.evaluate("window.o0 = XMLHttpRequest.prototype.open; window.f0 = window.fetch")
    scr.ask("record", {"cfg": scr.cfg()})
    p.evaluate("clickRow(0)")
    p.wait_for_timeout(300)
    assert p.evaluate("o0 !== XMLHttpRequest.prototype.open")
    scr.press("끝내기")                                                # 기록이 있으면 한 번 더 묻는다
    assert "기록이 지워집니다" in scr.text()
    scr.press("끝내기")
    assert scr.text() == "" and p.evaluate("o0 === XMLHttpRequest.prototype.open && f0 === window.fetch")


def _reload_and_click(scr, i):
    scr.reload()
    scr.page.evaluate(f"clickRow({i})")


def test_wiped_account_is_never_called_confirmed(scr):
    """유형은 맞아도 차변이 비면 끝난 줄이 아니다 — 다른 줄로 옮겨도, F5 뒤에도(12-19 실화면: 저장 없이 분개 줄 삭제)."""
    p = scr.page
    scr.guide(_items(("0101", 57, None, ""), ("0103", 3, None, "")))
    p.evaluate("clickRow(0)")
    scr.wait("누른 줄이 맞습니다")
    p.evaluate("human(0, {ty_mth2: '57', cd_acctit_cha: ''}, true)")
    scr.wait("차변계정이 비었습니다")
    p.evaluate("clickRow(2)")
    assert "다시 볼 줄 1" in scr.wait("유형 카과 → 일반(3)")
    p.evaluate("human(2, {ty_mth2: '3'}, true)")
    scr.wait("저장 요청 나감")
    _reload_and_click(scr, 1)
    t = scr.wait("확인됨 1")
    assert "모두 확인" not in t and "다시 볼 줄 1" in t and "차변계정이 비었습니다" in t


def test_delete_alone_is_not_a_save(scr):
    scr.guide(_items(("0101", 57, None, "")))
    scr.page.evaluate("clickRow(0)")
    scr.wait("누른 줄이 맞습니다")
    scr.page.evaluate("human(0, {ty_mth2: '57'}, 'DELETE')")
    t = scr.wait("삭제 요청이 나갔습니다")
    assert "저장 요청 나감" not in t


def test_other_period_first_after_reload_still_confirms(scr):
    p = scr.page
    scr.guide(_items(("0101", 57, None, "")))
    p.evaluate("clickRow(0)")
    scr.wait("누른 줄이 맞습니다")
    p.evaluate("human(0, {ty_mth2: '57'}, true)")
    scr.wait("저장 요청 나감")
    scr.reload()
    p.evaluate("window.all = rows.splice(0); rows.push(Object.assign({}, all[2], {sq_sbook: '0999'})); clickRow(0)")
    scr.wait("표에 없음 1")
    p.evaluate("rows.splice(0, 1, ...all); clickRow(0)")
    t = scr.wait("확인됨 1")
    assert "안 보입니다" not in t and "저장되지 않았습니다" not in t


def test_skipped_rows_come_back_and_lost_note_clears(scr):
    p = scr.page
    scr.guide(_items(("0101", 57, None, "")))
    p.evaluate("clickRow(1)")
    scr.wait("유형 일반 → 카과(57)")
    scr.press("건너뛰기")
    scr.wait("건너뛴 줄이 남았습니다")
    scr.press("다음")
    scr.wait("유형 일반 → 카과(57)")
    scr.save = False
    p.evaluate("clickRow(0); human(0, {ty_mth2: '57'}, true)")
    scr.wait("저장 요청 나감")
    _reload_and_click(scr, 0)
    scr.wait("저장되지 않았습니다")
    scr.save = True
    p.evaluate("human(0, {ty_mth2: '57'}, true)")
    assert "저장되지 않았습니다" not in scr.wait("저장 요청 나감")


def test_empty_list_takes_the_old_guide_down_and_popups_stay_clean(scr):
    p = scr.page
    scr.guide(_items(("0101", 57, None, "")))
    with p.expect_popup() as pop:                                      # 위하고가 여는 다른 창(인쇄 · 코드도움)은 이 탭의 기억을 물려받는다
        p.evaluate("window.open('about:blank')")
    q = pop.value
    q.evaluate("(s) => { document.title = '인쇄'; }", None)
    q.evaluate(ENGINE)
    q.wait_for_timeout(700)
    assert q.evaluate("!document.getElementById('kafa-guide')")
    q.close()
    assert "@media print" in ENGINE
    assert scr.guide([])["cleared"] and scr.text() == ""


def test_first_cell_failure_stays_until_reload(scr):
    p = scr.page
    scr.guide(_items(("0101", 57, 811, "(판)복리후생비")))
    p.evaluate("clickRow(0)")
    scr.wait("누른 줄이 맞습니다")
    scr.status, scr.save = 500, False
    p.evaluate("human(0, {ty_mth2: '57'}, true)")
    scr.wait("저장 요청이 실패했습니다")
    scr.status = 200
    p.wait_for_timeout(1600)
    p.evaluate("human(0, {cd_acctit_cha: '81100'}, true)")
    assert "저장 요청이 실패했습니다" in scr.wait("다시 볼 줄 1")


def test_late_header_still_same_company_and_early_typing_is_not_confirmed(scr):
    p = scr.page
    scr.guide(_items(("0101", 57, None, "")))
    head = """() => { const d = document.createElement('div'); d.id = 'smartASpace'; d.innerHTML = '<div class="spacewrap_top"><dl><dt>등록번호</dt><dd>987-65-43210</dd></dl></div>'; document.body.append(d); }"""
    p.evaluate(head)                                                    # 윗줄 칸이 나중에 그려져도 같은 회사
    p.evaluate("clickRow(0)")
    scr.wait("누른 줄이 맞습니다")
    scr.title = "여는 중"
    scr.reload()
    p.evaluate("clickRow(0)")
    p.keyboard.press("5")
    p.evaluate("human(0, {ty_mth2: '57'}, false); document.title = '신용카드(14기) - (주)합성회사'")
    assert "확인됨 0" in scr.wait("고침(확인 전) 1")
    p.evaluate("document.querySelector('#smartASpace') || (%s)()" % head)
    p.evaluate("document.querySelector('#smartASpace dd').textContent = '111-22-33333'")
    scr.wait("신용카드 화면이 아닙니다")                                    # 등록번호가 다르면 다른 회사


def test_confirmed_row_changed_again_and_kafa_has_no_account(scr):
    p = scr.page
    it = _items(("0102", 3, None, ""))
    it[0]["no_acct"] = True
    scr.rows[1]["ty_mth2"] = "3"
    scr.rows[0]["ty_mth2"] = "57"
    scr.reload()
    scr.guide(it + _items(("0101", 57, None, "")))
    p.evaluate("clickRow(2)")
    t = scr.wait("확인됨 2")
    assert "모두 확인" not in t and "차변계정이 빈 줄이 남았으니" in t
    p.evaluate("clickRow(0); human(0, {cd_acctit_cha: '99900'}, false)")
    scr.wait("확인됨 1")


def test_record_masks_everything_unknown_in_paths_and_sees_new_frames(scr):
    p = scr.page
    scr.ask("record", {"cfg": scr.cfg()})
    p.evaluate("clickRow(0)")
    scr.wait("기록 중")
    p.evaluate("""() => { const go = (w, m, u) => { const x = new w.XMLHttpRequest(); x.open(m, u); x.send(); };
        for (const u of ['/smarta/codehelp/trade/STARBUCKS', '/smarta/codehelp/acctcd/gs25', '/smarta/codehelp/hong', '/smarta/x/123-45-67890?q=SECRETQ', '/smarta/x/55,000/hong@test.com']) go(window, 'POST', u);
        const f = document.createElement('iframe'); document.body.append(f); window.go2 = () => go(f.contentWindow, 'PUT', location.origin + '/smarta/saac0105/1/0101'); }""")
    p.wait_for_timeout(700)
    p.evaluate("go2()")
    p.wait_for_timeout(300)
    p.evaluate("() => { Object.defineProperty(navigator, 'clipboard', {value: {writeText: () => Promise.reject(1)}, configurable: true}); }")
    scr.press("기록 복사")                                              # 복사가 막히면 글상자로
    p.wait_for_function("() => document.getElementById('kafa-guide').shadowRoot.querySelector('textarea')")
    log = p.evaluate("document.getElementById('kafa-guide').shadowRoot.querySelector('textarea').value")
    for bad in ("STARBUCKS", "gs25", "hong", "45", "55", "SECRETQ", "test.com"):
        assert bad not in log, (bad, log)
    assert "요청 PUT /smarta/saac0105/#/{줄 A 번호}" in log and "/smarta/codehelp/acctcd/(가림)" in log


# ── 서버 — 고칠 줄 고르기 ──

def _month(ctx, tmp_path, finish=True):
    from kafa.desk import finish as desk_finish, prepare
    from kafa.screen.server import save_changes, sheet_state
    from tests.test_desk import _done, _todo, _xlsx
    src = tmp_path / "3월.xlsx"
    _xlsx(src, [_done(), _todo(), _todo(vendor="라마바약국", bizno="333-33-33336", 업태="보건", 종목="약국", 일자="03-20", 합계=5500)])
    assert a.save_upload(ctx, "고객A", "3월.xlsx", base64.b64encode(src.read_bytes()).decode())["ok"]
    prepare(ctx.base)
    sheet = {x["vendor"]: x for x in sheet_state(ctx)["rows"]}
    assert save_changes(ctx, [{"file": sheet[v]["file"], "row": sheet[v]["row"], "chosen": c}
                              for v, c in (("가나다인쇄소", "(판)도서인쇄비"), ("라마바약국", "(판)복리후생비"))])["ok"]
    if finish:
        desk_finish(ctx.base)
    from kafa.io_wehago.reader import read_download_xlsx
    from kafa.rules.vat_type import label_to_code
    done = next(iter(Path(ctx.base).rglob("3월*.xlsx")), src)
    return [{"seq": f"{i + 1:04d}", "date": f"{r.연도}{r.일자}".replace("-", ""), "vendor": r.거래처, "total": float(r.합계), "type": str(label_to_code(r.유형) or ""),
             "debit_name": r.차변계정 or "미추천", "debit_code": "" if not r.차변계정 else None, "bizno": r.사업자등록번호, "status": "5" if not r.차변계정 else "1"}
            for i, r in enumerate(read_download_xlsx(src if src.exists() else done))]


def _text(rows, **kw):
    return json.dumps({"kind": "kafa-wehago-grid", "version": 1, "company_bizno": "9876543210", "company_name": "고객A", "fiscal": "", "read_at": "2026-12-31T03:00:00Z",
                       "rows": rows, **kw}, ensure_ascii=False)


def test_server_picks_rows_and_passes_no_names(tmp_path, monkeypatch):
    from kafa.desk import Paths
    from kafa.screen.server import Ctx
    ctx = Ctx(base=tmp_path / "kafa")
    Paths(ctx.base).ensure()
    monkeypatch.setattr(a, "clients_overview", lambda ctx: [{"name": "고객A", "bizno": "987-65-43210"}, {"name": "고객B", "bizno": "2222222227"}])
    rows = _month(ctx, tmp_path, finish=False)
    with pytest.raises(a.ActionError, match="업로드본"):
        a.wehago_guide(ctx, "고객A", "2026-03", _text(rows))
    from kafa.desk import finish
    finish(ctx.base)
    r = a.wehago_guide(ctx, "고객A", "2026-03", _text(rows))
    got = {i["seq"]: i for i in r["data"]["items"]}
    todo = {x["vendor"]: x["seq"] for x in rows if x["status"] == "5"}
    assert got[todo["가나다인쇄소"]]["acct"] == 826 and got[todo["라마바약국"]]["acct"] == 811 and r["count"] == len(got)
    sent = json.dumps(r["data"], ensure_ascii=False)
    assert not [v for v in ("가나다인쇄소", "라마바약국", "333", "5500") if v in sent]
    with pytest.raises(a.ActionError, match="확인하지 못했습니다"):
        a.wehago_guide(ctx, "고객B", "2026-03", _text(rows))
    odd = [{**x, "status": "3"} if x["vendor"] == "라마바약국" else x for x in rows]            # 확정제외는 안내하지 않고 수로 알린다
    r = a.wehago_guide(ctx, "고객A", "2026-03", _text(odd))
    assert todo["라마바약국"] not in {i["seq"] for i in r["data"]["items"]} and r["left"] == [{"why": "전표상태가 확정가능 · 미추천이 아님", "n": 1}]
    more = rows + [{**rows[0], "seq": "0099", "vendor": "모르는가게"}]                      # kafa 가 모르는 줄 — '모두 같다'고 하지 않는다
    assert {"why": "kafa가 모르는 위하고 줄", "n": 1} in a.wehago_guide(ctx, "고객A", "2026-03", _text(more))["left"]
    twin = rows + [{**next(x for x in rows if x["vendor"] == "라마바약국"), "seq": "0098"}]     # 위하고에 똑같은 줄이 하나 더 — 어느 줄인지 모른다
    r = a.wehago_guide(ctx, "고객A", "2026-03", _text(twin))
    assert {"why": "같은 건이 여럿이라 어느 줄인지 모름", "n": 1} in r["left"] and todo["라마바약국"] not in {i["seq"] for i in r["data"]["items"]}
    p = ctx.base / "_내부" / "대조" / "고객A.json"
    snap = json.loads(p.read_text("utf-8"))
    key = next(iter(snap))
    snap["지운파일.xlsx"] = {**snap[key], "stage": "prepare"}                                # 처리한 뒤 지운 파일의 기록 — 막지도, 두 번 세지도 않는다
    p.write_text(json.dumps(snap, ensure_ascii=False), "utf-8")
    r = a.wehago_guide(ctx, "고객A", "2026-03", _text(rows))
    assert r["count"] == len(got) and not r["missing"]
    for x in snap[key]["rows"].values():
        x["kept"] = x["vendor"] == "라마바약국"                                              # 확정하지 않은 추천
    p.write_text(json.dumps(snap, ensure_ascii=False), "utf-8")
    r = a.wehago_guide(ctx, "고객A", "2026-03", _text(rows))
    assert {"why": "확인하지 않은 추천", "n": 1} in r["left"]
    for x in snap[key]["rows"].values():
        x["kept"] = False
    p.write_text(json.dumps(snap, ensure_ascii=False), "utf-8")
    dup = rows + [{**next(x for x in rows if x["vendor"] == "라마바약국"), "seq": "0097", "status": "2"}]     # 중복전표가 곁에 있어도 원래 줄은 안내한다
    r = a.wehago_guide(ctx, "고객A", "2026-03", _text(dup))
    assert todo["라마바약국"] in {i["seq"] for i in r["data"]["items"]} and {"why": "전표상태가 확정가능 · 미추천이 아님", "n": 1} in r["left"]
    made = [{**x, "debit_name": "복리후생비", "debit_code": "51100", "status": "1"} if x["vendor"] == "라마바약국" else x for x in rows]   # 이름은 같고 코드(제조)가 다름
    r = a.wehago_guide(ctx, "고객A", "2026-03", _text(made))
    assert any(x["why"].startswith("계정 이름은 같고 코드가 다름") for x in r["left"]), r["left"]
    with pytest.raises(a.ActionError, match="거래가 없습니다"):
        a.wehago_guide(ctx, "고객A", "2026-03", _text([{"date": "20260101", "vendor": "x", "total": 1, "seq": "0009"}]))


# ── 도우미 전체 길 — 진짜 Chromium 확장 · 진짜 kafa 화면 ──

def test_kafa_button_starts_the_guide_on_the_wehago_tab(helper, tmp_path):  # noqa: F811
    rows = _month(helper.ctx, tmp_path)
    back = {"seq": "sq_sbook", "date": "da_sbook", "vendor": "nm_trade", "total": "mn_total", "type": "ty_mth2", "debit_name": "nm_acctit_cha", "bizno": "bisocial_no", "status": "ty_jungstat"}
    page = [{**{back[k]: x[k] for k in back}, "cd_acctit_cha": "" if x["status"] == "5" else "83000", "mn_mnam": x["total"], "mn_vat": 0, "mn_service": 0} for x in rows]
    w = helper.wehago((PAGE % json.dumps(page, ensure_ascii=False)).replace("(주)합성회사", "고객A"))
    k = helper.kafa()
    k.wait_for_timeout(300)
    k.evaluate("() => openCompare('고객A', '2026-03')")
    k.get_by_role("button", name="위하고에서 안내").click()             # 표를 아직 안 눌렀다 — 누르면 시작
    k.wait_for_function("() => /누르면 안내를 시작/.test(document.querySelector('#banner-wrap').innerText)", timeout=15000)
    w.evaluate("clickRow(0)")
    k.wait_for_function("() => /줄을 안내합니다/.test(document.querySelector('#banner-wrap').innerText)", timeout=15000)
    w.wait_for_function("() => { const h = document.getElementById('kafa-guide'); return h && /826|811/.test(h.shadowRoot.querySelector('.b').innerText); }", timeout=8000)
    assert w.evaluate("window.wrote") is None
    stored = helper.sw.evaluate("chrome.storage.session.get(null)")
    assert set(stored) <= {"wehagoTabs", "kafaTabs", "navTabs"}
