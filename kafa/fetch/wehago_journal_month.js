// kafa — 위하고 일반전표 그달 전표 모양 보기(읽기만, 급여 계획 8절 G0 ⓐ — docs/proposals/급여_일반전표_자동화_계획.md)
// 쓰는 법: 위하고 › 그 수임처 › 회계 › 전표입력 › 일반전표입력 — 한 달 전체(1일 ~ 말일)를 조회하고 표의 줄을 한 번 누른 뒤,
//          F12 › 콘솔에 붙여 넣고 Enter(처음이면 allow pasting 을 먼저).
// 보는 것: 급여 · 예수금 · 미지급비용 · 보험료 · 세금과공과 · 잡급 · 인적용역비 계정이 든 전표만 — 전표마다 줄 모양(차변/대변 · 계정 · 가린 적요)을 만들고,
//          같은 모양의 전표끼리 묶어 몇 개 · 며칠에 있는지 보여 준다(급여 지급 · 원천세 납부 · 4대보험 납부 · 일용 전표가 어떻게 들어가 있는지).
// 찍지 않는 것: 금액 · 사원 이름 · 거래처 · 번호. 적요는 정해진 낱말로만 된 덩어리이면서 기준 낱말(예수 · 갑근세 · 국민연금 …)이 든 것만 남기고 나머지는 ○, 숫자는 #.
// 위하고 자료는 바꾸지 않는다(저장 · 전송 단추를 누르지 않는다).
(() => {
  const F = { day: 'day', no: 'no_acct', side: 'ty_gubn', code: 'cd_acctit', name: 'nm_acctit', memo: 'nm_remark', dr: 'mn_bungae1', cr: 'mn_bungae2' };   // 2026-12-19 실화면
  const RELATED = ['급여', '임금', '잡급', '상여', '퇴직', '예수금', '미지급비용', '보험료', '세금과공과', '인적용역'];
  const KEEP = ['급여', '상여', '임금', '잡급', '수당', '직원', '퇴직', '예수', '예수금', '갑근세', '소득세', '주민세', '지방소득세', '근로소득세',
    '국민연금', '연금', '건강보험', '의료보험', '건강', '의료', '고용보험', '고용', '장기요양', '요양', '산재', '산재보험', '보험', '보험료', '4대보험',
    '차인', '지급', '미지급', '미지급금', '미지급비용', '보통예금', '예금', '현금', '원천', '원천세', '연말정산', '정산', '환급', '추징', '월', '분',
    '귀속', '지급분', '대체', '납부', '회사', '회사분', '근로자', '근로자분', '부담', '부담분', '일용', '사업소득', '세금과공과', '인적용역비'];
  const ANCHOR = ['예수', '갑근세', '근로소득세', '지방소득세', '국민연금', '건강보험', '의료보험', '고용보험', '산재보험', '장기요양', '4대보험', '미지급',
    '연말정산', '원천세', '납부', '보험료', '세금과공과', '인적용역비', '사업소득'];
  const say = (...a) => console.log('%c[kafa]', 'color:#0e6a62;font-weight:bold', ...a);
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
  const val = (r, f) => { try { const v = dp.getValue(r, f); return v === null || v === undefined ? '' : v; } catch (e) { return ''; } };
  const num = (r, f) => { const s = String(val(r, f)).replace(/,/g, '').trim(); const x = Number(s); return s && !isNaN(x) ? x : 0; };
  const words = KEEP.slice().sort((x, y) => y.length - x.length);
  const whole = (run) => { const ok = new Array(run.length + 1).fill(false); ok[0] = true;
    for (let i = 0; i < run.length; i++) if (ok[i]) for (const w of words) if (run.startsWith(w, i)) ok[i + w.length] = true;
    return ok[run.length]; };
  const mask = (s) => String(s).replace(/\p{N}+/gu, '#').replace(/\p{L}+/gu, (run) => whole(run) && ANCHOR.some((w) => run.includes(w)) ? run : '○').replace(/\s+/g, ' ').trim();
  const n = dp.getRowCount();
  const groups = new Map(); const allDays = new Set();
  for (let r = 0; r < n; r++) {
    if (!String(val(r, F.name)).trim() && !num(r, F.dr) && !num(r, F.cr)) continue;           // 빈 줄(새 줄 자리)
    const day = String(val(r, F.day)).replace(/\D/g, '').slice(-2).padStart(2, '0');
    allDays.add(day);
    const k = `${day}|${val(r, F.no)}`;
    if (!groups.has(k)) groups.set(k, []);
    groups.get(k).push(r);
  }
  const has = (t, ws) => ws.some((w) => String(t).includes(w));
  const related = [...groups.entries()].filter(([, rs]) => rs.some((r) => has(val(r, F.name), RELATED)));
  say(`표 전표 ${groups.size}개(날 ${allDays.size}일: ${[...allDays].sort().join(', ')}) · 급여 · 예수금 · 보험료 등이 든 전표 ${related.length}개 — 나머지 ${groups.size - related.length}개는 보지 않음`);
  if (allDays.size <= 1) say('※ 하루치만 보입니다 — 한 달 전체(1일 ~ 말일)로 조회한 뒤 다시 붙여 넣으면 지급 · 납부 전표까지 보입니다.');
  // 전표마다 모양: 같은 (쪽 · 계정 · 가린 적요) 줄은 한 줄로 세고, 모양이 같은 전표끼리 묶는다
  const patterns = new Map();
  for (const [k, rs] of related) {
    const shape = new Map(); let d = 0, c = 0;
    for (const r of rs) {
      const side = num(r, F.dr) ? '차변' : num(r, F.cr) ? '대변' : String(val(r, F.side)) === '3' ? '차변' : String(val(r, F.side)) === '4' ? '대변' : '?';
      d += num(r, F.dr); c += num(r, F.cr);
      const lk = [side, String(val(r, F.code)).trim(), String(val(r, F.name)).trim(), mask(val(r, F.memo))].join('|');
      shape.set(lk, (shape.get(lk) || 0) + 1);
    }
    const sig = [...shape.entries()].sort((a, b) => a[0].localeCompare(b[0])).map(([s, m]) => `${s}|${m > 1 ? '여러' : '1'}`).join('\n');
    const p = patterns.get(sig) || { lines: [...shape.entries()], days: [], count: 0, sizes: new Set(), off: 0 };
    p.count++; p.days.push(k.split('|')[0]); p.sizes.add(rs.length); if (Math.abs(d - c) >= 0.5) p.off++;
    patterns.set(sig, p);
  }
  const list = [...patterns.values()].sort((a, b) => b.count - a.count);
  list.forEach((p, i) => {
    say(`전표 모양 ${i + 1} — 전표 ${p.count}개 · 날 ${[...new Set(p.days)].sort().join(', ')}일 · 줄 수 ${[...p.sizes].sort((a, b) => a - b).join(' / ')}${p.off ? ` · 차변 ≠ 대변 ${p.off}개` : ''}`);
    console.table(p.lines.sort((a, b) => (a[0] > b[0] ? 1 : -1)).map(([lk, m]) => { const [side, code, name, memo] = lk.split('|');
      return { 쪽: side, 계정코드: code, 계정이름: name, 적요_가림: memo, 줄: m > 1 ? `${m}줄(사람마다 등)` : '1줄' }; }));
  });
  say('끝 — 위 "전표 모양" 표들을 kafa 개발에 알려 주세요. 금액 · 사원 이름 · 거래처 · 번호는 나오지 않습니다.');
})();
