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
chrome.tabs.onRemoved.addListener((id) => {
  forget('wehagoTabs', id); forget('kafaTabs', id); forget('navTabs', id);
  // 여는 중 · 읽는 중인 위하고 탭이 닫혔다 — kafa 가 기다리지 않게 바로 알린다(반박 검토)
  chrome.storage.session.get('navPlan').then(({navPlan: p}) => {
    if (p && (p.ledgerTab === id || (p.listTab === id && (p.stage === 'list' || p.stage === 'list-run')))) navEnd(p.id, {ok: false, error: '위하고 탭이 닫혀 멈췄습니다'});
  }).catch(() => {});
});

async function send(key, id, msg) {
  try { return await chrome.tabs.sendMessage(id, msg); }
  catch (e) { await forget(key, id); return undefined; }      // 닫혔거나 다른 화면으로 갔다
}

async function recent() {                                      // 위하고 탭 — 사람이 가장 최근에 보던 것부터
  const at = [];
  for (const id of await tabs('wehagoTabs')) { try { at.push([id, (await chrome.tabs.get(id)).lastAccessed || 0]); } catch (e) { at.push([id, 0]); } }
  return at.sort((a, b) => b[1] - a[1]).map((x) => x[0]);
}
async function readWehago(cfg, client) {
  const outs = [];
  for (const id of await (cfg && cfg.recent ? recent() : tabs('wehagoTabs'))) {
    const out = await send('wehagoTabs', id, {op: 'read', cfg});
    if (!out) continue;
    if (out.ok) { await remember('wehagoTabs', id); return out; }   // 읽은 탭을 맨 앞에 — 안내를 그 탭에서 시작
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
// 위하고 화면 안내 · 손 편집 기록 — 표를 읽은 그 회사의 신용카드 탭에서 시작(회사가 맞는지는 화면 쪽이 다시 본다). 고칠 줄은 지나가기만 한다
async function guide(cmd, data) {
  let best = null;
  for (const id of await (cmd === 'record' ? recent() : tabs('wehagoTabs'))) {   // 안내는 표를 읽은 탭이 맨 앞(remember)
    const out = await send('wehagoTabs', id, {op: 'guide', cmd, data});
    if (!out) continue;
    if (out.ok) { if (!out.cleared) await focus(id); return out; }
    if (!best || best.reason === 'screen') best = out;
  }
  return best || {ok: false, reason: 'notab', error: 'Edge 에 열린 위하고 신용카드 화면이 없습니다 — 위하고 › 그 수임처 › 회계 › 신용카드를 열고 조회해 주세요'};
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
  if (m.op === 'hello-nav') { remember('navTabs', tab); navHello(sender.tab, String(m.href || '')); return; }
  if (m.op === 'nav-check') { navCheck().then(reply); return true; }                     // kafa 창에서 — 바로 연 탭이 끝내 인사하지 않았는지(일꾼이 잠들어 타이머를 잃었을 때)
  if (m.op === 'clients') { readClients(m.keys).then(reply); return true; }               // kafa 창에서 — 위하고 수임처관리 목록 읽기
  if (m.op === 'open') { openClient(m.cfg).then(reply); return true; }                     // kafa 창에서 — 위하고에서 그 수임처 열기
  if (m.op === 'nav-clicking') { navClicking(tab, m.plan).then(reply); return true; }      // 목록 탭이 '회계'를 누르기 직전
  if (m.op === 'nav-note') { navNote(m.plan, String(m.text || ''), !!m.urgent); return; }
  if (m.op === 'nav-open-url') { navOpenUrl(tab, m.plan, String(m.url || '')); return; }   // 팝업 차단에 막힌 회계 주소 — 도우미가 새 탭으로
  if (m.op === 'nav-list-done') { navListDone(tab, m.plan, m.out || {}); return; }         // 목록 탭이 끝남(못 찾음 · 로그인 시간 지남 …)
  if (m.op === 'nav-same-tab') { navSameTab(tab, m.plan); return; }                        // 누른 지 20초 — 새 탭이 없으면 이 탭에서
  if (m.op === 'nav-ledger-done') { navLedgerDone(m.plan, m.out || {}, tab); return; }
  if (m.op === 'nav-part') { navPart(m.plan, m.sheets || [], m.company || {}); return; }       // 표 하나 읽음 — 바로 kafa 에 넣게         // 회계 탭이 신용카드 화면까지 끝남
  if (m.op === 'guide') { guide(m.cmd, m.data).then(reply); return true; }                  // kafa 창에서 — 위하고 화면 안내 · 손 편집 기록
  if (m.op === 'read') {                                      // kafa 창에서 — 위하고 탭에서 읽어 결과를 그대로
    readWehago(m.cfg, m.client).then(reply);
    return true;
  }
  if (m.op === 'late') {                                      // kafa 가 부탁한 뒤 사람이 표를 눌러 읽은 것 — kafa 로(다른 탭의 기다림은 멈춤)
    remember('wehagoTabs', tab).then(() => tabs('wehagoTabs')).then((ids) => Promise.all(ids.filter((x) => x !== tab).map((x) => send('wehagoTabs', x, {op: 'disarm'}))))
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


// ── 위하고에서 수임처 열기(2026-12-20 사용자: "도우미에 넣기") ──
// kafa '위하고에서 열기' → 수임처 목록 탭(없으면 새 탭, 로그인 전이면 로그인 뒤)에서 이름으로 찾아 그 줄의 '회계' → 열린 회계 탭에서 신용카드 화면까지.
// 기억: 여는 중(navPlan — 번호 · 수임처 이름 · 코드 · 글자 설정, 이 브라우저를 끄면 사라지는 session 저장소)뿐. 끝나거나 시간이 지나면 지운다.
// 열기마다 번호(plan)를 붙인다 — 다시 누르면 새 열기가 앞 것을 대신하고, 앞 것의 늦은 결과 · 단계는 버린다(반박 검토).
// 위하고 탭의 오래 걸리는 일(로그인 기다림 · 화면 기다림)은 답장이 아니라 **끝날 때 새 메시지**로 받는다 — 서비스 워커가 잠들어도 이어지게.
const LEDGER_MS = 90000;                                      // '회계'를 누른 뒤 회계 탭이 인사하기를 기다리는 시간
let navQueue = Promise.resolve();
function navChange(fn) {                                      // 여는 중 고치기는 하나씩 — 두 탭이 동시에 '내 차례'라고 하지 않게
  const run = navQueue.then(async () => {
    const cur = (await chrome.storage.session.get('navPlan')).navPlan || null;
    const live = cur && Date.now() - cur.at < ((cur.cfg.wait || {}).plan_ttl_ms || 900000) ? cur : null;
    const [next, out] = await fn(live);
    if (next) await chrome.storage.session.set({navPlan: next});
    else await chrome.storage.session.remove('navPlan');
    return out;
  });
  navQueue = run.catch(() => {});
  return run;
}
const mine = (p, plan) => !!p && !!plan && p.id === plan;
async function focus(id) {
  try { const t = await chrome.tabs.update(id, {active: true}); await chrome.windows.update(t.windowId, {focused: true}); } catch (e) {}
}
// 진행 소식이 오면 여는 중의 시간을 다시 센다(다시 해 보기 · 사람 누르기를 기다리느라 오래 걸려도 15분에 끊기지 않게 — 반박 검토 2026-12-20)
const touch = (plan) => navChange((p) => (mine(p, plan) ? [Object.assign({}, p, {at: Date.now()}), p] : [p, null]));
async function navNote(plan, text, urgent) {                  // 진행 — kafa 진행 창에(urgent: 사람이 위하고에서 할 일)
  const p = await touch(plan);
  if (mine(p, plan)) await toKafa({op: 'nav', ok: true, note: true, text, urgent: !!urgent, client: p.cfg.client, goal: p.cfg.goal || ''});
}
async function navEnd(plan, out) {                            // 이 열기가 아직 지금 것일 때만 끝내고 kafa 에 알린다(목적 goal 을 함께 — 기초정보 / 신용카드)
  const who = await navChange((p) => (mine(p, plan) ? [null, {client: p.cfg.client, goal: p.cfg.goal || ''}] : [p, null]));
  if (who) await toKafa(Object.assign({op: 'nav', goal: who.goal}, out, {client: who.client}));
}

async function openClient(cfg) {
  if (!cfg || !cfg.client || !Array.isArray(cfg.search_input)) return {ok: false, error: '수임처 정보가 없습니다'};
  const plan = Date.now().toString(36) + Math.random().toString(36).slice(2, 8);
  const old = await navChange((p) => [{cfg, id: plan, stage: 'list', at: Date.now()}, p]);
  if (old) await toKafa({op: 'nav', ok: false, client: old.cfg.client, goal: old.cfg.goal || '',    // 앞 열기는 멈춤 — kafa 가 기다리지 않게
                         error: '다른 수임처 열기가 시작되어 멈췄습니다'});
  // 전에 연 그 수임처 회계 주소가 있으면(kafa 가 기억 — 같은 해만) 목록 검색 없이 바로 연다. 위하고 목록이 '담당 수임처'로 좁혀져 있거나
  // 이름 앞에 번호가 붙어도 상관없다(2026-12-20 사용자). 못 열면(인사가 없거나 표를 하나도 못 넘김) 목록 길로 다시(direct 를 뺀 cfg).
  if (/^https:\/\/smarta\.wehago\.com\//.test(cfg.acc_url || '')) {
    const t = await chrome.tabs.create({url: cfg.acc_url, active: true});
    await navChange((x) => [mine(x, plan) ? Object.assign(x, {stage: 'ledger', ledgerAt: Date.now(), ledgerTab: t.id, direct: true, parts: 0}) : x, null]);
    setTimeout(() => directCheck(plan, cfg), LEDGER_MS);
    return {ok: true, how: 'direct'};
  }
  for (const id of await tabs('navTabs')) {                   // 열려 있는 수임처 목록 탭부터(로그인한 것)
    const p = await send('navTabs', id, {op: 'nav-probe', cfg});
    if (p && p.list) {
      const go = await navChange((x) => (mine(x, plan) ? [Object.assign(x, {stage: 'list-run', listTab: id}), true] : [x, false]));
      if (go) { await focus(id); await startList(id, plan); }
      return {ok: true, how: 'tab'};
    }
  }
  if (!cfg.dashboard_url) { await navChange(() => [null, null]); return {ok: false, error: '위하고 수임처 목록 주소가 설정에 없습니다'}; }
  const t = await chrome.tabs.create({url: cfg.dashboard_url, active: true});   // 새 탭 — 열리면 도우미가 인사하고(navHello) 이어서 한다
  await navChange((x) => [mine(x, plan) ? Object.assign(x, {newTab: t.id}) : x, null]);
  return {ok: true, how: 'new'};
}
async function directCheck(plan, cfg) {                       // 바로 연 탭이 끝내 인사하지 않았다 — 목록 길로(표를 하나도 안 넘겼을 때만)
  const p = (await chrome.storage.session.get('navPlan')).navPlan;
  if (mine(p, plan) && p.direct && p.stage === 'ledger' && !p.parts && Date.now() - (p.ledgerAt || 0) >= LEDGER_MS - 1000) await viaList(p, cfg);
}
async function navCheck() {                                   // kafa 가 100초 뒤에 묻는다 — MV3 일꾼은 30초 쉬면 잠들어 타이머가 사라진다(반박 검토)
  const p = (await chrome.storage.session.get('navPlan')).navPlan;
  if (p && p.direct) await directCheck(p.id, p.cfg);
  return {ok: true};
}
async function viaList(p, cfg) {                              // 바로 열기를 그만두고 목록 검색으로 다시(그 탭은 닫는다 — 도우미가 연 것)
  await navChange((x) => [mine(x, p.id) ? null : x, null]);           // 먼저 이 열기를 지운다 — 탭을 닫아도 '탭이 닫혀 멈춤'으로 끝내지 않게
  if (p.ledgerTab) { try { await chrome.tabs.remove(p.ledgerTab); } catch (e) {} }
  await toKafa({op: 'nav', ok: true, note: true, client: cfg.client, goal: cfg.goal || '', text: cfg.client + ' — 바로 열지 못해 수임처 목록에서 찾습니다'});
  return openClient(Object.assign({}, cfg, {acc_url: ''}));
}
async function startList(id, plan) {                          // 목록 탭에 시작만 알린다(끝은 nav-list-done)
  const p = (await chrome.storage.session.get('navPlan')).navPlan;
  if (!mine(p, plan)) return;
  const r = await send('navTabs', id, {op: 'nav-list', cfg: p.cfg, plan});
  if (!r) {                                                   // 탭이 새로 읽히는 중(로그인 뒤 등) — 새 문서가 인사하면(navHello) 다시
    await navChange((x) => [mine(x, plan) ? Object.assign(x, {stage: 'list', newTab: id}) : x, null]);
  }
}
async function navListDone(tab, plan, out) {
  const p = (await chrome.storage.session.get('navPlan')).navPlan;
  if (!mine(p, plan) || p.listTab !== tab) return;
  if (!out.ok) await navEnd(plan, {ok: false, error: out.error || '수임처를 열지 못했습니다'});
}
async function navClicking(tab, plan) {
  return navChange((p) => (mine(p, plan) && p.listTab === tab && p.stage === 'list-run'
    ? [Object.assign(p, {stage: 'ledger', ledgerAt: Date.now()}), {ok: true}] : [p, {ok: false, error: 'kafa 에서 다시 눌러 주세요(다른 열기가 시작되었거나 끝났습니다)'}]));
}
async function navHello(t, href) {
  await navQueue;                                             // 새 탭 번호를 적는 중이면 그 뒤에 본다
  let plan = (await chrome.storage.session.get('navPlan')).navPlan;
  if (!plan) return;
  if (plan.stage === 'list' && plan.newTab === undefined) {   // 새 탭 번호를 아직 못 적었다 — 잠깐 뒤 한 번 더
    await new Promise((r) => setTimeout(r, 800));
    plan = (await chrome.storage.session.get('navPlan')).navPlan;
    if (!plan) return;
  }
  const id = plan.id;
  if (plan.stage === 'list-run' && t.id === plan.listTab && plan.fromDirect && /^https:\/\/smarta\.wehago\.com\//.test(href)) {
    // 바로 열다 로그인으로 넘어간 탭이 로그인 뒤 원래 회계 화면으로 돌아왔다 — 그 탭에서 회계 일을 이어 한다(목록을 찾지 않고, 반박 검토)
    const go = await navChange((p) => (mine(p, id) ? [Object.assign(p, {stage: 'ledger-run', ledgerTab: t.id, listTab: undefined}), true] : [p, false]));
    if (go) await startLedger(t.id, id);
    return;
  }
  if ((plan.stage === 'list' && t.id === plan.newTab) || (plan.stage === 'list-run' && t.id === plan.listTab)) {
    // 새로 연 목록 탭(또는 그 탭이 로그인 뒤 새로 읽힘)에서만 시작 — 다른 위하고 탭이 새로 읽혀도 끼어들지 않게
    const go = await navChange((p) => (mine(p, id) ? [Object.assign(p, {stage: 'list-run', listTab: t.id}), true] : [p, false]));
    if (go) await startList(t.id, id);
    return;
  }
  if (plan.direct && t.id === plan.ledgerTab && !/^https:\/\/smarta\.wehago\.com\//.test(href)) {
    // 바로 연 회계 주소가 로그인 · 목록 화면으로 갔다(로그인이 풀림 등) — 그 탭에서 목록 길로(로그인을 기다렸다 이어서 연다, 반박 검토)
    const go = await navChange((p) => (mine(p, id) ? [Object.assign(p, {stage: 'list-run', listTab: t.id, ledgerTab: undefined, direct: false, fromDirect: true}), true] : [p, false]));
    if (go) await startList(t.id, id);
    return;
  }
  if (plan.direct && plan.stage === 'ledger-run' && t.id === plan.ledgerTab && !plan.parts) {
    await startLedger(t.id, id);                               // 바로 연 회계 탭이 새로 읽혔다(로그인 뒤 돌아옴 등) — 아무것도 안 넘겼으면 그 탭에서 다시
    return;
  }
  // 목록 탭이 연 탭으로 보는 것은 목록 탭이 있을 때만 — 바로 열기엔 목록 탭이 없어 '여는 탭 없음 = 없음'이 맞아 아무 탭이나 잡을 뻔했다(반박 검토)
  const fromList = plan.listTab !== undefined && (t.id === plan.listTab || t.openerTabId === plan.listTab);
  if (plan.stage === 'ledger' && ((Date.now() - (plan.ledgerAt || 0) < LEDGER_MS && fromList) || (plan.ledgerTab !== undefined && t.id === plan.ledgerTab))) {
    // '회계'를 누른 뒤 그 목록 탭이 연 탭(또는 목록 탭이 바뀜 · 도우미가 대신 연 탭)만
    const go = await navChange((p) => (mine(p, id) && p.stage === 'ledger' ? [Object.assign(p, {stage: 'ledger-run', ledgerTab: t.id}), true] : [p, false]));
    if (go) await startLedger(t.id, id);
  }
}
async function navSameTab(tab, plan) {                        // 누른 지 20초 — 새 회계 탭이 인사하지 않았다. 이 탭이 회계 화면으로 바뀌었으면 여기서
  const go = await navChange((p) => (mine(p, plan) && p.stage === 'ledger' && p.listTab === tab
    ? [Object.assign(p, {stage: 'ledger-run', ledgerTab: tab}), true] : [p, false]));
  if (!go) return;
  const p = (await chrome.storage.session.get('navPlan')).navPlan;
  const pr = await send('navTabs', tab, {op: 'nav-probe', cfg: p.cfg});
  if (pr && !pr.list) await startLedger(tab, plan);
  else await navChange((x) => [mine(x, plan) ? Object.assign(x, {stage: 'ledger'}) : x, null]);   // 아직 목록 — 늦게 열리는 회계 탭을 더 기다린다(LEDGER_MS 까지)
}
async function startLedger(tab, plan) {
  const p = (await chrome.storage.session.get('navPlan')).navPlan;
  if (!mine(p, plan)) return;
  await focus(tab);
  const r = await send('navTabs', tab, {op: 'nav-ledger', cfg: p.cfg, plan});
  if (!r) await navEnd(plan, {ok: false, error: '회계 탭이 닫혔습니다'});
}
let partQ = Promise.resolve();                                // 표 하나씩 보낸 것 — 순서대로, 끝 알림보다 먼저 가게
function navPart(plan, sheets, company) {
  partQ = partQ.then(async () => {
    const p = await touch(plan);
    if (mine(p, plan)) await navChange((x) => [mine(x, plan) ? Object.assign({}, x, {parts: (x.parts || 0) + 1}) : x, null]);
    if (mine(p, plan)) await toKafa({op: 'nav', goal: 'basics', partial: true, part: true, ok: true, client: p.cfg.client, sheets, company});
  }).catch(() => {});
}
async function navLedgerDone(plan, out, tab) {
  await partQ;                                                 // 앞서 보낸 표들이 먼저 가게
  const p = (await chrome.storage.session.get('navPlan')).navPlan;
  if (!mine(p, plan)) return;
  if (out.partial && out.next_url) return navAgain(p, out, tab);
  if (p.direct && !out.ok && !p.parts) return viaList(p, p.cfg);   // 바로 연 화면에서 아무것도 못 넘겼으면 목록 길로 한 번 더
  // 기초정보를 다 읽어 넘겼으면 도우미가 연 회계 탭을 닫는다(2026-12-20 사용자: 여러 곳 수집하면 탭이 너무 많아진다).
  // 목록 탭과 같은 탭이면(같은 탭에서 열렸으면) 두고, 실패한 곳은 무엇이 잘못됐는지 보이게 둔다
  const close = out.ok && !out.accounts_error && p.cfg.goal === 'basics' && p.ledgerTab && p.ledgerTab !== p.listTab ? p.ledgerTab : null;   // 계정과목을 못 읽었으면 두어 볼 수 있게
  await navEnd(plan, out);
  if (close) { try { await chrome.tabs.remove(close); } catch (e) {} }
}
async function navAgain(p, out, tab) {
  // 계정과목 화면을 주소로 못 바꿨다 — 읽은 거래처는 먼저 kafa 에 넘기고, 이 탭을 그 주소로 다시 연다(같은 위하고 · https 만, 한 번만)
  let ok = false;
  try { const u = new URL(out.next_url); ok = u.protocol === 'https:' && (u.hostname === 'wehago.com' || u.hostname.endsWith('.wehago.com')); } catch (e) {}
  if (!ok || p.cfg.basics.no_reload) return navEnd(p.id, {ok: true, goal: 'basics', sheets: out.sheets, company: out.company, accounts_error: '계정과목 화면 주소가 위하고가 아님'});
  await toKafa({op: 'nav', goal: 'basics', partial: true, ok: true, client: p.cfg.client, sheets: out.sheets, company: out.company});
  await navChange((x) => {
    if (!mine(x, p.id)) return [x, null];
    x.cfg.basics.tabs = [];                                     // 다시 열린 탭에서는 계정과목만
    x.cfg.basics.no_reload = true;
    return [Object.assign(x, {stage: 'ledger', ledgerAt: Date.now(), ledgerTab: tab}), null];
  });
  // 주소의 화면번호는 이미 바뀌어 있을 수 있다(같은 주소로 바꾸면 다시 읽지 않는다) — 빈 페이지를 한 번 거쳐 그 주소를 새로 연다
  // (자동화 창 때 실화면에서 쓰던 방식: 해시만 다른 주소는 위하고가 화면을 다시 그리지 않음 — config wehago.yaml hard_navigate)
  try {
    await chrome.tabs.update(tab, {url: 'about:blank'});
    await new Promise((r) => setTimeout(r, 400));
    await chrome.tabs.update(tab, {url: out.next_url});
  } catch (e) { await navEnd(p.id, {ok: false, error: '계정과목 화면을 다시 열지 못했습니다'}); }
}
async function navOpenUrl(tab, plan, url) {
  // 위하고 주소만(https · *.wehago.com) — 그 목록 탭이 막 '회계'를 누른 때만. 연 탭은 회계 탭으로 받는다
  let ok = false;
  try { const u = new URL(url); ok = u.protocol === 'https:' && (u.hostname === 'wehago.com' || u.hostname.endsWith('.wehago.com')); } catch (e) {}
  const p = (await chrome.storage.session.get('navPlan')).navPlan;
  if (!ok || !mine(p, plan) || p.stage !== 'ledger' || p.listTab !== tab || p.ledgerTab) return;
  const t = await chrome.tabs.create({url, active: true, openerTabId: tab});   // 목록 탭이 연 것으로(인사 때 openerTabId 로 알아본다)
  await navChange((x) => [mine(x, plan) && !x.ledgerTab ? Object.assign(x, {ledgerTab: t.id}) : x, null]);
}

// ── 위하고 수임처관리 목록 읽기(2026-12-20 사용자: 기초정보 채우기를 도우미로) — 열린 위하고 탭 중 목록이 있는 곳에서. 값은 지나가기만 ──
async function readClients(keys) {
  if (!Array.isArray(keys) || !keys.length) return {ok: false, error: '담을 칸이 없습니다'};
  let best = null;
  for (const id of await tabs('navTabs')) {
    const out = await send('navTabs', id, {op: 'clients-read', keys});
    if (!out) continue;
    if (out.ok) return out;
    if (!best || out.reason !== 'nolist') best = out;
  }
  if (!best || best.reason === 'nolist') {
    return {ok: false, reason: 'notab', error: "Edge 에 열린 위하고 '수임처정보 : 수임처관리' 화면이 없습니다 — 위하고에서 그 화면을 열어 수임처 목록이 보이게 한 뒤 다시"
      + "(도우미를 다시 로드했다면 위하고 탭을 새로 고쳐 주세요)"};
  }
  return best;
}
