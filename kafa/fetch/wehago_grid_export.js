// kafa — 위하고 표 통째로 내보내기(읽기만). 지금 누른 표(예: 회계 › 일반전표입력)의 모든 칸 · 모든 줄을 json 파일 하나로 이 PC 내려받기 폴더에.
// 쓰는 법: 위하고에서 그 화면을 조회하고 표의 줄을 한 번 누른 뒤, F12 › 콘솔에 붙여 넣고 Enter(처음이면 allow pasting 을 먼저).
// 파일 이름: kafa_표내보내기_<화면>_<날짜시각>.json — 사원 이름 · 거래처 · 금액이 그대로 들어 있다. 이 PC 에만 두고 kafa 만 읽는다
// (메일 · 메신저 · AI 대화창에 올리지 않는다). 콘솔에는 칸 이름 · 줄 수 · 파일 이름만 찍는다. 위하고 자료는 바꾸지 않는다.
(() => {
  const say = (...a) => console.log('%c[kafa]', 'color:#0e6a62;font-weight:bold', ...a);
  function findGrid() {
    const wins = [];
    const walk = (w) => { wins.push(w); try { for (let i = 0; i < w.frames.length; i++) { try { void w.frames[i].document; walk(w.frames[i]); } catch (e) {} } } catch (e) {} };
    walk(window);
    for (const w of wins) for (const k of ['Grids', 'RealGridJS', 'RealGrid']) {
      try { const g = w[k] && w[k].getActiveGrid && w[k].getActiveGrid(); if (g) return { g, w }; } catch (e) {}
    }
    return null;
  }
  const found = findGrid();
  if (!found) { console.warn('[kafa] 표를 찾지 못했습니다 — 표의 줄을 한 번 누른 뒤 다시 붙여 넣어 주세요.'); return; }
  const { g, w } = found;
  const dp = g.getDataSource();
  // 칸: 자료 칸 전부(숨은 칸 포함) + 보이는 머리글 글자
  const heads = {}; const visible = new Set(); const order = [];
  const walkc = (cs) => { for (const c of cs || []) { if (c && c.columns) walkc(c.columns); else if (c) {
    const f = c.fieldName || c.name; if (!f) continue;
    let h = ''; try { h = (c.header && (c.header.text || c.header)) || ''; } catch (e) {}
    heads[f] = String(typeof h === 'string' ? h : '').replace(/\s+/g, ' ').trim(); if (c.visible !== false) visible.add(f); order.push(f);
  } } };
  try { walkc(g.getColumns()); } catch (e) {}
  const fields = [];
  const seen = new Set();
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
  const screen = (() => { try { const t = String((w.document && w.document.title) || document.title || ''); return t.replace(/[\\/:*?"<>|\s]+/g, '_').slice(0, 40); } catch (e) { return ''; } })();
  const now = new Date(); const pad = (x) => String(x).padStart(2, '0');
  const stamp = `${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}-${pad(now.getHours())}${pad(now.getMinutes())}${pad(now.getSeconds())}`;
  const out = { kafa: 'grid-export', v: 1, read_at: now.toISOString(), title: String((w.document && w.document.title) || document.title || ''),
    url: String(location.pathname || ''), fields: fields.map((f) => ({ field: f, header: heads[f] || '', visible: visible.has(f) })), rows };
  const name = `kafa_표내보내기_${screen || '위하고'}_${stamp}.json`;
  const blob = new Blob([JSON.stringify(out)], { type: 'application/json' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob); a.download = name; document.body.appendChild(a); a.click();
  setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 2000);
  say(`표를 내보냈습니다 — 칸 ${fields.length}개 · 줄 ${n}개 → 내려받기 폴더 '${name}'`);
  say('칸 이름(머리글 ↔ 자료 칸):', fields.map((f) => `${heads[f] || '(숨은 칸)'}=${f}`).join(' · '));
  say('이 파일에는 사원 이름 · 거래처 · 금액이 그대로 들어 있습니다 — 이 PC 에만 두세요(대화창 · 메일에 올리지 않기).');
})();
