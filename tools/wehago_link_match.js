// 위하고 자동전표처리 바로가기 주소의 cno · code 가 수임처관리 화면 데이터의 어느 칸인지 맞춰 보는 조각(값은 보이지 않는다).
// 쓰는 법: 수임처관리에서 그 수임처 카드를 눌러 골라 둔 뒤 F12 › Console 에 붙여넣고 Enter → 뜨는 칸에 그 수임처의
//   자동전표처리 주소(…ScrapingBoard?wehagoT&cno=…&code=…)를 붙여넣는다. '맞는 칸 이름'만 나온다.
(() => {
  const url = prompt("고른 수임처의 자동전표처리 주소를 붙여넣으세요");
  if (!url) return;
  const q = new URLSearchParams((url.split("?")[1] || "").replace(/#.*/, ""));
  const want = { cno: q.get("cno"), code: q.get("code") };
  const card = document.querySelector("li.is_linkbtn.selected a.acceptance_card") || document.querySelector("li.is_linkbtn a.acceptance_card");
  const key = card && Object.keys(card).find((k) => k.startsWith("__reactInternalInstance$"));
  const owner = key && card[key]._currentElement && card[key]._currentElement._owner;
  const st = owner && owner._instance && owner._instance.state;
  const data = st && st.selectCareData;
  if (!data) { console.warn("[kafa] 고른 수임처의 화면 데이터를 못 찾았습니다 — 수임처관리에서 카드를 눌러 고른 뒤 다시 해 주세요."); return; }
  const out = {};
  for (const [name, v] of Object.entries(want)) {
    out[name] = v ? Object.keys(data).filter((k) => data[k] !== null && data[k] !== undefined && String(data[k]) === String(v)) : [];
  }
  const sameName = data.nm_krcom && decodeURIComponent(q.get("nm_krcom") || "").replace(/\s+/g, "") === String(data.nm_krcom).replace(/\s+/g, "");
  const text = `[kafa] 주소 cno = 데이터 칸 ${JSON.stringify(out.cno)} · 주소 code = 데이터 칸 ${JSON.stringify(out.code)} · 주소의 이름과 고른 수임처 ${sameName ? "같음" : "다름(다른 수임처를 고른 것 같습니다)"}`;
  try { copy(text); } catch (e) { /* 그대로 */ }
  console.warn(text);
})();
