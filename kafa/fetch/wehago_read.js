// kafa — 위하고 신용카드 표 읽기(S1, **읽기만** — 위하고 자료를 바꾸지 않는다). 엔진 하나를 세 길로 쓴다(설계 docs/proposals/위하고_반영_2단계_설계.md 3-1):
//   가. 콘솔 — kafa 의 '위하고 표 읽기'가 복사해 준 것을 위하고 신용카드 화면 F12 › 콘솔에 붙여 넣는다(kafa 가 CFG 를 넣어 준다, mode run)
//   나. 즐겨찾기 단추 'kafa 표 읽기' — 관리 › 설정에서 만든 javascript: 단추(같은 CFG, purpose button — 어디에 넣을지는 kafa 의 읽기 요청)
//   다. kafa 도우미(Edge 확장) — 이 파일 그대로를 MAIN world 로 넣는다(CFG 기본값 mode listen). 확장이 kafa 창에서 받은 CFG 로 부르면
//      파일을 내려받지 않고 읽은 것을 돌려준다(확장 → kafa 창 → kafa). 위하고 페이지에서 127.0.0.1 로 네트워크 요청은 보내지 않는다.
// 가 · 나는 표 전체를 이 PC 에 파일(kafa_위하고표_….json)로 받고 콘솔에는 줄 수만 찍는다(거래처 · 금액 · 번호는 찍지 않는다).
// kafa 가 켜져 있으면 내려받기 폴더의 그 파일을 저절로 가져간다(kafa/screen/grid_inbox.py). 칸 이름은 kafa 가 config/fetch/wehago_fix.yaml grid.list 에서.
// 이 파일을 고치면 kafa/extension/wehago_read.js 에도 같은 것을 둔다(tests/test_grid_read_paths.py 가 같은지 본다).
(() => {
  const CFG0 = /*KAFA_CFG*/{"mode": "listen"}/*KAFA_CFG_END*/;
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

  // 열린 회사의 사업자번호 — 화면 글자 중 사업자번호 모양이 하나뿐일 때만(표는 그림이라 글자에 없다). kafa 가 수임처와 맞춰 본다.
  // 표의 거래처 번호는 뺀다 — 줄을 누르면 그 거래처 번호가 화면에 보여 회사 번호로 잘못 집었다(2026-12-19 실화면)
  function companyBizno(doc, vendors) {
    const seen = new Set();
    try {
      for (const e of doc.querySelectorAll('body *')) {
        if (e.childElementCount) continue;
        const m = String(e.textContent || '').match(/\b(\d{3})-(\d{2})-(\d{5})\b/);
        if (m && !(vendors && vendors.has(m[1] + m[2] + m[3]))) seen.add(m[1] + m[2] + m[3]);
      }
    } catch (e) {}
    return seen.size === 1 ? [...seen][0] : '';
  }

  // 열린 회사 이름 — 브라우저 탭 제목에서(규칙은 kafa 설정 bridge.title_company — 괄호 하나가 회사 이름). 못 읽으면 ''
  function titleCompany(docs, pattern) {
    if (!pattern) return '';
    let re;
    try { re = new RegExp(pattern); } catch (e) { return ''; }
    for (const d of docs) {
      try { const m = String((d && d.title) || '').match(re); if (m && m[1]) return m[1].trim().slice(0, 60); } catch (e) {}
    }
    return '';
  }

  // 위하고 윗줄 '접속회사' 칸(실화면) — 회사 이름 · 등록번호(번호 모양일 때만) · 기수. 칸 위치는 kafa 설정 bridge.header_company
  function headerInfo(docs, h) {
    const out = {name: '', bizno: '', fiscal: ''};
    if (!h) return out;
    const q = (d, sel) => { try { return sel ? d.querySelector(sel) : null; } catch (e) { return null; } };
    for (const d of docs) {
      if (!d) continue;
      for (const sel of (Array.isArray(h.name) ? h.name : [h.name])) {
        const e = q(d, sel);
        const t = e ? String(e.getAttribute('title') || e.textContent || '').trim() : '';
        if (t && !out.name) out.name = t.slice(0, 60);
      }
      const box = q(d, h.regno_box);
      if (box && !out.bizno) {
        for (const dt of box.querySelectorAll('dt')) {
          if (String(dt.textContent || '').trim() !== (h.regno_label || '등록번호')) continue;
          const dd = dt.nextElementSibling;
          const m = String((dd && dd.textContent) || '').trim().match(/^(\d{3})-?(\d{2})-?(\d{5})$/);   // 칸 전체가 사업자번호 모양일 때만(13자리 번호의 가운데 X)
          if (m) out.bizno = m[1] + m[2] + m[3];
        }
      }
      const f = q(d, h.fiscal);
      if (f && !out.fiscal) out.fiscal = String(f.value || f.textContent || '').trim().slice(0, 60);
    }
    return out;
  }

  // 즐겨찾기 단추는 콘솔이 닫혀 있다 — 결과를 화면 위에 잠깐 보인다(값은 넣지 않는다)
  function toast(msg, isBad) {
    try {
      const d = document.createElement('div');
      d.textContent = msg;
      d.setAttribute('role', 'status');
      d.style.cssText = 'position:fixed;top:12px;left:50%;transform:translateX(-50%);z-index:2147483647;max-width:640px;padding:10px 16px;'
        + 'border-radius:8px;font:14px/1.5 sans-serif;box-shadow:0 2px 12px rgba(0,0,0,.25);color:#fff;background:' + (isBad ? '#b3261e' : '#0a7d4f');
      document.body.appendChild(d);
      setTimeout(() => d.remove(), isBad ? 9000 : 6000);
    } catch (e) {}
  }

  function kafaGridRead(CFG) {
    const AGAIN = CFG.via === 'button' ? "단추를 다시 누르세요" : CFG.via === 'ext' ? "다시 읽으세요" : "다시 붙여 넣으세요";
    const HERE = CFG.via === 'button' ? "단추를 누르세요" : CFG.via === 'ext' ? "읽으세요" : "붙여 넣으세요";
    const fail = (reason, msg) => {
      if (CFG.deliver !== 'return') { bad(msg); if (CFG.via === 'button') toast('kafa: ' + msg, true); }
      return {ok: false, reason, error: msg};
    };
    const hit = findGrid();
    if (!hit) { return fail('nogrid', `그림 표를 찾지 못했습니다 — 위쪽 신용카드 목록 표의 줄을 한 번 누른 뒤 ${AGAIN}`); }
    if (CFG.origins && CFG.origins.length && !CFG.origins.includes(location.origin)) {
      return fail('origin', `위하고 신용카드 화면이 아닙니다(${location.origin}) — 위하고 회계 › 신용카드 화면에서 ${HERE}`);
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
    if (miss.length) return fail('notlist', `신용카드 목록 표가 아닙니다(없는 칸: ${miss.join(' · ')}) — 아래 분개 표가 아니라 위쪽 목록 표의 줄을 한 번 누른 뒤 ${AGAIN}`);

    const n = g.getItemCount ? g.getItemCount() : dp.getRowCount();
    const stateOf = (dr) => { try { return dp.getRowState ? String(dp.getRowState(dr) || 'none') : 'none'; } catch (e) { return 'none'; } };
    // 저장되지 않은 변경이 있는 줄(updated · created · deleted)은 위하고 서버 값이 아니다 — 있으면 파일을 만들지 않는다(2026-12-19 실화면: 화면만 바뀐 줄)
    let unsaved = 0, dataN = 0;
    try { for (let r = 0; r < dp.getRowCount(); r++) { const st = stateOf(r); if (st !== 'none') unsaved++; if (!/deleted/i.test(st)) dataN++; } } catch (e) {}
    if (unsaved) return fail('unsaved', `위하고 화면에 저장되지 않은 변경이 ${unsaved}줄 있습니다 — 위하고에서 F5 로 새로 고친 뒤 ${AGAIN}(읽은 값이 서버와 다를 수 있음)`);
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
    const vendors = new Set(rows.map((r) => String(r.bizno || '').replace(/\D/g, '')).filter(Boolean));
    const head = headerInfo([document, w.document], CFG.header);                    // 윗줄 '접속회사' 칸(실화면)
    const company = head.bizno || companyBizno(w.document, vendors) || companyBizno(document, vendors);   // 등록번호가 번호면 그것이 먼저
    const companyName = titleCompany([w.document, document], CFG.title_company) || head.name;   // 탭 제목 '신용카드(xx기) - {수임처명}' · 접속회사
    // 필터 · 접힘으로 일부 줄만 보이면(보이는 줄 < 자료 줄) 대조표가 빠진 줄을 '위하고에 없음'으로 본다 — 멈춘다
    if (dataN && rows.length < dataN) return fail('filtered', `표에 보이는 줄(${rows.length})이 자료 줄(${dataN})보다 적습니다 — 위하고 표의 필터 · 접힌 묶음을 풀고 ${AGAIN}`);
    const ym = String(CFG.period || '').replace('-', '');
    const inMonth = ym ? rows.filter((r) => String(r.date || '').replace(/\D/g, '').startsWith(ym)).length : rows.length;
    const out = {kind: 'kafa-wehago-grid', version: 1, run: CFG.run || '', period: CFG.period || '', purpose: CFG.purpose || 'compare', engine: CFG.engine || '', via: CFG.via || '', read_at: new Date().toISOString(),
                 origin: location.origin, company_bizno: company, company_name: companyName, fiscal: head.fiscal, count: rows.length, data_count: dataN, unsaved,
                 fields: Object.keys(pick), rows};
    // 파일 이름: [수임처 사업자번호_] + 대상 일자 범위 + 일회 번호(사람이 내려받기 폴더에서 알아보게)
    const days = rows.map((r) => String(r.date || '').replace(/\D/g, '').slice(0, 8)).filter((d) => d.length === 8).sort();
    const span = days.length ? `${days[0]}-${days[days.length - 1]}_` : '';
    // 수임처 — kafa 에 등록된 그 수임처의 사업자번호(숫자 10자리)를 kafa 가 알 때만(2026-12-19 사용자: 이름은 파일 이름 오류 걱정 — 번호로, 없으면 그대로)
    const tag = String(CFG.file_tag || '').replace(/\D/g, '');
    const who = tag.length === 10 ? tag + '_' : '';
    const name = `kafa_위하고표_${who}${span}${(CFG.run || new Date().toISOString().replace(/\D/g, '').slice(0, 14)).replace(/[^\w-]/g, '')}.json`;
    const text = JSON.stringify(out);
    const res = {ok: true, name, count: rows.length, in_month: inMonth, period: CFG.period || ''};
    if (CFG.deliver === 'return') { res.text = text; return res; }     // 도우미(확장) — 파일 없이 kafa 창으로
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
                   compare: "kafa 대조표 화면의 '고친 뒤 위하고 파일 넣기'로 넣으세요(위하고에서 고친 뒤 읽은 것일 때).",
                   button: "kafa 자료 넣기에서 그 수임처 줄에 끌어다 놓으세요."};
    if (CFG.auto) say(`kafa 가 켜져 있으면 몇 초 안에 그 파일(내려받기 폴더)을 저절로 가져가고 kafa 화면에 알림이 뜹니다(가져간 뒤 내려받기 폴더에서 지웁니다). 안 가져가면 ${WHERE[CFG.purpose] || WHERE.compare}`);
    else say(`그 파일(내려받기 폴더)은 ${WHERE[CFG.purpose] || WHERE.compare} 다 넣으면 지워도 됩니다(거래처 이름이 들어 있습니다).`);
    if (CFG.via === 'button') toast(`kafa: 위하고 표 ${rows.length}줄을 읽었습니다 — kafa 가 켜져 있으면 저절로 가져갑니다(위하고 자료는 바꾸지 않음)`);
    if (ym && !inMonth) bad(`이 표에는 ${CFG.period} 거래가 없습니다 — 위하고에서 그 달이 든 기수 · 기간으로 조회한 뒤 다시`);
    return res;
  }

  if (CFG0.mode === 'listen') {
    // 도우미(확장)의 MAIN world — 확장 쪽(ISOLATED)이 보낸 요청에만, 파일 없이 결과를 돌려준다(글자로 — 두 world 사이)
    if (window.__kafaGridListen) return;
    window.__kafaGridListen = true;
    window.addEventListener('kafa-grid-read', (e) => {
      let req = null;
      try { req = JSON.parse(String(e.detail || '')); } catch (x) { return; }
      if (!req || typeof req.cfg !== 'object' || !req.id) return;
      let out;
      try { out = kafaGridRead(Object.assign({}, req.cfg, {deliver: 'return', via: 'ext'})); }
      catch (x) { out = {ok: false, reason: 'error', error: '표를 읽다 멈췄습니다 — 위하고 화면을 새로 고친 뒤 다시'}; }
      window.dispatchEvent(new CustomEvent('kafa-grid-result', {detail: JSON.stringify({id: req.id, out})}));
    });
    return;
  }
  return kafaGridRead(CFG0);
})();
