// 위하고 '수임처정보 : 수임처관리'의 카드(왼쪽 목록) 한 장에 붙은 화면 데이터의 **칸 이름만** 보는 조사 조각(값은 가린다).
// 자동전표처리 바로가기 주소(…/tedge/#/taxagent/ScrapingBoard?wehagoT&cno=…&code=…&nm_krcom=…)의 cno · code 가
// 카드 데이터의 어느 칸에 있는지 찾으려는 것이다. F12 › Console 에 붙여넣고 Enter → 결과가 클립보드에(화면에도).
// 값은 모두 가린다: 숫자 → 9, 한글 → 가, 영문 → a. 칸 이름(영문 키)과 값의 길이만 보인다.
(() => {
  const mask = (v) => String(v).replace(/[가-힣]/g, "가").replace(/[A-Za-z]/g, "a").replace(/\d/g, "9").slice(0, 24);
  const card = document.querySelector("li.is_linkbtn a.acceptance_card") || document.querySelector("[class*=acceptance_card]")
    || document.querySelector("li.is_linkbtn");
  if (!card) { console.warn("[kafa] 카드를 못 찾았습니다 — 수임처관리 화면에서 붙여넣어 주세요."); return; }
  const out = { react: "", found: [] };
  const seen = new WeakSet();
  const walk = (obj, path, depth) => {
    if (!obj || typeof obj !== "object" || depth > 3 || seen.has(obj) || out.found.length > 300) return;
    seen.add(obj);
    for (const k of Object.keys(obj).slice(0, 80)) {
      if (k === "children" || k.startsWith("_") || k === "$$typeof") continue;
      let v;
      try { v = obj[k]; } catch (e) { continue; }
      if (v === null || v === undefined) continue;
      if (typeof v === "function") continue;
      if (typeof v === "object") {
        if (v.nodeType || v === window) continue;
        walk(v, path + "." + k, depth + 1);
      } else {
        out.found.push(`${path}.${k} = ${typeof v === "number" ? "num:" : ""}${mask(v)}`);
      }
    }
  };
  for (let node = card, hops = 0; node && hops < 4; node = node.parentElement, hops++) {
    const key = Object.keys(node).find((k) => k.startsWith("__reactInternalInstance$") || k.startsWith("__reactFiber$"));
    if (!key) continue;
    out.react = key.split("$")[0];
    let inst = node[key];
    // React 15: _currentElement.props / _currentElement._owner._instance.props(+state) · React 16+: memoizedProps / return
    for (let i = 0; inst && i < 8; i++) {
      const props = inst.memoizedProps || (inst._currentElement && inst._currentElement.props);
      if (props) walk(props, `[${hops}:${i}]props`, 0);
      const owner = inst._currentElement && inst._currentElement._owner;
      if (owner && owner._instance) {
        walk(owner._instance.props, `[${hops}:${i}]owner.props`, 0);
        walk(owner._instance.state, `[${hops}:${i}]owner.state`, 0);
      }
      inst = inst.return || inst._hostParent || (owner && owner !== inst ? owner : null);
    }
    break;
  }
  const text = JSON.stringify(out, null, 1);
  try { copy(text); console.warn("[kafa] 칸 이름 목록(값은 가림)을 클립보드에 복사했습니다 — 훑어보고 보내 주세요."); } catch (e) { /* 그대로 */ }
  console.warn(text);
})();
