"""프로그램 화면의 일 — 배치 파일 없이 화면 안에서 하는 것들.

자료 넣기(수임처 폴더에 위하고 파일 넣기) · 폴더 열기 · AI 질문·답 · 업로드본 목록 · 조사표 가져오기.
모두 아버님 kafa 폴더(kafa/desk.py 의 Paths) 안에서만 읽고 쓴다. 거래처·수임처 이름은 이 PC 밖으로
나가지 않는다(화면은 127.0.0.1 전용).
"""
from __future__ import annotations

import base64
import contextvars
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path

DATA_EXT = (".xlsx", ".xls")          # 받은자료 목록 · 지우기(옛 형식도 보이고 지울 수 있게)
UPLOAD_EXT = (".xlsx",)                # 넣기 — 처리하기는 .xlsx 만 읽는다(pipeline.list_inbox)
MAX_FILE = 40 * 1024 * 1024          # 위하고 신용카드 파일 한 개 상한


class ActionError(Exception):
    """화면에 그대로 보여 줄 말."""


def _paths(ctx):
    from kafa.desk import Paths
    return Paths(ctx.base).ensure()


def _usable_name(name: str) -> str:
    """수임처 이름으로 쓸 수 있는지 — 폴더 이름과 같아야 한다('/' 등이 있으면 목록 이름과 폴더 이름이 갈라져 수임처가 둘로 보였다, H9)."""
    name = (name or "").strip()
    safe = _client_dir_name(name)
    if safe != name and name.rstrip(". ") == safe:
        raise ActionError(f"이름 끝에 점(.)은 쓸 수 없습니다(폴더 이름이 되지 않습니다) — '{safe}' 처럼 적어 주세요.")
    if safe != name:
        raise ActionError(f"이름에 \\ / : * ? \" < > | 같은 글자는 쓸 수 없습니다 — '{safe}' 처럼 바꿔 적어 주세요.")
    return name


def _client_dir_name(name: str) -> str:
    from kafa.fetch.plan import safe_name
    name = (name or "").strip()
    if not name:
        raise ActionError("수임처 이름을 적어 주세요.")
    safe = safe_name(name)
    if not safe or safe in (".", ".."):
        raise ActionError("쓸 수 없는 수임처 이름입니다.")
    return safe


_MONTHS: dict = {}


def file_months(paths, f: Path) -> dict[str, int]:
    """넣어 둔 파일의 거래 달별 건수 {YYYY-MM: 건수} — 위하고 다운로드본으로 못 읽으면 {}.
    한 번 읽은 것은 이 PC 에 기억한다(_내부/file_months.json — 고친 때 · 크기가 같으면 다시 읽지 않는다. 진행표가 느려지지 않게)."""
    from kafa.jsonstore import load_json
    try:
        st = f.stat()
    except OSError:
        return {}
    key = str(f.relative_to(paths.inbox)) if paths.inbox in f.parents else str(f)
    sig = [st.st_mtime_ns, st.st_size]
    store = paths.internal / "file_months.json"
    if not _MONTHS:
        _MONTHS.update(load_json(store, {}) or {})
    hit = _MONTHS.get(key)
    if hit and hit.get("sig") == sig:
        return dict(hit.get("months") or {})
    months: dict[str, int] = {}
    if f.suffix.lower() == ".xlsx":
        try:
            from kafa.io_wehago.month_split import month_of
            from kafa.io_wehago.reader import read_download_xlsx
            for r in read_download_xlsx(f):
                m = month_of(r)
                if m:
                    months[m] = months.get(m, 0) + 1
        except Exception:  # noqa: BLE001 — 형식이 다르면 모른다(처리하기가 알린다)
            months = {}
    _MONTHS[key] = {"sig": sig, "months": months}
    try:
        store.write_text(json.dumps(_MONTHS, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass
    return months


PROCESSED_FILE = "processed_files.json"
# 파일을 처음 처리한 때(같은 모양 그대로면 그대로) — '끝' 표시를 풀지 정할 때 표시 시각과 견준다(여섯 번째 써 보기 검토 뒤 고침).
# processed_files.json 과 따로 둔다: 전표 검토를 지우면 그것은 비워지지만 이것은 남아, 다시 처리해도 '새 건'으로 보지 않는다
PROCESSED_AT_FILE = "processed_at.json"


FAILED_FILE = "failed_files.json"


def record_failed(paths, read, failures: dict) -> None:
    """처리하기가 읽지 못한 파일(받은자료 기준 → 쉬운 까닭) — 그 파일의 앞 전표 검토 건이 남아도 '처리함'이 아니라 '읽지 못함'으로 보이게
    (네 번째 써 보기: 띠는 '읽지 못함'인데 작업 화면은 '처리함 · 다 했어요'). 이번에 읽은 파일은 지우고, 지운 파일도 정리한다."""
    from kafa.jsonstore import load_json
    store = paths.internal / FAILED_FILE
    data = load_json(store, {}) or {}
    for f in read:
        data.pop(str(Path(f).relative_to(paths.inbox)).replace("\\", "/"), None)
    for k, why in (failures or {}).items():
        k = str(k).replace("\\", "/")
        try:                                           # 고친 때 · 크기도 — 같은 이름으로 덮어 넣으면 더는 '읽지 못함'이 아니다(검토 후속)
            st = (paths.inbox / k).stat()
            data[k] = {"why": str(why), "mtime": st.st_mtime_ns, "size": st.st_size}
        except OSError:
            data[k] = {"why": str(why)}
    live = {k: v for k, v in data.items() if (paths.inbox / k).exists()}
    try:
        store.write_text(json.dumps(live, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


HIDDEN_FILE = "hidden_files.json"


def record_hidden(paths, read, hidden) -> None:
    """읽지 못한 파일의 옛 건과 겹쳐 전표 검토에서 뺀 건이 있는 파일 — 그 파일은 아직 '처리 전'(그 건을 검토하지 않았다).
    이번에 읽은 파일은 이번 결과로 바꾼다(반박 검토: 깨진 파일을 지운 뒤 처리하기 없이 업로드본을 만들어 검토하지 않은 건이 올라갔다)."""
    from kafa.jsonstore import load_json
    store = paths.internal / HIDDEN_FILE
    now = set(load_json(store, []) or [])
    now -= {str(Path(f).relative_to(paths.inbox)).replace("\\", "/") for f in read}
    now |= {str(x).replace("\\", "/") for x in hidden or ()}
    try:
        store.write_text(json.dumps(sorted(k for k in now if (paths.inbox / k).exists()), ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def hidden_files(paths) -> set:
    from kafa.jsonstore import load_json
    return set(load_json(paths.internal / HIDDEN_FILE, []) or [])


def failed_files(paths) -> dict:
    """읽지 못한 파일 → 쉬운 까닭. 그 뒤 파일이 바뀌었으면(같은 이름으로 다시 받아 덮어 넣음) 빼서 다시 '처리 전'으로 본다."""
    from kafa.jsonstore import load_json
    out = {}
    for k, v in (load_json(paths.internal / FAILED_FILE, {}) or {}).items():
        if isinstance(v, dict):
            try:
                st = (paths.inbox / k).stat()
            except OSError:
                continue
            if "mtime" in v and (st.st_mtime_ns != v.get("mtime") or st.st_size != v.get("size")):
                continue
            out[k] = str(v.get("why") or "")
        else:
            out[k] = str(v)
    return out


def record_processed(paths, files, since: str | None = None) -> None:
    """처리하기가 읽은 파일(받은자료 기준 상대 경로 → 고친 때 · 크기) — 전표 검토에 남을 건이 없던 파일(위하고가 다 정함 ·
    전표확정만 · 겹쳐서 다 빠짐)도 '처리함'으로 보이게(2026-12-16 사용성 점검 5차 검토).
    처음 처리한 때도 processed_at.json 에 — 같은 모양 그대로면 그 때를 지키고, 바뀌었거나 처음이면 지금(since 를 주면 그것, ''는 '예전').
    이미 '처리함'이던 파일인데 때 기록이 없으면(이 기록 전) '예전'('')으로 둔다."""
    from datetime import datetime as _dt
    from kafa.jsonstore import load_json
    store = paths.internal / PROCESSED_FILE
    data = load_json(store, {}) or {}
    at_store = paths.internal / PROCESSED_AT_FILE
    at = load_json(at_store, {}) or {}
    now = _dt.now().strftime("%Y-%m-%d %H:%M:%S")
    for f in files:
        f = Path(f)
        try:
            st = f.stat()
            rel = str(f.relative_to(paths.inbox)).replace("\\", "/")
        except (OSError, ValueError):
            continue
        sig = [st.st_mtime_ns, st.st_size]
        old = at.get(rel) if isinstance(at.get(rel), dict) else {}
        if list(old.get("sig") or []) != sig:
            stamp = since if since is not None else ("" if list(data.get(rel) or []) == sig else now)
            at[rel] = {"sig": sig, "at": stamp}
        data[rel] = sig
    live = {k: v for k, v in data.items() if (paths.inbox / k).exists()}   # 지운 · 보관한 파일은 정리
    try:
        store.write_text(json.dumps(live, ensure_ascii=False), encoding="utf-8")
        at_store.write_text(json.dumps(at, ensure_ascii=False), encoding="utf-8")   # 때 기록은 지운 파일도 남긴다(되살리면 그대로 쓰게)
    except OSError:
        pass


def processed_at(paths) -> dict:
    """{'수임처/파일': 처음 처리한 때 'YYYY-MM-DD HH:MM:SS'('' = 이 기록 전 · 예전)} — 지금 파일 모양과 같은 것만."""
    from kafa.jsonstore import load_json
    out = {}
    for k, v in (load_json(paths.internal / PROCESSED_AT_FILE, {}) or {}).items():
        if not isinstance(v, dict):
            continue
        try:
            st = (paths.inbox / k).stat()
        except OSError:
            continue
        if [st.st_mtime_ns, st.st_size] == list(v.get("sig") or []):
            out[k] = str(v.get("at") or "")
    return out


def processed_files(paths) -> set:
    """처리하기가 읽은 뒤 바뀌지 않은 파일(상대 경로 '수임처/파일')."""
    from kafa.jsonstore import load_json
    out = set()
    for k, sig in (load_json(paths.internal / PROCESSED_FILE, {}) or {}).items():
        try:
            st = (paths.inbox / k).stat()
        except OSError:
            continue
        if [st.st_mtime_ns, st.st_size] == list(sig or []):
            out.add(k)
    return out


def changed_files(paths) -> set:
    """처리하기가 읽은(또는 읽지 못한) 뒤 바뀐 파일 — 같은 이름으로 다시 받아 덮어 넣은 것. 전표 검토에 그 파일 건이 남아 있어도
    '처리함'이 아니라 다시 처리할 것으로 본다(반박 검토: 덮어 넣은 새 건이 검토 없이 업로드본으로 갔다)."""
    from kafa.jsonstore import load_json
    out = set()
    for k, sig in (load_json(paths.internal / PROCESSED_FILE, {}) or {}).items():
        try:
            st = (paths.inbox / k).stat()
        except OSError:
            continue
        if [st.st_mtime_ns, st.st_size] != list(sig or []):
            out.add(k)
    for k, v in (load_json(paths.internal / FAILED_FILE, {}) or {}).items():
        if isinstance(v, dict) and "mtime" in v:
            try:
                st = (paths.inbox / k).stat()
            except OSError:
                continue
            if st.st_mtime_ns != v.get("mtime") or st.st_size != v.get("size"):
                out.add(k)
    return out


def finish_blockers(ctx, only=None, files=None) -> list[str]:
    """업로드본을 만들면 안 되는 까닭(수임처마다 한 줄) — 읽지 못한 파일이 있거나, 처리한 뒤 바뀐 파일이 있으면
    그 파일 건이 전표 검토를 거치지 않고 업로드본에 들어간다(반박 검토 — 고른 '올리지 않음'이 무시되고 올라갔다)."""
    from kafa.pipeline.runner import resolve_client
    paths = _paths(ctx)
    bad, changed = failed_files(paths), changed_files(paths)
    who = lambda k: resolve_client(paths.inbox, paths.inbox / k)     # 받은자료 바로 아래 '고객C.xlsx'도(반박 검토)
    out = []
    names = {c["name"]: _client_dir_name(c["name"]) for c in clients_overview(ctx)}
    # 처리하기가 읽을 모든 파일(하위 폴더 · 받은자료 바로 아래 포함 — list_inbox) 중 아직 처리 전인 것(반박 검토: 수임처 폴더 바로 아래만 봤다)
    from kafa.pipeline.runner import list_inbox
    try:
        from kafa.screen.server import sheet_state
        in_sheet = {str(r.get("file") or "") for r in sheet_state(ctx)["rows"]}
    except Exception:  # noqa: BLE001
        in_sheet = set()
    done = (in_sheet | processed_files(paths)) - changed - hidden_files(paths)
    fresh_all = []
    for p_ in list_inbox(paths.inbox, paths.internal, None, None):
        k = str(p_.relative_to(paths.inbox)).replace("\\", "/")
        if k not in done and k not in bad and k not in changed:
            fresh_all.append(k)
    for k in list(bad) + list(changed) + fresh_all:
        names.setdefault(who(k), who(k))
    for name, folder in names.items():
        if only and name not in only and folder not in only:
            continue
        mine_bad = sorted(Path(k).name for k in bad if who(k) in (name, folder) and (files is None or k in set(files) or not file_month(paths, paths.inbox / k)))
        pick = (lambda k: True) if files is None else (lambda k: k in set(files))   # 달을 골라 만들면 그 달 파일만 본다
        mine_new = sorted(Path(k).name for k in changed if who(k) in (name, folder) and k not in bad and pick(k))
        fresh = [Path(k).name for k in fresh_all if who(k) in (name, folder) and pick(k)]
        if mine_bad:
            out.append(f"{name} — 읽지 못한 파일({', '.join(mine_bad[:3])})이 있습니다. 위하고에서 다시 받아 같은 이름으로 넣고 처리해 주세요")
        elif mine_new or fresh:
            out.append(f"{name} — 처리하기 전 파일({', '.join((mine_new + fresh)[:3])})이 있습니다. 처리하기를 먼저 해 주세요")
    return out


def _waiting_months(paths, folder: Path) -> dict[str, int]:
    """처리 전 파일 수를 거래 달마다 {YYYY-MM: 파일 수} — 자료 넣기가 '3개(12월분 1개 포함)'로 적게(다섯 번째 써 보기 낮음). 달을 모르면 뺀다."""
    out: dict[str, int] = {}
    for f in _waiting(folder):
        m = file_month(paths, f)
        if m:
            out[m] = out.get(m, 0) + 1
    return out


def _names_month(stem: str, month: str) -> bool:
    """파일 이름이 이미 그 달을 말하나 — '가나상사_12월' · '2026년 12월' · '2026-12' · '202612'."""
    y, mm = month.split("-")
    m = int(mm)
    return bool(re.search(rf"(?<!\d)0?{m}\s*월", stem) or re.search(rf"{y}\s*[-._]?\s*{mm}(?!\d)", stem))


def _month_dest(folder: Path, stem: str, month: str) -> Path:
    """달별로 나눠 넣는 파일의 이름 — 이름에 이미 그 달이 있으면 달을 다시 붙이지 않는다
    ('가나상사_12월_2026년12월.xlsx'처럼 달이 두 번 들어갔다 — 다섯 번째 써 보기 낮음). 같은 이름이 있으면 ' (2)'."""
    y, mm = month.split("-")
    base = stem if _names_month(stem, month) else f"{stem}_{y}년{int(mm):02d}월"
    dest = folder / f"{base}.xlsx"
    n = 2
    while dest.exists():
        dest = folder / f"{base} ({n}).xlsx"
        n += 1
    return dest


def file_month(paths, f: Path) -> str:
    """그 파일의 달 — 거래가 가장 많은 달(모르면 '')."""
    m = file_months(paths, f)
    best = ""
    for k, v in m.items():                               # 건수가 같으면 먼저 나온 달 — 업로드본 기간(pipeline._period_of)과 같게
        if not best or v > m[best]:
            best = k
    return best


def count_month(month: str, current: str, marked: set) -> str:
    """처리 전 파일을 셀 달 — 파일의 거래 달. 다만 이번 차례보다 뒤 달이거나 이미 '위하고에 올렸음' 표시한 달이면 이번 차례 달로
    (그 달 화면은 아직 없거나 끝나서 — 파일이 어디에도 안 보이게 되지 않게). 달을 모르면 이번 차례 달."""
    if not month or month > current or month in marked:
        return current
    return month


def _done_inbox(ctx, paths) -> set:
    """처리한 받은 파일('수임처/파일') — 전표 검토에 건이 있거나 처리하기가 읽은 뒤 바뀌지 않은 것(덮어 넣은 · 겹쳐 뺀 파일은 빼고).
    수임처 상세의 넣은 파일 '처리함'과 목록의 '처리하지 않은 파일'이 같은 셈을 쓴다."""
    try:
        from kafa.screen.server import sheet_state
        done = {str(r.get("file") or "") for r in sheet_state(ctx)["rows"]}
    except Exception:  # noqa: BLE001
        done = set()
    done |= processed_files(paths)
    return done - (changed_files(paths) | hidden_files(paths))


def _waiting(folder: Path) -> list[Path]:
    if not folder.is_dir():
        return []
    return sorted(p for p in folder.iterdir()
                  if p.is_file() and p.suffix.lower() in DATA_EXT and not p.name.startswith("~$"))


# ── 홈 · 수임처 ──

def clients_overview(ctx) -> list[dict]:
    """수임처 목록 — 조사표 · 기본 정보 · 받은자료 폴더 · 처리 이력 · 지금 전표 검토에 있는 곳을 합친다.
    받은자료 폴더를 탐색기에서 지워도 다른 곳에 남아 있으면 목록에 남기고 'folder': False 로 알린다.
    프로그램에서 '수임처 삭제'를 한 곳은 처리 이력 · 전표 검토만으로는 되살리지 않는다(kafa.db 의 삭제 기록 —
    휴지통은 비울 수 있어 거기에 기대지 않는다). 같은 이름을 폴더 · 조사표 · 기본 정보로 다시 만들면 삭제 기록을 지운다."""
    from kafa.config_loader import client_profile, load_clients
    paths = _paths(ctx)
    bad_now = failed_files(paths)
    load_clients.cache_clear()
    own_props = load_clients(ctx.config_dir).get("clients") or {}
    registered = set(own_props)
    folders = {p.name for p in paths.inbox.iterdir() if p.is_dir()}
    cards = _card_counts()
    from kafa.client_info import load_all as load_info
    from kafa.screen.cleanup import final_filing
    from kafa.screen.cleanup import groups as cleanup_groups
    infos = load_info()
    from kafa import client_accounts
    from kafa.client_basics import counts as basics_counts
    try:
        basics = basics_counts()                      # 위하고 기초정보 건수(목록 '기초정보' 칸) — 파일이 그대로면 기억해 둔 것으로(2026-12-20 로딩 최적화)
    except Exception:  # noqa: BLE001 — 못 읽으면 칸만 빈다
        basics = {}
    out = []
    active = registered | folders | set(infos)
    removed = _removed_clients(ctx)
    for name in active & removed:                    # 같은 이름으로 다시 만들었다 — 삭제 기록을 지운다
        _set_removed(ctx, name, False)
    for name in sorted(active | (_traces(ctx) - removed)):
        prof = client_profile(name, ctx.config_dir)
        kind = "법인" if prof.get("client_type") == "corporate" else "개인"
        emp = "직원 있음" if prof.get("has_employees", True) else "직원 없음"
        emp_known = prof.get("has_employees_by") != "default"      # 정하지 않은 직원 칸은 '모름(기본 있음)'(두 번째 써 보기)
        own = own_props.get(name) or {}
        # 조사표(또는 새 수임처 · 상세)로 구분 · 직원을 정했나 — 속성 파일에 이름만 있는 곳(합치기 · 메모)은 아니다(두 번째 써 보기 낮음)
        surveyed = isinstance(own, dict) and ("client_type" in own or "has_employees" in own)
        out.append({"name": name, "registered": name in registered, "surveyed": surveyed, "profile": f"{kind}사업자 · " + (emp if emp_known else f"직원 여부 모름({'있는' if prof.get('has_employees', True) else '없는'} 것으로 봄)"),   # 열한 번째 써 보기 낮음
                    # 사람이 정하지 않은 구분(이름으로 짐작 · 기본값) — 목록이 흐리게 '개인(이름으로 짐작)'(세 번째 써 보기 낮음)
                    "kind_guessed": prof.get("client_type_by") == "name" or (not (isinstance(own, dict) and "client_type" in own) and prof.get("matched_by") != "name_variant"),
                    "kind": kind, "employees": emp.replace("직원 ", "") if emp_known else f"모름 — {'있는' if prof.get('has_employees', True) else '없는'} 것으로 처리", "note": str(prof.get("note") or ""),
                    "bizno": (infos.get(name) or {}).get("bizno", ""), "ceo": str((infos.get(name) or {}).get("ceo") or ""), "engaged": (infos.get(name) or {}).get("engaged", ""),
                    # 검증 숫자가 맞지 않는 사업자번호 — 저장할 때만 알렸다. 목록에 '확인' 꼬리표(열 번째 써 보기 낮음)
                    "bizno_bad": _bizno_bad((infos.get(name) or {}).get("bizno", "")),
                    "terminated_on": str((infos.get(name) or {}).get("terminated_on") or ""),
                    "waiting": len(_waiting(paths.inbox / name)), "waiting_months": _waiting_months(paths, paths.inbox / name), "cards": cards.get(name, 0),
                    "unreadable": sum(1 for k in bad_now if k.split("/", 1)[0] == name),   # 읽지 못한 파일 — 자료 넣기 배지 빨강(다섯 번째 써 보기)
                    "archived": _archived_count(paths, name),   # 처리해 보관함으로 옮긴 원본 — '넣은 파일 —/없음'으로만 보였다(아홉 번째 써 보기 낮음)
                    "folder": name in folders,
                    "basics": {"일반": (basics.get(name) or {}).get("일반", 0), "금융": (basics.get(name) or {}).get("금융", 0),
                               "계정": len(((client_accounts.load(name) or {}).get("accounts")) or {}),
                               # 직접 추가가 있을 때만 — 어디서나 '가져온 4 · 직접 추가 1'(열 번째 써 보기 낮음)
                               **({"계정_직접": n} if (n := len(((client_accounts.load(name) or {}).get("custom")) or {})) else {})},
                    "final": final_filing(infos.get(name) or {}, prof.get("client_type") == "corporate", config_dir=ctx.config_dir)})
    # 정리(삭제)를 권하지 않는 곳 — 처리하지 않은 받은자료나 위하고에 올리지 않은 업로드본이 남았다(열한 번째 써 보기 중간:
    # 11월 파일이 남은 곳에 '정리해도 됩니다'라 했다). 신고 기한이 지났어도 '정리 가능'으로 세지 않는다
    if any(c.get("final") and c["final"].get("past") for c in out):
        open_ups: dict = {}
        for u in list_uploads(ctx, names={_client_dir_name(c["name"]): c["name"] for c in out}):
            if not u.get("marked") and not u.get("foreign"):
                open_ups[u.get("display") or u["client"]] = open_ups.get(u.get("display") or u["client"], 0) + 1
        done, bad = _done_inbox(ctx, paths), failed_files(paths)
        for c in out:
            f = c.get("final")
            if f and f.get("past") and (c.get("waiting") or open_ups.get(c["name"])):
                # 받은자료의 파일을 처리한 것 · 안 한 것으로 나눈다 — 처리해 전표 검토에 있는 파일까지 '처리하지 않은 파일'이라 했다
                # (열한 번째 중간 반박 검토: 상세의 넣은 파일은 '처리함'). 처리한 파일은 업로드본을 아직 만들지 않은 것
                folder = _client_dir_name(c["name"])
                rels = [f"{folder}/{p.name}" for p in _waiting(paths.inbox / folder)]
                fresh = sum(1 for r in rels if r not in done or r in bad)
                held = len(rels) - fresh
                f["left"] = " · ".join(x for x in (f"처리하지 않은 파일 {fresh}개" if fresh else "",
                                                  f"업로드본을 만들지 않은 파일 {held}개" if held else "",
                                                  f"올리지 않은 업로드본 {open_ups[c['name']]}개" if open_ups.get(c["name"]) else "") if x)
    together = cleanup_groups(out, infos, config_dir=ctx.config_dir)    # 같은 대표 · 같은 이름 줄기(1호점 · 2호점)
    from kafa.screen.cleanup import same_ceo, similar_names
    alike = similar_names(out)                       # 법인 표기 · 띄어쓰기만 다른 이름 — 같은 곳인지 확인(두 번째 써 보기)
    for c in out:
        c["group"] = together.get(c["name"], [])
        c["group_ceo"] = bool(c["group"]) and same_ceo(c["name"], c["group"], infos)   # 대표자가 같다는 근거가 있을 때만 '같은 대표'
        # 법인이 둘 이상 묶이면 한 사람의 지점 이야기가 아니다 — 안내를 낮춘다(여덟 번째 써 보기 낮음)
        kinds = {x["name"]: x["kind"] for x in out}
        c["group_corp"] = sum(1 for n in [c["name"], *c["group"]] if kinds.get(n) == "법인") >= 2
        # 같은 사업자의 지점(사업자번호 앞 10자리가 모두 같음)일 때만 '사업장 N곳' — 사업자번호가 다른 두 법인도 '사업장 2곳'이었다(아홉 번째 써 보기 중간)
        biz = [re.sub(r"\D", "", str((infos.get(n) or {}).get("bizno") or ""))[:10] for n in [c["name"], *c["group"]]]
        c["group_same_biz"] = bool(c["group"]) and all(len(b) == 10 for b in biz) and len(set(biz)) == 1
        # 묶음 안의 해지 · 폐업한 곳 — 안내 · 칩 셈에서 뺀다(열 번째 써 보기 중간: 해지한 곳과 '내년에도 한꺼번에 신고'를 권했다)
        c["group_ended"] = [n for n in c["group"] if (infos.get(n) or {}).get("engaged") == "해지"
                            or next((x.get("final") for x in out if x["name"] == n), None)]
        # 까닭을 가른다 — 폐업만 하고 수임 중인 곳까지 '(해지)'라 했다(반박 검토)
        c["group_ended_why"] = {n: ("해지" if (infos.get(n) or {}).get("engaged") == "해지" else "폐업") for n in c["group_ended"]}
        c["similar"] = alike.get(c["name"], [])
    # 예전 이름 — 목록 찾기가 바꾸기 전 이름 · 합쳐 온 이름으로도 찾는다(열한 번째 써 보기 낮음: '가나상사'를 치면 '없습니다'였다).
    # 합쳐 온 곳은 남긴 쪽의 예전 이름이 아니다 — 따로(merged_from) 두어 '(합쳐 온 곳: …)'으로 보인다(반박 검토)
    former, merged = _former_by_client(paths, {c["name"] for c in out})
    for c in out:
        c["former"] = former.get(c["name"], [])
        c["merged_from"] = merged.get(c["name"], [])
    return out


def _former_by_client(paths, now: set) -> tuple[dict, dict]:
    """지금 수임처 이름 → (예전 이름 목록, 합쳐 온 이름 목록). 이름 바꾸기 · 합치기 기록을 이어 따라가고, 길에 합치기가 하나라도
    있으면 합쳐 온 이름(남긴 쪽의 예전 이름이 아니다 — 업로드본 꼬리표와 같은 뜻). 지금도 있는 이름은 빼고."""
    from kafa.jsonstore import load_json
    try:
        data = load_json(paths.internal / RENAMED_FILE, {}) or {}
    except Exception:  # noqa: BLE001
        return {}, {}
    former: dict = {}
    merged: dict = {}
    for old, rec in (data.items() if isinstance(data, dict) else []):
        if old in now or not isinstance(rec, dict):
            continue
        to, seen, via_merge = rec.get("to"), {old}, rec.get("how") == "merge"
        while to and to not in now and isinstance(data.get(to), dict) and to not in seen:
            seen.add(to)
            via_merge = via_merge or data[to].get("how") == "merge"
            to = data[to].get("to")
        if to in now:
            (merged if via_merge else former).setdefault(to, []).append(str(old))
    return {k: sorted(v) for k, v in former.items()}, {k: sorted(v) for k, v in merged.items()}


def overview(ctx) -> dict:
    """홈 화면 — 이번 달 어디까지 왔는지."""
    from kafa.desk import QUESTION_FILE, find_sheet, read_sheet
    paths = _paths(ctx)
    clients = clients_overview(ctx)
    sheet = find_sheet(paths)
    sheet_rows = sheet_left = 0
    rows = None
    if sheet is not None:
        try:
            rows = read_sheet(sheet)
            sheet_rows = len(rows)
            sheet_left = sum(1 for r in rows if not r["chosen"] and not str(r["exclude"]).strip())
        except Exception:  # noqa: BLE001 — 전표 검토가 깨져도 홈은 그린다
            sheet_rows = -1
    q = paths.claude / QUESTION_FILE
    # 처리하지 않은 파일 — 달과 상관없이(다섯 번째 써 보기 중간: 지난 달을 보면 [모두 처리하기]가 새 자료가 '없다'고 했다)
    from kafa.progress import default_period
    now_period = default_period()
    fresh: dict[tuple, int] = {}
    done = processed_files(paths) - changed_files(paths)
    bad = failed_files(paths)
    in_sheet = {str(r.get("file") or "") for r in rows or []}
    for c in clients:
        folder = _client_dir_name(c["name"])
        for f in _waiting(paths.inbox / folder):
            rel = f"{folder}/{f.name}"
            # 처리하기가 읽는 파일만(list_inbox 와 같게 .xlsx) — 옛 .xls 는 처리하지 못해 '새 파일 — 처리할까요?'가 누를 때마다 다시 나왔다
            # (다섯 번째 써 보기 검토). 그런 파일은 수임처 화면의 '읽지 못하는 파일' 알림이 따로 알린다
            if f.suffix.lower() != ".xlsx" or rel in bad or rel in done or rel in in_sheet:
                continue
            k = (c["name"], file_month(paths, f) or now_period)
            fresh[k] = fresh.get(k, 0) + 1
    return {
        "fresh": [{"client": n, "period": m, "files": k} for (n, m), k in sorted(fresh.items())],
        "base": str(paths.base),
        "clients": len(clients), "registered": sum(1 for c in clients if c.get("surveyed")),   # 조사표로 구분 · 직원을 정한 곳(두 번째 써 보기 낮음)
        "helper_version": helper_info(ctx).get("version", ""),     # 이 PC 의 도우미 파일 판 — Edge 가 쓰는 판이 낮으면 홈에 '다시 로드'(Edge 는 저절로 다시 읽지 않는다)
        "waiting_files": sum(c.get("waiting", 0) for c in clients),
        "waiting_clients": sum(1 for c in clients if c.get("waiting")),
        "sheet": sheet is not None, "sheet_rows": sheet_rows, "sheet_left": sheet_left,
        # 담당자가 이미 고른 건만 걸린 질문은 빼고(세 번째 써 보기 중간). 전표 검토가 없으면(모두 업로드본) 남은 건 없음 — 아홉 번째 써 보기 중간
        "questions": _question_count(q, [] if sheet is None else rows, paths.internal, paths.inbox),
        "uploads": len(list_uploads(ctx)),
        "claude_auto": claude_auto_ready(ctx),
        "claude_key": claude_key_ready(ctx),
        # 넣어 두고 아직 채우지 않은 AI 답(채울 계정) — 새 파일 없이 [모두 처리하기]를 누르면 '답을 채웁니다'로 묻는다(열한 번째 써 보기 중간)
        "ai_answers": len(_answers_to_fill(paths, rows if sheet is not None else [])[0]) if sheet_rows != -1
        else len(_waiting_answer_ids(paths.claude, fill_only=True)),     # 전표 검토를 못 읽으면 넣어 둔 답 수 그대로
        "office": _office_name(),                       # 관리 › 설정의 사무실 이름(수임처에 보내는 글의 보내는 사람)
        "automation": _automation(),                    # 자동화 창(기본 끔) — 끄면 '위하고에서 자동 받기' 단추를 숨긴다
    }


def _office_name() -> str:
    try:
        from kafa.office import load_name
        return load_name() or ""
    except Exception:  # noqa: BLE001 — 없거나 깨졌으면 빈 이름
        return ""


# ── 자료 넣기 ──

def add_client_folder(ctx, name: str) -> dict:
    """수임처 폴더 만들기 — 이미 있었는지 · 이름이 바뀌었는지도 돌려준다(화면이 알린다)."""
    paths = _paths(ctx)
    folder = paths.inbox / _client_dir_name(name)
    existed = folder.is_dir()
    known = existed or _known_client(ctx, folder.name)
    folder.mkdir(parents=True, exist_ok=True)
    if not known:                                         # 새 수임처 — 같은 이름의 예전 이름 기록 · 지운 곳을 가리키던 기록을 지운다(검토 뒤 고침)
        _forget_renamed(ctx, folder.name)
    return {"ok": True, "client": folder.name, "created": not existed, "renamed": folder.name != str(name or "").strip()}


def save_upload(ctx, client: str, filename: str, data_b64: str, force: bool = False, how: str = "직접 넣기",
                months=None, period: str = "") -> dict:
    """위하고에서 받은 신용카드 파일을 1_받은자료/<수임처>/ 에 넣는다. 같은 이름이 있으면 번호를 붙인다.
    넣기 전에 거래가 이미 처리했거나 넣어 둔 자료와 겹치는지 본다 — 겹치면 넣지 않고 알린다(force 면 그래도 넣는다).
    겹친 건은 넣어도 처리하기 · 업로드본 만들기가 한 번만 쓴다(dup_guard)."""
    paths = _paths(ctx)
    folder = paths.inbox / _client_dir_name(client)
    name = Path(str(filename or "").replace("\\", "/")).name
    is_grid = Path(name).suffix.lower() == ".json"         # 위하고 표 읽기(카드 Code — 2026-12-19 사용자: 수집할 때 그 정보도)
    if not name or (Path(name).suffix.lower() not in DATA_EXT and not is_grid):
        # 무엇을 넣으면 되는지 한 줄로(열한 번째 써 보기 낮음) — 카드사 이용내역 모양일 때만 '개인카드 넣기'를 덧붙인다
        card_like = Path(name).suffix.lower() in (".csv", ".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp")
        raise ActionError("넣을 수 없는 파일입니다 — 위하고에서 받은 신용카드 엑셀(.xlsx)을 넣어 주세요."
                          + (" 대표자 개인카드 이용내역이면 '개인카드 넣기'로 넣어 주세요." if card_like else ""))
    try:
        raw = base64.b64decode(data_b64 or "", validate=True)
    except (ValueError, TypeError) as e:
        raise ActionError("파일을 읽지 못했습니다. 다시 넣어 주세요.") from e
    if not raw:
        raise ActionError("빈 파일입니다.")
    if len(raw) > MAX_FILE:
        raise ActionError("파일이 너무 큽니다(40MB 넘음).")
    if is_grid:
        return _upload_grid_read(ctx, client, raw)
    keys = _inspect_upload(ctx, raw, Path(name).suffix.lower())   # 위하고 자료가 아니면 넣지 않는다(그래도 넣기로도)
    # 읽지 못한 파일을 같은 이름으로 다시 넣으면 그 자리에 덮어 넣는다 — 전표 검토의 그 파일 건(고친 칸까지)이 그대로 이어진다
    # (반박 검토: '(2)'로 따로 저장돼 겹친 새 파일로 빠지고, 검토하지 않은 채 업로드본으로 갔다). 겹침 · 달 확인은 하지 않는다(같은 자료다)
    replace = (folder / name).exists() and f"{folder.name}/{name}" in failed_files(paths)
    if replace:                                       # 같은 자료일 때만 — 앞서 그 파일로 만든 전표 검토의 달이 새 파일에 다 있어야(다른 달 파일이 덮지 않게, 반박 검토)
        try:
            from kafa.screen.server import sheet_state
            from kafa.io_wehago.month_split import month_of
            held_m = {str(r.get("date") or "")[:7] for r in sheet_state(ctx)["rows"] if r.get("file") == f"{folder.name}/{name}"} - {""}
            new_m = {month_of(r) for r in _rows_of_raw(ctx, raw)} - {"", None}
            replace = not held_m or held_m <= new_m
        except Exception:  # noqa: BLE001 — 모르면 덮어 넣지 않는다(새 이름으로)
            replace = False
    if replace:
        (folder / name).write_bytes(raw)
        from kafa import progress as pg
        months_got = file_months(paths, folder / name)
        _log_collect(paths, folder.name, months_got, how, name)
        return {"ok": True, "client": folder.name, "file": name, "months": months_got, "current": pg.default_period(), "replaced": True}
    # 달별로 나눠 넣기(사용자 2026-12-17) — 여러 달이 든 파일(한 해 치 등)은 달마다 건수 · 상태를 보이고 고른 달만 넣는다.
    # 카드 매입은 거래한 날짜의 달로 처리한다 — 신고 기간이 지난 달 · 이미 위하고에 올린 달을 다시 넣으면 두 번 들어간다
    if how != "개인카드":
        plan = _month_plan(ctx, client, raw, period)
        from kafa.screen.grid_intake import grid_month
        by_grid = [p["month"] for p in plan if grid_month(ctx, _client_dir_name(client), p["month"])
                   and (months is None or p["month"] in [str(m) for m in months])]
        if by_grid:                                         # 그 달은 위하고 표 읽기로 넣었다 — 엑셀을 또 넣으면 같은 거래가 두 번(검토)
            raise ActionError(f"{', '.join(f'{m[:4]}년 {int(m[5:])}월' for m in by_grid)}은 위하고 표 읽기로 이미 넣은 달이라 엑셀은 넣지 않습니다"
                              " — 같은 거래가 두 번 올라가지 않게. 엑셀로 바꾸려면 받은자료의 '_위하고표' 파일을 지운 뒤(처리 전일 때) 넣어 주세요.")
        # 화면(지금 보는 달을 늘 보낸다)에서는 신고 기간이 지난 달이 든 파일을 한 달짜리여도 창으로 — 그 달은 고를 수 없다
        # (같은 자료가 파일 모양에 따라 갈리지 않게, 검토 후속). 달 없이 오는 넣기(프로그램 안 호출)는 예전대로
        if months is None and plan and (len(plan) > 1 or (period and (plan[0]["month"] != period
                                                                      or plan[0]["state"] == "filed"))):
            if not force:
                # 다른 수임처에 넣어 둔 · 처리한 자료와 겹치면 먼저 묻는다(수임처를 잘못 골랐을 수 있다 — 검토 후속).
                # 이 수임처 안에서 겹친 건은 달별로 넣을 때 말없이 뺀다(month_split.pick)
                # 새 거래는 넣을 수 있는 달 것만, 달을 고르기 전이라 여러 달이면 '최대'(반박 검토 낮음: 신고가 지난 달까지 셌다)
                filed = {p["month"] for p in plan if p["state"] == "filed"}
                found = _overlaps(ctx, raw, Path(name).suffix.lower(), keys, skip_months=filed, own=folder.name)
                others = [x for x in (found or {}).get("found", []) if x["client"] != folder.name]
                if others:
                    dup = {"rows": found["rows"], "found": others, "other_any": True,
                           "other_client": max(x["rows"] for x in others) * 2 >= found["rows"],
                           "new": found.get("new", 0), "new_names": found.get("new_names", []),
                           "new_upto": sum(1 for p in plan if p["state"] != "filed") > 1}
                    return {"ok": False, "duplicate": dup, "file": name, "client": _client_dir_name(client)}
            return {"ok": False, "split": {"file": name, "client": _client_dir_name(client), "period": period, "months": plan}}
        if months is not None:
            return _save_months(ctx, client, name, raw, [str(m) for m in months], plan, how)
    if not force:
        found = _overlaps(ctx, raw, Path(name).suffix.lower(), keys, own=folder.name)
        if found and found["found"]:
            # 다른 수임처에 넣어 둔 · 처리한 자료와만 겹치면 — 수임처를 잘못 고른 것일 수 있다(사용성 점검 5차)
            mine = [x for x in found["found"] if x["client"] == folder.name]
            others = [x for x in found["found"] if x["client"] != folder.name]
            # 우연한 한두 건(정기결제 등)이 아니라 새 파일 거래의 절반 넘게 다른 수임처 것과 같을 때만(5차 검토)
            found["other_client"] = not mine and bool(others) and max(x["rows"] for x in others) * 2 >= found["rows"]
            found["other_any"] = bool(others)
            return {"ok": False, "duplicate": found, "file": name, "client": _client_dir_name(client)}
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / name
    n = 2
    while dest.exists():
        dest = folder / f"{Path(name).stem} ({n}){Path(name).suffix}"
        n += 1
    dest.write_bytes(raw)
    from kafa import progress as pg
    months = file_months(paths, dest)
    _log_collect(paths, folder.name, months, how, dest.name)
    return {"ok": True, "client": folder.name, "file": dest.name, "months": months, "current": pg.default_period(),
            "marked": _marked_months(paths, folder.name, months)}


def _marked_months(paths, folder: str, months) -> list[str]:
    """넣은 거래 달 가운데 이미 '위하고에 올림'으로 표시한 달 — 넣을 때 알린다(아홉 번째 써 보기 낮음: 처리한 뒤에야 끝 표시를 풀었다고 했다)."""
    from kafa import progress as pg
    marks = pg.load_marks(paths.internal)
    return sorted(m for m in (months or {}) if any(_client_dir_name(k) == folder for k in (marks.get(str(m)) or {})))


def _rows_of_raw(ctx, raw: bytes):
    """넣는 파일의 거래 — 요청마다 다른 임시 파일로 읽는다(동시에 넣어도 섞이지 않게, 검토 후속)."""
    from kafa.io_wehago.reader import read_download_xlsx
    internal = _paths(ctx).internal
    internal.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(suffix=".xlsx", prefix="_넣기_", dir=str(internal))
    os.close(fd)                 # Windows 는 열려 있는 파일을 지우지 못한다 — 핸들을 먼저 닫는다
    tmp = Path(name)
    try:
        tmp.write_bytes(raw)
        return read_download_xlsx(tmp)
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


def _month_plan(ctx, client: str, raw: bytes, period: str = "") -> list[dict]:
    """파일에 든 달마다 — 건수 · 상태(now 처리할 달 · open 같은 신고 기간 · done 이미 위하고 올림 · filed 신고 기간 지남 · later 아직 차례 아님)."""
    from kafa import progress as pg
    from kafa.config_loader import client_profile
    from kafa.io_wehago.month_split import month_of
    rows = _rows_of_raw(ctx, raw)
    counts: dict[str, int] = {}
    for r in rows:
        m = month_of(r)
        if m:
            counts[m] = counts.get(m, 0) + 1
    if not counts:
        return []
    current = pg.default_period()
    want = str(period or "").strip() or current
    cycle, _ = pg.vat_cycle(client_profile(client, ctx.config_dir), ctx.config_dir)
    vat = pg.next_vat(cycle, config_dir=ctx.config_dir) or {}
    # 다음 부가세 신고에 드는 첫 달 — 그 앞 달은 신고 기간이 지났다. 신고 달력이 없으면 아무 달도 막지 않는다(검토 후속)
    first_open = min(vat.get("months") or [""])
    marks = pg.load_marks(_paths(ctx).internal)
    out = []
    for m, n in sorted(counts.items()):
        if m < first_open:
            st = "filed"
        elif (marks.get(m) or {}).get(client) or (marks.get(m) or {}).get(_client_dir_name(client)):
            st = "done"
        elif m == want:
            st = "now"
        elif m > current:
            st = "later"
        else:
            st = "open"
        out.append({"month": m, "rows": n, "state": st})
    return out


def _save_months(ctx, client: str, name: str, raw: bytes, months: list[str], plan: list[dict], how: str) -> dict:
    """고른 달만 달마다 따로 넣는다 — 이미 업로드본을 만들었거나 넣어 둔 같은 건은 뺀다(자동 받기와 같은 month_split.pick)."""
    from kafa.io_wehago import month_split
    from kafa.io_wehago.reader import read_download_xlsx
    from kafa.jsonstore import load_json
    states = {p["month"]: p["state"] for p in plan}
    bad = [m for m in months if states.get(m) == "filed"]
    if bad:
        raise ActionError(f"{', '.join(f'{m[:4]}년 {int(m[5:])}월' for m in bad)}은 부가세 신고 기간이 지난 달이라 넣지 않습니다 — 빠진 거래가 있으면 담당자와 확인해 주세요.")
    months = [m for m in months if m in states]
    if not months:
        raise ActionError("넣을 달을 하나 이상 골라 주세요.")
    paths = _paths(ctx)
    folder = paths.inbox / _client_dir_name(client)
    rows = _rows_of_raw(ctx, raw)
    done = set(load_json(paths.internal / folder.name / "_state" / "dup.json", []) or [])
    waiting = []
    for f in _waiting(folder):
        try:
            waiting += read_download_xlsx(f)
        except Exception:  # noqa: BLE001
            continue
    stem = Path(name).stem
    put, files = [], []
    for m in sorted(months):
        out, new, dup = month_split.pick(rows, m, done, waiting, config_dir=ctx.config_dir)
        if not new:
            put.append({"month": m, "new": 0, "dup": dup})
            continue
        dest = _month_dest(folder, stem, m)
        month_split.write(out, dest)
        _log_collect(paths, folder.name, {m: new}, how, dest.name)
        put.append({"month": m, "new": new, "dup": dup, "file": dest.name})
        files.append(dest.name)
    from kafa import progress as pg
    return {"ok": True, "client": folder.name, "file": ", ".join(files), "files": files, "split": None, "put": put,
            "months": {p["month"]: p["new"] for p in put if p["new"]}, "current": pg.default_period(),
            "marked": _marked_months(paths, folder.name, [p["month"] for p in put if p["new"]])}


def _log_collect(paths, folder_name: str, months: dict, how: str, file: str) -> None:
    """전표 수집 일자 · 시각 기억(사용자 2026-12-17) — 달마다 언제 · 어떻게 · 몇 줄(이름 · 금액 없이). 기록이 실패해도 넣기는 그대로."""
    try:
        from kafa.wehago_compare import log_event
        for m, n in (months or {}).items():
            log_event(paths.internal, folder_name, m, "수집", how=how, rows=n, file=file)
    except Exception:  # noqa: BLE001
        pass


def personal_card_add(ctx, client: str, filename: str, data_b64: str, *, preview: bool = False, force: bool = False) -> dict:
    """대표자 개인카드 이용내역(카드사 엑셀 · CSV · PDF · 스캔 · 사진) → 위하고 다운로드본 모양으로 바꿔 받은자료에(kafa/personal_card.py).
    스캔 · 사진은 이 PC 의 글자 읽기(kafa/ocr.py)로. preview 면 바꾸기 전에 건수 · 합계 · 앞 몇 건만(이 PC 화면 —
    글자 읽기면 더 많이 보여 준다). 원본은 _내부/개인카드원본/<수임처>/ 에 남긴다."""
    from kafa.personal_card import FILE_EXT, PersonalCardError, convert, read_card
    name = Path(str(filename or "").replace("\\", "/")).name
    if not name or Path(name).suffix.lower() not in FILE_EXT | {".heic", ".heif"}:
        raise ActionError("카드사 이용내역 엑셀(.xlsx · .xls) · .csv · PDF · 사진(JPG · PNG)을 넣어 주세요.")
    folder_name = _client_dir_name(client)
    try:
        raw = base64.b64decode(data_b64 or "", validate=True)
    except (ValueError, TypeError) as e:
        raise ActionError("파일을 읽지 못했습니다. 다시 넣어 주세요.") from e
    if not raw or len(raw) > MAX_FILE:
        raise ActionError("빈 파일이거나 너무 큽니다(40MB 넘음).")
    with tempfile.TemporaryDirectory() as d:
        src = Path(d) / name
        src.write_bytes(raw)
        try:
            got = read_card(src, config_dir=ctx.config_dir)
        except PersonalCardError as e:
            raise ActionError(str(e)) from e
        rows = got.rows
        stem = Path(name).stem
        out = convert(rows, Path(d) / (f"{stem}.xlsx" if stem.startswith("개인카드_") else f"개인카드_{stem}.xlsx"),   # 앞말이 두 번 붙지 않게(전체 써 보기 낮음)
                      config_dir=ctx.config_dir, ocr=got.ocr)
        if preview:
            total = sum(r.금액 for r in rows)
            # 겹침을 미리보기에 — 넣기를 누른 뒤에야 겹친다는 창이 떴다(네 번째 써 보기 낮음). 건수 · 파일 이름만
            try:
                dup = _overlaps(ctx, out.path.read_bytes(), ".xlsx")
            except Exception:  # noqa: BLE001 — 못 보면 넣을 때 다시 본다
                dup = None
            if dup and dup.get("found"):                  # 다른 수임처 자료와 절반 넘게 겹치면 — 넣기 창과 같게 [넣지 않기]가 기본(반박 검토 중간)
                others = [x for x in dup["found"] if x["client"] != folder_name]
                dup["other_any"] = bool(others)
                dup["other_client"] = len(others) == len(dup["found"]) and max(x["rows"] for x in others) * 2 >= dup["rows"]
            return {"ok": True, "rows": len(rows), "cancels": sum(1 for r in rows if r.금액 < 0), "total": str(total),
                    "months": sorted({r.날짜[:7] for r in rows}), "ocr": got.ocr, "pages": got.pages,
                    "duplicate": dup if dup and dup.get("found") else None,
                    "sample": [{"date": r.날짜, "vendor": r.가맹점, "amount": str(r.금액)} for r in rows[:30 if got.ocr else 5]]}
        data = base64.b64encode(out.path.read_bytes()).decode()
    res = save_upload(ctx, folder_name, out.path.name, data, force=force, how="개인카드")
    if res.get("ok"):
        keep = _paths(ctx).internal / "개인카드원본" / folder_name
        keep.mkdir(parents=True, exist_ok=True)
        (keep / name).write_bytes(raw)                    # 바꾸기 전 원본(이 PC 에만)
        saved = str(res.get("file") or out.path.name)
        if saved != name:                                 # 넣은 이름 → 원래 이름 — 목록이 넣은 적 없는 '.xlsx' 이름만 보였다(일곱 번째 써 보기 낮음)
            nm = _card_origins(ctx, folder_name)
            nm[saved] = name
            (keep / "_names.json").write_text(json.dumps(nm, ensure_ascii=False, indent=1), encoding="utf-8")
        res.update({"rows": out.rows, "cancels": out.cancels, "total": str(out.total), "months": out.months, "ocr": got.ocr})
    return res


def _card_origins(ctx, folder_name: str) -> dict:
    """개인카드 넣기로 바꿔 넣은 파일의 원래 이름 {받은자료 파일 이름: 넣은 원래 이름}."""
    p = _paths(ctx).internal / "개인카드원본" / folder_name / "_names.json"
    try:
        d = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    except (OSError, ValueError):
        return {}
    return {str(k): str(v) for k, v in d.items()} if isinstance(d, dict) else {}


def _keys_of(path: Path) -> list[str]:
    from kafa.dup_guard import file_keys
    from kafa.io_wehago.reader import read_download_xlsx
    return file_keys(read_download_xlsx(path))


def _inspect_upload(ctx, raw: bytes, suffix: str) -> set:
    """넣기 전에 위하고 신용카드 다운로드본인지 본다(2026-12-16 사용성 점검 5차 — 깨진 · 다른 · 빈 엑셀도 받아 두고 처리하기에서야
    영어 오류가 났다). 맞으면 거래 열쇠(겹침 검사에 씀), 아니면 알아듣는 말로 거절."""
    if suffix == ".xls":
        raise ActionError("옛 엑셀 형식(.xls)은 처리하지 못합니다 — 위하고 '신용카드' 화면에서 엑셀(.xlsx)로 다시 받아 넣어 주세요.")
    import zipfile

    from kafa.io_wehago.reader import InputFormatError
    paths = _paths(ctx)
    fd, name = tempfile.mkstemp(suffix=".xlsx", dir=str(paths.internal))
    os.close(fd)                     # Windows 는 열려 있는 파일을 지우지 못한다 — 핸들을 먼저 닫는다
    tmp = Path(name)
    try:
        tmp.write_bytes(raw)
        from kafa.dup_guard import file_keys
        from kafa.io_wehago.reader import read_download_xlsx
        rows = read_download_xlsx(tmp)
        keys = set(file_keys(rows))
    except InputFormatError as e:
        raise ActionError("위하고 '신용카드' 화면에서 받은 엑셀이 아닙니다(거래 칸이 없습니다) — 위하고에서 다시 내려받아 넣어 주세요.") from e
    except (zipfile.BadZipFile, ValueError, KeyError, OSError) as e:
        raise ActionError("엑셀로 열리지 않는 파일입니다 — 위하고에서 다시 내려받아 넣어 주세요.") from e
    except Exception as e:  # noqa: BLE001
        raise ActionError("이 파일을 읽지 못했습니다 — 위하고 '신용카드' 화면에서 받은 엑셀인지 확인해 주세요.") from e
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass                     # 못 지워도 넣기는 막지 않는다(_내부 의 임시 파일 하나)
    if not rows:
        raise ActionError("거래가 한 건도 없는 파일입니다 — 위하고에서 기간을 확인하고 다시 받아 주세요.")
    return keys


def _overlaps(ctx, raw: bytes, suffix: str, keys: set | None = None, skip_months=None, own: str = "") -> dict | None:
    """새 파일의 거래가 (1) 이미 업로드본을 만든 건(수임처마다 dup.json — 다른 수임처 것까지), (2) 넣어 둔 처리 전 파일과
    겹치는지 — 건수만(거래 내용은 비교만 하고 남기지 않는다). 위하고 다운로드본으로 못 읽으면 None(처리하기가 알린다).
    own: 넣는 수임처 폴더 — 주면 그 수임처 것과 겹친 거래 수(own, 처리할 때 빠진다)도. 다른 수임처와만 겹친 거래는 양쪽에 모두 들어간다.
    파일 바이트가 아니라 거래로 본다 — 같은 자료를 위하고에서 두 번 받으면 파일은 조금씩 달라도 거래는 같다."""
    if suffix != ".xlsx":
        return None
    from kafa.jsonstore import load_json
    paths = _paths(ctx)
    if keys is None:
        fd, name = tempfile.mkstemp(suffix=".xlsx", dir=str(paths.internal))
        os.close(fd)                 # Windows 는 열려 있는 파일을 지우지 못한다 — 핸들을 먼저 닫는다
        tmp = Path(name)
        try:
            tmp.write_bytes(raw)
            keys = set(_keys_of(tmp))
        except Exception:  # noqa: BLE001 — 형식이 다르면 겹침 검사는 건너뛴다
            return None
        finally:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
    if not keys:
        return None
    found = []
    hit: set = set()                  # 어디든 겹친 거래 — 나머지가 새 거래(열 번째 써 보기 높음: 창이 새 거래 수를 말하지 않았다)
    own_hit: set = set()              # 넣는 수임처 것과 겹친 거래 — 처리할 때 빠진다(수임처마다 겹침 기록)
    for state in sorted(paths.internal.glob("*/_state/dup.json")):
        same = keys & set(load_json(state, []) or [])
        if same:
            hit |= same
            if own and state.parent.parent.name == own:
                own_hit |= same
            found.append({"kind": "done", "client": state.parent.parent.name, "rows": len(same)})
    for f in sorted(paths.inbox.rglob("*.xlsx")):
        if f.name.startswith("~$"):
            continue
        try:
            same = keys & set(_keys_of(f))
        except Exception:  # noqa: BLE001
            continue
        if same:
            hit |= same
            if own and f.parent.name == own:
                own_hit |= same
            found.append({"kind": "waiting", "client": f.parent.name, "file": f.name, "rows": len(same)})
    out = {"rows": len(keys), "found": found, **({"own": len(own_hit)} if own else {})}
    if found:
        out["new"], out["new_names"] = _new_trades(ctx, raw, keys - hit, set(skip_months or ())) if keys - hit else (0, [])
    return out


def _new_trades(ctx, raw: bytes, new_keys: set, skip_months: set, most: int = 5) -> tuple[int, list[str]]:
    """겹침 창에 보일 새 거래 수와 가맹점 이름(앞 몇 곳 · 짧게) — 이 PC 화면에만(전표 검토가 보이는 이름과 같다).
    skip_months: 넣을 수 없는 달(신고 기간이 지남) — 그 달 거래는 새 거래로 세지 않는다(반박 검토 낮음)."""
    from kafa.dup_guard import file_keys
    from kafa.io_wehago.month_split import month_of
    try:
        rows = _rows_of_raw(ctx, raw)
    except Exception:  # noqa: BLE001 — 이름을 못 읽어도 건수는 보인다
        return len(new_keys), []
    names: list[str] = []
    n = 0
    for row, k in zip([r for r in rows if (getattr(r, "전표상태", "") or "").strip() != "중복전표"], file_keys(rows)):
        if k not in new_keys or (skip_months and month_of(row) in skip_months):
            continue
        n += 1
        nm = str(getattr(row, "거래처", "") or "").strip()
        nm = nm if len(nm) <= 12 else nm[:11] + "…"
        if nm and nm not in names:
            names.append(nm)
    return n, names[:most] + ([f"외 {len(names) - most}곳"] if len(names) > most else [])


TRASH = "휴지통"
CLIENT_GROUP = "수임처묶음"                # 수임처 삭제 한 번의 묶음(휴지통 안)
GROUP_RECORD = "기록.yaml"


def _trash(ctx, sub: str = "") -> Path:
    """삭제한 것은 바로 없애지 않고 _내부/휴지통/ 으로 옮긴다(복원은 거기서 원래 자리로 옮기면 된다)."""
    d = _paths(ctx).internal / TRASH / sub
    d.mkdir(parents=True, exist_ok=True)
    return d


def _now_stamp() -> str:
    return datetime.now().strftime('%Y%m%d-%H%M%S')


def _stamped(d: Path, name: str, stamp: str | None = None) -> Path:
    """휴지통 안 새 이름 '<시각>_<원래 이름>' — 겹치면 시각 쪽에 '-2' 를 붙인다(원래 이름은 건드리지 않게)."""
    stamp = stamp or _now_stamp()
    dest, n = d / f"{stamp}_{name}", 2
    while dest.exists():
        dest, n = d / f"{stamp}-{n}_{name}", n + 1
    return dest


def _move(src: Path, dest: Path) -> None:
    try:
        shutil.move(str(src), str(dest))
    except PermissionError as e:
        raise ActionError(f"'{src.name}' 파일이 다른 프로그램(엑셀 · 탐색기)에서 열려 있습니다. 닫은 뒤 다시 눌러 주세요.") from e


def _to_trash(ctx, src: Path, sub: str = "", stamp: str | None = None) -> Path:
    dest = _stamped(_trash(ctx, sub), src.name, stamp)
    _move(src, dest)
    return dest


def _bizno_bad(bizno) -> bool:
    """사업자등록번호가 적혀 있는데 10자리 검증 숫자가 맞지 않으면 True(비었으면 False)."""
    from kafa.validate import valid_bizno
    digits = re.sub(r"\D", "", str(bizno or ""))
    return bool(digits) and not valid_bizno(digits)


def chart_count_words(chart) -> str:
    """'가져온 4 · 직접 추가 1' — 계정표의 수를 화면마다 같은 말로(열 번째 써 보기 낮음: 4 · 4개 · 5개로 달랐다)."""
    if not isinstance(chart, dict):
        return ""
    got, custom = len(chart.get("accounts") or {}), len(chart.get("custom") or {})
    return " · ".join(x for x in [f"가져온 {got}" if got else "", f"직접 추가 {custom}" if custom else ""] if x)


def chart_words(chart) -> str:
    """'가져온 계정 4개(푸른_계정과목.xlsx) · 직접 추가 1개' — 수임처 계정표가 무엇으로 되어 있는지(열 번째 써 보기 중간)."""
    if not isinstance(chart, dict):
        return ""
    got, custom = len(chart.get("accounts") or {}), len(chart.get("custom") or {})
    src = Path(str(chart.get("source") or "")).name
    return " · ".join(x for x in [f"가져온 계정 {got}개" + (f"({src})" if src else "") if got else "", f"직접 추가 {custom}개" if custom else ""] if x)


def _backup_chart(ctx, name: str, before: dict | None = None) -> str:
    """그 수임처 계정표를 바꾼 뒤 앞 표를 휴지통에 한 벌(전체 써 보기 높음 — 가져오기가 묻지 않고 바꾸고 앞 표는 남지 않았다).
    '기본으로'와 같은 모양(휴지통 계정과목 yaml) — 되살리기가 그대로 읽는다. before 는 바꾸기 전에 읽어 둔 표(없으면 '')."""
    import yaml
    # 직접 추가한 계정만 있던 표는 남기지 않는다 — 직접 추가는 새 표에도 그대로 남는다(열 번째 써 보기 중간: 말없이 '바꾸기 전 표'가 생겼고,
    # 그것을 되살리면 가져온 표가 빠졌다)
    if not before or not (before.get("accounts") or {}):
        return ""
    keep = _trash(ctx, "계정과목") / f"{datetime.now().strftime('%Y%m%d-%H%M%S')}_{_client_dir_name(name)}_바꾸기전.yaml"
    keep.write_text(yaml.safe_dump({name: before}, allow_unicode=True), encoding="utf-8")
    return str(keep)


def _drop_sheet_rows(ctx, match) -> int:
    """지금 전표 검토에서 match(수임처, 파일) 이 참인 줄을 뺀다 — 지운 파일 · 수임처의 건이 전표 검토에 남지 않게.
    엑셀에서 열려 있으면 아무것도 바꾸지 않고 멈춘다(ActionError). 옛 형식(.xls)은 손대지 않는다(다음 '처리하기'가 새로 만든다)."""
    import openpyxl

    from kafa.desk import SHEET, _txt, find_sheet, read_sheet, remember_decisions
    sheet = find_sheet(_paths(ctx))
    if sheet is None or sheet.suffix.lower() == ".xls":
        return 0
    try:                                                # 빼기 전에 고친 것을 거래로 기억 — 같은 거래가 다른 파일로 들어와도 '올리지 않음'이 따라간다(반박 검토)
        remember_decisions(_paths(ctx), read_sheet(sheet))
    except Exception:  # noqa: BLE001
        pass
    try:
        wb = openpyxl.load_workbook(sheet)
    except OSError as e:
        raise ActionError("전표 검토 파일이 엑셀에서 열려 있습니다. 엑셀을 닫고 다시 해 주세요.") from e
    ws = wb[SHEET] if SHEET in wb.sheetnames else wb.worksheets[0]
    head = {_txt(c.value): c.column for c in ws[1] if _txt(c.value)}
    drop = []
    for r in range(2, ws.max_row + 1):
        f = _txt(ws.cell(r, head["파일"]).value) if "파일" in head else ""
        cl = _txt(ws.cell(r, head["수임처"]).value) if "수임처" in head else ""
        if (f or cl) and match(cl, f):
            drop.append(r)
    for r in reversed(drop):
        ws.delete_rows(r)
    if drop:
        try:
            wb.save(sheet)
        except OSError as e:
            raise ActionError("전표 검토 파일이 엑셀에서 열려 있습니다. 엑셀을 닫고 다시 해 주세요.") from e
    return len(drop)


def _sheet_rows_of(ctx, names: set) -> dict:
    """그 파일들에서 나온 지금 전표 검토 건 — 지우기와 같은 가벼운 길(전표 검토 엑셀만)로 센다.
    {rows, edited(고친 칸: 추천과 다르거나 비운 계정 · 유형 · 메모 · 업로드 제외), keys(화면이 확정 표시를 더 센다),
    legacy(옛 형식이라 지워도 빠지지 않음), unknown(읽지 못함 — 0 이라고 하지 않는다)}."""
    from kafa.desk import _cells, _txt, find_sheet
    sheet = find_sheet(_paths(ctx))
    if sheet is None:
        return {"rows": 0, "edited": 0, "keys": []}
    if sheet.suffix.lower() == ".xls":
        return {"rows": 0, "edited": 0, "keys": [], "legacy": True}
    try:
        cells = _cells(sheet)
    except Exception:  # noqa: BLE001
        return {"rows": None, "edited": None, "keys": [], "unknown": True}
    if not cells:
        return {"rows": 0, "edited": 0, "keys": []}
    head = {_txt(h): i for i, h in enumerate(cells[0]) if _txt(h)}
    get = lambda row, k: _txt(row[head[k]]) if k in head and head[k] < len(row) else ""   # noqa: E731
    rows = [row for row in cells[1:] if get(row, "파일") in names]
    edited = sum(1 for row in rows if get(row, "메모") or get(row, "올리지 않음")
                 or get(row, "확정 계정") != get(row, "추천 계정") or get(row, "확정 유형") != get(row, "추천 유형"))
    keys = [f"{get(row, '파일')}#{get(row, '행')}" for row in rows]
    return {"rows": len(rows), "edited": edited, "keys": keys}


SHEET_SIDE = ".전표검토.xlsx"          # 휴지통의 넣은 파일 옆 — 그 파일로 만든 전표 검토 줄(고친 칸 · 메모 그대로)
SHEET_SIDE_INFO = ".전표검토.json"     # 같은 자리 — 원래 '수임처/파일', 처리 기록, 이 PC 의 '확정' 표시


def _keep_file_rows(ctx, plan: dict, reviewed=None) -> list[Path]:
    """파일을 지우기 전에 그 파일의 전표 검토 줄을 휴지통의 파일 옆에 한 벌(전체 시스템 네 번째 써 보기 중간 — 파일을 지우면
    확정해 둔 전표 검토가 되살릴 수 없게 지워졌다). plan: {'수임처/파일': 휴지통에 놓일 파일 경로}. 쓴 옆 파일 목록(실패하면 지운다)."""
    import openpyxl

    from kafa.desk import SHEET, _txt, find_sheet
    from kafa.jsonstore import load_json
    paths = _paths(ctx)
    sheet = find_sheet(paths)
    rows_by: dict = {rel: [] for rel in plan}
    head: list = []
    if sheet is not None and sheet.suffix.lower() == ".xlsx":
        try:
            wb = openpyxl.load_workbook(sheet)
        except OSError as e:
            raise ActionError("전표 검토 파일이 엑셀에서 열려 있습니다. 엑셀을 닫고 다시 해 주세요.") from e
        ws = wb[SHEET] if SHEET in wb.sheetnames else wb.worksheets[0]
        head = [c.value for c in ws[1]]
        fcol = next((i for i, h in enumerate(head) if _txt(h) == "파일"), None)
        if fcol is not None:
            for row in ws.iter_rows(min_row=2, values_only=True):
                f = _txt(row[fcol]) if fcol < len(row) else ""
                if f in rows_by:
                    rows_by[f].append(list(row))
    done = load_json(paths.internal / PROCESSED_FILE, {}) or {}
    marks = {str(k): v for k, v in (reviewed or {}).items()} if isinstance(reviewed, dict) else {}
    written: list[Path] = []
    try:
        for rel, dest in plan.items():
            mine = {k: v for k, v in marks.items() if k.startswith(rel + "#")}
            if not rows_by[rel] and rel not in done and not mine:
                continue
            if rows_by[rel]:
                out = openpyxl.Workbook()
                ws2 = out.active
                ws2.title = SHEET
                ws2.append(head)
                for row in rows_by[rel]:
                    ws2.append(row)
                side = dest.with_name(dest.name + SHEET_SIDE)
                out.save(side)
                written.append(side)
            info = dest.with_name(dest.name + SHEET_SIDE_INFO)
            info.write_text(json.dumps({"rel": rel, "processed": done.get(rel), "reviewed": mine, "rows": len(rows_by[rel])},
                                       ensure_ascii=False), encoding="utf-8")
            written.append(info)
    except Exception:
        for w in written:
            w.unlink(missing_ok=True)
        raise
    return written


def _file_trash_plan(ctx, folder: Path, files) -> dict:
    """지울 파일마다 휴지통에 놓일 자리(같은 때 · 겹치면 시각 쪽에 번호) — {'수임처/파일': 경로}."""
    d = _trash(ctx, f"받은자료/{folder.name}")
    stamp = _now_stamp()
    plan: dict = {}
    taken: set = set()
    for f in files:
        dest = _stamped(d, f.name, stamp)
        n = 2
        while dest in taken:
            dest, n = d / f"{stamp}-{n}_{f.name}", n + 1
        taken.add(dest)
        plan[f"{folder.name}/{f.name}"] = dest
    return plan


def _trash_files(ctx, folder: Path, files, reviewed=None) -> int:
    """넣은 파일들을 휴지통으로 — 그 파일들의 전표 검토 줄은 파일 옆에 한 벌 두고 지금 전표 검토에서 뺀다(되살리면 함께 돌아온다).
    순서: 옆 파일 → 파일 옮기기 → 전표 검토에서 빼기 → 처리 기록 잊기. 파일이 엑셀에서 열려 있어 옮기지 못하거나 전표 검토가
    열려 있어 빼지 못하면 옮긴 파일을 제자리로 · 옆 파일을 지우고 멈춘다 — 전표 검토 줄이 파일보다 먼저 사라지지 않게(검토 후속)."""
    paths = _paths(ctx)
    plan = _file_trash_plan(ctx, folder, files)
    kept = _keep_file_rows(ctx, plan, reviewed)
    moved: list[tuple[Path, Path]] = []

    def undo() -> None:
        for src, dest in reversed(moved):
            try:
                shutil.move(str(dest), str(src))
            except OSError:
                pass
        for w in kept:
            w.unlink(missing_ok=True)

    try:
        for f in files:
            dest = plan[f"{folder.name}/{f.name}"]
            _move(f, dest)
            moved.append((f, dest))
        rows = _drop_sheet_rows(ctx, lambda cl, f: f in plan) if plan else 0
    except Exception:
        undo()
        raise
    _forget_processed(paths, set(plan))             # 파일도 줄도 휴지통에 간 뒤에(되살리면 옆에 둔 처리 기록이 돌아온다)
    return rows


def remove_waiting(ctx, client: str, filename: str, preview: bool = False, reviewed=None) -> dict:
    """잘못 넣은 파일 삭제 — 받은자료에 있는 파일. 휴지통으로 옮기고, 그 파일에서 나온 전표 검토 건도 함께 휴지통에(되살리면 함께).
    preview 면 지우지 않고 함께 빠질 전표 검토 건수 · 고친 칸 수만(화면이 먼저 알리고 묻는다 — 사용성 점검 5차).
    reviewed: 화면이 이 PC 에 둔 '확정' 표시 {행 키: 지문} — 되살릴 때 돌려준다."""
    paths = _paths(ctx)
    folder = paths.inbox / _client_dir_name(client)
    target = folder / Path(str(filename or "")).name
    if target.parent != folder or not target.is_file() or target.suffix.lower() not in DATA_EXT:
        raise ActionError("그 파일을 찾지 못했습니다.")
    rel = f"{folder.name}/{target.name}"
    if preview:
        return {"ok": True, "preview": True, **_sheet_rows_of(ctx, {rel})}
    rows = _trash_files(ctx, folder, [target], reviewed)   # 되살리면 다시 '처리 전'이 아니라 전표 검토와 함께 돌아온다
    return {"ok": True, "sheet_rows": rows}


def remove_all_waiting(ctx, client: str, preview: bool = False, reviewed=None) -> dict:
    """그 수임처에 넣은(아직 업로드본을 만들지 않은) 파일을 모두 삭제한다 — 그 파일들의 전표 검토 건도 함께 휴지통에."""
    folder = _paths(ctx).inbox / _client_dir_name(client)
    files = _waiting(folder)
    names = {f"{folder.name}/{f.name}" for f in files}
    if preview:
        return {"ok": True, "preview": True, "files": len(files), **_sheet_rows_of(ctx, names)}
    rows = _trash_files(ctx, folder, files, reviewed) if files else 0
    return {"ok": True, "removed": len(files), "sheet_rows": rows}


def _restore_file_rows(ctx, trashed: Path, new_rel: str) -> dict:
    """휴지통의 넣은 파일을 되살리기 **전에** — 옆에 둔 전표 검토 줄을 지금 전표 검토에 다시 붙인다(파일 이름이 바뀌었으면 새 이름으로).
    전표 검토가 엑셀에서 열려 있으면 여기서 멈춘다(파일은 아직 휴지통 — 다시 누를 수 있게, 검토 후속). 같은 거래(거래열쇠)가
    지금 전표 검토에 이미 있으면 붙이지 않는다('(되살림)'으로 돌아온 파일이 같은 건을 두 번 보이지 않게). 처리 기록 · '확정' 표시는
    파일을 옮긴 뒤 _finish_file_restore 가. 지금 전표 검토가 없으면 줄은 붙이지 않는다(처리하기가 새로 만든다 — 고친 칸은 기억해 둔 대로)."""
    import openpyxl

    from kafa.desk import SHEET, _txt, find_sheet
    from kafa.jsonstore import load_json
    side, info_p = trashed.with_name(trashed.name + SHEET_SIDE), trashed.with_name(trashed.name + SHEET_SIDE_INFO)
    info = load_json(info_p, {}) or {}
    old_rel = str(info.get("rel") or "")
    out: dict = {"rows": 0, "dup": 0, "reviewed": {}, "info": info, "old_rel": old_rel, "side": side, "info_p": info_p}
    paths = _paths(ctx)
    sheet = find_sheet(paths)
    if side.exists() and old_rel:
        if sheet is None:
            # 지금 전표 검토가 없다(다른 곳 업로드본을 만들며 옮겨 갔다) — 옆에 둔 줄로 새로 만들어 붙인다(열한 번째 써 보기 중간:
            # 지울 때 '함께 되살림'이라 해 놓고 붙이지 않았다)
            from kafa.desk import _usage, read_sheet_rows, sheet_accounts, write_sheet
            rows = [r for r in read_sheet_rows(side) if r.file == old_rel]
            for r in rows:
                r.file = new_rel
            if rows:
                try:
                    write_sheet(paths.sheet, rows, sheet_accounts(ctx.config_dir, _usage(paths), {r.client for r in rows}))
                except Exception as e:  # noqa: BLE001 — 못 쓰면 예전처럼 처리하기가 다시 만든다
                    out["no_sheet"] = int(info.get("rows") or 0)
                    out["no_sheet_why"] = str(e)
                else:
                    out["rows"] = len(rows)
                    out["new_sheet"] = True
        elif sheet.suffix.lower() != ".xlsx":
            out["no_sheet"] = int(info.get("rows") or 0)
        else:
            src = openpyxl.load_workbook(side)
            sws = src[SHEET] if SHEET in src.sheetnames else src.worksheets[0]
            try:
                wb = openpyxl.load_workbook(sheet)
            except OSError as e:
                raise ActionError("전표 검토 파일이 엑셀에서 열려 있습니다. 엑셀을 닫고 다시 해 주세요.") from e
            ws = wb[SHEET] if SHEET in wb.sheetnames else wb.worksheets[0]
            shead = {_txt(c.value): c.column for c in sws[1] if _txt(c.value)}
            head = {_txt(c.value): c.column for c in ws[1] if _txt(c.value)}
            key = lambda w, h, r: tuple(_txt(w.cell(r, h[k]).value) for k in ("파일", "행") if k in h)   # noqa: E731
            txk = lambda w, h, r: (_txt(w.cell(r, h["수임처"]).value) if "수임처" in h else "",            # noqa: E731
                                   _txt(w.cell(r, h["거래열쇠"]).value) if "거래열쇠" in h else "")
            have = {key(ws, head, r) for r in range(2, ws.max_row + 1)}
            have_tx = {k for k in (txk(ws, head, r) for r in range(2, ws.max_row + 1)) if k[1]}
            for r in range(2, sws.max_row + 1):
                if _txt(sws.cell(r, shead["파일"]).value if "파일" in shead else "") != old_rel:
                    continue
                k = (new_rel, _txt(sws.cell(r, shead["행"]).value)) if "행" in shead else (new_rel,)
                if k in have:
                    continue
                t = txk(sws, shead, r)
                if t[1] and t in have_tx:                   # 같은 거래가 다른 파일로 이미 들어와 있다
                    out["dup"] += 1
                    continue
                row = ws.max_row + 1
                for name, col in head.items():
                    if name in shead:
                        ws.cell(row, col).value = new_rel if name == "파일" else sws.cell(r, shead[name]).value
                out["rows"] += 1
            if out["rows"]:
                try:
                    wb.save(sheet)
                except OSError as e:
                    raise ActionError("전표 검토 파일이 엑셀에서 열려 있습니다. 엑셀을 닫고 다시 해 주세요.") from e
    return out


def _finish_file_restore(ctx, got: dict, new_rel: str) -> dict:
    """파일을 받은자료로 옮긴 뒤 — 처리 기록 · '확정' 표시를 돌려주고 옆 파일을 지운다."""
    from kafa.jsonstore import load_json
    paths = _paths(ctx)
    info, old_rel, side = got["info"], got["old_rel"], got["side"]
    attached = got["rows"] or not side.exists()
    sig = info.get("processed")
    if sig and old_rel and attached and not got["dup"]:   # 처리한 파일이었다 — 그대로면 다시 '처리함'으로(줄이 다 돌아왔을 때만)
        try:
            st = (paths.inbox / new_rel).stat()
            if [st.st_mtime_ns, st.st_size] == list(sig):
                store = paths.internal / PROCESSED_FILE
                data = load_json(store, {}) or {}
                data[new_rel] = sig
                store.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass
    if old_rel and attached:
        got["reviewed"] = {new_rel + k[len(old_rel):]: v for k, v in (info.get("reviewed") or {}).items() if str(k).startswith(old_rel + "#")}
    for p in (side, got["info_p"]):
        p.unlink(missing_ok=True)
    return got


def split_waiting(ctx, client: str, filename: str, months=None, period: str = "") -> dict:
    """이미 넣은 여러 달 파일을 달별로 나눈다(사용자 2026-12-17 '이미 들어간 건 월별로 분류가 안 된 거 같은데').
    months 가 없으면 달마다 건수 · 상태 · 그 달 전표 검토 건수(고친 것)만. 있으면 고른 달마다 '<파일>_<YYYY>년<MM>월.xlsx' 를 쓰고
    (넣기와 같은 month_split.pick — 업로드본을 만든 건 · 다른 처리 전 파일에 있는 건은 뺀다) 원본은 휴지통으로.
    처리한 파일이면 그 건의 전표 검토 줄(고친 계정 · 유형 · 메모) · 대행사 조회 결과 · 대조표 기록을 새 파일 · 새 행으로 옮긴다 —
    다시 처리하지 않아도 된다. 고르지 않은 달의 전표 검토 줄은 빠진다(원본은 휴지통에서 되살릴 수 있다)."""
    from kafa.io_wehago import month_split
    from kafa.io_wehago.reader import read_download_xlsx
    from kafa.jsonstore import load_json
    paths = _paths(ctx)
    folder = paths.inbox / _client_dir_name(client)
    target = folder / Path(str(filename or "")).name
    if target.parent != folder or not target.is_file() or target.suffix.lower() != ".xlsx":
        raise ActionError("그 파일을 찾지 못했습니다.")
    rel = f"{folder.name}/{target.name}"
    if months and rel in changed_files(paths) and (_sheet_month_rows(ctx, rel) or {}).get("rows"):   # 처리한 뒤 바뀐(덮어 넣은) 파일의 전표 검토 줄 — 줄 번호가 새 파일과 맞지 않는다(반박 검토)
        raise ActionError("처리한 뒤 바뀐 파일입니다 — 먼저 '처리하기'를 눌러 전표 검토를 새로 만든 뒤 나눠 주세요.")
    raw = target.read_bytes()
    plan = _month_plan(ctx, client, raw, period)
    if not plan:
        raise ActionError("위하고 '신용카드' 파일로 읽지 못해 달별로 나눌 수 없습니다.")
    sheet = _sheet_month_rows(ctx, rel)
    if months is None:
        for p_ in plan:
            got = (sheet.get("months") or {}).get(p_["month"]) or {}
            p_["sheet_rows"], p_["sheet_edited"] = got.get("rows", 0), got.get("edited", 0)
        return {"ok": True, "split": {"file": target.name, "client": folder.name, "period": period, "months": plan,
                                      "existing": True, "keys": sheet.get("keys", {}), "marks": sheet.get("marks", {}),
                                      "legacy": bool(sheet.get("legacy")), "unknown": bool(sheet.get("unknown"))}}
    if getattr(ctx, "pg_job", None) and ctx.pg_job.running:
        raise ActionError("대행사 조회가 진행 중입니다 — 끝나거나 멈춘 뒤 나눠 주세요(조회 결과가 옛 파일에 붙지 않게).")
    states = {p_["month"]: p_["state"] for p_ in plan}
    months = sorted({str(m) for m in months if str(m) in states})
    bad = [m for m in months if states[m] == "filed"]
    if bad:
        raise ActionError(f"{', '.join(f'{m[:4]}년 {int(m[5:])}월' for m in bad)}은 부가세 신고 기간이 지난 달이라 나눠 넣지 않습니다.")
    if not months:
        raise ActionError("남길 달을 하나 이상 골라 주세요.")
    if sheet.get("rows") and (sheet.get("legacy") or sheet.get("unknown")):
        raise ActionError("전표 검토가 옛 형식이거나 읽지 못해 고친 칸을 옮길 수 없습니다 — '처리하기'를 다시 누른 뒤 나눠 주세요.")
    rows = read_download_xlsx(target)
    # 이미 업로드본을 만든 건만 뺀다 — 다른 처리 전 파일과 겹치는 건은 빼지 않는다(그 줄이 이 파일 몫으로 전표 검토에 있을 수 있다 —
    # 빼면 고친 칸이 말없이 사라진다. 겹친 건은 처리하기의 중복 막기가 지금처럼 한 번만 쓴다 — 검토 후속)
    done = set(load_json(paths.internal / folder.name / "_state" / "dup.json", []) or [])
    stem = target.stem
    made, put, moved = [], [], {}            # moved: 원본 행 번호 → (새 파일 상대 경로, 새 행 번호)
    try:
        for m in months:
            out, new, dup = month_split.pick(rows, m, done, (), config_dir=ctx.config_dir)
            if not new:
                put.append({"month": m, "new": 0, "dup": dup})
                continue
            dest = _month_dest(folder, stem, m)
            month_split.write(out, dest)
            made.append(dest)
            for i, r in enumerate(out):
                if r.raw_index is not None:
                    moved[int(r.raw_index)] = (f"{folder.name}/{dest.name}", i)
            put.append({"month": m, "new": new, "dup": dup, "file": dest.name})
    except Exception:
        _drop_made(made)
        raise
    was_processed = rel in processed_files(paths) or bool(sheet.get("rows"))
    # 원본을 먼저 휴지통으로(열려 있어 못 옮기면 여기서 멈춘다) → 그다음 전표 검토. 전표 검토를 못 고치면 원본을 제자리로 되돌린다
    # (전표 검토가 새 파일을 가리키는데 원본이 남으면 다음 처리하기가 원본 몫으로 다시 만들어 고친 칸이 사라진다 — 검토 후속)
    try:
        trashed = _to_trash(ctx, target, f"받은자료/{folder.name}")
    except Exception:
        _drop_made(made)
        raise
    try:
        sheet_moved, sheet_dropped = _remap_sheet_rows(ctx, rel, moved)
    except Exception:
        try:
            _move(trashed, target)
        finally:
            _drop_made(made)
        raise
    keys = {f"{rel}#{o}": f"{nf}#{ni}" for o, (nf, ni) in moved.items()}
    _remap_pg_results(ctx, keys)
    _remap_answer_keys(ctx, keys)
    from kafa.lookup import approvals as _ap
    _ap.remap(_paths(ctx).internal, keys)                     # 승인번호도 나눈 파일의 새 열쇠로(반박 검토)
    from kafa.screen import reviewed_store
    try:
        reviewed_store.move_keys(paths.internal, keys)        # '확정' 표시도 새 열쇠로(여섯 번째 써 보기 — 이제 이 PC 파일에 있다)
    except reviewed_store.StoreError:
        pass                                                  # 표시 파일을 못 읽으면 건드리지 않는다(지우지 않게 — 검토 뒤 고침)
    _move_question_rows(paths, keys=keys)                     # AI 질문의 건 기록도 나눈 파일의 새 열쇠로
    try:
        from kafa.wehago_compare import move_rows
        move_rows(paths.internal, folder.name, target.name, {o: (nf.split("/", 1)[1], ni) for o, (nf, ni) in moved.items()})
    except Exception:  # noqa: BLE001 — 대조표 기록은 다음 처리하기가 다시 남긴다
        pass
    if was_processed and made:
        from kafa.jsonstore import load_json as _lj_at
        first = (_lj_at(paths.internal / PROCESSED_AT_FILE, {}) or {}).get(rel)   # 원본은 이미 휴지통에 — 모양은 보지 않고 때만
        record_processed(paths, made, since=str(first.get("at") or "") if isinstance(first, dict) else "")   # 나눈 파일은 원본을 처리한 때를 이어받는다('끝' 표시를 풀지 않게)
    # 수집 기록은 남기지 않는다 — 나눈 때가 그 달 '전표 수집' 시각을 덮지 않게(자료가 실제로 들어온 때는 넣을 때 남았다 — 검토 후속)
    from kafa import progress as pg
    return {"ok": True, "client": folder.name, "files": [f.name for f in made], "put": put, "keys": keys,
            "sheet_moved": sheet_moved, "sheet_dropped": sheet_dropped, "current": pg.default_period()}


SPLIT_SKIP = {"filed": "신고 기간이 지난 달"}


def _sheet_files(ctx) -> set:
    """지금 전표 검토에 줄이 있는 파일(받은자료 기준 '수임처/파일')."""
    try:
        from kafa.screen.server import sheet_state
        return {str(r.get("file") or "") for r in sheet_state(ctx)["rows"]}
    except Exception:  # noqa: BLE001 — 못 읽으면 None: 저절로 나누지 않는다(이미 처리한 파일을 모르고 나누지 않게)
        return None


def auto_split_waiting(ctx, only=None) -> dict:
    """처리하기 전 — 여러 달이 든 처리 전 파일을 달별로 나눈다(2026-12-19 사용자: "1월부터 12월까지 넣었는데 8월분으로 잡혔다").
    처리하기는 파일 하나를 거래가 가장 많은 한 달로 기록하므로(pipeline._period_of), 나누지 않으면 다른 달 거래가 그 달 업로드본 ·
    진행표 · 처리 이력으로 들어간다. 탐색기로 받은자료에 넣은 파일 · 개인카드 · 예전에 넣은 파일이 '자료 넣기'의 달별 나누기를 거치지 않는다.
    - 아직 전표 검토에 없는 파일만 저절로 나눈다. 이미 처리한 파일(고친 칸 · 확정 표시가 있을 수 있다)은 'processed' 로 알리고 그대로 —
      사람이 수임처 상세 › 처리 전 파일 › '달별로 나누기'(고친 칸이 빠지는 달을 먼저 알린다)로. 업로드본 만들기는 그런 파일이 있으면 멈춘다.
    - 남기는 달 = 신고 기간이 지나지 않은 달. 위하고 올렸음 표시한 달도 남기되 이미 업로드본을 만든 건은 뺀다(month_split.pick) —
      늦게 들어온 거래가 빠지지 않게. 남길 건이 없으면 원본은 휴지통으로.
    - 받은자료/<수임처>/ 바로 아래가 아닌 파일(맨 위 · 하위 폴더)은 나눌 수 없어 'failed' — 그 수임처는 이번 처리하기에서 뺀다.
    돌려줌: {"split": [{client, file, files, kept:[{month, rows, dup, marked}], dropped:[{month, rows, why}]}],
             "processed": [{client, file, months}], "failed": [{client, file, why}]}"""
    from kafa.pipeline.runner import list_inbox, resolve_client
    paths = _paths(ctx)
    out = {"split": [], "processed": [], "failed": []}
    if not paths.inbox.is_dir():
        return out
    in_sheet, done_files = False, None
    for f in list_inbox(paths.inbox, paths.internal, clients=only):
        months = file_months(paths, f)
        if len(months) < 2:
            continue
        client = resolve_client(paths.inbox, f)
        rel = f.relative_to(paths.inbox).as_posix()
        if f.parent.parent != paths.inbox:
            out["failed"].append({"client": client, "file": f.name, "path": rel,
                                  "why": f"여러 달이 든 파일은 받은자료\\{client} 폴더 바로 아래에 두어야 달별로 나눌 수 있습니다"})
            continue
        if in_sheet is False:
            in_sheet, done_files = _sheet_files(ctx), processed_files(paths)
        if in_sheet is None or rel in in_sheet or rel in done_files:
            out["processed"].append({"client": client, "file": f.name, "path": rel, "months": sorted(months)})
            continue
        try:
            plan = split_waiting(ctx, client, f.name)["split"]["months"]
            keep = [p_["month"] for p_ in plan if p_["state"] not in SPLIT_SKIP]
            marked = {p_["month"] for p_ in plan if p_["state"] == "done"}
            dropped = [{"month": p_["month"], "rows": p_["rows"], "why": SPLIT_SKIP[p_["state"]]}
                       for p_ in plan if p_["state"] in SPLIT_SKIP]
            if keep:
                res = split_waiting(ctx, client, f.name, months=keep)
                made = res["files"]
                kept = [{"month": x["month"], "rows": x["new"], "dup": x.get("dup", 0), "marked": x["month"] in marked}
                        for x in res["put"]]
            else:
                remove_waiting(ctx, client, f.name)
                made, kept = [], []
            out["split"].append({"client": client, "file": f.name, "files": made, "kept": kept, "dropped": dropped})
        except Exception as e:  # noqa: BLE001 — 나누지 못한 파일은 이번 처리하기에서 뺀다(한 달로 잘못 잡히지 않게)
            out["failed"].append({"client": client, "file": f.name, "path": rel, "why": str(e)})
    return out


def multi_month_waiting(ctx, only=None) -> list[dict]:
    """업로드본 만들기 전 — 여러 달이 든 처리 전 파일(있으면 업로드본을 만들지 않는다: 한 달 업로드본으로 묶이지 않게)."""
    from kafa.pipeline.runner import list_inbox, resolve_client
    paths = _paths(ctx)
    if not paths.inbox.is_dir():
        return []
    out = []
    for f in list_inbox(paths.inbox, paths.internal, clients=only):
        months = file_months(paths, f)
        if len(months) >= 2:
            out.append({"client": resolve_client(paths.inbox, f), "file": f.relative_to(paths.inbox).as_posix(), "months": sorted(months)})
    return out


class _Everything:
    """무엇이든 들어 있다고 답하는 모음(전표 검토를 못 읽었을 때 — 안전한 쪽)."""
    def __contains__(self, _x) -> bool:
        return True


def period_files(ctx, only, period: str) -> tuple[list[str], list[str]]:
    """업로드본을 고른 달만 만들 때 — (그 달 받은 파일, 다른 달 받은 파일), 받은자료 기준 '수임처/파일'.
    파일의 달은 거래가 가장 많은 달(file_month — 업로드본 기간과 같은 기준). 화면(작업 화면 · 진행표)이 그 파일을 보이는 달
    (count_month — 이미 올린 달은 이번 차례 달로)이 고른 달이고 전표 검토에 건이 없으면 그 달 쪽에 넣는다(검토 후속 — 화면엔 11월로 보이는데
    만들 수 없었다). 이번 차례보다 뒤 달 파일은 넣지 않는다(여섯 번째 써 보기 높음). 달을 모르는 파일도 그 달 쪽에(예전처럼 함께 만든다).
    2026-12-21 사용자: 처리할 달을 11월로 놓았는데 10월 건이 섞였다."""
    from kafa import progress as pg
    from kafa.pipeline.runner import list_inbox, resolve_client
    paths = _paths(ctx)
    current = pg.default_period()
    marks = pg.load_marks(paths.internal)
    mine: list[str] = []
    other: list[str] = []
    if not paths.inbox.is_dir():
        return mine, other
    seen: list = []

    def in_sheet() -> set:
        if not seen:
            try:
                from kafa.screen.server import sheet_state
                seen.append({str(r.get("file") or "").replace("\\", "/") for r in sheet_state(ctx)["rows"]})
            except Exception:  # noqa: BLE001 — 못 읽으면 건이 있다고 본다(다른 달을 함께 만들지 않게)
                seen.append(None)
        return seen[0] if seen[0] is not None else _Everything()
    for f in list_inbox(paths.inbox, paths.internal, clients=only):
        m = file_month(paths, f)
        who = resolve_client(paths.inbox, f)
        done = {p for p, x in marks.items() if x.get(who)}
        shown = count_month(m, current, done)
        # 이번 차례보다 뒤 달(12월) 파일은 화면엔 이번 차례 달에 보여도 그 달 업로드본에 넣지 않는다 — 확인 창이 '12월분 2건은 그대로 둡니다'라고
        # 했는데 12월 업로드본까지 만들고 보관함으로 옮겼다(여섯 번째 써 보기 높음). 그 달은 '볼 달'에서 12월을 골라 따로 만든다.
        # 끝 표시한 앞 달의 파일은 전표 검토에 건이 없을 때만 화면에 보이는 달 쪽에 — 건이 있으면(확인 창이 그 달은 그대로 둔다고 말한다) 제 달로
        rel = f.relative_to(paths.inbox).as_posix()
        ok = not m or m == period or (m < current and shown == period and rel not in in_sheet())
        (mine if ok else other).append(rel)
    return mine, other


def _drop_made(made) -> None:
    for f in made:
        try:
            f.unlink()
        except OSError:
            pass


def _held_fp(r: dict) -> str:
    """화면 heldFp 와 같은 모양 — '?거래일자|합계|확정 계정|올리지 않음(1/0)|확정 유형'. 지운 전표 검토의 '확정' 표시(이 PC 화면에만)를
    그때 값과 묶은 것과 맞춰, 홈 보드 · 달 나누기 창이 전표 검토와 같은 셈을 하게(검토 후속). app.html heldFp 를 고치면 함께."""
    return f"?{r.get('date') or ''}|{r.get('total') or ''}|{r.get('chosen') or ''}|{1 if r.get('exclude') else 0}|{r.get('type_chosen') or ''}"


def _sheet_month_rows(ctx, rel: str) -> dict:
    """그 파일의 전표 검토 줄 — 달마다 건수 · 고친 건수, 행 번호 → 키(화면이 '확정' 표시를 더 센다)."""
    from kafa.desk import _cells, _day, _txt, find_sheet
    sheet = find_sheet(_paths(ctx))
    if sheet is None:
        return {"rows": 0}
    legacy = sheet.suffix.lower() == ".xls"             # 옛 형식은 고칠 수 없다 — 건수만 세어 그 파일 줄이 있으면 막는다(검토 후속)
    try:
        cells = _cells(sheet)
    except Exception:  # noqa: BLE001
        return {"rows": 1, "unknown": True, "legacy": legacy}
    if not cells:
        return {"rows": 0, "legacy": legacy}
    head = {_txt(h): i for i, h in enumerate(cells[0]) if _txt(h)}

    def get(row, k):
        return row[head[k]] if k in head and head[k] < len(row) else ""
    from kafa.desk import _EXCLUDE_WORDS
    out: dict[str, dict] = {}
    keys: dict[str, str] = {}
    marks: dict[str, list] = {}
    n = 0
    for row in cells[1:]:
        if _txt(get(row, "파일")) != rel:
            continue
        n += 1
        m = _day(get(row, "거래일자"))[:7]
        edited = bool(_txt(get(row, "메모")) or _txt(get(row, "올리지 않음"))
                      or _txt(get(row, "확정 계정")) != _txt(get(row, "추천 계정"))
                      or _txt(get(row, "확정 유형")) != _txt(get(row, "추천 유형")))
        got = out.setdefault(m, {"rows": 0, "edited": 0})
        got["rows"] += 1
        got["edited"] += int(edited)
        k = f"{rel}#{_txt(get(row, '행'))}"
        keys[k] = m
        fp = {"date": _txt(get(row, "거래일자")), "total": _txt(get(row, "합계")), "chosen": _txt(get(row, "확정 계정")),
              "exclude": _txt(get(row, "올리지 않음")).lower() in _EXCLUDE_WORDS, "type_chosen": _txt(get(row, "확정 유형"))}
        marks[k] = [f"{fp['date']}|{fp['total']}", _held_fp(fp)]   # 화면이 '확정' 표시를 전표 검토와 같은 셈으로(검토 후속)
    return {"rows": n, "months": out, "keys": keys, "marks": marks, "legacy": legacy}


def _remap_sheet_rows(ctx, rel: str, moved: dict) -> tuple[int, int]:
    """전표 검토에서 그 파일의 줄을 새 파일 · 새 행으로 옮기고(moved), 옮길 곳이 없는 줄(고르지 않은 달)은 뺀다.
    엑셀에서 열려 있으면 아무것도 바꾸지 않고 멈춘다(ActionError)."""
    import openpyxl

    from kafa.desk import SHEET, _txt, find_sheet
    sheet = find_sheet(_paths(ctx))
    if sheet is None or sheet.suffix.lower() == ".xls":
        return 0, 0
    try:
        wb = openpyxl.load_workbook(sheet)
    except OSError as e:
        raise ActionError("전표 검토 파일이 엑셀에서 열려 있습니다. 엑셀을 닫고 다시 해 주세요.") from e
    ws = wb[SHEET] if SHEET in wb.sheetnames else wb.worksheets[0]
    head = {_txt(c.value): c.column for c in ws[1] if _txt(c.value)}
    if "파일" not in head or "행" not in head:
        return 0, 0
    drop, n_moved = [], 0
    for r in range(2, ws.max_row + 1):
        if _txt(ws.cell(r, head["파일"]).value) != rel:
            continue
        try:
            ri = int(float(_txt(ws.cell(r, head["행"]).value)))
        except ValueError:
            drop.append(r)
            continue
        if ri in moved:
            nf, ni = moved[ri]
            ws.cell(r, head["파일"]).value = nf
            ws.cell(r, head["행"]).value = ni
            n_moved += 1
        else:
            drop.append(r)
    for r in reversed(drop):
        ws.delete_rows(r)
    if n_moved or drop:
        try:
            wb.save(sheet)
        except OSError as e:
            raise ActionError("전표 검토 파일이 엑셀에서 열려 있습니다. 엑셀을 닫고 다시 해 주세요.") from e
    return n_moved, len(drop)


def _remap_answer_keys(ctx, keys: dict) -> None:
    """수임처 답(_내부/client_answers.json) 가운데 한 건에 붙인 답('key': '파일#행')을 나눈 파일의 새 열쇠로(검토 후속)."""
    if not keys:
        return
    answers = _load_answers(ctx)
    hit = False
    for x in answers:
        if isinstance(x, dict) and x.get("key") in keys:
            x["key"] = keys[x["key"]]
            hit = True
    if hit:
        p = _paths(ctx).internal / ANSWERS_FILE
        tmp = p.with_suffix(".tmp")
        try:
            tmp.write_text(json.dumps({"answers": answers}, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(tmp, p)
        except OSError:
            pass


def _remap_pg_results(ctx, keys: dict) -> None:
    """대행사 조회 결과(_내부/pg_lookup.json — '파일#행' 열쇠)를 나눈 파일의 새 열쇠로."""
    if not keys:
        return
    from kafa.lookup.pg_auto import load_results, store_path
    try:
        data = load_results(ctx.base)
        hit = {k: v for k, v in data.items() if k in keys}
        if not hit:
            return
        for k, v in hit.items():
            data[keys[k]] = v
            del data[k]
        p = store_path(ctx.base)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, p)
    except (OSError, ValueError):
        pass


def waiting_files(ctx, client: str) -> list[dict]:
    paths = _paths(ctx)
    folder = paths.inbox / _client_dir_name(client)
    try:
        from kafa.screen.server import sheet_state
        done = {str(r.get("file") or "") for r in sheet_state(ctx)["rows"]}
    except Exception:  # noqa: BLE001
        done = set()
    done |= processed_files(paths)
    done -= changed_files(paths) | hidden_files(paths)    # 덮어 넣은 파일 · 건을 뺀 파일은 다시 '처리 전'(검토 후속)
    bad = failed_files(paths)
    origin = _card_origins(ctx, folder.name)
    return [{"name": p.name, "size": p.stat().st_size, "month": file_month(paths, p), "nmonths": len(file_months(paths, p)),
             "from": origin.get(p.name, ""),                                # 개인카드 넣기 — 원래 넣은 이름(일곱 번째 써 보기 낮음)
             "processed": f"{folder.name}/{p.name}" in done and f"{folder.name}/{p.name}" not in bad,
             "failed": bad.get(f"{folder.name}/{p.name}", ""),          # 읽지 못함(쉬운 까닭) — 화면이 빨갛게
             "mtime": datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d %H:%M")}   # 화면이 '12월 22일(화) 20:34'로(해까지 — 전체 써 보기 낮음)
            for p in _waiting(folder)]


# ── 폴더 열기 ──

def default_opener(path: Path) -> None:
    if sys.platform.startswith("win"):
        try:                                         # 연 탐색기 창을 kafa 창 앞으로(kafa/winfocus.py)
            from kafa.winfocus import open_folder_front
            open_folder_front(path)
        except Exception:  # noqa: BLE001 — 앞으로 못 가져와도 열기는 한다
            os.startfile(str(path))
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path)])


SURVEY_FILE = "수임처_조사표_양식.xlsx"


def survey_template(ctx) -> dict:
    """빈 조사표 양식(작성방법 시트 포함)을 kafa 폴더에 만든다 — 조사표가 아니라고 거절한 뒤 받을 곳이 없었다(두 번째 써 보기).
    지금 있는 수임처 이름을 첫 열에 미리 채운다 — 이름을 다시 치다 오타가 나면 새 수임처가 됐다(네 번째 써 보기 낮음). 구분 · 직원은
    비워 둔다(사람이 적는다). 이미 있으면 그 파일은 그대로 두고 '(2)' 같은 새 이름으로 만든다 — 채워 둔 조사표를
    휴지통(화면에서 되살릴 수 없는 곳)으로 보내지 않게(검토 후속)."""
    from kafa.clients import write_template
    dest = _free(_paths(ctx).base / SURVEY_FILE)
    try:
        # 수임처 목록과 같은 기준(받은자료 폴더 · 기본 정보 · 속성을 합친 것, 해지 제외) — 속성만 보면 받은자료 폴더로만 생긴 곳이
        # 빠졌다(일곱 번째 써 보기 중간). 조사표가 없는 곳을 맨 위에(채울 곳부터)
        rows = [c for c in clients_overview(ctx) if str(c.get("engaged") or "") != "해지"]
        names = [str(c["name"]) for c in sorted(rows, key=lambda c: (bool(c.get("surveyed")), str(c["name"])))]
    except Exception:  # noqa: BLE001 — 읽지 못하면 빈 양식
        names = []
    write_template(dest, names)
    (ctx.opener or default_opener)(dest)
    return {"ok": True, "file": dest.name}


def _archived_count(paths, folder: str) -> int:
    """보관함(_내부/_archive/<수임처>)의 원본 파일 수 — 목록에 '보관함 N개'로."""
    d = paths.internal / "_archive" / folder
    try:
        return sum(1 for p in d.iterdir() if p.is_file() and not p.name.startswith((".", "~$"))) if d.is_dir() else 0
    except OSError:
        return 0


def _archived_by_month(paths, folder: str) -> dict[str, int]:
    """업로드본을 만들며 보관함으로 옮긴 받은 파일 수 {달: 수} — 작업 화면 ①이 '11월 파일 2개 — 보관함으로 옮김'(일곱 번째 써 보기 낮음)."""
    from kafa.desk import upload_sources_path
    from kafa.jsonstore import load_json
    seen: dict[str, set] = {}
    for key, rec in (load_json(upload_sources_path(paths, folder), {}) or {}).items():
        per = str(key).split("/", 1)[0]
        if re.fullmatch(r"\d{4}-\d{2}", per) and isinstance(rec, dict):
            seen.setdefault(per, set()).add(str(rec.get("archived") or rec.get("file") or key))
    return {p: len(v) for p, v in sorted(seen.items())}


def _archived_names(paths, folder: str) -> dict[str, list[str]]:
    """보관함으로 옮긴 받은 파일 이름 {달: [이름]} — ① '11월분 받은 파일 1개(새봄_11월.xlsx)'(아홉 번째 써 보기 낮음: 어느 파일 이야기인지 몰랐다)."""
    from kafa.desk import upload_sources_path
    from kafa.jsonstore import load_json
    seen: dict[str, set] = {}
    for key, rec in (load_json(upload_sources_path(paths, folder), {}) or {}).items():
        per = str(key).split("/", 1)[0]
        if re.fullmatch(r"\d{4}-\d{2}", per) and isinstance(rec, dict):
            name = str(rec.get("file") or rec.get("archived") or "")
            seen.setdefault(per, set()).add(Path(name.replace("\\", "/")).name or str(key))
    return {p: sorted(v) for p, v in sorted(seen.items())}


def open_folder(ctx, what: str, client: str = "", period: str = "") -> dict:
    paths = _paths(ctx)
    from kafa.lookup.pg_file import FOLDER as PG_FOLDER
    folders = {"base": paths.base, "inbox": paths.inbox, "claude": paths.claude,
               "sheets": paths.sheets, "uploads": paths.uploads, "pg": paths.base / PG_FOLDER,
               "pg_ask": paths.base / PG_FOLDER / PG_ASK_FOLDER,
               "trash": paths.internal / TRASH,
               "sheets_done": paths.sheets / "_반영됨"}       # 업로드본을 만들 때 보관한 전표 검토(확정한 내용 — 일곱 번째 써 보기 낮음)
    if what == "client":
        target = paths.inbox / _client_dir_name(client)
        target.mkdir(parents=True, exist_ok=True)
    elif what == "upload_dir":                    # 그 수임처 · 그 달 업로드본 폴더(없으면 업로드본 맨 위)
        target = paths.uploads / Path(str(client or "")).name / Path(str(period or "")).name
        if not target.is_dir() or paths.uploads.resolve() not in target.resolve().parents:
            target = paths.uploads
        target.mkdir(parents=True, exist_ok=True)
    elif what == "upload_ref":                    # 그 수임처 · 그 달 참고용 폴더(되살린 업로드본 — 올리지 않는 것). 폴더 이름은 정해진 것만
        home = paths.uploads / Path(str(client or "")).name / Path(str(period or "")).name
        target = home / REF_UPLOAD_DIR
        if not target.is_dir() or paths.uploads.resolve() not in target.resolve().parents:
            raise ActionError("참고용 폴더가 없습니다 — 화면을 새로 고쳐 주세요.")
    elif what == "payroll_dir":                   # 그 수임처 급여 전표(4대보험 회사분 등) 폴더
        target = paths.base / PAYROLL_FOLDER / _client_dir_name(client)
        target.mkdir(parents=True, exist_ok=True)
    elif what in folders:
        target = folders[what]
        target.mkdir(parents=True, exist_ok=True)
    else:
        raise ActionError("열 수 없는 폴더입니다.")
    (ctx.opener or default_opener)(target)
    return {"ok": True}


# ── 바로가기(위하고 등) ──

def links(ctx) -> dict:
    from kafa.config_loader import load_links
    return {"links": {k: {"name": v.get("이름", k), "url": v.get("주소", ""), "about": v.get("설명", "")}
                      for k, v in load_links(ctx.config_dir).items()}}


def open_link(ctx, what: str, prefer_edge: bool = False) -> dict:
    """config/links.yaml 의 주소만 그 PC 의 기본 브라우저로 연다(로그인은 사람이).
    prefer_edge: 위하고는 기본 브라우저가 무엇이든 평소 Edge 의 보통 탭으로(kafa/winapp.open_in_edge — 없으면 기본 브라우저)."""
    from kafa.config_loader import load_links
    item = load_links(ctx.config_dir).get(str(what or ""))
    url = str((item or {}).get("주소") or "")
    if not url.startswith("https://"):
        raise ActionError("열 수 없는 주소입니다.")
    if ctx.opener:
        ctx.opener(url)
    else:
        from kafa.winapp import open_in_edge
        if not ((prefer_edge or what == "wehago") and open_in_edge(url)):
            import webbrowser
            webbrowser.open(url)
    return {"ok": True, "name": item.get("이름", what)}


# ── AI 질문 · 답 ──

def _question_count(path: Path, sheet_rows: list | None = None, internal: Path | None = None, inbox: Path | None = None) -> int:
    """물을 것(가지). sheet_rows · internal 을 주면 담당자가 이미 계정을 고르거나 '올리지 않음'으로 한 건 · 확정한 건 · 업로드본에 들어가
    전표 검토에 없는 건만 걸린 질문은 뺀다(세 번째 써 보기 중간 · 아홉 번째 써 보기 중간: 모두 확정하고 업로드본까지 만들어 전표 검토가
    비었는데 'AI에게 물을 것 4가지'가 남았다). 건 기록이 없는 질문은 그대로 센다."""
    got = _open_question_ids(path, sheet_rows, internal, inbox)
    return len(got) if got is not None else 0


def _open_question_ids(path: Path, sheet_rows: list | None = None, internal: Path | None = None,
                       inbox: Path | None = None, *, skip_answered: bool = True) -> list | None:
    """아직 물을 것이 남은 질문 id(질문 파일 순서). 질문 파일이 없거나 못 읽으면 None.
    sheet_rows 가 None 이면(전표 검토를 못 읽음) 거르지 않는다 — 전표 검토가 없으면 [] 를 주면 된다(건 기록이 있는 질문은 다 끝났다).
    skip_answered=False: 넣어 둔 답이 있는 질문도 그 건이 아직 열려 있으면 넣는다(그 답이 정말 채울 것이 있는지 셀 때)."""
    if not path.exists():
        return None
    try:
        qs = json.loads(path.read_text(encoding="utf-8")).get("questions") or []
    except (ValueError, OSError):
        return None
    ids = [str(q.get("id") or "") for q in qs if isinstance(q, dict)]
    if sheet_rows is None or internal is None:
        return ids
    from kafa.recommend.host_picks import KEY_DIR, QUESTION_ROWS
    from kafa.screen import reviewed_store
    try:
        rows_of = json.loads((Path(internal) / KEY_DIR / QUESTION_ROWS).read_text(encoding="utf-8"))
        rows_of = rows_of if isinstance(rows_of, dict) else {}
    except (OSError, ValueError):
        rows_of = {}
    try:
        marks = reviewed_store.load(Path(internal))
    except reviewed_store.StoreError:
        marks = {}
    open_keys = {f"{r.get('file')}#{r.get('row')}" for r in sheet_rows
                 if not r.get("chosen") and not str(r.get("exclude") or "").strip() and not reviewed_done(marks, r)}
    all_keys = {f"{r.get('file')}#{r.get('row')}" for r in sheet_rows}
    folders = {str(r.get("file") or "").split("/", 1)[0] for r in sheet_rows}

    trashed = _trashed_dirs(internal)

    def stale(k: str) -> bool:
        # 어느 건인지 모르게 된 기록 — 받은 파일은 아직 있는데 이 건만 전표 검토에 없거나, 받은자료에 그 수임처 폴더가 없다(이름을 바꿈).
        # 받은 파일이 없으면(업로드본을 만들어 보관함으로 갔다 · 지웠다) 끝난 건, 수임처를 지워 휴지통에 있으면 그 질문도 끝난 건
        # (열 번째 써 보기 중간: 같은 수임처의 다른 달 건이 남아 있으면 업로드본으로 간 건의 질문까지 셌다 · 지운 곳의 질문도 셌다)
        folder = k.split("/", 1)[0] if "/" in k else ""
        if not folder:
            return False
        if inbox is not None and not (Path(inbox) / folder).is_dir():
            return folder not in trashed
        if folder not in folders:                       # 그 수임처 건이 전표 검토에 하나도 없다 — 업로드본으로 갔다
            return False
        return inbox is None or (Path(inbox) / k.split("#", 1)[0]).is_file()
    answered = _waiting_answer_ids(path.parent) if skip_answered else set()
    out = []
    for qid in ids:
        keys = rows_of.get(qid)
        if qid in answered:                            # 넣어 둔 답이 있다 — 처리하기 때 채운다(열 번째 써 보기 중간: 넣은 뒤에도 물을 것이 그대로였다)
            continue
        # 기록한 건이 하나도 전표 검토에 없고 어느 건인지 모르게 됐으면 묻는 쪽으로(반박 검토: 이름을 바꾸면 '물을 것이 없습니다')
        if not keys or any(k in open_keys for k in keys) or (not any(k in all_keys for k in keys) and any(stale(str(k)) for k in keys)):
            out.append(qid)
    return out


def _answers_to_fill(paths, sheet_rows: list | None) -> tuple[set, set]:
    """넣어 둔 AI 답 중 처리하기가 정말 채울 것 — (채울 계정 답, '모름' 답). 질문 파일에 아직 있고, 그 질문의 건 중 담당자가 고르거나
    확정하거나 올리지 않음으로 하지 않은 건이 남은 것만(열한 번째 중간 반박 검토: 이미 확정한 건의 답 · '모름' 답까지 '채웁니다'로 셌다)."""
    from kafa.desk import QUESTION_FILE
    live = _open_question_ids(paths.claude / QUESTION_FILE, [] if sheet_rows is None else sheet_rows,
                              paths.internal, paths.inbox, skip_answered=False)
    if not live:
        return set(), set()
    fill = _waiting_answer_ids(paths.claude, fill_only=True) & set(live)
    unknown = (_waiting_answer_ids(paths.claude) & set(live)) - fill
    return fill, unknown


def _waiting_answer_ids(claude_dir: Path, fill_only: bool = False) -> set:
    """2_AI 에 넣어 두고 아직 처리하지 않은 답 파일의 질문 id 중 쓸 답(채울 계정 · 모름) — 확신이 낮거나 계정표에 없는 답은 빼고.
    fill_only 면 채울 계정이 있는 답만('모름' 빼고)."""
    from kafa.desk import PROMPT_FILE, QUESTION_FILE, extract_answers
    out: set = set()
    try:
        files = [p for p in Path(claude_dir).iterdir() if p.is_file() and p.name not in (QUESTION_FILE, PROMPT_FILE)
                 and p.suffix.lower() in (".json", ".txt")]
    except OSError:
        return out
    for f in files:
        try:
            data = extract_answers(f.read_text(encoding="utf-8-sig", errors="replace"))
        except OSError:
            continue
        got = [x for x in (data or {}).get("answers") or [] if isinstance(x, dict)]
        if got:
            fill, unknown, _bad, _low = _sort_answers(None, got)
            out |= {str(x.get("id") or "").strip() for x in (fill if fill_only else fill + unknown)}
    return out


def _trashed_dirs(internal) -> set:
    """휴지통의 수임처 묶음(지운 곳)의 받은자료 폴더 이름 — 그 수임처 건에 걸린 질문은 더 묻지 않는다. 합쳐서 생긴 묶음은 빼고."""
    import yaml
    root = Path(internal) / TRASH / CLIENT_GROUP if internal is not None else None
    out: set = set()
    if root is None or not root.is_dir():
        return out
    for g in root.iterdir():
        if not (g.is_dir() and _STAMP.match(g.name)):
            continue
        try:
            rec = yaml.safe_load((g / GROUP_RECORD).read_text(encoding="utf-8")) or {}
        except (OSError, ValueError, yaml.YAMLError):
            rec = {}
        if rec.get("merged_into"):
            continue
        out.add(_split_stamp(g.name)[1])
    return out


def _sheet_rows_or_empty(paths) -> list | None:
    """물을 것 셈에 쓸 전표 검토 건 — 전표 검토가 없으면 [](모두 업로드본으로 갔다), 못 읽으면 None(거르지 않는다)."""
    from kafa.desk import find_sheet, read_sheet
    sheet = find_sheet(paths)
    if sheet is None:
        return []
    try:
        return read_sheet(sheet)
    except Exception:  # noqa: BLE001
        return None


def claude_state(ctx) -> dict:
    """AI에게 보낼 것 — 질문 파일은 비-PII(업태·종목·품명·유형과 건수뿐)."""
    from kafa.desk import DONE, PROMPT_FILE, QUESTION_FILE
    paths = _paths(ctx)
    prompt = paths.claude / PROMPT_FILE
    pending = [p.name for p in paths.claude.iterdir()
               if p.is_file() and p.name not in (QUESTION_FILE, PROMPT_FILE)
               and p.suffix.lower() in (".json", ".txt")]
    done = paths.claude / DONE
    # 홈 · 관리와 같은 수(담당자가 이미 고른 건만 걸린 질문은 뺀다) — 설정 칸 제목만 파일 전체 수라 '2가지'와 '4가지'가 함께 보였다
    # (2026-12-26 다섯 번째 써 보기 중간). 파일 전체 수는 따로 — 화면이 '파일에는 이미 정한 N가지도'로 밝힌다
    rows = _sheet_rows_or_empty(paths)                 # 전표 검토가 없으면 남은 건 없음(아홉 번째 써 보기 중간), 깨졌으면 파일 수로
    qpath = paths.claude / QUESTION_FILE
    all_ids = _open_question_ids(qpath) or []
    open_ids = (_open_question_ids(qpath, rows, paths.internal, paths.inbox) or []) if rows is not None else all_ids
    # 물을 것에서 빠진 까닭을 나눠 센다 — 답을 받아 두고 아직 채우지 않은 것과 담당자가 이미 정한 것(열한 번째 써 보기 중간:
    # 방금 AI 답을 받은 2가지를 '이미 고르거나 확정한 2가지'라 했다)
    # 채울 답은 그 건이 아직 열린 것만 · '모름' 답은 따로(열한 번째 중간 반박 검토: '모름'까지 '처리하기를 누르면 채워집니다'라 했다)
    fill, unknown = _answers_to_fill(paths, rows) if rows is not None else (set(), set())
    answered_n = sum(1 for q in all_ids if q in fill and q not in open_ids)
    unknown_n = sum(1 for q in all_ids if q in unknown and q not in open_ids)
    return {"questions": len(open_ids),
            "questions_in_file": len(all_ids),
            "answered_in_file": answered_n,
            "unknown_in_file": unknown_n,
            "decided_in_file": max(0, len(all_ids) - len(open_ids) - answered_n - unknown_n),
            "question_file": QUESTION_FILE,
            "prompt": prompt.read_text(encoding="utf-8") if prompt.exists() else "",
            "answers_waiting": len(pending),
            "answers_done": len(list(done.iterdir())) if done.is_dir() else 0}


def claude_key_state(ctx) -> dict:
    from kafa.recommend.claude_auto import key_status, settings
    st = key_status()
    cfg = settings(ctx.config_dir)
    return {**st, "auto": cfg["enabled"] and (st["has_key"] or ctx.claude_client is not None),
            "model": cfg["model"], "last": ctx.claude_last}


KEY_BAD_WHY = ("key", "permission")   # 이 갈래만 '키를 쓸 수 없음'으로 남긴다(사용량 한도 · 인터넷 · AI 쪽 오류는 잠깐 — 남기지 않음)


def claude_key_save(ctx, key: str, test: bool = False) -> dict:
    """키 등록. test 면 곧바로 연결 시험까지 하고 그 결과를 까닭 갈래(why)와 함께 돌려준다 —
    화면이 [연결 시험]과 같은 갈래로 제목 · 할 일을 고른다(여덟 번째 써 보기 낮음 검토 뒤: 결제 문제도 '키가 맞지 않음'이라 했다)."""
    from kafa.recommend.claude_auto import ClaudeKeyError, check_key, save_key, test_key
    try:
        k = check_key(key)
    except ClaudeKeyError as e:
        err = ActionError(str(e))
        err.why = e.why or "key"
        raise err from e
    tested = None
    if test:
        # 저장하기 전에 시험한다 — 연결되지 않는 키(틀린 키)는 저장하지 않는다(열 번째 써 보기 중간: 가짜 키가 저장된 채 남아
        # 처리하기 때마다 자동 묻기가 실패했다). 결제 · 권한 문제는 키는 맞으니 저장하고 까닭을 알린다
        try:
            tested = {"ok": True, "model": test_key(k, client=ctx.claude_client, config_dir=ctx.config_dir)}
        except ClaudeKeyError as e:
            why = e.why or "server"
            if why == "key":
                err = ActionError(f"이 키로는 AI에 연결되지 않아 저장하지 않았습니다 — 키 끝 4자리(…{k[-4:]})를 확인하고 다시 붙여넣어 주세요.")
                err.why = "key"
                raise err from e
            tested = {"ok": False if why in KEY_BAD_WHY else None, "why": why, "msg": str(e)}
    try:
        masked = save_key(k)
    except ClaudeKeyError as e:
        err = ActionError(str(e))
        err.why = e.why or "key"
        raise err from e
    out = {"ok": True, "masked": masked}
    if tested is not None:
        out["tested"] = tested
    return out


def claude_key_remove(ctx) -> dict:
    from kafa.recommend.claude_auto import remove_key
    remove_key()
    return {"ok": True}


def claude_key_test(ctx) -> dict:
    from kafa.recommend.claude_auto import ClaudeKeyError, test_key
    try:
        model = test_key(client=ctx.claude_client, config_dir=ctx.config_dir)
    except ClaudeKeyError as e:
        err = ActionError(str(e))
        err.why = getattr(e, "why", "")                      # 화면이 까닭에 맞는 제목 · 할 일을 쓴다(여덟 번째 써 보기 낮음)
        raise err from e
    return {"ok": True, "model": model}


def claude_key_ready(ctx) -> bool:
    from kafa.recommend.claude_auto import load_key
    return ctx.claude_client is not None or bool(load_key())


def claude_auto_ready(ctx) -> bool:
    from kafa.recommend.claude_auto import load_key, settings
    return settings(ctx.config_dir)["enabled"] and (ctx.claude_client is not None or bool(load_key()))


def claude_auto_ask(ctx) -> dict:
    """2_AI 의 질문 파일을 AI API 로 묻고, 답을 2_AI 에 넣는다('처리하기'가 반영한다)."""
    from kafa.desk import QUESTION_FILE
    from kafa.recommend.claude_auto import ClaudeKeyError, ask
    paths = _paths(ctx)
    qfile = paths.claude / QUESTION_FILE
    if not qfile.exists():
        return {"asked": 0, "answered": 0, "unknown": 0, "line": "물을 것이 없습니다"}
    # 이미 고르거나 확정한 건 · 업로드본으로 간 건만 걸린 질문은 묻지 않는다(요금이 나가지 않게 — 아홉 번째 써 보기 중간).
    # 질문 파일은 그대로 둔다(답 번호가 파일과 맞아야 한다)
    only = _open_question_ids(qfile, _sheet_rows_or_empty(paths), paths.internal, paths.inbox)
    if only is not None and not only:
        return {"asked": 0, "answered": 0, "unknown": 0, "line": "물을 것이 없습니다"}
    try:
        res = ask(qfile, client=ctx.claude_client, config_dir=ctx.config_dir, names=_known_names(ctx, ""), only_ids=only)
    except ClaudeKeyError as e:
        return {"error": str(e)}
    if res.answers:
        name = f"AI_답_자동_{datetime.now().strftime('%Y%m%d-%H%M%S')}.json"
        (paths.claude / name).write_text(json.dumps({"answers": res.answers}, ensure_ascii=False), encoding="utf-8")
    out = {"asked": res.asked, "answered": res.answered, "unknown": res.unknown, "errors": res.errors,
           "tokens": {"input": res.input_tokens, "output": res.output_tokens}, "line": res.line(),
           "at": datetime.now().strftime("%m-%d %H:%M")}
    ctx.claude_last = out                          # AI 설정 화면에 '마지막 자동 묻기'로 보인다
    return out


def save_claude_answer(ctx, text: str) -> dict:
    """AI가 준 답(대화창에서 복사한 글 그대로)을 2_AI 에 넣는다. '처리하기'가 반영한다."""
    from kafa.desk import extract_answers
    if not str(text or "").strip():                    # 빈 칸과 틀린 답을 다른 말로 · 코드 모양 없이(세 번째 써 보기 낮음)
        raise ActionError("AI가 준 답을 먼저 붙여넣어 주세요.")
    data = extract_answers(text or "")
    if data is None or not data.get("answers"):
        raise ActionError("답을 찾지 못했습니다 — AI 답의 처음부터 끝까지 모두 복사해 붙여넣어 주세요.")
    paths = _paths(ctx)
    # 지금 질문지와 번호를 맞춰 본다 — 맞는 답이 없으면 넣지 않는다(전체 시스템 네 번째 써 보기 중간: '1개 넣었습니다'라더니 채워지지 않았다)
    from kafa.jsonstore import load_json
    from kafa.recommend.host_picks import QUESTIONS, ai_dir
    asked = {str(q.get("id") or "") for q in ((load_json(ai_dir(paths.internal) / QUESTIONS, {}) or {}).get("questions") or []) if isinstance(q, dict)}
    got = [x for x in data["answers"] if isinstance(x, dict)]
    fit = [x for x in got if str(x.get("id") or "").strip() in asked]
    if not fit:
        raise ActionError(f"이번 질문의 답이 아닙니다 — 질문 {len(asked)}개 중 맞는 답 0개라 넣지 않았습니다. "
                          "지금 질문 파일을 AI 에 다시 올려 받은 답을 붙여넣어 주세요.")
    # 처리하기가 쓰는 기준(계정표 · 확신)으로 여기서 나눈다 — 넣을 때는 '맞는 답 4개', 처리 뒤에는 3 · 2로 셌다(열 번째 써 보기 중간).
    # 채울 답과 '모름'만 넣는다 — 확신이 낮은 답 · 계정표에 없는 코드의 질문은 물을 것에 남아 다시 물을 수 있다
    fill, unknown, bad, low = _sort_answers(ctx, fit)
    minc = _min_confidence(ctx)
    stray = len(got) - len(fit)
    if not fill and not unknown:
        why = " · ".join(x for x in (f"계정표에 없는 코드 {len(bad)}개" if bad else "",
                                     f"확신이 낮아({minc:g} 미만) 안 쓰는 답 {len(low)}개" if low else "") if x)
        raise ActionError(f"쓸 수 있는 답이 없어 넣지 않았습니다 — {why}. 그 질문은 물을 것에 남아 있습니다.")
    name = f"AI_답_{datetime.now().strftime('%Y%m%d-%H%M%S')}.json"
    (paths.claude / name).write_text(json.dumps({"answers": fill + unknown}, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"ok": True, "asked": len(asked), "got": len(fit), "fill": len(fill), "unknown": len(unknown), "bad_code": len(bad),
            "low": len(low), "stray": stray, "min_confidence": minc, "answers": len(fill) + len(unknown), "given": len(got)}


def _min_confidence(ctx) -> float:
    from kafa.recommend.host_picks import settings as hp_settings
    return hp_settings(ctx.config_dir)["min_confidence"]


def _sort_answers(ctx, answers: list) -> tuple[list, list, list, list]:
    """AI 답 → (채울 답, 모름, 계정표에 없는 코드, 확신이 낮은 답) — 처리하기(host_picks.merge_answers · 적용)와 같은 기준."""
    from kafa.recommend.host_picks import _confidence, account_names, resolve_code
    names = account_names(ctx.config_dir if ctx is not None else None)
    minc = _min_confidence(ctx) if ctx is not None else 0.5
    fill, unknown, bad, low = [], [], [], []
    for x in answers:
        code, err = resolve_code(x, names)
        if err:
            bad.append(x)
        elif code is None:
            unknown.append(x)
        elif _confidence(x.get("confidence"), 0.6) < minc:
            low.append(x)
        else:
            fill.append(x)
    return fill, unknown, bad, low


# ── 업로드본 ──

_UPLOAD_STATS: dict = {}


def _upload_stats(p: Path) -> dict:
    """업로드본 한 장의 건수 · 합계 · 계정이 빈 건(차변계정코드 없음) — 목록에서 계정 없는 업로드본이 보이게(사용성 점검 6차).
    고친 때 · 크기가 같으면 읽어 둔 것."""
    try:
        st = p.stat()
    except OSError:
        return {}
    sig = (str(p), st.st_mtime_ns, st.st_size)
    if sig in _UPLOAD_STATS:
        return _UPLOAD_STATS[sig]
    got: dict = {}
    try:
        import xlrd
        ws = xlrd.open_workbook(str(p)).sheet_by_index(0)
        head = [str(ws.cell_value(0, c)).strip() for c in range(ws.ncols)] if ws.nrows else []
        ci = {h: i for i, h in enumerate(head)}
        rows = blank = 0
        total = 0.0
        months: dict[str, int] = {}
        blank_rows: list[dict] = []                      # 계정 빈 건의 날짜 · 거래처 · 합계 — 목록 배지를 누르면 보인다(이 PC 화면에만, 일곱 번째 써 보기 중간)
        vi = ci.get("거래처(가맹점명)", ci.get("거래처"))
        for r in range(1, ws.nrows):
            vals = ws.row_values(r)
            if not any(str(v).strip() for v in vals):
                continue
            rows += 1
            if "거래일자" in ci:                          # 업로드본에 든 거래 달 — 여러 달이 한 업로드본에 섞였는지(2026-12-19 8월분 사고)
                dg = re.sub(r"\D", "", str(vals[ci["거래일자"]]))
                if len(dg) >= 6 and dg[:2] in ("19", "20"):
                    months[f"{dg[:4]}-{dg[4:6]}"] = months.get(f"{dg[:4]}-{dg[4:6]}", 0) + 1
            if "차변계정코드" in ci and not str(vals[ci["차변계정코드"]]).strip():
                blank += 1
                if len(blank_rows) < 30:
                    dg = re.sub(r"\D", "", str(vals[ci["거래일자"]])) if "거래일자" in ci else ""
                    try:
                        amt = int(round(float(str(vals[ci["합계"]]).replace(",", "") or 0))) if "합계" in ci else None
                    except ValueError:
                        amt = None
                    blank_rows.append({"date": f"{dg[:4]}-{dg[4:6]}-{dg[6:8]}" if len(dg) >= 8 else "",
                                       "vendor": str(vals[vi]).strip() if vi is not None else "", "total": amt})
            if "합계" in ci:
                try:
                    total += float(str(vals[ci["합계"]]).replace(",", "") or 0)
                except ValueError:
                    pass
        got = {"rows": rows, "blank": blank, "blank_rows": blank_rows, "total": int(round(total)), "months": dict(sorted(months.items()))}
    except Exception:  # noqa: BLE001 — 못 읽어도 목록은 보인다
        got = {}
    _UPLOAD_STATS[sig] = got
    return got


def list_uploads(ctx, names: dict | None = None) -> list[dict]:
    """names: {폴더 이름: 수임처 이름} — clients_overview 가 이미 셌으면 넘긴다(서로 부르며 돌지 않게)."""
    from kafa.progress import file_mark, foreign_from, load_file_builds, load_file_marks, load_marks
    paths = _paths(ctx)
    marks = load_marks(paths.internal)
    if names is None:                                   # 이름만 모은다 — 목록 전체(clients_overview)를 만들면 해지한 곳이 있을 때 업로드본을 두 번 훑었다(열한 번째 중간 반박 검토)
        names = _dir_names(ctx) if paths.uploads.is_dir() else {}
    fmarks: dict[str, dict] = {}
    builds: dict[str, dict] = {}
    foreign: dict[str, dict] = {}
    origin: dict[str, dict] = {}
    former: dict[str, set] = {}
    out = []
    for p in sorted(paths.uploads.rglob("*.xls")):
        rel = p.relative_to(paths.uploads).parts
        if len(rel) > 3:                                 # 참고용 폴더(되돌린 · 겹친 업로드본을 되살린 것 — REF_UPLOAD_DIR)는 올릴 파일이 아니다
            continue
        client, period = (rel[0], rel[1]) if len(rel) > 2 else ("", "")
        if client not in fmarks:
            fmarks[client] = load_file_marks(paths.internal, client) if client else {}
            builds[client] = load_file_builds(paths.internal, client) if client else {}
            foreign[client] = load_foreign_uploads(paths, client) if client else {}
            origin[client] = _load_origin(paths, client) if client else {}
        month = marks.get(period) or {}
        # '올렸음'은 파일마다 — 달 표시가 풀려도 이미 올린 파일은 남고, 달 표시 뒤에 만든 새 파일은 '올렸음'이 아니다(일곱 번째 써 보기 높음 · 중간)
        out.append({"client": client, "period": period, "name": p.name, "display": names.get(client, client),
                    "mtime": datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d %H:%M"),
                    "made": f"{p.stat().st_mtime:.3f}",      # 같은 분에 만든 2차 · 3차도 만든 차례로 놓는다(열 번째 써 보기 낮음)
                    "marked": file_mark(p, period, fmarks[client], str(month.get(names.get(client, client)) or month.get(client) or ""),
                                        builds[client]) if period else "",
                    "month_marked": str(month.get(names.get(client, client)) or month.get(client) or ""),
                    # 이름 바꾸기 · 합치기 전에 만든 파일 — 이름 앞이 지금 수임처가 아니다(아홉 번째 써 보기 낮음: 옛 이름 그대로라 헷갈렸다)
                    "old_name": bool(client) and not p.name.startswith(client + "_"),
                    # 합쳐 온 파일은 '○○에서 합쳐 옴', 이름을 바꾸기 전 파일은 '예전 이름(○○)'(열 번째 써 보기 중간: 둘 다 '예전 이름'이었다)
                    "merged_from": str((origin[client].get(f"{period}/{p.name}") or {}).get("from") or "") if period else "",
                    "old_prefix": p.name.split("_")[0] if client and not p.name.startswith(client + "_") else "",
                    # 그 앞 이름이 이 수임처의 예전 이름으로 알려진 것인가(이름 바꾸기 기록 · 위하고 이름) — 아니면 '다른 이름'으로만
                    # (반박 검토: 합치기 기록이 없던 때 합쳐 온 남의 파일을 '예전 이름'이라 했다)
                    "old_known": bool(client) and not p.name.startswith(client + "_")
                                 and p.name.split("_")[0] in former.setdefault(client, _former_names(ctx, names.get(client, client))),
                    # 합쳤다가 휴지통에서 되살린 곳의 업로드본을 돌려보내지 못했다 — 이 수임처 위하고에 올리면 안 된다(열 번째 써 보기 높음)
                    "foreign": foreign_from(p, period, foreign[client]) if period else "",
                    **_upload_stats(p)})
    out.sort(key=lambda u: u["mtime"], reverse=True)    # 최근 것부터(비서 '업로드본' 묻기가 최근 60묶음을 쓴다) — 화면은 수임처 › 달로 다시 묶는다
    return out


def _former_names(ctx, name: str) -> set:
    """그 수임처의 예전 이름으로 알려진 것 — 이름 바꾸기 기록(합치기를 거치지 않은 것만, 이어 바꾼 것까지)과
    위하고 수임처관리에서 가져올 때 남긴 위하고 이름. 업로드본 꼬리표 '예전 이름(○○)'에만 쓴다."""
    from kafa.jsonstore import load_json
    out: set = set()
    try:
        data = load_json(_paths(ctx).internal / RENAMED_FILE, {}) or {}
    except Exception:  # noqa: BLE001
        data = {}
    for k, v in (data.items() if isinstance(data, dict) else []):
        if isinstance(v, dict) and v.get("to") == name and v.get("how") == "rename":
            out.add(str(k))
    try:
        from kafa.clients import strip_code_prefix
        from kafa.screen import wehago_clients
        w = strip_code_prefix(str((wehago_clients.load_links().get(name) or {}).get("name") or "")).strip()
        if w and w != name:
            out.add(w)
    except Exception:  # noqa: BLE001
        pass
    return {_client_dir_name(n) for n in out} | out


UPLOAD_FOREIGN = "upload_foreign.json"   # _내부/<수임처>/_state/ — 합쳐 왔다가 돌려보내지 못한 업로드본(progress.FOREIGN_UPLOADS)
FOREIGN_TRASH = "_합쳐온업로드본.json"   # 휴지통 업로드본 달 폴더 — {지운 시각: {파일: 표시}} 되살리면 '올리지 마세요'도 함께(반박 검토)
MERGE_JOURNAL = "merge_moving.json"      # _내부/ — 합치기가 옮기는 업로드본 목록(옮기다 멈춘 뒤 다시 합쳐도 되돌릴 기록에 남게 — 반박 검토)
UPLOAD_ORIGIN = "upload_origin.json"     # _내부/<수임처>/_state/ — {"기간/파일": {"from": 합친 수임처}} 합치기로 옮겨 온 업로드본(열 번째 써 보기 중간: '예전 이름'과 구별)


def _load_origin(paths, folder: str) -> dict:
    from kafa.jsonstore import load_json
    data = load_json(paths.internal / folder / "_state" / UPLOAD_ORIGIN, {}) or {}
    return {str(k): v for k, v in data.items() if isinstance(v, dict)} if isinstance(data, dict) else {}


def load_foreign_uploads(paths, folder: str) -> dict:
    from kafa import progress as pg
    return pg.load_foreign(paths.internal, folder)


def _save_foreign_uploads(paths, folder: str, data: dict) -> None:
    from kafa import progress as pg
    pg.save_foreign(paths.internal, folder, data)


def _upload_spot(paths, p: Path, skip: Path | None = None) -> tuple | None:
    """업로드본 파일이 있는 자리 — (상태 폴더의 부모, 상태 폴더 이름, 그 안 상대 경로, 사람이 읽는 곳). 업로드본 폴더면 그 수임처,
    휴지통 수임처 묶음(지운 수임처)이면 그 묶음. 모르는 자리면 None."""
    try:
        rel = p.relative_to(paths.uploads)
        return (paths.internal, rel.parts[0], Path(*rel.parts[1:]).as_posix(), rel.parts[0]) if len(rel.parts) > 1 else None
    except ValueError:
        pass
    groups = paths.internal / TRASH / CLIENT_GROUP
    try:
        rel = p.relative_to(groups)
    except ValueError:
        return None
    if len(rel.parts) < 3 or rel.parts[1] != "업로드본":
        return None
    g = groups / rel.parts[0]
    if skip is not None and g == skip:
        return None
    try:
        import yaml
        gname = str((yaml.safe_load((g / GROUP_RECORD).read_text(encoding="utf-8")) or {}).get("name") or "")
    except Exception:  # noqa: BLE001
        gname = ""
    gname = gname or _split_stamp(g.name)[1]
    return (g, "처리중간", Path(*rel.parts[2:]).as_posix(), f"휴지통의 {gname}")


def _find_moved_upload(paths, m: dict, kdir: str, dirname: str, skip: Path | None = None) -> Path | None:
    """합칠 때 옮긴 업로드본이 지금 어디 있는지(_find_moved_upload_at). m['up']: 앞 합치기로 들어왔던 파일의 원래 주인들 —
    그 주인 폴더에 있으면 먼저 되살린 앞 주인에게 이미 돌아간 것이라 찾지 않는다(열한 번째 써 보기 반박 검토 높음)."""
    owners = [paths.uploads / str(u) for u in m.get("up") or []] if isinstance(m.get("up"), list) else []
    got = _find_moved_upload_at(paths, m, kdir, dirname, skip, owners)
    return None if got is not None and any(o in got.parents for o in owners) else got


def _find_moved_upload_at(paths, m: dict, kdir: str, dirname: str, skip: Path | None = None, owners: list | None = None) -> Path | None:
    """합칠 때 옮긴 업로드본이 지금 어디 있는지 — 남긴 쪽이 그 뒤 다시 합쳐졌거나 · 이름이 바뀌었거나 · 지워졌어도(휴지통 묶음) 찾는다.
    기록에 내용 지문이 있으면 그것으로(이름이 ' (합침)'으로 바뀌어도), 없는 예전 기록은 같은 자리 · 같은 이름으로(하나일 때만)."""
    to = str(m.get("to") or "")
    here = paths.uploads / kdir / to if kdir else None
    want = {k: m[k] for k in ("size", "sha") if k in m}
    from kafa import progress as pg
    if here is not None and here.is_file() and (not want or pg.same_file(here, want)):
        return here
    mine = paths.uploads / dirname
    if want:
        roots = [paths.uploads]
        groups = paths.internal / TRASH / CLIENT_GROUP
        if groups.is_dir():
            roots += [g / "업로드본" for g in sorted(groups.iterdir()) if (g / "업로드본").is_dir() and g != skip]
        for root in roots:
            for f in sorted(root.rglob("*")):
                if not f.is_file() or mine in f.parents or any(o in f.parents for o in owners or []):
                    continue
                try:
                    if f.stat().st_size != want.get("size"):
                        continue
                except OSError:
                    continue
                if pg.same_file(f, want):
                    return f
        return None
    if not to:
        return None
    t = Path(to)
    hits = []
    for c in sorted(paths.uploads.iterdir()) if paths.uploads.is_dir() else []:
        if not c.is_dir() or c == mine or c in (owners or []):
            continue
        d = c / t.parent
        for f in sorted(d.glob(f"{t.stem}*{t.suffix}")) if d.is_dir() else []:
            if f.name == t.name or f.stem.startswith(f"{t.stem} (합침"):
                hits.append(f)
    return hits[0] if len(hits) == 1 else None


def _merge_archive_back(ctx, rec: dict, dirname: str) -> dict:
    """합칠 때 남긴 쪽 보관함으로 옮긴 원본을 되살린 곳 보관함으로 돌려보낸다. 사람이 아는 원본(엑셀 · CSV …)만 센다.
    남긴 쪽이 그 뒤 이름이 바뀌었거나 다시 합쳐졌어도 내용 지문으로 보관함 전체에서 찾는다(업로드본과 같게 — 반박 검토).
    앞 주인(m['up'])에게 이미 돌아간 것은 가져오지 않는다.
    {back: 돌려보낸 수, left: 찾았지만 못 돌려보낸 수, where: {있는 곳: 수}, lost: 찾지 못한 수}"""
    from kafa import progress as pg
    paths = _paths(ctx)
    out: dict = {"back": 0, "left": 0, "where": {}, "lost": 0}
    into = str(rec.get("merged_into") or "")
    kdir = _client_dir_name(into) if into else ""
    if not kdir or kdir == dirname:
        return out
    root = paths.internal / "_archive"
    mine = root / dirname
    names = {_client_dir_name(c["name"]): c["name"] for c in clients_overview(ctx)}

    pool: list = []                                            # 보관함 파일(크기) — 한 번만 훑는다

    def find(m: dict, to: str) -> Path | None:
        here = root / kdir / to
        if here.is_file() and pg.same_file(here, m):
            return here
        if "sha" not in m or not root.is_dir():
            return None
        if not pool:
            for f in sorted(root.rglob("*")):
                try:
                    if f.is_file() and mine not in f.parents:
                        pool.append((f, f.stat().st_size))
                except OSError:
                    continue
            pool.append((None, -1))                            # 훑었다는 표시
        for f, size in pool:
            if f is not None and size == m.get("size") and f.is_file() and pg.same_file(f, m):
                return f
        return None
    owners = lambda m: [root / str(u) for u in m.get("up") or []] if isinstance(m.get("up"), list) else []   # noqa: E731
    for m in rec.get("archive_moved") or []:
        m = m if isinstance(m, dict) else {}
        frm, to = str(m.get("from") or ""), str(m.get("to") or m.get("from") or "")
        if not frm or ".." in Path(frm).parts or ".." in Path(to).parts:
            continue
        counted = Path(frm).suffix.lower() in DATA_EXT
        dst = mine / frm
        if dst.is_file() and pg.same_file(dst, m) and "sha" in m:
            continue                                           # 이미 돌아와 있다
        src = find(m, to)
        if src is None:
            out["lost"] += counted                             # 그 사이 지웠다 — 말없이 넘어가지 않는다
            continue
        if any(o in src.parents for o in owners(m)):
            continue                                           # 먼저 되살린 앞 주인에게 이미 돌아갔다
        try:
            if dst.exists():
                raise FileExistsError(dst)
            dst.parent.mkdir(parents=True, exist_ok=True)
            src.rename(dst)
        except OSError:
            out["left"] += counted
            if counted:
                w = src.relative_to(root).parts[0]
                w = names.get(w, w)
                out["where"][w] = out["where"].get(w, 0) + 1
            continue
        out["back"] += counted
    return out


def _merge_uploads_back(ctx, rec: dict, name: str, dirname: str, group: Path | None = None) -> dict:
    """합쳤다가 휴지통에서 되살린 곳 — 합칠 때 옮긴 업로드본(리포트 · 참고용 포함)을 이 곳으로 돌려보낸다. '올렸음' 표시 · 만든 때 ·
    '올리지 마세요' 표시도 따라간다. 남긴 쪽이 그 뒤 다시 합쳐졌거나 이름이 바뀌었거나 지워졌어도 파일을 찾아서(반박 검토 높음).
    돌려보내지 못한 파일(같은 이름이 이미 있음 · 열려 있음)과, 옮긴 목록이 없는 예전 합치기에서 이 곳 이름으로 시작하는 업로드본은
    있는 자리에 '○○에서 합쳐 옴 — 올리지 마세요' 표시만 남긴다. {back: 돌려보낸 업로드본 수, marked: 표시만 한 수, where: {곳: 수}}"""
    from kafa import progress as pg
    paths = _paths(ctx)
    out = {"back": 0, "marked": 0, "where": {}}
    into = str(rec.get("merged_into") or "")
    kdir = _client_dir_name(into) if into else ""
    if kdir == dirname:
        return out
    is_up = lambda rel: rel.endswith(".xls") and rel.count("/") == 1   # noqa: E731 — 사람이 올리는 업로드본(기간/파일)
    moved = rec.get("uploads_moved")
    if moved is None:                                          # 예전 합치기 — 무엇을 옮겼는지 모른다. 이 곳 이름으로 만든 파일만 표시(옮기지 않음)
        if not kdir or not (paths.uploads / kdir).is_dir() or (rec.get("moved") or {}).get("uploads") == 0:
            return out
        foreign = pg.load_foreign(paths.internal, kdir)
        pre = {f"{n}_" for n in {name, dirname} if n}
        for f in sorted((paths.uploads / kdir).glob("*/*.xls")):
            rel = f"{f.parent.name}/{f.name}"
            if any(f.name.startswith(x) for x in pre) and not f.name.startswith(kdir + "_") and not pg.foreign_from(f, f.parent.name, foreign):
                foreign[rel] = pg.foreign_entry(f, name)
                out["marked"] += 1
        pg.save_foreign(paths.internal, kdir, foreign)
        if out["marked"]:
            out["where"][into] = out["marked"]
        return out
    states: dict[tuple, dict] = {}                             # (부모, 폴더) → {fm, b, fo} — 한 번 읽고 끝에 한 번 적는다

    def state(base, folder) -> dict:
        k = (str(base), str(folder))
        if k not in states:
            states[k] = {"base": base, "folder": folder, "fm": pg.load_file_marks(base, folder),
                         "b": pg.load_file_builds(base, folder), "fo": pg.load_foreign(base, folder)}
        return states[k]
    mine = state(paths.internal, dirname)
    names = {_client_dir_name(c["name"]): c["name"] for c in clients_overview(ctx)}
    emptied: set = set()
    for m in moved:
        m = m if isinstance(m, dict) else {}
        frm = str(m.get("from") or "")
        src = _find_moved_upload(paths, m, kdir, dirname, group) if frm else None
        spot = _upload_spot(paths, src, group) if src is not None else None
        if spot is None:
            continue                                           # 그 사이 지웠다
        there = state(spot[0], spot[1])
        rel, where = spot[2], spot[3]
        where = names.get(where, where)
        dst = paths.uploads / dirname / frm
        try:
            if dst.exists():
                raise FileExistsError(dst)
            dst.parent.mkdir(parents=True, exist_ok=True)
            src.rename(dst)
        except OSError:
            if is_up(rel):
                had = there["fo"].get(rel)
                if not (isinstance(had, dict) and pg.same_file(src, had)):
                    there["fo"][rel] = pg.foreign_entry(src, name)
                out["marked"] += 1
                out["where"][where] = out["where"].get(where, 0) + 1
            continue
        emptied.add(src.parent)
        if is_up(rel):
            out["back"] += 1
        for key in ("fm", "b"):
            if rel in there[key]:
                mine[key][frm] = there[key].pop(rel)
        had = there["fo"].pop(rel, None)
        if isinstance(had, dict) and str(had.get("from") or "") not in ("", name):   # 다른 곳에서 합쳐 온 파일이었다 — 표시도 함께(반박 검토 낮음)
            mine["fo"][frm] = pg.foreign_entry(dst, str(had["from"]))
    for st in states.values():
        pg.save_file_marks(st["base"], st["folder"], st["fm"])
        pg.save_file_builds(st["base"], st["folder"], st["b"])
        pg.save_foreign(st["base"], st["folder"], st["fo"])
    for d in sorted(emptied, key=lambda x: len(x.parts), reverse=True):   # 돌려보내고 빈 달 폴더는 치운다(수임처 폴더 · 묶음은 그대로)
        while d != paths.uploads and d.parent != paths.uploads and d.name != "업로드본":
            try:
                d.rmdir()
            except OSError:
                break
            d = d.parent
    return out


def _merge_state_record(paths, ddir: str, kdir: str, jrec: dict | None = None) -> dict:
    """합치기 전 — 없어지는 쪽 겹침 기록(dup.json 의 거래 키)과 거래처 기준선(recon.json)을, 남기는 쪽에 이미 있던 것과 함께 적는다.
    되살릴 때 이 곳 몫만 돌려보내고 남긴 쪽에서는 합칠 때 더해진 것만 뺀다(열한 번째 써 보기 높음). 값은 해시 키뿐이다.
    옮기다 멈춘 앞 합치기가 이미 옮겼으면(없어지는 쪽 기록이 없다) 그때 적어 둔 것(jrec['state'])을 이어받는다."""
    from kafa.jsonstore import load_json
    st_d, st_k = paths.internal / ddir / "_state", paths.internal / kdir / "_state"
    old = (jrec or {}).get("state") if isinstance((jrec or {}).get("state"), dict) else {}
    if not (st_d / "dup.json").exists() and not (st_d / "recon.json").exists():
        return dict(old or {})
    dup = load_json(st_d / "dup.json", []) or []
    dup = {str(x) for x in dup} if isinstance(dup, list) else set()
    kdup = load_json(st_k / "dup.json", []) or []
    kdup = {str(x) for x in kdup} if isinstance(kdup, list) else set()
    recon = load_json(st_d / "recon.json", {}) or {}
    recon = {str(k): v for k, v in recon.items()} if isinstance(recon, dict) else {}
    krecon = load_json(st_k / "recon.json", {}) or {}
    krecon = krecon if isinstance(krecon, dict) else {}
    if not dup and not recon:
        return dict(old or {})
    return {"dup": sorted(dup), "dup_shared": sorted(dup & kdup),
            "recon": recon, "recon_shared": sorted(k for k in recon if k in krecon)}


def _merge_upstream(paths, ddir: str) -> dict:
    """합치기 전 — 없어지는 쪽(ddir)에 지금 있는 것 중 앞 합치기로 들어온 것(휴지통에 아직 있는 합치기 기록)과 그 원래 주인들.
    {rows: {rowid: [주인 …]}, dup: {키: [..]}, recon: {거래처: [..]}, uploads: {상대 경로: [..]}} — 이번 기록에 함께 적어,
    앞 주인을 먼저 되살렸으면 이 곳을 되살릴 때 그것을 가져오지 않는다(열한 번째 써 보기 반박 검토 높음: 이어 합친 것을 앞에서부터
    되살리면 가운데 곳이 앞 곳의 이력 · 겹침 기록 · 업로드본을 다시 가져갔다). 값은 해시 키 · rowid · 폴더 이름뿐."""
    import yaml
    from kafa import progress as pg
    from kafa.jsonstore import load_json
    out: dict = {"rows": {}, "dup": {}, "recon": {}, "uploads": {}, "archive": {}}
    root = paths.internal / TRASH / CLIENT_GROUP
    recs = []
    for g in sorted(root.iterdir()) if root.is_dir() else []:
        try:
            rec = yaml.safe_load((g / GROUP_RECORD).read_text(encoding="utf-8")) or {}
        except (OSError, ValueError, yaml.YAMLError):
            continue
        if isinstance(rec, dict) and rec.get("merged_into") and rec.get("dirname") and str(rec["dirname"]) != ddir:
            recs.append(rec)
    if not recs:
        return out
    st = paths.internal / ddir / "_state"
    dup = load_json(st / "dup.json", []) or []
    dup = {str(x) for x in dup} if isinstance(dup, list) else set()
    recon = load_json(st / "recon.json", {}) or {}
    recon = recon if isinstance(recon, dict) else {}
    up_dir = paths.uploads / ddir
    files = [f for f in sorted(up_dir.rglob("*")) if f.is_file()] if up_dir.is_dir() else []
    arch_dir = paths.internal / "_archive" / ddir
    arch = [f for f in sorted(arch_dir.rglob("*")) if f.is_file()] if arch_dir.is_dir() else []
    here: dict = {}
    dbp = paths.internal / "kafa.db"
    if dbp.exists() and any(r.get("history_rows") for r in recs):
        from kafa.store.db import VoucherStore
        with VoucherStore(dbp) as store:
            here = store.client_row_fps(ddir)
    lst = lambda v: [str(x) for x in v] if isinstance(v, list) else []   # noqa: E731
    for rec in recs:
        owner = str(rec["dirname"])
        hu = rec.get("history_up") if isinstance(rec.get("history_up"), dict) else {}
        for k, fp in (rec.get("history_rows") or {}).items() if isinstance(rec.get("history_rows"), dict) else []:
            if here.get(int(k)) == str(fp):
                out["rows"][int(k)] = [*lst(hu.get(k, hu.get(str(k)))), owner]
        sm = rec.get("state_moved") if isinstance(rec.get("state_moved"), dict) else {}
        du = sm.get("dup_up") if isinstance(sm.get("dup_up"), dict) else {}
        for k in {str(x) for x in sm.get("dup") or []} - {str(x) for x in sm.get("dup_shared") or []}:
            if k in dup:
                out["dup"][k] = [*lst(du.get(k)), owner]
        ru = sm.get("recon_up") if isinstance(sm.get("recon_up"), dict) else {}
        shared = {str(x) for x in sm.get("recon_shared") or []}
        for k, v in (sm.get("recon") or {}).items() if isinstance(sm.get("recon"), dict) else []:
            if str(k) not in shared and k in recon and recon[k] == v:
                out["recon"][str(k)] = [*lst(ru.get(k)), owner]
        for m in rec.get("uploads_moved") or []:
            if not (isinstance(m, dict) and "sha" in m):
                continue
            for f in files:
                if pg.same_file(f, m):
                    out["uploads"][f.relative_to(up_dir).as_posix()] = [*lst(m.get("up")), owner]
        for m in rec.get("archive_moved") or []:              # 보관함 원본도 같게(반박 검토)
            if not (isinstance(m, dict) and "sha" in m):
                continue
            for f in arch:
                if pg.same_file(f, m):
                    out["archive"][f.relative_to(arch_dir).as_posix()] = [*lst(m.get("up")), owner]
    return out


def _merge_state_back(ctx, rec: dict, dirname: str) -> dict:
    """합쳤다가 되살린 곳 — 합칠 때 옮긴 겹침 기록 · 거래처 기준선 · 처리 이력 줄을 이 곳으로 돌려보낸다(열한 번째 써 보기 높음:
    되살린 곳은 겹침 검사가 꺼져 같은 거래 7건이 업로드본 두 개에 들어갔고, 겹침 창은 남긴 쪽 이름을 댔다).
    남긴 쪽에서는 합칠 때 더해진 것만 뺀다(원래 있던 키 · 그 뒤 바꾼 기준선 값은 그대로). {dup: 돌려보낸 키 수, history: 줄 수}"""
    from kafa.jsonstore import load_json, save_json
    paths = _paths(ctx)
    out = {"dup": 0, "history": 0}
    st = rec.get("state_moved") if isinstance(rec.get("state_moved"), dict) else {}
    into = str(rec.get("merged_into") or "")
    kdir = _client_dir_name(into) if into else ""
    mine = paths.internal / dirname / "_state"
    held: dict = {}

    def back_home(part: str, k: str) -> bool:
        """앞 합치기로 들어왔던 것이 먼저 되살린 앞 주인에게 이미 돌아갔다 — 가져오지 않는다(되살리는 차례가 달라도 같게)."""
        ups = (st.get(f"{part}_up") or {}).get(k) if isinstance(st.get(f"{part}_up"), dict) else None
        for u in ups or []:
            f = paths.internal / str(u) / "_state" / f"{part}.json"
            if (part, u) not in held:
                got = load_json(f, [] if part == "dup" else {}) if f.exists() else None
                held[(part, u)] = got if isinstance(got, (list, dict)) else None
            if held[(part, u)] is not None and k in held[(part, u)]:
                return True
        return False
    dup = {str(x) for x in st.get("dup") or [] if not back_home("dup", str(x))}
    if dup:
        added = dup - {str(x) for x in st.get("dup_shared") or []}
        have = load_json(mine / "dup.json", []) or []
        have = set(have) if isinstance(have, list) else set()
        mine.mkdir(parents=True, exist_ok=True)
        save_json(mine / "dup.json", sorted(have | dup))
        out["dup"] = len(dup)
        # 남긴 쪽 — 그 뒤 이름이 바뀌었으면 더해진 키를 모두 가진 기록을 찾는다
        spots = [paths.internal / kdir / "_state" / "dup.json"] if kdir and kdir != dirname else []
        if not (spots and spots[0].exists()):
            spots = [p for p in sorted(paths.internal.glob("*/_state/dup.json")) if p.parent.parent.name != dirname]
        for p in spots:
            keys = load_json(p, []) or []
            keys = set(keys) if isinstance(keys, list) else set()
            if added and added <= keys:
                save_json(p, sorted(keys - added))
                break
    recon = st.get("recon") if isinstance(st.get("recon"), dict) else {}
    recon = {k: v for k, v in recon.items() if not back_home("recon", str(k))}
    if recon:
        have = load_json(mine / "recon.json", {}) or {}
        have = have if isinstance(have, dict) else {}
        mine.mkdir(parents=True, exist_ok=True)
        save_json(mine / "recon.json", {**recon, **have})
        kp = paths.internal / kdir / "_state" / "recon.json" if kdir and kdir != dirname else None
        if kp is not None and kp.exists():
            shared = {str(x) for x in st.get("recon_shared") or []}
            kr = load_json(kp, {}) or {}
            if isinstance(kr, dict):
                left = {k: v for k, v in kr.items() if k in shared or k not in recon or v != recon[k]}
                if left != kr:
                    save_json(kp, left)
    rows = rec.get("history_rows") if isinstance(rec.get("history_rows"), dict) else {}
    dbp = paths.internal / "kafa.db"
    if rows and dbp.exists():
        from kafa.store.db import VoucherStore
        with VoucherStore(dbp) as store:
            out["history"] = store.split_client(rows, dirname, rec.get("history_up") if isinstance(rec.get("history_up"), dict) else None)
    return out


UPLOAD_GAPS = "upload_gaps.json"


def _gap_path(paths) -> Path:
    return paths.internal / UPLOAD_GAPS


def upload_gaps(ctx) -> list[dict]:
    """지운 업로드본 중 아직 되살리지 않은 것 — 그 건들은 보관함으로 옮겨져 전표 검토에도 없다(다섯 번째 써 보기 높음:
    같은 달 업로드본 하나를 지우면 그 건들이 말없이 빠진 채 '끝'으로 넘어갔다). 같은 이름 업로드본이 다시 생기면 빠진 것이 아니다.
    수임처 폴더 · 달마다 묶어 {client, display, period, files, rows, total, names}."""
    from kafa.jsonstore import load_json
    from kafa.progress import kept_mark, load_file_builds, load_file_marks, load_marks
    paths = _paths(ctx)
    data = load_json(_gap_path(paths), {}) or {}
    names = {_client_dir_name(c["name"]): c["name"] for c in clients_overview(ctx)} if data else {}
    marks = load_marks(paths.internal) if data else {}
    fmarks: dict[str, tuple] = {}
    out: dict[tuple, dict] = {}
    for key, v in data.items():
        if not isinstance(v, dict):
            continue
        folder, period, name = (str(v.get("client") or ""), str(v.get("period") or ""), str(v.get("name") or ""))
        if not folder or not name or (paths.uploads / folder / period / name).exists():
            continue
        if (marks.get(period) or {}).get(names.get(folder, folder)) or (marks.get(period) or {}).get(folder):   # 그 달을 '위하고 올림'으로 표시했다(빠진 건을 보고 확인) — 어느 화면에도 더 띄우지 않는다
            continue
        if folder not in fmarks:
            fmarks[folder] = (load_file_marks(paths.internal, folder), load_file_builds(paths.internal, folder))
        if kept_mark(f"{period}/{name}", *fmarks[folder]):   # 그 파일을 '올렸음'으로 표시했었다 — 위하고에 이미 있다(빠진 건이 아니다 · 검토 뒤 고침)
            continue
        g = out.setdefault((folder, period), {"client": folder, "display": names.get(folder, folder), "period": period,
                                              "files": 0, "rows": 0, "total": 0, "names": []})
        g["files"] += 1
        g["rows"] += int(v.get("rows") or 0)
        g["total"] += int(v.get("total") or 0)
        g["names"].append(name)
    return sorted(out.values(), key=lambda g: (g["client"], g["period"]))


def _note_upload_gap(paths, folder: str, period: str, name: str, stats: dict, stamp: str) -> None:
    from kafa.jsonstore import load_json, save_json
    gp = _gap_path(paths)
    data = load_json(gp, {}) or {}
    data[f"{folder}/{period}/{name}"] = {"client": folder, "period": period, "name": name, "stamp": stamp,
                                         "rows": int(stats.get("rows") or 0), "total": int(stats.get("total") or 0)}
    save_json(gp, data)


def _follow_upload_gaps(paths, old_dir: str, new_dir: str = "") -> dict:
    """수임처 폴더 이름이 바뀌면(이름 바꾸기 · 합치기) '빠진 건' 기록과 휴지통의 그 업로드본 폴더도 따라간다 — 바꾼 뒤 'N건 빠짐'이
    말없이 사라졌다(다섯 번째 써 보기 검토). new_dir 가 없으면(수임처 삭제) 기록만 빼고 돌려준다(휴지통 묶음에 두었다 되살린다)."""
    from kafa.jsonstore import load_json, save_json
    gp = _gap_path(paths)
    data = load_json(gp, {}) or {}
    gone = {k: v for k, v in data.items() if isinstance(v, dict) and v.get("client") == old_dir}
    if gone:
        keep = {k: v for k, v in data.items() if k not in gone}
        if new_dir:
            for v in gone.values():
                keep.setdefault(f"{new_dir}/{v.get('period') or ''}/{v.get('name') or ''}", {**v, "client": new_dir})
        save_json(gp, keep)
    if new_dir and old_dir != new_dir:                     # 휴지통의 지운 업로드본 — 되살리면 새 폴더로 가고 '빠진 건'이 걷히게
        src, dst = paths.internal / TRASH / "업로드본" / old_dir, paths.internal / TRASH / "업로드본" / new_dir
        try:
            if src.is_dir():
                if dst.exists():
                    _merge_tree(src, dst)
                else:
                    src.rename(dst)
        except OSError:
            pass
    return gone


def _drop_upload_gap(paths, folder: str = "", period: str = "", stamp: str = "", name: str = "") -> None:
    """되살렸거나(같은 때 지운 묶음) · 되돌리기로 원본이 받은자료로 돌아간 업로드본은 빠진 것이 아니다."""
    from kafa.jsonstore import load_json, save_json
    gp = _gap_path(paths)
    data = load_json(gp, {}) or {}
    keep = {k: v for k, v in data.items() if not (isinstance(v, dict) and v.get("client") == folder and v.get("period") == period
                                                  and ((stamp and v.get("stamp") == stamp) or (name and v.get("name") == name)))}
    if len(keep) != len(data):
        save_json(gp, keep)


def remove_upload(ctx, client: str, period: str, name: str, *, note: bool = True) -> dict:
    """만든 업로드본 삭제 — 같은 묶음(나눠진 part · 검토 리포트)을 함께 휴지통으로. 위하고 쪽은 그대로다.
    note: 지운 업로드본의 건수 · 합계를 '빠진 건'으로 적어 둔다(upload_gaps) — 되돌리기(undo_upload)는 원본이 받은자료로 돌아가니 적지 않는다."""
    paths = _paths(ctx)
    folder = paths.uploads
    for part in (client, period):
        if part:
            folder = folder / Path(str(part)).name
    name = Path(str(name or "")).name
    target = folder / name
    root = paths.uploads.resolve()
    if (not name.lower().endswith(".xls") or not target.is_file()
            or root not in target.resolve().parents):           # '..' 로 업로드본 폴더 밖을 못 가리킨다
        raise ActionError("그 업로드본을 찾지 못했습니다.")
    i = name.find("_upload")
    prefix = name[:i + len("_upload")] if i >= 0 else Path(name).stem
    group = sorted(f for f in folder.iterdir() if f.is_file() and f.name.startswith(prefix))
    sub = "업로드본/" + "/".join(p for p in (Path(client).name, Path(period).name) if p)
    stamp = _now_stamp()                                  # 한 묶음은 같은 시각 — 휴지통에서 한 줄 · 한 번에 되살린다(두 번째 써 보기 낮음)
    stats: dict = {"rows": 0, "total": 0}
    for f in group:
        if f.suffix.lower() == ".xls":                    # 나눈 part 까지 더한다
            st = _upload_stats(f)
            stats["rows"] += int(st.get("rows") or 0)
            stats["total"] += int(st.get("total") or 0)
    folder_name, period_name = Path(str(client or "")).name, Path(str(period or "")).name
    # 남의 업로드본('○○에서 합쳐 옴 — 올리지 마세요')을 지우면 이 곳에서 빠진 건이 아니다 — 빠진 건으로 적지 않고 표시는 휴지통으로 함께
    # (반박 검토 중간: 받은 쪽에 '2건 빠짐'이 떴고 표시가 남아 같은 이름의 다른 파일을 막았다)
    from kafa import progress as pg
    fo = pg.load_foreign(paths.internal, folder_name) if folder_name and period_name else {}
    gone_fo = {f.name: fo[f"{period_name}/{f.name}"] for f in group
               if f"{period_name}/{f.name}" in fo and pg.foreign_from(f, period_name, fo)} if fo else {}
    for f in group:
        _to_trash(ctx, f, sub, stamp)
    if gone_fo:
        note = False
        for n in gone_fo:
            fo.pop(f"{period_name}/{n}", None)
        pg.save_foreign(paths.internal, folder_name, fo)
        try:
            from kafa.jsonstore import load_json, save_json
            tp = _trash(ctx, sub) / FOREIGN_TRASH
            kept = load_json(tp, {}) or {}
            kept[stamp] = {n: {"from": v.get("from")} for n, v in gone_fo.items()}
            save_json(tp, kept)
        except OSError:
            pass
    if note and stats["rows"]:
        _note_upload_gap(paths, folder_name, period_name, name, stats, stamp)
    while folder != paths.uploads and folder.is_dir() and not any(folder.iterdir()):
        folder.rmdir()                                   # 빈 달 · 수임처 폴더는 치운다
        folder = folder.parent
    return {"ok": True, "removed": len(group), "rows": stats["rows"], "total": stats["total"], "stamp": stamp}


# 되돌린 업로드본 — [되돌려 다시 고르기](undo_upload)로 휴지통에 간 묶음. 그 휴지통 달 폴더에 {시각: {이름 · 건수 · 합계}}로 적어 둔다
# (_STAMP 모양이 아니라 휴지통 목록 · 되살리기가 줍지 않는다). 되살리면 새 업로드본으로 두지 않고 참고용 폴더로(여덟 번째 써 보기 높음:
# 이미 다시 만들어 올린 같은 7건이 '새 파일 — 올리세요'로 돌아와 두 번 올라갈 뻔했다)
UNDONE_UPLOADS = "_되돌린업로드본.json"
REF_UPLOAD_DIR = "참고용_올리지마세요"     # 4_업로드본/<수임처>/<달>/ 아래 — 업로드본 목록 · 진행표에 세지 않는다


def _note_undone_upload(ctx, folder: str, period: str, stamp: str, name: str, rows: int, total: int) -> None:
    from kafa.jsonstore import load_json, save_json
    p = _trash(ctx, "/".join(x for x in ("업로드본", folder, period) if x)) / UNDONE_UPLOADS
    data = load_json(p, {}) or {}
    data[str(stamp)] = {"name": name, "rows": int(rows or 0), "total": int(total or 0),
                        "at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
    save_json(p, data)


def _undone_record(trash_dir: Path, stamp: str) -> dict | None:
    from kafa.jsonstore import load_json
    try:
        got = (load_json(trash_dir / UNDONE_UPLOADS, {}) or {}).get(str(stamp))
    except Exception:  # noqa: BLE001
        return None
    return got if isinstance(got, dict) else None


def _upload_fingerprints(p: Path) -> list[tuple]:
    """업로드본 한 장의 거래(날짜 · 사업자번호 · 거래처 · 합계 · 품명) — 같은 거래가 다른 업로드본에도 있는지 볼 때."""
    from kafa.wehago_compare import vendor_core
    try:
        import xlrd
        ws = xlrd.open_workbook(str(p)).sheet_by_index(0)
    except Exception:  # noqa: BLE001
        return []
    head = {str(ws.cell_value(0, c)).strip(): c for c in range(ws.ncols)} if ws.nrows else {}
    col = lambda vals, *names: next((vals[head[n]] for n in names if n in head), "")
    out = []
    for r in range(1, ws.nrows):
        vals = ws.row_values(r)
        if not any(str(v).strip() for v in vals):
            continue
        try:
            amt = int(round(float(str(col(vals, "합계")).replace(",", "") or 0)))
        except ValueError:
            amt = 0
        out.append((re.sub(r"\D", "", str(col(vals, "거래일자")))[:8], re.sub(r"\D", "", str(col(vals, "사업자번호"))),
                    vendor_core(str(col(vals, "거래처(가맹점명)", "거래처"))), amt, str(col(vals, "품명")).strip()))
    return out


def _upload_overlap(ctx, folder: str, files) -> dict:
    """휴지통의 업로드본(files)의 거래 중 지금 그 수임처 업로드본(모든 달 — 되돌린 뒤 달별로 다시 만들 수 있다)에 있는 것.
    {rows: 겹친 건수, total: 휴지통 업로드본의 건수, names: 겹친 업로드본 이름, marked: 그중 '올렸음' 표시한 것}."""
    from collections import Counter

    from kafa.progress import file_mark, load_file_builds, load_file_marks, load_marks
    paths = _paths(ctx)
    mine = Counter(fp for f in files for fp in _upload_fingerprints(f))
    out = {"rows": 0, "total": sum(mine.values()), "names": [], "marked": []}
    root = paths.uploads / folder
    if not mine or not root.is_dir():
        return out
    marks = load_marks(paths.internal)
    names = {_client_dir_name(c["name"]): c["name"] for c in clients_overview(ctx)}
    fm, builds = load_file_marks(paths.internal, folder), load_file_builds(paths.internal, folder)
    left = Counter(mine)
    for p in sorted(root.glob("*/*.xls")):
        hit = 0
        for fp in _upload_fingerprints(p):
            if left[fp] > 0:
                left[fp] -= 1
                hit += 1
        if hit:
            out["rows"] += hit
            out["names"].append(p.name)
            month = marks.get(p.parent.name) or {}
            if file_mark(p, p.parent.name, fm, str(month.get(names.get(folder, folder)) or month.get(folder) or ""), builds):
                out["marked"].append(p.name)
    return out


def _row_keys(client: str, rows) -> list[tuple]:
    """원본 행마다 (처리 이력 키, 중복 막기 키 | None) — 처리하기와 같은 셈(store._voucher_key · dup_guard.file_keys)."""
    from types import SimpleNamespace

    from kafa.dup_guard import make_key
    from kafa.store.db import _voucher_key
    out, vseen, dseen = [], {}, {}
    for r in rows:
        c = SimpleNamespace(source=r)
        vb = _voucher_key(client, c)
        vn = vseen.get(vb, 0)
        vseen[vb] = vn + 1
        dk = None
        if (getattr(r, "전표상태", "") or "").strip() != "중복전표":
            date = f"{r.연도}-{r.일자}"
            db_ = make_key(date, r.거래처, r.사업자등록번호, r.합계, r.품명)
            dn = dseen.get(db_, 0)
            dseen[db_] = dn + 1
            dk = make_key(date, r.거래처, r.사업자등록번호, r.합계, r.품명, dn)
        out.append((_voucher_key(client, c, vn), dk))
    return out


EXCLUDED_REASON = "담당자제외"      # desk.EXCLUDED_STATUS — 처리 이력의 skip_reason


def undo_upload(ctx, client: str, period: str, name: str) -> dict:
    """업로드본 되돌리기 — 여러 달 거래가 한 달 업로드본으로 묶인 것을 바로잡는다(2026-12-19 사용자: 1~12월이 8월분으로).
    위하고에 올렸음 표시가 없는 업로드본만. 하는 일:
    1) 그 업로드본을 만든 원본을 보관함(_archive/<수임처>)에서 찾는다 — 이름이 같은 원본이 여럿이면(<이름>_2.xlsx …) 처리 이력에 그 달로
       적힌 건이 가장 많은 것. 하나도 맞지 않으면 멈춘다
    2) 원본을 받은자료로 먼저 옮기고, 그다음 업로드본 묶음을 휴지통으로(못 옮기면 원본을 되돌리고 멈춘다)
    3) 중복 막기 기록(dup.json)에서 **이 업로드본으로 올라간 건만** 푼다 — 처리 이력에 이 달 · 빠지지 않은 건(skipped=0)으로 적힌 것.
       다른 파일 몫으로 빠졌던 건 · 담당자가 뺀 건은 그대로(다시 처리해도 빠진다)
    4) 처리 이력의 그 건들은 지우지 않고 거래한 달로 고친다(추천에 쓰인다)
    전표 검토에서 고쳤던 계정 · 유형은 처리 이력에 남아 있어 다시 처리할 때 추천으로 되살아난다."""
    from kafa.io_wehago.reader import read_download_xlsx
    from kafa.jsonstore import load_json, save_json
    from kafa.progress import file_mark, load_file_builds, load_file_marks, load_marks
    paths = _paths(ctx)
    folder_name = Path(str(client or "")).name
    period = Path(str(period or "")).name
    name = Path(str(name or "")).name
    display = {_client_dir_name(c["name"]): c["name"] for c in clients_overview(ctx)}.get(folder_name, folder_name)
    mark = (load_marks(paths.internal).get(period) or {})
    target = paths.uploads / folder_name / period / name
    # 그 파일의 '올렸음' 표시로 — 같은 달의 다른(이미 올린) 파일 표시에 막히지 않게(일곱 번째 써 보기 높음)
    if target.is_file() and file_mark(target, period, load_file_marks(paths.internal, folder_name),
                                      str(mark.get(display) or mark.get(folder_name) or ""), load_file_builds(paths.internal, folder_name)):
        raise ActionError(f"{display} {ym_text(period)}분 '{name}'은 '위하고에 올렸음' 표시가 있어 되돌리지 않습니다"
                          " — 이미 올렸다면 위하고에서 그 전표를 먼저 정리해야 합니다. 올리지 않았다면 표시를 끈 뒤 되돌려 주세요.")
    if not name.lower().endswith(".xls") or not target.is_file():
        raise ActionError("그 업로드본을 찾지 못했습니다.")
    i = name.find("_upload")
    stem = name[:i] if i >= 0 else Path(name).stem
    adir = paths.internal / "_archive" / folder_name
    # 업로드본을 만들 때 남긴 원본 기록(desk.finish) — 이름에 '_2'가 붙었거나 짝이 있는 업로드본도 그 원본 하나로(다섯 번째 써 보기 검토)
    from kafa.desk import upload_sources_path
    rec = (load_json(upload_sources_path(paths, folder_name), {}) or {}).get(f"{period}/{stem}_upload") or {}
    recorded = adir / Path(str(rec.get("archived") or "")).name if rec.get("archived") else None
    if recorded is not None and recorded.is_file():
        pairs = [(recorded, Path(str(rec.get("file") or recorded.name)).name)]
    else:                                               # 기록이 없는(예전) 업로드본 — 이름으로 찾는다
        stems = {stem} | ({stem[len(folder_name) + 1:]} if stem.startswith(folder_name + "_") else set())   # 업로드본 이름 앞에 수임처(desk.finish)
        pairs = [(f, f.name if f.stem in stems else f"{next(x for x in stems if f.stem.startswith(x))}.xlsx")   # 처리할 때의 이름
                 for f in (sorted(adir.glob("*.xlsx")) if adir.is_dir() else [])
                 if f.stem in stems or any(re.fullmatch(re.escape(x) + r"_\d+", f.stem) for x in stems)]   # 같은 이름은 _2, _3 …(runner._uniq)
    db_path = paths.internal / "kafa.db"
    found = []
    if pairs and db_path.exists():
        from kafa.store.db import VoucherStore
        with VoucherStore(db_path) as store:
            for f, orig in pairs:
                try:
                    src_rows = read_download_xlsx(f)
                    keys = _row_keys(folder_name, src_rows)
                except Exception:  # noqa: BLE001
                    continue
                vks = [vk for vk, _ in keys]
                written = store.written_in(folder_name, period, vks, source_file=orig)
                if written:
                    excluded = store.written_in(folder_name, period, vks, source_file=orig, skip_reason=EXCLUDED_REASON)
                    blank = store.blank_account_in(folder_name, period, sorted(written), source_file=orig)
                    found.append((f, orig, keys, written, excluded, src_rows, blank))
    if not found:
        raise ActionError(f"이 업로드본을 만든 원본('{stem}.xlsx')을 보관함에서 찾지 못해 되돌릴 수 없습니다 — 업로드본만 지우려면 '삭제'를 누르세요.")
    if len(found) > 1:                                  # 같은 이름 · 같은 달로 처리한 원본이 둘 이상 — 어느 것인지 가를 수 없다
        raise ActionError(f"보관함에 이 업로드본의 원본으로 보이는 파일이 {len(found)}개 있어 되돌리지 않습니다"
                          f"({', '.join(x[0].name for x in found)}) — 업로드본만 지우려면 '삭제'를 누르세요.")
    src, orig, keys, written, excluded, src_rows, blank = found[0]
    inbox = paths.inbox / folder_name
    dest = inbox / orig
    if dest.exists():
        raise ActionError(f"받은자료에 같은 이름의 파일('{dest.name}')이 있습니다 — 그 파일을 먼저 처리하거나 지운 뒤 되돌려 주세요.")
    prefix = name[:i + len("_upload")] if i >= 0 else Path(name).stem
    for f in target.parent.iterdir():                   # 업로드본 묶음이 열려 있으면(엑셀) 아무것도 옮기기 전에 멈춘다 — 반쯤 옮겨지지 않게
        if f.is_file() and f.name.startswith(prefix):
            try:
                with open(f, "r+b"):
                    pass
            except OSError as e:
                raise ActionError(f"'{f.name}'이 열려 있어 되돌리지 못했습니다 — 엑셀에서 닫은 뒤 다시 눌러 주세요.") from e
    inbox.mkdir(parents=True, exist_ok=True)
    _move(src, dest)                                    # 2) 원본을 받은자료로 먼저
    try:
        gone = remove_upload(ctx, folder_name, period, name, note=False)   #    그다음 업로드본(같이 만든 리포트도) 휴지통으로 — 원본이 돌아오니 '빠진 건'이 아니다
    except Exception:
        _move(dest, src)
        raise
    try:                                                # 휴지통에서 '되돌린 업로드본'으로 알아보게 — 되살려도 새 업로드본이 되지 않는다(여덟 번째 써 보기 높음)
        _note_undone_upload(ctx, folder_name, period, gone.get("stamp") or "", name, gone.get("rows") or 0, gone.get("total") or 0)
    except OSError:
        pass
    try:                                                # 대조표 줄 기록 — 다시 처리하면 같은 원본의 기록을 바꾼다(쌓지 않는다 — 여덟 번째 써 보기 중간)
        from kafa.wehago_compare import mark_undone
        mark_undone(paths.internal, folder_name, orig)
    except Exception:  # noqa: BLE001
        pass
    try:                                                # 되돌린 원본은 다시 '처리 전'(예전 처리 기록이 남아 처리함으로 보이지 않게)
        from kafa.jsonstore import load_json
        pstore = paths.internal / PROCESSED_FILE
        pdata = load_json(pstore, {}) or {}
        if pdata.pop(f"{folder_name}/{orig}", None) is not None:
            pstore.write_text(json.dumps(pdata, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass
    free = {dk for vk, dk in keys if dk and vk in written}
    keep_out = {dk for vk, dk in keys if dk and vk in excluded}   # 담당자가 '올리지 않음'으로 뺀 건 — 다시 처리해도 빠지게
    dup_path = paths.internal / folder_name / "_state" / "dup.json"
    seen = set(load_json(dup_path, []) or [])
    freed = free & seen
    if freed or keep_out - seen:
        save_json(dup_path, sorted((seen - freed) | keep_out))   # 3) 이 업로드본으로 올라간 건의 중복 막기 기록만 푼다
    from kafa.store.db import VoucherStore
    with VoucherStore(db_path) as store:                # 4) 처리 이력은 거래한 달로
        relabeled = store.relabel_periods(folder_name, keys=sorted(written), period=period)
    # 5) 계정을 비운 채 확정해 올라간 건의 '확정' 표시는 푼다 — 다시 처리하면 '확정 · 계정 비움'으로 숨어 '0건 남음'이었다
    #    (여덟 번째 써 보기 중간: '계정 빈 건 N건' 배지에서 되돌렸는데 고를 건이 없었다). 계정을 정해 확정한 건은 그대로 돌아온다
    reopened = 0
    rel = f"{folder_name}/{orig}"
    drop = [f"{rel}#{int(getattr(r, 'raw_index', i))}" for i, (r, (vk, _)) in enumerate(zip(src_rows, keys))
            if vk in blank and vk not in excluded]
    if drop:
        from kafa.screen import reviewed_store
        try:
            had = reviewed_store.load(paths.internal)
            reopened = sum(1 for k in drop if k in had)
            if reopened:
                reviewed_store.update(paths.internal, drop=drop)
        except reviewed_store.StoreError:
            reopened = 0
        _drop_chart_records(ctx, drop)                  # 다시 고를 건 — 계정표가 되돌아와도 다시 확정하지 않게
    try:                                                # 되돌린 업로드본의 원본 기록도 지운다(다시 만들면 새로 적힌다)
        spath = upload_sources_path(paths, folder_name)
        sdata = load_json(spath, {}) or {}
        if sdata.pop(f"{period}/{stem}_upload", None) is not None:
            save_json(spath, sdata)
    except OSError:
        pass
    return {"ok": True, "client": folder_name, "file": dest.name, "freed": len(freed), "relabeled": relabeled,
            "kept_out": len(keep_out), "months": file_months(paths, dest), "reopened": reopened}


def ym_text(period: str) -> str:
    return f"{period[:4]}년 {int(period[5:])}월" if re.fullmatch(r"\d{4}-\d{2}", period or "") else str(period or "")


# ── 조사표 가져오기 ──

RENAMED_FILE = "renamed_clients.json"     # _내부 — 이름 바꾸기 · 합치기의 옛 이름 {옛 이름: {to: 새 이름, bizno: 그때 사업자번호}}


def _note_renamed(ctx, old: str, new: str, bizno: str | None = None, how: str = "rename") -> dict:
    """옛 이름 → 새 이름을 기억한다(여덟 번째 써 보기 중간: 이름을 바꾼 뒤 예전 조사표를 넣으면 같은 사업자가 두 수임처로 갈라졌다).
    그때 사업자번호도 적어 둔다 — 그 뒤 또 바꾸거나 합쳐도 사업자번호로 지금 수임처를 찾는다. 같은 이름으로 되돌리면 그 기록은 지운다.
    bizno: 합치기 — 없어지는 쪽 자신의 사업자번호(없으면 ''). 합친 뒤 남기는 쪽 번호를 적으면 '사업자번호가 같은 곳'이 틀릴 수 있다(검토 뒤 고침).
    how: 'rename'(이름 바꾸기) · 'merge'(합치기) — 업로드본 꼬리표가 '예전 이름'을 이름 바꾸기 기록에만 쓴다(열 번째 써 보기 중간 반박 검토).
    합치기를 거친 기록은 'merge' 로 바꾼다(그 옛 이름은 남긴 쪽의 예전 이름이 아니다).
    돌려주는 것: 바꾸기 전 그 기록들 {열쇠: 앞 값 또는 None} — 합치기 되돌리기가 이것으로 되돌린다."""
    from kafa.jsonstore import load_json, save_json
    path = _paths(ctx).internal / RENAMED_FILE
    data = load_json(path, {}) or {}
    if bizno is None:
        try:
            from kafa.client_info import get as info_get
            bizno = str((info_get(new) or {}).get("bizno") or (info_get(old) or {}).get("bizno") or "")
        except Exception:  # noqa: BLE001
            bizno = ""
    bizno = re.sub(r"\D", "", str(bizno or ""))
    prev: dict = {}
    for k, v in list(data.items()):
        if isinstance(v, dict) and v.get("to") == old:
            prev[k] = dict(v)
            data[k] = {**v, "to": new, **({"how": "merge"} if how == "merge" else {})}
    prev[old] = data.get(old) if isinstance(data.get(old), dict) else None
    prev[new] = data.get(new) if isinstance(data.get(new), dict) else None
    data[old] = {"to": new, "how": how, **({"bizno": bizno} if bizno else {})}
    data.pop(new, None)
    try:
        save_json(path, data)
    except OSError:
        pass
    return prev


def _forget_renamed(ctx, name: str, *, target: bool = True, source: bool = True) -> dict:
    """예전 이름 기록에서 그 이름을 뺀다 — target: 그 이름을 가리키던 기록(수임처를 지웠다 · 같은 이름을 새로 만들었다),
    source: 그 이름 자신의 기록(예전 이름과 같은 이름으로 따로 새 수임처를 만들었다). 뺀 기록 {열쇠: 값}(되살리기용)."""
    from kafa.jsonstore import load_json, save_json
    name = str(name or "").strip()
    path = _paths(ctx).internal / RENAMED_FILE
    data = load_json(path, {}) or {}
    out = {k: v for k, v in data.items() if (target and isinstance(v, dict) and v.get("to") == name) or (source and k == name)}
    if out:
        for k in out:
            data.pop(k, None)
        try:
            save_json(path, data)
        except OSError:
            pass
    return out


def _put_back_renamed(ctx, recs: dict) -> None:
    """수임처를 되살릴 때 — 그 수임처를 가리키던 예전 이름 기록을 돌려놓는다(그 사이 같은 열쇠가 새로 생겼거나 그 이름이 지금 수임처면 그대로)."""
    from kafa.jsonstore import load_json, save_json
    path = _paths(ctx).internal / RENAMED_FILE
    data = load_json(path, {}) or {}
    now = {c["name"] for c in clients_overview(ctx)}
    more = {str(k): {**v, **({"bizno": re.sub(r"\D", "", str(v["bizno"]))} if v.get("bizno") else {})}
            for k, v in (recs or {}).items() if isinstance(v, dict) and str(k) not in data and str(k) not in now}
    if more:
        try:
            save_json(path, {**data, **more})
        except OSError:
            pass


def _undo_merge_renamed(ctx, drop: str, keep: str, before: dict) -> None:
    """합치기 되돌리기 — 합칠 때 바꾼 예전 이름 기록(없어진 쪽 → 남긴 쪽, 없어진 쪽을 가리키던 것)을 합치기 전으로.
    그 뒤 다른 곳으로 바뀐 기록은 그대로 둔다."""
    from kafa.jsonstore import load_json, save_json
    path = _paths(ctx).internal / RENAMED_FILE
    data = load_json(path, {}) or {}
    changed = False
    for k, prev in (before or {}).items():
        k = str(k)
        cur = data.get(k)
        if k == keep:
            continue
        if not (isinstance(cur, dict) and cur.get("to") == keep):
            continue
        if isinstance(prev, dict):
            data[k] = prev
        else:
            data.pop(k, None)
        changed = True
    if changed:
        try:
            save_json(path, data)
        except OSError:
            pass


def _known_client(ctx, name: str) -> bool:
    """이미 있는 수임처 이름인가(조사표 속성 · 받은자료 폴더 · 기본 정보) — 새로 만드는지 가를 때."""
    name = str(name or "").strip()
    if (_paths(ctx).inbox / _client_dir_name(name)).is_dir():
        return True
    try:
        _, _, profiles = _client_store()
        if name in profiles:
            return True
        from kafa.client_info import load_all as _infos
        return name in (_infos() or {})
    except Exception:  # noqa: BLE001
        return False


def _renamed_to(ctx, names: list[str]) -> dict:
    """조사표 · 새 수임처의 이름이 예전 이름이면 지금 수임처 {이름: {to, why}} — 사업자번호(그때 적어 둔 것)가 맞는 곳이 꼭 하나면 그곳,
    아니면 이름 바꾸기 기록을 따라간 곳, 아니면 위하고 수임처관리에서 가져올 때 남긴 위하고 이름(wehago_links name)이 같은 곳. 지금 없는 곳은 빼고."""
    from kafa.jsonstore import load_json
    data = load_json(_paths(ctx).internal / RENAMED_FILE, {}) or {}
    now = {c["name"] for c in clients_overview(ctx)}
    try:
        from kafa.client_info import load_all as _infos
        by_biz: dict[str, list] = {}
        for n, v in (_infos() or {}).items():
            b = re.sub(r"\D", "", str((v or {}).get("bizno") or ""))
            if b and n in now:
                by_biz.setdefault(b, []).append(n)
    except Exception:  # noqa: BLE001
        by_biz = {}
    try:
        from kafa.clients import strip_code_prefix
        from kafa.screen import wehago_clients
        by_wehago = {}
        for n, link in wehago_clients.load_links().items():
            w = strip_code_prefix(str((link or {}).get("name") or "")).strip()
            if w and n in now and w != n:
                by_wehago.setdefault(w, []).append(n)
    except Exception:  # noqa: BLE001
        by_wehago = {}
    out: dict = {}
    for name in names:
        if name in now:
            continue
        rec = data.get(name) if isinstance(data.get(name), dict) else None
        if rec:
            hit = by_biz.get(str(rec.get("bizno") or ""), []) if rec.get("bizno") else []
            if len(hit) == 1:
                out[name] = {"to": hit[0], "why": "예전 이름이 같은 곳"}   # 예전 이름 기록으로 찾았다 — 조사표 줄의 사업자번호로 맞춘 것이 아니다(아홉 번째 써 보기 중간)
                continue
            to, seen = rec.get("to"), {name}
            while to and to not in now and isinstance(data.get(to), dict) and to not in seen:
                seen.add(to)
                to = data[to].get("to")
            if to in now:
                out[name] = {"to": to, "why": "예전 이름이 같은 곳"}
                continue
        hit = by_wehago.get(name) or []
        if len(hit) == 1:
            out[name] = {"to": hit[0], "why": "위하고에서 이 이름인 곳"}
    return out


def _same_names(ctx, profiles: dict) -> dict:
    """가져온 이름 → kafa 에 이미 있는 같은 수임처 이름(앞 코드 표시 · 법인 표기만 다른 것 — kafa.clients.name_key).
    맞는 곳이 꼭 하나일 때만 바꾸고, 없으면 앞 코드 표시만 뗀다."""
    from kafa.clients import prefix_key, strip_code_prefix
    by_key: dict[str, list] = {}
    for c in clients_overview(ctx):
        by_key.setdefault(prefix_key(c["name"]), []).append(c["name"])
    want: dict[str, str] = {}
    for name in profiles:
        hit = by_key.get(prefix_key(name)) or []
        want[name] = name if name in hit else (hit[0] if len(hit) == 1 else strip_code_prefix(name))
    taken: dict[str, int] = {}
    for t in want.values():
        taken[t] = taken.get(t, 0) + 1
    out: dict = {}
    for name, prof in profiles.items():
        target = want[name] if taken[want[name]] == 1 else name      # 조사표의 두 줄이 한 이름으로 모이면 — 따로 둔다(다른 가게일 수 있다)
        out[target] = {**out.get(target, {}), **prof}
    return out


_ORD = ("첫째", "둘째", "셋째", "넷째", "다섯째", "여섯째", "일곱째", "여덟째", "아홉째", "열째",
        "열한째", "열두째", "열셋째", "열넷째", "열다섯째", "열여섯째", "열일곱째", "열여덟째", "열아홉째", "스무째")


def _ordinal(n) -> str:
    """4 → '넷째'(스무째까지), 그 뒤는 '21번째'."""
    try:
        n = int(n)
    except (TypeError, ValueError):
        return f"{n}번째"
    return _ORD[n - 1] if 1 <= n <= len(_ORD) else f"{n}번째"


def _survey_diff(old: dict, new: dict) -> str:
    """조사표로 바뀌는 값 — '직원 있음→없음 · 개인→법인'. 처음 정하는 칸은 '직원 없음'처럼."""
    def show(k, v):
        if k == "client_type":
            return {"corporate": "법인", "individual": "개인"}.get(str(v), str(v))
        if k == "has_employees":
            return "있음" if v else "없음"
        return str(v)
    name = {"client_type": "", "has_employees": "직원 ", "note": "비고 "}   # 처리 기준 화면의 칸 이름 그대로('업종(비고) 가족'으로 읽혔다 — 네 번째 써 보기 낮음)
    if "note" in new and old.get("note") != new.get("note"):
        nv = str(new.get("note") or "")                    # 짧으면 그대로('비고 음식점'), 길면 '바뀜'만(세 번째 써 보기 낮음)
        new = {**new, "note": nv if len(nv) <= 12 else "바뀜"}
        old = {k: v for k, v in old.items() if k != "note"}
    parts = []
    for k, v in new.items():
        if old.get(k) == v:
            continue
        lab = name.get(k, "")
        parts.append(f"{lab}{show(k, old[k])}→{show(k, v)}" if k in old else f"{lab}{show(k, v)}")
    return " · ".join(parts[:3]) or "값 바뀜"


def _emp_conflict(ctx, profiles: dict) -> list[str]:
    """조사표가 '직원 없음'으로 적었는데 사원이 등록된 곳 — '사원 N명'(일곱 번째 써 보기 낮음: 말없이 저장됐다)."""
    out = []
    try:
        from kafa.payroll import people as _people
    except Exception:  # noqa: BLE001
        return out
    for n, p in profiles.items():
        if p.get("has_employees") is False:
            try:
                k = len(_people.people(n, ctx.config_dir) or [])
            except Exception:  # noqa: BLE001 — 급여 파일을 못 읽으면 묻지 않는다
                k = 0
            if k:
                out.append(f"{n}(사원 {k}명)")
    return out[:30]


def _live_names(ctx, names) -> set[str]:
    """지금 있는 수임처 이름 — 지웠다가 같은 이름으로 다시 만든 곳(삭제 기록이 남아 있어도). `_client_now` 와 같은 기준."""
    from kafa import client_accounts
    from kafa.client_info import load_all as info_all
    _, _, profiles = _client_store()
    infos = info_all() or {}
    inbox = _paths(ctx).inbox
    out = set()
    for n in {str(x) for x in names}:
        folder = inbox / _client_dir_name(n)
        if (n in profiles or bool(infos.get(n)) or bool(client_accounts.load(n))
                or (folder.is_dir() and any(folder.iterdir()))):
            out.add(n)
    return out


def _trash_names(ctx, names) -> dict:
    """휴지통(지운 수임처 묶음)에 있는 이름 · 예전 이름 {조사표 이름: {trash: 묶음의 수임처 이름, id, old: 예전 이름인가}}.
    합치기로 생긴 묶음은 빼고, 같은 이름이 여러 묶음이면 가장 나중 것(열 번째 써 보기 중간: 조사표의 예전 이름으로 같은 사업자를 하나 더 만들었다).
    지금 있는 수임처 이름(지웠다가 다시 만든 곳)은 빼고 — 그 줄은 지금 수임처에 넣는다(반박 검토)."""
    import yaml
    root = _trash_root(ctx) / CLIENT_GROUP
    want = {str(n) for n in names}
    want -= _live_names(ctx, want)
    out: dict = {}
    if not want or not root.is_dir():
        return out
    for g in sorted(root.iterdir()):
        if not (g.is_dir() and _STAMP.match(g.name)):
            continue
        try:
            rec = yaml.safe_load((g / GROUP_RECORD).read_text(encoding="utf-8")) or {}
        except (OSError, ValueError, yaml.YAMLError):
            continue
        if rec.get("merged_into") or rec.get("why") == "import_undo":
            continue
        name = str(rec.get("name") or _split_stamp(g.name)[1])
        olds = {str(k) for k in (rec.get("renamed") or {})} if isinstance(rec.get("renamed"), dict) else set()
        for n in want:
            if n == name or n in olds:
                out[n] = {"name": n, "trash": name, "id": f"{CLIENT_GROUP}/{g.name}", "old": n != name}
    return out


def import_survey(ctx, filename: str, data_b64: str, preview: bool = False, restaurant=None, into=None, separate=None,
                  trash=None) -> dict:
    """아버님이 채운 수임처 조사표(엑셀) → 수임처 속성(~/.kafa/clients.yaml). 받은자료 폴더도 만든다.
    restaurant: 미리보기가 물은 '음식점 표시도 켤까요?'에 [켜기]를 누른 수임처 — 그곳만 음식점 표시를 켠다.
    into: {조사표 이름: 지금 수임처} — 미리보기가 '예전 이름'으로 알린 줄을 담당자가 그쪽에 넣기로 고른 것. separate: 따로 새로 더하기로 고른 이름.
    예전 이름인데 둘 다 아니면 넣지 않는다(묻지 않고 합치지도 · 새로 만들지도 않는다 — 여덟 번째 써 보기 중간)."""
    from kafa.clients import merge_profiles, parse_template, pop_industry
    from kafa.clients_cli import _existing, _out_path, _save
    suffix = Path(str(filename or "")).suffix.lower()
    if suffix not in DATA_EXT:
        raise ActionError("조사표 엑셀 파일(.xlsx · .xls)을 골라 주세요.")
    try:
        raw = base64.b64decode(data_b64 or "", validate=True)
    except (ValueError, TypeError) as e:
        raise ActionError("파일을 읽지 못했습니다.") from e
    with tempfile.TemporaryDirectory() as d:
        src = Path(d) / f"조사표{suffix}"
        src.write_bytes(raw)
        issues: list = []
        try:
            profiles = parse_template(src, issues=issues)
        except ValueError as e:
            raise ActionError(f"{e} — 보내 드린 조사표 양식으로 다시 넣어 주세요. 수임처는 바꾸지 않았습니다.") from e
        except Exception as e:
            raise ActionError("조사표를 읽지 못했습니다. 보내 드린 조사표 양식인지 확인해 주세요.") from e
    if not profiles:
        raise ActionError("조사표에서 읽은 수임처가 없습니다(이름 칸이 비어 있는지 확인).")
    # 이름만 있는 줄(값을 하나도 적지 않은 줄)은 건너뛴다 — 양식에 미리 채운 이름을 손대지 않고 다시 넣어도 아무것도 바뀌지 않게,
    # 그 사이 이름을 바꾼 · 지운 수임처가 옛 이름으로 다시 생기지 않게(검토 후속). 새 수임처는 값을 적은 줄이나 '새 수임처'로
    name_only = sorted(n for n, v in profiles.items() if not v)
    profiles = {n: v for n, v in profiles.items() if v}
    if not profiles:
        raise ActionError(f"조사표에 적은 값이 없습니다(이름만 있는 줄 {len(name_only)}개) — '개인/법인' · '직원 있나요?'를 적은 뒤 넣어 주세요. 수임처는 바꾸지 않았습니다.")
    profiles = _same_names(ctx, profiles)                  # '[(109)] 갈비왕' ↔ 이미 있는 '갈비왕' — 같은 수임처로
    # 예전 이름(이름 바꾸기 · 합치기 · 위하고 이름) — 묻는다. 미리보기는 알리기만, 넣을 때는 담당자가 고른 대로(into · separate)
    renamed = _renamed_to(ctx, list(profiles))
    into = {str(k): str(v) for k, v in (into or {}).items() if str(k) in renamed and str(v) == renamed[str(k)]["to"]}
    separate = {str(x) for x in (separate or []) if str(x) in renamed}
    held_renamed = []
    # 지금 있는 수임처(지웠다가 같은 이름으로 다시 만든 곳)는 삭제 기록이 남아 있어도 지운 곳이 아니다(반박 검토)
    gone = _removed_clients(ctx)
    gone -= _live_names(ctx, gone & set(profiles))
    # 휴지통에 있는 이름 · 예전 이름 — 묻는다(trash: {이름: restore · separate}). 고르지 않으면 넣지 않는다.
    # 같은 묶음의 지금 이름 · 예전 이름이 함께 있으면 한 번만 묻고 한 번만 되살린다(반박 검토: 두 번 물어 두 번째 되살리기가 멈췄다)
    in_trash = _trash_names(ctx, [n for n in profiles if n not in renamed])
    trash = {str(k): str(v) for k, v in (trash or {}).items() if str(k) in in_trash and str(v) in ("restore", "separate")}
    trash_rows = {n: profiles.pop(n) for n in in_trash}
    groups: dict[str, list] = {}
    for n in in_trash:
        groups.setdefault(in_trash[n]["id"], []).append(n)
    for gid, ns in groups.items():                      # 지금 이름(묶음 이름) 줄을 앞에 — 묻는 줄 · 이기는 줄
        ns.sort(key=lambda n: (in_trash[n]["old"], n))
    held_trash, restored = [], []
    will_restore: dict[str, str] = {}                   # 되살릴 수임처 이름 → 휴지통 묶음 id — 되살리기는 아래 검사를 모두 지난 뒤에
    if not preview:
        for gid, ns in groups.items():
            how = next((trash[n] for n in ns if n in trash), None)
            if how == "separate":
                for n in ns:
                    profiles[n] = trash_rows[n]
                    separate.add(n)
            elif how == "restore":
                to = str(in_trash[ns[0]]["trash"])
                if to in profiles or _live_names(ctx, [to]):     # 같은 이름이 지금 있다 — 되살리기가 합칠지 묻는 곳이라 넣지 않는다
                    held_trash += ns
                    continue
                merged: dict = {}
                for n in reversed(ns):                   # 지금 이름 줄이 이긴다
                    merged.update(trash_rows[n])
                profiles[to] = merged
                will_restore[to] = gid
            else:
                held_trash += ns
        if not profiles:
            return {"ok": True, "clients": 0, "individual": 0, "corporate": 0, "employees": 0, "no_employees": 0, "issues": len(issues),
                    "skipped_removed": [], "name_only": len(name_only), "industry_filled": 0, "restaurant_on": [], "held_renamed": held_renamed,
                    "held_trash": held_trash, "restored": restored}
    # 예전 이름 줄을 지금 수임처에 넣을 때 — 같은 조사표에 지금 이름 줄도 있으면 그 줄이 이기고 예전 줄은 빈 칸만 채운다
    # (검토 뒤 고침: 예전 줄이 지금 이름 줄을 덮어 법인 → 개인 · 직원 있음 → 없음으로 바뀌었다). 미리보기도 같은 셈으로 보인다
    own_rows = {n: dict(v) for n, v in profiles.items() if n not in renamed}
    if not preview:
        for n in list(profiles):
            if n not in renamed or n in separate:
                continue
            prof = profiles.pop(n)
            if n in into:
                profiles[into[n]] = {**prof, **profiles.get(into[n], {})}     # 이미 있는 줄(지금 이름 줄 · 먼저 넣은 예전 줄)이 이긴다
            else:
                held_renamed.append(f"{n}(지금 {renamed[n]['to']})")
        if not profiles:
            return {"ok": True, "clients": 0, "individual": 0, "corporate": 0, "employees": 0, "no_employees": 0, "issues": len(issues),
                    "skipped_removed": [], "name_only": len(name_only), "industry_filled": 0, "restaurant_on": [], "held_renamed": held_renamed,
                    "held_trash": held_trash, "restored": restored}
    # kafa 에서 지운 수임처 — 조사표에 남아 있어도 다시 더하지 않는다. 예전 이름 줄을 '따로 새로 더하기'로 고른 것은 담당자가 고른 대로 다시 만든다
    # (검토 뒤 고침: 합쳐서 없어진 이름은 고른 뒤에도 말없이 빠졌다). 합쳐서 없어진 이름은 미리보기에서 '예전 이름'으로
    gone -= set(will_restore)                             # 되살려 넣기로 고른 곳은 지운 곳으로 세지 않는다(반박 검토: 되살리고도 값을 버렸다)
    skipped = sorted(n for n in profiles if n in gone and n not in separate and not (preview and n in renamed))
    profiles = {n: v for n, v in profiles.items() if n not in gone or n in separate or (preview and n in renamed)}
    if not profiles and preview and in_trash:
        profiles = {}
    elif not profiles:
        if held_trash or held_renamed:                     # 고르지 않아 넣지 않은 줄뿐 — 바꾼 것 없이 결과로
            return {"ok": True, "clients": 0, "individual": 0, "corporate": 0, "employees": 0, "no_employees": 0, "issues": len(issues),
                    "skipped_removed": skipped, "name_only": len(name_only), "industry_filled": 0, "restaurant_on": [],
                    "held_renamed": held_renamed, "held_trash": held_trash, "restored": restored}
        raise ActionError("조사표의 수임처가 모두 kafa 에서 지운 곳입니다. 다시 쓰려면 '새 수임처'로 더하세요.")
    # 휴지통에서 되살리기 — 검사를 모두 지난 뒤, 속성 파일을 읽기 전에(되살린 속성 위에 조사표 값을 넣는다). 되살리지 못하면 그 줄만 뺀다
    for to, gid in will_restore.items():
        try:
            got = trash_restore(ctx, gid)
        except ActionError:
            got = {"ok": False}
        if got.get("ok"):
            restored.append(to)
        else:
            held_trash += groups.get(gid) or [to]
            profiles.pop(to, None)
    if not profiles:
        return {"ok": True, "clients": 0, "individual": 0, "corporate": 0, "employees": 0, "no_employees": 0, "issues": len(issues),
                "skipped_removed": skipped, "name_only": len(name_only), "industry_filled": 0, "restaurant_on": [],
                "held_renamed": held_renamed, "held_trash": held_trash, "restored": restored}
    industries = pop_industry(profiles)                    # 업종은 속성이 아니라 기본 정보 업종(종목) 빈 칸에(다섯 번째 써 보기 낮음)
    try:
        from kafa.client_info import load_all as _infos
        have_item = {n for n, v in (_infos() or {}).items() if str((v or {}).get("biz_item") or "").strip()}
    except Exception:  # noqa: BLE001
        have_item = set()
    fill = {n: v for n, v in industries.items() if n not in have_item}
    dest = _out_path(None)
    defaults, existing = _existing(dest)
    paths = _paths(ctx)
    new = [name for name in profiles if name not in existing and not (paths.inbox / name).is_dir()]
    try:                                                   # 업종 · 비고에 '음식점 · 식당'이 있는데 음식점 표시가 꺼진 곳 — 묻기만(세 번째 써 보기 낮음)
        from kafa.config_loader import load_rules
        words = [str(w) for w in ((load_rules(ctx.config_dir).get("restaurant_deemed_credit") or {}).get("survey_keywords") or []) if w]
    except Exception:  # noqa: BLE001
        words = []

    def now_of(n):                                     # 미리보기의 예전 이름 줄은 넣을 곳(지금 수임처)의 값으로 본다
        return renamed[n]["to"] if preview and n in renamed else n
    eatery = [n for n, p in profiles.items() if any(w in str(p.get("note") or "") + " " + industries.get(n, "") for w in words)
              and not (existing.get(now_of(n)) or {}).get("restaurant") and not p.get("restaurant")]
    if preview:                                        # 넣기 전에 무엇이 바뀌는지만(전체 써 보기 높음 — 묻지 않고 넣었다)
        changed = [n for n in profiles if n not in new and (n in fill or any((existing.get(n) or {}).get(k) != v for k, v in profiles[n].items()))]   # 폴더만 있고 속성이 없던 곳도(검토 후속)

        def detail(n):
            d = _survey_diff(existing.get(n) or {}, profiles[n]) if any((existing.get(n) or {}).get(k) != v for k, v in profiles[n].items()) else ""
            return " · ".join(x for x in (d, f"업종 {fill[n]}" if n in fill else "") if x) or "값 바뀜"
        new = [n for n in new if n not in renamed]
        changed = [n for n in changed if n not in renamed]

        def was_row(n):
            # '그쪽에 넣기'를 고르면 실제로 저장되는 값만 — 지금 이름 줄이 같은 조사표에 있으면 그 줄이 이기고 이 줄은 빈 칸만 채운다
            to = renamed[n]["to"]
            cur = own_rows.get(to) or {}
            eff = {k: v for k, v in profiles[n].items() if k not in cur}
            have = {**(existing.get(to) or {}), **cur}
            out = {"name": n, "to": to, "why": renamed[n]["why"],
                   "diff": _survey_diff(have, eff) if any(have.get(k) != v for k, v in eff.items()) else "",
                   "counted": to in changed or to in new,       # 지금 이름 줄로 이미 '바뀔 곳'에 센 곳 — 확인 창이 두 번 세지 않게
                   "gone": n in gone}                            # 합쳐서 없어진 이름 — '따로 새로 더하기'는 그 이름을 새로 만든다
            clash = {k: v for k, v in cur.items() if k in profiles[n] and profiles[n][k] != v}
            if clash:
                out["conflict"] = _survey_diff({k: profiles[n][k] for k in clash}, clash)
            return out
        was = [was_row(n) for n in profiles if n in renamed]
        return {"ok": True, "preview": True, "clients": len(profiles), "new": new[:30], "new_count": len(new), "renamed": was[:30],
                "changed": changed[:30], "changed_count": len(changed),
                "changed_detail": [f"{n}({detail(n)})" for n in changed[:30]],   # 무엇이 바뀌나(두 번째 써 보기 낮음)
                "issues": [f"{_ordinal(r)} 줄 {c} 칸 '{v}'" for r, c, v in issues[:10]],
                "skipped_removed": skipped, "restaurant_ask": eatery[:30], "name_only": len(name_only),
                "emp_conflict": _emp_conflict(ctx, profiles),
                # 휴지통 묶음 하나에 한 번 — 지금 이름 줄이 있으면 그 이름으로 묻고, 같은 묶음의 다른 이름은 also 로
                "trashed": [{**in_trash[ns[0]], "also": ns[1:]} for ns in groups.values()][:30]}
    restaurant = list(dict.fromkeys(into.get(str(n), str(n)) for n in restaurant or []))   # 미리보기는 예전 이름으로 물었다 — 넣은 곳 이름으로(검토 뒤 고침)
    for n in restaurant:                                   # 미리보기에서 [켜기]를 누른 곳만
        if n in eatery:
            profiles[n] = {**profiles[n], "restaurant": True}
    # 결과도 미리보기와 같은 셈 — '새로 1곳 · 바뀐 곳 1곳 · 그대로 2곳'(아홉 번째 써 보기 중간: 결과는 '4곳을 가져왔습니다'였다)
    made = list(dict.fromkeys([*new, *(n for n in separate if n in profiles)]))
    moved = [n for n in profiles if n not in made and (n in fill or any((existing.get(n) or {}).get(k) != v for k, v in profiles[n].items()))]
    undo = _undo_start("조사표")                            # '가져오기 되돌리기'로 돌릴 수 있게
    merged = merge_profiles(existing, profiles)
    basis_moved = [n for n in moved if _basis_changed(existing.get(n) or {}, merged.get(n) or {})]
    _save(dest, merged, defaults)
    from kafa.client_info import fill_blank
    filled = fill_blank("biz_item", fill)
    for name in profiles:
        (paths.inbox / name).mkdir(parents=True, exist_ok=True)
    for name in dict.fromkeys([*new, *(n for n in separate if n in profiles)]):   # 새로 만든 곳 · 따로 더한 예전 이름 — 그 이름의 예전 기록 · 삭제 기록은 이제 이 곳이 아니다(검토 뒤 고침)
        _forget_renamed(ctx, name)
        if name in gone:
            _set_removed(ctx, name, False)
    _undo_added(undo, new)
    _undo_finish(undo)
    # 직원 · 개인/법인 같은 처리 기준이 바뀐 곳은 전표 검토를 다시 맞춘다 — 계정표를 바꿀 때처럼(고친 칸은 그대로, 열한 번째 써 보기 중간:
    # '직원 없음'으로 바꿔도 처리한 건은 예전 기준 그대로였다). 조사표 가져오기는 무거운 길(잠금을 잡고 온다)
    rematched, changed_keys = 0, []
    from kafa.config_loader import load_clients
    load_clients.cache_clear()
    for name in basis_moved:
        got = rematch_after_chart(ctx, name, locked=True)
        rematched += int(got.get("rematched") or 0)
        changed_keys += list(got.get("changed_keys") or [])

    def n(key, val):
        return sum(1 for p in profiles.values() if p.get(key) == val)

    return {"ok": True, "clients": len(profiles), "new_names": made, "changed_names": moved,
            "same_count": max(0, len(profiles) - len(made) - len(moved)),
            "individual": n("client_type", "individual"), "corporate": n("client_type", "corporate"),
            "employees": n("has_employees", True), "no_employees": n("has_employees", False),
            "issues": len(issues), "skipped_removed": skipped, "name_only": len(name_only),
            "industry_filled": len(filled),
            "restaurant_on": [n for n in (restaurant or []) if n in eatery], "held_renamed": held_renamed,
            "into": [f"{k} → {v}" for k, v in into.items()], "held_trash": held_trash, "restored": restored,
            "rematched": rematched, "changed_keys": sorted(set(changed_keys))}


# ── 위하고 수임처관리에서 가져오기 ──

def wehago_clients_script(ctx) -> dict:
    """위하고 화면 F12 › Console 에 붙여넣을 조각 — 목록을 차례로 눌러 상세 칸을 읽고 파일로 내려받는다(kafa/wehago_clients.py)."""
    from kafa.screen import wehago_clients
    return {"script": wehago_clients.script(ctx.config_dir),
            "keys": wehago_clients.data_keys(ctx.config_dir)}             # kafa 도우미가 담을 칸(콘솔 글과 같은 칸)


def _wehago_plan(ctx, filename: str, data_b64: str):
    from kafa.screen import wehago_clients
    if Path(str(filename or "")).suffix.lower() != ".json":
        raise ActionError("위하고에서 내려받은 파일(위하고_수임처정보_….json)을 골라 주세요.")
    try:
        raw = base64.b64decode(data_b64 or "", validate=True)
        data = wehago_clients.parse(raw)
    except (ValueError, TypeError) as e:
        raise ActionError(str(e) if isinstance(e, wehago_clients.ImportError_) else "파일을 읽지 못했습니다.") from e
    known = {c["name"]: c.get("bizno", "") for c in clients_overview(ctx)}
    return wehago_clients.plan(data, known, config_dir=ctx.config_dir, removed=_removed_clients(ctx) - set(known))


_WEHAGO_SHOW = ("ceo", "engaged", "tax_type", "biz_type", "biz_item", "tax_office")   # 바뀌는 칸에 값까지 보이는 칸(번호 · 주소는 이름만)


def _wehago_new_values(e, have: dict) -> dict:
    """위하고 값으로 바꿀 칸 — 형식이 이상한 값은 kafa 에 값이 없을 때만. 해지 → 수임이면 남은 해지 일자를 지운다
    (열 번째 써 보기 중간: 수임으로 바뀌었는데 해지 일자가 남아 서로 어긋났다)."""
    new = {k: v for k, v in e.fields.items() if not (k in e.shaky and have.get(k))}
    if new.get("engaged") == "수임" and have.get("engaged") == "해지" and have.get("terminated_on") and not new.get("terminated_on"):
        new["terminated_on"] = ""
    return new


def _wehago_changes(e, have: dict) -> list[str]:
    """값이 있는 칸을 바꾸는 것 — '대표자 이름 김가나→김푸른', '사업장 주소'(값은 보이지 않음). 빈 칸 채우기는 넣지 않는다."""
    from kafa.client_info import LABEL
    out = []
    for k, v in _wehago_new_values(e, have).items():
        old = str(have.get(k) or "")
        if not old or old == str(v or ""):
            continue
        label = LABEL.get(k, k)
        if not v:
            out.append(f"{label} 지움")
        elif k in _WEHAGO_SHOW:
            out.append(f"{label} {old}→{v}")
        else:
            out.append(label)
    return out


def _wehago_doubt(e, kind_now: str) -> str:
    """사업자번호만 같은 낯선 곳 — 이름이 비슷하지 않거나 개인 · 법인이 다르다(열 번째 써 보기 중간: 묻지 않고 대표자 · 수임 여부를 덮었다)."""
    # 이름까지 비슷하면 같은 곳 — 개인 · 법인만 다르면 전처럼 넣고 알리기만(differ)
    if e.how != "사업자번호" or _names_alike(e.match, e.wehago_name):
        return ""
    return "이름이 다름" + (" · 개인 · 법인도 다름" if e.kind and kind_now and e.kind != kind_now else "")


def wehago_clients_preview(ctx, filename: str, data_b64: str) -> dict:
    from kafa.client_info import get
    from kafa.screen import wehago_clients
    p = _wehago_plan(ctx, filename, data_b64)
    out = wehago_clients.summary(p)
    profiles = _client_store()[2]
    for m, e in zip(out["matched"], p.matched):
        m["doubt"] = _wehago_doubt(e, (profiles.get(e.match) or {}).get("client_type", ""))
        m["changes"] = _wehago_changes(e, get(e.match)) if e.fields else []
    return {"ok": True, **out}


def wehago_clients_import(ctx, filename: str, data_b64: str, *, add_new: bool = True,
                          include_closed: bool = False, same_ok=None) -> dict:
    """kafa 에 있는 수임처는 기본 정보를 채우고(위하고 값이 있는 칸만 바꾼다), 없는 곳은 새 수임처로 더한다(고르면).
    개인 · 법인(처리에 쓰인다)은 아직 정하지 않은 수임처에만 넣고, 이미 정한 값과 다르면 알리기만 한다.
    사업자번호만 같고 이름 · 개인 법인이 다른 곳은 same_ok 에 든 것만 넣는다(나머지는 held 로 — 손대지 않음)."""
    from kafa.client_info import get, save
    from kafa.screen import wehago_clients
    p = _wehago_plan(ctx, filename, data_b64)
    same_ok = {str(x) for x in same_ok or []}
    profiles0 = _client_store()[2]
    held = [e.match for e in p.matched if _wehago_doubt(e, (profiles0.get(e.match) or {}).get("client_type", "")) and e.match not in same_ok]
    p.entries = [e for e in p.entries if not (e.match and e.match in held)]
    undo = _undo_start("위하고")                            # 가져오기 전 수임처 속성 · 기본 정보 — '가져오기 되돌리기'로 돌릴 수 있게(이 PC 에만)
    _, _, profiles = _client_store()
    filled, added, closed_left, kind_set = 0, 0, 0, 0
    differ: list[str] = []
    failed: list[str] = []
    links: dict[str, dict] = {}

    def annual(name: str, e) -> None:
        # 간이과세자는 부가세 신고가 연 1회 — 신고 주기를 아직 정하지 않은 수임처에만(docs/domain_notes.md)
        prof = _client_store()[2].get(name) or {}
        if str(e.fields.get("tax_type", "")).startswith("간이") and not prof.get("vat_cycle"):
            try:
                client_save(ctx, name, {"vat_cycle": "연"})
            except ActionError:
                pass
    for e in p.matched:
        if e.fields:
            have = get(e.match)
            # 형식이 이상한 위하고 값은 kafa 에 값이 없을 때만 넣는다
            save(e.match, {**have, **_wehago_new_values(e, have)})
            filled += 1
        cur = (profiles.get(e.match) or {}).get("client_type")
        if e.kind and not cur:
            try:
                client_save(ctx, e.match, {"client_type": e.kind})
                kind_set += 1
            except ActionError as err:
                failed.append(f"{e.match}: 개인 · 법인을 넣지 못함({err})")
        elif e.kind and cur != e.kind:
            differ.append(e.match)
        if e.links or e.raw_name:                               # 위하고 목록 이름 그대로도 — 도우미가 그 이름으로 찾는다(합친 수임처 · '[(109)] 갈비왕')
            links[e.match] = {**e.links, **({"name": e.raw_name} if e.raw_name else {})}
        annual(e.match, e)
    if add_new:
        for e in p.new:
            if e.closed and not include_closed:
                closed_left += 1
                continue
            try:
                client_save(ctx, e.wehago_name, {"client_type": e.kind} if e.kind else {}, new=True)
            except ActionError as err:
                failed.append(f"{e.wehago_name}: {err}")
                continue
            if e.fields:
                save(e.wehago_name, e.fields)
            if e.links or e.raw_name:
                links[e.wehago_name] = {**e.links, **({"name": e.raw_name} if e.raw_name else {})}
            annual(e.wehago_name, e)
            _undo_added(undo, [e.wehago_name])
            added += 1
    if links:
        wehago_clients.save_links(links)
    _undo_finish(undo)
    return {"ok": True, "filled": filled, "added": added, "kind_set": kind_set, "closed_left": closed_left,
            "not_added": 0 if add_new else len(p.new), "differ": differ, "failed": failed, "held": held, "rrn": p.rrn}


# ── 대행사 조회 · 카드번호 ──

def _card_counts() -> dict:
    from kafa.lookup.cards import load_cards
    return {k: len(v) for k, v in load_cards().items()}


def _sheet_approvals(ctx, rows) -> dict:
    """전표 검토 건에 적어 둔 승인번호 {키: 번호}(결제일 · 금액이 맞는 것만) — 대행사 조회 대상을 어느 화면에서나 같게(열 번째 써 보기 낮음)."""
    from kafa.lookup import approvals as _ap
    try:
        return _ap.for_rows(_paths(ctx).internal, rows)
    except Exception:  # noqa: BLE001 — 승인번호 파일을 못 읽으면 승인번호 없이(예전처럼)
        return {}


def _pg_targets(ctx, every: bool = False):
    """전표 검토의 대행사 조회 대상. every=True 면 금액 하한 · 건수 상한 없이(전표 검토에서 고른 한 건)."""
    from kafa.lookup.pg_auto import targets_from_sheet
    from kafa.screen.server import sheet_state
    st = sheet_state(ctx)
    extra = {"min_amount": 0, "top_n": 0} if every else {}
    return targets_from_sheet(st["rows"], config_dir=ctx.config_dir, approvals=_sheet_approvals(ctx, st["rows"]), **extra), st


def _fill_pay(ctx, targets) -> None:
    """대행사 조회 건마다 신용 · 체크 — 받은자료의 원본(위하고 다운로드본) 대변 칸으로. 원본이 없거나 못 읽으면 비워 둔다."""
    from kafa.io_wehago.reader import read_download_xlsx
    from kafa.lookup.pg_auto import pay_kind
    inbox = _paths(ctx).inbox
    cache: dict[str, dict[int, str]] = {}
    for t in targets:
        if t.file not in cache:
            p = inbox / t.file
            got: dict[int, str] = {}
            try:
                if p.is_file() and _within(inbox, p):
                    key = (str(p), p.stat().st_mtime)
                    got = _PAY_CACHE.get(key)
                    if got is None:
                        got = {int(r.raw_index): pay_kind(r.대변계정) for r in read_download_xlsx(p)}
                        _PAY_CACHE.clear() if len(_PAY_CACHE) > 200 else None
                        _PAY_CACHE[key] = got
            except Exception:  # noqa: BLE001 — 형식이 다른 파일(개인카드 변환본 등)도 조회는 그대로
                got = {}
            cache[t.file] = got
        t.pay = cache[t.file].get(int(t.row), "")


_PAY_CACHE: dict = {}
_CARD_CACHE: dict = {}
GRID_READS = "위하고표_*.json"                     # 대행사 조회에서 넣은 위하고 표 읽기 — 넣을 때마다 따로(앞 기간 카드 Code 를 잃지 않게)


def _grid_card_index(ctx, folder: str) -> dict:
    """그 수임처의 위하고 표 읽기 파일들(대조표 고친 뒤 · 대행사 조회에서 넣은 것) → {(날짜, 거래처 알맹이, 합계): 카드 Code}.
    같은 열쇠에 카드가 둘 이상이면 넣지 않는다(어느 카드인지 모름)."""
    from kafa.wehago_compare import SNAP_DIR, vendor_core
    d = _paths(ctx).internal / SNAP_DIR / folder
    files = sorted(d.glob("*_고친뒤.json")) + sorted(d.glob(GRID_READS)) if d.is_dir() else []
    key = tuple((str(f), f.stat().st_mtime) for f in files)
    hit = _CARD_CACHE.get(folder)
    if hit and hit[0] == key:
        return hit[1]
    seen: dict = {}
    for f in files:
        try:
            rows = _read_grid_json(f.read_bytes())["rows"]
        except (OSError, ActionError):
            continue
        for r in rows:
            code = str(r.get("card_code") or "").strip()
            if not code:
                continue
            k = (_grid_date(r.get("date")), vendor_core(r.get("vendor")), abs(_num(r.get("total"))))
            seen.setdefault(k, set()).add(code)
    idx = {k: next(iter(v)) for k, v in seen.items() if len(v) == 1}
    _CARD_CACHE[folder] = (key, idx)
    return idx


def _fill_card_code(ctx, targets) -> None:
    """대행사 조회 건마다 결제 카드(위하고 카드사_Code) — 위하고 표 읽기 파일이 있는 수임처만. 없으면 비워 둔다(예전처럼 카드를 차례로)."""
    from kafa.wehago_compare import vendor_core
    per: dict = {}                                      # 한 번 부를 때 수임처마다 한 번만
    for t in targets:
        folder = _client_dir_name(t.client)
        if folder not in per:
            try:
                per[folder] = _grid_card_index(ctx, folder)
            except Exception:  # noqa: BLE001 — 읽기 파일이 깨졌어도 조회는 그대로
                per[folder] = {}
        idx = per[folder]
        t.card_code = idx.get((t.date, vendor_core(t.vendor), abs(int(t.amount))), "")


def wehago_grid_put(ctx, filename: str, data_b64: str) -> dict:
    """대행사 조회 › 위하고 표 읽기 파일 넣기 — 열린 회사 사업자번호로 수임처를 찾아(사업자번호가 등록된 수임처만) 그 수임처의 최근 표로 둔다.
    거래마다 결제 카드(카드사_Code)를 알아 그 카드로 먼저 조회한다. 등록된 카드 중 Code 가 맞는 장 수를 알린다(번호는 가림)."""
    from kafa.lookup.cards import candidates
    from kafa.lookup.pg_auto import code_key
    from kafa.wehago_compare import SNAP_DIR
    name = Path(str(filename or "").replace("\\", "/")).name
    if Path(name).suffix.lower() != ".json":
        raise ActionError("위하고 표 읽기 파일(kafa_위하고표_….json)을 넣어 주세요.")
    try:
        raw = base64.b64decode(data_b64 or "", validate=True)
    except (ValueError, TypeError) as e:
        raise ActionError("파일을 읽지 못했습니다. 다시 넣어 주세요.") from e
    d = _read_grid_json(raw)
    if not (d.get("company_bizno") or d.get("company_name")):
        raise ActionError("이 파일에는 열린 회사(사업자번호 · 회사 이름)가 없어 어느 수임처인지 모릅니다 — 자료 넣기에서 그 수임처 줄에 넣어 주세요.")
    hits, _by = grid_owners(ctx, d)
    if len(hits) != 1:
        raise ActionError("이 회사의 수임처를 찾지 못했습니다 — 관리 › 수임처의 이름 · 사업자번호를 확인한 뒤 다시(또는 그 수임처 줄에 넣기)."
                          if not hits else "같은 회사로 보이는 수임처가 둘 이상입니다 — 관리 › 수임처에서 확인해 주세요.")
    return _save_grid_read(ctx, hits[0], raw, d)


def _save_grid_read(ctx, folder: str, raw: bytes, d: dict) -> dict:
    """위하고 표 읽기 파일을 그 수임처 몫으로(넣을 때마다 따로 — 위하고표_<읽은 때>.json) → 카드 수 · 등록 카드와 맞는 수."""
    from kafa.lookup.cards import candidates
    from kafa.lookup.pg_auto import code_key
    from kafa.wehago_compare import SNAP_DIR
    stamp = _local_when(d.get("read_at"), datetime.now().timestamp()).strftime("%Y%m%d%H%M%S")
    dest = _paths(ctx).internal / SNAP_DIR / folder / GRID_READS.replace("*", stamp)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.stem + "_새.json")
    tmp.write_bytes(raw)
    tmp.replace(dest)
    codes = {code_key(r.get("card_code")) for r in d["rows"] if str(r.get("card_code") or "").strip()}
    mine = {code_key(c.get("code")) for c in candidates(folder) if c.get("code")}
    return {"ok": True, "client": folder, "rows": len(d["rows"]), "cards_in_file": len(codes), "cards_matched": len(codes & mine),
            "cards_registered": len(candidates(folder))}


def _upload_grid_read(ctx, client: str, raw: bytes) -> dict:
    """자료 넣기에 위하고 표 읽기 파일 — 처리할 자료가 아니라 그 수임처의 결제 카드(카드사_Code)로 둔다.
    사람이 고른 수임처 줄을 믿는다(2026-12-19 사용자: 표 읽기 파일은 사람이 만드는 게 아니니 넣은 곳이 맞다) — 화면에서 읽은 회사 번호가
    다르게 보여도 넣고 알리기만(화면 번호는 거래처 번호를 잘못 집을 수 있었다)."""
    d = _read_grid_json(raw)
    folder = _client_dir_name(client)
    mine = re.sub(r"\D", "", next((c.get("bizno", "") for c in clients_overview(ctx) if c["name"] == folder), "") or "")
    theirs = re.sub(r"\D", "", str(d.get("company_bizno") or ""))
    out = _save_grid_read(ctx, folder, raw, d)
    owners, _by = grid_owners(ctx, d)
    out["grid"] = True
    out["checked"] = folder in owners and len(owners) == 1                 # 사업자번호나 탭 제목의 회사 이름이 이 수임처
    out["why"] = ("" if out["checked"] else "differs" if owners or (mine and theirs and mine != theirs)
                  else "no_client_bizno" if not mine and not d.get("company_name") else "no_screen_bizno")
    return out


def _results_linked(ctx, sheet_rows) -> tuple[dict, dict]:
    """저장된 조회 결과 + 파일로 한꺼번에 찾은 결과를 전표 검토의 같은 건에 이은 것 → (합친 결과, 이은 것).
    전표 검토 행 키로 이미 찾은 결과가 있으면 그것이 먼저다."""
    from kafa.lookup.pg_auto import FOUND, load_results
    from kafa.lookup.pg_file import link_file_results
    results = load_results(_paths(ctx).base)
    linked = link_file_results(sheet_rows, results, config_dir=ctx.config_dir)
    merged = dict(results)
    for k, rec in linked.items():
        if (merged.get(k) or {}).get("status") != FOUND or merged[k].get("date") != rec.get("date"):
            merged[k] = rec
    return merged, linked


def _memo_to_row(ctx, file: str, row: int, line: str, replace: str = "") -> None:
    """전표 검토의 그 건 메모에 조회 결과 한 줄 — 비어 있을 때만(아버님이 쓴 메모는 덮지 않는다).
    replace: 메모가 **이 글 그대로**면(프로그램이 쓴 옛 줄) 새 줄로 바꾼다 — 고쳐 보낸 수임처 답. 덧붙인 글이 있으면 그대로 둔다."""
    if not line or not ctx.lock.acquire(timeout=20):
        return
    try:
        from kafa.screen.server import save_changes, sheet_state
        now = next((r for r in sheet_state(ctx)["rows"] if r.get("file") == file and r.get("row") == row), None)
        cur = str((now or {}).get("memo") or "").strip()
        if now is None or (cur and not (replace and cur == replace.strip())):
            return                        # 조회하는 사이에 메모를 쓰셨으면 그대로
        save_changes(ctx, [{"file": file, "row": row, "memo": line}])
    except Exception:  # noqa: BLE001 — 전표 검토가 엑셀에 열려 있으면 메모만 못 적는다
        pass
    finally:
        ctx.lock.release()


def pg_state(ctx) -> dict:
    """대행사 조회 화면 — 이번 전표 검토의 결제대행사 건(금액 큰 순)과 조회 결과."""
    from kafa.lookup.pg_auto import target_dicts
    targets, st = _pg_targets(ctx)
    counts = _card_counts()
    results, _ = _results_linked(ctx, st["rows"])              # 파일로 찾은 건도 '찾음'으로
    _fill_card_code(ctx, targets)                       # 결제 카드를 아는 건 — 표에 '결제 카드 앎'
    from kafa.lookup.cards import load_cards
    from kafa.lookup.pg_auto import card_code_hit
    allc = load_cards()                                 # 한 번만 읽는다(조회 중에는 2초마다 다시 그린다)
    known = {t.key for t in targets if t.card_code and sum(card_code_hit(c, t) for c in allc.get(t.client) or []) == 1}
    rows = target_dicts(targets, results, ctx.pg_job, counts)
    linked_answers = _answers_linked(ctx, st["rows"])
    _found_by_answer(rows, linked_answers)
    picked = _staff_picked(ctx, st["rows"])               # 계정을 고른 건 — 표에서 '계정 고름'(홈 · 칩과 같은 기준, 열한 번째 써 보기 중간)
    for r in rows:
        r["card_known"] = r["key"] in known
        r["chosen"] = r["key"] in picked and r["key"] not in linked_answers
        r.pop("card_code", None)
    job = ctx.pg_job
    asks = _asks_from_rows(ctx, st["rows"])
    from kafa.lookup.pg_auto import targets_from_sheet
    live = [r for r in st["rows"] if not r.get("exclude")]   # 올리지 않기로 한 건은 빼고(검토 후속)
    apv = _sheet_approvals(ctx, live)
    every = targets_from_sheet(live, config_dir=ctx.config_dir, min_amount=0, top_n=0, approvals=apv)
    big = {t.key for t in targets_from_sheet(live, config_dir=ctx.config_dir, top_n=0, approvals=apv)}
    answered = set(linked_answers)                       # 수임처 답 · 파일로 찾은 것도 찾은 것으로
    small: dict[str, int] = {}                          # 3만원 미만 — 목록에서 뺀 건(수임처마다, 네 번째 써 보기)
    small_month: dict[str, str] = {}                    # 그 수임처의 첫 달 — 단추가 그 달 전표 검토로 연다(검토 후속)
    for t in every:
        if t.key not in big and t.key not in answered and (results.get(t.key) or {}).get("status") != "찾음":
            small[t.client] = small.get(t.client, 0) + 1
            m = str(t.date or "")[:7]
            if re.fullmatch(r"\d{4}-\d{2}", m) and (t.client not in small_month or m < small_month[t.client]):
                small_month[t.client] = m
    return {"sheet": st["sheet"] is not None, "targets": rows,
            "uploaded": st["sheet"] is None and _sheet_uploaded(ctx),
            "asks": {"clients": len(asks), "count": sum(c.건수 for c in asks)},
            "asks_by": {c.수임처: c.건수 for c in asks},    # 수임처로 연 화면이 그 수임처 몫만 세게
            "below_min": small, "below_min_month": small_month,
            "manual": pg_manual_counts(ctx, st["rows"], apv),
            "missing_cards": sorted({t.client for t in targets if not counts.get(t.client)}),
            "running": bool(job and job.running), "message": _pg_message(ctx, "sheet"),
            "labels": pg_labels(ctx), "ready": _browser_ready(), "automation": _automation()}


def _found_by_answer(rows: list, answers: dict) -> None:
    """'찾은 가게 적기' · 수임처 답으로 찾은 건 — 조회 표에서도 '찾음'과 찾은 가게 · 상품으로(두 번째 써 보기: 전표 검토에는 '직접 찾음'인데
    조회 표는 '대기' · 빈 칸이었다). 프로그램이 조회해 찾은 결과가 있으면 그것을 그대로 둔다."""
    from kafa.lookup.pg_auto import FOUND
    for r in rows:
        a = answers.get(r.get("key"))
        if not a or r.get("status") == FOUND or not (a.get("merchant") or a.get("product")):
            continue
        r.update({"status": FOUND, "merchant": a.get("merchant", ""), "product": a.get("product", ""), "answered": True})


def _manual_site(site: dict) -> dict:
    from kafa.lookup.pg_auto import needs_approval
    return {"site": site.get("창구", ""), "inputs": [str(x) for x in site.get("입력") or []],
            "gates": [str(x) for x in site.get("관문") or []], "approval": needs_approval(site)}


def _is_manual(site: dict) -> bool:
    """이번 달 전표(위하고 자료)로는 프로그램이 조회하지 못하는 곳 — 조회기가 없거나, 승인번호가 꼭 필요하다."""
    from kafa.lookup.pg_auto import needs_approval
    return bool(site.get("주소")) and (not site.get("driver") or needs_approval(site))


def pg_manual_counts(ctx, sheet_rows, approvals: dict | None = None) -> list[dict]:
    """조회기가 없는 대행사(KCP · 모빌리언스 …)별 건수 · 금액 — 어느 대행사부터 조회기를 붙일지 정하는 데 쓴다.
    승인번호가 꼭 필요한 곳(KCP · 웰컴)은 승인번호를 적은 건은 표에 들어가므로 세지 않는다(approval=True — '승인번호가 없어 표 밖에 둔 건')."""
    from kafa.lookup.pg_auto import _amount, needs_approval
    from kafa.lookup.stage2 import PG_PAGE, route_for
    if approvals is None:
        approvals = _sheet_approvals(ctx, sheet_rows)
    by: dict[str, dict] = {}
    for r in sheet_rows:
        if r.get("exclude"):
            continue
        route, site = route_for(r.get("vendor", ""), config_dir=ctx.config_dir)
        if route == PG_PAGE and _is_manual(site):
            if site.get("driver") and needs_approval(site) and approvals.get(r.get("key")):
                continue                                      # 승인번호를 적은 건 — 조회 표에 있다
            x = by.setdefault(site.get("창구", ""), {"site": site.get("창구", ""), "count": 0, "amount": 0, "clients": {}, "keys": {},
                                                    "approval": bool(site.get("driver") and needs_approval(site))})
            x["count"] += 1
            c = str(r.get("client") or "")
            x["keys"].setdefault(c, r.get("key"))           # 수임처마다 첫 건 — 띠의 [그 건 보기](여덟 번째 써 보기 낮음)
            x["clients"][c] = x["clients"].get(c, 0) + 1   # 수임처로 연 화면이 그 수임처 몫만 세게(네 번째 확인)
            x["amount"] += abs(_amount(r.get("total")))
    return sorted(by.values(), key=lambda x: (-x["amount"], x["site"]))


def pg_open_site(ctx, site: str) -> dict:
    """config/lookup/pg_sites.yaml 에 적힌 대행사 조회 화면만 기본 브라우저로 연다(조회는 사람이)."""
    from kafa.config_loader import load_pg_sites
    sites = ((load_pg_sites(ctx.config_dir) or {}).get("routes", {}).get("pg_page", {}).get("sites") or {})
    key = str(site or "").strip()
    one = (sites.get(key) or next((v for v in sites.values()                          # 조회기 이름(toss · danal …)으로도
                                   if isinstance(v, dict) and str(v.get("driver") or "") == key), {})) if key else {}
    url = str((one or {}).get("주소") or "")
    if not url.startswith("https://"):
        raise ActionError("열 수 없는 주소입니다.")
    if ctx.opener:
        ctx.opener(url)
    else:
        from kafa.winapp import open_in_edge                  # 화면 안내대로 평소 Edge(없으면 기본 브라우저)
        if not open_in_edge(url):
            import webbrowser
            webbrowser.open(url)
    return {"ok": True}


def _merchant_hints(ctx, sheet_rows, found: dict) -> dict:
    """찾은 실제 가게(대행사 조회 · 수임처 답) → 이 수임처가 그 가게를 처리해 온 계정 {전표 검토 행 키: 추천}.

    이 PC 의 처리 이력(_내부/kafa.db)에서 그 수임처의 건만 본다 — 사업자번호가 있으면 사업자번호로, 없으면 가게 이름(법인 표기 · 띄어쓰기를
    뗀 것)으로. 가장 많이 쓴 계정을 건수와 함께 돌려준다(자동으로 고르지 않는다 — 전표 검토에서 '이 계정으로'). 대변 쪽 계정 · 계정표에 없는
    계정은 추천하지 않는다. AI에게 보내지 않는다(가게 이름 · 사업자번호는 이 PC 안에서만)."""
    from collections import Counter

    from kafa.config_loader import using_client
    from kafa.desk import _names
    from kafa.recommend.seed import bizno_key
    from kafa.rules.agents import normalize
    from kafa.store.db import VoucherStore
    from kafa.clients import resolve_account_text
    db = _paths(ctx).internal / "kafa.db"
    by_row = {r["key"]: r for r in sheet_rows}
    found = {k: f for k, f in found.items() if k in by_row}
    if not found:
        return {}
    hist: dict[str, tuple[dict, dict]] = {}
    clients = {by_row[k].get("client", "") for k in found}
    now_n: dict[str, dict] = {c: {} for c in clients}        # 이번 전표 검토에서 고른 것만 — 화면이 '지난번'과 '이번'을 가른다(아홉 번째 써 보기 낮음)
    for client in clients:
        hist[client] = ({}, {})
    if db.exists():
        with VoucherStore(db) as store:
            for client in clients:
                byb, byn = hist[client]
                for rec in store.seed_records(client):
                    vendor, bizno, code = rec[0], rec[1], int(rec[2])
                    if bizno_key(bizno):
                        byb.setdefault(bizno_key(bizno), Counter())[code] += 1
                    if normalize(vendor):
                        byn.setdefault(normalize(vendor), Counter())[code] += 1
    # 이번 전표 검토에서 담당자가 정한 같은 가게의 계정도(처리 이력은 업로드본을 만든 뒤에야 쌓인다:
    # 두 번째 써 보기 '소망철물을 830으로 정한 뒤 찾은 가게 적기 — 추천 없음'). 추천과 다르게 고친 것 · '확정'을 누른 것만(_staff_picked) —
    # 추천을 그대로 확정한 건이 빠져 그 가게를 확정해도 추천이 붙지 않았다(아홉 번째 써 보기 낮음). 확정 안 한 추천은 담당자 판단인지 몰라 쓰지 않는다
    staff = _staff_picked(ctx, sheet_rows)
    for r in sheet_rows:
        client, chosen = r.get("client", ""), str(r.get("chosen") or "").strip()
        if client not in clients or not chosen or r.get("exclude") or r["key"] in found or r["key"] not in staff:
            continue
        nk = normalize(r.get("vendor", ""))
        if not nk:
            continue
        with using_client(client):
            code, _got = resolve_account_text(chosen, ctx.config_dir)
        if code is not None:
            hist[client][1].setdefault(nk, Counter())[int(code)] += 1
            now_n[client].setdefault(nk, Counter())[int(code)] += 1
    out: dict[str, dict] = {}
    for k, f in found.items():
        client = by_row[k].get("client", "")
        byb, byn = hist.get(client, ({}, {}))
        bk, nk = bizno_key(f.get("bizno", "")), normalize(f.get("merchant", ""))
        cnt, by = (byb.get(bk), "사업자번호") if bk and byb.get(bk) else (byn.get(nk), "가게 이름") if nk else (None, "")
        if not cnt:
            continue
        with using_client(client):
            names = _names(ctx.config_dir)
        from kafa.config_loader import load_credit_side_codes
        credit = load_credit_side_codes(ctx.config_dir)       # 대변 쪽(인출금 · 가수금 · 손익 포함)은 담당자가 고를 수만 — 추천하지 않는다(검토 후속)
        best = next(((c, n) for c, n in cnt.most_common() if c in names and c not in credit), None)
        if best is None:
            continue
        # 지난번(처리 이력)과 이번 전표 검토를 따로 센다 — 섞이면 모두 '지난번'이라 했다(반박 검토 뒤 낮음)
        now_c = (now_n.get(client, {}).get(nk) or Counter()) if by == "가게 이름" else Counter()
        now, now_total = now_c[best[0]], sum(now_c.values())
        out[k] = {"code": best[0], "name": names[best[0]], "count": best[1], "total": sum(cnt.values()), "by": by,
                  "merchant": f.get("merchant", ""), "now": now, "now_total": now_total,
                  "past": best[1] - now, "past_total": sum(cnt.values()) - now_total}
    return out


def pg_results(ctx) -> dict:
    """전표 검토 화면에 붙일 대행사 조회 정보.

    results  {행 키: 저장된 결과}
    rows     {행 키: 대행사 · 상태 · 찾은 것 · 그 수임처 카드 수} — 조회기가 있는 결제대행사 건 모두(금액 하한 없이,
             같은 날짜 · 금액의 결과만 붙는다)
    asks     카드번호로 조회할 수 없는 간편결제 건(네이버페이 …)의 행 키 — 수임처에 확인 요청으로
    todo     '대행사 조회 시작'이 조회할 건수(대행사 조회 › 이번 달 전표와 같은 기준: 3만원 이상 · 아직 못 찾은 것)
    """
    from kafa.lookup.pg_auto import FOUND, target_dicts, targets_from_sheet
    from kafa.lookup.stage2 import APP_ORDER, PG_PAGE, route_for
    every, st = _pg_targets(ctx, every=True)
    results, linked = _results_linked(ctx, st["rows"])        # 파일로 한꺼번에 찾은 것도 같은 건에
    counts = _card_counts()
    keep = ("site", "auto", "status", "merchant", "product", "note", "cards", "client")
    rows = {d["key"]: {k: d.get(k) for k in keep} | ({"linked": True} if d["key"] in linked else {})
            for d in target_dicts(every, results, ctx.pg_job, counts)}
    linked_answers = _answers_linked(ctx, st["rows"])
    for k, g in rows.items():                                  # 직접 적은 가게 · 수임처 답도 '찾음'(N건에서 빠진다 — 두 번째 써 보기)
        one = [{**g, "key": k}]
        _found_by_answer(one, linked_answers)
        g.update({x: v for x, v in one[0].items() if x != "key"})
    apv_all = _sheet_approvals(ctx, st["rows"])
    todo = [t for t in targets_from_sheet(st["rows"], config_dir=ctx.config_dir, approvals=apv_all)
            if rows.get(t.key, {}).get("status") != FOUND]
    asks, manual = [], {}
    ask_kind: dict[str, str] = {}                              # 간편결제 건 → 결제수단 이름('네이버페이') — 홈 띠에 그 달 건에 있는 것만(세 번째 써 보기 낮음)
    auto = _automation()
    for r in st["rows"]:
        if r.get("exclude"):
            continue
        route, site = route_for(r.get("vendor", ""), config_dir=ctx.config_dir)
        if route == APP_ORDER:
            asks.append(r["key"])
            from kafa.lookup.ask import display_name as _ask_name
            ask_kind[r["key"]] = _ask_name(str(site.get("창구") or ""), config_dir=ctx.config_dir)
        elif route == PG_PAGE and (_is_manual(site) or (not auto and site.get("주소"))):
            manual[r["key"]] = _manual_site(site)            # 조회기가 없거나 승인번호가 필요한 곳 — 사람이(또는 카드사 이용내역으로).
            #                                                  자동화 창이 꺼져 있으면(기본) 모든 대행사 건을 사람이 조회 화면에서
    answers = {k: {x: a.get(x, "") for x in ("site", "merchant", "product", "file", "self")}
               for k, a in linked_answers.items()}
    # 찾은 실제 가게 — 이 수임처가 처리해 온 계정을 추천(전표 검토 '이 계정으로')
    day = {r["key"]: str(r.get("date") or "")[:10] for r in st["rows"]}
    found = {k: {"merchant": rec.get("merchant", ""), "bizno": rec.get("bizno", "")} for k, rec in results.items()
             if k in day and rec.get("status") == FOUND and rec.get("date") == day[k] and rec.get("merchant")}
    for k, a in answers.items():
        found.setdefault(k, {"merchant": a.get("merchant", ""), "bizno": ""})
    hints = _merchant_hints(ctx, st["rows"], found)
    job = ctx.pg_job
    from kafa.lookup import approvals as _ap
    approvals = _ap.for_rows(_paths(ctx).internal, [r for r in st["rows"] if r["key"] in manual])   # 승인번호(이 PC 에만, 결제일 · 금액이 맞는 것만)
    chosen = _staff_picked(ctx, st["rows"])                    # 담당자가 확정했거나 직접 고른 건만(확인 요청 탭과 같은 기준 — 아홉 번째 써 보기 높음)
    paired = _refund_pairs([r for r in st["rows"] if r["key"] in set(asks)])   # 같은 달 결제 · 환불 짝은 묻지 않는다(확인 요청 탭과 같게 — 검토 후속)
    # 메모에 받은 답 · 찾은 가게가 적힌 건도(다시 처리해 답 기록과 어긋나도 — 열 번째 써 보기 중간)
    memo_ans = {r["key"] for r in st["rows"] if ANSWER_MEMO in (r.get("memo") or "") or "[직접 찾음" in (r.get("memo") or "")}
    asks_open = [k for k in asks if k not in answers and k not in chosen and k not in paired and k not in memo_ans]   # 답을 받았거나 계정을 고른 건은 빼고(전체 써 보기)
    # 홈 · 칩 · 창 · 작업 화면 카드가 모두 같은 목록으로 센다 — 건수 상한(top_n) 없는 목록(열한 번째 써 보기 중간: 화면마다 3 · 2 · 1건,
    # 중간 반박 검토: 상한 60을 넘으면 홈만 '조회 60 · 직접 찾을 건 10'이고 칩은 '조회 70'이었다). 상한은 '대행사 조회 시작'이 한 번에 도는 수(todo)에만
    all_todo = [t.key for t in targets_from_sheet(st["rows"], config_dir=ctx.config_dir, top_n=0, approvals=apv_all)
                if rows.get(t.key, {}).get("status") != FOUND]
    todo_set = set(all_todo)
    manual_open = [k for k in manual if k not in answers and rows.get(k, {}).get("status") != FOUND and k not in chosen and k not in todo_set]   # 조회할 건과 겹쳐 세지 않게
    # 홈 '여러 수임처 한꺼번에' 줄은 둘 다 같은 기준 — 확정하지 않았고 답 · 메모가 없는 것만(열 번째 써 보기 낮음: '조회'는 확정한 건도 셌다).
    # 확정했지만 가게를 적지 않은 건은 따로(chosen_open). 계정을 고른 건은 '계정 고름 · 가게 미기입'으로 따로(chosen_keys)
    todo_open_keys = [k for k in all_todo if k not in chosen and k not in answers and k not in memo_ans]
    chosen_open = [k for k in todo_set | set(manual) if k in chosen and k not in answers and k not in memo_ans
                   and rows.get(k, {}).get("status") != FOUND]
    chosen_keys = sorted(chosen_open)
    manual_open_keys = list(manual_open)
    todo_open = todo_open_keys
    return {"results": results, "rows": rows, "asks": asks, "asks_open": asks_open, "manual_open": len(manual_open),
            "asks_kinds": sorted({ask_kind[k] for k in asks_open if ask_kind.get(k)}),
            "manual": manual, "answers": answers, "hints": hints, "labels": pg_labels(ctx),
            "approvals": approvals,
            "todo": len(todo), "todo_open": len(todo_open), "chosen_open": len(chosen_open),
            # 화면이 지금 보이는 수임처 · 달 건만 셀 때(세 번째 써 보기) — 건수 상한(top_n) 없이: 다른 수임처 큰 건이 자리를 채워 0으로 보이지 않게(검토 후속)
            "todo_keys": all_todo, "todo_open_keys": todo_open_keys, "chosen_keys": chosen_keys, "manual_open_keys": manual_open_keys,
            "todo_missing_cards": sorted({t.client for t in todo if not counts.get(t.client)}),
            "running": bool(job and job.running), "kind": ctx.pg_kind if job else "",
            "message": _pg_message(ctx, "sheet"), "ready": _browser_ready(), "automation": auto}


def pg_start(ctx, keys: list | None = None) -> dict:
    from kafa.lookup.pg_auto import DRIVERS, FOUND, BrowserSession, LookupJob, memo_line
    _need_automation()
    if ctx.pg_job and ctx.pg_job.running:
        raise ActionError("이미 조회하고 있습니다.")
    targets, st = _pg_targets(ctx, every=bool(keys))    # 골라서 조회하는 건은 금액이 작아도 한다
    _fill_pay(ctx, targets)                             # 조회를 시작할 때만 원본을 읽는다(화면 새로 고침마다 읽지 않게)
    _fill_card_code(ctx, targets)                       # 위하고 표 읽기의 카드 Code — 그 카드부터
    done, _ = _results_linked(ctx, st["rows"])          # 파일로 한꺼번에 찾은 건도 찾은 것으로
    if keys:
        targets = [t for t in targets if t.key in set(keys)]
    else:                                         # 이미 찾은 건은 다시 하지 않는다
        targets = [t for t in targets if (done.get(t.key) or {}).get("status") != FOUND
                   or (done.get(t.key) or {}).get("date") != t.date]
    if not targets:
        raise ActionError("조회할 건이 없습니다.")
    from kafa.lookup.cards import candidates
    no_card = sorted({t.client for t in targets if not candidates(t.client)})
    targets = [t for t in targets if t.client not in no_card]     # 카드가 없는 수임처 건은 조회하지 않는다(모두 '카드번호 필요'로 끝나던 것)
    if not targets:
        raise ActionError(f"카드번호가 등록된 수임처가 없습니다 — {', '.join(no_card[:5])}{' 외' if len(no_card) > 5 else ''}의 카드를 먼저 등록해 주세요.")

    def on_found(t, rec):
        if not t.memo:                            # 아버님이 쓴 메모는 덮지 않는다
            _memo_to_row(ctx, t.file, t.row, memo_line(rec))

    job = LookupJob(base=_paths(ctx).base, targets=targets, drivers=ctx.pg_drivers or dict(DRIVERS),
                    session_factory=ctx.pg_session or BrowserSession, on_found=on_found,
                    config_dir=ctx.config_dir)
    ctx.pg_job, ctx.pg_kind = job, "sheet"
    job.start()
    return {"ok": True, "count": len(targets), "skipped_clients": no_card}


def pg_stop(ctx) -> dict:
    if ctx.pg_job:
        ctx.pg_job.stop = True
    return {"ok": True}


def cards_of(ctx, client: str) -> dict:
    from kafa.lookup.cards import masked_list
    return {"client": client, "cards": masked_list(client)}


def card_copy(ctx, client: str, index) -> dict:
    """조회 화면에 넣을 카드번호 한 장 — 화면이 이 PC 클립보드에만 넣는다(화면에는 계속 가려 보인다, 두 번째 써 보기).
    127.0.0.1 화면에만 돌려주고 기록 · 업무 비서 · AI 에는 넘기지 않는다. 가운데를 가려 등록한 번호는 돌려주지 않는다."""
    from kafa.lookup.cards import is_full, load_cards, mask
    items = load_cards().get(str(client or "").strip()) or []
    try:
        c = items[int(index)]
    except (TypeError, ValueError, IndexError) as e:
        raise ActionError("그 카드를 찾지 못했습니다. 화면을 새로 고쳐 주세요.") from e
    n = str(c.get("number") or "")
    if not is_full(n):
        raise ActionError(f"{mask(n)} 카드는 가운데를 가린 번호로 등록돼 있어 복사할 수 없습니다 — 카드 관리에서 16자리 전체를 다시 넣어 주세요.")
    return {"number": n, "masked": mask(n)}


def card_add(ctx, client: str, number: str, label: str = "") -> dict:
    from kafa.lookup.cards import CardError, add_card
    try:
        return {"ok": True, **add_card(client, number, label)}
    except CardError as e:
        raise ActionError(str(e)) from e


def _cards_report(found: int, bad: int, r: dict) -> dict:
    return {"ok": True, "found": found, "unusable": bad, "added": r["added"], "duplicates": r["duplicates"]}


def card_add_many(ctx, client: str, text: str) -> dict:
    """붙여넣은 여러 줄(한 줄에 한 장 — 번호 뒤에 카드 이름을 써도 된다)."""
    from kafa.lookup.cards import CardError, add_many, find_numbers
    pairs, bad = find_numbers(text)
    if not pairs:
        raise ActionError("카드번호를 찾지 못했습니다 — 한 줄에 한 장씩(15~16자리, 앞 6 · 뒤 4자리는 숫자) 붙여넣어 주세요."
                          + (f" 앞 6 · 뒤 4자리가 가려진 번호 {bad}개는 쓸 수 없습니다." if bad else ""))
    try:
        return _cards_report(len(pairs), bad, add_many(client, pairs))
    except CardError as e:
        raise ActionError(str(e)) from e


def card_import(ctx, client: str, filename: str, data_b64: str) -> dict:
    """카드 목록 파일(위하고 거래처등록 › 카드에서 받은 엑셀 등)에서 카드번호를 찾아 그 수임처에 넣는다 — 칸 이름은 보지 않고
    카드번호 모양(15~16자리)인 값을 찾고, 같은 행의 글(카드사 · 카드 이름)을 이름으로 붙인다."""
    from kafa.lookup.cards import CardError, add_many, find_numbers, table_text
    fname = Path(str(filename or "").replace("\\", "/")).name
    if Path(fname).suffix.lower() not in (".xlsx", ".xls", ".csv"):
        raise ActionError("엑셀(.xlsx · .xls) 또는 CSV 파일만 가져올 수 있습니다.")
    try:
        raw = base64.b64decode(data_b64 or "", validate=True)
    except (ValueError, TypeError) as e:
        raise ActionError("파일을 읽지 못했습니다. 다시 넣어 주세요.") from e
    fd, tmp = tempfile.mkstemp(suffix=Path(fname).suffix.lower(), dir=str(_paths(ctx).internal))
    os.close(fd)
    try:
        Path(tmp).write_bytes(raw)
        text = table_text(Path(tmp))
    except CardError as e:
        raise ActionError(str(e)) from e
    except Exception as e:  # noqa: BLE001 — 엑셀이 아니거나 깨진 파일
        raise ActionError(f"파일을 읽지 못했습니다({type(e).__name__}). 엑셀 · CSV 인지 확인해 주세요.") from e
    finally:
        Path(tmp).unlink(missing_ok=True)
    pairs, bad = find_numbers(text)
    if not pairs:
        raise ActionError(f"'{fname}' 에서 카드번호(15~16자리)를 찾지 못했습니다."
                          + (f" 앞 6 · 뒤 4자리가 가려진 번호 {bad}개는 쓸 수 없습니다 — 번호가 다 보이는 파일로 받아 주세요." if bad else ""))
    try:
        return _cards_report(len(pairs), bad, add_many(client, pairs))
    except CardError as e:
        raise ActionError(str(e)) from e


def card_remove(ctx, client: str, index) -> dict:
    from kafa.lookup.cards import CardError, remove_card
    try:
        remove_card(client, int(index))
    except (CardError, ValueError) as e:
        raise ActionError(str(e)) from e
    return {"ok": True}


# ── 대행사 조회: 파일로 한꺼번에 · 한 건 ──

PG_FILE_EXT = (".xlsx", ".xls", ".csv")


def _refund_pairs(rows: list[dict]) -> set:
    """같은 수임처 · 같은 달 · 같은 거래처 · 같은 금액의 결제와 그 뒤 환불 — 짝이 된 행 키(lookup/ask.collect_rows 와 같은 기준)."""
    from kafa.lookup.ask import normalize_amount
    out: set = set()
    pos = [r for r in rows if normalize_amount(r.get("total", "")) > 0]
    for n in [r for r in rows if normalize_amount(r.get("total", "")) < 0]:
        amt, d = -normalize_amount(n.get("total", "")), str(n.get("date") or "")
        cand = [p for p in pos if p["key"] not in out and p.get("client") == n.get("client") and p.get("vendor") == n.get("vendor")
                and normalize_amount(p.get("total", "")) == amt and str(p.get("date") or "")[:7] == d[:7] and str(p.get("date") or "") <= d]
        if cand:
            best = max(cand, key=lambda p: str(p.get("date") or ""))   # 가장 가까운 앞 결제
            out.update((best["key"], n["key"]))
    return out


def _pg_dir(ctx) -> Path:
    from kafa.lookup.pg_file import FOLDER
    d = _paths(ctx).base / FOLDER
    d.mkdir(parents=True, exist_ok=True)
    return d


def _one_card(number: str) -> list[dict]:
    """화면에서 직접 입력한 카드번호 — 이번 조회에만 쓰고 저장하지 않는다."""
    from kafa.lookup.cards import CardError, normalize_number
    try:
        return [{"number": normalize_number(number)}]
    except CardError as e:
        raise ActionError(str(e)) from e


def pg_file_load(ctx, filename: str, data_b64: str, client: str = "") -> dict:
    """위하고 신용카드 파일 · 카드사 이용내역을 받아 그 안의 대행사 건을 고른다(아직 조회하지 않는다)."""
    from kafa.lookup.pg_file import PgFileError, read_rows
    name = Path(str(filename or "").replace("\\", "/")).name
    if not name or Path(name).suffix.lower() not in PG_FILE_EXT:
        raise ActionError("엑셀(.xlsx · .xls) 이나 .csv 파일을 넣어 주세요.")
    try:
        raw = base64.b64decode(data_b64 or "", validate=True)
    except (ValueError, TypeError) as e:
        raise ActionError("파일을 읽지 못했습니다. 다시 넣어 주세요.") from e
    if not raw or len(raw) > MAX_FILE:
        raise ActionError("빈 파일이거나 너무 큽니다(40MB 넘음).")
    dest = _pg_dir(ctx) / "받은파일" / name
    dest.parent.mkdir(parents=True, exist_ok=True)
    n = 2
    while dest.exists() and dest.read_bytes() != raw:  # 같은 이름의 다른 파일은 덮어쓰지 않고 '(2)'로 따로 둔다 — 결과 엑셀 · 조회 목록이 섞이지 않게(전체 써 보기 높음)
        dest = dest.with_name(f"{Path(name).stem} ({n}){Path(name).suffix}")
        n += 1
    name = dest.name
    dest.write_bytes(raw)
    try:
        rows, kind = read_rows(dest, config_dir=ctx.config_dir)
    except PgFileError as e:
        dest.unlink(missing_ok=True)              # 양식이 아니라고 거절한 파일은 남기지 않는다
        raise ActionError(str(e)) from e
    ctx.pg_file = _pg_file_entry(ctx, name, kind, rows, str(client or ""))
    _pg_file_meta(ctx, {"name": name, "client": str(client or "")})
    return pg_file_state(ctx)


def _pg_file_entry(ctx, name: str, kind: str, rows, client: str) -> dict:
    """넣은 파일의 조회 목록 — 수임처를 알 때만 전표 검토의 승인번호를 잇는다(_file_approvals)."""
    from kafa.lookup.pg_file import app_order_rows, app_orders, no_approval, targets_from_rows
    # 수임처를 고르지 않았으면 확실할 때만 짐작한 곳(_rows_client_guess)으로 줄을 묶는다 — 결과 엑셀의 '카드' 칸이 비었다(아홉 번째 써 보기 낮음)
    who, note = (str(client or "").strip(), "") if str(client or "").strip() else _rows_client_guess(ctx, rows, name)
    _file_approvals(ctx, rows, who, guess=not note)
    return {"name": name, "kind": kind, "rows": len(rows), "client": client, "guess": "" if client else who, "guess_note": note,
            "targets": targets_from_rows(rows, name, client=who, config_dir=ctx.config_dir),
            "no_approval": no_approval(rows, config_dir=ctx.config_dir),
            "app_order": app_orders(rows, config_dir=ctx.config_dir),
            "app_order_rows": [(r.date, r.amount) for r, _ in app_order_rows(rows, config_dir=ctx.config_dir)]}


def _rows_client_guess(ctx, rows, name: str = "") -> tuple[str, str]:
    """수임처를 고르지 않고 넣은 파일의 수임처 → (수임처, 짐작하지 않은 까닭). 확실하지 않으면 ('', …).
    카드가 먼저다 — 파일 이름에 수임처 이름이 하나만 들어 있어도 카드가 다른 수임처 것이면 짐작하지 않는다(아홉 번째 써 보기 반박 검토 뒤 중간:
    '하나카드_이용내역'이 카드 주인 아닌 '(주)하나'로 묶여 다른 수임처 승인번호 · 찾은 가게가 붙었다). 카드가 없거나 맞으면 파일 이름,
    파일 이름이 없으면 _file_client_guess(카드 · 전표 검토)."""
    from kafa.lookup.stage2 import PG_PAGE, route_for
    hints = [r.card_hint for r in rows]
    by_name = _file_name_client(ctx, name)
    if by_name:
        owners = [o for o in _card_owners(hints) if o]
        if all(by_name in o for o in owners):
            return by_name, ""
        cards_of = " · ".join(f"'{c}'" for c in sorted(set().union(*owners)))
        return "", f"파일 이름은 '{by_name}' 같은데 카드는 {cards_of} 것입니다 — 어느 수임처 파일인지 골라 주세요."
    try:
        from kafa.screen.server import sheet_state
        sheet_rows = sheet_state(ctx)["rows"]
        items = []
        for r in rows:
            route, site = route_for(r.vendor, config_dir=ctx.config_dir)
            if route == PG_PAGE:
                items.append((r.row, r.date, r.amount, site.get("창구", "")))
        return _file_client_guess(ctx, items, sheet_rows, hints=hints), ""
    except Exception:  # noqa: BLE001 — 전표 검토가 없거나 못 읽으면 짐작하지 않는다
        return "", ""


def _card_owners(hints) -> list[set]:
    """카드 뒤 4자리마다 이 PC 카드 목록(~/.kafa/cards.yaml)에서 그 카드를 가진 수임처들(모르는 카드는 빈 것)."""
    hs = {str(h).strip() for h in hints or () if len(str(h or "").strip()) == 4}
    if not hs:
        return []
    try:
        from kafa.lookup.cards import load_cards
        cards = load_cards()
    except Exception:  # noqa: BLE001 — 카드 목록을 못 읽으면 카드로는 모른다
        return []
    return [{c for c, its in cards.items() if any(str(i.get("number") or "").endswith(h) for i in its)} for h in sorted(hs)]


def _file_name_client(ctx, name: str) -> str:
    """파일 이름에 들어 있는 수임처 이름(법인 표시 · 띄어쓰기 빼고 두 글자 넘게) — 꼭 한 곳일 때만."""
    stem = _name_key(Path(str(name or "")).stem)
    try:
        from kafa.config_loader import load_pg_sites
        words = ((load_pg_sites(ctx.config_dir) or {}).get("file_client_guess") or {}).get("card_company_words") or ()
    except Exception:  # noqa: BLE001
        words = ()
    for w in sorted((_name_key(x) for x in words), key=len, reverse=True):   # 카드사 이름('하나카드')은 수임처 이름이 아니다
        if w:
            stem = stem.replace(w, " ")
    if len(stem.replace(" ", "")) < 2:
        return ""
    try:
        _, _, profiles = _client_store()
        known = set(profiles) | {p.name for p in _paths(ctx).inbox.iterdir() if p.is_dir()}
    except Exception:  # noqa: BLE001
        return ""
    known -= _removed_clients(ctx)
    hits = [c for c in known if len(_name_key(c)) >= 2 and _name_key(c) in stem]
    hits = [c for c in hits if not any(o != c and _name_key(c) in _name_key(o) for o in hits)]   # '가나'와 '가나상사'면 긴 쪽
    return hits[0] if len(hits) == 1 else ""


def _file_approvals(ctx, rows, client: str, guess: bool = True) -> None:
    """파일 줄의 빈 승인번호를 전표 검토의 같은 건에 적어 둔 것으로(다섯 번째 써 보기 낮음 — 적어 두었는데 '승인번호가 없어 뺀 건'이었다).
    그 파일의 수임처를 알 때만 — 모르면(파일을 막 넣음) 다른 수임처의 같은 날 · 같은 금액 건 번호가 붙을 수 있어 잇지 않는다
    ([조회 시작]이 수임처를 정하면 다시 읽어 잇는다 · 다섯 번째 써 보기 검토). 승인번호는 이 PC 안에서만 쓴다."""
    from kafa.lookup import approvals
    from kafa.lookup.pg_file import fill_approvals
    from kafa.lookup.stage2 import PG_PAGE, route_for
    try:
        from kafa.screen.server import sheet_state
        sheet_rows = sheet_state(ctx)["rows"]
        if not str(client or "").strip() and guess:
            items = []
            for r in rows:
                route, site = route_for(r.vendor, config_dir=ctx.config_dir)
                if route == PG_PAGE:
                    items.append((r.row, r.date, r.amount, site.get("창구", "")))
            client = _file_client_guess(ctx, items, sheet_rows, hints=[r.card_hint for r in rows])
        if not str(client or "").strip():
            return
        nos = approvals.for_rows(_paths(ctx).internal, sheet_rows)
        if nos:
            fill_approvals(rows, sheet_rows, nos, client=client, config_dir=ctx.config_dir)
    except Exception:  # noqa: BLE001 — 전표 검토가 없거나 못 읽으면 파일 값 그대로
        return


def _file_client_guess(ctx, items: list[tuple], sheet_rows: list[dict], hints=()) -> str:
    """수임처를 고르지 않고 넣은 파일이 어느 수임처 것인지 — 확실할 때만, 아니면 ''(잇지 않는다: 다른 수임처의 승인번호 · 찾은 가게가
    이 파일에 적히지 않게). 여섯 번째 써 보기 낮음: 가게 · 승인번호를 적어 두고 수임처 없이 파일을 넣으면 모두 '대기'였다.

    1) 카드: 파일의 카드 뒤 4자리가 이 PC 의 카드 목록(~/.kafa/cards.yaml)에서 모두 한 수임처 카드에만 맞으면 그 수임처
       (다른 수임처 카드와도 맞거나 섞이면 짐작하지 않는다).
    2) 전표 검토: 같은 날짜 · 금액 · 창구 건이 있는 줄 가운데 한 수임처에만 맞는 줄이 그 수임처로 일정 수 · 일정 몫 이상
       (config/lookup/pg_sites.yaml file_client_guess — 검토 뒤: 우연히 두 건만 맞아도 이었다)."""
    from kafa.config_loader import load_pg_sites
    from kafa.lookup.pg_file import sheet_candidates
    owners = _card_owners(hints)
    if owners:
        if any(len(o) > 1 for o in owners) or len(set().union(*owners)) > 1:
            return ""                                     # 카드가 여러 수임처를 가리킨다 — 짐작하지 않는다
        if all(len(o) == 1 for o in owners):
            return next(iter(owners[0]))
    conf = (load_pg_sites(ctx.config_dir) or {}).get("file_client_guess") or {}
    least = int(conf.get("min_matches", 3) or 3)
    share = float(conf.get("min_share", 0.8) or 0.8)
    cands = sheet_candidates(items, sheet_rows, config_dir=ctx.config_dir)
    if not cands:
        return ""
    count: dict[str, int] = {}
    for rows in cands.values():
        who = {str(r.get("client") or "") for r in rows}
        if len(who) == 1 and "" not in who:
            c = next(iter(who))
            count[c] = count.get(c, 0) + 1
    if not count:
        return ""
    best, n = max(count.items(), key=lambda kv: kv[1])
    return best if n >= least and n / len(cands) >= share else ""


def _file_found_in_sheet(ctx, f, rows: list[dict], links: dict | None = None) -> dict[str, dict]:
    """파일의 대행사 건 가운데 전표 검토의 같은 건에서 이미 찾은 것(조회 결과 · '찾은 가게 적기' · 수임처 답) → {파일 줄 열쇠: 찾은 것}.
    '파일로 한꺼번에'가 그 건을 '대기'로 두고 결과 엑셀도 비웠다(다섯 번째 써 보기 낮음).
    links: 주면 {파일 줄 열쇠: (전표 검토 줄 열쇠, 수임처)}를 채운다 — 결과 줄에서 [찾은 가게 적기](열 번째 써 보기 낮음)."""
    from kafa.lookup.pg_auto import FOUND
    from kafa.lookup.pg_file import match_sheet
    try:
        from kafa.screen.server import sheet_state
        sheet_rows = sheet_state(ctx)["rows"]
    except Exception:  # noqa: BLE001
        return {}
    items = [(d["key"], d["date"], d["amount"], d["site"]) for d in rows if d.get("status") != FOUND]
    who = str(f.get("client") or f.get("guess") or "").strip() or ("" if f.get("guess_note") else _file_client_guess(
        ctx, items, sheet_rows, hints=[getattr(t, "card_hint", "") for t in f.get("targets") or []]))
    if not who:                                          # 수임처를 모르면 다른 수임처의 같은 건과 잇지 않는다(다섯 번째 써 보기 검토)
        return {}
    mine = {t.key for t in f["targets"]}
    hit = match_sheet(items, sheet_rows, client=who, config_dir=ctx.config_dir)
    if not hit:
        return {}
    if links is not None:
        links.update({fk: (sk, who) for fk, sk in hit.items()})
    merged, _ = _results_linked(ctx, sheet_rows)
    answers = _answers_linked(ctx, sheet_rows)
    out = {}
    for fk, sk in hit.items():
        rec = merged.get(sk) or {}
        if rec.get("status") == FOUND and rec.get("from") not in mine:
            out[fk] = {"status": FOUND, "merchant": rec.get("merchant", ""), "product": rec.get("product", ""),
                       "bizno": rec.get("bizno", ""), "note": "전표 검토에서 찾은 것"}
            continue
        a = answers.get(sk) or {}
        if a.get("merchant") or a.get("product"):
            out[fk] = {"status": FOUND, "merchant": a.get("merchant", ""), "product": a.get("product", ""),
                       "note": "전표 검토에 직접 찾아 적은 것" if a.get("self") else "수임처 답"}
    return out


PG_FILE_META = "pg_file.json"     # _내부/ — 대행사 조회 '파일로 한꺼번에'에 마지막으로 넣은 파일(프로그램을 다시 켜도 이어서 보고 지우게)


def _pg_file_meta(ctx, meta: dict | None) -> None:
    p = _paths(ctx).internal / PG_FILE_META
    if meta is None:
        if p.exists():
            p.unlink()
        return
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    if meta.get("name") and meta.get("client"):           # 파일마다 고른 수임처 — '다시 열기'가 잊지 않게(검토 후속)
        q = _paths(ctx).internal / "pg_file_clients.json"
        try:
            known = json.loads(q.read_text(encoding="utf-8")) if q.exists() else {}
        except (OSError, ValueError):
            known = {}
        known[str(meta["name"])] = str(meta["client"])
        q.write_text(json.dumps(known, ensure_ascii=False), encoding="utf-8")


def _pg_file(ctx):
    """넣은 파일 — 프로그램을 다시 켰으면(메모리에 없으면) 마지막에 넣은 파일을 받은파일 폴더에서 다시 읽는다."""
    if ctx.pg_file:
        return ctx.pg_file
    from kafa.lookup.pg_file import PgFileError, read_rows
    p = _paths(ctx).internal / PG_FILE_META
    try:
        meta = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    name, client = str(meta.get("name") or ""), str(meta.get("client") or "")
    src = _pg_dir(ctx) / "받은파일" / Path(name).name
    if not name or not src.is_file():
        _pg_file_meta(ctx, None)
        return None
    try:
        rows, kind = read_rows(src, config_dir=ctx.config_dir)
    except (PgFileError, OSError, ValueError):
        return None
    ctx.pg_file = _pg_file_entry(ctx, src.name, kind, rows, client)
    return ctx.pg_file


def _file_found_before(ctx, f: dict, rows: list, links: dict) -> None:
    """전표 검토에 같은 건이 없는 줄(업로드본을 이미 만든 달 …) — 전에 전표 검토 건으로 찾아 둔 결과(날짜 · 금액 · 대행사가 같고 하나뿐)가
    있으면 '찾음'으로, 없으면 no_sheet 표시(찾은 것은 결과 엑셀에만 남는다). 열한 번째 써 보기 낮음: 이미 찾은 토스 건이 '대기'였다."""
    from kafa.lookup.pg_auto import FOUND, load_results
    try:
        mine = {t.key for t in f.get("targets") or []}
        saved = [r for k, r in (load_results(_paths(ctx).base) or {}).items()
                 if isinstance(r, dict) and r.get("status") == FOUND and k not in mine]
    except Exception:  # noqa: BLE001
        saved = []
    # 수임처를 모르면 전표 검토를 보지 않았다(_file_found_in_sheet) — 다른 수임처의 찾은 것 · 직접 적은 가게와 잇지 않고,
    # '전표 검토에 같은 건이 없습니다'라고도 하지 않는다(열한 번째 반박 검토: 다른 수임처 가게가 이 파일 건에 붙었다)
    who = str(f.get("client") or f.get("guess") or "").strip() or next((str(c) for _k, c in links.values() if c), "")
    if not who:
        return
    mine_answers = [a for a in _load_answers(ctx) if a.get("self") and (a.get("merchant") or a.get("product"))]
    for d in rows:
        if d["key"] in links or d.get("from_sheet"):
            continue
        d["no_sheet"] = True
        if d.get("status") == FOUND:
            continue
        hit = [r for r in saved if r.get("date") == d.get("date") and r.get("amount") == d.get("amount")
               and (not r.get("site") or r.get("site") == d.get("site")) and (not r.get("client") or r.get("client") == who)]
        if len(hit) == 1:
            r = hit[0]
            d.update({"status": FOUND, "merchant": r.get("merchant", ""), "product": r.get("product", ""),
                      "bizno": r.get("bizno", ""), "note": "전표 검토 건으로 전에 찾은 것", "from_sheet": True})
            continue
        own = [a for a in mine_answers if str(a.get("date") or "") == str(d.get("date") or "")
               and int(a.get("amount") or 0) == int(d.get("amount") or 0) and a.get("client") == who]
        if len(own) == 1:                                   # 전표 검토에서 직접 찾아 적은 가게
            a = own[0]
            d.update({"status": FOUND, "merchant": a.get("merchant", ""), "product": a.get("product", ""),
                      "note": "전표 검토에 직접 찾아 적은 것", "answered": True, "from_sheet": True})


def pg_file_state(ctx) -> dict:
    from kafa.lookup.pg_auto import load_results, target_dicts
    from kafa.lookup.pg_file import result_path
    job, f = ctx.pg_job, _pg_file(ctx)
    base = {"running": bool(job and job.running), "message": _pg_message(ctx, "file"),
            "labels": pg_labels(ctx), "ready": _browser_ready(), "automation": _automation()}
    base["files"] = _pg_file_list(ctx)
    if not f:
        return {"file": None, "targets": [], **base}
    rows = target_dicts(f["targets"], load_results(_paths(ctx).base), job, _card_counts())
    links: dict = {}
    sheet_found = _file_found_in_sheet(ctx, f, rows, links)   # 전표 검토에서 이미 찾은 건은 '찾음'으로(다섯 번째 써 보기 낮음)
    for d in rows:
        if d["key"] in sheet_found:
            d.update(sheet_found[d["key"]], from_sheet=True)
        if d["key"] in links:                               # 전표 검토의 같은 건 — 결과 줄에서 찾은 가게를 그 건에 적는다
            d["sheet_key"], d["sheet_client"] = links[d["key"]]
    _file_found_before(ctx, f, rows, links)
    out = result_path(_paths(ctx).base, f["name"])
    try:
        from kafa.screen.server import sheet_state
        _, linked = _results_linked(ctx, sheet_state(ctx)["rows"])
    except Exception:  # noqa: BLE001
        linked = {}
    mine = {t.key for t in f["targets"]}
    base["linked"] = sum(1 for rec in linked.values() if rec.get("from") in mine)
    return {"file": f["name"], "kind": f["kind"], "rows": f["rows"], "client": f["client"], "guess": f.get("guess", ""), "guess_note": f.get("guess_note", ""), "targets": rows,
            "no_approval": [{"site": k, "count": v} for k, v in (f.get("no_approval") or {}).items()],
            "app_order": [{"site": k, "count": v} for k, v in (f.get("app_order") or {}).items()],
            "app_order_in_sheet": _app_orders_in_sheet(ctx, f),
            "result": out.name if out.exists() else "", **base}


def _app_orders_in_sheet(ctx, f: dict) -> int:
    """파일의 간편결제 건 가운데 지금 전표 검토에 같은 날 · 같은 금액 간편결제 건이 있는 수(그 수임처를 알면 그 수임처 것만).
    [수임처에 확인 요청]은 전표 검토 건만 보여서 — 처리하기 전이면 거기서 볼 수 없다(반박 검토 뒤 낮음)."""
    want = list(f.get("app_order_rows") or [])
    if not want:
        return 0
    try:
        from kafa.lookup.stage2 import APP_ORDER, route_for
        from kafa.lookup.statements import normalize_amount, normalize_date
        from kafa.screen.server import sheet_state
        who = str(f.get("client") or f.get("guess") or "").strip()
        have: dict[tuple, int] = {}
        for r in sheet_state(ctx)["rows"]:
            if (who and r.get("client") != who) or r.get("exclude"):
                continue
            if route_for(r.get("vendor", ""), config_dir=ctx.config_dir)[0] != APP_ORDER:
                continue
            k = (normalize_date(r.get("date")), int(normalize_amount(r.get("total", ""))))
            have[k] = have.get(k, 0) + 1
    except Exception:  # noqa: BLE001 — 전표 검토가 없으면 0
        return 0
    n = 0
    for d, amt in want:
        if have.get((d, amt), 0) > 0:
            have[(d, amt)] -= 1
            n += 1
    return n


def _pg_file_list(ctx) -> list[dict]:
    """'파일로 한꺼번에'에 넣었던 파일들(받은파일 폴더) — 최근 것부터. 다시 열 수 있게(두 번째 써 보기: 앞 파일을 다시 볼 길이 없었다)."""
    from kafa.lookup.pg_file import result_path
    folder = _pg_dir(ctx) / "받은파일"
    if not folder.is_dir():
        return []
    out = []
    for p in folder.iterdir():
        if p.is_file() and p.suffix.lower() in PG_FILE_EXT:
            out.append({"name": p.name, "mtime": datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d %H:%M"),
                        "result": result_path(_paths(ctx).base, p.name).exists()})
    return sorted(out, key=lambda x: x["mtime"], reverse=True)[:20]


def pg_file_reopen(ctx, name: str) -> dict:
    """앞에 넣은 파일을 다시 연다 — 같은 파일을 넣은 것과 같다(이름 · 결과 엑셀 그대로)."""
    name = Path(str(name or "").replace("\\", "/")).name
    p = _pg_dir(ctx) / "받은파일" / name
    if not name or not p.is_file():
        raise ActionError("그 파일을 찾지 못했습니다. 화면을 새로 고쳐 주세요.")
    if ctx.pg_job and ctx.pg_job.running:
        raise ActionError("지금 조회하는 중입니다 — 끝난 뒤에 다시 열어 주세요.")
    try:
        client = str((json.loads((_paths(ctx).internal / "pg_file_clients.json").read_text(encoding="utf-8")) or {}).get(name) or "")
    except (OSError, ValueError):
        client = ""
    return pg_file_load(ctx, name, base64.b64encode(p.read_bytes()).decode(), client)


def pg_file_start(ctx, client: str = "", number: str = "") -> dict:
    from kafa.lookup.pg_auto import (
        DRIVERS,
        FOUND,
        BrowserSession,
        LookupJob,
        load_results,
    )
    from kafa.lookup.pg_file import write_results
    _need_automation()
    f = _pg_file(ctx)
    if not f:
        raise ActionError("먼저 파일을 넣어 주세요.")
    if ctx.pg_job and ctx.pg_job.running:
        raise ActionError("이미 조회하고 있습니다.")
    client = str(client or "").strip()
    cards = _one_card(number) if str(number or "").strip() else None
    if cards is None and not client:
        raise ActionError("카드가 등록된 수임처를 고르거나 카드번호를 입력해 주세요.")
    base = _paths(ctx).base
    done = load_results(base)
    if client and client != f.get("client"):           # 수임처가 정해졌다 — 그 수임처의 전표 검토에서 승인번호를 이어 다시 읽는다
        from kafa.lookup.pg_file import PgFileError, read_rows
        try:
            rows, kind = read_rows(_pg_dir(ctx) / "받은파일" / f["name"], config_dir=ctx.config_dir)
            f = ctx.pg_file = _pg_file_entry(ctx, f["name"], kind, rows, client)
        except (PgFileError, OSError, ValueError):
            pass
    for t in f["targets"]:
        t.client = client
    f["client"] = client
    _pg_file_meta(ctx, {"name": f["name"], "client": client})
    todo = [t for t in f["targets"] if (done.get(t.key) or {}).get("status") != FOUND
            or (done.get(t.key) or {}).get("date") != t.date]
    if not todo:
        raise ActionError("조회할 건이 없습니다(모두 찾았습니다).")

    def finished(job):
        write_results(base, f["name"], f["targets"], load_results(base), job.snapshot(), _masked_cards())

    def on_found(t, rec):
        """전표 검토에 같은 건(날짜 · 금액 · 대행사 · 수임처)이 딱 하나면 그 건 메모에도 적는다."""
        from kafa.lookup.pg_auto import memo_line
        from kafa.lookup.pg_file import link_file_results
        from kafa.screen.server import sheet_state
        try:
            hit = link_file_results(sheet_state(ctx)["rows"], {t.key: rec}, config_dir=ctx.config_dir)
        except Exception:  # noqa: BLE001 — 전표 검토가 없거나 못 읽으면 결과 엑셀에만
            return
        for key in hit:
            file, _, row = key.rpartition("#")
            _memo_to_row(ctx, file, int(row), memo_line(rec))

    job = LookupJob(base=base, targets=todo, drivers=ctx.pg_drivers or dict(DRIVERS),
                    session_factory=ctx.pg_session or BrowserSession, config_dir=ctx.config_dir,
                    cards=cards, on_done=finished, on_found=on_found)
    ctx.pg_job, ctx.pg_kind = job, "file"
    job.start()
    return {"ok": True, "count": len(todo)}


def pg_file_export(ctx) -> dict:
    from kafa.lookup.pg_auto import load_results
    from kafa.lookup.pg_file import PgFileError, write_results
    f = _pg_file(ctx)
    if not f:
        raise ActionError("먼저 파일을 넣어 주세요.")
    try:
        live = dict(ctx.pg_job.snapshot() if ctx.pg_job else {})
        from kafa.lookup.pg_auto import target_dicts as _td
        for k, v in _file_found_in_sheet(ctx, f, _td(f["targets"], load_results(_paths(ctx).base), ctx.pg_job, {})).items():
            live.setdefault(k, v)                             # 전표 검토에서 찾은 것도 결과 엑셀에(다섯 번째 써 보기 낮음)
        out = write_results(_paths(ctx).base, f["name"], f["targets"], load_results(_paths(ctx).base), live, _masked_cards())
    except PgFileError as e:
        raise ActionError(str(e)) from e
    return {"ok": True, "result": out.name}


def _masked_cards() -> dict[str, list[str]]:
    """{수임처: [가린 카드번호]} — 결과 엑셀의 '카드' 칸(가린 번호만 · 여덟 번째 써 보기 낮음). 못 읽으면 빈 것."""
    try:
        from kafa.lookup.cards import load_cards, mask_any
        return {c: [m for m in (mask_any(x.get("number")) for x in items) if m] for c, items in load_cards().items()}
    except Exception:  # noqa: BLE001
        return {}


def pg_labels(ctx) -> dict:
    """대행사 화면 이름 — 열쇠(케이지이니시스) 대신 사람들이 아는 이름(KG이니시스). config/lookup/pg_sites.yaml 의 '표시'."""
    from kafa.config_loader import load_pg_sites
    from kafa.lookup.stage2 import PG_PAGE
    spec = load_pg_sites(ctx.config_dir) or {}
    sites = (spec.get("routes") or {}).get(PG_PAGE, {}).get("sites") or {}
    return {name: str(site["표시"]) for name, site in sites.items() if isinstance(site, dict) and site.get("표시")}


def pg_sites(ctx) -> dict:
    """한 건 조회 화면의 고를 것 — 조회기가 있는 대행사와, 카드가 등록된 수임처."""
    from kafa.config_loader import load_pg_sites
    from kafa.lookup.cards import load_cards, masked_list
    from kafa.lookup.stage2 import PG_PAGE
    spec = load_pg_sites(ctx.config_dir) or {}
    from kafa.lookup.pg_auto import needs_approval
    sites = [{"name": name, "auto": bool(site.get("자동")), "approval": needs_approval(site)}
             for name, site in ((spec.get("routes") or {}).get(PG_PAGE, {}).get("sites") or {}).items()
             if site.get("driver")]
    return {"sites": sites, "labels": pg_labels(ctx),
            "clients": [{"name": c, "cards": masked_list(c)} for c in sorted(load_cards())]}


def pg_one_start(ctx, site: str, date: str, amount, client: str = "", card_index=None,
                 number: str = "", approval: str = "") -> dict:
    """한 건 조회 — 대행사 · 결제일 · 금액 · 카드. 결과는 화면에만(전표 검토 · 기록에 남기지 않는다)."""
    from kafa.lookup.cards import candidates
    from kafa.lookup.pg_auto import (
        DRIVERS,
        BrowserSession,
        LookupJob,
        Target,
        _norm_date,
    )
    from kafa.lookup.stage2 import PG_PAGE, route_for
    _need_automation()
    if ctx.pg_job and ctx.pg_job.running:
        raise ActionError("이미 조회하고 있습니다.")
    route, info = route_for(str(site or ""), config_dir=ctx.config_dir)
    if route != PG_PAGE or not info.get("driver"):
        raise ActionError("조회할 수 있는 대행사를 고르세요.")
    day = _norm_date(date)
    digits = re.sub(r"[^0-9]", "", str(amount or ""))          # '55,000원' · '55000' 모두(사용성 점검 6차)
    amt = int(digits) if digits else 0
    if len(day) != 10:
        raise ActionError("결제일을 골라 주세요.")
    if amt <= 0:
        raise ActionError("금액을 숫자로 넣어 주세요(예: 55,000).")
    if day > datetime.now().strftime("%Y-%m-%d"):
        raise ActionError("결제일이 오늘 뒤입니다 — 날짜를 확인해 주세요.")
    approval = re.sub(r"[^0-9A-Za-z]", "", str(approval or ""))
    if DRIVERS[str(info["driver"])].needs_approval and not approval:
        raise ActionError(f"{info['창구']} 는 승인번호가 꼭 필요합니다 — 카드사 앱 · 이용내역에서 승인번호를 찾아 넣어 주세요.")
    client = str(client or "").strip()
    if str(number or "").strip():
        cards = _one_card(number)
    elif client and card_index not in (None, ""):
        mine = candidates(client)
        try:
            cards = [mine[int(card_index)]]
        except (ValueError, IndexError) as e:
            raise ActionError("그 카드를 찾지 못했습니다.") from e
    elif client:
        cards = None
    else:
        raise ActionError("수임처의 카드를 고르거나 카드번호를 입력해 주세요.")
    ctx.pg_one_n = getattr(ctx, "pg_one_n", 0) + 1
    t = Target(key=f"한건#{ctx.pg_one_n}", file="", row=0, client=client, date=day, amount=amt,
               vendor=str(site), site=info["창구"], driver=str(info["driver"]), auto=bool(info.get("자동")),
               approval=approval)
    job = LookupJob(base=_paths(ctx).base, targets=[t], drivers=ctx.pg_drivers or dict(DRIVERS),
                    session_factory=ctx.pg_session or BrowserSession, config_dir=ctx.config_dir,
                    cards=cards, save=False)
    ctx.pg_job, ctx.pg_one_key, ctx.pg_kind = job, t.key, "one"
    job.start()
    return {"ok": True, "key": t.key, "auto": t.auto}


def _known_approvals(ctx) -> list[dict]:
    """전표 검토에 적어 둔 승인번호 — 한 건 조회가 결제일 · 금액이 같은 건의 번호를 미리 채운다(열 번째 써 보기 낮음). 화면에만(이 PC).
    승인번호가 꼭 필요한 대행사 건마다 {결제일 · 금액 · 수임처 · 대행사 · 번호} — 번호를 안 적은 건도 no='' 로 넣는다:
    같은 결제일 · 금액 건이 여럿이면 화면이 하나로 짐작하지 않게(반박 검토: 다른 수임처 건의 번호를 채웠다)."""
    from kafa.lookup.pg_auto import _amount, _norm_date, needs_approval
    from kafa.lookup.stage2 import PG_PAGE, route_for
    try:
        from kafa.screen.server import sheet_state
        rows = sheet_state(ctx)["rows"]
    except Exception:  # noqa: BLE001 — 전표 검토가 없거나 깨지면 채우지 않는다
        return []
    nos = _sheet_approvals(ctx, rows)
    out = []
    for r in rows:
        route, site = route_for(r.get("vendor", ""), config_dir=ctx.config_dir)
        if route != PG_PAGE or not site.get("driver") or not needs_approval(site):
            continue
        out.append({"date": _norm_date(r.get("date")), "amount": abs(_amount(r.get("total"))), "client": str(r.get("client") or ""),
                    "site": str(site.get("창구") or ""), "no": str(nos.get(r.get("key")) or "")})
    return out


def pg_one_state(ctx) -> dict:
    job, key = ctx.pg_job, getattr(ctx, "pg_one_key", "")
    ready, auto = _browser_ready(), _automation()
    known = _known_approvals(ctx)
    if not key or not job or key not in job.state:
        return {"key": "", "running": bool(job and job.running), "ready": ready, "automation": auto, "approvals": known}
    return {"key": key, "running": job.running, "message": _pg_message(ctx, "one"), "ready": ready, "automation": auto,
            "approvals": known, **job.snapshot()[key]}


def _pg_message(ctx, kind: str) -> str:
    """조회 작업의 알림 — 그 칸(이번 전표 검토 · 파일 · 한 건)에서 시작한 작업일 때만. 다른 칸 작업이 돌고 있으면 그렇다고."""
    job = ctx.pg_job
    if not job:
        return ""
    if getattr(ctx, "pg_kind", "") == kind:
        return job.message
    return "다른 조회가 진행 중입니다 — 끝난 뒤 시작할 수 있습니다." if job.running else ""


# ── 전표 검토 버리기 · 수임처 지우기 · 대행사 조회 파일 지우기 ──

def _restore_client_rows(ctx, copy: Path, dirname: str) -> int:
    """'…삭제전' 사본에서 그 수임처 건만 지금 전표 검토에 다시 붙인다(칸 이름으로 맞춤, 이미 있는 건은 건너뜀). 붙인 건수."""
    import openpyxl

    from kafa.desk import SHEET, _txt, find_sheet
    sheet = find_sheet(_paths(ctx))
    if sheet is None or sheet.suffix.lower() != ".xlsx":
        raise ActionError("지금 전표 검토가 옛 형식(.xls)이라 되살리지 못했습니다 — 엑셀에서 .xlsx 로 저장한 뒤 다시 해 주세요.")
    src_wb = openpyxl.load_workbook(copy)
    sws = src_wb[SHEET] if SHEET in src_wb.sheetnames else src_wb.worksheets[0]
    try:
        wb = openpyxl.load_workbook(sheet)
    except OSError as e:
        raise ActionError("전표 검토 파일이 엑셀에서 열려 있습니다. 엑셀을 닫고 다시 해 주세요.") from e
    ws = wb[SHEET] if SHEET in wb.sheetnames else wb.worksheets[0]
    shead = {_txt(c.value): c.column for c in sws[1] if _txt(c.value)}
    head = {_txt(c.value): c.column for c in ws[1] if _txt(c.value)}
    key = lambda w, h, r: tuple(_txt(w.cell(r, h[k]).value) for k in ("파일", "행") if k in h)
    have = {key(ws, head, r) for r in range(2, ws.max_row + 1)}
    n = 0
    for r in range(2, sws.max_row + 1):
        cl = _txt(sws.cell(r, shead["수임처"]).value) if "수임처" in shead else ""
        f = _txt(sws.cell(r, shead["파일"]).value) if "파일" in shead else ""
        if not (cl == dirname or f.startswith(dirname + "/")) or key(sws, shead, r) in have:
            continue
        row = ws.max_row + 1
        for name, col in head.items():
            if name in shead:
                ws.cell(row, col).value = sws.cell(r, shead[name]).value
        n += 1
    if n:
        try:
            wb.save(sheet)
        except OSError as e:
            raise ActionError("전표 검토 파일이 엑셀에서 열려 있습니다. 엑셀을 닫고 다시 해 주세요.") from e
    return n


def _forget_processed(paths, rels) -> None:
    """처리 기록에서 그 파일들(받은자료 기준 '수임처/파일')을 뺀다 — 그 파일의 전표 검토 건이 없어졌으니 다시 '처리 전'으로 센다."""
    from kafa.jsonstore import load_json
    store = paths.internal / PROCESSED_FILE
    data = load_json(store, {}) or {}
    keep = {k: v for k, v in data.items() if k not in rels}
    if len(keep) != len(data):
        try:
            store.write_text(json.dumps(keep, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass


def discard_sheet(ctx, client: str = "") -> dict:
    """지금 전표 검토를 삭제한다(휴지통으로). 넣은 파일은 그대로라 '처리하기'로 다시 만든다.
    client 가 있으면 그 수임처 건만 뺀다 — 수임처 화면에서 누른 삭제가 모든 수임처를 지웠다(두 번째 써 보기). 빼기 전 전표 검토 전체를
    휴지통에 복사해 둔다(되살릴 수 있게)."""
    from kafa.desk import OLD_SHEET_FILE, OLD_SHEETS, find_sheet
    paths = _paths(ctx)
    sheet = find_sheet(paths)
    if sheet is None:
        raise ActionError("삭제할 전표 검토가 없습니다.")
    client = str(client or "").strip()
    if client and sheet.suffix.lower() == ".xls":       # 옛 형식은 줄을 뺄 수 없다 — 지운 척하지 않는다(검토 후속)
        raise ActionError("전표 검토가 옛 형식(.xls)이라 수임처 하나만 지울 수 없습니다 — 엑셀에서 .xlsx 로 저장한 뒤 다시 해 주세요.")
    if client:
        import shutil
        import tempfile
        dirname = _client_dir_name(client)
        with tempfile.TemporaryDirectory(dir=str(paths.internal)) as tmp:
            copy = Path(tmp) / f"{sheet.stem}_{dirname}삭제전{sheet.suffix}"
            shutil.copy2(sheet, copy)
            try:                                        # 건이 나온 파일의 모양 — 되살릴 때 그 사이 바뀐 파일을 '처리함'으로 적지 않게(다섯 번째 써 보기 검토)
                _put_sigs(copy, _rows_sigs(paths, copy, dirname + "/"))
            except Exception:  # noqa: BLE001 — 지문이 없으면 되살릴 때 지운 시각으로 가린다
                pass
            rows = _drop_sheet_rows(ctx, lambda cl, f: cl in (client, dirname) or f.startswith(dirname + "/"))
            dest = _to_trash(ctx, copy, "전표검토")
        from kafa.jsonstore import load_json
        done = load_json(paths.internal / PROCESSED_FILE, {}) or {}
        _forget_processed(paths, {k for k in done if k.startswith(dirname + "/")})
        return {"ok": True, "trash": dest.name, "client": client, "sheet_rows": rows}
    sigs = None
    if sheet.suffix.lower() == ".xlsx":
        try:
            sigs = _rows_sigs(paths, sheet)
        except Exception:  # noqa: BLE001
            sigs = None
    dest = _to_trash(ctx, sheet, "전표검토")
    if sigs is not None:                                # 되살릴 때 그 사이 바뀐 파일을 '처리함'으로 적지 않게(다섯 번째 써 보기 검토)
        try:
            _put_sigs(dest, sigs)
        except Exception:  # noqa: BLE001
            pass
    # 엑셀에서 다른 형식으로 저장한 것 · 옛 이름(3_답지)도 — 남아 있으면 그것이 '지금 전표 검토'로 되살아난다
    legacy = paths.base / OLD_SHEETS / OLD_SHEET_FILE
    for p in (paths.sheet, paths.sheet.with_suffix(".xls"), legacy, legacy.with_suffix(".xls")):
        if p.exists():
            _to_trash(ctx, p, "전표검토")
    # 받은 파일은 다시 '처리 전'으로(처리 기록을 비움 — 홈 보드가 '자료 없음'으로 보이고 같은 파일을 다시 넣게 만들었다),
    # 그 전표 검토에서 나온 AI 질문지도 비운다(처리하기가 다시 만든다 — 써 보기 점검)
    from kafa.desk import QUESTION_FILE
    for p in (paths.internal / PROCESSED_FILE, paths.claude / QUESTION_FILE):
        try:
            p.unlink(missing_ok=True)
        except OSError:
            pass
    return {"ok": True, "trash": dest.name}


def _client_store():
    """수임처 속성 저장소(~/.kafa/clients.yaml) — (파일, 기본값, {이름: 속성}). 이름은 글자로 맞춘다."""
    from kafa.clients_cli import _existing, _out_path
    out = _out_path(None)
    defaults, profiles = _existing(out)
    return out, defaults, {str(k): dict(v or {}) for k, v in (profiles or {}).items()}


GROUP_SHEET = "전표검토.xlsx"           # 수임처 삭제 묶음 안 — 지울 때 지금 전표 검토에 있던 그 수임처 건(고친 칸 그대로)


def _copy_sheet_rows(ctx, match, dest) -> int:
    """지금 전표 검토에서 match(수임처, 파일)이 참인 줄만 dest(.xlsx)에 한 벌 — 머리줄 그대로. 줄 수(없으면 파일을 만들지 않는다).
    dest 는 경로나 경로를 돌려주는 함수 — 함수면 옮길 줄이 있을 때만 부른다(엑셀에서 열려 있어 멈출 때 빈 묶음 폴더가 남지 않게, 검토 후속)."""
    import openpyxl

    from kafa.desk import SHEET, _txt, find_sheet
    sheet = find_sheet(_paths(ctx))
    if sheet is None or sheet.suffix.lower() != ".xlsx":
        return 0
    try:
        wb = openpyxl.load_workbook(sheet)
    except OSError as e:
        raise ActionError("전표 검토 파일이 엑셀에서 열려 있습니다. 엑셀을 닫고 다시 해 주세요.") from e
    ws = wb[SHEET] if SHEET in wb.sheetnames else wb.worksheets[0]
    head = [c.value for c in ws[1]]
    col = {_txt(h): i for i, h in enumerate(head) if _txt(h)}
    get = lambda row, k: _txt(row[col[k]]) if k in col and col[k] < len(row) else ""   # noqa: E731
    rows = [list(r) for r in ws.iter_rows(min_row=2, values_only=True) if (get(r, "파일") or get(r, "수임처")) and match(get(r, "수임처"), get(r, "파일"))]
    if not rows:
        return 0
    out = openpyxl.Workbook()
    ws2 = out.active
    ws2.title = SHEET
    ws2.append(head)
    for r in rows:
        ws2.append(r)
    dest = Path(dest()) if callable(dest) else Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    out.save(dest)
    return len(rows)


def _append_sheet_rows(ctx, copy: Path, keep) -> int:
    """한 벌 둔 전표 검토 줄을 지금 전표 검토에 다시 붙인다 — keep(파일)이 참인 줄만, 이미 있는 건(파일 · 행)은 건너뜀. 붙인 줄 수."""
    import openpyxl

    from kafa.desk import SHEET, _txt, find_sheet
    sheet = find_sheet(_paths(ctx))
    if sheet is None or sheet.suffix.lower() != ".xlsx" or not copy.exists():
        return 0
    src = openpyxl.load_workbook(copy)
    sws = src[SHEET] if SHEET in src.sheetnames else src.worksheets[0]
    try:
        wb = openpyxl.load_workbook(sheet)
    except OSError as e:
        raise ActionError("전표 검토 파일이 엑셀에서 열려 있습니다. 엑셀을 닫고 다시 해 주세요.") from e
    ws = wb[SHEET] if SHEET in wb.sheetnames else wb.worksheets[0]
    shead = {_txt(c.value): c.column for c in sws[1] if _txt(c.value)}
    head = {_txt(c.value): c.column for c in ws[1] if _txt(c.value)}
    key = lambda w, h, r: tuple(_txt(w.cell(r, h[k]).value) for k in ("파일", "행") if k in h)   # noqa: E731
    have = {key(ws, head, r) for r in range(2, ws.max_row + 1)}
    n = 0
    for r in range(2, sws.max_row + 1):
        f = _txt(sws.cell(r, shead["파일"]).value) if "파일" in shead else ""
        if not f or not keep(f) or key(sws, shead, r) in have:
            continue
        row = ws.max_row + 1
        for name, c in head.items():
            if name in shead:
                ws.cell(row, c).value = sws.cell(r, shead[name]).value
        n += 1
    if n:
        try:
            wb.save(sheet)
        except OSError as e:
            raise ActionError("전표 검토 파일이 엑셀에서 열려 있습니다. 엑셀을 닫고 다시 해 주세요.") from e
    return n


def _keep_refused_rows(copy: Path, refused, sigs: dict) -> int:
    """한 벌 둔 전표 검토 사본에서 refused(파일)이 참인 줄만 남기고 지운다 — 휴지통에 남길 몫만(붙인 건이 다시 붙지 않게).
    남긴 줄이 있으면 그 파일들의 건이 나온 때 모양(sigs)을 숨긴 시트로 함께. 남긴 줄 수."""
    import openpyxl

    from kafa.desk import SHEET, _txt
    wb = openpyxl.load_workbook(copy)
    ws = wb[SHEET] if SHEET in wb.sheetnames else wb.worksheets[0]
    col = next((c.column for c in ws[1] if _txt(c.value) == "파일"), None)
    left = 0
    for r in range(ws.max_row, 1, -1):
        f = _txt(ws.cell(r, col).value) if col else ""
        if f and refused(f):
            left += 1
        else:
            ws.delete_rows(r)
    wb.save(copy)
    if left:
        _put_sigs(copy, sigs)
    return left


def _sheet_rels(path: Path) -> set[str]:
    """전표 검토 엑셀(사본) 줄들의 '파일' 칸(받은자료 기준 '수임처/파일')."""
    import openpyxl

    from kafa.desk import SHEET, _txt
    try:
        wb = openpyxl.load_workbook(path, read_only=True)
    except Exception:  # noqa: BLE001
        return set()
    ws = wb[SHEET] if SHEET in wb.sheetnames else wb.worksheets[0]
    rows = ws.iter_rows(values_only=True)
    head = next(rows, None) or []
    col = next((i for i, h in enumerate(head) if _txt(h) == "파일"), None)
    out = {_txt(r[col]) for r in rows if col is not None and col < len(r) and _txt(r[col])}
    wb.close()
    return out


def _sigs_now(paths, rels) -> dict:
    """받은자료 파일의 지금 고친 때 · 크기 — 처리 기록(processed.json)과 같은 모양."""
    out = {}
    for rel in rels:
        try:
            st = (paths.inbox / rel).stat()
        except OSError:
            continue
        out[rel] = [st.st_mtime_ns, st.st_size]
    return out


SIG_SHEET = "_파일지문"                 # 휴지통 전표 검토 사본 안(숨긴 시트) — 그 건이 나온 받은자료 파일의 그때 모양(고친 때 · 크기)


def _rows_sigs(paths, copy: Path, prefix: str = "") -> dict:
    """사본 건이 가리키는 파일의 '건이 나온 때' 모양 — 처리 기록(processed.json)이 이긴다(처리한 뒤 파일이 바뀌었으면 건은 옛 파일
    것이므로 옛 모양을 남겨야 되살릴 때 '바뀜'을 알아챈다). 처리 기록이 없는 파일만 지금 모양으로."""
    from kafa.jsonstore import load_json
    rels = {r for r in _sheet_rels(copy) if r.startswith(prefix)}
    done = load_json(paths.internal / PROCESSED_FILE, {}) or {}
    return {**_sigs_now(paths, rels), **{k: v for k, v in done.items() if k in rels}}


def _put_sigs(copy: Path, sigs: dict) -> None:
    """휴지통 전표 검토 사본에 파일 지문을 숨긴 시트로 — 사본과 함께 옮겨지고 함께 지워진다(옆 파일이 휴지통 목록에 따로 보이지 않게)."""
    import openpyxl
    wb = openpyxl.load_workbook(copy)
    if SIG_SHEET in wb.sheetnames:
        del wb[SIG_SHEET]
    ws = wb.create_sheet(SIG_SHEET)
    ws.sheet_state = "hidden"
    ws.append(["파일", "고친때", "크기"])
    for rel, sig in sorted(sigs.items()):
        if isinstance(sig, (list, tuple)) and len(sig) == 2:
            ws.append([rel, str(sig[0]), int(sig[1])])
    wb.save(copy)


def _read_sigs(copy: Path, strip: bool = False) -> dict | None:
    """_put_sigs 로 둔 지문 — 없으면(예전 사본) None. strip 이면 읽은 뒤 시트를 뺀다(전표 검토로 통째로 되살릴 때)."""
    import openpyxl
    try:
        wb = openpyxl.load_workbook(copy)
    except Exception:  # noqa: BLE001
        return None
    if SIG_SHEET not in wb.sheetnames:
        return None
    out = {}
    for row in wb[SIG_SHEET].iter_rows(min_row=2, values_only=True):
        try:
            out[str(row[0])] = [int(row[1]), int(row[2])]
        except (TypeError, ValueError, IndexError):
            continue
    if strip:
        del wb[SIG_SHEET]
        wb.save(copy)
    return out


def _mark_restored(paths, rels, saved: dict | None, stamp: str = "") -> list[str]:
    """휴지통에서 붙인 건의 파일을 처리 기록에 — 지금 파일이 건이 나온 때와 같으면 '처리함', 다르면 옛 모양을 적어 '처리한 뒤 바뀐 파일'로
    둔다(업로드본 만들기가 막히고 처리하기가 다시 읽는다 — 다섯 번째 써 보기 검토: 바뀐 파일의 새 건이 검토 없이 올라갔다).
    지문이 없는 예전 사본은 지운 때(stamp, 'YYYYmmdd-HHMMSS') 뒤에 고친 파일을 바뀐 것으로 본다. 바뀐 것으로 둔 파일 목록."""
    from kafa.jsonstore import load_json
    store = paths.internal / PROCESSED_FILE
    data = load_json(store, {}) or {}
    cut = None
    if saved is None and stamp:
        try:
            cut = datetime.strptime(stamp[:15], "%Y%m%d-%H%M%S").timestamp()
        except ValueError:
            cut = None
    left = []
    for rel in sorted(rels):
        try:
            st = (paths.inbox / rel).stat()
        except OSError:
            continue
        now = [st.st_mtime_ns, st.st_size]
        if saved is not None:
            old = saved.get(rel)
            ok = old is not None and list(old) == now
        else:
            ok = cut is None or st.st_mtime <= cut + 1
            old = [0, 0]                                   # 옛 모양을 모른다 — 지금과 다른 값이면 '바뀜'으로 잡힌다
        if ok:
            data[rel] = now
        else:
            data[rel] = list(old or [0, 0])
            left.append(rel)
    try:
        store.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass
    return left


def remove_client(ctx, name: str, reviewed=None, why: str = "") -> dict:
    """수임처를 삭제한다 — 그 수임처의 것은 모두 휴지통의 한 묶음으로(_내부/휴지통/수임처묶음/<시각>_<폴더>/ — 받은자료 폴더 ·
    업로드본 · 처리 중간 파일 · 자료요청서 · 받은 답, 기록.yaml 에 조사표 속성 · 기본 정보 · 계정과목 · 받은 답 기록 ·
    대행사 조회 기록 · 위하고 올림 표시), 지금 전표 검토의 그 수임처 건은 묶음에 한 벌(전표검토.xlsx) 두고 뺀다.
    카드번호 · 주민등록번호 · 적어 둔 승인번호 · 위하고 기초정보는 휴지통에도 남기지 않는다. 처리 이력(kafa.db)과 처리한 원본 보관함(_내부/_archive)은 남긴다
    (추천의 재료 — docs/decisions.md). 같은 이름을 위하고 · 조사표에서 다시 가져와도 되살리지 않게 삭제 기록을 남긴다."""
    from kafa.clients_cli import _save
    from kafa.config_loader import load_clients
    from kafa.lookup.cards import load_cards, save_cards
    name = str(name or "").strip()
    paths = _paths(ctx)
    folder = paths.inbox / _client_dir_name(name)
    dirname = folder.name
    traced = name in _traces(ctx)
    from kafa.payroll import store as payroll_store
    try:                                                       # 급여 파일 — 읽지 못하면 아무것도 지우기 전에 멈춘다
        pay = payroll_store.load(name) if payroll_store.path_for(name).exists() else None
    except Exception as e:  # noqa: BLE001
        raise ActionError(f"{name}의 급여 파일을 읽지 못해 지우지 않았습니다 — {payroll_store.path_for(name)} 을 확인해 주세요.") from e
    # 지금 전표 검토의 그 수임처 건 — 묶음에 한 벌 두고 뺀다(되살리면 함께 — 네 번째 써 보기 중간: 창은 '아주 지움'이라 했다).
    # 엑셀에서 열려 있으면 여기서 멈춘다(아무것도 지우기 전에)
    group = _ClientTrash(ctx, name, dirname)
    if why:                                                    # 지운 까닭('import_undo' — 조사표 · 위하고 가져오기 되돌리기) — 되살릴 때 알림을 나눈다(아홉 번째 써 보기 중간)
        group.record["why"] = why
    mine = lambda cl, f: cl == name or f.startswith(dirname + "/")   # noqa: E731
    kept = _copy_sheet_rows(ctx, mine, lambda: group._ensure() / GROUP_SHEET)
    if kept:
        from kafa.jsonstore import load_json as _lj0
        # 전표 검토 건이 가리키는 파일의 지금 모양도 — 처리 기록이 없을 때(전표 검토를 지웠다 되살린 곳) 되살리며 붙이지 못했다(다섯 번째 써 보기 높음).
        # 처리 기록이 이긴다: 처리한 뒤 파일이 바뀌었으면 건은 옛 파일 것이라, 옛 모양을 두어야 되살릴 때 바뀐 파일에 붙이지 않는다(검토에서 확인)
        sigs = {**_sigs_now(paths, {r for r in _sheet_rels(group._ensure() / GROUP_SHEET) if r.startswith(dirname + "/")}),
                **{k: v for k, v in (_lj0(paths.internal / PROCESSED_FILE, {}) or {}).items() if k.startswith(dirname + "/")}}
        group.record["sheet"] = {"rows": kept,
                                 "processed": sigs,
                                 "reviewed": {str(k): v for k, v in (reviewed or {}).items() if str(k).startswith(dirname + "/")} if isinstance(reviewed, dict) else {}}
        group.save()
    try:
        sheet_rows = _drop_sheet_rows(ctx, mine)
    except Exception:
        (group._ensure() / GROUP_SHEET).unlink(missing_ok=True)
        group.record.pop("sheet", None)
        group.save()
        group.drop()
        raise
    try:                                                      # 전표 검토 건이 없어졌으니 그 수임처 파일은 '처리 전'으로 — 되살리면 [처리하기]가 보이게(세 번째 써 보기 높음)
        from kafa.jsonstore import load_json as _lj
        _forget_processed(_paths(ctx), {k for k in (_lj(_paths(ctx).internal / PROCESSED_FILE, {}) or {}) if k.startswith(dirname + "/")})
    except Exception:  # noqa: BLE001
        pass
    from kafa.client_info import remove as remove_info
    out, defaults, profiles = _client_store()
    removed = []
    if sheet_rows:
        removed.append(f"전표 검토 {sheet_rows}건")
    lost: list[str] = []                                      # 아주 지운 것 — 되살릴 때 실제로 있던 것만 '다시 넣어 주세요'(다섯 번째 써 보기 낮음)
    try:
        from kafa.client_info import load_all as _info_all
        if str(((_info_all() or {}).get(name) or {}).get("ceo_rrn") or "").strip():
            lost.append("대표자 주민등록번호")
    except Exception:  # noqa: BLE001
        pass
    try:
        from kafa.lookup import approvals as _ap0
        if any(k.startswith(dirname + "/") for k in _ap0._read(paths.internal)):
            lost.append("적어 둔 승인번호")
    except Exception:  # noqa: BLE001
        pass
    group.record["lost"] = lost                               # 같은 목록 — 아래에서 더하는 것도 묶음 기록에 함께 적힌다(빈 목록이면 '잃은 것 없음')
    info = remove_info(name)                                  # 주민등록번호는 휴지통에도 남기지 않는다
    from kafa import client_accounts
    chart = client_accounts.remove(name)
    prof = profiles.pop(name, None)
    try:                                                       # 업무 비서가 기억한 이름('다온' → 다온인쇄) — 휴지통에서 함께 되살린다(두 번째 써 보기 낮음)
        from kafa.assistant import load_aliases
        aliases = {k: v for k, v in load_aliases().items() if v == name}
    except Exception:  # noqa: BLE001
        aliases = {}
    if prof is not None or info or chart or pay or aliases:
        group.record.update({"clients": {name: prof or {}}, "info": {name: info or {}}, "accounts": {name: chart or {}},
                             "payroll": {name: pay or {}}, "aliases": aliases})
        group.save()                                           # 지우기 전에 휴지통에 먼저 적는다
        if pay:
            payroll_store.remove(name)                         # 사원별 계정 · 급여 맞추기 — 휴지통에서 되살린다
        if prof is not None:
            _save(out, profiles, defaults)
        what = " · ".join(x for x in ("조사표 속성" if prof is not None else "", "기본 정보" if info else "",
                                      "계정과목" if chart else "", "급여" if pay else "", "기억한 이름" if aliases else "") if x)
        if what and (prof is not None or info or chart or pay):    # 기억한 이름만 있으면 '지운 것'으로 세지 않는다(없는 수임처 오류를 가리지 않게 — 검토 후속)
            removed.append(what)
    cards = load_cards()
    if cards.pop(name, None) is not None:
        save_cards(cards)
        removed.append("카드번호")
        lost.insert(0, "카드번호")
    from kafa import client_basics
    if client_basics.remove(name):                             # 위하고 기초정보(거래처 · 통장) — 위하고에서 다시 가져올 수 있다
        removed.append("위하고 기초정보")
        lost.append("위하고 기초정보")
    if group.dir is not None:
        group.save()
    from kafa.screen import wehago_clients
    wl = wehago_clients.load_links()
    if wl.pop(name, None) is not None:                         # 위하고 바로가기 번호
        wehago_clients.write_links(wl)
    if folder.is_dir():
        n = len(_waiting(folder))
        group.move(folder, "폴더")
        removed.append(f"받은자료 폴더(넣은 파일 {n}개)" if n else "받은자료 폴더")
    removed += _remove_client_traces(ctx, name, dirname, group)
    if not removed and not traced:
        group.drop()
        raise ActionError("그 수임처를 찾지 못했습니다.")
    # 삭제 기록(kafa.db) — 처리 이력 · 전표 검토로 목록에 되살아나지 않게, 위하고 · 조사표 가져오기가 다시 더하지 않게
    _set_removed(ctx, name, True)
    if not removed:
        removed.append("수임처 목록에서")
    _scrub_undo(name)
    load_clients.cache_clear()
    _assistant_follow(ctx, name)
    try:                                                       # 남겨 두는 처리 이력 수 — 0건이면 알림이 '처리 이력은 그대로 둡니다'라 하지 않게(열한 번째 써 보기 중간)
        history = int((_client_history(paths, name) or {}).get("vouchers") or 0)
    except Exception:  # noqa: BLE001
        history = 0
    return {"ok": True, "removed": removed, "history": history}


def remove_preview(ctx, names) -> dict:
    """수임처 삭제 창에 적을 것 — 실제로 있는 것만(여섯 번째 써 보기 낮음: 없는 것까지 열다섯 가지를 한 문단으로 적었다).
    읽기만 한다. {'keep': 휴지통으로 가는 것, 'lost': 아주 지워지는 것, 'sheet': 전표 검토 건 키(화면이 확정 수를 센다)}.
    화면 밖으로 나가지 않는다(이름 · 개수만)."""
    from kafa import client_accounts, client_basics
    from kafa.lookup.cards import load_cards
    from kafa.payroll import store as payroll_store
    from kafa.progress import load_marks
    from kafa.wehago_compare import SNAP_DIR, _snap_path
    paths = _paths(ctx)
    names = [str(n or "").strip() for n in (names or []) if str(n or "").strip()]
    _, _, profiles = _client_store()
    try:
        from kafa.client_info import load_all as _info_all
        infos = _info_all() or {}
    except Exception:  # noqa: BLE001
        infos = {}
    try:
        from kafa.screen.server import sheet_state
        sheet_rows = sheet_state(ctx)["rows"]
    except Exception:  # noqa: BLE001
        sheet_rows = []
    try:
        from kafa.lookup import approvals as _ap
        appr_keys = list(_ap._read(paths.internal))
    except Exception:  # noqa: BLE001
        appr_keys = []
    cards_all = load_cards()
    marks = load_marks(paths.internal)
    try:
        from kafa.assistant import load_aliases
        aliases_all = load_aliases() or {}
    except Exception:  # noqa: BLE001
        aliases_all = {}
    files = uploads = history = 0
    folders = 0
    keys: list[str] = []
    keep: list[str] = []
    lost: list[str] = []
    cards = 0
    per: list[dict] = []                     # 곳마다 한 줄(일곱 번째 써 보기 낮음: 여러 곳 삭제 창이 한 문단으로 합쳐 어느 곳 것인지 몰랐다)
    cur: dict = {}

    def add(lst, word):
        if word not in lst:
            lst.append(word)
        if word in ("조사표 속성", "기본 정보") and word not in cur.setdefault("base", []):
            cur["base"].append(word)        # 넣은 것이 없는 곳에 무엇이 있는지 — '빈 곳' 대신 '(기본 정보 · 조사표 속성만)'(열 번째 써 보기 낮음)
        # 그 곳에만 있는 것(속성 · 기본 정보는 세지 않는다). 아주 지워지는 것(승인번호 · 주민등록번호 · 위하고 기초정보)은 'lost' 로 따로 —
        # 화면이 '휴지통으로:' 뒤에 적어 되살릴 수 있는 것처럼 읽혔다(열 번째 낮음 반박 검토)
        side = "lost" if lst is lost else "more"
        if word not in ("조사표 속성", "기본 정보", "처리 중간 파일") and word not in cur.setdefault(side, []):
            cur[side].append(word)
    for name in names:
        dirname = _client_dir_name(name)
        cur = {"name": name, "files": 0, "uploads": 0, "sheet": [], "cards": 0, "more": [], "lost": [], "base": [], "history": 0}
        per.append(cur)
        folder = paths.inbox / dirname
        # 휴지통 줄(_group_parts)과 같은 셈 — 창은 '넣은 파일 1개' · 휴지통은 '받은자료 1개'였고, 빈 폴더 · 기억한 이름은 창에 없었다(아홉 번째 써 보기 중간)
        if folder.is_dir():
            cur["files"] = sum(1 for p in folder.rglob("*") if p.is_file() and p.suffix.lower() in (".xlsx", ".xls", ".csv", ".pdf", ".png", ".jpg", ".jpeg"))
            cur["folder"] = True
            files += cur["files"]
            folders += 1
        cur["sheet"] = [r["key"] for r in sheet_rows if r.get("client") == name or str(r.get("key", "")).startswith(dirname + "/")]
        keys += cur["sheet"]
        up = paths.uploads / dirname
        if up.is_dir():
            cur["uploads"] = sum(1 for f in up.rglob("*") if f.is_file() and f.suffix.lower() == ".xls")   # 달 폴더 안까지(휴지통 셈과 같게)
            uploads += cur["uploads"]
        try:
            cur["history"] = int((_client_history(paths, name) or {}).get("vouchers") or 0)
        except Exception:  # noqa: BLE001
            cur["history"] = 0
        history += cur["history"]
        if (paths.internal / dirname).is_dir() and not dirname.startswith("_"):
            add(keep, "처리 중간 파일")
        if (paths.internal / SNAP_DIR / dirname).is_dir() or _snap_path(paths.internal, name).is_file():
            add(keep, "대조표 기록")
        if any(name in m for m in marks.values()):
            add(keep, "'위하고 올림' 표시")
        prof = profiles.get(name)
        if prof is not None:
            add(keep, "조사표 속성")
            if str((prof or {}).get("prompt") or "").strip():
                add(keep, "AI 지시")
        info = infos.get(name) or {}
        if any(str(v or "").strip() for k, v in info.items() if k != "ceo_rrn"):
            add(keep, "기본 정보")
        if str(info.get("ceo_rrn") or "").strip():
            add(lost, "대표자 주민등록번호(되살린 뒤 다시 넣어야 합니다)")
        if client_accounts.path_for(name).exists():
            add(keep, "계정과목")
        if payroll_store.path_for(name).exists():
            add(keep, "사원 · 급여 맞추기")
        pay_dir = paths.base / PAYROLL_FOLDER / dirname
        if pay_dir.is_dir() and not _only_empty_dirs(pay_dir):
            add(keep, "급여 전표")
        if (paths.internal / PERSONAL_CARD_RAW / dirname).is_dir():
            add(keep, "개인카드 원본")
        cur["cards"] = len(cards_all.get(name) or [])
        cards += cur["cards"]
        if any(k.startswith(dirname + "/") for k in appr_keys):
            add(lost, "적어 둔 승인번호")
        if client_basics.get(name):
            add(lost, "위하고 기초정보(위하고에서 다시 가져올 수 있습니다)")
        nal = sum(1 for v in aliases_all.values() if v == name)
        if nal:
            add(keep, "기억한 이름")
            cur["aliases"] = nal
    # 업로드본이 맨 앞 — 요약에 보이지 않고 '자세히'를 펼쳐야 낱말로만 보였다(아홉 번째 써 보기 중간)
    head = ([f"업로드본 {uploads}개"] if uploads else []) + ([f"받은자료 {files}개"] if files else [EMPTY_INBOX] if folders else [])
    if cards:
        lost.insert(0, f"카드번호 {cards}장")
    try:                                     # 그 수임처를 쓰는 예약 · 일정 — 지워도 남아 그날 없는 수임처로 돈다(아홉 번째 써 보기 중간)
        from kafa import schedule
        sched = schedule.uses_client(paths.internal, names)
    except Exception:  # noqa: BLE001
        sched = {"runs": 0, "events": 0}
    # 아직 위하고에 올리지 않은 업로드본 — 삭제 창이 노랗게 알린다(열한 번째 써 보기 중간: 올리지 않았다는 말이 없었다)
    unup: list[dict] = []
    try:
        for u in list_uploads(ctx):
            if (u.get("display") in names or u.get("client") in {_client_dir_name(n) for n in names}) and not u.get("marked") and not u.get("foreign"):
                unup.append({"client": u.get("display") or u.get("client"), "period": u.get("period") or "",
                             "rows": int(u.get("rows") or 0), "total": int(u.get("total") or 0)})
    except Exception:  # noqa: BLE001 — 알림만 빠진다
        unup = []
    return {"keep": head + keep, "lost": lost, "sheet": keys, "per": per, "schedule": sched, "history": history, "unuploaded": unup}


PERSONAL_CARD_RAW = "개인카드원본"       # _내부/개인카드원본/<수임처>/ — 개인카드 넣기의 원본


def _only_empty_dirs(p: Path) -> bool:
    """폴더 안이 빈 폴더뿐인가(파일이 하나도 없다)."""
    return p.is_dir() and not any(x.is_file() for x in p.rglob("*"))


class _ClientTrash:
    """수임처 삭제 한 번 = 휴지통의 한 묶음(폴더). 기록.yaml 에 이름 · 폴더 이름 · 지운 기록들을 적는다 — 되살릴 때 이것만 본다.
    (예전처럼 분 단위 시각 · 이름 일부로 짐작하지 않는다 — 2026-12-14 휴지통 검토)"""

    def __init__(self, ctx, name: str, dirname: str):
        self.ctx, self.dir = ctx, None
        self.record: dict = {"name": name, "dirname": dirname}
        self._root = _trash(ctx, CLIENT_GROUP)
        self._want = dirname

    def _ensure(self) -> Path:
        if self.dir is None:
            self.dir = _stamped(self._root, self._want)
            self.dir.mkdir(parents=True)
        return self.dir

    def save(self) -> None:
        import yaml
        (self._ensure() / GROUP_RECORD).write_text(yaml.safe_dump(self.record, allow_unicode=True), encoding="utf-8")

    def move(self, src: Path, part: str, rel: str = "") -> None:
        dest = self._ensure() / part / (rel or "")
        if rel:
            dest = _free(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        self.save()
        _move(src, dest)

    def drop(self) -> None:
        if self.dir is not None and self.dir.is_dir() and not any(p.name != GROUP_RECORD for p in self.dir.iterdir()):
            shutil.rmtree(self.dir, ignore_errors=True)


def _remove_client_traces(ctx, name: str, dirname: str, group: "_ClientTrash") -> list[str]:
    """수임처 삭제의 나머지 — 업로드본 · 처리 중간 파일(중복 기록 포함) · 위하고 올림 표시 · 자료요청서 · 받은 답 · 대행사 조회 기록.
    지우는 기록은 먼저 묶음의 기록.yaml 에 적고 나서 지운다."""
    from kafa.lookup import approvals as _ap
    _ap.move_client(_paths(ctx).internal, dirname, None)           # 그 수임처 승인번호는 지운다(다시 만든 같은 이름 수임처에 붙지 않게)
    from kafa.lookup.ask import _safe
    from kafa.lookup.pg_auto import store_path
    from kafa.lookup.pg_file import FOLDER as PG_FOLDER
    from kafa.progress import load_marks
    paths = _paths(ctx)
    done: list[str] = []
    up = paths.uploads / dirname
    if up.is_dir():
        group.move(up, "업로드본")
        done.append("업로드본")
    mid = paths.internal / dirname
    if mid.is_dir() and not dirname.startswith("_") and dirname != TRASH:
        group.move(mid, "처리중간")                      # 업로드본 재료 · 리포트 · 중복 기록(_state) — 다시 만들면 새로 쌓인다
        done.append("처리 중간 파일")
    from kafa.wehago_compare import SNAP_DIR
    snap = paths.internal / SNAP_DIR / dirname              # 대조표 · 위하고 표 읽기(결제 카드 Code) — 같은 이름을 다시 만들어도 섞이지 않게
    if snap.is_dir():
        group.move(snap, "대조")
        done.append("대조표 기록")
    from kafa.wehago_compare import _snap_path
    snap_file = _snap_path(paths.internal, name)            # 줄마다 위하고 원래 값 · kafa 값(이름 · 번호가 든다) — 지워도 남았다(여섯 번째 써 보기 낮음)
    if snap_file.is_file():
        group.move(snap_file, "대조기록", snap_file.name)
        if "대조표 기록" not in done:
            done.append("대조표 기록")
    pay_dir = paths.base / PAYROLL_FOLDER / dirname          # 4대보험 회사분 전표 등 — 같은 이름을 다시 만들면 섞였다(다섯 번째 써 보기 낮음)
    if pay_dir.is_dir() and not _only_empty_dirs(pay_dir):
        group.move(pay_dir, "급여전표")
        done.append("급여 전표 폴더")
    elif pay_dir.is_dir():                                   # 빈 폴더만 남았으면 지운다 — 같은 이름으로 바꿀 때 걸렸다(일곱 번째 써 보기 낮음 검토 뒤)
        shutil.rmtree(pay_dir, ignore_errors=True)
    raw = paths.internal / PERSONAL_CARD_RAW / dirname        # 개인카드 원본(카드사 이용내역)도 묶음에 — 지워도 남아 같은 이름으로 바꾸기를 막았다(검토 뒤)
    if raw.is_dir():
        group.move(raw, "개인카드원본")
        done.append("개인카드 원본")
    _CARD_CACHE.pop(dirname, None)
    gaps = _follow_upload_gaps(paths, dirname)                  # 지운 업로드본에서 빠진 건 — 묶음에 두고(되살리면 다시 알린다) 목록에서는 뺀다
    if gaps:
        group.record["gaps"] = gaps
        group.save()
    marks = load_marks(paths.internal)
    if any(name in m for m in marks.values()):
        group.record["marks"] = {k: m[name] for k, m in marks.items() if name in m}
        group.save()
        new = {k: {c: t for c, t in m.items() if c != name} for k, m in marks.items()}
        (paths.internal / "progress.json").write_text(json.dumps({k: v for k, v in new.items() if v}, ensure_ascii=False, indent=1),
                                                    encoding="utf-8")
        done.append("위하고 올림 표시")
    ask_dir = paths.base / PG_FOLDER / PG_ASK_FOLDER
    reqs = [f for pat in (f"자료요청_{_safe(name)}_*.xlsx", f"자료요청_{_safe(name)}.xlsx", f"자료요청_???_{_safe(name)}*.xlsx")
            for f in ask_dir.glob(pat)] if ask_dir.is_dir() else []
    answers = _load_answers(ctx)
    mine = [a for a in answers if a.get("client") == name]
    if mine:
        rest = [a for a in answers if a.get("client") != name]
        group.record["answers"] = mine
        group.save()
        (paths.internal / ANSWERS_FILE).write_text(json.dumps({"answers": rest}, ensure_ascii=False, indent=1), encoding="utf-8")
        others = {a.get("file") for a in rest}
        reqs += [ask_dir / "받은답" / f for f in {a.get("file") for a in mine} if f and f not in others]
    moved = 0
    for f in dict.fromkeys(reqs):
        if f.is_file():
            group.move(f, "자료요청", f.relative_to(ask_dir).as_posix())     # 받은답/… 은 받은답 자리 그대로
            moved += 1
    if moved or mine:
        done.append("자료요청서 · 받은 답")
    sp = store_path(paths.base)
    if sp.exists():
        try:
            data = json.loads(sp.read_text(encoding="utf-8"))
        except ValueError:
            data = {}
        keep = {k: v for k, v in data.items() if not str(k).startswith(dirname + "/")}
        if len(keep) != len(data):
            group.record["pg"] = {k: v for k, v in data.items() if k not in keep}
            group.save()
            sp.write_text(json.dumps(keep, ensure_ascii=False, indent=1), encoding="utf-8")
            done.append("대행사 조회 기록")
    from kafa.jsonstore import load_json as _lj2
    recs = {k: v for k, v in (_lj2(paths.internal / CHART_UNCONFIRMED, {}) or {}).items() if k.startswith(dirname + "/")}
    if recs:                                                  # 계정표로 거둔 확정 기록 — 묶음에 먼저 적고 뺀다(되살리면 돌려놓는다)
        group.record["chart_unconfirmed"] = recs
        group.save()
        _move_chart_records(ctx, dirname, None)
    renamed_recs = _forget_renamed(ctx, name, target=True)
    if renamed_recs:                                          # 이 수임처를 가리키던 예전 이름 기록 — 다시 만든 같은 이름 수임처를 가리키지 않게(되살리면 돌려놓는다)
        dash = lambda b: f"{b[:3]}-{b[3:5]}-{b[5:]}" if len(b) == 10 else b   # noqa: E731 — 기록.yaml 의 다른 사업자번호와 같은 모양으로
        group.record["renamed"] = {k: {**v, **({"bizno": dash(str(v["bizno"]))} if v.get("bizno") else {})} for k, v in renamed_recs.items()}
        group.save()
    return done


def _scrub_undo(name: str) -> None:
    """마지막 가져오기의 되돌리기 자료에서도 그 수임처를 뺀다 — 되돌리기로 지운 수임처(주민등록번호까지)가 살아나지 않게."""
    import yaml
    d = _undo_dir()
    if not (d / "undo.json").exists():
        return
    for fname in ("clients.yaml", "client_info.yaml", "wehago_links.yaml"):
        p = d / fname
        if not p.exists():
            continue
        text = p.read_text(encoding="utf-8")
        head = "".join(line + "\n" for line in text.splitlines() if line.startswith("#"))
        data = yaml.safe_load(text) or {}
        if isinstance(data.get("clients"), dict) and name in data["clients"]:
            data["clients"].pop(name)
            p.write_text(head + yaml.safe_dump(data, allow_unicode=True, sort_keys=True), encoding="utf-8")
    meta = json.loads((d / "undo.json").read_text(encoding="utf-8"))
    if name in (meta.get("added") or []):
        meta["added"] = [n for n in meta["added"] if n != name]
        (d / "undo.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")


def remove_clients(ctx, names: list, reviewed=None) -> dict:
    """여러 수임처를 한꺼번에 삭제 — 한 곳씩 remove_client 와 같다. 못 지운 곳은 까닭과 함께 돌려준다(나머지는 계속)."""
    done, failed, history = [], [], 0
    for name in [str(n or "").strip() for n in (names or [])]:
        if not name:
            continue
        try:
            history += remove_client(ctx, name, reviewed=reviewed).get("history", 0)
            done.append(name)
        except ActionError as e:
            failed.append(f"{name}: {e}")
    if not done and failed:
        raise ActionError("삭제하지 못했습니다 — " + "; ".join(failed[:5]))
    return {"ok": True, "removed": done, "failed": failed, "history": history}


# ── 가져오기 되돌리기(위하고 · 조사표) ──
# 가져오기 직전 · 직후의 수임처 속성(clients.yaml) · 기본 정보(client_info.yaml) · 위하고 바로가기를 ~/.kafa/import-undo/ 에 남기고(직후는 after/),
# 새로 더한 수임처를 적어 둔다. '되돌리기'는 마지막 가져오기 하나만 — 가져오기가 한 것만 되돌린다(아홉 번째 써 보기 높음: 파일을 통째로
# 그때로 돌려 그 사이 고친 칸 · 조사표에 없던 곳의 값까지 돌아가고, 지운 곳의 속성 · 기본 정보는 휴지통에도 남지 않았다).
# - 가져오기가 바꾼 칸 가운데 그 뒤로 그대로인 칸만 가져오기 전 값으로. 그 뒤 고친 칸(구분 포함)은 그대로 둔다.
# - 새로 더한 곳은 수임처 삭제와 같이 휴지통 묶음으로(조사표 속성 · 기본 정보 · 받은자료 폴더 — 되살리면 함께 돌아온다).
# - 그 뒤 한 일(업로드본 · 처리 이력 · 넣은 파일 · 전표 검토 · 사원 · 계정표 · 합친 곳 · 고친 칸)이 있는 곳은 담당자가 고른 곳만.
# - 합치기 · 이름 바꾸기 · 삭제로 없어진 곳, 가져오기에 없던 곳은 건드리지 않는다.

UNDO_AFTER = "after"


def _undo_dir() -> Path:
    from kafa.config_loader import local_clients_path
    return local_clients_path().parent / "import-undo"


def _undo_files() -> dict:
    from kafa.client_info import info_path
    from kafa.clients_cli import _out_path
    from kafa.screen.wehago_clients import links_path
    return {"clients.yaml": _out_path(None), "client_info.yaml": info_path(), "wehago_links.yaml": links_path()}


def _undo_copy(dest_dir: Path) -> dict:
    dest_dir.mkdir(parents=True, exist_ok=True)
    had = {}
    for name, src in _undo_files().items():
        had[name] = src.exists()
        if src.exists():
            shutil.copy2(src, dest_dir / name)
            try:
                os.chmod(dest_dir / name, 0o600)              # 주민등록번호가 들어 있을 수 있다
            except OSError:
                pass
    return had


def _undo_start(kind: str) -> Path:
    d = _undo_dir()
    if d.exists():
        shutil.rmtree(d, ignore_errors=True)               # 되돌리기는 마지막 한 번만
    had = _undo_copy(d)
    (d / "undo.json").write_text(json.dumps({"kind": kind, "at": datetime.now().strftime("%Y-%m-%d %H:%M"),
                                              "had": had, "added": []}, ensure_ascii=False), encoding="utf-8")
    return d


def _undo_added(d: Path, names: list) -> None:
    meta = json.loads((d / "undo.json").read_text(encoding="utf-8"))
    meta["added"] = sorted(set(meta.get("added", [])) | {str(n) for n in names})
    (d / "undo.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")


def _undo_finish(d: Path) -> None:
    """가져오기가 끝난 뒤의 모양 — 되돌리기가 '가져오기가 바꾼 칸'과 '그 뒤 고친 칸'을 가른다."""
    after = d / UNDO_AFTER
    if after.exists():
        shutil.rmtree(after, ignore_errors=True)
    _undo_copy(after)


def import_undo_state() -> dict | None:
    p = _undo_dir() / "undo.json"
    if not p.exists():
        return None
    try:
        meta = json.loads(p.read_text(encoding="utf-8"))
    except ValueError:
        return None
    return {"kind": meta.get("kind", ""), "at": meta.get("at", ""), "added": len(meta.get("added") or [])}


def _undo_maps(folder: Path | None) -> dict:
    """{'attrs': {이름: 속성}, 'info': {이름: 기본 정보}, 'links': {이름: 바로가기}} — folder 가 None 이면 지금 파일."""
    import yaml
    files = _undo_files()
    out = {}
    for key, fname in (("attrs", "clients.yaml"), ("info", "client_info.yaml"), ("links", "wehago_links.yaml")):
        p = files[fname] if folder is None else folder / fname
        data = {}
        if p.exists():
            try:
                data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
            except yaml.YAMLError:
                data = {}
        out[key] = {str(k): dict(v or {}) for k, v in ((data.get("clients") if isinstance(data, dict) else None) or {}).items()}
    return out


_ATTR_LABEL = {"client_type": "구분", "client_type_by": "", "has_employees": "직원", "note": "비고", "restaurant": "음식점",
               "vat_cycle": "신고 주기", "prompt": "AI 지시"}


def _field_label(kind: str, key: str) -> str:
    from kafa.client_info import LABEL
    if kind == "attrs":
        return _ATTR_LABEL.get(key, "수임처 속성")
    if kind == "info":
        return LABEL.get(key, "기본 정보")
    return "위하고 바로가기"


def _undo_plan(ctx) -> dict:
    """되돌리기 계획 — 곳마다 무엇을 되돌리고 무엇이 그 뒤 바뀌었나. 읽기만 한다."""
    d = _undo_dir()
    p = d / "undo.json"
    if not p.exists():
        raise ActionError("되돌릴 가져오기가 없습니다.")
    meta = json.loads(p.read_text(encoding="utf-8"))
    before, now = _undo_maps(d), _undo_maps(None)
    after = _undo_maps(d / UNDO_AFTER) if (d / UNDO_AFTER).is_dir() else now   # 예전 되돌리기 자료(직후 모양 없음) — 지금을 직후로 본다
    added = [str(x) for x in meta.get("added") or []]
    touched = list(dict.fromkeys([*added, *(n for kind in after for n in set(before[kind]) | set(after[kind])
                                            if before[kind].get(n) != after[kind].get(n))]))
    from kafa.assistant import _josa
    from kafa.jsonstore import load_json
    renamed = load_json(_paths(ctx).internal / RENAMED_FILE, {}) or {}
    current = {c["name"] for c in clients_overview(ctx)}
    plan = []
    for name in touched:
        is_new = name in added
        item = {"name": name, "added": is_new, "work": [], "edited": [], "reverts": [], "gone": ""}
        if name not in current and name not in now["attrs"]:
            to = (renamed.get(name) or {}).get("to") if isinstance(renamed.get(name), dict) else ""
            item["gone"] = f"가져온 뒤 {to}{_josa(to, '으로')} 합치거나 이름을 바꿨습니다" if to else "가져온 뒤 삭제했습니다"
            plan.append(item)
            continue
        for kind in ("attrs", "info", "links"):
            b, a, n = before[kind].get(name) or {}, after[kind].get(name) or {}, now[kind].get(name) or {}
            for key in sorted(set(b) | set(a) | set(n)):
                lab = _field_label(kind, key)
                if a.get(key) != n.get(key):
                    if lab and lab not in item["edited"]:
                        item["edited"].append(lab)
                elif not is_new and b.get(key) != a.get(key) and lab and lab not in item["reverts"]:
                    item["reverts"].append(lab)
        item["work"] = _work_since_import(ctx, name, renamed) if is_new else []
        item["lost"] = _undo_lost(ctx, name) if is_new else []        # 되돌리면 휴지통에도 남지 않는 것(창이 따로 적는다)
        plan.append(item)
    return {"meta": meta, "before": before, "after": after, "now": now, "plan": plan}


def _work_since_import(ctx, name: str, renamed: dict) -> list[str]:
    """새로 더한 곳에 그 뒤 한 일 — '업로드본 3개' · '처리 이력 4건' · '넣은 파일 2개' …(이름 · 개수만)."""
    from kafa import client_accounts
    from kafa.payroll import store as payroll_store
    paths = _paths(ctx)
    dirname = _client_dir_name(name)
    out = []
    up = paths.uploads / dirname
    n = sum(1 for f in up.rglob("*.xls") if f.is_file()) if up.is_dir() else 0
    if n:
        out.append(f"업로드본 {n}개")
    db = paths.internal / "kafa.db"
    if db.exists():
        from kafa.store.db import VoucherStore
        with VoucherStore(db) as store:
            n = store.count(dirname)
        if n:
            out.append(f"처리 이력 {n}건")
    folder = paths.inbox / dirname
    n = len(_waiting(folder)) if folder.is_dir() else 0
    if n:
        out.append(f"넣은 파일 {n}개")
    try:
        n = _client_sheet_stats(ctx, name)["rows"]
    except Exception:  # noqa: BLE001
        n = 0
    if n:
        out.append(f"전표 검토 {n}건")
    merged = [k for k, v in renamed.items() if isinstance(v, dict) and v.get("to") == name]
    if merged:
        out.append(f"합친 곳 {len(merged)}곳")
    if payroll_store.path_for(name).exists():
        out.append("사원 · 급여")
    try:
        if client_accounts.load(name):
            out.append("계정표")
    except Exception:  # noqa: BLE001
        pass
    out += _undo_lost(ctx, name)
    return out


def _undo_lost(ctx, name: str) -> list[str]:
    """새로 더한 곳을 되돌리면 아주 지워지는 것 — 카드번호 · 위하고 기초정보 · 적어 둔 승인번호(수임처 삭제가 휴지통에도 남기지 않는 것).
    가져온 뒤 일한 것으로 세어 묻고, 창은 아주 지워진다고 적는다(반박 검토: 가져오기 되돌리기가 묻지 않고 지웠다). 번호는 보이지 않는다(장 · 건 수만)."""
    out = []
    try:
        from kafa.lookup.cards import load_cards
        n = len(load_cards().get(name) or [])
        if n:
            out.append(f"카드번호 {n}장")
    except Exception:  # noqa: BLE001
        pass
    try:
        from kafa import client_basics
        if client_basics.get(name):
            out.append("위하고 기초정보")
    except Exception:  # noqa: BLE001
        pass
    try:
        from kafa.lookup import approvals as _ap
        dirname = _client_dir_name(name)
        n = sum(1 for k in _ap._read(_paths(ctx).internal) if str(k).startswith(dirname + "/"))
        if n:
            out.append(f"적어 둔 승인번호 {n}건")
    except Exception:  # noqa: BLE001
        pass
    return out


def _undo_line(item: dict) -> str:
    """'푸른상사 — 업로드본 3개 · 처리 이력 4건 · 가져온 뒤 고친 칸: 구분 · 대표자 이름'."""
    bits = list(item.get("work") or [])
    if item.get("edited"):
        bits.append("가져온 뒤 고친 칸: " + " · ".join(item["edited"]))
    return f"{item['name']} — " + " · ".join(bits) if bits else item["name"]


def import_undo(ctx, preview: bool = False, include=None) -> dict:
    """마지막 가져오기를 되돌린다 — 가져오기가 한 것만(위 설명). preview=True 면 곳마다 할 일만 알려 준다.
    include: 그 뒤 한 일 · 고친 칸이 있는 곳 가운데 되돌릴 곳(담당자가 고른 곳). 그런 곳은 고르지 않으면 그대로 둔다."""
    from kafa.client_info import _save_all as save_info
    from kafa.client_info import load_all as load_info
    from kafa.clients_cli import _save
    from kafa.config_loader import load_clients
    from kafa.screen import wehago_clients
    pl = _undo_plan(ctx)
    meta, plan = pl["meta"], pl["plan"]
    for it in plan:
        it["line"] = _undo_line(it)
        it["ask"] = bool(not it["gone"] and (it["work"] or it["edited"]))
    if preview:
        return {"ok": True, "preview": True, "kind": meta.get("kind", ""), "at": meta.get("at", ""),
                "clients": [{k: it[k] for k in ("name", "added", "work", "edited", "reverts", "gone", "line", "ask")}
                            | {"lost": it.get("lost") or []} for it in plan]}
    chosen = {str(x) for x in (include or [])}
    removed, restored, kept, skipped = [], [], [], []
    before, after = pl["before"], pl["after"]
    out, defaults, profiles = _client_store()
    infos, links = load_info(), wehago_clients.load_links()
    attrs_was = {k: dict(v or {}) for k, v in profiles.items()}   # 되돌리기 전 속성 — 처리 기준이 돌아간 곳은 전표 검토를 다시 맞춘다(아래)
    changed = {"attrs": False, "info": False, "links": False}
    for it in plan:
        name = it["name"]
        if it["gone"]:
            skipped.append(f"{name}({it['gone']})")
            continue
        if it["ask"] and name not in chosen:
            kept.append(name)
            continue
        if it["added"]:
            continue                                             # 아래에서 수임처 삭제와 같게(휴지통 묶음)
        stores = {"attrs": profiles, "info": infos, "links": links}
        for kind, store in stores.items():
            b, a = before[kind].get(name) or {}, after[kind].get(name) or {}
            cur = dict(store.get(name) or {})
            for key in set(b) | set(a):
                if b.get(key) == a.get(key) or cur.get(key) != a.get(key):
                    continue                                     # 가져오기가 바꾸지 않았거나 그 뒤 고친 칸 — 그대로
                if key in b:
                    cur[key] = b[key]
                else:
                    cur.pop(key, None)
                changed[kind] = True
            if cur or name in store:
                if cur or kind == "attrs":
                    store[name] = cur
                else:
                    store.pop(name, None)
        restored.append(name)
    basis_back = [n for n in restored if _basis_changed(attrs_was.get(n) or {}, profiles.get(n) or {})]
    if changed["attrs"]:
        _save(out, profiles, defaults)
    if changed["info"]:
        save_info(infos)
    if changed["links"]:
        wehago_clients.write_links(links)
    load_clients.cache_clear()
    for it in plan:
        name = it["name"]
        if not it["added"] or it["gone"] or (it["ask"] and name not in chosen):
            continue
        try:
            remove_client(ctx, name, why="import_undo")           # 조사표 속성 · 기본 정보 · 받은자료 폴더 → 휴지통 묶음
        except ActionError as e:
            kept.append(name)
            skipped.append(f"{name}({e})")
            continue
        try:
            _set_removed(ctx, name, False)                        # 가져오기 전처럼 — 다음 가져오기가 이 이름을 다시 더할 수 있게
        except Exception:  # noqa: BLE001
            pass
        removed.append(name)
    shutil.rmtree(_undo_dir(), ignore_errors=True)
    load_clients.cache_clear()
    # 가져오기가 바꾼 처리 기준(직원 · 개인/법인 …)을 되돌린 곳 — 가져오기 때 다시 맞춘 전표 검토도 되돌린 기준으로(열한 번째 중간 반박 검토:
    # 표는 '직원 없음' 기준 그대로 남았다). 가벼운 길이라 잠금은 rematch_after_chart 가 잡는다
    rematched, changed_keys = 0, []
    for name in basis_back:
        got = rematch_after_chart(ctx, name)
        rematched += int(got.get("rematched") or 0)
        changed_keys += list(got.get("changed_keys") or [])
    return {"ok": True, "kind": meta.get("kind", ""), "removed": len(removed), "removed_names": removed,
            "restored": restored, "kept": kept, "skipped": skipped, "folders": len(removed),
            "added": [str(x) for x in meta.get("added") or []],
            "rematched": rematched, "changed_keys": sorted(set(changed_keys))}


def _assistant_follow(ctx, old: str, new: str = "", rename: bool = False) -> None:
    """업무 비서가 수임처 이름 바꾸기 · 합치기 · 삭제를 따라간다 — 기억한 별칭(~/.kafa/assistant_aliases.yaml)과, 이름 바꾸기면 대화의
    번호(같은 번호를 새 이름이 잇는다). 합치기는 번호를 옮기지 않는다(없어진 이름은 앞 대화 글에서 자기 번호로 계속 가린다). 실패해도 본 일은 그대로."""
    try:
        from kafa import assistant
        assistant.follow_client_change(old, new)
        conv = getattr(ctx, "assistant", None)
        if rename and new and conv is not None:
            conv.rename(old, new)
    except Exception:  # noqa: BLE001
        import logging
        logging.getLogger(__name__).exception("업무 비서 이름 따라가기 실패")


def _schedule_follow(ctx, old: str, new: str, changed: dict | None = None) -> int:
    """자동 실행 예약 · 사무실 일정이 이름 바꾸기 · 합치기를 따라간다(아홉 번째 써 보기 중간). 실패해도 본 일은 그대로.
    changed: 바꾼 것을 적을 곳(합치기 되돌리기 기록)."""
    try:
        from kafa import schedule
        return schedule.rename_client(_paths(ctx).internal, old, new, changed)
    except Exception:  # noqa: BLE001
        import logging
        logging.getLogger(__name__).exception("예약 이름 따라가기 실패")
        return 0


def _type_word(v) -> str:
    return "법인" if v == "corporate" else "개인" if v == "individual" else "—"


def _reguess_type(prof: dict, name: str) -> None:
    """'이름으로 짐작한' 구분은 이름을 따라간다 — 이름 바꾸기 · 합치기 때 옛(없어진) 이름의 짐작이 옮겨 오지 않게(다섯 번째 써 보기 높음:
    '(주)가나 상사'의 짐작 '법인'이 개인사업자 '가나상사'로 와서 대변이 인출금 → 미지급비용으로 바뀌었다). 사람이 정한 값은 그대로."""
    from kafa.config_loader import _has_corp_mark
    if prof.get("client_type_by") == "name":
        prof["client_type"] = "corporate" if _has_corp_mark(name) else "individual"


def _type_change_note(before: dict, after: dict) -> str:
    """구분(개인/법인)이 바뀌었거나 아직 짐작이면 알림 한 줄 — 대변 계정(인출금 ↔ 미지급비용) · 신고 주기가 달라진다."""
    b, a = before.get("client_type"), after.get("client_type")
    guessed = after.get("client_type_by") == "name"
    if b != a:
        return (f"구분 짐작: {_type_word(b)} → {_type_word(a)} — 이름으로 짐작한 값입니다. 상세 › 기본 정보에서 확인해 주세요."
                if guessed else f"구분: {_type_word(b)} → {_type_word(a)} — 상세 › 기본 정보에서 확인해 주세요.")
    if guessed:
        return f"개인 · 법인이 아직 정해지지 않았습니다(이름으로 짐작: {_type_word(a)}) — 상세 › 기본 정보에서 정해 주세요."   # '구분'이 무엇인지 몰랐다(열 번째 써 보기 낮음)
    return ""


def rename_client(ctx, old: str, new: str) -> dict:
    """수임처 이름 바꾸기 — 처리 이력 · 받은자료/내부/보관함/업로드본 폴더 · 조사표 속성 · 카드번호 · 지금 전표 검토의 그 수임처 건을
    모두 새 이름으로 옮긴다. 폴더나 전표 검토가 다른 프로그램에서 열려 있으면 아무것도 바꾸지 않고 멈춘다."""
    import openpyxl

    from kafa.clients_cli import _save
    from kafa.config_loader import load_clients
    from kafa.desk import SHEET, _txt, find_sheet
    from kafa.lookup.cards import load_cards, save_cards
    from kafa.store.db import VoucherStore
    old, new = str(old or "").strip(), str(new or "").strip()
    if not new:
        raise ActionError("새 이름을 적어 주세요.")
    if new == old:
        raise ActionError("지금 이름과 같습니다.")
    _usable_name(new)
    old_dir, new_dir = _client_dir_name(old), _client_dir_name(new)
    paths = _paths(ctx)
    out, defaults, profiles = _client_store()
    dbp = paths.internal / "kafa.db"
    from kafa.config_loader import client_profile
    type_before = client_profile(old, ctx.config_dir)

    def in_db(n: str) -> bool:
        if not dbp.exists():
            return False
        with VoucherStore(dbp) as store:
            return store.has_client(n)
    if not (old in profiles or (paths.inbox / old_dir).is_dir() or in_db(old_dir)):
        raise ActionError("그 수임처를 찾지 못했습니다.")
    if new in profiles or (paths.inbox / new_dir).exists() or in_db(new_dir):
        raise ActionError("이미 있는 수임처 이름입니다.")

    # 1) 폴더 — 열려 있으면 되돌리고 멈춘다
    roots = (paths.inbox, paths.internal, paths.internal / "_archive", paths.uploads,
             paths.base / PAYROLL_FOLDER, paths.internal / PERSONAL_CARD_RAW)
    # 새 이름 폴더가 이미 있으면(예전에 지운 수임처가 남긴 것) — 빈 폴더면 지우고, 파일이 있으면 어디인지 말하고 멈춘다.
    # '열려 있다'는 엉뚱한 말로 멈췄다(일곱 번째 써 보기 낮음 검토 뒤)
    for root in roots:
        src, dst = root / old_dir, root / new_dir
        if not (src.is_dir() and dst.exists()):
            continue
        if _only_empty_dirs(dst):
            shutil.rmtree(dst, ignore_errors=True)
            continue
        where = dst.relative_to(paths.base).as_posix() if dst.is_relative_to(paths.base) else str(dst)
        raise ActionError(f"'{where}' 폴더가 이미 있어 이름을 바꾸지 못했습니다 — 예전 수임처가 남긴 파일이 들어 있습니다. "
                          "그 폴더를 다른 곳으로 옮기거나 지운 뒤 다시 해 주세요.")
    moved = []
    try:
        # 급여 전표 · 개인카드 원본 폴더도 — 옛 이름에 남아 삭제 창 셈에서도 빠졌다(일곱 번째 써 보기 낮음)
        for root in roots:
            src, dst = root / old_dir, root / new_dir
            if src.is_dir():
                src.rename(dst)
                moved.append((dst, src))
    except OSError as e:
        for dst, src in reversed(moved):
            dst.rename(src)
        raise ActionError("폴더가 다른 프로그램(탐색기 · 엑셀)에서 열려 있어 이름을 바꾸지 못했습니다. 닫고 다시 해 주세요.") from e

    # 2) 지금 전표 검토의 그 수임처 건(수임처 칸 · 파일 경로) — 못 쓰면 폴더를 되돌리고 멈춘다
    sheet = find_sheet(paths)
    sheet_rows = 0
    if sheet is not None:
        try:
            if sheet.suffix.lower() == ".xls":
                raise ActionError("전표 검토 파일이 옛 형식(.xls)입니다. '처리하기'를 한 번 누른 뒤 다시 해 주세요.")
            wb = openpyxl.load_workbook(sheet)
            ws = wb[SHEET] if SHEET in wb.sheetnames else wb.worksheets[0]
            head = {_txt(c.value): c.column for c in ws[1] if _txt(c.value)}
            for r in range(2, ws.max_row + 1):
                f = _txt(ws.cell(r, head["파일"]).value) if "파일" in head else ""
                cl = _txt(ws.cell(r, head["수임처"]).value) if "수임처" in head else ""
                if cl == old or f.startswith(old_dir + "/"):
                    if "수임처" in head:
                        ws.cell(r, head["수임처"]).value = new
                    if f.startswith(old_dir + "/"):
                        ws.cell(r, head["파일"]).value = new_dir + f[len(old_dir):]
                    sheet_rows += 1
            if sheet_rows:
                wb.save(sheet)
        except (OSError, ActionError) as e:
            for dst, src in reversed(moved):
                dst.rename(src)
            if isinstance(e, ActionError):
                raise
            raise ActionError("전표 검토 파일이 엑셀에서 열려 있습니다. 엑셀을 닫고 다시 해 주세요.") from e

    # 3) 처리 이력 · 4) 조사표 속성 · 5) 카드번호
    history = 0
    if dbp.exists():
        with VoucherStore(dbp) as store:
            history = store.rename_client(old_dir, new_dir)
    if old in profiles:
        profiles[new] = profiles.pop(old)
        _reguess_type(profiles[new], new)                       # 짐작한 구분은 새 이름으로 다시 짐작
        _save(out, profiles, defaults)
    cards = load_cards()
    if old in cards:
        cards[new] = cards.pop(old)
        save_cards(cards)
    from kafa.client_info import rename as rename_info
    rename_info(old, new)
    from kafa import client_accounts
    client_accounts.rename(old, new)
    from kafa import client_basics
    client_basics.rename(old, new)
    from kafa.payroll import store as payroll_store
    payroll_store.rename(old, new)
    try:                                                        # 대조표 기록(줄 기록 · 고친 뒤 파일 · 수집 기록)
        from kafa.wehago_compare import move_client
        move_client(_paths(ctx).internal, _client_dir_name(old), _client_dir_name(new))
    except Exception:  # noqa: BLE001
        pass
    from kafa.screen import wehago_clients
    wl = wehago_clients.load_links()
    if old in wl:                                               # 위하고 바로가기 번호
        wl[new] = wl.pop(old)
        wehago_clients.write_links(wl)
    from kafa.lookup import approvals as _ap
    _ap.move_client(_paths(ctx).internal, _client_dir_name(old), _client_dir_name(new))   # 승인번호(열쇠가 받은자료 폴더 이름으로 시작)
    _follow_upload_gaps(paths, old_dir, new_dir)               # 지운 업로드본에서 빠진 건 · 휴지통의 그 업로드본
    from kafa.screen import reviewed_store
    try:
        reviewed_store.move_prefix(paths.internal, old_dir, new_dir)   # '확정' 표시도 새 파일 경로로(여섯 번째 써 보기 중간: 이름을 바꾸면 확정 0)
    except reviewed_store.StoreError:
        pass                                                    # 표시 파일을 못 읽으면 건드리지 않는다(지우지 않게 — 검토 뒤 고침)
    try:                                                        # 계정표로 거둔 확정 기록도 새 파일 경로로(여덟 번째 써 보기 검토 뒤)
        _move_chart_records(ctx, old_dir, new_dir)
    except OSError:
        pass
    _move_question_rows(paths, old_dir, new_dir)               # AI 질문의 건 기록도(반박 검토: 이름을 바꾸면 '물을 것이 없습니다')
    from kafa.progress import load_marks
    marks = load_marks(paths.internal)                          # 위하고 올림 표시도 새 이름으로(바꾼 뒤 빠진 건 알림이 다시 떴다 — 다섯 번째 써 보기 검토)
    if any(old in m for m in marks.values()):
        for m in marks.values():
            if old in m:
                m.setdefault(new, m.pop(old))
        (paths.internal / "progress.json").write_text(json.dumps({k: v for k, v in marks.items() if v}, ensure_ascii=False, indent=1),
                                                    encoding="utf-8")
    from kafa.progress import load_mark_notes
    mnotes = load_mark_notes(paths.internal)                    # 끝 표시에 붙인 한 마디도(일곱 번째 써 보기 낮음)
    if any(old in m for m in mnotes.values()):
        for m in mnotes.values():
            if old in m:
                m.setdefault(new, m.pop(old))
        (paths.internal / "progress_notes.json").write_text(json.dumps(mnotes, ensure_ascii=False, indent=1), encoding="utf-8")
    load_clients.cache_clear()
    _note_renamed(ctx, old, new)                                # 예전 이름으로 조사표를 넣으면 묻는다(여덟 번째 써 보기 중간)
    try:                                                        # 함께 옮긴 기억한 이름 수 — 알림에 적는다(열 번째 써 보기 낮음)
        from kafa import assistant as _asst
        aliases_n = sum(1 for v in _asst.load_aliases().values() if v == old)
    except Exception:  # noqa: BLE001
        aliases_n = 0
    _assistant_follow(ctx, old, new, rename=True)
    sched: dict = {}
    _schedule_follow(ctx, old, new, sched)
    type_after = client_profile(new, ctx.config_dir)
    note = _type_change_note(type_before, type_after) if type_before.get("client_type") != type_after.get("client_type") else ""
    return {"ok": True, "name": new, "folders": len(moved), "history": history, "sheet_rows": sheet_rows,
            "runs": len(sched.get("runs") or {}), "events": len(sched.get("events") or []), "aliases": aliases_n,
            **({"type_note": note} if note else {})}


def _merge_tree(src: Path, dst: Path, renamed: dict | None = None, _rel: str = "") -> int:
    """src 폴더의 것을 dst 로 옮긴다(같은 이름 파일이 있으면 ' (합침)' 을 붙여서, dup.json 은 합쳐서). 옮긴 파일 수.
    renamed: 주면 이름을 바꿔 옮긴 파일을 {src 안 상대 경로: dst 안 상대 경로}로 적는다 — '확정' 표시가 그 파일을 따라가게(검토 뒤 고침)."""
    import json as _json
    n = 0
    dst.mkdir(parents=True, exist_ok=True)
    for item in list(src.iterdir()):
        target = dst / item.name
        if item.is_dir():
            n += _merge_tree(item, target, renamed, f"{_rel}{item.name}/")
            continue
        if target.exists():
            # 업로드본마다의 '올렸음' 표시 · 만든 때(일곱 번째 써 보기 높음), 휴지통의 '되돌린 업로드본' 기록(열쇠 = 지운 시각 — 파일 이름 앞에
            # 그대로 남아 옮긴 뒤에도 맞는다. 검토 뒤 고침: '(합침)'으로 이름이 바뀌어 되돌린 업로드본이 '올리세요'로 되살아났다) — 둘을 합친다
            # 거래처 기준선(recon.json)도 합친다 — ' (합침)' 이름으로 따로 남으면 아무도 읽지 않았다(열한 번째 써 보기 높음)
            if item.name in ("upload_marks.json", "upload_builds.json", UPLOAD_FOREIGN, UNDONE_UPLOADS, FOREIGN_TRASH, UPLOAD_ORIGIN, "recon.json"):
                try:
                    a = _json.loads(target.read_text(encoding="utf-8")) or {}
                    b = _json.loads(item.read_text(encoding="utf-8")) or {}
                    target.write_text(_json.dumps({**b, **a}, ensure_ascii=False, indent=1), encoding="utf-8")
                    item.unlink()
                    continue
                except (OSError, ValueError, TypeError, AttributeError):
                    pass
            if item.name == "dup.json":                        # 이미 업로드본을 만든 거래 키 — 둘을 합친다
                try:
                    a = set(_json.loads(target.read_text(encoding="utf-8")) or [])
                    b = set(_json.loads(item.read_text(encoding="utf-8")) or [])
                    target.write_text(_json.dumps(sorted(a | b), ensure_ascii=False), encoding="utf-8")
                    item.unlink()
                    continue
                except (OSError, ValueError, TypeError):
                    pass
            k = 2
            while target.exists():
                target = dst / f"{item.stem} (합침{'' if k == 2 else k}){item.suffix}"
                k += 1
        item.rename(target)
        if renamed is not None and target.name != item.name:
            renamed[_rel + item.name] = _rel + target.name
        n += 1
    try:
        src.rmdir()
    except OSError:
        pass
    return n


def duplicate_clients(ctx, rows: list | None = None) -> list[dict]:
    """이름 앞 코드 표시 · 법인 표기만 다른 수임처 짝 — [{keep, drop}]. 남길 쪽은 코드 표시가 없는 이름(둘 다면 사업자번호가 있는 쪽)."""
    from kafa.clients import prefix_key, strip_code_prefix
    from kafa.fetch.plan import safe_name
    rows = rows if rows is not None else clients_overview(ctx)
    by: dict[str, list] = {}
    for c in rows:
        # 앞 코드 표시 · 띄어쓰기만 다른 것('(주)'가 다르면 다른 곳), 폴더 이름이 같은 것('가상/치킨' ↔ '가상_치킨')
        by.setdefault(prefix_key(safe_name(c["name"])), []).append(c)
    out = []
    for group in by.values():
        if len(group) < 2:
            continue
        group = sorted(group, key=lambda c: (safe_name(c["name"]) != c["name"], strip_code_prefix(c["name"]) != c["name"],
                                             not c.get("bizno"), len(c["name"]), c["name"]))
        keep = group[0]
        for c in group[1:]:
            b1, b2 = re.sub(r"\D", "", keep.get("bizno") or ""), re.sub(r"\D", "", c.get("bizno") or "")
            if len(b1) == 10 and len(b2) == 10 and b1 != b2:
                continue                                       # 사업자번호가 서로 다르면 다른 사업자다
            out.append({"keep": keep["name"], "drop": c["name"]})
    return out


_MERGE_WORDS = {"client_type": "구분", "has_employees": "직원", "vat_cycle": "부가세 신고 주기", "meal_account": "식대 계정",
                "cargo_vehicle": "화물차 표시", "restaurant": "음식점 표시", "note": "비고"}


def merge_preview(ctx, drop: str, keep: str) -> dict:
    """합치기 전에 남길 수임처(keep)의 처리 기준 중 바뀌는 것 — 확인 창에 적는다(세 번째 써 보기 중간: 구분이 말없이 법인으로 바뀌었다).
    merge_clients 4) 와 같은 셈(keep 에 적힌 것이 없는 항목만 drop 값으로)."""
    from kafa.config_loader import client_profile
    drop, keep = str(drop or "").strip(), str(keep or "").strip()
    _, _, profiles = _client_store()
    dp, kp = profiles.get(drop) or {}, profiles.get(keep) or {}
    now = client_profile(keep, ctx.config_dir)

    def word(k, v):
        if k == "client_type":
            return "법인" if v == "corporate" else "개인" if v == "individual" else str(v or "—")
        if isinstance(v, bool):
            return ("있음" if v else "없음") if k == "has_employees" else ("켬" if v else "꺼짐")
        return str(v) if v not in (None, "") else "(빈칸)"
    out = []
    merged = _merged_profile(dp, kp, keep)
    for k, v in merged.items():
        if k not in _MERGE_WORDS or v in (None, "") or k == "client_type":
            continue
        before = now.get(k)
        if word(k, before) == word(k, v):
            continue
        out.append(f"{_MERGE_WORDS[k]}: {word(k, before)} → {word(k, v)}")
    # 구분 — 짐작은 옮기지 않고 남는 이름으로 다시 짐작한다(다섯 번째 써 보기 높음). 정해지지 않았으면 그렇게 알린다
    after = {**now, **{k: merged[k] for k in ("client_type", "client_type_by") if k in merged}}
    if "client_type" in merged and "client_type_by" not in merged:
        after.pop("client_type_by", None)
    type_note = _type_change_note(now, after)
    info_lines, blocked = _merge_info_lines(drop, keep)
    conflict = _type_conflict(dp, kp)
    return {"changes": out + ([type_note] if type_note else []) + info_lines, "blocked": blocked,
            **({"type_conflict": conflict} if conflict else {}),
            "strangers": _merge_strangers(drop, keep),
            "biz_known": _merge_biz_known(drop, keep),       # 사업자번호가 있는 곳 — 둘 다 비었으면 '달라서'가 아니라 '확인할 수 없다'(열한 번째 써 보기 중간)
            "same_months": _merge_same_months(ctx, drop, keep),
            "sizes": {n: _client_size(ctx, n) for n in (drop, keep) if n},
            # 해지 · 폐업한 곳 — 그쪽을 남기면 새 달부터 보드에 나오지 않는다. 화면이 빨갛게 알리고 수임 중인 쪽을 기본으로(열한 번째 써 보기 높음)
            "ended": {n: w for n in (drop, keep) if n and (w := _ended_word(n))},
            "unuploaded": {n: k for n in (drop, keep) if n and (k := _unuploaded(ctx, n))},
            # 곳마다 — 그쪽을 없애는 쪽으로 합칠 때 남은 전표 검토 건(있으면 그쪽은 없앨 수 없다 — 아홉 번째 써 보기 중간)
            "pending": {n: got for n, other in ((drop, keep), (keep, drop)) if n and other and (got := _merge_pending(ctx, n, other))}}


def _ended_word(name: str) -> str:
    """'해지' · '폐업' · ''(수임 중) — 기본 정보로."""
    from kafa import client_info as ci
    info = ci.get(name) or {}
    return "해지" if info.get("engaged") == "해지" else "폐업" if info.get("closed") else ""


def _unuploaded(ctx, name: str) -> int:
    """그 수임처의 아직 올리지 않은 업로드본 수(남의 것 '올리지 마세요'는 빼고)."""
    try:
        return sum(1 for u in list_uploads(ctx) if u.get("display") == name and not u.get("marked") and not u.get("foreign"))
    except Exception:  # noqa: BLE001
        return 0


def _merge_pending(ctx, drop: str, keep: str) -> dict | None:
    """합치면 없어질 쪽(drop)의 지금 전표 검토 건 — {rows: 건수, done: 그중 확정}. 건이 없으면 None.
    merge_clients 1) 과 같은 셈(그 수임처 건 · 그 받은자료 폴더의 파일 건)."""
    from kafa.screen import reviewed_store
    from kafa.screen.server import sheet_state
    ddir, kdir = _client_dir_name(drop), _client_dir_name(keep)
    try:
        rows = [r for r in sheet_state(ctx)["rows"]
                if r.get("client") == drop or (ddir != kdir and str(r.get("file") or "").startswith(ddir + "/"))]
    except Exception:  # noqa: BLE001 — 못 읽으면 합치기가 따로 막는다
        return None
    if not rows:
        return None
    try:
        marks = reviewed_store.load(_paths(ctx).internal)
    except reviewed_store.StoreError:
        marks = {}
    return {"rows": len(rows), "done": sum(1 for r in rows if reviewed_done(marks, r))}


def merge_pending_text(drop: str, rows: int, done: int = 0) -> str:
    """전표 검토 건이 남아 합칠 수 없을 때의 말 — 미리보기 · 합치기가 같은 말을 쓴다."""
    return (f"'{drop}' 전표 검토 {rows}건{f'(확정 {done})' if done else ''}이 남아 있어 지금은 합칠 수 없습니다"
            f" — '{drop}' 업로드본을 먼저 만든 뒤 합쳐 주세요.")


def _merge_strangers(drop: str, keep: str) -> bool:
    """이름도 비슷하지 않고 사업자번호도 같지 않은 두 곳 — 서로 다른 사업자 같다(아홉 번째 써 보기 높음: 확인 한 번 없이 합쳐졌다).
    이름은 법인 표기 · 띄어쓰기 · 기호 · 앞 코드를 뗀 글자가 같거나 한쪽이 다른 쪽을 품으면 비슷하다고 본다."""
    from kafa import client_info as ci
    a = re.sub(r"\D", "", (ci.get(keep) or {}).get("bizno", ""))
    b = re.sub(r"\D", "", (ci.get(drop) or {}).get("bizno", ""))
    if len(a) == 10 and a == b:
        return False
    return not _names_alike(drop, keep)


def _merge_biz_known(drop: str, keep: str) -> list[str]:
    """사업자번호(10자리)를 넣어 둔 곳 이름 — 합치기 창이 까닭을 사실대로 말하게."""
    from kafa import client_info as ci
    return [n for n in (drop, keep) if n and len(re.sub(r"\D", "", (ci.get(n) or {}).get("bizno", ""))) == 10]


def _names_alike(one: str, two: str) -> bool:
    """법인 표기 · 띄어쓰기 · 기호 · 앞 코드를 뗀 글자가 같거나 한쪽이 다른 쪽을 품는다."""
    from kafa.config_loader import client_name_core
    x, y = (re.sub(r"[^0-9a-z가-힣]", "", client_name_core(n)) for n in (one, two))
    return bool(x and y and (x == y or (min(len(x), len(y)) >= 2 and (x in y or y in x))))


def _merge_same_months(ctx, drop: str, keep: str) -> list[dict]:
    """두 곳 모두 넣은 파일(받은자료 · 보관함)이 있는 달 [{month, files}] — 합치면 그 달 파일이 한 곳에 여럿이 된다고 미리 알린다."""
    paths = _paths(ctx)

    def months(name: str) -> dict[str, int]:
        d = _client_dir_name(name)
        out: dict[str, int] = {}
        for root in (paths.inbox / d, paths.internal / "_archive" / d):
            if not root.is_dir():
                continue
            for f in root.iterdir():
                if f.is_file() and f.suffix.lower() in DATA_EXT and not f.name.startswith("~$"):
                    m = file_month(paths, f)
                    if m:
                        out[m] = out.get(m, 0) + 1
        return out
    try:
        a, b = months(drop), months(keep)
    except Exception:  # noqa: BLE001 — 미리 알리는 말일 뿐, 못 세면 말하지 않는다
        return []
    return [{"month": m, "files": a[m] + b[m]} for m in sorted(set(a) & set(b))]


def _type_conflict(dp: dict, kp: dict) -> dict | None:
    """두 곳 모두 사람이 정한 구분(개인 · 법인)이 서로 다르면 {'drop': 말, 'keep': 말} — 합치기 전에 '같은 사업자가 맞나요?'를 따로 묻는다
    (일곱 번째 써 보기 중간: 개인 · 법인이 다른 두 곳이 경고 없이 합쳐졌다). 이름으로 짐작한 구분(client_type_by: name)은 세지 않는다."""
    def human(p: dict) -> str:
        p = p or {}
        v = p.get("client_type")
        return "" if v in (None, "") or p.get("client_type_by") == "name" else str(v)
    a, b = human(dp), human(kp)
    if not a or not b or a == b:
        return None
    word = lambda v: "법인" if v == "corporate" else "개인" if v == "individual" else v   # noqa: E731
    return {"drop": word(a), "keep": word(b)}


def _merge_info_lines(drop: str, keep: str) -> tuple[list[str], str]:
    """합치기 확인 창 — 기본 정보 가운데 남기는 쪽 빈 칸을 없어지는 쪽 값으로 채울 것(사업자번호는 가려서), 옮기지 않는 수임 · 폐업 상태,
    그리고 막는 까닭(사업자번호가 서로 다름). 여섯 번째 써 보기 중간: '해지' · 사업자번호가 확인 창에 나오지 않은 채 옮겨 왔다."""
    from kafa import client_info as ci
    di, ki = ci.get(drop) or {}, ci.get(keep) or {}
    a, b = re.sub(r"\D", "", ki.get("bizno", "")), re.sub(r"\D", "", di.get("bizno", ""))
    if len(a) == 10 and len(b) == 10 and a != b:
        return [], "두 수임처의 사업자등록번호가 서로 다릅니다 — 다른 사업자 같습니다. 합치지 않습니다."

    def show(k: str, v: str) -> str:
        dg = re.sub(r"\D", "", str(v))
        if k == "bizno" and len(dg) == 10:
            return f"{dg[:3]}-**-***{dg[-2:]}"
        return "(가림)" if k == "ceo_rrn" else str(v)
    out = []
    for k, label in ci.LABEL.items():
        v = str(di.get(k) or "").strip()
        if not v or str(ki.get(k) or "").strip():
            continue
        if k in ci.LIFECYCLE:
            out.append(f"{label}: 없어지는 쪽 값({v})은 옮기지 않습니다 — 남기는 쪽 그대로({str(ki.get(k) or '').strip() or '비어 있음'})")
        else:
            out.append(f"{label}: — → {show(k, v)}(없어지는 쪽 값으로 채움)")
    return out, ""


def _client_size(ctx, name: str) -> dict:
    """합치기 창의 '어느 이름을 남길까요?' — 넣은 파일(받은자료 · 보관함) 수와 처리 이력 건수(다섯 번째 써 보기 중간)."""
    paths = _paths(ctx)
    d = _client_dir_name(name)
    files = 0
    parts = {"inbox": 0, "archive": 0}                       # 목록과 같은 말로 나눠 — 받은자료 · 보관함(열 번째 써 보기 중간)
    for key, root in (("inbox", paths.inbox / d), ("archive", paths.internal / "_archive" / d)):
        if root.is_dir():
            parts[key] = sum(1 for f in root.iterdir() if f.is_file() and f.suffix.lower() in DATA_EXT)
            files += parts[key]
    uploads = len(list((paths.uploads / d).glob("*/*.xls"))) if (paths.uploads / d).is_dir() else 0
    try:
        sheet = _client_sheet_stats(ctx, name).get("rows", 0)
    except Exception:  # noqa: BLE001
        sheet = 0
    history = 0
    dbp = paths.internal / "kafa.db"
    if dbp.exists():
        from kafa.store.db import VoucherStore
        with VoucherStore(dbp) as store:
            history = store.count(d)
    return {"files": files, "history": history, "inbox": parts["inbox"], "archive": parts["archive"], "uploads": uploads, "sheet": sheet}


_FILL_WORD = {"client_type": "구분", "has_employees": "직원", "prompt": "AI 지시", "prompt_summary": "AI 지시"}   # 합쳐 되살리기 알림에 쓰는 말


def _merged_profile(dp: dict, kp: dict, keep: str) -> dict:
    """합친 뒤 남길 수임처의 조사표 속성 — keep 에 없는 항목만 drop 값으로. 구분은 사람이 정한 값이 이름 짐작을 이긴다:
    drop 의 짐작은 옮기지 않고, keep 이 짐작뿐인데 drop 에 정한 값이 있으면 그것을 쓴다(다섯 번째 써 보기 높음)."""
    kp = dict(kp or {})
    dp = dict(dp or {})
    d_set = dp.get("client_type") not in (None, "") and dp.get("client_type_by") != "name"
    k_set = kp.get("client_type") not in (None, "") and kp.get("client_type_by") != "name"
    for k, v in dp.items():
        if k in ("client_type", "client_type_by"):
            continue
        if k not in kp or kp.get(k) in (None, ""):
            kp[k] = v
    if d_set and not k_set:
        kp["client_type"] = dp["client_type"]
        kp.pop("client_type_by", None)
    _reguess_type(kp, keep)
    return kp


def merge_clients(ctx, drop: str, keep: str, type_ok: bool = False, same_ok: bool = False) -> dict:
    """같은 수임처가 두 이름으로 갈라진 것을 keep 하나로 — drop 의 받은자료 · 내부 · 보관함 · 업로드본 폴더, 지금 전표 검토의 건,
    처리 이력, 조사표 속성(빈 것만), 기본 정보(빈 칸만 — 사업자번호 등), 카드(겹친 번호는 하나로), 계정과목 · 위하고 기초정보 ·
    위하고 바로가기(keep 에 없을 때)를 옮기고 drop 은 없앤다. 사업자번호가 서로 다르면 합치지 않는다.
    이름도 비슷하지 않고 사업자번호도 같지 않으면(_merge_strangers) 화면이 '정말 같은 사업자입니까?'를 물은 뒤(same_ok,
    또는 개인 · 법인이 달라 물은 type_ok)에만 합친다(아홉 번째 써 보기 높음)."""
    from kafa import client_accounts, client_basics
    from kafa import client_info as ci
    from kafa.clients_cli import _save
    from kafa.config_loader import load_clients
    from kafa.desk import _txt, find_sheet
    from kafa.lookup.cards import load_cards, save_cards
    from kafa.screen import wehago_clients
    from kafa.store.db import VoucherStore
    drop, keep = str(drop or "").strip(), str(keep or "").strip()
    names = {c["name"] for c in clients_overview(ctx)}
    if not drop or not keep or drop == keep or drop not in names or keep not in names:
        raise ActionError("합칠 두 수임처를 골라 주세요.")
    from kafa.payroll import store as payroll_store
    for n in (drop, keep):                                     # 급여 파일 — 읽지 못하면 아무것도 옮기기 전에 멈춘다
        try:
            payroll_store.load(n)
        except Exception as e:  # noqa: BLE001
            raise ActionError(f"{n}의 급여 파일을 읽지 못해 합치지 않았습니다 — {payroll_store.path_for(n)} 을 확인해 주세요.") from e
    a, b = re.sub(r"\D", "", ci.get(keep).get("bizno", "")), re.sub(r"\D", "", ci.get(drop).get("bizno", ""))
    if len(a) == 10 and len(b) == 10 and a != b:
        raise ActionError("두 수임처의 사업자등록번호가 달라 합치지 않습니다(다른 사업자입니다).")
    _, _, _profs0 = _client_store()
    conflict = _type_conflict(_profs0.get(drop) or {}, _profs0.get(keep) or {})
    if conflict and not type_ok:                               # 사람이 정한 구분이 서로 다르다 — 화면이 따로 물은 뒤에만(일곱 번째 써 보기 중간)
        from kafa.assistant import _josa
        raise ActionError(f"'{drop}'{_josa(drop, '은')} {conflict['drop']}, '{keep}'{_josa(keep, '은')} {conflict['keep']}으로 정해져 있어 합치지 않았습니다"
                          " — 같은 사업자가 맞는지 확인한 뒤 다시 합쳐 주세요.")
    if not (same_ok or type_ok) and _merge_strangers(drop, keep):
        raise ActionError(f"'{drop}' · '{keep}' 두 곳은 이름도 사업자번호도 달라 서로 다른 곳 같아 합치지 않았습니다."
                          " 같은 사업자가 맞으면 확인한 뒤 다시 합쳐 주세요.")
    paths = _paths(ctx)
    ddir, kdir = _client_dir_name(drop), _client_dir_name(keep)
    # 1) 지금 전표 검토에 drop 건이 있으면 합치지 않는다 — 같은 이름 파일이 겹치면 검토한 답이 다른 건에 붙을 수 있다(2026-12-16 검토)
    sheet = find_sheet(paths)
    if sheet is not None:
        rows = []
        try:
            from kafa.desk import _cells
            cells = _cells(sheet)
        except Exception:  # noqa: BLE001 — 못 읽으면 안전하게 멈춘다
            raise ActionError("전표 검토 파일을 읽지 못했습니다(엑셀에서 열려 있으면 닫고) — 다시 해 주세요.") from None
        if cells:
            head = {_txt(h): i for i, h in enumerate(cells[0]) if _txt(h)}
            fi, ci_ = head.get("파일"), head.get("수임처")
            for row in cells[1:]:
                f = _txt(row[fi]) if fi is not None and fi < len(row) else ""
                cl = _txt(row[ci_]) if ci_ is not None and ci_ < len(row) else ""
                if cl == drop or (ddir != kdir and f.startswith(ddir + "/")):
                    rows.append(row)
        if rows:                                              # 처리하기를 다시 해도 그대로다 — 업로드본을 만들어야 빠진다(아홉 번째 써 보기 중간)
            raise ActionError(merge_pending_text(drop, len(rows), (_merge_pending(ctx, drop, keep) or {}).get("done", 0)))
    sheet_rows = 0
    # 0) 되돌릴 기록 — 없어지는 쪽의 조사표 속성 · 기본 정보 · 계정과목 · 급여와, 남기는 쪽의 합치기 전 속성 · 기본 정보를 휴지통 '수임처' 묶음에
    #    (삭제 → 휴지통과 같은 묶음). 되살리면 없어진 쪽이 따로 돌아오고, 남긴 쪽에서 그 값으로 채운 칸만 되돌린다(일곱 번째 써 보기 중간:
    #    합치기는 휴지통에 남지 않아 되돌릴 수 없었다). 주민등록번호는 남기지 않는다(삭제와 같게)
    undo = _merge_undo_record(ctx, drop, keep, ddir)
    # 2) 폴더(받은자료 · 내부 · 보관함 · 업로드본)
    files = 0
    renamed: dict = {}                                        # 받은자료에서 같은 이름이 있어 ' (합침)'을 붙인 파일 — '확정' 표시가 따라가게(검토 뒤 고침)
    from kafa import progress as _pg
    # 예전(달로만 표시) 기록의 '올렸음'을 먼저 파일 표시로 — 합친 뒤에는 한쪽 달 표시만 남아 다른 쪽의 이미 올린 파일이
    # '올리세요'로 돌아갔다(검토 뒤 고침)
    for per, month in _pg.load_marks(paths.internal).items():
        for who, folder in ((drop, ddir), (keep, kdir)):
            if (month or {}).get(who):
                _pg.freeze_file_marks(paths.internal, paths.uploads, folder, per, str(month[who]))
    drop_fm = _pg.load_file_marks(paths.internal, ddir) if ddir != kdir else {}   # 업로드본마다의 '올렸음' — 이름이 바뀐 파일도 따라가게
    keep_fm = _pg.load_file_marks(paths.internal, kdir)
    drop_built = _pg.load_file_builds(paths.internal, ddir) if ddir != kdir else {}   # kafa 가 만든 때 — 표시와 함께 따라간다
    keep_built = _pg.load_file_builds(paths.internal, kdir)
    drop_fo = _pg.load_foreign(paths.internal, ddir) if ddir != kdir else {}   # '올리지 마세요' 표시도 파일을 따라간다(반박 검토 낮음)
    keep_fo = _pg.load_foreign(paths.internal, kdir)
    # 옮기다 멈춘 앞 합치기가 이미 옮긴 업로드본 — 그때 목록 · 바뀐 이름 · 표시를 이어받는다(반박 검토 중간: 다시 합치면 앞에서 옮긴 파일이
    # 되돌릴 기록에 빠져 되살려도 남긴 쪽에 '올리세요'로 남았다)
    from kafa.jsonstore import load_json as _lj_j
    from kafa.jsonstore import save_json as _sj_j
    jpath, jkey = paths.internal / MERGE_JOURNAL, f"{ddir}>{kdir}"
    jall = _lj_j(jpath, {}) or {}
    jall = jall if isinstance(jall, dict) else {}
    jrec = jall.get(jkey) if isinstance(jall.get(jkey), dict) else {}
    drop_fm = drop_fm or dict(jrec.get("marks") or {})
    drop_built = drop_built or dict(jrec.get("builds") or {})
    drop_fo = drop_fo or dict(jrec.get("foreign") or {})
    # 사람이 아는 것만 센다 — 받은자료 엑셀 · 업로드본(.xls). 내부 기록(_state json · dup.json · 중간 파일)까지 세어
    # '넣은 파일 · 업로드본 N개'가 부풀었다(여덟 번째 써 보기 낮음 검토 뒤)
    inbox_n = 0
    # 옮기는 업로드본 폴더의 파일(리포트 · 참고용 포함)과 내용 지문 — 되살리면 돌려보낸다(열 번째 써 보기 높음). 지문으로 그 뒤 다시 합쳐 ·
    # 이름이 바뀐 곳에서도 찾는다(반박 검토 높음)
    up_files: dict[str, dict] = {k: v for k, v in (jrec.get("files") or {}).items() if isinstance(v, dict)}
    up_renamed: dict = dict(jrec.get("renamed") or {})
    # 앞 합치기로 ddir 에 들어와 있는 것의 원래 주인 — 앞 주인을 먼저 되살렸으면 이 곳을 되살릴 때 가져오지 않게(반박 검토 높음)
    upstream = _merge_upstream(paths, ddir) if ddir != kdir else {"rows": {}, "dup": {}, "recon": {}, "uploads": {}, "archive": {}}
    if ddir != kdir and (paths.uploads / ddir).is_dir():
        for f in sorted((paths.uploads / ddir).rglob("*")):
            if f.is_file():
                rel = f.relative_to(paths.uploads / ddir).as_posix()
                up_files[rel] = {**_pg.file_sig(f), **({"up": upstream["uploads"][rel]} if rel in upstream["uploads"] else {})}
                up_renamed.pop(rel, None)                      # 지금 그 자리에 있는 파일 — 앞에서 옮긴 같은 이름 기록은 이 파일 것이 아니다
    upload_n = sum(1 for rel in up_files if rel.endswith(".xls") and rel.count("/") <= 1)
    if ddir != kdir:
        inbox_n = sum(1 for f in (paths.inbox / ddir).rglob("*") if f.is_file() and f.suffix.lower() in DATA_EXT
                      and not f.name.startswith("~$")) if (paths.inbox / ddir).is_dir() else 0

    def journal(keep_it: bool) -> None:
        try:
            now = _lj_j(jpath, {}) or {}
            now = now if isinstance(now, dict) else {}
            if keep_it:                                        # 겹침 기록 몫(st_rec — 아래에서 만든다)도 함께
                now[jkey] = {"files": up_files, "renamed": up_renamed, "marks": drop_fm, "builds": drop_built, "foreign": drop_fo,
                             "archive": arch_files, "archive_renamed": arch_renamed, **({"state": st_rec} if st_rec else {})}
            else:
                now.pop(jkey, None)
            if now:
                _sj_j(jpath, now)
            else:
                jpath.unlink(missing_ok=True)
        except OSError:
            pass
    # 겹침 기록(dup.json — 업로드본을 만든 거래 키) · 거래처 기준선(recon.json)의 없어지는 쪽 몫 — 되살리면 돌려보낸다
    # (열한 번째 써 보기 높음: 되살린 곳은 겹침 검사가 꺼져 같은 거래가 업로드본 두 개에 들어갔다). 해시 키만 적는다
    st_rec = _merge_state_record(paths, ddir, kdir, jrec) if ddir != kdir else {}
    for part in ("dup", "recon"):
        got = {k: v for k, v in upstream[part].items() if k in (st_rec.get(part) or {})}
        if got:
            st_rec[f"{part}_up"] = {**(st_rec.get(f"{part}_up") or {}), **got}

    # 보관함 원본(처리해 옮긴 받은 파일) — 되살리면 돌려보낸다(열한 번째 써 보기 낮음: 되살린 뒤에도 남긴 쪽 '보관함 2개'로 셌다).
    # 내용 지문 · 앞 주인을 함께 적어 남긴 쪽이 그 뒤 이름이 바뀌거나 다시 합쳐져도 찾는다. 옮기다 멈춘 앞 합치기가 이미 옮긴 것은
    # 그때 목록 · 바뀐 이름을 이어받는다(반박 검토: 다시 합치면 보관함이 비어 기록에서 빠져 되살려도 남긴 쪽에 남았다)
    arch_root = paths.internal / "_archive"
    arch_files: dict[str, dict] = {k: v for k, v in (jrec.get("archive") or {}).items() if isinstance(v, dict)} \
        if isinstance(jrec.get("archive"), dict) else {}
    arch_renamed: dict = dict(jrec.get("archive_renamed") or {}) if isinstance(jrec.get("archive_renamed"), dict) else {}
    if ddir != kdir and (arch_root / ddir).is_dir():
        for f in sorted((arch_root / ddir).rglob("*")):
            if f.is_file():
                rel = f.relative_to(arch_root / ddir).as_posix()
                arch_files[rel] = {**_pg.file_sig(f), **({"up": upstream["archive"][rel]} if rel in upstream.get("archive", {}) else {})}
                arch_renamed.pop(rel, None)                    # 지금 그 자리에 있는 파일 — 앞에서 옮긴 같은 이름 기록은 이 파일 것이 아니다
    if ddir != kdir and (up_files or st_rec or arch_files):
        journal(True)                                          # 옮기기 전에 적어 둔다 — 멈추면 다시 합칠 때 이어받는다
    try:
        for root in (paths.inbox, paths.internal, arch_root, paths.uploads,
                     paths.base / PAYROLL_FOLDER, paths.internal / PERSONAL_CARD_RAW):   # 급여 전표 · 개인카드 원본도(일곱 번째 써 보기 낮음)
            src = root / ddir
            if src.is_dir() and ddir != kdir:                 # 폴더 이름이 같으면('가상/치킨' ↔ '가상_치킨') 이미 한 폴더
                files += _merge_tree(src, root / kdir, renamed if root == paths.inbox else up_renamed if root == paths.uploads
                                     else arch_renamed if root == arch_root else None)
    except OSError as e:
        if ddir != kdir and (up_files or st_rec or arch_files):
            journal(True)                                      # 옮기다 바뀐 이름까지
        raise ActionError("폴더가 다른 프로그램(탐색기 · 엑셀)에서 열려 있어 다 옮기지 못했습니다. 닫고 다시 '합치기'를 눌러 주세요.") from e
    # 되돌릴 기록은 폴더를 다 옮긴 뒤에 휴지통에 적는다 — 옮기다 멈추면 묶음이 남고 다시 누를 때마다 늘었다(일곱 번째 써 보기 검토 뒤 고침)
    undo = _merge_undo_save(undo)
    if jrec:                                                   # 멈춘 앞 합치기가 내부 기록을 옛 열쇠 그대로 합쳐 두었다 — 이름이 바뀐 파일의 옛 열쇠는 남긴 쪽 제 파일 것이 아니다
        for mine_d, theirs in ((keep_fm, drop_fm), (keep_built, drop_built), (keep_fo, drop_fo)):
            for k, v in theirs.items():
                if up_renamed.get(k, k) != k and mine_d.get(k) == v:
                    mine_d.pop(k, None)
    if drop_fm:
        _pg.save_file_marks(paths.internal, kdir, {**keep_fm, **{up_renamed.get(k, k): v for k, v in drop_fm.items()}})
    if drop_built:
        _pg.save_file_builds(paths.internal, kdir, {**keep_built, **{up_renamed.get(k, k): v for k, v in drop_built.items()}})
    if drop_fo or keep_fo:                                     # 합친 json 은 열쇠가 옛 이름 그대로라 다시 적는다
        _pg.save_foreign(paths.internal, kdir, {**keep_fo, **{up_renamed.get(k, k): v for k, v in drop_fo.items()}})
    # 3) 처리 이력
    history = 0
    history_rows: dict = {}                                    # 옮긴 처리 이력 줄 {rowid: 지문} — 되살리면 돌려보낸다(열한 번째 써 보기 높음)
    dbp = paths.internal / "kafa.db"
    if dbp.exists() and ddir != kdir:
        with VoucherStore(dbp) as store:
            history = store.merge_client(ddir, kdir, history_rows)
    # 4) 조사표 속성 — keep 에 없는 항목만
    from kafa.config_loader import client_profile
    type_before = client_profile(keep, ctx.config_dir)
    out, defaults, profiles = _client_store()
    if drop in profiles:
        dp = profiles.pop(drop) or {}
        profiles[keep] = _merged_profile(dp, profiles.get(keep) or {}, keep)   # 짐작한 구분은 옮기지 않는다
        _save(out, profiles, defaults)
    # 5) 기본 정보 — keep 의 빈 칸만 drop 값으로(사업자번호 · 대표자 …). 수임 · 폐업 상태(LIFECYCLE)는 옮기지 않는다 — 남기는 쪽 그대로
    #    (여섯 번째 써 보기 중간: 없어지는 쪽의 '해지'가 확인 창에 나오지 않은 채 옮겨 와 '수임 중'에서 빠졌다)
    di = ci.get(drop)
    if di:
        ki = ci.get(keep)
        ci.save(keep, {**{k: v for k, v in di.items() if v and k not in ci.LIFECYCLE}, **{k: v for k, v in ki.items() if v}})
        ci.remove(drop)
    # 6) 카드 — 합치고 겹친 번호는 하나로(cards.py 가 저장할 때 다시 본다)
    cards = load_cards()
    moved_cards = 0
    if drop in cards:
        moved_cards = len(cards.get(drop) or [])
        cards[keep] = (cards.get(keep) or []) + cards.pop(drop)
        save_cards(cards)
    # 7) 계정과목 · 위하고 기초정보 · 바로가기 — keep 에 없을 때만 옮기고, 있으면 drop 것은 지운다
    if client_accounts.path_for(drop) != client_accounts.path_for(keep):   # 같은 파일을 가리키면('가상/치킨' ↔ '가상_치킨') 그대로 둔다
        client_accounts.rename(drop, keep)
        client_accounts.remove(drop)
    client_basics.rename(drop, keep)
    client_basics.remove(drop)
    from kafa.payroll import store as payroll_store
    if payroll_store.path_for(drop) != payroll_store.path_for(keep):
        payroll_store.merge(drop, keep)                        # 사원 · 맞추기 숫자 — keep 에 없는 것만 채움(겹치면 keep 것)
    if _client_dir_name(drop) != _client_dir_name(keep):
        try:                                                    # 대조표 기록 — 합친다(겹친 파일 이름은 따로 남긴다)
            from kafa.wehago_compare import move_client
            move_client(_paths(ctx).internal, _client_dir_name(drop), _client_dir_name(keep), merge=True)
        except Exception:  # noqa: BLE001
            pass
    wl = wehago_clients.load_links()
    if drop in wl:
        wl.setdefault(keep, wl[drop])
        wl.pop(drop)
        wehago_clients.write_links(wl)
    _move_client_traces(ctx, drop, keep, ddir, kdir, renamed)
    _set_removed(ctx, drop, True)                             # 이력만으로 drop 이름이 되살아나지 않게
    load_clients.cache_clear()
    renamed_before = _note_renamed(ctx, drop, keep, bizno=b, how="merge")   # 합친 이름으로 조사표를 넣으면 keep 으로 넣을지 묻는다 — 사업자번호는 없어진 쪽 것(없으면 비움)
    if undo is not None:                                      # 합치기를 되돌리면 이 기록도 합치기 전으로
        undo.record["renamed_before"] = renamed_before
    _assistant_follow(ctx, drop, keep)
    sched: dict = {}
    _schedule_follow(ctx, drop, keep, sched)                   # 예약 · 일정의 없어진 이름도 남기는 쪽으로(아홉 번째 써 보기 중간)
    if undo is not None and sched:                             # 되돌리면 바꾼 것만 합치기 전으로(반박 검토)
        undo.record["schedule"] = sched
    note = _type_change_note(type_before, client_profile(keep, ctx.config_dir))
    if up_files and ddir != kdir:                             # 합쳐 온 업로드본 — 목록 · 상세의 꼬리표 '○○에서 합쳐 옴'(열 번째 써 보기 중간)
        try:
            from kafa.jsonstore import load_json
            op = paths.internal / kdir / "_state" / UPLOAD_ORIGIN
            got = load_json(op, {}) or {}
            got = got if isinstance(got, dict) else {}
            for rel in up_files:
                to = up_renamed.get(rel, rel)
                if to.endswith(".xls") and to.count("/") == 1:
                    got[to] = {"from": drop}
            op.parent.mkdir(parents=True, exist_ok=True)
            op.write_text(json.dumps(dict(sorted(got.items())), ensure_ascii=False, indent=1), encoding="utf-8")
        except (OSError, ValueError, TypeError):
            pass
    if undo is not None:                                      # 되살릴 때 '옮긴 것'을 실제로 있던 것만 적게(여덟 번째 써 보기 낮음)
        undo.record["moved"] = {"inbox": inbox_n, "uploads": upload_n, "history": history, "cards": moved_cards}
        undo.record["uploads_moved"] = [{"from": rel, "to": up_renamed.get(rel, rel), **sig} for rel, sig in sorted(up_files.items())]
        undo.record["archive_moved"] = [{"from": rel, "to": arch_renamed.get(rel, rel), **sig} for rel, sig in sorted(arch_files.items())]
        undo.record["state_moved"] = st_rec
        undo.record["history_rows"] = {int(k): v for k, v in history_rows.items()}
        undo.record["history_up"] = {int(k): upstream["rows"][int(k)] for k in history_rows if int(k) in upstream["rows"]}
    filled = _merge_undo_finish(undo, keep)
    journal(False)
    # 되살리면 돌아오는 것 — 기록에 실제로 있는 것만(반박 검토 낮음: '이름 · 기본 정보 · 처리 기준 · 업로드본만'이라 해 계정과목 · 급여가 빠졌다)
    rec = undo.record if undo is not None else {}
    undo_back = ["이름 · 기본 정보 · 처리 기준", "계정과목" if any((rec.get("accounts") or {}).values()) else "",
                 f"보관함 원본 {n}개" if (n := sum(1 for m in rec.get("archive_moved") or [] if Path(str(m.get("from") or "")).suffix.lower() in DATA_EXT)) else "",
                 f"처리 이력 {len(rec['history_rows'])}건" if rec.get("history_rows") else "",
                 "급여" if any((rec.get("payroll") or {}).values()) else "", "예약 · 일정" if rec.get("schedule") else ""]
    return {"ok": True, "keep": keep, "drop": drop, "files": files, "inbox_files": inbox_n, "upload_files": upload_n,
            "history": history, "cards": moved_cards, "sheet_rows": sheet_rows, "undo_back": [x for x in undo_back if x],
            "archive_files": sum(1 for rel in arch_files if Path(rel).suffix.lower() in DATA_EXT),
            "filled": filled, "undo": bool(undo), **({"type_note": note} if note else {})}


def _merge_undo_record(ctx, drop: str, keep: str, ddir: str):
    """합치기 되돌릴 기록(_ClientTrash)을 합치기 전 값으로 만든다 — 휴지통에 적는 것은 폴더를 다 옮긴 뒤(_merge_undo_save).
    못 만들어도 합치기는 한다(None). 주민등록번호 값은 남기지 않는다(삭제와 같게) — 없어지는 쪽에 있었으면 lost 에 적고,
    남기는 쪽 빈 칸에 옮겨 왔으면 rrn_copied 만 적어 되돌릴 때 남기는 쪽에서 지운다(한 곳 번호가 다른 곳에 남지 않게)."""
    try:
        from kafa import client_accounts
        from kafa import client_info as ci
        from kafa.payroll import store as payroll_store
        _, _, profiles = _client_store()
        strip = lambda d: {k: v for k, v in (d or {}).items() if k != "ceo_rrn"}   # noqa: E731
        group = _ClientTrash(ctx, drop, ddir)
        pay = payroll_store.load(drop) if payroll_store.path_for(drop).exists() and payroll_store.path_for(drop) != payroll_store.path_for(keep) else {}
        has_rrn = lambda n: bool(str((ci.get(n) or {}).get("ceo_rrn") or "").strip())   # noqa: E731
        drop_rrn, keep_rrn = has_rrn(drop), has_rrn(keep)
        group.record.update({
            "clients": {drop: dict(profiles.get(drop) or {})}, "info": {drop: strip(ci.get(drop))},
            "accounts": {drop: client_accounts.load(drop) or {} if client_accounts.path_for(drop) != client_accounts.path_for(keep) else {}},
            "payroll": {drop: pay or {}}, "lost": ["대표자 주민등록번호"] if drop_rrn else [],
            "merged_into": keep, "rrn_copied": drop_rrn and not keep_rrn,
            "keep_before": {"clients": dict(profiles.get(keep) or {}), "info": strip(ci.get(keep))}})
        return group
    except Exception:  # noqa: BLE001 — 되돌릴 기록은 덤이다
        return None


def _merge_undo_save(group):
    """만든 되돌릴 기록을 휴지통에 적는다 — 못 적으면 None(합치기는 그대로)."""
    if group is None:
        return None
    try:
        group.save()
        return group
    except Exception:  # noqa: BLE001
        return None


def _merge_undo_finish(group, keep: str) -> list[str]:
    """합친 뒤 남긴 쪽에서 채워진 칸(사람이 읽는 이름)을 돌려주고, 되살릴 때 그 칸만 되돌리게 합친 뒤 값도 기록에 적는다."""
    from kafa import client_info as ci
    from kafa.client_info import LABEL as INFO_LABEL
    _, _, profiles = _client_store()
    before = (group.record.get("keep_before") if group else None) or {}
    pb, ib = before.get("clients") or {}, before.get("info") or {}
    pa = dict(profiles.get(keep) or {})
    ia = {k: v for k, v in (ci.get(keep) or {}).items() if k != "ceo_rrn"}
    out: list[str] = []
    for k, v in pa.items():
        if k in ("client_type_by",) or v in (None, "") or pb.get(k) == v:
            continue
        w = _MERGE_WORDS.get(k) or _FILL_WORD.get(k)
        if w and w not in out:
            out.append(w)
    for k, v in ia.items():
        if v in (None, "") or str(ib.get(k) or "") == str(v):
            continue
        w = INFO_LABEL.get(k, k)
        if w not in out:
            out.append(w)
    if group is not None and group.record.get("rrn_copied"):
        out.append(INFO_LABEL.get("ceo_rrn", "대표자 주민등록번호"))
        # 옮겨 온 번호는 값 대신 소금 친 해시만 — 되돌릴 때 그 번호가 그대로일 때만 지운다(합친 뒤 새로 적은 번호는 남긴다, 일곱 번째 써 보기 낮음 검토 뒤)
        group.record["rrn_copied_hash"] = _rrn_hash(str((ci.get(keep) or {}).get("ceo_rrn") or ""))
    if group is not None:
        try:
            group.record["keep_after"] = {"clients": pa, "info": ia}
            group.save()
        except Exception:  # noqa: BLE001
            pass
    return out


def _move_client_traces(ctx, drop: str, keep: str, ddir: str, kdir: str, renamed: dict | None = None) -> None:
    """합치기의 나머지 — 위하고 올림 표시(keep 표시가 이긴다) · 수임처가 보낸 답 · 대행사 조회 기록을 keep 이름으로."""
    from kafa.lookup import approvals as _ap
    _ap.move_client(_paths(ctx).internal, ddir, kdir)              # 승인번호도 합친 수임처로
    _follow_upload_gaps(_paths(ctx), ddir, kdir)                   # 지운 업로드본에서 빠진 건 · 휴지통의 그 업로드본
    from kafa.screen import reviewed_store
    try:   # 묶어 둔 '확정' 표시도 합친 이름으로(겹치면 남기는 쪽). ' (합침)'을 붙여 옮긴 파일은 그 이름으로(검토 뒤 고침)
        reviewed_store.move_prefix(_paths(ctx).internal, ddir, kdir, merge=True, renamed=renamed)
    except reviewed_store.StoreError:
        pass                                                       # 표시 파일을 못 읽으면 건드리지 않는다(지우지 않게)
    try:                                                           # 계정표로 거둔 확정 기록도 같은 길로(여덟 번째 써 보기 검토 뒤)
        _move_chart_records(ctx, ddir, kdir, renamed, merge=True)
    except OSError:
        pass
    _move_question_rows(_paths(ctx), ddir, kdir, renamed)          # AI 질문의 건 기록도 합친 이름으로
    from kafa.lookup.pg_auto import store_path
    from kafa.progress import load_marks
    paths = _paths(ctx)
    marks = load_marks(paths.internal)
    if any(drop in m for m in marks.values()):
        for m in marks.values():
            if drop in m:
                t = m.pop(drop)
                m.setdefault(keep, t)
        (paths.internal / "progress.json").write_text(json.dumps({k: v for k, v in marks.items() if v}, ensure_ascii=False, indent=1),
                                                    encoding="utf-8")
    from kafa.progress import load_mark_notes
    mnotes = load_mark_notes(paths.internal)                       # 끝 표시에 붙인 한 마디도 표시처럼(남기는 쪽 것이 이긴다 — 일곱 번째 써 보기 낮음 검토 뒤)
    if any(drop in m for m in mnotes.values() if isinstance(m, dict)):
        for m in mnotes.values():
            if isinstance(m, dict) and drop in m:
                m.setdefault(keep, m.pop(drop))
        (paths.internal / "progress_notes.json").write_text(json.dumps(mnotes, ensure_ascii=False, indent=1), encoding="utf-8")
    answers = _load_answers(ctx)
    if any(a.get("client") == drop for a in answers):
        for a in answers:
            if a.get("client") == drop:
                a["client"] = keep
        (paths.internal / ANSWERS_FILE).write_text(json.dumps({"answers": answers}, ensure_ascii=False, indent=1), encoding="utf-8")
    sp = store_path(paths.base)
    if sp.exists():
        try:
            data = json.loads(sp.read_text(encoding="utf-8"))
        except ValueError:
            data = {}
        moved = {}
        for k, v in data.items():
            if str(k).startswith(ddir + "/") and ddir != kdir:   # 폴더가 같으면 이미 keep 의 기록이다(지우지 않게)
                nk = kdir + str(k)[len(ddir):]
                if nk not in data:
                    moved[nk] = {**v, "client": keep} if isinstance(v, dict) and v.get("client") == drop else v
                continue
            moved[k] = v
        if moved != data:
            sp.write_text(json.dumps(moved, ensure_ascii=False, indent=1), encoding="utf-8")


def client_detail(ctx, name: str) -> dict:
    """수임처 관리 화면의 오른쪽 — 속성 · 카드(가린 번호) · 넣은 파일 수."""
    from kafa.clients import resolve_account_text
    from kafa.config_loader import client_profile, load_clients, using_client
    from kafa.lookup.cards import masked_list
    name = str(name or "").strip()
    load_clients.cache_clear()
    registered = {str(k) for k in (load_clients(ctx.config_dir).get("clients") or {})}
    folder = _paths(ctx).inbox / _client_dir_name(name)
    if not name or (name not in registered and not folder.is_dir() and not _known_elsewhere(ctx, name)):
        raise ActionError(f"'{name}' 수임처를 찾지 못했습니다 — 관리 › 수임처 목록에서 다시 골라 주세요."
                          if name else "수임처를 골라 주세요.")
    prof = client_profile(name, ctx.config_dir)
    meal = prof.get("meal_account")
    meal_name = ""
    if meal:
        with using_client(name):
            code, got = resolve_account_text(str(meal), ctx.config_dir)
        meal_name = got if code is not None else str(meal)
    paths = _paths(ctx)
    done_files = _done_inbox(ctx, paths)
    bad_files = failed_files(paths)
    from kafa import progress as pg
    current = pg.default_period()
    marked = {p for p, m in pg.load_marks(paths.internal).items() if m.get(name)}
    origin = _card_origins(ctx, folder.name)
    files = []
    for p in _waiting(folder):
        m = file_month(paths, p)
        files.append({"name": p.name, "mtime": datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d %H:%M"),   # 화면이 '12월 22일(화) 22:42'로(두 번째 써 보기 낮음)
                      "month": m, "nmonths": len(file_months(paths, p)), "period": count_month(m, current, marked),   # period = 그 파일을 세는 달(화면이 이 달로 보인다)
                      "later": bool(m and m > current),     # 이번 차례보다 뒤 달 파일 — 이번 달 일(업로드본)을 막지 않는다(네 번째 써 보기 중간)
                      "processed": f"{folder.name}/{p.name}" in done_files and f"{folder.name}/{p.name}" not in bad_files,
                      "from": origin.get(p.name, ""),                         # 개인카드 넣기 — 원래 넣은 이름(일곱 번째 써 보기 낮음)
                      "failed": bad_files.get(f"{folder.name}/{p.name}", "")})   # 읽지 못한 파일(네 번째 써 보기)
    from kafa.client_info import get as get_info
    from kafa.client_info import masked as mask_info
    from kafa.client_info import FIELDS as INFO_FIELDS
    from kafa.screen.cleanup import final_filing
    mine = next((c for c in clients_overview(ctx) if c["name"] == name), {})
    return {"name": name, "registered": name in registered, "surveyed": bool(mine.get("surveyed")), "info": mask_info(get_info(name)),
            "final": mine.get("final") or final_filing(get_info(name), (prof.get("client_type") or "corporate") == "corporate", config_dir=ctx.config_dir),
            "group": mine.get("group", []), "group_ceo": bool(mine.get("group_ceo")), "group_corp": bool(mine.get("group_corp")), "similar": mine.get("similar", []),
            "group_ended": mine.get("group_ended", []), "group_ended_why": mine.get("group_ended_why", {}),
            "group_same_biz": bool(mine.get("group_same_biz")),
            "info_fields": [[k, label, g] for k, label, g, _ in INFO_FIELDS],
            "prompt": str(prof.get("prompt") or ""), **_prompt_view(ctx, name, prof),
            "files": files, "sheet": _client_sheet_stats(ctx, name),
            "uploads": [u for u in list_uploads(ctx) if u["client"] == folder.name],
            "upload_gaps": [g for g in upload_gaps(ctx) if g["client"] == folder.name],
            "archived": _archived_by_month(paths, folder.name), "archived_names": _archived_names(paths, folder.name),
            "history": _client_history(paths, name),
            "client_type": prof.get("client_type") or "corporate",
            "type_by_name": prof.get("client_type_by") == "name",
            "has_employees": bool(prof.get("has_employees", True)), "employees_known": prof.get("has_employees_by") != "default",
            "note": str(prof.get("note") or ""),
            "meal_account": meal_name, "cargo_vehicle": bool(prof.get("cargo_vehicle")),
            "restaurant": bool(prof.get("restaurant")), "cards": masked_list(name),
            "pg_card": (pgc := _pg_client_counts(ctx, name))["lookup"], "pg_card_manual": pgc["manual"],
            "waiting": len(_waiting(folder)), "folder_missing": not folder.is_dir(),
            "vat_cycle": str(prof.get("vat_cycle") or ""), "vat_cycle_now": _vat_cycle_now(prof, ctx),
            "accounts": client_accounts_summary(ctx, name), "basics": _basics_summary(name),
            "bizno_bad": _bizno_bad((get_info(name) or {}).get("bizno", "")),
            "payroll": _payroll_summary(ctx, name)}


def _pg_card_rows(ctx, name: str) -> int:
    """카드번호로 조회할 수 있는 대행사 건 수 — 간편결제 건뿐인 곳에도 '카드가 필요합니다'라 했다(열 번째 써 보기 낮음)."""
    return _pg_client_counts(ctx, name)["lookup"]


def _pg_client_counts(ctx, name: str) -> dict:
    """그 수임처의 대행사 건 — 조회할 건(lookup) · 직접 찾을 건(manual, 승인번호가 없는 KCP 등) · 계정 고름(chosen). pg_results 와 같은 기준."""
    try:
        p = pg_results(ctx)
    except Exception:  # noqa: BLE001 — 못 세면 0(안내만 줄어든다)
        return {"lookup": 0, "manual": 0, "chosen": 0}
    who = {k: (g or {}).get("client") for k, g in (p.get("rows") or {}).items()}
    mine = lambda keys: sum(1 for k in keys if (who[k] == name if k in who else str(k).startswith(f"{name}/")))  # noqa: E731
    return {"lookup": mine(p.get("todo_open_keys") or []), "manual": mine(p.get("manual_open_keys") or []),
            "chosen": mine(p.get("chosen_keys") or [])}


def _payroll_summary(ctx, name: str) -> dict:
    from kafa.payroll import people, reconcile
    try:
        return {"people": people.people(name, ctx.config_dir), "accounts": people.salary_accounts(name, ctx.config_dir),
                "months": reconcile.months(name, ctx.config_dir)[:6]}
    except Exception:  # noqa: BLE001 — 파일이 깨져도 상세 화면은 열린다
        return {"people": [], "accounts": [], "months": [], "broken": True}


# ── 급여 — 사원별 급여 계정표 · 급여 맞추기(kafa/payroll/) ──

def _payroll_client(ctx, client: str) -> str:
    client = str(client or "").strip()
    if not client or client not in {c["name"] for c in clients_overview(ctx)}:
        raise ActionError("수임처를 찾지 못했습니다.")
    return client


def payroll_person_save(ctx, client: str, code, name="", account=None, note="", old_code=None, force=False) -> dict:
    from kafa.payroll.people import PayrollError, people, save_person
    client = _payroll_client(ctx, client)
    try:
        got = save_person(client, code, name, account, note, old_code=old_code, config_dir=ctx.config_dir, force=bool(force))
    except PayrollError as e:
        raise ActionError(str(e)) from None
    if got.get("ask_outside"):                         # 가져온 계정표에 없는 기본표 계정 — 저장 전에 묻는다(여섯 번째 써 보기 낮음)
        return {"ok": False, **got}
    return {"ok": True, **got, "people": people(client, ctx.config_dir)}


def payroll_person_remove(ctx, client: str, code) -> dict:
    from kafa.payroll.people import PayrollError, people, remove_person
    client = _payroll_client(ctx, client)
    try:
        if not remove_person(client, code):
            raise ActionError("그 사원을 찾지 못했습니다.")
    except PayrollError as e:
        raise ActionError(str(e)) from None
    return {"ok": True, "people": people(client, ctx.config_dir)}


def _recon_sources(ctx) -> list:
    from kafa.payroll.people import settings
    return [{"key": k, "label": v.get("label", k), "hint": v.get("hint", ""), "items": [[i, lab] for i, lab in (v.get("items") or {}).items()]}
            for k, v in (settings(ctx.config_dir).get("sources") or {}).items()]


def payroll_recon(ctx, client: str, month) -> dict:
    from kafa.payroll import reconcile
    from kafa.payroll.people import PayrollError
    client = _payroll_client(ctx, client)
    try:
        key = reconcile.month_key(month)
    except PayrollError as e:
        raise ActionError(str(e)) from None
    vals = reconcile.get_month(client, key)
    return {"client": client, "month": key, "values": vals, **reconcile.check(vals, ctx.config_dir),
            "sources": _recon_sources(ctx), "months": reconcile.months(client, ctx.config_dir)}


def payroll_journal_script(ctx) -> dict:
    """급여 2단계 — 위하고 일반전표 급여 전표 읽기 스크립트(설정을 넣은 것)."""
    from kafa.payroll.journal import JournalError, script
    try:
        return {"script": script(ctx.config_dir)}
    except JournalError as e:
        raise ActionError(str(e)) from None


def payroll_journal_read(ctx, client: str, month, text: str) -> dict:
    """붙여 넣은 일반전표 결과 → 급여 맞추기 '일반전표' 칸에 채울 값(저장은 화면의 '저장하고 맞춰 보기'). 값은 이 PC 에만."""
    from kafa.payroll import reconcile
    from kafa.payroll.journal import JournalError, read
    from kafa.payroll.people import PayrollError
    _payroll_client(ctx, client)
    try:
        key = reconcile.month_key(month) if month else ""
        return {"ok": True, **read(text, key, ctx.config_dir)}
    except (JournalError, PayrollError) as e:
        raise ActionError(str(e)) from None


def payroll_recon_save(ctx, client: str, month, values: dict) -> dict:
    from kafa.payroll import reconcile
    from kafa.payroll.people import PayrollError
    client = _payroll_client(ctx, client)
    try:
        got = reconcile.save_month(client, month, values or {}, ctx.config_dir)
    except PayrollError as e:
        raise ActionError(str(e)) from None
    return {"ok": True, "client": client, **got, "months": reconcile.months(client, ctx.config_dir)}


def payroll_recon_period(ctx, client: str, start, end) -> dict:
    from kafa.payroll import reconcile
    from kafa.payroll.people import PayrollError
    client = _payroll_client(ctx, client)
    try:
        return {"client": client, **reconcile.period(client, start, end, ctx.config_dir), "sources": _recon_sources(ctx),
                "period_sources": reconcile.period_sources(ctx.config_dir)}
    except PayrollError as e:
        raise ActionError(str(e)) from None


def payroll_period_save(ctx, client: str, start, end, values: dict) -> dict:
    from kafa.payroll import reconcile
    from kafa.payroll.people import PayrollError
    client = _payroll_client(ctx, client)
    try:
        got = reconcile.save_period(client, start, end, values or {}, ctx.config_dir)
    except PayrollError as e:
        raise ActionError(str(e)) from None
    return {"ok": True, "client": client, **got, "sources": _recon_sources(ctx),
            "period_sources": reconcile.period_sources(ctx.config_dir)}


PAYROLL_FOLDER = "7_급여전표"           # 수임처마다 — 4대보험 회사분 월말 전표 등(확인용 표)


def payroll_employer(ctx, client: str, start, end="") -> dict:
    """4대보험 회사분 월말 전표(G5) — start~end 달마다(고지(전체)를 넣은 달만) 보험마다 전표 하나를 만들어 확인용 엑셀로.
    한 달이라도 만들었으면 파일을 쓴다. 못 만든 달 · 보험은 이유와 함께 돌려준다(값은 이 PC 에만)."""
    from kafa.payroll import employer, reconcile, store
    from kafa.payroll.people import PayrollError
    client = _payroll_client(ctx, client)
    try:
        ms = employer.months_between(start, end or start)
    except PayrollError as e:
        raise ActionError(str(e)) from None
    have = store.load(client)["recon"]
    from kafa import client_basics
    trades = [{"code": v.get("code"), "name": v.get("name")} for v in (client_basics.get(client).get("일반") or [])]   # 공단 코드만 찾는다
    results, missing, failed = [], [], []
    for m in ms:
        if not (have.get(m) or {}).get("bill"):
            missing.append(m)
            continue
        try:
            r = employer.build(client, m, ctx.config_dir, trades)
        except PayrollError as e:
            failed.append({"month": m, "why": str(e)})
            continue
        (results if r["vouchers"] else failed).append(r if r["vouchers"] else
                                                      {"month": m, "why": employer.skipped_text(r["skipped"]) or "만들 전표가 없습니다",
                                                       "skipped": r["skipped"]})
    path = None
    if results:
        a, b = results[0]["month"], results[-1]["month"]
        name = f"4대보험회사분_{a}{'' if a == b else '~' + b}.xlsx"
        dest = _paths(ctx).base / PAYROLL_FOLDER / _client_dir_name(client) / name
        n = 2
        while dest.exists():                               # 같은 이름이 있으면 '_2' — 말없이 덮어썼다(네 번째 써 보기 낮음)
            dest = dest.with_name(f"{Path(name).stem}_{n}{Path(name).suffix}")
            n += 1
        path = employer.write_xlsx(results, dest)
    return {"ok": True, "client": client, "results": results, "missing": missing, "failed": failed,
            "file": str(path) if path else "", "file_name": path.name if path else "",
            "months": reconcile.months(client, ctx.config_dir)}


def _basics_summary(name: str) -> dict:
    from kafa import client_basics
    try:
        return client_basics.summary(name)
    except Exception:  # noqa: BLE001 — 파일이 깨져도 상세 화면은 열린다
        return {"일반": 0, "금융": 0, "카드": 0, "card_kinds": {}, "imported": {}, "general": [], "finance": []}


def _company_to_info(client: str, values: dict) -> dict:
    """위하고 회사등록 → 수임처 기본 정보. 빈 칸만 채운다 — 이미 있는 값과 다르면 바꾸지 않고 칸 이름만 돌려준다."""
    from kafa.client_info import LABEL, get, save
    from kafa.client_info import clean as clean_info
    vals, warn = clean_info(values)
    merged = dict(get(client))
    filled, differ = [], []
    for k, v in vals.items():
        if not merged.get(k):
            merged[k] = v
            filled.append(LABEL.get(k, k))
        elif re.sub(r"\W", "", str(merged[k])) != re.sub(r"\W", "", str(v)):
            differ.append(LABEL.get(k, k))
    if filled:
        save(client, merged)
    return {"filled": filled, "differ": differ, "warnings": warn}


def basics_import(ctx, name: str, files: list) -> dict:
    """위하고 기초정보 가져오기 — 거래처등록(일반 · 금융 · 카드) · 회사등록 · 계정과목 엑셀을 여러 개 한꺼번에(kafa/client_basics.py)."""
    from kafa import client_basics
    from kafa.lookup.cards import CardError
    name = str(name or "").strip()
    if not name:
        raise ActionError("수임처를 골라 주세요.")
    client_detail(ctx, name)                                   # 없는 수임처면 여기서 멈춘다
    if not files:
        raise ActionError("가져올 파일을 골라 주세요.")
    from kafa import client_accounts as _ca
    chart_before = _ca.load(name)                              # 계정과목이 들어 있어 바뀌면 앞 표를 휴지통에(아래, 바뀐 때만)
    before_ok = _ok_keys(ctx, name)
    tmps: list[tuple[str, Path]] = []
    try:
        for f in files[:20]:
            fname = Path(str((f or {}).get("filename") or "").replace("\\", "/")).name
            if Path(fname).suffix.lower() not in (".xlsx", ".xls", ".csv"):
                raise ActionError(f"'{fname}' — 엑셀(.xlsx · .xls) 또는 CSV 파일만 가져올 수 있습니다.")
            try:
                raw = base64.b64decode((f or {}).get("data") or "", validate=True)
            except (ValueError, TypeError) as e:
                raise ActionError(f"'{fname}' 파일을 읽지 못했습니다. 다시 넣어 주세요.") from e
            fd, tmp = tempfile.mkstemp(suffix=Path(fname).suffix.lower(), dir=str(_paths(ctx).internal))
            os.close(fd)
            Path(tmp).write_bytes(raw)
            tmps.append((fname, Path(tmp)))
        from kafa.client_info import KEYS
        from kafa.screen.wehago_clients import settings as wc_settings
        calias = {k: str(v) for k, v in ((wc_settings(ctx.config_dir).get("fields") or {}).items()) if str(v) in KEYS}
        try:
            report = client_basics.import_files(name, tmps, config_dir=ctx.config_dir, company_alias=calias,
                                                on_company=_company_to_info)
        except (client_basics.BasicsError, CardError) as e:
            raise ActionError(str(e)) from e
    finally:
        for _, t in tmps:
            try:
                t.unlink(missing_ok=True)
            except OSError:
                pass
    from kafa.config_loader import load_clients
    load_clients.cache_clear()
    out = {"ok": True, "report": report, "basics": _basics_summary(name)}
    if any(x.get("kind") == "계정과목" and not x.get("error") for x in report):
        _backup_chart(ctx, name, chart_before)                     # 계정표가 바뀐 때만 앞 표를 휴지통에(검토 후속)
        out = _with_changed(out, _unconfirm_broken(ctx, name, before_ok))   # 계정표를 바꾸는 길은 모두 — 거둔 확정 기록은 여기서 되살리거나 지운다
    return out


def _traces(ctx) -> set[str]:
    """처리 이력 · 지금 전표 검토에 이름이 남아 있는 수임처."""
    names: set[str] = set()
    db = _paths(ctx).internal / "kafa.db"
    if db.exists():
        from kafa.store.db import VoucherStore
        with VoucherStore(db) as store:
            names.update(store.client_ids())
    from kafa.desk import find_sheet, read_sheet
    sheet = find_sheet(_paths(ctx))
    if sheet is not None:
        try:
            names.update(str(r.get("client") or "") for r in read_sheet(sheet))
        except Exception:  # noqa: BLE001 — 전표 검토가 깨져도 목록은 그린다
            pass
    names.discard("")
    return names


def _dir_names(ctx) -> dict[str, str]:
    """{폴더 이름: 수임처 이름} — clients_overview 와 같은 모음(조사표 · 받은자료 폴더 · 기본 정보 · 처리 이력 · 전표 검토, 삭제한 곳 빼고)을
    목록을 만들지 않고. list_uploads 가 폴더 이름을 수임처 이름으로 보일 때."""
    from kafa.client_info import load_all as load_info
    from kafa.config_loader import load_clients
    paths = _paths(ctx)
    load_clients.cache_clear()
    registered = set(load_clients(ctx.config_dir).get("clients") or {})
    folders = {p.name for p in paths.inbox.iterdir() if p.is_dir()} if paths.inbox.is_dir() else set()
    out = {}
    for n in sorted(registered | folders | set(load_info()) | (_traces(ctx) - _removed_clients(ctx))):
        try:
            out[_client_dir_name(str(n))] = str(n)
        except ActionError:
            continue
    return out


def _removed_clients(ctx) -> set[str]:
    """프로그램에서 삭제한 수임처(kafa.db 의 삭제 기록). 처리 이력이 없으면(DB 없음) 되살아날 것도 없다."""
    db = _paths(ctx).internal / "kafa.db"
    if not db.exists():
        return set()
    from kafa.store.db import VoucherStore
    with VoucherStore(db) as store:
        return store.removed_clients()


def _set_removed(ctx, name: str, on: bool) -> None:
    from kafa.store.db import VoucherStore
    with VoucherStore(_paths(ctx).internal / "kafa.db") as store:
        (store.mark_removed if on else store.unmark_removed)(name)


# ── 수임처 계정과목 ──

def account_chart(ctx, client: str = "") -> dict:
    """계정과목 코드도움 — 기본 계정표(수임처를 주면 그 수임처 표를 겹친 것) 전체.
    계정마다 코드 · 이름 · 차변/대변 쪽 · 출처(기본 · 수임처 이름 · 수임처 표 · 직접 추가) · 처리 이력에서 쓴 건수."""
    from kafa import client_accounts
    from kafa.config_loader import _base_account_codes, load_account_codes, unusable_debit_codes, using_client
    client = str(client or "").strip()
    base = _base_account_codes(ctx.config_dir)
    base_aliases: dict[int, set[str]] = {}
    for n, c in base.items():
        base_aliases.setdefault(c, set()).add(n.replace(" ", ""))
    with using_client(client):
        from kafa.config_loader import load_credit_side_codes
        mapping, credit = load_account_codes(ctx.config_dir), load_credit_side_codes(ctx.config_dir)   # 차대 칸은 실제 차대구분대로(인출금 · 가수금도 '대변' — 검토 후속)
    names: dict[int, str] = {}
    for n, c in mapping.items():
        names[c] = n                                   # 뒤에 온 이름(수임처 이름)이 이긴다 — 전표 검토 목록과 같은 셈
    chart = client_accounts.load(client) if client else None
    custom = set((chart or {}).get("custom", {}).values())
    imported = (chart or {}).get("accounts", {})
    usage = {}
    db = _paths(ctx).internal / "kafa.db"
    if db.exists():
        from kafa.store.db import VoucherStore
        with VoucherStore(db) as store:
            usage = store.account_usage(client or None)
    base_name = {}
    for n, c in base.items():
        base_name.setdefault(c, n)                     # 기본 계정표의 대표 이름(처음 나온 것)
    base_by_bare = _base_by_bare(base)
    rows = []
    for code, name in sorted(names.items()):
        if code in custom:
            source = "직접 추가"
        elif code in imported and code not in base_aliases and _moved_from(imported[code], code, base_by_bare) is not None \
                and _moved_from(imported[code], code, base_by_bare) not in names:
            source = "코드가 다름"                       # 기본표의 같은 이름 계정이 이 수임처에서는 다른 코드(잡비 848 → 856 — 세 번째 써 보기 중간)
        elif code in imported and code not in base_aliases:
            source = "수임처 표"
        elif code in imported and imported[code].replace(" ", "") not in base_aliases[code]:
            source = "수임처 이름"
        elif imported and code not in imported and code in base_aliases:
            source = "수임처 표에 없음"                  # 기본에는 있는데 가져온 수임처 표에는 없다(2026-12-20 사용자: 기본과 다른 것을 보이게)
        else:
            source = "기본"
        row = {"code": code, "name": name, "side": "대변" if code in credit else "차변", "source": source, "used": usage.get(code, 0)}
        if source == "수임처 이름":
            row["base_name"] = base_name.get(code, "")
        if source == "코드가 다름":
            row["base_code"] = _moved_from(imported[code], code, base_by_bare)
        if source == "직접 추가":                       # 기본(또는 가져온 표)의 같은 코드를 가린 줄 — '기본: (제)외주가공비 대신'(다섯 번째 써 보기 낮음)
            over = imported.get(code) or base_name.get(code) or ""
            if over and over.replace(" ", "") != name.replace(" ", ""):
                row["base_name"] = over
        rows.append(row)
    return {"client": client, "has_chart": chart is not None, "rows": rows}


# ── 이번 달 진행(홈) ──

def progress(ctx, period: str = "") -> dict:
    """수임처별 그 달의 단계(자료 → 전표 검토 → 업로드본 → 위하고 올림)와 다가오는 신고 기한. 해지한 수임처는 뺀다."""
    from kafa import progress as pg
    from kafa.screen.server import sheet_state
    paths = _paths(ctx)
    current = pg.default_period()
    period = str(period or "").strip() or current
    try:
        rows = sheet_state(ctx)["rows"]                    # 고칠 곳(업로드본을 막는 값)까지 본 행
    except Exception:  # noqa: BLE001 — 전표 검토가 깨져도 진행표는 그린다
        rows = []
    sheet_by: dict[str, list] = {}
    sheet_months: set[tuple] = set()                      # (수임처, 달) — 전표 검토에 행이 있는 달
    sheet_files = ({str(r.get("file") or "") for r in rows} | processed_files(paths)) - changed_files(paths) - hidden_files(paths)   # 처리한 파일 — '처리 전'으로 세지 않는다(덮어 넣은 것은 뺀다)
    periods = {current, period}
    other_left: dict[tuple, list] = {}                    # (수임처, 다른 달) → [전표 검토 건, 계정 없음] — 홈 '다른 달: 가나상사 12월분 검토 3건'(여덟 번째 써 보기 낮음)
    for r in rows:
        p = str(r.get("date") or "")[:7]
        periods.add(p)
        sheet_months.add((str(r.get("client") or ""), p))
        if p == period:
            sheet_by.setdefault(str(r.get("client") or ""), []).append(r)
        elif p and not r.get("exclude"):                    # 지난 달도 — 보드 카드의 'N월분 3건 남음'(열 번째 써 보기 낮음). '끝' 표시한 달은 내보낼 때 뺀다
            k = (str(r.get("client") or ""), p)
            got = other_left.setdefault(k, [0, 0, [], []])
            got[0] += 1
            got[1] += 0 if r.get("chosen") else 1
            # 화면이 확정 표시와 맞춰 남은 건을 센다(보드 카드와 같은 sheet_reco · sheet_blank 꼴) — 전체 건수만 보였다(아홉 번째 써 보기 낮음)
            got[2 if r.get("chosen") else 3].append([str(r.get("key") or ""), f"{r.get('date') or ''}|{r.get('total') or ''}", _held_fp(r)])
    uploads: dict[str, int] = {}
    uploads_done: dict[str, int] = {}                     # 그 달 업로드본 중 '올렸음' 표시한 파일(일곱 번째 써 보기 높음)
    upload_months: set[tuple] = set()                     # (수임처 폴더, 달)
    upload_blank: dict[str, int] = {}                      # 그 달 업로드본의 계정 빈 건 — 끝난 카드에도 보이게(세 번째 써 보기 낮음)
    upload_blank_left: dict[str, int] = {}
    upload_foreign: dict[str, list] = {}                   # 그 달 '○○에서 합쳐 옴 — 올리지 마세요' 업로드본의 원래 수임처
    for u in list_uploads(ctx):
        periods.add(u["period"])
        if u.get("foreign"):                              # 합쳐 왔다가 돌려보내지 못한 남의 업로드본 — 올릴 것으로 세지 않는다(열 번째 써 보기 높음)
            if u["period"] == period:
                upload_foreign.setdefault(u["client"], []).append(u["foreign"])
            continue
        upload_months.add((u["client"], u["period"]))
        if u["period"] == period:
            uploads[u["client"]] = uploads.get(u["client"], 0) + 1
            uploads_done[u["client"]] = uploads_done.get(u["client"], 0) + (1 if u.get("marked") else 0)
            upload_blank[u["client"]] = upload_blank.get(u["client"], 0) + int(u.get("blank") or 0)
            if not u.get("marked"):                       # 아직 올리지 않은 파일의 빈 건만 따로(열 번째 써 보기 중간: 다른 파일의 빈 건을 물었다)
                upload_blank_left[u["client"]] = upload_blank_left.get(u["client"], 0) + int(u.get("blank") or 0)
    gaps = {g["client"]: g for g in upload_gaps(ctx) if g["period"] == period}   # 지운 업로드본에서 빠진 건(다섯 번째 써 보기 높음)
    db = paths.internal / "kafa.db"
    counts: dict[str, dict] = {}                          # 달 → {수임처: 처리한 전표 수}

    def processed_in(p: str) -> dict:
        if p not in counts:
            counts[p] = {}
            if db.exists():
                from kafa.store.db import VoucherStore
                with VoucherStore(db) as store:
                    counts[p] = store.period_counts(p)
        return counts[p]
    processed = processed_in(period)
    if db.exists():
        from kafa.store.db import VoucherStore
        with VoucherStore(db) as store:
            periods.update(store.periods())
    all_marks = pg.load_marks(paths.internal)
    mark_notes = pg.load_mark_notes(paths.internal)
    marks = all_marks.get(period, {})
    from kafa.config_loader import client_profile

    def _first_record(name: str, folder: str) -> str | None:
        """그 수임처의 kafa 첫 기록 달 — 위하고 올림 표시 · 전표 검토 · 업로드본(모든 달에서). 없으면 None."""
        # 위하고 올림 표시는 넣지 않는다 — '위하고에서 끝냄'으로 쓰기 전 달을 표시하면 첫 기록이 앞당겨져 그 뒤 달이 '자료 없음'으로 돌아갔다(검토 후속)
        ps = [p for (c, p) in sheet_months if c == name] + [p for (c, p) in upload_months if c == folder]
        ps = [p for p in ps if re.fullmatch(r"\d{4}-\d{2}", str(p))]
        return min(ps) if ps else None

    def month_state(name: str, folder: str, p: str, waiting: int) -> str:
        """그 달 카드 자료가 어디까지 왔나 — 끝(위하고 올림 표시) · 진행 중 · 없음 · 나오기 전(아직 처리 차례가 아닌 앞 달)."""
        if all_marks.get(p, {}).get(name):
            return "done"
        # 자료를 넣었거나 처리한 달은 다음 달이라도 '진행 중'(열 번째 써 보기 중간: 12월분 3건이 남았는데 '아직 안 나옴'이었다)
        if (name, p) in sheet_months or (folder, p) in upload_months or waiting \
                or processed_in(p).get(name):
            return "doing"
        if p > current:
            return "future"
        return "none"
    def waiting_by_month(folder: str) -> dict[str, int]:
        """그 수임처의 처리 전 파일을 파일의 거래 달로 센다(2026-12-16 사용성 점검 H6 — 전에는 늘 '이번 차례' 달로 셌다).
        거래 달을 모르는 파일은 이번 차례 달로."""
        got: dict[str, int] = {}
        xl = readable.setdefault(folder, {})
        done = {p for p, m in all_marks.items() if m.get(name_of.get(folder, folder))}
        for f in _waiting(paths.inbox / folder):
            if f"{folder}/{f.name}" in bad_files:              # 읽지 못한 파일은 '처리 전'이 아니라 따로 — 그 달에(다섯 번째 써 보기 · 검토 후속)
                um = count_month(file_month(paths, f), current, done)
                unread[(folder, um)] = unread.get((folder, um), 0) + 1
                periods.add(um)
                continue
            if f"{folder}/{f.name}" in sheet_files:
                continue
            own = file_month(paths, f)
            m = count_month(own, current, done)
            got[m] = got.get(m, 0) + 1
            if own and own != m:                               # 다른 달 거래 파일이 이 달에 보인다 — 글에 '(12월분 1개 포함)'(여섯 번째 써 보기 중간)
                lm = late_in.setdefault((folder, m), {})
                lm[own] = lm.get(own, 0) + 1
            else:                                              # 이 달 거래 파일 — 칸(단계)은 이것으로 정한다(아홉 번째 써 보기 중간)
                own_n[(folder, m)] = own_n.get((folder, m), 0) + 1
                if f.suffix.lower() == ".xlsx":
                    own_xl[(folder, m)] = own_xl.get((folder, m), 0) + 1
            if f.suffix.lower() == ".xlsx":
                xl[m] = xl.get(m, 0) + 1
            periods.add(m)
        return got
    readable: dict[str, dict] = {}                        # 처리하기가 읽을 수 있는 파일(.xlsx)만 — 달마다
    late_in: dict[tuple, dict] = {}                       # (수임처 폴더, 보이는 달) → {파일의 거래 달: 수}
    # (수임처 폴더, 보이는 달) → 그 달 거래 파일 수. 다른 달 파일(다음 달 · 끝낸 달)은 칸을 바꾸지 않고 카드 배지로만
    # (아홉 번째 써 보기 중간: 12월 파일을 넣자 11월분 '업로드 대기'가 '처리 전'으로 옮겨 가고 [위하고에 올렸어요]가 사라졌다)
    own_n: dict[tuple, int] = {}
    own_xl: dict[tuple, int] = {}
    bad_files = failed_files(paths)
    unread: dict[str, int] = {}
    out = []
    behind: dict[str, set] = {}                           # 지난 달 → 덜 끝난 수임처(전표 검토 · 업로드본 · 처리 전 파일이 남음)
    behind_why: dict[tuple, str] = {}
    overview = clients_overview(ctx)
    name_of = {_client_dir_name(c["name"]): c["name"] for c in overview}
    # 끝으로 표시한 달에 그 뒤 들어온 처리 전 파일 — 그 달은 다시 할 일이다(열한 번째 써 보기 높음: 보드 · 진행표 · 부가세 줄이 '끝'으로
    # 남아 새 거래를 놓칠 뻔했다). 달 표시 · 업로드본마다의 '올렸음'은 그대로 두고(처리하면 release_marks_for_new_rows 가 푼다) 셈에서만 뺀다
    reopened = _reopened_months(paths, overview, all_marks, sheet_files, bad_files)
    if reopened:
        all_marks = {p: {n: t for n, t in (m or {}).items() if p not in reopened.get(n, set())} for p, m in all_marks.items()}
        marks = all_marks.get(period, {})
    for c in overview:
        end = ""                                          # 해지 일자의 달 — 그 달까지는 보드 · 부가세에 남긴다(네 번째 써 보기 중간: 11.30 해지가 11월분에서 빠졌다)
        end_guessed = False
        name, folder = c["name"], _client_dir_name(c["name"])
        if c.get("engaged") == "해지":
            end = str(c.get("terminated_on") or "")[:7]
            if not re.fullmatch(r"\d{4}-\d{2}", end):
                # 해지 일자가 없으면 올해 말까지 — 상세의 '올해 해지로 봤습니다'와 같게(열한 번째 써 보기 높음: 보드에서 통째로 빠졌다)
                end, end_guessed = f"{datetime.now().year}-12", True
            # 해지한 뒤 달이라도 그 달에 올리지 않은 업로드본 · 전표 검토 건이 남았으면 보드에 남긴다 — 해지한 곳을 남기고 합치면
            # 합쳐 온 업로드본이 홈에서 사라졌다(열한 번째 써 보기 높음). 다 올리면 빠진다
            if end < period and not (uploads.get(folder, 0) > uploads_done.get(folder, 0) or sheet_by.get(name)):
                continue
        mine = sheet_by.get(name, [])
        pick = sum(1 for r in mine if not r.get("chosen") and not r.get("exclude"))
        # 추천이 채워진 건(키 · 지문) — 화면이 이 PC 의 '확정' 표시와 맞춰 전표 검토와 같은 '남은 건'을 센다(두 번째 써 보기 낮음)
        # 셋째 값은 지운 전표 검토의 묶어 둔 '확정' 표시와 맞출 모양(_held_fp) — 홈도 전표 검토와 같은 셈(검토 후속)
        reco = [[str(r.get("key") or ""), f"{r.get('date') or ''}|{r.get('total') or ''}", _held_fp(r)] for r in mine if r.get("chosen") and not r.get("exclude")]
        # 계정이 빈 건(키 · 지문) — '계정 비워 두고 확정'한 건은 화면이 남은 일에서 빼고 따로 센다(네 번째 써 보기 중간: 화면마다 달랐다)
        blank = [[str(r.get("key") or ""), f"{r.get('date') or ''}|{r.get('total') or ''}", _held_fp(r)] for r in mine if not r.get("chosen") and not r.get("exclude")]
        problems = sum(1 for r in mine if r.get("problem"))
        wm = waiting_by_month(folder)
        waiting = wm.get(period, 0)
        for p in {m for m in wm if m < current} | {p for (n, p) in sheet_months if n == name and p < current} \
                | {p for (f, p) in upload_months if f == folder and p < current} | {m for (f, m) in unread if f == folder and m < current}:
            if not all_marks.get(p, {}).get(name):
                behind.setdefault(p, set()).add(name)
                # 무엇이 남았나 한 가지(세 번째 써 보기 — 카드가 '전표 검토 · 업로드본 · 처리 전 파일이 남았거나'로 뭉뚱그렸다)
                behind_why[(p, name)] = ("읽지 못한 파일 — 다시 받아 넣기" if unread.get((folder, p)) else "넣은 파일 처리 전" if wm.get(p)
                                         else "전표 검토 남음" if (name, p) in sheet_months
                                         else "업로드본 있음 — 위하고에 올렸음 표시 안 함")
        kafa_work = bool(mine or uploads.get(folder, 0) or processed.get(name, 0) or (name, period) in sheet_months
                         or (folder, period) in upload_months)
        stage, label = pg.stage_of(waiting=own_n.get((folder, period), 0), sheet_rows=len(mine), sheet_pick=pick,
                                   uploads=uploads.get(folder, 0), processed=processed.get(name, 0),
                                   marked=marks.get(name, ""), problems=problems, uploads_done=uploads_done.get(folder, 0),
                                   readable=own_xl.get((folder, period), 0), unreadable=unread.get((folder, period), 0),
                                   kafa_work=kafa_work)
        if stage == "none" and waiting:                   # 다른 달 파일뿐이고 이 달에 다른 일이 없으면 '처리 전'으로 — 어디에도 안 보이지 않게(3차 검토)
            stage, label = pg.stage_of(waiting=waiting, sheet_rows=0, sheet_pick=0, uploads=0, processed=0, marked="",
                                       readable=readable.get(folder, {}).get(period, 0), kafa_work=kafa_work)
        if period in reopened.get(name, set()) and stage == "received":   # 끝 표시를 했던 달 — 왜 처리 전으로 돌아왔는지
            label = f"{label} · 끝으로 표시한 뒤 새 파일이 들어왔습니다"
        late = late_in.get((folder, period)) or {}
        if stage == "received" and late and waiting and label.startswith("자료 "):
            label = f"자료 {waiting}개 받음({' · '.join(f'{int(m[5:])}월분 {n}개' for m, n in sorted(late.items()))} 포함)"
        note = pg.mark_note(mark_notes, all_marks, period, name) if stage == "done" else ""
        if note:
            label = f"{label} · {note}"
        # 대조표에서 위하고가 이미 채운 줄은 빈 건에서 뺀다(열한 번째 써 보기 중간: 위하고에서 채운 줄까지 '계정 빈 2건')
        filled_b = _wehago_filled(ctx, folder, period) if upload_blank.get(folder) else 0
        if stage == "done" and upload_blank.get(folder) and upload_blank[folder] - filled_b > 0:
            label = f"{label} · 계정 빈 {upload_blank[folder] - filled_b}건은 위하고에서 채우세요"   # 문장이 끊겼다(열 번째 써 보기 낮음)
        elif stage == "upload" and upload_blank.get(folder):     # 올리기 전에도 계정 빈 건을 보인다(네 번째 써 보기 중간 — 마감 카드에만 있었다)
            left_b = upload_blank_left.get(folder, 0)
            done_b = max(0, upload_blank[folder] - left_b - filled_b)
            # 올릴 파일의 빈 건과 이미 올린 파일의 빈 건을 나눠 적는다(열 번째 써 보기 중간)
            label = f"{label}" + (f" · 계정 빈 {left_b}건" if left_b else "") + (f" · 올린 파일에 계정 빈 {done_b}건 — 위하고에서 채우세요" if done_b else "")
        foreign_up = upload_foreign.get(folder) or []
        foreign_txt = (f"{' · '.join(dict.fromkeys(foreign_up))}에서 합쳐 온 업로드본 {len(foreign_up)}개 — 올리지 마세요" if foreign_up else "")
        if end_guessed:
            label = f"{label} · 해지(해지 일자 없음) — 올해 말까지 보드에 둡니다"
        elif end:
            # 해지 일자를 날로 — 이미 지난 날인데 '해지 예정(12월까지)'이라 했다(아홉 번째 써 보기 중간)
            on = str(c.get("terminated_on") or "")[:10]
            past = bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", on)) and on <= datetime.now().date().isoformat()
            day = f"{int(on[5:7])}월 {int(on[8:10])}일" if re.fullmatch(r"\d{4}-\d{2}-\d{2}", on) else f"{int(end[5:])}월"
            word = f"해지({day})" if past else f"해지 예정({day})"
            label = f"{label} · {word} — 마지막 달" if end == period else f"{label} · {word} — {int(end[5:])}월분까지 처리"
        cycle, auto = pg.vat_cycle(client_profile(name, ctx.config_dir), ctx.config_dir)
        vat = pg.next_vat(cycle, config_dir=ctx.config_dir)
        if vat:
            months = [{"period": p, "state": month_state(name, folder, p, own_n.get((folder, p), 0) if p == current else wm.get(p, 0)),
                       # 그 달 kafa 기록(전표 검토 · 업로드본 · 처리)이 있나 — 끝낸 달이 '위하고에 올림'인지 '위하고에서 처리(직접 표시)'인지(세 번째 써 보기 낮음)
                       "kafa": bool((name, p) in sheet_months or (folder, p) in upload_months or processed_in(p).get(name)),
                       "uploads": (folder, p) in upload_months}      # 그 달 업로드본이 있나 — 끝 표시 풀기 창의 '올렸음' 문장(열 번째 써 보기 낮음)
                      for p in vat["months"]]
            # kafa 를 쓰기 전 달 — 그 수임처의 첫 기록(진행 · 끝)보다 앞선 '없음'은 '확인 안 함'(덜 끝남으로 세지 않는다 — 전체 써 보기:
            # 위하고에서 이미 끝낸 7~10월이 신고일까지 '덜 끝남'으로 남았다)
            first = _first_record(name, folder)                 # 그 수임처의 kafa 첫 기록(이 신고 기간 밖까지 — 검토 후속)
            # 처리 전 파일의 달도 첫 기록으로, 아무 기록이 없는 새 수임처는 이번 차례 달부터 — 앞선 달을 '덜 끝남'으로 세지 않는다
            # (세 번째 써 보기 중간: 새로 넣은 수임처의 지난 달이 모두 덜 끝남으로 세어 급한 것 · 보드 · 부가세 줄이 달랐다)
            seen = [x for x in [first, *wm, *(m for (f, m) in unread if f == folder),
                                *(p for p in vat["months"] if p <= current and processed_in(p).get(name))]   # 처리 이력이 있는 달(업로드본을 지운 곳도 — 검토 후속)
                    if x and re.fullmatch(r"\d{4}-\d{2}", str(x))]
            marked = sorted(p for p, m in all_marks.items() if (m or {}).get(name) and re.fullmatch(r"\d{4}-\d{2}", str(p)))
            first = min(seen) if seen else (marked[0] if marked else current)   # 기록이 표시뿐이면 가장 앞 표시부터(그 뒤 빈 달은 '덜 끝남' — 검토 후속)
            for m in months:
                if first and m["state"] == "none" and m["period"] < first:
                    m["state"], m["skip_why"] = "skip", "before"
                if end and m["period"] > end and m["state"] in ("none", "future"):   # 해지한 뒤 달은 우리 일이 아니다
                    m["state"], m["skip_why"] = "skip", "after"
            # 차례가 아닌 달(이번 차례 뒤)은 자료를 미리 넣었어도 '덜 끝남'에 세지 않는다 — 미리 받았는지에 따라 셈이 달라졌다(열한 번째 써 보기 낮음)
            vat = {**vat, "cycle": cycle, "auto": auto, "months": months,
                   "left": sum(1 for m in months if m["state"] in ("none", "doing") and m["period"] <= current),
                   "future": sum(1 for m in months if m["state"] == "future"),
                   "early": sum(1 for m in months if m["state"] == "doing" and m["period"] > current)}
        # 다른 달에 남은 일 — 처리 전 파일(그 달로 세는 것)과 전표 검토 남은 건. 보드 카드 배지 'N월분 3건 남음' · 'N월분 새 파일 1개 — 처리 전',
        # 누르면 그 달 보드로(열 번째 써 보기 낮음: 처리 전후 · 지난 달 · 다음 달에 따라 배지가 보였다 안 보였다 했다). '끝' 표시한 달은 빼고
        other_work = []
        for p in sorted({m for m in wm if m != period} | {q for (n, q) in other_left if n == name and q != period}):
            if (all_marks.get(p) or {}).get(name):
                continue
            n = other_left.get((name, p)) or [0, 0, [], []]
            other_work.append({"period": p, "files": wm.get(p, 0), "rows": n[0], "sheet_pick": n[1], "sheet_reco": n[2], "sheet_blank": n[3]})
        out.append({"client": name, "stage": stage, "label": label, "waiting": waiting, "sheet_rows": len(mine), "other_work": other_work,
                    "waiting_late": dict(sorted(late.items())) if waiting else {},   # 다른 달 거래 파일 {거래 달: 수} — 카드 '10월분 새 파일 1개'(일곱 번째 써 보기 낮음)
                    "waiting_own": own_n.get((folder, period), 0),       # 이 달 거래 파일 — 칸은 이것으로(아홉 번째 써 보기 중간)
                    "sheet_pick": pick, "sheet_reco": reco, "sheet_blank": blank, "problems": problems, "uploads": uploads.get(folder, 0),
                    "uploads_done": uploads_done.get(folder, 0), "foreign_uploads": foreign_txt,
                    "processed": processed.get(name, 0), "marked": marks.get(name, ""), "vat": vat, "ending": end,
                    "reopened": sorted(reopened.get(name, set())),   # 끝 표시 뒤 새 파일이 들어온 달(열한 번째 써 보기 높음)
                    "upload_gap": ({k: gaps[folder][k] for k in ("files", "rows", "total")}
                                   if folder in gaps and not marks.get(name) else None),
                    "payroll": _payroll_month(ctx, name, period)})
    out.sort(key=lambda x: (pg.STAGE_ORDER.index(x["stage"]), x["client"]))
    # 다가오는 부가세 신고마다 덜 끝난 수임처 수(나오기 전 달은 빼고 센다)
    vat_due: dict[tuple, dict] = {}
    quiet_periods: set[str] = set()
    for c in out:
        v = c["vat"]
        if not v:
            continue
        # 이번 부가세 신고에 들어가는 달(이미 나온 달)은 '처리할 달' 목록에 늘 — 지난 달을 고를 길이 없었다(두 번째 써 보기 낮음).
        # 다만 모든 수임처에서 kafa 를 쓰기 전 달(확인 안 함)이면 '더 앞 달'로 묶는다 — 첫 수임처를 넣자마자 지난 넉 달이 생겼다(여덟 번째 써 보기 낮음)
        for m in v["months"]:
            if m["state"] != "future" and m["period"] <= current:
                (periods if m["state"] != "skip" else quiet_periods).add(m["period"])
        g = vat_due.setdefault((v["due"], v["name"]), {"name": v["name"], "due": v["due"], "days": v["days"],
                                                       "clients": 0, "unfinished": 0, "future": 0, "future_only": 0,
                                                       "skip_months": [], "skip_kinds": [], "skip_by": {}, "future_months": [],
                                                       "future_only_names": []})
        g["clients"] += 1
        g["unfinished"] += 1 if v["left"] else 0
        g["future"] += 1 if v["future"] or v.get("early") else 0
        # 무엇으로 셌는지 — 나온 달만 세고 확인 안 함(kafa 쓰기 전) 달은 뺀다 · 나온 달은 다 끝나고 안 나온 달만 남은 곳(아홉 번째 써 보기 낮음)
        later = v["future"] or v.get("early")
        g["future_only"] += 1 if later and not v["left"] else 0
        if later and not v["left"]:                         # 어느 곳인지(열 번째 써 보기 중간: '1곳은 12월분만'이 어디인지 몰랐다)
            g.setdefault("future_only_names", []).append(c["client"])
            if v.get("early"):                              # 다음 달 자료를 미리 넣은 곳 — '(미리 넣은 자료 검토 중)'
                g.setdefault("early_names", []).append(c["client"])
        # 확인 안 함 달은 수임처마다 다르다(kafa 쓰기 전 · 해지 뒤) — 여러 곳을 합친 달을 모두의 것처럼 적었다(반박 검토 뒤 낮음).
        # 달 목록은 그 신고에 수임처가 한 곳일 때만, 여러 곳이면 까닭만(skip_kinds)
        mine = sorted(m["period"] for m in v["months"] if m["state"] == "skip")
        if mine:
            g["skip_by"][c["client"]] = mine
        g["skip_kinds"] = sorted(set(g["skip_kinds"]) | {m.get("skip_why", "before") for m in v["months"] if m["state"] == "skip"},
                                 key=["before", "after"].index)
        g["skip_months"] = mine if g["clients"] == 1 else []
        # 한 곳이면 달마다 까닭도 — 쓰기 전 · 해지 뒤가 함께면 모두 'kafa 쓰기 전'이라 했다(반박 검토)
        g["skip_split"] = ({w: [m["period"] for m in v["months"] if m["state"] == "skip" and m.get("skip_why", "before") == w]
                            for w in ("before", "after")} if g["clients"] == 1 else {})
        g["future_months"] = sorted(set(g["future_months"]) | {m["period"] for m in v["months"]
                                                               if m["state"] == "future" or (m["state"] == "doing" and m["period"] > current)})
    return {"period": period, "current": current, "sheet_months": len({p for _n, p in sheet_months}),   # 전표 검토가 몇 달에 걸쳤나 — 홈 '(모든 달)' 표시(다섯 번째 써 보기)
            "vat": sorted(vat_due.values(), key=lambda g: (g["due"], g["name"])),
            "periods": sorted((p for p in periods if len(p) == 7 and p[4] == "-"), reverse=True)[:12],
            "older": sorted((p for p in quiet_periods - periods if len(p) == 7 and p[4] == "-"), reverse=True),
            "clients": out, "deadlines": pg.upcoming(config_dir=ctx.config_dir),
            # 지금 보는 달 밖(이번 차례 · 앞 달)의 전표 검토에 남은 건 — 넣고 처리한 다른 달 일이 홈에 보이지 않았다(여덟 번째 써 보기 낮음)
            "other_months": [{"client": c, "period": p, "rows": n[0], "pick": n[1], "sheet_pick": n[1], "sheet_reco": n[2], "sheet_blank": n[3]}
                             for (c, p), n in sorted(other_left.items(), key=lambda x: (x[0][1], x[0][0]))
                             if c in {x["client"] for x in out} and not (all_marks.get(p) or {}).get(c)],
            "behind": [{"period": p, "clients": sorted(n), "why": {c: behind_why.get((p, c), "") for c in n}}
                       for p, n in sorted(behind.items(), reverse=True)]}


def _reopened_months(paths, overview, all_marks: dict, sheet_files: set, bad_files) -> dict[str, set]:
    """{수임처: 끝 표시 뒤 처리 전 파일이 들어온 달} — 파일의 거래 달이 끝 표시한 달이고, 파일이 표시한 때(분)보다 뒤에 놓인 것.
    표시하기 전부터 있던 파일(위하고에서 직접 끝낸 달 등)은 그대로 '끝'."""
    out: dict[str, set] = {}
    for c in overview:
        name = c["name"]
        stamps = {p: str(m.get(name) or "") for p, m in all_marks.items() if (m or {}).get(name)}
        if not stamps:
            continue
        folder = _client_dir_name(name)
        for f in _waiting(paths.inbox / folder):
            key = f"{folder}/{f.name}"
            if key in sheet_files or key in bad_files:
                continue
            own = file_month(paths, f)
            stamp = stamps.get(own)
            if not stamp:
                continue
            try:
                at = datetime.fromtimestamp(f.stat().st_mtime).strftime("%Y-%m-%d %H:%M")
            except OSError:
                continue
            if at > stamp[:16]:
                out.setdefault(name, set()).add(own)
    return out


def _payroll_month(ctx, name: str, period: str) -> dict | None:
    """진행표 · 홈의 급여 칸 — 그 수임처 그달(귀속월) 급여 맞추기 상태와 사원 수. 급여 파일이 없으면 None(넣은 적 없음).
    합계 · 상태만(사원 이름 · 금액은 내보내지 않는다)."""
    from kafa.payroll import reconcile, store
    try:
        if not store.path_for(name).exists():
            return None
        data = store.load(name)
        vals = (data.get("recon") or {}).get(period)
        st = reconcile.check(vals, ctx.config_dir)["status"] if vals else "empty"
        return {"status": st, "people": len(data.get("people") or {})}
    except Exception:  # noqa: BLE001 — 급여 파일이 깨져도 진행표는 그린다
        return {"status": "broken", "people": 0}


def calendar(ctx, month: str = "") -> dict:
    """달력 보기 — 그 달(YYYY-MM, 없으면 이번 달)의 신고 · 납부 기한(config/calendar.yaml)."""
    from datetime import date

    from kafa import progress as pg
    today = date.today()
    try:
        y, m = (int(x) for x in str(month or "").split("-")[:2]) if month else (today.year, today.month)
        date(y, m, 1)
    except (ValueError, TypeError) as e:
        raise ActionError("달을 'YYYY-MM' 으로 골라 주세요.") from e
    holidays, known = pg.month_holidays(y, m, config_dir=ctx.config_dir)
    from kafa.screen.assistant_actions import month_events
    return {"month": f"{y:04d}-{m:02d}", "today": today.isoformat(), "holidays": holidays, "holidays_known": known,
            "deadlines": pg.month_deadlines(y, m, today, config_dir=ctx.config_dir),
            "events": month_events(ctx, y, m)}             # 사무실 일정(업무 비서 · 직접 넣은 것)


def progress_mark(ctx, client: str, period: str, on: bool, names=None, all_files: bool = False, left: int = 0) -> dict:
    """'위하고에 올림' 표시 — kafa 는 위하고에 올렸는지 알 수 없어 담당자가 표시한다.
    표시하면 그 달 업로드본도 파일마다 '올렸음'(아직 표시 없는 파일만 — 돌려주는 files 로 [되돌리기]가 그 파일만 푼다).
    풀 때: names 가 있으면 그 파일만(달 표시도 푼다 — 남은 파일이 생겼다), all_files 면 그 달 파일 모두(진행표 · 작업 화면의 '이 달
    전체 풀기' — 화면이 먼저 묻는다), 둘 다 없으면 달 표시만(앞서 올린 파일의 표시는 그대로 — 검토 뒤 고침: 대조표 [되돌리기]가
    그 달 파일 표시를 모두 풀어 이미 올린 파일이 '올리세요'로 돌아갔다).
    표시를 바꾸기 전에 예전(달로만 표시) 기록의 '올렸음' 파일을 파일 표시로 남긴다 — 이미 올린 파일이 '새로 표시한 파일'로 돌아오지 않게."""
    from kafa import progress as pg
    client, period = str(client or "").strip(), str(period or "").strip()
    if not client or len(period) != 7:
        raise ActionError("수임처와 달을 골라 주세요.")
    paths = _paths(ctx)
    folder = _client_dir_name(client)
    stamp = str((pg.load_marks(paths.internal).get(period) or {}).get(client) or "")
    only = None if names is None else [Path(str(n)).name for n in names]
    if on or names is not None or all_files:
        files = pg.mark_files(paths.internal, paths.uploads, folder, period, bool(on),
                              None if all_files else only, month_stamp=stamp)
    else:
        pg.freeze_file_marks(paths.internal, paths.uploads, folder, period, stamp)
        files = []
    left_files = []
    if on and only is not None:                         # 파일 하나만 표시 — 같은 달에 안 올린 파일이 남으면 달은 '끝'이 아니다(아홉 번째 써 보기 중간)
        fm, builds = pg.load_file_marks(paths.internal, folder), pg.load_file_builds(paths.internal, folder)
        # 남의 업로드본('올리지 마세요')은 남은 파일로 세지 않는다(반박 검토 중간: 그 달이 끝이 되지 않았다)
        left_files = [f.name for f in pg.month_files(paths.uploads, folder, period, paths.internal) if not pg.file_mark(f, period, fm, "", builds)]
    pg.set_mark(paths.internal, period, client, bool(on) and not left_files)
    # 대조표 다름이 남은 채 '그래도 끝으로' — 끝 카드에 한 마디로 남긴다(일곱 번째 써 보기 낮음)
    try:
        left = max(0, int(left or 0))
    except (TypeError, ValueError):
        left = 0
    pg.set_mark_note(paths.internal, period, client, f"대조표 다름 {left}줄 — 그래도 끝으로 함" if on and left else "")
    # 그 달 업로드본 수(남의 것 빼고) — 0이면 '끝(위하고에서 처리)', 있으면 '위하고에 올림'(직접 하신 일 기록이 둘을 가리지 않았다 — 열 번째 써 보기 중간)
    foreign = load_foreign_uploads(paths, folder)
    month_uploads = len([f for f in pg.month_files(paths.uploads, folder, period) if f"{period}/{f.name}" not in foreign])
    return {"ok": True, "files": files, "left_files": left_files, "month_uploads": month_uploads}


def upload_month_state(ctx, period: str) -> dict:
    """업로드본을 만들기 전에 — 그 달을 '끝'(위하고 올림)으로 표시한 곳 · 이미 올린 업로드본 수(일곱 번째 써 보기 높음 · 중간:
    확인 창에 이미 올렸다는 말이 없어 같은 전표를 또 올릴 뻔했다). {수임처: {marked, kafa, files, done}}"""
    from kafa import progress as pg
    period = str(period or "").strip()
    if not re.fullmatch(r"\d{4}-\d{2}", period):
        return {"period": period, "clients": {}}
    paths = _paths(ctx)
    month = pg.load_marks(paths.internal).get(period) or {}
    out: dict[str, dict] = {}
    for u in list_uploads(ctx):
        if u["period"] != period or u.get("foreign"):
            continue
        c = out.setdefault(u["display"], {"marked": "", "files": 0, "done": 0, "rows": 0})
        c["files"] += 1
        c["done"] += 1 if u.get("marked") else 0
        c["rows"] += int(u.get("rows") or 0)            # 같은 달 업로드본이 이미 있다는 말에 건수도(열 번째 써 보기 낮음)
    for name, stamp in month.items():
        if stamp:
            out.setdefault(name, {"marked": "", "files": 0, "done": 0, "rows": 0})["marked"] = str(stamp)
    return {"period": period, "clients": out}


def release_marks_for_new_rows(ctx, before_files) -> list[dict]:
    """처리하기 뒤 — '끝'(위하고 올림 · 위하고에서 끝냄)으로 표시한 달에 새로 처리된 건이 생기면 그 표시를 푼다.
    표시가 남아 있으면 새 건이 보드 · 작업 화면 ④ · 진행표 · '지난 달 덜 끝난 곳' 어디서도 할 일로 잡히지 않고
    카드 글이 '위하고에 올림'으로 바뀌었다(여섯 번째 써 보기 높음). before_files: 처리 전 전표 검토에 있던 파일('수임처/파일') —
    읽지 못했으면 None(그때는 아무 표시도 풀지 않는다).
    '새 건' = 처리 전 전표 검토에 없던 파일이면서, 그 파일을 처음 처리한 때(processed_at.json)가 표시한 때 뒤인 것(검토 뒤 고침 —
    전표 검토를 지우고 다시 처리하면 모든 건이 새 건으로 보여 표시가 잘못 풀렸다). 처리한 때가 '예전'('')인 파일은 새 건이 아니다.
    돌려주는 것: [{client, period, rows}] — 화면이 '끝 표시를 풀었습니다'로 알린다."""
    from kafa import progress as pg
    from kafa.screen.server import sheet_state
    if before_files is None:
        return []
    paths = _paths(ctx)
    marks = pg.load_marks(paths.internal)
    if not marks:
        return []
    try:
        rows = sheet_state(ctx)["rows"]
    except Exception:  # noqa: BLE001 — 전표 검토를 못 읽으면 표시는 그대로
        return []
    first = processed_at(paths)
    new: dict[tuple, int] = {}
    for r in rows:
        f = str(r.get("file") or "").replace("\\", "/")
        if f in before_files:
            continue
        p = str(r.get("date") or "")[:7]
        month = marks.get(p) or {}
        if not month:
            continue
        folder = f.split("/")[0] if "/" in f else ""
        who = next((n for n in month if n == str(r.get("client") or "") or (folder and _client_dir_name(n) == folder)), None)
        if not who:
            continue
        at = first.get(f)
        if at is not None and (not at or at[:16] < str(month.get(who) or "")[:16]):
            continue                                       # 표시하기 전에 처리한 파일 — 이미 본 건(다시 처리했을 뿐)
        new[(who, p)] = new.get((who, p), 0) + 1
    out = []
    for (who, p), n in sorted(new.items(), key=lambda kv: (kv[0][1], kv[0][0])):
        # 이미 올린 업로드본의 '올렸음'은 파일마다 남긴다 — 달 표시만 푼다(일곱 번째 써 보기 높음: 새 파일 하나에 앞 3개까지 '올리세요'로)
        pg.freeze_file_marks(paths.internal, paths.uploads, _client_dir_name(who), p, str((marks.get(p) or {}).get(who) or ""))
        pg.set_mark(paths.internal, p, who, False)
        out.append({"client": who, "period": p, "rows": n})
    return out


def _vat_cycle_now(prof: dict, ctx) -> str:
    from kafa.progress import vat_cycle
    cycle, auto = vat_cycle(prof, ctx.config_dir)
    return cycle + ((f"({'법인' if prof.get('client_type') == 'corporate' else '개인'}이라 자동)") if auto else "")   # '반기(개인이라 자동)'(아홉 번째 써 보기 낮음)


# ── 대행사 조회: 수임처에 확인 요청(앱 주문내역 건 — kafa/lookup/ask.py) ──

PG_ASK_FOLDER = "자료요청"            # 5_대행사조회/자료요청 — 수임처마다 한 파일

ANSWERS_FILE = "client_answers.json"   # _내부/ — 수임처가 채워 보낸 자료요청서의 답(수임처 · 날짜 · 금액 · 결제수단 · 구입처 · 품목)


def _load_answers(ctx) -> list[dict]:
    p = _paths(ctx).internal / ANSWERS_FILE
    try:
        return list(json.loads(p.read_text(encoding="utf-8")).get("answers") or [])
    except (OSError, ValueError):
        return []


def _answers_linked(ctx, sheet_rows) -> dict:
    from kafa.lookup.ask import link_answers
    answers = _load_answers(ctx)
    return link_answers(sheet_rows, answers, config_dir=ctx.config_dir) if answers else {}


def pg_answers_import(ctx, filename: str, data_b64: str, client: str = "") -> dict:
    """수임처가 '실제 구입처 · 무엇을 구입'을 채워 보낸 자료요청서를 넣는다(.xlsx · 옛 엑셀로 다시 저장한 .xls) — _store_answers."""
    from kafa.lookup.ask import read_answers
    from kafa.lookup.pg_file import FOLDER as PG_FOLDER
    name = Path(str(filename or "").replace("\\", "/")).name
    if Path(name).suffix.lower() not in (".xlsx", ".xls"):
        raise ActionError("보내 드린 자료요청서 엑셀(.xlsx · .xls)을 넣어 주세요.")
    try:
        raw = base64.b64decode(data_b64 or "", validate=True)
    except (ValueError, TypeError) as e:
        raise ActionError("파일을 읽지 못했습니다. 다시 넣어 주세요.") from e
    dest = _paths(ctx).base / PG_FOLDER / PG_ASK_FOLDER / "받은답" / name
    dest.parent.mkdir(parents=True, exist_ok=True)
    # 읽어 보고 받아들인 파일만 받은답에 남긴다 — 거절한 엑셀(개인정보가 든 다른 파일일 수 있다)은 남기지 않는다(두 번째 써 보기 낮음)
    tmp = dest.with_name(f"~읽는중_{name}")
    tmp.write_bytes(raw)
    try:
        blanks: list = []
        try:
            who, got = read_answers(tmp, blanks)
        except ValueError as e:
            raise ActionError(str(e)) from e
        except Exception as e:  # noqa: BLE001 — 엑셀이 아니거나 깨진 파일
            raise ActionError("파일을 읽지 못했습니다 — 엑셀로 열리지 않는 파일입니다.") from e
        if not who:                                   # 제목 줄을 지웠으면 파일 이름(자료요청_<수임처>_<날짜>.xlsx)에서
            m = re.match(r"자료요청_(?:\d{3}_)?(.+?)(?:_\d{8})?(?: \(\d+\))?\.xlsx?$", name)
            who = m.group(1) if m else ""
        who = who or str(client or "").strip()
        if not who:
            raise ActionError("어느 수임처의 답인지 모르겠습니다 — 첫 줄 제목이 지워졌으면 수임처를 골라 다시 넣어 주세요.")
        if not got:
            raise ActionError(f"{who}: 채워진 줄이 없습니다('실제 구입처' · '무엇을 구입' 칸).")
        tmp.replace(dest)
    finally:
        tmp.unlink(missing_ok=True)
    out = _store_answers(ctx, who, got, name)
    # 답 칸이 빈 채 온 건 — 말없이 빠졌다(열한 번째 써 보기 낮음). 화면이 '답이 빈 1건(…)은 그대로 남겼습니다'로
    from kafa.progress import kr_day as _kd3
    out["blank"] = [" ".join(x for x in (_kd3(str(b["date"])[:10]), b.get("site") or "", f"{int(b.get('amount') or 0):,}원") if x) for b in blanks]
    return out


ANSWER_MEMO = "[수임처 답 "        # 프로그램이 메모에 쓴 줄의 머리 — 이 줄만 새 답으로 바꾼다(사람이 쓴 메모는 그대로)


def _store_answers(ctx, who: str, got: list[dict], source: str) -> dict:
    """받은 답을 쌓고(같은 수임처 · 날짜 · 금액 · 결제수단은 새 답으로) 전표 검토의 같은 건 메모에 적는다.
    메모가 비었거나 **프로그램이 쓴 그 줄 그대로**면 새 답으로 바꾸고, 사람이 쓰거나 덧붙인 메모는 그대로 둔다(사용성 점검 6차 남은 것).
    화면에서 적은 답은 전표 검토 건(key)을 함께 남긴다 — 같은 날 · 같은 금액 결제가 둘이어도 그 건에 붙게."""
    from datetime import datetime as _dt

    from kafa.lookup.ask import ambiguous_answers, answer_line, gone_answers, link_answers
    from kafa.screen.server import sheet_state
    stamp = _dt.now().strftime("%Y-%m-%d %H:%M")
    new = [{**a, "client": who, "file": source, "at": stamp} for a in got]
    base = lambda a: (a.get("client"), a.get("date"), int(a.get("amount") or 0), a.get("site"))   # noqa: E731
    loaded = _load_answers(ctx)
    rows = sheet_state(ctx)["rows"]
    before = link_answers(rows, loaded, config_dir=ctx.config_dir)    # 지금 전표 검토 건에 실제로 붙어 있는 답
    hit = link_answers(rows, new, config_dir=ctx.config_dir)
    old_row = {id(v): k for k, v in before.items()}
    new_row = {id(v): k for k, v in hit.items()}

    def same(old, a):
        """a 가 old 를 바꾸는가 — 같은 건의 답일 때만(반박 검토: 화면에서 한 건에 적은 답이 같은 날 같은 금액 다른 건의
        요청서 답을 지웠다). 둘 다 지금 건에 붙으면 그 건이 같은지로, 아니면 건(key) · 요청서 열쇠(tx)로 가른다."""
        if base(old) != base(a):
            return False
        ro, ra = old_row.get(id(old)), new_row.get(id(a))
        if ro and ra:
            return ro == ra
        if old.get("key") and a.get("key"):
            return old["key"] == a["key"]
        if old.get("tx") and a.get("tx"):
            return old["tx"] == a["tx"]
        if old.get("key"):                            # 건을 아는 옛 답은 건을 모르는 새 답이 지우지 않는다
            return False
        if a.get("key"):                              # 못 맞춰 남은 옛 답(열쇠 없음)을 화면에서 그 건에 고른 것
            return not ro and not old.get("tx")
        return not (ro and not ra)                    # 건을 모르는 새 답이 다른 건에 붙어 있는 옛 답을 지우지 않게
    unchanged, changed, prev_lines = 0, [], {}
    for a in new:
        ra = new_row.get(id(a))
        on_row = before.get(ra) if ra else None       # 그 건에 지금 붙어 있는 답 — 메모에 적힌 줄은 이 답의 것
        old = on_row if on_row is not None and same(on_row, a) else next((o for o in reversed(loaded) if same(o, a)), None)
        if on_row is not None:
            prev_lines[id(a)] = answer_line(on_row)
        elif old:
            prev_lines[id(a)] = answer_line(old)
        # 그 건에 붙어 있던 답과만 견준다 — 못 맞춰 남겨 둔 답을 처음 적은 답과 견줘 '바뀌었습니다'라고 했다(아홉 번째 써 보기 낮음)
        if not old or on_row is not old:
            continue
        if (old.get("merchant"), old.get("product")) == (a.get("merchant"), a.get("product")):
            unchanged += 1
        else:
            was = " · ".join(p for p in (old.get("merchant"), old.get("product")) if p)
            now = " · ".join(p for p in (a.get("merchant"), a.get("product")) if p)
            from kafa.progress import kr_day as _kd          # '12-05' 대신 '12월 5일(토)'(여덟 번째 써 보기 낮음)
            changed.append(f"{_kd(str(a.get('date'))[:10])} {int(a.get('amount') or 0):,}원: {was} → {now}")
    kept = [o for o in loaded if not any(same(o, a) for a in new)]     # 목록 그대로 — 같은 날 · 금액 답 둘도 지우지 않는다
    p = _paths(ctx).internal / ANSWERS_FILE
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"answers": kept + new}, ensure_ascii=False, indent=1), encoding="utf-8")
    memo = {r["key"]: str(r.get("memo") or "").strip() for r in rows}
    written = kept_memo = 0
    for k, a in hit.items():
        line, cur = answer_line(a), memo.get(k, "")
        if cur == line:
            continue
        old_line = prev_lines.get(id(a), "")
        if cur and cur != old_line:
            kept_memo += 1                         # 사람이 쓰거나 덧붙인 메모 — 오른쪽 '수임처 답'에만
            continue
        file, _, row = k.rpartition("#")
        _memo_to_row(ctx, file, int(row), line, replace=cur)
        written += 1
    from kafa.progress import kr_day as _kd2               # 알림에 어느 건인지 — 앞 셋(아홉 번째 써 보기 낮음)
    which = [" ".join(x for x in (_kd2(str(a.get("date"))[:10]), str(a.get("site") or ""), f"{int(a.get('amount') or 0):,}원") if x)
             for a in list(hit.values())[:3]]
    # 같은 날 같은 금액이 둘 이상이라 어느 건인지 모르는 답 — '찾지 못함'과 따로 알리고 화면이 고르는 창(받은 답 적기)을 연다
    amb = ambiguous_answers(rows, new, hit, config_dir=ctx.config_dir)
    gone = gone_answers(rows, new, hit, config_dir=ctx.config_dir)   # 요청서의 그 건이 지금 전표 검토에 없다 — 다른 건에 붙이지 않았다
    return {"ok": True, "client": who, "filled": len(new), "attached": len(hit), "memo": written,
            "memo_kept": kept_memo, "unmatched": len(new) - len(hit) - len(amb) - len(gone), "ambiguous": amb, "gone": gone,
            "unchanged": unchanged, "changed": changed, "which": which}


def _app_order_rows(ctx, client: str, with_pg: bool = False) -> list[dict]:
    """그 수임처의 간편결제 건(전표 검토) — 답을 적을 수 있는 건. 이미 답한 건 · 계정을 고른 건도 넣는다(답 고치기).
    with_pg: 결제대행사 건(조회 화면에서 직접 찾은 가게를 그 건에 적을 때 — 2026-12-20 대행사 조회 확장 2단계)도."""
    from kafa.lookup.ask import display_name
    from kafa.lookup.stage2 import APP_ORDER, PG_PAGE, route_for
    from kafa.lookup.statements import normalize_amount, normalize_date
    from kafa.screen.server import sheet_state
    out = []
    for r in sheet_state(ctx)["rows"]:
        if r.get("client") != client or r.get("exclude"):
            continue
        경로, site = route_for(r.get("vendor", ""), config_dir=ctx.config_dir)
        if 경로 != APP_ORDER and not (with_pg and 경로 == PG_PAGE):
            continue
        out.append({"key": r["key"], "date": normalize_date(r.get("date")), "amount": int(normalize_amount(r.get("total", ""))),
                    "site": display_name(site.get("창구", ""), config_dir=ctx.config_dir), **({"pg": True} if 경로 == PG_PAGE else {})})
    return out


def pg_answer_rows(ctx, client: str) -> dict:
    """'받은 답 적기' 창 — 그 수임처의 간편결제 건과 지금 받아 둔 답."""
    from kafa.lookup.ask import link_answers
    from kafa.screen.server import sheet_state
    client = str(client or "").strip()
    rows = _app_order_rows(ctx, client) if client else []
    linked = link_answers(sheet_state(ctx)["rows"], _load_answers(ctx), config_dir=ctx.config_dir) if rows else {}
    return {"client": client, "rows": [{**r, "merchant": (linked.get(r["key"]) or {}).get("merchant", ""),
                                        "product": (linked.get(r["key"]) or {}).get("product", "")} for r in rows]}


def pg_answer_parse(ctx, client: str, text: str) -> dict:
    """문자 · 카톡으로 받은 답을 붙여넣으면 그 수임처의 간편결제 건과 날짜 · 금액으로 맞춰 본다(저장은 하지 않는다)."""
    from kafa.lookup.ask import parse_reply
    client = str(client or "").strip()
    if not client:
        raise ActionError("수임처를 골라 주세요.")
    items = _app_order_rows(ctx, client)
    if not items:
        raise ActionError(f"{client}: 전표 검토에 간편결제(네이버페이 · 쿠팡 등) 건이 없습니다.")
    got, miss = parse_reply(text, items)
    return {"matched": [{k: g[k] for k in ("key", "date", "amount", "site", "merchant", "product", "line")} for g in got],
            "unmatched": [x for x in miss if _answer_like(x)]}


_TIME_RE = re.compile(r"(?:오전|오후|AM|PM|am|pm)?\s*\d{1,2}:\d{2}(?::\d{2})?")
_ANSWER_NUM_RE = re.compile(r"\d{1,3}(?:,\d{3})+|\d{3,}|\d{1,2}\s*[/.\-월]\s*\d{1,2}")


def _answer_like(line: str) -> bool:
    """답 줄처럼 보이나(날짜나 금액이 있다) — 시각만 · 이름만 있는 줄('[오후 3:12]', '가나상사')은 '찾지 못한 줄'로 세지 않는다(열 번째 써 보기 낮음)."""
    return bool(_ANSWER_NUM_RE.search(_TIME_RE.sub(" ", str(line or ""))))


def pg_approval_save(ctx, key: str, approval: str) -> dict:
    """전표 검토 건에 승인번호를 적는다(카드사 앱 · 이용내역에서 본 번호) — 이 PC 의 _내부/approvals.json 에만, AI 로는 가지 않는다.
    KCP · KSNET 처럼 승인번호가 꼭 필요한 대행사 건을 조회 화면에서 찾게(2026-12-20 대행사 조회 확장 2단계)."""
    from kafa.lookup import approvals
    from kafa.screen.server import sheet_state
    key = str(key or "").strip()
    row = next((r for r in sheet_state(ctx)["rows"] if r["key"] == key), None)
    if row is None:
        raise ActionError("전표 검토에서 그 건을 찾지 못했습니다 — 화면을 새로 고쳐 주세요.")
    value = approvals.clean(approval)
    # 숫자가 4자리도 안 되면 승인번호가 아니다('12ab' — 두 번째 써 보기 낮음). 영문이 섞인 번호를 쓰는 카드사도 있어 영문 자체는 막지 않는다
    if approval and str(approval).strip() and (len(value) < 4 or sum(ch.isdigit() for ch in value) < 4):
        raise ActionError("승인번호는 숫자(대개 8자리)입니다 — 카드사 이용내역에서 확인해 주세요.")
    approvals.put(_paths(ctx).internal, {key: (value, approvals.fingerprint(row.get("date"), row.get("total")))})
    # 앞에 넣어 둔 '파일로 한꺼번에' 목록도 새 번호로 다시 잇는다 — 적은 뒤에도 그 건을 '승인번호가 없어 뺀 건'으로 셌다(열한 번째 써 보기 중간).
    # 조회하는 중이면 그대로(목록이 바뀌면 조회가 어긋난다). 다음에 열 때 받은파일에서 다시 읽는다(_pg_file)
    if getattr(ctx, "pg_file", None) and not (ctx.pg_job and ctx.pg_job.running):
        ctx.pg_file = None
    return {"ok": True, "key": key, "approval": value}


def _keyed_answers(ctx, client: str, items: list, with_pg: bool = True) -> list[dict]:
    """화면이 보낸 답(전표 검토 건 key 와 산 곳 · 산 것)을 그 수임처의 간편결제 건에만 — 다른 수임처 건 · 모르는 건 · 빈 답은 뺀다.
    날짜 · 금액 · 결제수단은 전표 검토 건의 것(받은 글 · 주문의 날짜가 아니라)."""
    client = str(client or "").strip()
    rows = {r["key"]: r for r in _app_order_rows(ctx, client, with_pg=with_pg)} if client else {}
    got = []
    for it in items or []:
        r = rows.get(str((it or {}).get("key") or ""))
        merchant = str((it or {}).get("merchant") or "").strip()[:60]
        product = str((it or {}).get("product") or "").strip()[:60]
        if r and (merchant or product):
            got.append({"date": r["date"], "amount": r["amount"], "site": r["site"], "merchant": merchant, "product": product,
                        "key": r["key"], **({"self": True} if r.get("pg") else {})})   # 결제대행사 건 — 조회 화면에서 직접 찾은 가게
    return got


def pg_answer_add(ctx, client: str, items: list) -> dict:
    """화면에서 적은 답(전표 검토 건 key 와 산 곳 · 산 것) — 문자 · 카톡으로 받은 답. 받은 엑셀과 같은 곳에 쌓는다."""
    got = _keyed_answers(ctx, client, items)
    if not got:
        raise ActionError("적은 답이 없습니다 — 산 곳이나 산 것을 한 칸 이상 적어 주세요.")
    return _store_answers(ctx, str(client or "").strip(), got, "직접 적음")


ORDERS_SHOW = 200     # 맞춰 보기 결과에 함께 보일 '맞지 않은 주문' · '주문이 없는 결제' 줄 수(화면에만)


def pg_orders_preview(ctx, client: str, filename: str = "", data_b64: str = "", text: str = "") -> dict:
    """수임처가 보낸 앱 주문내역(엑셀 · CSV · 화면 캡처 · PDF, 또는 복사한 글)을 그 수임처의 간편결제 건과 날짜 · 금액으로 맞춰 본다.
    저장하지 않는다 — 받은 파일은 읽는 동안만 임시 폴더에 두고 지운다(주문내역에는 실명 · 상품이 있다, 이 PC 화면에만).
    한 건씩 확실한 것(matched)만 미리 고르고, 후보가 둘 이상인 주문(ambiguous)은 담당자가 고른다(kafa/lookup/orders.py)."""
    import tempfile
    from collections import Counter

    from kafa.lookup import orders as od
    client = str(client or "").strip()
    if not client:
        raise ActionError("수임처를 골라 주세요.")
    items = _app_order_rows(ctx, client)
    if not items:
        raise ActionError(f"{client}: 전표 검토에 간편결제(네이버페이 · 쿠팡 등) 건이 없습니다.")
    years = Counter(i["date"][:4] for i in items if i.get("date"))
    year = int(years.most_common(1)[0][0]) if years else None
    try:
        if data_b64:
            name = Path(str(filename or "").replace("\\", "/")).name or "주문내역"
            ext = Path(name).suffix.lower()
            if ext not in od.FILE_EXT and ext not in {".heic", ".heif"}:
                raise ActionError("주문내역 엑셀(.xlsx · .xls) · .csv · PDF · 화면 캡처(PNG · JPG)를 넣어 주세요.")
            try:
                raw = base64.b64decode(data_b64, validate=True)
            except (ValueError, TypeError) as e:
                raise ActionError("파일을 읽지 못했습니다. 다시 넣어 주세요.") from e
            with tempfile.TemporaryDirectory(prefix="kafa-orders-") as d:   # 읽고 바로 지운다 — 받은자료 · _내부에 남기지 않는다
                tmp = Path(d) / ("주문내역" + ext)
                tmp.write_bytes(raw)
                try:
                    got = od.read_orders(tmp, ctx.config_dir, year=year, name=name)
                except od.OrdersError:
                    raise
                except Exception as e:  # noqa: BLE001 — 엑셀이 아니거나 깨진 파일
                    raise ActionError(f"{name}: 파일을 읽지 못했습니다 — 열리지 않는 파일입니다.") from e
        elif str(text or "").strip():
            got = od.read_orders(None, ctx.config_dir, text=str(text), year=year)   # 붙여넣은 글은 글로만 — 경로 모양이어도 파일을 열지 않는다
        else:
            raise ActionError("주문내역 파일을 고르거나 복사한 글을 붙여넣어 주세요.")
    except od.OrdersError as e:
        raise ActionError(str(e)) from e
    if not got:
        raise ActionError("주문을 하나도 찾지 못했습니다 — 날짜 · 금액이 보이는 앱의 주문 · 결제 내역인지 확인해 주세요."
                          + (" 화면 캡처는 글자가 또렷하게 보이게 찍어 주세요." if got.how == "글자 읽기" else ""))
    res = od.match_orders(got, items, config_dir=ctx.config_dir)
    from kafa.screen.server import sheet_state
    prior = _answers_linked(ctx, sheet_state(ctx)["rows"])   # 이미 받은 답(자료요청서 · 받은 답 적기 · 전에 넣은 주문내역)

    def order(o):
        return {k: o.get(k, "") for k in ("date", "amount", "merchant", "product", "app", "order_no")}

    def card(i):
        was = prior.get(i["key"])
        return {**{k: i[k] for k in ("key", "date", "amount", "site")},
                **({"prior": {"merchant": was.get("merchant", ""), "product": was.get("product", ""), "file": was.get("file", "")}}
                   if was else {})}
    # 화면은 앱을 모르는 것(app_unknown) · 이미 답이 있는 것(prior)을 미리 체크하지 않는다 — 담당자가 보고 체크
    return {"client": client, "how": got.how, "orders": len(got), "cards": len(items),
            "matched": [{**card(m["item"]), "order_date": m["order"]["date"], "merchant": m["order"].get("merchant", ""),
                         "product": m["order"].get("product", ""), "app": m["order"].get("app", ""),
                         **({"app_unknown": True} if m.get("app_unknown") else {})} for m in res["matched"]],
            "ambiguous": [{"order": order(a["order"]), "candidates": [card(c) for c in a["candidates"]], "why": a.get("why", "several")}
                          for a in res["ambiguous"]],
            "unmatched": len(res["unmatched"]),
            "unmatched_orders": [{**order(o), **w} for o, w in list(zip(res["unmatched"], res["unmatched_why"]))[:ORDERS_SHOW]],
            # 맞지 않은 까닭 — 같은 금액이 없음 · 날짜가 멂 · 다른 주문이 가져감 · 다른 앱(아홉 번째 써 보기 반박 검토 뒤 중간)
            "unmatched_why": dict(Counter(w["why"] for w in res["unmatched_why"])),
            "unmatched_far_days": min((w["days"] for w in res["unmatched_why"] if w["why"] == "far"), default=0),
            "max_days": res.get("max_days", 0),
            # 맞지 않은 까닭을 앱으로 — '다른 카드 · 다른 달이거나 금액이 다릅니다'라고만 했다(아홉 번째 써 보기 중간: 날짜 · 금액이 같은데 앱만 달랐다)
            "unmatched_apps": dict(Counter(a for a in res["unmatched_apps"] if a)), "unmatched_other_app": sum(1 for x in res["other_app"] if x),
            "card_apps": res["card_apps"],
            "missing": len(res["missing"]), "missing_cards": [card(i) for i in res["missing"][:ORDERS_SHOW]]}


def pg_orders_apply(ctx, client: str, items: list) -> dict:
    """맞춰 본 주문(전표 검토 건 key 와 산 곳 · 산 것)을 수임처 답으로 적는다 — 받은 답 · 메모와 같은 곳(_store_answers, 출처 '주문내역').
    계정 · 유형은 바꾸지 않는다. 한 결제에 두 주문을 고르면 받지 않는다.
    이미 다른 답이 있는 건은 화면이 그 건을 체크해 replace 를 함께 보낼 때만 바꾼다(수임처가 직접 한 답을 몰래 덮지 않는다) —
    replaced: 바꾼 건수, kept_prior: replace 없이 와서 전에 받은 답을 그대로 둔 건수."""
    from kafa.screen.server import sheet_state
    client = str(client or "").strip()
    keys = [str((it or {}).get("key") or "") for it in items or []]
    if len(set(keys)) != len(keys):
        raise ActionError("같은 결제에 주문을 두 번 고르셨습니다 — 한 결제에는 주문 하나만 고르세요.")
    got = _keyed_answers(ctx, client, items, with_pg=False)      # 간편결제 건만(결제대행사 건은 주문내역으로 잇지 않는다)
    if not got:
        raise ActionError("적을 주문이 없습니다 — 맞춘 주문을 하나 이상 골라 주세요.")
    allow = {str((it or {}).get("key") or "") for it in items or [] if (it or {}).get("replace") is True}
    prior = _answers_linked(ctx, sheet_state(ctx)["rows"])
    keep, replaced, kept_prior = [], 0, 0
    for a in got:
        was = prior.get(a["key"])
        if was and (was.get("merchant") or "", was.get("product") or "") != (a["merchant"], a["product"]):
            if a["key"] not in allow:
                kept_prior += 1
                continue
            replaced += 1
        keep.append(a)
    if not keep:
        raise ActionError("이미 받은 답이 있는 건이라 적지 않았습니다 — 바꾸려면 그 건을 체크해 주세요.")
    return {**_store_answers(ctx, client, keep, "주문내역"), "replaced": replaced, "kept_prior": kept_prior}


def _asks_from_rows(ctx, sheet_rows, include_chosen: bool = False):
    """전표 검토 행 중 카드번호로 조회할 수 없는 대행사 건(네이버페이 · 카카오페이 · 쿠팡 …)을 수임처별로.
    업로드 제외 건은 빼고, 기본은 계정을 아직 안 고른 건만. 수임처가 이미 답한 건도 뺀다."""
    from kafa.lookup.ask import collect_rows
    answered = _answers_linked(ctx, sheet_rows)
    picked = _staff_picked(ctx, sheet_rows)
    rows = []
    for r in sheet_rows:
        # '계정을 이미 고른 건'은 담당자가 확정했거나 직접 고른 건만 — 이력 · AI 가 미리 채운 계정은 아직 고른 것이 아니다
        # (아홉 번째 써 보기 높음: 네이버페이 건이 이력 추천으로 채워져 확인 요청에서 빠졌다)
        if r.get("exclude") or (r["key"] in picked and not include_chosen) or r["key"] in answered:
            continue
        rows.append({"client_id": r["client"], "수임처": r["client"], "거래일자": r.get("date", ""),
                     "합계": r.get("total", ""), "대행사": r.get("vendor", ""), "열쇠": r.get("tx") or ""})
    return collect_rows(rows, config_dir=ctx.config_dir)


def _staff_picked(ctx, sheet_rows) -> set:
    """담당자가 계정을 정한 전표 검토 건 — '확정'을 눌렀거나(이 PC 의 확정 표시) 추천과 다른 계정을 직접 골랐다. 계정이 빈 건은 뺀다."""
    from kafa.screen import reviewed_store
    try:
        marks = reviewed_store.load(_paths(ctx).internal)
    except Exception:  # noqa: BLE001 — 표시를 못 읽으면 직접 고른 것만
        marks = {}
    # 확정 표시는 지금 값과 맞을 때만(reviewed_done — 화면 markDone 과 같은 셈): 다시 처리해 다른 거래가 같은 줄에 온 건 · 묶어 둔 '?…' 표시도 같게
    return {r["key"] for r in sheet_rows if r.get("chosen") and (reviewed_done(marks or {}, r) or r.get("chosen") != r.get("suggested"))}


def _ask_clients(ctx, include_chosen: bool = False):
    from kafa.screen.server import sheet_state
    st = sheet_state(ctx)
    return _asks_from_rows(ctx, st["rows"], include_chosen), st["sheet"] is not None


def pg_requests(ctx, include_chosen: bool = False) -> dict:
    """대행사 조회 › 수임처에 확인 요청 — 수임처마다 물어볼 결제(날짜 · 금액 · 결제수단 · 어디서 찾나)."""
    from kafa.screen.server import sheet_state
    st = sheet_state(ctx)
    clients = _asks_from_rows(ctx, st["rows"], include_chosen)
    has_sheet = st["sheet"] is not None
    linked = {k: a for k, a in _answers_linked(ctx, st["rows"]).items() if not a.get("self")}   # 직접 찾아 적은 대행사 건은 수임처 답이 아니다
    answered = len(linked)
    owner = {str(r.get("key")): str(r.get("client") or "") for r in st["rows"]}
    answered_by: dict = {}
    for k in linked:                                      # 수임처마다 — 다온인쇄만 보는데 가나상사 답이 섞여 셌다(네 번째 써 보기 낮음)
        answered_by[owner.get(str(k), "")] = answered_by.get(owner.get(str(k), ""), 0) + 1
    out = []
    for c in clients:
        from kafa import client_info
        out.append({"client": c.수임처, "count": c.건수, "total": int(c.금액합), "period": c.기간,
                    "ceo": str(client_info.get(c.수임처).get("ceo") or "").strip(),   # 보낼 글 인사(이 PC 화면에만)
                    "items": [{"date": a.거래일자, "kind": a.구분, "amount": int(a.금액), "site": a.창구,
                               "name": a.이름 or a.창구, "guide": a.안내}
                              for a in sorted(c.항목, key=lambda a: str(a.거래일자 or ""))]})   # 결제일 순(네 번째 써 보기 낮음: 앱 이름 순이라 날짜가 뒤섞였다)
    from kafa.office import load_name
    uploaded = False if has_sheet else _sheet_uploaded(ctx)   # 업로드본으로 반영해 전표 검토가 비었다 — '처리하기부터'가 아니다(두 번째 써 보기 낮음)
    # 전표 검토에 건이 없는 수임처의 업로드본 달 — 빈 화면의 까닭(열 번째 써 보기 낮음: '물어볼 간편결제 건이 없습니다'뿐이었다)
    in_sheet = {str(r.get("client") or "") for r in st["rows"]}
    uploaded_by: dict = {}
    for u in list_uploads(ctx):
        if u.get("period") and not u.get("foreign") and u["display"] not in in_sheet:
            uploaded_by.setdefault(u["display"], set()).add(u["period"])
    # 계정을 정해 목록에서 뺀 건(수임처마다) — 빈 목록의 까닭(열한 번째 써 보기 중간: '물어볼 간편결제 건이 없습니다'만 말했다)
    chosen_by: dict = {}
    if not include_chosen:
        shown = {c.수임처: c.건수 for c in clients}
        for c in _asks_from_rows(ctx, st["rows"], True):
            if c.건수 > shown.get(c.수임처, 0):
                chosen_by[c.수임처] = c.건수 - shown.get(c.수임처, 0)
    return {"sheet": has_sheet, "uploaded": uploaded, "clients": out, "answered": answered, "answered_by": answered_by, "office": load_name(),
            "uploaded_by": {k: sorted(v) for k, v in uploaded_by.items()}, "chosen_by": chosen_by}


def _sheet_uploaded(ctx) -> bool:
    """전표 검토가 없는 까닭이 '업로드본으로 반영함'인가 — 업로드본이 있고 처리 안 한 받은 파일이 없다(처리 안 한 파일이 있으면 '처리하기부터').
    대행사 조회 · 수임처 확인 요청 탭이 같은 말을 쓰게(세 번째 써 보기 낮음)."""
    try:
        pp = _paths(ctx)
        done = processed_files(pp)
        pending = pp.inbox.is_dir() and any(str(f.relative_to(pp.inbox)).replace("\\", "/") not in done
                                            for f in pp.inbox.glob("*/*.xlsx") if not f.name.startswith("~$"))
        return bool(list_uploads(ctx)) and not pending
    except Exception:  # noqa: BLE001 — 안내 글만 달라진다
        return False


def office_save(ctx, name: str) -> dict:
    """사무실 이름(보내는 사람) — 수임처에 보내는 글 · 자료요청서에 넣는다. 이 PC 에만(~/.kafa/office.yaml)."""
    from kafa.office import load_name, save_name
    before = load_name()
    now = save_name(name)
    return {"ok": True, "office": now, "changed": now != before}   # 바뀐 것이 없는 저장은 직접 하신 일에 남기지 않는다(열한 번째 써 보기 낮음)


def pg_request_export(ctx, client: str, include_chosen: bool = False) -> dict:
    """그 수임처에 보낼 자료요청서 엑셀(수임처마다 따로 — 남의 거래가 보이지 않게)을 5_대행사조회/자료요청 에."""
    from kafa.lookup.ask import _safe, _write_xlsx
    from kafa.lookup.pg_file import FOLDER as PG_FOLDER
    c = next((x for x in _ask_clients(ctx, include_chosen)[0] if x.수임처 == str(client or "").strip()), None)
    if c is None:
        raise ActionError("그 수임처에 물어볼 건이 없습니다.")
    path = _paths(ctx).base / PG_FOLDER / PG_ASK_FOLDER / f"자료요청_{_safe(c.수임처)}_{datetime.now().strftime('%Y%m%d')}.xlsx"
    try:
        from kafa.office import load_name
        _write_xlsx(c, path, load_name())
    except PermissionError as e:
        raise ActionError(f"'{path.name}' 파일이 엑셀에서 열려 있습니다. 닫고 다시 눌러 주세요.") from e
    return {"ok": True, "file": path.name, "folder": str(path.parent)}


def client_accounts_summary(ctx, name: str) -> dict | None:
    from kafa import client_accounts
    from kafa.config_loader import _base_account_codes
    return client_accounts.summary(name, _base_account_codes(ctx.config_dir))


def rematch_after_chart(ctx, name: str, *, locked: bool = False, keep=None) -> dict:
    """수임처 계정표가 바뀌면(가져오기 · 직접 추가 · 삭제 · 되돌리기 · 기초정보 수집) 그 수임처 전표 검토를 새 계정표로 다시 맞춘다 —
    처리하기를 그 수임처만 다시(담당자가 고친 칸 · 유형 · 올리지 않음 · 메모는 그대로). 2026-12-20 사용자: 수임처 계정표에 134 주주임원단기대여금이
    있는데도 전에 처리한 신용카드 건에 '계정표에 없습니다' 근거가 남고 공제 판정도 그때 것 — "자동으로 맞춰지게".
    아직 처리하지 않은 새 자료가 있으면 그것까지 처리하게 되므로 하지 않고 알린다(처리하기를 누르면 새 계정표로 맞춰진다)."""
    from kafa.desk import prepare
    from kafa.screen.server import _only, sheet_state
    name = str(name or "").strip()
    try:
        files = {str(r.get("file") or "") for r in sheet_state(ctx)["rows"] if r.get("client") in (name, _client_dir_name(name))}
    except Exception:  # noqa: BLE001 — 전표 검토를 못 읽으면 맞추지 않는다(계정표 바꾸기는 그대로)
        return {"rematched": 0}
    if not files:
        return {"rematched": 0}
    paths = _paths(ctx)
    folder = paths.inbox / _client_dir_name(name)

    def fresh() -> list[str]:                                       # 처리하기가 아직 읽지 않았거나 읽은 뒤 바뀐 파일(처리 기록 기준 — 전표 검토에 행이 없던 파일도 '처리함')
        done = processed_files(paths) | files
        return [f.name for f in (_waiting(folder) if folder.is_dir() else []) if f.suffix.lower() == ".xlsx" and f"{folder.name}/{f.name}" not in done]
    if fresh():
        return {"rematched": 0, "pending": len(fresh())}
    lock = None if locked else getattr(ctx, "lock", None)            # locked: 부른 쪽이 이미 잡고 있다(무거운 길 — 같은 잠금을 다시 기다리면 60초 멈췄다, 검토 후속)
    got = lock.acquire(timeout=60) if lock is not None else True       # 처리하기 · 저장과 겹치지 않게
    if not got:
        return {"rematched": 0, "busy": True}
    try:
        if fresh():                                                     # 기다리는 사이 새 자료가 들어왔다
            return {"rematched": 0, "pending": len(fresh())}
        before = {r["key"]: (r.get("suggested"), r.get("type_suggested")) for r in sheet_state(ctx)["rows"]}
        rep = prepare(ctx.base, config_dir=ctx.config_dir, clients=_only(name), keep=keep)
        after = {r["key"]: (r.get("suggested"), r.get("type_suggested")) for r in sheet_state(ctx)["rows"]}
    except Exception as e:  # noqa: BLE001
        return {"rematched": 0, "error": str(e)[:200]}
    finally:
        if lock is not None and got:
            lock.release()
    # 추천 계정 · 유형이 바뀐 건 — 화면의 '확정' 표시를 거둔다(담당자가 본 값이 아니다, 반박 검토)
    changed = sorted(k for k, v in after.items() if k in before and before[k] != v)
    return {"rematched": rep.rows, "kept": rep.kept, "changed_keys": changed}


NOT_CHART_MSG = "이 파일은 엑셀 계정과목 표가 아닙니다 — 위하고 SmartA 계정과목 추출 엑셀이나 업로드 양식을 넣어 주세요."


def client_accounts_import(ctx, name: str, filename: str, data_b64: str) -> dict:
    """그 수임처의 계정표 파일(SmartA '계정과목 및 적요 추출' · 업로드 양식)을 가져온다."""
    from kafa import client_accounts
    name = str(name or "").strip()
    if not name:
        raise ActionError("수임처를 골라 주세요.")
    fname = Path(str(filename or "").replace("\\", "/")).name
    if Path(fname).suffix.lower() not in DATA_EXT:
        raise ActionError("엑셀 파일(.xlsx · .xls)만 가져올 수 있습니다.")
    try:
        raw = base64.b64decode(data_b64 or "", validate=True)
    except (ValueError, TypeError) as e:
        raise ActionError("파일을 읽지 못했습니다. 다시 넣어 주세요.") from e
    fd, tmp = tempfile.mkstemp(suffix=Path(fname).suffix.lower(), dir=str(_paths(ctx).internal))
    os.close(fd)                                     # Windows 는 열린 파일을 지우지 못한다
    try:
        Path(tmp).write_bytes(raw)
        before = client_accounts.load(name)
        before_ok = _ok_keys(ctx, name)
        data = client_accounts.import_file(name, Path(tmp), fname)
        _backup_chart(ctx, name, before)                 # 바꾼 뒤에만 앞 표를 휴지통에(읽지 못한 파일은 남기지 않는다 — 검토 후속)
    except ValueError as e:
        if re.search(r"[가-힣]", str(e)):                 # 우리가 쓴 까닭(한국어)은 그대로
            raise ActionError(str(e)) from e
        raise ActionError(NOT_CHART_MSG) from e          # 영어 개발 오류('Excel file format cannot be determined …')가 그대로 떴다(아홉 번째 써 보기 중간)
    except Exception as e:  # noqa: BLE001 — 엑셀이 아니거나 깨진 파일
        raise ActionError(NOT_CHART_MSG) from e
    finally:
        try:
            Path(tmp).unlink(missing_ok=True)
        except OSError:
            pass
    res = rematch_after_chart(ctx, name)
    return {"ok": True, "count": len(data["accounts"]), "kind": data["kind"],
            "accounts": client_accounts_summary(ctx, name), **_with_changed(res, _unconfirm_broken(ctx, name, before_ok))}


def _bare_acct(name: str) -> str:
    """계정 이름 비교용 — 띄어쓰기와 앞의 (판) · (제) 같은 표시를 뗀다."""
    return re.sub(r"^\([^)]*\)", "", re.sub(r"\s+", "", str(name or "")))


def _base_by_bare(base: dict) -> dict:
    """기본표 — 표시를 뗀 이름 → 코드들((제)잡비 536 · (판)잡비 848 처럼 여럿일 수 있다)."""
    out: dict[str, list] = {}
    for n, c in base.items():
        out.setdefault(_bare_acct(n), [])
        if c not in out[_bare_acct(n)]:
            out[_bare_acct(n)].append(c)
    return out


def _moved_from(name: str, code: int, by_bare: dict):
    """기본표에 없는 코드의 계정이 기본표의 같은 이름 계정(같은 백 단위 — 판관비 8xx 끼리)과 코드만 다르면 그 기본 코드. 아니면 None."""
    try:
        hit = [b for b in by_bare.get(_bare_acct(name), []) if int(b) // 100 == int(code) // 100]
    except (TypeError, ValueError):
        return None
    return hit[0] if len(hit) == 1 else None


def client_accounts_preview(ctx, name: str, filename: str, data_b64: str) -> dict:
    """계정표 파일을 가져오기 전에 무엇이 바뀌는지 — 읽기만(저장하지 않는다). 두 번째 써 보기: 처음 가져올 때 미리보기 없이 바로 적용돼
    기본 386개가 '수임처 표에 없음'이 되는 것 · 850 이름이 바뀌는 것을 적용한 뒤에야 알았다.
    {"chart": False} — 계정과목 표가 아니다(거래처등록 등 — 미리보기 없이 그대로 가져온다)."""
    from kafa import client_accounts, client_basics
    from kafa.config_loader import _base_account_codes
    from kafa.io_wehago.account_sheet import parse_chart
    name = str(name or "").strip()
    fname = Path(str(filename or "").replace("\\", "/")).name
    suffix = Path(fname).suffix.lower()
    if suffix not in (".xlsx", ".xls", ".csv"):
        raise ActionError("엑셀(.xlsx · .xls) 또는 CSV 파일만 가져올 수 있습니다.")
    try:
        raw = base64.b64decode(data_b64 or "", validate=True)
    except (ValueError, TypeError) as e:
        raise ActionError("파일을 읽지 못했습니다. 다시 넣어 주세요.") from e
    internal = _paths(ctx).internal
    made: list[Path] = []
    try:
        fd, tmp = tempfile.mkstemp(suffix=suffix, dir=str(internal))
        os.close(fd)
        made.append(Path(tmp))
        Path(tmp).write_bytes(raw)
        src = Path(tmp)
        if suffix == ".csv":                                   # 위하고 계정 읽기 CSV — 계정과목 표일 때만 엑셀로 바꿔 읽는다(client_basics 와 같게)
            import openpyxl
            sheets = client_basics.read_sheets(src)
            rows = next((r for sn, r in sheets if client_basics.classify(fname, sn, r, config_dir=ctx.config_dir).kind == "계정과목"), None)
            if rows is None:
                return {"chart": False}
            wb = openpyxl.Workbook()
            wb.active.title = "계정과목"
            for r in rows:
                wb.active.append(r)
            fd, x = tempfile.mkstemp(suffix=".xlsx", dir=str(internal))
            os.close(fd)
            made.append(Path(x))
            wb.save(x)
            src = Path(x)
        try:
            chart = parse_chart(src)
        except Exception:  # noqa: BLE001 — 계정과목 표가 아니면 미리보기 없이(가져오기가 까닭을 알린다)
            return {"chart": False}
    finally:
        for t in made:
            try:
                t.unlink(missing_ok=True)
            except OSError:
                pass
    accounts = chart.get("accounts") or {}
    if not accounts:
        return {"chart": False}
    base = _base_account_codes(ctx.config_dir)
    by_code: dict[int, set] = {}
    first: dict[int, str] = {}
    for n, c in base.items():
        by_code.setdefault(c, set()).add(client_accounts._norm(n))
        first.setdefault(c, n)
    from collections import Counter as _Counter
    counts = _Counter(client_accounts._norm(n) for n in accounts.values())
    # 표 안에서 같은 이름이 여러 코드(533 · 534 외주가공비)면 코드마다 따로 — 이름 뒤에 코드를 붙여 고른다. 가져온 뒤 실제로 쓰일 이름을
    # 미리보기에 그대로(일곱 번째 써 보기 중간: '코드로 고르세요'라더니 534 가 사라졌다)
    labels = client_accounts.split_same_names(accounts, base)
    same: dict[str, list[int]] = {}
    for c, n in sorted(accounts.items()):
        if counts[client_accounts._norm(n)] > 1:
            same.setdefault(n, []).append(c)
    renamed = [{"code": c, "name": n, "base": first[c]} for c, n in sorted(labels.items())
               if c in by_code and client_accounts._norm(n) not in by_code[c]]   # 상세 요약(client_accounts.summary)과 같은 셈
    # 기본표의 같은 이름 계정이 이 표에서는 다른 코드 — 기본 코드 줄은 목록에서 빠지고 새 코드로 고른다(세 번째 써 보기 중간: 잡비 848 → 856 이 보이지 않았다)
    by_bare = _base_by_bare(base)
    moved = []
    for c, n in sorted(accounts.items()):
        b = _moved_from(n, c, by_bare) if c not in by_code else None
        if b is not None and b not in accounts:
            moved.append({"name": first[b], "base": b, "code": c})
    new = [c for c in accounts if c not in by_code and c not in {m["code"] for m in moved}]
    gone = len(set(by_code) - set(accounts) - {m["base"] for m in moved})   # 가져온 뒤 칩과 같은 셈 — 코드가 바뀐 줄은 빼고
    had = len(((client_accounts.load(name) or {}).get("accounts")) or {})
    old = client_accounts.load(name) or {}
    new_chart = {"accounts": accounts, "credit": chart.get("credit") or [], "kind": chart.get("kind") or "", "custom": old.get("custom") or {}}
    after = client_accounts.overlay_codes(base, new_chart)
    return {"chart": True, "count": len(accounts), "affected": _chart_impact(ctx, name, after, new_chart), "renamed": renamed[:5], "renamed_n": len(renamed),
            "moved": moved[:5], "moved_n": len(moved),
            "new_n": len(new), "gone_n": gone, "had": had, "kind_word": "CSV 파일" if suffix == ".csv" else "",
            # 가져오면 지금 표를 휴지통에 두는지 · 직접 추가는 남는지(열 번째 써 보기 중간: 미리보기에 휴지통 이야기가 없었다)
            "backup": chart_words({"accounts": old.get("accounts") or {}, "source": old.get("source") or ""}) if had else "",
            "custom_n": len(old.get("custom") or {}),
            "unused_n": int((chart.get("skipped") or {}).get("unused") or 0), "unused": chart.get("unused") or [],
            # 코드는 있는데 이름이 빈 자리('회사설정계정과목') — 말없이 빠졌다(열 번째 써 보기 낮음)
            "blank_n": int(chart.get("blank_n") or len(chart.get("blank") or [])), "blank": chart.get("blank") or [],   # 수는 모두(보기는 다섯 줄 — 반박 검토)
            # 직접 추가한 계정이 가져온 표의 같은 코드를 가린다 — 직접 추가가 이긴다(overlay_codes). 미리 알리고 지울지 묻는다(열 번째 써 보기 낮음)
            "custom_over": [{"name": n, "code": c, "imported": accounts[c]} for n, c in sorted((old.get("custom") or {}).items(), key=lambda kv: kv[1])
                            if c in accounts and client_accounts._norm(accounts[c]) != client_accounts._norm(n)],
            "same_name": [{"name": n, "codes": cs, "labels": [labels[c] for c in cs]} for n, cs in same.items()][:5]}


def _sheet_client_rows(ctx, name: str) -> list[dict]:
    from kafa.screen.server import sheet_state
    try:
        rows = sheet_state(ctx)["rows"]
    except Exception:  # noqa: BLE001 — 전표 검토를 못 읽으면 셀 것이 없다
        return []
    return [r for r in rows if r.get("client") in (name, _client_dir_name(name)) and r.get("chosen") and not r.get("exclude")]


def _chart_impact(ctx, name: str, after: dict, chart: dict | None = None) -> dict:
    """계정표를 바꾸면 다시 확인할 건이 되는 전표 검토 — 지금은 고를 수 있는 계정인데 바뀐 표(after {이름: 코드})로는 고를 수 없는 건.
    confirmed: 그중 '확정' 표시가 있는 건 — 추가 · 가져오기 확인 창이 '확정한 N건이 다시 확인할 건으로 바뀝니다'로(일곱 번째 써 보기 중간:
    계정을 추가하자 확정한 2건이 말없이 풀렸다).
    셈은 전표 검토가 고칠 곳을 가리는 것(resolve_account_text — 코드 · 이름 일부 · 대변 쪽)과 같게 — 바꾼 뒤 실제로 풀리는 수(_unconfirm_broken)와
    맞게(검토 뒤 고침: 이름 글자로만 견줘 '813' · '접대비'처럼 고른 건을 잘못 셌다). chart: 바꿀 계정표 — 대변 쪽 코드도 그 표로."""
    from kafa import client_accounts
    from kafa.clients import resolve_account_text
    from kafa.config_loader import _base_credit_side_codes, load_debit_allowed_codes, unusable_debit_codes, using_client
    from kafa.screen import reviewed_store
    if chart is not None:
        credit = client_accounts.overlay_credit(_base_credit_side_codes(ctx.config_dir), chart) - load_debit_allowed_codes(ctx.config_dir)
    else:
        with using_client(name):
            credit = unusable_debit_codes(ctx.config_dir)
    hit = [r for r in _sheet_client_rows(ctx, name)
           if not r.get("problem") and resolve_account_text(r["chosen"], ctx.config_dir, codes=after, credit=credit)[0] is None]
    try:
        marks = reviewed_store.load(_paths(ctx).internal)
    except reviewed_store.StoreError:
        marks = {}
    done = [r for r in hit if reviewed_done(marks, r)]
    return {"rows": len(hit), "confirmed": len(done), "names": sorted({r["chosen"] for r in hit})[:3]}


# 계정표를 바꿔 '확정' 표시를 거둔 건의 기록 — 계정표가 되돌아오면 그 건만 다시 확정으로(여덟 번째 써 보기 중간).
# {열쇠: {mark: 거둔 표시, code: 그때 고른 계정의 코드, fp: 기록한 뒤 계정표의 지문,
#        chosen · type_chosen · exclude · suggested · type_suggested: 계정표를 바꾸기 전 값}}
# 기록은 다음 계정표 바꾸기까지만 — 바꿀 때마다(가져오기 · 직접 추가 · 지우기 · 기본으로 · 휴지통 되살리기 · 기초정보) 그 자리에서
# 되살리거나 지운다. 바꾸기 전 계정표 지문이 기록의 fp 와 다르면(기록을 쓰지 않은 길로 계정표가 바뀌었다) 짐작하지 않고 지운다.
# 담당자가 그 건을 확정하거나 확정을 풀면(/api/reviewed) 그 건의 기록은 지운다 — 담당자가 고른 것이 늘 이긴다(검토 뒤 고침)
CHART_UNCONFIRMED = "chart_unconfirmed.json"
_SNAP = ("chosen", "type_chosen", "exclude", "suggested", "type_suggested")


def _chart_now(ctx, name: str) -> tuple[dict, set, str]:
    """그 수임처의 지금 계정표 — (이름 → 코드, 차변에 못 쓰는 코드, 지문)."""
    import hashlib

    from kafa.config_loader import load_account_codes, unusable_debit_codes, using_client
    with using_client(name):
        codes, credit = load_account_codes(ctx.config_dir), unusable_debit_codes(ctx.config_dir)
    raw = json.dumps([sorted((str(k), str(v)) for k, v in codes.items()), sorted(str(c) for c in credit)], ensure_ascii=False)
    return codes, credit, hashlib.sha1(raw.encode("utf-8")).hexdigest()


def _ok_keys(ctx, name: str) -> dict:
    """계정표를 바꾸기 전 — {fp: 그때 계정표 지문, rows: 고를 수 있는 계정이 든 건 {열쇠: 그때 값(코드 · 고른 계정 · 유형 · 제외 · 추천)}}.
    거둔 확정을 되살릴 때 견준다."""
    from kafa.clients import resolve_account_text
    codes, credit, fp = _chart_now(ctx, name)          # 한 번만 읽는다(건마다 읽으면 느리다)
    out: dict = {}
    for r in _sheet_client_rows(ctx, name):
        if not r.get("problem"):
            out[r["key"]] = {"code": resolve_account_text(r["chosen"], ctx.config_dir, codes=codes, credit=credit)[0], **{k: r.get(k) for k in _SNAP}}
    return {"fp": fp, "rows": out}


def _drop_chart_records(ctx, keys) -> None:
    """그 건들의 '계정표로 거둔 확정' 기록을 지운다 — 담당자가 확정 · 확정 취소를 했다(그 뜻이 이긴다)."""
    from kafa.jsonstore import load_json, save_json
    keys = [str(k) for k in keys or []]
    if not keys:
        return
    path = _paths(ctx).internal / CHART_UNCONFIRMED
    recs = load_json(path, {}) or {}
    if any(k in recs for k in keys):
        for k in keys:
            recs.pop(k, None)
        try:
            save_json(path, recs)
        except OSError:
            pass


def _move_chart_records(ctx, old_dir: str, new_dir: str | None, renamed: dict | None = None, *, merge: bool = False) -> dict:
    """'옛폴더/…' 기록을 '새폴더/…'로(이름 바꾸기 · 합치기 — reviewed_store.move_prefix 와 같게). new_dir 이 None 이면 빼서 돌려준다
    (수임처 삭제 — 휴지통 묶음에 두었다가 되살리면 돌려놓는다)."""
    from kafa.jsonstore import load_json, save_json
    from kafa.screen.reviewed_store import _new_key
    if not old_dir or old_dir == new_dir:
        return {}
    path = _paths(ctx).internal / CHART_UNCONFIRMED
    recs = load_json(path, {}) or {}
    pre = old_dir + "/"
    olds = [k for k in recs if k.startswith(pre)]
    if not olds:
        return {}
    out = {}
    for k in olds:
        v = recs.pop(k)
        if new_dir is None:
            out[k] = v
            continue
        nk = new_dir + "/" + _new_key(k[len(pre):], renamed)
        if merge and nk in recs:
            continue
        recs[nk] = v
    save_json(path, recs)
    return out


def _move_question_rows(paths, old_dir: str = "", new_dir: str = "", renamed: dict | None = None, *, keys: dict | None = None) -> int:
    """AI 질문마다 걸린 전표 검토 건 키(_내부/_exam/question_rows.json)를 이름 바꾸기 · 합치기 · 달별 나누기를 따라 옮긴다 —
    옛 키 그대로면 남은 건도 '물을 것이 없습니다'가 됐다(아홉 번째 써 보기 중간 반박 검토). keys: 열쇠 대응표(나눈 파일). 바꾼 키 수."""
    from kafa.recommend.host_picks import KEY_DIR, QUESTION_ROWS
    from kafa.screen.reviewed_store import _new_key
    path = Path(paths.internal) / KEY_DIR / QUESTION_ROWS
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    if not isinstance(data, dict):
        return 0
    pre = old_dir + "/" if old_dir and old_dir != new_dir else ""

    def move(k: str) -> str:
        if keys and k in keys:
            return str(keys[k])
        if pre and k.startswith(pre):
            return new_dir + "/" + _new_key(k[len(pre):], renamed)
        return k
    n, out = 0, {}
    for qid, ks in data.items():
        got = []
        for k in ks if isinstance(ks, list) else []:
            nk = move(str(k))
            n += nk != k
            if nk not in got:
                got.append(nk)
        out[qid] = got
    if n:
        try:
            path.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
        except OSError:
            return 0
    return n


def _restore_unconfirmed(ctx, name: str, marks: dict, fp_before: str, fp_after: str) -> dict:
    """앞서 계정표를 바꿔 거둔 '확정' 표시 — 그 건이 지금 다시 고를 수 있고(고칠 곳 아님) 고른 계정이 그때와 같은 코드이며,
    고른 계정 · 유형 · 제외 · 추천 · 날짜 · 합계가 그때 그대로이고, 지금 표시가 없을 때만 되살린다. 짐작하지 않는다 — 하나라도 다르면 되살리지 않는다.
    기록은 바로 앞 계정표(fp_before)에서 적은 것만 쓴다 — 그 사이 기록을 쓰지 않은 길로 계정표가 바뀌었으면 지운다.
    아직 고를 수 없는 건의 기록만 새 계정표 지문(fp_after)으로 남기고 나머지는 지운다. {열쇠: 되살린 표시}."""
    from kafa.clients import resolve_account_text
    from kafa.jsonstore import load_json, save_json
    path = _paths(ctx).internal / CHART_UNCONFIRMED
    recs = load_json(path, {}) or {}
    pre = _client_dir_name(name) + "/"
    mine = {k: v for k, v in recs.items() if k.startswith(pre)}
    if not mine:
        return {}
    from kafa.screen.server import sheet_state
    try:
        rows = {r["key"]: r for r in sheet_state(ctx)["rows"] if r.get("key") in mine}
    except Exception:  # noqa: BLE001 — 전표 검토를 못 읽으면 되살리지 않는다 — 기록도 지운다(다음 계정표까지만)
        rows = None
    back: dict = {}
    codes, credit, _ = _chart_now(ctx, name)
    for k, rec in mine.items():
        r = rows.get(k) if rows is not None else None
        if (r is None or not isinstance(rec, dict) or rec.get("fp") != fp_before or k in marks
                or any(r.get(f) != rec.get(f) for f in _SNAP)):
            recs.pop(k, None)                           # 없어졌거나 · 그 사이 계정표가 다른 길로 바뀌었거나 · 이미 다시 확정했거나 · 값이 바뀌었다
            continue
        if r.get("problem") or not r.get("chosen") or r.get("exclude"):
            recs[k] = {**rec, "fp": fp_after}           # 아직 고를 수 없는 계정 — 이 계정표까지 기록을 이어 둔다
            continue
        if resolve_account_text(r["chosen"], ctx.config_dir, codes=codes, credit=credit)[0] != rec.get("code") or not reviewed_done({k: rec.get("mark") or ""}, r):
            recs.pop(k, None)                           # 같은 이름이 다른 코드가 됐거나 날짜 · 합계가 달라졌다
            continue
        back[k] = rec["mark"]
        recs.pop(k, None)
    save_json(path, recs)
    if back:
        from kafa.screen import reviewed_store
        try:
            reviewed_store.update(_paths(ctx).internal, put=back)
        except reviewed_store.StoreError:
            return {}
    return back


def _unconfirm_broken(ctx, name: str, before: dict) -> dict:
    """계정표를 바꾼 뒤 — 전에는 고를 수 있던 계정이 이제 계정표에 없는 건의 '확정' 표시를 거둔다(다시 확인할 건 · 상세와 건수가 같게).
    거둔 표시는 기록해 두고, 계정표가 되돌아와 그 건을 그대로 다시 고를 수 있으면 되살린다(_restore_unconfirmed — 여덟 번째 써 보기 중간).
    before: 바꾸기 전 _ok_keys. 계정표를 바꾸는 길은 모두 이것을 부른다 — 앞 기록은 여기서 되살리거나 지운다(다음 계정표까지만, 검토 뒤 고침).
    {keys: 그 건들(화면이 changed_keys 로 받아 그 자리에서 거둔다), confirmed: 그중 확정했던 수, restored: {되살린 열쇠: 표시}}."""
    from kafa.jsonstore import load_json, save_json
    from kafa.screen import reviewed_store
    name = str(name or "").strip()
    before = before if isinstance(before, dict) else {}
    ok_rows = before.get("rows") or {}
    rows = [r for r in _sheet_client_rows(ctx, name) if r["key"] in ok_rows and r.get("problem")]
    done = 0
    try:
        marks = reviewed_store.load(_paths(ctx).internal)
    except reviewed_store.StoreError:
        return {"keys": [r["key"] for r in rows], "confirmed": 0, "restored": {}}
    _, _, fp_after = _chart_now(ctx, name)
    try:
        restored = _restore_unconfirmed(ctx, name, marks, str(before.get("fp") or ""), fp_after)
    except OSError:
        restored = {}
    if rows:
        had = [r for r in rows if reviewed_done(marks, r)]
        done = len(had)
        try:
            if had:                                     # 거두기 전에 기록 — 계정표가 되돌아오면 이 건만 되살린다
                path = _paths(ctx).internal / CHART_UNCONFIRMED
                recs = load_json(path, {}) or {}
                for r in had:
                    snap = ok_rows.get(r["key"])
                    if isinstance(snap, dict):
                        recs[r["key"]] = {"mark": marks[f"{r.get('file') or ''}#{r.get('row')}"], "fp": fp_after, **snap}
                save_json(path, recs)
            reviewed_store.update(_paths(ctx).internal, drop=[r["key"] for r in rows])
        except (reviewed_store.StoreError, OSError):
            done = 0
    return {"keys": [r["key"] for r in rows], "confirmed": done, "restored": restored}


def _with_changed(res: dict, got: dict) -> dict:
    """rematch_after_chart 결과의 changed_keys 에 거둔 열쇠를 더한다 — unconfirmed: 확정했다가 다시 확인할 건이 된 수.
    되살린 건(restored)은 changed_keys 에서 빼고 reviewed_back 으로 — 화면이 그 '확정' 표시를 다시 단다."""
    if got["keys"]:
        res = {**res, "changed_keys": sorted(set(res.get("changed_keys") or []) | set(got["keys"])),
               "recheck": len(got["keys"]), "unconfirmed": got["confirmed"]}
    back = got.get("restored") or {}
    if back:
        res = {**res, "changed_keys": sorted(set(res.get("changed_keys") or []) - set(back)), "reviewed_back": back,
               "restored": len(back)}
    return res


def client_accounts_add(ctx, name: str, account: str, code, force: bool = False) -> dict:
    """직접 추가 — 이미 그 수임처 계정표(기본표 + 가져온 표)에 있는 코드면 바로 쓰지 않고 묻는다(force 로 다시) — 전에는 811 (판)복리후생비 같은
    기본 계정을 말없이 덮어써 그 수임처에서 사라졌다(H7). 대변 쪽 계정(미지급비용 · 현금 등)의 코드는 비용 계정으로 쓰지 않는다."""
    from kafa import client_accounts
    from kafa.config_loader import load_account_codes, load_credit_side_codes, using_client
    client = str(name or "").strip()
    try:
        probe = int(str(code).strip())
    except (ValueError, TypeError):
        probe = None
    if probe is not None:
        with using_client(client):
            codes = load_account_codes(ctx.config_dir)
            credit = set(load_credit_side_codes(ctx.config_dir) or [])
        if probe in credit:
            raise ActionError(f"코드 {probe} — 대변 쪽 계정(미지급비용 · 현금 같은 것)의 코드라 비용 계정으로 쓸 수 없습니다. 다른 코드를 적어 주세요.")
        same = sorted({n for n, c in codes.items() if c == probe and n.startswith("(")} or {n for n, c in codes.items() if c == probe})
        bare = lambda t: re.sub(r"^\([^)]*\)", "", re.sub(r"\s+", "", str(t or "")))   # (판) 같은 앞 표시 · 칸만 떼고 이름 전체로
        if same and any(bare(n) == bare(account) for n in same):   # 이름 · 코드가 같은 계정 — 넣어도 '다른 것'으로 칠해질 뿐(전체 써 보기 낮음)
            raise ActionError(f"'{same[0]}' {probe} — 이미 계정표에 있는 계정입니다. 따로 넣지 않아도 고를 수 있습니다.")
        if same and not force:
            # 이 코드로 고른 전표 검토 건 — 추가하면 그 이름은 이 수임처에서 고를 수 없어 다시 확인할 건이 된다(일곱 번째 써 보기 중간)
            from kafa.config_loader import _base_account_codes
            from kafa.io_wehago.account_sheet import band_marker
            chart = client_accounts.load(client) or {"accounts": {}, "credit": [], "custom": {}, "kind": ""}
            nm = client_accounts._norm(account)
            nm = nm if nm.startswith("(") else band_marker(probe) + nm
            new_chart = {**chart, "custom": {**{k: v for k, v in chart["custom"].items() if v != probe}, nm: probe}}
            after = client_accounts.overlay_codes(_base_account_codes(ctx.config_dir), new_chart)
            return {"ok": False, "exists": {"code": probe, "name": same[0]}, "affected": _chart_impact(ctx, client, after, new_chart)}
    before_ok = _ok_keys(ctx, client)
    try:
        num = int(str(code).strip())
        data = client_accounts.add_custom(str(name or "").strip(), str(account or ""), num)
    except (ValueError, TypeError) as e:
        raise ActionError(str(e) if isinstance(e, ValueError) and "invalid literal" not in str(e)
                          else "계정 코드는 세 자리 숫자입니다(예: 810)") from e
    added = next(n for n, c in data["custom"].items() if c == num)       # 원가구분 접두가 붙은 이름
    res = rematch_after_chart(ctx, client)
    return {"ok": True, "name": added, "code": num, "accounts": client_accounts_summary(ctx, name),
            **_with_changed(res, _unconfirm_broken(ctx, client, before_ok))}


def client_accounts_remove_custom(ctx, name: str, account: str) -> dict:
    from kafa import client_accounts
    before_ok = _ok_keys(ctx, str(name or "").strip())
    client_accounts.remove_custom(str(name or "").strip(), str(account or ""))
    res = rematch_after_chart(ctx, name)
    return {"ok": True, "accounts": client_accounts_summary(ctx, name), **_with_changed(res, _unconfirm_broken(ctx, str(name or "").strip(), before_ok))}


def client_accounts_reset(ctx, name: str) -> dict:
    """가져온 계정표 · 직접 추가한 계정을 지우고 기본 계정표로 — 지운 것은 휴지통 yaml 에."""
    import yaml

    from kafa import client_accounts
    name = str(name or "").strip()
    before_ok = _ok_keys(ctx, name)
    chart = client_accounts.remove(name)
    if not chart:
        raise ActionError("이 수임처는 기본 계정표를 쓰고 있습니다.")
    keep = _trash(ctx, "계정과목") / f"{datetime.now().strftime('%Y%m%d-%H%M%S')}_{_client_dir_name(name)}.yaml"
    keep.write_text(yaml.safe_dump({name: chart}, allow_unicode=True), encoding="utf-8")
    res = rematch_after_chart(ctx, name)
    return {"ok": True, "accounts": None, **_with_changed(res, _unconfirm_broken(ctx, name, before_ok))}


def _known_elsewhere(ctx, name: str) -> bool:
    """받은자료 폴더 · 조사표에는 없지만 기본 정보 · 처리 이력 · 지금 전표 검토에 남아 있는 수임처인가
    (폴더를 탐색기에서 지운 경우) — 상세 화면은 열어 주고 '폴더 없음'을 알린다."""
    from kafa.client_info import load_all as load_info
    if name in load_info():
        return True
    if name in _removed_clients(ctx):                # 프로그램에서 삭제한 곳 — 이력이 남아 있어도 열지 않는다
        return False
    db = _paths(ctx).internal / "kafa.db"
    if db.exists():
        from kafa.store.db import VoucherStore
        with VoucherStore(db) as store:
            if store.has_client(name):
                return True
    return _client_sheet_stats(ctx, name)["rows"] > 0


def reviewed_done(marks: dict, r: dict) -> bool:
    """그 건에 '확정' 표시가 있나 — 화면 markDone 과 같은 셈(그대로 표시 '날짜|합계' 또는 묶어 둔 표시 '?…'가 지금 값과 같을 때)."""
    from kafa.desk import _EXCLUDE_WORDS
    v = marks.get(f"{r.get('file') or ''}#{r.get('row')}")
    if not v:
        return False
    fp = f"{r.get('date') or ''}|{r.get('total') or ''}"
    if v == fp:
        return True
    ex = r.get("exclude")
    ex = ex if isinstance(ex, bool) else str(ex or "").strip().lower() in _EXCLUDE_WORDS
    return v.startswith("?") and v == f"?{fp}|{r.get('chosen') or ''}|{1 if ex else 0}|{r.get('type_chosen') or ''}"


def reviewed_state(ctx) -> dict:
    """'확정' 표시와 판(version) — 화면은 자기가 본 판보다 옛 판을 버린다(검토 뒤 고침)."""
    from kafa.screen import reviewed_store
    try:
        marks, ver = reviewed_store.load_versioned(_paths(ctx).internal)
    except reviewed_store.StoreError as e:
        raise ActionError(str(e)) from None
    return {"marks": marks, "version": ver}


def reviewed_update(ctx, put=None, drop=None, migrate=None) -> dict:
    """화면의 '확정' 표시 바뀐 것만(put · drop). migrate: 브라우저 저장소에 있던 옛 표시 — 처음 한 번, 이미 있는 열쇠는 그대로.
    파일을 읽지 못하면 쓰지 않고 그 말을 화면에(검토 뒤 고침 — 예전에는 빈 표시 위에 써 모두 지워졌다)."""
    from kafa.screen import reviewed_store
    internal = _paths(ctx).internal
    clean = lambda m: {str(k): v for k, v in (m or {}).items() if isinstance(v, str) and v and len(str(k)) < 600} if isinstance(m, dict) else {}
    drops = [str(k) for k in (drop or []) if isinstance(k, str)]
    try:
        if migrate:
            reviewed_store.update(internal, clean(migrate), only_new=True)
        had = reviewed_store.load(internal)
        marks, ver = reviewed_store.update_versioned(internal, clean(put), drops)
    except reviewed_store.StoreError as e:
        raise ActionError(str(e)) from None
    except OSError as e:
        raise ActionError("'확정' 표시를 저장하지 못했습니다(_내부 폴더를 쓸 수 없습니다) — 다시 해 주세요.") from e
    # 담당자가 확정하거나 확정을 푼 건 — 계정표로 거둔 확정 기록은 지운다(그 뒤 계정표가 되돌아와도 담당자 뜻대로 — 검토 뒤 고침).
    # 서버가 이미 거둔 표시를 화면이 따라 지우는 것(이미 없는 열쇠)은 담당자 뜻이 아니다 — 기록은 그대로
    _drop_chart_records(ctx, list(clean(put)) + [k for k in drops if k in had])
    return {"ok": True, "count": len(marks), "version": ver, **({"marks": marks} if migrate else {})}


def _client_sheet_stats(ctx, name: str) -> dict:
    """이번 전표 검토에서 이 수임처 건 — 전체 · 골라야 함(계정 빈 칸) · 추천됨(확정 전) · 확정 · 올리지 않음.
    확정은 '확정' 표시(_내부/reviewed.json)로 센다 — 전표 검토 · 보드와 같은 셈(여섯 번째 써 보기 중간: 상세만 확정한 건을 '추천 검토'로 셌다)."""
    from kafa.desk import find_sheet, read_sheet
    from kafa.screen import reviewed_store
    sheet = find_sheet(_paths(ctx))
    out = {"rows": 0, "pick": 0, "reco": 0, "done": 0, "excl": 0}
    if sheet is None:
        return out
    try:
        rows = [r for r in read_sheet(sheet) if str(r.get("client") or "") == name]
    except Exception:  # noqa: BLE001 — 전표 검토가 깨져도 상세 화면은 그린다
        return out
    out["months"] = {}                                   # 달마다 건수 — 작업 화면 '10월분 전표 검토 N건'(다섯 번째 써 보기)
    try:
        marks = reviewed_store.load(_paths(ctx).internal)
    except reviewed_store.StoreError:
        marks = {}                                       # 표시 파일을 못 읽으면 확정 전으로 센다(상세 화면은 그린다)
    out["months_left"] = {}                              # 달마다 남은 건(확정 · 제외 빼고) — 다 끝낸 달 띠를 바꾸게(열 번째 써 보기 중간)
    for r in rows:
        out["rows"] += 1
        m = str(r.get("date") or "")[:7]
        ok_m = bool(re.fullmatch(r"\d{4}-\d{2}", m))
        if ok_m:
            out["months"][m] = out["months"].get(m, 0) + 1
        if str(r.get("exclude") or "").strip():
            out["excl"] += 1
        elif reviewed_done(marks, r):
            out["done"] += 1
        elif r.get("chosen"):
            out["reco"] += 1
            if ok_m:
                out["months_left"][m] = out["months_left"].get(m, 0) + 1
        else:
            out["pick"] += 1
            if ok_m:
                out["months_left"][m] = out["months_left"].get(m, 0) + 1
    return out


def _prompt_view(ctx, name: str, prof: dict) -> dict:
    """상세 화면의 AI 지시 — 요약도 지금 이름 목록으로 다시 가린 것만, 실제로 AI 에 갈 가린 글, 모양으로 찾아 가린 낱말(이 PC 화면에만)."""
    text = str(prof.get("prompt") or "")
    if not text:
        return {"prompt_summary": "", "prompt_sent": "", "prompt_guessed": []}
    try:
        names = _known_names(ctx, name)
        sent, guessed = _prompt_sent(ctx, name, text, names)
        summary = str(prof.get("prompt_summary") or "")
        summary = _prompt_sent(ctx, name, summary, names)[0] if summary else ""   # 예전에 가리지 못하고 만든 요약도 지금 목록으로
    except Exception:  # noqa: BLE001 — 가리지 못하면 보여 주지도 않는다
        return {"prompt_summary": "", "prompt_sent": "", "prompt_guessed": []}
    return {"prompt_summary": summary, "prompt_sent": sent, "prompt_guessed": guessed}


def _client_history(paths, name: str) -> dict:
    from kafa.store.db import VoucherStore
    db = paths.internal / "kafa.db"
    if not db.exists():
        return {"vouchers": 0, "periods": 0, "latest": "", "father": 0, "months": []}
    with VoucherStore(db) as store:
        out = store.client_summary(name)
        out["months"] = store.client_periods(name)        # 상세 › 처리 이력 표(달별 수치)
        return out


_VENDOR_CACHE: dict = {}                   # 받은 파일의 거래처 이름 — (경로, 바뀐 때, 크기)마다 한 번만 읽는다(이 PC 메모리에만)
_SHEET_NAMES_CACHE: dict = {}              # 전표 검토의 거래처 이름 — 같은 (경로, 바뀐 때, 크기)면 다시 읽지 않는다(한 벌만)
_NAMES_MEMO = contextvars.ContextVar("kafa_known_names_memo", default=None)   # 한 요청 안에서 가릴 이름 목록을 한 번만 모은다


def _inbox_vendor_names(paths) -> set:
    """모든 수임처의 받은 파일(처리 전 · 처리함)에 적힌 거래처 이름 — 가리기 목록용(밖으로 내보내지 않는다)."""
    from kafa.io_wehago.reader import blank_word, read_download_xlsx
    out: set = set()
    if not paths.inbox.is_dir():
        return out
    seen: set = set()
    for f in sorted(paths.inbox.glob("*/*")):
        if not f.is_file() or f.suffix.lower() not in DATA_EXT or f.name.startswith("~$"):
            continue
        try:
            st = f.stat()
        except OSError:
            continue
        key = (str(f), st.st_mtime_ns, st.st_size)
        got = _VENDOR_CACHE.get(key)
        if got is None:
            try:
                got = frozenset(str(r.거래처).strip() for r in read_download_xlsx(f) if r.거래처 and not blank_word(r.거래처))
            except Exception:  # noqa: BLE001 — 위하고 파일이 아니거나 깨졌으면 그 파일만 빠진다
                got = frozenset()
            _VENDOR_CACHE[key] = got
        seen.add(key)
        out |= got
    for k in [k for k in _VENDOR_CACHE if k not in seen]:   # 지웠거나 바뀐 파일의 옛 항목은 버린다(메모리가 쌓이지 않게 — 검토 후속)
        _VENDOR_CACHE.pop(k, None)
    return out


def _sheet_vendor_names(ctx) -> set:
    """지금 전표 검토의 거래처 이름(모든 수임처) · 받은 답 · 직접 찾은 가게 이름 — 가리기 목록용."""
    from kafa.desk import find_sheet, read_sheet
    out: set = set()
    sheet = find_sheet(_paths(ctx))
    if sheet is not None:
        try:
            st = sheet.stat()
            key = (str(sheet), st.st_mtime_ns, st.st_size)
            got = _SHEET_NAMES_CACHE.get(key)
            if got is None:
                got = set()
                for r in read_sheet(sheet):
                    v = re.sub(r"\s*\(거래처등록\)$", "", str(r.get("vendor") or "")).strip()
                    if v and not v.startswith("(이름 없음"):
                        got.add(v)
                _SHEET_NAMES_CACHE.clear()
                _SHEET_NAMES_CACHE[key] = frozenset(got)
            out |= got
        except Exception:  # noqa: BLE001 — 읽지 못하면(열림 · 옛 형식) 그것만 빠진다
            pass
    for a in _load_answers(ctx):
        v = str(a.get("merchant") or "").strip()
        if v:
            out.add(v)
    return out


def _known_names(ctx, name: str) -> set:
    """AI에게 보내기 전에 가릴 이름 — 수임처 이름 전부 · 모든 수임처의 대표 · 기초정보 거래처 · 처리 이력의 거래처 ·
    지금 전표 검토와 받은 파일의 거래처 · 받은 답의 가게(전체 시스템 네 번째 써 보기 중간: 그 수임처 이력에만 기대어 다른 곳 이름이
    그대로 갔다). 이력을 못 열면(잠김 · 깨짐) 나머지만 — 지시 저장 · 자동 묻기 자체는 막지 않는다."""
    memo = _NAMES_MEMO.get()
    if memo is not None and "names" in memo:                # 지시 저장 한 번에 세 번 모으던 것을 한 번으로(검토 후속 — 속도)
        return set(memo["names"])
    got = _collect_known_names(ctx)
    if memo is not None:
        memo["names"] = frozenset(got)
    return got


def _collect_known_names(ctx) -> set:
    """_known_names 의 실제 모으기 — 모든 수임처 몫(그 수임처 몫은 이 안에 든다)."""
    from kafa.recommend.host_picks import known_names
    from kafa.store.db import VoucherStore
    paths = _paths(ctx)
    out: set = set()
    for part in (lambda: _sheet_vendor_names(ctx), lambda: _inbox_vendor_names(paths)):
        try:
            out |= part()
        except Exception:  # noqa: BLE001
            pass
    db_path = paths.internal / "kafa.db"
    if db_path.exists():
        try:
            with VoucherStore(db_path) as store:
                return out | known_names(db=store, config_dir=ctx.config_dir)   # client 없이 = 모든 수임처의 거래처 · 사람 · 기초정보
        except Exception:  # noqa: BLE001
            pass
    return out | known_names(config_dir=ctx.config_dir)


def _prompt_sent(ctx, name: str, text: str, names=None) -> tuple[str, list[str]]:
    """그 수임처 지시가 AI 에 갈 모양(가린 글)과 목록에 없어 모양으로 찾아 가린 낱말."""
    from kafa.recommend.host_picks import clean_note_report, people_of
    names = _known_names(ctx, name) if names is None else names
    return clean_note_report(text, name, names=names, people=people_of(name), config_dir=ctx.config_dir)


def client_prompt_save(ctx, name: str, prompt: str) -> dict:
    """수임처 지시(원문)를 저장하고 AI 요약을 만든다. AI에게는 이름 · 숫자를 가린 글만 간다.
    키가 없거나 요약이 안 되면 앞부분을 요약 대신 보인다."""
    token = _NAMES_MEMO.set({})                                # 이 저장 동안 가릴 이름 목록은 한 번만 모은다
    try:
        return _client_prompt_save(ctx, name, prompt)
    finally:
        _NAMES_MEMO.reset(token)


def _client_prompt_save(ctx, name: str, prompt: str) -> dict:
    from kafa.clients_cli import _save
    from kafa.config_loader import load_clients
    from kafa.recommend.claude_auto import ClaudeKeyError, summarize_note
    name = str(name or "").strip()
    client_detail(ctx, name)                                   # 없는 수임처면 여기서 멈춘다
    out, defaults, profiles = _client_store()
    prof = dict(profiles.get(name) or {})
    text = str(prompt or "").strip()[:1000]
    from kafa.security import has_secret
    if has_secret(text):                                       # AI 지시에 키를 두지 않는다 — clients.yaml 에 그대로 남고 AI 요약으로도 간다(키 유출 검토)
        raise ActionError("AI 키처럼 보이는 글이 있어 저장하지 않았습니다 — 키는 관리 › 설정 › AI 칸에만 넣어 주세요.")
    note_msg = ""
    if text:
        prof["prompt"] = text
        sent, _guessed = _prompt_sent(ctx, name, text)         # 대표 · 세무서 담당자 이름은 자리 말로, 목록에 없는 이름 모양도 가린다
        try:
            prof["prompt_summary"] = summarize_note(sent, client=ctx.claude_client, config_dir=ctx.config_dir)   # sent 는 이미 가림
        except ClaudeKeyError as e:
            prof["prompt_summary"] = sent[:60] + ("…" if len(sent) > 60 else "")
            # 무엇이 안 됐고 지시는 어떻게 되는지 · 할 일까지(아홉 번째 써 보기 낮음)
            note_msg = ("AI 키가 없어 요약은 만들지 못했습니다 — 지시는 그대로 쓰입니다. 요약을 보려면 관리 › 설정 › AI에서 키를 넣으세요."
                        if "등록되지 않았" in str(e) else f"요약은 만들지 못했습니다({str(e).rstrip('.')}) — 지시는 그대로 쓰입니다.")
    else:
        prof.pop("prompt", None)
        prof.pop("prompt_summary", None)
    profiles[name] = prof
    _save(out, profiles, defaults)
    load_clients.cache_clear()
    return {**client_detail(ctx, name), "ok": True, "message": note_msg}


BASIS_KEYS = ("client_type", "has_employees", "restaurant", "cargo_vehicle", "meal_account")   # 처리 기준 — 바뀌면 전표 검토를 다시 맞춘다


def _basis_changed(before: dict, after: dict) -> bool:
    return any((before or {}).get(k) != (after or {}).get(k) for k in BASIS_KEYS)


def client_save(ctx, name: str, fields: dict, *, new: bool = False, rematch: bool = False) -> dict:
    """수임처 속성 저장(~/.kafa/clients.yaml). new 면 새 수임처 — 받은자료 폴더도 만든다.
    rematch: 처리 기준(직원 · 개인/법인 · 음식점 …)이 바뀌면 그 수임처 전표 검토를 다시 맞춘다(계정표를 바꿀 때처럼 — 고친 칸은 그대로,
    열한 번째 써 보기 중간). 화면의 저장(가벼운 길)만 — 잠금을 잡고 온 무거운 길에서 부르면 잠금을 두 번 기다린다."""
    from kafa.clients import resolve_account_text
    from kafa.clients_cli import _save
    from kafa.config_loader import load_clients, using_client
    name = str(name or "").strip()
    if new:
        _usable_name(name)
    folder = _paths(ctx).inbox / _client_dir_name(name)
    out, defaults, profiles = _client_store()
    load_clients.cache_clear()
    known = name in profiles or folder.is_dir() or name in {str(k) for k in (load_clients(ctx.config_dir).get("clients") or {})}
    if new and known:
        raise ActionError(f"'{name}' 수임처가 이미 있습니다.")
    if not new and not known:
        raise ActionError("그 수임처를 찾지 못했습니다.")
    prof = dict(profiles.get(name) or {})
    prof0 = dict(prof)
    fields = fields or {}
    if "client_type" in fields:
        if fields["client_type"] not in ("corporate", "individual"):
            raise ActionError("개인 · 법인 중에서 고르세요.")
        prof["client_type"] = fields["client_type"]
        if fields.get("client_type_guessed"):              # 고르지 않아 이름((주) 등)으로 짐작한 값 — 정한 값으로 굳히지 않는다(네 번째 써 보기 중간)
            prof["client_type_by"] = "name"
        else:
            prof.pop("client_type_by", None)
    if "has_employees" in fields:
        prof["has_employees"] = bool(fields["has_employees"])
    if "vat_cycle" in fields:                             # 부가세 신고 주기 — 비우면 자동(법인 분기 · 개인 반기)
        from kafa.progress import VAT_CYCLES
        v = str(fields["vat_cycle"] or "").strip()
        if v and v not in VAT_CYCLES:
            raise ActionError("부가세 신고 주기는 분기 · 반기 · 연 중에서 고르세요.")
        if v:
            prof["vat_cycle"] = v
        else:
            prof.pop("vat_cycle", None)
    if "note" in fields:
        note = str(fields["note"] or "").strip()[:200]
        if note:
            prof["note"] = note
        else:
            prof.pop("note", None)
    if "meal_account" in fields:
        text = str(fields["meal_account"] or "").strip()
        if text:
            with using_client(name):
                code, got = resolve_account_text(text, ctx.config_dir)
            if code is None:
                # 칸 밑에 보일 말 — '계정 코드표'가 아니라 계정표, 할 일까지(열한 번째 써 보기 낮음). 화면은 '식대 계정:' 머리로 칸을 안다
                if got.startswith("계정표에"):
                    from kafa.assistant import _josa
                    got = (f"'{text}'{_josa(text, '은')} 계정표에 없습니다 — 목록에서 고르거나, "
                           "이 수임처가 만든 계정이면 계정과목 › [계정 추가]로 먼저 넣으세요")
                raise ActionError(f"식대 계정: {got}")
            prof["meal_account"] = code
        else:
            prof.pop("meal_account", None)
    for key in ("cargo_vehicle", "restaurant"):
        if key in fields:
            if fields[key]:
                prof[key] = True
            else:
                prof.pop(key, None)
    profiles[name] = prof
    _save(out, profiles, defaults)
    folder.mkdir(parents=True, exist_ok=True)
    if new:                                                # 예전 이름 · 지운 곳의 이름으로 새로 만들었다 — 그 이름의 옛 기록이 이 곳을 가리키지 않게(검토 뒤 고침)
        _forget_renamed(ctx, name)
    again = rematch_after_chart(ctx, name) if rematch and not new and _basis_changed(prof0, prof) else {}
    return {"ok": True, **client_detail(ctx, name), **{k: v for k, v in again.items() if k in ("rematched", "changed_keys", "pending", "busy")}}


def pg_file_remove(ctx) -> dict:
    """대행사 조회에 넣은 파일과 그 결과 엑셀 · 조회 기록을 삭제한다(파일은 휴지통으로)."""
    from kafa.lookup.pg_auto import store_path
    from kafa.lookup.pg_file import result_path
    f = _pg_file(ctx)
    if not f:
        raise ActionError("넣은 파일이 없습니다.")
    if ctx.pg_job and ctx.pg_job.running and getattr(ctx, "pg_kind", "") == "file":
        raise ActionError("조회하는 중입니다. 멈춘 뒤 지워 주세요.")
    base = _paths(ctx).base
    stamp = _now_stamp()                           # 파일 · 결과 · 기록을 같은 시각으로 — 되살릴 때 함께 찾는다
    src = _pg_dir(ctx) / "받은파일" / f["name"]
    kept = _to_trash(ctx, src, "대행사조회", stamp) if src.is_file() else None
    res = result_path(base, f["name"])
    if res.is_file():
        _to_trash(ctx, res, "대행사조회", stamp)
    sp = store_path(base)
    data = {}
    if sp.exists():
        try:
            data = json.loads(sp.read_text(encoding="utf-8"))
        except ValueError:
            data = {}
    prefix = f"파일:{f['name']}#"
    gone = {k: v for k, v in data.items() if k.startswith(prefix)}
    if kept is not None:                           # 조회 기록 · 어느 수임처 파일인지도 휴지통에 남긴다(되살릴 수 있게)
        kept.with_name(kept.name + ".json").write_text(
            json.dumps({"meta": {"name": f["name"], "client": f.get("client") or ""}, "records": gone},
                       ensure_ascii=False, indent=1), encoding="utf-8")
    if gone:
        sp.write_text(json.dumps({k: v for k, v in data.items() if not k.startswith(prefix)},
                                 ensure_ascii=False, indent=1), encoding="utf-8")
    ctx.pg_file = None
    _pg_file_meta(ctx, None)
    # 휴지통 자리 — 화면 알림의 [되돌리기]가 바로 되살린다('지웠습니다'라 되살릴 수 없는 줄 알았다 — 열한 번째 써 보기 낮음)
    return {"ok": True, "trash_id": kept.relative_to(_trash_root(ctx)).as_posix() if kept is not None else ""}


# ── 버전 · 업데이트(CI 를 통과한 배포본 — kafa/update.py) ──

def _updater(ctx):
    import kafa.update as default
    return ctx.updater or default


def app_state(ctx) -> dict:
    from dataclasses import asdict
    up = _updater(ctx)
    info = ctx.update_info
    disk, running = up.version(), (ctx.code_version or {})
    # 디스크 커밋이 켜질 때와 다르거나(켜진 채 git pull) 이 프로그램이 업데이트를 받았으면 다시 시작해야 한다.
    # 실행기는 켜질 때 업데이트를 받은 뒤 같은 프로그램으로 화면을 띄운다 — 커밋은 같아 보여도 먼저 불러온 kafa.desk 등은
    # 옛것이라, 새 화면 코드가 새 이름을 찾으면 ImportError 가 났다(2026-12-13 아버님 PC, decisions.md)
    stale = bool(running.get("commit") and disk.get("commit") and running["commit"] != disk["commit"]) \
        or getattr(info, "state", "") == "updated"
    latest = getattr(ctx, "update_latest", None)
    return {"version": disk, "running": running, "stale": stale,     # stale: 코드를 받았는데 다시 시작 안 함
            "update": asdict(info) if info is not None else None,
            # 켜져 있는 동안 확인한 새 버전(받지는 않음) — 화면이 하던 일이 없을 때 적용한다
            "available": asdict(latest) if latest is not None and latest.state == "available" else None,
            # 마지막 확인 결과(uptodate · available · failed …) — 메뉴의 업데이트 단추에만 보인다
            "checked": _checked_word(latest),
            "check_reason": getattr(latest, "reason", "") if latest is not None else "",
            "last": up.last_update(_paths(ctx).base), "can_restart": ctx.restart is not None, "tray": bool(ctx.tray)}


def busy_reason(ctx) -> str:
    """지금 끄거나 다시 시작하면 끊기는 일 — 처리하기 · 업로드본 만들기 · 예약 실행(ctx.lock), 대행사 조회 · 위하고 자동 받기. 없으면 ''."""
    if any(j is not None and getattr(j, "running", False) for j in (ctx.pg_job, ctx.collect_job)):
        return "대행사 조회나 위하고 자동 받기가 진행 중입니다"
    if ctx.lock.locked():
        return "처리하기 · 업로드본 만들기 같은 작업이 진행 중입니다"
    return ""


def _checked_word(info) -> str | None:
    """메뉴 업데이트 단추에 보일 확인 결과 — uptodate · available · paused(일부러 쉼: 개발 브랜치 · 고친 파일 · 갈라짐 · 꺼 둠) ·
    failed(확인 자체를 못 함: 인터넷 · git 오류). 2026-12-19 사용자: 쉬는 것까지 '확인 못 함'으로 보여 헷갈렸다."""
    if info is None:
        return None
    if info.state == "skip":
        return "failed" if getattr(info, "offline", False) else "paused"
    return info.state


def restart_app(ctx) -> dict:
    """프로그램만 다시 시작(새로 받은 코드로) — kafa-app 으로 켰을 때만. 창은 그대로 두고 화면이 다시 붙는다.
    하던 일이 있으면 하지 않는다(끊기면 전표 검토 엑셀이 덜 써질 수 있다 — 다시 누른 바탕화면 아이콘이 부를 때도)."""
    if ctx.restart is None:
        raise ActionError("창을 닫았다가 바탕화면 아이콘으로 다시 열어 주세요.")
    why = busy_reason(ctx)
    if why:
        raise ActionError(f"{why} — 끝난 뒤 다시 시작합니다.")
    ctx.restart()
    return {"ok": True, "restart": True}


def update_check(ctx) -> dict:
    from dataclasses import asdict
    info = _updater(ctx).check()
    ctx.update_latest = info
    return asdict(info)


def update_apply(ctx) -> dict:
    """배포본을 받아 적용한다. kafa-app 으로 켰으면 프로그램을 다시 시작한다(창은 그대로 — 화면이 다시 붙는다)."""
    from dataclasses import asdict
    if any(j is not None and getattr(j, "running", False) for j in (ctx.pg_job, ctx.collect_job)):
        raise ActionError("대행사 조회나 위하고 자동 받기가 진행 중입니다. 끝난 뒤(또는 멈춘 뒤) 업데이트해 주세요.")
    up = _updater(ctx)
    info = up.apply()
    up.record(_paths(ctx).base, info)
    ctx.update_info = info
    if info.state == "failed":
        raise ActionError(info.reason)
    ctx.update_latest = None
    # 새로 받았거나, 이미 받아 둔 새 코드로 아직 다시 시작하지 않았으면(파일만 새것) 다시 시작한다
    stale = bool(app_state(ctx)["stale"])
    restart = (info.state == "updated" or stale) and ctx.restart is not None
    if restart:
        ctx.restart()
    return {**asdict(info), "restart": restart}


# ── 수임처 기본 정보(kafa/client_info.py — 이 PC 에만, 처리 · AI에는 쓰지 않는다) ──

def client_info_form(ctx, name: str) -> dict:
    """기본 정보 수정 창 — 칸 목록과 지금 값(주민등록번호 포함 — 이 PC 화면에만)."""
    from kafa.client_info import ENGAGED, FIELDS, get
    d = client_detail(ctx, name)
    return {"name": d["name"], "client_type": d["client_type"], "type_by_name": d["type_by_name"], "engaged_choices": list(ENGAGED),
            "fields": [{"key": k, "label": label, "group": g, "kind": kind} for k, label, g, kind in FIELDS],
            "values": get(d["name"])}


def client_info_save(ctx, name: str, client_type: str | None, fields: dict) -> dict:
    from kafa.client_info import save
    name = str(name or "").strip()
    client_detail(ctx, name)                                   # 없는 수임처면 여기서 멈춘다
    again: dict = {}
    if client_type:                                            # 사람이 회사구분을 눌렀을 때만 온다 — 이름으로 짐작한 값은 화면이 보내지 않는다(세 번째 써 보기 중간)
        # 개인 ↔ 법인은 처리 기준(BASIS_KEYS) — '처리 기준'에서 바꿀 때처럼 전표 검토를 다시 맞춘다(열한 번째 중간 반박 검토)
        got = client_save(ctx, name, {"client_type": client_type}, rematch=True)
        again = {k: got[k] for k in ("rematched", "changed_keys", "pending", "busy") if k in got}
    warnings = save(name, fields or {})
    from kafa.client_info import get as get_info
    now = get_info(name) or {}
    if now.get("engaged") == "해지" and not now.get("terminated_on"):   # 비워 두면 올해 말까지로 본다(열한 번째 써 보기 높음: 묻지 않고 보드에서 빠졌다)
        warnings = [*warnings, ENDED_NO_DATE]
    return {**client_detail(ctx, name), "ok": True, "warnings": warnings, **again}


ENDED_NO_DATE = "해지 일자가 비어 있습니다 — 올해 말까지 홈 보드에 남깁니다. 해지한 날을 알면 넣어 주세요."


# ── 휴지통 — 지운 것 보기 · 되살리기(2026-12-14 사용자 '휴지통 되살리기') ──
# 지운 것은 _내부/휴지통/<종류>/<시각>_<원래 이름> 으로 옮겨져 있다(_to_trash). 종류로 원래 자리를 안다.
# 수임처를 통째로 지운 것(받은자료 폴더 · 업로드본 · 처리 중간 · 자료요청 · 속성/기본 정보/계정과목 yaml)은 한 묶음으로 되살린다.
# 카드번호 · 주민등록번호는 지울 때 휴지통에도 남기지 않았으니 되살아나지 않는다(다시 넣어야 한다).
_STAMP = re.compile(r"^(\d{8}-\d{6})(?:-\d+)?_(.+)$")      # 겹침 번호는 시각 쪽(-2)에 — 원래 이름의 '_숫자' 는 그대로 둔다
TRASH_KIND = {"받은자료": "넣은 파일", "업로드본": "업로드본", "전표검토": "전표 검토", "수임처": "수임처", CLIENT_GROUP: "수임처",
              "계정과목": "수임처 계정과목", "대행사조회": "대행사 조회 파일", "가져오기_되돌리기": "가져오기 되돌리기"}
_GROUP_PARTS = ("폴더", "업로드본", "처리중간", "자료요청", "대조", "대조기록", "급여전표", "개인카드원본")


_INBOX_SUFFIX = (".xlsx", ".xls", ".csv", ".pdf", ".png", ".jpg", ".jpeg")
EMPTY_INBOX = "받은자료 0개(빈 폴더)"     # '받은자료 폴더'와 '받은자료 1개'가 섞였다 — 늘 개수로(열 번째 써 보기 낮음)


def _group_labels(g: Path, rec: dict) -> list[str]:
    """휴지통 수임처 묶음의 '담긴 것' — 사람이 읽는 이름과 수(받은자료 1개 · 전표 검토 5건 …). 삭제 창과 같은 말로
    (다섯 번째 써 보기 낮음: '등 3가지'인데 마우스를 올리면 4가지였고, 파일 수가 없었다)."""
    def files(sub: str, suffix: tuple = ()) -> int:
        d = g / sub
        return sum(1 for p in d.rglob("*") if p.is_file() and (not suffix or p.suffix.lower() in suffix)) if d.is_dir() else 0
    full = lambda k: any(v for v in (rec.get(k) or {}).values()) if isinstance(rec.get(k), dict) else bool(rec.get(k))   # noqa: E731
    out = []
    if (g / "폴더").exists():
        n = files("폴더", _INBOX_SUFFIX)
        out.append(f"받은자료 {n}개" if n else EMPTY_INBOX)
    if (g / GROUP_SHEET).exists():
        n = (rec.get("sheet") or {}).get("rows") if isinstance(rec.get("sheet"), dict) else None
        k = sum(1 for v in ((rec.get("sheet") or {}).get("reviewed") or {}).values() if v) if isinstance(rec.get("sheet"), dict) else 0
        out.append((f"전표 검토 {n}건" + (f"(확정 {k})" if k else "")) if isinstance(n, int) and n else "전표 검토")   # 확정 수도(일곱 번째 써 보기 낮음)
    if (g / "업로드본").exists():
        n = files("업로드본", (".xls",))
        if n:                                          # 빈 업로드본 폴더는 담긴 것이 아니다 — 늘 개수로(열한 번째 써 보기 중간)
            out.append(f"업로드본 {n}개")
    if any(isinstance(v, dict) and v for v in (rec.get("clients") or {}).values()):
        out.append("조사표 속성")
    if full("info"):
        out.append("기본 정보")
    if full("accounts"):
        out.append("계정과목")
    if full("payroll"):
        out.append("사원 · 급여")
    if any(isinstance(v, dict) and str(v.get("prompt") or "").strip() for v in (rec.get("clients") or {}).values()):
        out.append("AI 지시")
    if (g / "급여전표").exists():
        n = files("급여전표")
        if n:
            out.append(f"급여 전표 {n}개")
    if (g / "개인카드원본").exists():
        out.append("개인카드 원본")
    if (g / "자료요청").exists() or rec.get("answers"):
        out.append("자료요청서 · 받은 답")
    if (g / "처리중간").exists():
        out.append("처리 중간 파일")
    if (g / "대조").exists() or (g / "대조기록").exists():
        out.append("대조표 기록")                  # 삭제 창 · 되살림 알림과 같은 말(열 번째 써 보기 낮음)
    if rec.get("pg"):
        out.append("대행사 조회 기록")
    if rec.get("marks"):
        out.append("위하고 올림 표시")
    if rec.get("aliases"):
        out.append("기억한 이름")
    return out


def _split_stamp(name: str) -> tuple[str, str]:
    """'20261214-101500_11월.xlsx' → ('2026-12-14 10:15', '11월.xlsx')."""
    m = _STAMP.match(name)
    if not m:
        return "", name
    s = m.group(1)
    return f"{s[:4]}-{s[4:6]}-{s[6:8]} {s[9:11]}:{s[11:13]}", m.group(2)


def _trash_root(ctx) -> Path:
    return _paths(ctx).internal / TRASH


def _sheet_trash_info(p: Path) -> dict:
    """휴지통의 전표 검토 사본 — 담긴 건수와 달(수임처 하나만 지운 사본이면 그 수임처 건만). 읽지 못하면 빈 값."""
    if p.suffix.lower() != ".xlsx":
        return {}
    try:
        import openpyxl

        from kafa.desk import SHEET, _txt
        m = re.search(r"_(.+)삭제전\.xlsx$", _split_stamp(p.name)[1])
        who = m.group(1) if m else ""
        wb = openpyxl.load_workbook(p, read_only=True)
        try:
            ws = wb[SHEET] if SHEET in wb.sheetnames else wb.worksheets[0]
            it = ws.iter_rows(values_only=True)
            head = {_txt(v): i for i, v in enumerate(next(it, ()) or ()) if _txt(v)}
            n, months = 0, set()
            for row in it:
                get = lambda k: _txt(row[head[k]]) if k in head and head[k] < len(row) else ""   # noqa: E731
                if who and not (get("수임처") == who or get("파일").startswith(who + "/")):
                    continue
                if not get("파일"):
                    continue
                n += 1
                d = get("거래일자")
                if re.match(r"^\d{4}-\d{2}", d):
                    months.add(d[:7])
        finally:
            wb.close()
        return {"rows": n, "months": sorted(months)}
    except Exception:  # noqa: BLE001 — 사본이 깨졌어도 목록은 그린다
        return {}


def trash_list(ctx) -> dict:
    """휴지통에 있는 것 — 최근 지운 것부터. 수임처 삭제는 한 줄(묶음)로."""
    import yaml
    root = _trash_root(ctx)
    items: list[dict] = []
    if not root.is_dir():
        return {"items": []}

    def add(p: Path, sub: str, **extra):
        when, orig = _split_stamp(p.name)
        items.append({"id": p.relative_to(root).as_posix(), "sub": sub, "kind": TRASH_KIND.get(sub.split("/")[0], sub),
                      "name": orig, "when": when, "folder": p.is_dir(), **extra})

    for top in sorted(root.iterdir()):
        if not top.is_dir():
            continue
        sub = top.name
        if sub == "업로드본":                                  # 같은 때 지운 묶음(업로드본 · 나눈 part · 검토 리포트)은 한 줄로(두 번째 써 보기 낮음)
            bunch: dict[tuple, list] = {}
            for p in sorted(top.rglob("*")):
                if p.is_file() and _STAMP.match(p.name):
                    bunch.setdefault((p.parent, p.name.split("_", 1)[0]), []).append(p)
            for (parent, _stamp), fs in bunch.items():
                fs.sort(key=lambda f: (not f.name.lower().endswith(".xls"), f.name))
                rel = parent.relative_to(top).parts
                add(fs[0], sub, client=rel[0] if rel else "", period=rel[1] if len(rel) > 1 else "",
                    restorable=True, together=len(fs) - 1,
                    # 나눈 업로드본 · 검토 리포트를 따로 — 줄에 '검토 리포트 등 2개'라 했다(열 번째 써 보기 낮음)
                    more_parts=sum(1 for f in fs[1:] if f.name.lower().endswith(".xls")),
                    reports=sum(1 for f in fs[1:] if not f.name.lower().endswith(".xls")))
                undone = _undone_record(parent, _stamp)
                if undone is not None:                        # [되돌려 다시 고르기]로 간 것 — 원본은 받은자료로 돌아갔다(여덟 번째 써 보기 높음)
                    items[-1].update({"kind": "되돌린 업로드본", "undone": True, "rows": int(undone.get("rows") or 0)})
        elif sub == "받은자료":
            for p in sorted(top.rglob("*")):
                if p.is_file() and _STAMP.match(p.name) and not p.name.endswith((SHEET_SIDE, SHEET_SIDE_INFO)):   # 파일 옆 전표 검토는 파일과 한 줄
                    rel = p.parent.relative_to(top).parts
                    add(p, sub, client=rel[0] if rel else "", period=rel[1] if len(rel) > 1 else "",
                        restorable=True)
                    try:                                       # 파일에서 읽은 거래 달 — 줄에 '2026년 11월분 거래'(여덟 번째 써 보기 낮음: 이름으로만 짐작했다)
                        dm = file_month(_paths(ctx), p) if len(rel) <= 1 else ""
                    except Exception:  # noqa: BLE001
                        dm = ""
                    if dm:
                        items[-1]["data_month"] = dm
                    side = p.with_name(p.name + SHEET_SIDE_INFO)   # 함께 들어간 전표 검토 — 줄에 보이지 않았다(여섯 번째 써 보기 낮음)
                    if side.is_file():
                        try:
                            si = json.loads(side.read_text(encoding="utf-8")) or {}
                            items[-1]["sheet_rows"] = int(si.get("rows") or 0)
                            items[-1]["sheet_done"] = sum(1 for v in (si.get("reviewed") or {}).values() if v)
                        except (OSError, ValueError, TypeError):
                            pass
        elif sub == CLIENT_GROUP:
            for g in sorted(top.iterdir()):
                if not (g.is_dir() and _STAMP.match(g.name)):
                    continue
                try:
                    rec = yaml.safe_load((g / GROUP_RECORD).read_text(encoding="utf-8")) or {}
                except (OSError, ValueError, yaml.YAMLError):
                    rec = {}
                parts = [x for x in _GROUP_PARTS if (g / x).exists()] + (["전표 검토"] if (g / GROUP_SHEET).exists() else [])
                if any(rec.get(k) for k in ("clients", "info", "accounts", "answers", "pg", "marks", "aliases")):
                    parts.append("기록")
                # 무엇이 담겼는지 — 삭제 창이 말한 계정과목 · 사원 · 급여 · AI 지시가 '담긴 것'에 없었다(네 번째 써 보기 낮음)
                full = lambda k: any(v for v in (rec.get(k) or {}).values()) if isinstance(rec.get(k), dict) else bool(rec.get(k))   # noqa: E731
                if full("accounts"):
                    parts.append("계정과목")
                if full("payroll"):
                    parts.append("사원 · 급여")
                if any(isinstance(v, dict) and str(v.get("prompt") or "").strip() for v in (rec.get("clients") or {}).values()):
                    parts.append("AI 지시")
                if not parts:
                    continue
                name = str(rec.get("name") or _split_stamp(g.name)[1])
                add(g, sub, client=name, parts=parts, restorable=True)
                items[-1]["name"] = name
                items[-1]["labels"] = _group_labels(g, rec)
                if rec.get("merged_into"):                    # 합치기로 생긴 묶음 — 종류에 어디로 합쳤는지(여덟 번째 써 보기 낮음)
                    into = str(rec["merged_into"])
                    items[-1]["kind_label"] = f"합침({into}{_ro(into)})"
                    items[-1]["merged_into"] = into
                    # 파일은 남는 쪽으로 옮겨 '담긴 것'이 빈칸이었다(열 번째 써 보기 낮음) — 남은 것과 옮긴 곳을 적는다
                    # 업로드본 · 처리 이력은 되살리면 돌아온다 — '옮긴 파일은 ○○에'가 합치기 알림과 반대로 읽혔다(열한 번째 써 보기 중간)
                    left = items[-1]["labels"] or ["기본 정보"]
                    items[-1]["labels"] = left[:-1] + [f"{left[-1]}(받은자료 · 카드는 {into}에 남음)"]
        elif sub == "수임처":                                   # 예전(2026-12-14 이전) 방식 — 조각마다 따로 놓였다
            groups: dict[tuple, dict] = {}
            for p in sorted(top.rglob("*")):
                if p.parent != top and p.parent.parent != top:
                    continue
                if not _STAMP.match(p.name) or (p.parent != top and p.parent.name not in ("업로드본", "처리중간", "자료요청")):
                    continue
                when, orig = _split_stamp(p.name)
                if p.parent.name == "자료요청":                    # 어느 수임처 것인지 기록이 없다 — 하나씩 따로
                    add(p, "수임처/자료요청", restorable=True)
                    items[-1]["kind"] = "자료요청서"
                    continue
                part = "폴더" if p.parent == top and p.is_dir() else "기록" if p.suffix == ".yaml" and p.parent == top else p.parent.name
                dirname = orig[:-5] if part == "기록" else orig
                key = (dirname, when[:16])
                g = groups.setdefault(key, {"parts": []})
                g["parts"].append(part)
                g.setdefault("id", p.relative_to(root).as_posix())
                g["name"], g["when"] = dirname, when
            for g in groups.values():
                items.append({"id": g["id"], "sub": "수임처", "kind": "수임처", "name": g["name"], "when": g["when"],
                              "client": g["name"], "parts": sorted(set(g["parts"])), "restorable": True})
        elif sub == "전표검토":
            for p in sorted(top.iterdir()):
                if _STAMP.match(p.name):
                    add(p, sub, restorable=True, **_sheet_trash_info(p))   # 건수 · 달(세 번째 써 보기 중간: '담긴 것 · 달'이 '—')
        elif sub == "계정과목":
            for p in sorted(top.iterdir()):
                if p.suffix == ".yaml" and _STAMP.match(p.name):
                    when, orig = _split_stamp(p.name)
                    # 속 이름('다온인쇄소_바꾸기전') 대신 수임처 · 계정 수 · 가져온 파일로(두 번째 써 보기 — 알아볼 수 없었다)
                    try:
                        data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
                    except (OSError, ValueError, yaml.YAMLError):
                        data = {}
                    who = next(iter(data), "") if isinstance(data, dict) else ""
                    chart = (data.get(who) if who else None) or {}
                    words = chart_count_words(chart) or "계정 0"
                    src = str(chart.get("source") or "") if isinstance(chart, dict) else ""
                    from kafa import client_accounts as _ca
                    add(p, sub, client=str(who or orig[:-5]), restorable=True,
                        busy=bool(who and _ca.load(str(who))))          # 지금 계정표가 있다 — 되살리면 바꿔 끼운다(묻고)
                    # 수는 어디서나 '가져온 4 · 직접 추가 1'(열 번째 써 보기 낮음: 휴지통만 둘을 더해 '계정 5개')
                    items[-1]["name"] = f"계정표({words})" + (f" · {Path(src).name}" if src else "") + (" · 바꾸기 전 표" if orig.endswith("_바꾸기전.yaml") else "")
        elif sub == "대행사조회":
            for p in sorted(top.iterdir()):
                if p.is_file() and _STAMP.match(p.name) and p.suffix.lower() != ".json":
                    add(p, sub, restorable=True)
        else:
            for p in sorted(top.iterdir()):
                if _STAMP.match(p.name):
                    add(p, sub, restorable=False)
    # 같은 분에 지운 것은 나중에 지운 것을 위에 — 분까지만 보면 지운 차례와 반대로 보였다(열 번째 써 보기 낮음). 이름 앞 때(초까지)로 가른다
    items.sort(key=lambda x: (x.get("when") or "", Path(str(x.get("id") or "")).name[:15]), reverse=True)
    return {"items": items}


def _free(dest: Path) -> Path:
    """되살릴 자리에 같은 이름이 있으면 '이름 (되살림).확장자' · '(되살림 2)' …"""
    if not dest.exists():
        return dest
    n = 1
    while True:
        tag = " (되살림)" if n == 1 else f" (되살림 {n})"
        cand = dest.with_name(dest.stem + tag + dest.suffix) if dest.suffix else dest.with_name(dest.name + tag)
        if not cand.exists():
            return cand
        n += 1


def _within(root: Path, p: Path) -> bool:
    try:
        p.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def _merge_back(src: Path, dest: Path, renamed: dict | None = None) -> None:
    """휴지통의 폴더를 원래 자리로 — 그 자리에 이미 폴더가 있으면 파일마다 옮기고(같은 이름은 '(되살림)'), 없으면 통째로.
    renamed: 주면 이름을 바꿔 옮긴 파일을 {src 안 상대 경로: dest 안 상대 경로}로 적는다('/'로 — 업로드본 표시 열쇠 '기간/파일'과 같게)."""
    if not dest.exists():
        dest.parent.mkdir(parents=True, exist_ok=True)
        _move(src, dest)
        return
    for f in sorted(src.rglob("*")):
        if f.is_file():
            t = _free(dest / f.relative_to(src))
            t.parent.mkdir(parents=True, exist_ok=True)
            _move(f, t)
            if renamed is not None and t.name != f.name:
                renamed[f.relative_to(src).as_posix()] = t.relative_to(dest).as_posix()
    shutil.rmtree(src, ignore_errors=True)


def _restore_uploads_and_state(paths, up_src: Path | None, mid_src: Path | None, dirname: str) -> list[str]:
    """수임처 되살리기 — 업로드본 · 처리 중간 파일을 원래 자리로. 지금 같은 수임처 폴더가 있어도 업로드본마다의 '올렸음' 표시 ·
    만든 때(upload_marks · upload_builds)는 지금 것과 합치고, 같은 이름이 있어 '(되살림)'이 붙은 업로드본은 그 이름으로 표시를 옮긴다
    (검토 뒤 고침: 'upload_marks (되살림).json'으로 남아 읽히지 않아 이미 올린 파일이 '올리세요'로 돌아갔다). 되살린 것 이름들."""
    from kafa import progress as pg
    done: list[str] = []
    up_renamed: dict = {}
    if up_src is not None and up_src.exists():
        n_up = sum(1 for f in up_src.rglob("*") if f.is_file() and f.suffix.lower() == ".xls")
        _merge_back(up_src, paths.uploads / dirname, up_renamed)
        if n_up:                                               # 없던 업로드본을 '업로드본'이라 하지 않게 · 개수로(열한 번째 써 보기 중간)
            done.append(f"업로드본 {n_up}개")
    if mid_src is not None and mid_src.exists():
        # 휴지통 쪽 기록(올렸음 · 만든 때)을 먼저 원래 자리 기록과 합쳐 적고, 적은 뒤에만 휴지통 쪽 파일을 지운다(같은 이름 파일로 따로 남지 않게).
        # 지운 뒤 합치면 폴더를 옮기다 멈췄을 때 표시가 사라졌다 — 이 순서면 다시 눌러도 같은 값이 된다(일곱 번째 써 보기 검토 뒤 고침)
        for fname, (load, save) in ((pg.FILE_MARKS, (pg.load_file_marks, pg.save_file_marks)),
                                    (pg.FILE_BUILDS, (pg.load_file_builds, pg.save_file_builds))):
            f = mid_src / "_state" / fname
            try:
                got = json.loads(f.read_text(encoding="utf-8")) if f.is_file() else None
            except (OSError, ValueError):
                got = None
            if not isinstance(got, dict):
                continue
            kept = {str(k): str(v) for k, v in got.items() if isinstance(v, str) and v}
            if kept:
                old = {up_renamed.get(k, k): v for k, v in kept.items()}
                save(paths.internal, dirname, {**old, **load(paths.internal, dirname)})
            f.unlink()
        f = mid_src / "_state" / pg.FOREIGN_UPLOADS                # '올리지 마세요' 표시도 같은 식으로(반박 검토)
        try:
            got = json.loads(f.read_text(encoding="utf-8")) if f.is_file() else None
        except (OSError, ValueError):
            got = None
        if isinstance(got, dict):
            kept = {up_renamed.get(str(k), str(k)): v for k, v in got.items() if isinstance(v, dict) and v.get("from")}
            if kept:
                pg.save_foreign(paths.internal, dirname, {**kept, **pg.load_foreign(paths.internal, dirname)})
            f.unlink()
        _merge_back(mid_src, paths.internal / dirname)
        done.append("처리 중간 파일")
    return done


def _listed(rel: tuple) -> bool:
    """목록에 보이는 자리만 되살린다 — 휴지통의 종류 폴더 · 묶음 속 조각을 통째로 옮기지 않게."""
    if not rel or not _STAMP.match(rel[-1]):
        return False
    sub, n = rel[0], len(rel)
    if sub == "받은자료":
        return n == 3
    if sub == "업로드본":
        return 2 <= n <= 4
    if sub in ("전표검토", "계정과목", "대행사조회", CLIENT_GROUP):
        return n == 2
    if sub == "수임처":
        return n == 2 or (n == 3 and rel[1] in ("업로드본", "처리중간", "자료요청"))
    return False


def _same_inbox_file(ctx, folder: str, src: Path) -> tuple[str, int]:
    """휴지통의 넣은 파일과 거래가 모두 같은 파일이 지금 받은자료(같은 수임처)에 있으면 (그 이름, 거래 수). 없거나 못 읽으면 ('', 0).
    같은 파일을 다시 넣은 뒤 되살리면 '(되살림)'으로 들어와 거래가 0건인 업로드본이 생겼다(열한 번째 써 보기 중간)."""
    from kafa.desk import tx_keys
    from kafa.io_wehago.reader import read_download_xlsx
    from kafa.pipeline.runner import list_inbox

    def keys(p: Path) -> set:
        try:
            return set(tx_keys(read_download_xlsx(p)))
        except Exception:  # noqa: BLE001 — 위하고 파일이 아니면(개인카드 변환본 등) 바이트로만
            return set()
    paths = _paths(ctx)
    mine = keys(src)
    raw = src.read_bytes() if src.is_file() else b""
    try:
        here = [p for p in list_inbox(paths.inbox, paths.internal, {folder}, None) if p.parent.name == folder]
    except Exception:  # noqa: BLE001
        here = []
    for p in here:
        try:
            if raw and p.read_bytes() == raw:
                return p.name, len(mine)
        except OSError:
            continue
        if mine and keys(p) == mine:
            return p.name, len(mine)
    return "", 0


def trash_restore(ctx, item_id: str, replace: bool = False, merge: bool = False, as_reference: bool = False,
                  as_upload: bool = False, same_ok: bool = False) -> dict:
    """휴지통의 하나를 원래 자리로. 같은 이름이 있으면 '(되살림)'을 붙인다. 지금 전표 검토가 있으면 옛 전표 검토는 되살리지 않는다.
    replace: 계정과목 — 지금 계정표가 있으면 그 표를 휴지통으로 보내고 이 표로 바꾼다(한 번에 — 두 번째 써 보기: '먼저 기본으로'를 거쳐야 했다).
    as_reference: 업로드본 — 같은 거래가 지금 다른 업로드본에 있다고 물은 뒤(ask_overlap) 참고용 폴더로 되살린다.
    as_upload: 업로드본 — 물은 뒤 그래도 올릴 목록으로(지운 업로드본만 — 되돌린 업로드본은 늘 참고용)."""
    import yaml
    root = _trash_root(ctx)
    src = root / str(item_id or "")
    rel = src.relative_to(root).parts if _within(root, src) and src != root else ()
    if not item_id or not rel or not _listed(rel) or not src.exists():
        raise ActionError("휴지통에서 그것을 찾지 못했습니다. 화면을 새로 고쳐 주세요.")
    paths = _paths(ctx)
    sub = rel[0]
    when, orig = _split_stamp(src.name)
    if sub == "받은자료":
        if not same_ok and len(rel) == 3:
            twin, n = _same_inbox_file(ctx, rel[1], src)
            if twin:                                          # 먼저 묻는다 — 되살려도 새로 올릴 거래가 없다(열한 번째 써 보기 중간)
                return {"ok": False, "ask_same": {"name": twin, "rows": n,
                        "message": f"이미 넣은 '{twin}'{'과' if _has_jong(twin) else '와'} 거래{f' {n}건이' if n else '가'} 모두 같습니다 — 되살려도 새로 올릴 거래가 없습니다."}}
        dest = _free(paths.inbox / rel[1] / orig)
        new_rel = f"{rel[1]}/{dest.name}"
        got = _restore_file_rows(ctx, src, new_rel)        # 함께 지운 전표 검토 줄을 먼저(전표 검토가 열려 있으면 파일을 옮기기 전에 멈춘다)
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            _move(src, dest)
        except Exception:
            if got.get("new_sheet"):                       # 이번에 새로 만든 전표 검토 — 통째로 거둔다
                paths.sheet.unlink(missing_ok=True)
            elif got["rows"]:                              # 붙인 줄을 다시 뺀다 — 파일은 휴지통에 그대로(다시 누를 수 있게)
                try:
                    _drop_sheet_rows(ctx, lambda cl, f: f == new_rel)
                except Exception:  # noqa: BLE001
                    pass
            raise
        got = _finish_file_restore(ctx, got, new_rel)
        # '…xlsx'과'처럼 조사가 틀렸다 — '파일과'(다섯 번째 써 보기 낮음)
        res = {"ok": True, "what": f"{rel[1]} '{dest.name}' 파일과 전표 검토 {got['rows']}건" if got["rows"] else f"{rel[1]} 넣은 파일 '{dest.name}'",
               "where": "1_받은자료", "reviewed_back": got["reviewed"], "client": rel[1],
               # 알림 한 줄 — '무엇을 되살렸습니다 — 담긴 것'(여덟 번째 써 보기 낮음: 되살린 것마다 알림 꼴이 달랐다)
               "say": f"{rel[1]} {dest.name}{'을' if _has_jong(dest.name) else '를'} 되살렸습니다"
                      + (f" — 전표 검토 {got['rows']}건 함께" if got["rows"] else "")}
        if dest.name != orig:                              # '(되살림)'이 붙은 까닭(열 번째 써 보기 낮음)
            res["say"] = (f"같은 이름의 파일이 이미 있어 {rel[1]} '{dest.name}'{'으로' if _has_jong(dest.name) and (ord(dest.name[-1]) - 0xAC00) % 28 != 8 else '로'} 되살렸습니다."
                          " 같은 파일이면 하나를 지워 주세요" + (f" — 전표 검토 {got['rows']}건도 함께 돌아왔습니다." if got["rows"] else "."))
        notes = []
        if got.get("no_sheet"):
            notes.append(f"지금 전표 검토가 없어 그 파일의 전표 검토 {got['no_sheet']}건은 붙이지 않았습니다 — 처리하기를 누르면 다시 만들어집니다(고친 계정 · 메모는 기억해 둔 대로).")
            res["prepare"] = rel[1]                         # 알림에 [○○ 처리하기](열한 번째 써 보기 중간)
        if got["dup"]:
            notes.append(f"같은 거래 {got['dup']}건은 다른 파일로 이미 전표 검토에 있어 다시 붙이지 않았습니다"
                         + (" — 되살린 파일은 '처리 전'으로 두었습니다(처리하기가 같은 거래를 묻습니다)." if not got["rows"] else "."))
        if got.get("new_sheet"):
            res["sheet_back"] = True                        # 전표 검토를 새로 만들어 붙였다 — 알림의 갈 곳은 전표 검토
        if notes:
            res["note"] = " ".join(notes)
        return res
    if sub == "업로드본":                                   # 같은 때 지운 묶음(나눈 part · 검토 리포트)을 함께
        stamp = src.name.split("_", 1)[0]
        fs = sorted((f for f in src.parent.iterdir() if f.is_file() and _STAMP.match(f.name) and f.name.split("_", 1)[0] == stamp),
                    key=lambda f: (f != src, f.name))
        # 되돌린 업로드본이거나 그 거래가 지금 다른 업로드본에 있으면 — 새 업로드본으로 두지 않는다(여덟 번째 써 보기 높음: 이미 다시 만들어
        # 올린 같은 7건이 '새 파일 — 올리세요'로 돌아와 위하고에 두 번 올라갈 뻔했다). 겹치면 먼저 묻고, 되살리면 참고용 폴더로
        undone = _undone_record(src.parent, stamp)
        over = _upload_overlap(ctx, rel[1], [f for f in fs if f.name.lower().endswith(".xls")]) if len(rel) >= 3 else {"rows": 0, "total": 0}
        if undone is not None:
            as_upload = False                              # 되돌린 업로드본 — 원본이 받은자료로 돌아갔다. 늘 참고용으로
        if over["rows"] and not as_reference and not as_upload:
            # 한 건만 겹쳐도 묻는다 — 몇 건 중 몇 건인지 말하고, 지운 업로드본이면 [참고용] · [그래도 올릴 목록] 둘 다(검토 뒤 고침:
            # 한 건 겹침에 참고용만 남아 나머지 건이 올릴 목록에서 빠졌다)
            shown = ", ".join(f"'{n}'" for n in over["names"][:3]) + (f" 외 {len(over['names']) - 3}개" if len(over["names"]) > 3 else "")
            where = "이미 올린 업로드본" if over["marked"] else "지금 있는 업로드본"
            of = f"이 파일 {over['total']}건 중 {over['rows']}건" if over.get("total") else f"같은 {over['rows']}건"
            tail = (" 이 파일은 [되돌려 다시 고르기]로 바뀐 업로드본입니다 — 되살리면 올릴 목록에 넣지 않고 참고용 폴더에 둡니다." if undone else
                    " 참고용으로 되살리면 올릴 목록에 넣지 않고 참고용 폴더에 둡니다(빠진 건 알림은 그대로). "
                    "그래도 올릴 목록으로 되살리면 겹친 건을 위하고에 올리기 전에 지워야 합니다.")
            return {"ok": False, "ask_overlap": {
                "rows": over["rows"], "total": over.get("total") or 0, "names": over["names"], "marked": over["marked"],
                "undone": bool(undone), "choices": ["reference"] if undone else ["reference", "upload"],
                "message": f"{of}이 {where}({shown})에 있습니다 — 되살려 올리면 그 건은 위하고에 두 번 들어갑니다." + tail}}
        ref = bool(undone) or ((bool(over["rows"]) or as_reference) and not as_upload)
        main = ""
        from kafa.jsonstore import load_json as _lj_f
        fo_kept = (_lj_f(src.parent / FOREIGN_TRASH, {}) or {}).get(stamp) or {}   # 지울 때 '올리지 마세요'였던 파일 — 표시도 함께 돌아온다
        fo_back: dict = {}
        for f in fs:
            home = paths.uploads.joinpath(*rel[1:-1])
            dest = _free((home / REF_UPLOAD_DIR if ref else home) / _split_stamp(f.name)[1])
            dest.parent.mkdir(parents=True, exist_ok=True)
            _move(f, dest)
            main = main or dest.name
            was = fo_kept.get(_split_stamp(f.name)[1]) if isinstance(fo_kept, dict) else None
            if isinstance(was, dict) and was.get("from") and not ref and len(rel) >= 4:
                fo_back[dest.name] = str(was["from"])
        if fo_kept:
            from kafa import progress as _pgf
            from kafa.jsonstore import save_json as _sj_f
            if fo_back:
                fo = _pgf.load_foreign(paths.internal, rel[1])
                fo.update({f"{rel[2]}/{n}": _pgf.foreign_entry(paths.uploads / rel[1] / rel[2] / n, frm) for n, frm in fo_back.items()})
                _pgf.save_foreign(paths.internal, rel[1], fo)
            try:
                left_fo = _lj_f(src.parent / FOREIGN_TRASH, {}) or {}
                left_fo.pop(stamp, None)
                if left_fo:
                    _sj_f(src.parent / FOREIGN_TRASH, left_fo)
                else:
                    (src.parent / FOREIGN_TRASH).unlink(missing_ok=True)
            except OSError:
                pass
        more = len(fs) - 1
        # 나눈 업로드본(_part02.xls)과 검토 리포트를 따로 센다 — 나눈 업로드본도 '검토 리포트'라 했다(반박 검토 뒤 낮음)
        parts_n = sum(1 for f in fs[1:] if f.name.lower().endswith(".xls"))
        bits = [f"나머지 업로드본 {parts_n}개" if parts_n else "", f"검토 리포트 {more - parts_n}개" if more - parts_n else ""]
        with_txt = " · ".join(b for b in bits if b)
        if len(rel) >= 3 and not ref:                      # 참고용으로 되살린 건은 아직 올리지 않았다 — '빠진 건' 기록은 그대로(검토 뒤 고침)
            _drop_upload_gap(paths, rel[1], rel[2] if len(rel) >= 4 else "", stamp=stamp)
        if undone is not None:                             # 휴지통 기록에서 뺀다(다 되살렸다)
            try:
                from kafa.jsonstore import load_json, save_json
                rp = src.parent / UNDONE_UPLOADS
                data = load_json(rp, {}) or {}
                data.pop(stamp, None)
                if data:
                    save_json(rp, data)
                else:
                    rp.unlink(missing_ok=True)
            except OSError:
                pass
        per_kr = f"{rel[2][:4]}년 {int(rel[2][5:])}월분 " if len(rel) >= 4 and re.fullmatch(r"\d{4}-\d{2}", str(rel[2])) else ""
        res = {"ok": True, "what": f"업로드본 '{main}'" + (f"(함께 지운 {more}개 포함)" if more else ""),
               # 알림 한 줄 — '가나상사 2026년 11월분 업로드본을 되살렸습니다 — 검토 리포트 2개 함께'(아홉 번째 써 보기 낮음: 옛 꼴이었다)
               # 문장이 '…도'로 끊겼다(열 번째 써 보기 낮음)
               "say": f"{rel[1] + ' ' if len(rel) >= 3 else ''}{per_kr}업로드본을 되살렸습니다" + (f" — {with_txt}도 함께 돌아왔습니다" if more else ""),
               "where": "4_업로드본" + ("/" + "/".join(rel[1:-1]) + "/" + REF_UPLOAD_DIR if ref else ""),
               "folder": rel[1] if len(rel) >= 3 else "", "period": rel[2] if len(rel) >= 4 else ""}
        if fo_back:                                        # 남의 업로드본이었다 — 되살려도 올리지 마세요 그대로
            res["note"] = f"'{next(iter(fo_back.values()))}에서 합쳐 옴 — 올리지 마세요' 표시도 그대로 둡니다."
        if over["rows"] and not ref:                       # 그래도 올릴 목록으로 — 겹친 건을 분명히 알린다
            res["client"] = rel[1]
            res["overlap"] = over["rows"]
            res["note"] = (f"이 업로드본의 {over['rows']}건은 다른 업로드본({', '.join(over['names'][:3])})에도 있습니다 — "
                           "위하고에 올리기 전에 겹친 건을 지우세요. 그대로 올리면 그 건은 두 번 들어갑니다.")
        if ref:
            res["reference"] = True
            res["note"] = ("올릴 목록에는 넣지 않았습니다 — "
                           + ("되돌린 업로드본이라 그 거래는 받은자료로 돌아간 원본으로 다시 만듭니다. " if undone else "")
                           + (f"같은 {over['rows']}건이 다른 업로드본에 있습니다. " if over["rows"] else "")
                           + f"'{REF_UPLOAD_DIR}' 폴더에서 보기만 하고 위하고에 올리지 마세요."
                           + (" 겹치지 않은 건은 아직 올리지 않았습니다 — 빠진 건 알림은 그대로 둡니다."
                              if undone is None and over.get("total", 0) > over["rows"] else ""))
            if len(rel) >= 3:
                res["client"] = rel[1]
        return res
    if sub == "전표검토":
        from kafa.desk import find_sheet
        m = re.search(r"_(.+)삭제전\.xlsx$", orig)
        if m and find_sheet(paths) is not None:            # 수임처 하나만 지운 것 — 그 수임처 건만 지금 전표 검토에 다시 넣는다(검토 후속)
            n = _restore_client_rows(ctx, src, m.group(1))
            if not n:                                      # 다시 처리해서 같은 건이 이미 있다 — 휴지통 줄은 남기고 알린다(세 번째 써 보기 중간: '0건'에 줄만 사라졌다)
                raise ActionError(f"{m.group(1)}의 전표 검토는 그 사이 다시 처리해서 되살릴 건이 없습니다 — 지금 전표 검토에 같은 건이 있습니다"
                                  "(지금 것을 그대로 둡니다). 휴지통 줄은 그대로 남겨 둡니다.")
            dn = m.group(1)
            # 되살린 건의 파일은 다시 '처리함'으로 — 지울 때 처리 기록을 지웠다(다섯 번째 써 보기 높음). 단 건이 나온 때와 같은 파일만:
            # 그 사이 바뀐 파일은 '처리한 뒤 바뀜'으로 둔다(검토: 바뀐 파일의 새 건이 검토 없이 업로드본으로 갔다)
            left = _mark_restored(paths, {r for r in _sheet_rels(src) if r.startswith(dn + "/")}, _read_sigs(src), src.name[:15])
            src.unlink(missing_ok=True)
            res = {"ok": True, "what": f"{m.group(1)} 전표 검토 {n}건", "where": "3_전표검토", "client": dn}
            if left:
                res["note"] = (f"지운 뒤 바뀐 파일({', '.join(Path(r).name for r in left[:3])})이 있습니다 — 처리하기를 다시 눌러 "
                               "새로 들어온 건까지 확인해 주세요(그 전에는 업로드본을 만들지 않습니다).")
            return res
        if find_sheet(paths) is not None:
            raise ActionError("지금 전표 검토가 있어 옛 전표 검토를 되살리지 않았습니다. 지금 것을 먼저 업로드본으로 만들거나 삭제해 주세요.")
        dest = paths.sheet.with_suffix(src.suffix or ".xlsx")
        dest.parent.mkdir(parents=True, exist_ok=True)
        saved = _read_sigs(src, strip=True) if src.suffix.lower() == ".xlsx" else None
        _move(src, dest)
        left = []
        if dest.suffix.lower() == ".xlsx":                 # 전표 검토 건의 파일은 다시 '처리함'으로(지울 때 처리 기록을 비웠다) — 그 사이 바뀐 파일은 빼고
            left = _mark_restored(paths, _sheet_rels(dest), saved, src.name[:15])
        res = {"ok": True, "what": "전표 검토", "where": "3_전표검토"}
        if left:
            res["note"] = (f"지운 뒤 바뀐 파일({', '.join(Path(r).name for r in left[:3])})이 있습니다 — 처리하기를 다시 눌러 "
                           "새로 들어온 건까지 확인해 주세요(그 전에는 업로드본을 만들지 않습니다).")
        return res
    if sub == "계정과목":
        from kafa import client_accounts
        data = yaml.safe_load(src.read_text(encoding="utf-8")) or {}
        swapped = []
        for name in data:
            if client_accounts.load(name) and not replace:
                raise ActionError(f"{name}에 지금 계정표가 있어 되살리지 않았습니다. 지금 표를 휴지통으로 보내고 바꾸려면 '바꿔 되살리기'를 누르세요.")
        befores = {}
        swapped_charts: list = []
        for name, chart in data.items():
            try:
                befores[name] = _ok_keys(ctx, name)       # 거둔 확정 기록은 이 바꾸기에서 되살리거나 지운다(검토 뒤 고침)
            except Exception:  # noqa: BLE001
                befores[name] = {}
            now = client_accounts.load(name)
            if now:
                swapped_charts.append(now)
            if now:                                       # 지금 표는 먼저 휴지통에(되살릴 수 있게) — 그다음 바꾼다
                keep = _trash(ctx, "계정과목") / f"{datetime.now().strftime('%Y%m%d-%H%M%S')}_{_client_dir_name(name)}_바꾸기전.yaml"
                keep = _free(keep)
                keep.write_text(yaml.safe_dump({name: now}, allow_unicode=True), encoding="utf-8")
                swapped.append(name)
            client_accounts.save(name, chart)
        src.unlink()
        changed: list = []
        back: dict = {}
        for name in data:                                 # 계정표가 바뀌었다 — 전표 검토를 다시 맞춘다(고친 칸은 그대로 — 기본으로 · 가져오기와 같게)
            try:
                res = rematch_after_chart(ctx, name, locked=True)   # 휴지통 되살리기는 무거운 길(잠금을 잡고 온다)
            except Exception:  # noqa: BLE001 — 맞추기는 다음 처리하기 때도 된다
                res = {}
            try:                                          # 이 표로 고를 수 없게 된 확정은 거두고, 앞서 거둔 확정은 되살리거나 기록을 지운다
                res = _with_changed(res, _unconfirm_broken(ctx, name, befores.get(name) or {}))
            except Exception:  # noqa: BLE001
                pass
            changed += res.get("changed_keys") or []
            back.update(res.get("reviewed_back") or {})
        # 되살린 표가 무엇인지 그대로 — 가져온 계정과 직접 추가를 나눠(열 번째 써 보기 중간: 가져온 4개 + 직접 추가 1개를 '직접 추가 1개'라 했다)
        inside = [x for x in (chart_words(chart) for chart in data.values()) if x]
        before_words = [x for x in (chart_words(_bk) for _bk in swapped_charts) if x]
        return {"ok": True, "what": f"{', '.join(data)} 계정과목", "where": "수임처 계정표", "changed_keys": sorted(set(changed)),
                **({"reviewed_back": back} if back else {}),
                "client": next(iter(data), ""),
                "say": f"{', '.join(data)} 계정표를 되살렸습니다" + (f" — {' · '.join(inside)}" if inside else ""),
                **({"note": "바꾸기 전 표" + (f"({' · '.join(before_words)})" if before_words else "") + "는 휴지통에 두었습니다."} if swapped else {})}
    if sub == "대행사조회":
        return _restore_pg_file(ctx, src, orig)
    if sub == CLIENT_GROUP:
        return _restore_group(ctx, src, merge=merge)
    if sub == "수임처" and rel[1:2] == ("자료요청",):
        from kafa.lookup.pg_file import FOLDER
        dest = _free(paths.base / FOLDER / PG_ASK_FOLDER / orig)
        dest.parent.mkdir(parents=True, exist_ok=True)
        _move(src, dest)
        return {"ok": True, "what": f"자료요청서 '{dest.name}'", "where": f"{FOLDER}/{PG_ASK_FOLDER}"}
    if sub == "수임처":
        return _restore_client(ctx, src, when)
    raise ActionError("이것은 되살릴 수 없습니다(휴지통 폴더를 열어 직접 옮겨 주세요).")


def _restore_pg_file(ctx, src: Path, orig: str) -> dict:
    """대행사 조회 파일 — 넣은 파일이면 같은 때 지운 결과 엑셀 · 조회 기록 · 어느 수임처 파일인지도 함께 되살려 화면에 다시 보이게."""
    from kafa.lookup.pg_auto import store_path
    from kafa.lookup.pg_file import FOLDER, result_path
    paths = _paths(ctx)
    base = paths.base / FOLDER
    if orig.endswith("_조회결과.xlsx"):
        dest = _free(base / orig)
        dest.parent.mkdir(parents=True, exist_ok=True)
        _move(src, dest)
        return {"ok": True, "what": f"대행사 조회 결과 '{dest.name}'", "where": FOLDER}
    if _pg_file(ctx):
        raise ActionError("지금 대행사 조회에 넣은 파일이 있어 되살리지 않았습니다. 지금 파일을 먼저 삭제해 주세요.")
    side = src.with_name(src.name + ".json")
    try:
        kept = json.loads(side.read_text(encoding="utf-8")) if side.exists() else {}
    except (OSError, ValueError):
        kept = {}
    dest = _free(base / "받은파일" / orig)
    dest.parent.mkdir(parents=True, exist_ok=True)
    _move(src, dest)
    stamp = src.name.split("_", 1)[0]
    res = src.with_name(f"{stamp}_{Path(orig).stem}_조회결과.xlsx")
    if res.is_file() and not result_path(paths.base, dest.name).exists():
        _move(res, result_path(paths.base, dest.name))
    old, new = f"파일:{orig}#", f"파일:{dest.name}#"
    records = {new + k[len(old):] if k.startswith(old) else k: v for k, v in (kept.get("records") or {}).items()}
    if records:
        sp = store_path(paths.base)
        try:
            data = json.loads(sp.read_text(encoding="utf-8")) if sp.exists() else {}
        except ValueError:
            data = {}
        sp.parent.mkdir(parents=True, exist_ok=True)
        sp.write_text(json.dumps({**records, **data}, ensure_ascii=False, indent=1), encoding="utf-8")
    meta = kept.get("meta") or {}
    _pg_file_meta(ctx, {"name": dest.name, "client": str(meta.get("client") or "")})
    ctx.pg_file = None
    if side.exists():
        side.unlink()
    return {"ok": True, "what": f"대행사 조회 파일 '{dest.name}'", "where": FOLDER}


def _client_now(ctx, name: str, dirname: str) -> bool:
    """지금 같은 이름의 수임처가 있나 — 조사표 속성 · 기본 정보 · 계정표 · 받은자료 폴더(파일이 든) 가운데 하나라도."""
    from kafa import client_accounts
    from kafa.client_info import load_all as info_all
    _, _, profiles = _client_store()
    folder = _paths(ctx).inbox / dirname
    return (name in profiles or bool((info_all() or {}).get(name)) or bool(client_accounts.load(name))
            or (folder.is_dir() and any(folder.iterdir())))


def _ro(word: str) -> str:
    """'로/으로' — 받침이 없거나 ㄹ 받침이면 '로'('푸른상사로' · '서울로'), 아니면 '으로'."""
    ch = str(word or "").rstrip()[-1:] or "가"
    n = ord(ch) - 0xAC00
    if not 0 <= n < 11172:
        return "(으)로"
    return "로" if n % 28 in (0, 8) else "으로"


def _has_jong(word: str) -> bool:
    """끝 글자에 받침이 있나(조사 고르기 — '카드번호는' · '승인번호는' · '기초정보는')."""
    ch = str(word or "").rstrip()[-1:] or "가"
    n = ord(ch) - 0xAC00
    return 0 <= n < 11172 and n % 28 != 0


def _restore_group(ctx, g: Path, merge: bool = False) -> dict:
    """수임처 삭제 묶음 되살리기 — 기록.yaml 에 적힌 그대로. 속성 · 기본 정보 · 계정과목 · 기록들은 지금 없는 것만 채운다
    (다시 만든 수임처의 새 값을 덮지 않는다). 삭제 표시를 먼저 지운다 — 중간에 멈춰도(엑셀에 열린 파일) 다시 누르면 이어서."""
    import yaml

    from kafa import client_accounts
    from kafa.client_info import load_all as info_all
    from kafa.client_info import save as save_info
    from kafa.clients_cli import _save
    from kafa.config_loader import load_clients
    from kafa.lookup.pg_auto import store_path
    from kafa.lookup.pg_file import FOLDER
    from kafa.progress import load_marks
    paths = _paths(ctx)
    recp = g / GROUP_RECORD
    try:
        rec = yaml.safe_load(recp.read_text(encoding="utf-8")) or {} if recp.exists() else {}
    except (OSError, yaml.YAMLError) as e:
        raise ActionError("휴지통의 수임처 기록을 읽지 못했습니다.") from e
    dirname = str(rec.get("dirname") or _split_stamp(g.name)[1])
    name = str(rec.get("name") or dirname)
    if not merge and not rec.get("restoring") and _client_now(ctx, name, dirname):   # 같은 이름이 지금 있다 — 말없이 합치지 않고 먼저 묻는다(네 번째 써 보기 중간)
        return {"ok": False, "ask_merge": name}
    if not rec.get("restoring"):                               # 되살리는 중 표시 — 중간에 멈춘 것을 다시 누르면 묻지 않고 이어서
        rec["restoring"] = True
        try:
            recp.write_text(yaml.safe_dump(rec, allow_unicode=True), encoding="utf-8")
        except OSError:
            pass
    names = {name, *(rec.get("clients") or {}), *(rec.get("info") or {}), *(rec.get("accounts") or {}), *(rec.get("payroll") or {})}
    for n in names:
        _set_removed(ctx, n, False)                            # 먼저 — 아래에서 멈춰도 목록에는 다시 나온다
    if not (g / "폴더").exists():                              # 받은자료 폴더가 없던 곳(합치기로 없어진 곳 …) — 빈 폴더를 만들어 둔다.
        try:                                                   # 없으면 목록에 '폴더 없음(지웠거나 옮긴 것 같습니다)'이 붙었다(여덟 번째 써 보기 낮음)
            (paths.inbox / dirname).mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
    done: list[str] = []
    out, defaults, profiles = _client_store()
    add = {n: p for n, p in (rec.get("clients") or {}).items() if p and n not in profiles}
    # 같은 이름이 지금 있으면(합쳐 되살리기) 비어 있거나 이름으로 짐작한 속성만 휴지통 값으로 채운다 — 예전에는 통째로 버려
    # 정해 둔 구분 · 직원 · AI 지시가 사라졌다(2026-12-26 다섯 번째 써 보기 중간)
    filled: list[str] = []
    for n, p in (rec.get("clients") or {}).items():
        if not p or n not in profiles or not isinstance(p, dict):
            continue
        before = dict(profiles[n] or {})
        after = _merged_profile(p, before, n)
        if after != before:
            profiles[n] = after
            for k in after:
                if after.get(k) != before.get(k) and k != "client_type_by":
                    word = _FILL_WORD.get(k, "처리 기준")
                    if word not in filled:
                        filled.append(word)
    if add or filled:
        profiles.update(add)
        _save(out, profiles, defaults)
        done.append("조사표 속성" + (f"(비어 있던 {' · '.join(filled)} 채움)" if filled and not add else ""))
        if any(str((p or {}).get("prompt") or "").strip() for p in add.values() if isinstance(p, dict)):
            done.append("AI 지시")                             # 처리 기준과 함께 돌아온다 — 알림에서 빠졌다(열한 번째 써 보기 중간)
    from kafa.client_info import LABEL as INFO_LABEL
    from kafa.client_info import LIFECYCLE
    have = info_all()
    life_skipped: list[str] = []
    for n, info in (rec.get("info") or {}).items():
        if info and not have.get(n):
            save_info(n, info)
            # 돌아온 칸을 몇 가지 밝힌다(열 번째 써 보기 중간: 가져온 뒤 적은 대표 · 해지 일자도 돌아왔는데 '가져올 때 넣은 것만'이라 했다)
            shown = [INFO_LABEL.get(k, k).replace(" 이름", "") for k in ("ceo", "bizno", "terminated_on") if info.get(k) not in (None, "")]
            done.append("기본 정보" + (f"({' · '.join(shown)})" if shown else ""))
        elif info and isinstance(have.get(n), dict):            # 지금 기본 정보의 빈 칸만(사업자번호 · 대표자 …)
            # 수임 여부 · 해지 일자 · 폐업 같은 상태는 옮기지 않는다 — 다시 등록한 수임처가 옛 '해지'를 물려받았다(다섯 번째 써 보기 검토)
            more = {k: v for k, v in info.items() if v not in (None, "") and have[n].get(k) in (None, "") and k not in LIFECYCLE}
            life_skipped += [INFO_LABEL.get(k, k) for k in LIFECYCLE
                             if info.get(k) not in (None, "") and str(info.get(k)) != str(have[n].get(k) or "")]
            if more:
                save_info(n, {**have[n], **more})
                done.append("기본 정보 빈 칸")
    for n, chart in (rec.get("accounts") or {}).items():
        if chart and not client_accounts.load(n):
            client_accounts.save(n, chart)
            done.append("계정과목")
    from kafa.payroll import store as payroll_store
    for n, pay in (rec.get("payroll") or {}).items():
        if pay:                                                # 같은 이름 파일이 있으면 없는 사원 · 숫자만 채운다(있는 것은 지금 값)
            merged, _ = payroll_store.fill_missing(payroll_store.load(n), pay)
            payroll_store.save(n, merged)
            # 무엇이 돌아왔는지 — '급여'만으로는 사원인지 급여 맞추기인지 몰랐다(열한 번째 써 보기 중간)
            n_people = len((pay or {}).get("people") or {}) if isinstance(pay, dict) else 0
            bits = [f"사원 {n_people}명" if n_people else "", "급여 맞추기" if isinstance(pay, dict) and (pay.get("recon") or pay.get("periods")) else ""]
            done.append(" · ".join(b for b in bits if b) or "급여")
    if rec.get("aliases"):                                     # 업무 비서가 기억한 이름 — 지금 다른 곳을 가리키는 말은 그대로
        try:
            from kafa.assistant import _save_aliases, load_aliases
            now = load_aliases()
            more = {k: v for k, v in rec["aliases"].items() if k not in now}
            if more:
                _save_aliases({**now, **more})
                done.append("기억한 이름")
        except Exception:  # noqa: BLE001 — 별칭은 다시 기억시킬 수 있다
            pass
    ask_dir = paths.base / FOLDER / PG_ASK_FOLDER
    for part, dest, label in (("폴더", paths.inbox / dirname, "받은자료 폴더"), ("업로드본", None, ""), ("처리중간", None, ""),
                              ("자료요청", ask_dir, "자료요청서 · 받은 답"),
                              ("대조", paths.internal / "대조" / dirname, "대조표 기록"),
                              ("급여전표", paths.base / PAYROLL_FOLDER / dirname, "급여 전표 폴더"),
                              ("개인카드원본", paths.internal / PERSONAL_CARD_RAW / dirname, "개인카드 원본")):
        if part == "업로드본":                                 # 업로드본 · 처리 중간 파일은 함께 — '올렸음' 표시가 되살린 파일을 따라가게
            done += _restore_uploads_and_state(paths, g / "업로드본", g / "처리중간", dirname)
            continue
        if dest is not None and (g / part).exists():
            if part == "폴더":                                 # 삭제 창 · 휴지통 줄과 같은 '받은자료 N개'(열 번째 써 보기 낮음)
                n_in = sum(1 for x in (g / part).rglob("*") if x.is_file() and x.suffix.lower() in _INBOX_SUFFIX)
                label = f"받은자료 {n_in}개" if n_in else EMPTY_INBOX
            if part == "급여전표":                             # 폴더가 아니라 개수로(열한 번째 써 보기 중간)
                n_pay = sum(1 for x in (g / part).rglob("*") if x.is_file())
                label = f"급여 전표 {n_pay}개" if n_pay else ""
            _merge_back(g / part, dest)
            if label:
                done.append(label)
    if (g / "대조기록").is_dir():                              # 대조표 기록(_내부/대조/<수임처>.json)
        from kafa.wehago_compare import SNAP_DIR, merge_snapshot_file
        for f in sorted((g / "대조기록").glob("*.json")):
            dest = paths.internal / SNAP_DIR / f.name
            if not dest.exists():
                dest.parent.mkdir(parents=True, exist_ok=True)
                _move(f, dest)
                if "대조표 기록" not in done:
                    done.append("대조표 기록")
            else:                                              # 지금 기록이 있으면 합친다 — 지금 것이 이기고 겹치는 옛 것은 '@되살림'으로 함께
                merge_snapshot_file(f, dest)                   # (검토 뒤: 아래 묶음 지우기에 휴지통 기록이 통째로 사라졌다)
                if "대조표 기록(지금 기록과 합침)" not in done:
                    done.append("대조표 기록(지금 기록과 합침)")
        if not any((g / "대조기록").iterdir()):
            shutil.rmtree(g / "대조기록", ignore_errors=True)
    if rec.get("answers"):
        now = _load_answers(ctx)
        more = [x for x in rec["answers"] if x not in now]
        if more:
            (paths.internal / ANSWERS_FILE).write_text(json.dumps({"answers": now + more}, ensure_ascii=False, indent=1),
                                                       encoding="utf-8")
            done.append("받은 답 기록")
    if rec.get("pg"):
        sp = store_path(paths.base)
        try:
            data = json.loads(sp.read_text(encoding="utf-8")) if sp.exists() else {}
        except ValueError:
            data = {}
        sp.parent.mkdir(parents=True, exist_ok=True)
        sp.write_text(json.dumps({**rec["pg"], **data}, ensure_ascii=False, indent=1), encoding="utf-8")
        done.append("대행사 조회 기록")
    if rec.get("gaps"):                                        # 지운 업로드본에서 빠진 건 알림
        from kafa.jsonstore import load_json as _lj1
        from kafa.jsonstore import save_json as _sj1
        gdata = _lj1(_gap_path(paths), {}) or {}
        for k, v in rec["gaps"].items():
            if isinstance(v, dict):
                gdata.setdefault(f"{dirname}/{v.get('period') or ''}/{v.get('name') or ''}", {**v, "client": dirname})
        _sj1(_gap_path(paths), gdata)
    if rec.get("chart_unconfirmed"):                           # 계정표로 거둔 확정 기록 — 지금 기록이 있는 열쇠는 그대로
        from kafa.jsonstore import load_json as _lj3
        from kafa.jsonstore import save_json as _sj3
        cpath = paths.internal / CHART_UNCONFIRMED
        cdata = _lj3(cpath, {}) or {}
        for k, v in rec["chart_unconfirmed"].items():
            cdata.setdefault(str(k), v)
        _sj3(cpath, cdata)
    if rec.get("renamed"):                                     # 이 수임처를 가리키던 예전 이름 기록
        _put_back_renamed(ctx, rec["renamed"])
    if rec.get("merged_into") and isinstance(rec.get("renamed_before"), dict):   # 합치기 되돌리기 — 예전 이름 기록을 합치기 전으로
        _undo_merge_renamed(ctx, name, rec["merged_into"], rec["renamed_before"])
    if rec.get("merged_into") and isinstance(rec.get("schedule"), dict):   # 합치기 때 남기는 쪽으로 바꾼 예약 · 일정 — 그 뒤 고친 것은 그대로
        try:
            from kafa import schedule as _sch
            got_n: dict = {}
            if _sch.undo_rename(paths.internal, name, str(rec["merged_into"]), rec["schedule"], got_n):
                # 돌아온 것만 개수로(열 번째 써 보기 낮음: 일정은 남는 쪽 것이라 그대로인데 '예약 · 일정')
                bits = [f"예약 {got_n['runs']}개" if got_n.get("runs") else "", f"일정 {got_n['events']}개" if got_n.get("events") else ""]
                done.append(" · ".join(b for b in bits if b))
        except Exception:  # noqa: BLE001
            pass
    if rec.get("marks"):
        marks = load_marks(paths.internal)
        for period, t in rec["marks"].items():
            marks.setdefault(period, {}).setdefault(name, t)
        (paths.internal / "progress.json").write_text(json.dumps(marks, ensure_ascii=False, indent=1), encoding="utf-8")
        done.append("위하고 올림 표시")
    notes, reviewed = [], {}
    if life_skipped:
        notes.append(f"휴지통 기록의 {' · '.join(dict.fromkeys(life_skipped))}은 지금 값과 달라도 옮기지 않았습니다 — 필요하면 상세 › 기본 정보에서 고쳐 주세요.")
    side = rec.get("sheet") or {}
    if (g / GROUP_SHEET).exists():                             # 지울 때 한 벌 둔 전표 검토 건 — 같은 파일이 그대로 돌아온 건만 붙인다
        from kafa.desk import find_sheet
        from kafa.jsonstore import load_json as _lj
        sigs = side.get("processed") or {}

        def same_file(rel: str) -> bool:                       # 합치며 이름이 바뀐 파일 · 다른 내용의 같은 이름 파일에 붙지 않게
            try:
                st = (paths.inbox / rel).stat()
            except OSError:
                return False
            return [st.st_mtime_ns, st.st_size] == list(sigs.get(rel) or [])
        if find_sheet(paths) is None:
            notes.append(f"지금 전표 검토가 없어 지울 때의 전표 검토 {side.get('rows') or ''}건은 붙이지 않았습니다 — 처리하기를 누르면 다시 만들어집니다(고친 계정 · 메모는 기억해 둔 대로).")
        else:
            n = _append_sheet_rows(ctx, g / GROUP_SHEET, same_file)
            if n:
                store = paths.internal / PROCESSED_FILE
                data = _lj(store, {}) or {}
                data.update({k: v for k, v in sigs.items() if same_file(k)})
                store.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
                reviewed = {k: v for k, v in (side.get("reviewed") or {}).items() if same_file(str(k).split("#", 1)[0])}
                k_done = sum(1 for v in reviewed.values() if v)   # 확정 수도(일곱 번째 써 보기 낮음 — 삭제 창 · 파일 줄과 같게)
                done.append(f"전표 검토 {n}건" + (f"(확정 {k_done})" if k_done else ""))
            if n < int(side.get("rows") or 0):
                # 파일이 바뀌어(없어져) 붙이지 못한 건만 휴지통 '전표 검토'에 남긴다(다섯 번째 써 보기 높음: 확정한 계정이 휴지통째 사라졌다).
                # 붙인 건 · 이미 같은 건이 있어 건너뛴 건은 넣지 않는다 — 되살리면 올린 건이 다시 붙는다(검토 낮음). 건이 나온 때의 파일 모양을 함께
                left = 0
                try:
                    left = _keep_refused_rows(g / GROUP_SHEET, lambda f: not same_file(f),
                                              {k: v for k, v in sigs.items() if not same_file(k)})
                    if left:
                        _move(g / GROUP_SHEET, _stamped(_trash(ctx, "전표검토"), f"전표검토_{dirname}삭제전.xlsx"))
                        notes.append(f"전표 검토 {left}건은 지운 뒤 파일이 바뀌어(없어져) 붙이지 않았습니다 — 휴지통 '전표 검토'에 남겨 두었습니다. "
                                     "처리하기로 그 파일을 다시 읽은 뒤, 고친 계정이 필요하면 휴지통에서 [되살리기]로 붙일 수 있습니다.")
                except Exception:  # noqa: BLE001
                    notes.append("지운 뒤 파일이 바뀐 전표 검토 건은 붙이지 않았습니다 — 처리하기를 누르면 그 파일에서 다시 만들어집니다.")
                dup = int(side.get("rows") or 0) - n - left
                if dup > 0:
                    notes.append(f"전표 검토 {dup}건은 지금 전표 검토에 같은 건이 있어 다시 붙이지 않았습니다.")
    if rec.get("merged_into"):                                 # 합치기 되돌리기 — 남긴 쪽에서 이 곳 값으로 채운 칸만(그 뒤 고친 칸은 그대로) 되돌린다
        back = _merge_undo_keep(rec, notes)
        if back:
            done.append(f"{rec['merged_into']}에서 합칠 때 채운 {' · '.join(back)} 되돌림")
        # 조사를 맞추고('푸른상사로'), 옮긴 것이 있을 때만 그 목록을 — 옮기는 단추는 없으니 '그대로 둡니다'만(여덟 번째 써 보기 낮음)
        into = rec["merged_into"]
        mv = rec.get("moved")
        # 합칠 때 옮긴 업로드본은 이 곳으로 돌려보낸다 — 남긴 쪽에 '모두 올리세요'로 남아 남의 거래가 그 위하고 회사에 올라갈 뻔했다(열 번째 써 보기 높음)
        try:
            ub = _merge_uploads_back(ctx, rec, name, dirname, g)
        except Exception:  # noqa: BLE001 — 못 돌려보내도 되살리기는 한다
            ub = {"back": 0, "marked": 0, "where": {}}
        up_back, up_marked = ub["back"], ub["marked"]
        if up_back:
            done.append(f"업로드본 {up_back}개")
        try:                                                   # 겹침 기록 · 처리 이력도 함께(열한 번째 써 보기 높음)
            sb = _merge_state_back(ctx, rec, dirname)
        except Exception:  # noqa: BLE001 — 못 돌려보내도 되살리기는 한다
            sb = {"dup": 0, "history": 0}
        if sb["history"]:
            done.append(f"처리 이력 {sb['history']}건")
        try:                                                   # 보관함 원본도(열한 번째 써 보기 낮음)
            ab = _merge_archive_back(ctx, rec, dirname)
        except Exception:  # noqa: BLE001 — 못 돌려보내도 되살리기는 한다
            ab = {"back": 0, "left": 0, "where": {}, "lost": 0}
        if ab["back"]:
            done.append(f"보관함 원본 {ab['back']}개")
        left_at = (ab.get("where") or {into: ab["left"]}) if ab["left"] else {}
        for w, k in left_at.items():
            notes.append(f"보관함 원본 {k}개는 {w}에 그대로 둡니다({name}에서 온 것).")
        if ab.get("lost"):
            notes.append(f"보관함 원본 {ab['lost']}개는 찾지 못했습니다(그 사이 지운 것 같습니다).")
        for w, n in ub["where"].items():
            # 되살린 곳에는 처리할 자료가 없다 — '처리하기로 다시 만드세요'라 했다(반박 검토 낮음). 그 파일이 이 곳 거래다
            notes.append(f"{w}에 남은 업로드본 {n}개는 '{name}에서 합쳐 옴 — 올리지 마세요'로 표시했습니다"
                         f" — {name}의 거래가 든 파일이니 다른 곳 위하고에 올리지 마세요.")
        if mv is None:                                         # 예전 기록 — 무엇을 옮겼는지 모른다
            notes.append(f"합칠 때 {into}{_ro(into)} 옮긴 넣은 파일 · 처리 이력 · 카드는 {into}에 그대로 둡니다.")
        else:
            files_bit = ([f"넣은 파일 {mv['inbox']}개" if mv.get("inbox") else ""]
                         if "inbox" in mv else ["넣은 파일" if mv.get("files") else ""])   # 예전 기록은 내부 파일까지 센 수라 수는 빼고
            left_up = max(0, int(mv.get("uploads") or 0) - up_back - up_marked) if "uploads_moved" not in rec else 0
            bits = [*files_bit, f"업로드본 {left_up}개" if left_up else "",
                    f"처리 이력 {int(mv['history']) - sb['history']}건" if int(mv.get("history") or 0) > sb["history"] else "",
                    f"카드 {mv['cards']}장" if mv.get("cards") else ""]
            bits = [b for b in bits if b]
            if bits:
                notes.append(f"합칠 때 {into}{_ro(into)} 옮긴 {' · '.join(bits)}{'은' if _has_jong(bits[-1]) else '는'} {into}에 그대로 둡니다.")
    shutil.rmtree(g, ignore_errors=True)
    load_clients.cache_clear()
    lost = [str(x) for x in rec.get("lost") or []] if "lost" in rec else ["카드번호", "대표자 주민등록번호", "적어 둔 승인번호", "위하고 기초정보"]
    if rec.get("why") == "import_undo":                       # 가져오기 되돌리기로 지운 곳 — 아래 안내('전표 검토 건 · 올림 표시도 돌아옴')와 다르다(아홉 번째 써 보기 중간)
        # 돌아온 것을 그대로 — '받은자료 폴더만'이라 했는데 조사표 속성도 돌아왔고, 기본 정보가 없던 곳에도 '다시 적어 주세요'였다(반박 검토 뒤 낮음)
        # 돌아온 것은 머리 줄이 이미 말한다 — 돌아오지 않은 것만(열 번째 써 보기 중간: 같은 목록을 두 번, 실제와 반대로 말했다)
        now_info = info_all()
        no_info = [n for n, info in (rec.get("info") or {}).items() if info and not now_info.get(n)]
        if no_info:
            notes.insert(0, "돌아오지 않은 것: 기본 정보 — 다시 적어 주세요.")
    if lost:                                                   # 실제로 있던 것만(예전 묶음은 기록이 없어 넷 다) — 다섯 번째 써 보기 낮음
        when = "합칠 때" if rec.get("merged_into") else "지울 때"
        notes.append(f"{' · '.join(lost)}{'은' if _has_jong(lost[-1]) else '는'} {when} 남기지 않아 되살아나지 않습니다 — 다시 넣어 주세요.")
    # 합쳐 되살렸으면 '지금 ○○에 합쳤습니다'(다섯 번째 써 보기 낮음: 합쳤는데 '수임처 목록에 되살렸습니다'라 했다)
    return {"ok": True, "what": f"수임처 {name}" + (f"({' · '.join(dict.fromkeys(done))})" if done else ""), "where": "수임처 목록",   # 괄호 앞 빈칸 · '(목록)'을 뺐다(열 번째 써 보기 중간)
            "parts": " · ".join(dict.fromkeys(done)) or "수임처 목록",   # 화면 알림 '다온인쇄를 되살렸습니다 — …'(이름이 두 번 나왔다, 일곱 번째 써 보기 낮음)
            "merged": bool(merge), "client": name, "sheet_back": any(str(x).startswith("전표 검토") for x in done),
            "note": " ".join(notes), "reviewed_back": reviewed}


def _rrn_hash(value: str, salt: str = "") -> str:
    """주민등록번호 비교용 해시('소금:해시') — 값은 남기지 않는다. 숫자만 본다(가운데 '-' 유무가 달라도 같은 번호)."""
    import secrets
    from kafa.security import hash_id
    digits = re.sub(r"\D", "", str(value or ""))
    if not digits:
        return ""
    salt = salt or secrets.token_hex(8)
    return f"{salt}:{hash_id(digits, salt=salt, length=24)}"


def _rrn_same(value: str, stored: str) -> bool:
    salt, _, _h = str(stored or "").partition(":")
    return bool(salt and _h) and _rrn_hash(value, salt) == stored


def _merge_undo_keep(rec: dict, notes: list[str] | None = None) -> list[str]:
    """합치기 기록(keep_before · keep_after)으로 남긴 쪽 칸을 되돌린다 — 지금 값이 합친 뒤 값 그대로인 칸만. 되돌린 칸 이름.
    notes 를 주면 되돌리지 않고 둔 칸의 알림을 더한다(합친 뒤 새로 적은 주민등록번호)."""
    from kafa import client_info as ci
    from kafa.client_info import LABEL as INFO_LABEL
    from kafa.clients_cli import _save
    keep = str(rec.get("merged_into") or "")
    before, after = rec.get("keep_before") or {}, rec.get("keep_after") or {}
    if not keep:
        return []
    out: list[str] = []
    if rec.get("rrn_copied"):
        # 합칠 때 없어진 쪽 주민등록번호를 남긴 쪽 빈 칸에 옮겼다 — 값은 기록에 없으니 남긴 쪽 칸을 비운다(다른 곳 번호가 남지 않게).
        # 없어진 쪽 번호는 기록에 남기지 않아 lost('대표자 주민등록번호')로 다시 넣으라고 알린다(일곱 번째 써 보기 검토 뒤 고침)
        # 합칠 때 번호의 해시가 기록에 있으면 지금 번호가 그 번호일 때만 지운다 — 합친 뒤 새로 적은 번호는 남긴다(일곱 번째 써 보기 낮음 검토 뒤).
        # 해시가 없는 예전 기록은 예전처럼 지운다
        info_now = ci.get(keep) or {}
        now_rrn = str(info_now.get("ceo_rrn") or "").strip()
        stored = str(rec.get("rrn_copied_hash") or "")
        if now_rrn and stored and not _rrn_same(now_rrn, stored):
            if notes is not None:
                notes.append(f"{keep}의 대표자 주민등록번호는 합친 뒤 새로 적은 번호라 그대로 두었습니다.")
        elif now_rrn:
            ci.save(keep, {k: v for k, v in info_now.items() if k != "ceo_rrn"})
            out.append(INFO_LABEL.get("ceo_rrn", "대표자 주민등록번호"))
    if not after:
        return out
    store, defaults, profiles = _client_store()
    if keep in profiles:
        now = dict(profiles.get(keep) or {})
        pb, pa = before.get("clients") or {}, after.get("clients") or {}
        changed = False
        for k, v in pa.items():
            if pb.get(k) == v or now.get(k) != v:
                continue
            if k in pb:
                now[k] = pb[k]
            else:
                now.pop(k, None)
            changed = True
            w = _MERGE_WORDS.get(k) or _FILL_WORD.get(k)
            if w and w not in out:
                out.append(w)
        if changed:
            if "client_type" in pb and "client_type_by" in pb:
                now["client_type_by"] = pb["client_type_by"]
            elif "client_type" not in pb:
                now.pop("client_type_by", None)
            profiles[keep] = now
            _save(store, profiles, defaults)
    info_now = ci.get(keep) or {}
    if info_now:
        ib, ia = before.get("info") or {}, after.get("info") or {}
        fixed = dict(info_now)
        for k, v in ia.items():
            if str(ib.get(k) or "") == str(v or "") or str(info_now.get(k) or "") != str(v or ""):
                continue
            fixed[k] = ib.get(k, "")
            w = INFO_LABEL.get(k, k)
            if w not in out:
                out.append(w)
        if fixed != info_now:
            ci.save(keep, fixed)
    return out


def _restore_client(ctx, src: Path, when: str) -> dict:
    """예전 방식(조각마다 따로 놓인) 수임처 삭제 되살리기 — 같은 폴더 이름 · 같은 때(분 단위)의 기록 · 폴더 · 업로드본 · 처리 중간.
    속성 · 기본 정보 · 계정과목은 지금 없을 때만. 자료요청서는 목록에 하나씩 따로 나온다."""
    import yaml

    from kafa import client_accounts
    from kafa.client_info import load_all as info_all
    from kafa.client_info import save as save_info
    from kafa.clients_cli import _save
    from kafa.config_loader import load_clients
    root = _trash_root(ctx) / "수임처"
    paths = _paths(ctx)
    _, orig = _split_stamp(src.name)
    dirname = orig[:-5] if src.suffix == ".yaml" and src.parent == root else orig
    minute = when[:16]
    same = lambda p, want: _split_stamp(p.name)[0][:16] == minute and _split_stamp(p.name)[1] == want   # noqa: E731
    done = []
    rec = next((p for p in root.glob("*.yaml") if same(p, dirname + ".yaml")), None)
    data = {}
    if rec is not None:
        data = yaml.safe_load(rec.read_text(encoding="utf-8")) or {}
    names = {dirname, *(data.get("clients") or {}), *(data.get("info") or {}), *(data.get("accounts") or {})}
    for name in names:
        _set_removed(ctx, name, False)                       # 먼저 — 아래에서 멈춰도 목록에는 다시 나온다
    if rec is not None:
        out, defaults, profiles = _client_store()
        add = {n: p for n, p in (data.get("clients") or {}).items() if p and n not in profiles}
        if add:
            profiles.update(add)
            _save(out, profiles, defaults)
            done.append("조사표 속성")
        have = info_all()
        for name, info in (data.get("info") or {}).items():
            if info and not have.get(name):
                save_info(name, info)
                done.append("기본 정보")
        for name, chart in (data.get("accounts") or {}).items():
            if chart and not client_accounts.load(name):
                client_accounts.save(name, chart)
                done.append("계정과목")
    folder = next((p for p in root.iterdir() if p.is_dir() and same(p, dirname)), None)
    if folder is not None:
        _merge_back(folder, paths.inbox / dirname)
        done.append("받은자료 폴더")
    found = {}
    for part in ("업로드본", "처리중간"):
        d = root / part
        found[part] = next((x for x in d.iterdir() if same(x, dirname)), None) if d.is_dir() else None
    done += _restore_uploads_and_state(paths, found["업로드본"], found["처리중간"], dirname)   # '올렸음' 표시가 되살린 파일을 따라가게
    if rec is not None:
        rec.unlink()
    load_clients.cache_clear()
    if not done and rec is None:
        raise ActionError("되살릴 것을 찾지 못했습니다.")
    return {"ok": True, "what": f"수임처 {dirname}" + (f"({' · '.join(dict.fromkeys(done))})" if done else ""), "where": "수임처 목록", "client": dirname,
            "parts": " · ".join(dict.fromkeys(done)) or "수임처 목록",
            "note": "예전 방식으로 지운 곳이라 카드번호 · 주민등록번호 · 그때 전표 검토의 건 · 위하고 올림 표시는 돌아오지 않습니다 — 다시 넣어 주세요."}


# ── 위하고 자동 받기(2026-12-14 사용자 — 사람이 로그인하고 프로그램은 받기만, kafa/collect.py) ──

BASICS_FOLDER = "6_기초정보"          # 위하고에서 받은 기초정보 파일(<수임처>/<수임처>_거래처등록_일반.xlsx …)


def _register_basics(ctx, name: str, paths: list) -> dict:
    """받은 기초정보 파일들을 그 수임처에 등록 — 수임처 상세 › 기초정보 '가져오기'와 같다. 결과는 건수만."""
    from kafa import client_basics
    from kafa.client_info import KEYS
    from kafa.config_loader import load_clients
    from kafa.screen.wehago_clients import settings as wc_settings
    calias = {k: str(v) for k, v in ((wc_settings(ctx.config_dir).get("fields") or {}).items()) if str(v) in KEYS}
    from kafa import client_accounts as _ca
    chart_before = _ca.load(name)
    before_ok = _ok_keys(ctx, name)
    report = client_basics.import_files(name, [(Path(p).name, Path(p)) for p in paths], config_dir=ctx.config_dir,
                                        company_alias=calias, on_company=_company_to_info)
    load_clients.cache_clear()
    if any(x.get("kind") == "계정과목" and not x.get("error") for x in report):
        _backup_chart(ctx, name, chart_before)                    # 도우미 · 자동 받기로 계정표가 바뀌어도 앞 표는 휴지통에(검토 후속)
    kinds = [x.get("kind") for x in report if x.get("kind") and not x.get("error")]
    bad = sum(1 for x in report if x.get("error"))
    note = " · ".join(dict.fromkeys(kinds)) + (f" (못 읽은 것 {bad})" if bad else "")
    out = {"report": report, "note": note}
    if any(x.get("kind") == "계정과목" and not x.get("error") for x in report):
        out.update(_with_changed(rematch_after_chart(ctx, name), _unconfirm_broken(ctx, name, before_ok)))   # 새 계정표로 다시 맞춘다(2026-12-20 사용자) · 거둔 확정 기록도 여기서
    return out


def _collect_targets(ctx, names=None) -> list[dict]:
    """받을 수임처 — 고른 것(없으면 수임 중인 모든 수임처). 위하고 수임처코드(가져온 것)가 있으면 그것으로 연다."""
    from kafa.screen.wehago_clients import load_links
    links = load_links()
    rows = [c for c in clients_overview(ctx) if c.get("engaged") != "해지"]
    want = {str(n) for n in (names or [])}
    out = []
    for c in rows:
        if want and c["name"] not in want:
            continue
        out.append({"name": c["name"], "cno": str((links.get(c["name"]) or {}).get("cno") or "")})
    return out


def _automation() -> bool:
    from kafa.browser_mode import automation_on
    return automation_on()


def _browser_ready() -> bool:
    """자동화 창 일(위하고 자동 받기 · 대행사 조회)을 누를 수 있는지 — 도구가 깔렸고 자동화 창을 켜 두었을 때만(기본 끔)."""
    import importlib.util
    return importlib.util.find_spec("playwright") is not None and _automation()


def _need_automation() -> None:
    """자동화 창을 여는 일 앞에서 — 꺼져 있으면(기본) 열지 않고 까닭을 화면에."""
    if not _automation():
        from kafa.browser_mode import OFF_MESSAGE
        raise ActionError(OFF_MESSAGE)


def browser_mode(ctx) -> dict:
    from kafa.browser_mode import ENV, _env, automation_on
    return {"automation": automation_on(), "forced": _env() is not None, "env": ENV}


def browser_mode_set(ctx, on: bool) -> dict:
    """관리 › 설정 › 자동화 창 — 켜고 끄기(이 PC 에만). 끄면 열려 있는 kafa 위하고 창은 그대로 두고 새로 열지만 않는다."""
    from kafa.browser_mode import set_automation
    set_automation(bool(on))
    return browser_mode(ctx)


def collect_state(ctx) -> dict:
    from kafa.collect import CollectJob, load_flow
    job = ctx.collect_job
    flow = load_flow()
    out = {"ready": _browser_ready(), "automation": _automation(),
           "flow": {"steps": len(flow["steps"]), "files": flow.get("files", 0), "recorded_at": flow.get("recorded_at", "")}
           if flow else None,
           "wehago": {"open": bool(ctx.wehago and ctx.wehago.alive), "error": getattr(ctx.wehago, "error", "") or ""},
           "running": bool(job and job.running), "phase": getattr(job, "phase", "") if job else "",
           "message": getattr(job, "message", "") if job else "", "kind": "",
           "clients": []}
    if isinstance(job, CollectJob):
        out["kind"] = "collect"
        snap = job.snapshot()
        out["clients"] = [{"name": c["name"], **snap.get(c["name"], {})} for c in job.clients]
    elif job is not None:
        out["kind"] = "record"
        out["record"] = {"client": job.client["name"], "steps": len(job.steps), "files": job.files, "saved": job.saved}
    return out


def _wehago_window(ctx):
    """kafa 가 연 위하고 창(하나) — 'Wehago' 단추 · 자동 받기 · 화면 기록이 함께 쓴다."""
    from kafa.collect import WehagoSession, WehagoWindow
    if ctx.wehago is None:
        ctx.wehago = WehagoWindow(session_factory=ctx.collect_session or (lambda: WehagoSession(config_dir=ctx.config_dir)),
                                  config_dir=ctx.config_dir)
    return ctx.wehago


def _plain_wehago(ctx) -> list:
    """일반 브라우저에 켜진 위하고 창 [(hwnd, 제목)] — 프로그램이 다룰 수 없는 창(kafa 창이 떠 있으면 보지 않는다)."""
    if ctx.plain_wehago is not None:
        return list(ctx.plain_wehago[0]())
    from kafa.collect import _cfg
    from kafa.winfocus import BROWSER_PROCESSES, browser_windows
    b = _cfg(ctx.config_dir).get("browser") or {}
    return browser_windows(b.get("plain_titles") or ["WEHAGO"], b.get("plain_processes") or BROWSER_PROCESSES,
                           exclude=b.get("plain_exclude") or ("Claude",))


def _close_plain(ctx, wins) -> int:
    if ctx.plain_wehago is not None:
        return ctx.plain_wehago[1]([h for h, _ in wins])
    from kafa.winfocus import close_windows
    return close_windows([h for h, _ in wins])


def _need_window(ctx, force: bool) -> dict | None:
    """kafa 위하고 창이 없을 때 — 일반 브라우저에 위하고가 켜져 있으면 먼저 묻는다(화면이 진행 · 취소 → 닫힘 경고 → 다시 force 로).
    force 면 그 창을 닫고 연다. 물어야 하면 화면에 돌려줄 값, 아니면 None."""
    win = _wehago_window(ctx)
    if win.alive:
        return None
    plain = _plain_wehago(ctx)
    if plain and not force:
        return {"ok": False, "plain": len(plain), "titles": [str(t)[:120] for _, t in plain],    # 닫힐 창 — 화면에서 보고 고른다
                "message": "위하고가 일반 브라우저로 켜져 있습니다 — 그 창은 프로그램이 다룰 수 없어 자동 수집에 쓸 수 없습니다."}
    if plain:
        _close_plain(ctx, plain)
        import time as _t
        _t.sleep(0.8)                                     # 브라우저가 창을 닫을 틈
    return None


def wehago_open(ctx, force: bool = False) -> dict:
    """위 띠 'Wehago' — kafa 가 다룰 수 있는 위하고 창을 연다(이미 떠 있으면 앞으로). 로그인은 사람이.
    자동화 창이 꺼져 있으면(기본, 2026-12-17 사용자) 평소 브라우저로 위하고 주소만 연다(config/links.yaml wehago)."""
    if not _automation() and not (ctx.wehago and ctx.wehago.alive):
        out = open_link(ctx, "wehago", prefer_edge=True)
        return {"ok": True, "browser": True, "name": out.get("name", "위하고")}
    win = _wehago_window(ctx)
    if win.alive:
        win.open()
        return {"ok": True, "already": True}
    ask = _need_window(ctx, force)
    if ask:
        return ask
    win.open()
    return {"ok": True}


def _collect_busy(ctx) -> None:
    if ctx.collect_job is not None and ctx.collect_job.running:
        raise ActionError("위하고 창이 이미 열려 있습니다. 끝나거나 멈춘 뒤 다시 눌러 주세요.")
    if ctx.pg_job is not None and getattr(ctx.pg_job, "running", False):
        raise ActionError("대행사 조회가 진행 중입니다. 끝난 뒤 눌러 주세요.")


COLLECT_PARTS = ("cards", "basics")


def _last_month() -> str:
    d = datetime.now().replace(day=1)
    return (d.replace(year=d.year - 1, month=12) if d.month == 1 else d.replace(month=d.month - 1)).strftime("%Y-%m")


def _save_card_month(ctx, name: str, src: Path, month: str) -> str:
    """한 해 치 신용카드 다운로드본에서 그 달 · 새 건만 떼어 받은자료에 넣는다 → 화면에 보일 한 줄(건수만).
    이미 업로드본을 만든 건(그 수임처 _state/dup.json) · 넣어 둔 처리 전 파일의 건은 뺀다(거래 키로)."""
    from kafa.io_wehago import month_split
    from kafa.io_wehago.reader import read_download_xlsx
    from kafa.jsonstore import load_json
    paths = _paths(ctx)
    folder = paths.inbox / _client_dir_name(name)
    rows = read_download_xlsx(src)
    done = set(load_json(paths.internal / folder.name / "_state" / "dup.json", []) or [])
    waiting = []
    for f in _waiting(folder):
        try:
            waiting += read_download_xlsx(f)
        except Exception:  # noqa: BLE001 — 형식이 다른 파일(개인카드 변환본 등)은 비교하지 않는다
            continue
    y, m = month.split("-")
    if not any(k.startswith(f"{y}-") for k in month_split.months_in(rows)) and rows:
        got = ", ".join(sorted({k[:4] for k in month_split.months_in(rows)})) or "?"
        raise ActionError(f"받은 신용카드 자료는 {got}년 것이라 {y}년 {int(m)}월이 없습니다 — 위하고 신용카드 화면의 기수를 {y}년으로 바꿔야 합니다.")
    out, new, dup = month_split.pick(rows, month, done, waiting, config_dir=ctx.config_dir)
    if not new:
        return f"신용카드 {int(m)}월 새 건 없음" + (f"(이미 있는 {dup}건)" if dup else "")
    dest = folder / f"{y}년{int(m):02d}월_위하고.xlsx"
    n = 2
    while dest.exists():
        dest = folder / f"{y}년{int(m):02d}월_위하고 ({n}).xlsx"
        n += 1
    month_split.write(out, dest)
    _log_collect(_paths(ctx), folder.name, {month: new}, "위하고 자동 받기", dest.name)
    return f"신용카드 {int(m)}월 새 건 {new}건" + (f"(이미 있는 {dup}건은 처리하기가 뺌)" if dup else "")


def collect_start(ctx, names=None, parts=None, month: str = "", force: bool = False) -> dict:
    """위하고 창이 뜨면 사람이 로그인하고, 수임처마다 신용카드 매입(그 달 · 새 건만 → 받은자료) · 기초정보(→ 6_기초정보 · 등록)를 받는다."""
    from kafa.collect import CollectJob, WehagoSession, _cfg
    from kafa.fetch.basics_script import run_basics
    from kafa.fetch.card_script import run_card
    _need_automation()
    _collect_busy(ctx)
    want = [p for p in (parts or COLLECT_PARTS) if p in COLLECT_PARTS]
    if not want:
        raise ActionError("받을 것을 골라 주세요(신용카드 매입 · 기초정보).")
    month = str(month or "").strip() or _last_month()
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", month):
        raise ActionError("달은 2026-11 처럼 골라 주세요.")
    targets = _collect_targets(ctx, names)
    if not targets:
        raise ActionError("받을 수임처가 없습니다.")
    fcfg = _cfg(ctx.config_dir)
    ask = _need_window(ctx, force)
    if ask:
        return ask
    win = _wehago_window(ctx)
    own = win.open()                                       # 켜져 있는 kafa 위하고 창이 있으면 그 창에서(사용자 2026-12-16)

    def cards(pg, n, folder):
        said: list[str] = []
        src = run_card(pg, n, Path(folder) / "신용카드_한해.xlsx", fcfg, say=said.append)
        if src is None:
            why = next((m.split(":", 1)[1].strip() for m in reversed(said) if m.startswith("자료 없음:")), "")
            return [], [], [f"신용카드 자료 없음({why})" if why else "신용카드 자료 없음"], False
        try:
            return [], [], [_save_card_month(ctx, n, Path(src), month)], True
        except ActionError as e:
            return [], [str(e)], [], False

    runs = {"cards": ("신용카드", cards),
            "basics": ("기초정보", lambda pg, n, folder: run_basics(pg, n, folder, config_dir=ctx.config_dir,
                                                                    should_stop=lambda: job.stop))}
    job = CollectJob(clients=targets, on_files=lambda n, paths: _register_basics(ctx, n, paths),
                     parts=[runs[p] for p in want], save_dir=_paths(ctx).base / BASICS_FOLDER,
                     session_factory=ctx.collect_session or (lambda: WehagoSession(config_dir=ctx.config_dir)),
                     config_dir=ctx.config_dir, debug_dir=_paths(ctx).internal / "collect_debug",
                     window=win, own_window=own)
    ctx.collect_job = job
    job.start()
    return {"ok": True, "count": len(targets), "month": month, "parts": want, "reused": not own}


def collect_record(ctx, name: str, force: bool = False) -> dict:
    """처음 한 번 — 위하고 창에서 한 수임처의 기초정보 엑셀을 사람이 직접 받는 동안 순서를 기록한다."""
    from kafa.collect import RecordJob, WehagoSession
    _need_automation()
    _collect_busy(ctx)
    target = _collect_targets(ctx, [str(name or "").strip()])
    if not target:
        raise ActionError("기록할 수임처를 골라 주세요.")
    ask = _need_window(ctx, force)
    if ask:
        return ask
    win = _wehago_window(ctx)
    own = win.open()
    job = RecordJob(client=target[0], on_files=lambda n, paths: _register_basics(ctx, n, paths),
                    session_factory=ctx.collect_session or (lambda: WehagoSession(config_dir=ctx.config_dir)),
                    config_dir=ctx.config_dir, window=win, own_window=own)
    ctx.collect_job = job
    job.start()
    return {"ok": True}


def collect_stop(ctx) -> dict:
    """수집 중단(자동 받기 — 지금 단계가 끝나면 멈추고 위하고 창을 닫는다) · 기록 끝(화면 기록 — 지금까지 받은 순서를 저장)."""
    job = ctx.collect_job
    if job is None or not job.running:
        return {"ok": True, "running": False}
    job.stop = True
    from kafa.collect import CollectJob
    if isinstance(job, CollectJob):
        job.message = ("멈추는 중… 지금 단계가 끝나면 위하고 창을 닫습니다" if job.own_window
                       else "멈추는 중… 지금 단계가 끝나면 멈춥니다(위하고 창은 그대로)")
    return {"ok": True, "running": True}


# ── 위하고 반영 1단계 — 대조표(계획 docs/proposals/위하고_올림_개선_계획.md, kafa/wehago_compare.py) ──

def _wehago_filled(ctx, folder: str, period: str) -> int:
    """대조표의 '고친 뒤'(다시 받은 엑셀 · 위하고 표 읽기)에서 kafa 는 비워 올렸고 위하고에서 계정을 채운 줄 수. '고친 뒤'가 없으면 0."""
    if not (_after_path(ctx, folder, period).exists() or _after_path(ctx, folder, period, "json").exists()):
        return 0
    try:
        st = compare_state(ctx, folder, period)
    except Exception:  # noqa: BLE001 — 대조표를 못 만들면 빼지 않는다(예전처럼)
        return 0
    return sum(1 for a in st.get("after") or [] if a.get("state") == "wehago_filled")


def _after_path(ctx, folder: str, period: str, kind: str = "xlsx") -> Path:
    """고친 뒤 위하고 줄 — 다시 받은 엑셀(.xlsx) 또는 위하고 표 읽기 파일(.json, S1). 한 달에 하나만 둔다(나중에 넣은 것)."""
    from kafa.wehago_compare import SNAP_DIR
    return _paths(ctx).internal / SNAP_DIR / folder / f"{period}_고친뒤.{kind}"


GRID_READ_FIELDS = ("seq", "date", "vendor", "vendor_code", "card_code", "bizno", "credit_name", "credit_code", "nts", "bizcond", "bizcate", "item", "supply", "vat", "service", "total", "type",
                    "debit_name", "debit_code", "status")


def _wehago_fix_cfg(ctx) -> dict:
    import yaml
    p = Path(ctx.config_dir or Path(__file__).resolve().parents[2] / "config") / "fetch" / "wehago_fix.yaml"
    try:
        return yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    except (OSError, ValueError, yaml.YAMLError):
        return {}


READ_ENGINE = Path(__file__).resolve().parents[1] / "fetch" / "wehago_read.js"
READ_PURPOSES = ("compare", "intake", "pg", "button")
INTENT_TTL = 3 * 3600                     # kafa 의 '위하고 표 읽기' 요청을 즐겨찾기 단추 파일에 쓰는 시간


def wehago_read_cfg(ctx, period: str = "", purpose: str = "compare", via: str = "console", client: str = "") -> dict:
    """위하고 표 읽기 엔진(kafa/fetch/wehago_read.js)에 넘길 데이터 — 칸 이름 · 출처 · 달 · 일회 번호 · 엔진 판(코드 없음, 실명 없음).
    콘솔 · 즐겨찾기 단추는 스크립트 안에, 도우미(확장)는 kafa 창이 넘긴다."""
    import hashlib
    import json
    import secrets
    cfg = _wehago_fix_cfg(ctx)
    fields = {k: str(v) for k, v in ((cfg.get("grid") or {}).get("list") or {}).items() if k in GRID_READ_FIELDS and isinstance(v, str)}
    if not {"date", "vendor", "total", "type"} <= set(fields):
        raise ActionError("위하고 표 칸 설정(config/fetch/wehago_fix.yaml grid.list)이 비어 있습니다 — 아드님께 알려 주세요.")
    period = str(period or "").strip()
    if period and not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", period):
        raise ActionError("달은 2026-11 처럼 골라 주세요.")
    origins = [str(o) for o in ((cfg.get("bridge") or {}).get("origins") or [])]
    engine = hashlib.sha1((_engine_code(READ_ENGINE.read_text(encoding="utf-8"))
                           + json.dumps([fields, origins, str((cfg.get("bridge") or {}).get("title_company") or ""),
                                         (cfg.get("bridge") or {}).get("header_company") or {}], sort_keys=True, ensure_ascii=False)).encode("utf-8")).hexdigest()[:10]   # 주석만 바뀐 판은 같은 판
    conf = {"mode": "run", "fields": fields, "origins": origins, "period": period, "engine": engine, "via": via,
            "title_company": str((cfg.get("bridge") or {}).get("title_company") or ""),
            "header": (cfg.get("bridge") or {}).get("header_company") or {},
            "purpose": purpose if purpose in READ_PURPOSES else "compare"}   # 어디에 넣을지(즐겨찾기 단추는 button — kafa 의 읽기 요청을 따른다)
    if via != "button":                                                    # 단추는 여러 번 누른다 — 이름은 누를 때마다(엔진이 시각으로)
        conf["run"] = datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(2)
    try:
        from kafa.screen.grid_inbox import auto_on, downloads_dir
        conf["auto"] = bool(auto_on(ctx) and downloads_dir(ctx).is_dir())      # 저절로 가져감을 약속해도 되는지
    except Exception:  # noqa: BLE001
        conf["auto"] = False
    return conf


def _engine_code(src: str) -> str:
    """엔진에서 실제로 도는 글 — 한 줄 주석을 뺀다(즐겨찾기 단추에 넣는 것과 같게). 판(engine)은 이것으로 센다."""
    return "\n".join(ln for ln in src.split("\n") if not ln.lstrip().startswith("//")).strip()


def _read_engine_with(conf: dict) -> str:
    import json
    src = READ_ENGINE.read_text(encoding="utf-8")
    a, b = "/*KAFA_CFG*/", "/*KAFA_CFG_END*/"
    i, j = src.index(a), src.index(b)
    return src[:i + len(a)] + json.dumps(conf, ensure_ascii=False) + src[j:]


def wehago_read_script(ctx, client: str = "", period: str = "", purpose: str = "compare") -> dict:
    """S1 — 위하고 신용카드 표 읽기 스크립트(읽기만, 콘솔). 칸 이름 · 출처는 config/fetch/wehago_fix.yaml(실화면에서 확인한 것)에서 넣는다.
    거래처 · 수임처 이름은 넣지 않는다(달 · 일회 번호 · 파일 이름에 쓸 그 수임처 사업자번호만)."""
    conf = wehago_read_cfg(ctx, period, purpose, "console")
    if client:                                              # 파일 이름에 그 수임처 사업자번호(등록돼 있을 때만 — 2026-12-19 사용자)
        biz = re.sub(r"\D", "", next((str(c.get("bizno") or "") for c in clients_overview(ctx) if c["name"] == _client_dir_name(client)), ""))
        if len(biz) == 10:
            conf["file_tag"] = biz
    remember_run(ctx, conf["run"], client, conf["purpose"], conf["period"])
    return {"script": _read_engine_with(conf), "run": conf["run"]}


RUN_TTL = 24 * 3600                     # kafa 가 수임처를 알고 만든 읽기(일회 번호) — 그 파일은 그 수임처로(하루)


def _runs_file(ctx) -> Path:
    return _paths(ctx).internal / "grid_runs.json"           # 이 PC 의 _내부 에만(수임처 이름) — kafa 를 다시 켜도 이어서


def remember_run(ctx, run: str, client: str, purpose: str, period: str) -> None:
    """콘솔 스크립트 · 도우미 읽기의 일회 번호 → 수임처. 스크립트(클립보드)에는 이름을 넣지 않고 kafa 만 기억한다."""
    if not run or not client:
        return
    f = _runs_file(ctx)
    try:
        runs = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    except (OSError, ValueError):
        runs = {}
    now = time.time()
    runs = {k: v for k, v in runs.items() if isinstance(v, dict) and now - float(v.get("at") or 0) <= RUN_TTL}
    runs[run] = {"client": _client_dir_name(client), "purpose": purpose, "period": period, "at": now}
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(runs, ensure_ascii=False), encoding="utf-8")


def run_owner(ctx, run: str) -> dict | None:
    if not run:
        return None
    try:
        v = json.loads(_runs_file(ctx).read_text(encoding="utf-8")).get(run)
    except (OSError, ValueError, AttributeError):
        return None
    if isinstance(v, dict) and time.time() - float(v.get("at") or 0) <= RUN_TTL and v.get("client"):
        return v
    return None


def wehago_bookmarklet(ctx) -> dict:
    """즐겨찾기 단추 'kafa 표 읽기'(javascript: 주소) — 엔진 + 칸 이름만(수임처 · 달 없음 — 어디에 넣을지는 kafa 의 읽기 요청).
    한 줄 주석은 빼고 모두 %-인코딩한다(주소에서 줄바꿈이 사라지면 // 주석이 뒤를 먹는다). 끝의 void 0 — 주소 결과로 위하고 화면이 바뀌지 않게."""
    from urllib.parse import quote
    conf = wehago_read_cfg(ctx, "", "button", "button")
    code = _engine_code(_read_engine_with(conf)) + "\nvoid 0;"
    return {"href": "javascript:" + quote(code, safe="!$&'()*+,;=:@/?-._~[]{}|^`"), "engine": conf["engine"]}


def bookmarklet_page(ctx) -> str:
    """평소 Edge 에서 여는 단추 만들기 쪽(127.0.0.1/bookmarklet) — 끌어다 놓을 링크와 순서만(실명 없음)."""
    import html
    href = html.escape(wehago_bookmarklet(ctx)["href"], quote=True)
    return f"""<!doctype html><html lang="ko"><meta charset="utf-8"><title>kafa 표 읽기 단추 만들기</title>
<style>body{{font:16px/1.6 'Malgun Gothic',sans-serif;margin:32px auto;max-width:720px;padding:0 16px;color:#111}}
a.bm{{display:inline-block;padding:10px 18px;border-radius:8px;background:#0a7d4f;color:#fff;font-weight:700;text-decoration:none;cursor:grab}}
ol li{{margin:6px 0}}.note{{color:#555;font-size:14px}}button{{font:inherit;padding:6px 12px}}</style>
<h1>kafa 표 읽기 단추 만들기</h1>
<p>위하고 신용카드 화면의 표를 <b>읽기만</b> 해서 kafa 로 넘기는 즐겨찾기 단추입니다. 위하고 자료는 바꾸지 않습니다.</p>
<ol>
<li><b>Ctrl + Shift + B</b> 를 눌러 즐겨찾기 막대를 보이게 합니다(이미 보이면 그대로).</li>
<li>아래 초록 단추를 마우스로 <b>끌어다 즐겨찾기 막대에 놓습니다</b>(누르지 마세요).</li>
<li>위하고 › 그 수임처 › 회계 › 신용카드 화면에서 조회하고 위쪽 목록 표의 줄을 한 번 누른 뒤, 즐겨찾기 막대의 <b>kafa 표 읽기</b>를 누릅니다.</li>
</ol>
<p><a class="bm" href="{href}" onclick="event.preventDefault();alert('누르지 말고 즐겨찾기 막대로 끌어다 놓아 주세요.')">kafa 표 읽기</a></p>
<p class="note">끌어다 놓기가 안 되면: <button type="button" id="cp">단추 주소 복사</button> → 즐겨찾기 막대에서 오른쪽 클릭 › 즐겨찾기 추가 › 이름 'kafa 표 읽기', URL 칸에 붙여 넣기.</p>
<p class="note">kafa 가 새 버전으로 바뀌어 단추를 다시 만들라는 알림이 뜨면, 이 쪽을 다시 열어 새 단추를 놓고 옛 단추는 지웁니다.</p>
<script>document.getElementById('cp').onclick=()=>navigator.clipboard.writeText(document.querySelector('a.bm').href).then(()=>alert('복사했습니다.'));</script>
</html>"""


def open_bookmarklet_page(ctx) -> dict:
    """단추 만들기 쪽을 평소 Edge 의 보통 탭으로(kafa 창은 즐겨찾기 막대가 없는 앱 창)."""
    url = f"http://127.0.0.1:{ctx.port}/bookmarklet"
    if not ctx.port:
        raise ActionError("kafa 주소를 모릅니다 — kafa 를 다시 켜 주세요.")
    if ctx.opener:
        ctx.opener(url)
    else:
        from kafa.winapp import open_in_edge
        if not open_in_edge(url):
            import webbrowser
            webbrowser.open(url)
    return {"ok": True, "url": url}


_PW_ONLY = (":has-text", ":text-is", ":text(", "text=", ">>", ":visible", ":nth-match")   # Playwright 전용 — 브라우저 querySelector 가 못 읽는다


def _css_only(v) -> list[str]:
    from kafa.fetch.wehago import _as_list
    return [str(x) for x in _as_list(v) if str(x).strip() and not any(t in str(x) for t in _PW_ONLY)]


def wehago_open_cfg(ctx, client: str) -> dict:
    """kafa 도우미가 위하고에서 그 수임처를 열고 신용카드 화면까지 갈 때 쓸 것 — 수임처 이름 · 위하고 수임처코드 · 실화면에서 맞춘
    글자 · 위치(config/fetch/wehago.yaml). 코드는 없다(데이터만). 저장 · 전송 같은 단추 글자도 넘겨 도우미가 누르지 않게 한다."""
    from kafa.collect import _cfg
    from kafa.screen.wehago_clients import load_links
    name = str(client or "").strip()
    if not name or name not in {c["name"] for c in clients_overview(ctx)}:
        raise ActionError("수임처를 골라 주세요.")
    cfg = _cfg(ctx.config_dir)
    sel = cfg.get("selectors") or {}
    ho = cfg.get("helper_open") or {}
    label = str(cfg.get("client_open_button_text") or "").strip()
    if not label:
        raise ActionError("설정(config/fetch/wehago.yaml client_open_button_text)에 수임처 줄에서 누를 단추 글자가 없습니다.")
    search = _css_only(sel.get("client_search_input"))
    ready = _css_only(sel.get("search_button"))
    if not search or not ready:
        raise ActionError("설정(config/fetch/wehago.yaml)에 수임처 검색 칸 · 신용카드 조회 단추 위치가 없습니다.")
    pop = cfg.get("popups") or {}
    from kafa.clients import strip_code_prefix
    link = load_links().get(name) or {}
    wname = str(link.get("name") or "").strip()                 # 위하고 목록의 이름 그대로(수임처관리 가져오기 때 남김)
    exact, loose = _wehago_names(ctx, name)
    acc = str(link.get("acc_url") or "")
    if not _acc_url_current(acc, str(link.get("acc_url_year") or "")) or not _acc_url_ok(acc, str(link.get("cno") or "")):
        acc = ""                                                  # 기수가 지난 주소 · 수임처코드가 다른 주소는 쓰지 않는다 — 목록 길로
    return {
        "client": name, "cno": str(link.get("cno") or ""), "acc_url": acc,
        # 검색 칸에는 앞 번호 표시를 뗀 위하고 이름(없으면 kafa 이름). 줄은 수임처코드 → 이름 그대로 → (안전할 때만) 앞 번호를 뗀 이름 순으로
        "search": strip_code_prefix(wname or name), "names": exact, "loose": loose,
        "dashboard_url": str(cfg.get("dashboard_url") or ""), "dashboard_host": str(ho.get("dashboard_host") or "www.wehago.com"),
        "search_input": search, "open_button": label, "ledger_ready": ready,
        "ledger_menu": [str(x) for x in (ho.get("ledger_menu_texts") or []) if str(x).strip()],
        "name_display": _css_only(sel.get("client_name_display")),
        "close_texts": [str(x) for x in (pop.get("close_texts") or [])],
        "human_only": [str(x) for x in (cfg.get("human_only_buttons") or [])],
        "human_allow": [str(x) for x in (cfg.get("human_only_allow") or [])],
        "wait": {k: int(ho.get(k) or d) for k, d in (("login_wait_ms", 600000), ("row_wait_ms", 20000), ("ledger_wait_ms", 30000),
                                                     ("ledger_quick_ms", 6000), ("plan_ttl_ms", 900000))},
    }


_ACC_URL = re.compile(r"^https://smarta\.wehago\.com/[^\s]*[?&]cno=(\d+)(?:&|$)")


def _acc_url_ok(url: str, cno: str) -> bool:
    """도우미가 기억해 둔 회계 탭 주소를 바로 열어도 되는지 — 위하고 회계 주소이고, 수임처코드를 알면 주소의 것과 같아야."""
    m = _ACC_URL.match(str(url or ""))
    return bool(m) and (not cno or m.group(1) == cno)


def _acc_url_current(url: str, year: str) -> bool:
    """기억한 회계 주소가 지금 기수의 것인가 — 주소의 조회 기간 searchData=YYYYMMDDYYYYMMDD(실화면 주소, 기수 기간) 안에 오늘이 들면.
    결산월이 12월이 아닌 법인도 맞게(반박 검토 2026-12-20). 기간이 없으면 기억한 해와 올해가 같을 때만."""
    today = datetime.now().strftime("%Y%m%d")
    m = re.search(r"[?&]searchData=(\d{8})(\d{8})(?:&|$)", str(url or ""))
    if m:
        return m.group(1) <= today <= m.group(2)
    return bool(year) and year == today[:4]


def wehago_acc_url_save(ctx, client: str, url: str) -> dict:
    """도우미가 그 수임처 회계 탭을 연 주소(수임처코드 · 회사 · 기수가 다 들어 있다)를 이 PC 에 기억 — 다음엔 목록 검색 없이 바로 연다
    (2026-12-20 사용자: '해당 수임처 url 로 바로 넘어가게'). 그해에만 쓴다(기수가 바뀌면 지난 장부가 열리지 않게). 값은 wehago_links.yaml(0600)."""
    from kafa.screen import wehago_clients
    name = str(client or "").strip()
    if not name or name not in {c["name"] for c in clients_overview(ctx)}:
        raise ActionError("수임처를 골라 주세요.")
    url = str(url or "").strip()[:2000]
    cno = str((wehago_clients.load_links().get(name) or {}).get("cno") or "")
    if not _acc_url_ok(url, cno):
        return {"ok": False, "saved": False}
    ids = {"acc_url": url, "acc_url_year": datetime.now().strftime("%Y")}
    if not cno:
        ids["cno"] = _ACC_URL.match(url).group(1)
    wehago_clients.save_links({name: ids})
    return {"ok": True, "saved": True}


def _basics_flow_cfg(ctx) -> dict:
    import yaml
    p = Path(ctx.config_dir or Path(__file__).resolve().parents[2] / "config") / "fetch" / "wehago_basics_flow.yaml"
    try:
        return yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    except (OSError, ValueError, yaml.YAMLError):
        return {}


BASICS_KINDS = ("일반", "금융", "카드", "계정과목")          # 고를 수 있는 기초정보(거래처등록 탭 셋 + 계정과목)


def wehago_basics_cfg(ctx, client: str, kinds=None) -> dict:
    """kafa 도우미가 그 수임처를 열고 기초정보(거래처등록 일반 · 금융 · 카드, 계정과목)를 읽을 때 쓸 것 — '위하고에서 열기'와 같은 데이터 +
    기초정보 화면 글자 · 표 그릇(config/fetch/wehago_basics_flow.yaml, 실화면 2026-12-14 · 15) + 화면 회사 알아보기(wehago_fix.yaml bridge)."""
    cfg = wehago_open_cfg(ctx, client)
    flow = _basics_flow_cfg(ctx)
    hp = flow.get("helper") or {}
    vendor, acc = flow.get("vendor") or {}, flow.get("accounts") or {}
    alias = {str(k): [str(x) for x in (v or [])] for k, v in (flow.get("header_alias") or {}).items()}
    acc_heads = [str(x) for x in (acc.get("header_texts") or ["Code", "계정과목", "구분", "사용", "관계"])]
    bridge = _wehago_fix_cfg(ctx).get("bridge") or {}
    cfg.update({
        "goal": "basics",
        "basics": {
            "menu": str(flow.get("menu_text") or ""), "vendor_screen": str(vendor.get("screen_text") or ""),
            "tabs": [str(x) for x in (vendor.get("tabs") or [])], "accounts_screen": str(acc.get("screen_text") or ""),
            "accounts_alt": [str(x) for x in (hp.get("accounts_screen_alt") or [])],
            "accounts_code": str(hp.get("accounts_screen_code") or ""), "accounts_ready": [str(x) for x in (hp.get("accounts_ready") or [])],
            "route_wait_ms": int(hp.get("route_wait_ms") or 10000),
            "need_heads": [str(x) for x in (hp.get("need_heads") or ["Code"])],
            "account_heads": [[h] + alias.get(h, []) for h in acc_heads],
            "containers": [str(x) for x in (flow.get("grid_containers") or [])], "row_offset": int(flow.get("grid_first_row_offset") or 45),
            "screen_wait_ms": int(hp.get("screen_wait_ms") or 20000), "tab_wait_ms": int(hp.get("tab_wait_ms") or 2000),
            "arm_ms": int(hp.get("arm_ms") or 120000), "settle_ms": int(hp.get("settle_ms") or 8000),
            "read_retries": int(hp.get("read_retries") or 3), "retry_wait_ms": int(hp.get("retry_wait_ms") or 1500),
            "header_company": bridge.get("header_company") or {}, "title_company": str(hp.get("title_company") or ""),
        },
    })
    if not (cfg["basics"]["menu"] and cfg["basics"]["vendor_screen"] and cfg["basics"]["tabs"]):
        raise ActionError("설정(config/fetch/wehago_basics_flow.yaml)에 기초정보 메뉴 · 화면 글자가 없습니다.")
    want = [k for k in (kinds or BASICS_KINDS) if k in BASICS_KINDS]          # 고른 것만 읽는다(2026-12-20 사용자: 무엇을 수집할지 고르게)
    if not want:
        raise ActionError("수집할 기초정보를 하나 이상 골라 주세요.")
    bs = cfg["basics"]
    bs["tabs"] = [t for t in bs["tabs"] if t in want]
    if "계정과목" not in want:
        bs.update({"accounts_screen": "", "accounts_alt": [], "accounts_code": ""})
    return cfg


def _wehago_names(ctx, name: str) -> tuple[list[str], list[str]]:
    """그 수임처를 위하고에서 알아볼 이름들 — (그대로 맞출 이름, 앞 코드 표시를 떼고 맞춰도 되는 이름).
    그대로: kafa 이름 · 위하고 목록 이름(수임처관리 가져오기 때 남김 — 합친 수임처는 kafa 이름과 다르다).
    뗀 이름('[(109)] 갈비왕' → '갈비왕')은 kafa 에 같은 뗀 이름의 다른 수임처가 없고, kafa 이름 자체가 앞 표시를 달고 있지 않을 때만
    (위하고엔 앞 번호만 다른 서로 다른 사업자가 있을 수 있다 — 그래서 kafa 가 앞 번호를 남긴 이름이면 그대로만. 반박 검토 2026-12-20)."""
    from kafa.clients import strip_code_prefix
    from kafa.screen.wehago_clients import load_links
    w = str((load_links().get(name) or {}).get("name") or "").strip()
    exact = list(dict.fromkeys(x for x in (name, w) if x))
    key = lambda t: re.sub(r"\s+", "", strip_code_prefix(t))            # noqa: E731
    mine = key(w or name)
    others = {key(c["name"]) for c in clients_overview(ctx) if c["name"] != name}
    safe = name == strip_code_prefix(name) and mine and mine not in others
    loose = list(dict.fromkeys(x for x in (strip_code_prefix(w), strip_code_prefix(name)) if x)) if safe else []
    return exact, loose


def _same_company(a: str, b: str) -> bool:
    import re
    norm = lambda t: re.sub(r"\(주\)|㈜|주식회사|\(유\)|유한회사|\s+", "", str(t or ""))    # noqa: E731
    x, y = norm(a), norm(b)
    if not x or not y or x not in y:
        return False
    return not re.search(r"[가-힣A-Za-z]", y.replace(x, "", 1))          # 앞뒤에 숫자 · 괄호만 더 있는 것은 같다('고객A' ≠ '고객A지점')


_BASICS_LOCK = threading.Lock()          # 도우미가 표마다 따로 넘긴다 — 같은 기초정보 파일을 동시에 읽고 쓰지 않게 한 번에 하나씩(반박 검토 2026-12-20)
ACCOUNTS_SHRINK = 0.5                    # 지금 계정표의 이 비율보다 적게 읽히면 바꾸지 않는다(덜 읽힌 표로 덮지 않게 — 2026-12-20 '10개만')
ACCOUNTS_SHRINK_MIN = 30                 # 지금 계정표가 이만큼은 있을 때만 그 검사를 한다


def basics_push(ctx, client: str, sheets: list, company: dict | None = None) -> dict:
    with _BASICS_LOCK:
        return _basics_push(ctx, client, sheets, company)


def _basics_push(ctx, client: str, sheets: list, company: dict | None = None) -> dict:
    """도우미가 위하고 기초정보 화면에서 읽은 표들 → 6_기초정보/<수임처>/ 엑셀로 남기고 그 수임처에 등록(가져오기와 같은 길).
    화면의 회사가 그 수임처인지 먼저 맞춰 본다 — 등록번호가 둘 다 있으면 같아야, 없으면 이름이 정확히 같아야. 확인 못 하면 넣지 않는다."""
    import re

    import openpyxl
    rows = {c["name"]: c for c in clients_overview(ctx)}
    name = str(client or "").strip()
    if name not in rows:
        raise ActionError("수임처를 골라 주세요.")
    company = company or {}
    mine = re.sub(r"\D", "", str(rows[name].get("bizno") or ""))
    seen_no = re.sub(r"\D", "", str(company.get("bizno") or ""))
    names = [str(company.get(k) or "") for k in ("name", "title", "seen") if company.get(k)]
    if mine and len(seen_no) == 10:
        if mine != seen_no:
            from kafa.assistant import _josa
            raise ActionError(f"위하고 화면의 회사 등록번호가 {name}{_josa(name, '와')} 달라 넣지 않았습니다 — 위하고에서 {name}{_josa(name, '을')} 연 상태였는지 보세요.")
    elif not any(_same_company(k, n) for k in sum(_wehago_names(ctx, name), []) for n in names):
        raise ActionError(f"위하고 화면의 회사가 {name}인지 확인하지 못해 넣지 않았습니다"
                          + (f"(화면: {names[0][:30]})" if names else "(화면에서 회사 이름 · 등록번호를 못 읽음)") + ".")
    folder = _paths(ctx).base / BASICS_FOLDER / _client_dir_name(name)
    folder.mkdir(parents=True, exist_ok=True)
    files = []
    grid_rows = None
    shrunk = None
    empty: list[dict] = []
    for sh in sheets or []:
        kind = str((sh or {}).get("name") or "").strip()
        heads = [str(x) for x in ((sh or {}).get("heads") or [])]
        body = [[str(x) for x in r] for r in ((sh or {}).get("rows") or []) if isinstance(r, list)]
        if not kind or not heads:
            continue
        if kind in ("일반", "금융", "카드") and not any(any(str(x).strip() for x in r) for r in body):
            # 도우미가 기다리고 다시 읽어도 빈 표 — 그 수임처에 그 등록이 없는 것(2026-12-20 실화면: 통장 없는 개인 등). 오류가 아니라 0, 있던 것은 그대로
            empty.append({"file": "", "sheet": kind, "kind": kind, "read": 0, "added": [] if kind == "카드" else 0, "updated": 0,
                          "missing": 0, "empty": True})
            continue
        if kind == "계정과목":                      # 위하고 계정 코드는 5자리(×100) — 콘솔 계정과목 읽기와 같이 3자리로(2026-12-19 실화면)
            grid_rows = len(body)                   # 위하고 표에서 읽은 줄(코드 없는 줄을 빼기 전) — 계정 수와 견주어 보이려고(2026-12-20 '10개만')
            heads = ["코드"] + heads[1:]
            body = [[r[0].strip()] + r[1:] for r in body if r and r[0].strip()]           # 코드 없는 줄은 뺀다
            body = [[r[0][:3] if re.fullmatch(r"\d{3}00", r[0]) else r[0]] + r[1:] for r in body]
            from kafa import client_accounts
            have = len(((client_accounts.load(name) or {}).get("accounts")) or {})
            got = len({r[0] for r in body})
            if have >= ACCOUNTS_SHRINK_MIN and got < have * ACCOUNTS_SHRINK:
                shrunk = {"file": "", "sheet": "", "kind": "계정과목", "grid_rows": grid_rows,
                          "error": f"지금 계정표({have}개)보다 훨씬 적게 읽혀({got}개) 바꾸지 않았습니다 — 위하고 계정 목록이 다 보이는지 보고 다시 읽거나, "
                                   "수임처 상세 › 계정과목 '표 점검 글 복사'로 점검해 주세요"}
                continue
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = re.sub(r"[\\/*?:\[\]]", "_", kind)[:31]
        ws.append(heads)
        for r in body:
            ws.append(r)
        dest = folder / (f"{_client_dir_name(name)}_계정과목및적요등록.xlsx" if kind == "계정과목" else f"{_client_dir_name(name)}_거래처등록_{ws.title}.xlsx")
        tmp = dest.with_suffix(".tmp.xlsx")
        wb.save(tmp)
        os.replace(tmp, dest)
        files.append(dest)
    if not files:
        if shrunk:
            raise ActionError("계정과목: " + shrunk["error"])
        if empty:
            return {"ok": True, "client": name, "files": [], "report": empty, "note": ""}
        raise ActionError("읽은 표가 없습니다.")
    from kafa import client_basics
    from kafa.lookup.cards import CardError
    try:
        reg = _register_basics(ctx, name, files)
    except (client_basics.BasicsError, CardError) as e:
        raise ActionError(str(e)) from e
    if shrunk or empty:
        reg["report"] = list(reg.get("report") or []) + ([shrunk] if shrunk else []) + empty
    for line in reg.get("report") or []:
        if line.get("kind") == "계정과목" and grid_rows is not None and not line.get("error"):
            line["grid_rows"] = grid_rows
    return {"ok": True, "client": name, "files": [f.name for f in files], **reg}


def grid_intent(ctx, client: str, period: str = "", purpose: str = "compare") -> dict:
    """kafa 화면에서 '위하고 표 읽기'를 눌렀다 — 즐겨찾기 단추로 읽은 파일(어디에 넣을지 모름)을 이 요청대로 넣는다(같은 수임처 · 몇 시간 안)."""
    folder = _client_dir_name(client) if client else ""
    period = str(period or "").strip()
    if period and not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", period):
        raise ActionError("달은 2026-11 처럼 골라 주세요.")
    purpose = purpose if purpose in ("compare", "intake", "pg") else "intake"
    seq = max((int(it.get("seq") or 0) for it in ctx.grid_intent.values()), default=0) + 1   # 남긴 차례(Windows 시계는 거칠어 같은 시각이 찍힌다)
    ctx.grid_intent[folder] = {"purpose": purpose, "period": period, "at": time.time(), "seq": seq}   # 수임처 없이(자료 넣기) 누르면 모든 수임처 몫('')
    return {"ok": True, "client": folder, "purpose": purpose, "period": period}


def grid_intent_for(ctx, folder: str) -> dict | None:
    """그 수임처에 맞는 가장 최근 요청 — 그 수임처 것과 수임처 없이 누른 것('') 중 나중 것(대조표 다음에 자료 넣기에서 누르면 자료 넣기)."""
    now = time.time()
    its = [it for it in ((ctx.grid_intent or {}).get(folder), (ctx.grid_intent or {}).get("")) if it and now - float(it.get("at") or 0) <= INTENT_TTL]
    return max(its, key=lambda it: int(it.get("seq") or 0)) if its else None


INTENT_GUESS = 30 * 60                   # 회사 번호를 못 읽은 단추 파일 — 이만큼 안에 kafa 에서 '위하고 표 읽기'를 누른 수임처로


def recent_intent_client(ctx, read_at: str = "") -> str:
    """가장 최근에(30분 안) 수임처를 골라 누른 '위하고 표 읽기'의 수임처 — 수임처 없이(자료 넣기) 누른 것이 더 최근이면 ''(모름).
    read_at(파일을 읽은 때, UTC ISO)이 누른 때보다 앞이면 ''(누르기 전에 읽은 표 — 다른 회사 것일 수 있다)."""
    now = time.time()
    its = [(k, v) for k, v in (ctx.grid_intent or {}).items() if now - float(v.get("at") or 0) <= INTENT_GUESS]
    if not its:
        return ""
    k, v = max(its, key=lambda kv: int(kv[1].get("seq") or 0))
    if not k:
        return ""
    try:
        read = datetime.fromisoformat(str(read_at).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return ""
    at = float(v.get("at") or 0)
    return k if at - 5 <= read <= at + INTENT_GUESS else ""                  # 시계 차이 몇 초는 봐준다


def helper_info(ctx) -> dict:
    """kafa 도우미(Edge 확장) — 이 PC 의 폴더(압축을 푼 항목 로드)와 판."""
    import json
    folder = Path(__file__).resolve().parents[1] / "extension"
    try:
        ver = json.loads((folder / "manifest.json").read_text(encoding="utf-8")).get("version", "")
    except (OSError, ValueError):
        ver = ""
    return {"folder": str(folder), "version": ver, "exists": folder.is_dir()}


def open_extensions_page(ctx) -> dict:
    from kafa.winapp import open_in_edge
    if ctx.opener:
        ctx.opener("edge://extensions")
    elif not open_in_edge("edge://extensions"):
        raise ActionError("Edge 를 찾지 못했습니다 — Edge 주소창에 edge://extensions 를 쳐서 여세요.")
    return {"ok": True}


_CORP = ("주식회사", "(주)", "（주）", "㈜")
_LTD = ("유한회사", "(유)", "（유）")
_OTHER = ("(합)", "(사)", "(재)")


def _name_key(name) -> str:
    """수임처 이름 맞추기 — 법인 표시((주) · 주식회사 · ㈜ · (유) · 유한회사 …) · 띄어쓰기 · 문장부호를 뺀 것."""
    t = str(name or "")
    for w in _CORP + _LTD + _OTHER:
        t = t.replace(w, "")
    return re.sub(r"[\s\W_]+", "", t).lower()


def _legal_form(name) -> str:
    t = str(name or "")
    return "corp" if any(w in t for w in _CORP) else "ltd" if any(w in t for w in _LTD) else ""


def grid_owners(ctx, d: dict, rows: list | None = None) -> tuple[list, str]:
    """표 읽기 파일이 말하는 회사 → (그 회사로 보이는 등록 수임처들, 무엇으로 — 'bizno' · 'name' · '').
    화면 사업자번호가 맞으면 그것, 없으면 탭 제목의 회사 이름(2026-12-19 실화면: 화면에 번호는 안 보이고 제목에 이름).
    이름은 법인 표시까지 같은 것이 먼저, 없으면 한쪽에만 법인 표시가 있는 것((주)A 와 A) — 법인 표시가 서로 다르면((주)A 와 (유)A) 다른 회사.
    등록 사업자번호가 화면 번호와 다른 수임처는 이름이 같아도 빼고(검토), 화면 번호가 없거나 아무 수임처와도 안 맞을 때만 이름을 본다."""
    rows = rows if rows is not None else clients_overview(ctx)
    theirs = re.sub(r"\D", "", str(d.get("company_bizno") or ""))
    if theirs:
        hits = [_client_dir_name(c["name"]) for c in rows if re.sub(r"\D", "", str(c.get("bizno") or "")) == theirs]
        if hits:
            return hits, "bizno"
    title = str(d.get("company_name") or "")
    key, form = _name_key(title), _legal_form(title)
    if len(key) < 2:
        return [], ""
    same = [c for c in rows if _name_key(c["name"]) == key
            and not (theirs and re.sub(r"\D", "", str(c.get("bizno") or "")) not in ("", theirs))]
    exact = [c for c in same if _legal_form(c["name"]) == form]
    loose = [c for c in same if not form or not _legal_form(c["name"])]
    pick = exact or loose
    return ([_client_dir_name(c["name"]) for c in pick], "name") if pick else ([], "")


def _read_grid_json(raw: bytes) -> dict:
    """위하고 표 읽기 파일(kafa_위하고표_….json) — 모양만 확인."""
    import json
    try:
        d = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as e:
        raise ActionError("위하고 표 읽기 파일을 읽지 못했습니다 — 콘솔 스크립트가 받은 kafa_위하고표_….json 을 넣어 주세요.") from e
    if not isinstance(d, dict) or d.get("kind") != "kafa-wehago-grid" or not isinstance(d.get("rows"), list):
        raise ActionError("위하고 표 읽기 파일이 아닙니다 — 콘솔 스크립트가 받은 kafa_위하고표_….json 을 넣어 주세요.")
    if len(d["rows"]) > 50000 or not all(isinstance(r, dict) for r in d["rows"]):
        raise ActionError("위하고 표 읽기 파일 모양이 이상합니다.")
    # 화면에서 읽은 '열린 회사' 번호가 그 표의 거래처 번호면 회사 번호가 아니다 — 줄을 누르면 그 거래처 번호가 화면에 보인다
    # (2026-12-19 실화면: 맞는 수임처인데 '다른 회사'). 엔진도 거래처 번호를 빼고 고르지만, 그 전에 받은 파일도 여기서 거른다
    theirs = re.sub(r"\D", "", str(d.get("company_bizno") or ""))
    if theirs and any(re.sub(r"\D", "", str(r.get("bizno") or "")) == theirs for r in d["rows"]):
        d["company_bizno"] = ""
        d["company_was_vendor"] = True
    return d


def _grid_date(v) -> str:
    from kafa.wehago_compare import norm_date
    s = re.sub(r"\D", "", str(v or ""))
    return f"{s[:4]}-{s[4:6]}-{s[6:8]}" if len(s) == 8 else norm_date(v)


def _num(v) -> int:
    try:
        return int(round(float(str(v).replace(",", ""))))
    except (TypeError, ValueError):
        return 0


def _grid_lines(rows: list, period: str, types: dict, status_labels: dict | None = None,
                names: dict | None = None, code_scale: int = 0, resolve=None) -> list:
    """위하고 표 읽기 줄 → 대조표 줄(고친 뒤). 유형은 코드(57 …)를 이름(카과 …)으로, 차변계정은 이름 그대로(대조는 코드로 맞춰 본다) —
    '미추천'이거나 숨은 코드(debit_code)가 비면 빈칸. 전표상태는 번호라 config grid.status_labels(실화면으로 확인한 것)로 이름, 모르면 '#번호'."""
    from kafa.io_wehago.schema import PENDING_ACCOUNT_TOKENS
    from kafa.wehago_compare import Line
    labels = {str(k): str(v) for k, v in (status_labels or {}).items()}
    names = names or {}
    out = []
    m = 0
    for n, r in enumerate(rows, 1):
        d = _grid_date(r.get("date"))
        if d[:7] != period:
            continue
        m += 1
        t = str(r.get("type") if r.get("type") is not None else "").strip()
        vt = types.get(int(t), t) if t.isdigit() else t
        acct = str(r.get("debit_name") or "").strip()
        if acct in PENDING_ACCOUNT_TOKENS or ("debit_code" in r and not str(r.get("debit_code") or "").strip()):
            acct = ""                                      # 미추천(위하고가 아직 계정을 정하지 않음) — 엑셀 읽기와 같게
        else:
            # 위하고 숨은 코드 ÷ code_scale = kafa 계정 코드(2026-12-19 실화면 — 12가지 모두 ×100) → 그 수임처 계정표의 이름으로(대조는 코드로)
            # 위하고 이름이 같은 코드로 풀릴 때만(띄어쓰기 · 표기 차이) — 수임처 전용 계정(촬영비 528)이 기본표의 다른 계정(포장비 528)으로 바뀌지 않게
            cd = re.sub(r"\D", "", str(r.get("debit_code") or ""))
            code = int(cd) // code_scale if code_scale and cd and int(cd) % code_scale == 0 else None
            if code is not None and names.get(code) and resolve is not None and resolve(acct) == code:
                acct = names[code]
        st = str(r.get("status") if r.get("status") is not None else "").strip()
        st = labels.get(st, ("#" + st) if st.isdigit() else st)
        out.append(Line(idx=len(out), date=d, vendor=str(r.get("vendor") or ""), total=_num(r.get("total")),
                        acct=acct, vtype=vt, bizno=re.sub(r"\D", "", str(r.get("bizno") or "")),
                        item=str(r.get("item") or ""), supply=str(_num(r.get("supply"))) if r.get("supply") is not None else "",
                        tax=str(_num(r.get("vat"))) if r.get("vat") is not None else "", status=st, pos=n, mpos=m,
                        seq=str(r.get("seq") or "")))
    return out


def compare_state(ctx, client: str, period: str, grid_rows: list | None = None, self_compare: bool = False,
                  ignore: set | None = None) -> dict:
    """대조표 — 고치기 전(처음 수집한 위하고 줄 + 그 줄의 kafa 값)과 고친 뒤(다시 받은 위하고 파일)를 잇고 비교한다.
    kafa 값은 처리하기 · 업로드본 만들기 때 남긴 줄 기록에, 아직 업로드본을 만들지 않았으면 지금 전표 검토의 확정 계정 · 유형 · 올리지 않음을 얹는다."""
    from kafa.config_loader import using_client
    from kafa.desk import _names, _type_labels, find_sheet, read_sheet
    from kafa.io_wehago.month_split import month_of
    from kafa.io_wehago.reader import read_download_xlsx
    from kafa.rules.accounts import map_account_name_to_code
    from kafa.rules.vat_type import label_to_code
    from kafa.wehago_compare import Line, compare, events, load_snapshot, norm_date
    client, period = str(client or "").strip(), str(period or "").strip()
    if not client or len(period) != 7:
        raise ActionError("수임처와 달을 골라 주세요.")
    paths = _paths(ctx)
    folder = _client_dir_name(client)
    snap = {k: v for k, v in load_snapshot(paths.internal, folder).items() if k not in (ignore or ())}   # ignore: 지운 파일의 남은 기록(위하고 화면 안내)
    sheet_rows = {}
    if any(v.get("stage") == "prepare" for v in snap.values()):
        sh = find_sheet(paths)
        if sh is not None:
            try:
                for r in read_sheet(sh):
                    if str(r.get("file") or "").split("/")[0] == folder:
                        sheet_rows[(Path(str(r["file"])).name, str(r["row"]))] = r
            except Exception:  # noqa: BLE001 — 전표 검토가 열려 있거나 깨졌으면 줄 기록의 값으로
                pass
    with using_client(folder):
        names = _names(ctx.config_dir)
        types = _type_labels(ctx.config_dir)

        from kafa.wehago_compare import AcctKey

        def code_of(v):
            if v in (None, ""):
                return AcctKey(None, "")
            c = getattr(map_account_name_to_code(str(v), config_dir=ctx.config_dir), "value", None)   # RuleResult — 코드만
            return AcctKey(c, names.get(c, str(v)) if c is not None else str(v))

        def type_of(v):
            if v in (None, ""):
                return ""
            c = label_to_code(str(v), config_dir=ctx.config_dir)
            return str(c) if c is not None else str(v).strip()

        from kafa.desk import _EXCLUDE_WORDS
        from kafa.dup_guard import SKIP_REASON
        before: list[Line] = []
        personal: set[int] = set()                          # 대표자 개인카드 줄 — 위하고 원본에 없다(네 번째 써 보기 낮음: '미추천'으로 섞였다)
        files: set[str] = set()                             # 그 달 줄이 든 받은 파일 — 대조표 머리 '받은 파일 N개'(수집 기록 수가 아니라 — 검토 후속)
        from kafa.wehago_compare import base_name, snapshot_lines
        # 그 달 줄만 — 다른 파일에 이미 있는 거래 · 위하고 중복전표는 고치기 전에 두 번 넣지 않는다
        def mine(x) -> bool:
            return (norm_date(x.get("date"))[:7] == period and x.get("skip_reason") != SKIP_REASON
                    and not str(x.get("w_status") or "").startswith("중복"))
        for fname, rec, ri, x in snapshot_lines(snap, mine):   # 같은 원본의 앞 기록(되돌리기 · 다시 처리)은 한 번만(여덟 번째 써 보기 중간)
            k_acct = names.get(x.get("k_acct")) or (str(x.get("k_acct")) if x.get("k_acct") is not None else None)
            k_type = types.get(x.get("k_type")) if x.get("k_type") is not None else None
            skip = bool(x.get("skip"))
            sr = sheet_rows.get((fname, str(ri))) if rec.get("stage") == "prepare" else None
            if sr is not None:                          # 아직 업로드본 전 — 전표 검토에서 정한 값
                k_acct = str(sr.get("chosen") or "").strip() or None
                k_type = str(sr.get("type_chosen") or "").strip() or k_type
                skip = skip or str(sr.get("exclude") or "").strip().lower() in _EXCLUDE_WORDS   # 업로드본 만들기와 같은 뜻만
            before.append(Line(idx=len(before), date=norm_date(x.get("date")), vendor=x.get("vendor") or "", total=int(x.get("total") or 0),
                               acct=x.get("w_acct") or "", vtype=x.get("w_type") or "", bizno=x.get("bizno") or "", item=x.get("item") or "",
                               supply=x.get("supply") or "", tax=x.get("tax") or "", status=x.get("w_status") or "", kept=bool(x.get("kept")),
                               kafa_acct=k_acct, kafa_type=k_type, skip=skip))
            files.add(base_name(fname))
            if str(fname).startswith("개인카드_"):
                personal.add(id(before[-1]))
        before.sort(key=lambda b: (b.date, b.idx))
        for i, b in enumerate(before):
            b.idx = i
        after: list[Line] | None = None
        ap = _after_path(ctx, folder, period)
        aj = _after_path(ctx, folder, period, "json")
        gcfg = _wehago_fix_cfg(ctx).get("grid") or {}
        if grid_rows is not None:                          # 고칠 목록 — 가장 최근 위하고 표 읽기를 '지금 위하고'로
            after = _grid_lines(grid_rows, period, types, gcfg.get("status_labels"), names,
                                int((gcfg.get("list") or {}).get("account_code_scale") or 0),
                                lambda n: getattr(map_account_name_to_code(str(n), config_dir=ctx.config_dir), "value", None))
        elif self_compare:                                 # 고칠 목록 — 읽은 표가 없으면 처음 받은 값이 '지금 위하고'
            after = [Line(idx=b.idx, date=b.date, vendor=b.vendor, total=b.total, acct=b.acct, vtype=b.vtype, bizno=b.bizno,
                          item=b.item, supply=b.supply, tax=b.tax, status=b.status) for b in before]
        elif aj.exists():                                  # 위하고 표 읽기(S1)
            try:
                after = _grid_lines(_read_grid_json(aj.read_bytes())["rows"], period, types, gcfg.get("status_labels"),
                                    names, int((gcfg.get("list") or {}).get("account_code_scale") or 0),
                                    lambda n: getattr(map_account_name_to_code(str(n), config_dir=ctx.config_dir), "value", None))
            except ActionError:
                after = None
        elif ap.exists():
            after = []
            for r in read_download_xlsx(ap):
                if month_of(r) != period:
                    continue
                after.append(Line(idx=len(after), date=norm_date(f"{r.연도}-{r.일자}"), vendor=r.거래처, total=int(r.합계),
                                  acct=r.차변계정 or "", vtype=r.유형 or "", bizno=r.사업자등록번호, item=r.품명,
                                  supply=str(r.공급가액), tax=str(r.세액), status=r.전표상태 or ""))
        if after is not None:
            after.sort(key=lambda a: (a.date, a.idx))
            for i, a in enumerate(after):
                a.idx = i
        res = compare(before, after or [], norm_acct=code_of, norm_type=type_of) if after is not None else None
    row = lambda x: {"date": x.date, "vendor": x.vendor, "item": x.item, "total": x.total, "acct": x.acct, "type": x.vtype,   # noqa: E731
                     "pos": x.pos, "mpos": x.mpos, "seq": x.seq}
    out_before = [{**row(b), "kafa": None if b.kafa_acct is None else [b.kafa_acct, b.kafa_type or ""], "skip": b.skip,
                   "personal": id(b) in personal, "kept": b.kept} for b in before]
    out_after = None
    if res is not None:
        for b, info in zip(out_before, res.before):
            b.update({"fixed": info["fixed"], "state": info["state"]})
        out_after = [{**row(a), **info} for a, info in zip(after, res.after)]
    from kafa.progress import load_marks
    # 위하고 올림 표시(전송했어요) — 대조표가 '전송함 · 12월 26일 [풀기]'로 보이게(여섯 번째 써 보기 낮음)
    month_marks = load_marks(paths.internal).get(str(period)) or {}
    marked = str(month_marks.get(client) or month_marks.get(folder) or "")
    return {"client": folder, "period": period, "events": events(paths.internal, folder, period), "marked": marked,
            "has_snapshot": bool(before), "before": out_before, "after": out_after, "files": len(files),
            "summary": res.summary if res is not None else None}


def _local_when(text: str, mtime: float | None = None) -> datetime:
    """읽은 때(스크립트의 toISOString — UTC 'Z') → 이 PC 시각. 못 읽으면 파일 시각."""
    from datetime import timezone
    try:
        dt = datetime.fromisoformat(str(text or "").replace("Z", "+00:00"))
        return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).astimezone()
    except ValueError:
        return datetime.fromtimestamp(mtime or 0).astimezone()


def _fix_source(ctx, folder: str, period: str, need: int) -> dict | None:
    """고칠 목록의 '지금 위하고' — 그 달을 다 담은(그 달 줄 수 ≥ kafa 줄 수) 것 중 가장 최근: 위하고 표 읽기(대조표 고친 뒤 · 자료 넣기 · 대행사 조회 —
    어느 달 것이든 그 달 줄이 있으면) · 다시 받은 엑셀(고친 뒤). 다 담은 것이 없으면 가장 최근 것에 partial 표시. 없으면 None."""
    from kafa.io_wehago.month_split import month_of
    from kafa.io_wehago.reader import read_download_xlsx
    from kafa.wehago_compare import SNAP_DIR
    d = _paths(ctx).internal / SNAP_DIR / folder
    if not d.is_dir():
        return None
    cands = []
    for f in sorted(set(d.glob("*_고친뒤.json")) | set(d.glob(GRID_READS))):
        try:
            g = _read_grid_json(f.read_bytes())
        except (OSError, ActionError):
            continue
        n = sum(1 for r in g["rows"] if _grid_date(r.get("date"))[:7] == period)
        if n:
            dates = sorted(_grid_date(r.get("date")) for r in g["rows"] if r.get("date"))
            cands.append({"kind": "grid", "rows": g["rows"], "n": n, "when": _local_when(g.get("read_at"), f.stat().st_mtime),
                          "range": [dates[0], dates[-1]] if dates else ["", ""], "total": len(g["rows"])})
    xp = _after_path(ctx, folder, period)
    if xp.exists():
        try:
            n = sum(1 for r in read_download_xlsx(xp) if month_of(r) == period)
        except Exception:  # noqa: BLE001 — 깨진 파일은 고르지 않는다
            n = 0
        if n:
            cands.append({"kind": "xlsx", "rows": None, "n": n, "when": datetime.fromtimestamp(xp.stat().st_mtime).astimezone(),
                          "range": ["", ""], "total": n})
    if not cands:
        return None
    full = [c for c in cands if c["n"] >= need]
    best = max(full or cands, key=lambda c: c["when"])
    best["partial"] = not full
    return best


def fix_list(ctx, client: str, period: str) -> dict:
    """고칠 목록(위하고 반영 S2) — kafa 값과 다른 위하고 줄만, 위하고 화면 줄 차례대로. 사람이 위하고에서 손으로 고칠 때 본다(인쇄).
    '지금 위하고'는 그 달을 다 담은 가장 최근 위하고 표 읽기 · 다시 받은 엑셀, 없으면 처음 받은 값. 표에 없는 kafa 줄은 '못 찾음'으로 따로,
    kafa 가 모르는 위하고 줄 · kafa 계정 없는 줄은 수로 알린다(그때는 '모두 같음'이라 하지 않는다)."""
    folder = _client_dir_name(client)
    period = str(period or "").strip()
    first = compare_state(ctx, folder, period, self_compare=True)
    need = len(first.get("before") or [])
    src = _fix_source(ctx, folder, period, need) if need else None
    if src is None:
        st = first
    elif src["kind"] == "grid":
        st = compare_state(ctx, folder, period, grid_rows=src["rows"])
    else:
        st = compare_state(ctx, folder, period)           # 다시 받은 엑셀 — 대조표와 같은 '고친 뒤'
    after = st.get("after") or []
    items = []
    for a in after:
        if a.get("state") != "diff":
            continue
        items.append({"pos": a.get("pos") or 0, "mpos": a.get("mpos") or 0, "seq": a.get("seq") or "", "date": a["date"], "vendor": a["vendor"],
                      "item": a.get("item", ""), "total": a["total"], "now": [a.get("acct") or "", a.get("type") or ""],
                      "kafa": a.get("kafa") or ["", ""], "what": a.get("diff") or [], "same": a.get("same", "")})
    # kafa 계정에 코드를 붙인다 — '계정 (판)복리후생비'만 나오고 811이 없었다(네 번째 써 보기 낮음)
    from kafa.config_loader import using_client
    from kafa.rules.accounts import map_account_name_to_code
    with using_client(folder):
        for x in items:
            nm = str((x["kafa"] or ["", ""])[0] or "")
            c = getattr(map_account_name_to_code(nm, config_dir=ctx.config_dir), "value", None) if nm else None
            x["kafa_code"] = str(c) if c is not None else ""
    from kafa.wehago_compare import load_snapshot, norm_date
    # 그 달 줄이 든 파일만 — 다른 달 파일의 업로드본으로 이 달 안내를 바꾸지 않는다(검토 후속: 10월을 올리자 11월도 '위하고에서 직접'이라 했다)
    uploaded = any(rec.get("stage") == "finish" and any(norm_date(x.get("date"))[:7] == period for x in (rec.get("rows") or {}).values())
                   for rec in load_snapshot(_paths(ctx).internal, folder).values())
    missing = []
    if src is not None:
        for b in st.get("before") or []:
            if b.get("state") == "only_before" and b.get("kafa") and not b.get("skip"):
                missing.append({"date": b["date"], "vendor": b["vendor"], "item": b.get("item", ""), "total": b["total"], "kafa": b["kafa"]})
    items.sort(key=lambda x: (x["pos"] or 10 ** 9, x["date"]))
    count = lambda k: sum(1 for a in after if a.get("state") == k)   # noqa: E731
    return {"client": folder, "period": period, "source": "collected" if src is None else src["kind"],
            "read_at": src["when"].strftime("%Y-%m-%d %H:%M") if src else "", "partial": bool(src and src["partial"]),
            "range": src["range"] if src else ["", ""], "read_rows": src["total"] if src else 0,
            "items": items, "missing": missing, "need": need,
            "counts": {"fix": len(items), "acct": sum("acct" in x["what"] for x in items), "type": sum("type" in x["what"] for x in items),
                       "same": count("same"), "skip": count("skip"), "no_kafa": count("no_kafa"), "wehago_filled": count("wehago_filled"),
                       "only_after": count("only_after"),
                       "missing": len(missing)},
            "has_snapshot": first.get("has_snapshot", False), "uploaded": uploaded}


def wehago_guide_cfg(ctx) -> dict:
    """위하고 화면 안내 · 손 편집 기록(도우미 wehago_guide.js)에 넘길 설정 — 칸 이름 · 회사 알아보기 · 요청 경로. 거래 · 수임처는 넣지 않는다."""
    from kafa.desk import _type_labels
    cfg = _wehago_fix_cfg(ctx)
    grid, bridge, g = cfg.get("grid") or {}, cfg.get("bridge") or {}, cfg.get("guide") or {}
    lst = grid.get("list") or {}
    fields = {k: str(lst[k]) for k in ("seq", "date", "vendor", "supply", "vat", "service", "total", "type", "debit_name", "debit_code", "status")
              if isinstance(lst.get(k), str)}
    if not {"seq", "type", "total", "debit_code"} <= set(fields) or not bridge.get("title_company"):
        raise ActionError("위하고 표 칸 설정(config/fetch/wehago_fix.yaml)이 비어 있습니다 — 아드님께 알려 주세요.")
    return {"version": helper_info(ctx)["version"], "list": fields, "journal": {k: str(v) for k, v in (grid.get("journal") or {}).items()},
            "origins": [str(o) for o in bridge.get("origins") or []], "title_company": str(bridge["title_company"]),
            "header": bridge.get("header_company") or {}, "scale": int(lst.get("account_code_scale") or 100),
            "types": {str(k): str(v) for k, v in _type_labels(ctx.config_dir).items()},
            "save_path": str(g.get("save_path") or ""), "quiet_paths": [str(x) for x in g.get("quiet_paths") or []]}


def wehago_guide(ctx, client: str, period: str, text: str) -> dict:
    """위하고 화면 안내 — 방금 읽은 위하고 표에서 kafa 값과 다른 줄을 골라 도우미에 넘길 것(위하고 번호 · 넣을 유형/계정 코드)만 만든다.
    위하고 자료는 바꾸지 않는다. 거래처 · 금액은 넘기지 않는다(도우미가 화면의 것을 보인다). 안내하지 않는 줄은 까닭마다 수로."""
    from collections import Counter

    from kafa.config_loader import using_client
    from kafa.rules.accounts import map_account_name_to_code
    from kafa.rules.vat_type import label_to_code
    from kafa.wehago_compare import base_name, load_snapshot, norm_date, vendor_core
    folder, period = _client_dir_name(client), str(period or "").strip()
    cfg = wehago_guide_cfg(ctx)
    d = _read_grid_json(str(text or "").encode("utf-8"))
    owners, _ = grid_owners(ctx, d)
    if folder not in owners:
        raise ActionError(f"위하고에 열린 회사가 {folder}인지 확인하지 못했습니다 — 위하고에서 {folder}의 신용카드 화면을 열고 다시 눌러 주세요(다른 수임처의 위하고 탭이 함께 열려 있으면 닫으세요).")
    # 업로드본을 만든 달만 — 그 전에는 담당자가 보지 않은 추천이 섞여 있다(계획 4절)
    snap = {k: rec for k, rec in load_snapshot(_paths(ctx).internal, folder).items()
            if any(norm_date(x.get("date"))[:7] == period for x in (rec.get("rows") or {}).values())}
    # 업로드본 전에 지운 파일의 남은 기록은 세지 않는다(다른 이름으로 다시 넣으면 끝내 막혔다 — 반박 검토)
    from kafa.pipeline.runner import list_inbox
    here = {f.name for f in list_inbox(_paths(ctx).inbox, _paths(ctx).internal, {folder})}   # 처리하기가 보는 파일과 같게(하위 폴더도)
    gone = {k for k, rec in snap.items() if rec.get("stage") != "finish" and base_name(k) not in here}
    stages = [rec.get("stage") for k, rec in snap.items() if k not in gone]
    if not stages:
        raise ActionError("이 달 처리 기록이 없습니다 — kafa에서 이 달 자료를 처리하기부터 하세요.")
    if any(s != "finish" for s in stages):
        raise ActionError("이 달은 아직 업로드본을 만들지 않은 자료가 있습니다 — 전표 검토를 끝내고 업로드본 만들기를 한 뒤 눌러 주세요(확인하지 않은 추천을 안내하지 않으려는 것입니다).")
    st = compare_state(ctx, folder, period, grid_rows=d["rows"], ignore=gone)
    after, before = st.get("after") or [], st.get("before") or []
    if not after:
        raise ActionError(f"위하고 표에 {period} 거래가 없습니다 — 위하고에서 그 달이 든 기간으로 조회한 뒤 다시 눌러 주세요.")
    ok_status = {str(x) for x in (_wehago_fix_cfg(ctx).get("guide") or {}).get("statuses") or []}
    status = lambda r: str(r.get("status") if r.get("status") is not None else "").strip()   # noqa: E731
    items, left = [], Counter()
    # 같은 건이 kafa 보다 위하고에 많고 그중 확정가능 · 미추천이 아닌 줄(중복전표 등)이 있으면 그 줄을 먼저 떼고 잇는다
    gkey = lambda day, vendor, total: (day, vendor_core(vendor), int(total))   # noqa: E731
    mine = Counter(gkey(b["date"], b["vendor"], b["total"]) for b in before)
    group: dict = {}
    for i, r in enumerate(d["rows"]):
        group.setdefault(gkey(_grid_date(r.get("date")), r.get("vendor") or "", _num(r.get("total"))), []).append(i)
    drop = {i for k, ix in group.items() if mine[k] and len(ix) > mine[k]
            for i in [i for i in ix if ok_status and status(d["rows"][i]) not in ok_status][:len(ix) - mine[k]]}
    rows = [r for i, r in enumerate(d["rows"]) if i not in drop]
    if drop:
        left["전표상태가 확정가능 · 미추천이 아님"] += len(drop)
        st = compare_state(ctx, folder, period, grid_rows=rows, ignore=gone)
        after, before = st.get("after") or [], st.get("before") or []
    seqs = Counter(str(r.get("seq") or "").strip() for r in d["rows"])
    raw = {str(r.get("seq") or "").strip(): r for r in d["rows"]}
    others = {"only_after": "kafa가 모르는 위하고 줄", "no_kafa": "kafa 계정이 없는 줄", "wehago_filled": "위하고에서 채운 줄", "skip": "kafa에서 올리지 않기로 한 줄(전송하지 말 것)"}

    def code_differs(a) -> bool:                           # 이름은 같은데 위하고 숨은 코드가 다름((판)복리후생비 811 ↔ 복리후생비 51100) — 어느 쪽이 맞는지 모르니 수로만
        cd = re.sub(r"\D", "", str((raw.get(str(a.get("seq") or "").strip()) or {}).get("debit_code") or ""))
        k = getattr(map_account_name_to_code(str((a.get("kafa") or [""])[0]), config_dir=ctx.config_dir), "value", None) if a.get("kafa") else None
        return bool(cd and int(cd) and k is not None and int(cd) != int(k) * cfg["scale"])

    with using_client(folder):
        for a in after:
            if a.get("state") in ("same", "diff") and "acct" not in (a.get("diff") or []) and code_differs(a):
                left["계정 이름은 같고 코드가 다름(제조 · 판관)"] += 1
                if a["state"] == "same":
                    continue
            if a.get("state") != "diff":
                if a.get("state") in others:                # 고칠 값이 없어도 '모두 같다'고 하지 않게 센다
                    left[others[a["state"]]] += 1
                continue
            seq, what, (k_acct, k_type) = str(a.get("seq") or "").strip(), a.get("diff") or [], a["kafa"]
            if not seq or seqs[seq] != 1:
                left["위하고 번호로 줄을 가릴 수 없음"] += 1
                continue
            if ok_status and status(raw[seq]) not in ok_status:
                left["전표상태가 확정가능 · 미추천이 아님"] += 1
                continue
            if int(a["total"]) < 0:
                left["환불 · 취소"] += 1
                continue
            if before[a["before"]].get("kept"):
                left["확인하지 않은 추천"] += 1
                continue
            if a.get("unsure") or "값 개수로 비교" in (a.get("note") or ""):
                left["같은 건이 여럿이라 어느 줄인지 모름"] += 1
                continue
            t = label_to_code(str(k_type), config_dir=ctx.config_dir) if "type" in what else None
            c = getattr(map_account_name_to_code(str(k_acct), config_dir=ctx.config_dir), "value", None) if "acct" in what else None
            if ("type" in what and t is None) or ("acct" in what and c is None):
                left["kafa 계정 · 유형의 코드를 모름"] += 1
                continue
            no_acct = not str(k_acct or "").strip()
            if no_acct:
                left["kafa 계정이 없는 줄"] += 1             # 유형만 안내한다 — 계정은 담당자가 정한다
            items.append({"no_acct": no_acct, "seq": seq, "type": int(t) if t is not None else None, "acct": int(c) if c is not None else None,
                          "acct_name": str(k_acct) if c is not None else "", "same": a.get("same") or "", "pos": a.get("pos") or 0})
    items.sort(key=lambda x: x.pop("pos"))
    missing = sum(1 for b in before if b.get("state") == "only_before" and not b.get("skip") and not b.get("personal"))   # 개인카드는 위하고 표에 없는 것이 맞다
    return {"client": folder, "period": period, "count": len(items), "left": [{"why": k, "n": n} for k, n in left.items()], "missing": missing,
            "data": {"cfg": cfg, "period": period, "items": items,
                     "company": {"name": d.get("company_name") or "", "bizno": d.get("company_bizno") or "", "fiscal": d.get("fiscal") or ""}}}


def compare_after(ctx, client: str, period: str, filename: str, data_b64: str) -> dict:
    """고친 뒤 위하고 신용카드 파일(다시 받은 것)을 넣는다 — 위하고 자료인지 보고, 그 달 거래가 있으면 남기고 대조표를 다시."""
    from kafa.io_wehago.month_split import month_of
    from kafa.io_wehago.reader import read_download_xlsx
    from kafa.wehago_compare import log_event
    folder, period = _client_dir_name(client), str(period or "").strip()
    name = Path(str(filename or "").replace("\\", "/")).name
    suffix = Path(name).suffix.lower()
    if suffix not in (".xlsx", ".json"):
        raise ActionError("위하고 '신용카드' 화면에서 다시 받은 엑셀(.xlsx)이나 위하고 표 읽기 파일(kafa_위하고표_….json)을 넣어 주세요.")
    try:
        raw = base64.b64decode(data_b64 or "", validate=True)
    except (ValueError, TypeError) as e:
        raise ActionError("파일을 읽지 못했습니다. 다시 넣어 주세요.") from e
    if suffix == ".json":
        return _compare_after_grid(ctx, folder, period, name, raw)
    _inspect_upload(ctx, raw, ".xlsx")
    dest = _after_path(ctx, folder, period)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.stem + "_새.xlsx")
    tmp.write_bytes(raw)
    n = sum(1 for r in read_download_xlsx(tmp) if month_of(r) == period)
    if not n:
        tmp.unlink(missing_ok=True)
        raise ActionError(f"이 파일에는 {period[:4]}년 {int(period[5:])}월 거래가 없습니다 — 위하고 신용카드 화면에서 그 달이 든 자료를 받아 주세요.")
    tmp.replace(dest)
    _after_path(ctx, folder, period, "json").unlink(missing_ok=True)     # 한 달에 하나 — 나중에 넣은 것
    log_event(_paths(ctx).internal, folder, period, "다시 받음", how="고친 뒤 파일 넣기", rows=n, file=name)
    return compare_state(ctx, folder, period)


def _compare_after_grid(ctx, folder: str, period: str, name: str, raw: bytes) -> dict:
    """위하고 표 읽기 파일(S1)을 고친 뒤로 — 열린 회사 사업자번호가 이 수임처와 다르면 넣지 않는다(다른 회사 표를 읽었을 수 있다)."""
    from kafa.desk import _type_labels
    from kafa.wehago_compare import log_event
    d = _read_grid_json(raw)
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", period):
        raise ActionError("달을 골라 주세요.")
    mine = re.sub(r"\D", "", next((c.get("bizno", "") for c in clients_overview(ctx) if c["name"] == folder), "") or "")
    theirs = re.sub(r"\D", "", str(d.get("company_bizno") or ""))
    n = len(_grid_lines(d["rows"], period, _type_labels(ctx.config_dir)))     # 고른 수임처를 믿는다 — 화면 번호가 달라도 넣고 알림(아래)
    if d.get("unsaved"):
        raise ActionError(f"위하고 화면에 저장되지 않은 변경이 {d['unsaved']}줄 있을 때 읽은 파일입니다 — 위하고에서 F5 로 새로 고친 뒤 다시 읽어 주세요.")
    if not n:
        raise ActionError(f"이 파일에는 {period[:4]}년 {int(period[5:])}월 거래가 없습니다 — 위하고 신용카드 화면에서 그 달이 든 기간으로 조회한 뒤 다시 읽어 주세요.")
    dest = _after_path(ctx, folder, period, "json")
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.stem + "_새.json")
    tmp.write_bytes(raw)
    tmp.replace(dest)
    _after_path(ctx, folder, period).unlink(missing_ok=True)              # 한 달에 하나 — 나중에 넣은 것
    log_event(_paths(ctx).internal, folder, period, "다시 받음", how="위하고 표 읽기" + ("" if theirs else "(회사 확인 못 함)"), rows=n, file=name)
    out = compare_state(ctx, folder, period)
    owners, _by = grid_owners(ctx, d)
    if owners and folder not in owners:
        out["warn"] = f"위하고에 열린 회사가 '{owners[0]}' 로 보입니다 — 고른 '{folder}' 로 넣었습니다. 위하고에서 이 수임처를 연 상태였는지 확인하세요."
    elif not owners and mine and theirs and mine != theirs:
        out["warn"] = f"위하고 화면에서 읽은 회사 사업자번호가 '{folder}' 와 다릅니다 — 이 수임처로 넣었습니다. 위하고에서 이 수임처를 연 상태였는지 확인하세요."
    elif not owners:
        out["warn"] = "열린 회사를 사업자번호 · 회사 이름으로 확인하지 못했습니다 — 위하고에서 이 수임처를 연 상태였는지 확인하세요."
    return out
