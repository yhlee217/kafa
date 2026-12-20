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
  function rowButton(cfg) {
    let a = cfg.cno ? document.getElementById('tooltip_' + cfg.cno) : null;
    if (!a) {
      const hits = [...document.querySelectorAll('a[id^="tooltip_"]')].filter((x) => norm(x.textContent) === norm(cfg.client));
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

  // ① 수임처 목록에서 그 수임처를 열기 — 로그인 전이면 로그인할 때까지 기다린다(이 탭 안에서 화면이 바뀌어도)
  async function openFromList(cfg, plan) {
    const w = cfg.wait || {};
    let input = first(cfg.search_input);
    if (!input) {
      toast('kafa: 위하고에 로그인해 주세요 — 로그인하면 ' + cfg.client + ' 를 이어서 엽니다');
      say({op: 'nav-note', plan, text: '위하고에 로그인해 주세요 — 로그인하면 이어서 엽니다(위하고 탭을 보세요).'});
      input = await waitFor(() => first(cfg.search_input), w.login_wait_ms || 600000);
      if (!input) return {ok: false, error: '로그인을 기다리다 멈췄습니다 — 로그인한 뒤 kafa 에서 다시 눌러 주세요'};
    }
    type(input, cfg.client);
    const got = await waitFor(() => rowButton(cfg), w.row_wait_ms || 20000);
    if (!got) return {ok: false, error: '수임처 목록에서 ' + cfg.client + ' 줄의 \'' + cfg.open_button + '\' 단추를 찾지 못했습니다 — 위하고 수임처 이름이 kafa 와 같은지 보세요'};
    if (got.err === 'same') return {ok: false, error: '위하고 목록에 ' + cfg.client + ' 와 같은 이름이 둘 이상입니다 — 관리 › 수임처에서 위하고 수임처코드를 가져와 주세요'};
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
    const a = company(cfg.client), b = company(seen);
    const rest = a && b.includes(a) ? b.replace(a, '') : null;
    if (!a || rest === null || /[가-힣A-Za-z]/.test(rest)) {
      toast('kafa: 신용카드 화면을 열었지만 화면의 회사가 ' + cfg.client + ' 로 보이지 않습니다 — 위쪽 회사 이름을 확인하세요', true);
      return {ok: true, warn: '신용카드 화면을 열었지만 화면의 회사가 ' + cfg.client + ' 로 보이지 않습니다 — 위하고 위쪽 회사 이름을 확인하세요'};
    }
    toast('kafa: ' + cfg.client + ' 신용카드 화면입니다 — 기간을 확인하고 조회하세요');
    return {ok: true};
  }

  chrome.runtime.onMessage.addListener((m, sender, reply) => {
    if (sender.id !== chrome.runtime.id || !m || typeof m !== 'object') return;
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
      toLedger(m.cfg).then((out) => say({op: 'nav-ledger-done', plan: m.plan, out}));
      return;
    }
  });
  chrome.runtime.sendMessage({op: 'hello-nav'}).catch(() => {});
})();
