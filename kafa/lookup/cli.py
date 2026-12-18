"""kafa-lookup — 대행사 건의 원본 결제내역 되찾기.

    kafa-lookup plan  <kafa.db> <낼 폴더> [--groups 결제대행,오픈마켓·배달]
    kafa-lookup merge  <lookup_targets.csv> <이용내역 폴더|파일…> [-o 결과.csv]
    kafa-lookup stage2 <resolved.csv> [-o 조회목록.csv] [--min-amount N] [--top N]
    kafa-lookup ask    <targets.csv|resolved.csv> <낼 폴더>
    kafa-lookup try    <대행사> <결제일> <금액> [--show]      대행사 조회 한 건 시험(카드번호는 가려서 입력)
    kafa-lookup probe  <대행사> [--base 폴더]               조회 화면의 칸 구조만 저장(조회기를 만들 때)

`plan` 은 무엇을 받아와야 하는지 의뢰서를 만들고, `merge` 는 받아온 이용내역을
로컬에서 붙인다. 사이의 '카드사에서 받아오기'는 사람이 로그인하고 조수가 화면을
도는 단계다(docs/cowork_lookup.md).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from kafa.lookup.merge import merge_statements
from kafa.lookup.request import build_plan
from kafa.lookup.ask import build_requests
from kafa.lookup.stage2 import build_tasks, summarize

_SUFFIXES = {".csv", ".xlsx", ".xls", ".xlsm"}


def _expand(paths: list[str]) -> list[Path]:
    out: list[Path] = []
    for raw in paths:
        p = Path(raw)
        if p.is_dir():
            out.extend(sorted(f for f in p.rglob("*") if f.suffix.lower() in _SUFFIXES))
        elif p.exists():
            out.append(p)
    return out


def main(argv: list[str] | None = None) -> int:
    """자동화 창이 꺼져 있으면(기본 — kafa/browser_mode.py) 까닭 한 줄로 끝낸다."""
    from kafa.browser_mode import AutomationOff
    try:
        return _main(argv)
    except AutomationOff as e:
        print(f"✗ {e}")
        return 2


def _main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="kafa-lookup", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    plan = sub.add_parser("plan", help="조회 의뢰서 만들기")
    plan.add_argument("db")
    plan.add_argument("out_dir")
    plan.add_argument("--groups", help="갈래 제한(쉼표로 구분). 기본은 전부")
    plan.add_argument("--config-dir")

    merge = sub.add_parser("merge", help="받아온 이용내역 붙이기")
    merge.add_argument("targets")
    merge.add_argument("statements", nargs="+", help="이용내역 파일 또는 폴더")
    merge.add_argument("-o", "--out", default="lookup_resolved.csv")
    merge.add_argument("--config-dir")

    two = sub.add_parser("stage2", help="1단계로 안 풀린 건을 어디서 찾을지 목록화")
    two.add_argument("resolved")
    two.add_argument("-o", "--out", default="lookup_stage2.csv")
    two.add_argument("--min-amount", type=int, help="이 금액 미만은 뺀다")
    two.add_argument("--top", type=int, help="금액 상위 몇 건만")
    two.add_argument("--config-dir")

    ask = sub.add_parser("ask", help="수임처에게 보낼 자료요청서(앱 주문내역 건)")
    ask.add_argument("source", help="lookup_targets.csv 또는 resolved.csv")
    ask.add_argument("out_dir")
    ask.add_argument("--config-dir")

    one = sub.add_parser("try", help="대행사 조회 한 건 시험 — 본인 카드의 실제 결제로(Edge 창이 뜬다)")
    one.add_argument("site", help="대행사 이름(토스페이먼츠 · 다날 · KG이니시스 · 나이스페이 · 스마트로 · 페이레터 …)")
    one.add_argument("date", help="결제일 2026-12-01 또는 20261201")
    one.add_argument("amount", type=int, help="결제 금액(원)")
    one.add_argument("--client", help="카드번호를 입력하지 않고 이 수임처에 넣어 둔 카드로")
    one.add_argument("--show", action="store_true", help="찾은 가게 · 상품 이름도 보여 준다(남에게 보낼 땐 빼고)")
    one.add_argument("--base", help="kafa 폴더(가린 화면 구조를 _내부/pg_debug 에 남긴다)")
    one.add_argument("--config-dir")

    probe = sub.add_parser("probe", help="대행사 조회 화면의 칸 구조만 저장(조회기 만들 때 — 값은 넣지 않는다)")
    probe.add_argument("site", help="대행사 이름(KCP · 모빌리언스 · 키움페이 · KISPG · 이지페이 · 헥토파이낸셜 …)")
    probe.add_argument("--base", help="kafa 폴더(_내부/pg_debug 에 남긴다). 없으면 지금 폴더")
    probe.add_argument("--config-dir")

    args = ap.parse_args(argv)

    if args.cmd == "probe":
        from kafa.lookup.pg_try import main_probe
        return main_probe(args)

    if args.cmd == "try":
        from kafa.lookup.pg_try import main_try
        return main_try(args)

    if args.cmd == "plan":
        groups = ({g.strip() for g in args.groups.split(",") if g.strip()}
                  if args.groups else None)
        plans = build_plan(args.db, args.out_dir, groups=groups,
                           config_dir=args.config_dir)
        total = sum(p.건수 for p in plans)
        print(f"조회 의뢰서: 수임처 {len(plans)}곳 / 대행사 {total}건")
        print(f"  {args.out_dir}/lookup_plan.csv    ← 조수에게 주는 것(실명 없음)")
        print(f"  {args.out_dir}/lookup_index.csv   ← 번호↔수임처 대응표(사람 전용)")
        print(f"  {args.out_dir}/lookup_targets.csv ← 로컬 대조용")
        for p in plans[:10]:
            print(f"   {p.번호:>3}  {p.기간_시작}~{p.기간_끝}  {p.건수:>4}건  {p.갈래표기}")
        if len(plans) > 10:
            print(f"   … 외 {len(plans) - 10}곳")
        return 0

    if args.cmd == "ask":
        clients = build_requests(args.source, args.out_dir, config_dir=args.config_dir)
        건수 = sum(c.건수 for c in clients)
        금액 = sum(int(c.금액합) for c in clients)
        print(f"자료요청서: 수임처 {len(clients)}곳 / {건수}건 / {금액:,}원")
        for c in clients:
            print(f"   {c.건수:>4}건 {int(c.금액합):>11,}원  {c.파일.name if c.파일 else ''}")
        print(f"  → {args.out_dir}/발송목록.csv (누구에게 무엇을 보낼지)")
        return 0

    if args.cmd == "stage2":
        tasks = build_tasks(args.resolved, args.out, min_amount=args.min_amount,
                            top_n=args.top, config_dir=args.config_dir)
        total = sum(abs(t.금액) for t in tasks)
        print(f"2단계 조회 목록: {len(tasks)}건 / {total:,}원")
        print(summarize(tasks))
        print(f"  → {args.out}  (찾은가맹점·품명 칸을 채워 넣으면 된다)")
        return 0

    files = _expand(args.statements)
    if not files:
        print("이용내역 파일이 없습니다.", file=sys.stderr)
        return 2
    _, report = merge_statements(args.targets, files, args.out,
                                 config_dir=args.config_dir)
    print(f"이용내역 {len(files)}개 파일")
    print(report.요약())
    if report.갈래별_찾음:
        print("  갈래별 찾음:", " ".join(f"{k}:{v}" for k, v in
                                    sorted(report.갈래별_찾음.items())))
    print(f"  → {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
