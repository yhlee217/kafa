// kafa — 위하고 '수임처정보 : 수임처관리' 화면이 이미 들고 있는 수임처 목록 데이터를 **한 번에** 읽어 파일로 내려받는다.
// kafa 화면(수임처 관리 › 위하고에서 가져오기)에서 복사해 위하고 화면의 F12 › Console 에 붙여넣는다.
// 카드를 누르지 않는다(목록이 다 안 불려 있으면 목록 스크롤만 내린다). 읽은 값은 이 PC 의 내려받기 폴더에 파일로만 남는다 —
// 어디로도 보내지 않는다(인터넷 · 클로드 없음). 콘솔에는 건수만 나온다.
(async () => {
  const KEYS = /*__DATA_KEYS__*/[];
  if (window.__kafaRun) { console.warn("[kafa] 이미 읽는 중입니다."); return; }
  window.__kafaRun = true;
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  const box = document.createElement("div");
  box.id = "kafa-x";
  box.style.cssText = "position:fixed;right:16px;bottom:16px;z-index:2147483647;background:#0e6a62;color:#fff;padding:10px 14px;border-radius:10px;font:14px/1.5 sans-serif;box-shadow:0 4px 14px rgba(0,0,0,.25)";
  const msg = document.createElement("span");
  const close = document.createElement("button");
  close.textContent = "닫기";
  close.style.cssText = "margin-left:12px;border:0;border-radius:6px;padding:3px 10px;cursor:pointer";
  close.onclick = () => box.remove();
  box.append(msg, close);
  document.body.append(box);
  const say = (t) => { msg.textContent = "kafa: " + t; (console.warn || console.log).call(console, "[kafa] " + t); };

  // 수임처 목록을 그리는 화면 부품의 상태(cardInfoData) — 카드 요소에 붙은 화면 데이터에서 찾는다
  const docs = () => {
    const out = [document];
    for (const f of document.querySelectorAll("iframe")) { try { if (f.contentDocument && f.contentDocument.body) out.push(f.contentDocument); } catch (e) { /* 다른 곳 */ } }
    return out;
  };
  const cards = () => docs().flatMap((d) => [...d.querySelectorAll("a.acceptance_card")]);
  const stateOf = (el) => {
    const key = Object.keys(el).find((k) => k.startsWith("__reactInternalInstance$") || k.startsWith("__reactFiber$"));
    if (!key) return null;
    let inst = el[key];
    for (let i = 0; inst && i < 20; i++) {
      const owner = inst._currentElement && inst._currentElement._owner;          // React 15
      const st = (owner && owner._instance && owner._instance.state) || (inst.stateNode && inst.stateNode.state);   // 16+
      if (st && st.cardInfoData) return st;
      inst = inst.return || (owner && owner !== inst ? owner : null) || inst._hostParent;
    }
    return null;
  };
  const findState = () => { for (const c of cards()) { const st = stateOf(c); if (st) return st; } return null; };
  const listOf = (st) => {
    const d = st && st.cardInfoData;
    if (!d) return [];
    return Array.isArray(d) ? d.filter(Boolean) : Object.keys(d).sort((a, b) => a - b).map((k) => d[k]).filter(Boolean);
  };
  const expectedCount = (st) => {
    for (const doc of docs()) for (const e of doc.querySelectorAll("body *")) {
      const t = (e.textContent || "").replace(/\s+/g, " ").trim();
      if (t.length > 60) continue;
      const m = t.match(/([\d,]+)\s*건.*조회/);
      if (m) return Number(m[1].replace(/,/g, ""));
    }
    return Number(st && st.total) || 0;
  };

  try {
    let st = findState();
    if (!st) {
      say("수임처 목록의 화면 데이터를 찾지 못했습니다. 위하고 '수임처정보 : 수임처관리' 화면에서, 목록이 보이는 상태로 붙여넣어 주세요.");
      return;
    }
    const expected = expectedCount(st);
    // 목록을 다 안 불렀으면 — 목록 스크롤만 내려 더 불러온다(카드는 누르지 않는다)
    const scroller = (() => {
      for (let x = cards()[0]; x; x = x.parentElement) {
        const s = getComputedStyle(x);
        if (/(auto|scroll)/.test(s.overflowY) && x.scrollHeight > x.clientHeight + 4) return x;
      }
      return null;
    })();
    let last = -1, same = 0;
    while (expected && listOf(st).length < expected && scroller && same < 4) {
      scroller.scrollTop = scroller.scrollHeight;
      await sleep(700);
      st = findState() || st;
      const n = listOf(st).length;
      say(`목록 불러오는 중… ${n} / ${expected}곳`);
      if (n === last) same++; else { same = 0; last = n; }
    }
    const list = listOf(st);
    // 개인 · 법인 — 카드에 보이는 글(법인/개인)과 데이터의 yn_private 값을 맞춰 본다(값의 뜻을 짐작하지 않는다)
    const kindOf = {};
    let kindBad = false;
    for (const c of cards()) {
      const i = Number(c.id);
      const t = ((c.querySelector("[class*=company_kind]") || {}).textContent || "").trim();
      const d = Number.isInteger(i) ? list[i] : null;
      if (!d || !t || d.yn_private === undefined) continue;
      const v = String(d.yn_private);
      if (kindOf[v] && kindOf[v] !== t) kindBad = true;
      kindOf[v] = t;
    }
    const records = list.map((d) => {
      const data = {};
      for (const k of KEYS) if (d[k] !== undefined && d[k] !== null && String(d[k]).trim() !== "") data[k] = String(d[k]).trim();
      if (!kindBad && d.yn_private !== undefined && kindOf[String(d.yn_private)]) data.__kind = kindOf[String(d.yn_private)];
      return { name: String(d.nm_krcom || "").trim(), data };
    });
    if (!records.length) { say("수임처 목록 데이터가 비어 있습니다 — 목록이 보이는 상태에서 다시 붙여넣어 주세요."); return; }
    const now = new Date();
    const ymd = now.getFullYear() + String(now.getMonth() + 1).padStart(2, "0") + String(now.getDate()).padStart(2, "0");
    const out = { source: "kafa-wehago-clients", version: 2, expected, read: records.length, records };
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([JSON.stringify(out)], { type: "application/json" }));
    a.download = `위하고_수임처정보_${ymd}.json`;
    document.body.append(a); a.click(); a.remove();
    say(`${records.length}${expected ? " / " + expected : ""}곳을 읽어 파일로 내려받았습니다 — kafa 에서 가져온 뒤 그 파일은 지우세요.`
      + (expected && records.length < expected ? " (목록을 다 못 불렀습니다 — 목록을 끝까지 내린 뒤 다시 붙여넣으면 됩니다)" : ""));
  } finally {
    window.__kafaRun = false;
  }
})();
