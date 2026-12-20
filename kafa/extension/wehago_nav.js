// kafa 도우미 — 위하고 탭(ISOLATED, 맨 위 프레임). kafa 의 '위하고에서 열기'로 그 수임처를 열고 회계 › 신용카드 화면까지 간다
// (2026-12-20 사용자: "도우미에 넣기"). 사람이 로그인한 평소 Edge 탭 안에서 사람처럼 칸에 이름을 넣고 단추를 누를 뿐이다.
// 누르는 글자 · 위치는 kafa 가 넘긴다(config/fetch/wehago.yaml — 자동화 창 때 실화면에서 맞춘 것). 저장 · 전송 같은 단추
// (human_only)는 누르지 않는다. 값은 메모리에서만 지나간다(저장하지 않음 · 찍지 않음). 네트워크를 쓰지 않는다.
(() => {
  if (window.top !== window) return;
  const norm = (t) => String(t || '').replace(/\s+/g, '');
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const vis = (el) => {
    if (!el || !el.getBoundingClientRect) return false;
    const r = el.getBoundingClientRect();
    const s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none';
  };
  function first(sels) {
    for (const s of sels || []) {
      try { const el = [...document.querySelectorAll(s)].find(vis); if (el) return el; } catch (e) { /* 잘못된 위치 글 — 다음 것 */ }
    }
    return null;
  }
  async function waitFor(fn, ms) {
    const end = Date.now() + ms;
    for (;;) {
      const v = fn();
      if (v) return v;
      if (Date.now() >= end) return null;
      await sleep(400);
    }
  }
  // 저장 · 전송 · 확정 같은 단추는 사람만(이름에 그 글자가 들면 막고, 허용 목록의 이름 전체와 같을 때만 예외)
  function humanOnly(cfg, text) {
    const t = norm(text);
    if ((cfg.human_allow || []).some((w) => norm(w) === t)) return false;
    return (cfg.human_only || []).some((w) => w && t.includes(norm(w)));
  }
  function press(cfg, el) {
    const name = el.innerText || el.value || el.getAttribute('aria-label') || el.getAttribute('title') || '';
    if (humanOnly(cfg, name)) return false;
    el.click();
    return true;
  }
  function toast(msg, bad) {
    try {
      const d = document.createElement('div');
      d.textContent = msg;
      d.setAttribute('role', 'status');
      d.style.cssText = 'position:fixed;top:12px;left:50%;transform:translateX(-50%);z-index:2147483647;max-width:640px;padding:10px 16px;'
        + 'border-radius:8px;font:14px/1.5 sans-serif;box-shadow:0 2px 12px rgba(0,0,0,.25);color:#fff;background:' + (bad ? '#b3261e' : '#0a7d4f');
      document.body.appendChild(d);
      setTimeout(() => d.remove(), bad ? 9000 : 6000);
    } catch (e) {}
  }
  // 이름을 칸에 — 사람이 친 것처럼(React 가 값 바뀜을 알게 원래 값 넣는 길 + input 알림)
  function type(input, text) {
    input.focus();
    const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
    set.call(input, text);
    input.dispatchEvent(new Event('input', {bubbles: true}));
    input.dispatchEvent(new Event('change', {bubbles: true}));
  }
  // 목록에서 그 수임처 줄의 '회계' 단추 — 이름 링크(a#tooltip_<수임처코드>)에서 위로 올라가며 처음 만나는 단추(다른 줄을 누르지 않게).
  // 이름 링크를 누르면 수임처 정보로 가 버린다(2026-08-30). 수임처코드가 있으면 그것으로, 없으면 이름이 **하나만** 맞을 때.
  // 이름 앞의 코드 표시('[(109)] 갈비왕' · '(109) 갈비왕')는 떼고 맞춘다(kafa clients.strip_code_prefix 와 같은 규칙 — 2026-12-20 '갈비왕' 같은 곳이 안 열림)
  const PREFIX = /^\s*(?:\[[^\]]*\]|【[^】]*】|\(\s*[0-9A-Za-z\-]+\s*\))\s*/;
  const stripCode = (t) => { let s = String(t || '').replace(/\s+/g, ' ').trim(); for (;;) { const n = s.replace(PREFIX, ''); if (n === s || !n.trim()) return s; s = n; } };
  // 찾는 순서: 수임처코드 → 이름 그대로(kafa 이름 · 위하고 목록 이름) → 앞 번호를 뗀 이름(kafa 가 안전하다고 보낸 것만 — 위하고엔 앞 번호만 다른
  // 서로 다른 사업자가 있을 수 있다). 뗀 이름으로 하나만 맞으면 목록이 다 그려지도록 잠깐 뒤 다시 보고 같은 줄일 때만(반박 검토 2026-12-20)
  let looseSeen = null;
  function rowButton(cfg) {
    let a = cfg.cno ? document.getElementById('tooltip_' + cfg.cno) : null;
    if (!a) {
      const all = [...document.querySelectorAll('a[id^="tooltip_"]')];
      const exact = new Set([cfg.client].concat(cfg.names || []).map(norm));
      let hits = all.filter((x) => exact.has(norm(x.textContent)));
      if (!hits.length && (cfg.loose || []).length) {
        const want = new Set(cfg.loose.map((x) => norm(stripCode(x))));
        hits = all.filter((x) => want.has(norm(stripCode(x.textContent))));
        if (hits.length === 1) {
          if (!looseSeen || looseSeen.el !== hits[0]) { looseSeen = {el: hits[0], at: Date.now()}; return null; }
          if (Date.now() - looseSeen.at < 1200) return null;
        }
      }
      if (hits.length > 1) return {err: 'same'};
      a = hits[0] || null;
    }
    if (!a) return null;
    let el = a;
    for (let d = 0; el && d < 8; d++, el = el.parentElement) {
      // 다른 수임처 이름 링크까지 품은 높이면 멈춘다 — 그 줄에 '회계'가 없을 때 옆 줄 단추를 누르지 않게(반박 검토)
      if ([...el.querySelectorAll('a[id^="tooltip_"]')].some((x) => x !== a)) break;
      const b = [...el.querySelectorAll('button, a')].find((x) => norm(x.textContent) === norm(cfg.open_button));
      if (b) return {b};
    }
    return null;
  }
  function closePopups(cfg) {
    const boxes = [...document.querySelectorAll('[role=dialog],[role=alertdialog],[aria-modal=true],.modal,.popup,.dialog,.layer_popup,.layerPopup,'
      + '[class*=popup],[class*=Popup],[class*=modal],[class*=Modal],[class*=dialog],[class*=Dialog],[class*=layer],[class*=Layer]')].filter(vis);
    const nameOf = (b) => norm(b.innerText || b.value || b.getAttribute('aria-label') || b.getAttribute('title') || b.getAttribute('alt'));
    for (const w of (cfg.close_texts || []).map(norm)) {
      for (const box of boxes) {
        const hit = [...box.querySelectorAll('button,a,[role=button],input[type=button],label,span,i,img')]
          .filter((x) => vis(x) && !x.closest('[data-kafa-pressed]')).find((x) => nameOf(x) === w);
        if (!hit) continue;
        // 실제로 눌리는 단추(글자를 품은 단추 · 라벨이 가리키는 칸)의 이름도 본다 — '저장 후 닫기' 안의 '닫기'를 누르지 않게(반박 검토)
        const own = hit.closest('button,a,[role=button],input[type=button],label') || hit;
        const ctl = own.tagName === 'LABEL' && own.control ? own.control : null;
        const names = [w, own.innerText || own.value || own.getAttribute('aria-label') || own.getAttribute('title') || '',
          ctl ? (ctl.value || ctl.getAttribute('aria-label') || '') : ''];
        if (names.some((n) => humanOnly(cfg, n))) continue;
        hit.setAttribute('data-kafa-pressed', '1');
        hit.click();
        return w;
      }
    }
    return null;
  }
  const company = (t) => norm(t).replace(/\(주\)|㈜|주식회사|\(유\)|유한회사/g, '');
  function seenName(cfg) {
    const el = first(cfg.name_display);
    return ((el && (el.innerText || '').trim()) || document.title || '').trim();
  }
  const say = (m) => chrome.runtime.sendMessage(m).catch(() => {});

  // 목록에서 그 줄 찾기 — 이름을 넣고 기다림 → 안 나오면 Enter(검색 칸에서 Enter 는 찾기일 뿐) → 그래도 없으면 목록을 아래로 내리며.
  // 2026-12-20 실화면: 목록 위쪽(가나다 앞쪽) 수임처만 열리고 그 아래는 줄줄이 못 찾음 — 검색이 안 걸러지고 목록이 보이는 줄만 그리는 것으로 보임
  async function findRow(cfg, input, ms) {
    const end = Date.now() + ms;
    // 검색이 걸렀는지 — 보이는 줄 대부분이 찾는 이름과 다르면 안 걸러진 것(그때 이름으로 찾았으면 끝까지 보고 하나뿐인지 확인)
    const filtered = () => { const all = [...document.querySelectorAll('a[id^="tooltip_"]')]; const want = norm(stripCode(cfg.search || cfg.client));
      return all.filter((x) => !norm(stripCode(x.textContent)).includes(want)).length <= 3; };
    let got = await waitFor(() => rowButton(cfg), Math.min(4000, ms));
    if (got && (cfg.cno || got.err || filtered())) return got;
    if (got) return scan();
    for (const type of ['keydown', 'keypress', 'keyup']) {
      try { input.dispatchEvent(new KeyboardEvent(type, {key: 'Enter', code: 'Enter', keyCode: 13, which: 13, bubbles: true, cancelable: true})); } catch (e) {}
    }
    got = await waitFor(() => rowButton(cfg), Math.min(4000, Math.max(500, end - Date.now())));
    if (got && (cfg.cno || got.err || filtered())) return got;
    return scan();
  async function scan() {
    const end = Date.now() + Math.max(ms, 120000);              // 긴 목록도 끝까지 볼 수 있게(한 화면 0.25초)
    let got = null;
    const first0 = document.querySelector('a[id^="tooltip_"]');
    let box = first0 ? first0.parentElement : null;
    while (box && box !== document.body && !(box.scrollHeight > box.clientHeight + 20 && /auto|scroll/.test(getComputedStyle(box).overflowY))) box = box.parentElement;
    const scroller = box && box !== document.body ? box : (document.scrollingElement || document.documentElement);
    // 보이는 줄만 그리는 목록 — 한 화면씩 끝까지 내리며 맞는 줄을 모은다. 수임처코드가 있으면 그 줄을 만나면 바로, 이름으로 찾을 때는
    // 끝까지 보고 하나뿐일 때만(아래쪽에 같은 이름의 다른 사업자가 있을 수 있다 — 반박 검토 2026-12-20)
    const cnoHit = () => (cfg.cno ? rowButton(cfg) : null);
    const exactSet = new Set([cfg.client].concat(cfg.names || []).map(norm));
    const looseSet = new Set((cfg.loose || []).map((x) => norm(stripCode(x))));
    const exactAt = new Map(), looseAt = new Map();            // 줄 id → 그 줄이 보이던 스크롤 위치
    const collect = () => {
      for (const x of document.querySelectorAll('a[id^="tooltip_"]')) {
        if (exactSet.has(norm(x.textContent))) { if (!exactAt.has(x.id)) exactAt.set(x.id, scroller.scrollTop); }
        else if (looseSet.size && looseSet.has(norm(stripCode(x.textContent))) && !looseAt.has(x.id)) looseAt.set(x.id, scroller.scrollTop);
      }
    };
    scroller.scrollTop = 0;
    await sleep(250);
    collect();
    let bottom = false;
    for (let i = 0; i < 2000 && Date.now() < end; i++) {
      got = cnoHit();
      if (got) return got;
      const before = scroller.scrollTop;
      scroller.scrollTop = before + Math.max(200, scroller.clientHeight * 0.8);
      await sleep(250);
      collect();
      if (scroller.scrollTop === before) { bottom = true; break; }   // 끝까지 내렸다
    }
    got = cnoHit();
    if (got || cfg.cno) return got;
    if (!bottom) return {err: 'unseen'};                        // 끝까지 못 봤다 — 아래쪽에 같은 이름이 있을 수 있어 이름으로는 열지 않는다(반박 검토)
    const pickFrom = exactAt.size ? exactAt : looseAt;
    if (pickFrom.size > 1) return {err: 'same'};
    if (pickFrom.size !== 1) return null;
    const [id, top] = [...pickFrom.entries()][0];
    scroller.scrollTop = top;
    await sleep(300);
    return rowButton(Object.assign({}, cfg, {cno: id.replace(/^tooltip_/, '')}));
  }
  }
  // ① 수임처 목록에서 그 수임처를 열기 — 로그인 전이면 로그인할 때까지 기다린다(이 탭 안에서 화면이 바뀌어도)
  async function openFromList(cfg, plan) {
    const w = cfg.wait || {};
    let input = first(cfg.search_input);
    if (!input) {
      toast('kafa: 위하고에 로그인해 주세요 — 로그인하면 ' + cfg.client + ' 를 이어서 엽니다');
      say({op: 'nav-note', plan, urgent: true, text: '위하고에 로그인해 주세요 — 로그인하면 이어서 엽니다(위하고 탭을 보세요).'});
      input = await waitFor(() => first(cfg.search_input), w.login_wait_ms || 600000);
      if (!input) return {ok: false, error: '로그인을 기다리다 멈췄습니다 — 로그인한 뒤 kafa 에서 다시 눌러 주세요'};
    }
    type(input, cfg.search || cfg.client);
    const got = await findRow(cfg, input, w.row_wait_ms || 20000);
    if (!got) return {ok: false, error: '수임처 목록에서 ' + cfg.client + ' 줄의 \'' + cfg.open_button + '\' 단추를 찾지 못했습니다 — 위하고 수임처 이름이 kafa 와 같은지 보세요'};
    if (got.err === 'same') return {ok: false, error: '위하고 목록에 ' + cfg.client + ' 와 같은 이름이 둘 이상입니다 — 관리 › 수임처에서 위하고 수임처코드를 가져와 주세요'};
    if (got.err === 'unseen') return {ok: false, error: '위하고 목록을 끝까지 보지 못해 ' + cfg.client + ' 를 이름으로 열지 않았습니다(같은 이름이 더 있을 수 있음) — 관리 › 수임처에서 위하고 수임처관리 목록을 가져와 수임처코드를 남겨 주세요'};
    const ok = await chrome.runtime.sendMessage({op: 'nav-clicking', plan}).catch(() => null);   // 이제 회계 탭이 열린다 — 서비스 워커가 그 탭을 기다린다
    if (!ok || !ok.ok) return {ok: false, error: (ok && ok.error) || '여는 중이 취소되었습니다'};
    // 새 탭으로 여는 단추면 Edge 팝업 차단이 막을 수 있다(도우미의 누름은 사람의 누름이 아니다) — 막히면 그 주소를 도우미가 새 탭으로 연다
    const href = got.b.tagName === 'A' && got.b.target === '_blank' && got.b.href ? got.b.href : '';
    if (href && !humanOnly(cfg, got.b.innerText)) { say({op: 'nav-open-url', plan, url: href}); toast('kafa: ' + cfg.client + ' 회계를 엽니다'); return {ok: true, clicked: true}; }
    const onBlocked = (e) => say({op: 'nav-open-url', plan, url: String(e.detail || '')});
    window.addEventListener('kafa-nav-blocked', onBlocked, {once: true});
    setTimeout(() => window.removeEventListener('kafa-nav-blocked', onBlocked), 5000);
    window.dispatchEvent(new CustomEvent('kafa-nav-arm'));
    if (!press(cfg, got.b)) return {ok: false, error: '\'' + cfg.open_button + '\' 는 사람만 누르는 단추 이름이라 누르지 않았습니다(설정 확인)'};
    toast('kafa: ' + cfg.client + ' 회계를 엽니다');
    return {ok: true, clicked: true};
  }

  // ② 회계 탭에서 신용카드 화면까지 — 안내 팝업을 닫고, 신용카드 화면이 안 보이면 '신용카드' 메뉴를 누른다. 화면의 회사를 맞춰 본다
  async function toLedger(cfg) {
    const w = cfg.wait || {};
    for (let i = 0; i < 4 && closePopups(cfg); i++) await sleep(600);
    let ready = await waitFor(() => first(cfg.ledger_ready), w.ledger_quick_ms || 6000);
    if (!ready) {
      const menu = (cfg.ledger_menu || []).map(norm);
      const link = await waitFor(() => {                       // 가장 안쪽 것 — <li><a>신용카드</a></li> 에서 li 가 아니라 a 를(반박 검토)
        const hits = [...document.querySelectorAll('a,button,[role=menuitem],li,span')].filter(vis).filter((x) => menu.includes(norm(x.innerText)));
        return hits.find((x) => !hits.some((o) => o !== x && x.contains(o))) || null;
      }, w.ledger_wait_ms || 30000);
      if (link) press(cfg, link);
      ready = await waitFor(() => first(cfg.ledger_ready), w.ledger_wait_ms || 30000);
    }
    for (let i = 0; i < 4 && closePopups(cfg); i++) await sleep(600);
    if (!ready) return {ok: false, error: '신용카드 화면을 열지 못했습니다 — 위하고에서 회계 › 신용카드를 눌러 주세요'};
    const seen = seenName(cfg);
    // 정확히 같을 때만(앞뒤에 글자 아닌 것 — 숫자 · 괄호 — 만 더 있는 것은 같다고 본다). '고객A' 와 '고객A지점'은 다르다(반박 검토)
    const b = company(seen);
    const sameCo = (n) => { const a = company(stripCode(n)); const rest = a && b.includes(a) ? b.replace(a, '') : null; return !!a && rest !== null && !/[가-힣A-Za-z]/.test(rest); };
    const sameExact = (n) => { const a = company(n); const rest = a && b.includes(a) ? b.replace(a, '') : null; return !!a && rest !== null && !/[가-힣A-Za-z]/.test(rest); };
    if (![cfg.client].concat(cfg.names || []).some(sameExact) && !(cfg.loose || []).some(sameCo)) {   // 이름 그대로, 또는 안전한 뗀 이름과 같으면
      toast('kafa: 신용카드 화면을 열었지만 화면의 회사가 ' + cfg.client + ' 로 보이지 않습니다 — 위쪽 회사 이름을 확인하세요', true);
      return {ok: true, warn: '신용카드 화면을 열었지만 화면의 회사가 ' + cfg.client + ' 로 보이지 않습니다 — 위하고 위쪽 회사 이름을 확인하세요'};
    }
    toast('kafa: ' + cfg.client + ' 신용카드 화면입니다 — 기간을 확인하고 조회하세요');
    return {ok: true};
  }

  // ③ 기초정보 — 회계 탭에서 '기초정보관리 / 데이터관리' › '거래처등록' › 탭(일반 · 금융 · 카드)마다 표, 다시 메뉴 › '계정과목및적요등록(회계)' 표.
  // 표는 같은 탭의 엔진(wehago_basics_read.js, MAIN)이 읽는다. 표를 도우미가 눌러 고르지 못하면 사람이 줄을 한 번 눌러 주기를 기다린다.
  function engine(req, ms) {
    return new Promise((done) => {
      const id = 'b' + Date.now().toString(36) + Math.random().toString(36).slice(2, 8);
      const on = (e) => {
        let r = null;
        try { r = JSON.parse(String(e.detail || '')); } catch (x) { return; }
        if (!r || r.id !== id) return;
        window.removeEventListener('kafa-basics-result', on);
        clearTimeout(t);
        done(r.out || {ok: false});
      };
      const t = setTimeout(() => { window.removeEventListener('kafa-basics-result', on); done({ok: false, reason: 'error'}); }, ms || 30000);
      window.addEventListener('kafa-basics-result', on);
      window.dispatchEvent(new CustomEvent('kafa-basics-read', {detail: JSON.stringify(Object.assign({id}, req))}));
    });
  }
  function textEl(word, loose) {                                // 그 글자인 가장 안쪽 요소(메뉴 · 링크 · 탭). loose 면 그 글자로 시작하는 것도(짧은 것부터)
    const w = norm(word);
    if (!w) return null;
    const all = [...document.querySelectorAll('a,button,[role=menuitem],[role=tab],li,span,div')].filter(vis);
    const inner = (hits) => hits.find((x) => !hits.some((o) => o !== x && x.contains(o))) || null;
    const exact = inner(all.filter((x) => norm(x.innerText) === w));
    if (exact || !loose) return exact;
    const pre = all.filter((x) => { const t = norm(x.innerText); return t.startsWith(w) && t.length <= w.length + 8; })
      .sort((p, q) => norm(p.innerText).length - norm(q.innerText).length);
    return inner(pre);
  }
  function nearTexts(word) {                                    // 못 찾았을 때 — 화면에 보이는 비슷한 메뉴 글자(짧은 것만, 값 아님)
    const key = norm(word).slice(0, 2);
    const seen = new Set();
    for (const x of document.querySelectorAll('a,button,[role=menuitem],li,span')) {
      if (!vis(x) || x.childElementCount > 2) continue;
      const t = String(x.innerText || '').replace(/\s+/g, ' ').trim();
      if (t && t.length <= 24 && norm(t).includes(key)) seen.add(t);
      if (seen.size >= 8) break;
    }
    return [...seen];
  }
  async function go(cfg, word, ms, loose) {
    const el = await waitFor(() => textEl(word, loose), ms);
    if (!el) return false;
    return press(cfg, el);
  }
  function waitClick(ms, sels) {                                // 사람이 표를 한 번 누를 때까지(그 누름이 표를 '지금 쓰는 표'로 만든다) — 표 안을 누른 것만
    const inGrid = (el) => { for (const q of (sels || []).concat(['.realgrid_z', 'canvas'])) { try { if (el && el.closest && el.closest(q)) return true; } catch (e) {} } return false; };
    return new Promise((done) => {
      const on = (e) => {
        if (!inGrid(e.target)) return;
        document.removeEventListener('pointerup', on, true); clearTimeout(t); setTimeout(() => done(true), 300);
      };
      const t = setTimeout(() => { document.removeEventListener('pointerup', on, true); done(false); }, ms);
      document.addEventListener('pointerup', on, true);
    });
  }
  async function grab(b, what, req, note) {
    note(what + ' 표 읽는 중…');
    req = Object.assign({settle_ms: b.settle_ms || 8000}, req);
    let r = null;
    const tries = Math.max(1, b.read_retries || 3);
    for (let i = 0; i < tries; i++) {                          // 못 읽으면 잠깐 쉬고 다시(위하고가 늦게 그릴 때) — 그래도 안 되면 사람에게
      if (i) { note(what + ' 표를 다시 읽는 중(' + (i + 1) + '/' + tries + ')…'); await sleep(b.retry_wait_ms || 1500); }
      r = await engine(Object.assign({activate: true, containers: b.containers, offset: b.row_offset}, req), 90000);
      if (r.ok && !(r.rows || []).length && i < Math.min(1, tries - 1)) continue;   // 빈 표는 덜 불러온 것일 수 있어 한 번 더 — 그래도 비면 빈 탭(반박 검토 · 로딩 최적화)
      if (r.ok) return r;
      if (r.reason === 'stale') break;                           // 앞 탭 표가 그대로 — 도우미 누름이 안 먹는 것. 다시 해도 같으니 바로 사람에게(로딩 최적화)
    }
    toast('kafa: ' + what + ' 표의 줄을 한 번 눌러 주세요 — 누르면 읽어 kafa 로 넘깁니다(' + Math.round((b.arm_ms || 120000) / 60000) + '분 안)');
    note('위하고 화면에서 ' + what + ' 표의 줄을 한 번 눌러 주세요(' + Math.round((b.arm_ms || 120000) / 60000) + '분 안)', true);
    if (!(await waitClick(b.arm_ms || 120000, b.containers))) return {ok: false, error: what + ' 표를 읽지 못했습니다(표의 줄을 누르지 않아 멈춤)'};
    r = await engine(Object.assign({}, req, {activate: false, fresh: false}), 90000);
    return r.ok ? r : {ok: false, error: what + ' 표를 읽지 못했습니다 — 앞 탭과 같은 표이거나 다른 표를 누른 것 같습니다. kafa 에서 다시 눌러 주세요'};
  }
  async function toBasics(cfg, plan) {
    const b = cfg.basics || {};
    const note = (text, urgent) => say({op: 'nav-note', plan, text: cfg.client + ' — ' + text, urgent: !!urgent});   // kafa 진행 창에
    const w = b.screen_wait_ms || 20000;
    for (let i = 0; i < 4 && closePopups(cfg); i++) await sleep(600);
    // 회계 화면 위쪽 회사(이름 · 등록번호 · 탭 제목) — kafa 가 수임처와 맞춰 본다. 화면이 다 뜨기 전이면 탭 제목이 'WEHAGO' 뿐이라
    // (2026-12-20 실화면: '화면: WEHAGO' 로 못 넣음) 알아볼 수 있을 때까지 기다리고, 표를 넘길 때마다 등록번호가 없으면 다시 읽는다
    const companyNow = async () => {
      const c = await engine({op: 'company', header_company: b.header_company, title_company: b.title_company}, 5000);
      return Object.assign({seen: seenName(cfg)}, (c && c.company) || {});
    };
    const known = (c) => !!(c.bizno || c.name || c.title || (c.seen && !/^\s*wehago\s*$/i.test(c.seen)));
    let company0 = await companyNow();
    for (const end = Date.now() + Math.min(w, 15000); !known(company0) && Date.now() < end;) { await sleep(700); company0 = await companyNow(); }
    // 하나 읽으면 바로 kafa 에 넣는다(2026-12-20 사용자: "하나 하면 하나 체크") — 표마다 따로 보내고, 끝에는 남은 것만
    const sheets = [];
    let sent = 0;
    const put = async (sheet) => {
      sent++;
      if (!company0.bizno) { const c = await companyNow(); if (known(c)) company0 = c; }
      return say({op: 'nav-part', plan, sheets: [sheet], company: company0});
    };
    const tabs = b.tabs || [];
    if (tabs.length) {                                          // 거래처등록 탭을 하나라도 골랐을 때만
      note('거래처등록 화면으로');
      if (!(await go(cfg, b.menu, w))) return {ok: false, error: '\'' + b.menu + '\' 메뉴를 찾지 못했습니다 — 회계 화면이 열렸는지 보세요'};
      await sleep(800);
      if (!(await go(cfg, b.vendor_screen, w))) return {ok: false, error: '\'' + b.vendor_screen + '\' 를 찾지 못했습니다'};
      await sleep(1500);
    }
    let last = '';                                              // 바로 앞에 읽은 탭 표의 지문 — 같은 표를 다시 받지 않는다
    for (const tab of tabs) {
      if (!(await go(cfg, tab, w))) return {ok: false, error: '거래처등록의 \'' + tab + '\' 탭을 찾지 못했습니다'};
      await sleep(b.tab_wait_ms || 2000);
      const r = await grab(b, '거래처등록 › ' + tab, {want: 'all', need: b.need_heads, fresh: true, avoid: last}, note);
      if (!r.ok) return {ok: false, error: r.error};
      last = r.sig || '';
      await put({name: tab, heads: r.heads, rows: r.rows});
    }
    let acct = null;
    // 계정과목 화면(2026-12-20 실화면: 메뉴 글자로 못 찾음 · 사용자가 준 주소의 화면번호 SABC0108).
    // ① 지금 회계 탭 주소의 화면번호만 바꾼다(뒤의 수임처 값은 이 탭 것 그대로) → 새 표가 보이면 읽는다
    // ② 안 되면 메뉴 글자로 ③ 그래도 안 되면 읽은 거래처는 먼저 넘기고 이 탭을 그 주소로 **통째로 다시 연다**(사람이 주소를 친 것처럼 — 서비스 워커가 이어서)
    // 못 하면 까닭(탭 주소의 화면 부분 · 표가 보였는지 — 수임처 값은 넣지 않는다)을 남긴다
    const why = [];
    const grids = () => [...document.querySelectorAll('.realgrid_z,#GRID_TOP,canvas')].filter(vis);
    const pathOf = () => String(location.hash || '').split('?')[0].slice(0, 48);
    const hm = String(location.hash || '').match(/^(#\/smarta\/account\/)([A-Za-z0-9]+)(\?.*)$/);
    const codeOk = b.accounts_code && /^[A-Za-z0-9]+$/.test(b.accounts_code);
    const accUrl = codeOk && hm ? location.href.split('#')[0] + hm[1] + b.accounts_code + hm[3] : '';
    let routed = false;
    const readAcc = async () => {
      await sleep(1000);
      const r = await grab(b, '계정과목', {want: 'pick', heads: b.account_heads, fresh: true}, note);
      if (r.ok) { await put({name: '계정과목', heads: r.heads, rows: r.rows}); acct = true; }
      else acct = r.error;
    };
    if (b.accounts_code || b.accounts_screen) note('계정과목 화면으로');
    if (codeOk) {
      if (!hm) why.push('탭 주소가 예상한 모양이 아님(' + pathOf() + ')');
      else {
        const before = new Set(grids());
        if (hm[2] !== b.accounts_code) location.hash = hm[1] + b.accounts_code + hm[3];
        routed = !!(await waitFor(() => (grids().some((e) => !before.has(e)) || (hm[2] === b.accounts_code && grids().length) ? true : null), b.route_wait_ms || 10000));
        if (!routed) why.push('주소의 화면번호를 ' + b.accounts_code + ' 로 바꿨지만 새 표가 보이지 않음(지금 ' + pathOf() + ', 보이는 표 ' + grids().length + '개)');
      }
    }
    if (routed) await readAcc();
    const accWords = routed ? [] : [b.accounts_screen].concat(b.accounts_alt || []).filter(Boolean);
    const accEl = () => { for (const x of accWords) { const e = textEl(x, true); if (e) return e; } return null; };
    if (accWords.length) {
      // 메뉴가 접혔을 때만 다시 펼친다 — 펼쳐져 있는데 누르면 접힌다
      if (!accEl() && !textEl(b.vendor_screen)) await go(cfg, b.menu, 3000);
      const el = await waitFor(accEl, Math.min(w, 8000));
      if (el && press(cfg, el)) await readAcc();
      else {
        const near = nearTexts(b.accounts_screen);
        why.push('메뉴 \'' + b.accounts_screen + '\' 를 찾지 못함' + (near.length ? '(화면에 보이는 비슷한 글자: ' + near.join(' / ') + ')' : ''));
        if (accUrl && !b.no_reload) {                             // ③ 읽은 것은 먼저 넘기고 이 탭을 계정과목 주소로 다시 연다
          note('계정과목 화면을 주소로 다시 여는 중…');
          return {ok: true, goal: 'basics', partial: true, next_url: accUrl, sheets, company: company0};
        }
        acct = '계정과목 화면을 찾지 못했습니다 — ' + why.join(' · ');
      }
    }
    toast('kafa: ' + cfg.client + ' 기초정보 ' + sent + '가지를 읽어 kafa 로 넘겼습니다(위하고 자료는 바꾸지 않음)');
    return {ok: true, goal: 'basics', sheets, company: company0, accounts_error: acct === true ? '' : (acct || '')};
  }

  chrome.runtime.onMessage.addListener((m, sender, reply) => {
    if (sender.id !== chrome.runtime.id || !m || typeof m !== 'object') return;
    if (m.op === 'clients-read') {                               // 수임처관리 목록 — 같은 탭의 엔진(wehago_clients_read.js, MAIN)에 묻는다
      const id = 'c' + Date.now().toString(36) + Math.random().toString(36).slice(2, 8);
      const on = (e) => {
        let r = null;
        try { r = JSON.parse(String(e.detail || '')); } catch (x) { return; }
        if (!r || r.id !== id) return;
        window.removeEventListener('kafa-clients-result', on);
        clearTimeout(t);
        reply(r.out || {ok: false, error: '수임처 목록을 읽지 못했습니다'});
      };
      const t = setTimeout(() => { window.removeEventListener('kafa-clients-result', on); reply({ok: false, reason: 'error', error: '위하고 화면이 답하지 않습니다 — 새로 고친 뒤 다시'}); }, 100000);
      window.addEventListener('kafa-clients-result', on);
      window.dispatchEvent(new CustomEvent('kafa-clients-read', {detail: JSON.stringify({id, keys: (m.keys || []).map(String)})}));
      return true;
    }
    if (m.op === 'nav-probe') { reply({list: !!first(m.cfg && m.cfg.search_input), login: !first(m.cfg && m.cfg.search_input)}); return; }
    // 오래 걸리는 일은 바로 '시작함'으로 답하고, 끝은 새 메시지로(서비스 워커가 그사이 잠들어도 받게 — 반박 검토)
    if (m.op === 'nav-list') {
      reply({ok: true});
      openFromList(m.cfg, m.plan).then((out) => {
        say({op: 'nav-list-done', plan: m.plan, out});
        if (out.ok && out.clicked) setTimeout(() => say({op: 'nav-same-tab', plan: m.plan}), 20000);   // 새 회계 탭이 없으면(같은 화면 안에서 바뀜) 이 탭에서
      });
      return;
    }
    if (m.op === 'nav-ledger') {
      reply({ok: true});
      // 이 회계 탭 주소(수임처코드 · 회사 · 기수가 다 들어 있다) — kafa 가 이 PC 에 기억해 다음엔 목록 검색 없이 바로 연다(2026-12-20 사용자)
      const ledgerUrl = /^https:\/\/smarta\.wehago\.com\//.test(location.href) ? location.href : '';
      const job = m.cfg && m.cfg.goal === 'basics' ? toBasics(m.cfg, m.plan) : toLedger(m.cfg);   // 목적지 — 신용카드 화면 / 기초정보 읽기
      job.catch(() => ({ok: false, error: '위하고 화면에서 멈췄습니다 — 새로 고친 뒤 kafa 에서 다시'}))
        .then((out) => say({op: 'nav-ledger-done', plan: m.plan, out: Object.assign({}, out, {goal: (m.cfg && m.cfg.goal) || '', ledger_url: ledgerUrl})}));
      return;
    }
  });
  chrome.runtime.sendMessage({op: 'hello-nav', href: location.href}).catch(() => {});
})();
