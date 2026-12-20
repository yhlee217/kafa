"""위하고 '수임처정보 : 수임처관리'에서 읽은 수임처 → kafa 수임처 기본 정보(~/.kafa/client_info.yaml).

흐름(값은 이 PC 안에서만 오간다 — 클로드 · 인터넷으로 가지 않는다):
  1. 수임처 관리 › '위하고에서 가져오기'에서 콘솔 조각(kafa/screen/wehago_export.js)을 복사해 위하고 화면 F12 › Console 에 붙여넣는다.
     조각이 왼쪽 목록을 차례로 눌러 가운데 상세의 칸(config/fetch/wehago_clients.yaml 의 칸 이름)을 읽고 파일로 내려받는다.
  2. 그 파일을 같은 화면에서 고르면 여기서 kafa 수임처와 맞춰 보고(사업자번호 → 이름), 기본 정보를 채우거나 새 수임처로 더한다.
위하고 자동 접속은 하지 않는다(로그인 · 화면 열기는 사람이, 2026-11-26 결정) — 사람이 연 화면에서 목록만 누른다.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

SOURCE = "kafa-wehago-clients"
SCRIPT = Path(__file__).resolve().parent / "wehago_export.js"
PROMPT = Path(__file__).resolve().parent / "wehago_prompt.txt"     # Claude in Chrome 에게 시킬 글(조각을 붙여 넣는다)


class ImportError_(ValueError):
    pass


def settings(config_dir: str | None = None) -> dict:
    import yaml
    from kafa.config_loader import _DEFAULT_CONFIG_DIR
    base = Path(config_dir) if config_dir else _DEFAULT_CONFIG_DIR
    p = base / "fetch" / "wehago_clients.yaml"
    return yaml.safe_load(p.read_text(encoding="utf-8")) or {}


def _clean(label: str) -> str:
    return re.sub(r"[\s*:：]+", "", str(label or ""))


def labels(config_dir: str | None = None) -> list[str]:
    """콘솔 조각이 읽을 칸 이름 — 정보 칸 · 이름 칸 · 구분 칸."""
    cfg = settings(config_dir)
    out = (list((cfg.get("fields") or {}).keys()) + list((cfg.get("split_fields") or {}).keys())
           + list(cfg.get("name_labels") or []) + list(cfg.get("kind_labels") or []))
    return sorted({_clean(x) for x in out if _clean(x)})


def data_keys(config_dir: str | None = None) -> list[str]:
    """콘솔 조각이 화면 데이터에서 파일에 담을 칸 — config 에 적힌 것만(그 밖의 칸은 담지 않는다)."""
    cfg = settings(config_dir)
    keys = set((cfg.get("data_fields") or {}).keys())
    for spec in (cfg.get("data_join") or {}).values():
        keys |= set((spec or {}).get("keys") or [])
    keys |= {str(cfg.get("data_name") or "nm_krcom"), str(cfg.get("data_tax_type") or "ty_addtax"), "yn_private"}
    keys |= set(cfg.get("data_link_keys") or [])
    return sorted(k for k in keys if k)


def script(config_dir: str | None = None) -> str:
    """콘솔에 붙여 넣을 글 — 엔진 파일(도우미와 같은 것)의 BOOT 를 콘솔로 바꾸고 담을 칸 이름을 넣는다."""
    return (SCRIPT.read_text(encoding="utf-8")
            .replace('/*KAFA_BOOT*/{"mode": "listen"}/*KAFA_BOOT_END*/', '{"mode": "console"}')
            .replace("/*__DATA_KEYS__*/[]", json.dumps(data_keys(config_dir), ensure_ascii=False)))


# 위하고 자동전표처리 바로가기 번호 — 수임처마다(이 PC 에만, 화면만 읽는다)
def links_path() -> Path:
    from kafa.config_loader import local_clients_path
    return local_clients_path().with_name("wehago_links.yaml")


def load_links() -> dict[str, dict]:
    import yaml
    p = links_path()
    if not p.exists():
        return {}
    data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    return {str(k): {str(a): str(b) for a, b in (v or {}).items()} for k, v in (data.get("clients") or {}).items()}


def save_links(updates: dict[str, dict]) -> None:
    data = load_links()
    for name, ids in updates.items():
        if ids:                                    # 있던 것에 더한다 — 이번에 없는 번호(cno …)는 지우지 않는다(반박 검토 2026-12-20)
            data[str(name)] = {**data.get(str(name), {}), **{str(k): str(v) for k, v in ids.items() if str(v).strip()}}
    write_links(data)


def write_links(data: dict[str, dict]) -> None:
    import yaml
    p = links_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("# 위하고 자동전표처리 바로가기 번호(수임처별) — 이 PC 에만. kafa 화면이 바로가기 주소를 만들 때 쓴다.\n"
                 + yaml.safe_dump({"clients": data}, allow_unicode=True, sort_keys=True), encoding="utf-8")
    try:
        import os
        os.chmod(p, 0o600)
    except OSError:
        pass


def prompt(config_dir: str | None = None) -> str:
    """크롬 확장(Claude in Chrome)에게 시킬 글 — 값은 읽지 말고 조각만 돌리게. 조각이 들어 있다."""
    return PROMPT.read_text(encoding="utf-8").replace("{SCRIPT}", script(config_dir).rstrip())


def parse(raw: bytes) -> dict:
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError) as e:
        raise ImportError_("위하고에서 내려받은 파일(위하고_수임처정보_….json)을 골라 주세요.") from e
    if not isinstance(data, dict) or data.get("source") != SOURCE or not isinstance(data.get("records"), list):
        raise ImportError_("위하고에서 내려받은 파일(위하고_수임처정보_….json)이 아닙니다.")
    return data


_CORP = re.compile(r"\(주\)|㈜|주식회사|\(유\)|유한회사|\(합\)|합자회사|\(사\)|\(재\)|사단법인|재단법인|\s+")


def norm_name(name: str) -> str:
    """맞출 때의 이름 — 앞의 코드 표시('[(109)] 갈비왕')와 법인 표기를 떼고(kafa.clients.name_key 와 같은 기준)."""
    from kafa.clients import strip_code_prefix
    return _CORP.sub("", strip_code_prefix(name)).lower()


def _digits(v) -> str:
    return re.sub(r"\D", "", str(v or ""))


_STATUS = re.compile(r"(법인|개인|수임|해지|일반|간이|면세|과세|폐업|휴업|계속|사용|미사용|신규|정상|중지)")
_MARK = re.compile(r"(\(주\)|㈜|주식회사|\(유\)|유한회사|\(사\)|\(재\)|사단법인|재단법인)")


def _name_from_item(item: str) -> str:
    """왼쪽 목록 줄의 글자에서 수임처 이름 — 번호(코드 · 사업자번호) · 상태 글자(폐업 · 면세 …)는 빼고,
    따로 떨어진 (주) 같은 표시는 이름 앞에 붙인다."""
    mark = ""
    for part in re.split(r"\s{2,}|\s*\|\s*|\n", str(item or "")):
        p = re.sub(r"\s*\d{3}-\d{2}-\d{5}\s*", " ", part).strip()
        if not p or re.fullmatch(r"[\d\-.()\s]+", p) or _STATUS.fullmatch(p):
            continue
        if _MARK.fullmatch(p):
            mark = p
            continue
        return (mark + p) if mark and not _MARK.search(p) else p
    return ""


def _engaged(v: str) -> str:
    v = str(v or "").strip()
    if not v:
        return ""
    if "해지" in v or v.upper() in ("N", "NO") or v in ("아니오", "미수임"):
        return "해지"
    if "수임" in v or v.upper() in ("Y", "YES") or v == "예":
        return "수임"
    return ""


@dataclass
class Entry:
    wehago_name: str
    fields: dict
    kind: str = ""                 # corporate · individual · ""
    match: str = ""                # kafa 수임처 이름(있으면)
    how: str = ""                  # 사업자번호 · 이름
    warnings: list = field(default_factory=list)
    shaky: set = field(default_factory=set)    # 형식이 이상한 칸 — kafa 에 값이 있으면 덮어쓰지 않는다
    links: dict = field(default_factory=dict)  # 위하고 자동전표처리 바로가기 번호(cno · code …)
    raw_name: str = ""             # 위하고 목록의 이름 그대로(앞 코드 표시 포함) — 뗀 이름이 겹치면 이것을 쓴다

    @property
    def closed(self) -> bool:
        return self.fields.get("engaged") == "해지"


@dataclass
class Plan:
    expected: int = 0
    read: int = 0
    stopped: bool = False
    entries: list = field(default_factory=list)
    unnamed: int = 0
    duplicate: int = 0
    masked: int = 0                                       # 위하고가 *** 로 가려 보여 준 값 — 가져오지 않는다
    missed: int = 0                                       # 콘솔 조각이 눌렀지만 상세를 못 읽은 곳
    ambiguous: list = field(default_factory=list)         # 이름이 같은 위하고 수임처가 여럿이라 맞추지 않은 곳(가져오지 않음)
    removed: list = field(default_factory=list)           # kafa 에서 지운 수임처 — 다시 더하지 않는다
    unused_labels: dict = field(default_factory=dict)     # 읽었지만 kafa 칸이 없는 칸 이름 → 수임처 수
    filled: dict = field(default_factory=dict)            # kafa 칸 이름 → 값이 있던 수임처 수

    @property
    def matched(self) -> list:
        return [e for e in self.entries if e.match]

    @property
    def new(self) -> list:
        return [e for e in self.entries if not e.match]


def plan(data: dict, known: dict[str, str], *, config_dir: str | None = None, removed=()) -> Plan:
    """known: kafa 수임처 이름 → 사업자번호(없으면 빈 글자)."""
    from kafa.client_info import LABEL, clean
    cfg = settings(config_dir)
    fmap = {_clean(k): str(v) for k, v in (cfg.get("fields") or {}).items()}
    name_labels = [_clean(x) for x in cfg.get("name_labels") or []]
    kind_labels = [_clean(x) for x in cfg.get("kind_labels") or []]
    kind_values = {_clean(k): str(v) for k, v in (cfg.get("kind_values") or {}).items()}
    splits = {_clean(k): [str(x) for x in (v or [])] for k, v in (cfg.get("split_fields") or {}).items()}
    by_bizno = {_digits(b): n for n, b in known.items() if len(_digits(b)) == 10}
    by_name: dict[str, str] = {}
    for n in known:
        by_name.setdefault(norm_name(n), n)
    known_bizno = {n: _digits(b) for n, b in known.items()}
    gone = {norm_name(n) for n in removed}

    p = Plan(expected=int(data.get("expected") or 0), read=len(data["records"]), stopped=bool(data.get("stopped")),
             missed=int(data.get("missed") or 0))
    for label in data.get("other_labels") or []:          # 위하고 화면에 있지만 조각이 읽지 않은 칸(이름만)
        c = _clean(label)
        if c and c not in fmap:
            p.unused_labels.setdefault(c, 0)
    seen: set[str] = set()
    # 사업자번호로 못 맞추는 위하고 수임처 중 이름이 같은 것이 여럿이면 — 이름으로는 어느 것인지 모른다(맞추지 않는다)
    name_count: dict[str, int] = {}
    for rec in data["records"]:
        raw = {_clean(k): " ".join(str(v or "").split()) for k, v in (rec.get("labels") or {}).items()}
        nm = next((raw[k] for k in name_labels if raw.get(k)), "") or " ".join(str(rec.get("name") or "").split()) \
            or _name_from_item(rec.get("item", ""))
        if nm:
            name_count[norm_name(nm)] = name_count.get(norm_name(nm), 0) + 1
    dfields = {str(k): str(v) for k, v in (cfg.get("data_fields") or {}).items()}
    djoin = cfg.get("data_join") or {}
    dtax = str(cfg.get("data_tax_type") or "ty_addtax")
    tax_types = {str(k): str(v) for k, v in (cfg.get("tax_types") or {}).items()}
    dlink = [str(k) for k in cfg.get("data_link_keys") or []]
    for rec in data["records"]:
        raw = {_clean(k): " ".join(str(v or "").split()) for k, v in (rec.get("labels") or {}).items()}
        rdata = {str(k): " ".join(str(v or "").split()) for k, v in (rec.get("data") or {}).items()}
        name = next((raw[k] for k in name_labels if raw.get(k)), "") or " ".join(str(rec.get("name") or "").split()) \
            or _name_from_item(rec.get("item", ""))
        from kafa.clients import strip_code_prefix
        raw_name = name.strip()[:60]
        name = strip_code_prefix(raw_name)[:60]               # '[(109)] 갈비왕' → '갈비왕'(새 수임처로 더할 때도 이 이름)
        if not name:
            p.unnamed += 1
            continue
        fields: dict[str, str] = {}
        for label, value in raw.items():
            if label not in fmap and label not in splits and value and label not in name_labels and label not in kind_labels:
                p.unused_labels[label] = p.unused_labels.get(label, 0) + 1
        # 한 칸에 값이 둘(대표자이름 / 주민등록번호 …) — '/' 로 나눠 차례로
        for label, keys in splits.items():
            value = raw.get(label, "")
            if not value:
                continue
            for key, part in zip(keys, [x.strip() for x in value.split("/")]):
                if not part or key in fields:
                    continue
                if "*" in part:
                    p.masked += 1
                    continue
                fields[key] = part
        # 칸 이름 표(config) 순서대로 — 같은 kafa 칸에 여러 위하고 칸이 맞으면 앞의 것(사업장주소 > … > 주소). 화면 순서와 상관없다
        for label, key in fmap.items():
            value = raw.get(label, "")
            if not value or key in fields:
                continue
            if "*" in value:                      # 가려진 값(900101-1******) — 가져오면 kafa 의 온전한 값을 덮는다
                p.masked += 1
                continue
            fields[key] = value
        # 화면 데이터(콘솔 한 번에 읽기) — 칸 이름 표 data_fields · 이어 붙이기 data_join
        for dk, key in dfields.items():
            value = rdata.get(dk, "")
            if not value or key in fields:
                continue
            if "*" in value:
                p.masked += 1
                continue
            fields[key] = value
        for key, spec in djoin.items():
            parts = [rdata.get(k, "") for k in (spec or {}).get("keys") or []]
            if key not in fields and any(parts):
                fields[key] = str((spec or {}).get("sep", " ")).join(x for x in parts if x)
        if rdata.get(dtax) and tax_types.get(rdata[dtax]):
            fields["tax_type"] = tax_types[rdata[dtax]]
        for key in ("tel", "mobile", "fax", "tax_officer_tel"):      # '070 - 1234 - 5678' → '070-1234-5678'
            if key in fields:
                fields[key] = re.sub(r"\s*-\s*", "-", fields[key])
        if "engaged" in fields:
            e = _engaged(fields["engaged"])
            if e:
                fields["engaged"] = e
            else:
                fields.pop("engaged")
        values, warnings = clean(fields)
        shaky = {k for k in values if clean({k: fields[k]})[1]}
        kind = next((kind_values.get(_clean(raw[k]), "") for k in kind_labels if raw.get(k)), "") \
            or kind_values.get(_clean(rdata.get("__kind", "")), "")
        ent = Entry(wehago_name=name, fields=values, kind=kind, warnings=warnings, shaky=shaky,
                    links={k: rdata[k] for k in dlink if rdata.get(k)}, raw_name=raw_name)
        b = _digits(values.get("bizno"))
        if len(b) == 10 and b in by_bizno:
            ent.match, ent.how = by_bizno[b], "사업자번호"
        elif norm_name(name) in by_name:
            cand = by_name[norm_name(name)]
            # 이름이 같아도 사업자번호가 서로 있고 다르면 다른 사업자다 — 맞추지 않는다(남의 주민번호가 섞이지 않게)
            if name_count.get(norm_name(name), 0) > 1:
                p.ambiguous.append(name)
                continue
            if not (len(b) == 10 and len(known_bizno.get(cand, "")) == 10 and known_bizno[cand] != b):
                ent.match, ent.how = cand, "이름"
        if not ent.match and norm_name(name) in gone:          # kafa 에서 지운 수임처 — 다시 더하지 않는다('새 수임처'로는 된다)
            p.removed.append(name)
            continue
        key = ent.match or (b if len(b) == 10 else norm_name(name))
        if key in seen:
            p.duplicate += 1
            continue
        seen.add(key)
        for k in values:
            p.filled[LABEL[k]] = p.filled.get(LABEL[k], 0) + 1
        p.entries.append(ent)
    # 새로 더할 이름이 kafa 의 다른 수임처(사업자번호가 달라 맞추지 않은 곳)나 다른 새 수임처와 같아지면 — 위하고 이름 그대로
    # (앞 코드 표시를 떼서 서로 다른 두 사업자가 한 이름이 되지 않게 — 2026-12-16 검토)
    used = {n for n in known}
    counts: dict[str, int] = {}
    for e in p.new:
        counts[e.wehago_name] = counts.get(e.wehago_name, 0) + 1
    for e in p.new:
        if e.raw_name and e.raw_name != e.wehago_name and (e.wehago_name in used or counts[e.wehago_name] > 1):
            e.wehago_name = e.raw_name
    return p


def summary(p: Plan) -> dict:
    """화면에 보일 미리보기 — 이 PC 화면에서만(수임처 이름은 보이되 번호 · 주소는 넣지 않는다)."""
    return {
        "expected": p.expected, "read": p.read, "stopped": p.stopped, "unnamed": p.unnamed, "duplicate": p.duplicate,
        "matched": [{"name": e.match, "wehago": e.wehago_name, "how": e.how, "fields": len(e.fields)} for e in p.matched],
        "new": [{"name": e.wehago_name, "closed": e.closed, "fields": len(e.fields)} for e in p.new],
        "filled": dict(sorted(p.filled.items(), key=lambda kv: -kv[1])),
        "unused": dict(sorted(p.unused_labels.items(), key=lambda kv: -kv[1])),
        "warnings": sum(len(e.warnings) for e in p.entries), "masked": p.masked, "missed": p.missed,
        "ambiguous": sorted(set(p.ambiguous)), "removed": sorted(set(p.removed)),
    }


if __name__ == "__main__":          # python -m kafa.screen.wehago_clients > 조각.js — 화면 없이 조각만 뽑을 때
    import sys
    sys.stdout.write(prompt() if "--prompt" in sys.argv else script())
