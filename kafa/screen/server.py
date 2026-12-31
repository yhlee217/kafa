"""kafa 프로그램 화면 — 아버님 PC 에서 여는 로컬 프로그램(파이썬 표준 http.server 만 쓴다).

화면 안에서 자료 넣기 · 처리하기 · AI 질문·답 · 전표 검토 · 업로드본 만들기 · 조사표 가져오기를 모두 한다
(배치 파일 없음). 창을 띄우고 닫히면 끄는 일은 kafa/app.py 가 맡는다.

저장소는 지금의 전표 검토 엑셀(3_전표검토/전표검토.xlsx) 그대로다. 화면에서 고친 칸은 그 파일의 같은 칸에 쓰므로
엑셀로 열어 고쳐도, 화면으로 고쳐도 '업로드본 만들기'는 똑같이 동작한다(kafa/desk.py).

보안: 127.0.0.1 에만 열고, 다른 사이트가 이 화면에 요청을 보내지 못하게 Host 와 전용 머리글을
확인한다. 화면에는 거래처 이름이 나오지만 이 PC 밖으로 나가지 않는다(AI에게 올리지 않는다).

    kafa-app [--base 폴더]                      (바탕화면 아이콘이 부르는 것 — 콘솔 창 없음)
    kafa-desk screen [--base 폴더] [--port 0] [--no-browser]   (개발용)
"""
from __future__ import annotations

import json
import re
import sys
import threading
import time
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

GUARD_HEADER = "X-Kafa"          # 화면이 보내는 머리글 — 다른 사이트의 요청은 이것을 못 붙인다
MAX_BODY = 60 * 1024 * 1024        # 위하고 파일·조사표를 화면에서 넣는다(base64)
APP_NAME = "kafa"


class ScreenError(Exception):
    """화면에 그대로 보여 줄 말."""


@dataclass
class Ctx:
    base: Path
    config_dir: str | None = None
    lock: threading.Lock = None
    opener: object = None              # 폴더 열기(테스트에서 바꿔 끼운다)
    last_ping: float = 0.0             # 화면이 마지막으로 살아 있다고 알린 때(창을 닫으면 끊긴다)
    started: float = 0.0
    pg_job: object = None              # 대행사 조회(kafa/lookup/pg_auto.py LookupJob)
    pg_session: object = None          # 테스트에서 브라우저 대신 끼운다
    pg_drivers: object = None
    pg_file: dict = None               # 대행사 조회 '파일로 한꺼번에' — 넣은 파일과 고른 건
    pg_one_key: str = ""               # 대행사 조회 '한 건' — 지금 보이는 건
    pg_one_n: int = 0
    pg_kind: str = ""                  # 지금 작업을 시작한 칸(sheet · file · one)
    claude_client: object = None       # 테스트에서 AI API 대신 끼운다(실제는 등록한 키로 만든다)
    claude_last: dict = None           # 마지막 자동 묻기 결과(물은 수 · 답 · 토큰) — 화면에 보인다
    updater: object = None             # 자동 업데이트(kafa.update — 시험에서는 바꿔 끼운다)
    update_info: object = None         # 이 프로그램이 받은 업데이트(UpdateInfo, 켜질 때 · 메뉴) — 'updated' 면 다시 시작해야 한다
    update_latest: object = None       # 켜져 있는 동안 마지막으로 확인한 결과(kafa.app.watch_updates — 받지는 않음)
    restart: object = None             # 업데이트 뒤 다시 시작(kafa-app 이 넣는다 — 없으면 창을 닫았다 다시 연다)
    code_version: dict = None          # 이 프로그램이 켜질 때의 코드 버전 — 디스크의 코드가 바뀌면(git pull) 다시 시작하라고 알린다
    collect_job: object = None         # 위하고 자동 받기 · 화면 기록(kafa/collect.py CollectJob · RecordJob)
    collect_session: object = None     # 테스트에서 위하고 창 대신 끼운다
    wehago: object = None              # kafa 가 연 위하고 창(kafa/collect.py WehagoWindow) — 'Wehago' 단추 · 자동 받기 · 기록이 함께
    plain_wehago: object = None        # 시험에서 일반 브라우저 위하고 창 찾기 · 닫기 대신((찾기, 닫기) 한 쌍)
    assistant: object = None           # 업무 비서 대화(kafa/assistant.py Conversation — 메모리에만)
    assistant_runner: object = None    # 시험에서 Claude Code CLI 대신 끼운다(system, prompt, names, ask_id → CLI json)
    ocr_reader: object = None          # 시험에서 글자 읽기(kafa.ocr.read) 대신 끼운다(path, config_dir= → Result)
    downloads: object = None           # 위하고 표 읽기 파일을 찾을 내려받기 폴더(시험에서 바꿔 끼운다 — 없으면 설정 · ~/Downloads)
    grid_events: list = None           # 내려받기 폴더에서 저절로 넣은 위하고 표 읽기 소식(화면 알림 — kafa/screen/grid_inbox.py)
    grid_seen: dict = None             # 넣지 못해 둔 파일(이름 → 바뀐 때) — 같은 알림을 되풀이하지 않게
    grid_todo: list = None             # 표 읽기로 넣은 자료 — 잠금을 놓은 뒤 처리하기(grid_inbox._kick)
    grid_pending: dict = None          # 어느 수임처인지 몰라 기다리는 표 읽기(화면에서 골라 넣기 — kafa/screen/grid_inbox.py)
    grid_intent: dict = None           # kafa 에서 누른 '위하고 표 읽기'(수임처 → 쓸 곳 · 달 · 때) — 즐겨찾기 단추 파일을 어디에 넣을지
    port: int = 0                      # 이 프로그램이 연 포트(단추 만들기 쪽 주소)
    tray: bool = False                 # 알림 영역 아이콘이 떠 있다(창을 닫아도 남는다 — kafa/tray.py)

    def __post_init__(self):
        self.lock = self.lock or threading.Lock()
        self.started = self.started or time.time()
        self.grid_events = [] if self.grid_events is None else self.grid_events
        self.grid_seen = {} if self.grid_seen is None else self.grid_seen
        self.grid_intent = {} if self.grid_intent is None else self.grid_intent
        self.grid_pending = {} if self.grid_pending is None else self.grid_pending
        self.grid_todo = [] if self.grid_todo is None else self.grid_todo


# ── 전표 검토 읽기·쓰기 ──

def _paths(ctx: Ctx):
    from kafa.desk import Paths
    return Paths(ctx.base).ensure()


def _source_of(basis: str, suggested: str, conf: str = "") -> str:
    """추천 칸의 출처 — 이력 · AI(추정, 확신 있음) / 확정(담당자가 위하고에서 전표확정) · 위하고(자동 분류) ·
    규칙(이미 정해진 계정, 확신 없음) / 없음."""
    from kafa.desk import CONFIRMED_BASIS, RULE_BASIS, WEHAGO_BASIS
    from kafa.recommend.host_picks import is_ai_basis
    if not suggested:
        return "없음"
    if is_ai_basis(basis):
        return "클로드"
    if basis.startswith(CONFIRMED_BASIS):
        return "확정"
    if basis.startswith(WEHAGO_BASIS):
        return "위하고"
    if basis.startswith(RULE_BASIS):
        return "규칙"
    if not conf:
        return "위하고"      # 이 표시 전에 만든 전표 검토 — 추정(확신 있음)이 아니면 위하고가 채운 계정이다
    return "이력"


def _reference_rows(paths) -> list[dict]:
    """처리하기가 참고로만 읽은 위하고 '전표확정' 건 — 아직 받은자료에 있는 파일의 것만(지운 파일 · 수임처의 것은 뺀다)."""
    import json

    from kafa.desk import REFERENCE_FILE
    p = paths.internal / REFERENCE_FILE
    try:
        rows = json.loads(p.read_text(encoding="utf-8")).get("rows") or []
    except (OSError, ValueError):
        return []
    return [r for r in rows if (paths.inbox / str(r.get("file") or "")).is_file()]


def _vendor(text: str) -> str:
    """전표 검토의 거래처 — 예전에 만든 전표 검토에 'null' 같은 글자로 남아 있어도 '(이름 없음)'으로."""
    from kafa.io_wehago.reader import blank_word
    return "(이름 없음)" if blank_word(text) or not str(text).strip() else text


def sheet_state(ctx: Ctx) -> dict:
    """화면에 그릴 것 — 전표 검토의 행, 계정 목록, 수임처별 남은 건수."""
    from kafa.clients import resolve_account_text
    from kafa.config_loader import client_profile, using_client
    from kafa.desk import TYPE_CHOICES, _cells, _txt, _type_labels, account_list, find_sheet
    paths = _paths(ctx)
    sheet = find_sheet(paths)
    try:                                                # 계정이 불공제를 정하는 말(접대비 …) — 화면이 그 계정을 고르면 유형을 '일반'으로(전체 써 보기)
        from kafa.config_loader import load_rules
        _ded = load_rules(ctx.config_dir).get("non_deductible") or {}
        nondeduct = [k for k, v in (_ded.get("by_account") or {}).items() if str(v) == "불공제"]
        # 계정 찾기의 다른 이름(식대 → 복리후생비) — 찾기 도움만(config/rules.yaml account_aliases, 세 번째 써 보기 낮음)
        aliases = {str(k): str(v) for k, v in (load_rules(ctx.config_dir).get("account_aliases") or {}).items() if k and v}
        exempt_hint = load_rules(ctx.config_dir).get("exempt_store_hint") or {}   # 면세 가게로 보이는 세액 없는 건 — 안내만
        taxed_exempt = {k: str(v) for k, v in (load_rules(ctx.config_dir).get("taxed_exempt") or {}).items()}   # 세액 있는 카면 — 묻는 말
        # 공제 계정으로 다시 고를 때 돌릴 유형을 화면도 같은 셈으로(deductibility.restore_type — 세액 없는 카과 DED-008 · 직원 없는 곳의 복리후생비 DED-009)
        _nv = _ded.get("no_vat") or {}
        _cpc = load_rules(ctx.config_dir).get("client_profile_checks") or {}
        type_restore = {"no_vat": [str(t) for t in (_nv.get("from_types") or [])] if _nv.get("non_deductible") else [],
                        "deduct_types": [str(k) for k, v in (_ded.get("by_type") or {}).items() if str(v) == "공제"],
                        "welfare_codes": [str(c) for c in (_cpc.get("welfare_account_codes") or [])]
                        if (_cpc.get("no_employee_welfare") or {}).get("non_deductible") else [], "no_staff": []}
    except Exception:  # noqa: BLE001
        nondeduct, aliases, exempt_hint, taxed_exempt = [], {}, {}, {}
        type_restore = {"no_vat": [], "deduct_types": [], "welfare_codes": [], "no_staff": []}
    from kafa.desk import TYPE_MINE
    out = {"sheet": None, "rows": [], "accounts": [], "types": list(TYPE_CHOICES), "nondeduct_accounts": nondeduct, "account_aliases": aliases,
           "exempt_hint": {"keywords": [str(x) for x in (exempt_hint.get("keywords") or [])], "note": str(exempt_hint.get("note") or "")},
           "taxed_exempt": taxed_exempt, "type_restore": type_restore, "type_mine": TYPE_MINE,
           "clients": [], "has_type": False, "has_amounts": False, "legacy": False, "reference": _reference_rows(paths)}
    from kafa.screen import reviewed_store
    try:   # '확정' 표시 — 이 PC 파일에(여섯 번째 써 보기 중간: 브라우저 저장소에만 있었다). 판은 화면이 늦게 온 옛 표시를 버리게(검토 뒤 고침)
        out["reviewed"], out["reviewed_version"] = reviewed_store.load_versioned(paths.internal)
    except reviewed_store.StoreError as e:
        out["reviewed_error"] = str(e)                     # 못 읽으면 표시를 보내지 않는다 — 화면이 가진 표시를 비우지 않게
    if sheet is None:
        return out
    cells = _cells(sheet)
    out["sheet"] = sheet.name
    out["legacy"] = sheet.suffix.lower() == ".xls"
    if not cells:
        return out
    head = {_txt(h): i for i, h in enumerate(cells[0]) if _txt(h)}
    out["has_type"] = "확정 유형" in head
    out["has_amounts"] = "세액" in head                       # 옛 전표 검토(합계만) — 처리하기를 다시 하면 생긴다

    def get(row, name):
        i = head.get(name)
        return _txt(row[i]) if i is not None and i < len(row) else ""

    from kafa.desk import _EXCLUDE_WORDS, PREV_COL, ZERO_COL
    from kafa.desk import generated_row as _gen
    from kafa.desk import zero_amounts as _zero
    for n, row in enumerate(cells[1:], start=2):           # n: 엑셀 행 번호(오류 문구의 'N행')
        f, r = get(row, "파일"), get(row, "행")
        if not f or not r:
            continue
        try:
            ri = int(float(r))
        except ValueError:
            continue
        from kafa.recommend.explain import tidy_basis
        suggested, basis = get(row, "추천 계정"), get(row, "근거")
        out["rows"].append({
            "key": f"{f}#{ri}", "file": f, "row": ri, "sheet_row": n, "client": get(row, "수임처"),
            "date": get(row, "거래일자"), "vendor": _vendor(get(row, "거래처")), "total": get(row, "합계"),
            "supply": get(row, "공급가액"), "vat": get(row, "세액"), "service": get(row, "비과세"),
            "업태": get(row, "업태"), "종목": get(row, "종목"), "품명": get(row, "품명"),
            "suggested": suggested, "basis": tidy_basis(basis), "conf": get(row, "확신"),
            "source": _source_of(basis, suggested, get(row, "확신")),
            "chosen": get(row, "확정 계정"),
            "type_suggested": get(row, "추천 유형") or get(row, "유형"),
            "type_chosen": get(row, "확정 유형"),
            "exclude": get(row, "올리지 않음").lower() in _EXCLUDE_WORDS,
            "memo": get(row, "메모"),
            "gen_vat": _gen(get(row, "만든 세액"), basis),   # 개인카드 건 — 세액은 kafa 가 나눈 값(카면이면 0 으로 — 여덟 번째 써 보기 높음)
            # [세액 0으로 올리기]를 누른 카면 건의 원래 세액(아홉 번째 써 보기 높음) · 불공제 계정이 '일반'으로 바꾸기 전 유형
            "zero_vat": (_zero(get(row, ZERO_COL)) or ("", ""))[1], "type_prev": get(row, PREV_COL),
            "tx": get(row, "거래열쇠")})   # 거래열쇠(해시) — 자료요청서 숨은 칸으로 되받은 답을 그 건에 잇는다(아홉 번째 써 보기 중간)
    # 오픈마켓 · 배달처럼 이력이 참고로만 쓰이는 갈래(config payment_agents.groups 의 history_reference) — 업로드본 확인 창이
    # '다음 달부터 자동으로 쓰입니다'에서 따로 말한다(일곱 번째 써 보기 중간)
    try:
        from kafa.config_loader import load_rules as _lr
        from kafa.rules.agents import agent_of
        _groups = (_lr(ctx.config_dir).get("payment_agents") or {}).get("groups") or {}
        _ref = {g for g, spec in _groups.items() if (spec or {}).get("history_reference")}
        _hit: dict[tuple, tuple] = {}
        for r in out["rows"]:
            k = (r["vendor"], r["업태"], r["종목"])
            if k not in _hit:
                got = agent_of(r["vendor"], 업태=r["업태"], 종목=r["종목"], config_dir=ctx.config_dir)
                _hit[k] = (bool(got), bool(got and got[0] in _ref))
            if _hit[k][1]:
                r["seller_unknown"] = True
            elif _hit[k][0]:
                r["agent"] = True       # 결제대행사 · 간편결제 건 — 다음 달 이력으로 쓰지 않는다(확인 창이 따로 말한다 — 여덟 번째 써 보기 낮음)
    except Exception:  # noqa: BLE001 — 표시만 — 못 읽어도 화면은 그린다
        pass
    # 업로드본 만들기에서 막힐 계정(대변 쪽 · 코드표에 없음 …)은 화면을 열 때부터 빨갛게 — 미리 고치게
    seen: dict[tuple, str] = {}
    for r in out["rows"]:
        if r["chosen"] and not r["exclude"]:
            k = (r["client"], r["chosen"])
            if k not in seen:
                with using_client(r["client"]):                  # 그 수임처 계정표로 본다
                    code, got = resolve_account_text(r["chosen"], ctx.config_dir)
                    taken = None
                    if code is None:                             # 기본 계정인데 이 수임처가 그 코드를 다른 이름으로 쓴다 — 실제 까닭을(일곱 번째 써 보기 중간)
                        from kafa import client_accounts as _ca
                        from kafa import config_loader as _cl
                        taken = _ca.taken_code(r["chosen"], _cl._base_account_codes(ctx.config_dir), _cl.load_account_codes(ctx.config_dir))
                    seen[k] = None if code is not None else {
                        "field": "chosen",
                        "message": (f"'{r['chosen']}': 이 수임처는 코드 {taken[0]}의 이름을 '{taken[1]}'{_josa(taken[1], '으로')} 바꿔 써서 "
                                    f"'{r['chosen']}'{_josa(r['chosen'], '은')} 고를 수 없습니다 — 그 코드가 맞으면 '{taken[1]}'{_josa(taken[1], '을')}, "
                                    "아니면 다른 계정을 골라 다시 확정해 주세요") if taken
                        else f"'{r['chosen']}': {got}",
                        "register": None if taken else register_hint(r["chosen"], got, ctx.config_dir)}
            if seen[k]:
                r["problem"] = dict(seen[k])
    # 가져온 수임처 계정표에 없는 기본표 계정 — 꼬리표 '수임처 표에 없음' · 업로드본 확인 창 한 줄(열 번째 써 보기 중간).
    # 화면이 고칠 때마다 다시 볼 수 있게 수임처마다 표의 코드(client_own)도 준다
    from kafa.payroll.people import outside_chart
    out["client_own"] = {}
    for c in sorted({r["client"] for r in out["rows"]}):
        own = _client_own_codes(c)
        if own is not None:
            out["client_own"][c] = sorted(str(x) for x in own)
    for r in out["rows"]:
        if r["client"] in out["client_own"] and r["chosen"] and not r["exclude"] and not r.get("problem"):
            with using_client(r["client"]):
                code, _ = resolve_account_text(r["chosen"], ctx.config_dir)
            if code is not None and outside_chart(r["client"], [code]):
                r["outside"] = int(code)
    # 계정표를 따로 가진 수임처 — 그 수임처 건은 화면이 이 목록을 쓴다
    from kafa import client_accounts
    usage = _usage(ctx)
    out["client_accounts"] = {}
    out["client_codes"] = {}
    from kafa.desk import _names
    out["codes"] = {str(c): n for c, n in _names(ctx.config_dir).items()}     # 코드 → 이름(차변 쪽) — 확정 계정 칸에 코드로 넣기
    out["used_codes"] = sorted(str(c) for c, n in (usage or {}).items() if n)   # 이 사무실이 쓴 적 있는 코드 — 쓴 적 없는 계정끼리는 (판) 먼저(두 번째 써 보기)
    for c in client_accounts.clients_with_charts(r["client"] for r in out["rows"]):
        with using_client(c):
            out["client_accounts"][c] = account_list(ctx.config_dir, usage)
            out["client_codes"][c] = {str(k): n for k, n in _names(ctx.config_dir).items()}
    labels = set(_type_labels(ctx.config_dir).values())
    out["types"] = [t for t in TYPE_CHOICES if t in labels]
    out["type_codes"] = type_entry_codes(ctx.config_dir, out["types"])     # 확정 유형 칸에 코드로 넣기
    counts = Counter(r["client"] for r in out["rows"])
    left = Counter(r["client"] for r in out["rows"] if not r["chosen"] and not r["exclude"])
    for name in sorted(counts):
        prof = client_profile(name, ctx.config_dir)
        kind = "법인" if prof.get("client_type") == "corporate" else "개인"
        emp = ("직원 있음" if prof.get("has_employees", True) else "직원 없음") if prof.get("has_employees_by") != "default" else f"직원 모름 — {'있는' if prof.get('has_employees', True) else '없는'} 것으로 처리"
        out["clients"].append({"name": name, "rows": counts[name], "left": left[name],
                               "profile": f"{kind} · {emp}"})
        if not prof.get("has_employees", True):
            type_restore["no_staff"].append(name)
    out["accounts"] = _accounts(ctx)
    return out


def _client_own_codes(client: str):
    """가져온 수임처 계정표(가져온 것 · 직접 추가)의 코드 — 표가 없으면 None(payroll.people.outside_chart 와 같은 기준)."""
    from kafa import client_accounts
    data = client_accounts.load(client)
    if not data or not data.get("accounts"):
        return None
    return {int(c) for c in data["accounts"]} | {int(c) for c in (data.get("custom") or {}).values()}


def register_hint(text: str, why: str, config_dir=None) -> dict | None:
    """계정표에 없어 막힌 값이 그 수임처 계정으로 등록할 만한 것인가 — 숫자(코드)면 이름을, 이름이면 코드를 받는다.
    대변 쪽 코드 · 여러 계정에 맞는 이름은 등록할 것이 아니다. 처리 중인 수임처(using_client) 안에서 부른다."""
    from kafa.config_loader import unusable_debit_codes
    t = str(text or "").strip()
    if t.isdigit():
        code = int(t)
        return None if code in unusable_debit_codes(config_dir) or not 100 <= code <= 999 else {"code": code}
    if not t or str(why).startswith("여러 계정"):
        return None
    return {"name": t}


def _usage(ctx: Ctx) -> dict:
    from kafa.store.db import VoucherStore
    db_path = _paths(ctx).internal / "kafa.db"
    if not db_path.exists():
        return {}
    with VoucherStore(db_path) as db:
        return db.account_usage()


def _accounts(ctx: Ctx, client: str = "") -> list[str]:
    """계정 목록 — 수임처를 주면 그 수임처 계정표로."""
    from kafa.config_loader import using_client
    from kafa.desk import account_list
    with using_client(client):
        return account_list(ctx.config_dir, _usage(ctx))


_WB_CACHE: dict = {}


def _stat_key(path: Path):
    try:
        st = Path(path).stat()
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return None


def _open_sheet(sheet: Path, openpyxl):
    """저장용 전표 검토 통 — 지난번 저장 뒤 파일이 그대로면(고친 때 · 크기) 메모리에 둔 것을 다시 쓴다.
    칸을 고칠 때마다 수천 줄을 다시 읽어 저장이 0.5초 넘게 걸렸다(2026-12-16). 다른 곳(처리하기 · 엑셀)이 고쳤으면 파일에서 다시 읽는다."""
    hit = _WB_CACHE.get("sheet")
    if hit and hit[0] == str(sheet) and hit[1] == _stat_key(sheet):
        return hit[2]
    _WB_CACHE.clear()
    return openpyxl.load_workbook(sheet)


def _remember_sheet(sheet: Path, wb) -> None:
    """방금 저장한 통을 기억하고, 읽기 쪽(desk._cells)에도 그 값을 넘긴다 — 저장 뒤 화면이 수천 줄을 다시 읽지 않게."""
    from kafa import desk
    key = _stat_key(sheet)
    if key is None:
        return
    _WB_CACHE["sheet"] = (str(sheet), key, wb)
    ws = wb[desk.SHEET] if desk.SHEET in wb.sheetnames else wb.worksheets[0]
    if any(isinstance(c.value, str) and c.value.startswith("=") for row in ws.iter_rows(max_row=2) for c in row):
        return                                               # 수식이 있으면 계산값이 필요하다 — 읽기 쪽은 파일에서
    desk._CELLS_CACHE.clear()
    desk._CELLS_CACHE[str(sheet)] = (key, [tuple(r) for r in ws.iter_rows(values_only=True)])


def save_changes(ctx: Ctx, changes: list[dict]) -> dict:
    """고친 칸을 전표 검토 엑셀의 같은 칸에 쓴다. 틀린 칸(목록에 없는 계정 · 유형)만 빼고 나머지는 쓴다 —
    한 칸이 틀려 다른 고친 것까지 잃지 않게(2026-12-16 사용성 점검 H3). 틀린 칸은 errors 로 돌려준다(field 로 어느 칸인지)."""
    import openpyxl

    from kafa.clients import resolve_account_text
    from kafa.config_loader import using_client
    from kafa.desk import EXCLUDE_MARK, PREV_COL, SHEET, TYPE_MINE, ZERO_COL, _txt, _type_labels, find_sheet
    paths = _paths(ctx)
    sheet = find_sheet(paths)
    if sheet is None:
        raise ScreenError("전표 검토가 없습니다. 먼저 '처리하기'를 눌러 주세요.")
    if sheet.suffix.lower() == ".xls":
        raise ScreenError("전표 검토 파일이 옛 엑셀 형식(.xls)으로 저장되어 있습니다. '처리하기'를 한 번 누르면 "
                          "고치신 칸은 그대로 두고 새 형식으로 바뀝니다.")
    labels = set(_type_labels(ctx.config_dir).values())
    errors, clean, names = [], {}, {}
    for ch in changes or []:
        key = (str(ch.get("file", "")), int(ch.get("row", -1)))
        item = {}
        if "chosen" in ch and not ch.get("exclude"):        # 올리지 않는 건의 계정은 검사하지 않는다(계정 칸이 잠겨 고칠 수 없다)
            text = str(ch.get("chosen") or "").strip()
            if text:
                parts = Path(key[0]).parts                        # '수임처/파일.xlsx' — 그 수임처 계정표로 본다
                with using_client(parts[0] if len(parts) > 1 else ""):
                    code, got = resolve_account_text(text, ctx.config_dir)
                    hint = register_hint(text, got, ctx.config_dir) if code is None else None
                if code is None:
                    errors.append({"key": f"{key[0]}#{key[1]}", "field": "chosen",
                                   "message": f"'{text}': {got}", "register": hint})
                    text = None
                else:
                    if got != text:                               # 이름 일부 · 코드로 적은 것 — 저장한 정식 이름을 화면에 돌려준다(세 번째 써 보기 중간: '도서'로 남았다)
                        names[f"{key[0]}#{key[1]}"] = got
                    text = got
            if text is not None:
                item["확정 계정"] = text
        if "type_chosen" in ch:
            vat = str(ch.get("type_chosen") or "").strip()
            if vat and vat not in labels:
                errors.append({"key": f"{key[0]}#{key[1]}", "field": "type_chosen",
                               "message": f"'{vat}': 카과·일반·카면 중에서 고르세요"})
            else:
                item["확정 유형"] = vat
        if "exclude" in ch:
            item["올리지 않음"] = EXCLUDE_MARK if ch.get("exclude") else ""
        if "memo" in ch:
            item["메모"] = str(ch.get("memo") or "")[:500]
        if "type_prev" in ch:                                # 불공제 계정이 '일반'으로 바꾸기 전 유형(화면이 적고 지운다) · 담당자가 직접 고른 유형(TYPE_MINE)
            prev = str(ch.get("type_prev") or "").strip()
            item[PREV_COL] = prev if prev in labels or prev == TYPE_MINE else ""
        if "zero_vat" in ch:                                 # [세액 0으로 올리기] · 되돌리기(아래에서 금액과 함께)
            item["_zero"] = bool(ch.get("zero_vat"))
        if item:
            clean[key] = item
    if not clean:
        return {"ok": not errors, "errors": errors, "saved": 0, "names": {}}

    wb = _open_sheet(sheet, openpyxl)
    ws = wb[SHEET] if SHEET in wb.sheetnames else wb.worksheets[0]
    head = {_txt(c.value): c.column for c in ws[1] if _txt(c.value)}
    if "파일" not in head or "행" not in head:
        _WB_CACHE.clear()
        raise ScreenError("전표 검토의 칸 이름이 바뀌었습니다. '처리하기'를 다시 눌러 주세요.")
    # 이번 고침에 필요한 숨김 칸이 없는 예전 전표 검토(아홉 번째 써 보기 전에 만든 것) — 맨 뒤에 그 칸을 더한다. 다른 칸은 그대로.
    # 칸이 없으면 [세액 0으로 올리기] · 일반 전 유형이 말없이 버려져, 화면은 세액 0 인데 업로드본은 세액째 나갔다(반박 검토)
    for col, need in ((PREV_COL, any(it.get(PREV_COL) for it in clean.values())),
                      (ZERO_COL, any(it.get("_zero") for it in clean.values()) and all(n in head for n in ("공급가액", "세액", "합계")))):
        if need and col not in head:
            from openpyxl.utils import get_column_letter
            c = max(ws.max_column, max(head.values())) + 1
            ws.cell(1, c).value = col
            ws.column_dimensions[get_column_letter(c)].hidden = True
            head[col] = c
    saved = 0
    amounts: dict = {}
    from kafa.desk import generated_row
    for r in range(2, ws.max_row + 1):
        f = _txt(ws.cell(r, head["파일"]).value)
        try:
            ri = int(float(_txt(ws.cell(r, head["행"]).value) or "nan"))
        except ValueError:
            continue
        item = clean.get((f, ri))
        if not item:
            continue
        for name, value in item.items():
            if name in head:
                ws.cell(r, head[name]).value = value or None
        cell = lambda name, r=r: _txt(ws.cell(r, head[name]).value) if name in head else ""
        got = _settle_zero(ws, r, head, cell, item, ctx.config_dir)
        if got is not None:
            amounts[f"{f}#{ri}"] = got
        if "확정 유형" in item and "세액" in head and "공급가액" in head and "합계" in head \
                and generated_row(cell("만든 세액"), cell("근거"), ctx.config_dir):
            # 개인카드 건 — 세액은 kafa 가 나눈 값이다. 카면이면 세액 0 · 공급가액 = 합계, 다시 카과면 10/110(여덟 번째 써 보기 높음)
            # 바뀌지 않았어도 금액을 돌려준다(changed 로 가른다) — 화면이 앞 저장의 금액을 건너뛰었어도 저장된 값으로 맞춘다(검토 뒤 고침)
            got = _settle_generated(cell, item["확정 유형"] or cell("추천 유형"), ctx.config_dir)
            if got is not None:
                if got["changed"]:
                    ws.cell(r, head["공급가액"]).value, ws.cell(r, head["세액"]).value = got["supply"], got["vat"]
                amounts[f"{f}#{ri}"] = got
        saved += 1
    try:
        wb.save(sheet)
    except PermissionError as e:
        _WB_CACHE.clear()                                    # 메모리의 것은 저장하지 못한 채 바뀌었다 — 다음엔 파일에서 다시
        raise ScreenError("전표 검토 파일이 엑셀에서 열려 있습니다. 엑셀을 닫고 다시 저장해 주세요.") from e
    _remember_sheet(sheet, wb)
    return {"ok": not errors, "errors": errors, "saved": saved, "names": names, "amounts": amounts}


def _settle_zero(ws, r: int, head: dict, cell, item: dict, config_dir=None) -> dict | None:
    """위하고에서 받은 세액 있는 건의 [세액 0으로 올리기](아홉 번째 써 보기 높음) — 담당자가 누른 때만 바꾼다(저절로 바꾸지 않는다).
    누르면 원래 '공급가액/세액'을 숨김 칸(desk.ZERO_COL)에 두고 공급가액 = 합계 - 비과세 · 세액 0. 되돌리기를 누르거나 확정 유형이 카면이 아니게
    되면 원래 금액으로 돌리고 칸을 비운다. 개인카드 건(세액을 kafa 가 나눈 건)은 _settle_generated 가 따로 맞춘다.
    바꿨으면 {supply, vat, free, changed, note}, 아니면 None."""
    from kafa.config_loader import load_rules
    from kafa.desk import ZERO_COL, _amount, generated_row, no_vat_type, zero_amounts
    if not all(n in head for n in (ZERO_COL, "공급가액", "세액", "합계")) or generated_row(cell("만든 세액"), cell("근거"), config_dir):
        return None
    want = item.get("_zero")
    vtype = cell("확정 유형") or cell("추천 유형")
    mark = zero_amounts(cell(ZERO_COL))
    words = load_rules(config_dir).get("taxed_exempt") or {}
    if want and not mark and no_vat_type(vtype, config_dir):
        try:
            vat = Decimal(cell("세액").replace(",", "") or 0)
            total = Decimal(cell("합계").replace(",", "") or 0) - Decimal(cell("비과세").replace(",", "") or 0)
        except InvalidOperation:
            return None
        if vat == 0:
            return None
        ws.cell(r, head[ZERO_COL]).value = f"{_amount(cell('공급가액'))}/{_amount(vat)}"
        ws.cell(r, head["공급가액"]).value, ws.cell(r, head["세액"]).value = _amount(total), 0
        return {"supply": int(total), "vat": 0, "free": True, "changed": True, "zero": True,
                "note": str(words.get("zero_note") or "세액을 0원으로 했습니다")}
    if want and mark and no_vat_type(vtype, config_dir):            # 이미 세액 0 — 화면이 늦게 안 것(두 번 누름)도 받아들였다고 돌려준다
        try:
            return {"supply": int(Decimal(cell("공급가액").replace(",", "") or 0)), "vat": 0, "free": True, "changed": False, "zero": True,
                    "note": str(words.get("zero_note") or "세액을 0원으로 했습니다")}
        except InvalidOperation:
            return None
    if mark and (want is False or ("확정 유형" in item and not no_vat_type(vtype, config_dir))):
        ws.cell(r, head[ZERO_COL]).value = None
        ws.cell(r, head["공급가액"]).value, ws.cell(r, head["세액"]).value = _amount(mark[0]), _amount(mark[1])
        return {"supply": int(Decimal(mark[0])), "vat": int(Decimal(mark[1])), "free": False, "changed": True, "zero": False,
                "note": str(words.get("undo_note" if want is False else "back_note") or "세액을 원래대로 되돌렸습니다")}
    return None


def _settle_generated(cell, vtype: str, config_dir=None) -> dict | None:
    """개인카드 건의 확정 유형을 저장한다 — 그 유형에 맞는 공급가액 · 세액, 바뀌었는지(changed), 바뀌었으면 알림 말
    (config personal_card.no_vat_note · vat_back_note). 합계가 없으면 None."""
    from kafa.desk import _amount
    from kafa.personal_card import amounts_for, no_vat_types, settings
    total = cell("합계")
    if not total:
        return None
    supply, tax = amounts_for(total, cell("비과세") or 0, vtype, config_dir)
    changed = (str(_amount(cell("공급가액"))), str(_amount(cell("세액")))) != (str(supply), str(tax))
    cfg = settings(config_dir)
    free = str(vtype or "").strip() in no_vat_types(config_dir)
    text = str(cfg.get("no_vat_note" if free else "vat_back_note") or "") if changed else ""
    return {"supply": int(supply), "vat": int(tax), "free": free, "changed": changed,
            "note": text.replace("{type}", str(vtype or "").strip() + _josa(str(vtype or "").strip(), "으로")) if text else ""}


def _only(client) -> list | None:
    """화면이 보낸 수임처 이름 → 받은자료 폴더 이름(이름에 / : ? 같은 글자가 있으면 폴더 이름이 다르다).
    전표 검토의 수임처 칸과 파일 경로는 폴더 이름이라 그 둘로 맞춘다."""
    from kafa.screen.actions import _client_dir_name
    name = str(client or "").strip()
    if not name:
        return None
    folder = _client_dir_name(name)
    return sorted({name, folder})


def type_entry_codes(config_dir, types) -> dict[str, str]:
    """확정 유형 칸에 칠 수 있는 코드 → 유형 이름. 업로드 양식의 유형 코드(config vat_type_codes — 카과 57 · 일반 3 · 카면 58)와
    더 받을 코드(config type_entry_codes — 위하고 화면에서 쓰는 다른 번호가 확인되면 여기에)."""
    from kafa.config_loader import load_rules
    from kafa.desk import _type_labels
    out = {str(code): name for code, name in _type_labels(config_dir).items() if name in types}
    rules = load_rules(config_dir)
    extra = rules.get("type_entry_codes") or {}
    out.update({str(k): str(v) for k, v in extra.items() if str(v) in types})
    words = rules.get("type_entry_words") or {}           # '면세' → 카면 같은 같은 뜻의 말(다섯 번째 써 보기 낮음)
    out.update({str(k): str(v) for k, v in words.items() if str(v) in types and str(k) not in types})
    return out


def run_prepare(ctx: Ctx, *, auto: bool | None = None, client: str = "") -> dict:
    """처리하기. 물을 것이 생기고 AI API 키가 등록돼 있으면 바로 묻고, 답을 반영해 한 번 더 처리한다.
    client 가 있으면 그 수임처만(다른 수임처의 전표 검토 행은 그대로)."""
    from kafa.desk import prepare
    from kafa.screen import actions as a
    only = _only(client)
    # 처리하기 전 — 넣은 파일 중 아직 전표 검토에 들어가지 않은 것(새 자료). 없으면 화면이 '처리할 새 자료가 없습니다'(사용성 점검 4차)
    try:
        before = {str(r.get("file") or "") for r in sheet_state(ctx)["rows"]}
        known = set(before)                                   # '끝' 표시 풀기에 — 못 읽었으면 None(아무것도 풀지 않는다, 검토 뒤 고침)
    except Exception:  # noqa: BLE001
        before, known = set(), None
    paths = a._paths(ctx)
    # 여러 달이 든 파일은 먼저 달별로 나눈다 — 처리하기는 파일 하나를 가장 많은 한 달로 기록한다(2026-12-19 사용자: 한 해 치가 8월분으로).
    # 나누지 못한 파일이 있는 수임처는 이번에 처리하지 않는다(한 달로 잘못 잡히지 않게)
    split = a.auto_split_waiting(ctx, only)
    held = {x["client"] for x in split["failed"]}            # 받은자료 폴더 이름(= 처리하기의 수임처)
    split["held"] = sorted(held)
    if held:
        if only:
            everyone = only
        else:                                              # 처리하기가 읽을 수임처 전부(받은자료 맨 위 파일은 파일 이름이 수임처)
            from kafa.pipeline.runner import list_inbox as _li, resolve_client
            everyone = sorted({resolve_client(paths.inbox, f) for f in _li(paths.inbox, paths.internal)})
        only = [c for c in everyone if c not in held and a._client_dir_name(c) not in held]
        if not only:
            return {"ok": False, "held": True, "client": str(client or "").strip(), "files": 0, "rows": 0, "unresolved": 0,
                    "split": split, "new_files": 0, "unsupported": 0,
                    "failures": [{"file": x.get("path") or f"{x['client']}/{x['file']}", "why": "달별로 나누지 못해 처리하지 않았습니다 — " + x["why"]}
                                 for x in split["failed"]]}
    new_files = unsupported = 0
    fresh_dirs: set[str] = set()                            # 새 파일이 있던 수임처 — 결과 알림 단추가 방금 처리한 곳으로 가게(다섯 번째 써 보기 낮음)
    fresh_by: dict[str, int] = {}                           # 수임처(폴더)마다 새 파일 수 — 알림을 수임처별 한 줄로(열한 번째 써 보기 낮음)
    fresh_paths: set[str] = set()
    if paths.inbox.is_dir():
        for folder in paths.inbox.iterdir():
            if folder.is_dir() and (not only or folder.name in only):
                for f in a._waiting(folder):
                    if f.suffix.lower() != ".xlsx":         # 처리하기는 .xlsx 만 읽는다(pipeline.list_inbox) — 옛 형식은 따로 알린다
                        unsupported += 1
                    elif f"{folder.name}/{f.name}" not in before:
                        new_files += 1
                        fresh_dirs.add(folder.name)
                        fresh_by[folder.name] = fresh_by.get(folder.name, 0) + 1
                        fresh_paths.add(f"{folder.name}/{f.name}")
    from kafa.pipeline.runner import list_inbox
    read = list_inbox(paths.inbox, paths.internal, clients=only)   # 이번에 읽는 파일 — 처리한 뒤 '처리함'으로
    rep = prepare(ctx.base, config_dir=ctx.config_dir, clients=only)
    # 읽지 못한 파일만 빼고 '처리함'(다섯 번째 써 보기 — 이제 수임처가 아니라 그 파일만 붙잡는다)
    ok_read = [f for f in read if str(f.relative_to(paths.inbox)) not in rep.failures
               and str(f.relative_to(paths.inbox)).replace("\\", "/") not in rep.hidden_files]   # 건을 뺀 파일도 아직 '처리 전'(반박 검토)
    a.record_processed(paths, ok_read)
    a.record_hidden(paths, read, rep.hidden_files)
    a.record_failed(paths, ok_read,
                    {k: _plain_why(v) for k, v in rep.failures.items()})
    _open_questions(ctx, rep, only)
    asked = None
    if rep.questions and (a.claude_auto_ready(ctx) if auto is None else auto):
        asked = a.claude_auto_ask(ctx)
        if asked.get("answered") or asked.get("unknown"):
            first = rep
            rep = prepare(ctx.base, config_dir=ctx.config_dir, clients=only)   # 답을 반영해 전표 검토를 다시 만든다
            rep.kept = max(rep.kept, first.kept)
            _open_questions(ctx, rep, only)
    unmarked = a.release_marks_for_new_rows(ctx, known)     # '끝'으로 표시한 달에 새 건이 들어왔다 — 표시를 푼다(여섯 번째 써 보기 높음)
    # 모두 처리하기에서 새 파일이 있었으면 '확정 N건은 그대로' · '위하고가 이미 정한 N건'은 새 파일이 든 수임처 몫만 —
    # 새 파일 없는 곳의 지난 처리 이야기가 되풀이됐다(열한 번째 써 보기 낮음)
    scope = sorted(fresh_dirs) if fresh_dirs and not only else only
    settled_fresh = (sum(v for k, v in (rep.settled_by or {}).items() if k in fresh_dirs or a._client_dir_name(k) in fresh_dirs)
                     if fresh_dirs and not only else rep.settled)
    return {"ok": not rep.failures, "unmarked": unmarked, "client": str(client or "").strip(), "files": rep.files, "rows": rep.rows,
            "unresolved": rep.unresolved, "ai_filled": rep.ai_filled, "kept": rep.kept,
            "questions": rep.questions, "own_questions": rep.own_questions, "claude_notes": rep.claude_notes, "auto": asked, "dup_skipped": rep.dup_skipped, "dup_before": rep.dup_before, "reference": rep.reference, "settled": settled_fresh, "settled_by": rep.settled_by, "settled_months": rep.settled_months,
            "new_files": new_files, "new_clients": sorted(fresh_dirs), "new_by_client": fresh_by, "personal_rows": _personal_rows(ctx, fresh_paths), "unsupported": unsupported, "by_client": _rows_by_client(ctx, only, rep.held_clients), "split": split,
            "by_month": _rows_by_month(ctx, only), "read_files": [f.name for f in ok_read][:5],
            # 다시 읽은 파일을 수임처와 함께 · 모두 센 수(열 번째 써 보기 중간: '11월.xlsx'가 8곳에 있어 어느 것인지 몰랐다)
            "read_paths": [str(f.relative_to(paths.inbox)).replace("\\", "/") for f in ok_read][:5], "read_count": len(ok_read),
            "read_clients": len({str(f.relative_to(paths.inbox)).replace("\\", "/").split("/")[0] for f in ok_read}), "skipped": _skipped_clients(ctx, _only(client), read),
            "held_rows": rep.held_rows, "held_clients": rep.held_clients, "dup_of_held": rep.dup_of_held,
            "confirmed": _confirmed_back(ctx, scope),
            "failures": [{"file": k, "why": _plain_why(v)} for k, v in rep.failures.items()]
            + [{"file": x.get("path") or f"{x['client']}/{x['file']}", "why": "달별로 나누지 못해 이 수임처는 처리하지 않았습니다 — " + x["why"]} for x in split["failed"]]}


def _personal_rows(ctx: Ctx, fresh_paths) -> int:
    """이번에 새로 처리한 대표자 개인카드 파일(개인카드 넣기가 만든 '개인카드_…')의 전표 검토 건 수 — 처리 결과 알림이
    그 이야기를 하지 않았다(열한 번째 써 보기 낮음)."""
    names = {p for p in fresh_paths if p.rsplit("/", 1)[-1].startswith("개인카드_")}
    if not names:
        return 0
    try:
        rows = sheet_state(ctx)["rows"]
    except Exception:  # noqa: BLE001 — 세지 못하면 알림에서 뺀다
        return 0
    return sum(1 for r in rows if str(r.get("file") or "").replace("\\", "/") in names)


def _confirmed_back(ctx: Ctx, only) -> dict:
    """다시 처리한 뒤 전표 검토에 '확정'으로 남은 건 {n, picked(직접 고름), asis(추천 그대로), blank(계정 비운 확정)} —
    알림이 '이미 고친 4건'이라 했는데 실제 확정은 5건이었다(열 번째 써 보기 중간). 화면의 확정 셈(표시 · 묶은 표시)과 같은 기준.
    open_edits: 확정하지 않았지만 고친 칸(계정 · 유형 · 올리지 않음 · 메모)이 남은 건 — 화면이 처리 결과의 kept 에서 빼 셌다(반박 검토)."""
    from kafa.screen import actions as a
    from kafa.screen import reviewed_store
    out = {"n": 0, "picked": 0, "asis": 0, "blank": 0, "open_edits": 0}
    try:
        rows = sheet_state(ctx)["rows"]
        marks = reviewed_store.load(a._paths(ctx).internal)
    except Exception:  # noqa: BLE001 — 세지 못하면 알림에서 뺀다
        return out
    dirs = {a._client_dir_name(c) for c in only} | set(only) if only else None
    for r in rows:
        if dirs is not None and r["client"] not in dirs:
            continue
        if not a.reviewed_done(marks, r):
            typed = r.get("type_chosen") and r["type_chosen"] != (r.get("type_suggested") or "")
            if r["exclude"] or r["memo"] or (r["chosen"] or "") != (r["suggested"] or "") or typed:
                out["open_edits"] += 1
            continue
        out["n"] += 1
        if not r["chosen"] and not r["exclude"]:
            out["blank"] += 1
        elif r["source"] == "없음" or (r["chosen"] or "") != (r["suggested"] or ""):
            out["picked"] += 1
        else:
            out["asis"] += 1
    return out


def _open_questions(ctx: Ctx, rep, only) -> None:
    """처리 결과의 '물을 것'을 전표 검토와 맞춰 다시 센다 — 이미 고르거나 확정한 건(다시 처리해 살아난 것) · 업로드본으로 간 건만 걸린
    질문은 뺀다(열 번째 써 보기 중간: 다시 처리하면 확정한 간편결제 건까지 'AI에게 물을 것 5가지'로 셌다). 홈 · 설정과 같은 셈."""
    from kafa.desk import QUESTION_FILE
    from kafa.recommend.host_picks import KEY_DIR, QUESTION_ROWS
    from kafa.screen import actions as a
    paths = a._paths(ctx)
    rows = a._sheet_rows_or_empty(paths)
    if rows is None:
        return
    ids = a._open_question_ids(paths.claude / QUESTION_FILE, rows, paths.internal, paths.inbox)
    if ids is None:
        rep.questions = rep.own_questions = 0
        return
    rep.questions = len(ids)
    if not only:
        rep.own_questions = rep.questions
        return
    try:
        rows_of = json.loads((paths.internal / KEY_DIR / QUESTION_ROWS).read_text(encoding="utf-8"))
        rows_of = rows_of if isinstance(rows_of, dict) else {}
    except (OSError, ValueError):
        rows_of = {}
    dirs = {a._client_dir_name(c) for c in only} | set(only)
    mine = [q for q in ids if not rows_of.get(q) or any(str(k).split("/", 1)[0] in dirs for k in rows_of.get(q) or [])]
    rep.own_questions = min(rep.own_questions, len(mine))


def _plain_why(v) -> str:
    """읽지 못한 까닭을 쉬운 말로 — 영어 오류 이름은 뒤 괄호로만(세 번째 써 보기: 영어 오류 글이 그대로 떴다)."""
    s = str(v or "")
    low = s.lower()
    if any(k in low for k in ("zip", "invalidfile", "not a valid", "unsupported format", "corrupt", "no valid workbook",
                              "format cannot be determined", "file is not", "xlrd", "openpyxl does not support")):
        return "엑셀 파일이 아니거나 깨졌습니다 — 위하고에서 다시 받아 같은 이름으로 넣어 주세요(고친 칸은 그대로 이어집니다)"
    if "permission" in low:
        return "다른 프로그램(엑셀)에서 열려 있어 읽지 못했습니다 — 닫고 다시 해 주세요"
    if re.match(r"^[A-Za-z_.]+(Error|Exception)\b", s):
        head, _, rest = s.partition(":")
        return (rest.strip() or "읽지 못했습니다") + f" ({head})"
    return s


def _rows_by_month(ctx: Ctx, only) -> list[dict]:
    """처리한 뒤 전표 검토 건을 달마다(이번에 처리한 수임처 몫) — 결과 알림이 두 달 숫자를 합쳐 보이지 않게(세 번째 써 보기)."""
    from kafa.screen.actions import _held_fp as a_held_fp
    try:
        rows = sheet_state(ctx)["rows"]
    except Exception:  # noqa: BLE001
        return []
    by: dict[str, dict] = {}
    for r in rows:
        if only and str(r.get("client") or "") not in only:
            continue
        m = str(r.get("date") or "")[:7]
        if not re.fullmatch(r"\d{4}-\d{2}", m):
            continue
        d = by.setdefault(m, {"month": m, "rows": 0, "pick": 0, "sheet_pick": 0, "sheet_reco": [], "sheet_blank": []})
        d["rows"] += 1
        d["pick"] += 0 if (r.get("chosen") or r.get("exclude")) else 1
        # 보드와 같은 셈 재료 — 알림이 '계정 고를 것 0건'만 말하고 새로 들어간 추천(확인할 건)을 말하지 않았다(일곱 번째 써 보기 낮음)
        if not r.get("exclude"):
            fp = [str(r.get("key") or ""), f"{r.get('date') or ''}|{r.get('total') or ''}", a_held_fp(r)]
            if r.get("chosen"):
                d["sheet_reco"].append(fp)
            else:
                d["sheet_pick"] += 1
                d["sheet_blank"].append(fp)
    return sorted(by.values(), key=lambda d: d["month"], reverse=True)


def _skipped_clients(ctx: Ctx, only, read) -> list[str]:
    """모두 처리하기에서 받은 자료가 없어 건너뛴 수임처 — 받은자료 폴더는 있는데 파일이 하나도 없는 곳(업로드본을 만들어 보관한 곳 등).
    말없이 빠지지 않게(세 번째 써 보기). 옛 .xls 만 있는 곳은 '못 함'으로 따로 알리니 넣지 않는다, 폴더가 없는 곳(받은 적 없음)도 넣지 않는다(검토 후속)."""
    if only:
        return []
    from kafa.pipeline.runner import resolve_client
    from kafa.screen import actions as a
    paths = a._paths(ctx)
    got = {resolve_client(paths.inbox, f) for f in read}
    try:
        names = [c["name"] for c in a.clients_overview(ctx) if c.get("engaged") != "해지"]
    except Exception:  # noqa: BLE001
        return []
    out = []
    for n in names:
        folder = paths.inbox / a._client_dir_name(n)
        if n in got or folder.name in got or not folder.is_dir() or a._waiting(folder):
            continue
        out.append(n)
    return out


def _rows_by_client(ctx: Ctx, only, held=()) -> list[dict]:
    """처리한 뒤 전표 검토의 수임처별 건수 · 계정 없음(모두 처리하기 결과를 수임처마다 보여 주려고)."""
    from kafa.screen.actions import _held_fp as a_held_fp
    try:
        rows = sheet_state(ctx)["rows"]
    except Exception:  # noqa: BLE001
        return []
    by: dict[str, dict] = {}
    for r in rows:
        c = str(r.get("client") or "")
        if only and c not in only:
            continue
        d = by.setdefault(c, {"client": c, "rows": 0, "pick": 0, "held": c in set(held or ()), "months": {}})   # 읽지 못해 전 그대로 둔 곳(네 번째 확인)
        d["rows"] += 1
        d["pick"] += 0 if (r.get("chosen") or r.get("exclude")) else 1
        m = str(r.get("date") or "")[:7]                    # 달마다도 — 알림이 보드와 같은 달로 쓰고 다른 달은 따로 붙인다(세 번째 써 보기 중간)
        if re.fullmatch(r"\d{4}-\d{2}", m):
            dm = d["months"].setdefault(m, {"rows": 0, "pick": 0, "sheet_pick": 0, "sheet_reco": [], "sheet_blank": []})
            dm["rows"] += 1
            dm["pick"] += 0 if (r.get("chosen") or r.get("exclude")) else 1
            # 보드 카드와 같은 셈 재료(진행표 progress 의 sheet_pick · sheet_reco · sheet_blank) — 화면이 이 PC 의 '확정' 표시와
            # 맞춰 'N건 남음(계정 없음 a · 추천 검토 b)'을 같은 함수로 쓴다(일곱 번째 써 보기 중간: 알림 '6건(계정 없음 5)' · 보드 '6건 남음(…)')
            if not r.get("exclude"):
                fp = [str(r.get("key") or ""), f"{r.get('date') or ''}|{r.get('total') or ''}", a_held_fp(r)]
                if r.get("chosen"):
                    dm["sheet_reco"].append(fp)
                else:
                    dm["sheet_pick"] += 1
                    dm["sheet_blank"].append(fp)
    return sorted(by.values(), key=lambda d: (not d["held"], -d["pick"], d["client"]))   # 못 한 곳을 먼저(잘려 안 보이지 않게)


def _hold_finished_marks(ctx: Ctx, before: dict) -> int:
    """업로드본으로 빠져 전표 검토에서 없어진 건의 '확정' 표시를 그때 값과 묶어 둔다('?날짜|합계|계정|제외|유형' — 전표 검토 삭제와 같은 모양).
    화면은 전표 검토에 없는 건의 그대로 표시를 지운다 — 그래서 업로드본을 되돌린 뒤 다시 처리하면 확정한 건이 '확정 전'으로 풀렸다
    (아홉 번째 써 보기 중간). 묶어 두면 되돌려 다시 온 건이 같은 계정 · 유형일 때만 '확정'으로 돌아온다. 묶은 수."""
    from kafa.screen import actions as a
    from kafa.screen import reviewed_store
    if not before:
        return 0
    try:
        now = {r["key"] for r in sheet_state(ctx)["rows"]}
        marks = reviewed_store.load(a._paths(ctx).internal)
    except Exception:  # noqa: BLE001 — 못 읽으면 그대로 둔다(업로드본은 이미 만들었다)
        return 0
    # 계정을 비운 채 확정한 건은 묶지 않는다 — 되돌리는 까닭이 그 계정을 kafa에서 고르려는 것이라 '계정 없음'으로 돌아와야 한다
    put = {k: a._held_fp(r) for k, r in before.items()
           if k not in now and (r.get("chosen") or r.get("exclude"))
           and marks.get(k) == f"{r.get('date') or ''}|{r.get('total') or ''}"}
    if put:
        try:
            reviewed_store.update(a._paths(ctx).internal, put=put)
        except (reviewed_store.StoreError, OSError):
            return 0
    return len(put)


def run_finish(ctx: Ctx, client: str = "", reviewed=None, period: str = "") -> dict:
    """업로드본 만들기. client 가 있으면 그 수임처만(다른 수임처의 고칠 곳 · 빈 계정에 막히지 않는다).
    period(YYYY-MM)가 있으면 그 달 파일만 — 다른 달 파일 · 전표 검토 행은 그대로 둔다(2026-12-21 사용자: 10월 · 11월이 섞였다).
    reviewed: 화면에서 '확정'을 누른 건의 키 목록 — 확정하지 않은 추천은 처리 이력에 '추천'으로 남긴다(desk.finish)."""
    from kafa.desk import DeskError, finish
    from kafa.screen import actions as a
    only = _only(client)
    files, other = None, []
    period = str(period or "").strip()
    if period:
        if not re.fullmatch(r"\d{4}-\d{2}", period):
            raise a.ActionError("달은 'YYYY-MM' 으로 골라 주세요.")
        files, other = a.period_files(ctx, only, period)
    multi = a.multi_month_waiting(ctx, only)
    if files is not None:                           # 고른 달 파일만 본다 — 다른 달의 여러 달 파일이 이 달을 막지 않게(검토 후속)
        # 단, 고른 달 거래가 든 여러 달 파일은 다른 달 쪽으로 빠졌어도 막는다 — 그 파일의 고른 달 건이 업로드본에서 빠진 채
        # 만들어졌다(여섯 번째 써 보기 검토 뒤 고침: 12월이 많고 11월도 든 파일)
        multi = [x for x in multi if x["file"] in set(files) or period in x["months"]]
    if multi:                                       # 여러 달 파일은 한 달 업로드본으로 묶인다(2026-12-19 8월분) — 먼저 달별로
        raise a.ActionError("여러 달 거래가 든 처리 전 파일이 있어 업로드본을 만들지 않았습니다 — 한 달 업로드본으로 묶이지 않게 먼저 달별로 나눠 주세요"
                            "(수임처 상세 › 넣은 파일 › '달별로 나누기'): "
                            + " · ".join(f"{x['client']} '{x['file'].split('/')[-1]}'({x['months'][0]} ~ {x['months'][-1]})" for x in multi[:5])
                            + (f" 외 {len(multi) - 5}개" if len(multi) > 5 else ""))
    seen = [str(k) for k in reviewed] if isinstance(reviewed, list) else None
    block = a.finish_blockers(ctx, only, files)                # 읽지 못한 · 바뀐 파일이 있는 수임처는 만들지 않는다(반박 검토 — 검토하지 않은 건이 올라갔다)
    if block:
        raise a.ActionError("업로드본을 만들지 않았습니다 — " + " / ".join(block[:4]) + (f" 외 {len(block) - 4}곳" if len(block) > 4 else ""))
    if period:
        if not files:
            raise a.ActionError(f"{period[:4]}년 {int(period[5:])}월분 받은 자료가 없습니다"
                                + (f" — 다른 달 파일 {len(other)}개는 그대로 두었습니다. 처리할 달을 확인해 주세요" if other else ""))
    try:
        before = {r["key"]: r for r in sheet_state(ctx)["rows"]}   # 업로드본으로 빠질 건의 '확정' 표시를 묶어 두려고(아래)
    except Exception:  # noqa: BLE001
        before = {}
    try:
        rep = finish(ctx.base, config_dir=ctx.config_dir, clients=only, reviewed=seen, files=files)
    except DeskError as e:
        if not e.problems:
            raise
        # 고칠 행이 있으면 그 행들을 알려 준다 — 화면이 첫 행으로 옮겨 가 빨갛게 보여 준다
        return {"ok": False, "error": str(e),
                "errors": [{"key": f"{p['file']}#{p['row']}", "field": p["field"], "message": p["message"]}
                           for p in e.problems]}
    res = rep.result
    _hold_finished_marks(ctx, before)
    refreshed, changed = _refresh_left_rows(ctx, rep) if res.ok else (0, [])
    # 같은 달에 이미 '올렸음' 표시한 업로드본 — 결과 창이 '이미 올린 N개는 다시 올리지 마세요'로(일곱 번째 써 보기 높음)
    made = {(p.parent.parent.name, p.parent.name) for p in rep.copied if p.suffix.lower() == ".xls"}
    already, month_done = [], []
    month_files: dict[tuple, dict] = {}                 # 그 달 업로드본이 이제 모두 몇 개인지(새로 만든 것 포함) — 결과 창(일곱 번째 써 보기 낮음)
    if made:
        new_names = {p.name for p in rep.copied}
        for u in a.list_uploads(ctx):
            if (u["client"], u["period"]) in made and not u.get("foreign"):
                mf = month_files.setdefault((u["client"], u["period"]), {"client": u["display"], "period": u["period"], "files": 0, "new": 0})
                mf["files"] += 1
                mf["new"] += 1 if u["name"] in new_names else 0
            if (u["client"], u["period"]) in made and u.get("month_marked") \
                    and not any(x["client"] == u["display"] and x["period"] == u["period"] for x in month_done):
                month_done.append({"client": u["display"], "period": u["period"]})   # '끝'으로 표시한 달에 만든 파일(대조표 전송 등)
            if (u["client"], u["period"]) in made and u["name"] not in new_names and u.get("marked"):
                hit = next((x for x in already if x["client"] == u["display"] and x["period"] == u["period"]), None)
                if hit is None:
                    already.append({"client": u["display"], "period": u["period"], "done": 1})
                else:
                    hit["done"] += 1
    return {"ok": res.ok, "already": already, "month_done": month_done, "client": str(client or "").strip(), "answered": rep.answered, "excluded": rep.excluded,
            "kept": rep.kept, "decided": rep.decided, "reco": rep.reco, "blank": rep.blank, "wehago": rep.wehago,
            "found": rep.found, "month_files": list(month_files.values()),
            "outcomes": [{"client": o.client, "period": o.period, "written": o.written, "file": Path(str(o.file)).name,   # 같은 달 두 파일을 가려 보게(다섯 번째 써 보기 낮음)
                          "amount": o.amount,
                          "skipped": o.skipped, "dup": o.dup, "integrity": str(o.integrity)}
                         for o in res.outcomes],
            "failures": [{"file": k, "why": str(v)} for k, v in res.failures.items()],
            "uploads": sum(1 for p in rep.copied if p.suffix.lower() == ".xls"),
            "empty": list(rep.empty),                   # 거래가 0건이라 업로드본을 쓰지 않은 파일(열한 번째 써 보기 중간)
            "refreshed": refreshed, "changed_keys": changed,   # 남은 달 건 중 방금 확정한 것으로 추천이 새로 붙은 수 · 추천이 바뀐 건(확정 표시를 거둔다)
            "period": period, "other_months": len(other),
            "other_periods": (lambda P: sorted({a.file_month(P, P.inbox / f) for f in other} - {""}))(a._paths(ctx)) if other else [],
            "archived": bool(rep.archived)}


def _refresh_left_rows(ctx: Ctx, rep) -> tuple[int, list]:
    """업로드본을 만든 뒤 같은 수임처의 남은 달 건(추천 · 계정 없는 건)을 다시 맞춘다 — 방금 확정한 것이 처리 이력이 되어 추천할 수 있다
    (열한 번째 써 보기 중간: 12월분 소망철물이 '이력도 AI 답도 없는 건'이 되고 처리하기를 다시 눌러야 추천이 돌아왔다).
    rematch_after_chart 와 같은 길(고친 칸 · 유형 · 메모는 그대로, 처리하지 않은 새 파일이 있으면 하지 않는다). /api/finish 는 잠금을 잡고 온다."""
    from kafa.screen import actions as a
    made = {o.client for o in rep.result.outcomes}
    try:
        rows = sheet_state(ctx)["rows"]
    except Exception:  # noqa: BLE001 — 전표 검토를 못 읽으면 그대로
        return 0, []
    from kafa.screen import reviewed_store
    try:
        marks = reviewed_store.load(a._paths(ctx).internal)
    except Exception:  # noqa: BLE001 — 확정 표시를 못 읽으면 다시 맞추지 않는다(확정한 건을 건드릴 수 있다)
        return 0, []
    # 손대지 않은 건만 — 계정 · 추천이 없고, 올리지 않음도 확정 표시도 없는 건. 나머지(빈 채 확정 · 추천 확정 · 고른 계정 · 올리지 않음)는
    # 앞 줄 그대로 둔다(열한 번째 중간 반박 검토: 다른 달 업로드본을 만들자 '계정 비워 두고 확정'한 건에 추천이 붙고 확정이 풀렸다)
    def bare(r: dict) -> bool:
        return not r.get("chosen") and not r.get("exclude") and not r.get("suggested") and not marks.get(r["key"])
    want = sorted({r["client"] for r in rows if bare(r) and a._client_dir_name(r["client"]) in made})
    if not want:
        return 0, []
    empty_before = {r["key"] for r in rows if bare(r)}
    changed: list = []
    for c in want:
        keep = {(r["file"], int(r["row"])) for r in rows if r["client"] == c and not bare(r)}
        try:
            got = a.rematch_after_chart(ctx, c, locked=True, keep=keep)
        except Exception:  # noqa: BLE001 — 다시 맞추지 못해도 업로드본은 만들었다
            continue
        changed += [k for k in (got.get("changed_keys") or []) if k in empty_before]   # 확정 표시를 거둘 건은 손대지 않은 건뿐
    try:
        now = {r["key"]: r for r in sheet_state(ctx)["rows"]}
    except Exception:  # noqa: BLE001
        return 0, sorted(set(changed))
    n = sum(1 for k in empty_before if (now.get(k) or {}).get("suggested"))
    return n, sorted(set(changed))


# ── HTTP ──

def _page() -> bytes:
    return resources.files("kafa.screen").joinpath("app.html").read_bytes()


def _get_routes(ctx: Ctx, query: dict):
    from kafa.screen import actions as a
    from kafa.screen import assistant_actions as asst
    q = {k: v[0] for k, v in query.items()}
    return {"/api/state": lambda: sheet_state(ctx),
            "/api/overview": lambda: a.overview(ctx),
            "/api/clients": lambda: (lambda rows: {"clients": rows, "undo": a.import_undo_state(),
                                                   "duplicates": a.duplicate_clients(ctx, rows)})(a.clients_overview(ctx)),
            "/api/client-renamed": lambda: {"hit": a._renamed_to(ctx, [q.get("name", "").strip()]).get(q.get("name", "").strip())},
            "/api/wehago-clients-script": lambda: a.wehago_clients_script(ctx),
            "/api/files": lambda: {"files": a.waiting_files(ctx, q.get("client", ""))},
            "/api/claude": lambda: a.claude_state(ctx),
            "/api/claude-key": lambda: a.claude_key_state(ctx),
            "/api/uploads": lambda: {"uploads": a.list_uploads(ctx), "gaps": a.upload_gaps(ctx)},
            "/api/upload-month": lambda: a.upload_month_state(ctx, q.get("period", "")),
            "/api/pg": lambda: a.pg_state(ctx),
            "/api/pg-results": lambda: a.pg_results(ctx),
            "/api/links": lambda: a.links(ctx),
            "/api/app": lambda: a.app_state(ctx),
            "/api/client": lambda: a.client_detail(ctx, q.get("client", "")),
            "/api/payroll-recon": lambda: a.payroll_recon(ctx, q.get("client", ""), q.get("month", "")),
            "/api/payroll-period": lambda: a.payroll_recon_period(ctx, q.get("client", ""), q.get("start", ""), q.get("end", "")),
            "/api/client-info": lambda: a.client_info_form(ctx, q.get("client", "")),
            "/api/client-merge-preview": lambda: a.merge_preview(ctx, q.get("drop", ""), q.get("keep", "")),
            "/api/remove-preview": lambda: a.remove_preview(ctx, [x for x in q.get("clients", "").split("\n") if x]),
            "/api/accounts": lambda: {"accounts": _accounts(ctx, q.get("client", ""))},
            "/api/account-chart": lambda: a.account_chart(ctx, q.get("client", "")),
            "/api/progress": lambda: a.progress(ctx, q.get("period", "")),
            "/api/reviewed": lambda: a.reviewed_state(ctx),
            "/api/calendar": lambda: a.calendar(ctx, q.get("month", "")),
            "/api/trash": lambda: a.trash_list(ctx),
            "/api/pg-requests": lambda: a.pg_requests(ctx, q.get("all") == "1"),
            "/api/pg-file": lambda: a.pg_file_state(ctx),
            "/api/pg-sites": lambda: a.pg_sites(ctx),
            "/api/pg-answer-rows": lambda: a.pg_answer_rows(ctx, q.get("client", "")),
            "/api/compare": lambda: a.compare_state(ctx, q.get("client", ""), q.get("period", "")),
            "/api/fix-list": lambda: a.fix_list(ctx, q.get("client", ""), q.get("period", "")),
            "/api/grid-pending": lambda: __import__("kafa.screen.grid_inbox", fromlist=["pending"]).pending(ctx),
            "/api/grid-events": lambda: __import__("kafa.screen.grid_inbox", fromlist=["events"]).events(ctx, int(q.get("after", "0") or 0)),
            "/api/wehago-read-script": lambda: a.wehago_read_script(ctx, q.get("client", ""), q.get("period", ""), q.get("purpose", "compare")),
            "/api/wehago-read-cfg": lambda: a.wehago_read_cfg(ctx, q.get("period", ""), q.get("purpose", "compare"), "ext", q.get("client", "")),
            "/api/wehago-open-cfg": lambda: a.wehago_open_cfg(ctx, q.get("client", "")),
            "/api/wehago-basics-cfg": lambda: a.wehago_basics_cfg(ctx, q.get("client", ""), [k for k in q.get("kinds", "").split(",") if k] or None),
            "/api/bookmarklet": lambda: a.wehago_bookmarklet(ctx),
            "/api/payroll-journal-script": lambda: a.payroll_journal_script(ctx),
            "/api/wehago-accounts-script": lambda: {"script": (Path(a.__file__).resolve().parents[1] / "fetch" / "wehago_accounts.js").read_text(encoding="utf-8")},
            "/api/wehago-probe-script": lambda: {"script": (Path(a.__file__).resolve().parents[1] / "fetch" / "wehago_grid_probe.js").read_text(encoding="utf-8")},
            "/api/helper-info": lambda: a.helper_info(ctx),
            "/api/wehago-guide-cfg": lambda: a.wehago_guide_cfg(ctx),
            "/api/pg-one": lambda: a.pg_one_state(ctx),
            "/api/cards": lambda: a.cards_of(ctx, q.get("client", "")),
            "/api/collect": lambda: a.collect_state(ctx),
            "/api/browser-mode": lambda: a.browser_mode(ctx),
            "/api/assistant": lambda: asst.state(ctx),
            "/api/assistant-aliases": lambda: asst.aliases(ctx)}


def _post_routes(ctx: Ctx, body: dict):
    from kafa.screen import actions as a
    from kafa.screen import assistant_actions as asst
    heavy = {"/api/save": lambda: save_changes(ctx, body.get("changes") or []),
             "/api/prepare": lambda: run_prepare(ctx, client=body.get("client", "")),
             "/api/trash-restore": lambda: a.trash_restore(ctx, body.get("id", ""), bool(body.get("replace")), merge=bool(body.get("merge")),
                                                          as_reference=bool(body.get("reference")), as_upload=bool(body.get("upload")),
                                                          same_ok=bool(body.get("same"))),
             "/api/finish": lambda: run_finish(ctx, client=body.get("client", ""), reviewed=body.get("reviewed"),
                                               period=body.get("period", "")),
             "/api/survey-template": lambda: a.survey_template(ctx),
             "/api/import-survey": lambda: a.import_survey(ctx, body.get("filename", ""), body.get("data", ""), bool(body.get("preview")),
                                                           restaurant=[str(x) for x in (body.get("restaurant") or []) if isinstance(x, str)],
                                                           into=body.get("into") if isinstance(body.get("into"), dict) else None,
                                                           separate=[str(x) for x in (body.get("separate") or []) if isinstance(x, str)],
                                                           trash=body.get("trash") if isinstance(body.get("trash"), dict) else None),
             "/api/personal-card": lambda: a.personal_card_add(ctx, body.get("client", ""), body.get("filename", ""), body.get("data", ""),
                                                               preview=bool(body.get("preview")), force=bool(body.get("force"))),
             "/api/wehago-clients-preview": lambda: a.wehago_clients_preview(ctx, body.get("filename", ""), body.get("data", "")),
             "/api/wehago-clients-import": lambda: a.wehago_clients_import(ctx, body.get("filename", ""), body.get("data", ""),
                                                                         add_new=bool(body.get("add_new", True)),
                                                                         include_closed=bool(body.get("include_closed")),
                                                                         same_ok=body.get("same_ok") or []),
             "/api/discard-sheet": lambda: a.discard_sheet(ctx, body.get("client", "")),
             "/api/client-rename": lambda: a.rename_client(ctx, body.get("client", ""), body.get("new", "")),
             "/api/client-merge": lambda: a.merge_clients(ctx, body.get("drop", ""), body.get("keep", ""), type_ok=body.get("type_ok") is True,
                                                        same_ok=body.get("same_ok") is True),
             "/api/claude-auto": lambda: run_prepare(ctx, auto=True),
             "/api/update-apply": lambda: a.update_apply(ctx),
             # 여러 달이 한 업로드본으로 묶인 것 되돌리기 — 받은자료 · 중복 기록 · 처리 이력을 바꾸니 잠금 안에서
             "/api/undo-upload": lambda: a.undo_upload(ctx, body.get("client", ""), body.get("period", ""), body.get("name", "")),
             # 이미 넣은 여러 달 파일 나누기 — 전표 검토 · 파일을 함께 바꾸니 처리하기 · 업로드본 만들기와 겹치지 않게(잠금)
             "/api/split-file": lambda: a.split_waiting(ctx, body.get("client", ""), body.get("filename", ""),
                                                        months=body.get("months"), period=body.get("period", ""))}
    light = {"/api/grid-intent": lambda: a.grid_intent(ctx, body.get("client", ""), body.get("period", ""), body.get("purpose", "")),
             "/api/wehago-guide": lambda: a.wehago_guide(ctx, body.get("client", ""), body.get("period", ""), body.get("text", "")),
             "/api/bookmarklet-open": lambda: a.open_bookmarklet_page(ctx),
             "/api/extensions-open": lambda: a.open_extensions_page(ctx),
             "/api/folder": lambda: a.add_client_folder(ctx, body.get("client", "")),
             "/api/upload": lambda: a.save_upload(ctx, body.get("client", ""), body.get("filename", ""),
                                                  body.get("data", ""), force=bool(body.get("force")),
                                                  months=body.get("months"), period=body.get("period", "")),
             "/api/remove-file": lambda: a.remove_waiting(ctx, body.get("client", ""), body.get("filename", ""),
                                                      preview=bool(body.get("preview")), reviewed=body.get("reviewed")),
             "/api/remove-all-files": lambda: a.remove_all_waiting(ctx, body.get("client", ""), preview=bool(body.get("preview")),
                                                              reviewed=body.get("reviewed")),
             "/api/remove-upload": lambda: a.remove_upload(ctx, body.get("client", ""), body.get("period", ""),
                                                          body.get("name", "")),
             "/api/remove-client": lambda: a.remove_client(ctx, body.get("client", ""), reviewed=body.get("reviewed")),
             "/api/remove-clients": lambda: a.remove_clients(ctx, body.get("clients") or [], reviewed=body.get("reviewed")),
             "/api/import-undo": lambda: a.import_undo(ctx, preview=body.get("preview") is True, include=body.get("include") or []),
             "/api/client-save": lambda: a.client_save(ctx, body.get("client", ""), body.get("fields") or {}, rematch=True),
             "/api/client-accounts-preview": lambda: a.client_accounts_preview(ctx, body.get("client", ""), body.get("filename", ""), body.get("data", "")),
             "/api/client-accounts-import": lambda: a.client_accounts_import(ctx, body.get("client", ""), body.get("filename", ""),
                                                                            body.get("data", "")),
             "/api/client-accounts-add": lambda: a.client_accounts_add(ctx, body.get("client", ""), body.get("name", ""),
                                                                      body.get("code", ""), bool(body.get("force"))),
             "/api/client-accounts-remove": lambda: a.client_accounts_remove_custom(ctx, body.get("client", ""), body.get("name", "")),
             "/api/client-accounts-reset": lambda: a.client_accounts_reset(ctx, body.get("client", "")),
             "/api/wehago-acc-url": lambda: a.wehago_acc_url_save(ctx, body.get("client", ""), body.get("url", "")),
             "/api/payroll-person-save": lambda: a.payroll_person_save(ctx, body.get("client", ""), body.get("code", ""),
                                                                      body.get("name", ""), body.get("account"),
                                                                      body.get("note", ""), body.get("old_code"), body.get("force", False)),
             "/api/payroll-person-remove": lambda: a.payroll_person_remove(ctx, body.get("client", ""), body.get("code", "")),
             "/api/payroll-employer": lambda: a.payroll_employer(ctx, body.get("client", ""), body.get("start", ""), body.get("end", "")),
             "/api/payroll-journal-read": lambda: a.payroll_journal_read(ctx, body.get("client", ""), body.get("month", ""), body.get("text", "")),
             "/api/payroll-recon-save": lambda: a.payroll_recon_save(ctx, body.get("client", ""), body.get("month", ""),
                                                                    body.get("values") or {}),
             "/api/payroll-period-save": lambda: a.payroll_period_save(ctx, body.get("client", ""), body.get("start", ""),
                                                                      body.get("end", ""), body.get("values") or {}),
             "/api/pg-open-site": lambda: a.pg_open_site(ctx, body.get("site", "")),
             "/api/office": lambda: a.office_save(ctx, body.get("name", "")),
             "/api/wehago-grid-put": lambda: a.wehago_grid_put(ctx, body.get("filename", ""), body.get("data", "")),
             "/api/compare-after": lambda: a.compare_after(ctx, body.get("client", ""), body.get("period", ""), body.get("filename", ""), body.get("data", "")),
             "/api/grid-discard": lambda: __import__("kafa.screen.grid_inbox", fromlist=["discard"]).discard(ctx, body.get("id", "")),
             "/api/grid-assign": lambda: __import__("kafa.screen.grid_inbox", fromlist=["assign"]).assign(ctx, body.get("id", ""), body.get("client", "")),
             "/api/grid-push": lambda: __import__("kafa.screen.grid_inbox", fromlist=["take_push"]).take_push(ctx, body.get("text", ""), body.get("client", "")),
             "/api/pg-answer-parse": lambda: a.pg_answer_parse(ctx, body.get("client", ""), body.get("text", "")),
             "/api/pg-answer-add": lambda: a.pg_answer_add(ctx, body.get("client", ""), body.get("items") or []),
             # 앱 주문내역 넣기 — 맞춰 보기는 저장하지 않는다(받은 파일은 임시로만), 적기는 받은 답과 같은 곳에(2026-12-24)
             "/api/pg-orders-preview": lambda: a.pg_orders_preview(ctx, body.get("client", ""), body.get("filename", ""),
                                                                   body.get("data", ""), body.get("text", "")),
             "/api/pg-orders-apply": lambda: a.pg_orders_apply(ctx, body.get("client", ""), body.get("items") or []),
             "/api/pg-approval": lambda: a.pg_approval_save(ctx, body.get("key", ""), body.get("approval", "")),
             "/api/pg-answers-import": lambda: a.pg_answers_import(ctx, body.get("filename", ""), body.get("data", ""),
                                                                   body.get("client", "")),
             "/api/pg-request-export": lambda: a.pg_request_export(ctx, body.get("client", ""), bool(body.get("all"))),
             "/api/reviewed": lambda: a.reviewed_update(ctx, body.get("put"), body.get("drop"), body.get("migrate")),
             "/api/progress-mark": lambda: a.progress_mark(ctx, body.get("client", ""), body.get("period", ""),
                                                          bool(body.get("on")), body.get("names"), bool(body.get("all")),
                                                          body.get("left") or 0),
             "/api/client-prompt": lambda: a.client_prompt_save(ctx, body.get("client", ""), body.get("prompt", "")),
             "/api/client-info-save": lambda: a.client_info_save(ctx, body.get("client", ""), body.get("client_type"),
                                                                body.get("fields") or {}),
             "/api/client-add": lambda: a.client_save(ctx, body.get("client", ""), body.get("fields") or {}, new=True),
             "/api/pg-file-remove": lambda: a.pg_file_remove(ctx),
             "/api/open": lambda: a.open_folder(ctx, body.get("what", ""), body.get("client", ""), body.get("period", "")),
             "/api/open-link": lambda: a.open_link(ctx, body.get("what", "")),
             "/api/claude-answer": lambda: a.save_claude_answer(ctx, body.get("text", "")),
             "/api/claude-key-save": lambda: a.claude_key_save(ctx, body.get("key", ""), bool(body.get("test"))),
             "/api/claude-key-remove": lambda: a.claude_key_remove(ctx),
             "/api/claude-key-test": lambda: a.claude_key_test(ctx),
             "/api/update-check": lambda: a.update_check(ctx),
             "/api/restart": lambda: a.restart_app(ctx),
             "/api/pg-start": lambda: a.pg_start(ctx, body.get("keys")),
             "/api/pg-stop": lambda: a.pg_stop(ctx),
             "/api/pg-file-load": lambda: a.pg_file_load(ctx, body.get("filename", ""), body.get("data", ""),
                                                          body.get("client", "")),
             "/api/pg-file-start": lambda: a.pg_file_start(ctx, body.get("client", ""), body.get("number", "")),
             "/api/pg-file-export": lambda: a.pg_file_export(ctx),
             "/api/pg-file-reopen": lambda: a.pg_file_reopen(ctx, body.get("name", "")),
             "/api/pg-one-start": lambda: a.pg_one_start(ctx, body.get("site", ""), body.get("date", ""),
                                                        body.get("amount", 0), body.get("client", ""),
                                                        body.get("card_index"), body.get("number", ""),
                                                        body.get("approval", "")),
             "/api/card-add-many": lambda: a.card_add_many(ctx, body.get("client", ""), body.get("text", "")),
             "/api/card-import": lambda: a.card_import(ctx, body.get("client", ""), body.get("filename", ""), body.get("data", "")),
             "/api/basics-import": lambda: a.basics_import(ctx, body.get("client", ""), body.get("files") or []),
             "/api/basics-push": lambda: a.basics_push(ctx, body.get("client", ""), body.get("sheets") or [], body.get("company") or {}),
             "/api/collect-start": lambda: a.collect_start(ctx, body.get("clients"), body.get("parts"), body.get("month", ""),
                                                           force=bool(body.get("force"))),
             "/api/collect-record": lambda: a.collect_record(ctx, body.get("client", ""), force=bool(body.get("force"))),
             "/api/wehago-open": lambda: a.wehago_open(ctx, force=bool(body.get("force"))),
             "/api/browser-mode": lambda: a.browser_mode_set(ctx, bool(body.get("on"))),
             "/api/collect-stop": lambda: a.collect_stop(ctx),
             "/api/card-add": lambda: a.card_add(ctx, body.get("client", ""), body.get("number", ""),
                                                 body.get("label", "")),
             "/api/card-remove": lambda: a.card_remove(ctx, body.get("client", ""), body.get("index", -1)),
             "/api/card-copy": lambda: a.card_copy(ctx, body.get("client", ""), body.get("index", -1)),   # 이 PC 클립보드로만(화면은 가림)
             # 업무 비서 — 묻기는 AI 를 기다리는 동안 다른 작업을 막지 않게 가벼운 쪽(대화마다 따로 잠금)
             "/api/assistant-ask": lambda: asst.ask(ctx, body.get("text", ""), body.get("attach", ""), body.get("attach_kind", "photo"),
                                                    body.get("keep") or [], body.get("fixes") or [], body.get("helper"), body.get("shown") or ""),
             "/api/assistant-photo": lambda: asst.photo(ctx, body.get("filename", ""), body.get("data", "")),
             "/api/assistant-file": lambda: asst.file(ctx, body.get("filename", ""), body.get("data", "")),   # 알아보기만(바꾸지 않음)
             # 파일 넣기 3단계 — 가린 요약(보낼 글은 화면이 먼저 보인다) · 칸 대응 묻기 · 이 PC 에서 바꾸기 · 기억 지우기
             "/api/assistant-file-summary": lambda: asst.file_summary(ctx, body.get("filename", ""), body.get("data", ""),
                                                                      samples=body.get("samples", True) is not False),
             "/api/assistant-file-map": lambda: asst.file_map(ctx, body.get("text", ""), body.get("target", "statement"),
                                                              body.get("request", ""), body.get("width", 0), body.get("labels") or {}),
             "/api/assistant-file-convert": lambda: asst.file_convert(ctx, body.get("filename", ""), body.get("data", ""),
                                                                      body.get("mapping") or {}, remember=body.get("remember", True) is not False),
             "/api/assistant-file-forget": lambda: asst.file_forget(ctx, body.get("sig", "")),
             "/api/assistant-confirm": lambda: asst.confirm(ctx, body.get("id", ""), body.get("ok", True) is not False),
             "/api/assistant-mentions": lambda: asst.mentions(ctx, body.get("text", "")),
             "/api/assistant-note": lambda: asst.note(ctx, body.get("id", ""), body.get("text", "")),
             "/api/assistant-alias-remove": lambda: asst.alias_remove(ctx, body.get("word", "")),
             "/api/assistant-alias": lambda: asst.alias(ctx, body.get("word", ""), body.get("client", ""), bool(body.get("undo"))),
             "/api/assistant-reset": lambda: asst.reset(ctx),
             "/api/assistant-login": lambda: asst.login(ctx),
             "/api/assistant-check": lambda: asst.check(ctx),
             "/api/schedule-add-event": lambda: asst.add_event(ctx, body.get("fields") or {}),
             "/api/schedule-update-event": lambda: asst.update_event(ctx, body.get("id", ""), body.get("fields") or {}),
             "/api/schedule-add-run": lambda: asst.add_run(ctx, body.get("fields") or {}),
             "/api/schedule-update-run": lambda: asst.update_run(ctx, body.get("id", ""), body.get("fields") or {}),
             "/api/schedule-remove": lambda: asst.remove(ctx, body.get("kind", ""), body.get("id", "")),
             "/api/schedule-toggle": lambda: asst.toggle_run(ctx, body.get("id", ""), bool(body.get("enabled"))),
             "/api/schedule-run-now": lambda: asst.run_now(ctx, body.get("id", ""))}
    return heavy, light


def _removed_clients_line(names) -> str:
    """'담당자가 수임처 다온인쇄를 휴지통으로 옮겼습니다' — 여러 곳이면 이름을 셋까지(이름은 보낼 때 이 대화 번호로 가린다)."""
    names = [str(n) for n in (names if isinstance(names, (list, tuple)) else []) if str(n).strip()]
    if not names:
        return ""
    if len(names) == 1:
        return f"담당자가 수임처 {names[0]}{_josa(names[0], '을')} 휴지통으로 옮겼습니다"
    head = ", ".join(names[:3]) + (f" 외 {len(names) - 3}곳" if len(names) > 3 else "")
    return f"담당자가 수임처 {len(names)}곳({head})을 휴지통으로 옮겼습니다"


def _screen_note(ctx: Ctx, path: str, body: dict, data: dict) -> None:
    """담당자가 화면에서 직접 한 일 가운데 업무 비서가 알아야 할 것을 대화에 한 줄로(다음 질문에 가려서 함께 간다) — 전표 검토를 지운 것을
    몰라 '왜 비었는지 알 수 없다'고 했다(써 보기 점검). 대화가 없으면 하지 않는다."""
    conv = getattr(ctx, "assistant", None)
    if conv is None:
        return
    client = str(body.get("client") or "")
    line = {"/api/discard-sheet": (f"담당자가 {client} 전표 검토 건을 지웠습니다(다른 수임처는 그대로 · 받은 파일도 그대로)" if client
                                   else "담당자가 전표 검토를 지웠습니다(받은 파일은 그대로 — 처리하기를 하면 다시 만듭니다)"),
            "/api/trash-restore": _restore_line(data) if data.get("ok") else "",   # 같은 이름을 묻고 멈춘 것(ask_merge)은 되살린 것이 아니다(검토 후속)
            # 말투를 하나로 — '넣은 파일 1개' · 지운 수임처 이름(일곱 번째 써 보기 낮음). 파일 이름은 적지 않는다 — 이 줄은 비서에게 가고
            # 알려진 이름만 가린다. 파일 이름에 사람 이름 · 카드 번호가 들 수 있다(열 번째 써 보기 중간 반박 검토). 함께 옮긴 전표 검토 건 수만
            "/api/remove-file": "" if data.get("preview") else (f"담당자가 {client + ' ' if client else ''}넣은 파일 1개를 휴지통으로 옮겼습니다"
                                                               + (f"(전표 검토 {data.get('sheet_rows')}건도 함께)" if data.get("sheet_rows") else "")),
            "/api/remove-upload": f"담당자가 {client + ' ' if client else ''}업로드본을 휴지통으로 옮겼습니다",
            # 수임처 삭제 · 넣은 파일 전체 삭제도 남긴다 — 되살리기만 세 번 남아 무엇을 지웠는지 몰랐다(여섯 번째 써 보기 낮음)
            "/api/remove-all-files": ("" if data.get("preview") or not data.get("ok")
                                      else f"담당자가 {client or '받은'} 넣은 파일 {data.get('removed', 0)}개를 휴지통으로 옮겼습니다"),
            # 지운 수임처 이름은 지금 목록에 없어 보낼 때 가리지 못한다 — 아래에서 이 대화의 번호를 먼저 매겨 둔다(검토 뒤: 높음)
            "/api/remove-client": (f"담당자가 수임처 {client}{_josa(client, '을')} 휴지통으로 옮겼습니다" if data.get("ok") else ""),
            "/api/remove-clients": (_removed_clients_line(data.get("removed") if isinstance(data.get("removed"), list) else body.get("clients") or [])
                                    if data.get("ok") and path == "/api/remove-clients" else ""),
            # 합치기 · 조사표 가져오기 되돌리기 · 업로드본 되돌리기도 같은 꼴로(여덟 번째 써 보기 낮음: 남지 않았다)
            "/api/client-merge": (f"담당자가 {data.get('drop') or body.get('drop')}{_josa(str(data.get('drop') or body.get('drop') or ''), '을')} "
                                  f"{data.get('keep') or body.get('keep')}{_josa(str(data.get('keep') or body.get('keep') or ''), '으로')} 합쳤습니다"
                                  if data.get("ok") else ""),
            "/api/import-undo": ("" if data.get("preview") else
                                 ("담당자가 가져오기를 되돌렸습니다" + (f" — 새로 더했던 {data.get('removed')}곳을 휴지통으로"
                                                               + (f"({', '.join(data.get('removed_names') or [])})" if data.get("removed_names") else "")
                                                               if data.get("removed") else "")
                                  if data.get("ok") else "")),
            # 올림 표시 · 이름 바꾸기 · 새 수임처도 같은 꼴로(아홉 번째 써 보기 낮음: 남지 않았다)
            "/api/progress-mark": _mark_line(client, body, data) if data.get("ok") and client else "",
            "/api/client-rename": (f"담당자가 '{client}'{_josa(client, '을')} '{body.get('new')}'{_josa(str(body.get('new') or ''), '으로')} 바꿨습니다"
                                   if data.get("ok") and body.get("new") else ""),
            "/api/client-add": (f"담당자가 새 수임처 {client}{_josa(client, '을')} 추가했습니다" if data.get("ok") and client else ""),
            "/api/undo-upload": (f"담당자가 {client} {_ym(str(body.get('period') or ''))} 업로드본을 되돌렸습니다(휴지통 — 전표 검토에서 다시 고릅니다)"
                                 if data.get("ok") else ""),
            "/api/finish": (f"담당자가 {client or '모든 수임처'} 업로드본을 만들었습니다{_finish_what(data)}" if data.get("ok")
                            else f"담당자가 {client or '모든 수임처'} 업로드본 만들기를 눌렀지만 만들지 못했습니다(화면 알림의 까닭)"),
            **_more_lines(client, body, data)}.get(path)
    if line:
        line = _safe_line(line)
    if line:
        try:
            # 줄에 들어간 수임처 이름(지운 것 · 휴지통에서 되살린 곳 포함)에 이 대화의 번호를 매겨 둔다 — 번호표에 있으면 목록에서
            # 빠진 뒤에도 옛 이름으로 가린다. 대화에는 이름 그대로 두고 보낼 때마다 가리는 틀은 그대로(여섯 번째 써 보기 검토 뒤).
            # 카드 등록의 added 는 가린 카드번호 목록이다 — 수임처 번호를 매기지 않는다(열 번째 써 보기 중간 반박 검토)
            added = [] if path in _CARD_ROUTES else [str(x) for x in (data.get("added") if isinstance(data.get("added"), list) else [])]
            for who in [client, str(data.get("client") or ""), str(body.get("drop") or ""), str(body.get("keep") or ""), str(body.get("new") or "")] \
                    + added + [str(x) for x in (body.get("clients") or [])] + [str(x) for x in (data.get("removed") if isinstance(data.get("removed"), list) else [])]:
                if who.strip():
                    conv.hold(who)
        except Exception:  # noqa: BLE001
            line = ""                                      # 번호를 못 매기면 이름이 그대로 나갈 수 있다 — 줄을 남기지 않는다
    if line:
        try:
            from datetime import datetime
            settled = False
            if path == "/api/finish" and data.get("ok"):   # 열어 둔 '업로드본 만들기' 카드를 결과로(두 번째 써 보기 — '끝남'이 창만 연 것이었다)
                for p in conv.proposals.values():
                    # 누른 카드(창을 연 것)만 — 누르지 않은 카드까지 닫으면 직접 만든 것도 '직접 하신 일'이 사라졌다(검토 후속)
                    who = str(p.args.get("client") or "")
                    if p.tool == "propose_finish" and (not client or who == client) and p.done and not p.refused:
                        what = _finish_what(data, who)
                        if not what and not client:
                            continue                       # 모두 만들기에서 그 수임처 몫이 없으면 그대로
                        p.done, p.refused = f"업로드본을 만들었습니다{what}({datetime.now().strftime('%H:%M')})", True
                        settled = True
                        for t in conv.turns:
                            for d in t.get("proposals") or []:
                                if d.get("id") == p.id:
                                    d["done"], d["failed"] = p.done, False
            # 카드로 시작한 일이면 '직접 하신 일' 줄을 또 붙이지 않는다 — 카드 결과에 이미 있다(세 번째 써 보기). 비서에게는 남긴다
            # 같은 일은 한 번만 — 바로 앞 줄이 같은 '직접 하신 일'이고 몇 초 안이면(한 번 누른 것이 두 번 옴) 붙이지 않는다(여덟 번째 써 보기 낮음:
            # '업로드본을 만들었습니다'가 두 번). 대화 어디든 같은 줄이면 버려 정말 다시 한 일이 빠졌다 — 바로 앞 줄 · 시간 창만(검토 뒤 고침)
            from kafa.assistant import settings as assistant_settings
            now = time.time()
            prev = conv.turns[-1] if conv.turns else None
            window = assistant_settings(ctx.config_dir)["note_repeat_seconds"]
            repeat = (prev is not None and prev.get("role") == "note" and prev.get("human") and prev.get("text") == line
                      and now - float(prev.get("at") or 0) <= window)
            if not (repeat and not settled):
                conv.turns.append({"role": "note", "text": line, "human": True, "at": now, **({"card": True} if settled else {})})
        except Exception:  # noqa: BLE001
            pass


_CARD_ROUTES = ("/api/card-add-many", "/api/card-import")
# 직접 하신 일 줄에서 뺄 파일 이름 — '…xls' 처럼 따옴표 안 파일 이름(받은 파일 · 업로드본 · 자료요청서). 이름에 사람 · 상호가 들 수 있다
_FILE_NAME_IN_LINE = re.compile(r"\s*'[^'\n]{1,200}\.(?:xlsx|xlsm|xls|csv|pdf|png|jpe?g|gif|bmp|tiff?|heic|webp|txt|json|zip|hwp|docx?)'", re.IGNORECASE)


_BARE_FILE_NAME = re.compile(r"\.(?:xlsx|xlsm|xls|csv|pdf|png|jpe?g|gif|bmp|tiff?|heic|webp|txt|json|zip|hwp|docx?)(?![A-Za-z0-9])", re.IGNORECASE)


def _safe_line(line: str) -> str:
    """직접 하신 일 한 줄을 비서에게 보내도 되게 — 따옴표 안 파일 이름은 빼고, 번호 덩어리(카드 · 사업자번호)는 # 로.
    수임처 · 거래처 이름은 보낼 때 이 대화 번호 · (상호)로 따로 가린다(열 번째 써 보기 중간 반박 검토)."""
    from kafa.security import mask_numbers
    return mask_numbers(_FILE_NAME_IN_LINE.sub("", str(line or "")))


def _mark_line(client: str, body: dict, data: dict) -> str:
    """'위하고에 올림' · '끝(위하고에서 처리)' 표시를 가려 적는다(열 번째 써 보기 중간: 끝 표시도 '올림'으로, 풀 때도 늘 '올림'으로 적었다).
    한 파일만 표시 · 풀기는 파일 수만 — 파일 이름은 비서에게 보내지 않는다(반박 검토)."""
    period = _ym(str(body.get("period") or ""))
    names = [str(n) for n in (body.get("names") or []) if str(n).strip()]
    ups = int(data.get("month_uploads") or 0)
    if names:
        # 파일 이름은 비서에게 보내지 않는다(반박 검토) — 수만, 상태 이름은 '위하고에 올림' 하나로(열 번째 써 보기 낮음)
        what = f"업로드본 {len(names)}개"
        return (f"담당자가 {client} {period} {what}{_josa(what, '을')} '위하고에 올림'으로 표시했습니다" if body.get("on")
                else f"담당자가 {client} {period} {what}의 '위하고에 올림' 표시를 풀었습니다")
    if body.get("on"):
        return (f"담당자가 {client} {period}{_josa(period, '을')} 위하고에 올림으로 표시했습니다" + (f"(업로드본 {ups}개)" if ups > 1 else "")
                if ups else f"담당자가 {client} {period}{_josa(period, '을')} '끝(위하고에서 처리)'으로 표시했습니다")
    return (f"담당자가 {client} {period}의 '위하고에 올림' 표시를 풀었습니다" if ups
            else f"담당자가 {client} {period}의 끝 표시를 풀었습니다")


def _restore_line(data: dict) -> str:
    """휴지통 되살리기 — 합쳐 되살림 · 참고용 되살림을 가려서(열 번째 써 보기 중간: 모두 '되살렸습니다')."""
    what = _FILE_NAME_IN_LINE.sub("", str(data.get("what") or "")).strip()   # 파일 이름은 빼고 무엇인지만(반박 검토)
    who = str(data.get("client") or "")
    if data.get("merged") and who:
        return f"담당자가 휴지통의 {who}{_josa(who, '을')} 지금 {who}에 합쳐 되살렸습니다"
    if data.get("reference"):
        return f"담당자가 {what or '업로드본'}{_josa(what or '업로드본', '을')} 참고용으로 되살렸습니다(올리지 않을 파일)"
    say = _FILE_NAME_IN_LINE.sub("", str(data.get("say") or "")).strip()
    if say and not _BARE_FILE_NAME.search(say):          # 따옴표 없는 파일 이름이 든 말(받은 파일 되살림)은 쓰지 않는다 — 이름에 사람 · 상호가 들 수 있다                                                # '가나상사 2026년 11월분 업로드본을 되살렸습니다 — 검토 리포트 2개도 함께'(열한 번째 써 보기 낮음:
        return f"담당자가 휴지통에서 {say}"              # '업로드본(함께 지운 2개 포함)'이 업로드본 3개처럼 읽혔다)
    return f"담당자가 휴지통에서 {what}{_josa(what, '을')} 되살렸습니다" if what else "담당자가 휴지통에서 되살렸습니다"


def _more_lines(client: str, body: dict, data: dict) -> dict:
    """빠져 있던 직접 하신 일(열 번째 써 보기 중간) — 같은 꼴 '담당자가 …했습니다'. 카드번호 · 키 · 사람 이름 같은 값은 적지 않는다."""
    ok = bool(data.get("ok"))
    def n(k):
        try:
            return int(data.get(k) or 0)
        except (TypeError, ValueError):
            return len(data.get(k) or []) if isinstance(data.get(k), list) else 0
    new_n, chg_n = len(data.get("new_names") or []), len(data.get("changed_names") or [])
    survey = (f"담당자가 조사표에서 {new_n}곳을 새로 넣고 {chg_n}곳을 바꿨습니다" if new_n and chg_n
              else f"담당자가 조사표에서 {new_n}곳을 새로 넣었습니다" if new_n
              else f"담당자가 조사표에서 {chg_n}곳을 바꿨습니다" if chg_n else "담당자가 조사표를 가져왔습니다(바뀐 곳 없음)")
    acc = data.get("name") or body.get("name") or ""
    code = data.get("code") or body.get("code") or ""
    sch = str(data.get("phrase") or data.get("text") or "")
    return {
        "/api/import-survey": survey if ok and not data.get("preview") else "",
        "/api/client-accounts-add": (f"담당자가 {client}에 '{acc}({code})' 계정을 추가했습니다" if ok and acc else ""),
        "/api/client-accounts-import": (f"담당자가 {client} 계정표를 가져왔습니다(계정 {n('count')}개)" if ok and client else ""),
        "/api/client-accounts-remove": (f"담당자가 {client} 계정표에서 '{body.get('name')}' 계정을 지웠습니다" if ok and body.get("name") else ""),
        "/api/payroll-person-save": (f"담당자가 {client} 사원 급여 계정을 저장했습니다" if ok and client else ""),
        "/api/payroll-person-remove": (f"담당자가 {client} 사원 한 명을 지웠습니다" if ok and client else ""),
        "/api/client-info-save": (f"담당자가 {client} 기본 정보를 저장했습니다" if ok and client else ""),
        "/api/card-add": (f"담당자가 {client}에 카드 1장을 등록했습니다" if ok and client else ""),
        "/api/card-add-many": (f"담당자가 {client}에 카드 {n('added')}장을 등록했습니다" if ok and client and n("added") else ""),
        "/api/card-import": (f"담당자가 {client}에 카드 {n('added')}장을 등록했습니다" if ok and client and n("added") else ""),
        "/api/card-remove": (f"담당자가 {client} 카드 1장을 지웠습니다" if ok and client else ""),
        "/api/payroll-recon-save": (f"담당자가 {client} {_ym(str(body.get('month') or ''))} 급여 맞추기를 저장했습니다" if ok and client else ""),
        "/api/payroll-period-save": (f"담당자가 {client} 반기 급여 맞추기를 저장했습니다" if ok and client else ""),
        "/api/payroll-employer": (f"담당자가 {client} 4대보험 회사분 전표 엑셀을 만들었습니다" if ok and client else ""),
        "/api/claude-key-save": ("담당자가 AI 키를 이 PC에 등록했습니다" if ok else ""),
        "/api/claude-key-remove": ("담당자가 AI 키를 이 PC에서 지웠습니다" if ok else ""),
        # 빈 이름은 지우기다(office.save_name('') — 반박 검토: 지웠는데 '저장했습니다')
        "/api/office": (("담당자가 사무실 이름을 저장했습니다" if str(body.get("name") or "").strip() else "담당자가 사무실 이름을 지웠습니다")
                        if ok and data.get("changed", True) else ""),   # 같은 이름을 다시 저장하면 남기지 않는다(열한 번째 써 보기 낮음)
        # 기억한 이름(별칭) 자체는 적지 않는다 — 지운 뒤에는 보낼 때 가리지 못한다. 어느 수임처를 부르던 말인지는 적는다(수임처 이름은 대화 번호로 가림)
        "/api/assistant-alias-remove": ((f"담당자가 {data['client_of']}{_josa(str(data['client_of']), '을')} 부르던 기억한 이름 하나를 지웠습니다"
                                         if data.get("client_of") else "담당자가 기억한 이름 하나를 지웠습니다") if ok else ""),
        # 처리하기 · 파일 넣기 · 수임처 답 · 주문내역 · 찾은 가게 · 승인번호도 남긴다(열한 번째 써 보기 낮음: 기록에 없어 비서가 몰랐다)
        # 이 표는 길마다 다 만든다 — 다른 길의 값 모양(files 가 수 · attached 가 목록 …)에도 넘어지지 않게 _quiet 로(처리 중 문제가 났다)
        "/api/prepare": _quiet(_prepare_line, client, data),
        "/api/upload": _quiet(_upload_line, client, data),
        "/api/pg-answer-add": _quiet(_answer_line, client, data, "적었습니다"),
        "/api/pg-orders-apply": _quiet(_answer_line, client, data, "주문내역에서 적었습니다"),
        "/api/pg-answers-import": _quiet(_answer_line, str(data.get("client") or client), data, "답 엑셀에서 넣었습니다"),
        "/api/pg-approval": (("담당자가 대행사 건에 승인번호를 적었습니다" if str(body.get("approval") or "").strip() else "담당자가 대행사 건의 승인번호를 지웠습니다")
                             if ok else ""),
        "/api/assistant-alias": ("담당자가 기억한 이름 하나를 되돌렸습니다" if ok and body.get("undo") else ""),
        "/api/schedule-add-event": (f"담당자가 {sch} 일정을 넣었습니다" if ok and sch else ""),
        "/api/schedule-update-event": (f"담당자가 일정을 {sch}{_josa(sch, '으로')} 고쳤습니다" if ok and sch else ""),
        "/api/schedule-add-run": (f"담당자가 {sch} 예약을 넣었습니다" if ok and sch else ""),
        "/api/schedule-update-run": (f"담당자가 예약을 {sch}{_josa(sch, '으로')} 고쳤습니다" if ok and sch else ""),
        "/api/schedule-remove": (f"담당자가 {sch} {'예약' if body.get('kind') == 'run' else '일정'}을 지웠습니다" if ok and sch else ""),
    }


def _quiet(fn, *args) -> str:
    """직접 하신 일 한 줄 — 값 모양이 달라 못 만들면 빈 줄(그 일 자체는 막지 않는다)."""
    try:
        return fn(*args)
    except Exception:  # noqa: BLE001
        return ""


def _prepare_line(client: str, data: dict) -> str:
    """처리하기 — 건수와, 끝 표시를 푼 달(새 거래가 들어옴)을 함께."""
    if not data.get("ok") or data.get("held"):
        return ""
    who = str(data.get("client") or client or "")
    head = f"담당자가 {who + ' ' if who else ''}처리하기를 했습니다" + (f"(전표 검토 {int(data.get('rows') or 0)}건)" if data.get("rows") else "")
    rel = [f"{u.get('client')} {_ym(str(u.get('period') or ''))}" for u in (data.get("unmarked") or []) if isinstance(u, dict) and u.get("client")]
    if rel:
        head += f" — {', '.join(rel[:3])}의 끝 표시가 풀렸습니다(새 거래가 들어옴 — 다시 올려야 합니다)"
    return head


def _upload_line(client: str, data: dict) -> str:
    """파일 넣기 — 몇 개를 어느 달로(파일 이름은 적지 않는다)."""
    who = str(data.get("client") or client or "")
    if not data.get("ok") or not who:
        return ""
    files = data.get("files")
    n = len(files) if isinstance(files, list) and files else 1
    got = data.get("months")
    months = [str(m) for m in (list(got) if isinstance(got, (list, tuple, dict)) else []) if re.fullmatch(r"\d{4}-\d{2}", str(m))]
    when = f"({', '.join(f'{int(m[5:])}월분' for m in sorted(months)[:3])}{' …' if len(months) > 3 else ''})" if months else ""
    return f"담당자가 {who}에 받은 파일 {n}개를 넣었습니다{when}"


def _answer_line(client: str, data: dict, how: str) -> str:
    """수임처 답 · 주문내역 · 찾은 가게 — 몇 건을 적었는지 · 그중 바꾼 건 수(가게 · 상품 이름은 적지 않는다)."""
    if not data.get("ok") or not client:
        return ""
    n = int(data.get("attached") or data.get("filled") or 0)
    if not n:
        return ""
    line = f"담당자가 {client} 결제 {n}건의 산 곳 · 산 것을 {how}"
    chg = list(data.get("changed") or [])
    if chg:                                           # 바꾼 내용(가게 · 상품 이름)은 적지 않는다 — 비서에게 가는 줄이다. 건수만
        line += f"(전에 적은 것을 바꾼 건 {len(chg)}건)"
    return line


def _ym(period: str) -> str:
    return f"{period[:4]}년 {int(period[5:])}월분" if len(period) == 7 and period[4] == "-" and period[5:].isdigit() else period


def _josa(word: str, particle: str) -> str:
    from kafa.assistant import _josa as josa
    return josa(word, particle)


def _finish_what(data: dict, client: str = "") -> str:
    """업로드본 결과 — ' — 11월분 5건'(달 · 건수, 여러 달이면 달마다). client 를 주면 그 수임처 몫만(폴더 이름도). 결과가 없으면 ''."""
    from kafa.screen.actions import _client_dir_name
    by: dict[str, int] = {}
    for o in data.get("outcomes") or []:
        if client and str(o.get("client") or "") not in (client, _client_dir_name(client)):
            continue
        p = str(o.get("period") or "")
        by[p] = by.get(p, 0) + int(o.get("written") or 0)
    parts = [f"{int(p[5:])}월분 {n}건" if re.fullmatch(r"\d{4}-\d{2}", p) else f"{n}건" for p, n in sorted(by.items())]
    return (" — " + " · ".join(parts)) if parts else ""


def make_handler(ctx: Ctx):
    class Handler(BaseHTTPRequestHandler):
        server_version = "kafa-screen"

        def log_message(self, fmt, *args):      # 콘솔에 요청마다 찍지 않는다(거래처 이름이 없어도 시끄럽다)
            return

        def _host_ok(self) -> bool:
            host = (self.headers.get("Host") or "").split(":")[0]
            return host in ("127.0.0.1", "localhost")

        def _send(self, code: int, body: bytes, ctype: str):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy",
                             "default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                             "connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, data: dict):
            self._send(code, json.dumps(data, ensure_ascii=False).encode("utf-8"),
                       "application/json; charset=utf-8")

        def do_GET(self):
            if not self._host_ok():
                return self._json(403, {"error": "이 PC 에서만 열 수 있습니다."})
            url = urlsplit(self.path)
            if url.path in ("/", "/index.html"):
                return self._send(200, _page(), "text/html; charset=utf-8")
            if url.path.startswith("/fonts/"):      # 프로그램이 함께 주는 글꼴(Pretendard, OFL)만
                name = url.path[len("/fonts/"):]
                font = resources.files("kafa.screen").joinpath("fonts", name)
                if re.fullmatch(r"[A-Za-z0-9.\-]+\.woff2", name) and font.is_file():
                    return self._send(200, font.read_bytes(), "font/woff2")
                return self._json(404, {"error": "없는 글꼴입니다."})
            if url.path == "/favicon.ico":         # 창 · 작업 표시줄 아이콘(바탕화면 아이콘과 같은 모양)
                return self._send(200, resources.files("kafa.screen").joinpath("kafa.ico").read_bytes(),
                                  "image/x-icon")
            if url.path == "/bookmarklet":        # 즐겨찾기 단추 만들기 쪽(평소 Edge 에서 — 엔진과 칸 이름뿐, 실명 없음)
                try:
                    from kafa.screen.actions import bookmarklet_page
                    return self._send(200, bookmarklet_page(ctx).encode("utf-8"), "text/html; charset=utf-8")
                except Exception as e:  # noqa: BLE001
                    return self._json(400 if _known(e) else 500, _fail(ctx, e))
            if url.path == "/api/ping":            # 화면이 살아 있다는 신호 + 이미 떠 있는 프로그램 찾기
                ctx.last_ping = time.time()
                return self._json(200, {"app": APP_NAME, "base": str(ctx.base), "commit": (ctx.code_version or {}).get("commit", "")})
            route = _get_routes(ctx, parse_qs(url.query)).get(url.path)
            if route is None:
                return self._json(404, _missing(ctx))
            try:
                return self._json(200, route())
            except Exception as e:  # noqa: BLE001 — 화면에 그대로 보여 준다
                return self._json(400 if _known(e) else 500, _fail(ctx, e))

        def do_POST(self):
            if not self._host_ok() or self.headers.get(GUARD_HEADER) != "1":
                return self._json(403, {"error": "이 화면에서만 보낼 수 있습니다."})
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                n = 0
            if n > MAX_BODY:
                return self._json(413, {"error": "보낸 내용이 너무 큽니다."})
            try:
                body = json.loads(self.rfile.read(n) or b"{}") if n else {}
            except json.JSONDecodeError:
                return self._json(400, {"error": "보낸 내용을 읽지 못했습니다."})
            heavy, light = _post_routes(ctx, body)
            if self.path in light:
                try:
                    data = light[self.path]()
                    if isinstance(data, dict) and not data.get("errors"):
                        _screen_note(ctx, self.path, body, data)       # 파일 · 업로드본 지우기는 가벼운 길(검토 후속 — 알림이 빠졌다)
                    return self._json(200, data)
                except Exception as e:  # noqa: BLE001
                    return self._json(400, _fail(ctx, e))
            route = heavy.get(self.path)
            if route is None:
                return self._json(404, _missing(ctx))
            if not ctx.lock.acquire(blocking=False):
                return self._json(409, {"error": "다른 작업이 진행 중입니다. 끝난 뒤 다시 눌러 주세요."})
            try:
                data = route()
                if not data.get("errors"):
                    _screen_note(ctx, self.path, body, data)
                # 저장할 수 없는 값이 있으면 400(무엇이 틀렸는지 errors 에), 그 밖은 결과를 그대로
                return self._json(400 if data.get("errors") else 200, data)
            except Exception as e:  # noqa: BLE001
                return self._json(400, _fail(ctx, e))
            finally:
                ctx.lock.release()

    return Handler


def _stale(ctx: Ctx) -> bool:
    """디스크의 코드가 켜져 있는 프로그램보다 새것인가(업데이트 · git pull 뒤 다시 시작 안 함)."""
    if getattr(ctx.update_info, "state", "") == "updated":    # 이 프로그램이 업데이트를 받았다 — 먼저 불러온 모듈은 옛것
        return True
    try:
        from kafa.screen.actions import app_state
        return bool(app_state(ctx)["stale"])
    except Exception:  # noqa: BLE001
        return False


def _missing(ctx: Ctx) -> dict:
    """없는 주소 — 화면(디스크에서 읽는 app.html)은 새것인데 프로그램이 옛 코드라 새 주소를 모르는 것이면 stale(화면이 다시 시작한다)."""
    if _stale(ctx):
        return {"ok": False, "stale": True, "error": "kafa 가 새 버전으로 바뀌었는데 켜져 있는 프로그램은 옛 버전입니다 — 다시 시작합니다."}
    return {"error": "없는 주소입니다."}


def _fail(ctx: Ctx, e: Exception) -> dict:
    """오류 응답. 코드만 새것이고 프로그램은 옛것이면(ImportError 등은 대개 이것) 그렇게 알리고 stale 을 붙인다 — 화면이 다시 시작한다."""
    if not _known(e) and _stale(ctx):
        return {"ok": False, "stale": True,
                "error": "kafa 가 새 버전으로 바뀌었는데 켜져 있는 프로그램은 옛 버전입니다 — 다시 시작합니다."}
    out = {"ok": False, "error": _say(e)}
    if _known(e) and getattr(e, "why", None):              # 까닭 갈래(AI 키 등록 · 시험: key · permission · busy · network · server) — 화면이 제목 · 할 일을 고른다
        out["why"] = str(e.why)
    return out


def _known(e: Exception) -> bool:
    from kafa.assistant import AssistantError
    from kafa.desk import DeskError
    from kafa.schedule import ScheduleError
    from kafa.screen.actions import ActionError
    return isinstance(e, (ScreenError, DeskError, ActionError, AssistantError, ScheduleError))


def _say(e: Exception) -> str:
    """화면에 보일 말 — 알아듣는 말로. 영어 오류 이름은 로그에만 남긴다(2026-12-16 사용성 점검: 오류에 영어 · 개발 용어)."""
    if _known(e):
        return str(e)
    import logging
    import zipfile
    logging.getLogger("kafa.screen").error("예기치 못한 오류", exc_info=e)   # 이 PC 의 로그 파일에만
    if isinstance(e, PermissionError):
        return "파일이 다른 프로그램(엑셀 등)에서 열려 있어 쓰지 못했습니다. 그 파일을 닫고 다시 해 주세요."
    if isinstance(e, FileNotFoundError):
        return "파일을 찾지 못했습니다 — 지워졌거나 다른 곳으로 옮겨졌습니다. 화면을 다시 열어 보세요."
    if isinstance(e, zipfile.BadZipFile) or type(e).__name__ in ("InvalidFileException", "XLRDError"):
        return "엑셀로 열리지 않는 파일입니다 — 위하고에서 받은 엑셀이 맞는지 확인해 주세요."
    return "처리 중 문제가 생겼습니다. 화면을 사진으로 찍어 아드님께 보내 주세요(자세한 내용은 이 PC 의 기록에 남았습니다)."


class _Server(ThreadingHTTPServer):
    # Windows 의 SO_REUSEADDR 는 이미 쓰는 포트에 또 붙게 한다 — kafa 가 둘 뜨면 둘 다 8765 를 잡는다. 그곳에서는 끈다(둘째는 붙지 못하고 첫째의 창을 연다)
    allow_reuse_address = not sys.platform.startswith("win")


def make_server(base, *, port: int = 0, config_dir: str | None = None,
                opener=None) -> ThreadingHTTPServer:
    from kafa.desk import base_dir
    ctx = Ctx(base=base_dir(base), config_dir=config_dir, opener=opener)
    from kafa.update import version
    ctx.code_version = version()
    srv = _Server(("127.0.0.1", port), make_handler(ctx))
    ctx.port = srv.server_address[1]
    srv.daemon_threads = True
    srv.kafa_ctx = ctx
    return srv


def serve(base=None, *, port: int = 0, open_browser: bool = True,
          config_dir: str | None = None) -> None:
    srv = make_server(base, port=port, config_dir=config_dir)
    url = f"http://127.0.0.1:{srv.server_address[1]}/"
    print(f"전표 검토 화면: {url}")
    print("이 창을 닫으면 화면도 꺼집니다.")
    if open_browser:
        import webbrowser
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
