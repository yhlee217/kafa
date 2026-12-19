// kafa — 위하고 신용카드 표 읽기(S1, **읽기만** — 위하고 자료를 바꾸지 않는다). kafa 대조표 화면의 '위하고 표 읽기 스크립트 복사'로 받은 것을
// 평소 Edge 의 위하고 신용카드 화면 F12 › 콘솔에 붙여 넣는다(위쪽 목록 표의 줄을 한 번 누른 뒤). 표 전체를 이 PC 에 파일(kafa_위하고표_….json)로
// 받고, 콘솔에는 줄 수만 찍는다(거래처 · 금액 · 번호는 찍지 않는다). 그 파일을 kafa 대조표의 '고친 뒤 위하고 파일 넣기'로 넣는다.
// 칸 이름은 kafa 가 config/fetch/wehago_fix.yaml grid.list 에서 넣어 준다(2026-12-19 실화면). 설계 docs/proposals/위하고_반영_2단계_설계.md 3-5 · 9(S1).
(() => {
  const CFG = /*KAFA_CFG*/{"fields": {}, "origins": [], "run": "", "period": "", "purpose": "compare", "auto": false}/*KAFA_CFG_END*/;
  const say = (...a) => console.log('%c[kafa]', 'color:#0a7', ...a);
  const bad = (...a) => console.warn('%c[kafa]', 'color:#c00', '✗', ...a);
  const NEED = ['date', 'vendor', 'total', 'type'];

  function findGrid() {
    const wins = [];
    const walk = (w) => { wins.push(w); try { for (let i = 0; i < w.frames.length; i++) { try { void w.frames[i].document; walk(w.frames[i]); } catch (e) {} } } catch (e) {} };
    walk(window);
    for (const w of wins) {
      for (const k of ['Grids', 'RealGridJS', 'RealGrid']) {
        try { const g = w[k] && w[k].getActiveGrid && w[k].getActiveGrid(); if (g) return {g, w}; } catch (e) {}
      }
    }
    return null;
  }

  // 자료의 칸 이름 — 표 칸(소문자) · 자료(대문자)가 같은 칸이면 하나로(2026-12-19 실화면)
  function fieldNames(g, dp) {
    const out = new Map();
    const add = (f) => { if (typeof f === 'string' && f && !out.has(f.toLowerCase())) out.set(f.toLowerCase(), f); };
    const walkc = (cs) => { for (const c of cs || []) { if (c && c.columns) walkc(c.columns); else if (c) add(c.fieldName || c.name); } };
    try { walkc(g.getColumns()); } catch (e) {}
    try { (dp.getFields ? dp.getFields() : []).forEach((f) => add(f && (f.fieldName || f.orgFieldName || f))); } catch (e) {}
    return out;
  }

  // 열린 회사의 사업자번호 — 화면 글자 중 사업자번호 모양이 하나뿐일 때만(표는 그림이라 글자에 없다). kafa 가 수임처와 맞춰 본다
  function companyBizno(doc) {
    const seen = new Set();
    try {
      for (const e of doc.querySelectorAll('body *')) {
        if (e.childElementCount) continue;
        const m = String(e.textContent || '').match(/\b(\d{3})-(\d{2})-(\d{5})\b/);
        if (m) seen.add(m[1] + m[2] + m[3]);
      }
    } catch (e) {}
    return seen.size === 1 ? [...seen][0] : '';
  }

  const hit = findGrid();
  if (!hit) { bad('그림 표를 찾지 못했습니다 — 위쪽 신용카드 목록 표의 줄을 한 번 누른 뒤 다시 붙여 넣으세요'); return; }
  if (CFG.origins && CFG.origins.length && !CFG.origins.includes(location.origin)) {
    bad(`위하고 신용카드 화면이 아닙니다(${location.origin}) — 위하고 회계 › 신용카드 화면에서 붙여 넣으세요`); return;
  }
  const {g, w} = hit;
  const dp = g.getDataSource();
  const names = fieldNames(g, dp);
  const pick = {};
  for (const [k, f] of Object.entries(CFG.fields || {})) {
    if (typeof f !== 'string') continue;
    const real = names.get(f.toLowerCase());
    if (real) pick[k] = real;
  }
  const miss = NEED.filter((k) => !pick[k]);
  if (miss.length) { bad(`신용카드 목록 표가 아닙니다(없는 칸: ${miss.join(' · ')}) — 아래 분개 표가 아니라 위쪽 목록 표의 줄을 한 번 누른 뒤 다시`); return; }

  const n = g.getItemCount ? g.getItemCount() : dp.getRowCount();
  const stateOf = (dr) => { try { return dp.getRowState ? String(dp.getRowState(dr) || 'none') : 'none'; } catch (e) { return 'none'; } };
  // 저장되지 않은 변경이 있는 줄(updated · created · deleted)은 위하고 서버 값이 아니다 — 있으면 파일을 만들지 않는다(2026-12-19 실화면: 화면만 바뀐 줄)
  let unsaved = 0, dataN = 0;
  try { for (let r = 0; r < dp.getRowCount(); r++) { const st = stateOf(r); if (st !== 'none') unsaved++; if (!/deleted/i.test(st)) dataN++; } } catch (e) {}
  if (unsaved) { bad(`위하고 화면에 저장되지 않은 변경이 ${unsaved}줄 있습니다 — 위하고에서 F5 로 새로 고친 뒤 다시 붙여 넣으세요(읽은 값이 서버와 다를 수 있음)`); return; }
  const rows = [];
  const seen = new Set();
  for (let i = 0; i < n; i++) {
    let dr = i;
    if (g.getDataRow) { try { dr = g.getDataRow(i); } catch (e) { dr = -1; } }
    if (!(dr >= 0) || seen.has(dr)) continue;                            // 묶음 · 합계 줄
    seen.add(dr);
    const r = {};
    for (const [k, f] of Object.entries(pick)) {
      let v = null;
      try { v = dp.getValue(dr, f); } catch (e) {}
      r[k] = v == null ? null : (typeof v === 'number' ? v : String(v));
    }
    rows.push(r);
  }
  // 필터 · 접힘으로 일부 줄만 보이면(보이는 줄 < 자료 줄) 대조표가 빠진 줄을 '위하고에 없음'으로 본다 — 멈춘다
  if (dataN && rows.length < dataN) { bad(`표에 보이는 줄(${rows.length})이 자료 줄(${dataN})보다 적습니다 — 위하고 표의 필터 · 접힌 묶음을 풀고 다시 붙여 넣으세요`); return; }
  const ym = String(CFG.period || '').replace('-', '');
  const inMonth = ym ? rows.filter((r) => String(r.date || '').replace(/\D/g, '').startsWith(ym)).length : rows.length;
  const out = {kind: 'kafa-wehago-grid', version: 1, run: CFG.run || '', period: CFG.period || '', purpose: CFG.purpose || 'compare', read_at: new Date().toISOString(),
               origin: location.origin, company_bizno: companyBizno(w.document) || companyBizno(document), count: rows.length, data_count: dataN, unsaved,
               fields: Object.keys(pick), rows};
  const name = `kafa_위하고표_${(CFG.run || 'read').replace(/[^\w-]/g, '')}.json`;
  const text = JSON.stringify(out);
  if (typeof window.__kafaSave === 'function') window.__kafaSave(name, text);    // 시험용
  else {
    const url = URL.createObjectURL(new Blob([text], {type: 'application/json'}));
    const a = document.createElement('a');
    a.href = url; a.download = name; document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 10000);
  }
  say(`위하고 표 ${rows.length}줄${CFG.period ? `(그중 ${CFG.period} ${inMonth}줄)` : ''}을 읽어 '${name}' 파일로 받았습니다 — 위하고 자료는 바꾸지 않았습니다.`);
  const WHERE = {intake: "kafa 자료 넣기에서 그 수임처 줄에 엑셀과 함께 끌어다 놓으세요(결제 카드 Code).",
                 pg: "kafa 대행사 조회의 '위하고 표 넣기(결제 카드)'로 넣으세요.",
                 compare: "kafa 대조표 화면의 '고친 뒤 위하고 파일 넣기'로 넣으세요(위하고에서 고친 뒤 읽은 것일 때)."};
  if (CFG.auto) say(`kafa 가 켜져 있으면 몇 초 안에 그 파일(내려받기 폴더)을 저절로 가져가고 화면에 알림이 뜹니다(가져간 뒤 내려받기 폴더에서 지웁니다). 안 가져가면 ${WHERE[CFG.purpose] || WHERE.compare}`);
  else say(`그 파일(내려받기 폴더)은 ${WHERE[CFG.purpose] || WHERE.compare} 다 넣으면 지워도 됩니다(거래처 이름이 들어 있습니다).`);
  if (ym && !inMonth) bad(`이 표에는 ${CFG.period} 거래가 없습니다 — 위하고에서 그 달이 든 기수 · 기간으로 조회한 뒤 다시`);
})();
