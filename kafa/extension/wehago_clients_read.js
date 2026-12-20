// kafa — 위하고 '수임처정보 : 수임처관리' 화면이 이미 들고 있는 수임처 목록 데이터를 **한 번에** 읽는다(카드를 누르지 않는다 —
// 목록이 다 안 불려 있으면 목록 스크롤만 내린다). 엔진 하나를 두 길로 쓴다:
//   가. 콘솔 — kafa 화면(관리 › 수임처 › 위하고에서 가져오기)에서 복사해 위하고 화면 F12 › Console 에 붙여 넣는다(kafa 가 BOOT 를
//      console 로 바꾸고 칸 이름을 넣어 준다). 읽은 값은 이 PC 의 내려받기 폴더에 파일로만 남는다.
//   나. kafa 도우미(Edge 확장) — 이 파일 그대로를 MAIN world 로 넣는다(BOOT 기본값 listen). 도우미가 kafa 창에서 받은 칸 이름으로 부르면
//      파일을 만들지 않고 읽은 것을 돌려준다(확장 → kafa 창 → kafa — 2026-12-20 사용자: 기초정보 채우기를 도우미로).
// 어디로도 보내지 않는다(인터넷 · 클로드 없음). 콘솔에는 건수만 나온다.
// 이 파일을 고치면 kafa/extension/wehago_clients_read.js 에도 같은 것을 둔다(tests/test_wehago_clients.py 가 같은지 본다).
(() => {
  const BOOT = /*KAFA_BOOT*/{"mode": "listen"}/*KAFA_BOOT_END*/;
  const KEYS0 = /*__DATA_KEYS__*/[];
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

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

  // 읽기 — {ok, out:{source, version, expected, read, records}} 또는 {ok:false, error}. say 는 진행 글(값 없음)
  async function readClients(KEYS, say) {
    let st = findState();
    if (!st) return { ok: false, reason: "nolist", error: "수임처 목록의 화면 데이터를 찾지 못했습니다 — 위하고 '수임처정보 : 수임처관리' 화면에서 목록이 보이는 상태로 다시" };
    const expected = expectedCount(st);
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
    if (!records.length) return { ok: false, reason: "empty", error: "수임처 목록 데이터가 비어 있습니다 — 목록이 보이는 상태에서 다시" };
    return { ok: true, out: { source: "kafa-wehago-clients", version: 2, expected, read: records.length, records } };
  }

  if (BOOT.mode === "listen") {
    // 도우미(확장)의 MAIN world — 확장 쪽(ISOLATED)이 보낸 요청에만, 파일 없이 결과를 글자로 돌려준다(두 world 사이)
    if (window.__kafaClientsListen) return;
    window.__kafaClientsListen = true;
    window.addEventListener("kafa-clients-read", async (e) => {
      let req = null;
      try { req = JSON.parse(String(e.detail || "")); } catch (x) { return; }
      if (!req || !req.id || !Array.isArray(req.keys)) return;
      let res;
      try {
        const r = await readClients(req.keys.map(String), () => {});
        res = r.ok ? { ok: true, text: JSON.stringify(r.out), read: r.out.read, expected: r.out.expected } : r;
      } catch (x) { res = { ok: false, reason: "error", error: "수임처 목록을 읽다 멈췄습니다 — 위하고 화면을 새로 고친 뒤 다시" }; }
      window.dispatchEvent(new CustomEvent("kafa-clients-result", { detail: JSON.stringify({ id: req.id, out: res }) }));
    });
    return;
  }

  // 콘솔 — 화면 오른쪽 아래에 진행을 보이고, 읽은 것을 파일로 내려받는다
  (async () => {
    if (window.__kafaRun) { console.warn("[kafa] 이미 읽는 중입니다."); return; }
    window.__kafaRun = true;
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
    try {
      const r = await readClients(KEYS0, say);
      if (!r.ok) { say(r.error); return; }
      const out = r.out;
      const now = new Date();
      const ymd = now.getFullYear() + String(now.getMonth() + 1).padStart(2, "0") + String(now.getDate()).padStart(2, "0");
      const a = document.createElement("a");
      a.href = URL.createObjectURL(new Blob([JSON.stringify(out)], { type: "application/json" }));
      a.download = `위하고_수임처정보_${ymd}.json`;
      document.body.append(a); a.click(); a.remove();
      say(`${out.read}${out.expected ? " / " + out.expected : ""}곳을 읽어 파일로 내려받았습니다 — kafa 에서 가져온 뒤 그 파일은 지우세요.`
        + (out.expected && out.read < out.expected ? " (목록을 다 못 불렀습니다 — 목록을 끝까지 내린 뒤 다시 붙여넣으면 됩니다)" : ""));
    } finally {
      window.__kafaRun = false;
    }
  })();
})();
