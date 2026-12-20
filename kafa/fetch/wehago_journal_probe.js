// kafa — 위하고 일반전표 급여 전표 구조 보기(읽기만, 급여 1단계 — docs/proposals/급여_일반전표_자동화_계획.md 7절)
// 쓰는 법: 위하고 › 그 수임처 › 회계 › 전표입력 › 일반전표입력 — 급여 전표가 있는 달을 조회하고 표의 줄을 한 번 누른 뒤,
//          F12 › 콘솔에 붙여 넣고 Enter(처음이면 allow pasting 을 먼저).
// 찍는 것: 칸 이름 · 급여로 보이는 전표의 줄 모양(구분 · 계정 코드와 이름 · 차변/대변 중 어느 쪽 · 적요의 정해진 낱말) · 건수 · 일(날)만.
// 찍지 않는 것: 금액 · 사원 이름 · 거래처 · 번호. 적요는 정해진 낱말(급여 · 예수 · 국민연금 …) 밖의 글자를 ○ 로, 숫자를 # 로 가린다.
// 위하고 자료는 바꾸지 않는다(저장 · 전송 단추를 누르지 않는다).
(() => {
  const say = (...a) => console.log('%c[kafa]', 'color:#0e6a62;font-weight:bold', ...a);
  const KEEP = ['급여', '상여', '임금', '잡급', '수당', '직원', '퇴직', '예수', '예수금', '갑근세', '소득세', '주민세', '지방소득세', '근로소득세',
    '국민연금', '연금', '건강보험', '의료보험', '건강', '의료', '고용보험', '고용', '장기요양', '요양', '산재', '보험', '보험료', '4대보험',
    '차인', '지급', '미지급', '미지급금', '미지급비용', '보통예금', '예금', '현금', '원천', '원천세', '연말정산', '정산', '환급', '추징', '월', '분', '귀속', '지급분', '대체'];
  const PAY = /급여|임금|잡급|상여|예수|갑근|주민세|국민연금|건강보험|의료보험|고용보험|장기요양|차인/;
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
  if (!g) { console.warn('[kafa] 표를 찾지 못했습니다 — 일반전표 표의 줄을 한 번 누른 뒤 다시 붙여 넣어 주세요.'); return; }
  const dp = g.getDataSource();
  // 칸: 머리글 글자 ↔ 자료 칸 이름
  const cols = [];
  const walkc = (cs) => { for (const c of cs || []) { if (c && c.columns) walkc(c.columns); else if (c) {
    let h = ''; try { h = (c.header && (c.header.text || c.header)) || ''; } catch (e) {}
    cols.push({ field: c.fieldName || c.name || '', head: String(typeof h === 'string' ? h : '').replace(/\s+/g, ' ').trim(), visible: c.visible !== false });
  } } };
  try { walkc(g.getColumns()); } catch (e) {}
  const seen = new Set(cols.map((c) => String(c.field).toLowerCase()));
  try { (dp.getFields() || []).forEach((f) => { const n = f && (f.fieldName || f.orgFieldName); if (n && !seen.has(n.toLowerCase())) cols.push({ field: n, head: '', visible: false }); }); } catch (e) {}
  const n = dp.getRowCount();
  const val = (r, f) => { try { const v = dp.getValue(r, f); return v === null || v === undefined ? '' : v; } catch (e) { return ''; } };
  const shape = (f) => {
    let num = 0, date = 0, txt = 0, empty = 0; const d = new Set();
    for (let r = 0; r < n; r++) { const v = val(r, f); const s = String(v).trim();
      if (!s) { empty++; continue; } d.add(s);
      if (typeof v === 'number' || /^-?[\d,]+(\.\d+)?$/.test(s)) num++; else if (/^\d{4}[-./]?\d{2}[-./]?\d{2}/.test(s)) date++; else txt++; }
    const k = num >= Math.max(date, txt) ? '숫자' : date >= txt ? '날짜' : '글자';
    return `${k}${empty ? ` · 빈칸 ${empty}` : ''} · ${d.size}종`;
  };
  say(`표 줄 ${n}개 · 칸 ${cols.length}개 — 칸 이름(머리글 ↔ 자료 칸 · 값 모양):`);
  console.table(cols.map((c) => ({ 머리글: c.head || '(숨은 칸)', 자료칸: c.field, 보임: c.visible ? '예' : '', 값모양: shape(c.field) })));
  // 역할 짐작 — 머리글 글자로(못 찾으면 비운다)
  const by = (re, not) => { const c = cols.find((x) => re.test(x.head) && !(not && not.test(x.head))); return c ? c.field : ''; };
  const F = { no: by(/번호/, /거래처|사업자|카드/), day: by(/^일$|일자/), side: by(/^구분$|차대/), code: by(/계정.*코드|^코드$|계정과목코드/), name: by(/계정과목|계정명/, /코드/),
    memo: by(/적요/, /코드/), dr: by(/차변/), cr: by(/대변/) };
  if (!F.code) F.code = by(/계정/, /명|과목$/);
  if (!F.code) { const c = cols.find((x) => /acctit|acct_?code|cd_acct/i.test(x.field) && !/^key_|^nm_/i.test(x.field)); F.code = c ? c.field : ''; }   // 위하고 일반전표: 머리글 'Code' · 칸 cd_acctit(2026-12-19 실화면)
  say('칸 역할(짐작):', Object.entries(F).map(([k, v]) => `${({ no: '전표번호', day: '일', side: '구분', code: '계정코드', name: '계정이름', memo: '적요', dr: '차변', cr: '대변' })[k]}=${v || '못 찾음'}`).join(' · '));
  // 적요 가리기 — 글자 덩어리(어느 글자든)가 정해진 낱말로만 이루어졌을 때만 남기고, 아니면 덩어리째 ○. 숫자는 #(2026-12-19 반박 검토)
  const words = KEEP.slice().sort((x, y) => y.length - x.length);
  const whole = (run) => { const ok = new Array(run.length + 1).fill(false); ok[0] = true;
    for (let i = 0; i < run.length; i++) if (ok[i]) for (const w of words) if (run.startsWith(w, i)) ok[i + w.length] = true;
    return ok[run.length]; };
  const ANCHOR = ['예수', '갑근세', '근로소득세', '지방소득세', '국민연금', '건강보험', '의료보험', '고용보험', '장기요양', '4대보험', '미지급', '연말정산'];
  const mask = (s) => String(s).replace(/\p{N}+/gu, '#').replace(/\p{L}+/gu, (run) => whole(run) && ANCHOR.some((w) => run.includes(w)) ? run : '○').replace(/\s+/g, ' ').trim();
  // 급여로 보이는 전표 — 계정 이름 · 적요에 급여 · 예수 낱말이 있는 줄의 (일, 번호) 묶음 전체
  const key = (r) => `${String(val(r, F.day)).replace(/\D/g, '').slice(-2)}|${val(r, F.no)}`;
  const groups = new Map();
  for (let r = 0; r < n; r++) { const k = key(r); if (!groups.has(k)) groups.set(k, []); groups.get(k).push(r); }
  const pay = [...groups.entries()].filter(([, rs]) => rs.some((r) => PAY.test(String(val(r, F.name))) || PAY.test(String(val(r, F.memo)))));
  if (!pay.length) { say('급여로 보이는 전표를 찾지 못했습니다 — 급여 전표가 있는 달을 조회했는지, 표의 줄을 누른 뒤 붙여 넣었는지 확인해 주세요.'); return; }
  const amt = (r, f) => { const s = String(val(r, f)).replace(/,/g, ''); const x = Number(s); return f && s && !isNaN(x) ? x : 0; };
  const lines = new Map(); const days = new Map(); let balanced = 0, off = 0; const sizes = new Map();
  for (const [k, rs] of pay) {
    days.set(k.split('|')[0], (days.get(k.split('|')[0]) || 0) + 1);
    sizes.set(rs.length, (sizes.get(rs.length) || 0) + 1);
    let d = 0, c = 0;
    for (const r of rs) {
      d += amt(r, F.dr); c += amt(r, F.cr);
      const where = amt(r, F.dr) ? '차변' : amt(r, F.cr) ? '대변' : '금액 없음';
      const lk = `${val(r, F.side)}|${val(r, F.code)}|${val(r, F.name)}|${where}|${mask(val(r, F.memo))}`;
      lines.set(lk, (lines.get(lk) || 0) + 1);
    }
    if (Math.abs(d - c) < 0.5) balanced++; else off++;
  }
  say(`급여로 보이는 전표 ${pay.length}묶음(번호 기준) · 차변 합 = 대변 합: 맞음 ${balanced} / 다름 ${off}`);
  say('묶음당 줄 수:', [...sizes.entries()].sort((a, b) => a[0] - b[0]).map(([s, c]) => `${s}줄 ${c}묶음`).join(' · '));
  say('전표 일(날):', [...days.entries()].sort().map(([d, c]) => `${d}일 ${c}묶음`).join(' · '));
  say('급여 전표의 줄 모양(같은 모양끼리 건수 — 금액 · 이름은 없음):');
  console.table([...lines.entries()].sort((a, b) => b[1] - a[1]).map(([k, c]) => { const [side, code, name, where, memo] = k.split('|');
    return { 구분: side, 계정코드: code, 계정이름: name, 금액쪽: where, 적요_가림: memo, 건수: c }; }));
  say('끝 — 위 결과(칸 이름 표 · 줄 모양 표)를 kafa 개발에 알려 주세요. 금액 · 사원 이름 · 거래처 · 번호는 나오지 않습니다.');
})();
