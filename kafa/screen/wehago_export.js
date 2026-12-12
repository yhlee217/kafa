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
  // 묶음들 안의 값 — 고른 라디오 > 입력 칸 > 글자(칸 이름 · 단추 글자는 뺀다). 없으면 null
  const fromNodes = (nodes, withText) => {
    const radios = nodes.flatMap((n) => [...(n.matches("input[type=radio]") ? [n] : n.querySelectorAll("input[type=radio]"))]);
    if (radios.length) { const on = radios.find((r) => r.checked); return on ? radioText(on) : ""; }
    const inputs = nodes.flatMap((n) => [...(n.matches(INPUTS) ? [n] : n.querySelectorAll(INPUTS))]).filter(shown);
    if (inputs.length) {
      const vals = inputs.map(valOf).filter(Boolean);
      return vals.length && vals.every((v) => /^[\d-]+$/.test(v)) ? vals.join("-") : vals.join(" ");
    }
    if (!withText) return null;
    const text = nodes.map((n) => {
      const copy = n.cloneNode(true);
      copy.querySelectorAll("button, script, style").forEach((x) => x.remove());
      for (const x of copy.querySelectorAll("*")) if (isLabel(x)) x.remove();
      return isLabel(copy) ? "" : (copy.textContent || "");
    }).join(" ").replace(/\s+/g, " ").trim();
    return text;
  };
  const valueNear = (label) => {
    // 칸 이름에서 위로 올라간다. 다른 칸 이름이 섞이지 않는 묶음에 입력 칸이 있으면 그 값.
    // 칸 이름이 여럿 든 줄(사업자등록번호 | 값 | 법인등록번호 | 값)에 닿으면 — 내 칸 다음 형제들 중 다음 칸 이름 전까지가 내 값.
    let cell = label, best = null;
    for (let node = label.parentElement, hops = 0; node && hops < 6 && node.tagName !== "BODY"; cell = node, node = node.parentElement, hops++) {
      if (labelsIn(node) > 1) {
        const sibs = [];
        for (let x = cell.nextElementSibling; x && labelsIn(x) === 0; x = x.nextElementSibling) sibs.push(x);
        if (sibs.length) return fromNodes(sibs, true);
        break;
      }
      best = node;
      const v = fromNodes([node], false);
      if (v !== null) return v;
    }
    return best ? fromNodes([best], true) : null;
  };
  const readDetail = () => {
    const got = {};
    for (const doc of docs()) {
      for (const e of doc.querySelectorAll("th, label, dt, span, div, td, p, strong, li, em, b")) {
        if (e.closest("#kafa-x") || !isLabel(e) || !shown(e)) continue;
        const c = clean(own(e));
        if (got[c]) continue;
        const v = valueNear(e);
        if (v !== null && v !== "") got[c] = v;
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
  const CONTROL = "button, input, select, textarea, [role=button], a[href]:not([href^='#']):not([href^='javascript'])";
  const unsafe = (it) => it.matches(CONTROL) || !!it.querySelector(CONTROL) || ACTION.test(clean(it.innerText || ""));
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
        if (same.length < minItems || same.some(unsafe)) continue;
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
  const press = (it) => {
    if (unsafe(it)) return false;                // 한 번 더 — 단추 · 입력 칸은 누르지 않는다
    const target = [...it.querySelectorAll("*")].find((x) => own(x)) || it;
    for (const type of ["pointerdown", "mousedown", "pointerup", "mouseup", "click"]) {
      const Ev = type.startsWith("pointer") && window.PointerEvent ? PointerEvent : MouseEvent;
      target.dispatchEvent(new Ev(type, { bubbles: true, cancelable: true, view: window }));
    }
    return true;
  };
  const waitChange = async (before) => {
    let last = null;
    for (let i = 0; i < 40; i++) {               // 6초까지
      await sleep(150);
      const d = readDetail(), s = sig(d);
      if (s !== before && s === last) return { d, changed: true };
      last = s;
    }
    return { d: readDetail(), changed: false };
  };

  const done = new Map();
  try {
    const first = findList();
    if (!first) {
      say(blocked && !countEl
        ? "위하고 화면이 다른 주소의 틀 안에 있어 이 콘솔에서는 목록이 안 보입니다. 콘솔 위쪽의 'top' 을 눌러 위하고 화면(wehago 가 들어간 이름)을 고른 뒤 다시 붙여넣으세요."
        : `왼쪽 수임처 목록을 찾지 못했습니다(${countEl ? "'…건 조회' 글은 찾음" : "'…건 조회' 글도 못 찾음"}). 수임처관리 화면이 열려 있는지 확인해 주세요.`);
      return;
    }
    if (!Object.keys(readDetail()).length) say("가운데 상세의 칸 이름을 아직 못 찾았습니다 — 첫 수임처를 눌러 보고 다시 봅니다…");
    let still = 0, stale = 0, listEl = first.el, listSig = signature(first.items[0]);
    while (!window.__kafaStop) {
      // 처음 고른 목록만 누른다 — 다시 그려져 바뀌었으면 같은 모양의 목록을 다시 찾는다
      let list = listEl.isConnected ? { el: listEl, items: [...listEl.children].filter((k) => signature(k) === listSig && (k.innerText || "").trim()) } : findList();
      if (!list || !list.items.length) break;
      listEl = list.el;
      const next = list.items.find((it) => !done.has(keyOf(it)));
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
      const { d, changed } = await waitChange(before);
      if (!changed && done.size > 0) still++; else still = 0;
      if (still >= 3) {
        const empty = [...done.values()].every((r) => !Object.values(r.labels).some(Boolean));
        say(empty ? "칸 이름은 찾았는데 값을 하나도 읽지 못했습니다 — 멈췄습니다. 콘솔의 '구조' 줄을 복사해 보내 주세요."
                  : "목록을 눌러도 가운데 상세가 바뀌지 않습니다 — 멈췄습니다. 화면을 확인해 주세요.");
        if (empty) dumpStructure();
        break;
      }
      if (!Object.keys(d).length && done.size === 0) { say("가운데 상세에서 아는 칸 이름을 하나도 찾지 못했습니다 — 멈췄습니다."); break; }
      done.set(keyOf(next), { item: keyOf(next).slice(0, 160), labels: d });
      if (done.size <= 3) noteOthers();
      say(`${done.size}${expected ? " / " + expected : ""}곳 읽음`);
    }
  } finally {
    window.__kafaRun = false;
    const anyValue = [...done.values()].some((r) => Object.values(r.labels).some(Boolean));
    if (done.size && anyValue) {
      const now = new Date();
      const ymd = now.getFullYear() + String(now.getMonth() + 1).padStart(2, "0") + String(now.getDate()).padStart(2, "0");
      const data = { source: "kafa-wehago-clients", version: 1, expected, read: done.size, stopped: !!window.__kafaStop,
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
