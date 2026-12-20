// kafa — 위하고 수임처 목록(첫 화면 www.wehago.com) 진단(읽기만 · 값은 찍지 않는다). 2026-12-20 사용자: 목록이 전체인데 도우미가 이름으로 못 찾음 →
// '수임처 회계 주소로 바로 열기'에 필요한 값(cno · cd_com · gisu · companyID · taxNum …)이 목록 데이터에 있는지 칸 이름만 본다.
// 위하고 첫 화면(수임처 목록이 보이는 상태)에서 F12 › 콘솔에 붙여 넣고, 찍힌 [kafa 목록 진단] 글을 그대로 보낸다(저절로 복사됨).
(() => {
  const out = [];
  const line = (t) => out.push(t);
  const vis = (e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
  const links = [...document.querySelectorAll('a[id^="tooltip_"]')];
  line('주소 화면: ' + (location.host + location.pathname + location.hash.split('?')[0]).slice(0, 60));
  line('수임처 이름 링크(a#tooltip_…): ' + links.length + '개 · 보이는 것 ' + links.filter(vis).length + '개');
  const input = document.querySelector('input[placeholder*="회사명"]');
  line('검색 칸: ' + (input ? '있음(placeholder ' + String(input.placeholder).length + '글자, 지금 글자 수 ' + input.value.length + ')' : '못 찾음'));
  // 목록을 담은 스크롤 그릇 — 줄을 일부만 그리는지(가상 스크롤)
  let box = links[0] ? links[0].parentElement : null;
  while (box && box !== document.body && !(box.scrollHeight > box.clientHeight + 20 && /auto|scroll/.test(getComputedStyle(box).overflowY))) box = box.parentElement;
  line('목록 스크롤 그릇: ' + (box && box !== document.body ? `있음(보이는 높이 ${box.clientHeight} · 전체 높이 ${box.scrollHeight})` : '못 찾음(쪽 전체가 스크롤)'));
  const pages = [...document.querySelectorAll('button, a, li, span')].filter((e) => vis(e) && /^\s*(\d{1,3}|다음|이전|›|»|>)\s*$/.test(e.textContent || '') && e.closest('[class*=pag], [class*=Pag]'));
  line('쪽 넘김 단추: ' + (pages.length ? pages.length + '개(목록이 쪽으로 나뉨)' : '없음'));
  // '회계' 단추 — 주소를 품은 링크인지(값은 가리고 이름만)
  const row = links[0];
  let acc = null;
  for (let el = row, d = 0; el && d < 8 && !acc; d++, el = el.parentElement) acc = [...el.querySelectorAll('button, a')].find((x) => (x.textContent || '').replace(/\s/g, '') === '회계') || null;
  if (acc) {
    const href = acc.tagName === 'A' ? String(acc.getAttribute('href') || '') : '';
    const names = href.includes('?') ? href.split('?').slice(1).join('?').split('&').map((p) => p.split('=')[0]).filter(Boolean) : [];
    line(`'회계' 단추: ${acc.tagName}${acc.target ? ' target=' + acc.target : ''}${href ? ' · 주소 칸 이름: ' + (names.join(', ') || '(없음)') : ' · 주소 없음(누르면 스크립트가 엶)'}`);
  } else line("'회계' 단추: 첫 줄에서 못 찾음");
  // 줄 데이터 — 이름 링크에서 화면 부품(React)을 따라 올라가며 수임처 한 줄의 값 묶음을 찾는다(칸 이름만 찍음)
  const WANT = ['cno', 'cd_com', 'gisu', 'companyID', 'company_id', 'id_company', 'taxNum', 'tax_num', 'no_tax', 'yn_private', 'nm_krcom', 'no_biz', 'cd_company'];
  let found = null;
  if (row) {
    const key = Object.keys(row).find((k) => /^__react(Fiber|InternalInstance)\$/.test(k));
    let f = key ? row[key] : null;
    for (let d = 0; f && d < 30 && !found; d++, f = f.return) {
      for (const v of [f.memoizedProps, f.memoizedProps && f.memoizedProps.data, f.memoizedProps && f.memoizedProps.item, f.memoizedProps && f.memoizedProps.row,
        f.memoizedProps && f.memoizedProps.rowData, f.stateNode && f.stateNode.props]) {
        if (v && typeof v === 'object' && !Array.isArray(v) && Object.keys(v).some((k) => WANT.includes(k))) { found = {v, d}; break; }
      }
    }
  }
  if (found) {
    const keys = Object.keys(found.v);
    line(`줄 데이터: ${found.d}단 위에서 찾음 · 칸 ${keys.length}개`);
    line('  있는 칸(주소에 쓰일 만한 것): ' + WANT.map((k) => k + (keys.includes(k) ? '○' : '×')).join(' '));
    line('  칸 이름 전부: ' + keys.slice(0, 80).join(', '));
  } else line('줄 데이터: 못 찾음(화면 부품을 따라가도 수임처 값 묶음이 안 보임)');
  const text = '[kafa 목록 진단]\n' + out.join('\n');
  console.log(text);
  try { copy(text); console.log('%c[kafa] 진단 글을 복사했습니다 — 그대로 붙여 넣어 보내 주세요.', 'color:#0a7'); } catch (e) {}
})();
