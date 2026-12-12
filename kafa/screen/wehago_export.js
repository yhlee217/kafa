// kafa — 위하고 '수임처정보 : 수임처관리'의 수임처를 차례로 눌러 상세 칸을 읽고 파일로 내려받는다.
// kafa 화면(수임처 관리 › 위하고에서 가져오기)에서 복사해 위하고 화면의 F12 › Console 에 붙여넣는다.
// 읽은 값은 이 PC 의 내려받기 폴더에 파일로만 남는다 — 어디로도 보내지 않는다(인터넷 · 클로드 없음).
// 위하고에서는 목록을 누르기만 한다(저장 · 수정 · 삭제 단추는 누르지 않는다). 멈추려면 화면 오른쪽 아래 '멈추기'.
(async () => {
  const LABELS = new Set(/*__LABELS__*/[]);
  if (window.__kafaRun) { console.log("[kafa] 이미 읽는 중입니다. 멈추려면 오른쪽 아래 '멈추기'."); return; }
  window.__kafaRun = true; window.__kafaStop = false;
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const clean = (t) => String(t || "").replace(/[\s*:：]+/g, "");
  const own = (e) => [...e.childNodes].filter((n) => n.nodeType === 3).map((n) => n.textContent).join(" ").trim();
  const cls = (e) => (typeof e.className === "string" ? e.className : "").trim();
  const shown = (e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  let blocked = 0;                     // 다른 주소의 틀(iframe) — 이 콘솔에서 안을 볼 수 없다
  const docs = () => {
    const out = [document];
    let b = 0;
    const walk = (doc) => {
      for (const f of doc.querySelectorAll("iframe, frame")) {
        let inner = null;
        try { inner = f.contentDocument; } catch (e) { inner = null; }
        if (inner && inner.body) { out.push(inner); walk(inner); } else if (f.getBoundingClientRect().width > 200) b++;
      }
    };
    walk(document);
    blocked = b;
    return out;
  };

  // ── 화면 오른쪽 아래 진행 상자 ──
  const box = document.createElement("div");
  box.id = "kafa-x";
  box.style.cssText = "position:fixed;right:16px;bottom:16px;z-index:2147483647;background:#0e6a62;color:#fff;padding:10px 14px;border-radius:10px;font:14px/1.5 sans-serif;box-shadow:0 4px 14px rgba(0,0,0,.25)";
  const msg = document.createElement("span");
  const stop = document.createElement("button");
  stop.textContent = "멈추기";
  stop.style.cssText = "margin-left:12px;border:0;border-radius:6px;padding:3px 10px;cursor:pointer";
  stop.onclick = () => { window.__kafaStop = true; stop.disabled = true; stop.textContent = "멈추는 중…"; };
  box.append(msg, stop);
  document.body.append(box);
  const say = (t) => { msg.textContent = "kafa: " + t; (console.warn || console.log).call(console, "[kafa] " + t); };
  say("시작합니다…");

  // ── 가운데 상세: 칸 이름(LABELS) 옆의 값 ──
  const isLabel = (e) => { const c = clean(own(e)); return c.length > 0 && c.length <= 20 && LABELS.has(c); };
  const labelsIn = (node) => [...node.querySelectorAll("*")].filter((x) => x !== node && isLabel(x)).length + (isLabel(node) ? 1 : 0);
  const radioText = (r) => {
    const doc = r.ownerDocument;
    const lab = (r.id && doc.querySelector(`label[for="${CSS.escape(r.id)}"]`)) || r.closest("label");
    if (lab) return lab.innerText.trim();
    const sib = r.nextSibling;
    return (sib && (sib.textContent || "").trim()) || r.value || "";
  };
  const valOf = (x) => {
    if (x.matches("select")) return ((x.selectedOptions[0] || {}).textContent || "").trim();
    return String(x.value || "").trim();
  };
  const INPUTS = "input:not([type=hidden]):not([type=radio]):not([type=checkbox]):not([type=button]):not([type=submit]), select, textarea";
  // 칸 이름처럼 보이는 것 — 아는 칸 이름이거나, th · label · dt 의 짧은 글(모르는 칸 이름: 홈페이지 · 성별 …)
  const labelish = (e) => {
    if (isLabel(e)) return true;
    if (!e.matches("th, label, dt")) return false;
    if (e.matches("label")) {                    // 라디오 · 체크 상자의 글(수임 · 해지 · 남 …)은 칸 이름이 아니라 고를 것
      const tgt = e.htmlFor ? e.ownerDocument.getElementById(e.htmlFor) : null;
      if (e.querySelector("input") || (tgt && tgt.matches("input[type=radio], input[type=checkbox]"))) return false;
    }
    const t = clean(own(e));
    return !!t && t.length <= 15 && !/\d/.test(t);
  };
  // 목록 쪽(목록 표의 머리줄 포함)의 칸 이름은 상세가 아니다
  let listRoot = null;
  const inList = (e) => !!listRoot && (listRoot.contains(e) || !!(e.closest("table") && e.closest("table").contains(listRoot)));
  const valueNear = (label) => {
    // 칸 이름 다음(문서 순서)의 첫 값 — 입력 칸(나뉜 칸은 이어 붙임) · 고른 라디오 · 글자. 다음 칸 이름을 만나면 거기까지.
    // 찾는 범위는 그 줄(tr) 또는 칸 이름에서 세 겹 위까지.
    const own_inputs = [...label.querySelectorAll(INPUTS + ", input[type=radio]")];
    let scope = label.closest("tr");
    if (!scope) { scope = label; for (let i = 0; i < 3 && scope.parentElement && scope.parentElement.tagName !== "BODY"; i++) scope = scope.parentElement; }
    const after = (n) => { for (let x = n; x && x !== scope; x = x.parentNode) if (x.nextSibling) return x.nextSibling; return null; };
    const nextNode = (n) => n.firstChild || after(n);
    const vals = [];
    let cur = own_inputs.length ? own_inputs[0] : after(label);
    for (let steps = 0; cur && steps < 400; steps++) {
      if (cur.nodeType === 1) {
        if (cur.matches("script, style, button, [role=button]") || cur.id === "kafa-x" || !shown(cur)) { cur = after(cur); continue; }
        if (cur !== own_inputs[0] && labelish(cur)) break;
        if (cur.matches("input[type=radio]")) {
          if (vals.length) break;
          const group = cur.name ? [...scope.querySelectorAll("input[type=radio]")].filter((r) => r.name === cur.name) : [cur];
          const on = group.find((r) => r.checked);
          return on ? radioText(on) : "";
        }
        if (cur.matches(INPUTS)) { vals.push(valOf(cur)); cur = after(cur); continue; }
        cur = nextNode(cur);
        continue;
      }
      if (cur.nodeType === 3) {
        const t = cur.textContent.replace(/\s+/g, " ").trim();
        if (t) {
          if (vals.length) { if (/^[-~/.:()\s]+$/.test(t)) { cur = after(cur); continue; } break; }
          // 글자 값 — 그 글자를 품은 칸(다른 칸 이름이 섞이지 않는 데까지)의 글자 전부
          let cell = cur.parentElement;
          while (cell.parentElement && cell.parentElement !== scope && scope.contains(cell.parentElement)
                 && ![...cell.parentElement.querySelectorAll("*")].some((x) => x !== cell.parentElement && (x === label || x.contains(label) || labelish(x)))) cell = cell.parentElement;
          const copy = cell.cloneNode(true);
          copy.querySelectorAll("button, script, style").forEach((x) => x.remove());
          return (copy.textContent || "").replace(/\s+/g, " ").trim();
        }
      }
      cur = nextNode(cur);
    }
    const got = vals.filter(Boolean);
    return got.length && got.every((v) => /^[\d-]+$/.test(v)) ? got.join("-") : got.join(" ");
  };
  const readDetail = () => {
    const got = {};
    for (const doc of docs()) {
      for (const e of doc.querySelectorAll("th, label, dt, span, div, td, p, strong, li, em, b")) {
        if (e.closest("#kafa-x") || !isLabel(e) || !shown(e) || inList(e)) continue;
        // 목록 오른쪽(가운데 상세)만 — 목록 위의 거르기 칸(구분 · 과세유형 …)은 상세가 아니다
        if (listRoot && listRoot.ownerDocument === e.ownerDocument && e.getBoundingClientRect().left < listRoot.getBoundingClientRect().right - 5) continue;
        const c = clean(own(e));
        if (got[c]) continue;
        const v = valueNear(e);
        if (v) got[c] = v;
        else if (!(c in got)) got[c] = "";
      }
    }
    return got;
  };
  const sig = (d) => JSON.stringify(d);
  // 못 읽었을 때 붙여 보낼 구조 — 태그 · 클래스 · 칸 이름만, 값은 가린다(한글 → 가, 영문 → a, 숫자 → 9)
  const maskT = (t) => String(t || "").replace(/[가-힣]/g, "가").replace(/[A-Za-z]/g, "a").replace(/\d/g, "9").replace(/\s+/g, " ").trim().slice(0, 20);
  const skeleton = (n, depth = 0) => {
    if (depth > 6) return "…";
    const name = n.tagName.toLowerCase() + (cls(n) ? "." + cls(n).split(/\s+/).slice(0, 2).join(".") : "");
    if (n.matches("input, select, textarea")) return `<${name} type=${n.type || ""} len=${String(valOf(n)).length}>`;
    const t = clean(own(n));
    const text = t ? (LABELS.has(t) ? ` "${t}"` : ` [${maskT(own(n))}]`) : "";
    const kids = [...n.children].slice(0, 8).map((k) => skeleton(k, depth + 1)).join(" ");
    return `<${name}${text}${kids ? " " + kids : ""}>`;
  };
  const dumpStructure = () => {
    const out = [];
    for (const doc of docs()) for (const e of doc.querySelectorAll("th, label, dt, span, div, td, p, strong, li, em, b")) {
      if (out.length >= 3 || e.closest("#kafa-x") || !isLabel(e) || !shown(e)) continue;
      let row = e;
      for (let i = 0; i < 3 && row.parentElement && row.parentElement.tagName !== "BODY"; i++) row = row.parentElement;
      out.push(skeleton(row));
    }
    (console.warn || console.log).call(console, "[kafa] 구조(값은 가림) — 이 줄을 복사해 보내 주세요:\n" + out.join("\n"));
  };
  // 읽지 않는 칸의 이름만(값 아님) — kafa 화면에 '가져오지 않은 칸'으로 보여 칸 이름 표(config)를 늘릴 때 쓴다
  const others = new Set();
  const noteOthers = () => {
    for (const doc of docs()) for (const e of doc.querySelectorAll("th, label, dt")) {
      const c = clean(own(e));
      if (c && c.length <= 12 && !/\d/.test(c) && !LABELS.has(c) && !e.closest("#kafa-x") && !e.querySelector("input") && shown(e)) others.add(c);
    }
  };

  // ── 왼쪽 목록: 같은 모양으로 되풀이되는 줄(화면 왼쪽) ──
  let countEl = null;
  const expected = (() => {
    // '139건의 수임기업이 조회되었습니다' — 숫자가 따로 칸에 있어도(<b>139</b>건의 …) 찾게, 짧은 글 중 가장 안쪽 것
    let hit = null;
    for (const doc of docs()) for (const e of doc.querySelectorAll("body *")) {
      const t = (e.textContent || "").replace(/\s+/g, " ").trim();
      if (t.length > 60) continue;
      const m = t.match(/([\d,]+)\s*건.*조회/);
      if (m && (!hit || hit.e.contains(e))) hit = { e, n: Number(m[1].replace(/,/g, "")) };
    }
    if (hit) { countEl = hit.e; return hit.n; }
    return 0;
  })();
  // 단추 · 입력 칸이 든 줄, '저장' · '삭제' 같은 글자의 줄은 목록으로 보지 않는다 — 누르면 안 되는 것
  const ACTION = /^(신규|저장|삭제|수정|등록|추가|엑셀|인쇄|새로고침|조회|검색|닫기|확인|취소|권한|변경|적용|초기화|업로드|다운로드|내보내기|가져오기|설정|도움말|전송|승인|해지)$/;
  // 줄 자체가 단추 · 입력 칸이거나, 줄 안에 입력 칸이 있거나(상세 표), 글자가 '저장' · '삭제' 같은 줄은 목록이 아니다.
  // 줄 안의 작은 단추(즐겨찾기 등)는 있어도 되지만 그것은 누르지 않는다(press 가 단추 밖 글자를 누른다).
  const unsafe = (it) => it.matches("button, input, select, textarea, [role=button]")
    || !!it.querySelector("input:not([type=checkbox]):not([type=radio]), select, textarea")
    || ACTION.test(clean(it.innerText || ""));
  const inControl = (n) => !!n.closest("button, [role=button], input, select, textarea, [contenteditable=true]");
  const signature = (e) => e.tagName + "." + (cls(e).split(/\s+/)[0] || "");     // 고른 줄에 붙는 'on' 같은 뒤쪽 이름은 뺀다
  const depth = (e) => { let d = 0; for (let x = e; x; x = x.parentElement) d++; return d; };
  const near = (e) => {                // '…건의 수임기업이 조회' 글과 얼마나 가까운 묶음인가(공통 조상이 깊을수록)
    if (!countEl || countEl.ownerDocument !== e.ownerDocument) return 0;
    const up = new Set(); for (let x = countEl; x; x = x.parentElement) up.add(x);
    for (let x = e; x; x = x.parentElement) if (up.has(x)) return depth(x);
    return 0;
  };
  const minItems = expected ? Math.min(5, Math.max(2, expected)) : 5;
  const findList = () => {
    let best = null;
    for (const doc of docs()) {
      const width = (doc.defaultView || window).innerWidth;
      for (const e of doc.querySelectorAll("body *")) {
        const kids = [...e.children];
        if (kids.length < minItems || !shown(e) || e.getBoundingClientRect().left > width * 0.45) continue;
        const sig0 = signature(kids[0]);
        const same = kids.filter((k) => signature(k) === sig0 && (k.innerText || "").trim());
        // 단추 · 입력 칸이 든 줄, 칸 이름(사업자등록번호 …)이 든 줄(상세 표), 선택 상자 안은 목록이 아니다
        if (same.length < minItems || same.some(unsafe) || e.closest("select, datalist")) continue;
        // 상세 표는 줄마다 칸 이름이 다르다(사업자등록번호 · 대표자명 …). 목록은 같은 글(대표자 · 구분 …)이 줄마다 되풀이될 뿐이다
        const labs = same.map((k) => [k, ...k.querySelectorAll("*")].filter(isLabel).map((x) => clean(own(x))).join("|")).filter(Boolean);
        if (labs.length >= 3 && new Set(labs).size >= labs.length / 2) continue;
        const score = [near(e), same.length];
        if (!best || score[0] > best.score[0] || (score[0] === best.score[0] && score[1] > best.score[1])) best = { el: e, items: same, score };
      }
    }
    return best;
  };
  const keyOf = (it) => {
    // 줄 안의 글자 조각을 두 칸 띄어 잇는다(이름 · 코드 · 번호가 붙어 버리지 않게)
    const parts = [], walk = it.ownerDocument.createTreeWalker(it, NodeFilter.SHOW_TEXT);
    for (let n = walk.nextNode(); n; n = walk.nextNode()) { const t = n.textContent.replace(/\s+/g, " ").trim(); if (t) parts.push(t); }
    return parts.join("  ");
  };
  const scrollBox = (e) => {
    for (let x = e; x; x = x.parentElement) {
      const st = getComputedStyle(x);
      if (/(auto|scroll)/.test(st.overflowY) && x.scrollHeight > x.clientHeight + 4) return x;
    }
    return null;
  };
  // 줄의 이름 글자(위하고: span.company_name_text) — 누를 곳이자 그 수임처의 이름
  const nameEl = (it) => [...it.querySelectorAll("[class*=company_name_text], [class*=name_text], [class*=company_name], [class*=name]")]
    .find((n) => (n.textContent || "").trim() && !inControl(n) && shown(n)) || null;
  const nameOf = (it) => { const n = nameEl(it); return n ? n.textContent.replace(/\s+/g, " ").trim() : ""; };
  // 상세 맨 위의 수임처 이름(위하고: .company_top_box … strong) — 누른 줄과 같은 수임처가 떴는지 맞춰 본다
  const headName = () => {
    for (const doc of docs()) {
      const h = doc.querySelector(".company_top_box .left_text strong, .company_top_box strong, [class*=company_top] strong");
      if (h) return (h.textContent || "").trim();
    }
    return null;
  };
  const press = (it) => {
    if (unsafe(it)) return false;                // 한 번 더 — 단추 · 입력 칸은 누르지 않는다
    // 사람이 누르듯 — 줄 가운데 좌표에 실제로 있는 요소에, 좌표를 실어 누른다(좌표로 줄을 고르는 표 · 그리드가 있다)
    const doc = it.ownerDocument, view = doc.defaultView || window;
    let r = it.getBoundingClientRect();
    let x = r.left + Math.min(r.width / 2, 60), y = r.top + r.height / 2;
    let target = nameEl(it);
    if (target) { r = target.getBoundingClientRect(); x = r.left + Math.min(r.width / 2, 20); y = r.top + r.height / 2; }
    else target = doc.elementFromPoint(x, y);
    if (!target || !(it === target || it.contains(target)) || inControl(target)) {
      // 그 자리에 단추가 있으면 — 단추 밖의 글자(수임처 이름 등)를 누른다
      target = [...it.querySelectorAll("*")].find((n) => own(n) && !inControl(n) && shown(n)) || it;
      r = target.getBoundingClientRect();
      x = r.left + Math.min(r.width / 2, 20); y = r.top + r.height / 2;
    }
    if (inControl(target)) return false;
    const opts = { bubbles: true, cancelable: true, view, clientX: x, clientY: y, screenX: x, screenY: y, button: 0, buttons: 1 };
    const P = view.PointerEvent || view.MouseEvent, M = view.MouseEvent;
    target.dispatchEvent(new P("pointerover", opts)); target.dispatchEvent(new M("mouseover", opts));
    target.dispatchEvent(new P("pointerdown", { ...opts, pointerId: 1, isPrimary: true }));
    target.dispatchEvent(new M("mousedown", opts));
    if (target.focus) try { target.focus({ preventScroll: true }); } catch (e) { /* 그대로 */ }
    target.dispatchEvent(new P("pointerup", { ...opts, buttons: 0, pointerId: 1, isPrimary: true }));
    target.dispatchEvent(new M("mouseup", { ...opts, buttons: 0 }));
    target.dispatchEvent(new M("click", { ...opts, buttons: 0 }));
    return true;
  };
  // 상세가 다 그려질 때까지 — 앞 수임처와 달라지고, 값이 하나라도 있고, 0.9초 동안 그대로이고,
  // 상세에 이름 칸이 있으면 그 이름이 누른 줄의 글자에 들어 있을 때. (비웠다가 다시 채우는 화면에서 앞 수임처 값이 섞이지 않게)
  const NAME_LABELS = ["수임기업명", "수임처명", "회사명", "기업명", "상호", "상호명"];
  const bare = (t) => clean(t).replace(/\(주\)|㈜|주식회사|\[[^\]]*\]|\([^)]*\)/g, "");
  const ready = (d, item, name) => {
    if (!Object.values(d).some(Boolean)) return false;
    const head = headName();
    if (name && head !== null) {                 // 상세 제목이 누른 줄의 이름과 같아야 — 앞 수임처가 아직 떠 있으면 기다린다
      const a = bare(head), b = bare(name);
      if (!a || !b || !(a.includes(b.slice(0, 8)) || b.includes(a.slice(0, 8)))) return false;
    }
    const nm = NAME_LABELS.map((k) => d[k]).find(Boolean);
    return !nm || clean(item).includes(clean(nm).replace(/\(주\)|㈜|주식회사/g, "").slice(0, 6));
  };
  const waitChange = async (before, item, name) => {
    let last = null, since = 0;
    for (let i = 0; i < 70; i++) {               // 10초까지
      await sleep(150);
      const d = readDetail(), s = sig(d);
      if (s === last) since += 150; else { since = 0; last = s; }
      if (s !== before && since >= 900 && ready(d, item, name)) return { d, changed: true };
    }
    return { d: readDetail(), changed: false };
  };

  const done = new Map();
  let missed = 0;
  try {
    const first = findList();
    if (!first) {
      say(blocked && !countEl
        ? "위하고 화면이 다른 주소의 틀 안에 있어 이 콘솔에서는 목록이 안 보입니다. 콘솔 위쪽의 'top' 을 눌러 위하고 화면(wehago 가 들어간 이름)을 고른 뒤 다시 붙여넣으세요."
        : `왼쪽 수임처 목록을 찾지 못했습니다(${countEl ? "'…건 조회' 글은 찾음" : "'…건 조회' 글도 못 찾음"}). 수임처관리 화면이 열려 있는지 확인해 주세요.`);
      if (countEl) {                             // '…건 조회' 글 둘레의 구조(값은 가림) — 보내 주면 목록 찾기를 맞춘다
        let up = countEl;
        for (let i = 0; i < 4 && up.parentElement && up.parentElement.tagName !== "BODY"; i++) up = up.parentElement;
        (console.warn || console.log).call(console, "[kafa] 목록 둘레 구조(값은 가림) — 이 줄을 복사해 보내 주세요:\n" + skeleton(up).slice(0, 4000));
      }
      return;
    }
    if (!Object.keys(readDetail()).length) say("가운데 상세의 칸 이름을 아직 못 찾았습니다 — 첫 수임처를 눌러 보고 다시 봅니다…");
    let still = 0, stale = 0, listEl = first.el, listSig = signature(first.items[0]);
    listRoot = listEl;
    const tried = new Set();                     // 눌렀지만 상세를 못 읽은 줄 — 다시 누르지 않고, 앞 수임처 값으로 채우지도 않는다
    while (!window.__kafaStop) {
      // 처음 고른 목록만 누른다 — 다시 그려져 바뀌었으면 같은 모양의 목록을 다시 찾는다
      let list = listEl.isConnected ? { el: listEl, items: [...listEl.children].filter((k) => signature(k) === listSig && (k.innerText || "").trim()) } : findList();
      if (!list || !list.items.length) break;
      listEl = list.el;
      const next = list.items.find((it) => !done.has(keyOf(it)) && !tried.has(keyOf(it)));
      if (!next) {
        if (expected && done.size >= expected) break;
        const sc = scrollBox(list.el);
        if (!sc) break;
        const top = sc.scrollTop;
        sc.scrollTop = top + Math.max(40, sc.clientHeight * 0.8);
        await sleep(500);
        if (sc.scrollTop === top) { if (++stale >= 2) break; } else stale = 0;
        continue;
      }
      next.scrollIntoView({ block: "nearest" });
      const before = sig(readDetail());
      if (!press(next)) { say("목록 줄에 단추가 들어 있어 누르지 않았습니다 — 멈췄습니다."); break; }
      const nm = nameOf(next);
      let { d, changed } = await waitChange(before, keyOf(next), nm);
      if (!changed && done.size === 0 && tried.size === 0 && ready(d, keyOf(next), nm)) changed = true;   // 처음 줄은 이미 골라 둔 것일 수 있다
      if (!changed) { still++; missed++; tried.add(keyOf(next)); } else still = 0;
      if (still >= 3) {
        const empty = !done.size || [...done.values()].every((r) => !Object.values(r.labels).some(Boolean));
        say(empty ? "칸 이름은 찾았는데 값을 하나도 읽지 못했습니다 — 멈췄습니다. 콘솔의 '구조' 줄을 복사해 보내 주세요."
                  : "목록을 눌러도 가운데 상세가 바뀌지 않습니다 — 멈췄습니다. 화면을 확인해 주세요.");
        if (empty) dumpStructure();
        else (console.warn || console.log).call(console, "[kafa] 목록 구조(값은 가림) — 이 줄을 복사해 보내 주세요:\n"
          + skeleton(listEl.parentElement || listEl).slice(0, 3000));
        break;
      }
      if (!Object.keys(d).length && done.size === 0) { say("가운데 상세에서 아는 칸 이름을 하나도 찾지 못했습니다 — 멈췄습니다."); break; }
      if (!changed) continue;
      done.set(keyOf(next), { item: keyOf(next).slice(0, 160), name: nm.slice(0, 80), labels: d });
      if (done.size <= 3) noteOthers();
      say(`${done.size}${expected ? " / " + expected : ""}곳 읽음${missed ? ` (못 읽은 곳 ${missed})` : ""}`);
    }
  } finally {
    window.__kafaRun = false;
    const anyValue = [...done.values()].some((r) => Object.values(r.labels).some(Boolean));
    if (done.size && anyValue) {
      const now = new Date();
      const ymd = now.getFullYear() + String(now.getMonth() + 1).padStart(2, "0") + String(now.getDate()).padStart(2, "0");
      const data = { source: "kafa-wehago-clients", version: 1, expected, read: done.size, missed, stopped: !!window.__kafaStop,
        other_labels: [...others].slice(0, 60), records: [...done.values()] };
      const a = document.createElement("a");
      a.href = URL.createObjectURL(new Blob([JSON.stringify(data)], { type: "application/json" }));
      a.download = `위하고_수임처정보_${ymd}.json`;
      document.body.append(a); a.click(); a.remove();
      const filled = {};
      for (const r of done.values()) for (const [k, v] of Object.entries(r.labels)) if (v) filled[k] = (filled[k] || 0) + 1;
      say(`${done.size}${expected ? " / " + expected : ""}곳을 읽어 파일로 내려받았습니다 — kafa 에서 가져온 뒤 그 파일은 지우세요(주민번호가 들어 있습니다).`);
      console.log("[kafa] 칸마다 값이 있던 수임처 수:", filled);
    }
    // 상자는 닫기를 누를 때까지 둔다(멈춘 까닭을 놓치지 않게)
    stop.disabled = false;
    stop.textContent = "닫기";
    stop.onclick = () => box.remove();
  }
})();
