// kafa — 위하고 계정과목 표 읽기(읽기만 — 위하고 자료를 바꾸지 않는다). 위하고 › 회계 › 기초정보관리 › '계정과목및적요등록(회계)' 화면에서
// F12 › 콘솔에 붙여 넣는다(표를 먼저 누르지 않아도 된다). 표 전체를 이 PC 에 CSV(계정과목및적요등록_<날짜>.csv)로 받고,
// 콘솔에는 줄 수만 찍는다. 그 파일을 kafa › 관리 › 수임처 › 그 수임처 상세 › 계정과목 › '가져오기'로 넣는다(수임처 계정표).
// 칸은 머리글로 찾는다(Code · 계정과목 · 구분 · 사용 · 관계 — config/fetch/wehago_basics_flow.yaml accounts.header_texts 와 같은 실화면 머리글).
// 2026-12-20 실화면: '지금 쓰는 표'가 오른쪽 적요 표(Code · 적요내용 · 비고)일 수 있어 화면의 표 부품을 다 보고 머리글이 맞는 것 중 줄이
// 가장 많은 것을 읽는다. 접고 펴는(트리) 표는 맨 윗단만 세지 않게 자손까지(계정이 10개만 읽힌 경우).
// 위하고 코드가 5자리(×100, 예 81100)면 kafa 의 3자리(811)로 바꾼다(신용카드 표와 같은 배수 — 2026-12-19 실화면).
(() => {
  const say = (...a) => console.log('%c[kafa]', 'color:#0a7', ...a);
  const bad = (...a) => console.warn('%c[kafa]', 'color:#c00', '✗', ...a);
  const HEADS = [['Code', '코드', 'CODE', '계정코드'], ['계정과목', '계정과목명', '계정명'], ['구분'], ['사용', '사용여부'], ['관계']];
  const norm = (s) => String(s == null ? '' : s).replace(/\s/g, '');
  const label = (c) => { const h = c && c.header; return norm(h && (h.text != null ? h.text : h)); };
  const columns = (g) => { const flat = []; const walk = (cs) => { for (const c of cs || []) { if (c && c.columns) walk(c.columns); else if (c) flat.push(c); } };
    try { walk(g.getColumns()); } catch (e) {} return flat; };
  const grids = [];
  const add = (g) => { try { if (g && typeof g.getDataSource === 'function' && typeof g.getColumns === 'function' && !grids.includes(g)) grids.push(g); } catch (e) {} };
  for (const k of ['Grids', 'RealGridJS', 'RealGrid']) {
    const G = window[k];
    if (!G) continue;
    try { add(G.getActiveGrid && G.getActiveGrid()); } catch (e) {}
    try { for (const v of Object.values(G)) { if (Array.isArray(v)) v.forEach(add); else if (v && typeof v === 'object') { add(v); try { Object.values(v).forEach(add); } catch (e) {} } } } catch (e) {}
    if (typeof G.getGridInstance === 'function') {
      try { for (const c of document.querySelectorAll('.realgrid_z, [id*="GRID"], [id*="Grid"]')) { try { add(G.getGridInstance(c)); } catch (e) {} } } catch (e) {}
    }
  }
  const ids = (g) => {
    const dp = g.getDataSource();
    let n = 0; try { n = dp.getRowCount(); } catch (e) {}
    let tree = null;
    try { if (typeof dp.getDescendants === 'function') tree = dp.getDescendants(-1); } catch (e) {}
    if (!(Array.isArray(tree) && tree.length) && typeof dp.getChildren === 'function') {
      const out = []; const walk = (p, d) => { let ch = null; try { ch = dp.getChildren(p); } catch (e) {} for (const c of ch || []) { out.push(c); if (d < 8) walk(c, d + 1); } };
      walk(-1, 0); tree = out;
    }
    return Array.isArray(tree) && tree.length > n ? tree : Array.from({length: n}, (_, i) => i);
  };
  const pickOf = (g) => {
    const flat = columns(g);
    const pick = [];
    for (const names of HEADS) {
      const want = names.map(norm);
      const hit = (x) => want.includes(label(x)) || want.includes(norm(x.fieldName)) || want.includes(norm(x.name));
      const c = flat.find((x) => hit(x) && x.visible !== false) || flat.find(hit);   // '구분'이 두 칸 — 보이는 칸을 먼저
      if (!c && pick.length < 2) return null;
      pick.push(c ? (c.fieldName || c.name) : null);
    }
    return pick;
  };
  let best = null;
  for (const g of grids) { const p = pickOf(g); if (p) { const r = ids(g); if (!best || r.length > best.ids.length) best = {g, pick: p, ids: r}; } }
  if (!best) {
    bad(`계정과목 목록 표를 찾지 못했습니다 — 화면의 표 ${grids.length}개(칸: ${grids.map((g) => columns(g).map(label).filter(Boolean).slice(0, 8).join(' / ')).join(' ┃ ') || '없음'}). `
        + '왼쪽 계정 목록 표의 줄을 한 번 누른 뒤 다시 붙여 넣으세요');
    return;
  }
  const dp = best.g.getDataSource();
  const get = (r, f) => { if (!f) return ''; try { const v = dp.getValue(r, f); return v == null ? '' : String(v).trim(); } catch (e) { return ''; } };
  const q = (v) => (/[",\r\n]/.test(v) ? '"' + v.replace(/"/g, '""') + '"' : v);
  const lines = [['코드', '계정과목', '구분', '사용', '관계'].join(',')];
  let n = 0;
  for (const r of best.ids) {
    const vals = best.pick.map((f) => get(r, f));
    let code = vals[0].replace(/\D/g, '');
    if (!code || !vals[1]) continue;
    if (code.length === 5 && code.endsWith('00')) code = code.slice(0, 3);           // 81100 → 811
    vals[0] = code;
    lines.push(vals.map(q).join(','));
    n++;
  }
  if (!n) { bad('읽은 계정이 없습니다 — 계정 목록이 비어 있거나 다른 표입니다'); return; }
  const day = new Date().toISOString().slice(0, 10).replace(/-/g, '');
  const name = `계정과목및적요등록_${day}.csv`;
  const url = URL.createObjectURL(new Blob(['\ufeff' + lines.join('\r\n')], {type: 'text/csv'}));
  const a = document.createElement('a');
  a.href = url; a.download = name; document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10000);
  say(`계정과목 ${n}개를 '${name}' 파일로 받았습니다(표 줄 ${best.ids.length}, 위하고 자료는 바꾸지 않음). kafa › 관리 › 수임처 › 그 수임처 상세 › 계정과목 › '가져오기'로 넣으세요.`);
})();
