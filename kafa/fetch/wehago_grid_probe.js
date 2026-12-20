// kafa — 위하고 표 진단(읽기만 · 값은 찍지 않는다). 계정과목이 덜 읽히거나 못 찾을 때 그 화면의 F12 › 콘솔에 붙여 넣고,
// 콘솔에 찍힌 [kafa 진단] 글을 그대로 복사해 개발자에게 보낸다. 찍는 것: 주소의 화면 부분(뒤의 수임처 값은 빼고) · 표 부품마다 칸 이름 ·
// 줄 수(getRowCount · 보이는 줄 · 접고 펴는 표의 자손 수) · 표 종류 · 'Grids' 꾸러미의 열쇠 이름, 이름이 '사용' · '구분' · '관계' · '차대구분'인 칸만
// 값마다 줄 수(값은 사용/미사용 · 차변/대변 같은 정해 둔 낱말과 두 글자 부호만 — 그 밖은 '(그 밖)').
// 거래처 이름 · 번호 같은 값은 찍지 않는다(2026-12-20 '계정 10개만 읽힘' · '적요 표를 잡음' 진단용).
(async () => {
  const norm = (s) => String(s == null ? '' : s).replace(/\s/g, '');
  const label = (c) => { const h = c && c.header; if (h && typeof h === 'object') return String(h.text != null ? h.text : (h.title || '')); return String(h || ''); };
  const columns = (g) => { const flat = []; const walk = (cs) => { for (const c of cs || []) { if (c && c.columns) walk(c.columns); else if (c) flat.push(c); } };
    try { walk(g.getColumns()); } catch (e) {} return flat; };
  const out = [];
  const line = (t) => out.push(t);
  line('주소 화면: ' + (location.hash.split('?')[0] || '(없음)') + ' · 쪽 제목 글자 수 ' + document.title.length);
  const boxes = [...document.querySelectorAll('.realgrid_z, [id*="grid" i]')].filter((e) => e.getBoundingClientRect().width > 50);
  line('표 그릇: ' + boxes.length + '개 (' + boxes.map((b) => (b.id || b.className.split(' ')[0] || b.tagName) + (b.getBoundingClientRect().height < 20 ? '·숨김' : '')).slice(0, 12).join(', ') + ')');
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
  const grids = [];
  const where = new Map();
  const add = (g, how) => { try { if (g && typeof g.getDataSource === 'function' && typeof g.getColumns === 'function' && !grids.includes(g)) { grids.push(g); where.set(g, how); } } catch (e) {} };
  for (const k of ['Grids', 'RealGridJS', 'RealGrid']) {
    const G = window[k];
    if (!G) { line(k + ': 없음'); continue; }
    let keys = [];
    try { keys = Object.keys(G); } catch (e) {}
    line(k + ': 열쇠 ' + keys.length + '개 (' + keys.slice(0, 20).map((x) => x + ':' + (Array.isArray(G[x]) ? 'array' + G[x].length : typeof G[x])).join(', ') + ')');
    try { add(G.getActiveGrid && G.getActiveGrid(), k + '.getActiveGrid'); } catch (e) {}
    for (const x of keys) {
      try { const v = G[x]; if (Array.isArray(v)) v.forEach((g) => add(g, k + '.' + x + '[]')); else if (v && typeof v === 'object') { add(v, k + '.' + x); Object.values(v).forEach((g) => add(g, k + '.' + x + '.*')); } } catch (e) {}
    }
  }
  fromBoxes(window, add);
  for (const b of boxes.filter((e) => { const r = e.getBoundingClientRect(); return r.width > 120 && r.height > 60; })) {   // 그릇을 하나씩 눌러 '지금 쓰는 표'로(읽기만)
    const r = b.getBoundingClientRect(), x = r.left + Math.min(r.width * 0.25, 160), y = r.top + Math.min(45, r.height - 5);
    const t = document.elementFromPoint(x, y) || b;
    const o = {bubbles: true, cancelable: true, view: window, clientX: x, clientY: y, button: 0};
    for (const [K, type] of [[PointerEvent, 'pointerdown'], [MouseEvent, 'mousedown'], [PointerEvent, 'pointerup'], [MouseEvent, 'mouseup'], [MouseEvent, 'click']]) { try { t.dispatchEvent(new K(type, o)); } catch (e) {} }
    await new Promise((ok) => setTimeout(ok, 400));
    for (const k of ['Grids', 'RealGridJS', 'RealGrid']) { try { add(window[k] && window[k].getActiveGrid && window[k].getActiveGrid(), '누름 #' + (b.id || '?') + ' → ' + k + '.getActiveGrid'); } catch (e) {} }
  }
  line('표 부품: ' + grids.length + '개');
  grids.forEach((g, i) => {
    let dp = null; try { dp = g.getDataSource(); } catch (e) {}
    const cols = columns(g);
    const n = (() => { try { return dp.getRowCount(); } catch (e) { return '?'; } })();
    const items = (() => { try { return g.getItemCount(); } catch (e) { return '?'; } })();
    const kind = (() => { try { return (dp && dp.constructor && dp.constructor.name) || typeof dp; } catch (e) { return '?'; } })();
    const fns = ['getDescendants', 'getChildren', 'getChildCount', 'getDescendantCount', 'getJsonRows', 'getRows'].filter((f) => dp && typeof dp[f] === 'function');
    let desc = '';
    try { if (dp && typeof dp.getDescendants === 'function') desc = ' · 자손 ' + (dp.getDescendants(-1) || []).length; } catch (e) { desc = ' · 자손 ?'; }
    try { if (dp && typeof dp.getChildren === 'function') desc += ' · 맨 윗단 ' + (dp.getChildren(-1) || []).length; } catch (e) {}
    let paging = '';
    try { if (typeof g.getPaging === 'function') paging = ' · 쪽 나눔 ' + JSON.stringify(g.getPaging()); } catch (e) {}
    line(`[표 ${i + 1}] ${where.get(g)} · 종류 ${kind} · 줄 ${n} · 보이는 줄 ${items}${desc}${paging} · 함수 ${fns.join('/') || '-'}`);
    line('   칸: ' + cols.map((c) => (label(c) || '(이름 없음)') + '=' + (c.fieldName || c.name) + (c.visible === false ? '(숨김)' : '')).join(' / '));
    // 값마다 줄 수는 이름이 정확히 이 칸인 것만, 값도 정해 둔 낱말 · 짧은 부호만 — 그 밖은 '(그 밖)'으로만 센다(이름 같은 값이 새지 않게 — 반박 검토)
    const SHORT_HEADS = ['사용', '사용여부', '구분', '관계', '차대', '차대구분'];
    const SAFE = new Set(['사용', '미사용', '여', '부', '예', '아니오', '차변', '대변', '차', '대', '자산', '부채', '자본', '수익', '비용', '경비', '판관', '제조', '도급', '분양', '운송']);
    const safe = (v) => v === '' ? '(빈칸)' : (/^[0-9A-Za-z]{1,2}$/.test(v) || /^(true|false)$/i.test(v) || SAFE.has(v)) ? v : '(그 밖)';
    const short = cols.filter((c) => SHORT_HEADS.includes(norm(label(c))));
    for (const c of short.slice(0, 6)) {
      const f = c.fieldName || c.name, cnt = {};
      const m = typeof n === 'number' ? Math.min(n, 5000) : 0;
      for (let r = 0; r < m; r++) { let v = ''; try { v = dp.getValue(r, f); } catch (e) {} const k = safe(String(v == null ? '' : v).trim()); cnt[k] = (cnt[k] || 0) + 1; }
      line(`   '${label(c) || f}' 값마다 줄 수: ` + Object.entries(cnt).slice(0, 12).map(([k, v]) => k + '×' + v).join(', '));
    }
    const code = cols.find((c) => ['code', '코드', '계정코드'].includes(norm(label(c)).toLowerCase()));
    if (code && typeof n === 'number') {
      let five = 0, three = 0, other = 0;
      for (let r = 0; r < Math.min(n, 5000); r++) { let v = ''; try { v = String(dp.getValue(r, code.fieldName || code.name) || ''); } catch (e) {} v = v.replace(/\D/g, '');
        if (/^\d{3}00$/.test(v)) five++; else if (/^\d{3}$/.test(v)) three++; else other++; }
      line(`   코드 모양: 5자리(xxx00) ${five} · 3자리 ${three} · 그 밖 ${other}`);
    }
  });
  const text = '[kafa 진단]\n' + out.join('\n');
  console.log(text);
  try { copy(text); console.log('%c[kafa] 진단 글을 복사했습니다 — 그대로 붙여 넣어 보내 주세요.', 'color:#0a7'); } catch (e) {}
})();
