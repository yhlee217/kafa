"""전표 검토의 '확정' 표시 — 이 PC 의 `_내부/reviewed.json` 에 둔다(여섯 번째 써 보기 중간).

예전에는 화면(브라우저 저장소)에만 있어 브라우저를 새로 띄우거나 수임처 이름을 바꾸면 확정한 건이 말없이 '확정 전'으로 돌아갔다.
모양은 화면과 같다 — {"파일#행": "거래일자|합계"} 또는 지운 전표 검토의 묶어 둔 표시 "?거래일자|합계|계정|제외|유형"(actions._held_fp).
열쇠의 '파일'은 받은자료 기준 '수임처폴더/파일.xlsx' 라 이름 바꾸기 · 합치기 때 앞 폴더 이름을 바꿔 따라간다(move_prefix).
값(거래일자 · 합계)은 전표 검토에도 있는 것이라 새 개인정보를 두지 않는다.

검토 뒤 고침(여섯 번째 써 보기):
- 판(version) — 쓸 때마다 커지는 수(밀리초 시각과 앞 판 + 1 가운데 큰 것). 화면은 자기가 본 · 쓴 판보다 옛 판을 버린다
  (늦게 온 읽기가 막 취소한 확정을 되살리지 않게).
- 읽지 못하면 쓰지 않는다 — 깨진 파일은 앞 사본(reviewed.json.bak)으로 되살리고, 둘 다 못 읽으면 StoreError(화면에 그 말).
  예전에는 빈 표시로 읽고 그 위에 써 모든 확정이 지워졌다. 바꾸기 전 파일은 늘 .bak 으로 남긴다.
"""
from __future__ import annotations

import json
import shutil
import threading
import time
from pathlib import Path

FILE = "reviewed.json"
BAK = "reviewed.json.bak"
_LOCK = threading.Lock()


class StoreError(Exception):
    """확정 표시 파일을 읽지 못했다 — 화면에 그대로 보여 줄 말."""


def _path(internal: Path) -> Path:
    return Path(internal) / FILE


def _parse(p: Path) -> tuple[dict, int]:
    """파일 하나를 읽는다 — 모양이 틀리면 ValueError."""
    data = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("marks", {}), dict):
        raise ValueError("모양이 다릅니다")
    marks = {str(k): str(v) for k, v in (data.get("marks") or {}).items() if isinstance(v, str) and v}
    try:
        ver = int(data.get("version") or 0)
    except (TypeError, ValueError):
        ver = 0
    return marks, ver


def _read(internal: Path) -> tuple[dict, int]:
    """(표시, 판). 본 파일이 깨졌으면 앞 사본으로 되살린다(되살린 것을 본 파일에 다시 쓴다). 둘 다 못 읽으면 StoreError."""
    p = _path(internal)
    bak = Path(internal) / BAK
    if not p.exists():
        return {}, 0
    try:
        return _parse(p)
    except (OSError, ValueError):
        pass
    try:
        marks, ver = _parse(bak)
    except (OSError, ValueError):
        raise StoreError("'확정' 표시 파일(_내부/reviewed.json)을 읽지 못했습니다 — 지우지 않으려고 저장을 멈췄습니다. "
                         "프로그램을 다시 켜 보고, 그래도 같으면 그 파일을 확인해 주세요.") from None
    try:
        shutil.copy2(p, p.with_name(FILE + ".broken"))     # 깨진 본 파일은 따로 남긴다(살펴볼 수 있게)
    except OSError:
        pass
    nv = _write(internal, marks, _next_version(ver), backup=False)   # 사본으로 되살린 것을 본 파일에(판은 새로 — 화면이 버리지 않게)
    return marks, nv


def _next_version(old: int) -> int:
    return max(int(old) + 1, int(time.time() * 1000))


def _write(internal: Path, marks: dict, version: int, *, backup: bool = True) -> int:
    p = _path(internal)
    p.parent.mkdir(parents=True, exist_ok=True)
    if backup and p.exists():
        shutil.copy2(p, Path(internal) / BAK)               # 바꾸기 전 것을 사본으로(다음에 본 파일이 깨지면 이것으로)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps({"version": int(version), "marks": marks}, ensure_ascii=False, indent=0), encoding="utf-8")
    tmp.replace(p)
    return int(version)


def load(internal: Path) -> dict:
    with _LOCK:
        return _read(internal)[0]


def load_versioned(internal: Path) -> tuple[dict, int]:
    """(표시, 판) — 화면이 옛 판을 버릴 수 있게."""
    with _LOCK:
        return _read(internal)


def version(internal: Path) -> int:
    with _LOCK:
        return _read(internal)[1]


def update(internal: Path, put: dict | None = None, drop=None, *, only_new: bool = False) -> dict:
    """put: 새로 적을 표시, drop: 지울 열쇠. only_new: 이미 있는 열쇠는 그대로(브라우저 저장소에서 처음 옮길 때)."""
    return update_versioned(internal, put, drop, only_new=only_new)[0]


def update_versioned(internal: Path, put: dict | None = None, drop=None, *, only_new: bool = False) -> tuple[dict, int]:
    """update 와 같고 (표시, 새 판)을 돌려준다. 읽지 못하면 StoreError — 아무것도 쓰지 않는다."""
    with _LOCK:
        marks, ver = _read(internal)
        for k in drop or []:
            marks.pop(str(k), None)
        for k, v in (put or {}).items():
            if not isinstance(v, str) or not v:
                continue
            if only_new and str(k) in marks:
                continue
            marks[str(k)] = v
        ver = _write(internal, marks, _next_version(ver))
        return marks, ver


def _new_key(rest: str, renamed: dict | None) -> str:
    """'파일#행'의 파일을 합치기 때 실제로 옮겨 간 이름으로(같은 이름이 있어 ' (합침)'을 붙인 파일)."""
    if not renamed:
        return rest
    f, sep, row = rest.rpartition("#")
    if not sep:
        return renamed.get(rest, rest)
    return renamed.get(f, f) + "#" + row


def move_prefix(internal: Path, old_dir: str, new_dir: str, *, merge: bool = False, renamed: dict | None = None) -> int:
    """'옛폴더/…' 열쇠를 '새폴더/…' 로(이름 바꾸기 · 합치기). merge 면 새 쪽에 같은 열쇠가 있을 때 새 쪽을 남긴다.
    renamed: 합치기가 실제로 옮긴 파일 이름 {옛폴더 안 상대 경로: 새폴더 안 상대 경로}(같은 이름이 있어 ' (합침)'을 붙인 것 — 검토 뒤 고침).
    옮긴 수."""
    if not old_dir or old_dir == new_dir:
        return 0
    with _LOCK:
        marks, ver = _read(internal)
        pre = old_dir + "/"
        olds = [k for k in marks if k.startswith(pre)]
        moved = 0
        for k in olds:
            v = marks.pop(k)
            nk = new_dir + "/" + _new_key(k[len(pre):], renamed)
            if merge and nk in marks:
                continue
            marks[nk] = v
            moved += 1
        if olds:
            _write(internal, marks, _next_version(ver))
        return moved


def move_keys(internal: Path, mapping: dict) -> int:
    """열쇠 대응표대로(달별로 나눈 파일 — 서버가 옮긴 열쇠). 옮긴 수."""
    if not mapping:
        return 0
    with _LOCK:
        marks, ver = _read(internal)
        n = 0
        for a, b in mapping.items():
            if a in marks:
                marks[str(b)] = marks.pop(a)
                n += 1
        if n:
            _write(internal, marks, _next_version(ver))
        return n
