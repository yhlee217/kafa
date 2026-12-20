// kafa 도우미 — 위하고 기초정보 화면(거래처등록 일반 · 금융 · 카드, 계정과목및적요등록)의 표 읽기(MAIN world, **읽기만**).
// 2026-12-20 사용자: "kafa 에 데이터를 다 가져와서 기초정보 채우기"(자동화 창 없이). 자동화 창 때의 표 읽기(kafa/fetch/basics_script.py GRID_JS —
// 2026-12-15 실화면: 그림 표 RealGridJS, 칸을 한 번 눌러야 Grids.getActiveGrid() 로 나온다)를 옮겼다. 도우미 쪽(ISOLATED, wehago_nav.js)이 보낸
// 요청(CustomEvent 'kafa-basics-read')에만 답한다(CustomEvent 'kafa-basics-result', 글자로). 값은 메모리에서만 지나간다 — 저장 · 찍기 · 보내기 없음.
(() => {
  if (window.__kafaBasicsListen) return;
  window.__kafaBasicsListen = true;
  const norm = (t) => String(t == null ? '' : t).replace(/\s+/g, '').toLowerCase();
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const shown = (e) => { const r = e.getBoundingClientRect(); return r.width >= 120 && r.height >= 60 && r.bottom > 0 && r.top < innerHeight; };
  const label = (c) => { const h = c && c.header; return h && typeof h === 'object' ? (h.text || '') : (h || ''); };

  function active() {                                         // 지금 쓰는 표 — 이 창과 같은 출처 틀까지(2026-12-15 실화면: Grids.getActiveGrid)
    const wins = [];
    const walk = (w) => { wins.push(w); try { for (let i = 0; i < w.frames.length; i++) { try { void w.frames[i].document; walk(w.frames[i]); } catch (e) {} } } catch (e) {} };
    walk(window);
    for (const w of wins) for (const k of ['Grids', 'RealGridJS', 'RealGrid']) {
      try { const g = w[k] && w[k].getActiveGrid && w[k].getActiveGrid(); if (g && typeof g.getDataSource === 'function') return g; } catch (e) {}
    }
    return null;
  }
  function columns(g) {
    const flat = [];
    const walk = (cs) => { for (const c of cs || []) { if (c && c.columns) walk(c.columns); else if (c) flat.push(c); } };
    try { walk(g.getColumns()); } catch (e) {}
    return flat;
  }
  function count(g) { try { return g.getDataSource().getRowCount(); } catch (e) { return 0; } }
  // 읽을 줄 번호들 — 접고 펴는(트리) 표는 getRowCount 가 맨 윗단만 셀 수 있어 자손까지(2026-12-20 실화면: 계정 10개만 읽힘)
  function ids(g) {
    const n = count(g);
    let dp = null;
    try { dp = g.getDataSource(); } catch (e) { return []; }
    let tree = null;
    try { if (typeof dp.getDescendants === 'function') tree = dp.getDescendants(-1); } catch (e) {}
    if (!(Array.isArray(tree) && tree.length) && typeof dp.getChildren === 'function') {
      const out = [];
      const walk = (p, depth) => { let ch = null; try { ch = dp.getChildren(p); } catch (e) {} for (const c of ch || []) { out.push(c); if (depth < 8) walk(c, depth + 1); } };
      walk(-1, 0);
      tree = out;
    }
    if (Array.isArray(tree) && tree.length > n) return tree;
    return Array.from({length: n}, (_, i) => i);
  }
  // 화면의 표 부품 모두 — 지금 쓰는 표 + Grids 꾸러미 안의 것 + 그릇마다(될 때만). 누른 표에 기대지 않고 머리글이 맞는 표를 고르려고
  // (2026-12-20 실화면: 콘솔 스크립트가 오른쪽 적요 표(Code · 적요내용 · 비고)를 '지금 쓰는 표'로 잡음)
  function allGrids() {
    const out = [];
    const add = (g) => { try { if (g && typeof g.getDataSource === 'function' && typeof g.getColumns === 'function' && !out.includes(g)) out.push(g); } catch (e) {} };
    const wins = [];
    const walk = (w) => { wins.push(w); try { for (let i = 0; i < w.frames.length; i++) { try { void w.frames[i].document; walk(w.frames[i]); } catch (e) {} } } catch (e) {} };
    walk(window);
    for (const w of wins) for (const k of ['Grids', 'RealGridJS', 'RealGrid']) {
      const G = w[k];
      if (!G) continue;
      try { add(G.getActiveGrid && G.getActiveGrid()); } catch (e) {}
      try {
        for (const v of Object.values(G)) {
          if (Array.isArray(v)) v.forEach(add);
          else if (v && typeof v === 'object') { add(v); try { Object.values(v).forEach(add); } catch (e) {} }
        }
      } catch (e) {}
    }
    for (const w of wins) fromBoxes(w, add);
    return out;
  }
  // 표 그릇(Lgrid · R_Top_grid …)에서 그 표 부품을 찾는다 — 2026-12-20 실화면 진단: 계정과목 화면은 옛 RealGridJS 라 꾸러미에 '지금 쓰는 표'(적요)만 있고
  // 왼쪽 계정 목록(Lgrid)은 꾸러미로 안 나온다. ① RealGrid.getGridInstance(그릇 · id) ② 그릇 · 그 안 요소에 붙은 값 ③ 화면 부품(React) 안에 둔 값.
  function fromBoxes(w, add) {
    let boxes = [];
    try { boxes = [...w.document.querySelectorAll('.realgrid_z, [id*="grid" i]')].filter((e) => e.getBoundingClientRect().width > 50); } catch (e) {}
    const look = (v, how) => { if (v && typeof v === 'object') { add(v, how); try { if (v.current) add(v.current, how); } catch (e) {} } };
    for (const box of boxes.slice(0, 20)) {
      const tag = '#' + (box.id || box.className.split(' ')[0]);
      for (const k of ['RealGrid', 'Grids', 'RealGridJS']) {
        const G = w[k];
        if (!G || typeof G.getGridInstance !== 'function') continue;
        try { add(G.getGridInstance(box), k + '.getGridInstance(' + tag + ')'); } catch (e) {}
        if (box.id) { try { add(G.getGridInstance(box.id), k + '.getGridInstance(id ' + tag + ')'); } catch (e) {} }
      }
      const els = [box, box.parentElement].concat([...box.querySelectorAll('*')].slice(0, 40)).filter(Boolean);
      for (const el of els) {
        let keys = [];
        try { keys = Object.keys(el); } catch (e) {}
        for (const key of keys) {
          let v = null;
          try { v = el[key]; } catch (e) { continue; }
          if (/^__react(Fiber|InternalInstance)\$/.test(key)) {
            let f = v;
            for (let d = 0; f && d < 25; d++, f = f.return) {
              const sn = f.stateNode;
              if (sn && typeof sn === 'object' && !(sn instanceof w.Node)) { look(sn, 'react ' + tag); try { for (const x of Object.values(sn)) look(x, 'react ' + tag); } catch (e) {} }
              try { for (const x of Object.values(f.memoizedProps || {})) look(x, 'react props ' + tag); } catch (e) {}
              let s = f.memoizedState;
              for (let n = 0; s && typeof s === 'object' && n < 30; n++, s = s.next) look(s.memoizedState, 'react state ' + tag);
            }
          } else look(v, 'el.' + key + ' ' + tag);
        }
      }
    }
  }
  function value(dp, i, f) { try { const v = dp.getValue(i, f); return v == null ? '' : String(v); } catch (e) { return ''; } }

  // 표 전체 — 보이는 칸 머리글 그대로(엑셀변환과 같은 모양). need 의 머리글이 다 있어야
  function readAll(g, need) {
    const vis = columns(g).filter((c) => c.visible !== false);
    const heads = vis.map((c) => label(c) || c.fieldName || c.name);
    if ((need || []).some((h) => !heads.some((x) => norm(x) === norm(h)))) return null;
    const dp = g.getDataSource();
    const rows = [];
    for (const i of ids(g)) rows.push(vis.map((c) => value(dp, i, c.fieldName || c.name)));
    return {heads, rows};
  }
  // 고른 칸만 — 머리글 별칭 묶음(같은 머리글이 둘이면 보이는 칸 먼저 — 실화면 계정과목 표의 '구분' 두 칸)
  function readPick(g, groups) {
    const flat = columns(g);
    const pick = [];
    for (const names of groups || []) {
      const want = names.map(norm);
      const hit = (x) => want.includes(norm(label(x))) || want.includes(norm(x.fieldName)) || want.includes(norm(x.name));
      const c = flat.find((x) => hit(x) && x.visible !== false) || flat.find(hit);
      if (!c) return null;
      pick.push(c.fieldName || c.name);
    }
    const dp = g.getDataSource();
    const rows = [];
    for (const i of ids(g)) rows.push(pick.map((f) => value(dp, i, f)));
    return {heads: (groups || []).map((x) => x[0]), rows};
  }
  // 표 그릇의 첫 줄을 누른 것처럼(합성 — 사람의 누름이 아니다. 안 되면 사람이 한 번 눌러 준다)
  function poke(el, offset) {
    const r = el.getBoundingClientRect();
    const x = r.left + Math.min(r.width * 0.25, 160), y = r.top + Math.min(offset || 45, r.height - 5);
    const t = document.elementFromPoint(x, y) || el;
    const o = {bubbles: true, cancelable: true, view: window, clientX: x, clientY: y, button: 0};
    for (const [K, type] of [[PointerEvent, 'pointerdown'], [MouseEvent, 'mousedown'], [PointerEvent, 'pointerup'], [MouseEvent, 'mouseup'], [MouseEvent, 'click']]) {
      try { t.dispatchEvent(new K(type, o)); } catch (e) {}
    }
  }
  // 열린 회사 — 윗줄 '접속회사' 칸(실화면 신용카드 화면, kafa 설정 bridge.header_company) · 브라우저 탭 제목
  function company(h, pattern) {
    const out = {name: '', bizno: '', title: ''};
    const q = (sel) => { try { return sel ? document.querySelector(sel) : null; } catch (e) { return null; } };
    for (const sel of (Array.isArray(h && h.name) ? h.name : [h && h.name])) {
      const e = q(sel);
      const t = e ? String(e.getAttribute('title') || e.textContent || '').trim() : '';
      if (t && !out.name) out.name = t.slice(0, 60);
    }
    const box = q(h && h.regno_box);
    if (box) for (const dt of box.querySelectorAll('dt')) {
      if (String(dt.textContent || '').trim() !== ((h && h.regno_label) || '등록번호')) continue;
      const m = String((dt.nextElementSibling && dt.nextElementSibling.textContent) || '').trim().match(/^(\d{3})-?(\d{2})-?(\d{5})$/);
      if (m) out.bizno = m[1] + m[2] + m[3];
    }
    try { const m = pattern ? String(document.title || '').match(new RegExp(pattern)) : null; if (m && m[1]) out.title = m[1].trim().slice(0, 60); } catch (e) {}
    return out;
  }

  // 표 내용의 지문(머리글 · 줄 수 · 앞 두 줄) — 바로 앞에 읽은 표(옛 탭)와 같으면 받지 않는다(반박 검토: 도우미의 누름이 안 먹으면
  // 앞 탭의 표가 '지금 쓰는 표'로 남아 금융 · 카드 자리에 일반 거래처가 들어갈 수 있었다)
  const sig = (got) => JSON.stringify([got.heads, got.rows.length, got.rows.slice(0, 2)]);
  // 표의 줄 수가 멈출 때까지 기다렸다 읽는다(2026-12-20 실화면: 되는 곳 · 안 되는 곳이 섞임 — 위하고가 자료를 다 불러오기 전에 읽으면
  // 비었거나 앞 탭 표 그대로). 0.5초마다 세어 같은 수가 두 번 이어지면 읽는다. 앞 탭 표와 같은 동안은 더 기다린다. 머리글이 안 맞으면 null.
  let sawStale = false;                                        // 이번 읽기에서 앞 탭 표가 그대로였는지 — 기다려도 안 바뀌니 다시 하지 말고 사람에게
  async function settled(g, req) {
    const one = () => (req.want === 'pick' ? readPick(g, req.heads) : readAll(g, req.need));
    const start = Date.now(), end = start + (req.settle_ms || 8000);
    let got = one(), prev = -1, same = 0;
    while (got) {
      const stale = req.avoid && sig(got) === req.avoid;
      if (stale && Date.now() - start >= Math.min(3000, req.settle_ms || 8000)) break;   // 앞 탭 표가 3초 넘게 그대로 — 이 표는 아니다(로딩 최적화)
      const n = got.rows.length;
      if (!stale && n > 0 && n === prev) { if (++same >= 1) break; } else same = 0;
      if (!stale && n === 0 && Date.now() - start >= Math.min(2000, req.settle_ms || 8000)) break;   // 2초 넘게 빈 표 — 빈 탭으로 보고(다시 한 번은 도우미가 본다) 8초를 다 기다리지 않는다
      prev = n;
      if (Date.now() >= end) break;
      await sleep(500);
      got = one();
    }
    if (got && req.avoid && sig(got) === req.avoid) sawStale = true;
    if (!got || (req.avoid && sig(got) === req.avoid)) return null;
    got.sig = sig(got);
    return got;
  }
  async function read(req) {
    sawStale = false;
    const tryOne = async () => {
      const g = active();
      return g ? settled(g, req) : null;
    };
    if (!req.fresh) { const got = await tryOne(); if (got) return got; }     // 이미 지금 쓰는 표가 맞으면(사람이 눌러 준 뒤 등)
    if (req.activate) {
      const boxes = [];
      for (const sel of (req.containers || []).concat(['.realgrid_z'])) {
        try { for (const c of document.querySelectorAll(sel)) if (shown(c) && !boxes.includes(c)) boxes.push(c); } catch (e) {}
      }
      boxes.sort((a, b) => (a.getBoundingClientRect().top - b.getBoundingClientRect().top) || (a.getBoundingClientRect().left - b.getBoundingClientRect().left));
      for (const c of boxes) {                                  // 표가 여럿이면(계정과목 — 계정 목록 · 적요) 하나씩 눌러 머리글이 맞는 것
        poke(c, req.offset);
        await sleep(400);
        const got = await tryOne();
        if (got) return got;
      }
    }
    if (req.want === 'pick') {                                  // 눌러서 안 되면 — 화면의 표 부품을 다 보고 머리글이 맞는 것 중 줄이 가장 많은 것
      let best = null, bestG = null;
      for (const g of allGrids()) {
        const got = readPick(g, req.heads);
        if (got && !(req.avoid && sig(got) === req.avoid) && (!best || got.rows.length > best.rows.length)) { best = got; bestG = g; }
      }
      if (bestG) return settled(bestG, req);
    }
    return null;
  }

  window.addEventListener('kafa-basics-read', async (e) => {
    let req = null;
    try { req = JSON.parse(String(e.detail || '')); } catch (x) { return; }
    if (!req || !req.id) return;
    let out;
    try {
      if (req.op === 'company') out = {ok: true, company: company(req.header_company, req.title_company)};
      else {
        const got = await read(req);
        out = got ? {ok: true, heads: got.heads, rows: got.rows, sig: got.sig} : {ok: false, reason: sawStale ? 'stale' : 'nogrid'};
      }
    } catch (x) { out = {ok: false, reason: 'error'}; }
    window.dispatchEvent(new CustomEvent('kafa-basics-result', {detail: JSON.stringify({id: req.id, out})}));
  });
})();
