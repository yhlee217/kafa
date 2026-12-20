// kafa 도우미 — 위하고 탭(MAIN world, 맨 위 프레임). '위하고에서 열기'가 목록의 '회계'를 누를 때만 잠깐(5초) window.open 을 감싼다:
// 도우미가 누른 것은 사람의 누름이 아니라 Edge 팝업 차단이 새 창을 막을 수 있다 — 막혔으면 그 주소를 도우미(wehago_nav.js)에 알려
// 도우미가 새 탭으로 연다. 막히지 않았으면 아무것도 하지 않는다. 5초 뒤 원래대로 되돌린다. 값은 주소 하나만 지나간다.
(() => {
  if (window.top !== window) return;
  let undo = null;
  window.addEventListener('kafa-nav-arm', () => {
    if (undo) return;
    const orig = window.open;
    const wrap = function (url, ...rest) {
      const w = orig.apply(this, [url, ...rest]);
      if (!w && url) {
        let abs = '';
        try { abs = new URL(String(url), location.href).href; } catch (e) {}
        if (abs) window.dispatchEvent(new CustomEvent('kafa-nav-blocked', {detail: abs}));
      }
      return w;
    };
    window.open = wrap;
    const t = setTimeout(() => { if (window.open === wrap) window.open = orig; undo = null; }, 5000);
    undo = t;
  });
})();
