// kafa 도우미 — 서비스 워커. 위하고 탭(wehago_relay.js)과 kafa 창(kafa_page.js) 사이를 chrome.runtime 메시지로 잇는다.
// 네트워크를 쓰지 않는다. 기억하는 것은 탭 번호와 칸 이름(cfg)뿐 — 읽은 표(거래처 · 금액)는 저장하지 않고 지나가기만 한다.
const ORDER = ['unsaved', 'filtered', 'notlist', 'company', 'error', 'nogrid', 'origin', 'notab'];   // 탭마다 실패하면 먼저 보일 까닭

async function tabs(key) {
  const v = (await chrome.storage.session.get(key))[key];
  return Array.isArray(v) ? v : [];
}
let queue = Promise.resolve();                                // 탭 목록 고치기는 하나씩(동시에 읽고 쓰면 서로 덮는다)
function change(key, fn) {
  queue = queue.then(async () => { await chrome.storage.session.set({[key]: fn(await tabs(key))}); }).catch(() => {});
  return queue;
}
function remember(key, id) { return change(key, (v) => [id, ...v.filter((x) => x !== id)].slice(0, 20)); }   // 가장 최근에 알린 탭이 먼저
function forget(key, id) { return change(key, (v) => v.filter((x) => x !== id)); }
chrome.tabs.onRemoved.addListener((id) => { forget('wehagoTabs', id); forget('kafaTabs', id); });

async function send(key, id, msg) {
  try { return await chrome.tabs.sendMessage(id, msg); }
  catch (e) { await forget(key, id); return undefined; }      // 닫혔거나 다른 화면으로 갔다
}

async function readWehago(cfg, client) {
  const outs = [];
  for (const id of await tabs('wehagoTabs')) {
    const out = await send('wehagoTabs', id, {op: 'read', cfg});
    if (!out) continue;
    if (out.ok) return out;
    outs.push([id, out]);
  }
  if (!outs.length) return {ok: false, reason: 'notab', error: 'Edge 에 열린 위하고 신용카드 화면이 없습니다 — 위하고 › 그 수임처 › 회계 › 신용카드를 열고 조회해 주세요'};
  outs.sort((a, b) => ORDER.indexOf(a[1].reason) - ORDER.indexOf(b[1].reason));
  const best = outs[0][1];
  if (best.reason === 'nogrid') {                             // 표를 아직 안 눌렀다 — 그런 탭에서 누르면 읽게(다른 까닭이 있으면 그것부터 알린다)
    for (const [id, out] of outs) if (out.reason === 'nogrid') await send('wehagoTabs', id, {op: 'arm', cfg, client});
  }
  return best;
}
async function toKafa(msg) {
  for (const id of await tabs('kafaTabs')) {
    const r = await send('kafaTabs', id, msg);
    if (r !== undefined) return r;
  }
  return undefined;
}

chrome.runtime.onMessage.addListener((m, sender, reply) => {
  if (sender.id !== chrome.runtime.id || !m || typeof m !== 'object' || !sender.tab) return;
  const tab = sender.tab.id;
  if (m.op === 'hello-wehago') { remember('wehagoTabs', tab); return; }
  if (m.op === 'hello-kafa') { remember('kafaTabs', tab); return; }
  if (m.op === 'read') {                                      // kafa 창에서 — 위하고 탭에서 읽어 결과를 그대로
    readWehago(m.cfg, m.client).then(reply);
    return true;
  }
  if (m.op === 'late') {                                      // kafa 가 부탁한 뒤 사람이 표를 눌러 읽은 것 — kafa 로(다른 탭의 기다림은 멈춤)
    tabs('wehagoTabs').then((ids) => Promise.all(ids.filter((x) => x !== tab).map((x) => send('wehagoTabs', x, {op: 'disarm'}))))
      .then(() => toKafa({op: 'push', text: m.out && m.out.text, client: m.client || ''}))
      .then((r) => send('wehagoTabs', tab, {op: 'toast', text: say(r), bad: !(r && r.ok)}));
  }
});

function say(r) {
  if (r === undefined) return 'kafa 창을 찾지 못했습니다 — kafa 프로그램을 켠 뒤 다시';
  const ev = (r && r.events) || [];
  if (ev.length) return 'kafa: ' + ev.map((e) => e.text).join(' / ');
  return r && r.ok ? 'kafa 로 넘겼습니다' : 'kafa: ' + ((r && r.error) || '넣지 못했습니다');
}

// 도구 막대 단추(또는 Alt+Shift+K) — 지금 탭이 위하고 신용카드 화면이면 읽어 kafa 로(어디에 넣을지는 kafa 의 읽기 요청 — 없으면 결제 카드)
async function readTab(tabId) {
  const cfg = await toKafa({op: 'cfg'});
  if (cfg === undefined || !cfg.ok) {
    const ok = await send('wehagoTabs', tabId, {op: 'toast', text: cfg === undefined ? 'kafa 창을 찾지 못했습니다 — kafa 프로그램을 켠 뒤 다시 누르세요' : 'kafa: ' + (cfg.error || '설정을 받지 못했습니다'), bad: true});
    if (ok === undefined) await mark('위');
    return {ok: false};
  }
  const out = await send('wehagoTabs', tabId, {op: 'read', cfg: cfg.cfg});
  if (out === undefined) { await mark('위'); return {ok: false}; }    // 위하고 화면이 아님(도우미가 붙지 않은 탭)
  if (!out.ok) { await send('wehagoTabs', tabId, {op: 'toast', text: 'kafa: ' + out.error, bad: true}); return out; }
  const r = await toKafa({op: 'push', text: out.text, client: ''});
  await send('wehagoTabs', tabId, {op: 'toast', text: say(r), bad: !(r && r.ok)});
  return r || {ok: false};
}
chrome.action.onClicked.addListener((tab) => { readTab(tab.id); });

async function mark(text) {
  await chrome.action.setBadgeText({text});
  await chrome.action.setTitle({title: 'kafa 표 읽기 — 위하고 › 회계 › 신용카드 화면에서 누르세요'});
  setTimeout(() => chrome.action.setBadgeText({text: ''}), 4000);
}
