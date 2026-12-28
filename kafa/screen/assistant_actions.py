"""홈 오른쪽 '업무 비서' 칸의 서버 쪽 — 다가오는 일정 · 예약 목록, 대화, 제안 확인, 직접 넣기 · 지우기.

대화 · 제안은 이 프로그램이 켜져 있는 동안 메모리에만(kafa/assistant.py Conversation). 일정 · 예약은 _내부/schedule.json.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta


def _conv(ctx):
    from kafa.assistant import Conversation
    if ctx.assistant is None:
        ctx.assistant = Conversation()
    return ctx.assistant


def _internal(ctx):
    from kafa.screen.actions import _paths
    return _paths(ctx).internal


def state(ctx) -> dict:
    """칸에 그릴 것 — 다가오는 일정 · 신고 기한 · 예약(한 목록), 기다리는 예약, 대화."""
    from kafa import progress as pg
    from kafa import schedule
    from kafa.assistant import AssistantError, find_cli, login_status_quick, settings
    now = datetime.now()
    today = now.date()
    view = schedule.view(_internal(ctx), now, days=45)
    items = []
    for e in view["events"]:
        if e["days"] < 0:
            continue
        items.append({"kind": "event", "id": e["id"], "date": e["date"], "time": e.get("time", ""), "days": e["days"],
                      "title": e["title"], "client": e.get("client", ""), "memo": e.get("memo", "")})
    for d in pg.upcoming(today, days=45, config_dir=ctx.config_dir):
        items.append({"kind": "deadline", "date": d["date"], "time": "", "days": d["days"], "title": d["name"],
                      "moved": d["moved"], "was": d.get("was", "")})
    items.sort(key=lambda x: (x["date"], x["time"] or "99:99", x["kind"] != "event"))
    known = None
    # 목록에 없는 수임처를 쓰는 예약 — 화면이 빨갛게(아홉 번째 써 보기 중간). 일정 줄에도 같은 표시(열 번째 써 보기 중간)
    if any(r.get("clients") for r in view["runs"]) or any(x.get("client") for x in items if x["kind"] == "event"):
        try:
            from kafa.screen.actions import clients_overview
            known = {c["name"] for c in clients_overview(ctx)}
        except Exception:  # noqa: BLE001 — 못 읽으면 표시만 빠진다
            known = None
    if known is not None:
        for x in items:
            if x["kind"] == "event" and x.get("client") and x["client"] not in known:
                x["missing"] = [x["client"]]
    runs = [{"id": r["id"], "text": r["text"], "next": r["next"], "enabled": r.get("enabled", True),
             "missing": [c for c in r.get("clients") or [] if known is not None and c not in known],
             "kind": r.get("kind"), "last_run": r.get("last_run", ""), "last_result": r.get("last_result", ""),
             "pending": r.get("pending", ""), "when": r.get("when") or {}, "clients": r.get("clients") or [],   # 예약 고치기 창이 값을 채운다(이 PC 화면만)
             "parts": r.get("parts") or []} for r in view["runs"]]
    cfg = settings(ctx.config_dir)
    conv = _conv(ctx)
    ready, why, need_login, checking = True, "", False, False
    if getattr(ctx, "assistant_runner", None) is None:
        try:
            find_cli(cfg)
            logged = login_status_quick(cfg)
            if logged is None:                                  # 뒤에서 확인 중 — 화면은 곧 다시 묻는다
                ready, checking, why = False, True, "Claude 연결을 확인하고 있습니다…"
            elif not logged:
                ready, need_login = False, True
                why = "Claude 에 로그인하면 물어볼 수 있습니다 — 아래 'Claude 로그인'을 누르고 열리는 브라우저에서 로그인하세요."
        except AssistantError as e:
            ready, why = False, str(e)
    stale = []                                          # 그 뒤 화면에서 처리했거나 업로드본을 만든 처리 · 업로드본 카드(다시 확인 — 네 번째 확인)
    from kafa import assistant_tasks as _t
    import time as _time
    live = _time.time() - cfg["proposal_minutes"] * 60       # 유효 시간이 지난 카드는 보지 않는다 — 열 때마다 전표 검토를 읽어 느려지지 않게(검토 후속)
    cand = [p for p in list(conv.proposals.values()) if not p.done and p.tool in ("propose_prepare", "propose_finish")
            and getattr(p, "fp", "") and getattr(p, "made", 0) >= live][-5:]
    for p in cand:
        try:
            if _t.fingerprint(p.tool, p.args, ctx) != p.fp:
                stale.append(p.id)
        except Exception:  # noqa: BLE001 — 못 보면 그대로(누를 때 다시 확인한다)
            pass
    return {"enabled": cfg["enabled"], "ready": ready, "why": why, "need_login": need_login, "checking": checking,
            "web": cfg["web"], "items": items, "runs": runs, "stale": stale,
            "pending": [r for r in runs if r["pending"] and r["enabled"]],
            "turns": conv.turns[-40:]}


def check(ctx) -> dict:
    """업무 비서 점검 — 질문에 답하는 중이면 하지 않는다(같은 작업 폴더를 써서 그 질문의 제안을 지울 수 있다 — 2026-12-16 검토)."""
    from kafa.assistant import AssistantError, diagnose
    conv = _conv(ctx)
    if not conv.lock.acquire(blocking=False):
        raise AssistantError("업무 비서가 질문에 답하는 중입니다 — 답이 온 뒤 '점검'을 눌러 주세요.")
    try:
        steps = diagnose(ctx)
    finally:
        conv.lock.release()
    return {"ok": all(x["ok"] for x in steps) and len(steps) == 5, "steps": steps}


def login(ctx) -> dict:
    from kafa import assistant
    from kafa.assistant import settings, start_login
    start_login(settings(ctx.config_dir))
    assistant._LOGIN_NO.clear()                       # 로그인을 기다리는 동안 '안 됨'을 기억해 두지 않게
    return {"ok": True}


def ask(ctx, text: str, attach: str = "", attach_kind: str = "photo", keep=(), fixes=(), helper=None, shown: str = "") -> dict:
    """keep: 보내기 전 칩에서 '수임처 아님'이라고 고른 낱말 — 이번 질문에서 그 낱말은 가리지 않는다(다른 가게 이름 속 별칭)."""
    from kafa import assistant
    conv = _conv(ctx)
    if conv.lock.locked():
        raise assistant.AssistantError("앞 질문에 답하는 중입니다 — 끝난 뒤 물어 주세요.")
    r = assistant.ask(ctx, conv, text, attach=attach, attach_kind=attach_kind, keep=keep if isinstance(keep, list) else [],
                      fixes=fixes if isinstance(fixes, list) else [], helper=helper if isinstance(helper, bool) else None,
                      shown=str(shown or "")[:2000])
    for p in r.get("proposals") or []:            # 대화 기록의 같은 dict — 다시 그려도 보인다
        sp = conv.proposals.get(p.get("id"))
        if sp is not None:
            p["who"] = _who(_event_client(ctx, sp))
    return r


def _event_client(ctx, sp) -> dict:
    """일정 옮기기 · 지우기 카드는 값에 수임처가 없다 — 그 일정의 수임처로(카드마다 '대상 수임처'가 같게, 써 보기 점검)."""
    args = dict(sp.args or {})
    if sp.tool in ("propose_move_event", "propose_cancel_event") and not args.get("client"):
        from kafa import schedule
        ev = next((e for e in schedule.load(_internal(ctx))["events"] if e.get("id") == args.get("id")), None)
        if ev and ev.get("client"):
            args["client"] = ev["client"]
    return args


def _tail4(client: str) -> str:
    """사업자번호 끝 네 자리(화면 확인용 — 기본 정보에 없으면 '')."""
    from kafa import client_info
    try:
        d = "".join(ch for ch in str(client_info.get(client).get("bizno") or "") if ch.isdigit())
    except Exception:  # noqa: BLE001
        return ""
    return d[-4:] if len(d) >= 4 else ""


def _who(args: dict) -> str:
    """카드가 가리키는 수임처 — 실명과 사업자번호 끝 네 자리(이 PC 화면에만, 사람이 마지막으로 맞는 곳인지 본다 — 설계 3장 3번)."""
    names = [str(args.get("client") or "")] + [str(c) for c in args.get("clients") or []]
    out = []
    for n in dict.fromkeys(x for x in names if x.strip()):
        t = _tail4(n)
        out.append(n + (f" · 사업자 끝 {t}" if t else ""))
    return ", ".join(out)   # 카드 제목 줄(가나상사, 다온인쇄)과 같은 나눔표(다섯 번째 써 보기)


def mentions(ctx, text: str) -> dict:
    """보내기 전 이름 되묻기 — 수임처 이름과 정확히 같지 않은데 수임처를 가리키는 듯한 말과 고를 곳(실명 · 사업자 끝 4자리, 이 PC 화면만)."""
    from kafa import assistant
    from kafa.config_loader import load_rules
    if not (load_rules(ctx.config_dir).get("assistant") or {}).get("mention_chips", True):
        return {"mentions": []}                    # 설정에서 끔(설계 4장 3단계 되돌리기)
    text = str(text or "")
    got = assistant.mentions(text, assistant._names_for(ctx), stop=assistant.load_not_clients())
    for m in got:
        m["options"] = [{"name": c, "tail": _tail4(c)} for c in m["options"]]
        # 화면(JS)은 UTF-16 단위로 자른다 — 이모지 같은 글자가 앞에 있으면 파이썬 글자 수와 달라진다(검토 후속)
        m["start"] = len(text[:m["start"]].encode("utf-16-le")) // 2
        m["end"] = len(text[:m["end"]].encode("utf-16-le")) // 2
    return {"mentions": got}


def alias(ctx, word: str, client: str, undo: bool = False) -> dict:
    """칩에서 '기억'을 누름 — 이 말은 이 수임처(~/.kafa/assistant_aliases.yaml). 다음부터 묻지 않고 그 번호로 가린다.
    client 가 비면 '수임처 아님'을 기억(다음부터 그 말은 묻지 않는다)."""
    from kafa import assistant
    def unmark():                              # 설정의 '되돌리기' — 새 알림 없이 지운 표시만 거둔다(검토: 알림이 하나 더 생겼다). 저장한 뒤에만
        for t in _conv(ctx).turns:
            if t.get("memo") and f"'{word}'" in str(t.get("text") or ""):
                t.pop("removed", None)
    if not str(client or "").strip():
        assistant.save_not_client(word)
        if undo:
            unmark()
            return {"ok": True}
        _conv(ctx).turns.append({"role": "note", "memo": True, "text": f"기억했습니다 — '{word}'{assistant._josa(word, '은')} 수임처가 아님(다음부터 묻지 않습니다)"})
        return {"ok": True}
    if str(client) not in set(assistant._clients(ctx)):
        raise assistant.AssistantError("모르는 수임처입니다.")
    assistant.save_alias(word, client)
    if undo:
        unmark()
        return {"ok": True}
    _conv(ctx).turns.append({"role": "note", "memo": True, "text": f"기억했습니다 — '{word}' → {client}(다음부터 묻지 않습니다)"})
    return {"ok": True}


PHOTO_EXT = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".pdf"}
PHOTO_MAX_BYTES = 20 * 1024 * 1024


def photo(ctx, filename: str, data_b64: str) -> dict:
    """업무 비서 '사진 넣기' — 사진 · 스캔을 이 PC 에서 글자로 읽고 가린 글만 돌려준다(사진은 임시 폴더에서 읽고 바로 지운다).
    보내는 것은 담당자가 화면에서 가린 글을 보고 질문과 함께 '보내기'를 눌렀을 때뿐(ask 의 attach)."""
    import base64
    import tempfile
    from pathlib import Path

    from kafa import assistant
    name = Path(str(filename or "").replace("\\", "/")).name
    ext = Path(name).suffix.lower()
    if ext not in PHOTO_EXT:
        raise assistant.AssistantError("사진(jpg · png 등)이나 스캔 PDF 를 넣어 주세요.")
    try:
        raw = base64.b64decode(data_b64 or "", validate=True)
    except (ValueError, TypeError) as e:
        raise assistant.AssistantError("파일을 읽지 못했습니다. 다시 넣어 주세요.") from e
    if not raw:
        raise assistant.AssistantError("빈 파일입니다.")
    if len(raw) > PHOTO_MAX_BYTES:
        raise assistant.AssistantError("파일이 너무 큽니다(20MB 까지) — 사진을 줄이거나 필요한 쪽만 넣어 주세요.")
    with tempfile.TemporaryDirectory(prefix="kafa-asst-") as d:
        path = Path(d) / ("photo" + ext)                # 원래 이름(수임처 · 거래처 이름일 수 있다)은 쓰지 않는다
        path.write_bytes(raw)
        got = assistant.photo_text(ctx, path, reader=getattr(ctx, "ocr_reader", None))
    from kafa.security import mask_secrets
    if isinstance(got, dict) and got.get("text"):          # 사진에 찍힌 키 모양은 가린다(키 유출 검토)
        got["text"] = mask_secrets(got["text"])
    return got


FILE_MAX_BYTES = 40 * 1024 * 1024


def file(ctx, filename: str, data_b64: str) -> dict:
    """업무 비서 '파일' — 넣은 파일이 무엇인지 이 PC 에서 알아본다(AI 없음 — kafa/screen/file_kinds.py). 파일은 임시 폴더에서 읽고 바로 지운다.
    돌려주는 것: 종류 · 건수 · 달 · 수임처 단서 · 넣을 곳(화면이 기존 넣기 기능을 부른다) · 이 PC 의 수임처 목록(고르기 칸)."""
    import base64
    import tempfile
    from pathlib import Path

    from kafa import assistant
    from kafa.screen import file_kinds
    name = Path(str(filename or "").replace("\\", "/")).name
    ext = Path(name).suffix.lower()
    if ext not in file_kinds.FILE_EXT:
        raise assistant.AssistantError("엑셀(.xlsx · .xls) · CSV · PDF · 사진 · 위하고 수임처 파일(.json)을 넣어 주세요.")
    try:
        raw = base64.b64decode(data_b64 or "", validate=True)
    except (ValueError, TypeError) as e:
        raise assistant.AssistantError("파일을 읽지 못했습니다. 다시 넣어 주세요.") from e
    if not raw:
        raise assistant.AssistantError("빈 파일입니다.")
    if len(raw) > FILE_MAX_BYTES:
        raise assistant.AssistantError("파일이 너무 큽니다(40MB 넘음).")
    clients = assistant._clients(ctx)
    with tempfile.TemporaryDirectory(prefix="kafa-asst-") as d:
        path = Path(d) / name                       # 이름 그대로(기초정보는 파일 · 시트 이름도 본다) — 이 PC 임시 폴더에서만
        path.write_bytes(raw)
        got = file_kinds.detect(path, clients=clients, config_dir=ctx.config_dir)
    return {"ok": True, "file": name, **got, "clients": clients}


# ── 파일 넣기 3단계 — 모르는 표의 가린 요약 · 양식 바꾸기(kafa/screen/file_ai.py) ──

TABLE_EXT = {".xlsx", ".xls", ".csv"}


def _table_file(filename: str, data_b64: str, d):
    """화면이 보낸 표 파일 → 임시 폴더의 파일(이름은 원래대로 — 이 PC 안에서만)."""
    import base64
    from pathlib import Path

    from kafa import assistant
    name = Path(str(filename or "").replace("\\", "/")).name
    if Path(name).suffix.lower() not in TABLE_EXT:
        raise assistant.AssistantError("엑셀(.xlsx · .xls) · CSV 표만 요약 · 양식 바꾸기를 할 수 있습니다.")
    try:
        raw = base64.b64decode(data_b64 or "", validate=True)
    except (ValueError, TypeError) as e:
        raise assistant.AssistantError("파일을 읽지 못했습니다. 다시 넣어 주세요.") from e
    if not raw or len(raw) > FILE_MAX_BYTES:
        raise assistant.AssistantError("빈 파일이거나 너무 큽니다(40MB 넘음).")
    path = Path(d) / name
    path.write_bytes(raw)
    return path


def file_summary(ctx, filename: str, data_b64: str, samples: bool = True) -> dict:
    """표 → 가린 요약(보낼 글 — 화면이 먼저 보인다) · 칸 이름(이 PC 화면용) · AI 없이 짐작한 대응 · 기억한 대응."""
    import tempfile

    from kafa import assistant
    from kafa.screen import file_ai
    names = assistant._names_for(ctx)
    with tempfile.TemporaryDirectory(prefix="kafa-asst-") as d:
        path = _table_file(filename, data_b64, d)
        try:
            got = file_ai.summary(path, names=names, config_dir=ctx.config_dir, samples=bool(samples))
        except file_ai.FileAIError as e:
            raise assistant.AssistantError(str(e)) from e
        except Exception as e:  # noqa: BLE001 — 깨진 엑셀 등
            raise assistant.AssistantError(f"표를 읽지 못했습니다({type(e).__name__}).") from e
    from kafa.security import mask_secrets
    if got.get("text"):                                     # 표에 든 키 모양은 가린다(키 유출 검토)
        got["text"] = mask_secrets(got["text"])
    got["remembered"] = file_ai.remembered(_internal(ctx), got["sig"])
    got["shapes"] = [{"kind": x["kind"], "values": x["values"]} for x in got["shapes"]]
    return {"ok": True, **got}


def file_map(ctx, text: str, target: str, request: str, width: int, labels: dict | None = None) -> dict:
    """양식 바꾸기의 칸 대응을 AI 에게 — 보내는 것은 화면이 보인(담당자가 고칠 수 있는) 가린 요약뿐. 답은 정해진 칸만 남겨 돌려준다."""
    from kafa import assistant
    from kafa.screen import file_ai
    conv = _conv(ctx)
    if conv.lock.locked():
        raise assistant.AssistantError("앞 질문에 답하는 중입니다 — 끝난 뒤 물어 주세요.")
    from kafa.security import mask_secrets
    text, request = mask_secrets(text), mask_secrets(request)
    raw = assistant.map_columns(ctx, conv, text, target, request)
    try:
        return {"ok": True, "mapping": file_ai.unlabel(file_ai.validate(raw, int(width or 0)), labels or {})}
    except file_ai.FileAIError as e:
        raise assistant.AssistantError(f"AI 가 정한 대응이 모자랍니다({e}) — 직접 골라 주세요.") from e


def file_convert(ctx, filename: str, data_b64: str, mapping: dict, remember: bool = True) -> dict:
    """대응표를 원본 전체에 적용 → 새 엑셀(_내부/업무비서/파일/). 결과 요약과 파일(화면이 내려받기 · 개인카드 넣기 · 대행사 조회에 쓴다)."""
    import base64
    import tempfile

    from kafa import assistant
    from kafa.screen import file_ai
    out_dir = _internal(ctx) / "업무비서" / "파일"
    with tempfile.TemporaryDirectory(prefix="kafa-asst-") as d:
        path = _table_file(filename, data_b64, d)
        try:
            got = file_ai.convert(path, mapping or {}, out_dir, config_dir=ctx.config_dir)
            sig = got.pop("sig")                       # 요약과 같은 머리줄 계산(검토 후속)
        except file_ai.FileAIError as e:
            raise assistant.AssistantError(str(e)) from e
    if remember:
        file_ai.remember(_internal(ctx), sig, got["mapping"])
    dest = got.pop("file")
    return {"ok": True, **got, "name": dest.name, "data": base64.b64encode(dest.read_bytes()).decode(), "sig": sig}


def file_forget(ctx, sig: str = "") -> dict:
    from kafa.screen import file_ai
    return {"ok": True, "removed": file_ai.forget(_internal(ctx), str(sig or "") or None)}


def confirm(ctx, pid: str, ok: bool) -> dict:
    """대화 기록의 제안에도 결과를 적어 둔다(창을 다시 그려도 보이게). 다시 묻기(recheck)는 끝이 아니라 새 글 · 등급으로 고치고,
    거절해 그만둔 카드(시간이 지남 · 대상이 없어짐)는 그 까닭을 적는다(다시 그려도 누를 단추가 없게)."""
    from kafa import assistant
    conv = _conv(ctx)

    def mark(**kw):
        for t in conv.turns:
            for p in t.get("proposals") or []:
                if p.get("id") == pid:
                    p.update(kw)
    try:
        r = assistant.confirm(ctx, conv, pid, ok)
    except assistant.AssistantError:
        sp = conv.proposals.get(str(pid))
        if sp is not None and sp.done:
            mark(done=sp.done, failed=True)     # 카드 안에 까닭으로 남는다(다시 그려도 누를 단추 없이)
        raise
    if r.get("recheck"):
        mark(text=r["text"], level=r["level"], verb=r.get("verb"), warn=r.get("warn", ""), yes=r.get("yes", ""))
    else:
        mark(done=r["message"])
    return r


def aliases(ctx) -> dict:
    """업무 비서가 기억한 이름(별칭 → 수임처, '수임처 아님') — 관리 › 설정에서 보고 지운다(이 PC 에만)."""
    from kafa import assistant
    return {"aliases": [{"word": k, "client": v} for k, v in sorted(assistant.load_aliases().items())],
            "not_clients": sorted(assistant.load_not_clients())}


def alias_remove(ctx, word: str) -> dict:
    """설정에서 기억을 지움 — 대화 칸의 그 낱말 '기억했습니다' 줄에 '(설정에서 지움)'을 붙인다(세 번째 써 보기: 대화는 '묻지 않습니다'인데 다시 물었다)."""
    from kafa import assistant
    whose = assistant.load_aliases().get(str(word or ""), "")   # 어느 수임처를 부르던 말인지 — 직접 하신 일 줄에(열한 번째 써 보기 낮음)
    assistant.remove_alias(word)
    # 이 대화의 가림 목록(retired)에서는 빼지 않는다 — 빼면 앞 대화의 그 낱말이 가리지 않은 채 AI 에게 다시 간다(검토 후속: 높음).
    # 그래서 이 대화에서는 계속 그 수임처로 읽고, '새 대화'부터 다시 묻는다 — 화면 글도 그렇게
    for t in _conv(ctx).turns:
        if t.get("memo") and f"'{word}'" in str(t.get("text") or ""):   # 따옴표째 맞춰 다른 낱말 속은 건드리지 않는다
            t["removed"] = True
    return {"ok": True, "client_of": whose, **aliases(ctx)}


def note(ctx, pid: str, text: str) -> dict:
    """화면에서 한 일(카드)의 결과 한 줄 — 대화에 남겨 다음 질문에서 비서가 안다. 카드에도 '끝남 — …'으로 적는다."""
    from kafa import assistant
    conv = _conv(ctx)
    r = assistant.add_note(ctx, conv, pid, text)
    if r.get("done"):
        for t in conv.turns:
            for p in t.get("proposals") or []:
                if p.get("id") == pid:
                    p["done"], p["failed"] = r["done"], bool(r.get("failed"))
    return r


def reset(ctx) -> dict:
    from kafa.assistant import Conversation
    ctx.assistant = Conversation()
    return {"ok": True}


def add_event(ctx, fields: dict) -> dict:
    from kafa import schedule
    from kafa.screen.actions import ActionError
    try:
        ev = schedule.add_event(_internal(ctx), date_=fields.get("date"), time_=fields.get("time") or "",
                                title=fields.get("title"), client=fields.get("client") or "", memo=fields.get("memo") or "")
    except schedule.ScheduleError as e:
        raise ActionError(str(e)) from e
    return {"ok": True, "event": ev, "phrase": schedule.event_phrase(ev)}


def update_event(ctx, id_: str, fields: dict) -> dict:
    from kafa import schedule
    from kafa.screen.actions import ActionError
    try:
        ev = schedule.update_event(_internal(ctx), id_, date_=fields.get("date"), time_=fields.get("time") or "",
                                   title=fields.get("title"), client=fields.get("client") or "")
    except schedule.ScheduleError as e:
        raise ActionError(str(e)) from e
    return {"ok": True, "event": ev, "phrase": schedule.event_phrase(ev)}


def add_run(ctx, fields: dict) -> dict:
    from kafa import schedule
    from kafa.screen.actions import ActionError
    when = ({"repeat": "monthly", "day": fields.get("day"), "time": fields.get("time"), "from": fields.get("from") or ""}
            if fields.get("repeat") == "monthly" else {"repeat": "once", "date": fields.get("date"), "time": fields.get("time")})
    try:
        run = schedule.add_run(_internal(ctx), kind=fields.get("kind"), when=when, clients=fields.get("clients") or [],
                               parts=fields.get("parts") or None)
    except schedule.ScheduleError as e:
        raise ActionError(str(e)) from e
    try:
        nxt = schedule.next_due(run, datetime.now())
    except (KeyError, TypeError, ValueError):
        nxt = None
    # 화면이 방금 넣은 줄을 칠하게(네 번째 확인) · 다음 때가 주말이면 알리게(세 번째 써 보기 낮음)
    return {"ok": True, "run": run, "text": schedule.describe_run(run), "phrase": schedule.run_phrase(run),
            "next": nxt.strftime("%Y-%m-%d %H:%M") if nxt else ""}


def update_run(ctx, id_: str, fields: dict) -> dict:
    """예약 고치기 — 넣기와 같은 칸(네 번째 써 보기 낮음)."""
    from kafa import schedule
    from kafa.screen.actions import ActionError
    when = ({"repeat": "monthly", "day": fields.get("day"), "time": fields.get("time"), "from": fields.get("from") or ""}
            if fields.get("repeat") == "monthly" else {"repeat": "once", "date": fields.get("date"), "time": fields.get("time")})
    try:
        run = schedule.edit_run(_internal(ctx), id_, kind=fields.get("kind"), when=when, clients=fields.get("clients") or [],
                                parts=fields.get("parts") or None)
    except schedule.ScheduleError as e:
        raise ActionError(str(e)) from e
    try:
        nxt = schedule.next_due(run, datetime.now())
    except (KeyError, TypeError, ValueError):
        nxt = None
    return {"ok": True, "run": run, "text": schedule.describe_run(run), "phrase": schedule.run_phrase(run),
            "next": nxt.strftime("%Y-%m-%d %H:%M") if nxt else ""}


def remove(ctx, kind: str, id_: str) -> dict:
    from kafa import schedule
    from kafa.screen.actions import ActionError
    try:
        if kind == "event":
            text = schedule.event_phrase(schedule.remove_event(_internal(ctx), id_))
        elif kind == "run":
            text = schedule.run_phrase(schedule.remove_run(_internal(ctx), id_))
        else:
            raise ActionError("지울 것을 골라 주세요.")
    except schedule.ScheduleError as e:
        raise ActionError(str(e)) from e
    return {"ok": True, "text": text}      # 무엇을 지웠는지 — 알림 · 직접 하신 일 기록(열 번째 써 보기 중간)


def toggle_run(ctx, id_: str, enabled: bool) -> dict:
    from kafa import schedule
    from kafa.screen.actions import ActionError
    try:
        schedule.update_run(_internal(ctx), id_, enabled=bool(enabled), pending="")
    except schedule.ScheduleError as e:
        raise ActionError(str(e)) from e
    return {"ok": True}


def run_now(ctx, id_: str) -> dict:
    """기다리는 예약(위하고 자동 받기 — 창이 닫혀 있어 못 한 것)을 지금 한다."""
    from kafa import schedule
    from kafa.screen.actions import ActionError
    from kafa.screen.scheduler import run_now as do
    run = next((r for r in schedule.load(_internal(ctx))["runs"] if r.get("id") == id_), None)
    if run is None:
        raise ActionError("그 예약을 찾지 못했습니다.")
    if run.get("kind") == "collect":
        try:
            schedule._need_automation(schedule.COLLECT_OFF_NOW)   # 자동화 창 꺼짐(기본)
        except schedule.ScheduleError as e:
            raise ActionError(str(e)) from e
    at = None
    if run.get("pending"):
        try:
            at = datetime.strptime(run["pending"], "%Y-%m-%d %H:%M")
        except ValueError:
            at = None
    try:
        return {"ok": True, "message": do(ctx, run, at=at)}
    except RuntimeError as e:
        raise ActionError(f"지금은 할 수 없습니다 — {e}") from e


def month_events(ctx, year: int, month: int) -> list[dict]:
    """달력 보기에 함께 보일 그 달 사무실 일정."""
    from kafa import schedule
    first = date(year, month, 1)
    last = (first.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    out = [{"id": e["id"], "date": e["date"], "time": e.get("time", ""), "title": e["title"],
            "client": e.get("client", "")} for e in schedule.events_between(_internal(ctx), first, last)]
    # 자동 실행 예약도 그 달 날짜에(다섯 번째 써 보기 — 달력에 예약이 보이지 않았다). 매달 n일은 그달에 그날이 없으면 말일
    import calendar as _cal
    for r in schedule.load(_internal(ctx)).get("runs") or []:
        if not r.get("enabled", True):
            continue
        w = r.get("when") or {}
        if w.get("repeat") == "once" and r.get("last_run"):
            continue                                   # 이미 돈 한 번 예약(검토 후속)
        made = str(r.get("created") or r.get("made") or "")[:7]
        if w.get("repeat") == "monthly" and re.fullmatch(r"\d{4}-\d{2}", made) and f"{year:04d}-{month:02d}" < made:
            continue                                   # 넣기 전 달에는 보이지 않게(검토 후속)
        try:
            if w.get("repeat") == "monthly":
                d = date(year, month, min(int(w.get("day") or 1), _cal.monthrange(year, month)[1]))
            elif w.get("repeat") == "once":
                d = date.fromisoformat(str(w.get("date"))[:10])
            else:
                continue
        except (TypeError, ValueError):
            continue
        if w.get("repeat") == "monthly":                 # 시작하는 날 앞의 차례는 돌지 않는다(next_due · last_due 와 같게 — 다섯 번째 써 보기 검토)
            start = schedule._from(w)                    # 그날 0시 — 그날의 차례는 돈다
            if start and d < start.date():
                continue
            # 넣은 때보다 앞선 차례(넣은 날 아침 9시 차례를 오후에 넣음)는 돌지 않는다 — due_runs 와 같게 다음 실행일부터 찍는다
            # (일곱 번째 써 보기 중간: 12월 26일 오후에 '매달 26일 09:00'을 넣으면 오늘 칸에 이미 돈 것처럼 찍혔다)
            made_at = str(r.get("created") or "")
            if made_at and schedule._stamp(schedule._at(d.isoformat(), str(w.get("time") or ""))) < made_at[:16] \
                    and not str(r.get("pending") or "").startswith(d.isoformat()):   # 고치며 남긴 '기다리는 차례'는 보인다
                continue
        if first <= d <= last:
            text = schedule.describe_run(r)
            what = text.split(" — ", 1)[1] if " — " in text else text
            out.append({"id": r.get("id"), "date": d.isoformat(), "time": str(w.get("time") or ""), "title": what, "client": "", "run": True})
    return out
