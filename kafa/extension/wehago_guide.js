// kafa 도우미 — 위하고 신용카드 화면의 '안내'와 '손 편집 기록'(MAIN world, 맨 위 프레임). 계획 docs/proposals/위하고_자동고치기_계획.md 1단계 · 길 4가.
// **위하고 자료를 바꾸지 않는다** — 표에 값을 넣거나 줄을 옮기거나 단추를 누르는 일이 없다. 고치는 것은 사람이다.
//   안내  kafa 가 만든 고칠 줄(위하고 번호 · 넣을 유형/계정 코드)을 화면 표에서 찾아 작은 창에 보이고, 사람이 고치면 화면 값 · 저장 요청을 알린다.
//         새로 고친(F5) 뒤 서버에서 다시 받은 값이 맞을 때만 '확인됨'.
//   기록  사람이 손으로 고칠 때 누른 칸 · 위하고가 부른 처리 이름 · 요청 종류와 경로 · 바뀐 칸을 시간표로. 거래처 · 금액 · 번호 · 친 글자는 적지 않는다
//         (줄은 A · B …, 금액은 '합계 · 공급가액 · 세액과 같은가'만). 사람이 [기록 복사]를 눌러야 밖으로 나간다.
// 도는 동안만 요청 · 처리를 지켜본다(감싸서 그대로 넘김) — 끝내면 원래대로. 이어 하기용 기억은 이 탭(sessionStorage)에만, 거래처 이름 · 금액 없이.
(() => {
  if (window.top !== window || window.__kafaGuide) return;
  window.__kafaGuide = true;
  const KEY = 'kafa_guide', TTL = 12 * 3600 * 1000, MAXLOG = 900;
  const HOOKS_G = ['onCellEdited', 'onEditRowChanged', 'onEditCommit', 'onEditChange', 'onCurrentChanged', 'onCurrentRowChanged', 'onValidateColumn',
                   'onValidateRow', 'onCellButtonClicked', 'onEditCanceled', 'onItemChecked', 'onItemAllChecked'];
  const HOOKS_D = ['onRowUpdated', 'onValueChanged', 'onRowStateChanged', 'onRowsUpdated', 'onRowInserted', 'onRowDeleted'];
  let st = null, timer = null, refs = {list: null, journal: null}, undo = [], hooked = new WeakSet(), last = null, seenLoad = false;
  let live = false, met = new Set(), wrapped = new WeakSet(), dirty = false, curSeq = '', early = false, jr = {k: '', t: 0};
  let keys = {}, keyTimer = null, lastJournal = '', lastTouch = null, checkedN = null, other = 0, ui = null, pick = null, pickedByUser = 0;

  // ── 값 다루기 ──
  const str = (v) => (v == null ? '' : String(v).trim());
  const digits = (v) => str(v).replace(/\D/g, '');
  const num = (v) => { const n = Number(str(v).replace(/,/g, '')); return Number.isFinite(n) ? n : 0; };
  const fp = (s) => { let h = 5381; s = String(s); for (let k = 0; k < s.length; k++) h = ((h << 5) + h + s.charCodeAt(k)) | 0; return h >>> 0; };
  const won = (v) => num(v).toLocaleString('ko-KR') + '원';
  const code = (v) => { const d = digits(v); return d && Number(d) ? d : '(빈칸)'; };
  let saved = '';
  const save = () => { dirty = false; try { const s = st ? JSON.stringify(st) : ''; if (s && s !== saved) { sessionStorage.setItem(KEY, s); saved = s; } } catch (e) {} };

  // ── 화면 · 표 찾기 ──
  function wins() {
    const out = [];
    const walk = (w) => { out.push(w); try { for (let i = 0; i < w.frames.length; i++) { try { void w.frames[i].document; walk(w.frames[i]); } catch (e) {} } } catch (e) {} };
    walk(window);
    return out;
  }
  function company(cfg) {                                     // 열린 회사 — 표 읽기 엔진(wehago_read.js)과 같은 자리(탭 제목 · 윗줄 접속회사)
    const o = {name: '', bizno: '', fiscal: '', screen: false}, h = cfg.header || {};
    const q = (d, s) => { try { return s ? d.querySelector(s) : null; } catch (e) { return null; } };
    let re = null;
    try { re = cfg.title_company ? new RegExp(cfg.title_company) : null; } catch (e) {}
    for (const w of wins()) {
      let d; try { d = w.document; } catch (e) { continue; }
      const m = re && String(d.title || '').match(re);
      if (m && m[1]) { o.screen = true; if (!o.name) o.name = m[1].trim().slice(0, 60); }
      const box = q(d, h.regno_box);
      if (box && !o.bizno) for (const dt of box.querySelectorAll('dt')) {
        if (str(dt.textContent) !== (h.regno_label || '등록번호')) continue;
        const x = str((dt.nextElementSibling || {}).textContent).match(/^(\d{3})-?(\d{2})-?(\d{5})$/);
        if (x) o.bizno = x[1] + x[2] + x[3];
      }
      const f = q(d, h.fiscal);
      if (f && !o.fiscal) o.fiscal = str(f.value || f.textContent).slice(0, 60);
    }
    return o;
  }
  // 같은 회사인가 — 이름은 꼭 같고, 등록번호 · 기수는 양쪽에 다 있을 때만 견준다(윗줄 칸은 탭 제목보다 늦게 그려진다)
  const coOf = (c) => ({n: fp(str(c.name)), b: digits(c.bizno) ? fp(digits(c.bizno)) : 0, f: str(c.fiscal) ? fp(str(c.fiscal)) : 0});
  function sameCo(co, c) {
    const x = coOf(c);
    if (!co || co.n !== x.n || (co.b && x.b && co.b !== x.b) || (co.f && x.f && co.f !== x.f)) return false;
    co.b = co.b || x.b; co.f = co.f || x.f;
    return true;
  }
  function here() {                                            // 지금 이 회사의 신용카드 화면인가 — 아니면 멈춰 있는다(다른 회사 · 다른 화면의 일은 보지도 적지도 않음)
    const c = company(st.cfg);
    return c.screen && sameCo(st.co, c);
  }
  function fieldMap(g) {
    const out = new Map(), heads = {};
    const add = (f, h) => { if (typeof f !== 'string' || !f) return; const k = f.toLowerCase(); if (!out.has(k)) out.set(k, f); if (h && !heads[k]) heads[k] = h; };
    const walk = (cs) => { for (const c of cs || []) { if (c && c.columns) walk(c.columns); else if (c) add(c.fieldName || c.name, c.header && typeof c.header === 'object' ? c.header.text : c.header); } };
    try { walk(g.getColumns()); } catch (e) {}
    try { const dp = g.getDataSource(); (dp.getFields ? dp.getFields() : []).forEach((f) => add(f && (f.fieldName || f.orgFieldName || f))); } catch (e) {}
    return {out, heads};
  }
  const pickFields = (map, want) => { const o = {}; for (const [k, f] of Object.entries(want || {})) { const r = map.out.get(String(f).toLowerCase()); if (r) o[k] = r; } return o; };
  function lookGrids() {                                       // 위하고는 '지금 누른 표'만 알려 준다 — 한 번 본 목록 · 분개 표를 기억해 둔다
    for (const w of wins()) for (const k of ['Grids', 'RealGridJS', 'RealGrid']) {
      let g = null;
      try { g = w[k] && w[k].getActiveGrid && w[k].getActiveGrid(); } catch (e) {}
      if (!g || (refs.list && refs.list.g === g) || (refs.journal && refs.journal.g === g)) { if (g) return kindOf(g); continue; }
      const map = fieldMap(g), L = pickFields(map, st.cfg.list), J = pickFields(map, st.cfg.journal);
      if (L.seq && L.type && L.total) refs.list = {g, f: L, heads: map.heads};
      else if (J.account_code && J.side) { refs.journal = {g, f: J, heads: map.heads}; lastJournal = ''; }
      else return '';
      if (st.rec) hook(g);
      return kindOf(g);
    }
    return '';
  }
  const kindOf = (g) => (refs.list && refs.list.g === g ? 'list' : refs.journal && refs.journal.g === g ? 'journal' : '');
  function scan(ref) {                                         // 보이는 거래 줄 — 화면 차례 · 자료 줄 · 값
    const g = ref.g, dp = g.getDataSource(), out = [], n = g.getItemCount ? g.getItemCount() : dp.getRowCount(), seen = new Set();
    for (let i = 0; i < n; i++) {
      let dr = i;
      if (g.getDataRow) { try { dr = g.getDataRow(i); } catch (e) { dr = -1; } }
      if (!(dr >= 0) || seen.has(dr)) continue;
      seen.add(dr);
      const r = {i, dr};
      for (const [k, f] of Object.entries(ref.f)) { try { r[k] = str(dp.getValue(dr, f)); } catch (e) { r[k] = ''; } }
      out.push(r);
    }
    return out;
  }
  function current(ref) {                                      // 사람이 누른 줄 · 칸(읽기만) — 표가 알려 주지 않으면 null
    try {
      const c = ref.g.getCurrent && ref.g.getCurrent();
      if (!c) return null;
      let dr = c.dataRow;
      if (!(dr >= 0) && c.itemIndex >= 0) dr = ref.g.getDataRow ? ref.g.getDataRow(c.itemIndex) : c.itemIndex;
      const f = String(c.fieldName || c.column || '').toLowerCase();
      return dr >= 0 ? {dr, field: f, head: ref.heads[f] || f} : null;
    } catch (e) { return null; }
  }
  const WATCH = ['type', 'debit_code', 'status', 'supply', 'vat', 'service', 'total'];
  const NAME = {type: '유형', debit_code: '차변 코드', status: '전표상태', supply: '공급가액', vat: '세액', service: '비과세', total: '합계'};
  const sig = (r) => fp(WATCH.map((k) => r[k] || '').join('|'));
  const sums = (r) => num(r.supply) + num(r.vat) + num(r.service) === num(r.total);

  // ── 기록 ──
  const alias = (seq) => {
    if (!seq) return '줄 ?';
    if (!st.alias[seq]) { const n = Object.keys(st.alias).length; st.alias[seq] = (n >= 26 ? String.fromCharCode(64 + Math.floor(n / 26)) : '') + String.fromCharCode(65 + (n % 26)); }
    return '줄 ' + st.alias[seq];
  };
  function note(text) {
    if (!st || !st.rec) return;
    const l = st.log, prev = l[l.length - 1];
    if (l.length > MAXLOG) return;
    if (prev && prev[1] === text && Date.now() - prev[0] < 1500) { prev[2] = (prev[2] || 1) + 1; dirty = true; return; }
    if (l.length < MAXLOG) l.push([Date.now(), text]);
    else l.push([Date.now(), '(기록이 너무 길어 여기서 멈춤 — 복사한 뒤 새로 시작하세요)']);
    dirty = true;                                             // 위하고 처리 안에서 불린다 — 저장은 한 바퀴(tick) · 화면을 떠날 때
  }
  function flushKeys() {                                       // 친 글자의 모양만(몇 글자인지) — 무엇을 쳤는지는 적지 않는다
    const t = Object.entries(keys).map(([k, n]) => (n > 1 ? `${k}×${n}` : k)).join(' · ');
    keys = {}; keyTimer = null;
    if (t) note('자판: ' + t);
  }
  function moneyWord(v, r) {
    const n = num(v);
    if (!n) return '0';
    for (const [k, w] of [['total', '합계'], ['supply', '공급가액'], ['vat', '세액'], ['service', '비과세']]) if (r && num(r[k]) && Math.abs(n) === Math.abs(num(r[k]))) return w;
    return '그 밖 금액';
  }
  function journalText(r) {
    if (!refs.journal) return null;
    try {
      return scan(refs.journal).map((j) => `[구분 ${/^\d{1,2}$/.test(j.side) ? j.side : '?'} 계정 ${code(j.account_code)} 차변 ${moneyWord(j.debit_amount, r)} 대변 ${moneyWord(j.credit_amount, r)}]`).join(' ');
    } catch (e) { return null; }
  }
  function rowDiff(a, b) {
    const out = [];
    for (const k of WATCH) {
      if ((a[k] || '') === (b[k] || '')) continue;
      if (k === 'type' || k === 'status') out.push(`${NAME[k]} ${str(a[k]).slice(0, 3) || '(빈칸)'}→${str(b[k]).slice(0, 3) || '(빈칸)'}`);
      else if (k === 'debit_code') out.push(`${NAME[k]} ${code(a[k])}→${code(b[k])}`);
      else out.push(`${NAME[k]} 바뀜${num(b[k]) ? '' : '(0으로)'}`);
    }
    return out;
  }
  const shapeOf = (r) => `공급가액+세액+비과세=합계 ${sums(r) ? '맞음' : '다름'} · 세액 ${num(r.vat) ? '있음' : '0'}`;

  // ── 지켜보기(도는 동안만) ──
  const quiet = (p) => (st.cfg.quiet_paths || []).some((q) => p.includes(q));
  function safePath(u) {                                       // 경로만 — 위하고 줄 번호는 '줄 A 번호'로, 다른 긴 번호 · 이름은 가린다
    let p = '';
    try { p = new URL(String(u), location.href).pathname; } catch (e) { return {path: '(주소 모름)', seqs: []}; }
    const seqs = [], known = last || new Map();
    // 남기는 것은 아는 자리의 낱말만(맨 앞 두 칸 · 코드도움 종류) — 코드도움 경로에 친 글자가 들 수 있다(반박 검토). 나머지는 통째로 가린다
    const path = p.split('/').map((s, i, all) => {
      if (!s) return s;
      if (/^\d{3,}$/.test(s) && known.has(s)) { seqs.push(s); return st.rec ? `{${alias(s)} 번호}` : '{줄 번호}'; }
      if (i <= 2 && /^(smarta|common|codehelp|[a-z]{4}\d{4})$/i.test(s)) return s;      // smarta · codehelp · 위하고 화면 이름(saac0105)
      if (i === 3 && all[2] === 'codehelp' && s === 'acctcd') return s;
      return /^\d+$/.test(s) ? '#' : '(가림)';
    }).join('/');
    return {path, seqs, raw: p};
  }
  function onRequest(method, url) {
    if (!st || !st.on) return null;
    const m = String(method || 'GET').toUpperCase(), s = safePath(url);
    if (quiet(s.raw || '')) return null;
    const write = !/^(GET|HEAD|OPTIONS)$/.test(m), mine = !!s.raw && !!st.cfg.save_path && s.raw.includes(st.cfg.save_path);
    if (!write && !mine && !/codehelp/i.test(s.raw || '')) { other++; return null; }
    note(`요청 ${m} ${s.path}`);
    const q = {m, path: s.path, seq: s.seqs[0] || '', write: write && mine, t: Date.now()};
    if (q.write) setTimeout(() => { tick(); sent(q); }, 0);   // 값이 먼저 바뀌었는지 본 뒤 그 줄에 붙인다
    return q;
  }
  function onResponse(q, status, kind) {
    if (!q || !st) return;
    note(`응답 ${status || '실패(연결)'}${kind} ← ${q.m} ${q.path}`);
    if (q.write) { tick(); const ok = status >= 200 && status < 300 && !/화면/.test(kind); if (q.it) { if (!ok) q.it.fail = 1; if (q.it.rev === q.rev) { q.it.req = ok ? 'ok' : 'bad'; q.it.at = Date.now(); } } tick(); }   // 실패는 새로 고쳐 확인할 때까지 남긴다(두 칸 중 앞 칸이 실패하고 뒤 칸이 성공해도)
  }
  function sent(q) {                                           // 저장 요청을 고친 줄에(보낼 때 한 번만 정함) — 경로의 번호, 없으면 방금(5초 안) 바뀐 줄. 못 정하면 붙이지 않는다
    if (!st) return;
    const near = lastTouch && q.t - lastTouch.t > -1000 && q.t - lastTouch.t < 5000 ? lastTouch.seq : '';
    const it = st.items.find((x) => x.seq === (q.seq || near));
    if (q.m === 'DELETE') { if (it) it.del = 1; else st.del = 1; }   // 지우는 요청은 저장이 아니다 — 분개 줄을 보라고 알린다
    else if (it) { it.req = 'sent'; it.at = Date.now(); q.it = it; q.rev = it.rev; }
    save(); draw();
  }
  function watch() {
    for (const w of wins()) {                                   // 새로 생긴 · 다시 열린 안쪽 프레임도(문서마다 한 번)
      let doc; try { doc = w.document; } catch (e) { continue; }
      if (!doc || wrapped.has(doc)) continue;
      wrapped.add(doc);
      watchOne(w, doc);
    }
  }
  function watchOne(w, d) {
      try {
        const P = w.XMLHttpRequest.prototype;
        if (wrapped.has(P)) throw 0;                            // 빈 프레임이 같은 창 그대로 새 문서를 연 것 — 두 번 감싸지 않는다
        wrapped.add(P);
        const open = P.open, info = new WeakMap();
        const mine = function (m, u) {
          const r = open.apply(this, arguments);
          try {
            const q = onRequest(m, u), first = !info.has(this);
            info.set(this, q);
            if (first) this.addEventListener('loadend', () => { const x = info.get(this); info.set(this, null); if (x) onResponse(x, this.status, kindOfReply(this)); });
          } catch (e) {}
          return r;
        };
        P.open = mine;
        undo.push(() => { if (P.open === mine) P.open = open; });
      } catch (e) {}
      try {
        const f = w.fetch;
        if (typeof f === 'function' && !wrapped.has(f)) {
          const mine = function (u, o) {
            const r = f.apply(this, arguments);
            try { const q = onRequest((o && o.method) || (u && u.method) || 'GET', (u && u.url) || u); if (q) r.then((x) => onResponse(q, x.status, ''), () => onResponse(q, 0, '')); } catch (e) {}
            return r;
          };
          wrapped.add(mine);
          w.fetch = mine;
          undo.push(() => { if (w.fetch === mine) w.fetch = f; });
        }
      } catch (e) {}
    const down = (e) => { if (st && st.on && !fromUi(e)) setTimeout(() => clicked(e), 60); };
    const key = (e) => {
      if (!st || !st.on || !st.rec || fromUi(e)) return;
      const k = /^\d$/.test(e.key) ? '숫자' : e.key === 'Process' || (e.key || '').length === 1 ? '글자' : /^(Enter|Tab|Escape|Backspace|Delete|Arrow\w+|F\d+)$/.test(e.key || '') ? e.key : '';
      if (!k) return;
      keys[k] = (keys[k] || 0) + 1;
      clearTimeout(keyTimer);
      if (k === 'Enter' || k === 'Tab' || k === 'Escape') flushKeys(); else keyTimer = setTimeout(flushKeys, 1500);
    };
    d.addEventListener('pointerup', down, true); d.addEventListener('keydown', key, true);
    undo.push(() => { d.removeEventListener('pointerup', down, true); d.removeEventListener('keydown', key, true); });
  }
  function kindOfReply(x) {                                    // 200 이어도 로그인 화면이 올 수 있다 — 응답 내용은 보지 않고 종류만
    try { const t = String(x.getResponseHeader('content-type') || ''); return /json/i.test(t) ? ' json' : /html/i.test(t) ? ' 화면(html)' : ''; } catch (e) { return ''; }
  }
  function hook(g) {                                           // 기록할 때만 — 위하고가 표에 건 처리의 이름을 적고 그대로 넘긴다
    const wrap = (o, names, where) => {
      if (!o || hooked.has(o)) return;
      hooked.add(o);
      for (const k of names) {
        const f = o[k];
        if (typeof f !== 'function') continue;
        const mine = function () { try { if (st && st.on && st.rec) note(`위하고 처리 ${where}.${k}`); } catch (e) {} return f.apply(this, arguments); };
        try { o[k] = mine; undo.push(() => { if (o[k] === mine) o[k] = f; hooked.delete(o); }); } catch (e) {}
      }
    };
    const where = kindOf(g) === 'journal' ? '분개' : '목록';
    wrap(g, HOOKS_G, where);
    try { wrap(g.getDataSource(), HOOKS_D, where + '자료'); } catch (e) {}
  }
  const fromUi = (e) => { try { return !!ui && e.composedPath().includes(ui.host); } catch (x) { return false; } };
  function clicked(e) {
    if (!st || !st.on) return;
    const t = e.target, tag = String((t && t.tagName) || '');
    const onGrid = tag === 'CANVAS' || !!(t && t.closest && t.closest('canvas,[class*="rg-"],[class*="realgrid" i]'));
    const kind = lookGrids();
    const seqNow = () => { const c = refs.list && current(refs.list), r = c && rowAt(c.dr); return r ? r.seq : ''; };
    if (kind === 'list' && (!last || seqNow() !== curSeq)) pickedByUser = 1;   // 다른 줄을 눌렀을 때만 — 굴리기만 해도 [다음]으로 고른 줄이 바뀌지 않게
    curSeq = seqNow() || curSeq;
    if (!last) tick();                                         // 처음 누른 줄도 어느 줄인지 적게
    const b = t && t.closest && t.closest('button,a,[role=button],input[type=button]');
    const w = !onGrid && b && str(b.textContent || b.value).match(/일괄|변경|적용|확인|취소|저장|조회|삭제|코드도움|선택|전송|닫기/);
    if (w) note(`단추 누름: …${w[0]}…`);
    else if (kind) {
      const c = current(refs[kind]), l = refs.list && current(refs.list), r = l && rowAt(l.dr);
      note(`${kind === 'list' ? '목록' : '분개'} 표 누름${c && c.head ? ` — '${c.head}' 칸` : ''}${r ? ' · ' + alias(r.seq) : ''}`);
    } else note('화면의 다른 곳 누름');
    tick();
  }
  const rowAt = (dr) => { if (last) for (const r of last.values()) if (r.dr === dr) return r; return null; };

  // ── 한 바퀴 — 표를 읽어 바뀐 것을 찾는다 ──
  function tick() {
    if (!st) return;
    if (Date.now() - st.at > TTL) return stop();
    const ok = here();
    if (!live) { if (!ok) return; live = true; }                // 새로 고친 뒤 · 위하고가 연 다른 창(인쇄 · 코드도움) — 그 회사의 신용카드 화면일 때만 나타난다
    if (ok) watch();
    if (ok !== st.on) { st.on = ok; if (!ok) { refs = {list: null, journal: null}; last = null; } note(ok ? '신용카드 화면으로 돌아옴' : '다른 화면 · 다른 회사 — 기록 멈춤'); save(); }
    if (!ok) return draw();
    lookGrids();
    if (!refs.list) return draw();
    let rows;
    try { rows = scan(refs.list); } catch (e) { refs.list = null; return draw(); }
    if (!rows.length) return draw();                            // 조회하는 중 — 빈 표를 '줄이 없어짐'으로 보지 않는다
    const now = new Map();
    for (const r of rows) if (r.seq) now.set(r.seq, r);
    if (!st.base) st.base = Object.fromEntries([...now].map(([s, r]) => [s, sig(r)]));
    if (!seenLoad) { seenLoad = true; if (st.loads++) { note('— 새로 고친 뒤 처음 읽음 —'); st.prev = Object.assign({}, st.prev, st.touched); st.del = 0; } st.touched = {}; }
    firstSeen(now);
    if (last) for (const [s, r] of now) {
      const was = last.get(s);
      if (!was || sig(was) === sig(r)) continue;
      const d = rowDiff(was, r);
      lastTouch = {seq: s, t: Date.now()};
      st.touched[s] = {type: r.type, debit_code: r.debit_code, status: r.status, money: fp([r.supply, r.vat, r.service, r.total].join('|'))};
      note(`목록 ${alias(s)}: ${d.join(' · ')} (${shapeOf(r)})`);
      const it = st.items.find((x) => x.seq === s);
      if (it) it.fresh = 0;                                     // 확인한 뒤 화면에서 또 바뀐 줄 — 다시 새로 고쳐 볼 때까지 '확인 전'
      if (it && (was.type !== r.type || was.debit_code !== r.debit_code) && !(it.req && Date.now() - it.at < 1500)) { delete it.req; it.rev = (it.rev || 0) + 1; }   // 새로 고친 값 — 앞 저장 요청은 이 값의 것이 아니다(세액 다시 계산은 그대로)
    }
    if (last && last.size !== now.size) note(`목록 줄 수 ${last.size}→${now.size}`);
    last = now;
    judge(now);
    if (st.rec) {
      try { const n = refs.list.g.getCheckedRows ? refs.list.g.getCheckedRows().length : null; if (n !== null && checkedN !== null && n !== checkedN) note(`체크한 줄 ${checkedN}→${n}`); checkedN = n; } catch (e) {}
      const c = current(refs.list), r = c && rowAt(c.dr), j = r && journalText(r);
      if (j != null && r) {
        // 분개 표는 줄을 누른 뒤 늦게 바뀐다 — 앞 줄의 분개를 이 줄 것으로 적지 않게, 그대로 있고(0.9초) 합계가 이 줄과 맞을 때(아니면 3초) 적는다
        const k = r.seq + '|' + j;
        if (jr.k !== k) jr = {k, t: Date.now()};
        const kept = Date.now() - jr.t;
        if (k !== lastJournal && (kept >= 3000 || (kept >= 900 && / (차변|대변) 합계/.test(j)))) {
          lastJournal = k;
          note(`분개 ${alias(r.seq)}: ${j || '(줄 없음)'}`);
          const was = st.after[r.seq];
          if (was !== undefined) { note(`새로 고친 뒤 분개 ${alias(r.seq)}: ${was === j ? '고친 뒤 본 것과 같음' : '고친 뒤 본 것과 다름'}`); delete st.after[r.seq]; }
          if (st.touched[r.seq]) st.touched[r.seq].journal = j;
        }
      }
    }
    if (st.loads > 1) {
      const mine = new Set(st.items.map((x) => x.seq));
      st.outside = [...now].filter(([s, r]) => st.base[s] !== undefined && !mine.has(s) && !st.touched[s] && st.base[s] !== sig(r)).length;
      st.gone = Object.keys(st.base).filter((s) => !now.has(s)).length;
    }
    save(); draw();
  }
  function firstSeen(now) {                                    // 이 화면(새로 고친 뒤)에서 그 줄을 처음 본 때 — 서버에서 막 받은 값. 다른 기간을 먼저 봤어도 줄이 나타날 때 본다
    for (const [s, t] of Object.entries(st.prev || {})) {
      const r = now.get(s);
      if (!r) continue;
      const y = (a, b) => (a === b ? '남음' : '안 남음');
      note(`새로 고친 뒤 ${alias(s)}: 유형 ${y(t.type, r.type)} · 차변 ${y(t.debit_code, r.debit_code)} · 상태 ${y(t.status, r.status)} · 금액 ${y(t.money, fp([r.supply, r.vat, r.service, r.total].join('|')))}`);
      if (t.journal !== undefined) st.after[s] = t.journal;
      delete st.prev[s];
    }
    for (const it of st.items) {
      const r = now.get(it.seq);
      if (!r || met.has(it.seq)) continue;
      met.add(it.seq);
      const m = match(it, r);
      it.lost = it.pend && m !== 2 ? 1 : 0;
      it.fresh = early ? 0 : m; delete it.req; delete it.fail; delete it.pend;
    }
  }
  const match = (it, r) => {
    const t = it.type == null || Number(digits(r.type) || -1) === Number(it.type);
    const a = it.acct == null || Number(digits(r.debit_code) || -1) === Number(it.acct) * (st.cfg.scale || 100);
    return t && a ? 2 : (it.type != null && t) || (it.acct != null && a) ? 1 : 0;
  };
  function judge(now) {
    for (const it of st.items) {
      const r = now.get(it.seq);
      if (!r) { it.st = 'gone'; continue; }
      if (it.had === undefined) { it.had = Number(digits(r.debit_code)) ? 1 : 0; it.fit = sums(r) ? 1 : 0; }
      const m = match(it, r);
      it.warn = it.had && !Number(digits(r.debit_code)) ? '차변계정이 비었습니다 — 아래 분개까지 손으로 바로잡으세요' : it.fit && !sums(r) ? '공급가액 · 세액 · 비과세의 합이 합계와 다릅니다' : '';
      if (m === 2) { it.lost = 0; it.st = it.warn || it.fail ? 'bad' : it.fresh === 2 ? 'ok' : 'done'; it.pend = it.st === 'ok' ? 0 : 1; }   // 값은 맞아도 차변이 비었거나 저장이 실패했으면 끝난 줄이 아니다
      else { it.fresh = 0; it.pend = 0; it.st = m === 1 ? 'half' : 'todo'; }
    }
  }

  // ── 위하고 화면 위의 작은 창 ──
  const el = (tag, a, ...kids) => { const e = document.createElement(tag); for (const [k, v] of Object.entries(a || {})) { if (k === 'text') e.textContent = v; else if (k.startsWith('on')) e.addEventListener(k.slice(2), v); else e.setAttribute(k, v); } e.append(...kids.filter((x) => x != null)); return e; };
  function build() {
    if (ui) return;
    const host = document.createElement('div');
    host.id = 'kafa-guide';
    host.style.cssText = 'position:fixed;right:16px;bottom:16px;z-index:2147483646';
    const root = host.attachShadow({mode: 'open'});
    const css = document.createElement('style');
    css.textContent = "@media print{:host{display:none!important}}.b{width:340px;background:#fff;color:#1a1a1a;border:1px solid #0a7d4f;border-radius:10px;box-shadow:0 4px 20px rgba(0,0,0,.25);font:14px/1.5 'Malgun Gothic',sans-serif}"
      + ".h{display:flex;gap:8px;align-items:center;background:#0a7d4f;color:#fff;padding:7px 10px;border-radius:9px 9px 0 0;cursor:move;user-select:none}.h b{flex:none}.co{flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:12px}"
      + ".m{padding:10px 12px}.m p{margin:0 0 6px}.to{font-size:16px;font-weight:700;color:#0a5c3a}.s{color:#555;font-size:13px}.w{color:#b3261e;font-weight:700}.g{color:#0a7d4f;font-weight:700}"
      + ".r{display:flex;flex-wrap:wrap;gap:6px;margin-top:8px}button{font:inherit;font-size:13px;padding:4px 10px;border:1px solid #bbb;border-radius:6px;background:#f6f6f6;color:#1a1a1a;cursor:pointer}"
      + "button:disabled{opacity:.45;cursor:default}.h button{background:transparent;color:#fff;border-color:rgba(255,255,255,.6);padding:1px 8px}textarea{width:100%;height:120px;box-sizing:border-box}";
    const box = el('div', {class: 'b', role: 'region', 'aria-label': 'kafa 안내'});
    root.append(css, box);
    // 단추를 눌러도 위하고 표의 편집 칸 · 초점을 뺏지 않는다(뺏으면 치던 값이 확정될 수 있다)
    root.addEventListener('mousedown', (e) => { if (!e.target.closest('textarea')) e.preventDefault(); });
    let drag = null;
    // 이 창의 누르기 · 자판이 위하고 화면의 단축키 · '바깥 누름' 처리로 가지 않게
    for (const k of ['keydown', 'keyup', 'keypress', 'copy', 'pointerdown', 'mousedown', 'mouseup', 'click']) host.addEventListener(k, (e) => e.stopPropagation());
    const move = (e) => { if (!drag) return; host.style.right = 'auto'; host.style.bottom = 'auto';
      host.style.left = Math.max(0, Math.min(window.innerWidth - 80, e.clientX - drag.x)) + 'px'; host.style.top = Math.max(0, Math.min(window.innerHeight - 36, e.clientY - drag.y)) + 'px'; };
    root.addEventListener('pointerdown', (e) => { if (!e.target.closest('.h') || e.target.closest('button')) return; const r = host.getBoundingClientRect(); drag = {x: e.clientX - r.left, y: e.clientY - r.top}; });
    const up = () => { drag = null; };
    document.addEventListener('pointermove', move); document.addEventListener('pointerup', up);
    document.body.appendChild(host);
    ui = {host, box, key: '', off: () => { document.removeEventListener('pointermove', move); document.removeEventListener('pointerup', up); host.remove(); }};
  }
  const open = (it) => it.st === 'bad' || it.st === 'todo' || it.st === 'half' || it.st === undefined;
  function target(cur) {
    const its = st.items;
    const on = cur && its.find((x) => x.seq === cur.seq);
    if (on && pickedByUser) { pickedByUser = 0; pick = on.seq; }  // 사람이 목록의 줄을 누르면 그 줄로 — 저장된 뒤에도 결과를 그 줄에서 본다
    let it = its.find((x) => x.seq === pick);
    if (!it || (!open(it) && !(on === it))) it = its.find((x) => open(x) && !x.skip) || null;
    pick = it ? it.seq : null;
    return it;
  }
  function step(d) {
    const l = st.items.filter((x) => open(x) || x.seq === pick), k = l.findIndex((x) => x.seq === pick);
    if (l.length) { const x = l[k < 0 ? (d > 0 ? 0 : l.length - 1) : (k + d + l.length) % l.length]; delete x.skip; pick = x.seq; pickedByUser = 0; }
    save(); draw(true);
  }
  function report() {
    flushKeys();
    const t0 = st.log.length ? st.log[0][0] : Date.now(), fn = (g, n) => n.map((k) => `${k} ${g && typeof g[k] === 'function' ? '있음' : '없음'}`).join(' · ');
    const g = refs.list && refs.list.g;
    return ['kafa 손 편집 기록(거래처 · 금액 · 번호 · 친 글자 없음)', `도우미 ${st.cfg.version || '?'} · 줄 ${last ? last.size : '?'}개 · 그 밖 요청 ${other}번 · 분개 표 ${refs.journal ? '읽음' : '아직 못 봄'}`,
            '표 기능: ' + (g ? fn(g, ['getCurrent', 'getCheckedRows', 'showEditor', 'setEditValue', 'checkItem', 'checkRow']) : '(목록 표 없음)'), '',
            ...st.log.map(([t, s, n]) => `+${((t - t0) / 1000).toFixed(1)}초  ${s}${n > 1 ? ` (${n}번)` : ''}`)].join('\n');
  }
  function copy() {
    const text = report();
    const show = () => { ui.key = ''; ui.manual = text; draw(true); };
    try { navigator.clipboard.writeText(text).then(() => { ui.said = '기록을 복사했습니다 — 아드님(개발)께 붙여 보내세요.'; draw(true); }, show); } catch (e) { show(); }
  }
  const TYPE = (n) => (st.cfg.types || {})[String(n)] || String(n);
  function draw(force) {
    if (!st) return;
    build();
    const cur0 = st.on && refs.list ? current(refs.list) : null, cur = cur0 && rowAt(cur0.dr);
    const its = st.items, n = (k) => its.filter((x) => x.st === k).length, it = st.on && last ? target(cur) : null, r = it && last && last.get(it.seq);
    const bits = [];
    const P = (text, c) => bits.push(['p', text, c]);
    if (!st.on) P(st.items.length ? '고치던 수임처의 신용카드 화면이 아닙니다 — 그 화면을 다시 열면 이어집니다.' : '기록하던 수임처의 신용카드 화면이 아닙니다 — 그 화면을 다시 열면 이어집니다.', 'w');
    else if (!refs.list || !last) P('조회한 뒤 위쪽 신용카드 목록 표의 줄을 한 번 눌러 주세요.', 'w');
    else if (its.length) {
      if (it && r) {
        P(`화면 ${r.i + 1}번째 줄 · ${digits(r.date).replace(/^\d{4}(\d\d)(\d\d)$/, (m, a, b) => `${Number(a)}월 ${Number(b)}일`)} · ${r.vendor} · ${won(r.total)}`);
        if (it.type != null) P(Number(digits(r.type) || -1) === it.type ? `유형 ${TYPE(it.type)}(${it.type}) — 맞음` : `유형 ${TYPE(digits(r.type))} → ${TYPE(it.type)}(${it.type})`, 'to');
        if (it.acct != null) P(match({acct: it.acct}, r) === 2 ? `차변 ${it.acct} ${it.acct_name || ''} — 맞음` : `차변 ${Number(digits(r.debit_code)) ? str(r.debit_name) : '미추천'} → ${it.acct} ${it.acct_name || ''}`, 'to');
        if (it.same) P(`같은 날 · 같은 가게 · 같은 금액이 여럿입니다(${it.same}) — 위하고 번호 ${it.seq} 인 줄인지 보세요.`, 's');
        if (it.lost) P('앞서 고친 값이 저장되지 않았습니다 — 다시 고쳐 주세요.', 'w');
        if (it.warn) P(it.warn, 'w');
        if (it.fail) P('저장 요청이 실패했습니다 — 새로 고쳐(F5) 확인하세요.', 'w');
        if (it.no_acct && !Number(digits(r.debit_code))) P('차변계정이 비어 있습니다 — kafa에도 계정이 없습니다. 계정은 직접 정하세요.', 'w');
        if (it.st === 'bad') { /* 까닭은 위에 */ }
        else if (it.st === 'done') P(it.req ? '고쳤습니다 · 저장 요청 나감' : '화면 값은 맞습니다 · 저장 요청은 아직 못 봤습니다', it.req ? 'g' : 's');
        else if (it.st === 'half') P('한 칸은 맞습니다 — 나머지 칸도 고쳐 주세요.', 's');
        else if (it.st === 'ok') P('확인됨 — 위하고에 저장된 값이 맞습니다.', 'g');
        else if (cur && cur.seq === it.seq) P('누른 줄이 맞습니다 — 고쳐 주세요.', 'g');
        else if (cur) P(`지금 누른 줄에서 ${r.i > cur.i ? '아래' : '위'}로 ${Math.abs(r.i - cur.i)}줄`, 's');
      } else if (n('done') && !its.some(open)) P('고칠 줄을 다 봤습니다. 이제 F5로 새로 고치고 조회한 뒤 줄을 한 번 누르면, 저장된 값이 맞는지 확인합니다.', 'g');
      else if (its.some(open)) P('건너뛴 줄이 남았습니다 — [다음]으로 다시 볼 수 있습니다.', 's');
      else if (its.some((x) => x.no_acct && last.has(x.seq) && !Number(digits(last.get(x.seq).debit_code)))) P('넣을 값은 확인됐습니다. 차변계정이 빈 줄이 남았으니 계정을 채운 뒤 전송하세요.', 'w');
      else P(n('gone') ? '나머지 줄은 지금 표에 없습니다 — 그 달이 다 보이게 조회하세요.' : '모두 확인됐습니다. kafa 대조표에서 한 번 더 맞춰 보고, 전송은 직접 하세요.', n('gone') ? 'w' : 'g');
      if (it && it.del) P('이 줄에서 삭제 요청이 나갔습니다 — 아래 분개 줄이 그대로인지 보세요.', 'w');
      const dels = its.filter((x) => x.del && x !== it && last && last.has(x.seq));
      if (dels.length) P(`삭제 요청이 나갔던 줄 — 화면 ${dels.map((x) => last.get(x.seq).i + 1).slice(0, 8).join(' · ')}번째. 분개를 확인하세요.`, 'w');
      if (n('bad')) P(`다시 볼 줄 ${n('bad')} — 차변이 비었거나 저장이 실패했습니다.`, 'w');
      P(`확인됨 ${n('ok')} · 고침(확인 전) ${n('done')} · 남음 ${its.filter(open).length}${n('gone') ? ` · 표에 없음 ${n('gone')}` : ''}`, 's');
    } else P('손으로 고치는 것을 기록하는 중입니다. 평소처럼 고치고, 고친 뒤 아래 분개 표도 한 번 누르세요. 다 고쳤으면 F5 · 조회 · 줄 누르기까지 한 뒤 [기록 복사]를 누르세요.');
    if (st.on && st.del) P('위하고가 삭제 요청을 보냈습니다 — 아래 분개 줄이 그대로인지 보세요.', 'w');
    if (st.on && st.outside) P(`안내한 줄이 아닌 ${st.outside}줄도 처음과 값이 다릅니다 — 직접 고친 것이 아니면 확인하세요.`, 'w');
    if (st.on && st.gone && st.loads > 1) P(`처음보다 ${st.gone}줄이 안 보입니다 — 조회 기간이 같은지 보세요.`, 's');
    if (st.rec) P(`기록 중 — ${st.log.length}줄`, 's');
    if (ui.said) P(ui.said, 'g');
    const k = JSON.stringify([bits, ui.min, !!ui.manual, it && it.seq]);
    if (k === ui.key && !force) return;
    ui.key = k;
    const btn = (text, f, dis) => { const b = el('button', {type: 'button', text, onclick: f}); if (dis) b.disabled = true; return b; };
    const head = el('div', {class: 'h'}, el('b', {text: its.length ? `kafa 안내 · ${st.period.replace(/^(\d{4})-0?(\d+)$/, '$1년 $2월')} ${its.length}줄` : 'kafa 손 편집 기록'}), el('small', {class: 'co', text: st.name || ''}),
      btn(ui.min ? '펴기' : '접기', () => { ui.min = !ui.min; draw(true); }), btn('끝내기', () => (st.log.length && !ui.sure ? ask() : stop())));
    const main = el('div', {class: 'm'}, ...bits.map(([, t, c]) => el('p', c ? {class: c, text: t} : {text: t})));
    if (ui.manual) main.append(el('p', {class: 's', text: '저절로 복사하지 못했습니다 — 아래 글을 모두 골라(Ctrl+A) 복사(Ctrl+C)하세요.'}), Object.assign(el('textarea', {readonly: ''}), {value: ui.manual}));
    main.append(el('div', {class: 'r'},
      its.length ? btn('앞', () => step(-1), !it && !its.some(open)) : null, its.length ? btn('다음', () => step(1), !it && !its.some(open)) : null,
      its.length && it && open(it) ? btn('건너뛰기', () => { it.skip = 1; pick = null; save(); draw(true); }) : null,
      st.rec ? btn('기록 복사', copy) : btn('손 편집 기록 켜기', () => record())));
    ui.box.replaceChildren(head, ...(ui.min ? [] : [main]));
  }
  function ask() { ui.sure = true; ui.said = '기록이 지워집니다. 복사했으면 [끝내기]를 한 번 더 누르세요.'; draw(true); setTimeout(() => { if (ui) { ui.sure = false; ui.said = ''; draw(true); } }, 6000); }
  function record() {
    st.rec = true;
    note('기록 시작');
    for (const k of ['list', 'journal']) if (refs[k]) hook(refs[k].g);
    save(); tick(); draw(true);
  }

  // ── 시작 · 끝 ──
  function run() {
    clearInterval(timer);
    timer = setInterval(() => { try { tick(); } catch (e) {} }, 500);
    tick();
    if (live) draw(true);
  }
  function stop() {
    clearInterval(timer); clearTimeout(keyTimer);
    for (const f of undo.splice(0).reverse()) { try { f(); } catch (e) {} }
    if (ui) ui.off();
    ui = null; st = null; last = null; refs = {list: null, journal: null}; hooked = new WeakSet(); seenLoad = false; live = false; met = new Set(); wrapped = new WeakSet(); pick = null; curSeq = ''; early = false; jr = {k: '', t: 0}; lastTouch = null; lastJournal = ''; checkedN = null; other = 0; keys = {};
    saved = '';
    try { sessionStorage.removeItem(KEY); } catch (e) {}
  }
  function start(cmd, d) {
    const cfg = d && d.cfg;
    if (!cfg || !cfg.list || !cfg.title_company) return {ok: false, reason: 'error', error: '안내 설정이 없습니다'};
    if (cfg.origins && cfg.origins.length && !cfg.origins.includes(location.origin)) return {ok: false, reason: 'origin', error: '위하고 신용카드 화면이 아닙니다'};
    const c = company(cfg);
    if (!c.screen) return {ok: false, reason: 'screen', error: '위하고 신용카드 화면이 아닙니다 — 위하고 › 그 수임처 › 회계 › 신용카드를 열어 주세요'};
    if (cmd === 'record') {
      if (st && sameCo(st.co, c)) { if (!st.rec) record(); return {ok: true, kept: true, company: c.name}; }   // 안내 중이면 그대로 두고 기록만 켠다
    } else {
      const w = d.company || {};
      if (str(w.name) !== c.name || (c.bizno && w.bizno && digits(w.bizno) !== c.bizno) || str(w.fiscal) !== c.fiscal)
        return {ok: false, reason: 'company', error: '표를 읽은 뒤 위하고에 열린 회사가 바뀌었습니다 — 다시 눌러 주세요'};
    }
    if (cmd === 'guide' && !(d.items || []).length) {              // 고칠 줄이 없다 — 앞서 띄운 안내(옛 값)를 걷는다. 기록 중이면 기록은 그대로
      if (st && sameCo(st.co, c)) { if (st.rec) { st.items = []; pick = null; save(); draw(true); } else stop(); }
      return {ok: true, cleared: true};
    }
    const keep = st && sameCo(st.co, c) && st.rec ? {rec: true, log: st.log, alias: st.alias} : null;
    if (st) stop();
    st = Object.assign({at: Date.now(), name: c.name, cfg, co: coOf(c), on: true, period: String((d && d.period) || ''), rec: cmd === 'record', log: [], alias: {}, touched: {}, after: {}, loads: 0, base: null, del: null,
      items: (cmd === 'guide' ? d.items || [] : []).map((x) => ({seq: String(x.seq), type: x.type == null ? null : Number(x.type), acct: x.acct == null ? null : Number(x.acct), acct_name: String(x.acct_name || '').slice(0, 30), same: String(x.same || ''), no_acct: x.no_acct ? 1 : 0}))}, keep || {});
    if (st.rec && !keep) note('기록 시작');
    save(); run();
    return {ok: true, count: st.items.length, company: c.name};
  }
  window.addEventListener('kafa-guide', (e) => {
    let q = null;
    try { q = JSON.parse(String(e.detail || '')); } catch (x) { return; }
    if (!q || !q.id) return;
    let out;
    try { out = q.cmd === 'guide' || q.cmd === 'record' ? start(q.cmd, q.data || {}) : {ok: false, error: '모르는 요청'}; }
    catch (x) { out = {ok: false, reason: 'error', error: '안내를 시작하지 못했습니다 — 위하고 화면을 새로 고친 뒤 다시'}; }
    window.dispatchEvent(new CustomEvent('kafa-guide-result', {detail: JSON.stringify({id: q.id, out})}));
  });
  window.addEventListener('pagehide', () => { if (st && dirty) save(); });
  try {                                                         // 새로 고친 뒤 이어 하기
    const s = JSON.parse(sessionStorage.getItem(KEY) || 'null');
    if (s && s.cfg && s.co && Date.now() - s.at < TTL) {
      st = s;
      // 회사를 알아보기 전에 표에 친 것이 있으면, 처음 읽은 값을 '서버 값'으로 보지 않는다
      let on = false;
      const a = (e) => { if (!live && String(e.target && e.target.tagName) === 'CANVAS') on = true; }, b = () => { if (on && !live) early = true; };
      document.addEventListener('pointerup', a, true); document.addEventListener('keydown', b, true);
      const t = setInterval(() => { if (!live && st) return; clearInterval(t); document.removeEventListener('pointerup', a, true); document.removeEventListener('keydown', b, true); }, 500);
      run();
    }
  } catch (e) { try { sessionStorage.removeItem(KEY); } catch (x) {} }
})();
