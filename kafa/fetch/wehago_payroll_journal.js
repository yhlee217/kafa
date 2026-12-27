// kafa — 위하고 일반전표 급여 전표 읽기(읽기만, 급여 2단계). kafa › 급여 맞추기 › '위하고 일반전표 읽기(복사해 붙여넣기)'가 복사해 준다.
// 쓰는 법: 위하고 › 그 수임처 › 회계 › 전표입력 › 일반전표입력 — 그 달을 조회하고 표의 줄을 한 번 누른 뒤 F12 › 콘솔에 붙여 넣고 Enter.
// 하는 일: 급여로 보이는 전표(일 · 번호 묶음)의 줄을 모양(구분 · 계정 · 가린 적요)마다 더해 **합계만** 클립보드에 담는다 → kafa 칸에 붙여 넣기.
// 사원 이름 · 거래처는 담지 않는다 — 금액은 계정(예수금은 적요)마다 합계만, 적요는 정해진 낱말로만 된 덩어리 밖을 ○ · 숫자는 #. 위하고 자료는 바꾸지 않는다.
(() => {
  const CFG = __KAFA_CFG__;                       // kafa 가 넣는다(config/payroll.yaml journal)
  const say = (...a) => console.log('%c[kafa]', 'color:#0e6a62;font-weight:bold', ...a);
  const bad = (...a) => console.warn('%c[kafa]', 'color:#c00', ...a);
  function findGrid() {
    const wins = [];
    const walk = (w) => { wins.push(w); try { for (let i = 0; i < w.frames.length; i++) { try { void w.frames[i].document; walk(w.frames[i]); } catch (e) {} } } catch (e) {} };
    walk(window);
    for (const w of wins) for (const k of ['Grids', 'RealGridJS', 'RealGrid']) {
      try { const g = w[k] && w[k].getActiveGrid && w[k].getActiveGrid(); if (g) return g; } catch (e) {}
    }
    return null;
  }
  const g = findGrid();
  if (!g) { bad('표를 찾지 못했습니다 — 일반전표 표의 줄을 한 번 누른 뒤 다시 붙여 넣어 주세요.'); return; }
  const dp = g.getDataSource();
  const G = CFG.grid;
  const val = (r, f) => { try { const v = dp.getValue(r, f); return v === null || v === undefined ? '' : v; } catch (e) { return ''; } };
  const n = dp.getRowCount();
  const have = new Set(); try { (dp.getFields() || []).forEach((f) => have.add(String((f && (f.fieldName || f.orgFieldName)) || f).toLowerCase())); } catch (e) {}
  const miss = Object.entries(G).filter(([, f]) => have.size && !have.has(String(f).toLowerCase())).map(([k, f]) => `${k}=${f}`);
  if (miss.length) { bad('일반전표 표의 칸을 찾지 못했습니다(' + miss.join(', ') + ') — 일반전표입력 화면의 표를 누른 뒤 붙여 넣었는지 확인해 주세요.'); return; }
  // 적요 가리기 — 글자 덩어리(어느 글자든)가 정해진 낱말로만 이루어졌을 때만 남기고, 아니면 덩어리째 ○. 숫자는 #
  // (이름이 낱말로 시작해도 — '고용석' · '연금희' — 덩어리째 가린다. 한자 · 영문 · 전각 글자도 마찬가지 — 2026-12-19 반박 검토)
  const words = CFG.memo_words.slice().sort((a, b) => b.length - a.length);
  const whole = (run) => { const ok = new Array(run.length + 1).fill(false); ok[0] = true;
    for (let i = 0; i < run.length; i++) if (ok[i]) for (const w of words) if (run.startsWith(w, i)) ok[i + w.length] = true;
    return ok[run.length]; };
  const anchor = (run) => CFG.memo_anchor_words.some((w) => run.includes(w));   // 낱말로만 된 이름('고용' · '주민세')은 남기지 않게
  const mask = (s) => String(s).replace(/\p{N}+/gu, '#').replace(/\p{L}+/gu, (run) => whole(run) && anchor(run) ? run : '○').replace(/\s+/g, ' ').trim();
  const num = (r, f) => { const s = String(val(r, f)).replace(/,/g, '').trim(); const x = Number(s); return s && !isNaN(x) ? x : 0; };
  const sideOf = (r) => { const v = String(val(r, G.side)).trim();
    if (CFG.side_values.debit.includes(v)) return 'debit'; if (CFG.side_values.credit.includes(v)) return 'credit';
    return num(r, G.debit) ? 'debit' : num(r, G.credit) ? 'credit' : ''; };
  const V = CFG.voucher;
  const has = (t, ws) => (ws || []).some((w) => w && String(t).includes(w));
  const isPay = (rs) => rs.some((r) => sideOf(r) === 'debit' && has(val(r, G.name), V.debit_account) && !has(val(r, G.name), V.debit_not))
    && rs.some((r) => sideOf(r) === 'credit' && has(val(r, G.name), V.credit_account));
  const groups = new Map();
  for (let r = 0; r < n; r++) {
    if (!String(val(r, G.name)).trim() && !num(r, G.debit) && !num(r, G.credit)) continue;     // 빈 줄(새 줄 자리)
    const k = `${val(r, G.year)}-${String(val(r, G.month)).padStart(2, '0')}-${String(val(r, G.day)).padStart(2, '0')}|${val(r, G.number)}`;
    if (!groups.has(k)) groups.set(k, []);
    groups.get(k).push(r);
  }
  const vouchers = [...groups.entries()].filter(([, rs]) => isPay(rs));
  const payDebit = (rs) => rs.some((r) => sideOf(r) === 'debit' && has(val(r, G.name), V.debit_account) && !has(val(r, G.name), V.debit_not));
  const skipped = [...groups.values()].filter((rs) => payDebit(rs) && !isPay(rs)).length;   // 급여 계정 차변은 있는데 예수금 · 미지급 대변이 없는 전표(넣지 않음 — 알린다)
  if (!vouchers.length) { bad('급여로 보이는 전표를 찾지 못했습니다 — 급여 전표가 있는 달을 조회했는지 확인해 주세요.'); return; }
  const shapes = new Map(); let unbalanced = 0; const yms = new Set(); const days = new Set(); let rows = 0;
  for (const [k, rs] of vouchers) {
    yms.add(k.slice(0, 7)); days.add(k.slice(8, 10));
    let d = 0, c = 0;
    for (const r of rs) {
      rows++;
      const side = sideOf(r); const amt = side === 'debit' ? num(r, G.debit) : side === 'credit' ? num(r, G.credit) : 0;
      if (side === 'debit') d += amt; else if (side === 'credit') c += amt;
      const memo = has(val(r, G.name), CFG.memo_accounts) ? mask(val(r, G.memo)) : '';   // 적요는 예수금 줄만 — 나머지는 계정마다 합친다
      const key = [side, String(val(r, G.code)).trim(), String(val(r, G.name)).trim(), memo].join('|');
      const s = shapes.get(key) || { side, code: String(val(r, G.code)).trim(), name: String(val(r, G.name)).trim(), memo, sum: 0, n: 0 };
      s.sum += amt; s.n += 1; shapes.set(key, s);
    }
    if (Math.abs(d - c) >= 0.5) unbalanced++;
  }
  const out = { kafa: 'payroll-journal', v: 1, months: [...yms].sort(), days: [...days].sort(), vouchers: vouchers.length, rows, unbalanced, skipped,
    lines: [...shapes.values()].sort((a, b) => (a.side + a.name).localeCompare(b.side + b.name)) };
  const text = JSON.stringify(out);
  let copied = false;
  try { if (typeof copy === 'function') { copy(text); copied = true; } } catch (e) {}
  say(`급여 전표 ${out.vouchers}개 · ${rows}줄(${out.months.join(', ')} · ${out.days.join(', ')}일)${unbalanced ? ` — 차변 ≠ 대변인 전표 ${unbalanced}개` : ''}`);
  console.table(out.lines.map((l) => ({ 쪽: l.side === 'debit' ? '차변' : l.side === 'credit' ? '대변' : '?', 계정: `${l.code} ${l.name}`, 적요_가림: l.memo, 줄: l.n })));
  if (copied) say('클립보드에 담았습니다 — kafa 급여 맞추기의 "일반전표 결과 붙여 넣기" 칸에 붙여 넣으세요(Ctrl+V).');
  else { say('클립보드에 담지 못했습니다 — 아래 한 줄을 통째로 복사해 kafa 칸에 붙여 넣으세요.'); console.log(text); }
})();
