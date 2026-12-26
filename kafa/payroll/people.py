"""사원별 급여 계정표 — 수임처마다 한 번 정해 두면 거의 안 바뀐다(2026-12-14 통화, docs/domain_notes.md).

같은 급여라도 사람마다 계정이 다르다: 원가가 있는 곳은 직원이 제조 5xx · 공사(도급) 6xx, 대표 등 한두 명만 판관 8xx.
그래서 기본값을 두지 않고 사람마다 고른다. 계정 코드는 **그 수임처 계정표**(기본표 + 수임처 표, config_loader.using_client)에
있는 것만 받는다 — 없는 코드는 저장하지 않는다(추측 금지).
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

from kafa.payroll import store

BANDS = {"(판)": "판관", "(제)": "제조", "(도)": "도급(공사)", "(분)": "분양"}


class PayrollError(ValueError):
    """사람이 고칠 수 있는 입력 문제(한국어 문장)."""


@lru_cache(maxsize=None)
def _settings(config_dir: str | None) -> dict:
    import yaml
    base = Path(config_dir) if config_dir else Path(__file__).resolve().parents[2] / "config"
    p = base / "payroll.yaml"
    return (yaml.safe_load(p.read_text(encoding="utf-8")) or {}) if p.exists() else {}


def settings(config_dir: str | None = None) -> dict:
    return _settings(config_dir)


def account_table(client: str, config_dir: str | None = None) -> dict[int, str]:
    """그 수임처 계정표 {코드: 이름} — 이름은 접두((판) 등)가 붙은 것을 먼저."""
    from kafa.config_loader import load_account_codes, using_client
    with using_client(client):
        codes = load_account_codes(config_dir)
    out: dict[int, str] = {}
    for name, code in codes.items():
        if code not in out or (name.startswith("(") and not out[code].startswith("(")):
            out[code] = name
    return out


def band_of(code: int | None) -> str:
    if code is None:
        return ""
    from kafa.io_wehago.account_sheet import band_marker
    return BANDS.get(band_marker(int(code)), "")


def salary_accounts(client: str, config_dir: str | None = None) -> list[list]:
    """사원 계정을 고를 때 먼저 보일 계정 [[코드, 이름, 구분]] — 이름에 '급여 · 임금 …'(설정)이 든 5xx~8xx."""
    words = [str(w) for w in (settings(config_dir).get("salary_account_words") or [])]
    out = [[c, n, band_of(c)] for c, n in account_table(client, config_dir).items()
           if 500 <= c < 900 and any(w in n for w in words)]
    return sorted(out, key=lambda x: (-(x[0] // 100 == 8), x[0]))


def _code(text) -> str:
    code = re.sub(r"\s+", "", str(text or ""))
    if not code:
        raise PayrollError("사원코드를 적어 주세요(위하고 사원등록의 코드).")
    if len(code) > 20:
        raise PayrollError("사원코드가 너무 깁니다.")
    return code


def _account(client: str, account, config_dir: str | None) -> int:
    text = str(account if account is not None else "").strip()
    m = re.match(r"^\s*(\d{3})\b", text)
    if not m:
        raise PayrollError("급여 계정을 골라 주세요(세 자리 계정 코드).")
    code = int(m.group(1))
    if code not in account_table(client, config_dir):
        raise PayrollError(f"{code} 는 이 수임처 계정표에 없는 코드입니다 — 계정과목에서 먼저 확인해 주세요.")
    return code


def outside_chart(client: str, codes) -> list[int]:
    """가져온 수임처 계정표가 있을 때 그 표(가져온 것 · 직접 추가)에 없는 코드 — 기본표에서 온 계정. 표가 없으면 [].
    여섯 번째 써 보기 낮음: '이 수임처 계정표에 있는 계정만'이라 했는데 기본표 계정(802)이 말없이 들어갔다."""
    from kafa import client_accounts
    data = client_accounts.load(client)
    if not data or not data.get("accounts"):
        return []
    own = set(data["accounts"]) | set((data.get("custom") or {}).values())
    return sorted({int(c) for c in codes if c is not None and int(c) not in own})


def people(client: str, config_dir: str | None = None) -> list[dict]:
    """화면에 보일 사원 목록 — 계정 이름 · 구분, 계정표에서 사라진 코드는 problem."""
    table = account_table(client, config_dir)
    out = []
    data = store.load(client)["people"]
    outs = set(outside_chart(client, [p["account"] for p in data.values()]))   # '그래도 쓰기'로 넣은 기본표 계정 — 꼬리표(일곱 번째 써 보기 낮음)
    for code, p in data.items():
        acc = p["account"]
        out.append({"code": code, "name": p["name"], "note": p["note"], "account": acc, "outside": acc in outs,
                    "account_name": table.get(acc, "") if acc is not None else "", "band": band_of(acc),
                    "problem": "" if acc is not None and acc in table else
                    ("계정을 아직 고르지 않았습니다" if acc is None else f"{acc} 가 이 수임처 계정표에 없습니다")})
    return sorted(out, key=lambda x: (x["code"].zfill(20), x["code"]))


def save_person(client: str, code, name="", account=None, note="", *, old_code=None,
                config_dir: str | None = None, force: bool = False) -> dict:
    """사원 한 명 저장(새로 · 고치기). old_code 를 주면 그 사원의 코드를 바꾼다.
    가져온 수임처 계정표에 없는(기본표) 계정이면 force 없이는 저장하지 않고 {'ask_outside': 코드}를 돌려준다."""
    if not str(client or "").strip():
        raise PayrollError("수임처를 골라 주세요.")
    code = _code(code)
    acc = _account(client, account, config_dir)
    if not force and outside_chart(client, [acc]):
        return {"code": code, "account": acc, "ask_outside": acc}
    data = store.load(client)
    old = _code(old_code) if old_code not in (None, "") else None
    if code != old and code in data["people"]:
        raise PayrollError(f"사원코드 {code} — 이미 있습니다.")
    if old is not None:
        data["people"].pop(old, None)
    data["people"][code] = {"name": str(name or "").strip()[:40], "account": acc, "note": str(note or "").strip()[:100]}
    store.save(client, data)
    return {"code": code, "account": acc}


def remove_person(client: str, code) -> bool:
    data = store.load(client)
    if data["people"].pop(_code(code), None) is None:
        return False
    store.save(client, data)
    return True


def account_for(client: str, code, config_dir: str | None = None) -> tuple[int, str] | None:
    """그 사원의 급여 계정(코드, 이름) — 없거나 계정표에 없으면 None(그 사원은 멈춘다)."""
    p = store.load(client)["people"].get(str(code).strip())
    if not p or p["account"] is None:
        return None
    name = account_table(client, config_dir).get(p["account"])
    return (p["account"], name) if name else None


def missing(client: str, codes) -> list[str]:
    """그달 급여에 나온 사원코드 중 계정을 아직 정하지 않은 사람 — '새로 들어온 사람만 묻기'에 쓴다."""
    have = store.load(client)["people"]
    return [c for c in dict.fromkeys(str(x).strip() for x in codes) if c and (c not in have or have[c]["account"] is None)]


def find_code(client: str, name: str, band: str, config_dir: str | None = None) -> int | None:
    """계정 이름 + 구분 접두로 그 수임처 계정표에서 **완전히 같은** 계정만 — 예: ('보험료', '(판)') → 821.
    없거나 같은 이름이 여러 코드면 None(그 수임처는 멈춘다 — 4대보험 · 인적용역비처럼 코드가 수임처마다 다른 계정)."""
    want = re.sub(r"\s+", "", (band or "") + str(name or ""))
    from kafa.config_loader import load_account_codes, using_client
    with using_client(client):
        hits = {c for n, c in load_account_codes(config_dir).items() if re.sub(r"\s+", "", n) == want}
    return hits.pop() if len(hits) == 1 else None
