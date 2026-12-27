"""결제대행사 조회 — 카드번호 + 결제일 + 금액으로 PG 소비자 조회 화면에서 실제 가게·상품을 찾는다.

배경(docs/domain_notes.md 'PG 조회 화면 재확인 2026-12-05'): PG 조회 API 는 가맹점용이라 쓸 수 없고,
소비자 조회 화면은 승인번호 없이 **카드번호 + 날짜 + 금액**으로 된다(토스·다날·이니시스·나이스).

- 토스·다날은 보안문자가 없어 프로그램이 끝까지 한다.
- 이니시스(reCAPTCHA)·나이스(이미지 보안문자)는 프로그램이 칸을 채우고 **사람이 보안문자를 푼다**.
  보안문자를 자동으로 뚫지 않는다(약관 위반이자 우리 원칙 위반).
- AI 를 쓰지 않는다. 카드번호·결과는 이 PC 밖으로 나가지 않는다.
- 결과 화면을 읽는 자리는 추측하지 않는다 — 화면 글에서 '상호·상품명' 같은 말 옆의 값을 읽고,
  못 읽으면 '확인 필요'로 두고 화면 구조를 가려서 기록한다(_내부/pg_debug/, 이름·숫자 가림).

칸 위치는 2026-12-05 각 화면에서 확인한 것이다(config/lookup/pg_sites.yaml).
"""
from __future__ import annotations

import json
import re
import sys
import threading
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

FOUND, NONE, CHECK, FAILED = "찾음", "없음", "확인 필요", "실패"
WAITING, RUNNING, HUMAN, NEED_CARD = "대기", "조회 중", "보안문자 기다림", "카드번호 필요"


def _cfg(config_dir=None) -> dict:
    from kafa.config_loader import load_pg_sites
    return (load_pg_sites(config_dir) or {}).get("auto_lookup") or {}


def _amount(v) -> int:
    try:
        return int(Decimal(str(v).replace(",", "")))
    except (InvalidOperation, ValueError):
        return 0


def _norm_date(v) -> str:
    """'2026-03-15' · '2026.03.15' · '20260315' → '2026-03-15'(못 읽으면 앞 10자 그대로)."""
    d = re.sub(r"[^0-9]", "", str(v or ""))[:8]
    return f"{d[:4]}-{d[4:6]}-{d[6:8]}" if len(d) == 8 else str(v or "")[:10]


# ── 대상 ──

@dataclass
class Target:
    key: str
    file: str
    row: int
    client: str
    date: str          # YYYY-MM-DD
    amount: int
    vendor: str
    site: str          # 창구 이름(토스페이먼츠 …)
    driver: str        # toss / danal / inicis / nicepay
    auto: bool
    memo: str = ""
    card_hint: str = ""   # 이용내역의 카드 뒤 4자리 — 맞는 카드부터 넣어 본다
    approval: str = ""    # 카드사 이용내역의 승인번호 — 승인번호가 꼭 필요한 곳(KCP · 웰컴)에 넣는다
    pay: str = ""         # 신용 · 체크 — 위하고 다운로드본의 대변(미지급 · 보통예금)으로 안 것. 그 종류로 등록한 카드부터 넣어 본다
    card_code: str = ""   # 위하고 표 읽기의 카드사_Code(카드마다 고유 — 2026-12-19 아드님) = 거래처등록 › 카드의 코드 → 그 카드를 맨 먼저


def pay_kind(credit_text: str) -> str:
    """다운로드본 대변 칸 → '신용'(미지급) · '체크'(보통예금) · ''. 위하고 카드 등록 때 정해진다(2026-11-26 담당자)."""
    t = re.sub(r"\s+", "", str(credit_text or ""))
    return "체크" if "보통예금" in t else "신용" if "미지급" in t else ""


def code_key(code) -> str:
    """카드 · 거래처 코드 맞추기 — 앞 0 을 뗀다(기초정보 가져오기의 코드 맞추기와 같게: '0000012345' = '12345')."""
    t = str(code or "").strip()
    return (t.lstrip("0") or "0") if t.isdigit() else t


def card_code_hit(c: dict, t) -> bool:
    return bool(getattr(t, "card_code", "")) and bool(c.get("code")) and code_key(c.get("code")) == code_key(t.card_code)


def order_cards(cards: list[dict], t) -> list[dict]:
    """넣어 볼 카드 순서 — 위하고 카드 Code 가 맞는 카드, 이용내역의 뒤 4자리가 맞는 카드, 그다음 결제 쪽(신용 · 체크)이 맞는 카드,
    종류를 모르는 카드, 다른 종류."""
    def rank(c):
        hint = bool(t.card_hint) and c["number"].endswith(t.card_hint)
        kind = c.get("kind") or ""
        side = 0 if (t.pay and kind == t.pay) else 1 if not (t.pay and kind) else 2
        return (not card_code_hit(c, t), not hint, side)
    return sorted(cards, key=rank)


def targets_from_sheet(rows: list[dict], *, config_dir: str | None = None,
                       min_amount: int | None = None, top_n: int | None = None,
                       approvals: dict | None = None) -> list[Target]:
    """전표 검토의 행 중 조회기가 있는 결제대행사 건 — 금액 큰 것부터.

    approvals: {행 키: 승인번호} — 승인번호가 꼭 필요한 곳(KCP · 웰컴)은 담당자가 적은 승인번호가 있는 건만 넣는다
    (열 번째 써 보기 낮음: 적어도 화면마다 들어갔다 빠졌다 했다)."""
    from kafa.config_loader import load_pg_sites
    from kafa.lookup.stage2 import PG_PAGE, route_for
    pr = (load_pg_sites(config_dir) or {}).get("priority") or {}
    floor = int(pr.get("min_amount", 0) if min_amount is None else min_amount)
    limit = int(pr.get("top_n", 0) if top_n is None else top_n)
    out = []
    for r in rows:
        route, site = route_for(r.get("vendor", ""), config_dir=config_dir)
        if route != PG_PAGE or not site.get("driver"):
            continue
        approval = str((approvals or {}).get(r.get("key")) or "")
        if needs_approval(site) and not approval:
            continue                      # 승인번호가 꼭 필요한 곳(KCP · 웰컴)은 승인번호를 적은 건만(위하고 자료에는 없다)
        amt = _amount(r.get("total"))
        if abs(amt) < floor or amt <= 0:
            continue                      # 작은 건·환불은 조회하지 않는다
        out.append(Target(key=r["key"], file=r["file"], row=int(r["row"]), client=r.get("client", ""),
                          date=_norm_date(r.get("date")), amount=amt, vendor=r.get("vendor", ""),
                          site=site["창구"], driver=str(site["driver"]), auto=bool(site.get("자동")),
                          memo=r.get("memo", ""), approval=approval if needs_approval(site) else ""))
    out.sort(key=lambda t: -t.amount)
    return out[:limit] if limit > 0 else out


def needs_approval(site: dict) -> bool:
    """그 대행사 조회기가 승인번호를 꼭 받아야 하나(pg_sites.yaml 의 driver → 조회기)."""
    d = DRIVERS.get(str(site.get("driver") or ""))
    return bool(d and d.needs_approval)


def _six_four(number: str) -> str:
    return f"{number[:6]}…{number[-4:]}" if len(number) >= 10 else ""


def assist_note(t, number: str, nth: tuple[int, int] = (1, 1)) -> str:
    """칸을 프로그램이 채우지 못하는 곳(웰컴) — 사람이 창에 넣을 값. 카드는 앞 6 · 뒤 4자리만(영수증에 찍히는 만큼).
    nth=(i, n): 어느 카드로 쓴 건지 몰라 n장을 차례로 넣어 볼 때 지금이 몇 번째인지."""
    card = _six_four(number)
    label = "카드 앞 6 · 뒤 4" + (f"({nth[0]}/{nth[1]}장째)" if nth[1] > 1 else "")
    parts = [f"{label}: {card}" if card else "", f"승인번호 {t.approval}" if t.approval else "",
             f"날짜 {t.date}", f"금액 {t.amount:,}원"]
    return "창에 넣을 것 — " + " / ".join(p for p in parts if p)


# ── 결과 읽기 ──

@dataclass
class Outcome:
    status: str
    merchant: str = ""
    product: str = ""
    bizno: str = ""
    note: str = ""
    excerpt: str = ""


def _label_value(lines: list[str], words: list[str]) -> str:
    for w in words:
        for i, line in enumerate(lines):
            s = line.strip()
            if not s.startswith(w):
                continue
            rest = s[len(w):].strip(" :：\t|")
            if rest and len(rest) <= 60:
                return rest
            for nxt in lines[i + 1:i + 3]:
                v = nxt.strip(" :：\t|")
                if v and len(v) <= 60 and not any(v.startswith(x) for x in words):
                    return v
    return ""


def parse_result(text: str, amount: int, *, before: str = "", config_dir: str | None = None) -> Outcome:
    """조회 뒤 화면 글 → 결과. before(조회 전 화면 글)에 있던 줄은 빼고 본다."""
    cfg = _cfg(config_dir)
    seen = set(before.splitlines())
    lines = [ln for ln in (text or "").splitlines() if ln.strip() and ln not in seen]
    body = "\n".join(lines)
    excerpt = body[:600]
    if any(p in body for p in cfg.get("none_phrases") or []):
        return Outcome(NONE, note="그 카드·날짜·금액의 결제가 없습니다", excerpt=excerpt)
    labels = cfg.get("label_words") or {}
    merchant = _label_value(lines, labels.get("가게") or [])
    product = _label_value(lines, labels.get("상품") or [])
    bizno = _label_value(lines, labels.get("사업자번호") or [])
    if merchant or product:
        return Outcome(FOUND, merchant=merchant, product=product, bizno=bizno, excerpt=excerpt)
    shown = f"{amount:,}"
    if shown in body or str(amount) in body:
        return Outcome(CHECK, note="결제는 나왔는데 가게 이름을 읽지 못했습니다 — 창을 보고 확인", excerpt=excerpt)
    return Outcome(CHECK, note="결과를 읽지 못했습니다 — 창을 보고 확인", excerpt=excerpt)


_KEEP = {"결제", "내역", "결제내역", "조회", "조회결과", "금액", "결제금액", "승인금액", "거래금액", "일자", "일시",
         "결제일", "결제일시", "거래일시", "승인일시", "승인", "승인번호", "번호", "카드", "카드번호", "카드사",
         "영수증", "매출전표", "할부", "일시불", "상태", "거래상태", "결제상태", "취소", "정상", "상점", "상점명",
         "상호", "상호명", "가맹점", "가맹점명", "상품", "상품명", "주문상품", "판매자", "사업자", "사업자번호",
         "사업자등록번호", "대표자", "대표자명", "전화", "전화번호", "주소", "닫기", "인쇄", "출력", "확인", "구매",
         "주문", "주문번호", "거래", "없습니다", "조회된", "내역이", "결과가", "원", "건"}


def masked_skeleton(text: str) -> str:
    """결과 화면 구조만 남긴 글 — 가게·사람 이름과 숫자를 가린다(아드님에게 보내도 되게).

    정해 둔 항목 이름과 **똑같은** 낱말만 남긴다('합성상점'처럼 항목 이름이 들어간 가게 이름도 가린다).
    """
    out = []
    for line in (text or "").splitlines()[:200]:
        toks = []
        for tok in line.split():
            t = re.sub(r"[0-9]", "9", tok)
            word = t.strip(":：|[]()<>·-")
            if word in _KEEP or re.fullmatch(r"[9,.\-:/()원%*]+", t):
                toks.append(t)
            else:
                toks.append("■")
        if toks:
            out.append(" ".join(toks))
    return "\n".join(out)


# ── 조회기(사이트마다) ──

class Driver:
    name = ""
    url = ""
    auto = True
    needs_approval = False     # 승인번호가 꼭 필요한 곳 — 승인번호가 있는 건(카드사 이용내역)만 조회한다
    assist = False             # 칸을 프로그램이 채우지 못하는 곳 — 화면만 열고 넣을 값을 프로그램 화면에 보인다

    def can_use(self, number: str) -> bool:
        return "*" not in number

    def fill(self, page, t: Target, number: str) -> None:  # pragma: no cover — 실제 화면
        raise NotImplementedError

    def submit(self, page) -> None:  # pragma: no cover
        raise NotImplementedError

    def after_human(self, page) -> bool:
        """사람이 보안문자를 푼 뒤 프로그램이 할 일(조회 누르기). 했으면 True."""
        return False


def _set(page, selector: str, value: str) -> None:
    """읽기 전용(달력) 칸에도 값을 넣는다 — 사람이 달력에서 고르는 것과 같은 값."""
    page.eval_on_selector(selector, """(e, v) => { e.value = v;
        e.dispatchEvent(new Event('input', {bubbles: true}));
        e.dispatchEvent(new Event('change', {bubbles: true})); }""", value)


def _radio(page, selector: str) -> None:
    """라디오 · 체크박스를 고른다 — 꾸민 것(라벨만 보이는 것)은 라벨을 누르고, 그래도 안 되면 값만 넣는다."""
    try:
        page.check(selector, force=True, timeout=3000)
        return
    except Exception:  # noqa: BLE001
        pass
    el_id = page.eval_on_selector(selector, "e => e.id")
    if el_id and page.locator(f"label[for='{el_id}']").count():
        page.locator(f"label[for='{el_id}']").first.click()
        return
    page.eval_on_selector(selector, """e => { e.checked = true; e.dispatchEvent(new Event('click', {bubbles: true}));
        e.dispatchEvent(new Event('change', {bubbles: true})); }""")


def _vuetify_date(page, opener: str, day: str) -> None:
    """달력(Vuetify)에서만 고를 수 있는 날짜 칸 — 달력을 열어 그 달로 넘기고 그 날을 누른다(사람이 하는 것과 같다)."""
    y, m, d = (int(x) for x in day.split("-"))
    page.click(opener)
    menu = page.locator(".v-menu__content.menuable__content__active").last
    menu.wait_for(timeout=5000)
    for _ in range(36):
        page.wait_for_timeout(350)                     # 달을 넘기는 동안은 머리글이 둘 — 보이는 것을 읽는다
        head = menu.locator(".v-date-picker-header__value button:visible").last.inner_text()
        hy, hm = (int(x) for x in re.findall(r"\d+", head)[:2])
        if (hy, hm) == (y, m):
            break
        label = "Previous month" if (hy, hm) > (y, m) else "Next month"
        menu.locator(f"button[aria-label='{label}']").first.click()
    page.wait_for_timeout(350)
    menu.locator(".v-date-picker-table--date button:visible", has_text=re.compile(rf"^\s*{d}\s*$")).last.click()
    page.wait_for_timeout(300)


def _check(page, selector: str) -> None:
    try:
        page.check(selector, force=True, timeout=3000)
    except Exception:  # noqa: BLE001 — 꾸민 체크박스
        page.eval_on_selector(selector, "e => { e.checked = true; e.dispatchEvent(new Event('change', {bubbles: true})); }")


class TossDriver(Driver):
    name, url, auto = "toss", "https://consumer.tosspayments.com/payment-history/card", True

    def fill(self, page, t, number):
        page.locator("input[type=radio]").first.check(force=True)        # 카드번호로 조회
        page.fill("input[name=cardNumber]", number)
        page.fill("input[name=amount]", str(t.amount))
        page.fill("input[maxlength='8']", t.date.replace("-", ""))

    def submit(self, page):
        page.get_by_role("button", name=re.compile("동의 후 조회")).click()
        page.wait_for_timeout(1200)
        more = page.get_by_role("button", name=re.compile("^(동의|동의하고|확인)"))
        if more.count():                                                   # 동의 창이 뜨는 경우
            more.first.click()


class DanalDriver(Driver):
    name, url, auto = "danal", "https://www.danalpay.com/customer_support/views_payments_step1", True

    def can_use(self, number):
        return len(number) >= 15 and "*" not in number[:6] and "*" not in number[-4:]

    def fill(self, page, t, number):
        page.locator("input[type=radio][name=service]").nth(1).check(force=True)   # 신용카드
        page.wait_for_timeout(500)
        page.fill("#ID_TXT_CARD_NO1", number[:4])
        page.fill("#ID_TXT_CARD_NO2", number[4:6])
        page.fill("#ID_TXT_CARD_NO4", number[-4:])
        page.fill("#ID_TXT_AMOUNT", str(t.amount))
        _set(page, "#ID_TXT_CARD_START_DATE", t.date.replace("-", ""))
        _check(page, "#chkAgree")

    def submit(self, page):
        page.click("#ID_BTN_SEARCH")


class InicisDriver(Driver):
    name, url, auto = "inicis", "https://www.inicis.com/payment-view", False

    def fill(self, page, t, number):
        page.select_option("#payTypeSel", label="신용카드")
        page.wait_for_timeout(500)
        _set(page, "#datetimepicker_01", t.date.replace("-", ""))
        page.check("[id='1_card_radio']", force=True)
        for i in range(4):
            page.fill(f"#no_card{i + 1}", number[i * 4:(i + 1) * 4])
        page.fill("#price_goods", str(t.amount))
        _check(page, "#customCheckbox1")

    def after_human(self, page):
        token = page.eval_on_selector_all("textarea[name='g-recaptcha-response']",
                                          "es => es.map(e => e.value).join('')")
        if not token:
            return False
        page.locator("button", has_text="조회하기").last.click()
        return True


class NicepayDriver(Driver):
    name, url, auto = "nicepay", "https://www.nicepay.co.kr/cs/transInfo/cardList.do", False

    def fill(self, page, t, number):
        page.check("#ckCardNo", force=True)
        page.wait_for_timeout(500)
        for i in range(4):
            page.fill(f"#cardNo{i + 1}", number[i * 4:(i + 1) * 4])
        page.fill("#appDt", t.date)
        page.fill("#goodsAmt", str(t.amount))
        _check(page, "#chkAgree1")
        page.focus("#answer")                     # 사람이 보안문자를 입력하고 '확인'을 누른다


class SmartroDriver(Driver):
    """스마트로페이 — 카드번호 + 결제일(시작 · 끝) + 금액, 보안문자 없음(2026-12-12 확인). BC · 국민 · 우리카드는 승인번호로만 된다.
    '카드번호' 조회방식을 누르면 화면을 다시 그린다. 결제일은 오늘보다 2일 이상 지난 날만 받는다."""
    name, url, auto = "smartro", "https://pg.smartro.co.kr/customer/payment-search/", True

    def fill(self, page, t, number):
        page.locator("input[name=search_method_sel][value='3']").click(force=True)
        page.wait_for_load_state("domcontentloaded")
        page.wait_for_selector("#cardNo1", timeout=15000)
        for i in range(4):
            page.fill(f"#cardNo{i + 1}", number[i * 4:(i + 1) * 4])
        _set(page, "#frDt", t.date)
        _set(page, "#toDt", t.date)
        page.fill("#amt", str(t.amount))
        _check(page, "#privacy")

    def submit(self, page):
        page.click("#submit_btn")


class KocesDriver(Driver):
    """한국신용카드결제(KOCES) PG 거래내역 — 거래일자(시작 · 끝) + 카드번호, 금액 칸 없음 · 보안문자 없음(2026-12-12 확인).
    결과는 화면 안 창(iframe)에 뜬다."""
    name, url, auto = "koces", "https://www.koces.com/pg/trst/auth/pgAuthSrch.do", True

    def fill(self, page, t, number):
        d = t.date.replace("-", "")
        _set(page, "#sDateFrom1", d)
        _set(page, "#sDateTo1", d)
        page.fill("#sFlag10", number[:4])
        page.fill("#sFlag11", number[4:8])
        page.fill("#sFlag12", number[8:12])
        page.fill("#sFlag13", number[12:])

    def submit(self, page):
        page.locator("a.pg_pop", has_text="조회하기").first.click()


class PayletterDriver(Driver):
    """페이레터 — 카드번호 16자리 + 결제기간 + 금액, reCAPTCHA(사람이 '로봇이 아닙니다'). KB국민카드는 승인번호로만 된다(2026-12-12 확인)."""
    name, url, auto = "payletter", "https://www.payletter.com/ko/customer/history", False

    def fill(self, page, t, number):
        _radio(page, "input[name=temp3][value='1']")          # 신용카드
        _radio(page, "input[name=temp2][value='1']")          # 카드번호 검색
        d = t.date.replace("-", ".")
        _set(page, "#datepicker", d)
        _set(page, "#datepicker2", d)
        page.fill("#txtPayAmt", str(t.amount))
        for i in range(4):
            page.fill(f"#txtCardNo{i + 1}", number[i * 4:(i + 1) * 4])
        _radio(page, "input[name=temp1][value='Y']")          # 개인정보 수집 동의

    def after_human(self, page):
        token = page.eval_on_selector_all("textarea[name='g-recaptcha-response']",
                                          "es => es.map(e => e.value).join('')")
        if not token:
            return False
        page.locator("button[type=submit]", has_text="조회").last.click()
        return True


class BillgateDriver(Driver):
    """빌게이트(갤럭시아머니트리) — 카드번호 + 결제일 + 금액, 이미지 보안문자(사람이 입력하고 '결제내역 조회'). 2026-12-12 확인."""
    name, url, auto = "billgate", "https://www.billgate.net/billgate/center/paymentlist.do", False

    def fill(self, page, t, number):
        _radio(page, "#agree")
        _radio(page, "#s-creditcard")
        page.wait_for_timeout(500)
        _radio(page, "#searchCardNumber")
        for i in range(3):
            page.fill(f"#card-no{i + 1}", number[i * 4:(i + 1) * 4])
        page.fill("#card-no4", number[12:])
        _set(page, "#credit-date", t.date.replace("-", ""))      # 칸을 누르면 달력이 열려 다른 칸을 가린다
        page.fill("#credit-amount", str(t.amount))
        page.focus("#captcha-creditcard")          # 사람이 보안문자를 입력하고 '결제내역 조회'를 누른다


class KcpDriver(Driver):
    """NHN KCP — 카드번호 + **승인번호** + 결제금액 + 결제일자(달력) + 이미지 보안문자(2026-12-12 화면 있는 브라우저로 확인).
    승인번호가 꼭 필요해 카드사 이용내역(파일로 한꺼번에)이나 한 건 조회에 승인번호를 넣은 건만 한다.
    사람이 보안문자를 입력하면 '동의하고 조회하기'가 켜진다 — 그 버튼도 사람이 누른다."""
    name, url, auto = "kcp", "https://www.kcp.co.kr/viewPaymentParent/viewPayment/", False
    needs_approval = True

    def fill(self, page, t, number):
        page.fill("#cardNumber", number)
        page.fill("#approvalNumber", t.approval)
        page.fill("#paymentPrice", str(t.amount))
        _vuetify_date(page, ".payment-date-picker button.btn-date", t.date)
        page.focus("#captcha")


class WelcomeDriver(Driver):
    """웰컴페이먼츠 — 카드번호 앞 6 · 뒤 4 + 승인번호 + 승인일자 + 금액(검색 결과 요약). 개발 환경에서 화면이 막혀(보안 장비)
    칸을 확인하지 못했다 → 화면만 열고, 넣을 값은 프로그램 화면에 보인다(사람이 넣고 조회). 결과는 프로그램이 읽는다.
    `kafa-lookup probe 웰컴페이먼츠` 로 칸 구조를 받으면 KcpDriver 처럼 채우게 바꾼다."""
    name, url, auto = "welcome", "https://www.welcomepayments.co.kr/helpdesk/card", False
    needs_approval = True
    assist = True

    def fill(self, page, t, number):
        pass


DRIVERS: dict[str, Driver] = {d.name: d for d in (TossDriver(), DanalDriver(), InicisDriver(), NicepayDriver(),
                                                  SmartroDriver(), KocesDriver(), PayletterDriver(), BillgateDriver(),
                                                  KcpDriver(), WelcomeDriver())}


# ── 브라우저 ──

class BrowserSession:
    """아버님 PC 의 Edge 창(Windows) — 없으면 Playwright 의 Chromium. 사람이 보는 창으로 연다."""

    def __enter__(self):
        from kafa.browser_mode import require
        require("대행사 조회 창")                # 자동화 창은 기본 끔(2026-12-17 사용자)
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as e:
            raise RuntimeError("조회 기능이 설치되지 않았습니다(pip install -e . 를 다시 해 주세요).") from e
        self._pw = sync_playwright().start()
        kw = {"headless": False}
        # 보안 격리(샌드박스)를 켜서 연다(Playwright 기본은 --no-sandbox) — 켤 수 없는 환경이면 끈 채로. Windows 는 Edge.
        chans = ["msedge", None] if sys.platform.startswith("win") else [None]
        self.browser, err = None, None
        for sb in (True, False):
            for ch in chans:
                try:
                    opt = dict(kw, chromium_sandbox=sb)
                    self.browser = self._pw.chromium.launch(channel=ch, **opt) if ch else self._pw.chromium.launch(**opt)
                    break
                except Exception as e:  # noqa: BLE001
                    err = e
            if self.browser is not None:
                break
        if self.browser is None:
            raise err
        self.context = self.browser.new_context(locale="ko-KR", viewport={"width": 1280, "height": 900})
        return self

    def new_page(self):
        return self.context.new_page()

    def __exit__(self, *exc):
        try:
            self.browser.close()
        finally:
            self._pw.stop()


def _all_text(page) -> str:
    texts = []
    for p in page.context.pages:              # 결과를 새 창(팝업)으로 띄우는 곳도 있다
        try:
            texts.append(p.inner_text("body"))
        except Exception:  # noqa: BLE001
            continue
        for f in list(getattr(p, "frames", []))[1:]:   # 화면 안 창(iframe)에 결과를 띄우는 곳도 있다(KOCES)
            try:
                texts.append(f.inner_text("body"))
            except Exception:  # noqa: BLE001
                continue
    return "\n".join(texts)


def run_one(driver: Driver, page, t: Target, number: str, *, config_dir=None,
            on_human=None, should_stop=lambda: False) -> Outcome:
    """한 건·한 카드 조회. 화면을 열어 칸을 채우고, 자동이면 누르고, 아니면 사람을 기다린다."""
    cfg = _cfg(config_dir)
    page.goto(driver.url, wait_until="domcontentloaded", timeout=30000)
    page.wait_for_timeout(1500)
    driver.fill(page, t, number)
    before = _all_text(page)
    if driver.auto:
        driver.submit(page)
        limit = float(cfg.get("wait_auto_seconds", 40))
    else:
        if on_human:
            on_human()
        limit = float(cfg.get("wait_human_seconds", 300))
    pressed = driver.auto
    end = time.time() + limit
    last = before
    while time.time() < end and not should_stop():
        page.wait_for_timeout(1000)
        if not pressed:
            try:
                pressed = driver.after_human(page)
            except Exception:  # noqa: BLE001
                pass
        now = _all_text(page)
        if now != before and now == last:     # 바뀐 뒤 한 번 더 같으면 다 그려진 것으로 본다
            out = parse_result(now, t.amount, before=before, config_dir=config_dir)
            if out.status != CHECK or time.time() > end - limit / 2:
                return out
        last = now
    if should_stop():
        return Outcome(FAILED, note="멈춤")
    return Outcome(CHECK, note="시간 안에 결과가 나오지 않았습니다 — 창을 보고 확인",
                   excerpt=masked_skeleton(_all_text(page))[:600])


# ── 기록 ──

def store_path(base: Path) -> Path:
    return Path(base) / "_내부" / "pg_lookup.json"


def load_results(base: Path) -> dict:
    p = store_path(base)
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except ValueError:
        return {}


def save_result(base: Path, t: Target, out: Outcome, card_masked: str) -> dict:
    data = load_results(base)
    rec = {"status": out.status, "site": t.site, "date": t.date, "amount": t.amount, "client": t.client,
           "merchant": out.merchant, "product": out.product, "bizno": out.bizno,
           "note": out.note, "card": card_masked, "excerpt": out.excerpt,
           "at": datetime.now().strftime("%Y-%m-%d %H:%M")}
    data[t.key] = rec
    p = store_path(base)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return rec


def memo_line(rec: dict) -> str:
    parts = [p for p in (rec.get("merchant"), rec.get("product")) if p]
    return f"[대행사 조회 {rec.get('site', '')}] " + " · ".join(parts) if parts else ""


def save_debug(base: Path, t: Target, text: str) -> Path:
    d = Path(base) / "_내부" / "pg_debug"
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{t.driver}-{datetime.now().strftime('%Y%m%d-%H%M%S')}.txt"
    p.write_text(masked_skeleton(text), encoding="utf-8")
    return p


# ── 차례대로 돌리기 ──

class _Closed(Exception):
    """조회 창(브라우저)이 닫혔다 — 남은 건은 그대로 두고 멈춘다."""


def _closed(e: Exception) -> bool:
    name = type(e).__name__
    text = str(e).lower()
    return name == "TargetClosedError" or "target page, context or browser has been closed" in text or "browser has been closed" in text


@dataclass
class LookupJob:
    """대상들을 금액 큰 순으로 조회한다. 카드가 여러 장이면 차례로 넣어 본다."""
    base: Path
    targets: list
    drivers: dict = field(default_factory=lambda: dict(DRIVERS))
    session_factory: object = BrowserSession
    on_found: object = None            # (target, rec) → 전표 검토 메모 적기 등
    config_dir: str | None = None
    cards: list | None = None          # 주면 모든 건에 이 카드들만(한 번 쓰고 버리는 번호 — 저장하지 않는다)
    save: bool = True                  # False 면 결과를 _내부/pg_lookup.json 에 남기지 않는다(한 건 조회)
    on_done: object = None             # (job) → 끝난 뒤(결과 엑셀 쓰기 등)
    state: dict = field(default_factory=dict)
    message: str = ""
    running: bool = False
    stop: bool = False

    def __post_init__(self):
        self._lock = threading.Lock()
        for t in self.targets:
            self.state[t.key] = {"status": WAITING}

    def _set(self, key, **kw):
        with self._lock:
            self.state.setdefault(key, {}).update(kw)

    def snapshot(self) -> dict:
        with self._lock:
            return {k: dict(v) for k, v in self.state.items()}

    def run(self) -> None:
        from kafa.lookup.cards import candidates, mask
        self.running = True
        try:
            with self.session_factory() as sess:
                for t in self.targets:
                    if self.stop:
                        self.message = "멈췄습니다"
                        break
                    driver = self.drivers.get(t.driver)
                    pool = self.cards if self.cards is not None else candidates(t.client)
                    cards = [c for c in pool if driver and driver.can_use(c["number"])]
                    cards = order_cards(cards, t)      # 이용내역의 카드 뒤 4자리 · 결제 쪽(신용 · 체크)이 맞는 카드부터
                    code_hits = [c for c in cards if card_code_hit(c, t)]
                    if driver is not None and driver.assist and cards and (
                            len(code_hits) == 1 or (t.card_hint and cards[0]["number"].endswith(t.card_hint))):
                        cards = cards[:1]              # 사람이 넣는 곳은 맞는 카드 한 장만(Code 가 맞는 카드가 딱 한 장일 때 — 재발급 등으로
                        #                                같은 Code 카드가 여럿이면 차례로) — 모르면 카드마다 창을 새로 열어 차례로
                    if not cards:
                        self._set(t.key, status=NEED_CARD, note="이 수임처의 카드번호가 없습니다('수임처'에서 넣기)")
                        continue
                    final, tab_closed = None, False
                    for i, c in enumerate(cards, 1):
                        self._set(t.key, status=RUNNING, card=mask(c["number"]))
                        try:
                            page = sess.new_page()
                        except Exception as e:  # noqa: BLE001 — 조회 창(브라우저)이 닫혔다 — 남은 건은 그대로 두고 멈춘다
                            raise _Closed() from e
                        try:
                            note = assist_note(t, c["number"], (i, len(cards))) if driver.assist else ""
                            out = run_one(driver, page, t, c["number"], config_dir=self.config_dir,
                                          on_human=lambda k=t.key, n=note: self._set(k, status=HUMAN, note=n),
                                          should_stop=lambda: self.stop)
                        except Exception as e:  # noqa: BLE001 — 화면이 바뀌었거나 막혔다(오류 이름은 화면에 내지 않는다)
                            if _closed(e):
                                # 이 건의 창(탭)만 닫았을 수 있다 — 이 건은 대기로 두고 다음 건으로. 브라우저째 닫혔으면
                                # 다음 건의 새 창 열기(new_page)가 실패해 거기서 멈춘다(_Closed)
                                tab_closed = True
                                break
                            out = Outcome(FAILED, note="조회 화면에서 문제가 생겼습니다 — 창을 보고 확인해 주세요")
                        try:
                            shown = _all_text(page)
                        except Exception:  # noqa: BLE001
                            shown = ""
                        self._set(t.key, skeleton=masked_skeleton(shown)[:4000])
                        if out.status in (CHECK, FAILED):
                            try:
                                save_debug(self.base, t, shown)
                            except Exception:  # noqa: BLE001
                                pass
                        if out.status == NONE:
                            final = final or out
                            page.close()
                            continue                  # 다른 카드로
                        final = out
                        rec = self._record(t, out, mask(c["number"]))
                        if out.status == FOUND and self.on_found:
                            self.on_found(t, rec)
                        if out.status == FOUND:
                            page.close()              # 찾은 건은 창을 닫는다(확인 필요는 남겨 둔다)
                        break
                    if tab_closed:
                        self._set(t.key, status=WAITING, note="조회 창이 닫혀 건너뜀 — 다시 조회하면 다시 찾습니다")
                        continue
                    if final is not None and final.status == NONE:
                        self._record(t, final, "")
                    self._set(t.key, **({"status": final.status, "note": final.note,
                                         "merchant": final.merchant, "product": final.product,
                                         "bizno": final.bizno}
                                        if final else {"status": FAILED}))
                else:
                    self.message = "다 했습니다" + self._tally()
        except _Closed:
            self._unstick()
            self.message = "조회 창이 닫혀 멈췄습니다 — '조회 시작'을 다시 누르면 찾지 못한 건을 다시 조회합니다" + self._tally()
        except Exception as e:  # noqa: BLE001
            done = self._unstick()
            self.message = (str(e) if isinstance(e, RuntimeError)
                            else "도중에 멈췄습니다 — 조회 창이 닫혔거나 문제가 생겼습니다. '조회 시작'을 다시 누르면 찾지 못한 건을 다시 조회합니다" if done
                            else "조회를 시작하지 못했습니다 — 이 PC 에 Microsoft Edge 가 있는지 확인해 주세요") + self._tally()
        finally:
            # 결과 엑셀(on_done)을 다 쓴 뒤에 '조회 중'을 끈다 — 화면 · 시험이 끝난 것을 보고 바로 엑셀을 읽어도
            # 반쯤 쓴 파일을 읽지 않게(CI 에서 가끔 BadZipFile 로 실패하던 원인).
            if self.on_done:
                try:
                    self.on_done(self)
                except Exception:  # noqa: BLE001 — 결과 엑셀을 못 써도 조회 결과는 남아 있다
                    pass
            self.running = False

    def _unstick(self) -> int:
        """멈출 때 '조회 중 · 보안문자 기다림'에 걸린 건을 '대기'로 되돌린다('찾음'이 아닌 건은 다시 누르면 다시 조회). 끝낸 건 수를 돌려준다."""
        with self._lock:
            done = 0
            for v in self.state.values():
                if v.get("status") in (RUNNING, HUMAN):
                    v.update(status=WAITING, note="멈춤 — 다시 조회하면 다시 찾습니다")
                elif v.get("status") != WAITING:
                    done += 1
            return done

    def _tally(self) -> str:
        """끝 알림에 붙일 건수 — ' — 찾음 2 · 없음 1 · 확인 필요 1'."""
        with self._lock:
            got: dict = {}
            for v in self.state.values():
                got[v.get("status")] = got.get(v.get("status"), 0) + 1
        parts = [f"{name} {got[k]}" for k, name in ((FOUND, "찾음"), (NONE, "없음"), (CHECK, "확인 필요"), (FAILED, "실패"),
                                                   (NEED_CARD, "카드번호 필요")) if got.get(k)]
        return (" — " + " · ".join(parts)) if parts else ""

    def _record(self, t, out, card_masked: str) -> dict:
        if self.save:
            return save_result(self.base, t, out, card_masked)
        return {"status": out.status, "site": t.site, "date": t.date, "amount": t.amount,
                "merchant": out.merchant, "product": out.product, "bizno": out.bizno,
                "note": out.note, "card": card_masked}

    def start(self) -> threading.Thread:
        th = threading.Thread(target=self.run, daemon=True)
        th.start()
        return th


def target_dicts(targets, results: dict, job: LookupJob | None, card_counts: dict) -> list[dict]:
    live = job.snapshot() if job else {}
    out = []
    for t in targets:
        d = asdict(t)
        saved = results.get(t.key) or {}
        if saved and (saved.get("date") != t.date or saved.get("amount") != t.amount):
            saved = {}                               # 같은 칸에 다른 달 자료가 들어온 경우
        d.update({k: saved.get(k, "") for k in ("status", "merchant", "product", "bizno", "note", "card", "at")})
        if live.get(t.key):
            d.update({k: v for k, v in live[t.key].items() if v})
        d["status"] = d.get("status") or WAITING
        d["cards"] = card_counts.get(t.client, 0)
        out.append(d)
    return out
