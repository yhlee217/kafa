// kafa 도우미 — kafa 창(127.0.0.1 의 kafa 화면, ISOLATED). kafa 화면(app.html)과는 같은 창 안 postMessage(같은 출처만),
// 서비스 워커와는 chrome.runtime 으로 주고받는다. 네트워크는 쓰지 않는다 — kafa 서버 호출은 kafa 화면이 지금처럼(X-Kafa).
(() => {
  const VERSION = chrome.runtime.getManifest().version;
  const pending = new Map();                                // kafa 화면에 물은 것(id → 답 받을 함수)
  let isKafa = false;

  const toPage = (m) => window.postMessage(Object.assign({kafaFrom: 'ext'}, m), location.origin);
  function ask(op, data, ms) {
    return new Promise((done) => {
      const id = 'k' + Date.now().toString(36) + Math.random().toString(36).slice(2, 8);
      const t = setTimeout(() => { pending.delete(id); done({ok: false, error: 'kafa 화면이 답하지 않습니다'}); }, ms || 30000);
      pending.set(id, (v) => { clearTimeout(t); done(v); });
      toPage(Object.assign({op, id}, data));
    });
  }
  function hello() {
    isKafa = !!document.querySelector('meta[name="kafa-app"]');   // kafa 화면에서만(다른 127.0.0.1 화면에는 붙지 않는다)
    if (!isKafa) return;
    toPage({op: 'hello', version: VERSION});
    chrome.runtime.sendMessage({op: 'hello-kafa'}).catch(() => {});
  }

  window.addEventListener('message', (e) => {
    if (e.source !== window || e.origin !== location.origin || !isKafa) return;
    const m = e.data;
    if (!m || m.kafaTo !== 'ext' || typeof m.op !== 'string') return;
    if (m.op === 'hello') return hello();
    if (m.op === 'answer') { const f = pending.get(m.id); if (f) { pending.delete(m.id); f(m.out || {}); } return; }
    if (m.op === 'open') {                                    // kafa 가 '위하고에서 열기'를 눌렀다 — 위하고에서 그 수임처를 열고 신용카드 화면까지
      chrome.runtime.sendMessage({op: 'open', cfg: m.cfg})
        .then((out) => toPage({op: 'reply', id: m.id, out}))
        .catch(() => toPage({op: 'reply', id: m.id, out: {ok: false, error: 'kafa 도우미가 답하지 않습니다 — Edge 를 다시 켜 주세요'}}));
      return;
    }
    if (m.op === 'clients') {                                 // kafa 의 '위하고에서 가져오기' › 도우미로 읽기 — 열린 수임처관리 화면에서
      chrome.runtime.sendMessage({op: 'clients', keys: m.keys})
        .then((out) => toPage({op: 'reply', id: m.id, out}))
        .catch(() => toPage({op: 'reply', id: m.id, out: {ok: false, error: 'kafa 도우미가 답하지 않습니다 — Edge 를 다시 켜 주세요'}}));
      return;
    }
    if (m.op === 'read') {                                    // kafa 가 '위하고 표 읽기'를 눌렀다 — 열린 위하고 탭에서 읽어 온다
      chrome.runtime.sendMessage({op: 'read', cfg: m.cfg, client: m.client || ''})
        .then((out) => toPage({op: 'reply', id: m.id, out}))
        .catch(() => toPage({op: 'reply', id: m.id, out: {ok: false, reason: 'error', error: 'kafa 도우미가 답하지 않습니다 — Edge 를 다시 켜 주세요'}}));
    }
  });

  chrome.runtime.onMessage.addListener((m, sender, reply) => {
    if (sender.id !== chrome.runtime.id || !isKafa || !m || typeof m !== 'object') return;
    if (m.op === 'cfg') { ask('cfg', {}, 15000).then(reply); return true; }                         // 도구 막대 단추 — 칸 이름 · 판
    if (m.op === 'push') { ask('push', {text: m.text, client: m.client || ''}, 60000).then(reply); return true; }   // 읽은 표를 kafa 로
    if (m.op === 'nav') { toPage({op: 'nav', out: m}); reply({ok: true}); return; }                 // 위하고에서 열기 — 진행 · 끝
    if (m.op === 'ping') { reply({ok: true}); }
  });

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', hello, {once: true});
  else hello();
})();
