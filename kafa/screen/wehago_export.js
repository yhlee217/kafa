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
  const docs = () => {
    const out = [document];
    for (const f of document.querySelectorAll("iframe")) { try { if (f.contentDocument && f.contentDocument.body) out.push(f.contentDocument); } catch (e) { /* 다른 곳 화면 */ } }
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
  const say = (t) => { msg.textContent = "kafa: " + t; console.log("[kafa] " + t); };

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
  const valueNear = (label) => {
    // 칸 이름에서 위로 올라가며, 다른 칸 이름이 섞이지 않는 가장 큰 묶음 안의 입력 칸(없으면 글자)
    let best = null;
    for (let node = label.parentElement, hops = 0; node && hops < 5 && node.tagName !== "BODY"; node = node.parentElement, hops++) {
      if (labelsIn(node) > 1) break;
      best = node;
      const radios = [...node.querySelectorAll("input[type=radio]")];
      if (radios.length) { const on = radios.find((r) => r.checked); return on ? radioText(on) : ""; }
      const inputs = [...node.querySelectorAll("input:not([type=hidden]):not([type=radio]):not([type=checkbox]):not([type=button]), select, textarea")].filter(shown);
      if (inputs.length) {
        const vals = inputs.map(valOf).filter(Boolean);
        return vals.every((v) => /^[\d-]+$/.test(v)) ? vals.join("-") : vals.join(" ");
      }
    }
    if (!best) return null;
    const copy = best.cloneNode(true);
    copy.querySelectorAll("button, script, style").forEach((x) => x.remove());
    for (const x of copy.querySelectorAll("*")) if (isLabel(x)) x.remove();
    return (copy.textContent || "").replace(/\s+/g, " ").trim();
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
  // 읽지 않는 칸의 이름만(값 아님) — kafa 화면에 '가져오지 않은 칸'으로 보여 칸 이름 표(config)를 늘릴 때 쓴다
  const others = new Set();
  const noteOthers = () => {
    for (const doc of docs()) for (const e of doc.querySelectorAll("th, label, dt")) {
      const c = clean(own(e));
      if (c && c.length <= 12 && !/\d/.test(c) && !LABELS.has(c) && !e.closest("#kafa-x") && !e.querySelector("input") && shown(e)) others.add(c);
    }
  };

  // ── 왼쪽 목록: 같은 모양으로 되풀이되는 줄(화면 왼쪽) ──
  const expected = (() => {
    for (const doc of docs()) for (const e of doc.querySelectorAll("body *")) {
      const m = own(e).match(/([\d,]+)\s*건.*조회/);
      if (m) return Number(m[1].replace(/,/g, ""));
    }
    return 0;
  })();
  const signature = (e) => e.tagName + "." + cls(e);
  const findList = () => {
    let best = null;
    for (const doc of docs()) {
      const width = (doc.defaultView || window).innerWidth;
      for (const e of doc.querySelectorAll("body *")) {
        const kids = [...e.children];
        if (kids.length < 5 || !shown(e) || e.getBoundingClientRect().left > width * 0.45) continue;
        const sig0 = signature(kids[0]);
        const same = kids.filter((k) => signature(k) === sig0 && (k.innerText || "").trim());
        if (same.length >= 5 && (!best || same.length > best.items.length)) best = { el: e, items: same };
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
    const target = [...it.querySelectorAll("*")].find((x) => own(x)) || it;
    for (const type of ["pointerdown", "mousedown", "pointerup", "mouseup", "click"]) {
      const Ev = type.startsWith("pointer") && window.PointerEvent ? PointerEvent : MouseEvent;
      target.dispatchEvent(new Ev(type, { bubbles: true, cancelable: true, view: window }));
    }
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
    if (!first) { say("왼쪽 수임처 목록을 찾지 못했습니다. 수임처관리 화면이 열려 있는지 확인해 주세요."); return; }
    if (!Object.keys(readDetail()).length) say("가운데 상세의 칸 이름을 아직 못 찾았습니다 — 첫 수임처를 눌러 보고 다시 봅니다…");
    let still = 0, stale = 0;
    while (!window.__kafaStop) {
      const list = findList();
      if (!list) break;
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
      press(next);
      const { d, changed } = await waitChange(before);
      if (!changed && done.size > 0) still++; else still = 0;
      if (still >= 3) { say("목록을 눌러도 가운데 상세가 바뀌지 않습니다 — 멈췄습니다. 화면을 확인해 주세요."); break; }
      if (!Object.keys(d).length && done.size === 0) { say("가운데 상세에서 아는 칸 이름을 하나도 찾지 못했습니다 — 멈췄습니다."); break; }
      done.set(keyOf(next), { item: keyOf(next).slice(0, 160), labels: d });
      if (done.size <= 3) noteOthers();
      say(`${done.size}${expected ? " / " + expected : ""}곳 읽음`);
    }
  } finally {
    window.__kafaRun = false;
    if (done.size) {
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
      say(`${done.size}${expected ? " / " + expected : ""}곳을 읽어 파일로 내려받았습니다 — kafa 에서 그 파일을 고르세요.`);
      console.log("[kafa] 칸마다 값이 있던 수임처 수:", filled);
    }
    stop.remove();
    setTimeout(() => box.remove(), 15000);
  }
})();
