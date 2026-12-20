// kafa — 위하고 표 진단(읽기만 · 값은 찍지 않는다). 계정과목이 덜 읽히거나 못 찾을 때 그 화면의 F12 › 콘솔에 붙여 넣고,
// 콘솔에 찍힌 [kafa 진단] 글을 그대로 복사해 개발자에게 보낸다. 찍는 것: 주소의 화면 부분(뒤의 수임처 값은 빼고) · 표 부품마다 칸 이름 ·
// 줄 수(getRowCount · 보이는 줄 · 접고 펴는 표의 자손 수) · 표 종류 · 'Grids' 꾸러미의 열쇠 이름, '사용' · '구분' 같은 짧은 칸은 값마다 줄 수.
// 거래처 이름 · 번호 같은 값은 찍지 않는다(2026-12-20 '계정 10개만 읽힘' · '적요 표를 잡음' 진단용).
(() => {
  const norm = (s) => String(s == null ? '' : s).replace(/\s/g, '');
  const label = (c) => { const h = c && c.header; return String(h && (h.text != null ? h.text : h) || ''); };
  const columns = (g) => { const flat = []; const walk = (cs) => { for (const c of cs || []) { if (c && c.columns) walk(c.columns); else if (c) flat.push(c); } };
    try { walk(g.getColumns()); } catch (e) {} return flat; };
  const out = [];
  const line = (t) => out.push(t);
  line('주소 화면: ' + (location.hash.split('?')[0] || '(없음)') + ' · 쪽 제목 글자 수 ' + document.title.length);
  const boxes = [...document.querySelectorAll('.realgrid_z, #GRID_TOP, [id*="GRID"], [id*="Grid"]')].filter((e) => e.getBoundingClientRect().width > 50);
  line('표 그릇: ' + boxes.length + '개 (' + boxes.map((b) => (b.id || b.className.split(' ')[0] || b.tagName) + (b.getBoundingClientRect().height < 20 ? '·숨김' : '')).slice(0, 12).join(', ') + ')');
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
    if (typeof G.getGridInstance === 'function') for (const b of boxes) { try { add(G.getGridInstance(b), k + '.getGridInstance(#' + b.id + ')'); } catch (e) {} }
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
    const short = cols.filter((c) => /사용|구분|관계|차대|yn_|ty_|gb/i.test(label(c) + ' ' + (c.fieldName || '')));
    for (const c of short.slice(0, 6)) {
      const f = c.fieldName || c.name, cnt = {};
      const m = typeof n === 'number' ? Math.min(n, 5000) : 0;
      for (let r = 0; r < m; r++) { let v = ''; try { v = dp.getValue(r, f); } catch (e) {} v = String(v == null ? '' : v); cnt[v.length <= 6 ? (v || '(빈칸)') : '(긴 값)'] = (cnt[v.length <= 6 ? (v || '(빈칸)') : '(긴 값)'] || 0) + 1; }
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
