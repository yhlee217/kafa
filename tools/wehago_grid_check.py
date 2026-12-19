"""위하고 표 읽기 파일(kafa_위하고표_….json) 점검 — 이 PC 에서만 돌리고, **건수 · 분포만** 찍는다(거래처 · 사업자번호 · 카드 · 금액 값은 안 찍음).

    python tools/wehago_grid_check.py "%USERPROFILE%\\Downloads\\kafa_위하고표_….json"

표준 라이브러리만 쓴다(kafa 를 깔지 않은 PC 에서도). 찍는 것: 줄 수 · 달별 줄 수 · 칸마다 채워진 수 · 유형 코드 분포 · 차변계정 이름 분포
(계정과목 이름 — 개인정보 아님) · 전표상태 번호 분포 · 금액 맞춤(공급가액 + 세액 = 합계, 카과 세액 ≈ 합계/11) · 사업자번호 모양 · 체크섬 ·
같은 건(날짜 · 거래처 · 합계) 묶음 수 · 줄 번호(seq) 겹침. 위하고 반영 S1 — 설계 docs/proposals/위하고_반영_2단계_설계.md.
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter

TYPES = {"3": "일반", "57": "카과", "58": "카면", "59": "카영", "63": "화물"}   # config/rules.yaml vat_type_codes 와 같게(이 파일은 따로 돈다)


def _num(v):
    try:
        return float(str(v).replace(",", ""))
    except (TypeError, ValueError):
        return None


def _bizno_ok(d: str) -> bool:
    if len(d) != 10 or not d.isdigit():
        return False
    w = [1, 3, 7, 1, 3, 7, 1, 3, 5]
    s = sum(int(d[i]) * w[i] for i in range(9)) + (int(d[8]) * 5) // 10
    return (10 - s % 10) % 10 == int(d[9])


def _empty(v) -> bool:
    return v is None or str(v).strip() == ""


def check(d: dict) -> list[str]:
    out = []
    rows = d.get("rows") or []
    say = out.append
    say(f"파일: kind={d.get('kind')} · 판={d.get('version')} · 출처={d.get('origin')} · 읽은 때={str(d.get('read_at') or '')[:16]}")
    say(f"줄 {len(rows)} (파일 count {d.get('count')} · 자료 줄 {d.get('data_count')} · 저장 안 된 줄 {d.get('unsaved')})"
        f" · 열린 회사 사업자번호 {'있음' if d.get('company_bizno') else '없음'}"
        + (f"(체크섬 {'맞음' if _bizno_ok(re.sub(r'[^0-9]', '', str(d.get('company_bizno')))) else '틀림'})" if d.get("company_bizno") else ""))
    fields = sorted({k for r in rows for k in r})
    say("칸(채워진 줄 / 전체): " + " · ".join(f"{k} {sum(1 for r in rows if not _empty(r.get(k)))}" for k in fields))

    months = Counter()
    for r in rows:
        s = re.sub(r"[^0-9]", "", str(r.get("date") or ""))
        months[f"{s[:4]}-{s[4:6]}" if len(s) == 8 else "(날짜 모양 다름)"] += 1
    say("달별 줄: " + " · ".join(f"{m} {n}" for m, n in sorted(months.items())))

    types = Counter(TYPES.get(str(r.get("type") or "").strip(), f"코드{r.get('type')}") for r in rows)
    say("유형: " + " · ".join(f"{t} {n}" for t, n in types.most_common()))
    st = Counter(str(r.get("status") if r.get("status") is not None else "(빈)") for r in rows)
    say("전표상태 번호: " + " · ".join(f"{s} {n}" for s, n in sorted(st.items())))
    # 번호의 뜻을 가리려고 — 상태 번호마다 차변 코드 빈칸(미추천) 줄 수 · 유형(config grid.status_labels 를 채울 근거)
    for sv in sorted(st):
        sub = [r for r in rows if str(r.get("status") if r.get("status") is not None else "(빈)") == sv]
        empty = sum(_empty(r.get("debit_code")) for r in sub)
        ty = Counter(TYPES.get(str(r.get("type") or "").strip(), f"코드{r.get('type')}") for r in sub)
        say(f"  상태 {sv}: {len(sub)}줄 — 차변 코드 빈칸 {empty} · 차변 이름 '미추천' {sum(str(r.get('debit_name') or '').strip() == '미추천' for r in sub)}"
            f" · 유형 " + " · ".join(f"{t} {n}" for t, n in ty.most_common()))

    acct = Counter((str(r.get("debit_name") or "").strip() or "(빈 — 미추천?)") for r in rows)
    say(f"차변계정(이름) {len(acct)}가지: " + " · ".join(f"{a} {n}" for a, n in acct.most_common(25)) + (" …" if len(acct) > 25 else ""))
    name_no_code = sum(1 for r in rows if not _empty(r.get("debit_name")) and _empty(r.get("debit_code")))
    code_no_name = sum(1 for r in rows if _empty(r.get("debit_name")) and not _empty(r.get("debit_code")))
    # 계정 이름 → 위하고 5자리 계정 코드(계정 코드 · 이름은 개인정보 아님 — kafa 3자리 코드와의 관계를 보려고)
    pairs = {}
    for r in rows:
        nm, cd = str(r.get("debit_name") or "").strip(), re.sub(r"[^0-9]", "", str(r.get("debit_code") or ""))
        if nm and cd:
            pairs.setdefault(nm, set()).add(cd)
    if pairs:
        say("차변 이름 → 위하고 코드: " + " · ".join(f"{nm} {'/'.join(sorted(cds))}" for nm, cds in sorted(pairs.items())))
    shapes = Counter(len(re.sub(r"[^0-9]", "", str(r.get("debit_code") or ""))) for r in rows if not _empty(r.get("debit_code")))
    say(f"차변 이름은 있는데 코드 빈칸 {name_no_code} · 코드는 있는데 이름 빈칸 {code_no_name} · 코드 자릿수 " + " · ".join(f"{k}자리 {n}" for k, n in sorted(shapes.items())))

    neg = zero = sum_ok = sum_bad = vat_ok = vat_bad = gen_vat0 = gen_vat = 0
    for r in rows:
        tot, sup, vat, svc = _num(r.get("total")), _num(r.get("supply")), _num(r.get("vat")), _num(r.get("service")) or 0
        if tot is None:
            continue
        neg += tot < 0
        zero += tot == 0
        if sup is not None and vat is not None:
            if abs(sup + vat + svc - tot) < 1:
                sum_ok += 1
            else:
                sum_bad += 1
        t = str(r.get("type") or "").strip()
        if t == "57" and vat is not None:
            if abs(vat - round((tot - svc) / 11)) <= 1:
                vat_ok += 1
            else:
                vat_bad += 1
        if t == "3" and vat is not None:
            gen_vat0 += vat == 0
            gen_vat += vat != 0
    say(f"합계 음수(취소) {neg} · 0원 {zero} · 공급가액+세액(+비과세)=합계 맞음 {sum_ok} / 안 맞음 {sum_bad}")
    say(f"카과 세액≈(합계-비과세)/11 맞음 {vat_ok} / 안 맞음 {vat_bad} · 일반 세액 0 {gen_vat0} / 0 아님 {gen_vat}")

    biz = [re.sub(r"[^0-9]", "", str(r.get("bizno") or "")) for r in rows]
    say(f"사업자번호: 10자리 {sum(len(b) == 10 for b in biz)} · 빈칸 {sum(not b for b in biz)} · 체크섬 맞음 {sum(_bizno_ok(b) for b in biz)}"
        f" · 다른 번호 {len({b for b in biz if b})}개")
    cards = [str(r.get("card_code") or "").strip() for r in rows]
    say(f"카드 Code: 빈칸 {sum(not c for c in cards)} · 서로 다른 것 {len({c for c in cards if c})}개 · 자릿수 "
        + " · ".join(f"{k}자리 {n}" for k, n in sorted(Counter(len(c) for c in cards if c).items())))
    say(f"거래처 Code 빈칸 {sum(_empty(r.get('vendor_code')) for r in rows)} · 품명 있음 {sum(not _empty(r.get('item')) for r in rows)}")

    seqs = [str(r.get("seq") or "") for r in rows]
    say(f"줄 번호(seq): 빈칸 {sum(not s for s in seqs)} · 겹친 줄 {sum(n for n in Counter(s for s in seqs if s).values() if n > 1)}")
    core = lambda v: re.sub(r"\(주\)|\(유\)|㈜|주식회사|유한회사|[\s·()（）\[\]]+", "", str(v or "")).lower()   # noqa: E731
    groups = Counter((re.sub(r"[^0-9]", "", str(r.get("date") or "")), core(r.get("vendor")), _num(r.get("total"))) for r in rows)
    multi = {k: n for k, n in groups.items() if n > 1}
    split_biz = 0
    for k in multi:
        same = [r for r in rows if (re.sub(r"[^0-9]", "", str(r.get("date") or "")), core(r.get("vendor")), _num(r.get("total"))) == k]
        bz = [re.sub(r"[^0-9]", "", str(r.get("bizno") or "")) for r in same]
        split_biz += len(set(bz)) == len(bz) and all(bz)
    say(f"같은 건(날짜 · 거래처 · 합계)이 여럿인 묶음 {len(multi)}개({sum(multi.values())}줄) — 사업자번호로 갈리는 묶음 {split_biz}개"
        + (f" · 묶음 크기 " + " · ".join(f"{k}줄 {n}" for k, n in sorted(Counter(multi.values()).items())) if multi else ""))
    return out


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        print(__doc__)
        return 2
    try:
        with open(argv[0], encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError) as e:
        print(f"✗ 파일을 읽지 못했습니다: {type(e).__name__}")
        return 2
    if not isinstance(d, dict) or d.get("kind") != "kafa-wehago-grid":
        print("✗ 위하고 표 읽기 파일(kafa_위하고표_….json)이 아닙니다")
        return 2
    print("\n".join(check(d)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
