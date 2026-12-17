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

# 저장 · 전송은 사람만(2026-12-15 사용자). 창의 **모든 문서**(지금 있는 것 + 나중에 열리는 프레임 · 팝업 — add_init_script)에 심는다.
#  - 막기는 **콘솔 통로가 일하는 동안(busy)만** — 그 밖에는 사람이 그 창에서 평소처럼 저장한다(위하고 자신의 스크립트도 그대로)
#  - 스크립트가 만든 클릭 · 누름 · 터치(isTrusted=false)가 사람만 누르는 버튼(config human_only_buttons)에 닿으면 막고 기록
#  - 스크립트가 보낸 Ctrl/⌘ · F 키, 그 버튼 위의 Enter · Space, submit 이벤트도 막음
#  - form.submit() · requestSubmit() · GET 이 아닌 fetch · XHR 도 막고 기록
#    (스크립트가 저장 함수 · 저장 요청을 직접 부르는 길까지 — 그래도 완전한 보증은 아니다: 마지막 확인은 사람이 저장 전에 화면을 보는 것)
#  - 단어 목록 · 기록은 바깥에서 못 바꾸게 닫아 둔다(Object.freeze · 클로저). 판단은 누른 '버튼'(button · a · role=button · tabindex ·
#    class btn · 클릭 모양 커서) 자신의 이름(글자 · aria-label · title · value · img alt)으로만 — 감싼 칸 전체를 보지 않는다.
GUARD_SRC = r"""
(function (W, A) {
  if (window.__kafaGuard) return;
  W = Object.freeze(W.slice()); A = Object.freeze(A.slice());
  const log = [];
  let own_busy = 0;
  // 통로가 일하는 동안 새로 생긴 프레임 · 팝업도 막히게 — 위 창(top · opener)이 일하는 중이면 같이 본다(같은 출처일 때)
  const up = (w) => { try { return !!(w && w !== window && w.__kafaGuard && w.__kafaGuard.isBusy()); } catch (e) { return false; } };
  const isBusy = () => !!own_busy || up(window.parent) || up(window.top) || up(window.opener);
  const own = (x) => {
    if (!x || !x.getAttribute) return '';
    let t = x.getAttribute('aria-label') || x.title || '';
    if (!t) t = (x.innerText || x.textContent || x.value || '');
    if (!t && x.querySelector) { const im = x.querySelector('img[alt], input[type="image"][alt]'); if (im) t = im.getAttribute('alt') || ''; }
    if (!t && x.alt) t = x.alt;
    return String(t).replace(/\s+/g, '');
  };
  const btnLike = (x) => {
    if (!x || !x.matches) return false;
    if (x.matches('button, a[href], a[role], [role="button"], input[type="button"], input[type="submit"], input[type="image"], [onclick], [tabindex]')) return true;
    if (/(^|[\s_-])(btn|button)/i.test(x.className && x.className.baseVal !== undefined ? x.className.baseVal : (x.className || ''))) return true;
    try { return getComputedStyle(x).cursor === 'pointer' && (x.innerText || '').trim().length <= 20; } catch (e) { return false; }
  };
  const btnOf = (el) => {
    for (let x = el, d = 0; x && d < 6; x = x.parentElement || (x.getRootNode && x.getRootNode().host), d++) {
      if (btnLike(x)) return x;
    }
    return el;
  };
  const test = (el) => {
    if (!el) return '';
    const b = btnOf(el);
    const t = own(b);
    if (!t || t.length > 24) return '';
    if (A.some((a) => t === a)) return '';
    return W.some((w) => t.includes(w)) ? t : '';
  };
  const deepActive = () => {
    let a = document.activeElement;
    while (a && a.shadowRoot && a.shadowRoot.activeElement) a = a.shadowRoot.activeElement;
    return a;
  };
  const stop = (e, why) => { e.stopImmediatePropagation(); e.preventDefault(); log.push(why); };
  const target = (e) => (e.composedPath && e.composedPath()[0]) || e.target;
  for (const type of ['click', 'mousedown', 'mouseup', 'dblclick', 'pointerdown', 'pointerup', 'touchstart', 'touchend', 'auxclick', 'contextmenu']) {
    window.addEventListener(type, (e) => { if (isBusy() && !e.isTrusted) { const t = test(target(e)); if (t) stop(e, type + ':' + t); } }, true);
  }
  for (const type of ['keydown', 'keyup', 'keypress']) {
    window.addEventListener(type, (e) => {
      if (!isBusy() || e.isTrusted) return;
      if (e.ctrlKey || e.metaKey || e.altKey || /^F\d{1,2}$/.test(e.key)) { stop(e, 'key:' + e.key); return; }
      if ((e.key === 'Enter' || e.key === ' ') && (test(target(e)) || test(deepActive()))) stop(e, 'key:' + e.key);
    }, true);
  }
  window.addEventListener('submit', (e) => { if (isBusy()) stop(e, 'submit'); }, true);
  const F = HTMLFormElement.prototype;
  for (const k of ['submit', 'requestSubmit']) {
    const orig = F[k];
    if (typeof orig === 'function') F[k] = function () { if (isBusy()) { log.push('form.' + k); return; } return orig.apply(this, arguments); };
  }
  const writing = (m) => { m = String(m || 'GET').toUpperCase(); return m !== 'GET' && m !== 'HEAD' && m !== 'OPTIONS'; };
  const ff = window.fetch;
  if (typeof ff === 'function') window.fetch = function (input, init) {
    const m = (init && init.method) || (input && input.method) || 'GET';
    if (isBusy() && writing(m)) { log.push('fetch:' + String(m).toUpperCase()); return Promise.reject(new Error('kafa: 넣는 중에는 저장 · 전송 요청을 보내지 않습니다')); }
    return ff.apply(this, arguments);
  };
  const X = XMLHttpRequest.prototype, xo = X.open, xs = X.send;
  X.open = function (m) { this.__kafaM = m; return xo.apply(this, arguments); };
  X.send = function () { if (isBusy() && writing(this.__kafaM)) { log.push('xhr:' + String(this.__kafaM).toUpperCase()); return; } return xs.apply(this, arguments); };
  Object.defineProperty(window, '__kafaGuard', { value: Object.freeze({
    busy: (on) => { own_busy = on ? 1 : 0; return own_busy; },
    isBusy: () => !!own_busy,
    take: () => log.splice(0, log.length),
    test: (el) => test(el),
    focus: () => (document.hasFocus() ? test(deepActive()) : ''),
    at: (x, y) => { let el = document.elementFromPoint(x, y);
      while (el && el.shadowRoot) { const inner = el.shadowRoot.elementFromPoint(x, y); if (!inner || inner === el) break; el = inner; }
      return el && /^(IFRAME|FRAME)$/.test(el.tagName) ? '#frame' : test(el); },
  }), writable: false, configurable: false });
})(__WORDS__, __ALLOW__);
"""
SAFE_KEYS = {"Tab", "Shift+Tab", "Escape", "Backspace", "Delete", "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight", "Home", "End"}


def guard_source(words, allow=()) -> str:
    import json as _json
    return (GUARD_SRC.replace("__WORDS__", _json.dumps(list(words), ensure_ascii=False))
            .replace("__ALLOW__", _json.dumps(list(allow), ensure_ascii=False)))


_SEQ = re.compile(r"\d[\d\- ]{6,}\d")       # 카드 · 사업자 · 계좌 · 전화번호처럼 이어진 숫자
_RUN = re.compile(r"\d{5,}")
_HANGUL = re.compile(r"[가-힣]")
_STRUCT_KEYS = {"headers", "header", "columns", "labels", "menu", "texts", "tabs", "buttons"}
_UI_WORDS = {"일반", "금융", "카드", "확인", "취소", "닫기", "조회", "엑셀변환", "거래처등록", "거래처명", "계정과목", "구분", "사용", "관계",
             "기초정보관리 / 데이터관리", "계정과목및적요등록(회계)", "전체", "자산", "부채", "자본", "매출", "매출원가", "판관비",
             "기타", "제조", "도급", "분양", "회계", "엑셀 내려받기가 완료되었습니다",
             # 값 파일에 흔한 칸 이름(그대로 보여도 되는 것)
             "계정코드", "계정명", "거래처", "거래처코드", "금액", "공급가액", "세액", "합계", "날짜", "일자", "거래일자", "적요", "차변",
             "대변", "코드", "품명", "유형", "비고", "부서", "사원", "사원명", "급여", "지급일", "수량", "단가", "카드번호", "사업자번호",
             "사업자등록번호", "계좌번호", "은행", "대표자"}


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


_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")


def _mask_str(s: str, names, vocab, structural: bool, limit: int) -> str:
    for n in sorted({str(x) for x in names if x}, key=len, reverse=True):
        s = s.replace(n, "‹이름›")
    s = _EMAIL.sub("‹메일›", s)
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


def human_only(config_dir=None) -> tuple[list[str], list[str]]:
    """(사람만 누르는 버튼 글자, 그래도 프로그램이 눌러도 되는 이름) — config/fetch/wehago.yaml human_only_buttons · human_only_allow."""
    from kafa.collect import _cfg
    cfg = _cfg(config_dir)
    words = cfg.get("human_only_buttons") or ["저장", "전송", "확정", "승인", "삭제", "마감"]
    allow = cfg.get("human_only_allow") or []
    clean = lambda xs: [str(w).replace(" ", "") for w in xs if str(w).strip()]   # noqa: E731
    return clean(words), clean(allow)


def install_guard(page, words, allow=()) -> int:
    """저장 막기 — 앞으로 열리는 모든 문서(add_init_script)와 지금 있는 모든 탭 · 프레임에. 심지 못한 프레임 수를 돌려준다."""
    from kafa.fetch.inspect import _frames_of, _pages
    src = guard_source(words, allow)
    ctx = getattr(page, "context", None)
    if ctx is not None and not getattr(ctx, "_kafa_guard", False):
        try:
            ctx.add_init_script(script=src)
            ctx._kafa_guard = True
        except Exception:  # noqa: BLE001 — 테스트 더블 등
            pass
    failed = 0
    for pg in _pages(page):
        for fr in _frames_of(pg):
            try:
                fr.evaluate("() => {" + src + "; return !!window.__kafaGuard; }")
                fr.evaluate(HELPER_JS)
            except Exception:  # noqa: BLE001 — 로딩 중 · 닫힌 프레임
                failed += 1
    return failed


def _each_frame(page, js: str, arg=None) -> list:
    from kafa.fetch.inspect import _frames_of, _pages
    out = []
    for pg in _pages(page):
        for fr in _frames_of(pg):
            try:
                out.append(fr.evaluate(js) if arg is None else fr.evaluate(js, arg))
            except Exception:  # noqa: BLE001
                continue
    return out


def set_busy(page, on: bool) -> None:
    """넣는 중 — 모든 문서에서 form.submit · 저장 요청(GET 아닌 fetch · XHR)을 막는다."""
    _each_frame(page, "(on) => window.__kafaGuard ? window.__kafaGuard.busy(on) : -1", bool(on))


def take_blocked(page) -> list[str]:
    out: list[str] = []
    for r in _each_frame(page, "() => window.__kafaGuard ? window.__kafaGuard.take() : []"):
        if isinstance(r, list):
            out += [str(x) for x in r]
    return out


def focus_hit(page) -> str:
    """지금 입력이 가는 곳(포커스)이 사람만 누르는 버튼인가 — 거기에 글자 · 공백을 치면 눌린다."""
    for r in _each_frame(page, "() => window.__kafaGuard ? window.__kafaGuard.focus() : ''"):
        if r:
            return str(r)
    return ""


def _frame_at(pg, x: float, y: float):
    """그 자리에 놓인 가장 안쪽 프레임과 그 프레임 안의 좌표 — iframe 안의 버튼도 판단하려고."""
    fr = getattr(pg, "main_frame", None)
    if fr is None:
        return pg, x, y
    ox = oy = 0.0
    while True:
        nxt = None
        for ch in getattr(fr, "child_frames", []) or []:
            try:
                box = ch.frame_element().bounding_box()
            except Exception:  # noqa: BLE001
                box = None
            if box and box["x"] <= x <= box["x"] + box["width"] and box["y"] <= y <= box["y"] + box["height"]:
                nxt = (ch, box)
                break
        if nxt is None:
            return fr, x - ox, y - oy
        fr, ox, oy = nxt[0], nxt[1]["x"], nxt[1]["y"]


def _hit_at(pg, x: float, y: float) -> str:
    fr, lx, ly = _frame_at(pg, x, y)
    try:
        r = fr.evaluate("([x, y]) => window.__kafaGuard ? window.__kafaGuard.at(x, y) : '#noguard'", [lx, ly])
    except Exception:  # noqa: BLE001
        return "#noguard"
    return str(r or "")


def load_rows(path: Path) -> list[dict]:
    """입력할 값 — 이 PC 의 파일(엑셀 첫 시트 · CSV · JSON 배열)을 [{칸: 값}] 로. 값은 창에만 들어가고 Claude 에게는 가지 않는다.
    빈 칸은 '', 날짜는 YYYY-MM-DD. 읽은 줄이 없으면 오류(잘못된 파일을 조용히 넘기지 않게)."""
    import csv
    import io
    import json as _json
    from datetime import date, datetime
    p = Path(path)

    def norm(v):
        if v is None:
            return ""
        if isinstance(v, datetime):
            return v.strftime("%Y-%m-%d") if (v.hour, v.minute, v.second) == (0, 0, 0) else v.strftime("%Y-%m-%d %H:%M")
        if isinstance(v, date):
            return v.strftime("%Y-%m-%d")
        if isinstance(v, float) and v.is_integer():
            return int(v)
        return v
    if p.suffix.lower() == ".json":
        data = _json.loads(p.read_text(encoding="utf-8"))
        rows = [{str(k): norm(v) for k, v in r.items()} for r in data if isinstance(r, dict)]
    elif p.suffix.lower() == ".csv":
        raw = p.read_bytes()
        text = next((raw.decode(e) for e in ("utf-8-sig", "cp949") if _decodes(raw, e)), None)
        if text is None:
            raise ValueError("CSV 글자를 읽지 못했습니다(UTF-8 · CP949 로 저장해 주세요).")
        rdr = csv.DictReader(io.StringIO(text), restval="", restkey="__extra")
        rows = [{k: norm(v) for k, v in r.items() if k not in (None, "__extra")} for r in rdr]
    else:
        import openpyxl
        ws = openpyxl.load_workbook(p, read_only=True, data_only=True).worksheets[0]
        vals = list(ws.values)
        if not vals:
            raise ValueError("빈 파일입니다.")
        heads = [str(h or "").strip() or f"칸{i + 1}" for i, h in enumerate(vals[0])]
        rows = [{h: norm(v) for h, v in zip(heads, r)} for r in vals[1:] if any(v not in (None, "") for v in r)]
    if not rows:
        raise ValueError("넣을 줄이 없습니다(첫 줄은 칸 이름).")
    return rows


def _decodes(raw: bytes, enc: str) -> bool:
    try:
        raw.decode(enc)
        return True
    except UnicodeDecodeError:
        return False


_CTRL = re.compile(r"[\r\n\t\x00-\x1f\x7f]")


def _value(rows: list[dict], ref) -> str:
    """'3:계정코드' → 3번째 줄(1부터)의 그 칸 값. 줄바꿈 · 탭 같은 조절 글자는 뺀다(치면 Enter · Tab 이 눌린다)."""
    n, _, col = str(ref).partition(":")
    try:
        i = int(n) - 1
    except ValueError as e:
        raise ValueError("값은 '줄:칸' 으로 주세요(예: 3:계정코드).") from e
    if not (0 <= i < len(rows)) or col not in rows[i]:
        raise ValueError(f"값을 찾지 못했습니다: {i + 1}번째 줄 · 칸 {'있음' if rows and col in rows[0] else '없음'}")
    v = rows[i][col]
    return _CTRL.sub("", "" if v is None else str(v))


def _scrub(v, values: set[str]):
    """값 파일의 값이 결과에 섞여 나가지 않게 — 그 값이거나 그 값을 품은 글자는 ‹값›(키 · 머리글 아래까지)."""
    if not values:
        return v
    if isinstance(v, dict):
        return {_scrub(str(k), values): _scrub(x, values) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_scrub(x, values) for x in v]
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return "‹값›" if str(v) in values else v
    if isinstance(v, str) and any(x in v for x in values):
        return "‹값›"
    return v


def _mask_tokens(text: str, names, values: set[str], vocab: set[str]) -> str:
    """오류 · 막힌 기록처럼 섞인 글 — 낱말마다 가린다(영문 오류 문구 · 화면 글자는 보이고, 값 · 이름은 가림)."""
    t = str(text)
    for v in sorted(values, key=len, reverse=True):
        t = t.replace(v, "‹값›")
    for n in sorted({str(x) for x in names if x}, key=len, reverse=True):
        t = t.replace(n, "‹이름›")
    parts = re.split(r"([\s:,()'\"\[\]{}]+)", t)
    return "".join(p if (not p or re.fullmatch(r"[\s:,()'\"\[\]{}]+", p) or "‹" in p) else
                   str(mask_value(p, names, vocab=vocab, limit=80)) for p in parts)[:400]


def _values_of(rows: list[dict]) -> set[str]:
    out = set()
    for r in rows:
        for v in r.values():
            t = str(v).strip()
            if len(t) >= 2 or (t.isdigit() and len(t) >= 2):
                out.add(t)
    return out


def handle(page, req: dict, *, base: Path, names=(), words=None, allow=None, settle: float = 1.5) -> dict:
    """요청 하나 — 창이 있는 스레드에서만 부른다(Playwright 는 한 스레드에서).
    js · click · keys 는 모두 저장 막기를 심은 채로, 값 파일을 쓰는 것(넣기)은 넣는 동안 저장 요청까지 막는다."""
    from kafa.collect import mask_lines
    kind = req.get("kind")
    if words is None:
        words, allow = human_only()
    words, allow = list(words), list(allow or [])
    vocab = _vocab() | set(words) | set(allow)
    if kind == "tabs":
        return {"ok": True, "tabs": _tabs(page, names)}
    if kind == "inspect":
        from kafa.fetch.inspect import inspect_page
        return {"ok": True, "lines": mask_lines(inspect_page(page), names)}
    failed = install_guard(page, words, allow)
    pg, fr = _target(page, req.get("tab"), req.get("frame"))
    rows: list[dict] = []
    if req.get("data"):
        try:
            rows = load_rows(Path(str(req["data"])))
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": f"값 파일을 읽지 못했습니다: {e if isinstance(e, ValueError) else type(e).__name__}"}
    values = _values_of(rows)
    writing = kind in ("keys", "click", "cell", "js", "save", "grid_try")  # 통로가 일하는 동안은 늘 막아 둔다(읽기 스크립트도 — 실수로 누르지 않게)
    if writing:
        set_busy(page, True)
    try:
        if kind in ("keys", "click"):
            out = _input(pg, req, rows, words, names, vocab)
        elif kind == "grid_try":                                  # 위하고 반영 0단계 시험 — 그림 표 한 칸 읽기 · 바꾸기(kafa/fetch/grid_try.py)
            from kafa.fetch import grid_try
            out = mask_value(grid_try.pack(grid_try.handle(pg, req, base=base, words_human=words, allow=allow, names=names, vocab=vocab)), names, limit=400)
        elif kind == "cell":
            out = _cell(pg, req)
            if out.get("ok") and (req.get("value_ref") or req.get("text") or req.get("keys")):
                typed = _input(pg, {**req, "kind": "keys"}, rows, words, names, vocab)   # 그 칸에 이어서 친다(값은 이 PC 파일에서)
                out.update({k: v for k, v in typed.items() if k != "ok"})
                out["ok"] = bool(typed.get("ok"))
        else:
            try:
                fr.evaluate("([d, c]) => { window.__kafa = window.__kafa || {}; window.__kafa.data = d; window.__kafa.cols = c;"
                            " return d.length; }", [rows, list(rows[0]) if rows else []])
                result = fr.evaluate(_wrap(str(req.get("js") or "")))
            except Exception as e:  # noqa: BLE001 — 스크립트 오류는 가려서 돌려준다(값 파일의 값은 ‹값›)
                out = {"ok": False, "error": _mask_tokens(f"{type(e).__name__}: {e}"[:400], names, values, vocab)}
            else:
                if kind == "save":
                    out = _save(result, base=base, client=str(req.get("client") or ""), name=str(req.get("name") or "data"))
                else:
                    out = {"ok": True, "result": mask_value(_scrub(result, values), names)}
                    if rows:
                        # 칸 이름도 가린다(첫 줄이 칸 이름이 아닌 파일이면 값이다) — 화면 글자 · 흔한 칸 이름은 그대로, 스크립트는 __kafa.cols[i] 로
                        out["data"] = {"rows": len(rows), "columns": mask_value(_scrub(list(rows[0]), values), names)}
    finally:
        if writing:
            time.sleep(settle)                                    # 눌러 둔 것이 늦게 보내는 저장 요청까지
            set_busy(page, False)
    blocked = take_blocked(page)
    if blocked:                                                   # 스크립트 · 입력이 저장 · 전송을 하려다 막힌 것(앞서 알린 것에 이어 붙인다)
        out["blocked"] = list(out.get("blocked") or []) + [_mask_tokens(b, names, values, vocab) for b in blocked]
    if failed:
        out["unguarded_frames"] = failed
    return out


def _input(pg, req: dict, rows: list[dict], words, names, vocab=frozenset()) -> dict:
    """사람처럼 누르기 · 치기 — 칸을 클릭하고(click) 값을 친다(keys). 친 값은 이 PC 의 파일에서 가져오고 돌려주지 않는다.
    누를 자리(iframe 안까지)가 사람만 누르는 버튼이면 거절, 포커스가 그 버튼이면 치지 않는다. 키는 칸 이동 · 지우기만(SAFE_KEYS)."""
    try:
        if req["kind"] == "click":
            if req.get("selector"):
                _, fr = _target(pg, None, req.get("frame"))
                el = fr.query_selector(str(req["selector"]))
                if el is None:
                    return {"ok": False, "error": "그 요소를 찾지 못했습니다."}
                box = el.bounding_box()
                if not box or not box.get("width") or not box.get("height"):
                    return {"ok": False, "error": "보이지 않는 요소입니다."}
                x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
            else:
                if req.get("x") is None or req.get("y") is None:
                    return {"ok": False, "error": "누를 자리(--x --y 또는 --selector)를 주세요."}
                x, y = float(req["x"]), float(req["y"])
            hit = _hit_at(pg, x, y)
            if hit == "#noguard":
                return {"ok": False, "error": "그 자리의 화면에 저장 막기를 심지 못해 누르지 않았습니다(다시 시도해 주세요)."}
            if hit:
                return {"ok": False, "error": f"'{_mask_tokens(hit, names, set(), set(vocab))}' 은(는) 사람이 직접 누르는 버튼입니다(저장 · 전송은 프로그램이 누르지 않습니다)."}
            pg.mouse.click(x, y, button="right" if req.get("right") else "left",
                           click_count=2 if req.get("double") else 1)
            return {"ok": True, "clicked": [round(x), round(y)]}
        keys = [str(k).strip() for k in (req.get("keys") or []) if str(k).strip()]
        bad = [k for k in keys if k not in SAFE_KEYS]
        if bad:
            return {"ok": False, "error": f"'{bad[0]}' 키는 보내지 않습니다(칸 이동 · 지우기 키만: {', '.join(sorted(SAFE_KEYS))})."}
        typed = False
        if req.get("value_ref") or req.get("text"):
            # 값 파일의 값(--data · --value) — 또는 사람이 명령에 직접 적은 시험용 글자(--text)
            v = _value(rows, req["value_ref"]) if req.get("value_ref") else _CTRL.sub("", str(req["text"]))
            if focus_hit(pg):
                return {"ok": False, "error": "지금 입력이 가는 곳이 사람만 누르는 버튼이라 치지 않았습니다(칸을 먼저 누르세요)."}
            pg.keyboard.type(v, delay=20)
            typed = True
        for k in keys:
            pg.keyboard.press(k)
        return {"ok": True, "typed": typed}
    except ValueError as e:
        return {"ok": False, "error": _mask_tokens(str(e), names, set(), set(vocab))}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": _mask_tokens(f"{type(e).__name__}: {e}"[:300], names, set(), set(vocab))}


# 그림 표(RealGridJS — 위하고 거래처등록 · 계정과목 등)의 칸으로 커서 옮기기(2026-12-15 사용자: "클릭 작업은 자동으로 안 해?").
# 그림 표는 칸에 이름이 없어 좌표 없이는 못 누른다 — 표 부품(Grids.getActiveGrid)에 '몇 번째 줄 · 어느 칸'으로 커서를 옮기고 편집 칸을 연다.
# 줄 · 칸 이름(화면 머리글)만 주고받는다 — 칸의 값은 돌려주지 않는다.
CELL_JS = r"""(arg) => {
  const norm = (t) => String(t == null ? '' : t).replace(/\s+/g, '').toLowerCase();
  let g = null;
  for (const ns of [window.Grids, window.RealGridJS, window.RealGrid]) {
    try { const a = ns && ns.getActiveGrid && ns.getActiveGrid(); if (a) { g = a; break; } } catch (e) {}
  }
  if (!g) return {error: 'no-grid'};
  const flat = [];
  const walk = (cs) => { for (const c of cs || []) { if (c && c.columns) walk(c.columns); else if (c) flat.push(c); } };
  try { walk(g.getColumns()); } catch (e) { return {error: 'no-columns'}; }
  const label = (c) => { const h = c.header; return h && typeof h === 'object' ? (h.text || '') : (h || ''); };
  const want = norm(arg.col);
  const hit = (c) => [label(c), c.fieldName, c.name].some((x) => norm(x) === want);
  const c = flat.find((x) => hit(x) && x.visible !== false) || flat.find(hit);
  const heads = flat.filter((x) => x.visible !== false).map((x) => label(x) || x.fieldName || x.name).filter(Boolean);
  if (!c) return {error: 'no-column', columns: heads.slice(0, 30)};
  let n = -1;
  try { n = g.getDataSource().getRowCount(); } catch (e) {}
  const i = Number(arg.row) - 1;
  if (!(i >= 0) || (n >= 0 && i >= n)) return {error: 'no-row', rows: n};
  try { g.setCurrent({itemIndex: i, column: c.name || c.fieldName, fieldName: c.fieldName}); } catch (e) { return {error: 'set-current'}; }
  try { g.setFocus && g.setFocus(); } catch (e) {}
  let editing = false;
  try { if (g.showEditor) { g.showEditor(); editing = true; } } catch (e) {}
  const ro = c.editable === false || c.readOnly === true || (c.editor && c.editor.readOnly === true);
  return {ok: true, row: i + 1, col: label(c) || c.fieldName || c.name, rows: n, editing, read_only: !!ro};
}"""


def _cell(pg, req: dict, cfg: dict | None = None) -> dict:
    """그 탭의 그림 표에서 '줄 · 칸'으로 커서를 옮긴다. 지금 쓰는 표에 그 칸이 없으면 화면의 표 그릇을 하나씩 눌러(첫 줄) 그 칸이 있는 표를 찾는다."""
    from kafa.fetch.basics_script import _grid, settings
    from kafa.fetch.inspect import _frames_of
    cfg = cfg if cfg is not None else settings()
    arg = {"row": req.get("row"), "col": str(req.get("col") or "").strip()}
    if not arg["col"] or not req.get("row"):
        return {"ok": False, "error": "줄(--row)과 칸 이름(--col)을 주세요(예: --row 3 --col 비고)."}

    def attempt():
        last = None
        for fr in _frames_of(pg):
            try:
                r = fr.evaluate(CELL_JS, arg)
            except Exception:  # noqa: BLE001 — 다른 출처 프레임 · 로딩 중
                continue
            if isinstance(r, dict) and r.get("ok"):
                return r
            if isinstance(r, dict) and (last is None or r.get("error") != "no-grid"):
                last = r
        return last or {"error": "no-grid"}

    res = attempt()
    if not res.get("ok") and res.get("error") in ("no-grid", "no-column"):
        _gp, rects = _grid(pg, "rects", containers=[str(x) for x in (cfg.get("grid_containers") or [])])
        for rect in rects or []:
            x, y = rect["x"] + min(rect["w"] * 0.25, 160), rect["y"] + float(cfg.get("grid_first_row_offset", 45))
            if _hit_at(pg, x, y):
                continue                                   # 그 자리가 사람만 누르는 버튼이면 누르지 않는다
            pg.mouse.click(x, y)
            time.sleep(0.3)
            res = attempt()
            if res.get("ok") or res.get("error") not in ("no-grid", "no-column"):
                break
    if res.get("ok"):
        out = {"ok": True, "row": res["row"], "col": res["col"], "rows": res.get("rows"), "editing": res.get("editing")}
        if res.get("read_only"):
            out["note"] = "그 칸은 고칠 수 없는 칸(읽기 전용)으로 보입니다"
        return out
    err = res.get("error")
    if err == "no-column":
        return {"ok": False, "error": f"'{arg['col']}' 칸이 없습니다", "columns": res.get("columns") or []}
    if err == "no-row":
        return {"ok": False, "error": f"{arg['row']}번째 줄이 없습니다(줄 수 {res.get('rows')})"}
    return {"ok": False, "error": "그림 표를 찾지 못했습니다(그 화면에서 표가 보이는지 확인해 주세요)"}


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
