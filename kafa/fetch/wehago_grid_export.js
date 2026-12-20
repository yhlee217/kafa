// kafa — 위하고 표 통째로 내보내기(읽기만). 지금 누른 표(예: 회계 › 일반전표입력)의 모든 칸 · 모든 줄을 json 파일 하나로 이 PC 내려받기 폴더에.
// 쓰는 법: 위하고에서 그 화면을 조회하고 표의 줄을 한 번 누른 뒤, F12 › 콘솔에 붙여 넣고 Enter(처음이면 allow pasting 을 먼저).
// 파일 이름: kafa_표내보내기_<화면>_<날짜시각>.json — 사원 이름 · 거래처 · 금액이 그대로 들어 있다. 이 PC 에만 두고 kafa 만 읽는다
// (메일 · 메신저 · AI 대화창에 올리지 않는다). 콘솔에는 칸 이름 · 줄 수 · 파일 이름만 찍는다. 위하고 자료는 바꾸지 않는다.
(() => {
  const say = (...a) => console.log('%c[kafa]', 'color:#0e6a62;font-weight:bold', ...a);
  // 표 찾기: ① 지금 누른 표(getActiveGrid) ② 없으면 창 · 틀(iframe)에 있는 표를 모두 찾아 줄이 가장 많은 것.
  // 화면마다 표 부품이 달라(계정별원장 등) ①만으로는 못 찾는 일이 있어 ②를 둔다 — 값은 보지 않고 줄 수 · 칸 수만 비교한다.
  const isGrid = (o) => { try { return !!o && typeof o === 'object' && typeof o.getDataSource === 'function' && typeof o.getColumns === 'function'; } catch (e) { return false; } };
  const rowsOf = (g) => { try { return g.getDataSource().getRowCount() || 0; } catch (e) { return -1; } };
  function windows() {
    const wins = [];
    const walk = (w) => { wins.push(w); try { for (let i = 0; i < w.frames.length; i++) { try { void w.frames[i].document; walk(w.frames[i]); } catch (e) {} } } catch (e) {} };
    walk(window);
    return wins;
  }
  const stats = { roots: 0, hits: 0, fiber: 0, walked: 0, comps: new Set(), keys: new Set() };
  function findGrid() {
    const wins = windows();
    const cands = []; const seenG = new Set(); const seenO = new Set(); stats.roots = 0; stats.hits = 0; stats.fiber = 0; stats.walked = 0; stats.comps = new Set(); stats.keys = new Set();
    const take = (o, w, active) => { if (isGrid(o) && !seenG.has(o)) { seenG.add(o); cands.push({ g: o, w, active: !!active }); } };
    for (const w of wins) for (const k of ['Grids', 'RealGridJS', 'RealGrid']) {
      try { take(w[k] && w[k].getActiveGrid && w[k].getActiveGrid(), w, true); } catch (e) {}
    }
    // 안을 얕게 훑기(깊이 2) — 배열 · Map · 보통 객체 속에 든 표. 값은 보지 않고 표인지만 본다.
    const dig = (v, w, depth) => {
      if (!v || (typeof v !== 'object' && typeof v !== 'function') || seenO.has(v)) return; seenO.add(v);
      take(v, w); if (isGrid(v) || depth <= 0) return;
      let vals = [];
      try { if (v instanceof Map) vals = [...v.values()]; else if (Array.isArray(v)) vals = v; else vals = Object.getOwnPropertyNames(v).map((k) => { try { return v[k]; } catch (e) { return null; } }); } catch (e) {}
      vals.slice(0, 500).forEach((x) => dig(x, w, depth - 1));
    };
    const LIBS = ['Grids', 'RealGridJS', 'RealGrid'];
    for (const w of wins) {
      // ⓐ 표 부품 안의 목록(Grids 등) — 표 목록을 돌려주는 인자 없는 함수도 불러 본다
      for (const k of LIBS) {
        let lib; try { lib = w[k]; } catch (e) { continue; }
        if (!lib) continue;
        dig(lib, w, 2);
        let names = []; try { let o = lib; while (o && o !== Object.prototype) { names.push(...Object.getOwnPropertyNames(o)); o = Object.getPrototypeOf(o); } } catch (e) {}
        for (const m of new Set(names)) {
          if (!/^(get)?(all)?(grid|grids|gridlist|gridviews|instances|gridinstances)$/i.test(m)) continue;
          try { if (typeof lib[m] === 'function' && lib[m].length === 0) dig(lib[m](), w, 2); } catch (e) {}
        }
      }
      // ⓑ 창 이름에 걸린 표
      let keys = []; try { keys = Object.keys(w); } catch (e) {}
      for (const k of keys) {
        let v; try { v = w[k]; } catch (e) { continue; }
        take(v, w);
        if (v && typeof v === 'object' && /grid/i.test(k)) dig(v, w, 1);
      }
      // ⓒ 화면 요소에 붙은 표(표를 그리는 상자에 프로그램이 걸어 둔 것)
      let els = []; try { els = [...w.document.querySelectorAll('div,section,canvas')].filter((e) => /grid|rg-/i.test(String(e.className || '') + ' ' + (e.id || ''))).slice(0, 400); } catch (e) {}
      // ⓓ RealGrid2: 표를 그린 상자(.rg-root)와 그 바깥 상자들을 getGridInstance 등에 넘겨 표 객체를 받는다.
      //    표 상자와 RealGrid 가 서로 다른 틀(iframe)에 있을 수 있어 모든 틀의 RealGrid 에 모두 물어본다.
      let roots = []; try { roots = [...w.document.querySelectorAll('.rg-root')]; } catch (e) {}
      stats.roots += roots.length;
      for (const r of roots) {
        const boxes = []; let x = r; for (let i = 0; i < 6 && x; i++) { boxes.push(x); x = x.parentElement; }
        for (const box of boxes) {
          for (const lw of wins) for (const k of LIBS) {
            let lib; try { lib = lw[k]; } catch (e) { continue; }
            for (const fn of ['getGridInstance', 'getGridView', 'getInstance']) {
              let f; try { f = lib && lib[fn]; } catch (e) { continue; }
              if (typeof f !== 'function') continue;
              for (const arg of [box, box.id].filter(Boolean)) {
                try { const g = f.call(lib, arg); if (g) stats.hits++; take(g, w); } catch (e) {}
              }
            }
          }
        }
      }
      // ⓔ React 부품(위하고 OBT 그리드)이 감싼 표: 표 상자의 React 연결(__reactFiber…)을 따라 올라가며
      //    부품의 props · 상태 · 인스턴스 안에서 표 객체를 찾는다(값은 보지 않는다).
      for (const r of roots) {
        // 표 상자는 RealGrid 가 만든 것이라 React 연결이 없다 — 바깥 상자로 올라가며 처음 React 연결이 붙은 곳을 찾는다
        let host = r; let fk = null;
        for (let i = 0; i < 15 && host && !fk; i++) {
          try { fk = Object.keys(host).find((k) => /^__react(Fiber|InternalInstance)\$/.test(k)) || null; } catch (e) {}
          if (!fk) host = host.parentElement;
        }
        if (!fk) continue;
        stats.fiber++;
        let f = host[fk];
        // 옛 React(15판): 연결이 화면 부품(_currentElement · _hostParent)이고, 만든 부품은 _owner 의 _instance 에 있다
        try {
          if (f && !('return' in f) && ('_currentElement' in f || '_hostParent' in f)) {
            try { if (!stats.keys.size) Object.getOwnPropertyNames(f).slice(0, 40).forEach((k) => stats.keys.add(k)); } catch (e) {}
            const seenOwn = new Set();
            let hp = f;
            for (let i = 0; i < 30 && hp; i++, hp = hp._hostParent) {
              let own = hp._currentElement && hp._currentElement._owner;
              for (let j = 0; j < 30 && own && !seenOwn.has(own); j++) {
                seenOwn.add(own); stats.walked++;
                try { dig(own._instance, w, 3); } catch (e) {}
                try { const n = own._currentElement && own._currentElement.type; const nm = n && (n.displayName || n.name); if (nm && stats.comps.size < 30) stats.comps.add(nm); } catch (e) {}
                own = own._currentElement && own._currentElement._owner;
              }
            }
            continue;
          }
        } catch (e) {}
        try { if (f && !stats.keys.size) Object.getOwnPropertyNames(f).slice(0, 40).forEach((k) => stats.keys.add(k)); } catch (e) {}
        for (let i = 0; i < 40 && f; i++, f = f.return) {
          stats.walked++;
          try { if (f.stateNode && !(f.stateNode instanceof w.Node)) dig(f.stateNode, w, 3); } catch (e) {}
          try { dig(f.memoizedProps, w, 3); } catch (e) {}
          try { let h = f.memoizedState; for (let j = 0; j < 30 && h; j++, h = h.next) dig(h.memoizedState, w, 2); } catch (e) {}
          if (i < 12) { try { const n = (f.type && (f.type.displayName || f.type.name)) || ''; if (n) stats.comps.add(n); } catch (e) {} }
        }
      }
      for (const el of els) {
        let ks = []; try { ks = Object.getOwnPropertyNames(el); } catch (e) {}
        for (const k of ks) { let v; try { v = el[k]; } catch (e) { continue; } dig(v, w, 1); }
      }
    }
    // 자료가 붙지 않은 빈 표(getDataSource() 가 비어 있음)는 뺀다
    const live = cands.filter((c) => { try { const dp = c.g.getDataSource(); return !!dp && typeof dp.getRowCount === 'function'; } catch (e) { return false; } });
    cands.length = 0; cands.push(...live);
    if (!cands.length) return null;
    // 첫째 = 누른 표, 없으면 줄이 가장 많은 표. 나머지 표도 함께 담는다(계정별원장처럼 왼쪽 목록을 누르면 오른쪽 원장이 따로 있는 화면).
    cands.sort((a, b) => (b.active - a.active) || (rowsOf(b.g) - rowsOf(a.g)));
    return cands;
  }
  const found = findGrid();
  if (!found) {
    // 무엇이 있는지 이름만(값 없음) — 이 줄을 알려 주시면 이 화면용으로 고칩니다.
    const names = new Set(); const inside = [];
    windows().forEach((w, i) => {
      try { Object.keys(w).filter((k) => /grid|spread|sheet|ledger/i.test(k)).slice(0, 30).forEach((k) => names.add(k)); } catch (e) {}
      for (const k of ['Grids', 'RealGridJS', 'RealGrid']) {
        let lib; try { lib = w[k]; } catch (e) { continue; }
        if (!lib) continue;
        let ns = []; try { let o = lib; while (o && o !== Object.prototype && o !== Function.prototype) { ns.push(...Object.getOwnPropertyNames(o)); o = Object.getPrototypeOf(o); } } catch (e) {}
        const kinds = [...new Set(ns)].filter((n) => !/^(length|name|prototype|caller|arguments|constructor)$/.test(n)).slice(0, 60)
          .map((n) => { let t = '?'; try { const v = lib[n]; t = typeof v === 'function' ? 'fn' : (v && v.constructor && v.constructor.name) || typeof v; } catch (e) {} return `${n}:${t}`; });
        inside.push(`틀${i} ${k} = ${kinds.join(', ')}`);
      }
    });
    console.warn('[kafa] 표를 찾지 못했습니다 — 표의 줄을 한 번 누른 뒤 다시 붙여 넣어 주세요. 그래도 안 되면 아래 줄을 알려 주세요.');
    say('화면에 있는 표 부품 이름:', names.size ? [...names].join(', ') : '(없음)', `· 틀 ${windows().length}개 · 표 상자(.rg-root) ${stats.roots}개 · getGridInstance 응답 ${stats.hits}번 · React 연결 ${stats.fiber}개(${stats.walked}단계)`);
    if (stats.comps.size) say('표 상자 위 부품 이름:', [...stats.comps].slice(0, 30).join(', '));
    if (stats.keys.size) say('React 연결 안(이름만):', [...stats.keys].join(', '));
    inside.forEach((t) => say('부품 안(이름:종류만):', t));
    return;
  }
  // 표 하나 → {칸, 줄}
  function dump(g) {
    const dp = g.getDataSource();
    const heads = {}; const visible = new Set(); const order = [];
    const walkc = (cs) => { for (const c of cs || []) { if (c && c.columns) walkc(c.columns); else if (c) {
      const f = c.fieldName || c.name; if (!f) continue;
      let h = ''; try { h = (c.header && (c.header.text || c.header)) || ''; } catch (e) {}
      heads[f] = String(typeof h === 'string' ? h : '').replace(/\s+/g, ' ').trim(); if (c.visible !== false) visible.add(f); order.push(f);
    } } };
    try { walkc(g.getColumns()); } catch (e) {}
    const fields = []; const seen = new Set();
    const add = (f) => { if (f && !seen.has(f)) { seen.add(f); fields.push(f); } };
    order.forEach(add);
    try { (dp.getFields() || []).forEach((f) => add(f && (f.fieldName || f.orgFieldName || f))); } catch (e) {}
    const n = dp.getRowCount();
    const rows = [];
    for (let r = 0; r < n; r++) {
      const o = {};
      for (const f of fields) { try { const v = dp.getValue(r, f); if (v !== null && v !== undefined && v !== '') o[f] = v; } catch (e) {} }
      rows.push(o);
    }
    return { fields: fields.map((f) => ({ field: f, header: heads[f] || '', visible: visible.has(f) })), rows };
  }
  const dumps = found.map((c) => { try { return { ...dump(c.g), active: c.active }; } catch (e) { return null; } }).filter(Boolean);
  if (!dumps.length) { console.warn('[kafa] 표는 있지만 읽을 수 있는 줄이 없습니다 — 조회를 누른 뒤 다시 붙여 넣어 주세요.'); return; }
  const w = found[0].w;
  const screen = (() => { try { const t = String((w.document && w.document.title) || document.title || ''); return t.replace(/[\\/:*?"<>|\s]+/g, '_').slice(0, 40); } catch (e) { return ''; } })();
  const now = new Date(); const pad = (x) => String(x).padStart(2, '0');
  const stamp = `${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}-${pad(now.getHours())}${pad(now.getMinutes())}${pad(now.getSeconds())}`;
  const out = { kafa: 'grid-export', v: 1, read_at: now.toISOString(), title: String((w.document && w.document.title) || document.title || ''),
    url: String(location.pathname || ''), fields: dumps[0].fields, rows: dumps[0].rows, active: dumps[0].active,
    others: dumps.slice(1) };
  const name = `kafa_표내보내기_${screen || '위하고'}_${stamp}.json`;
  const blob = new Blob([JSON.stringify(out)], { type: 'application/json' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob); a.download = name; document.body.appendChild(a); a.click();
  setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 2000);
  say(`표를 내보냈습니다 — 표 ${dumps.length}개 → 내려받기 폴더 '${name}'`);
  dumps.forEach((d, i) => say(`표${i + 1}${d.active ? '(누른 표)' : ''}: 칸 ${d.fields.length}개 · 줄 ${d.rows.length}개 — 보이는 칸:`,
    d.fields.filter((f) => f.visible).map((f) => `${f.header || '(머리글 없음)'}=${f.field}`).join(' · ')));
  say('이 파일에는 사원 이름 · 거래처 · 금액이 그대로 들어 있습니다 — 이 PC 에만 두세요(대화창 · 메일에 올리지 않기).');
})();
