"""위하고 콘솔 통로 — Claude(Code)가 로그인된 위하고 창에 콘솔 스크립트를 보내고 **가린 결과**를 받아 고쳐 가며 맞추는 통로.

  python -m kafa.collect console [--base 폴더] [--port 8766]   위하고 창을 열어 두고(사람이 로그인) 요청을 기다린다
  python -m kafa.collect js 파일.js [--tab N] [--frame N]       그 창에서 스크립트를 돌리고 결과(가린 것)를 찍는다
  python -m kafa.collect inspect                               지금 화면의 구조(탭 · 프레임 · 요소, 값 가림)
  python -m kafa.collect save 파일.js --client 이름 --name 거래처등록_일반
        스크립트가 {"headers": [...], "rows": [[...], ...]} 를 돌려주면 kafa 폴더 6_기초정보/<수임처>/<수임처>_<name>.xlsx 로 쓴다
        (값은 이 PC 파일에만 — 화면에는 건수 · 칸 이름만).

**Claude 에게 넘어가는 것은 가린 결과뿐이다**(CLAUDE.md 보안 제0원칙 — mask_value): 이어진 숫자 · 5자리 넘는 숫자는 #,
수임처 이름 · 회사 표기가 든 글자는 ‹이름›, 표의 한글 값은 첫 글자만(메뉴 · 머리글 같은 화면 글자와 headers · columns · tabs … 아래는 그대로).
머리글 · 메뉴 글자를 보이려면 결과의 headers · columns · tabs · menu · texts · buttons 키 아래에 둔다(값을 그 아래 두지 않는다).
로그인 · 비밀번호는 다루지 않는다. 127.0.0.1 에서만 듣는다.
"""
from __future__ import annotations

import json
import queue
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

DEFAULT_PORT = 8766
_MARKS = ("(주)", "㈜", "주식회사", "(유)", "유한회사", "(재)", "(사)", "상사", "상회", "법인")

HELPER_JS = r"""
() => { window.__kafa = window.__kafa || { mask: (v) => { const s = String(v ?? ''); return s ? s[0] + '*'.repeat(Math.max(0, Math.min(s.length - 1, 6))) : ''; } }; return true; }
"""

# 저장 · 전송은 사람만 — 스크립트가 만든 클릭(isTrusted=false)이 이 글자의 버튼에 닿으면 막고 기록한다(사람이 누른 클릭은 그대로).
# 단축키(Ctrl/⌘ 조합 · F키)도 스크립트가 보낸 것은 막는다. 글자는 config/fetch/wehago.yaml human_only_buttons.
GUARD_JS = r"""
(words) => {
  window.__kafa = window.__kafa || {};
  window.__kafa.words = words;
  window.__kafa.blocked = window.__kafa.blocked || [];
  if (window.__kafa.guarded) return 'already';
  window.__kafa.guarded = true;
  const hit = (el) => {
    // 누른 것이 속한 '버튼'(가장 가까운 button · a · role=button · 입력 버튼) 자신의 글자만 본다 — 감싼 칸 전체를 보지 않는다
    let x = el;
    for (let d = 0; x && d < 5; x = x.parentElement, d++) {
      if (x.matches && x.matches('button, a, [role="button"], input[type="button"], input[type="submit"], [onclick]')) break;
    }
    if (!x || !x.matches) x = el;
    const t = ((x.innerText || x.textContent || x.value || x.title || (x.getAttribute && x.getAttribute('aria-label'))) || '').replace(/\s+/g, '');
    return t && t.length <= 12 && window.__kafa.words.some((w) => t.includes(w)) ? t : '';
  };
  const stop = (e, why) => { e.stopImmediatePropagation(); e.preventDefault(); window.__kafa.blocked.push(why); };
  for (const type of ['click', 'mousedown', 'mouseup', 'dblclick', 'pointerdown', 'pointerup']) {
    document.addEventListener(type, (e) => { if (!e.isTrusted) { const t = hit(e.target); if (t) stop(e, type + ':' + t); } }, true);
  }
  document.addEventListener('keydown', (e) => {
    if (!e.isTrusted && (e.ctrlKey || e.metaKey || /^F\d{1,2}$/.test(e.key))) stop(e, 'key:' + e.key);
  }, true);
  document.addEventListener('submit', (e) => { if (!e.isTrusted) stop(e, 'submit'); }, true);
  return 'installed';
}
"""
SAFE_KEYS = {"Tab", "Shift+Tab", "Enter", "Escape", "Backspace", "Delete", "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight",
             "Home", "End", "Space"}


_SEQ = re.compile(r"\d[\d\- ]{6,}\d")       # 카드 · 사업자 · 계좌 · 전화번호처럼 이어진 숫자
_RUN = re.compile(r"\d{5,}")
_HANGUL = re.compile(r"[가-힣]")
_STRUCT_KEYS = {"headers", "header", "columns", "labels", "menu", "texts", "tabs", "buttons"}
_UI_WORDS = {"일반", "금융", "카드", "확인", "취소", "닫기", "조회", "엑셀변환", "거래처등록", "거래처명", "계정과목", "구분", "사용", "관계",
             "기초정보관리 / 데이터관리", "계정과목및적요등록(회계)", "전체", "자산", "부채", "자본", "매출", "매출원가", "판관비",
             "기타", "제조", "도급", "분양", "회계", "엑셀 내려받기가 완료되었습니다"}


def _vocab(config_dir=None) -> set[str]:
    """그대로 보여도 되는 화면 글자 — 메뉴 · 버튼 · 머리글(config/fetch/wehago_basics_flow.yaml 의 글자 포함)."""
    from kafa.fetch.basics_script import settings
    out = set(_UI_WORDS)

    def walk(v):
        if isinstance(v, dict):
            for x in v.values():
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)
        elif isinstance(v, str):
            out.add(v)
    try:
        walk(settings(config_dir))
    except Exception:  # noqa: BLE001
        pass
    return out


def _mask_str(s: str, names, vocab, structural: bool, limit: int) -> str:
    for n in sorted({str(x) for x in names if x}, key=len, reverse=True):
        s = s.replace(n, "‹이름›")
    s = _RUN.sub(lambda m: "#" * len(m.group(0)), _SEQ.sub(lambda m: re.sub(r"\d", "#", m.group(0)), s))
    if any(m in s for m in _MARKS):
        return "‹이름›"
    if _HANGUL.search(s) and not structural and s.strip() not in vocab:
        t = s.strip()
        return (t[0] + "*" * min(len(t) - 1, 6)) if t else s           # 표의 값(거래처 · 계정 이름 등)은 첫 글자만
    return s if len(s) <= limit else s[:limit] + "…"


def mask_value(v, names=(), *, limit: int = 60, vocab=None, structural: bool = False):
    """결과를 Claude 에 넘기기 전에 가린다.
    - 이어진 숫자(카드 · 사업자 · 계좌 · 전화)와 5자리 넘는 숫자는 #, 큰 수(10만 이상 — 금액)는 자릿수만
    - 수임처 이름 · 회사 표기((주) · 상사 …)가 든 글자는 ‹이름›
    - 한글 글자는 화면 글자(메뉴 · 머리글 · config 글자)이거나 headers · columns · labels · tabs · menu · texts · buttons 아래가 아니면 첫 글자만
    - 영문 · 기호(id · class · 태그)는 그대로(길면 자름)"""
    vocab = _vocab() if vocab is None else vocab
    if isinstance(v, dict):
        return {str(_mask_str(str(k), names, vocab, True, 40)):
                mask_value(x, names, limit=limit, vocab=vocab, structural=structural or str(k).lower() in _STRUCT_KEYS)
                for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        out = [mask_value(x, names, limit=limit, vocab=vocab, structural=structural) for x in v[:200]]
        return out + ([f"… 외 {len(v) - 200}개"] if len(v) > 200 else [])
    if isinstance(v, bool) or v is None:
        return v
    if isinstance(v, (int, float)):
        return v if abs(v) < 100000 else "#" * len(str(int(abs(v))))
    return _mask_str(str(v), names, vocab, structural, limit)


def _target(page, tab, frame):
    from kafa.fetch.inspect import _frames_of, _pages
    pages = _pages(page)
    pg = pages[int(tab)] if tab is not None and int(tab) < len(pages) else pages[-1]
    frames = _frames_of(pg)
    fr = frames[int(frame)] if frame is not None and int(frame) < len(frames) else frames[0]
    return pg, fr


def _wrap(js: str) -> str:
    """스크립트 본문(마지막에 return) 또는 함수 식 — 둘 다 받는다."""
    t = js.strip()
    if t.startswith("(") or t.startswith("async") or t.startswith("function"):
        return t
    return "async () => {\n" + t + "\n}"


def _tabs(page, names) -> list:
    from kafa.fetch.inspect import _frames_of, _pages, _title_of, _url_of
    out = []
    for i, pg in enumerate(_pages(page)):
        out.append({"tab": i, "title": mask_value(_title_of(pg), names), "url": mask_value(_url_of(pg), names),
                    "frames": [mask_value(_url_of(fr), names) for fr in _frames_of(pg)]})
    return out


def human_only(config_dir=None) -> list[str]:
    """사람만 누르는 버튼 글자(저장 · 전송 …) — config/fetch/wehago.yaml human_only_buttons."""
    from kafa.collect import _cfg
    words = _cfg(config_dir).get("human_only_buttons") or ["저장", "전송", "확정", "승인", "삭제", "마감"]
    return [str(w).replace(" ", "") for w in words if str(w).strip()]


def _guard(fr, words) -> None:
    try:
        fr.evaluate(HELPER_JS)
        fr.evaluate(GUARD_JS, words)
    except Exception:  # noqa: BLE001 — 로딩 중인 프레임
        pass


def guard_all(page, words) -> None:
    """모든 탭 · 프레임에 저장 막기를 심는다(요청마다 — 새로 열린 화면에도)."""
    from kafa.fetch.inspect import _frames_of, _pages
    for pg in _pages(page):
        for fr in _frames_of(pg):
            _guard(fr, words)


def load_rows(path: Path) -> list[dict]:
    """입력할 값 — 이 PC 의 파일(엑셀 첫 시트 · CSV · JSON 배열)을 [{칸: 값}] 로. 값은 창에만 들어가고 Claude 에게는 가지 않는다."""
    import csv
    import json as _json
    p = Path(path)
    if p.suffix.lower() == ".json":
        data = _json.loads(p.read_text(encoding="utf-8"))
        return [dict(r) for r in data if isinstance(r, dict)]
    if p.suffix.lower() == ".csv":
        raw = p.read_bytes()
        text = next((raw.decode(e) for e in ("utf-8-sig", "cp949") if _decodes(raw, e)), "")
        return [dict(r) for r in csv.DictReader(text.splitlines())]
    import openpyxl
    ws = openpyxl.load_workbook(p, read_only=True, data_only=True).worksheets[0]
    rows = list(ws.values)
    if not rows:
        return []
    heads = [str(h or "").strip() or f"칸{i + 1}" for i, h in enumerate(rows[0])]
    return [{h: ("" if v is None else v) for h, v in zip(heads, r)} for r in rows[1:] if any(v not in (None, "") for v in r)]


def _decodes(raw: bytes, enc: str) -> bool:
    try:
        raw.decode(enc)
        return True
    except UnicodeDecodeError:
        return False


def _value(rows: list[dict], ref) -> str:
    """'3:계정코드' → 3번째 줄(1부터)의 그 칸 값(이 PC 에서만 쓰인다)."""
    n, _, col = str(ref).partition(":")
    i = int(n) - 1
    if not (0 <= i < len(rows)) or col not in rows[i]:
        raise ValueError(f"값을 찾지 못했습니다: {n}번째 줄 · '{col}' 칸")
    v = rows[i][col]
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v)


def handle(page, req: dict, *, base: Path, names=(), words=None) -> dict:
    """요청 하나 — 창이 있는 스레드에서만 부른다(Playwright 는 한 스레드에서)."""
    from kafa.collect import mask_lines
    kind = req.get("kind")
    words = list(words) if words is not None else human_only()
    if kind == "tabs":
        return {"ok": True, "tabs": _tabs(page, names)}
    if kind == "inspect":
        from kafa.fetch.inspect import inspect_page
        return {"ok": True, "lines": mask_lines(inspect_page(page), names)}
    guard_all(page, words)                                       # 무엇을 하든 저장 · 전송은 막아 둔 채로
    pg, fr = _target(page, req.get("tab"), req.get("frame"))
    rows: list[dict] = []
    if req.get("data"):
        try:
            rows = load_rows(Path(str(req["data"])))
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": f"값 파일을 읽지 못했습니다({type(e).__name__})."}
    if kind in ("keys", "click"):
        return _input(pg, req, rows, words, names)
    try:
        if rows:
            fr.evaluate("(d) => { window.__kafa.data = d; return d.length; }", rows)
        result = fr.evaluate(_wrap(str(req.get("js") or "")))
    except Exception as e:  # noqa: BLE001 — 스크립트 오류는 그대로(가려서) 돌려준다
        return {"ok": False, "error": mask_value(f"{type(e).__name__}: {e}"[:400], names, limit=400, structural=True)}
    if kind == "save":
        return _save(result, base=base, client=str(req.get("client") or ""), name=str(req.get("name") or "data"))
    out = {"ok": True, "result": mask_value(result, names)}
    if rows:
        out["data"] = {"rows": len(rows), "columns": mask_value(list(rows[0]), names, structural=True)}
    blocked = _blocked(fr)
    if blocked:
        out["blocked"] = mask_value(blocked, names, structural=True)       # 스크립트가 저장 · 전송을 누르려다 막힌 것
    return out


def _blocked(fr) -> list:
    try:
        r = fr.evaluate("() => { const b = (window.__kafa && window.__kafa.blocked) || []; window.__kafa.blocked = []; return b; }")
    except Exception:  # noqa: BLE001
        return []
    return [str(x) for x in r] if isinstance(r, list) else []


_HIT_JS = r"""
([x, y, words]) => {
  const el = document.elementFromPoint(x, y);
  let b = el;
  for (let d = 0; b && d < 5; b = b.parentElement, d++) {
    if (b.matches && b.matches('button, a, [role="button"], input[type="button"], input[type="submit"], [onclick]')) break;
  }
  if (!b || !b.matches) b = el;
  if (!b) return '';
  const t = ((b.innerText || b.textContent || b.value || b.title || '') + '').replace(/\s+/g, '');
  return t && t.length <= 12 && words.some((w) => t.includes(w)) ? t : '';
}
"""


def _input(pg, req: dict, rows: list[dict], words, names) -> dict:
    """사람처럼 누르기 · 치기 — 칸을 클릭하고(click) 값을 친다(keys). 친 값은 이 PC 의 파일에서 가져오고 돌려주지 않는다.
    저장 · 전송 글자가 있는 자리는 누르지 않는다. 키는 칸 이동 · 지우기 같은 것만(SAFE_KEYS) — Ctrl · F 키는 보내지 않는다."""
    try:
        if req["kind"] == "click":
            if req.get("selector"):
                el = pg.query_selector(str(req["selector"]))
                if el is None:
                    return {"ok": False, "error": "그 요소를 찾지 못했습니다."}
                box = el.bounding_box() or {}
                x, y = box.get("x", 0) + box.get("width", 0) / 2, box.get("y", 0) + box.get("height", 0) / 2
            else:
                if req.get("x") is None or req.get("y") is None:
                    return {"ok": False, "error": "누를 자리(--x --y 또는 --selector)를 주세요."}
                x, y = float(req["x"]), float(req["y"])
            hit = pg.evaluate(_HIT_JS, [x, y, list(words)])
            if hit:
                return {"ok": False, "error": f"'{hit}' 은(는) 사람이 직접 누르는 버튼입니다(저장 · 전송은 프로그램이 누르지 않습니다)."}
            pg.mouse.click(x, y, button="right" if req.get("right") else "left",
                           click_count=2 if req.get("double") else 1)
            return {"ok": True, "clicked": [round(x), round(y)]}
        typed = 0
        if req.get("value_ref"):
            v = _value(rows, req["value_ref"])
            pg.keyboard.type(v, delay=20)
            typed = len(v)
        for k in [str(k).strip() for k in (req.get("keys") or []) if str(k).strip()]:
            if k not in SAFE_KEYS:
                return {"ok": False, "error": f"'{k}' 키는 보내지 않습니다(칸 이동 · 지우기 키만: {', '.join(sorted(SAFE_KEYS))})."}
            pg.keyboard.press(" " if k == "Space" else k)
        return {"ok": True, "typed_chars": typed}
    except ValueError as e:
        return {"ok": False, "error": str(e)}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": mask_value(f"{type(e).__name__}: {e}"[:300], names, limit=300, structural=True)}


def _save(result, *, base: Path, client: str, name: str) -> dict:
    import openpyxl

    from kafa.fetch.plan import safe_name
    if not client:
        return {"ok": False, "error": "--client 로 수임처를 주세요."}
    if not isinstance(result, dict) or not isinstance(result.get("rows"), list):
        return {"ok": False, "error": '스크립트가 {"headers": [...], "rows": [[...], ...]} 를 돌려주지 않았습니다.'}
    heads = [str(h) for h in (result.get("headers") or [])]
    rows = [r for r in result["rows"] if isinstance(r, (list, tuple))]
    folder = Path(base) / "6_기초정보" / safe_name(client)
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / f"{safe_name(client)}_{safe_name(name)}.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = safe_name(name)[:30] or "data"
    if heads:
        ws.append(heads)
    for r in rows:
        ws.append([x if isinstance(x, (int, float)) else str(x) for x in r])
    wb.save(dest)
    widths = sorted({len(r) for r in rows})
    return {"ok": True, "saved": f"6_기초정보/‹수임처›/‹수임처›_{safe_name(name)}.xlsx", "rows": len(rows),
            "headers": mask_value(heads, [client], structural=True), "row_widths": widths}


class Bridge:
    """창 하나를 열어 두고 요청을 차례로 처리한다(요청은 HTTP 스레드에서 오고, 실행은 이 스레드에서)."""

    def __init__(self, page, *, base: Path, names=()):
        self.page, self.base, self.names = page, Path(base), list(names)
        self.q: queue.Queue = queue.Queue()
        self.stop = False

    def submit(self, req: dict, timeout: float = 120.0) -> dict:
        box: dict = {}
        done = threading.Event()
        self.q.put((req, box, done))
        if not done.wait(timeout):
            return {"ok": False, "error": "시간이 지났습니다(창이 멈췄거나 스크립트가 오래 걸림)."}
        return box.get("res") or {"ok": False, "error": "결과 없음"}

    def loop(self, *, should_stop=lambda: False) -> None:
        while not (self.stop or should_stop()):
            try:
                req, box, done = self.q.get(timeout=0.5)
            except queue.Empty:
                continue
            try:
                box["res"] = handle(self.page, req, base=self.base, names=self.names)
            except Exception as e:  # noqa: BLE001
                box["res"] = {"ok": False, "error": mask_value(f"{type(e).__name__}: {e}", self.names, limit=300)}
            done.set()


def make_server(bridge: Bridge, port: int) -> ThreadingHTTPServer:
    class H(BaseHTTPRequestHandler):
        def log_message(self, *_a):
            pass

        def do_POST(self):  # noqa: N802
            n = int(self.headers.get("Content-Length") or 0)
            try:
                req = json.loads(self.rfile.read(n) or b"{}")
            except ValueError:
                req = {}
            if self.client_address[0] != "127.0.0.1" or self.headers.get("X-Kafa") != "1":
                self.send_response(403)
                self.end_headers()
                return
            body = json.dumps(bridge.submit(req) if req.get("kind") != "quit" else _quit(bridge),
                              ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
    return ThreadingHTTPServer(("127.0.0.1", port), H)


def _quit(bridge: Bridge) -> dict:
    bridge.stop = True
    return {"ok": True}


def send(req: dict, port: int = DEFAULT_PORT, timeout: float = 130.0) -> dict:
    import urllib.request
    data = json.dumps(req, ensure_ascii=False).encode("utf-8")
    r = urllib.request.Request(f"http://127.0.0.1:{port}/", data=data, method="POST",
                               headers={"Content-Type": "application/json", "X-Kafa": "1"})
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except OSError as e:
        return {"ok": False, "error": f"콘솔 통로가 켜져 있지 않습니다(python -m kafa.collect console). ({type(e).__name__})"}


def serve(base: Path, *, port: int = DEFAULT_PORT, session_factory=None, names=(), on_ready=print,
          wait_login: bool = True) -> None:
    """위하고 창을 열고(사람이 로그인) 요청을 기다린다. 'quit' 요청이나 Ctrl+C 로 끝."""
    from kafa.collect import WehagoSession, _cfg
    from kafa.collect import wait_login as _wait_login
    with (session_factory or WehagoSession)() as page:
        if wait_login:
            _wait_login(page, _cfg(), should_stop=lambda: False, say=on_ready)
        bridge = Bridge(page, base=base, names=names)
        srv = make_server(bridge, port)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        on_ready(f"콘솔 통로가 열렸습니다 — 127.0.0.1:{port}. 다른 창에서 python -m kafa.collect js 파일.js")
        try:
            bridge.loop()
        except KeyboardInterrupt:
            pass
        finally:
            srv.shutdown()
            srv.server_close()
    time.sleep(0)
