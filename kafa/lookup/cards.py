"""수임처별 사업용 카드번호 — 결제대행사 조회의 열쇠. **이 PC 에만** 둔다(PII).

저장 위치는 수임처 속성 옆(~/.kafa/cards.yaml — 레포 밖). 화면·로그·출력에는 가린 번호만 쓴다.
번호는 16자리(아멕스 15자리) 전체, 또는 앞 6자리·뒤 4자리만 알 때는 가운데를 * 로 둔다
(다날은 앞 6·뒤 4자리로 조회된다 — config/lookup/pg_sites.yaml).
"""
from __future__ import annotations

import os
import re
from pathlib import Path


class CardError(Exception):
    """화면에 그대로 보여 줄 말."""


def cards_path() -> Path:
    from kafa.config_loader import local_clients_path
    return local_clients_path().with_name("cards.yaml")


def normalize_number(text: str) -> str:
    """'1234-56**-****-7890' · '1234 5678 9012 3456' → 숫자와 * 만. 맞지 않으면 CardError."""
    raw = re.sub(r"[\s\-]", "", str(text or ""))
    raw = raw.replace("●", "*").replace("x", "*").replace("X", "*")
    if not re.fullmatch(r"[0-9*]{15,16}", raw):
        raise CardError("카드번호는 15~16자리로 입력해 주세요(모르는 가운데 자리는 * 로).")
    if "*" in raw[:6] or "*" in raw[-4:]:
        raise CardError("앞 6자리와 뒤 4자리는 숫자로 입력해 주세요.")
    return raw


def is_full(number: str) -> bool:
    return "*" not in number


def mask(number: str) -> str:
    """화면에 보일 모양 — 앞 4자리와 뒤 4자리만."""
    n = str(number or "")
    if len(n) < 8:
        return "****"
    hidden = n[:4] + "*" * (len(n) - 8) + n[-4:]
    return "-".join(hidden[i:i + 4] for i in range(0, len(hidden), 4))


def load_cards() -> dict[str, list[dict]]:
    import yaml
    p = cards_path()
    if not p.exists():
        return {}
    data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    out = {}
    for client, items in (data.get("cards") or {}).items():
        out[str(client)] = [dict(i) for i in (items or []) if isinstance(i, dict) and i.get("number")]
    return out


def save_cards(cards: dict[str, list[dict]]) -> Path:
    import yaml
    p = cards_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    head = ("# 수임처별 사업용 카드번호 — 결제대행사 조회용. 이 PC 에만 둔다. git·메일·클로드에 올리지 않는다.\n")
    p.write_text(head + yaml.safe_dump({"cards": cards}, allow_unicode=True, sort_keys=True),
                 encoding="utf-8")
    try:
        os.chmod(p, 0o600)          # 이 사용자만 읽게(Windows 는 사용자 폴더 권한을 따른다)
    except OSError:
        pass
    return p


def add_card(client: str, number: str, label: str = "") -> dict:
    client = str(client or "").strip()
    if not client:
        raise CardError("수임처를 고르세요.")
    num = normalize_number(number)
    cards = load_cards()
    items = cards.setdefault(client, [])
    if any(i["number"] == num for i in items):
        raise CardError("이미 등록된 카드입니다.")
    items.append({"number": num, "label": str(label or "").strip()[:30]})
    save_cards(cards)
    return {"masked": mask(num), "label": items[-1]["label"], "full": is_full(num)}


def remove_card(client: str, index: int) -> None:
    cards = load_cards()
    items = cards.get(client) or []
    if not 0 <= int(index) < len(items):
        raise CardError("그 카드를 찾지 못했습니다.")
    items.pop(int(index))
    if not items:
        cards.pop(client, None)
    save_cards(cards)


def masked_list(client: str) -> list[dict]:
    return [{"index": i, "masked": mask(c["number"]), "label": c.get("label", ""),
             "full": is_full(c["number"])} for i, c in enumerate(load_cards().get(client) or [])]


def candidates(client: str) -> list[dict]:
    """조회에 써 볼 카드들(번호 포함 — 로컬 코드만 쓴다)."""
    return list(load_cards().get(client) or [])
