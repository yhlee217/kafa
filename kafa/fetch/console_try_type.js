// kafa — 위하고 반영 0단계 시험(콘솔용). 평소 쓰는 Edge 의 위하고 신용카드 화면에서 F12 › 콘솔에 통째로 붙여 넣고 Enter.
// 자동화 창 없이(사람이 로그인한 보통 창) 첫째 줄 '유형' 칸을 읽고 · 바꿔 보고 · 되돌린다(2026-12-17 사용자).
//   kafaRead()          지금 값 · 고를 수 있는 값 · 고칠 수 있는 칸인지
//   kafaTry()           다른 유형으로 바꿔 본다(편집 칸 열고 편집 값 넣기 + 확정) — 안 바뀌면 kafaTry('grid')(표 화면 기능) · kafaTry('api')(값 바로 넣기)
//   kafaUndo()          마지막 시험을 되돌린다(같은 거래 · 값이 그대로일 때만)
// 위하고는 저장 단추 없이 칸을 고치면 바로 저장하는 것으로 보인다. kafaTry('api') 는 화면 값만 바꿨다(새로 고치면 원복 — 2026-12-17 실화면).
//   kafaWatch()         위하고가 서버로 보내는 요청(종류 · 경로만)을 콘솔에 찍는다 — 사람이 손으로 고칠 때와 스크립트로 바꿀 때를 비교(저장되는 길 찾기)
//   kafaTry('event')    값을 넣고, 표에 걸린 '칸 고친 뒤 처리'를 사람이 고친 것처럼 불러 준다(위하고 저장이 거기 걸려 있으면 저장된다)
// 찍는 것은 유형 낱말(카과 · 일반 …) · 칸 이름 · 줄 상태뿐이다(거래처 · 금액 · 번호는 찍지 않는다 — 결과를 그대로 붙여 보내도 된다).
// 0단계 추가 확인(2026-12-18 — 설계 docs/proposals/위하고_반영_2단계_설계.md 8절, 값은 찍지 않고 이름 · 모양만):
//   kafaCSP()           B1 · B2 · B4 — 보안 머리글(CSP 지시어 이름 · COOP) · 출처 · 표가 맨 위 프레임인지
//   kafaHeads()         B7 · B13 · B14 — 칸마다 머리글 · fieldName · 고칠 수 있음 · 편집기 · 값 모양(첫 줄 3개), 줄 수 · 묶음 줄 · 표 기능 이름
//   kafaMark() → (조회 · F5 · 다시 붙여 넣기) → kafaSame()   B7 — 다시 불러와도 안 바뀌는 칸(줄마다 고정 번호 후보 — 지문만 이 창에)
//   kafaTry('event', {hooks: ['onCellEdited']})   B9 — 부를 처리를 골라서(onCellEdited · onEditRowChanged)
//   kafaWatch()         B10 · B15 — 요청 종류 · 경로 + 응답 코드 · 마지막 kafaTry 뒤 걸린 시간
//   kafaAfter()         B11 — 마지막 kafaTry 뒤(저장 응답 뒤) 위하고가 그 줄에서 더 바꾼 칸 이름
//   kafaTry('event', {col: '차변계정', to: '830'})   B12 — 다른 칸 시험(넣을 값을 꼭 줌, 4자리 이하 번호만 찍음) → kafaUndo()
//   kafaSpots()         B8 — 사업자번호 모양 글자가 있는 화면 자리(태그 · 클래스만)
(() => {
  const COL = '유형';                                                   // 화면의 유형 칸 머리글(다르면 여기를 바꾼다)
  const CODE = {'일반': '3', '카과': '57', '카면': '58', '카영': '59', '화물': '63'};   // config/rules.yaml vat_type_codes 와 같게
  const SWAP = {'카과': '일반', '일반': '카과', '카면': '카과', '카영': '카과', '화물': '카과'};
  const ROW = 1;                                                        // 몇 번째 줄(1부터)
  const say = (...a) => console.log('%c[kafa]', 'color:#0a7', ...a);
  const BY_CODE = Object.fromEntries(Object.entries(CODE).map(([w, c]) => [c, w]));
  const word = (s) => {
    s = String(s == null ? '' : s).trim();
    if (CODE[s]) return s;
    const core = s.replace(/^\d+\s*[.\-:)]?\s*/, '');
    if (CODE[core]) return core;
    return BY_CODE[s] || '';
  };
  const norm = (t) => String(t == null ? '' : t).replace(/\s+/g, '').toLowerCase();
  const fp = (v) => { let h = 5381; const s = String(v == null ? '' : v); for (let k = 0; k < s.length; k++) h = ((h << 5) + h + s.charCodeAt(k)) | 0; return h >>> 0; };
  // 값의 모양만(값은 안 찍음) — 종류 · 길이 · 숫자만 · 날짜 모양 · 음수 · 사업자번호 모양 · 한글
  const shape = (v) => {
    if (v == null) return '빈';
    const s = String(v), t = typeof v === 'number' ? '수' : '글';
    if (s === '') return t + ':0';
    const tag = [];
    if (/^\d{4}-\d{2}-\d{2}/.test(s)) tag.push('YYYY-MM-DD');
    else if (/^\d{4}\.\d{2}\.\d{2}/.test(s)) tag.push('YYYY.MM.DD');
    else if (/^\d{8}$/.test(s)) tag.push('8자리');
    else if (/^\d{2}-\d{2}$/.test(s)) tag.push('MM-DD');
    else if (/^\d{3}-\d{2}-\d{5}$/.test(s)) tag.push('사업자번호 모양');
    else if (/^-?[\d,]+(\.\d+)?$/.test(s)) tag.push(s.startsWith('-') ? '음수' : '숫자');
    if (/[가-힣]/.test(s)) tag.push('한글');
    return `${t}:${s.length}` + (tag.length ? ':' + tag.join(':') : '');
  };
  // 찍어도 되는 값 — 4자리 이하 번호(계정 · 유형 코드)만, 나머지는 모양
  const safe = (v) => { const s = String(v == null ? '' : v); return /^\d{1,4}$/.test(s) ? s : `(${shape(v)})`; };
  const label = (c) => { const h = c && c.header; return h && typeof h === 'object' ? (h.text || '') : (h || ''); };
  const colsOf = (g) => { const flat = []; const walkc = (cs) => { for (const c of cs || []) { if (c && c.columns) walkc(c.columns); else if (c) flat.push(c); } };
    walkc(g.getColumns()); return flat; };

  // 지금 쓰는 표(그림 표 — 줄을 한 번 누른 표). 이 창과 같은 출처의 프레임까지 본다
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

  function locate(colName) {
    const COLN = colName || COL;
    const hit = findGrid();
    if (!hit) return {error: '그림 표를 찾지 못했습니다 — 표의 줄을 한 번 누른 뒤 다시. 그래도 안 되면 콘솔 위의 "top" 고르기에서 위하고 화면 프레임을 고르고 다시 붙여 넣으세요'};
    const {g, w} = hit;
    let flat = [];
    try { flat = colsOf(g); } catch (e) { return {error: '표의 칸을 읽지 못했습니다'}; }
    const heads = flat.filter((x) => x.visible !== false).map((x) => label(x) || x.fieldName || x.name).filter(Boolean);
    const seen = flat.filter((x) => [label(x), x.fieldName, x.name].some((v) => norm(v) === norm(COLN)) && x.visible !== false);
    if (seen.length > 1) return {error: `'${COLN}' 이름의 칸이 둘 이상이라 고르지 않았습니다`, heads};
    const c = seen[0];
    if (!c) return {error: `'${COLN}' 칸이 없습니다 — ` + (colName ? '칸 이름(머리글 또는 fieldName)을 확인하세요' : '맨 위 COL 을 이 표의 칸 이름으로 바꾸세요'), heads};
    const dp = g.getDataSource();
    const items = g.getItemCount ? g.getItemCount() : dp.getRowCount();
    const i = ROW - 1;
    if (!(i >= 0 && i < items)) return {error: `${ROW}번째 줄이 없습니다(줄 수 ${items})`};
    let dr = i;
    if (g.getDataRow) { try { dr = g.getDataRow(i); } catch (e) { dr = -1; } }
    if (!(dr >= 0)) return {error: `${ROW}번째 줄은 거래 줄이 아닙니다(묶음 · 합계 줄)`};
    const field = c.fieldName || c.name;
    const ed = c.editor && typeof c.editor === 'object' ? c.editor : {};   // 위하고는 편집기를 글자(예: 'line')로 둔다(2026-12-17 실화면)
    const edName = typeof c.editor === 'string' ? c.editor : String(ed.type || ed.editorType || '');
    const arr = (x) => Array.isArray(x) ? x.map((v) => String(v == null ? '' : v)) : [];
    const values = arr(c.values).length ? arr(c.values) : arr(ed.values);
    const labels = arr(c.labels).length ? arr(c.labels) : arr(ed.labels);
    const opts = labels.length ? labels : values;
    let eo = {};
    try { eo = (g.getEditOptions ? g.getEditOptions() : g.editOptions) || {}; } catch (e) {}
    const editable = !(eo.editable === false || eo.readOnly === true || c.editable === false || c.readOnly === true || ed.readOnly === true);
    const raw = () => { const v = dp.getValue(dr, field); return v == null ? '' : String(v); };
    // 유형 칸인지 — 고를 수 있는 값 목록이 있으면 그것이 모두 유형 낱말일 때. 목록이 없는 칸(번호를 치거나 코드도움 창으로 고르는 칸)은
    // 칸 이름이 COL 이고 지금 값이 유형 낱말(또는 그 번호)일 때(2026-12-17 실화면: 위하고 신용카드 유형 칸은 목록이 없었다)
    const isType = norm(COLN) === norm(COL);
    const typeCol = isType && (opts.length > 0 ? opts.every((o) => !String(o).trim() || word(o)) : !!word(raw()));
    const isNull = () => dp.getValue(dr, field) == null;
    const shown = (r) => { const k = values.indexOf(r); return k >= 0 && labels[k] ? labels[k] : r; };
    // 그 줄의 다른 칸 지문(값 대신) — 되돌릴 때 같은 줄인지 · 바꾼 뒤 어떤 칸이 함께 바뀌었는지(칸 이름만)
    const prints = () => { const o = {}; let fs = [];
      try { fs = (dp.getFields ? dp.getFields() : []).map((f) => f.fieldName || f.orgFieldName || f); } catch (e) {}
      if (!fs.length) fs = flat.map((x) => x.fieldName).filter(Boolean);
      for (const f of fs) if (f !== field) { try { o[f] = fp(dp.getValue(dr, f)); } catch (e) {} }
      return o; };
    const print = () => JSON.stringify(prints());
    const state = () => { try { return dp.getRowState ? String(dp.getRowState(dr)) : '?'; } catch (e) { return '?'; } };
    // 칸 설정의 이름표만(값은 빼고) — 0단계에서 이 칸이 어떤 편집기 · 코드도움인지 알아보려고
    const keys = (o) => { try { return Object.keys(o || {}).filter((k) => typeof o[k] !== 'function').slice(0, 30); } catch (e) { return []; } };
    const headOf = Object.fromEntries(flat.map((x) => [x.fieldName, label(x) || x.fieldName]));   // 칸 이름(화면 머리글)
    // 표에 걸린 위하고의 처리(이름만) — 사람이 칸을 고칠 때 저장이 어디서 도는지 알아보려고
    const HOOKS_G = ['onCellEdited', 'onEditRowChanged', 'onEditCommit', 'onEditChange', 'onCurrentChanged', 'onCurrentRowChanged',
                     'onValidateColumn', 'onValidateRow', 'onCellButtonClicked', 'onEditCanceled', 'onRowUpdated'];
    const HOOKS_D = ['onRowUpdated', 'onValueChanged', 'onRowStateChanged', 'onRowsUpdated'];
    const hooks = HOOKS_G.filter((k) => typeof g[k] === 'function').map((k) => 'grid.' + k)
      .concat(HOOKS_D.filter((k) => typeof dp[k] === 'function').map((k) => 'data.' + k));
    return {g, w, c, dp, i, dr, field, values, labels, opts, editable, typeCol, isType, colArg: colName || '', raw, isNull, shown, print, prints, headOf, hooks, state, col: label(c) || field,
            editor: edName || (c.lookupDisplay ? 'lookup' : ''), colKeys: keys(c), edKeys: keys(ed).concat(keys(c.editorOptions).map((k) => 'editorOptions.' + k)),
            button: String(c.button || ''), noList: opts.length === 0};
  }

  const show = (x, r) => (word(x.shown(r)) || (r === '' ? '(빈칸)' : '(유형 낱말 아님)'));

  window.kafaRead = () => {
    const x = locate();
    if (x.error) { say('✗', x.error, x.heads ? '— 이 표의 칸: ' + x.heads.join(' · ') : ''); return; }
    say(`${ROW}번째 줄 '${x.col}' · 지금 ${show(x, x.raw())} · 고칠 수 있는 칸: ${x.editable ? '예' : '아니오'}` + (x.editor ? ` · 편집기 ${x.editor}` : '')
        + ` · 줄 상태 ${x.state()}`);
    const r = x.raw();
    say('저장 값 모양: ' + (r === '' ? '빈칸' : /^\d+$/.test(r) ? `번호(${word(r) ? r : '#'})` : word(r) ? `글자(${r})` : '그 밖'));
    say('고를 수 있는 값: ' + (x.noList ? '(목록 없음 — 번호를 치거나 코드도움으로 고르는 칸으로 보임)'
        : x.typeCol ? x.opts.map((o) => word(o) || '(?)').join(' · ') : '(유형 칸으로 보이지 않음)'));
    say('표에 걸린 처리: ' + (x.hooks.length ? x.hooks.join(' · ') : '(없음 — 다른 방식으로 걸려 있을 수 있음)'));
    say('칸 설정: ' + x.colKeys.join(',') + (x.edKeys.length ? ' | 편집기 설정: ' + x.edKeys.join(',') : '') + (x.button ? ' | 단추: ' + x.button : ''));
  };

  // 편집 칸에 값 넣고 확정(사람이 고르는 길에 가장 가깝게 — 위하고의 연동 처리가 돌 수 있다) · 'api' 면 표 기능으로 값 바로 넣기
  function put(x, text, how, toNull) {
    if (how === 'api') { x.dp.setValue(x.dr, x.field, toNull ? null : text); return 'api'; }
    if (how === 'event') {                                              // 값을 넣고, 사람이 고친 것처럼 '칸 고친 뒤 처리'를 불러 준다
      const old = x.raw();
      x.dp.setValue(x.dr, x.field, toNull ? null : text);
      const called = [];
      const ARGS = {onEditRowChanged: [x.g, x.i, x.dr, x.field, old, toNull ? null : text], onCellEdited: [x.g, x.i, x.dr, x.field]};
      const call = (o, k, args) => { if (typeof o[k] === 'function') { o[k](...args); called.push(k); } };
      window.__kafaT0 = (window.performance || Date).now();             // kafaWatch 가 응답까지 걸린 시간을 잰다(B15)
      for (const k of x.hooksSel || ['onEditRowChanged', 'onCellEdited']) call(x.g, k, ARGS[k]);
      x.lastCalled = called;
      return 'event';
    }
    if (how === 'grid') {                                               // 표 화면 기능으로 값 넣기(위하고 연동이 돌 수 있다)
      if (!x.g.setValue) throw new Error('표에 setValue 기능이 없습니다');
      x.g.setValue(x.i, x.field, toNull ? null : text);
      return 'grid';
    }
    x.g.setCurrent({itemIndex: x.i, column: x.c.name || x.field, fieldName: x.field});
    try { x.g.setFocus && x.g.setFocus(); } catch (e) {}
    x.g.showEditor();
    const doc = x.w.document;
    let a = doc.activeElement;
    while (a && a.shadowRoot && a.shadowRoot.activeElement) a = a.shadowRoot.activeElement;
    if (!a || !/_line$/.test(a.id || '') || !('value' in a)) {
      try { x.g.cancel && x.g.cancel(); } catch (e) {}
      throw new Error('편집 칸이 열리지 않았습니다 — kafaTry(\'api\') 로 시험하세요');
    }
    if (x.g.setEditValue) {                                             // 표가 편집 중인 값으로 받는 길(RealGrid 기능) — 있으면 이것
      x.g.setEditValue(text);
    } else {
      const setter = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(a), 'value');
      setter && setter.set ? setter.set.call(a, text) : (a.value = text);
      a.dispatchEvent(new Event('input', {bubbles: true}));
      a.dispatchEvent(new Event('change', {bubbles: true}));
    }
    x.g.commit();                                                       // 강제 확정(true)은 쓰지 않는다 — 위하고 검사를 건너뛰지 않게
    return x.g.setEditValue ? 'edit-value' : 'edit';
  }

  const HOOK_OK = ['onEditRowChanged', 'onCellEdited'];                  // kafaTry 가 부를 수 있는 처리(인자 모양을 아는 것만)

  window.kafaTry = (how, opts) => {
    if (how && typeof how === 'object') { opts = how; how = opts.how; }
    opts = opts || {};
    if (opts.hooks != null) {
      const bad = (Array.isArray(opts.hooks) ? opts.hooks : [opts.hooks]).filter((k) => !HOOK_OK.includes(k));
      if (!Array.isArray(opts.hooks) || !opts.hooks.length || bad.length) { say(`✗ hooks 는 ${HOOK_OK.join(' · ')} 중에서 골라 배열로 — 예: {hooks: ['onCellEdited']}`); return; }
      if (how !== 'event') { say("✗ hooks 는 kafaTry('event', {hooks: [...]}) 에서만 씁니다"); return; }
    }
    const other = !!opts.col && norm(opts.col) !== norm(COL);              // 유형 말고 다른 칸 시험(B12 — 차변계정 등)
    const x = locate(opts.col);
    if (x.error) { say('✗', x.error, x.heads ? '— 이 표의 칸: ' + x.heads.join(' · ') : ''); return; }
    if (!other && !x.typeCol) { say(`✗ '${x.col}' 칸은 유형 칸으로 보이지 않아 바꾸지 않았습니다`); return; }
    if (!x.editable) { say('✗ 그 칸은 고칠 수 없는 칸(읽기 전용)이라 바꾸지 않았습니다'); return; }
    const before = x.raw(), beforeNull = x.isNull(), bw = other ? safe(before) : word(x.shown(before));
    let to = '', toRaw = '', tries;
    if (other) {
      to = String(opts.to == null ? '' : opts.to).trim();
      if (!to) { say("✗ 다른 칸 시험은 넣을 값을 주세요 — 예: kafaTry('event', {col: '차변계정', to: '830'})"); return; }
      if (to === before) { say('✗ 지금 값과 같아 바꾸지 않았습니다'); return; }
      toRaw = to;
      tries = how === 'api' || how === 'grid' || how === 'event' ? [[toRaw, how]] : [[toRaw, 'edit']];
    } else {
      const optWords = x.noList ? Object.keys(CODE) : x.opts.map(word);
      to = opts.to && word(opts.to) && word(opts.to) !== bw ? word(opts.to)
        : SWAP[bw] && optWords.includes(SWAP[bw]) ? SWAP[bw] : optWords.find((o) => o && o !== bw) || '';
      if (!to || (!x.noList && !optWords.includes(to))) { say('✗ 바꿔 볼 유형을 정하지 못했습니다'); return; }
      // 넣을 저장 값 — 목록이 있으면 그 값, 없으면 지금 저장 값 모양대로(번호면 번호, 글자면 글자)
      toRaw = x.values.length ? x.values[optWords.indexOf(to)] : (/^\d+$/.test(before) ? CODE[to] : to);
      tries = how === 'api' || how === 'grid' || how === 'event' ? [[toRaw, how]] : [...new Set([CODE[to], toRaw, to])].filter(Boolean).map((t) => [t, 'edit']);
    }
    x.hooksSel = opts.hooks || null;
    const before0 = x.prints();
    let used = '', err = '';
    for (const [text, h] of tries) {
      try { used = put(x, text, h, false); } catch (e) { err = String(e.message || e); break; }
      if (x.raw() === toRaw) break;
    }
    const after = x.raw();
    const ok = after === toRaw;
    const showV = (v) => other ? safe(v) : show(x, v);
    // 되돌리기용(이 창에만) — 바꾼 *뒤* 그 줄 모습을 남긴다(위하고 연동으로 다른 칸이 같이 바뀌어도 되돌릴 수 있게 — 2026-12-17 실화면)
    if (after !== before || x.isNull() !== beforeNull) {
      window.__kafaTry = {before, beforeNull, rowPrint: x.print(), prints: x.prints(), after, field: x.field, col: x.colArg, row: ROW,
                          how: used || how || 'edit', hooks: x.hooksSel};
    }
    window.__kafaLast = {prints: x.prints(), field: x.field, col: x.colArg};   // kafaAfter — 저장 응답 뒤 위하고가 더 바꾼 칸(B11)
    say(`'${x.col}' 바꾸기 전: ${other ? bw : bw || (before === '' ? '(빈칸)' : '(유형 낱말 아님)')} → 바꿔 볼 값: ${other ? safe(to) : to}`);
    const HOW = {'event': '값 넣고 \'칸 고친 뒤 처리\' 불러 주기' + (x.lastCalled ? ` (부른 것: ${x.lastCalled.join(' · ') || '없음 — 표에 걸린 처리가 없음'})` : ''),
                 'api': '자료 기능(값 바로 넣기 — 연동 없음)', 'grid': '표 화면 기능(setValue)', 'edit-value': '편집 칸 열고 편집 값 넣기(setEditValue) + 확정',
                 'edit': '편집 칸 열고 입력 칸 값 + 확정'};
    say(`바꾼 길: ${HOW[used] || HOW[how] || '편집 칸'}` + (err ? ` — ${err}` : ''));
    say(`바꾼 뒤: ${showV(after)} ${ok ? '✓ 바뀌었습니다' : '✗ 바뀌지 않았습니다'} · 줄 상태 ${x.state()}`);
    const after0 = x.prints();
    const moved = Object.keys({...before0, ...after0}).filter((f) => before0[f] !== after0[f]).map((f) => x.headOf[f] || f);
    say('다른 칸: ' + (moved.length ? `같은 줄에서 함께 바뀐 칸 ${moved.length}개 — ${moved.join(' · ')}(위하고 연동 — 값은 화면에서 보세요)` : '그대로'));
    if (!ok && !how) say("안 바뀌었으면 kafaTry('grid') → (안 되면) kafaTry('api') 차례로 시험해 보세요.");
    if (!ok && how === 'grid') say("안 바뀌었으면 kafaTry('event') · kafaTry('api') 로 시험해 보세요.");
    if (window.__kafaReq) say(`서버로 간 요청(kafaWatch 켠 뒤 지금까지): ${window.__kafaReq.length}개 — 새로 고친 뒤에도 값이 남으면 저장된 것입니다`);
    say('저장은 누르지 마세요. 위하고 화면에서 그 줄을 보고 → 몇 초 뒤 kafaAfter()(위하고가 더 바꾼 칸) → kafaUndo() 로 되돌리거나, 새로 고침/닫기.');
  };

  window.kafaUndo = () => {
    const t = window.__kafaTry;
    const x = locate(t && t.col);
    if (!t) { say('✗ 되돌릴 시험이 없습니다(이 창에서 kafaTry 를 하지 않았거나 이미 되돌림)'); return; }
    if (x.error) { say('✗', x.error); return; }
    // 같은 줄인지 — 바꾼 뒤 모습과 칸 대부분이 같으면 같은 줄(위하고가 저장한 뒤 수정 시각 같은 칸을 바꾼다 — 2026-12-17 실화면).
    // 다른 칸이 많으면(다시 조회 · 정렬로 다른 거래) 되돌리지 않는다
    const now = x.prints(), was = t.prints || {};
    const keys = Object.keys(was);
    const diff = keys.filter((k) => now[k] !== was[k]);
    if (x.field !== t.field || !keys.length || diff.length > Math.max(2, Math.floor(keys.length * 0.1))) {
      say(`✗ 그 줄이 바꾼 뒤 모습과 많이 다릅니다(다른 칸 ${diff.length}/${keys.length} — 다시 조회 · 정렬로 다른 거래일 수 있음) — 되돌리지 않았습니다. 손으로 원래 값(${(t.col ? safe(t.before) : word(x.shown(t.before))) || '원래 값'})으로 고쳐 주세요`);
      return;
    }
    if (diff.length) say(`(바꾼 뒤 위하고가 고친 칸 ${diff.length}개 — ${diff.map((k) => x.headOf[k] || k).join(' · ')} — 같은 줄로 봅니다)`);
    if (x.raw() !== t.after) { say('✗ 그 칸 값이 시험 뒤에 또 바뀌어 되돌리지 않았습니다'); return; }
    x.hooksSel = t.hooks || null;                                       // 바꾼 길과 같은 처리를 불러 원래 값도 위하고가 저장하게
    const showV = (v) => t.col ? safe(v) : show(x, v);
    let err = '';
    try {
      if (t.how === 'api' || t.beforeNull) put(x, t.before, 'api', t.beforeNull);
      else if (t.how === 'grid' || t.how === 'event') put(x, t.before, t.how, false);
      else {
        // 편집 칸에는 원래 값의 번호 먼저, 안 되면 원래 저장 값 그대로(목록 없는 칸은 번호를 받는 경우가 많다)
        for (const text of [...new Set([t.col ? null : CODE[word(x.shown(t.before))], t.before])].filter((v) => v != null)) {
          put(x, text, 'edit', false);
          if (x.raw() === t.before) break;
        }
      }
    } catch (e) { err = String(e.message || e); }
    const ok = x.raw() === t.before && x.isNull() === t.beforeNull;
    if (ok) window.__kafaTry = null;
    say(`되돌리기: ${ok ? '✓ 원래 값으로' : '✗ 되돌리지 못했습니다' + (err ? ` — ${err}` : '') + ' — 저장하지 말고 새로 고치세요'} · 지금 ${showV(x.raw())} · 줄 상태 ${x.state()}`);
  };

  // 위하고가 서버로 보내는 요청 지켜보기 — 종류(GET/POST …) · 주소 경로만(물음표 뒤 · 내용 · 값은 안 찍음, 긴 숫자는 #)
  window.kafaWatch = (on) => {
    const wins = [];
    const walk = (w) => { wins.push(w); try { for (let i = 0; i < w.frames.length; i++) { try { void w.frames[i].document; walk(w.frames[i]); } catch (e) {} } } catch (e) {} };
    walk(window);
    if (on === false) { say('요청 지켜보기를 멈췄습니다(새로 고치면 완전히 꺼짐)'); window.__kafaWatchOff = true; return; }
    window.__kafaReq = window.__kafaReq || [];
    window.__kafaWatchOff = false;
    const pathOf = (u) => {
      let path = '';
      try { path = new URL(String(u), location.href).pathname; } catch (e) { path = String(u).split('?')[0]; }
      return path.replace(/\d{5,}/g, '#');
    };
    const note = (m, u) => {
      if (window.__kafaWatchOff) return '';
      const path = pathOf(u);
      window.__kafaReq.push([m, path]);
      say(`요청 ${String(m || 'GET').toUpperCase()} ${path}`);
      return path;
    };
    // 응답 코드 · 마지막 kafaTry 뒤 걸린 시간(B10 · B15) — 내용은 읽지 않는다
    const done = (m, path, status) => {
      if (window.__kafaWatchOff || !path) return;
      const t0 = window.__kafaT0, now = (window.performance || Date).now();
      const sec = t0 != null ? ` · kafaTry 뒤 ${((now - t0) / 1000).toFixed(2)}초` : '';
      (window.__kafaRes = window.__kafaRes || []).push([m, path, status]);
      say(`응답 ${status} ← ${String(m || 'GET').toUpperCase()} ${path}${sec}`);
    };
    for (const w of wins) {
      if (w.__kafaWatching) continue;
      w.__kafaWatching = true;
      try {
        const f = w.fetch;
        if (f) w.fetch = function (u, o) {
          const m = (o && o.method) || (u && u.method) || 'GET';
          const path = note(m, (u && u.url) || u);
          const r = f.apply(this, arguments);
          try { r.then((res) => done(m, path, res && res.status), () => done(m, path, '실패(연결)')); } catch (e) {}
          return r;
        };
      } catch (e) {}
      try {
        const op = w.XMLHttpRequest.prototype.open;
        w.XMLHttpRequest.prototype.open = function (m, u) {
          const path = note(m, u);
          try { this.addEventListener('loadend', () => done(m, path, this.status || '실패(연결)')); } catch (e) {}
          return op.apply(this, arguments);
        };
      } catch (e) {}
    }
    say(`요청 지켜보기를 켰습니다(창 ${wins.length}개). 이제 손으로 유형 칸 하나를 고쳤다가 되돌려 보세요 — 저장 요청이 찍히는지 봅니다.`);
  };

  // ── 0단계 추가 확인(설계 8절) — 값은 찍지 않는다 ──

  window.kafaCSP = async () => {                                         // B1 · B2 · B4
    const frames = [...document.querySelectorAll('iframe')].map((f) => { try { return f.contentWindow.location.origin; } catch (e) { return '다른 출처'; } });
    say(`출처 ${location.origin} · 맨 위 프레임 ${window.top === window ? '예' : '아니오'} · 표 기능(Grids) ${typeof window.Grids} · 안쪽 프레임 ${frames.length ? frames.join(' · ') : '없음'}`);
    const meta = document.querySelector('meta[http-equiv="Content-Security-Policy" i]');
    if (meta) say('화면 안 CSP(meta) 있음 — 지시어: ' + String(meta.content || '').split(';').map((x) => x.trim().split(' ')[0]).filter(Boolean).join(' · '));
    try {
      const r = await fetch(location.href.split('#')[0], {method: 'HEAD', credentials: 'same-origin'});
      const c = r.headers.get('content-security-policy') || '';
      say('CSP 지시어: ' + (c ? c.split(';').map((x) => x.trim().split(' ')[0]).filter(Boolean).join(' · ') : '(없음)')
          + ` · script-src 'unsafe-inline' ${/script-src[^;]*'unsafe-inline'/.test(c) ? '있음' : '없음'} · connect-src ${/connect-src/.test(c) ? '있음' : '없음'}`
          + ` · COOP ${r.headers.get('cross-origin-opener-policy') || '(없음)'}`);
    } catch (e) { say('머리글을 읽지 못했습니다 —', String(e.message || e)); }
    say("즐겨찾기 시험: 즐겨찾기 막대에 이름 'kafa 시험', URL javascript:void(document.title='kafa-'+document.title) 를 만들어 이 화면에서 누르고 탭 제목이 'kafa-'로 바뀌는지 보세요.");
  };

  function rows3(g, dp) {                                                // 거래 줄(묶음 · 합계 줄 빼고) 앞의 세 줄
    const out = [], n = g.getItemCount ? g.getItemCount() : dp.getRowCount();
    for (let i = 0; i < n && out.length < 3; i++) {
      let dr = i;
      if (g.getDataRow) { try { dr = g.getDataRow(i); } catch (e) { dr = -1; } }
      if (dr >= 0) out.push(dr);
    }
    return out;
  }

  window.kafaHeads = () => {                                             // B7 · B13 · B14
    const hit = findGrid();
    if (!hit) { say('✗ 그림 표를 찾지 못했습니다 — 표의 줄을 한 번 누른 뒤 다시'); return; }
    const {g} = hit, dp = g.getDataSource();
    let flat = [];
    try { flat = colsOf(g); } catch (e) { say('✗ 표의 칸을 읽지 못했습니다'); return; }
    const rs = rows3(g, dp);
    let eo = {};
    try { eo = (g.getEditOptions ? g.getEditOptions() : g.editOptions) || {}; } catch (e) {}
    const table = flat.map((c) => {
      const f = c.fieldName || c.name, ed = c.editor && typeof c.editor === 'object' ? c.editor : {};
      return {머리글: label(c) || '', field: f || '', 보임: c.visible !== false ? '예' : '아니오',
              고칠수있음: eo.editable === false || c.editable === false || c.readOnly === true || ed.readOnly === true ? '아니오' : '예',
              편집기: typeof c.editor === 'string' ? c.editor : String(ed.type || ed.editorType || ''),
              모양: rs.map((r) => { try { return shape(dp.getValue(r, f)); } catch (e) { return '?'; } }).join(' | ')};
    });
    console.table(table);
    const n = g.getItemCount ? g.getItemCount() : '?', data = dp.getRowCount ? dp.getRowCount() : '?';
    let group = 0;
    if (g.getItemCount && g.getDataRow) for (let i = 0; i < n; i++) { try { if (g.getDataRow(i) < 0) group++; } catch (e) { group++; } }
    say(`줄 수 — 화면 ${n} · 자료 ${data} · 묶음 · 합계 줄 ${group} (엑셀로 받은 그 기수의 줄 수와 맞춰 보세요 · 끝까지 내려 본 뒤 한 번 더)`);
    const fns = ['getColumns', 'getDataSource', 'getItemCount', 'getDataRow', 'getItemIndex', 'setValue', 'getCheckedRows', 'getCheckedItems', 'setCheckBar', 'checkAll']
      .map((k) => `${k} ${typeof g[k] === 'function' ? '있음' : '없음'}`);
    say('표 기능: ' + fns.join(' · '));
    say(`칸 ${flat.length}개를 표로 찍었습니다(머리글 · fieldName · 모양만 — 값은 없음). 이 표를 복사해 보내 주세요.`);
  };

  window.kafaMark = () => {                                              // B7 — 다시 불러와도 안 바뀌는 칸 찾기(1/2)
    const hit = findGrid();
    if (!hit) { say('✗ 그림 표를 찾지 못했습니다'); return; }
    const {g} = hit, dp = g.getDataSource(), rs = rows3(g, dp);
    const f = {};
    for (const c of colsOf(g)) { const k = c.fieldName || c.name; if (k) f[k] = rs.map((r) => { try { return fp(dp.getValue(r, k)); } catch (e) { return 0; } }); }
    try { localStorage.setItem('kafa_mark', JSON.stringify({n: rs.length, f})); } catch (e) { say('✗ 표시를 남기지 못했습니다'); return; }
    say(`첫 거래 줄 ${rs.length}개의 칸 지문(값 아님)을 이 창에 남겼습니다. 위하고 [조회]를 다시 누르거나 F5 로 새로 고친 뒤, 표의 줄을 누르고 스크립트를 다시 붙여 넣고 kafaSame() 을 치세요.`);
  };

  window.kafaSame = () => {                                              // B7 (2/2)
    let m = null;
    try { m = JSON.parse(localStorage.getItem('kafa_mark') || 'null'); } catch (e) {}
    if (!m) { say('✗ 먼저 kafaMark() 를 하세요'); return; }
    const hit = findGrid();
    if (!hit) { say('✗ 그림 표를 찾지 못했습니다'); return; }
    const {g} = hit, dp = g.getDataSource(), rs = rows3(g, dp);
    const same = [], moved = [];
    for (const [k, was] of Object.entries(m.f || {})) {
      const now = rs.map((r) => { try { return fp(dp.getValue(r, k)); } catch (e) { return 0; } });
      (now.length === was.length && now.every((h, i) => h === was[i]) ? same : moved).push(k);
    }
    try { localStorage.removeItem('kafa_mark'); } catch (e) {}
    say(`다시 불러온 뒤 그대로인 칸 ${same.length}개: ${same.join(' · ') || '없음'}`);
    say(`바뀐 칸 ${moved.length}개: ${moved.join(' · ') || '없음'} — 줄 순서가 바뀌었으면 거의 모든 칸이 바뀐 것으로 나옵니다`);
  };

  window.kafaAfter = () => {                                             // B11 — 마지막 kafaTry 뒤 위하고가 그 줄에서 더 바꾼 칸
    const t = window.__kafaLast;
    if (!t) { say('✗ 먼저 kafaTry(...) 를 하세요'); return; }
    const x = locate(t.col);
    if (x.error) { say('✗', x.error); return; }
    const now = x.prints(), keys = Object.keys(t.prints || {});
    const diff = keys.filter((k) => now[k] !== t.prints[k]);
    say(`kafaTry 뒤 위하고가 그 줄에서 더 바꾼 칸 ${diff.length}개: ${diff.map((k) => `${x.headOf[k] || k}(${k})`).join(' · ') || '없음'}`
        + (diff.length > Math.max(2, Math.floor(keys.length * 0.1)) ? ' — 많으면 다른 줄(조회 · 정렬)일 수 있습니다' : ''));
  };

  window.kafaSpots = () => {                                             // B8 — 사업자번호 모양 글자가 있는 화면 자리(값 없이)
    const spots = [...document.querySelectorAll('body *')].filter((e) => !e.childElementCount && /\d{3}-\d{2}-\d{5}/.test(e.textContent || ''))
      .map((e) => e.tagName.toLowerCase() + (e.id ? '#' + e.id : '') + (typeof e.className === 'string' && e.className.trim() ? '.' + e.className.trim().split(/\s+/).join('.') : ''));
    say(`사업자번호 모양이 보이는 자리 ${spots.length}곳: ${[...new Set(spots)].slice(0, 20).join(' · ') || '없음'}`);
  };

  say("준비됐습니다. 표의 줄을 한 번 누른 뒤 kafaRead() → kafaTry() → (화면 확인) → kafaUndo() 순서로 치세요.");
  say('0단계 추가 확인: kafaCSP() · kafaHeads() · kafaMark()/kafaSame() · kafaWatch() + kafaTry(\'event\', {hooks: [...]}) · kafaAfter() · kafaSpots()');
})();
