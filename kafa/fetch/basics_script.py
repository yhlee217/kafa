"""위하고 기초정보 받기 — 정해진 순서(config/fetch/wehago_basics_flow.yaml, 사용자가 보낸 실제 화면 캡처 근거).

수임처 회계 화면에서:
  1. 왼쪽 '기초정보관리 / 데이터관리' → '거래처등록'
  2. 탭(일반 · 금융 · 카드)마다: 탭을 누르고, 표 머리글('Code') 바로 아래 줄을 우클릭 → '엑셀변환' → 파일을 받아
     '<수임처>_거래처등록_<탭>' 으로 저장 → '엑셀 내려받기가 완료되었습니다' 창의 '확인'
  3. 다시 '기초정보관리 / 데이터관리' → '계정과목및적요등록(회계)' — 내려받기가 없어 표를 읽어(아래로 내리며) 엑셀을 만든다.

화면 글자는 config 에만 둔다. 찾지 못하면 StepFailed(어느 단계인지) — 프로그램이 그 화면 구조(값 가림)를 _내부/collect_debug 에 남긴다.
로그인은 하지 않는다(사람이 한다). 읽은 계정과목은 회사 정보가 아니다(코드 · 이름 · 구분).
"""
from __future__ import annotations

import time
from pathlib import Path

from kafa.fetch.inspect import _frames_of, _pages


class StepFailed(RuntimeError):
    """화면에서 그 단계를 하지 못했다."""


def settings(config_dir: str | None = None) -> dict:
    import yaml
    from kafa.config_loader import _DEFAULT_CONFIG_DIR
    base = Path(config_dir) if config_dir else _DEFAULT_CONFIG_DIR
    p = base / "fetch" / "wehago_basics_flow.yaml"
    return (yaml.safe_load(p.read_text(encoding="utf-8")) or {}) if p.exists() else {}


def _cands(text: str) -> list[str]:
    t = str(text).replace('"', '\\"')
    return [f':is(a, button, li, span, td, th, p, label):text-is("{t}")', f'div:text-is("{t}")', f'text="{t}"',
            f':is(a, button, li, span):has-text("{t}")']


def find_text(page, text: str, *, timeout_ms: int = 20000, sleep=time.sleep, now=time.monotonic):
    """모든 탭 · 프레임에서(나중에 열린 탭부터) 그 글자의 보이는 요소 → (탭, 요소). 못 찾으면 None."""
    deadline = now() + timeout_ms / 1000
    while True:
        for pg in reversed(_pages(page)):
            for fr in _frames_of(pg):
                for sel in _cands(text):
                    try:
                        el = fr.query_selector(sel)
                        if el is not None and el.is_visible():
                            return pg, el
                    except Exception:  # noqa: BLE001 — 잘못된 selector · 로딩 중
                        continue
        if now() >= deadline:
            return None
        sleep(0.5)


def click_text(page, text: str, what: str, *, timeout_ms: int, sleep=time.sleep, now=time.monotonic):
    hit = find_text(page, text, timeout_ms=timeout_ms, sleep=sleep, now=now)
    if hit is None:
        raise StepFailed(f"[{what}] '{text}' 을(를) 화면에서 찾지 못했습니다.")
    hit[1].click()
    return hit[0]


# 위하고 표는 글자가 아닌 그림(canvas)으로 그려지는 표 부품(RealGrid 계열)이라 머리글 글자를 화면 요소로 찾을 수 없을 때가 있다
# (2026-12-15 사용자: "[표 찾기] 머리글 'Code' 을(를) 찾지 못했습니다 … 자료도 있었어"). 그때는 표 부품 객체(getDataSource ·
# getColumns 가 있는 것 — React 내부 · 창 전역에서 찾는다)나 그림 표의 자리를 쓴다. 값은 이 PC 안(파이썬)으로만 온다.
GRID_JS = r"""(arg) => {
  const norm = (t) => String(t == null ? '' : t).replace(/\s+/g, '').toLowerCase();
  const box = (e) => { const r = e.getBoundingClientRect(); return {x: r.left, y: r.top, w: r.width, h: r.height}; };
  const shown = (e) => { const r = e.getBoundingClientRect(); return r.width >= 200 && r.height >= 80 && r.bottom > 0 && r.top < innerHeight; };
  const isGrid = (o) => { try { return !!o && typeof o === 'object' && typeof o.getDataSource === 'function' && typeof o.getColumns === 'function'; } catch (e) { return false; } };
  const grids = [];
  const add = (g, el) => { if (isGrid(g) && !grids.some((x) => x.g === g)) grids.push({g, el}); };
  const vals = (o, n) => { try { return (o instanceof Map || o instanceof Set ? [...o.values()] : Object.values(o)).slice(0, n); } catch (e) { return []; } };
  const scan = (o, el) => { if (!o || typeof o !== 'object') return; add(o, el);
    for (const v of vals(o, 200)) { add(v, el); if (v && typeof v === 'object' && !(v instanceof Node)) for (const w of vals(v, 60)) add(w, el); } };
  const els = [...document.querySelectorAll('div,canvas')].filter(shown);
  for (const el of els) {
    for (const k of Object.keys(el)) {
      if (k.startsWith('__reactFiber') || k.startsWith('__reactInternalInstance')) {
        let f = el[k];
        for (let d = 0; f && d < 25; d++, f = f.return) { scan(f.stateNode, el); scan(f.memoizedProps, el); }
      } else if (/grid/i.test(k)) { scan(el[k], el); }
    }
  }
  // 창 전역의 표 모음(실제 위하고: Grids · RealGrid · RealGridJS — 2026-12-15 콘솔 확인)
  for (const k of Object.keys(window)) { if (/grid/i.test(k)) { try { scan(window[k], null); } catch (e) {} } }
  // RealGrid 가 그릇마다 표를 기억한다 — RealGrid.getGridInstance(그릇) · getActiveGrid()(실제 위하고 2026-12-15 콘솔 확인)
  const hosts = [...document.querySelectorAll('.realgrid_z,[id]')].filter((e) => shown(e) && e.querySelector('canvas'));
  for (const h of hosts) for (const a of [h, h.id]) { if (!a) continue;
    for (const ns of [window.RealGrid, window.Grids, window.RealGridJS]) { try { if (ns && ns.getGridInstance) add(ns.getGridInstance(a), h); } catch (e) {} } }
  for (const ns of [window.RealGrid, window.Grids, window.RealGridJS]) { try { if (ns && ns.getActiveGrid) add(ns.getActiveGrid(), null); } catch (e) {} }
  const hostOf = (g) => { try { const c = g.getContainer && g.getContainer(); if (c && c.nodeType) return c; } catch (e) {}
    try { const id = g.containerId || g._containerId || (g.container && g.container.id); return id ? document.getElementById(id) : null; } catch (e) { return null; } };
  for (const x of grids) if (!x.el) x.el = hostOf(x.g);
  const canv = [...document.querySelectorAll('canvas')].filter(shown).sort((a, b) => b.clientWidth * b.clientHeight - a.clientWidth * a.clientHeight);
  const count = (g) => { try { return g.getDataSource().getRowCount(); } catch (e) { return -1; } };
  const live = grids.filter((x) => !x.el || shown(x.el)).sort((a, b) => count(b.g) - count(a.g));
  if (arg.mode === 'probe') return {canvas: canv.length, grids: grids.length, rows: live.map((x) => count(x.g)).slice(0, 5)};
  if (arg.mode === 'rects') {             // 보이는 표 그릇 전부(왼쪽 위부터) — 한 화면에 표가 여럿일 때 하나씩 눌러 본다
    const seen = [];
    for (const sel of (arg.containers || []).concat(['.realgrid_z'])) {
      try { for (const c of document.querySelectorAll(sel)) if (shown(c) && !seen.includes(c)) seen.push(c); } catch (e) {}
    }
    return seen.map(box).sort((a, b) => (a.y - b.y) || (a.x - b.x));
  }
  if (arg.mode === 'rect') {
    for (const sel of arg.containers || []) { try { const c = document.querySelector(sel); if (c && shown(c)) return box(c); } catch (e) {} }
    if (live.length && live[0].el) return box(live[0].el);
    return canv.length ? box(canv[0]) : null;
  }
  // data — 원하는 머리글(별칭 포함)의 칸이 다 있는 표에서, 그 칸만 전체 줄
  if (!live.length) return {error: 'no-grid', canvas: canv.length};
  const label = (c) => { const h = c.header; return h && typeof h === 'object' ? (h.text || '') : (h || ''); };
  if (arg.mode === 'all') {               // 표 전체(머리글 그대로) — 엑셀변환이 안 될 때 같은 모양의 엑셀을 만든다
    const g0 = live[0].g;
    const flat0 = [];
    const walk0 = (cs) => { for (const c of cs || []) { if (c && c.columns) walk0(c.columns); else if (c) flat0.push(c); } };
    try { walk0(g0.getColumns()); } catch (e) { return {error: 'no-columns'}; }
    const vis = flat0.filter((c) => c.visible !== false);
    const dp0 = g0.getDataSource();
    const n0 = count(g0);
    const out = [];
    for (let i = 0; i < n0; i++) out.push(vis.map((c) => { try { const v = dp0.getValue(i, c.fieldName || c.name); return v == null ? '' : String(v); } catch (e) { return ''; } }));
    return {heads: vis.map((c) => label(c) || c.fieldName || c.name), rows: out};
  }
  let g = null, pick = null, why = '';
  for (const cand of live) {
    let cols = [];
    try { cols = cand.g.getColumns() || []; } catch (e) { why = 'no-columns'; continue; }
    const flat = [];
    const walk = (cs) => { for (const c of cs || []) { if (c && c.columns) walk(c.columns); else if (c) flat.push(c); } };
    walk(cols);
    const p = [];
    for (const names of arg.heads) {
      const want = names.map(norm);
      // 같은 머리글이 둘일 수 있다(실제 계정과목 표: '구분'이 두 칸) — 보이는 칸을 먼저
      const hit = (x) => want.includes(norm(label(x))) || want.includes(norm(x.fieldName)) || want.includes(norm(x.name));
      const c = flat.find((x) => hit(x) && x.visible !== false) || flat.find(hit);
      if (!c) { why = 'no-column:' + names[0] + ' (칸 ' + flat.map(label).filter(Boolean).slice(0, 12).join('/') + ')'; break; }
      p.push(c.fieldName || c.name);
    }
    if (p.length === arg.heads.length) { g = cand.g; pick = p; break; }
  }
  if (!g) return {error: why || 'no-grid'};
  const dp = g.getDataSource();
  const n = count(g);
  const rows = [];
  for (let i = 0; i < n; i++) rows.push(pick.map((f) => { try { const v = dp.getValue(i, f); return v == null ? '' : String(v); } catch (e) { return ''; } }));
  return {rows};
}"""


def _grid(page, mode: str, heads=None, containers=()):
    """모든 탭 · 프레임에서(나중에 열린 탭부터) 표 부품을 찾는다 → (탭, 결과). 못 찾으면 (None, 마지막 결과)."""
    last = None
    for pg in reversed(_pages(page)):
        for fr in _frames_of(pg):
            try:
                r = fr.evaluate(GRID_JS, {"mode": mode, "heads": heads or [], "containers": list(containers)})
            except Exception:  # noqa: BLE001 — 로딩 중 · 다른 출처 프레임
                continue
            if mode in ("rect", "rects") and r:
                return pg, r
            if mode in ("data", "all") and isinstance(r, dict):
                if r.get("rows") is not None:
                    return pg, r
                last = r
    return None, last


def grid_probe(page) -> str:
    """표를 못 찾았을 때 덧붙일 짧은 단서 — 그림 표 · 표 객체 수(값 없음)."""
    canvas = grids = 0
    rows: list = []
    for pg in _pages(page):
        for fr in _frames_of(pg):
            try:
                r = fr.evaluate(GRID_JS, {"mode": "probe", "heads": []})
            except Exception:  # noqa: BLE001
                continue
            if isinstance(r, dict):
                canvas += int(r.get("canvas") or 0)
                grids += int(r.get("grids") or 0)
                rows += list(r.get("rows") or [])
    return f"그림 표 {canvas}개 · 표 객체 {grids}개" + (f"(줄 {', '.join(str(x) for x in rows[:3])})" if rows else "")


def _aliases(heads, cfg: dict) -> list[list[str]]:
    alias = cfg.get("header_alias") or {}
    return [[str(h)] + [str(x) for x in (alias.get(h) or [])] for h in heads]


def _right_click_first_row(page, header: str, *, timeout_ms: int, sleep, now, cfg: dict | None = None):
    """표 머리글(예: Code) 바로 아래 첫 줄을 우클릭한다 — 위하고 표는 우클릭 메뉴에 '엑셀변환'이 있다.
    머리글이 글자 요소로 없으면(그림으로 그린 표) 표 부품 · 그림 표의 자리에서 머리글 아래(grid_first_row_offset)를 누른다."""
    cfg = cfg or {}
    names = _aliases([header], cfg)[0]
    hit = None
    for i, name in enumerate(names):
        hit = find_text(page, name, timeout_ms=timeout_ms if i == 0 else 1500, sleep=sleep, now=now)
        if hit is not None:
            break
    if hit is None:
        pg, rect = _grid(page, "rect", containers=[str(x) for x in (cfg.get("grid_containers") or [])])
        if not rect:
            raise StepFailed(f"[표 찾기] 머리글 '{header}' 을(를) 찾지 못했습니다(표가 아직 안 그려졌거나 자료가 없음 · {grid_probe(page)}).")
        x = rect["x"] + min(rect["w"] * 0.25, 160)
        y = rect["y"] + float(cfg.get("grid_first_row_offset", 45))
        pg.mouse.click(x, y)
        sleep(0.3)
        pg.mouse.click(x, y, button="right")
        return pg
    pg, el = hit
    box = el.bounding_box()
    if not box:
        raise StepFailed(f"[표 찾기] 머리글 '{header}' 의 위치를 알 수 없습니다.")
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] * 1.6
    pg.mouse.click(x, y)                                     # 줄을 고른 뒤(기록된 사람 동작도 그렇다)
    sleep(0.3)
    pg.mouse.click(x, y, button="right")
    return pg


def export_vendor_tab(page, cfg: dict, tab: str, dest_base: Path, client: str, *, timeout_ms: int,
                      sleep=time.sleep, now=time.monotonic) -> Path:
    """거래처등록의 한 탭을 엑셀로 받아 '<수임처>_거래처등록_<탭>' 으로 저장한다."""
    v = cfg.get("vendor") or {}
    click_text(page, tab, f"{tab} 탭", timeout_ms=timeout_ms, sleep=sleep, now=now)
    sleep(float(v.get("tab_wait_seconds", 2.0)))
    heads = list(v.get("header_texts") or ["Code"])
    name = str(v.get("file_name") or "{client}_거래처등록_{tab}").format(client=_safe(client), tab=tab)
    if str(v.get("mode") or "read") == "read":
        # 표를 바로 읽는다(2026-12-15 사용자: "거래처등록에서 엑셀 다운로드가 안 되네. 여기도 그냥 읽어서 처리하게") —
        # 표 그릇의 첫 줄을 눌러 '지금 쓰는 표'로 만들고, 머리글(Code)이 있는 표를 머리글 그대로 엑셀로. 값은 이 PC 안에서만.
        return read_grid_to_xlsx(page, cfg, dest_base / f"{name}.xlsx", tab, need=heads[0],
                                 timeout_ms=timeout_ms, sleep=sleep, now=now)
    pg = _right_click_first_row(page, heads[0], timeout_ms=timeout_ms, sleep=sleep, now=now, cfg=cfg)
    sleep(0.4)
    menu = find_text(page, str(v.get("context_menu_text") or "엑셀변환"), timeout_ms=5000, sleep=sleep, now=now)
    if menu is None:
        # 우클릭 메뉴가 안 뜨면 — 줄을 누른 표(지금 쓰는 표)를 그대로 읽어 같은 모양의 엑셀로(값은 이 PC 안에서만)
        return _grid_to_xlsx(page, dest_base / f"{name}.xlsx", tab)
    mpg, item = menu
    try:
        with mpg.expect_download(timeout=timeout_ms) as dl:
            item.click()
    except Exception:  # noqa: BLE001 — 파일이 내려오지 않았다
        return _grid_to_xlsx(page, dest_base / f"{name}.xlsx", tab)
    suffix = Path(str(getattr(dl.value, "suggested_filename", "") or "x.xlsx")).suffix or ".xlsx"
    dest = dest_base / f"{name}{suffix}"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dl.value.save_as(str(dest))
    done = find_text(page, str(v.get("done_text") or ""), timeout_ms=8000, sleep=sleep, now=now) if v.get("done_text") else None
    if done is not None or v.get("done_button_text"):
        ok = find_text(page, str(v.get("done_button_text") or "확인"), timeout_ms=5000, sleep=sleep, now=now)
        if ok is not None:
            ok[1].click()
    sleep(0.5)
    _ = pg
    return dest


def read_grid_to_xlsx(page, cfg: dict, dest: Path, tab: str, *, need: str = "Code", timeout_ms: int = 20000,
                      sleep=time.sleep, now=time.monotonic) -> Path:
    """화면의 표 그릇을 하나씩 눌러(그림 표는 누른 표만 꺼낼 수 있다) 머리글에 need(별칭 포함)가 있는 표 중 줄이 가장 많은 것을
    머리글 그대로 엑셀로. 표가 그려지기를 timeout 까지 기다린다."""
    import openpyxl
    names = {_norm(x) for x in _aliases([need], cfg)[0]}
    containers = [str(x) for x in (cfg.get("grid_containers") or [])]
    deadline = now() + timeout_ms / 1000
    best = None
    while best is None:
        gp, rects = _grid(page, "rects", containers=containers)
        for rect in rects or []:
            try:
                gp.mouse.click(rect["x"] + min(rect["w"] * 0.25, 160), rect["y"] + float(cfg.get("grid_first_row_offset", 45)))
                sleep(0.4)
            except Exception:  # noqa: BLE001
                continue
            _pg, res = _grid(page, "all")
            if res and res.get("rows") is not None and names & {_norm(h) for h in res.get("heads") or []}:
                if best is None or len(res["rows"]) > len(best["rows"]):
                    best = res
        if best is not None or now() >= deadline:
            break
        sleep(0.5)
    if best is None:
        raise StepFailed(f"[{tab} 표 읽기] 머리글 '{need}' 이(가) 있는 표를 읽지 못했습니다({grid_probe(page)}).")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = tab[:31] or "Sheet1"
    ws.append(list(best["heads"]))
    for row in best["rows"]:
        ws.append(list(row))
    dest.parent.mkdir(parents=True, exist_ok=True)
    wb.save(dest)
    return dest


def _norm(t) -> str:
    return "".join(str(t or "").split()).lower()


def _grid_to_xlsx(page, dest: Path, tab: str) -> Path:
    """지금 쓰는 표(그림 표 — Grids.getActiveGrid)를 머리글 그대로 엑셀로. 엑셀변환이 안 될 때."""
    import openpyxl
    _pg, res = _grid(page, "all")
    if not res or res.get("rows") is None:
        why = (res or {}).get("error", "") if isinstance(res, dict) else ""
        raise StepFailed(f"[{tab} 엑셀변환] 우클릭 메뉴에 '엑셀변환'이 뜨지 않았고 표도 읽지 못했습니다({grid_probe(page)}{' · ' + why if why else ''}).")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = tab[:31] or "Sheet1"
    ws.append(list(res["heads"]))
    for row in res["rows"]:
        ws.append(list(row))
    dest.parent.mkdir(parents=True, exist_ok=True)
    wb.save(dest)
    return dest


# 화면의 표를 머리글 위치로 읽는다 — 머리글 칸(글자가 정확히 같은 것)의 가로 범위 아래에 놓인 글자들을 줄(세로 위치)로 묶는다.
_READ_GRID_JS = r"""
(heads) => {
  const vis = (e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0 && r.bottom > 0 && r.top < innerHeight; };
  const leaves = [];
  for (const e of document.querySelectorAll('body *')) {
    if (e.children.length) continue;
    const t = (e.innerText || e.textContent || '').trim();
    if (!t || !vis(e)) continue;
    leaves.push([e, t, e.getBoundingClientRect()]);
  }
  const cols = [];
  for (const h of heads) {
    const c = leaves.filter(([e, t]) => t === h);
    if (!c.length) return {error: 'no-header:' + h};
    cols.push(c);
  }
  // 같은 줄(세로 위치가 비슷)에 모든 머리글이 있는 조합 — 첫 머리글 후보마다 맞춰 본다
  let pick = null;
  for (const first of cols[0]) {
    const y = first[2].top;
    const row = [first];
    for (const c of cols.slice(1)) {
      const m = c.find(([e, t, r]) => Math.abs(r.top - y) < 6);
      if (!m) break;
      row.push(m);
    }
    if (row.length === heads.length) { pick = row; break; }
  }
  if (!pick) return {error: 'no-header-row'};
  // 칸의 가로 범위 — 머리글 칸 요소의 부모(칸 테두리)가 더 넓으면 그것을 쓴다
  const span = pick.map(([e]) => { let x = e; let r = e.getBoundingClientRect();
    for (let d = 0; d < 3 && x.parentElement; d++) { const pr = x.parentElement.getBoundingClientRect(); if (pr.width < r.width * 6 && pr.height < r.height * 3) { r = pr; x = x.parentElement; } }
    return [r.left, r.right]; });
  const top = Math.max(...pick.map(([, , r]) => r.bottom));
  const rows = {};
  for (const [e, t, r] of leaves) {
    if (r.top < top - 1) continue;
    const cx = (r.left + r.right) / 2;
    const i = span.findIndex(([a, b]) => cx >= a && cx <= b);
    if (i < 0) continue;
    const key = Math.round((r.top + r.bottom) / 2 / 4);
    (rows[key] = rows[key] || {})[i] = t;
  }
  const out = Object.keys(rows).map(Number).sort((a, b) => a - b).map((k) => heads.map((_, i) => rows[k][i] || ''));
  const head = pick[0][0].getBoundingClientRect();
  return {rows: out, x: (span[0][0] + span[span.length - 1][1]) / 2, y: head.bottom + 120};
}
"""


def read_accounts(page, cfg: dict, *, timeout_ms: int, sleep=time.sleep, now=time.monotonic) -> list[list[str]]:
    """계정과목및적요등록의 표를 아래로 내리며 읽는다 → [[코드, 계정과목, 구분, 사용, 관계], …](코드 순)."""
    acc = cfg.get("accounts") or {}
    heads = list(acc.get("header_texts") or ["Code", "계정과목", "구분", "사용", "관계"])
    # 먼저 표 부품 객체에서 전체 줄을 한 번에(그림으로 그린 표 · 스크롤 없이) — 없으면 화면 글자로 읽는다
    deadline = now() + timeout_ms / 1000
    last = None
    clicked = False
    while True:
        _pg, res = _grid(page, "data", _aliases(heads, cfg))
        if (res is None or res.get("rows") is None) and not clicked:
            # 그림 표(RealGridJS)는 칸을 한 번 눌러 '지금 쓰는 표'가 되어야 Grids.getActiveGrid() 로 꺼낼 수 있다(2026-12-15 콘솔 확인).
            # 계정과목 화면에는 표가 둘(계정 목록 · 적요) — 표 그릇마다 눌러 보고 머리글이 맞는 표를 읽는다.
            clicked = True
            gp, rects = _grid(page, "rects", containers=[str(x) for x in (cfg.get("grid_containers") or [])])
            for rect in rects or []:
                try:
                    gp.mouse.click(rect["x"] + min(rect["w"] * 0.25, 160), rect["y"] + float(cfg.get("grid_first_row_offset", 45)))
                    sleep(0.4)
                except Exception:  # noqa: BLE001
                    continue
                _pg2, res2 = _grid(page, "data", _aliases(heads, cfg))
                if res2 is not None and res2.get("rows") is not None:
                    res = res2
                    break
                last = res2 or last
            if res is None or res.get("rows") is None:
                continue
        if res is not None and res.get("rows") is not None:
            got = {}
            for row in res["rows"]:
                code = str(row[0]).strip()
                if code.isdigit():
                    got.setdefault(code, [str(x).strip() for x in row])
            if got:
                return [got[k] for k in sorted(got, key=int)]
        last = res or last
        if find_text(page, heads[1], timeout_ms=0, sleep=sleep, now=now) is not None or now() >= deadline:
            break
        sleep(0.5)
    hit = find_text(page, heads[1], timeout_ms=1000, sleep=sleep, now=now)
    if hit is None:
        why = (last or {}).get("error", "") if isinstance(last, dict) else ""
        raise StepFailed(f"[계정과목 표] 머리글을 찾지 못했습니다({grid_probe(page)}{' · ' + why if why else ''}).")
    pg = hit[0]
    got: dict[str, list[str]] = {}
    still = 0
    for _ in range(int(acc.get("scroll_rounds", 80))):
        res = None
        for fr in _frames_of(pg):
            try:
                r = fr.evaluate(_READ_GRID_JS, heads)
            except Exception:  # noqa: BLE001
                continue
            if isinstance(r, dict) and r.get("rows") is not None:
                res = r
                break
        if res is None:
            raise StepFailed("[계정과목 표] 표를 읽지 못했습니다 — 글자가 아닌 그림(canvas)으로 그려진 표일 수 있습니다.")
        before = len(got)
        for row in res["rows"]:
            code = str(row[0]).strip()
            if code.isdigit():
                got.setdefault(code, [str(x).strip() for x in row])
        still = still + 1 if len(got) == before else 0
        if still >= 2:
            break
        try:
            pg.mouse.move(res["x"], res["y"])
            pg.mouse.wheel(0, 600)
        except Exception:  # noqa: BLE001
            break
        sleep(0.4)
    if not got:
        raise StepFailed("[계정과목 표] 읽은 줄이 없습니다.")
    return [got[k] for k in sorted(got, key=int)]


def write_accounts(rows: list[list[str]], heads: list[str], dest: Path) -> Path:
    """읽은 계정과목 표 → 엑셀(첫 칸은 '코드' — 수임처 계정표 가져오기가 읽는 머리글)."""
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "계정과목"
    ws.append(["코드"] + [h for h in heads[1:]])
    for r in rows:
        ws.append([int(r[0])] + r[1:])
    dest.parent.mkdir(parents=True, exist_ok=True)
    wb.save(dest)
    return dest


def _safe(name: str) -> str:
    from kafa.fetch.plan import safe_name
    return safe_name(name)


def run_basics(page, client: str, dest: Path, *, config_dir: str | None = None, sleep=time.sleep,
               now=time.monotonic, on_step=None, should_stop=None) -> tuple[list[Path], list[str]]:
    """수임처 회계 화면에서 거래처등록(탭마다) · 계정과목을 받아 dest 에 저장 → (파일들, 안 된 것들). 탭 하나가 안 돼도 나머지는 계속.
    should_stop: '수집 중단'을 눌렀나 — 탭 사이마다 보고, 눌렀으면 받은 것까지만 돌려준다."""
    stopped = should_stop or (lambda: False)
    cfg = settings(config_dir)
    say = on_step or (lambda _m: None)
    t = int(cfg.get("timeout_ms", 20000))
    menu = str(cfg.get("menu_text") or "기초정보관리 / 데이터관리")
    files: list[Path] = []
    problems: list[str] = []
    v = cfg.get("vendor") or {}
    say("기초정보관리 열기")
    click_text(page, menu, "기초정보관리", timeout_ms=t, sleep=sleep, now=now)
    sleep(float(cfg.get("menu_wait_seconds", 1.5)))
    say("거래처등록")
    click_text(page, str(v.get("screen_text") or "거래처등록"), "거래처등록", timeout_ms=t, sleep=sleep, now=now)
    for tab in v.get("tabs") or ["일반", "금융", "카드"]:
        if stopped():
            return files, problems
        say(f"거래처등록 › {tab}")
        try:
            files.append(export_vendor_tab(page, cfg, str(tab), dest, client, timeout_ms=t, sleep=sleep, now=now))
        except StepFailed as e:
            problems.append(str(e))
    acc = cfg.get("accounts") or {}
    if acc and not stopped():
        say("계정과목및적요등록")
        try:
            click_text(page, menu, "기초정보관리", timeout_ms=t, sleep=sleep, now=now)
            sleep(float(cfg.get("menu_wait_seconds", 1.5)))
            click_text(page, str(acc.get("screen_text") or "계정과목및적요등록(회계)"), "계정과목및적요등록",
                       timeout_ms=t, sleep=sleep, now=now)
            heads = list(acc.get("header_texts") or ["Code", "계정과목", "구분", "사용", "관계"])
            rows = read_accounts(page, cfg, timeout_ms=t, sleep=sleep, now=now)
            name = str(acc.get("file_name") or "{client}_계정과목및적요등록").format(client=_safe(client))
            files.append(write_accounts(rows, heads, dest / f"{name}.xlsx"))
        except StepFailed as e:
            problems.append(str(e))
    if problems and not files:
        raise StepFailed(" / ".join(problems))
    return files, problems
