"""업무 비서 · 일정 · 자동 실행 예약 — 합성 자료만. CLI(Claude Code)는 부르지 않는다(runner 로 바꿔 끼운다)."""
from __future__ import annotations

import io
import json
import runpy
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from kafa import assistant, schedule
from kafa.assistant_mcp import Server, serve

MAKE_DEMO = runpy.run_path(str(Path(__file__).resolve().parents[1] / "tools" / "make_demo.py"))["make_demo"]


@pytest.fixture
def ctx(tmp_path):
    from kafa.screen.server import Ctx
    base = tmp_path / "kafa"
    MAKE_DEMO(base)
    return Ctx(base=base)


def _internal(ctx):
    return ctx.base / "_내부"


# ── 이름 가리기 ──

def test_names_mask_clients_vendors_numbers_but_keep_dates():
    n = assistant.Names(["가나상사", "(주)다온인쇄"], ["가상식당"])
    out = n.out("2026-12-18 10:00 가나상사 · 다온인쇄 미팅, 가상식당 결제, 사업자 123-45-67890, 카드 1234-5678-9012-3456, 기간 2026-12")
    assert "가나상사" not in out and "다온인쇄" not in out and "가상식당" not in out
    assert "123-45" not in out and "9012" not in out
    assert "2026-12-18 10:00" in out and "2026-12" in out
    assert n.back(out).startswith("2026-12-18 10:00 가나상사")
    assert n.back("수임처12") == "수임처12"                       # 모르는 번호는 그대로


# ── 일정 · 예약 ──

def test_events_add_move_remove(ctx):
    i = _internal(ctx)
    ev = schedule.add_event(i, date_="2026-12-18", time_="9:30", title="  가나상사  미팅 ", client="가나상사")
    assert ev["time"] == "09:30" and ev["title"] == "가나상사 미팅"
    schedule.move_event(i, ev["id"], date_="2026-12-21", time_="14:00")
    got = schedule.events_between(i, date(2026, 12, 1), date(2026, 12, 31))
    assert [(e["date"], e["time"]) for e in got] == [("2026-12-21", "14:00")]
    schedule.remove_event(i, ev["id"])
    assert schedule.load(i)["events"] == []
    with pytest.raises(schedule.ScheduleError):
        schedule.add_event(i, date_="12월 18일", title="x")


def test_monthly_run_due_once_per_month_and_catch_up(ctx):
    i = _internal(ctx)
    run = schedule.add_run(i, kind="prepare", when={"repeat": "monthly", "day": 16, "time": "09:00"},
                           now=datetime(2026, 12, 1, 8, 0))
    assert schedule.due_runs(i, datetime(2026, 12, 16, 8, 59)) == []
    due = schedule.due_runs(i, datetime(2026, 12, 16, 9, 0))
    assert len(due) == 1 and due[0][1] == datetime(2026, 12, 16, 9, 0) and not due[0][2]
    schedule.update_run(i, run["id"], last_due="2026-12-16 09:00")
    assert schedule.due_runs(i, datetime(2026, 12, 20)) == []
    # 프로그램이 꺼져 있다가 1월 17일에 켜짐 — 1월 16일 것을 따라잡는다
    assert schedule.due_runs(i, datetime(2027, 1, 17, 8))[0][1] == datetime(2027, 1, 16, 9, 0)
    # 너무 오래 꺼져 있었으면 건너뛴 것으로(stale)
    assert schedule.due_runs(i, datetime(2027, 1, 30))[0][2] is True
    assert schedule.next_due(schedule.load(i)["runs"][0], datetime(2026, 12, 20)) == datetime(2027, 1, 16, 9, 0)


def test_run_created_after_this_months_time_waits_for_next_month(ctx):
    i = _internal(ctx)
    schedule.add_run(i, kind="prepare", when={"repeat": "monthly", "day": 16, "time": "09:00"},
                     now=datetime(2026, 12, 16, 10, 0))
    assert schedule.due_runs(i, datetime(2026, 12, 16, 10, 1)) == []


def test_edit_run_changes_when_and_does_not_catch_up_past_times(ctx):
    """예약 고치기(네 번째 써 보기 낮음) — 고친 때부터 센다: 이번 달 이미 지난 날로 고쳐도 바로 돌지 않는다."""
    i = _internal(ctx)
    run = schedule.add_run(i, kind="prepare", when={"repeat": "monthly", "day": 28, "time": "09:00"},
                           now=datetime(2026, 12, 1, 8, 0))
    got = schedule.edit_run(i, run["id"], kind="prepare", when={"repeat": "monthly", "day": 10, "time": "10:30"},
                            clients=["가상상사"], now=datetime(2026, 12, 16, 9, 0))
    assert got["id"] == run["id"] and got["when"] == {"repeat": "monthly", "day": 10, "time": "10:30"} and got["clients"] == ["가상상사"]
    assert len(schedule.load(i)["runs"]) == 1
    assert schedule.due_runs(i, datetime(2026, 12, 16, 9, 1)) == []               # 12월 10일은 고치기 전 — 따라잡지 않는다
    assert schedule.due_runs(i, datetime(2027, 1, 10, 10, 30))[0][1] == datetime(2027, 1, 10, 10, 30)
    with pytest.raises(schedule.ScheduleError):
        schedule.edit_run(i, run["id"], kind="prepare", when={"repeat": "once", "date": "2020-01-01", "time": "09:00"})
    with pytest.raises(schedule.ScheduleError):
        schedule.edit_run(i, "없는예약", kind="prepare", when={"repeat": "monthly", "day": 1, "time": "09:00"})


def test_edit_fired_once_run_turns_it_back_on(ctx):
    """이미 돈 한 번 예약(꺼짐)을 앞날로 고치면 다시 켜져 그날 돈다(검토 후속: 고쳤다고 했지만 돌지 않았다)."""
    i = _internal(ctx)
    run = schedule.add_run(i, kind="prepare", when={"repeat": "once", "date": "2026-12-20", "time": "09:00"},
                           now=datetime(2026, 12, 1, 8, 0))
    schedule.update_run(i, run["id"], enabled=False, last_due="2026-12-20 09:00", last_run="2026-12-20 09:00")   # scheduler.run_now 가 한 것
    got = schedule.edit_run(i, run["id"], kind="prepare", when={"repeat": "once", "date": "2027-01-05", "time": "09:00"},
                            now=datetime(2026, 12, 25, 10, 0))
    assert got["enabled"] is True and got["last_due"] == "" and got["kept"] == ""
    assert schedule.next_due(got, datetime(2026, 12, 25, 10, 0)) == datetime(2027, 1, 5, 9, 0)
    assert [r["id"] for r, _at, _s in schedule.due_runs(i, datetime(2027, 1, 5, 9, 1))] == [run["id"]]


def test_edit_run_keeps_a_waiting_occurrence(ctx):
    """이번 차례가 기다리는 중(다른 작업 중)에 수임처만 고치면 그 차례는 그대로 돈다. 때를 이미 지난 때로 고쳐 그 달에 돌지 않게 되면
    '기다리는 예약'(pending)으로 남겨 '지금 하기'로 보이고 알린다 — 조용히 건너뛰지 않는다(검토 후속)."""
    i = _internal(ctx)
    run = schedule.add_run(i, kind="prepare", when={"repeat": "monthly", "day": 16, "time": "09:00"},
                           now=datetime(2026, 12, 1, 8, 0))
    schedule.update_run(i, run["id"], pending="2026-12-16 09:00", last_result="기다림 — 다른 작업이 진행 중")
    now = datetime(2026, 12, 16, 9, 20)
    got = schedule.edit_run(i, run["id"], kind="prepare", when={"repeat": "monthly", "day": 16, "time": "09:00"},
                            clients=["가상상사"], now=now)
    assert got["clients"] == ["가상상사"] and got["pending"] == "2026-12-16 09:00" and got["created"] == "2026-12-01 08:00"
    due = schedule.due_runs(i, datetime(2026, 12, 16, 9, 21))
    assert [(r["id"], at) for r, at, _s in due] == [(run["id"], datetime(2026, 12, 16, 9, 0))]   # 그 차례가 그대로 돈다
    # 기다리지 않았어도 이미 지난 이번 차례(아직 돌지 않음)는 수임처만 고칠 때 그대로
    run2 = schedule.add_run(i, kind="prepare", when={"repeat": "monthly", "day": 16, "time": "09:00"}, now=datetime(2026, 12, 1, 8, 0))
    schedule.edit_run(i, run2["id"], kind="prepare", when={"repeat": "monthly", "day": 16, "time": "09:00"}, clients=["나상사"], now=now)
    assert run2["id"] in [r["id"] for r, _at, _s in schedule.due_runs(i, datetime(2026, 12, 16, 9, 21))]
    # 때를 같은 날 뒤로(10:00) 옮기면 새 때에 돈다 — 따로 남기지 않는다
    got = schedule.edit_run(i, run["id"], kind="prepare", when={"repeat": "monthly", "day": 16, "time": "10:00"}, now=now)
    assert got["kept"] == "" and got["pending"] == ""
    assert run["id"] in [r["id"] for r, _at, _s in schedule.due_runs(i, datetime(2026, 12, 16, 10, 0))]
    # 이미 지난 때(15일)로 옮기면 이 달에는 돌지 않는다 — 기다리던 차례를 남기고 알린다
    schedule.update_run(i, run["id"], when={"repeat": "monthly", "day": 16, "time": "09:00"}, created="2026-12-01 08:00",
                        pending="2026-12-16 09:00")
    got = schedule.edit_run(i, run["id"], kind="prepare", when={"repeat": "monthly", "day": 15, "time": "09:00"}, now=now)
    assert got["kept"] == "2026-12-16 09:00" and got["pending"] == "2026-12-16 09:00" and "아직 하지 않았습니다" in got["last_result"]
    assert run["id"] not in [r["id"] for r, _at, _s in schedule.due_runs(i, datetime(2026, 12, 16, 9, 21))]   # 저절로 돌지는 않는다 — '지금 하기'로
    assert "kept" not in next(r for r in schedule.load(i)["runs"] if r["id"] == run["id"])


def test_once_run_rejects_past_and_validates(ctx):
    i = _internal(ctx)
    with pytest.raises(schedule.ScheduleError):
        schedule.add_run(i, kind="prepare", when={"repeat": "once", "date": "2020-01-01", "time": "09:00"})
    with pytest.raises(schedule.ScheduleError):
        schedule.add_run(i, kind="delete_all", when={"repeat": "monthly", "day": 1, "time": "09:00"})
    with pytest.raises(schedule.ScheduleError):
        schedule.add_run(i, kind="prepare", when={"repeat": "monthly", "day": 40, "time": "09:00"})


def test_scheduler_runs_prepare_and_holds_collect_when_window_closed(ctx):
    from kafa.screen import scheduler
    i = _internal(ctx)
    schedule.add_run(i, kind="prepare", when={"repeat": "monthly", "day": 16, "time": "09:00"}, now=datetime(2026, 12, 1))
    schedule.add_run(i, kind="collect", when={"repeat": "monthly", "day": 16, "time": "09:00"}, now=datetime(2026, 12, 1))
    done = scheduler.tick(ctx, datetime(2026, 12, 16, 9, 1))
    assert len(done) == 1 and "파일" in done[0]                     # 처리하기만 돌았다
    runs = {r["kind"]: r for r in schedule.load(i)["runs"]}
    assert runs["prepare"]["last_due"] == "2026-12-16 09:00" and runs["prepare"]["last_result"]
    assert runs["collect"]["pending"] == "2026-12-16 09:00"         # 창이 닫혀 있어 기다린다(홈 '지금 하기')
    assert scheduler.tick(ctx, datetime(2026, 12, 16, 9, 2)) == []  # 같은 때를 두 번 하지 않는다
    assert (ctx.base / "3_전표검토" / "전표검토.xlsx").exists()


def test_scheduler_waits_when_another_job_holds_the_lock(ctx):
    from kafa.screen import scheduler
    i = _internal(ctx)
    schedule.add_run(i, kind="prepare", when={"repeat": "monthly", "day": 16, "time": "09:00"}, now=datetime(2026, 12, 1))
    ctx.lock.acquire()
    try:
        assert scheduler.tick(ctx, datetime(2026, 12, 16, 9, 1)) == []
    finally:
        ctx.lock.release()
    assert schedule.load(i)["runs"][0]["pending"] == "2026-12-16 09:00"
    assert len(scheduler.tick(ctx, datetime(2026, 12, 16, 9, 2))) == 1


# ── MCP 서버(CLI 가 부르는 도구) ──

def _mcp(ctx, tmp_path, clients=("가나상사", "다온인쇄")):
    d = tmp_path / "ask"
    d.mkdir()
    (d / "names.json").write_text(json.dumps({"clients": list(clients), "vendors": []}), encoding="utf-8")
    return Server(ctx=ctx, ask_dir=d, ask_id="a1"), d


def test_mcp_protocol_lists_tools_and_masks_results(ctx, tmp_path):
    srv, d = _mcp(ctx, tmp_path)
    schedule.add_event(_internal(ctx), date_=(date.today() + timedelta(days=1)).isoformat(), title="가나상사 대표 미팅",
                       client="가나상사")
    lines = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
             {"jsonrpc": "2.0", "method": "notifications/initialized"},
             {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
             {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "list_schedule", "arguments": {}}}]
    out = io.StringIO()
    serve(io.StringIO("\n".join(json.dumps(x) for x in lines) + "\n"), out, srv)
    replies = [json.loads(x) for x in out.getvalue().splitlines()]
    assert [r["id"] for r in replies] == [1, 2, 3]                  # 알림에는 답하지 않는다
    assert replies[0]["result"]["protocolVersion"] == "2025-06-18"
    names = {t["name"] for t in replies[1]["result"]["tools"]}
    assert {"list_schedule", "office_status", "voucher_stats", "propose_add_event", "propose_add_run"} <= names
    text = replies[2]["result"]["content"][0]["text"]
    assert "가나상사" not in text and "수임처1 대표 미팅" in text


def test_mcp_proposal_is_written_not_applied(ctx, tmp_path):
    srv, d = _mcp(ctx, tmp_path)
    r = srv.call("propose_add_event", {"date": "2027-01-05", "time": "15:00", "title": "수임처2 부가세 상담", "client": "수임처2"})
    assert not r.get("isError")
    assert schedule.load(_internal(ctx))["events"] == []             # 아직 넣지 않았다
    p = json.loads((d / "a1.jsonl").read_text(encoding="utf-8"))
    assert p["args"]["client"] == "다온인쇄" and "다온인쇄 부가세 상담" in p["text"]
    bad = srv.call("propose_add_run", {"kind": "prepare", "repeat": "once", "date": "2020-01-01", "time": "09:00"})
    assert bad["isError"] and "지난" in bad["content"][0]["text"]


def test_voucher_stats_and_status_have_no_vendor_names(ctx, tmp_path):
    from kafa.desk import prepare
    prepare(ctx.base)
    srv, _ = _mcp(ctx, tmp_path)
    r = srv.call("office_status", {})
    assert not r.get("isError") and "가나상사" not in r["content"][0]["text"]


# ── 묻기(CLI 대신 runner) ──

def test_ask_masks_prompt_restores_names_and_collects_proposals(ctx, tmp_path):
    seen = {}

    def runner(system, prompt, names, ask_id):
        seen["prompt"], seen["system"] = prompt, system
        srv = Server(ctx=ctx, ask_dir=assistant._work_dir(ctx), ask_id=ask_id)
        srv.names = names
        srv.call("propose_add_event", {"date": "2027-01-05", "time": "15:00", "title": "수임처1 미팅", "client": "수임처1"})
        return {"result": "2027-01-05 15:00 수임처1 미팅을 넣을까요?\n출처: 부가가치세법 https://www.law.go.kr/x\n"
                          "출처: 다른곳 https://example.com/y", "is_error": False}
    conv = assistant.Conversation()
    r = assistant.ask(ctx, conv, "가나상사 1월 5일 3시 미팅 잡아줘 123-45-67890", runner=runner)
    assert "가나상사" not in seen["prompt"] and "123-45-67890" not in seen["prompt"] and "수임처1" in seen["prompt"]
    assert "law.go.kr" in seen["system"]
    assert r["text"].startswith("2027-01-05 15:00 가나상사 미팅") and "출처" not in r["text"]
    assert [s["url"] for s in r["sources"]] == ["https://www.law.go.kr/x"]   # 허용 사이트만
    assert len(r["proposals"]) == 1
    assistant.confirm(ctx, conv, r["proposals"][0]["id"])
    evs = schedule.load(_internal(ctx))["events"]
    assert [(e["date"], e["time"], e["title"], e["client"]) for e in evs] == [("2027-01-05", "15:00", "가나상사 미팅", "가나상사")]
    assert assistant.confirm(ctx, conv, r["proposals"][0]["id"])["already"]       # 두 번 눌러도 한 번만


def test_missing_cli_says_how_to_fix(ctx, monkeypatch):
    monkeypatch.setattr("shutil.which", lambda *_a, **_k: None)
    with pytest.raises(assistant.AssistantError, match="Claude Code"):
        assistant.ask(ctx, assistant.Conversation(), "안녕")


def test_cli_args_restrict_tools(ctx, monkeypatch):
    """CLI 는 웹 검색 · 웹 읽기(허용 사이트) · kafa 도구만, 허락 묻기 없이(dontAsk) — 파일 · 명령 도구는 없다."""
    import subprocess
    got = {}

    def fake_run(args, **kw):
        from pathlib import Path
        got["args"], got["kw"] = args, kw
        got["mcp"] = (Path(kw["cwd"]) / "mcp.json").read_text(encoding="utf-8")         # 질문 중에만 있는 질문 폴더
        got["names"] = (Path(kw["cwd"]) / "names.json").exists()
        got["cwd"] = Path(kw["cwd"])
        return subprocess.CompletedProcess(args, 0, stdout=json.dumps({"result": "네", "is_error": False}), stderr="")
    monkeypatch.setattr(assistant, "find_cli", lambda cfg: "claude")
    monkeypatch.setattr(subprocess, "run", fake_run)
    r = assistant.ask(ctx, assistant.Conversation(), "안녕")
    a = got["args"]
    assert r["text"] == "네"
    assert a[a.index("--tools") + 1] == "WebSearch,WebFetch"
    assert a[a.index("--permission-mode") + 1] == "dontAsk"
    assert "--strict-mcp-config" in a and "WebFetch(domain:law.go.kr)" in a and "mcp__kafa" in a
    assert got["kw"]["input"].endswith("지금 질문: 안녕")
    mcp = json.loads(got["mcp"])
    assert mcp["mcpServers"]["kafa"]["args"] == ["-m", "kafa.assistant_mcp"]
    assert got["names"] and not got["cwd"].exists()                              # 질문이 끝나면 폴더째(실명 목록 names.json 까지) 지운다


def test_panel_asks_for_login_when_cli_is_not_logged_in(ctx, monkeypatch):
    """Claude Code 가 있어도 로그인이 안 돼 있으면 칸을 잠그고 'Claude 로그인'을 보인다 — 누르면 auth login 을 띄운다."""
    import subprocess

    from kafa.screen import assistant_actions as asst
    assistant._LOGIN_OK.clear()
    assistant._LOGIN_NO.clear()
    monkeypatch.setattr(assistant, "find_cli", lambda cfg: "claude")
    status = {"loggedIn": False}
    monkeypatch.setattr(subprocess, "run", lambda args, **kw: subprocess.CompletedProcess(args, 0, stdout=json.dumps(status), stderr=""))
    st = asst.state(ctx)
    assert st["ready"] is False and st["need_login"] and "로그인" in st["why"]
    started = []
    monkeypatch.setattr(subprocess, "Popen", lambda args, **kw: started.append(args))
    asst.login(ctx)
    assert started == [["claude", "auth", "login", "--claudeai"]]
    status["loggedIn"] = True
    st = asst.state(ctx)
    assert st["ready"] is True and not st["need_login"]
    assistant._LOGIN_OK.clear()
    assistant._LOGIN_NO.clear()


def test_find_cli_looks_in_the_default_install_folder(tmp_path, monkeypatch):
    """설치 직후 kafa 의 PATH 에 없어도 공식 설치 위치(~/.local/bin)에서 찾는다 — 다시 켜지 않아도 되게."""
    monkeypatch.setattr("shutil.which", lambda *_a, **_k: None)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.delenv("APPDATA", raising=False)
    with pytest.raises(assistant.AssistantError):
        assistant.find_cli({"cli": ""})
    exe = tmp_path / ".local" / "bin" / "claude.exe"
    exe.parent.mkdir(parents=True)
    exe.write_text("")
    assert assistant.find_cli({"cli": ""}) == str(exe)


def test_failure_messages_say_what_to_do():
    assert "Git for Windows" in assistant.explain_failure("Claude Code on Windows requires git-bash (https://git-scm.com)")
    assert "로그인" in assistant.explain_failure("Invalid API key · Please run /login")
    assert "점검" in assistant.explain_failure("something odd happened")


def test_check_stops_at_the_first_broken_step(ctx, monkeypatch):
    from kafa.screen import assistant_actions as asst
    monkeypatch.setattr("shutil.which", lambda *_a, **_k: None)
    monkeypatch.setattr(assistant, "_default_cli_paths", lambda: [])
    r = asst.check(ctx)
    assert r["ok"] is False and [s["step"] for s in r["steps"]] == ["Claude Code 찾기"]


def test_slow_login_check_does_not_hold_the_home_screen(ctx, monkeypatch):
    """claude auth status 가 느려도(Windows 에서 1~2초) 홈은 기다리지 않는다 — '확인하는 중'으로 그리고 뒤에서 마저 확인."""
    import subprocess
    import threading
    import time

    from kafa.screen import assistant_actions as asst
    assistant._LOGIN_OK.clear()
    assistant._LOGIN_NO.clear()
    monkeypatch.setattr(assistant, "find_cli", lambda cfg: "claude")
    gate = threading.Event()

    def slow(args, **kw):
        gate.wait(5)
        return subprocess.CompletedProcess(args, 0, stdout=json.dumps({"loggedIn": True}), stderr="")
    monkeypatch.setattr(subprocess, "run", slow)
    t = time.perf_counter()
    st = asst.state(ctx)
    assert time.perf_counter() - t < 1.5
    assert st["checking"] and st["ready"] is False and "확인" in st["why"]
    gate.set()
    for _ in range(50):
        if asst.state(ctx)["ready"]:
            break
        time.sleep(0.05)
    assert asst.state(ctx)["ready"] is True
    assistant._LOGIN_OK.clear()


def test_login_check_that_cannot_tell_does_not_stay_checking(ctx, monkeypatch):
    """오래된 CLI · 시간 초과로 로그인을 알 수 없으면(login_status 가 True) '확인하는 중'에 머물지 않고 쓸 수 있게(2026-12-16 검토)."""
    import subprocess
    import time

    from kafa.screen import assistant_actions as asst
    assistant._LOGIN_OK.clear()
    assistant._LOGIN_NO.clear()
    monkeypatch.setattr(assistant, "find_cli", lambda cfg: "claude")

    def boom(args, **kw):
        raise subprocess.TimeoutExpired(args, 20)
    monkeypatch.setattr(subprocess, "run", boom)
    for _ in range(20):
        st = asst.state(ctx)
        if not st["checking"]:
            break
        time.sleep(0.05)
    assert st["ready"] is True and not st["checking"]
    assistant._LOGIN_OK.clear()


# ── 사진 넣기(이 PC 에서 글자 읽기 → 가린 글만) ──

def _fake_ocr(lines):
    from kafa.ocr import Result

    def read(path, config_dir=None):
        assert Path(path).name.startswith("photo")             # 원래 파일 이름(거래처 이름일 수 있다)은 쓰지 않는다
        return Result(lines=lines, engine="test", pages=1)
    return read


def test_photo_is_read_on_this_pc_and_only_masked_text_goes_with_the_question(ctx):
    import base64

    from kafa.screen import assistant_actions as asst
    ctx.ocr_reader = _fake_ocr(["가나상사 귀하", "사업자번호 123-45-67890", "2026-11-25 합계 55,000원", "카드 9410-1234-5678-1111"])
    got = asst.photo(ctx, "가나상사_영수증.jpg", base64.b64encode(b"\xff\xd8fake").decode())
    assert got["lines"] == 4 and "가나상사" not in got["text"] and "123-45-67890" not in got["text"]
    assert "1234-5678" not in got["text"] and "2026-11-25" in got["text"] and "수임처" in got["text"]
    seen = {}

    def runner(system, prompt, names, ask_id):
        seen["prompt"] = prompt
        return {"result": "수임처1 영수증입니다.", "is_error": False}
    ctx.assistant_runner = runner
    r = asst.ask(ctx, "", got["text"] + "\n가나상사 메모")                       # 질문 없이 사진만 · 담당자가 덧붙인 이름도 가린다
    assert "사진의 글자" in seen["prompt"] and "가나상사" not in seen["prompt"]
    assert r["text"] == "가나상사 영수증입니다."
    turn = ctx.assistant.turns[-2]["text"]
    assert "[사진 글자 5줄 함께 보냄]" in turn
    r = asst.ask(ctx, "다음 질문", "")
    assert "사진의 글자" not in seen["prompt"] and "<<<" not in seen["prompt"]      # 앞 대화엔 사진 글을 다시 싣지 않는다
    with pytest.raises(assistant.AssistantError):
        asst.photo(ctx, "메모.txt", base64.b64encode(b"x").decode())
    ctx.ocr_reader = _fake_ocr([])
    with pytest.raises(assistant.AssistantError) as e:
        asst.photo(ctx, "a.png", base64.b64encode(b"x").decode())
    assert "글자를 찾지 못했습니다" in str(e.value)


def test_photo_text_masks_unknown_shop_person_address_but_keeps_dates(ctx):
    """목록에 없는 상호 · 대표자 · 주소 · 전화도 가리고(칸 이름 · 주소 · 법인 표기로), 점 · 빗금 날짜와 초까지 있는 시각은 남긴다(검토)."""
    from kafa.ocr import fix_digits
    raw = ["상호: 새로운식당  대표자:홍길동", "서울특별시 강남구 테헤란로 123 2층", "주식회사 합성상사 사업자번호 123-45-67890",
           "거래일시 2026.12.17 14:23:05", "납부기한 2026/12/31 합계 55,000원", "TEL 02-123-4567", "이름이 같은 메뉴 김밥 3,000"]
    ctx.ocr_reader = lambda path, config_dir=None: __import__("kafa.ocr", fromlist=["Result"]).Result(
        lines=[fix_digits(x) for x in raw], engine="t", pages=1)
    got = assistant.photo_text(ctx, "photo.jpg", reader=ctx.ocr_reader)["text"]
    for leak in ("새로운식당", "홍길동", "테헤란로", "강남구", "합성상사", "67890", "4567"):
        assert leak not in got, leak
    assert "2026.12.17 14:23:05" in got and "2026.12.31" in got and "55,000" in got and "이름이 같은 메뉴" in got
    seen = {}

    def runner(system, prompt, names, ask_id):
        seen["prompt"] = prompt
        return {"result": "네", "is_error": False}
    ctx.assistant_runner = runner
    assistant.ask(ctx, assistant.Conversation(), "이거 뭐야", runner=runner, attach="상호 다른가게 대표 김철수\n부산시 해운대구 OO")
    assert "다른가게" not in seen["prompt"] and "김철수" not in seen["prompt"] and "해운대구" not in seen["prompt"]   # 고친 글도 다시 가린다
