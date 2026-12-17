"""위하고 기초정보 자동 받기 — 프로그램 화면의 버튼으로(kafa/screen). 사람이 로그인하고, 프로그램은 받기만 한다.

흐름(CollectJob):
  1. 위하고 창을 연다(이 PC 의 Edge, 로그인 상태는 ~/.kafa/browser-profile 에 남는다).
  2. **사람이 로그인**한다(아이디 · 비밀번호 · 이메일 인증번호). 프로그램은 수임처 목록 화면이 뜰 때까지 기다리기만 한다.
  3. 수임처마다 목록에서 그 수임처의 '회계'를 열고(kafa/fetch/wehago._open_client — 수임처코드 cno 가 있으면 그것으로),
     화면이 그 수임처로 바뀌었는지 확인한 뒤(_verify_client — 남의 자료가 섞이지 않게), 기록해 둔 순서대로 엑셀을 받는다
     (kafa/fetch/flow.replay). 받은 파일은 on_files(수임처, 파일들)로 넘겨 등록한다(위하고 기초정보 가져오기와 같다).

처음 한 번은 RecordJob — 사람이 한 수임처에서 기초정보 엑셀을 직접 받는 동안 클릭 순서를 기록한다(flow.record_steps).
기록은 ~/.kafa/wehago_flows.yaml(이 PC 에만). 화면이 바뀌면 다시 기록한다.
2026-11-26 에 뺀 자동 수집을 2026-12-14 사용자 요청으로 화면 버튼으로 되살렸다 — 로그인은 여전히 사람이 한다(docs/decisions.md).
"""
from __future__ import annotations

import logging
import os
import queue
import re
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

LOGIN = "로그인 기다림"
WAITING, RUNNING, DONE, EMPTY, FAILED, STOPPED = "대기", "받는 중", "받음", "받은 파일 없음", "실패", "멈춤"
PARTIAL = "일부 받음"
FLOW_KEY = "기초정보"
STOP_FILE = "collect_stop"


# ── 기록 저장소 ──

def flows_path() -> Path:
    from kafa.config_loader import local_clients_path
    return local_clients_path().with_name("wehago_flows.yaml")


def load_flow(key: str = FLOW_KEY) -> dict | None:
    import yaml
    p = flows_path()
    if not p.exists():
        return None
    data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    flow = (data.get("flows") or {}).get(key)
    return flow if isinstance(flow, dict) and flow.get("steps") else None


def save_flow(steps: list[dict], files: int, key: str = FLOW_KEY) -> dict:
    import yaml
    from datetime import datetime
    p = flows_path()
    data = {}
    if p.exists():
        data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    flow = {"steps": steps, "files": files, "recorded_at": datetime.now().strftime("%Y-%m-%d %H:%M")}
    data.setdefault("flows", {})[key] = flow
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("# 위하고 화면 기록 — 프로그램 '위하고 자동 받기'가 이 순서대로 누른다(값 · 회사명은 남기지 않음). 이 PC 에만.\n"
                 + yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return flow


# ── 브라우저 ──

def browser_options(cfg: dict) -> dict:
    """위하고 창을 여는 방식 — config/fetch/wehago.yaml `browser`. 기본은 **보통 창**: kafa 전용 프로필(로그인 · 확장 · 설정이
    남는다 — 시크릿 창이 아니다)을 창 크기 그대로(최대화) 열고, Playwright 가 붙이는 '자동화' 표시 · 확장 끄기 · 동기화 끄기
    같은 기본 옵션은 뺀다(2026-12-15 사용자: 시크릿 창처럼 보이고 위하고가 수임처를 제대로 안 보여 줬다)."""
    b = cfg.get("browser") or {}
    out: dict = {}
    if b.get("profile"):
        out["profile_dir"] = Path(os.path.expandvars(os.path.expanduser(str(b["profile"]))))
    if b.get("sandbox", True):
        out["sandbox"] = True                       # Playwright 기본 --no-sandbox 를 붙이지 않는다(보안 격리 · 경고 줄 없음)
    if b.get("normal_window", True):
        out["ignore_default_args"] = [str(x) for x in (b.get("drop_default_args") or [])]
        out["args"] = [str(x) for x in (b.get("args") or [])]
        out["no_viewport"] = True
    return out


class WehagoSession:
    """위하고 창 — 로그인 상태가 남는 kafa 전용 프로필로, 보통 창처럼 연다(Windows 는 Edge). 받은 파일은 임시 폴더로."""

    def __init__(self, profile_dir=None, config_dir: str | None = None):
        self.profile_dir = profile_dir
        self.config_dir = config_dir
        self._cm = None

    def __enter__(self):
        try:
            import playwright  # noqa: F401
        except ImportError as e:
            raise RuntimeError("자동 받기 기능이 설치되지 않았습니다(업데이트 확인을 눌러 주세요).") from e
        from kafa.fetch.session import browser_page
        cfg = _cfg(self.config_dir)
        opts = browser_options(cfg)
        if self.profile_dir:
            opts["profile_dir"] = self.profile_dir
        self._cm = browser_page(downloads_dir=tempfile.gettempdir(),
                                channel="msedge" if sys.platform.startswith("win") else None, **opts)
        page = self._cm.__enter__()
        guard_logins(page, cfg.get("blocked_hosts") or [])
        return page

    def __exit__(self, *exc):
        return self._cm.__exit__(*exc) if self._cm else False


class WehagoWindow:
    """kafa 가 연 위하고 창 하나 — 위 띠 'Wehago' 단추 · 자동 받기 · 화면 기록이 함께 쓴다(2026-12-16 사용자: 켜져 있는 위하고를 먼저).
    Playwright 창은 연 스레드에서만 다룰 수 있어, 창마다 스레드 하나가 일(fn(page))을 받아 차례로 한다. 창이 닫히면 남은 일에는
    page=None 을 넘긴다(그 일이 '창이 닫혀 멈춤'으로 끝나게)."""

    def __init__(self, session_factory=None, config_dir: str | None = None):
        self.session_factory = session_factory or (lambda: WehagoSession(config_dir=config_dir))
        self.config_dir = config_dir
        self.error = ""
        self.busy = False
        self._q: queue.Queue = queue.Queue()
        self._thread = None
        self._closing = False

    @property
    def alive(self) -> bool:
        return self._thread is not None and self._thread.is_alive() and not self._closing

    def open(self) -> bool:
        """창을 연다(이미 떠 있으면 앞으로만) — 새로 열었으면 True."""
        if self.alive:
            self.submit(_bring_front)
            return False
        self._closing, self.error = False, ""
        self._q = queue.Queue()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        return True

    def submit(self, fn) -> None:
        self._q.put(fn)

    def close(self) -> None:
        self._closing = True
        self._q.put(None)

    def _loop(self) -> None:
        page = None
        try:
            with self.session_factory() as page:
                cfg = _cfg(self.config_dir)
                try:
                    if str(getattr(page, "url", "") or "about:blank").startswith("about:"):
                        from kafa.fetch.wehago import _goto
                        _goto(page, str(cfg.get("dashboard_url") or "https://www.wehago.com/#/main"),
                              int(cfg.get("timeout_ms", 20000)), cfg)
                except Exception:  # noqa: BLE001 — 로그인 화면으로 돌려보내질 수 있다
                    pass
                while not self._closing:
                    try:
                        fn = self._q.get(timeout=0.5)
                    except queue.Empty:
                        if window_closed(page):
                            break
                        continue
                    if fn is None:
                        break
                    self.busy = True
                    try:
                        fn(page)
                    except Exception:  # noqa: BLE001 — 일 하나가 깨져도 창은 그대로
                        logging.getLogger("kafa.collect").exception("위하고 창 작업 실패")
                    finally:
                        self.busy = False
                    if window_closed(page):
                        break
        except Exception as e:  # noqa: BLE001
            self.error = _why(e) if isinstance(e, RuntimeError) else f"위하고 창을 열지 못했습니다({type(e).__name__})"
        finally:
            self._closing = True
            while True:                                    # 창이 닫혔다 — 남은 일은 '창이 닫혀 멈춤'으로
                try:
                    fn = self._q.get_nowait()
                except queue.Empty:
                    break
                if fn is not None:
                    try:
                        fn(None)
                    except Exception:  # noqa: BLE001
                        pass


def _bring_front(page) -> None:
    try:
        page.bring_to_front()
    except Exception:  # noqa: BLE001
        pass


GUARD_HTML = """<!doctype html><meta charset="utf-8"><title>kafa — 여기서는 열지 않습니다</title>
<body style="font:17px/1.6 system-ui,sans-serif;max-width:640px;margin:60px auto;padding:0 20px">
<h2>이 창에서는 메일 · 포털에 로그인하지 않습니다</h2>
<p>이 창은 kafa 가 위하고를 받으려고 연 <b>자동화된 창</b>이라, 네이버 · 구글 같은 곳은 낯선 기기로 보고 계정을 잠글 수 있습니다.</p>
<p>위하고 <b>이메일 인증번호는 휴대폰 메일 앱이나 평소 쓰는 브라우저</b>에서 확인하고, 이 창의 위하고 화면에 번호만 넣어 주세요.</p>
<p><a href="https://www.wehago.com/#/main">위하고로 돌아가기</a></p></body>"""


def blocked(url: str, hosts) -> bool:
    """메일 · 포털 로그인 주소인가 — 그 창에서 열지 않는다."""
    import urllib.parse
    try:
        host = (urllib.parse.urlsplit(str(url)).hostname or "").lower()
    except ValueError:
        return False
    return any(host == h or host.endswith("." + h) for h in (str(x).lower().strip() for x in hosts) if h)


def guard_logins(page, hosts) -> None:
    """프로그램이 연 창에서 메일 · 포털 로그인 화면으로 가면 안내 화면을 대신 보여 준다(그 사이트에는 요청을 보내지 않는다)."""
    hosts = [str(h) for h in hosts or [] if str(h).strip()]
    if not hosts:
        return

    def handle(route):
        try:
            if route.request.resource_type == "document":
                route.fulfill(status=200, content_type="text/html; charset=utf-8", body=GUARD_HTML)
            else:
                route.abort()
        except Exception:  # noqa: BLE001
            pass
    try:
        page.context.route(lambda u: blocked(u, hosts), handle)
    except Exception:  # noqa: BLE001 — 못 막아도 창은 연다(안내 문구는 그대로)
        pass


def _cfg(config_dir=None) -> dict:
    from kafa.fetch.wehago import load_fetch_config
    from kafa.config_loader import _DEFAULT_CONFIG_DIR
    base = Path(config_dir) if config_dir else _DEFAULT_CONFIG_DIR
    return load_fetch_config(base / "fetch" / "wehago.yaml")


def wait_login(page, cfg: dict, *, should_stop, say, sleep=time.sleep, now=time.monotonic,
               seconds: float = 900.0) -> bool:
    """사람이 로그인을 마쳐 수임처 목록 화면이 뜰 때까지 기다린다(프로그램은 로그인을 하지 않는다)."""
    from kafa.fetch.inspect import pages_of
    from kafa.fetch.wehago import _first_selector, _goto
    marker = _first_selector((cfg.get("selectors") or {}).get("client_search_input")) or 'input[placeholder*="회사명"]'
    home = str(cfg.get("dashboard_url") or "https://www.wehago.com/#/main")
    try:
        _goto(page, home, int(cfg.get("timeout_ms", 20000)), cfg)
    except Exception:  # noqa: BLE001 — 로그인 화면으로 돌려보내질 수 있다
        pass
    say("위하고 창에서 로그인해 주세요. 이메일 인증번호는 휴대폰 메일 앱이나 평소 쓰는 브라우저에서 확인하고 번호만 넣으세요"
        "(이 창에서 네이버 · 구글 메일에 로그인하면 계정이 잠길 수 있습니다). 수임처 목록이 보이면 이어서 받습니다.")
    deadline = now() + seconds
    while now() < deadline:
        if should_stop():
            return False
        if window_closed(page):
            say("위하고 창이 닫혀 멈췄습니다.")
            return False
        for pg in pages_of(page):                  # 수임처 검색 칸이 보이면 로그인이 끝난 것(주소만으로는 모른다)
            try:
                if pg.query_selector(marker):
                    return True
            except Exception:  # noqa: BLE001 — 아직 로딩 중
                continue
        sleep(1.0)
    say("로그인을 기다리다 멈췄습니다(15분). 다시 눌러 주세요.")
    return False


def window_closed(page) -> bool:
    """사람이 위하고 창을 닫았나 — 닫았으면 수집을 멈춘다(창 닫기도 '수집 중단'이다)."""
    try:
        if page.is_closed():
            ctx = getattr(page, "context", None)
            return not (ctx and [p for p in ctx.pages if not p.is_closed()])
        return False
    except Exception:  # noqa: BLE001 — 브라우저가 이미 꺼졌다
        return True


def open_client(page, cfg: dict, name: str, cno: str, *, say, sleep=time.sleep):
    """그 수임처의 회계 화면을 열고, 화면이 그 수임처로 바뀌었는지 확인한다."""
    from kafa.fetch.plan import DownloadTask
    from kafa.fetch.wehago import _open_client, _verify_client, pick_page
    task = DownloadTask(client=name, period="", cno=cno or "")
    state = {"pg": page}

    def P():
        try:
            return pick_page(state["pg"], cfg, want="ledger")
        except Exception:  # noqa: BLE001
            return state["pg"]
    _open_client(P, cfg, task, int(cfg.get("timeout_ms", 20000)), say)
    sleep(float(cfg.get("delay_seconds", 3.0)))
    closed = dismiss_popups(state["pg"], cfg, sleep=sleep)     # 회계 화면이 열리며 뜨는 안내 · 공지 팝업
    if closed:
        say("팝업 닫음: " + " · ".join(closed))
    _verify_client(P, cfg, task, sleep, say)
    return P()


# 수임처를 열면 뜨는 안내 · 공지 팝업 닫기(2026-12-15 사용자: "수임처로 이동했을 때 팝업도 못 닫고 있어").
# 화면 안 팝업(대화상자 · 레이어)에서 **그 팝업 안의** 닫기 버튼만 누른다 — 글자는 config/fetch/wehago.yaml popups.close_texts.
# 저장 · 전송 · 확인 같은 버튼은 누르지 않는다(닫는 글자만, 이름 전체가 같을 때).
POPUP_JS = r"""(labels) => {
  const norm = (t) => String(t || '').replace(/\s+/g, '');
  const vis = (el) => { const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none' && s.opacity !== '0'; };
  const sel = '[role=dialog],[role=alertdialog],[aria-modal=true],.modal,.popup,.dialog,.layer_popup,.layerPopup,'
    + '[class*=popup],[class*=Popup],[class*=modal],[class*=Modal],[class*=dialog],[class*=Dialog],[class*=layer],[class*=Layer]';
  const boxes = [...document.querySelectorAll(sel)].filter(vis);
  const nameOf = (b) => norm(b.innerText || b.value || b.getAttribute('aria-label') || b.getAttribute('title') || b.getAttribute('alt'));
  const want = labels.map(norm);
  for (const w of want) {
    for (const box of boxes) {
      const hit = [...box.querySelectorAll('button,a,[role=button],input[type=button],label,span,i,img')]
        .filter((x) => vis(x) && !x.closest('[data-kafa-pressed]')).find((x) => nameOf(x) === w);
      if (hit) { hit.setAttribute('data-kafa-pressed', '1'); hit.click(); return w; }   // 같은 것을 두 번 누르지 않는다(체크 칸)
    }
  }
  return null;
}"""


def dismiss_popups(page, cfg: dict, *, sleep=time.sleep) -> list[str]:
    """열린 탭 · 프레임의 안내 팝업을 닫는다 → 누른 글자들. 팝업 창(새 브라우저 창)은 주소에 popups.window_url_parts 가 있으면 닫는다."""
    from kafa.fetch.inspect import pages_of
    pc = cfg.get("popups") or {}
    labels = [str(x) for x in (pc.get("close_texts") or [])]
    parts = [str(x).lower() for x in (pc.get("window_url_parts") or []) if str(x).strip()]
    clicked: list[str] = []
    try:
        pages = [pg for pg in pages_of(page) if not pg.is_closed()]
    except Exception:  # noqa: BLE001
        return clicked
    for pg in pages:
        try:
            url = (pg.url or "").lower()
        except Exception:  # noqa: BLE001
            continue
        if parts and len(pages) > 1 and any(x in url for x in parts):
            try:
                pg.close()
                clicked.append("팝업 창 닫음")
            except Exception:  # noqa: BLE001
                pass
    if not labels:
        return clicked
    for _ in range(int(pc.get("rounds", 4))):
        hit = None
        for pg in pages:
            try:
                if pg.is_closed():
                    continue
                for fr in (getattr(pg, "frames", None) or [pg]):
                    try:
                        hit = fr.evaluate(POPUP_JS, labels)
                    except Exception:  # noqa: BLE001 — 로딩 중 · 다른 출처 프레임
                        hit = None
                    if hit:
                        break
            except Exception:  # noqa: BLE001
                continue
            if hit:
                break
        if not hit:
            break
        clicked.append(hit)
        sleep(float(pc.get("wait_seconds", 0.7)))
    return clicked


def close_extra_tabs(page, cfg: dict) -> None:
    """수임처 목록 탭만 남기고 닫는다 — 수임처마다 열린 창이 쌓이지 않게. 목록 탭을 모르면 건드리지 않는다."""
    from kafa.fetch.inspect import pages_of
    from kafa.fetch.wehago import pick_page
    try:
        keep = pick_page(page, cfg, want="dashboard")
    except Exception:  # noqa: BLE001
        return
    for pg in pages_of(page):
        if pg is keep:
            continue
        try:
            if not pg.is_closed():
                pg.close()
        except Exception:  # noqa: BLE001
            continue


# ── 작업 ──

@dataclass
class CollectJob:
    """수임처마다 기록한 순서대로 기초정보 엑셀을 받아 on_files(수임처, [파일])로 넘긴다."""
    clients: list                                   # [{"name", "cno"}]
    flow: dict | None = None                        # 화면 기록(있으면 그 순서대로) — 없으면 runner
    on_files: object = None                         # (수임처, [Path]) → {"registered": n, ...}
    runner: object = None                           # (탭, 수임처, 저장 폴더) → ([파일], [안 된 것]) — 정해진 순서(fetch/basics_script)
    save_dir: object = None                         # 받은 파일을 남길 곳(<수임처>/…) — 없으면 임시 폴더(등록 뒤 지움)
    parts: list = field(default_factory=list)       # [(이름, runner)] — 수임처마다 차례로(신용카드 매입 · 기초정보)
    debug_dir: object = None                        # 실패하면 그 화면의 구조(가린 것)를 여기에 — 스크립트를 다듬을 때 본다
    session_factory: object = WehagoSession
    config_dir: str | None = None
    sleep: object = time.sleep
    window: object = None                           # 켜져 있는 위하고 창(WehagoWindow) — 있으면 그 창에서 한다
    own_window: bool = False                        # 이 일이 연 창이면 끝나고 닫는다(사람이 'Wehago' 로 연 창은 둔다)
    state: dict = field(default_factory=dict)
    message: str = ""
    phase: str = ""
    running: bool = False
    stop: bool = False

    def __post_init__(self):
        self._lock = threading.Lock()
        for c in self.clients:
            self.state[c["name"]] = {"status": WAITING}

    def _set(self, name, **kw):
        with self._lock:
            self.state.setdefault(name, {}).update(kw)

    def snapshot(self) -> dict:
        with self._lock:
            return {k: dict(v) for k, v in self.state.items()}

    def _say(self, m: str) -> None:
        self.message = m

    def run(self) -> None:
        self.running = True
        try:
            with self.session_factory() as page:
                self._work(page)
        except Exception as e:  # noqa: BLE001
            self.message = str(e) if isinstance(e, RuntimeError) else f"위하고 창을 열지 못했습니다({type(e).__name__})"
        finally:
            self._finish()

    def run_on(self, page) -> None:
        """켜져 있는 위하고 창(WehagoWindow)에서 — 창 스레드가 부른다. page=None 이면 창이 먼저 닫혔다."""
        try:
            if page is None:
                self.message = "위하고 창이 닫혀 멈췄습니다" if not self.window.error else self.window.error
                return
            self._work(page)
        except Exception as e:  # noqa: BLE001
            self.message = str(e) if isinstance(e, RuntimeError) else f"위하고 창에서 문제가 생겼습니다({type(e).__name__})"
        finally:
            self._finish()
            if self.own_window and self.window is not None:
                self.window.close()

    def _finish(self) -> None:
        for k, v in self.snapshot().items():
            if v.get("status") in (WAITING, RUNNING):
                self._set(k, status=STOPPED)
        self._write_summary()
        self.phase = ""
        self.running = False

    def _work(self, page) -> None:
        cfg = _cfg(self.config_dir)
        self.phase = LOGIN
        if not wait_login(page, cfg, should_stop=lambda: self.stop, say=self._say, sleep=self.sleep):
            if self.stop:
                self.message = "멈췄습니다(수집 중단)"
            if self.debug_dir and not window_closed(page):
                # 로그인 단계에서 넘어가지 못했다 — 그때 화면 구조(가린 것)를 남긴다(수임처 목록 · '회사명' 검색칸이 보였나)
                write_debug(self.debug_dir, 0, page, RuntimeError(
                    "로그인 단계에서 멈춤 — 수임처 목록의 '회사명' 검색칸을 찾지 못했습니다"), self.flow or {},
                    names=[c["name"] for c in self.clients], label="로그인")
            return
        self.phase = RUNNING
        for i, c in enumerate(self.clients, start=1):
            if self.stop:
                self.message = "멈췄습니다(수집 중단)"
                break
            if window_closed(page):
                self.stop = True
                self.message = "위하고 창이 닫혀 멈췄습니다"
                break
            name = c["name"]
            self._set(name, status=RUNNING)
            self.message = f"{i}/{len(self.clients)} {name} 받는 중"
            self._client(page, cfg, i, c)
            self._pause(float(cfg.get("delay_seconds", 3.0)))   # 위하고에 부담을 주지 않게(중단은 바로)
        else:
            self.message = "다 받았습니다"
        if self.stop and not self.message.startswith(("멈췄", "위하고 창이 닫혀")):
            self.message = "멈췄습니다(수집 중단)"

    def _write_summary(self) -> None:
        """다 받지 못했으면(멈춤 · 실패 · 로그인 단계) 진행 기록을 collect_debug 에 — 어디서 멈췄는지 · 수임처별 상태(순번만, 이름 가림)."""
        snap = self.snapshot()
        if not self.debug_dir or all(v.get("status") == DONE for v in snap.values()) and snap:
            return
        try:
            from datetime import datetime
            names = [c["name"] for c in self.clients]
            lines = [f"[진행 기록] 마지막 단계: {self.phase or '-'} · 메시지: {self.message}"]
            for i, c in enumerate(self.clients, start=1):
                v = snap.get(c["name"], {})
                lines.append(f"{i}번째 수임처: {v.get('status', '')} · 파일 {v.get('files', 0)} · {v.get('note', '')}")
            d = Path(self.debug_dir)
            d.mkdir(parents=True, exist_ok=True)
            (d / f"{datetime.now().strftime('%Y%m%d-%H%M%S')}_진행기록.txt").write_text(
                "\n".join(mask_lines(lines, names)), encoding="utf-8")
        except Exception:  # noqa: BLE001 — 기록을 못 남겨도 그만
            pass

    def _pause(self, seconds: float) -> None:
        """수임처 사이 쉬기 — '수집 중단'을 누르면 바로 깬다."""
        left = seconds
        while left > 0 and not self.stop:
            step = min(0.5, left)
            self.sleep(step)
            left -= step

    def _parts(self, cfg) -> list:
        """이 수임처에서 할 일들 — [(이름, (탭, 수임처, 폴더) → (파일, 안 된 것[, 알림]))]. 일마다 수임처를 새로 연다."""
        if self.parts:
            return list(self.parts)
        from kafa.fetch.flow import replay

        def legacy(pg, name, folder):
            if self.runner is not None:
                return self.runner(pg, name, folder)
            return replay(pg, self.flow["steps"], folder, timeout_ms=int(cfg.get("timeout_ms", 20000)),
                          gap=float(cfg.get("menu_retry_seconds", 1.0)), should_stop=lambda: self.stop,
                          sleep=self.sleep), []
        return [("", legacy)]

    def _client(self, page, cfg, i: int, c: dict) -> None:
        """그 수임처의 일들(신용카드 · 기초정보)을 차례로. 일마다 수임처를 새로 열고, 끝나면 목록 탭만 남긴다.
        상태: 안 된 일이 있으면 '일부 받음'(된 일이 있을 때) · '실패', 중간에 멈췄으면 '멈춤', 받은 것이 없으면 '받은 파일 없음'."""
        from kafa.fetch.plan import safe_name
        name = c["name"]
        names = [x["name"] for x in self.clients]
        parts = self._parts(cfg)
        got_files, problems, notes, regs, ran, any_ok, cut = 0, [], [], [], 0, False, False
        for label, run in parts:
            if self.stop:
                break
            ran += 1
            pg = page
            try:
                with tempfile.TemporaryDirectory() as tmp:
                    pg = open_client(page, cfg, name, c.get("cno", ""), say=lambda m: None, sleep=self.sleep)
                    folder = Path(self.save_dir) / safe_name(name) if (self.save_dir and label != "신용카드") else Path(tmp)
                    out = run(pg, name, folder) or ([], [])
                    cut = cut or self.stop                     # 이 일을 하는 동안 '수집 중단' — 받은 것까지만
                    files, probs = list(out[0] or []), list(out[1] or [])
                    notes += list(out[2]) if len(out) > 2 and out[2] else []
                    ok = bool(out[3]) if len(out) > 3 else bool(files)
                    res = (self.on_files(name, files) if self.on_files and files else {}) or {}
                got_files += len(files)
                any_ok = any_ok or ok
                if res.get("note"):
                    regs.append(str(res["note"]))
                problems += [f"{label} {x}".strip() for x in probs]
                if probs and self.debug_dir:
                    write_debug(self.debug_dir, i, pg, RuntimeError(" / ".join(probs)), self.flow or {}, names=names, label=label)
            except Exception as e:  # noqa: BLE001 — 그 일이 안 돼도 다음 일 · 다음 수임처로
                problems.append(f"{label} {_why(e)}".strip())
                if self.debug_dir:
                    write_debug(self.debug_dir, i, pg, e, self.flow or {}, names=names, label=label)
            close_extra_tabs(page, cfg)                        # 열린 회계 · 거래처등록 창을 닫는다
        note = " · ".join(notes + regs) + (f" · 안 된 것 {len(problems)}: {problems[0][:80]}" if problems else "")
        if cut:
            status = STOPPED                                   # 수집 중단 — 받은 것까지만(파일 수 · 등록은 위에 그대로)
        elif problems:
            status = PARTIAL if any_ok else FAILED
        elif ran < len(parts):
            status = STOPPED
        else:
            status = DONE if any_ok else EMPTY
        self._set(name, status=status, files=got_files, note=note.strip(" ·"))

    def start(self) -> None:
        if self.window is not None:                    # 켜져 있는(또는 방금 연) 위하고 창에서
            self.running = True
            self.window.submit(self.run_on)
            return
        threading.Thread(target=self.run, daemon=True).start()


@dataclass
class RecordJob:
    """처음 한 번 — 프로그램이 연 수임처에서 사람이 기초정보 엑셀을 직접 받는 동안 클릭 순서를 기록한다.
    사람이 화면의 '기록 끝'을 누르면(stop) 저장한다. 그때 받은 파일도 on_files 로 그 수임처에 등록한다."""
    client: dict                                    # {"name", "cno"}
    on_files: object = None
    session_factory: object = WehagoSession
    config_dir: str | None = None
    sleep: object = time.sleep
    window: object = None                           # 켜져 있는 위하고 창(WehagoWindow) — 있으면 그 창에서
    own_window: bool = False
    message: str = ""
    phase: str = ""
    steps: list = field(default_factory=list)
    files: int = 0
    saved: bool = False
    running: bool = False
    stop: bool = False

    def run(self) -> None:
        self.running = True
        try:
            with self.session_factory() as page:
                self._work(page)
        except Exception as e:  # noqa: BLE001
            self.message = _why(e)
        finally:
            self.phase = ""
            self.running = False

    def run_on(self, page) -> None:
        try:
            if page is None:
                self.message = "위하고 창이 닫혀 멈췄습니다" if not self.window.error else self.window.error
                return
            self._work(page)
        except Exception as e:  # noqa: BLE001
            self.message = _why(e)
        finally:
            self.phase = ""
            self.running = False
            if self.own_window and self.window is not None:
                self.window.close()

    def start(self) -> None:
        if self.window is not None:
            self.running = True
            self.window.submit(self.run_on)
            return
        threading.Thread(target=self.run, daemon=True).start()

    def _work(self, page) -> None:
        from kafa.fetch.flow import record_steps, trim
        cfg = _cfg(self.config_dir)
        self.phase = LOGIN
        if not wait_login(page, cfg, should_stop=lambda: self.stop, say=lambda m: setattr(self, "message", m),
                          sleep=self.sleep):
            return
        self.phase = "기록"
        pg = open_client(page, cfg, self.client["name"], self.client.get("cno", ""), say=lambda m: None,
                         sleep=self.sleep)
        self.message = (f"{self.client['name']} 회계 화면을 열었습니다. 기초정보에서 받을 화면(거래처등록 일반 · 금융 · 카드, "
                        "회사등록, 계정과목)의 엑셀을 차례로 직접 받은 뒤, 프로그램의 '기록 끝'을 누르세요.")
        steps, downloads = record_steps(pg, should_stop=lambda: self.stop,
                                        on_event=lambda m: setattr(self, "message", f"기록 중 — {m}"),
                                        sleep=self.sleep)
        self.steps = trim(steps)
        self.files = len(downloads)
        if not self.files:
            self.message = "받은 파일이 없어 기록하지 않았습니다. 엑셀을 직접 받아 본 뒤 '기록 끝'을 눌러 주세요."
            return
        save_flow(self.steps, self.files)
        self.saved = True
        note = ""
        if self.on_files:
            with tempfile.TemporaryDirectory() as tmp:
                paths = []
                for i, d in enumerate(downloads, start=1):
                    dest = Path(tmp) / f"{i:02d}_{Path(str(getattr(d, 'suggested_filename', '') or 'file.xlsx')).name}"
                    try:
                        d.save_as(str(dest))
                        paths.append(dest)
                    except Exception:  # noqa: BLE001
                        continue
                note = str((self.on_files(self.client["name"], paths) or {}).get("note") or "") if paths else ""
        self.message = f"기록했습니다 — 클릭 {len(self.steps)}번 · 파일 {self.files}개." + (f" {note}" if note else "")


_BIZ = re.compile(r"\d{3}-?\d{2}-?\d{5}")
_LONG = re.compile(r"\d{8,}")


def mask_lines(lines, names=()) -> list[str]:
    """화면 구조 기록에서 수임처 이름 · 사업자번호 · 긴 숫자를 가린다(스크립트를 다듬는 사람 · 클로드가 봐도 되게)."""
    out = []
    for line in lines:
        t = str(line)
        for n in sorted({str(x) for x in names if x}, key=len, reverse=True):
            t = t.replace(n, "‹수임처›")
        out.append(_BIZ.sub("‹사업자번호›", _LONG.sub("‹번호›", t)))
    return out


def write_debug(folder, index: int, page, error: Exception, flow: dict, *, names=(), label: str = "") -> Path | None:
    """실패한 수임처(순번만)의 화면 구조 — 어느 단계에서 멈췄는지 · 그 단계를 찾던 후보 · 탭 · 프레임 · 요소(값 없음)."""
    from datetime import datetime

    from kafa.fetch.flow import ReplayFailed, selectors
    from kafa.fetch.inspect import inspect_page
    try:
        d = Path(folder)
        d.mkdir(parents=True, exist_ok=True)
        lines = [f"[실패] {index}번째 수임처 · {type(error).__name__}: {error}"]
        step = getattr(error, "step", None)
        if isinstance(error, ReplayFailed) and step is not None:
            lines.append(f"[찾던 단계] {step.get('text') or step.get('tag')} — 후보: {selectors(step)}")
        lines.append(f"[기록한 순서] {[(s.get('text') or s.get('tag'), bool(s.get('download'))) for s in flow.get('steps', [])]}")
        try:
            lines += inspect_page(page)
        except Exception as e2:  # noqa: BLE001 — 창이 닫혔으면 구조 없이
            lines.append(f"(화면을 읽지 못했습니다: {type(e2).__name__})")
        p = d / f"{datetime.now().strftime('%Y%m%d-%H%M%S')}_{index:03d}{'_' + label if label else ''}.txt"
        p.write_text("\n".join(mask_lines(lines, names)), encoding="utf-8")
        return p
    except Exception:  # noqa: BLE001 — 기록을 못 남겨도 받기는 계속
        return None


def _why(e: Exception) -> str:
    """화면에 보일 까닭 — 회사명 · 번호가 섞이지 않게 짧게."""
    from kafa.fetch.flow import ReplayFailed
    from kafa.fetch.wehago import WrongClient
    if isinstance(e, (ReplayFailed, WrongClient, RuntimeError)):
        return str(e)[:200]
    return f"문제가 생겼습니다({type(e).__name__})"


# ── 명령줄(다듬을 때 — Claude Code 가 터미널에서 돌려 본다: docs/cowork_collect_tune.md) ──

def main(argv=None) -> int:
    """python -m kafa.collect record --client 이름 | run --client 이름 [...] | show   (--base kafa 폴더)
    로그인은 뜬 창에서 사람이. 화면에 찍는 것은 단계 · 상태 · 건수뿐(수임처는 순번으로)."""
    import argparse
    import json

    from kafa.desk import Paths
    from kafa.screen import actions as a
    from kafa.screen.server import Ctx
    ap = argparse.ArgumentParser(prog="python -m kafa.collect")
    ap.add_argument("cmd", choices=["record", "run", "show", "list", "console", "js", "inspect", "tabs", "save", "quit",
                                    "click", "keys", "cell", "try-type"])
    ap.add_argument("--data", default=None, help="js · keys — 넣을 값 파일(엑셀 · CSV · JSON). 값은 창에만, 출력에는 건수 · 칸 이름만")
    ap.add_argument("--value", default=None, help="keys — 칠 값 '줄:칸'(예: 3:계정코드, --data 의 3번째 줄)")
    ap.add_argument("--keys", default="", help="keys — 칠 키(쉼표로: Tab,Enter …)")
    ap.add_argument("--x", type=float, default=None)
    ap.add_argument("--y", type=float, default=None)
    ap.add_argument("--selector", default=None)
    ap.add_argument("--right", action="store_true")
    ap.add_argument("--double", action="store_true")
    ap.add_argument("script", nargs="?", default=None, help="js · save — 스크립트 파일(- 면 표준 입력)")
    ap.add_argument("--client", action="append", default=[])
    ap.add_argument("--no", type=int, action="append", default=[], help="수임처 번호(list 로 본 번호) — 이름 대신")
    ap.add_argument("--base", default=None)
    ap.add_argument("--tab", type=int, default=None)
    ap.add_argument("--frame", type=int, default=None)
    ap.add_argument("--name", default="data")
    ap.add_argument("--row", type=int, default=None, help="cell — 그림 표의 몇 번째 줄(1부터)")
    ap.add_argument("--col", default=None, help="cell — 칸 이름(화면 머리글, 예: 비고)")
    ap.add_argument("--text", default=None, help="keys · cell — 시험용으로 직접 칠 글자(실제 값은 --data · --value 로 이 PC 파일에서)")
    ap.add_argument("--port", type=int, default=None)
    ap.add_argument("--how", choices=["keys", "api"], default="keys",
                    help="try-type — keys: 사람처럼(칸 열고 치고 Tab) · api: 표 기능으로 값을 바로 넣기")
    ap.add_argument("--to", default=None, help="try-type — 바꿔 볼 유형(카과 · 일반 · 카면 …, 기본은 설정 swap)")
    ap.add_argument("--back", action="store_true", help="try-type — 마지막 시험에서 바꾼 칸을 원래 값으로")
    ap.add_argument("--json", action="store_true", help="try-type — 결과를 JSON 으로도")
    ap.add_argument("--what", action="append", default=[], choices=["cards", "basics"],
                    help="run — 받을 것(신용카드 매입 · 기초정보, 기본 둘 다)")
    ap.add_argument("--month", default="", help="run — 신용카드 매입의 달(2026-11, 기본 지난달)")
    args = ap.parse_args(argv)
    if args.no or args.cmd == "list":
        from kafa.desk import Paths, base_dir
        bctx = Ctx(base=base_dir(args.base))
        Paths(bctx.base).ensure()
        targets = a._collect_targets(bctx)
        if args.cmd == "list":                         # 번호와 첫 글자만 — 이름은 Claude 에게 보이지 않게
            for i, t in enumerate(targets, start=1):
                print(f"{i:3d}. {t['name'][:1]}{'*' * min(len(t['name']) - 1, 6)}{'' if t['cno'] else '  (수임처코드 없음)'}")
            return 0
        bad = [n for n in args.no if not 1 <= n <= len(targets)]
        if bad:
            print(f"없는 번호: {bad} (python -m kafa.collect list 로 번호를 보세요)")
            return 2
        args.client = list(args.client) + [targets[n - 1]["name"] for n in args.no]
    if args.cmd == "try-type":
        return _try_type(args)
    if args.cmd in ("console", "js", "inspect", "tabs", "save", "quit", "click", "keys", "cell"):
        return _console_cmd(args)
    if args.cmd == "show":
        flow = load_flow()
        if not flow:
            print("기록 없음")
            return 1
        print(json.dumps({**flow, "steps": [{k: v for k, v in st.items() if k != "path"} | {"path": st.get("path", "")}
                                             for st in flow["steps"]]}, ensure_ascii=False, indent=1))
        return 0
    from kafa.desk import base_dir
    base = base_dir(args.base)
    Paths(base).ensure()
    ctx = Ctx(base=base)
    names = [str(n) for n in args.client]
    if not names:
        print("--client 로 수임처 이름을 주세요(처음에는 하나만).")
        return 2
    stop_file = base / "_내부" / STOP_FILE                # 이 파일이 생기면 멈춤 · 기록 끝(엔터를 칠 수 없는 곳에서)
    stop_file.unlink(missing_ok=True)
    if args.cmd == "record":
        a.collect_record(ctx, names[0])
        print("위하고 창에서 로그인하세요. 수임처 회계 화면이 열리면 기초정보 엑셀을 직접 받고, 다 받았으면 여기서 엔터를 누르세요"
              f"(또는 {stop_file} 파일을 만드세요).")

        def _enter():
            try:
                input()
                ctx.collect_job.stop = True
            except (EOFError, OSError):
                pass
        threading.Thread(target=_enter, daemon=True).start()
    else:
        try:
            r = a.collect_start(ctx, names, args.what or None, args.month)
        except a.ActionError as e:
            print(str(e))
            return 2
        if r.get("plain"):                                  # 일반 브라우저의 위하고는 명령에서 닫지 않는다
            print(r["message"] + " 그 브라우저 창을 닫고 다시 실행해 주세요.")
            return 2
    last = ""
    while ctx.collect_job.running:
        if stop_file.exists():
            ctx.collect_job.stop = True
            stop_file.unlink(missing_ok=True)
        st = a.collect_state(ctx)
        line = f"[{st['phase']}] {st['message']}"
        if line != last:
            print(mask_lines([line], names)[0])
            last = line
        time.sleep(1)
    st = a.collect_state(ctx)
    print(mask_lines([f"끝: {st['message']}"], names)[0])
    for i, c in enumerate(st.get("clients") or [], start=1):
        print(mask_lines([f"  {i}번째: {c.get('status')} · 파일 {c.get('files', 0)} · {c.get('note', '')}"], names)[0])
    dbg = sorted((base / "_내부" / "collect_debug").glob("*.txt"))
    if dbg:
        print(f"실패 기록: {dbg[-1]}")
    ok = all(c.get("status") == DONE for c in st.get("clients") or []) if args.cmd == "run" else bool(
        getattr(ctx.collect_job, "saved", False))
    return 0 if ok else 1


def _console_cmd(args) -> int:
    """콘솔 통로(kafa/fetch/console.py) — console 은 창을 열어 두고, 나머지는 그 창에 요청을 보낸다."""
    import json

    from kafa.fetch import console
    port = args.port or console.DEFAULT_PORT
    if args.cmd == "console":
        from kafa.desk import Paths, base_dir
        from kafa.screen.wehago_clients import load_links
        base = base_dir(args.base)
        Paths(base).ensure()
        names = list(load_links()) + list(args.client)
        try:
            from kafa.config_loader import load_clients
            names += [str(k) for k in (load_clients().get("clients") or {})]
        except Exception:  # noqa: BLE001
            pass
        console.serve(base, port=port, names=names)
        return 0
    if args.cmd == "quit":
        print(json.dumps(console.send({"kind": "quit"}, port), ensure_ascii=False))
        return 0
    req: dict = {"kind": args.cmd, "tab": args.tab, "frame": args.frame}
    if args.data:
        req["data"] = str(Path(args.data).expanduser().resolve())
    if args.cmd in ("keys", "cell"):
        req.update(keys=[k for k in args.keys.split(",") if k.strip()], value_ref=args.value, text=args.text)
    if args.cmd == "cell":
        req.update(row=args.row, col=args.col)
    if args.cmd == "click":
        req.update(x=args.x, y=args.y, selector=args.selector, right=args.right, double=args.double)
    if args.cmd in ("js", "save"):
        if not args.script:
            print("스크립트 파일을 주세요(- 면 표준 입력).")
            return 2
        req["js"] = sys.stdin.read() if args.script == "-" else Path(args.script).read_text(encoding="utf-8")
    if args.cmd == "save":
        if not args.client:
            print("--client 로 수임처를 주세요.")
            return 2
        req.update(client=args.client[0], name=args.name)
    res = console.send(req, port)
    if args.cmd == "inspect" and res.get("ok"):
        print("\n".join(res.get("lines") or []))
    else:
        print(json.dumps(res, ensure_ascii=False, indent=1))
    return 0 if res.get("ok") else 1


TRY_LOG = "0단계_유형시험.jsonl"          # _내부/collect_debug/ — 시험마다 한 줄(줄 번호 · 유형 낱말 · 결과만 — 이름 · 번호 없음)


def _try_type(args) -> int:
    """위하고 반영 0단계 시험 — 신용카드 화면 첫째 줄(--row)의 유형을 읽고 다른 값으로 바꿔 본 뒤 다시 읽어 바뀌었는지 본다
    (2026-12-17 사용자). 콘솔 통로(python -m kafa.collect console)가 열려 있고, 그 창에 신용카드 화면이 떠 있어야 한다.
    저장 · 전송은 누르지 않는다(통로가 막는다) — 위하고 화면에서 눈으로 확인하고, 되돌리려면 --back."""
    import json

    from kafa.config_loader import load_rules
    from kafa.desk import Paths, base_dir
    from kafa.fetch import console, grid_try
    port = args.port or console.DEFAULT_PORT
    cfg = grid_try.settings()
    col = str(args.col or cfg["column"])
    row = int(args.row or 1)
    base = base_dir(args.base)
    Paths(base).ensure()
    log = base / "_내부" / "collect_debug" / TRY_LOG
    codes = {str(k): str(v) for k, v in (load_rules().get("vat_type_codes") or {}).items()}

    def ask(req):
        return console.send({"tab": args.tab, "frame": args.frame, **req}, port)

    first = ask({"kind": "grid_try", "op": "read", "row": row, "col": col})
    if not first.get("ok"):
        print(f"읽지 못했습니다: {first.get('error')}")
        if first.get("columns"):
            print("이 표의 칸: " + " · ".join(str(c) for c in first["columns"]))
        print("위하고 창에 신용카드 화면(표)이 떠 있는지, 표의 줄을 한 번 눌러 두었는지 봐 주세요.")
        return 1
    lab = first.get("labels") or {}
    before, raw_before = str(lab.get("before") or ""), str(lab.get("raw_before") or "")
    options = [str(x) for x in lab.get("options") or []]
    last = None
    if args.back:
        try:
            lines = [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines() if x.strip()]
            last = next((x for x in reversed(lines) if x.get("row") == row and x.get("col") == col and not x.get("back")), None)
        except (OSError, ValueError):
            last = None
        if not last:
            print("되돌릴 시험 기록이 없습니다.")
            return 1
        target, target_raw = str(last.get("before") or ""), str(last.get("raw_before") or "")
    else:
        target = str(args.to or grid_try.pick_target(before, options, cfg["swap"]))
        target_raw = ""
    if not target or target == before:
        print(f"바꿔 볼 값을 정하지 못했습니다(지금 '{before}'). --to 일반 처럼 주세요.")
        return 1
    if args.how == "api":
        res = ask({"kind": "grid_try", "op": "set", "row": row, "col": col, "to_label": target, "to_raw": target_raw or None})
        typed = "표 기능(값 바로 넣기)"
    else:
        text = codes.get(target, target) if cfg["type_as"] == "code" else target
        if args.back and target_raw and cfg["type_as"] == "code":
            text = codes.get(target, target_raw)
        put = ask({"kind": "cell", "row": row, "col": col, "text": text, "keys": cfg["commit_keys"]})
        typed = f"사람처럼(칸 열고 '{text}' 치고 {'+'.join(cfg['commit_keys'])})"
        if not put.get("ok"):
            print(f"칸에 치지 못했습니다: {put.get('error')}" + (f" · 막힘: {put['blocked']}" if put.get("blocked") else ""))
            return 1
        time.sleep(cfg["settle"])
        res = ask({"kind": "grid_try", "op": "read", "row": row, "col": col})
    if not res.get("ok"):
        print(f"바꾸지 못했습니다: {res.get('error')}")
        return 1
    lab2 = res.get("labels") or {}
    after, raw_after = str(lab2.get("after") or lab2.get("before") or ""), str(lab2.get("raw_after") or lab2.get("raw_before") or "")
    changed = after == target or (target_raw and raw_after == target_raw)
    other = (res.get("changed_since_last") or res.get("changed") or {}).get("columns") or []
    rec = {"at": time.strftime("%Y-%m-%d %H:%M:%S"), "row": row, "col": col, "how": args.how, "back": bool(args.back),
           "before": before, "raw_before": raw_before, "to": target, "after": after, "raw_after": raw_after, "ok": bool(changed),
           "editable": first.get("editable"), "editor": first.get("editor"), "state": [first.get("state_before"), res.get("state_after")],
           "other_changed": other, "blocked": res.get("blocked") or []}
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    print(f"칸: {row}번째 줄 · '{first.get('col')}' (표 줄 {first.get('rows')}개) · 고칠 수 있는 칸: {'예' if first.get('editable') else '아니오'}"
          + (f" · 편집기 {first.get('editor')}" if first.get("editor") else ""))
    if options:
        print("고를 수 있는 값: " + " · ".join(options))
    print(f"{'되돌리기' if args.back else '바꾸기'} 전: {before}" + (f" (저장 값 {raw_before})" if raw_before and raw_before != before else ""))
    print(f"바꾼 길: {typed} → '{target}'")
    print(f"바꾼 뒤: {after}" + (f" (저장 값 {raw_after})" if raw_after and raw_after != after else "")
          + ("  ✓ 바뀌었습니다" if changed else "  ✗ 바뀌지 않았습니다"))
    print(f"줄 상태: {first.get('state_before')} → {res.get('state_after')}")
    print("다른 칸: " + (f"함께 바뀐 칸 {len(other)}개 — {' · '.join(map(str, other))}" if other
                        else f"바뀐 칸 없음(확인한 칸 {res.get('fields_checked', 0)}개)"))
    if res.get("blocked"):
        print(f"⚠ 저장 · 전송을 누르려다 막힌 것: {res['blocked']}")
    print("저장은 누르지 않았습니다. 위하고 화면에서 그 줄의 유형 · 공제 같은 연동 칸이 어떻게 보이는지 눈으로 확인해 주세요."
          + ("" if args.back else " 되돌리려면: python -m kafa.collect try-type --back"))
    if args.json:
        print(json.dumps(rec, ensure_ascii=False, indent=1))
    return 0 if changed else 1


if __name__ == "__main__":
    raise SystemExit(main())
