"""수임처 기본 정보(사업자번호 · 대표자 · 주소 · 연락처 · 세무서 · 수임 여부 등) — **이 PC 에만** 둔다.

주민등록번호 · 사업자번호 · 주소 · 전화번호가 들어가는 가장 민감한 정보라:
- 처리용 수임처 속성(~/.kafa/clients.yaml)과 **따로** ~/.kafa/client_info.yaml(본인만 읽기)에 둔다. 처리하기 · 추천 ·
  클로드 묻기는 이 파일을 읽지 않는다(클로드에게 보내지 않는다).
- 화면의 상세 보기에서는 주민등록번호를 가린다(수정 창에서만 전부).
- 모두 선택 입력. 형식이 이상하면(사업자번호 검증 숫자 · 주민/법인번호 자릿수 · 날짜) 경고만 하고 저장한다.
회사구분(법인/개인)은 처리에도 쓰여서 수임처 속성의 client_type 하나로 둔다(여기엔 없다).
"""
from __future__ import annotations

import os
import re
from pathlib import Path

# (키, 화면 이름, 묶음, 종류) — 화면이 이 순서 · 묶음대로 그린다
FIELDS = [
    ("bizno", "사업자등록번호", "사업자", "bizno"),
    ("sub_no", "종사업장번호", "사업자", "text"),
    ("corp_no", "법인등록번호", "사업자", "corpno"),
    ("industry_code", "업종코드", "사업자", "text"),
    ("biz_type", "업태", "사업자", "text"),
    ("biz_item", "업종(종목)", "사업자", "text"),
    ("opened", "개업 연월일", "사업자", "date"),
    ("closed", "폐업 연월일", "사업자", "date"),
    ("tax_type", "과세유형", "사업자", "text"),
    ("ceo", "대표자 이름", "대표자", "text"),
    ("ceo_rrn", "대표자 주민등록번호", "대표자", "rrn"),
    ("ceo_addr", "대표자 주소", "대표자", "text"),
    ("tel", "전화번호", "연락처", "text"),
    ("mobile", "휴대전화 번호", "연락처", "text"),
    ("fax", "팩스번호", "연락처", "text"),
    ("dong_legal", "법정동", "사업장", "text"),
    ("dong_admin", "행정동", "사업장", "text"),
    ("biz_addr", "사업장 주소", "사업장", "text"),
    ("tax_office", "담당 세무서", "세무서", "text"),
    ("tax_officer", "세무서 담당자", "세무서", "text"),
    ("tax_officer_tel", "세무서 담당자 전화번호", "세무서", "text"),
    ("engaged", "수임 여부", "수임", "choice"),
    ("engaged_on", "수임 일자", "수임", "date"),
    ("terminated_on", "해지 일자", "수임", "date"),
]
KEYS = {k for k, *_ in FIELDS}
PHONES = ("tel", "mobile", "fax", "tax_officer_tel")   # 숫자 · '-' · 띄어쓰기 · 괄호 · '+' 만(두 번째 써 보기 낮음 — 'abc'가 그대로 저장됐다)
LABEL = {k: label for k, label, *_ in FIELDS}
ENGAGED = ("수임", "해지")
# 수임 · 폐업 상태 — 다른 때(지운 수임처 · 합친 이름)의 값을 빈 칸 채우기로 옮기지 않는다(다시 수임한 곳이 '해지'가 되지 않게)
LIFECYCLE = ("engaged", "engaged_on", "terminated_on", "closed")


def info_path() -> Path:
    from kafa.config_loader import local_clients_path
    return local_clients_path().with_name("client_info.yaml")


def load_all() -> dict[str, dict]:
    import yaml
    p = info_path()
    if not p.exists():
        return {}
    data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    return {str(k): dict(v or {}) for k, v in (data.get("clients") or {}).items()}


def _save_all(data: dict[str, dict]) -> None:
    import yaml
    p = info_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    head = ("# 수임처 기본 정보 — 주민등록번호 · 사업자번호 · 주소 · 전화번호가 들어 있다. 이 PC 에만 둔다.\n"
            "# git · 메일 · 클로드에 올리지 않는다. kafa 처리하기 · 클로드 묻기는 이 파일을 읽지 않는다.\n")
    p.write_text(head + yaml.safe_dump({"clients": data}, allow_unicode=True, sort_keys=True), encoding="utf-8")
    try:
        os.chmod(p, 0o600)
    except OSError:
        pass


def get(name: str) -> dict:
    return dict(load_all().get(str(name or "").strip()) or {})


def _digits(v: str) -> str:
    return re.sub(r"\D", "", v or "")


def _date(v: str) -> tuple[str, str]:
    """'2026-01-31' · '20260131' · '2026.8.20' · '2026/8/20' · '2026. 8. 20.' → '2026-08-20'(2026-12-16 사용성 점검 — 점으로 쓰면 받지 않았다)."""
    d = _digits(v)
    if not v.strip():
        return "", ""
    from datetime import date as _d
    m = re.match(r"^\s*(\d{4})\s*[.\-/년]\s*(\d{1,2})\s*[.\-/월]\s*(\d{1,2})\s*[.일]?\s*$", v)
    ymd = (int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else (int(d[:4]), int(d[4:6]), int(d[6:])) if len(d) == 8 else None
    if ymd:
        try:                                     # 없는 날짜(13월 40일)는 받지 않는다 — 해지 · 정리 판단이 이 날짜를 쓴다(전체 써 보기)
            return _d(*ymd).isoformat(), ""
        except ValueError:
            return "", f"없는 날짜입니다('{v.strip()}') — 저장하지 않았습니다"
    return v.strip(), "날짜는 2026-01-31 처럼 적어 주세요"


def clean(fields: dict) -> tuple[dict, list[str]]:
    """화면에서 받은 값 → (저장할 값, 경고). 빈 값은 빼고, 형식이 이상해도 저장한다(경고만)."""
    from kafa.validate import valid_bizno
    out, warn = {}, []
    for k, label, _, kind in FIELDS:
        v = " ".join(str((fields or {}).get(k) or "").split())[:200]
        if not v:
            continue
        if kind == "bizno":
            d = _digits(v)
            if len(d) == 10:
                v = f"{d[:3]}-{d[3:5]}-{d[5:]}"
                if not valid_bizno(d):
                    warn.append(f"{label}가 맞지 않는 번호 같습니다 — 숫자를 한 번 더 확인해 주세요")
            else:
                warn.append(f"{label}: 10자리가 아닙니다")
        elif kind in ("rrn", "corpno"):
            d = _digits(v)
            if len(d) == 13:
                v = f"{d[:6]}-{d[6:]}"
            else:
                warn.append(f"{label}: 13자리가 아닙니다")
        elif kind == "date":
            v, w = _date(v)
            if w:
                warn.append(f"{label}: {w}")
            if not v:
                continue
        elif kind == "choice" and v not in ENGAGED:
            warn.append(f"{label}: '수임' · '해지' 중에서 고르세요")
        elif k in PHONES and not re.search(r"\d", v):
            warn.append(f"{label}: 숫자가 없습니다 — 저장하지 않았습니다")
            continue
        elif k in PHONES and re.search(r"[^\d\-\s()+]", v):
            warn.append(f"{label}: 숫자와 '-' 말고 다른 글자가 있습니다(점 · 내선 등) — 그대로 저장했습니다")   # 버리지 않는다(되살리기 · 합치기 · 가져오기에서 사라졌다 — 검토 후속)
        out[k] = v
    return out, warn


def save(name: str, fields: dict) -> list[str]:
    name = str(name or "").strip()
    values, warn = clean(fields)
    data = load_all()
    old = data.get(name) or {}
    for k, _, _, kind in FIELDS:                 # 없는 날짜 · 틀린 전화번호를 적어 받지 않은 칸 — 전에 있던 값은 그대로 둔다
        if (kind == "date" or k in PHONES) and str((fields or {}).get(k) or "").strip() and k not in values and old.get(k):
            values[k] = old[k]
    if values:
        data[name] = values
    else:
        data.pop(name, None)
    _save_all(data)
    return warn


def fill_blank(key: str, values: dict[str, str]) -> list[str]:
    """{수임처: 값} 중 기본 정보의 그 칸이 빈 곳만 채운다 → 채운 수임처. 적어 둔 값은 덮지 않는다(화면의 조사표 넣기 — 업종(종목))."""
    done = []
    for name, val in values.items():
        info = get(name) or {}
        if str(info.get(key) or "").strip() or not str(val or "").strip():
            continue
        save(name, {**info, key: val})
        done.append(name)
    return done


def masked(info: dict) -> dict:
    """상세 보기용 — 주민등록번호는 앞 6자리와 뒤 첫 자리만."""
    out = dict(info)
    rrn = out.get("ceo_rrn")
    if rrn:
        d = _digits(rrn)
        out["ceo_rrn"] = f"{d[:6]}-{d[6:7]}******" if len(d) >= 7 else "******"
        if len(d) != 13:                                   # 틀린 값이면 가린 채로도 알 수 있게(열한 번째 써 보기 낮음: '12345'가 '******'로만 보였다)
            out["ceo_rrn"] += " (13자리가 아님 — 확인)"
    return out


def remove(name: str) -> dict | None:
    """삭제 — 지운 것(주민등록번호 뺀 것)을 돌려준다(휴지통에 남길 수 있게)."""
    data = load_all()
    gone = data.pop(str(name), None)
    if gone is None:
        return None
    _save_all(data)
    gone.pop("ceo_rrn", None)
    return gone


def rename(old: str, new: str) -> bool:
    data = load_all()
    if old not in data:
        return False
    data[new] = data.pop(old)
    _save_all(data)
    return True
