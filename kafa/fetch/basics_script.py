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


def _right_click_first_row(page, header: str, *, timeout_ms: int, sleep, now):
    """표 머리글(예: Code) 바로 아래 첫 줄을 우클릭한다 — 위하고 표는 우클릭 메뉴에 '엑셀변환'이 있다."""
    hit = find_text(page, header, timeout_ms=timeout_ms, sleep=sleep, now=now)
    if hit is None:
        raise StepFailed(f"[표 찾기] 머리글 '{header}' 을(를) 찾지 못했습니다(표가 아직 안 그려졌거나 자료가 없음).")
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
    pg = _right_click_first_row(page, heads[0], timeout_ms=timeout_ms, sleep=sleep, now=now)
    sleep(0.4)
    menu = find_text(page, str(v.get("context_menu_text") or "엑셀변환"), timeout_ms=5000, sleep=sleep, now=now)
    if menu is None:
        raise StepFailed(f"[{tab} 엑셀변환] 우클릭 메뉴에 '엑셀변환'이 뜨지 않았습니다(자료가 없는 탭일 수 있습니다).")
    mpg, item = menu
    with mpg.expect_download(timeout=timeout_ms) as dl:
        item.click()
    suffix = Path(str(getattr(dl.value, "suggested_filename", "") or "x.xlsx")).suffix or ".xlsx"
    name = str(v.get("file_name") or "{client}_거래처등록_{tab}").format(client=_safe(client), tab=tab)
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
    hit = find_text(page, heads[1], timeout_ms=timeout_ms, sleep=sleep, now=now)
    if hit is None:
        raise StepFailed("[계정과목 표] 머리글을 찾지 못했습니다.")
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
