"""설정(YAML) 로더. 규칙·계정코드 매핑을 외부 파일에서 읽어 캐싱한다.

규칙/코드표는 코드에 하드코딩하지 않고 config/*.yaml 로 외부화한다(spec §4 Plan-first).
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

# 기본 config 디렉터리: 패키지 루트의 형제 디렉터리 config/
_DEFAULT_CONFIG_DIR = Path(__file__).resolve().parent.parent / "config"

# YAML 에서 미확정 자리표시자로 쓰는 문자열 (spec: TODO).
TODO = "TODO"

# 지금 처리 중인 수임처 — 있으면 계정표를 읽는 곳이 그 수임처 계정표(kafa/client_accounts.py)를 기본표에 겹친다.
# 스레드(화면 서버의 요청)마다 따로다.
_ACTIVE_CLIENT: ContextVar[str] = ContextVar("kafa_active_client", default="")


def set_active_client(client: str | None):
    return _ACTIVE_CLIENT.set(str(client or ""))


def reset_active_client(token) -> None:
    _ACTIVE_CLIENT.reset(token)


@contextmanager
def using_client(client: str | None):
    """이 안에서는 그 수임처 계정표로 — 계정명 → 코드, 대변 쪽 코드, 목록, 검사 모두."""
    token = set_active_client(client)
    try:
        yield
    finally:
        reset_active_client(token)


def _load_yaml(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    if not isinstance(data, dict):
        raise ValueError(f"설정 파일 형식 오류(딕셔너리 아님): {path}")
    return data


@lru_cache(maxsize=None)
def load_rules(config_dir: str | None = None) -> dict[str, Any]:
    """config/rules.yaml 로드."""
    base = Path(config_dir) if config_dir else _DEFAULT_CONFIG_DIR
    return _load_yaml(base / "rules.yaml")


def account_chart_key() -> tuple[str, Any]:
    """지금 쓰는 계정표의 열쇠(수임처, 계정표 파일 시각) — 계정표로 만든 것을 캐시할 때 함께 쓴다(수임처끼리 섞이지 않게)."""
    client = _ACTIVE_CLIENT.get()
    if not client:
        return "", None
    from kafa import client_accounts
    st = client_accounts.stamp(client)
    return (client, st) if st is not None else ("", None)


def load_account_codes(config_dir: str | None = None) -> dict[str, int]:
    """계정명 → 코드. 처리 중인 수임처(using_client)가 계정표를 가졌으면 기본표에 겹친 표."""
    base = _base_account_codes(config_dir)
    client = _ACTIVE_CLIENT.get()
    if not client:
        return base
    from kafa import client_accounts
    st = client_accounts.stamp(client)
    return base if st is None else _client_account_codes(config_dir, client, st)


@lru_cache(maxsize=None)
def _client_account_codes(config_dir: str | None, client: str, stamp) -> dict[str, int]:
    from kafa import client_accounts
    chart = client_accounts.load(client)
    return _base_account_codes(config_dir) if chart is None else client_accounts.overlay_codes(
        _base_account_codes(config_dir), chart)


@lru_cache(maxsize=None)
def _base_account_codes(config_dir: str | None = None) -> dict[str, int]:
    """config/account_codes.yaml 의 계정명→코드 매핑 로드(기본표 — 수임처 계정표 없이).

    업로드 양식 '계정과목(참고용)' 시트 파싱분이 있으면 io_wehago.account_sheet
    에서 머지해 사용한다(현재는 시트 미확보 → 검증분만).
    """
    base = Path(config_dir) if config_dir else _DEFAULT_CONFIG_DIR
    data = _load_yaml(base / "account_codes.yaml")
    mapping = {str(k): int(v) for k, v in data.get("account_name_to_code", {}).items()}

    # 1.7 (선택) rules.yaml 의 account_sheet_path 가 있으면 계정과목 시트를 머지.
    #     config 검증분이 우선(setdefault). 시트 형식 문제는 무시(검증분만 사용).
    sheet_path = load_rules(config_dir).get("account_sheet_path")
    if sheet_path and not is_todo(sheet_path):
        from kafa.io_wehago.account_sheet import parse_account_sheet  # 지연(순환 방지)
        try:
            for k, v in parse_account_sheet(sheet_path).items():
                mapping.setdefault(str(k), int(v))
        except Exception:  # noqa: BLE001 — 시트 파싱 실패가 매핑 로딩을 막지 않음
            pass
    return mapping


def local_clients_path() -> Path:
    """수임처 속성의 실제 저장소 — 레포 **밖**(기본 ~/.kafa/clients.yaml, 환경변수 KAFA_CLIENTS).

    수임처 실명이 들어가므로 git 이 추적하는 config/ 에 두지 않는다. 명령을 어느 폴더에서
    실행하든 같은 파일을 쓰고 읽는다.
    """
    import os
    return Path(os.environ.get("KAFA_CLIENTS") or "~/.kafa/clients.yaml").expanduser()


@lru_cache(maxsize=None)
def load_clients(config_dir: str | None = None) -> dict[str, Any]:
    """수임처 속성(개인/법인·직원 유무). 파일 없으면 기본값만.

    config_dir 를 주지 않으면 레포의 config/clients.yaml(기본값·예전에 적힌 값) 위에
    로컬 저장소(local_clients_path)를 덮어 읽는다. config_dir 를 주면 그 폴더만 본다(테스트).
    """
    base = Path(config_dir) if config_dir else _DEFAULT_CONFIG_DIR
    paths = [base / "clients.yaml"] + ([] if config_dir else [local_clients_path()])
    out: dict[str, Any] = {"defaults": {}, "clients": {}}
    for path in paths:
        if not path.exists():
            continue
        data = _load_yaml(path)
        out["defaults"].update(data.get("defaults") or {})
        for cid, prof in (data.get("clients") or {}).items():
            out["clients"].setdefault(cid, {}).update(prof or {})
    return out


def client_profile(client_id: str | None, config_dir: str | None = None) -> dict:
    """수임처 속성 조회(기본값 위에 개별 설정을 덮어씀).

    자료로는 알 수 없는 사실(직원 유무 등)이라 사람이 clients.yaml 에 적어야 한다.
    미등록 수임처는 기본값을 쓴다. 기본값에 `client_type_from_name` 이 켜져 있으면
    개인/법인만은 이름으로 정한다 — 법인 표기('(주)'·'주식회사' 등)가 있으면 법인, 없으면 개인
    (docs/domain_notes.md). 조사표·마스터에 적힌 값이 있으면 그것이 이긴다.
    """
    cfg = load_clients(config_dir)
    defaults = dict(cfg.get("defaults") or {})
    from_name = bool(defaults.pop("client_type_from_name", False))
    prof = {"client_type": "corporate", "has_employees": True}
    prof.update(defaults)
    if client_id:
        clients = cfg.get("clients") or {}
        own = clients.get(client_id)
        if own is None:                    # '(주)' 표기만 다른 이름에 적혀 있을 수 있다
            alias = same_client_by_name(client_id, clients)
            if alias is not None:
                own = {**(clients[alias] or {}), "matched_by": "name_variant"}
        if from_name and "client_type" not in (own or {}):
            prof["client_type"] = "corporate" if _has_corp_mark(client_id) else "individual"
            prof["client_type_by"] = "name"
        prof.update(own or {})
        if "has_employees" not in (own or {}):
            prof["has_employees_by"] = "default"   # 사람이 정하지 않은 직원 유무 — 화면이 '모름(기본 있음)'으로(처리는 기본값 그대로)
    return prof


_CORP_MARKS = ("(주)", "㈜", "주식회사", "(유)", "유한회사", "(사)", "사단법인")


def _has_corp_mark(name: str) -> bool:
    return any(m in (name or "") for m in _CORP_MARKS)


def client_name_core(name: str) -> str:
    """'(주)'·'주식회사' 같은 법인 표기와 공백·기호를 뗀 이름 — 표기만 다른 같은 수임처 찾기용."""
    import re
    s = name or ""
    for m in _CORP_MARKS:
        s = s.replace(m, "")
    return re.sub(r"[\s_()\[\]·.,-]+", "", s).lower()


def same_client_by_name(client_id: str, clients: dict) -> str | None:
    """client_id 와 법인 표기 모양만 다른 수임처 이름(딱 하나일 때만). 없거나 애매하면 None.

    '(주)가나' ↔ '주식회사 가나' ↔ '가나(주)' 처럼 **둘 다 법인 표기가 있거나 둘 다 없을 때만**
    잇는다. 법인 표기가 한쪽에만 있으면 다른 사업자다 — 이 사무실에는 개인사업자를 법인으로
    전환한 곳(개인은 폐업)과, 같은 이름으로 개인·법인이 둘 다 살아 있는 곳이 있다
    (담당자 확인 2026-11-26, docs/domain_notes.md). 그 밖에
    - 그 이름의 속성이 아예 없을 때만 부른다(마스터·조사표 어디에도 없는 폴더 — 표기 흔들림)
    - 후보가 둘 이상이면 고르지 않는다
    """
    core = client_name_core(client_id)
    if not core:
        return None
    marked = _has_corp_mark(client_id)
    cands = [k for k in clients if k != client_id and client_name_core(k) == core
             and _has_corp_mark(k) == marked]
    if len(cands) != 1:
        return None
    return cands[0]


def load_credit_side_codes(config_dir: str | None = None) -> frozenset[int]:
    """대변 쪽 코드. 처리 중인 수임처가 SmartA 추출본(차대구분)을 가져왔으면 그 표를 겹친다."""
    base = _base_credit_side_codes(config_dir)
    client = _ACTIVE_CLIENT.get()
    if not client:
        return base
    from kafa import client_accounts
    chart = client_accounts.load(client)
    return base if chart is None else client_accounts.overlay_credit(base, chart)


@lru_cache(maxsize=None)
def load_debit_allowed_codes(config_dir: str | None = None) -> frozenset[int]:
    """차대구분은 대변이지만 카드 매입 차변에 써도 되는 코드(account_codes.yaml `debit_allowed_codes`, 예: 400 손익).
    담당자가 고르거나 위하고가 채운 값으로는 받는다 — 추천 후보 제외(load_credit_side_codes)는 그대로."""
    base = Path(config_dir) if config_dir else _DEFAULT_CONFIG_DIR
    data = _load_yaml(base / "account_codes.yaml")
    return frozenset(int(c) for c in (data.get("debit_allowed_codes") or []))


def unusable_debit_codes(config_dir: str | None = None) -> frozenset[int]:
    """차변에 쓸 수 없는 코드 — 대변 쪽 코드에서 담당자가 허용한 코드를 뺀 것(처리 중인 수임처 표를 겹친 뒤)."""
    return load_credit_side_codes(config_dir) - load_debit_allowed_codes(config_dir)


def _clear_account_caches() -> None:
    _base_account_codes.cache_clear()
    _client_account_codes.cache_clear()
    _base_credit_side_codes.cache_clear()
    load_debit_allowed_codes.cache_clear()


load_account_codes.cache_clear = _clear_account_caches          # 예전처럼 load_account_codes.cache_clear() 로 비운다
load_credit_side_codes.cache_clear = _clear_account_caches


@lru_cache(maxsize=None)
def _base_credit_side_codes(config_dir: str | None = None) -> frozenset[int]:
    """대변 계정 코드 집합(차대구분='대변'). 차변계정 추천 후보 제외에 쓴다.

    account_codes.yaml 의 `credit_side_codes` (위하고 계정과목 추출본의 차대구분 유래).
    키가 없으면 빈 집합 — 그 경우 호출측이 보수적으로 동작해야 한다.
    """
    base = Path(config_dir) if config_dir else _DEFAULT_CONFIG_DIR
    data = _load_yaml(base / "account_codes.yaml")
    return frozenset(int(c) for c in (data.get("credit_side_codes") or []))


@lru_cache(maxsize=None)
def load_pg_sites(config_dir: str | None = None) -> dict[str, Any]:
    """config/lookup/pg_sites.yaml — 대행사별 되찾기 경로와 관문."""
    base = Path(config_dir) if config_dir else _DEFAULT_CONFIG_DIR
    return _load_yaml(base / "lookup" / "pg_sites.yaml")


@lru_cache(maxsize=None)
def load_links(config_dir: str | None = None) -> dict[str, Any]:
    """config/links.yaml — 프로그램 화면의 바로가기(위하고 등). 없으면 빈 것."""
    base = Path(config_dir) if config_dir else _DEFAULT_CONFIG_DIR
    path = base / "links.yaml"
    return (_load_yaml(path) if path.exists() else {}).get("links") or {}


@lru_cache(maxsize=None)
def load_industry_buckets(config_dir: str | None = None) -> dict[str, Any]:
    """config/industry.yaml — 업태·종목 표기 통일 바구니."""
    base = Path(config_dir) if config_dir else _DEFAULT_CONFIG_DIR
    path = base / "industry.yaml"
    return _load_yaml(path) if path.exists() else {}


@lru_cache(maxsize=None)
def load_lookup_spec(config_dir: str | None = None) -> dict[str, Any]:
    """config/lookup/statements.yaml — 카드사 이용내역의 헤더 문구 별칭."""
    base = Path(config_dir) if config_dir else _DEFAULT_CONFIG_DIR
    return _load_yaml(base / "lookup" / "statements.yaml")


@lru_cache(maxsize=None)
def load_order_spec(config_dir: str | None = None) -> dict[str, Any]:
    """config/lookup/orders.yaml — 간편결제 앱 주문내역의 머리줄 문구 · 낱말 · 맞추는 날수(kafa/lookup/orders.py)."""
    base = Path(config_dir) if config_dir else _DEFAULT_CONFIG_DIR
    path = base / "lookup" / "orders.yaml"
    return _load_yaml(path) if path.exists() else {}


@lru_cache(maxsize=None)
def load_agent(config_dir: str | None = None) -> dict[str, Any]:
    """config/agent.yaml 로드 — 세무대리인 보조 업무(kafa/agent) 설정(율·목록)."""
    base = Path(config_dir) if config_dir else _DEFAULT_CONFIG_DIR
    return _load_yaml(base / "agent.yaml")


def is_todo(value: Any) -> bool:
    """값이 미확정 자리표시자(TODO)인지."""
    return isinstance(value, str) and value.strip().upper() == TODO


# ── 전표상태(누가 정했나) — config `confirm_source`. 규칙 · 처리 이력 · 전표 검토가 같이 쓴다 ──

def status_settings(config_dir: str | None = None) -> tuple[frozenset[str], str]:
    """(담당자가 확정한 위하고 전표상태들, 전표 검토로 정한 행에 붙이는 전표상태) — config `confirm_source`."""
    cfg = load_rules(config_dir).get("confirm_source") or {}
    return (frozenset(str(x) for x in (cfg.get("confirmed_status") or ["전표확정"])),
            str(cfg.get("desk_status") or "담당자확정"))


def desk_marks(config_dir: str | None = None) -> tuple[str, str]:
    """(확정하지 않은 추천을 그대로 올린 행의 전표상태, 담당자가 확정 계정을 비운 행의 전표상태) — 업로드본 만들기가 붙인다.
    앞의 것은 처리 이력에서 '추천'으로 남고(담당자 판단이 아니다), 뒤의 것은 계정 없이 올라간다(다시 추천하지 않는다)."""
    cfg = load_rules(config_dir).get("confirm_source") or {}
    return (str(cfg.get("kept_status") or "추천그대로"), str(cfg.get("blank_status") or "담당자비움"))


def reference_statuses(config_dir: str | None = None) -> frozenset[str]:
    """참고로만 읽을 위하고 전표상태 — 이미 전표확정(전송)한 행. config `confirm_source.reference_confirmed`."""
    cfg = load_rules(config_dir).get("confirm_source") or {}
    if not cfg.get("reference_confirmed", True):
        return frozenset()
    return status_settings(config_dir)[0]


def as_shown_statuses(config_dir: str | None = None) -> frozenset[str]:
    """유형 · 공제를 다시 정하지 않는 행의 전표상태 — 담당자가 확정한 것(위하고 전표확정 · 전표 검토)과, 전표 검토에서
    보인 그대로 올린 행(확정하지 않은 추천 kept · 계정을 비운 blank — 유형은 화면에 보인 확정 유형). 처리 이력에서 '담당자'로
    치는 것(배우는 재료)은 status_settings 쪽만이다."""
    confirmed, desk = status_settings(config_dir)
    return confirmed | {desk, *desk_marks(config_dir)}
