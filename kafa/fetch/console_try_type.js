// kafa — 위하고 반영 0단계 시험(콘솔용). 평소 쓰는 Edge 의 위하고 신용카드 화면에서 F12 › 콘솔에 통째로 붙여 넣고 Enter.
// 자동화 창 없이(사람이 로그인한 보통 창) 첫째 줄 '유형' 칸을 읽고 · 바꿔 보고 · 되돌린다(2026-12-17 사용자).
//   kafaRead()          지금 값 · 고를 수 있는 값 · 고칠 수 있는 칸인지
//   kafaTry()           다른 유형으로 바꿔 본다(편집 칸 열고 편집 값 넣기 + 확정) — 안 바뀌면 kafaTry('grid')(표 화면 기능) · kafaTry('api')(값 바로 넣기)
//   kafaUndo()          마지막 시험을 되돌린다(같은 거래 · 값이 그대로일 때만)
// 위하고는 저장 단추 없이 칸을 고치면 바로 저장하는 것으로 보인다. kafaTry('api') 는 화면 값만 바꿨다(새로 고치면 원복 — 2026-12-17 실화면).
//   kafaWatch()         위하고가 서버로 보내는 요청(종류 · 경로만)을 콘솔에 찍는다 — 사람이 손으로 고칠 때와 스크립트로 바꿀 때를 비교(저장되는 길 찾기)
//   kafaTry('event')    값을 넣고, 표에 걸린 '칸 고친 뒤 처리'를 사람이 고친 것처럼 불러 준다(위하고 저장이 거기 걸려 있으면 저장된다)
// 찍는 것은 유형 낱말(카과 · 일반 …) · 칸 이름 · 줄 상태뿐이다(거래처 · 금액 · 번호는 찍지 않는다 — 결과를 그대로 붙여 보내도 된다).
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

  function locate() {
    const hit = findGrid();
    if (!hit) return {error: '그림 표를 찾지 못했습니다 — 표의 줄을 한 번 누른 뒤 다시. 그래도 안 되면 콘솔 위의 "top" 고르기에서 위하고 화면 프레임을 고르고 다시 붙여 넣으세요'};
    const {g, w} = hit;
    const flat = [];
    const walkc = (cs) => { for (const c of cs || []) { if (c && c.columns) walkc(c.columns); else if (c) flat.push(c); } };
    try { walkc(g.getColumns()); } catch (e) { return {error: '표의 칸을 읽지 못했습니다'}; }
    const label = (c) => { const h = c.header; return h && typeof h === 'object' ? (h.text || '') : (h || ''); };
    const heads = flat.filter((x) => x.visible !== false).map((x) => label(x) || x.fieldName || x.name).filter(Boolean);
    const seen = flat.filter((x) => [label(x), x.fieldName, x.name].some((v) => norm(v) === norm(COL)) && x.visible !== false);
    if (seen.length > 1) return {error: `'${COL}' 이름의 칸이 둘 이상이라 고르지 않았습니다`, heads};
    const c = seen[0];
    if (!c) return {error: `'${COL}' 칸이 없습니다 — 맨 위 COL 을 이 표의 칸 이름으로 바꾸세요`, heads};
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
    const typeCol = opts.length > 0 ? opts.every((o) => !String(o).trim() || word(o)) : !!word(raw());
    const isNull = () => dp.getValue(dr, field) == null;
    const shown = (r) => { const k = values.indexOf(r); return k >= 0 && labels[k] ? labels[k] : r; };
    const fp = (v) => { let h = 5381; const s = String(v == null ? '' : v); for (let k = 0; k < s.length; k++) h = ((h << 5) + h + s.charCodeAt(k)) | 0; return h >>> 0; };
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
    return {g, w, c, dp, i, dr, field, values, labels, opts, editable, typeCol, raw, isNull, shown, print, prints, headOf, hooks, state, col: label(c) || field,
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
      const call = (o, k, args) => { if (typeof o[k] === 'function') { o[k](...args); called.push(k); } };
      call(x.g, 'onEditRowChanged', [x.g, x.i, x.dr, x.field, old, toNull ? null : text]);
      call(x.g, 'onCellEdited', [x.g, x.i, x.dr, x.field]);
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

  window.kafaTry = (how) => {
    const x = locate();
    if (x.error) { say('✗', x.error); return; }
    if (!x.typeCol) { say(`✗ '${x.col}' 칸은 유형 칸으로 보이지 않아 바꾸지 않았습니다`); return; }
    if (!x.editable) { say('✗ 그 칸은 고칠 수 없는 칸(읽기 전용)이라 바꾸지 않았습니다'); return; }
    const before = x.raw(), beforeNull = x.isNull(), bw = word(x.shown(before));
    const optWords = x.noList ? Object.keys(CODE) : x.opts.map(word);
    let to = SWAP[bw] && optWords.includes(SWAP[bw]) ? SWAP[bw] : optWords.find((o) => o && o !== bw) || '';
    if (!to) { say('✗ 바꿔 볼 유형을 정하지 못했습니다'); return; }
    // 넣을 저장 값 — 목록이 있으면 그 값, 없으면 지금 저장 값 모양대로(번호면 번호, 글자면 글자)
    const toRaw = x.values.length ? x.values[optWords.indexOf(to)] : (/^\d+$/.test(before) ? CODE[to] : to);
    const before0 = x.prints();
    const tries = how === 'api' || how === 'grid' || how === 'event' ? [[toRaw, how]] : [...new Set([CODE[to], toRaw, to])].filter(Boolean).map((t) => [t, 'edit']);
    let used = '', err = '';
    for (const [text, h] of tries) {
      try { used = put(x, text, h, false); } catch (e) { err = String(e.message || e); break; }
      if (x.raw() === toRaw) break;
    }
    const after = x.raw();
    const ok = after === toRaw;
    // 되돌리기용(이 창에만) — 바꾼 *뒤* 그 줄 모습을 남긴다(위하고 연동으로 다른 칸이 같이 바뀌어도 되돌릴 수 있게 — 2026-12-17 실화면)
    if (after !== before || x.isNull() !== beforeNull) {
      window.__kafaTry = {before, beforeNull, rowPrint: x.print(), prints: x.prints(), after, field: x.field, row: ROW, how: used || how || 'edit'};
    }
    say(`바꾸기 전: ${bw || (before === '' ? '(빈칸)' : '(유형 낱말 아님)')} → 바꿔 볼 값: ${to}`);
    const HOW = {'event': '값 넣고 \'칸 고친 뒤 처리\' 불러 주기' + (x.lastCalled ? ` (부른 것: ${x.lastCalled.join(' · ') || '없음 — 표에 걸린 처리가 없음'})` : ''),
                 'api': '자료 기능(값 바로 넣기 — 연동 없음)', 'grid': '표 화면 기능(setValue)', 'edit-value': '편집 칸 열고 편집 값 넣기(setEditValue) + 확정',
                 'edit': '편집 칸 열고 입력 칸 값 + 확정'};
    say(`바꾼 길: ${HOW[used] || HOW[how] || '편집 칸'}` + (err ? ` — ${err}` : ''));
    say(`바꾼 뒤: ${show(x, after)} ${ok ? '✓ 바뀌었습니다' : '✗ 바뀌지 않았습니다'} · 줄 상태 ${x.state()}`);
    const after0 = x.prints();
    const moved = Object.keys({...before0, ...after0}).filter((f) => before0[f] !== after0[f]).map((f) => x.headOf[f] || f);
    say('다른 칸: ' + (moved.length ? `같은 줄에서 함께 바뀐 칸 ${moved.length}개 — ${moved.join(' · ')}(위하고 연동 — 값은 화면에서 보세요)` : '그대로'));
    if (!ok && !how) say("안 바뀌었으면 kafaTry('grid') → (안 되면) kafaTry('api') 차례로 시험해 보세요.");
    if (!ok && how === 'grid') say("안 바뀌었으면 kafaTry('event') · kafaTry('api') 로 시험해 보세요.");
    if (window.__kafaReq) say(`서버로 간 요청(kafaWatch 켠 뒤 지금까지): ${window.__kafaReq.length}개 — 새로 고친 뒤에도 값이 남으면 저장된 것입니다`);
    say('저장은 누르지 마세요. 위하고 화면에서 그 줄 유형 · 공제 같은 칸을 보고 → kafaUndo() 로 되돌리거나, 저장하지 않고 새로 고침/닫기.');
  };

  window.kafaUndo = () => {
    const t = window.__kafaTry;
    const x = locate();
    if (!t) { say('✗ 되돌릴 시험이 없습니다(이 창에서 kafaTry 를 하지 않았거나 이미 되돌림)'); return; }
    if (x.error) { say('✗', x.error); return; }
    // 같은 줄인지 — 바꾼 뒤 모습과 칸 대부분이 같으면 같은 줄(위하고가 저장한 뒤 수정 시각 같은 칸을 바꾼다 — 2026-12-17 실화면).
    // 다른 칸이 많으면(다시 조회 · 정렬로 다른 거래) 되돌리지 않는다
    const now = x.prints(), was = t.prints || {};
    const keys = Object.keys(was);
    const diff = keys.filter((k) => now[k] !== was[k]);
    if (x.field !== t.field || !keys.length || diff.length > Math.max(2, Math.floor(keys.length * 0.1))) {
      say(`✗ 그 줄이 바꾼 뒤 모습과 많이 다릅니다(다른 칸 ${diff.length}/${keys.length} — 다시 조회 · 정렬로 다른 거래일 수 있음) — 되돌리지 않았습니다. 손으로 원래 값(${word(x.shown(t.before)) || '원래 값'})으로 고쳐 주세요`);
      return;
    }
    if (diff.length) say(`(바꾼 뒤 위하고가 고친 칸 ${diff.length}개 — ${diff.map((k) => x.headOf[k] || k).join(' · ')} — 같은 줄로 봅니다)`);
    if (x.raw() !== t.after) { say('✗ 그 칸 값이 시험 뒤에 또 바뀌어 되돌리지 않았습니다'); return; }
    let err = '';
    try {
      if (t.how === 'api' || t.beforeNull) put(x, t.before, 'api', t.beforeNull);
      else if (t.how === 'grid' || t.how === 'event') put(x, t.before, t.how, false);
      else {
        // 편집 칸에는 원래 값의 번호 먼저, 안 되면 원래 저장 값 그대로(목록 없는 칸은 번호를 받는 경우가 많다)
        for (const text of [...new Set([CODE[word(x.shown(t.before))], t.before])].filter((v) => v != null)) {
          put(x, text, 'edit', false);
          if (x.raw() === t.before) break;
        }
      }
    } catch (e) { err = String(e.message || e); }
    const ok = x.raw() === t.before && x.isNull() === t.beforeNull;
    if (ok) window.__kafaTry = null;
    say(`되돌리기: ${ok ? '✓ 원래 값으로' : '✗ 되돌리지 못했습니다' + (err ? ` — ${err}` : '') + ' — 저장하지 말고 새로 고치세요'} · 지금 ${show(x, x.raw())} · 줄 상태 ${x.state()}`);
  };

  // 위하고가 서버로 보내는 요청 지켜보기 — 종류(GET/POST …) · 주소 경로만(물음표 뒤 · 내용 · 값은 안 찍음, 긴 숫자는 #)
  window.kafaWatch = (on) => {
    const wins = [];
    const walk = (w) => { wins.push(w); try { for (let i = 0; i < w.frames.length; i++) { try { void w.frames[i].document; walk(w.frames[i]); } catch (e) {} } } catch (e) {} };
    walk(window);
    if (on === false) { say('요청 지켜보기를 멈췄습니다(새로 고치면 완전히 꺼짐)'); window.__kafaWatchOff = true; return; }
    window.__kafaReq = window.__kafaReq || [];
    window.__kafaWatchOff = false;
    const note = (m, u) => {
      if (window.__kafaWatchOff) return;
      let path = '';
      try { path = new URL(String(u), location.href).pathname; } catch (e) { path = String(u).split('?')[0]; }
      path = path.replace(/\d{5,}/g, '#');
      window.__kafaReq.push([m, path]);
      say(`요청 ${String(m || 'GET').toUpperCase()} ${path}`);
    };
    for (const w of wins) {
      if (w.__kafaWatching) continue;
      w.__kafaWatching = true;
      try {
        const f = w.fetch;
        if (f) w.fetch = function (u, o) { note((o && o.method) || (u && u.method) || 'GET', (u && u.url) || u); return f.apply(this, arguments); };
      } catch (e) {}
      try {
        const op = w.XMLHttpRequest.prototype.open;
        w.XMLHttpRequest.prototype.open = function (m, u) { note(m, u); return op.apply(this, arguments); };
      } catch (e) {}
    }
    say(`요청 지켜보기를 켰습니다(창 ${wins.length}개). 이제 손으로 유형 칸 하나를 고쳤다가 되돌려 보세요 — 저장 요청이 찍히는지 봅니다.`);
  };

  say("준비됐습니다. 표의 줄을 한 번 누른 뒤 kafaRead() → kafaTry() → (화면 확인) → kafaUndo() 순서로 치세요.");
})();
