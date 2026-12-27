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


def mask_any(number: str) -> str:
    """저장된 번호가 어떤 모양이든(전체 · 앞 6 뒤 4 · 가운데만 가린 것 · 줄표) 앞 4 · 뒤 4자리만 남긴 모양으로.
    빈 값은 빈 값(여덟 번째 써 보기 낮음 검토 뒤: 일부만 가린 번호가 결과 엑셀에 그대로 나갔다)."""
    raw = re.sub(r"[^0-9*]", "", str(number or ""))
    return mask(raw) if raw else ""


def same_card(a: str, b: str) -> bool:
    """같은 카드인가 — 번호가 같거나, 한쪽이 가운데를 * 로 가린 번호이고 앞 6 · 뒤 4자리와 보이는 자리가 모두 같을 때."""
    a, b = str(a or ""), str(b or "")
    if a == b:
        return True
    if len(a) != len(b) or a[:6] != b[:6] or a[-4:] != b[-4:]:
        return False
    if is_full(a) and is_full(b):
        return False
    return all(x == y or "*" in (x, y) for x, y in zip(a, b))


def dedupe(items: list[dict]) -> list[dict]:
    """한 수임처의 카드 목록에서 같은 카드를 하나로(2026-12-16 사용자: 저장된 자료 스스로 중복을 막게) — 전체 번호가 가린 번호를
    이기고, 이름 · 신용/체크 · 거래처 코드는 빈 쪽을 채운다. 들어온 차례는 그대로."""
    out: list[dict] = []
    for it in items or []:
        num = str(it.get("number") or "")
        if not num:
            continue
        hit = next((o for o in out if same_card(o["number"], num)), None)
        if hit is None:
            out.append(dict(it))
            continue
        if is_full(num) and not is_full(hit["number"]):
            hit["number"] = num
        for k in ("label", "kind", "code"):
            if it.get(k) and not hit.get(k):
                hit[k] = it[k]
    return out


def load_cards() -> dict[str, list[dict]]:
    import yaml
    p = cards_path()
    if not p.exists():
        return {}
    data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    out = {}
    for client, items in (data.get("cards") or {}).items():
        out[str(client)] = dedupe([dict(i) for i in (items or []) if isinstance(i, dict) and i.get("number")])
    return out


def save_cards(cards: dict[str, list[dict]]) -> Path:
    import yaml
    p = cards_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    cards = {c: dedupe(items) for c, items in cards.items() if dedupe(items)}   # 어느 길로 넣었든 같은 카드는 하나로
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
    have = next((i for i in items if same_card(i["number"], num)), None)
    if have is not None:
        if is_full(num) and not is_full(have["number"]):          # 가려 넣었던 카드의 전체 번호 — 바꿔 넣는다(새 카드가 아니다)
            have["number"] = num
            if label and not have.get("label"):
                have["label"] = str(label).strip()[:30]
            save_cards(cards)
            return {"masked": mask(num), "label": have.get("label", ""), "full": True, "upgraded": True}
        raise CardError("이미 등록된 카드입니다" + ("(전체 번호로 등록돼 있습니다)." if is_full(have["number"]) and not is_full(num) else "."))
    items.append({"number": num, "label": str(label or "").strip()[:30]})
    save_cards(cards)
    return {"masked": mask(num), "label": items[-1]["label"], "full": is_full(num)}


# ── 여러 장 한꺼번에 — 붙여넣은 글 · 위하고 거래처등록(카드) 등에서 받은 표 ──

# 4-4-4-4(또는 4-4-4-3) · 아멕스 4-6-5. 가운데는 * · ● · x 로 가려져 있을 수 있다. 앞뒤가 숫자면 카드번호가 아니다.
_CARD_IN_TEXT = re.compile(r"(?<![0-9*])(?:\d{4}[ \-]?[0-9*●xX]{4}[ \-]?[0-9*●xX]{4}[ \-]?\d{3,4}"
                           r"|\d{4}[ \-]?[0-9*●xX]{6}[ \-]?\d{5})(?![0-9*])")


def find_numbers(text: str) -> tuple[list[tuple[str, str]], int]:
    """글에서 카드번호를 찾는다 — ([(번호, 같은 줄의 나머지 글 = 카드 이름)], 앞 6 · 뒤 4자리가 가려져 못 쓰는 번호 수).
    한 줄에 한 장씩이 보통이다(표는 한 행을 한 줄로 이어 붙여 넘긴다)."""
    out, bad = [], 0
    for line in str(text or "").splitlines():
        for m in _CARD_IN_TEXT.finditer(line):
            try:
                num = normalize_number(m.group(0))
            except CardError:
                bad += 1
                continue
            rest = [w for w in re.split(r"[\t,;|]+|\s{2,}", line[:m.start()] + "\t" + line[m.end():]) if w.strip()]
            words = [w.strip() for w in rest if not re.fullmatch(r"[\d\-./: ]+", w.strip())]   # 코드 · 날짜 같은 숫자 칸은 이름에서 뺀다
            out.append((num, " ".join(words)[:30]))
    return out, bad


def table_text(path: Path) -> str:
    """엑셀(.xlsx · .xls) · CSV 의 모든 시트 · 행을 '한 행 = 한 줄(칸은 탭)' 글로 — find_numbers 에 넘긴다."""
    import pandas as pd
    path = Path(path)
    if path.suffix.lower() == ".csv":
        for enc in ("utf-8-sig", "cp949"):
            try:
                frames = {"csv": pd.read_csv(path, header=None, dtype=str, encoding=enc, keep_default_na=False)}
                break
            except UnicodeDecodeError:
                continue
        else:
            raise CardError("CSV 파일의 글자를 읽지 못했습니다.")
    else:
        frames = pd.read_excel(path, sheet_name=None, header=None, dtype=str, keep_default_na=False)
    lines = []
    for df in frames.values():
        for row in df.itertuples(index=False):
            cells = [str(v).strip() for v in row if str(v).strip() and str(v).strip().lower() != "nan"]
            if cells:
                lines.append("\t".join(cells))
    return "\n".join(lines)


def add_many(client: str, pairs: list[tuple[str, str]]) -> dict:
    """여러 장을 한 번에 — 이미 있는 번호는 건너뛴다. {'added': [가린 번호], 'duplicates': n}"""
    client = str(client or "").strip()
    if not client:
        raise CardError("수임처를 고르세요.")
    cards = load_cards()
    items = cards.setdefault(client, [])
    added, dup = [], 0
    for num, label in pairs:
        hit = next((i for i in items if same_card(i["number"], num)), None)
        if hit is not None:
            if is_full(num) and not is_full(hit["number"]):
                hit["number"] = num                                  # 가린 번호 → 전체 번호(같은 카드)
            dup += 1
            continue
        items.append({"number": num, "label": str(label or "").strip()[:30]})
        added.append(mask(num))
    if not items:
        cards.pop(client, None)
    if added or dup:
        save_cards(cards)
    return {"added": added, "duplicates": dup}


def upsert_many(client: str, items: list[dict]) -> dict:
    """위하고 거래처등록 › 카드에서 읽은 카드들 — 새 번호는 더하고, 이미 있는 번호는 빈 이름 · 신용/체크 · 거래처 코드만 채운다.
    items: [{"number", "label", "kind"(신용 · 체크 · ''), "code"}]. {'added': [가린 번호], 'updated': n, 'duplicates': n}"""
    client = str(client or "").strip()
    if not client:
        raise CardError("수임처를 고르세요.")
    cards = load_cards()
    cur = cards.setdefault(client, [])
    prev = len(cur)
    nums = [it.get("number") for it in items if it.get("number")]
    # 전에 위하고에서 가져온(거래처 코드가 있는) 카드 중 이번 표에 없는 것 — 직접 넣은 카드 · 이용내역 · 개인카드는 위하고에 없어 세지 않는다(지우지 않음)
    missing = sum(1 for c in cur if c.get("code") and not any(same_card(c["number"], n) for n in nums))
    added, updated, dup = [], 0, 0
    for it in items:
        num = it.get("number")
        if not num:
            continue
        have = next((i for i in cur if same_card(i["number"], num)), None)
        upgraded = False
        if have is not None and is_full(num) and not is_full(have["number"]):
            have["number"] = num                                     # 가린 번호 → 전체 번호(같은 카드)
            upgraded = True
        if have is None:
            new = {"number": num, "label": str(it.get("label") or "").strip()[:30]}
            for k in ("kind", "code"):
                if it.get(k):
                    new[k] = str(it[k])
            cur.append(new)
            added.append(mask(num))
            continue
        changed = False
        for k in ("label", "kind", "code"):
            if it.get(k) and not have.get(k):
                have[k] = str(it[k])[:30] if k == "label" else str(it[k])
                changed = True
        updated += changed or upgraded                               # 한 장은 한 번만 센다
        dup += not (changed or upgraded)
    if not cur:
        cards.pop(client, None)
    if added or updated:
        save_cards(cards)
    return {"added": added, "updated": updated, "duplicates": dup, "prev": prev, "missing": missing}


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
    return [{"index": i, "masked": mask(c["number"]), "label": c.get("label", ""), "kind": c.get("kind", ""),
             "full": is_full(c["number"]), "code": str(c.get("code") or "")}
            for i, c in enumerate(load_cards().get(client) or [])]


def candidates(client: str) -> list[dict]:
    """조회에 써 볼 카드들(번호 포함 — 로컬 코드만 쓴다)."""
    return list(load_cards().get(client) or [])
