"""위하고 표 읽기 파일 저절로 넣기 — 내려받기 폴더의 kafa_위하고표_*.json 을 kafa 가 가져간다(2026-12-19 사용자: "json을 자동으로 넣게끔").

콘솔 스크립트(kafa/fetch/wehago_read.js)가 받은 파일을 사람이 끌어다 놓지 않게 — 켜져 있는 동안 몇 초마다 본다.
- 수임처는 파일 안의 '열린 회사 사업자번호'로 찾는다(등록된 수임처 하나와 맞을 때만). 못 찾으면 그대로 두고 화면에 한 번 알린다
  (수임처 사업자번호가 바뀌면 다시 본다).
- 어디에 넣을지는 스크립트를 복사한 곳(파일의 purpose): 대조표(compare) → 그 달 대조표 '고친 뒤'(그 달 처리 기록이 있고, 지금 '고친 뒤'보다
  나중에 읽은 표일 때), 그 밖(자료 넣기 · 대행사 조회) → 그 수임처 결제 카드 Code(_내부/대조/<수임처>/위하고표_<읽은 때>.json).
  자료 넣기(intake)면 그 달 새 건을 받은자료에 넣고 처리하기까지 — 전표 검토로 이어진다(kafa/screen/grid_intake.py).
  즐겨찾기 단추 'kafa 표 읽기'(purpose button)는 어디서 눌렀는지 모른다 — kafa 화면에서 그 수임처의 '위하고 표 읽기'를 누른 요청
  (actions.grid_intent, 몇 시간 안)을 따르고, 없으면 결제 카드로 둔다. 단추의 엔진 판이 지금 kafa 와 다르면 다시 만들라고 알린다.
- kafa 도우미(Edge 확장)는 파일 없이 kafa 창을 거쳐 같은 길로 넣는다(take_push).
- 읽은 때 차례로(옛 표가 새 표를 덮지 않게 — Edge 가 '(1)' 을 붙인 이름은 이름 차례와 다르다).
- 가져간 파일은 내려받기 폴더에서 지운다(거래처 이름 — kafa 안 _내부 에만). 못 지우면 다시 넣지 않고 손으로 지우라고 한 번 알린다.
- 다른 작업(처리하기 · 업로드본 만들기 …)이 ctx.lock 을 쥐고 있으면 그 차례는 건너뛴다.
위하고 페이지가 kafa 로 직접 보내는 길은 쓰지 않는다(로컬 네트워크 허용 창 · kafa 서버를 바깥에 여는 일 — 설계 3-1).
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
import sys
import time
from pathlib import Path

log = logging.getLogger("kafa.screen")
PATTERN = "kafa_위하고표_*.json"
KEEP = 50                                   # 화면 알림으로 남겨 둘 소식 수
EVERY = 3.0
SETTLE = 1.0                                # 내려받는 중일 수 있어 이만큼 지난 파일만


def _cfg(ctx) -> dict:
    from kafa.screen.actions import _wehago_fix_cfg
    return (_wehago_fix_cfg(ctx).get("bridge") or {})


def auto_on(ctx) -> bool:
    return _cfg(ctx).get("auto_import", True) is not False


def _windows_downloads() -> Path | None:
    """Windows 가 알려 주는 내려받기 폴더(FOLDERID_Downloads — 사용자가 D: · OneDrive 로 옮긴 경우도)."""
    if not sys.platform.startswith("win"):
        return None
    try:
        import ctypes
        from ctypes import wintypes
        from uuid import UUID

        class GUID(ctypes.Structure):
            _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD), ("Data4", wintypes.BYTE * 8)]
        u = UUID("{374DE290-123F-4565-9164-39C4925E467B}")
        g = GUID(u.time_low, u.time_mid, u.time_hi_version, (wintypes.BYTE * 8).from_buffer_copy(u.bytes[8:]))
        out = ctypes.c_wchar_p()
        if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(g), 0, None, ctypes.byref(out)) != 0:
            return None
        try:
            return Path(out.value)
        finally:
            ctypes.windll.ole32.CoTaskMemFree(out)
    except Exception:  # noqa: BLE001 — 못 읽으면 사용자 폴더의 Downloads
        return None


def downloads_dir(ctx) -> Path:
    if ctx.downloads:
        return Path(ctx.downloads)
    d = str(_cfg(ctx).get("downloads") or "").strip()
    if d:
        return Path(os.path.expandvars(os.path.expanduser(d)))
    return _windows_downloads() or Path.home() / "Downloads"


def _event(ctx, kind: str, text: str, client: str = "", period: str = "", pending: str = "") -> None:
    seq = (ctx.grid_events[-1]["id"] if ctx.grid_events else 0) + 1
    ctx.grid_events.append({"id": seq, "kind": kind, "text": text, "client": client, "period": period, "at": time.strftime("%H:%M"),
                            "pending": pending})
    del ctx.grid_events[:-KEEP]


def events(ctx, after: int = 0) -> dict:
    """화면이 몇 초마다 묻는다 — after 뒤의 소식. started 로 이 프로그램이 다시 켜졌는지(번호가 1부터 다시) 안다."""
    return {"started": ctx.started, "events": [e for e in ctx.grid_events if e["id"] > after]}


def _bizset(ctx) -> str:
    from kafa.screen import actions as a
    nums = sorted(re.sub(r"\D", "", str(c.get("bizno") or "")) for c in a.clients_overview(ctx))
    return hashlib.sha1(",".join(nums).encode()).hexdigest()[:12]


def _after_when(ctx, folder: str, period: str) -> str:
    """그 달 대조표 '고친 뒤'를 읽은 때(UTC ISO) — 표 읽기면 그 read_at, 다시 받은 엑셀이면 파일 시각. 없으면 ''."""
    from datetime import datetime, timezone

    from kafa.screen import actions as a
    j = a._after_path(ctx, folder, period, "json")
    x = a._after_path(ctx, folder, period)
    try:
        if j.exists():
            return str(a._read_grid_json(j.read_bytes()).get("read_at") or "")
        if x.exists():
            return datetime.fromtimestamp(x.stat().st_mtime, timezone.utc).isoformat().replace("+00:00", "Z")
    except (OSError, a.ActionError):
        return ""
    return ""


def scan_once(ctx, now: float | None = None) -> int:
    """한 번 훑기 → 넣은 파일 수. 넣지 못한 파일은 그대로 두고 같은 파일(이름 · 바뀐 때 · 수임처 사업자번호들)에는 한 번만 알린다."""
    if not auto_on(ctx):
        return 0
    d = downloads_dir(ctx)
    if not d.is_dir() or not any(d.glob(PATTERN)):
        return 0
    from kafa.screen import actions as a
    now = time.time() if now is None else now
    try:
        bizset = _bizset(ctx)
    except Exception:  # noqa: BLE001 — 수임처 목록을 못 읽으면 이번 차례는 쉰다
        return 0
    todo = []
    for f in d.glob(PATTERN):
        try:
            st = f.stat()
        except OSError:
            continue
        if not f.is_file() or now - st.st_mtime < SETTLE or st.st_size > a.MAX_FILE:
            continue
        mark = (st.st_mtime, st.st_size, bizset)
        if ctx.grid_seen.get(f.name) != mark:              # 앞에서 넣지 못한 그대로의 파일(수임처 번호도 그대로)은 건너뜀
            todo.append((f, mark))
    if not todo:
        return 0                                            # 할 일이 없으면 잠그지 않는다(화면의 처리하기 등이 '다른 작업 중'에 걸리지 않게)
    if not ctx.lock.acquire(blocking=False):               # 처리하기 · 업로드본 만들기 등이 도는 중 — 다음 차례에
        return 0
    try:
        return _scan(ctx, todo)
    finally:
        ctx.lock.release()
        _kick(ctx)


def _scan(ctx, todo: list) -> int:
    from kafa.screen import actions as a
    found = []
    for f, mark in todo:
        try:
            raw = f.read_bytes()
            g = a._read_grid_json(raw)
        except (OSError, a.ActionError):
            ctx.grid_seen[f.name] = mark
            _event(ctx, "bad", f"'{f.name}' 파일을 위하고 표 읽기 파일로 읽지 못했습니다 — 콘솔 스크립트를 다시 붙여 넣어 받아 주세요.")
            continue
        found.append((str(g.get("read_at") or ""), f, mark, raw, g))
    done = 0
    for read_at, f, mark, raw, g in sorted(found, key=lambda x: (x[0], x[1].name)):   # 읽은 때 차례(옛 표 먼저, 새 표가 나중에)
        try:
            ok = _take(ctx, f, raw, g, read_at)
        except Exception as e:  # noqa: BLE001 — 한 파일이 깨져도 다른 파일은 넣는다(값은 남기지 않는다)
            log.info("위하고 표 읽기 파일 넣기 실패: %s", type(e).__name__)
            why = str(e) if isinstance(e, a.ActionError) else type(e).__name__      # ActionError 글은 kafa 가 만든 안내(값 없음)
            _event(ctx, "bad", f"'{f.name}' 파일을 넣지 못했습니다({why}) — 자료 넣기에서 그 수임처 줄에 끌어다 놓아 주세요.")
            ok = None
        if not ok:
            ctx.grid_seen[f.name] = mark
            continue
        ctx.grid_pending.pop(f.name, None)                  # 저절로 들어갔다(수임처 번호를 넣음 등) — 고를 것에서 뺀다
        try:
            f.unlink()                                      # 거래처 이름이 든 파일 — kafa 안에만 둔다
            ctx.grid_seen.pop(f.name, None)
        except OSError:
            ctx.grid_seen[f.name] = mark                    # 다시 넣지 않는다(3초마다 되풀이하지 않게)
            _event(ctx, "bad", f"'{f.name}' 파일을 넣었지만 내려받기 폴더에서 지우지 못했습니다 — 거래처 이름이 들어 있으니 손으로 지워 주세요.")
        done += 1
    while len(ctx.grid_seen) > 500:                         # 끝없이 커지지 않게
        ctx.grid_seen.pop(next(iter(ctx.grid_seen)))
    return done


def _take(ctx, f, raw: bytes, g: dict, read_at: str, want: str = "") -> bool:
    """한 파일 넣기 → 넣었으면 True(지워도 됨), 넣지 않고 둘 것이면 False.
    어느 수임처인지(2026-12-19 사용자: 표 읽기 파일은 사람이 만드는 게 아니니 kafa 가 아는 대로 넣는다):
      1. 도우미가 kafa 에서 고른 수임처(want) — 사람이 고른 것이라 화면 번호가 달라도 넣고 알린다
      2. 화면에서 읽은 열린 회사 사업자번호가 등록된 수임처 하나와 정확히 같음
      3. kafa 가 그 수임처로 만든 콘솔 스크립트의 일회 번호(run, 하루) — 화면 번호가 다른 등록 수임처와 정확히 맞으면 2 가 이긴다
         (같은 스크립트를 다른 회사 화면에서 다시 쓰면 앞 수임처의 '고친 뒤'를 덮지 않게 — 검토)
      4. 번호를 못 읽었으면, 30분 안에 kafa 에서 '위하고 표 읽기'를 누른 수임처 — 누른 **뒤에** 읽은 파일만
    1 · 3 · 4 는 등록된 수임처일 때만(이름을 바꾸거나 지운 수임처를 기억하고 있으면 쓰지 않음). 알림은 넣은 뒤에."""
    from kafa.screen import actions as a
    pushed = isinstance(f, str)                               # 도우미가 보낸 것(파일 없음)
    fname = "도우미로 읽은 위하고 표" if pushed else f.name
    theirs = re.sub(r"\D", "", str(g.get("company_bizno") or ""))
    rows = a.clients_overview(ctx)
    names = {a._client_dir_name(c["name"]) for c in rows}
    hits, by = a.grid_owners(ctx, g, rows)                   # 화면 사업자번호, 없으면 탭 제목의 회사 이름(실화면)
    seen = bool(theirs or g.get("company_name"))            # 화면에서 회사를 무엇이든 읽었나
    known, how_known = "", ""
    if want:
        known, how_known = a._client_dir_name(want), "kafa 에서 고른 수임처"
    elif len(hits) != 1:
        owner = a.run_owner(ctx, str(g.get("run") or ""))
        if owner and owner.get("client") in names and (not hits or owner["client"] in hits):
            known, how_known = owner["client"], "kafa 에서 그 수임처로 복사한 스크립트"
        elif (not hits and not seen) or (len(hits) > 1 and by == "name"):   # 회사를 못 읽음 · 같은 이름 둘 — 읽기 바로 앞에 kafa 에서 누른 수임처
            guess = a.recent_intent_client(ctx, read_at)
            if guess in names and (not hits or guess in hits):
                known, how_known = guess, "방금 kafa 에서 '위하고 표 읽기'를 누른 수임처"
    notes = []
    mismatch = False                                          # 고른 수임처와 위하고에 열린 회사가 다르다 — 처리 자료로는 넣지 않는다(검토)
    if known:
        folder = known
        mine = re.sub(r"\D", "", next((str(c.get("bizno") or "") for c in rows if a._client_dir_name(c["name"]) == folder), ""))
        mismatch = bool((hits and folder not in hits) or (not hits and theirs and mine and theirs != mine))
        if hits and folder not in hits:
            notes.append(f"{folder} — 위하고에 열린 회사가 '{hits[0]}' 로 보이지만 {how_known}라 넣었습니다. "
                         "위하고에서 이 수임처를 연 상태였는지 확인하세요.")
        elif not hits and theirs and mine and theirs != mine:
            notes.append(f"{folder} — 위하고 화면에서 읽은 회사 사업자번호가 이 수임처와 다르지만 {how_known}라 넣었습니다. "
                         "위하고에서 이 수임처를 연 상태였는지 확인하세요.")
        elif not hits:
            notes.append(f"{folder} — 위하고에 열린 회사를 사업자번호 · 회사 이름으로 확인하지 못했지만 {how_known}라 넣었습니다"
                         f"({'위하고 화면에서 회사를 못 읽음' if not seen else '화면의 회사가 kafa 수임처와 맞지 않음 — 수임처 이름 · 사업자번호를 확인'}).")
    elif len(hits) != 1:
        how = ("kafa 에서 그 수임처 화면(대조표 · 자료 넣기)의 '위하고 표 읽기'를 눌러 읽어 주세요." if pushed
               else "관리 › 수임처 상세에 사업자번호를 넣으면 저절로 다시 보고, 아니면 자료 넣기에서 그 수임처 줄에 끌어다 놓으세요.")
        if hits:
            text = (f"'{fname}' — 같은 사업자번호의 수임처가 둘 이상이라 넣지 않았습니다(관리 › 수임처에서 확인)." if by == "bizno"
                    else f"'{fname}' — 위하고 탭 제목의 회사 이름과 같은 수임처가 둘 이상({' · '.join(hits[:3])})이라 정하지 못했습니다.")
        elif not seen:                                        # 위하고 화면에서 회사를 못 읽었다 — 수임처 번호를 넣어도 소용없다
            text = (f"'{fname}' — 위하고 화면에서 열린 회사를 읽지 못해 어느 수임처인지 모릅니다. "
                    + ("kafa 에서 그 수임처 화면(대조표 · 자료 넣기)의 '위하고 표 읽기'를 눌러 읽어 주세요." if pushed
                       else "kafa 에서 그 수임처의 '위하고 표 읽기'를 누른 뒤 다시 읽거나, 자료 넣기에서 그 수임처 줄에 끌어다 놓아 주세요."))
        else:
            text = (f"'{fname}' — 위하고에 열린 회사" + (f"('{g.get('company_name')}')" if g.get("company_name") else "")
                    + "와 같은 수임처(이름 · 사업자번호)가 kafa 에 없어 넣지 않았습니다. " + how)
        pid = "" if by == "bizno" else _hold(ctx, f, raw, g)  # 어느 수임처인지 모름 — 화면 알림에서 골라 넣을 수 있게 기억(같은 번호 둘은 관리에서)
        if g.get("via") == "button" and g.get("engine") and g.get("engine") != _engine_now(ctx):   # 옛 단추라 탭 제목을 못 읽었을 수 있다
            text += (" 즐겨찾기 단추 'kafa 표 읽기'가 옛 판이라 위하고 탭 제목(회사 이름)을 읽지 못합니다 — 관리 › 설정 › '위하고 표 읽기'에서"
                     " 단추를 새로 만들어 끌어다 놓고 옛 단추는 지워 주세요.")
        _event(ctx, "unknown", text + (" — 아래 '수임처 골라 넣기'로 넣을 수 있습니다." if pid else ""), pending=pid)
        return False
    else:
        folder = hits[0]
    period = str(g.get("period") or "")
    purpose = str(g.get("purpose") or "")
    if g.get("via") == "button" and g.get("engine") and g.get("engine") != _engine_now(ctx) and not getattr(ctx, "grid_old_button", False):
        ctx.grid_old_button = True                                   # 켜져 있는 동안 한 번만
        notes.append("즐겨찾기 단추 'kafa 표 읽기'가 옛 판입니다 — 이번 것은 넣었지만, 관리 › 설정 › '위하고 표 읽기'에서 새로 만들어 주세요.")
    if purpose == "button":                                  # 즐겨찾기 단추 — kafa 에서 누른 '위하고 표 읽기' 요청을 따른다
        it = a.grid_intent_for(ctx, folder)
        purpose, period = (it["purpose"], it["period"]) if it else ("cards", "")   # 요청이 없으면 결제 카드만(달을 짐작해 처리하지 않는다 — 검토)

    def done(kind, text):                                    # 넣은 뒤에 — 확인할 것(notes)은 '넣었지만 확인'(warn)으로
        _event(ctx, kind, text, folder, period)
        for n in notes:
            _event(ctx, "warn", n, folder, period)
        return True
    if purpose == "compare" and re.fullmatch(r"\d{4}-\d{2}", period):
        if a.compare_state(ctx, folder, period, self_compare=True).get("has_snapshot"):
            cur = _after_when(ctx, folder, period)
            if cur and read_at and read_at < cur:
                _event(ctx, "old", f"'{fname}' — {folder} {period} 대조표에 이미 더 나중에 읽은 '고친 뒤'가 있어 넣지 않고 지웠습니다.", folder, period)
                return True
            a._compare_after_grid(ctx, folder, period, fname, raw)
            return done("compare", f"{folder} {period[:4]}년 {int(period[5:])}월 대조표의 '고친 뒤'로 위하고 표를 넣었습니다.")
        r = a._save_grid_read(ctx, folder, raw, g)
        return done("cards", f"{folder} — {period} 처리 기록이 없어 대조표에는 넣지 않았습니다(처리한 뒤 대조표에서 다시 읽어 주세요). "
                             f"결제 카드 {r['cards_in_file']}장은 대행사 조회에 씁니다.")
    r = a._save_grid_read(ctx, folder, raw, g)
    done("cards", f"{folder} — 위하고 표 {r['rows']}줄 · 결제 카드 {r['cards_in_file']}장(등록 카드와 맞는 것 "
                  f"{r['cards_matched']}장)을 대행사 조회에 씁니다.")
    if purpose == "intake":                                  # 자료 넣기 — 그 달 새 건을 받은자료에 넣고 처리하기까지(전표 검토로 — 2026-12-19 사용자)
        from kafa import progress as pg
        from kafa.screen.grid_intake import into_review
        month = period if re.fullmatch(r"\d{4}-\d{2}", period) else pg.default_period()
        if mismatch:
            _event(ctx, "cards", f"{folder} — 위하고에 열린 회사가 고른 수임처와 달라 처리 자료(전표 검토)로는 넣지 않았습니다 — "
                                 "위하고에서 그 수임처를 연 뒤 다시 읽어 주세요.", folder, month)
            return True
        kind, text, later = into_review(ctx, folder, g, month)
        _event(ctx, kind, text, folder, month)
        if later:
            ctx.grid_todo.append((folder, month))          # 처리하기는 잠금을 놓은 뒤(_kick)
    return True


def _kick(ctx) -> None:
    """잠금을 놓은 뒤 — 넣은 자료의 처리하기를 따로(grid_intake.prepare_later). 시험에서는 ctx.grid_run 으로 바로."""
    import threading

    from kafa.screen.grid_intake import prepare_later
    todo, ctx.grid_todo = list(dict.fromkeys(ctx.grid_todo)), []
    for folder, month in todo:
        if getattr(ctx, "grid_sync", False):
            prepare_later(ctx, folder, month)
        else:
            threading.Thread(target=prepare_later, args=(ctx, folder, month), daemon=True).start()


HOLD_PUSH = 5                               # 도우미가 보낸 것(파일 없음) 중 기억해 둘 수(메모리에만)
HOLD_TTL = 2 * 3600


def _hold(ctx, f, raw: bytes, g: dict) -> str:
    """어느 수임처인지 모르는 표 — 사람이 화면 알림에서 수임처를 골라 넣을 수 있게(2026-12-19 사용자). 내려받기 파일은 그 파일 이름(파일은 그대로),
    도우미가 보낸 것은 메모리에(몇 개 · 두 시간). → 고를 때 쓰는 번호."""
    days = sorted(re.sub(r"\D", "", str(r.get("date") or ""))[:8] for r in g.get("rows") or [] if len(re.sub(r"\D", "", str(r.get("date") or ""))) >= 8)
    info = {"rows": len(g.get("rows") or []), "span": f"{days[0]}-{days[-1]}" if days else "", "read_at": str(g.get("read_at") or ""), "at": time.time()}
    if isinstance(f, str):
        pushes = sorted((k for k in ctx.grid_pending if k.startswith("도우미-")), key=lambda k: ctx.grid_pending[k]["at"])
        for k in pushes[:max(0, len(pushes) - HOLD_PUSH + 1)]:
            ctx.grid_pending.pop(k, None)
        pid = f"도우미-{int(time.time() * 1000)}"
        ctx.grid_pending[pid] = {**info, "name": "도우미로 읽은 위하고 표", "raw": raw}
        return pid
    try:
        st = f.stat()
        mark = [st.st_mtime, st.st_size]
    except OSError:
        mark = None
    ctx.grid_pending[f.name] = {**info, "name": f.name, "path": str(f), "mark": mark}   # 고를 때 같은 파일인지(바뀌었으면 다시 본다)
    return f.name


def pending(ctx) -> dict:
    """화면 — 어느 수임처인지 몰라 기다리는 표(이름 · 줄 수 · 일자 범위). 파일이 없어졌거나 오래된 것은 뺀다."""
    now = time.time()
    for k, v in list(ctx.grid_pending.items()):
        if (v.get("path") and not Path(v["path"]).is_file()) or (v.get("raw") is not None and now - v["at"] > HOLD_TTL):
            ctx.grid_pending.pop(k, None)
    return {"items": [{"id": k, "name": v["name"], "rows": v["rows"], "span": v["span"]} for k, v in ctx.grid_pending.items()]}


def assign(ctx, pid: str, client: str) -> dict:
    """사람이 고른 수임처로 넣기 → {ok, events}. 내려받기 파일이면 넣은 뒤 지운다."""
    from kafa.screen import actions as a
    if not client or a._client_dir_name(client) not in {a._client_dir_name(c["name"]) for c in a.clients_overview(ctx)}:
        raise a.ActionError("수임처를 골라 주세요.")
    if not ctx.lock.acquire(timeout=10):
        raise a.ActionError("kafa 가 다른 작업 중입니다 — 끝난 뒤 다시 골라 주세요.")
    try:                                                       # 잠근 뒤에 찾고 읽는다 — 그사이 저절로 들어갔거나 다른 창에서 골랐으면 하지 않는다(검토)
        pending(ctx)
        v = ctx.grid_pending.pop(str(pid or ""), None)         # 먼저 꺼낸다 — 같은 표를 두 번 넣지 않게(못 넣으면 되돌린다)
        if not v:
            raise a.ActionError("그 위하고 표는 이미 넣었거나 내려받기 폴더에서 없어졌습니다.")
        path = Path(v["path"]) if v.get("path") else None
        try:
            if path is not None:
                if path.resolve().parent != downloads_dir(ctx).resolve():
                    raise a.ActionError("내려받기 폴더의 파일만 넣습니다.")
                st = path.stat()
                if v.get("mark") and [st.st_mtime, st.st_size] != list(v["mark"]):
                    raise a.ActionError("그 파일이 바뀌었습니다 — kafa 가 다시 살펴본 뒤 알림을 다시 띄웁니다.")
                if st.st_size > a.MAX_FILE:
                    raise a.ActionError("파일이 너무 큽니다.")
                raw = path.read_bytes()
            else:
                raw = v["raw"]
            g = a._read_grid_json(raw)
            before = ctx.grid_events[-1]["id"] if ctx.grid_events else 0
            ok = _take(ctx, path if path is not None else v["name"], raw, g, str(g.get("read_at") or ""), want=client)
        except Exception as e:
            if not (isinstance(e, a.ActionError) and "바뀌었습니다" in str(e)):
                ctx.grid_pending[str(pid)] = v                 # 못 넣었다 — 다시 고를 수 있게
            elif path is not None:
                ctx.grid_seen.pop(path.name, None)             # 바뀐 파일은 저절로 넣기가 다시 본다
            raise
        if not ok:
            ctx.grid_pending[str(pid)] = v
        elif path is not None:
            try:
                path.unlink()
                ctx.grid_seen.pop(path.name, None)
            except OSError:
                _event(ctx, "bad", f"'{path.name}' 파일을 넣었지만 내려받기 폴더에서 지우지 못했습니다 — 거래처 이름이 들어 있으니 손으로 지워 주세요.")
        return {"ok": bool(ok), "events": [e for e in ctx.grid_events if e["id"] > before], "left": len(ctx.grid_pending)}
    finally:
        ctx.lock.release()
        _kick(ctx)


def discard(ctx, pid: str) -> dict:
    """넣지 않기 — 어느 수임처인지 몰라 기다리는 표를 버린다(2026-12-19 사용자: "업로드 안 하는 취소 버튼"). 내려받기 파일은 kafa 휴지통 폴더로
    (거래처 이름이 들어 있어 내려받기 폴더에 남기지 않는다 — 휴지통 화면의 되살리기는 없고, 필요하면 휴지통 폴더에서 손으로). 도우미가 보낸 것은 메모리에서 지운다."""
    from kafa.screen import actions as a
    if not ctx.lock.acquire(timeout=10):
        raise a.ActionError("kafa 가 다른 작업 중입니다 — 끝난 뒤 다시 눌러 주세요.")
    try:
        pending(ctx)
        v = ctx.grid_pending.pop(str(pid or ""), None)
        if not v:
            raise a.ActionError("그 위하고 표는 이미 넣었거나 내려받기 폴더에서 없어졌습니다.")
        path = Path(v["path"]) if v.get("path") else None
        if path is not None and path.is_file():
            if path.resolve().parent != downloads_dir(ctx).resolve():
                ctx.grid_pending[str(pid)] = v
                raise a.ActionError("내려받기 폴더의 파일만 버립니다.")
            try:
                a._to_trash(ctx, path, "위하고 표 읽기")
            except Exception as e:                           # 열려 있어 못 옮김(_move 는 ActionError 로) — 기다리는 표로 되돌린다
                ctx.grid_pending[str(pid)] = v
                raise a.ActionError(f"'{path.name}' 파일을 옮기지 못했습니다 — 열려 있으면 닫고 다시 눌러 주세요.") from e
            ctx.grid_seen.pop(path.name, None)
        return {"ok": True, "name": v["name"], "left": len(ctx.grid_pending)}
    finally:
        ctx.lock.release()


def _engine_now(ctx) -> str:
    from kafa.screen import actions as a
    try:
        return a.wehago_read_cfg(ctx, "", "button", "button")["engine"]
    except Exception:  # noqa: BLE001 — 모르면 옛 판이라고 하지 않는다
        return ""


def take_push(ctx, text: str, client: str = "") -> dict:
    """kafa 도우미(Edge 확장)가 kafa 창을 거쳐 보낸 읽은 표 — 내려받기 파일과 같은 길로 넣는다(파일은 남지 않는다).
    → {ok, events: 이번에 생긴 알림}. 다른 작업 중이면 잠시 기다렸다가, 그래도 바쁘면 다시 보내라고 한다."""
    from kafa.screen import actions as a
    raw = str(text or "").encode("utf-8")
    if len(raw) > a.MAX_FILE:
        raise a.ActionError("읽은 표가 너무 큽니다.")
    g = a._read_grid_json(raw)
    if not ctx.lock.acquire(timeout=10):
        raise a.ActionError("kafa 가 다른 작업 중입니다 — 끝난 뒤 다시 읽어 주세요.")
    try:
        before = ctx.grid_events[-1]["id"] if ctx.grid_events else 0
        name = f"kafa_위하고표_{re.sub(r'[^0-9A-Za-z-]', '', str(g.get('run') or 'helper'))}.json"
        ok = _take(ctx, name, raw, g, str(g.get("read_at") or ""), want=client)
        return {"ok": bool(ok), "events": [e for e in ctx.grid_events if e["id"] > before]}
    finally:
        ctx.lock.release()
        _kick(ctx)


def loop(ctx, *, every: float = EVERY, sleep=time.sleep) -> None:
    while True:
        try:
            scan_once(ctx)
        except Exception as e:  # noqa: BLE001 — 한 번 깨져도 계속 본다(값이 든 오류 글은 남기지 않는다)
            log.info("위하고 표 읽기 파일 훑기 실패: %s", type(e).__name__)
        sleep(every)
