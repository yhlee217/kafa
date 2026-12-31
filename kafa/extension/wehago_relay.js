// kafa 도우미 — 위하고 탭(ISOLATED). 서비스 워커의 '읽기'를 같은 탭의 엔진(wehago_read.js, MAIN world)에 넘기고 결과를 돌려준다.
// 값은 메모리에서만 지나간다(저장하지 않음 · 찍지 않음). 위하고에 쓰는 일은 하지 않는다 — 엔진은 읽기만.
(() => {
  if (window.top !== window) return;                        // 표는 맨 위 프레임(2026-12-19 실화면) — 엔진이 안쪽 프레임도 훑는다
  const WAIT = 20000, ARM = 120000;
  let armed = null;                                           // 표를 누르면 다시 읽기(kafa 가 부탁했는데 표를 아직 안 눌렀을 때)

  const run = (cfg) => call('kafa-grid-read', 'kafa-grid-result', {cfg});
  function call(ev, back, data) {                             // 같은 탭의 MAIN world 엔진에 묻고 답을 기다린다
    return new Promise((done) => {
      const id = 'r' + Date.now().toString(36) + Math.random().toString(36).slice(2, 8);
      const on = (e) => {
        let m = null;
        try { m = JSON.parse(String(e.detail || '')); } catch (x) { return; }
        if (!m || m.id !== id) return;
        window.removeEventListener(back, on);
        clearTimeout(t);
        done(m.out || {ok: false, reason: 'error', error: '표를 읽지 못했습니다'});
      };
      const t = setTimeout(() => { window.removeEventListener(back, on); done({ok: false, reason: 'error', error: '위하고 화면이 답하지 않습니다 — 위하고 화면을 새로 고친 뒤 다시'}); }, WAIT);
      window.addEventListener(back, on);
      window.dispatchEvent(new CustomEvent(ev, {detail: JSON.stringify(Object.assign({id}, data))}));
    });
  }

  function toast(msg, bad) {
    try {
      const d = document.createElement('div');
      d.textContent = msg;
      d.setAttribute('role', 'status');
      d.style.cssText = 'position:fixed;top:12px;left:50%;transform:translateX(-50%);z-index:2147483647;max-width:640px;padding:10px 16px;'
        + 'border-radius:8px;font:14px/1.5 sans-serif;box-shadow:0 2px 12px rgba(0,0,0,.25);color:#fff;background:' + (bad ? '#b3261e' : '#0a7d4f');
      document.body.appendChild(d);
      setTimeout(() => d.remove(), bad ? 9000 : 6000);
    } catch (e) {}
  }

  // 표를 아직 안 눌렀을 때 — 2분 동안 누를 때마다 다시 읽어 본다(조회 단추 · 기간 칸을 먼저 눌러도 기다림이 끝나지 않게).
  // 읽으면 kafa 로, 다른 까닭(저장 안 한 변경 · 다른 회사 …)이면 알리고 멈춘다. 2분이 지나면 멈췄다고 알린다
  function arm(cfg, client) {
    disarm();
    let busy = false;
    const go = () => {
      if (busy) return;
      busy = true;
      setTimeout(async () => {                                  // 누른 줄이 '지금 표'가 된 뒤에
        const out = await run(cfg);
        busy = false;
        if (!armed || armed.go !== go) return;                  // 그사이 멈춤(다른 탭에서 읽음 · 시간 지남)
        if (out.ok) { disarm(); chrome.runtime.sendMessage({op: 'late', out, client}).catch(() => {}); }
        else if (out.reason !== 'nogrid' && out.reason !== 'notlist') { disarm(); toast('kafa: ' + out.error, true); }
      }, 300);
    };
    document.addEventListener('pointerup', go, {capture: true});
    armed = {go, t: setTimeout(() => { disarm(); toast('kafa: 2분이 지나 표 읽기 기다림을 멈췄습니다 — kafa 에서 다시 눌러 주세요', true); }, ARM)};
  }
  function disarm() {
    if (!armed) return;
    document.removeEventListener('pointerup', armed.go, {capture: true});
    clearTimeout(armed.t);
    armed = null;
  }

  chrome.runtime.onMessage.addListener((m, sender, reply) => {
    if (sender.id !== chrome.runtime.id || !m || typeof m !== 'object') return;
    if (m.op === 'read') { run(m.cfg).then(reply); return true; }
    if (m.op === 'guide') { call('kafa-guide', 'kafa-guide-result', {cmd: m.cmd, data: m.data}).then(reply); return true; }   // 안내 · 기록(wehago_guide.js — 위하고 자료를 바꾸지 않음)
    if (m.op === 'arm') {                                        // kafa 가 부탁했는데 표를 아직 안 눌렀다 — 누르면 읽는다
      arm(m.cfg, m.client || '');
      toast('kafa: 위쪽 신용카드 목록 표의 줄을 한 번 누르면 바로 읽어 kafa 로 넘깁니다(2분 안)');
      reply({ok: true});
      return;
    }
    if (m.op === 'disarm') { disarm(); reply({ok: true}); return; }
    if (m.op === 'toast') { toast(String(m.text || ''), !!m.bad); reply({ok: true}); }
  });
  chrome.runtime.sendMessage({op: 'hello-wehago'}).catch(() => {});
})();
