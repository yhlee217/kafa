"""kafa-lookup try — 대행사 조회 한 건 시험(개발 PC · 첫 실사용 전 점검).

본인 카드로 실제 결제한 대행사 건 하나를 그 대행사 조회 화면에서 찾아본다. 카드번호는 화면에 보이지 않게
입력받고(또는 --client 로 등록된 카드), 결과는 '읽었나'만 찍는다(--show 면 가게 · 상품 이름도).
결과 화면은 이름 · 숫자를 가린 구조로 찍고 _내부/pg_debug 에 남긴다 — 그대로 아드님/클로드에게 보내도 된다.
조회 결과를 읽는 자리(config/lookup/pg_sites.yaml auto_lookup)를 실제 화면에 맞추는 데 쓴다.
"""
from __future__ import annotations

import getpass
import sys
from pathlib import Path


def _say(*a) -> None:
    print(*a, flush=True)


def main_try(args, *, ask_secret=getpass.getpass, session_factory=None, drivers=None,
             wait=input) -> int:
    from kafa.lookup import pg_auto
    from kafa.lookup.cards import CardError, candidates, mask, normalize_number
    from kafa.lookup.stage2 import PG_PAGE, route_for

    route, site = route_for(args.site, config_dir=args.config_dir)
    if route != PG_PAGE:
        _say(f"'{args.site}' 는 조회 화면이 있는 대행사로 알아보지 못했습니다(config/lookup/pg_sites.yaml).")
        return 2
    drivers = drivers or pg_auto.DRIVERS
    driver = drivers.get(str(site.get("driver") or ""))
    if driver is None:
        _say(f"{site['창구']} 는 아직 조회기가 없습니다.")
        return 2
    if session_factory is None:                # 카드번호를 묻기 전에 — 자동화 창이 꺼져 있으면(기본) 여기서 끝(kafa/browser_mode.py)
        from kafa.browser_mode import require
        require("대행사 조회 창")
    date = pg_auto._norm_date(args.date)
    if len(date) != 10 or args.amount <= 0:
        _say("결제일(2026-12-01)과 금액(원)을 확인해 주세요.")
        return 2

    if args.client:
        cards = [c["number"] for c in candidates(args.client) if driver.can_use(c["number"])]
        if not cards:
            _say(f"그 수임처에 {site['창구']} 조회에 쓸 카드번호가 없습니다(프로그램 '수임처'에서 등록).")
            return 2
    else:
        try:
            cards = [normalize_number(ask_secret("카드번호(화면에 보이지 않습니다): "))]
        except (CardError, EOFError) as e:
            _say(str(e) or "카드번호를 받지 못했습니다.")
            return 2
        if not driver.can_use(cards[0]):
            _say(f"{site['창구']} 조회에는 카드번호 16자리가 모두 있어야 합니다.")
            return 2

    t = pg_auto.Target(key="try#0", file="try", row=0, client=args.client or "", date=date,
                       amount=args.amount, vendor=args.site, site=site["창구"], driver=driver.name,
                       auto=bool(driver.auto))
    _say(f"{t.site} · {date} · {args.amount:,}원 — 조회 창을 엽니다"
         + ("" if driver.auto else " (창에서 보안문자를 풀고 조회를 눌러 주세요 · 5분 기다립니다)"))
    base = Path(args.base).expanduser() if args.base else None
    out, text = None, ""
    try:
        with (session_factory or pg_auto.BrowserSession)() as sess:
            for number in cards:
                page = sess.new_page()
                _say(f"  카드 {mask(number)}")
                try:
                    out = pg_auto.run_one(driver, page, t, number, config_dir=args.config_dir,
                                          on_human=lambda: _say("  → 보안문자를 기다립니다"))
                except Exception as e:  # noqa: BLE001 — 화면이 바뀌었거나 막혔다
                    out = pg_auto.Outcome(pg_auto.FAILED, note=f"조회 화면에서 문제: {type(e).__name__}: {str(e)[:200]}")
                text = pg_auto._all_text(page)
                if out.status != pg_auto.NONE:
                    break
            _show(out, text, args.show, base, t)
            try:
                wait("창을 확인한 뒤 Enter 를 누르면 닫습니다… ")
            except EOFError:
                pass
    except RuntimeError as e:                      # 조회 기능(Playwright) 없음
        _say(str(e))
        return 2
    return 0 if out and out.status == pg_auto.FOUND else 1


def _show(out, text: str, show: bool, base: Path | None, t) -> None:
    from kafa.lookup import pg_auto
    _say("")
    _say(f"결과: {out.status}" + (f" — {out.note}" if out.note else ""))
    if out.status == pg_auto.FOUND:
        if show:
            _say(f"  가게: {out.merchant or '(못 읽음)'}")
            _say(f"  상품: {out.product or '(못 읽음)'}")
        else:
            _say(f"  가게 이름: {'읽음' if out.merchant else '못 읽음'} · 상품: {'읽음' if out.product else '못 읽음'}"
                 "  (이름을 보려면 --show)")
    sk = pg_auto.masked_skeleton(text)
    lines = [ln for ln in sk.splitlines() if ln.strip("■ ")]
    _say("")
    _say("── 결과 화면 구조(이름 · 숫자는 가림 — 그대로 보내도 됩니다) ──")
    for ln in lines[:80]:
        _say("  " + ln)
    if len(lines) > 80:
        _say(f"  … {len(lines) - 80}줄 더")
    if base is not None:
        try:
            _say(f"  기록: {pg_auto.save_debug(base, t, text)}")
        except OSError:
            pass


if __name__ == "__main__":  # pragma: no cover
    sys.exit(1)


# ── kafa-lookup probe — 조회 화면의 칸 구조만 저장(조회기를 만들 때) ──

# 칸의 생김새만 — 무엇이 적혀 있는지(값)는 읽지 않는다. 라디오 · 체크박스의 value 는 화면이 정한 선택지 이름이다.
_FIELDS_JS = """() => {
  const vis = e => !!(e.offsetWidth || e.offsetHeight || e.getClientRects().length);
  const lab = e => { let t = ''; if (e.id) { const l = document.querySelector(`label[for='${e.id}']`); if (l) t = l.innerText; }
    if (!t && e.closest('label')) t = e.closest('label').innerText; return (t || '').trim().slice(0, 40); };
  const out = [];
  for (const e of document.querySelectorAll('input,select,textarea,button,a,iframe,img')) {
    const tag = e.tagName.toLowerCase();
    if (tag === 'input' && e.type === 'hidden') continue;
    if (tag === 'a' && !/조회|검색|확인|다음/.test(e.innerText || '')) continue;
    if (tag === 'img' && !/captcha|Captcha|보안/.test((e.src || '') + (e.alt || ''))) continue;
    out.push({tag, type: e.type || '', id: e.id || '', name: e.name || '', cls: (e.className || '').toString().slice(0, 40),
      placeholder: (e.placeholder || '').slice(0, 40), maxlength: e.maxLength > 0 ? e.maxLength : '', readonly: !!e.readOnly,
      visible: vis(e), label: lab(e), text: ['button', 'a'].includes(tag) ? (e.innerText || '').trim().slice(0, 30) : '',
      choice: ['radio', 'checkbox'].includes(e.type) ? (e.value || '').slice(0, 20) : '',
      options: tag === 'select' ? [...e.options].map(o => o.text.trim() + '=' + o.value).slice(0, 25) : '',
      onclick: (e.getAttribute('onclick') || '').slice(0, 60), src: tag === 'iframe' ? e.src : ''});
  }
  return out; }"""


def page_fields(page) -> list[dict]:
    """열린 화면(화면 안 창까지)의 입력 칸 · 버튼 · 보안문자 그림 — 값 없이 생김새만."""
    rows = []
    for f in page.frames:
        try:
            for x in f.evaluate(_FIELDS_JS):
                x = {k: v for k, v in x.items() if v not in ("", None, False, [])}
                if f != page.main_frame:
                    x["frame"] = f.url[:80]
                rows.append(x)
        except Exception as e:  # noqa: BLE001
            rows.append({"frame": f.url[:80], "error": str(e)[:80]})
    return rows


def main_probe(args, *, session_factory=None, wait=input) -> int:
    """대행사 조회 화면을 열고, 사람이 '신용카드 · 카드번호로 조회'까지 골라 두면 칸 구조를 파일로 남긴다.
    이 개발 환경에서 접속이 막힌 대행사(KCP · 모빌리언스 …)의 조회기를 만들 때 아드님/클로드에게 보낸다 — 값은 들어 있지 않다."""
    import json
    from datetime import datetime

    from kafa.lookup import pg_auto
    from kafa.lookup.stage2 import PG_PAGE, route_for
    route, site = route_for(args.site, config_dir=args.config_dir)
    url = str(site.get("주소") or "")
    if route != PG_PAGE or not url.startswith("https://"):
        _say(f"'{args.site}' 의 조회 화면 주소가 config/lookup/pg_sites.yaml 에 없습니다.")
        return 2
    out_dir = Path(args.base).expanduser() / "_내부" / "pg_debug" if args.base else Path.cwd()
    with (session_factory or pg_auto.BrowserSession)() as sess:
        page = sess.new_page()
        page.goto(url, wait_until="domcontentloaded", timeout=30000)
        _say(f"{site['창구']} 조회 화면을 열었습니다. 창에서 결제수단 '신용카드', 조회 방식 '카드번호'를 골라 칸이 다 보이게 해 주세요.")
        _say("카드번호 · 금액은 넣지 마세요(칸 생김새만 저장합니다). 다 됐으면 여기서 Enter.")
        wait()
        rows = []
        for p in page.context.pages:
            rows.append({"page": p.url, "title": p.title(), "fields": page_fields(p)})
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"구조_{site['창구']}_{datetime.now().strftime('%Y%m%d_%H%M')}.json"
    path.write_text(json.dumps({"site": site["창구"], "url": url, "pages": rows}, ensure_ascii=False, indent=1),
                    encoding="utf-8")
    _say(f"저장했습니다: {path}")
    _say("값은 들어 있지 않습니다 — 이 파일을 아드님께 보내 주세요(조회기를 만드는 데 씁니다).")
    return 0

