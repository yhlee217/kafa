"""전표 검토의 '확정' 표시 — 이 PC 의 `_내부/reviewed.json` 에 둔다(여섯 번째 써 보기 중간).

예전에는 화면(브라우저 저장소)에만 있어 브라우저를 새로 띄우거나 수임처 이름을 바꾸면 확정한 건이 말없이 '확정 전'으로 돌아갔다.
모양은 화면과 같다 — {"파일#행": "거래일자|합계"} 또는 지운 전표 검토의 묶어 둔 표시 "?거래일자|합계|계정|제외|유형"(actions._held_fp).
열쇠의 '파일'은 받은자료 기준 '수임처폴더/파일.xlsx' 라 이름 바꾸기 · 합치기 때 앞 폴더 이름을 바꿔 따라간다(move_prefix).
값(거래일자 · 합계)은 전표 검토에도 있는 것이라 새 개인정보를 두지 않는다.
"""
from __future__ import annotations

import json
import threading
from pathlib import Path

FILE = "reviewed.json"
_LOCK = threading.Lock()


def _path(internal: Path) -> Path:
    return Path(internal) / FILE


def _read(internal: Path) -> dict:
    p = _path(internal)
    try:
        data = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    except (OSError, ValueError):
        return {}
    marks = data.get("marks") if isinstance(data, dict) else None
    return {str(k): str(v) for k, v in (marks or {}).items() if isinstance(v, str) and v}


def _write(internal: Path, marks: dict) -> None:
    p = _path(internal)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps({"marks": marks}, ensure_ascii=False, indent=0), encoding="utf-8")
    tmp.replace(p)


def load(internal: Path) -> dict:
    with _LOCK:
        return _read(internal)


def update(internal: Path, put: dict | None = None, drop=None, *, only_new: bool = False) -> dict:
    """put: 새로 적을 표시, drop: 지울 열쇠. only_new: 이미 있는 열쇠는 그대로(브라우저 저장소에서 처음 옮길 때)."""
    with _LOCK:
        marks = _read(internal)
        for k in drop or []:
            marks.pop(str(k), None)
        for k, v in (put or {}).items():
            if not isinstance(v, str) or not v:
                continue
            if only_new and str(k) in marks:
                continue
            marks[str(k)] = v
        _write(internal, marks)
        return marks


def move_prefix(internal: Path, old_dir: str, new_dir: str, *, merge: bool = False) -> int:
    """'옛폴더/…' 열쇠를 '새폴더/…' 로(이름 바꾸기 · 합치기). merge 면 새 쪽에 같은 열쇠가 있을 때 새 쪽을 남긴다. 옮긴 수."""
    if not old_dir or old_dir == new_dir:
        return 0
    with _LOCK:
        marks = _read(internal)
        pre = old_dir + "/"
        olds = [k for k in marks if k.startswith(pre)]
        moved = 0
        for k in olds:
            v = marks.pop(k)
            nk = new_dir + "/" + k[len(pre):]
            if merge and nk in marks:
                continue
            marks[nk] = v
            moved += 1
        if olds:
            _write(internal, marks)
        return moved


def move_keys(internal: Path, mapping: dict) -> int:
    """열쇠 대응표대로(달별로 나눈 파일 — 서버가 옮긴 열쇠). 옮긴 수."""
    if not mapping:
        return 0
    with _LOCK:
        marks = _read(internal)
        n = 0
        for a, b in mapping.items():
            if a in marks:
                marks[str(b)] = marks.pop(a)
                n += 1
        if n:
            _write(internal, marks)
        return n
