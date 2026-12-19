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
//   kafaMark() → (조회 · F5 · 다시 붙여 넣기) → kafaSame()   B7 — 다시 불러와도 안 바뀌는 칸(줄마다 고정 번호 후보 — 지문만 이 탭에, 보면 지움)
//   kafaTry('event', {hooks: ['onCellEdited']})   B9 — 부를 처리를 골라서(onCellEdited · onEditRowChanged)
//   kafaWatch()         B10 · B15 — 요청 종류 · 경로 + 응답 코드 · 마지막 kafaTry 뒤 걸린 시간
//   kafaAfter()         B11 — 마지막 kafaTry 뒤(저장 응답 뒤) 위하고가 그 줄에서 더 바꾼 칸 이름
//   kafaTry('event', {col: '차변계정', to: '830'})   B12 — 차변 계정 칸만(넣을 값을 꼭 줌, 4자리 이하 번호만 찍음) → kafaUndo()
//     분개 표(아래 표)는 계정 코드 칸 머리글이 'Code' 라 field 로: kafaTry('event', {col: 'cd_acctit', row: 1, to: '<코드>'}) — 그 줄 '구분' 번호도 찍음
//   kafaSpots()         B8 — 사업자번호 모양 글자가 있는 화면 자리(태그 · 클래스만)
//   kafaUnique('sq_sbook')   줄 고정 번호 후보가 줄마다 다른지(줄 수 · 다른 값 수 · 빈칸 · 겹친 줄 수만)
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
  // 자료의 모든 칸 이름 — 표 칸 + 칸 없이 자료에만 있는 것(줄 고정 번호가 흔히 여기에)
  const fieldsOf = (g, dp, flat) => { let fs = [];
    try { fs = (dp.getFields ? dp.getFields() : []).map((f) => f.fieldName || f.orgFieldName || f).filter((f) => typeof f === 'string'); } catch (e) {}
    // 위하고는 같은 칸을 소문자(표 칸) · 대문자(자료) 두 이름으로 둔다(2026-12-19 실화면 — ty_mth2 / TY_MTH2) — 하나로(표 칸 이름 먼저)
    const out = [], seen = new Set();
    for (const f of (flat || colsOf(g)).map((x) => x.fieldName || x.name).filter(Boolean).concat(fs)) {
      const k = String(f).toLowerCase(); if (!seen.has(k)) { seen.add(k); out.push(f); }
    }
    return out; };
  const editOpts = (g) => { try { return (g.getEditOptions ? g.getEditOptions() : g.editOptions) || {}; } catch (e) { return {}; } };
  const canEdit = (eo, c, ed) => !(eo.editable === false || eo.readOnly === true || c.editable === false || c.readOnly === true || (ed && ed.readOnly === true));
  // 다른 칸 시험(B12)은 차변 계정 칸만 — 금액 · 대변 · 거래처 · 번호 칸은 시험하지 않는다(실제로 저장되므로)
  const OTHER_DENY = /합계|공급가|세액|봉사료|비과세|대변|거래처|카드|사업자|승인|금액|일자|유형/;
  const OTHER_OK = /차변|계정/;
  // 위하고 분개 표(2026-12-19 실화면): 계정 코드 칸은 머리글이 'Code'(cd_acctit) — field 이름으로 고른다. 거래처 코드(cd_trade) · 금액(mn_) 등은 막음
  // 신용카드 목록 표는 차변계정 이름 칸(nm_acctit_cha)을 고치고 코드 칸(cd_acctit_cha)은 숨김 — 대변(_dae)은 막음
  const FIELD_OK = /acctit/i, FIELD_DENY = /trade|bungae|^mn_|biz|remark|sbook|gubn|emp|dept|pjt|bjoh|_dae/i;
  // 계정 칸(acctit)은 계정 코드(6자리까지) · 계정 이름(한글 15자까지)을 그대로(개인정보 아님), 나머지는 safe
  const safeIn = (x, v) => (FIELD_OK.test(x.field) && /^(\d{1,6}|[가-힣()·\s]{1,15})$/.test(String(v == null ? '' : v)) ? String(v) : safe(v));
  const otherOk = (x) => !OTHER_DENY.test(x.col) && !FIELD_DENY.test(x.field) && (OTHER_OK.test(x.col) || FIELD_OK.test(x.field));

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

  function locate(colName, rowNo) {
    const COLN = colName || COL;
    const ROWN = rowNo == null ? ROW : rowNo;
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
    const i = ROWN - 1;
    if (!(Number.isInteger(ROWN) && i >= 0 && i < items)) return {error: `${ROWN}번째 줄이 없습니다(줄 수 ${items})`};
    let dr = i;
    if (g.getDataRow) { try { dr = g.getDataRow(i); } catch (e) { dr = -1; } }
    if (!(dr >= 0)) return {error: `${ROWN}번째 줄은 거래 줄이 아닙니다(묶음 · 합계 줄)`};
    const field = c.fieldName || c.name;
    const ed = c.editor && typeof c.editor === 'object' ? c.editor : {};   // 위하고는 편집기를 글자(예: 'line')로 둔다(2026-12-17 실화면)
    const edName = typeof c.editor === 'string' ? c.editor : String(ed.type || ed.editorType || '');
    const arr = (x) => Array.isArray(x) ? x.map((v) => String(v == null ? '' : v)) : [];
    const values = arr(c.values).length ? arr(c.values) : arr(ed.values);
    const labels = arr(c.labels).length ? arr(c.labels) : arr(ed.labels);
    const opts = labels.length ? labels : values;
    const editable = canEdit(editOpts(g), c, ed);
    const raw = () => { const v = dp.getValue(dr, field); return v == null ? '' : String(v); };
    // 유형 칸인지 — 고를 수 있는 값 목록이 있으면 그것이 모두 유형 낱말일 때. 목록이 없는 칸(번호를 치거나 코드도움 창으로 고르는 칸)은
    // 칸 이름이 COL 이고 지금 값이 유형 낱말(또는 그 번호)일 때(2026-12-17 실화면: 위하고 신용카드 유형 칸은 목록이 없었다)
    const isType = [label(c), c.fieldName, c.name].some((v) => norm(v) === norm(COL));   // 찾은 칸으로(fieldName 으로 불러도 유형 칸이면 유형 칸)
    const typeCol = isType && (opts.length > 0 ? opts.every((o) => !String(o).trim() || word(o)) : !!word(raw()));
    const isNull = () => dp.getValue(dr, field) == null;
    const shown = (r) => { const k = values.indexOf(r); return k >= 0 && labels[k] ? labels[k] : r; };
    // 그 줄의 다른 칸 지문(값 대신) — 되돌릴 때 같은 줄인지 · 바꾼 뒤 어떤 칸이 함께 바뀌었는지(칸 이름만)
    const prints = () => { const o = {};
      for (const f of fieldsOf(g, dp, flat)) if (String(f).toLowerCase() !== String(field).toLowerCase()) { try { o[f] = fp(dp.getValue(dr, f)); } catch (e) {} }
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
    const gubnCol = flat.find((x) => norm(label(x)) === norm('구분'));     // 분개 표의 '구분'(차변 · 대변 줄) — 번호만
    const gubn = () => { try { return gubnCol ? safe(dp.getValue(dr, gubnCol.fieldName || gubnCol.name)) : ''; } catch (e) { return ''; } };
    return {g, w, c, dp, i, dr, field, values, labels, opts, editable, typeCol, isType, colArg: colName || '', rowNo: ROWN, gubn, raw, isNull, shown, print, prints, headOf, hooks, state, col: label(c) || field,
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

  // 저장 요청 확인 — 바꾸거나 되돌린 뒤 3초 동안 위하고가 서버로 저장 요청(GET 아닌 것)을 보냈는지. 화면 값만 보고 '됐다'고 하지 않는다
  // (2026-12-19 실화면: kafaTry 는 PUT 이 나갔는데 kafaUndo 는 PUT 없이 화면만 돌아갔다 — 위하고는 처음 값과 같으면 저장하지 않는 것으로 보임)
  const SAVE_PREFIX = '/smarta/';                                         // 위하고 회계 화면의 저장 경로(2026-12-19 실화면 — PUT · DELETE /smarta/saac0105/…)
  const isWrite = ([m, pth, via]) => ['fetch', 'xhr'].includes(via) && /^(PUT|POST|PATCH|DELETE)$/.test(String(m || '').toUpperCase())
    && String(pth || '').startsWith(SAVE_PREFIX);
  function saveCheck(what) {
    if (!window.__kafaReq || window.__kafaWatchOff) window.kafaWatch(true, true);
    const n0 = window.__kafaReq.length;
    setTimeout(() => {
      const all = window.__kafaReq.slice(n0), sent = all.filter(isWrite);
      const other = all.filter((x) => !isWrite(x) && String(x[0] || 'GET').toUpperCase() !== 'GET');
      if (sent.length) say(`${what}: 저장 요청 ${sent.length}개 나감(${sent.map(([m, pth]) => `${String(m).toUpperCase()} ${pth}`).join(' · ')}) — F5 뒤에도 남는지 보세요`);
      else console.warn('%c[kafa]', 'color:#c00', `⚠ ${what}: 3초 동안 저장 요청이 아직 없습니다 — 위하고가 나중에(줄 · 칸을 옮길 때) 저장하거나 지울 수 있습니다. 이 뒤에 나오는 저장 · 삭제 알림을 보고, 끝나면 F5 로 그 줄(유형 · 차변계정 · 전표상태 · 아래 분개 줄)을 확인하세요.`);
      if (other.length) say(`(참고 — 저장으로 세지 않은 요청 ${other.length}개: ${[...new Set(other.map(([m]) => String(m).toUpperCase()))].join(' · ')})`);
    }, 3000);
  }

  const HOOK_OK = ['onEditRowChanged', 'onCellEdited'];                  // kafaTry 가 부를 수 있는 처리(인자 모양을 아는 것만)

  // 쓰기 시험은 위하고 연습용 · 시험용 회사에서만(2026-12-19 결정 — 실제 수임처에서 분개 줄이 지워졌다). 연습용 회사를 연 뒤 kafaPractice()
  window.kafaPractice = () => {
    window.__kafaPractice = true;
    console.warn('%c[kafa]', 'color:#c00', '연습용 회사 쓰기 시험을 켰습니다 — 지금 열린 회사가 실제 수임처가 아닌지 다시 보세요. 새로 고치면 꺼집니다.');
  };

  window.kafaTry = (how, opts) => {
    if (how && typeof how === 'object') { opts = how; how = opts.how; }
    opts = opts || {};
    if (window.__kafaPractice !== true) {
      say('✗ 쓰기 시험은 위하고 연습용 · 시험용 회사에서만 합니다(실제 수임처에서 분개 줄이 지워진 일 — 2026-12-19). 연습용 회사를 연 뒤 kafaPractice() 를 먼저 치세요.');
      return;
    }
    if (opts.hooks != null) {
      const bad = (Array.isArray(opts.hooks) ? opts.hooks : [opts.hooks]).filter((k) => !HOOK_OK.includes(k));
      if (!Array.isArray(opts.hooks) || !opts.hooks.length || bad.length) { say(`✗ hooks 는 ${HOOK_OK.join(' · ')} 중에서 골라 배열로 — 예: {hooks: ['onCellEdited']}`); return; }
      if (how !== 'event') { say("✗ hooks 는 kafaTry('event', {hooks: [...]}) 에서만 씁니다"); return; }
    }
    const x = locate(opts.col, opts.row);
    if (x.error) { say('✗', x.error, x.heads ? '— 이 표의 칸: ' + x.heads.join(' · ') : ''); return; }
    const other = !x.isType;                                              // 찾은 칸으로 정한다 — 유형 말고 다른 칸 시험(B12)
    if (other && fieldsOf(x.g, x.dp).some((f) => String(f).toLowerCase() === 'ty_gubn')) {   // 분개 표 — 차변 · 대변 줄의 같은 칸
      say('✗ 아래 분개 표에서는 시험하지 않습니다 — 대변 · 신용카드 줄의 계정까지 바뀔 수 있습니다(구분 값 확인 전)'); return; }
    if (other && !otherOk(x)) {
      say(`✗ '${x.col}' 칸은 시험하지 않습니다 — 다른 칸 시험은 차변 계정 칸만(실제로 저장되므로 금액 · 대변 · 거래처 칸은 막음)`); return; }
    if (!other && !x.typeCol) { say(`✗ '${x.col}' 칸은 유형 칸으로 보이지 않아 바꾸지 않았습니다`); return; }
    if (!x.editable) { say('✗ 그 칸은 고칠 수 없는 칸(읽기 전용)이라 바꾸지 않았습니다'); return; }
    const before = x.raw(), beforeNull = x.isNull(), bw = other ? (beforeNull ? '(빈)' : safeIn(x, before)) : word(x.shown(before));
    let to = '', toRaw = '', tries;
    if (other) {
      to = String(opts.to == null ? '' : opts.to).trim();
      if (!to) { say("✗ 다른 칸 시험은 넣을 값을 주세요 — 예: kafaTry('event', {col: '차변계정', to: '830'})"); return; }
      if (to === before) { say('✗ 지금 값과 같아 바꾸지 않았습니다'); return; }
      toRaw = to;
      tries = how === 'api' || how === 'grid' || how === 'event' ? [[toRaw, how]] : [[toRaw, 'edit']];
    } else {
      const optWords = x.noList ? Object.keys(CODE) : x.opts.map(word);
      if (opts.to != null) {                                              // 고른 유형 그대로 — 아니면 멈춤(다른 유형으로 저장하지 않게)
        to = word(opts.to);
        if (!to) { say(`✗ 모르는 유형입니다 — ${Object.keys(CODE).join(' · ')} 중에서`); return; }
        if (to === bw) { say('✗ 지금 값과 같아 바꾸지 않았습니다'); return; }
      } else {
        to = SWAP[bw] && optWords.includes(SWAP[bw]) ? SWAP[bw] : optWords.find((o) => o && o !== bw) || '';
      }
      if (!to || (!x.noList && !optWords.includes(to))) { say('✗ 바꿔 볼 유형을 정하지 못했습니다(이 칸 목록에 없음)'); return; }
      // 넣을 저장 값 — 목록이 있으면 그 값, 없으면 지금 저장 값 모양대로(번호면 번호, 글자면 글자)
      toRaw = x.values.length ? x.values[optWords.indexOf(to)] : (/^\d+$/.test(before) ? CODE[to] : to);
      tries = how === 'api' || how === 'grid' || how === 'event' ? [[toRaw, how]] : [...new Set([CODE[to], toRaw, to])].filter(Boolean).map((t) => [t, 'edit']);
    }
    x.hooksSel = opts.hooks || null;
    window.__kafaT0 = (window.performance || Date).now();               // kafaWatch 가 응답까지 걸린 시간을 잰다(B15 — 모든 길)
    saveCheck('바꾸기');
    const before0 = x.prints();
    let used = '', err = '';
    for (const [text, h] of tries) {
      try { used = put(x, text, h, false); } catch (e) { err = String(e.message || e); break; }
      if (x.raw() === toRaw) break;
    }
    const after = x.raw();
    const ok = after === toRaw;
    const showV = (v) => other ? (x.isNull() ? '(빈)' : safeIn(x, v)) : show(x, v);
    // 되돌리기용(이 창에만) — 바꾼 *뒤* 그 줄 모습을 남긴다(위하고 연동으로 다른 칸이 같이 바뀌어도 되돌릴 수 있게 — 2026-12-17 실화면)
    if (after !== before || x.isNull() !== beforeNull) {
      window.__kafaTry = {before, beforeNull, rowPrint: x.print(), prints: x.prints(), after, field: x.field, col: x.colArg, row: x.rowNo,
                          how: used || how || 'edit', hooks: x.hooksSel};
    }
    window.__kafaLast = {prints: x.prints(), field: x.field, col: x.colArg, row: x.rowNo};   // kafaAfter — 저장 응답 뒤 위하고가 더 바꾼 칸(B11)
    if (x.gubn()) say(`${x.rowNo}번째 줄 · 구분 ${x.gubn()}`);
    say(`'${x.col}' 바꾸기 전: ${other ? bw : bw || (before === '' ? '(빈칸)' : '(유형 낱말 아님)')} → 바꿔 볼 값: ${other ? safeIn(x, to) : to}`);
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
    say('저장은 누르지 마세요. 3초 뒤 저장 요청 알림을 보고 → kafaAfter()(위하고가 더 바꾼 칸) → kafaUndo() → 저장 알림 → F5 로 그 줄 확인.');
  };

  window.kafaUndo = () => {
    const t = window.__kafaTry;
    const x = locate(t && t.col, t && t.row);
    if (!t) { say('✗ 되돌릴 시험이 없습니다(이 창에서 kafaTry 를 하지 않았거나 이미 되돌림)'); return; }
    if (x.error) { say('✗', x.error); return; }
    // 같은 줄인지 — 바꾼 뒤 모습과 칸 대부분이 같으면 같은 줄(위하고가 저장한 뒤 수정 시각 같은 칸을 바꾼다 — 2026-12-17 실화면).
    // 다른 칸이 많으면(다시 조회 · 정렬로 다른 거래) 되돌리지 않는다
    const now = x.prints(), was = t.prints || {};
    const keys = Object.keys(was);
    const diff = keys.filter((k) => now[k] !== was[k]);
    if (x.field !== t.field || !keys.length || diff.length > Math.max(2, Math.floor(keys.length * 0.1))) {
      say(`✗ 그 줄이 바꾼 뒤 모습과 많이 다릅니다(다른 칸 ${diff.length}/${keys.length} — 다시 조회 · 정렬로 다른 거래일 수 있음) — 되돌리지 않았습니다. 손으로 원래 값(${(t.beforeNull ? '빈칸' : t.col ? safeIn(x, t.before) : word(x.shown(t.before))) || '원래 값'})으로 고쳐 주세요`);
      return;
    }
    const side = diff.map((k) => x.headOf[k] || k);                     // 위하고가 함께 바꾼 칸 — 되돌리기는 그 칸까지 돌리지 않는다
    if (x.raw() !== t.after) { say('✗ 그 칸 값이 시험 뒤에 또 바뀌어 되돌리지 않았습니다'); return; }
    x.hooksSel = t.hooks || null;                                       // 바꾼 길과 같은 처리를 불러 원래 값도 위하고가 저장하게
    const showV = (v) => t.col ? (x.isNull() ? '(빈)' : safeIn(x, v)) : show(x, v);
    let err = '';
    if (t.beforeNull && !['api', 'grid', 'event'].includes(t.how)) {
      say('✗ 원래 빈칸(null)은 편집 칸 길로 되돌릴 수 없습니다 — 위하고 화면에서 손으로 비우고, 새로 고쳐 빈칸인지 확인하세요'); return; }
    window.__kafaT0 = (window.performance || Date).now();
    saveCheck('되돌리기');
    try {
      if (t.how === 'api') put(x, t.before, 'api', t.beforeNull);
      else if (t.how === 'grid' || t.how === 'event') put(x, t.before, t.how, t.beforeNull);   // 같은 길로 — 빈칸도 위하고가 저장하게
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
    if (ok && side.length) {
      window.__kafaTry = null;
      console.warn('%c[kafa]', 'color:#c00', `되돌리기: 시험한 칸만 화면에서 원래 값으로 — ✗ 위하고가 함께 바꾼 칸 ${side.length}개(${side.join(' · ')})는 되돌리지 않았습니다. `
        + 'F5 뒤 그 줄의 유형 · 차변계정 · 전표상태 · 공급가액 · 세액 · 아래 분개 줄을 손으로 확인 · 고치세요.');
      return;
    }
    say(`되돌리기: ${ok ? '✓ 화면은 원래 값으로(저장 여부는 3초 뒤 알림)' : '✗ 되돌리지 못했습니다' + (err ? ` — ${err}` : '') + ' — 저장하지 말고 새로 고치세요'} · 지금 ${showV(x.raw())} · 줄 상태 ${x.state()}`);
  };

  // 위하고가 서버로 보내는 요청 지켜보기 — 종류(GET/POST …) · 주소 경로만(물음표 뒤 · 내용 · 값은 안 찍음, 긴 숫자는 #)
  window.kafaWatch = (on, quiet) => {
    const wins = [];
    const walk = (w) => { wins.push(w); try { for (let i = 0; i < w.frames.length; i++) { try { void w.frames[i].document; walk(w.frames[i]); } catch (e) {} } } catch (e) {} };
    walk(window);
    if (on === false) { say('요청 지켜보기를 멈췄습니다(새로 고치면 완전히 꺼짐)'); window.__kafaWatchOff = true; return; }
    window.__kafaReq = window.__kafaReq || [];
    window.__kafaWatchOff = false;
    // 경로만 — 번호(5자리 이상 · 하이픈 · 점으로 이은 번호)는 #, 인코딩된 글자(한글 이름 등)는 길이만, http(s) 아닌 주소는 종류만
    const pathOf = (u) => {
      let url = null;
      try { url = new URL(String(u), location.href); } catch (e) {}
      if (url && !/^(https?|wss?):$/.test(url.protocol)) return url.protocol + '(내용 생략)';
      const path = url ? url.pathname : String(u).split(/[?#]/)[0];
      return path.split('/').map((seg) => /%[0-9a-f]{2}/i.test(seg) ? `(인코딩 ${seg.length}자)`
        : seg.replace(/\d+(?:[-.]\d+)+/g, (m) => (m.replace(/\D/g, '').length >= 5 ? '#' : m)).replace(/\d{5,}/g, '#')).join('/');
    };
    const note = (m, u, via) => {
      if (window.__kafaWatchOff) return '';
      const path = pathOf(u);
      window.__kafaReq.push([m, path, via]);
      say(`요청 ${String(m || 'GET').toUpperCase()} ${path}`);
      // 시험이 열려 있는 동안(되돌리기 · F5 전) 위하고가 보내는 저장 · 삭제는 몇 초 뒤라도 크게 알린다(2026-12-19: 10초 뒤 DELETE)
      if ((window.__kafaTry || window.__kafaLast) && isWrite([m, path, via])) {
        const t0 = window.__kafaT0, sec = t0 != null ? ((window.performance || Date).now() - t0) / 1000 : null;
        console.warn('%c[kafa]', 'color:#c00', `⚠ 시험 뒤${sec != null ? ` ${sec.toFixed(1)}초` : ''} 위하고 ${String(m).toUpperCase() === 'DELETE' ? '삭제' : '저장'} 요청 ${String(m).toUpperCase()} ${path}`
          + (String(m).toUpperCase() === 'DELETE' ? ' — 무엇이 지워졌는지 F5 뒤 그 줄 · 아래 분개 줄을 확인하세요' : ''));
      }
      return path;
    };
    // 응답 코드 · 마지막 kafaTry 뒤 걸린 시간(B10 · B15) — 내용은 읽지 않는다
    const done = (m, path, status) => {
      if (window.__kafaWatchOff || !path) return;
      const t0 = window.__kafaT0, now = (window.performance || Date).now();
      const sec = t0 != null && now - t0 < 10000 ? ` · kafaTry 뒤 ${((now - t0) / 1000).toFixed(2)}초` : '';   // 10초 넘은 건 시험과 무관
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
          const path = note(m, (u && u.url) || u, 'fetch');
          const r = f.apply(this, arguments);
          try { r.then((res) => done(m, path, res && res.status), () => done(m, path, '실패(연결)')); } catch (e) {}
          return r;
        };
      } catch (e) {}
      try {                                                               // 웹소켓 · sendBeacon 으로 저장하는 화면도 있다 — 보낸 것만(내용 없이)
        const sb = w.navigator && w.navigator.sendBeacon;
        if (sb) w.navigator.sendBeacon = function (u) { note('BEACON', u, 'beacon'); return sb.apply(this, arguments); };
      } catch (e) {}
      try {
        const ws = w.WebSocket && w.WebSocket.prototype.send;
        if (ws) w.WebSocket.prototype.send = function () { note('WS-SEND', this.url || '', 'ws'); return ws.apply(this, arguments); };
      } catch (e) {}
      try {
        const op = w.XMLHttpRequest.prototype.open;
        w.XMLHttpRequest.prototype.open = function (m, u) {
          this.__kafaM = m; this.__kafaP = note(m, u, 'xhr');                  // 같은 요청 객체를 다시 써도 응답은 한 번만 찍게
          if (!this.__kafaL) { this.__kafaL = 1; try { this.addEventListener('loadend', () => done(this.__kafaM, this.__kafaP, this.status || '실패(연결)')); } catch (e) {} }
          return op.apply(this, arguments);
        };
      } catch (e) {}
    }
    if (!quiet) say(`요청 지켜보기를 켰습니다(창 ${wins.length}개). 이제 손으로 유형 칸 하나를 고쳤다가 되돌려 보세요 — 저장 요청이 찍히는지 봅니다.`);
  };

  // ── 0단계 추가 확인(설계 8절) — 값은 찍지 않는다 ──

  window.kafaCSP = async () => {                                         // B1 · B2 · B4
    const frames = [...document.querySelectorAll('iframe')].map((f) => { try { return f.contentWindow.location.origin; } catch (e) { return '다른 출처'; } });
    say(`출처 ${location.origin} · 맨 위 프레임 ${window.top === window ? '예' : '아니오'} · 표 기능(Grids) ${typeof window.Grids} · 안쪽 프레임 ${frames.length ? frames.join(' · ') : '없음'}`);
    const meta = document.querySelector('meta[http-equiv="Content-Security-Policy" i]');
    if (meta) say('화면 안 CSP(meta) 있음 — 지시어: ' + String(meta.content || '').split(';').map((x) => x.trim().split(' ')[0]).filter(Boolean).join(' · '));
    try {
      const r = await fetch(location.origin + location.pathname, {method: 'HEAD', credentials: 'same-origin'});
      if (!r.ok || r.redirected) say(`머리글 응답 ${r.status}${r.redirected ? ' (옮겨짐)' : ''} — 아래 머리글은 믿을 수 없습니다. F12 › 네트워크 탭의 첫 문서 응답 머리글을 보세요`);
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
    const eo = editOpts(g);
    const table = flat.map((c) => {
      const f = c.fieldName || c.name, ed = c.editor && typeof c.editor === 'object' ? c.editor : {};
      return {머리글: label(c) || '', field: f || '', 보임: c.visible !== false ? '예' : '아니오',
              고칠수있음: canEdit(eo, c, ed) ? '예' : '아니오',
              편집기: typeof c.editor === 'string' ? c.editor : String(ed.type || ed.editorType || ''),
              모양: rs.map((r) => { try { return shape(dp.getValue(r, f)); } catch (e) { return '?'; } }).join(' | ')};
    });
    const inCols = new Set(flat.map((c) => c.fieldName || c.name));
    for (const f of fieldsOf(g, dp, flat).filter((k) => !inCols.has(k))) {   // 칸 없이 자료에만 있는 것(줄 고정 번호 후보)
      table.push({머리글: '(칸 없음 — 자료만)', field: f, 보임: '-', 고칠수있음: '-', 편집기: '',
                  모양: rs.map((r) => { try { return shape(dp.getValue(r, f)); } catch (e) { return '?'; } }).join(' | ')});
    }
    console.table(table);
    const n = g.getItemCount ? g.getItemCount() : '?', data = dp.getRowCount ? dp.getRowCount() : '?';
    let group = 0;
    if (g.getItemCount && g.getDataRow) for (let i = 0; i < n; i++) { try { if (g.getDataRow(i) < 0) group++; } catch (e) { group++; } }
    say(`줄 수 — 화면 ${n} · 자료 ${data} · 묶음 · 합계 줄 ${group} (엑셀로 받은 그 기수의 줄 수와 맞춰 보세요 · 끝까지 내려 본 뒤 한 번 더)`);
    const fns = ['getColumns', 'getDataSource', 'getItemCount', 'getDataRow', 'getItemIndex', 'setValue', 'getCheckedRows', 'getCheckedItems', 'setCheckBar', 'checkAll']
      .map((k) => `${k} ${typeof g[k] === 'function' ? '있음' : '없음'}`);
    say('표 기능: ' + fns.join(' · '));
    say(`칸 ${flat.length}개 · 자료만 있는 것 ${table.length - flat.length}개를 표로 찍었습니다(머리글 · fieldName · 모양만 — 값은 없음). 이 표를 복사해 보내 주세요.`);
  };

  window.kafaMark = () => {                                              // B7 — 다시 불러와도 안 바뀌는 칸 찾기(1/2)
    const hit = findGrid();
    if (!hit) { say('✗ 그림 표를 찾지 못했습니다'); return; }
    const {g} = hit, dp = g.getDataSource(), rs = rows3(g, dp);
    const f = {};
    for (const k of fieldsOf(g, dp)) f[k] = rs.map((r) => { try { return fp(dp.getValue(r, k)); } catch (e) { return 0; } });
    // 이 탭에만(sessionStorage — 탭을 닫으면 지워진다) · kafaSame 이 보자마자 지운다
    try { sessionStorage.setItem('kafa_mark', JSON.stringify({n: rs.length, f})); } catch (e) { say('✗ 표시를 남기지 못했습니다'); return; }
    say(`첫 거래 줄 ${rs.length}개의 칸 지문(값 아님)을 이 탭에 남겼습니다. 위하고 [조회]를 다시 누르거나 F5 로 새로 고친 뒤, 표의 줄을 누르고 스크립트를 다시 붙여 넣고 kafaSame() 을 치세요.`);
  };

  window.kafaSame = () => {                                              // B7 (2/2)
    let m = null;
    try { m = JSON.parse(sessionStorage.getItem('kafa_mark') || 'null'); } catch (e) {}
    try { sessionStorage.removeItem('kafa_mark'); } catch (e) {}             // 보자마자 지운다(표를 못 찾아도)
    if (!m) { say('✗ 먼저 kafaMark() 를 하세요(같은 탭에서)'); return; }
    const hit = findGrid();
    if (!hit) { say('✗ 그림 표를 찾지 못했습니다'); return; }
    const {g} = hit, dp = g.getDataSource(), rs = rows3(g, dp);
    const same = [], moved = [];
    for (const [k, was] of Object.entries(m.f || {})) {
      const now = rs.map((r) => { try { return fp(dp.getValue(r, k)); } catch (e) { return 0; } });
      (now.length === was.length && now.every((h, i) => h === was[i]) ? same : moved).push(k);
    }
    say(`다시 불러온 뒤 그대로인 칸 ${same.length}개: ${same.join(' · ') || '없음'}`);
    say(`바뀐 칸 ${moved.length}개: ${moved.join(' · ') || '없음'} — 줄 순서가 바뀌었으면 거의 모든 칸이 바뀐 것으로 나옵니다`);
  };

  // 줄 고정 번호 후보가 줄마다 다른지(겹치지 않는지) — 값은 안 찍고 줄 수 · 다른 값 수 · 빈칸 수 · 겹친 줄 수만
  window.kafaUnique = (...names) => {
    const hit = findGrid();
    if (!hit) { say('✗ 그림 표를 찾지 못했습니다'); return; }
    const {g} = hit, dp = g.getDataSource();
    const n = g.getItemCount ? g.getItemCount() : dp.getRowCount();
    const drs = [];
    for (let i = 0; i < n; i++) { let dr = i; if (g.getDataRow) { try { dr = g.getDataRow(i); } catch (e) { dr = -1; } } if (dr >= 0) drs.push(dr); }
    const want = names.length ? names : ['sq_sbook', 'key_acctit_cha', 'sq_group'];
    const fields = fieldsOf(g, dp);
    for (const w of want) {
      const f = fields.find((k) => String(k).toLowerCase() === String(w).toLowerCase());
      if (!f) { say(`${w}: 그런 칸이 없습니다`); continue; }
      const seen = new Map(); let empty = 0;
      for (const dr of drs) {
        let v; try { v = dp.getValue(dr, f); } catch (e) { v = null; }
        if (v == null || String(v) === '') { empty++; continue; }
        const k = String(v); seen.set(k, (seen.get(k) || 0) + 1);
      }
      const dupRows = [...seen.values()].filter((c) => c > 1).reduce((a, c) => a + c, 0);
      say(`${f}: 거래 줄 ${drs.length} · 다른 값 ${seen.size} · 빈칸 ${empty} · 겹친 줄 ${dupRows}` + (dupRows === 0 && empty === 0 ? ' → 줄마다 다름(고정 번호로 쓸 수 있음)' : ''));
    }
  };

  window.kafaAfter = () => {                                             // B11 — 마지막 kafaTry 뒤 위하고가 그 줄에서 더 바꾼 칸
    const t = window.__kafaLast;
    if (!t) { say('✗ 먼저 kafaTry(...) 를 하세요'); return; }
    const x = locate(t.col, t.row);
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
  say('0단계 추가 확인: kafaCSP() · kafaHeads() · kafaMark()/kafaSame() · kafaUnique() · kafaWatch() + kafaTry(\'event\', {hooks: [...]}) · kafaAfter() · kafaSpots()');
})();
