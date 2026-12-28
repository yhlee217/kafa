"""kafa 프로그램 — 실행기(창 열기·이미 떠 있으면 다시 열기·창 닫히면 끄기)와 화면 안의 일. 합성 데이터만."""
import base64
import json
import threading
import time
import urllib.error
import urllib.request

import openpyxl
import pytest

from kafa.app import find_running, run, should_stop
from kafa.screen.server import make_server

_COLS = ["연도", "일자", "Code", "거래처", "구분", "품명", "공급가액", "세액", "비과세",
         "합계", "국세청", "업태", "종목", "유형", "차변계정", "대변계정", "관리",
         "전표상태", "사업자등록번호"]


def _xlsx_bytes(tmp_path, rows):
    p = tmp_path / "src.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(_COLS)
    for r in rows:
        ws.append(r)
    wb.save(p)
    return p.read_bytes()


def _todo(vendor="가나다인쇄소", day="03-15"):
    return ["2026", day, "A", vendor, "법인", "", 20000, 2000, 0, 22000, "공제", "제조", "인쇄",
            "카과", "", "", "", "미추천", "222-22-22227"]


@pytest.fixture
def app(tmp_path):
    opened = []
    b = tmp_path / "kafa"
    s = make_server(b, port=0, opener=opened.append)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield b, f"http://127.0.0.1:{s.server_address[1]}", opened, s
    s.shutdown()
    s.server_close()


def _call(url, body=None):
    req = urllib.request.Request(url, method="POST" if body is not None else "GET",
                                 data=json.dumps(body).encode() if body is not None else None)
    req.add_header("Content-Type", "application/json")
    req.add_header("X-Kafa", "1")
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


# ── 실행기 ──

def test_should_stop_after_window_closes_or_never_opens():
    assert not should_stop(100, 0, 95, idle=90)            # 신호가 이어진다
    assert should_stop(200, 0, 100, idle=90)               # 창을 닫아 끊겼다
    from kafa.app import IDLE_SECONDS, resumed_from_sleep
    assert IDLE_SECONDS >= 600                              # 절전 · 최소화로 신호가 늦어도 바로 꺼지지 않게
    assert resumed_from_sleep(1000, 100, 5) and not resumed_from_sleep(110, 100, 5)
    assert not should_stop(100, 0, 0, first=600)           # 아직 창이 뜨는 중
    assert should_stop(700, 0, 0, first=600)               # 창이 끝내 안 열렸다


def test_running_program_is_found_and_reopened(app):
    _, _, _, srv = app
    port = srv.server_address[1]
    assert find_running(port)["app"] == "kafa"
    opened = []
    assert run(port=port, opener=opened.append) == 0       # 새로 띄우지 않고 창만 연다
    assert opened == [f"http://127.0.0.1:{port}/"]


def test_nothing_on_a_closed_port():
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    assert find_running(port, timeout=0.3) is None


def test_program_stops_by_itself_when_no_window_pings(tmp_path):
    got = {}
    t0 = time.time()
    assert run(tmp_path / "kafa", port=0, window=False, idle=0.3, first=0.6,
               ready=lambda u: got.setdefault("url", u)) == 0
    assert got["url"].startswith("http://127.0.0.1:") and time.time() - t0 < 15
    assert (tmp_path / "kafa" / "_내부" / "kafa-app.log").exists()


# ── 화면 안의 일 ──

def test_home_intake_and_files(app, tmp_path):
    base, url, opened, _ = app
    code, ov = _call(url + "/api/overview")
    assert code == 200 and ov["clients"] == 0 and not ov["sheet"]
    assert _call(url + "/api/folder", {"client": "고객A"}) == (200, {"ok": True, "client": "고객A", "created": True, "renamed": False})
    assert _call(url + "/api/folder", {"client": "고객A"})[1]["created"] is False      # 이미 있으면 그렇다고
    data = base64.b64encode(_xlsx_bytes(tmp_path, [_todo()])).decode()
    code, r = _call(url + "/api/upload", {"client": "고객A", "filename": "C:\\받은\\3월.xlsx", "data": data})
    assert code == 200 and r["file"] == "3월.xlsx"
    code, r = _call(url + "/api/upload", {"client": "고객A", "filename": "3월.xlsx", "data": data})
    assert code == 200 and not r["ok"] and r["duplicate"]["found"] == [                # 같은 자료 — 넣기 전에 알린다
        {"kind": "waiting", "client": "고객A", "file": "3월.xlsx", "rows": 1}]
    assert not (base / "1_받은자료" / "고객A" / "3월 (2).xlsx").exists()
    code, r = _call(url + "/api/upload", {"client": "고객A", "filename": "3월.xlsx", "data": data, "force": True})
    assert r["file"] == "3월 (2).xlsx"                                         # 그래도 넣으면 같은 이름은 번호를 붙인다
    assert (base / "1_받은자료" / "고객A" / "3월.xlsx").exists()
    code, r = _call(url + "/api/upload", {"client": "고객A", "filename": "메모.txt", "data": data})
    assert code == 400 and "엑셀" in r["error"]
    code, r = _call(url + "/api/upload", {"client": "고객A", "filename": "a.xlsx", "data": "@@@"})
    assert code == 400
    code, r = _call(url + "/api/upload", {"client": "../밖", "filename": "a.xlsx", "data": data})
    assert not (base / "밖").exists() and not (base.parent / "밖").exists()   # 폴더 밖으로 못 나간다
    code, cl = _call(url + "/api/clients")
    a = next(c for c in cl["clients"] if c["name"] == "고객A")
    assert a["waiting"] == 2 and not a["registered"]
    code, f = _call(url + "/api/files?client=" + urllib.parse.quote("고객A"))
    assert [x["name"] for x in f["files"]] == ["3월 (2).xlsx", "3월.xlsx"]
    assert _call(url + "/api/remove-file", {"client": "고객A", "filename": "3월 (2).xlsx"})[0] == 200
    assert _call(url + "/api/remove-file", {"client": "고객A", "filename": "../../x.xlsx"})[0] == 400
    assert _call(url + "/api/open", {"what": "client", "client": "고객A"})[0] == 200
    assert _call(url + "/api/open", {"what": "uploads"})[0] == 200
    assert opened == [base / "1_받은자료" / "고객A", base / "4_업로드본"]
    assert _call(url + "/api/open", {"what": "C:\\Windows"})[0] == 400


def test_claude_answer_and_uploads_list(app, tmp_path):
    base, url, _, _ = app
    data = base64.b64encode(_xlsx_bytes(tmp_path, [_todo(), _todo(day="03-16")])).decode()
    _call(url + "/api/upload", {"client": "고객A", "filename": "3월.xlsx", "data": data})
    assert _call(url + "/api/prepare", {})[0] == 200
    code, c = _call(url + "/api/claude")
    assert code == 200 and c["questions"] == 1 and "판단" in c["prompt"]
    q = json.loads((base / "2_AI" / c["question_file"]).read_text(encoding="utf-8"))["questions"][0]
    assert "가나다인쇄소" not in json.dumps(q, ensure_ascii=False)               # 질문 파일엔 이름이 없다
    code, r = _call(url + "/api/claude-answer", {"text": "아무 말"})
    assert code == 400 and "답을 찾지 못했습니다" in r["error"]
    wrong = json.dumps({"answers": [{"id": "없는번호", "code": 826, "confidence": 0.9}]})
    code, r = _call(url + "/api/claude-answer", {"text": wrong})                  # 질문에 없는 번호만 — 넣지 않는다(네 번째 써 보기 중간)
    assert code == 400 and "맞는 답 0개" in r["error"]
    assert not [f for f in (base / "2_AI").iterdir() if f.name.startswith("AI_답_")]
    text = "답입니다\n```json\n" + json.dumps({"answers": [{"id": q["id"], "code": 826, "confidence": 0.9}]}) + "\n```"
    code, r = _call(url + "/api/claude-answer", {"text": text})
    assert code == 200 and r["answers"] == 1
    code, rep = _call(url + "/api/prepare", {})                                  # 처리하기가 답을 반영
    assert rep["ai_filled"] == 2 and rep["claude_notes"]
    code, fin = _call(url + "/api/finish", {})
    assert fin["ok"] and fin["uploads"] == 1
    code, up = _call(url + "/api/uploads")
    assert [(u["client"], u["name"]) for u in up["uploads"]] == [("고객A", "고객A_3월_upload.xls")]   # 이름 앞에 수임처(6차)
    u = up["uploads"][0]
    assert (u["rows"], u["blank"], u["marked"], u["display"]) == (2, 0, "", "고객A") and u["total"] > 0   # 건수 · 계정 빈 건 · 올림(6차)
    assert _call(url + "/api/progress-mark", {"client": "고객A", "period": u["period"], "on": True})[0] == 200
    code, up = _call(url + "/api/uploads")
    assert up["uploads"][0]["marked"]
    code, ov = _call(url + "/api/overview")
    assert ov["uploads"] == 1 and not ov["sheet"] and ov["waiting_files"] == 0


def test_survey_import_from_the_screen(app, tmp_path):
    import xlwt
    base, url, _, _ = app
    p = tmp_path / "조사표.xls"
    wb = xlwt.Workbook()
    ws = wb.add_sheet("수임처")
    for r, row in enumerate([["수임처 이름", "개인/법인", "직원 있나요?", "업종(선택)", "비고(선택)"],
                             ["가나상사", "법", "유", "", ""], ["다라식당", "개인", "무", "", ""]]):
        for c, v in enumerate(row):
            ws.write(r, c, v)
    wb.save(str(p))
    code, r = _call(url + "/api/import-survey", {"filename": "조사표.xls",
                                                 "data": base64.b64encode(p.read_bytes()).decode()})
    assert code == 200 and (r["clients"], r["corporate"], r["no_employees"]) == (2, 1, 1)
    assert (base / "1_받은자료" / "다라식당").is_dir()
    code, cl = _call(url + "/api/clients")
    got = {c["name"]: c for c in cl["clients"]}
    assert got["가나상사"]["registered"] and got["다라식당"]["profile"] == "개인사업자 · 직원 없음"
    code, r = _call(url + "/api/import-survey", {"filename": "a.pdf", "data": ""})
    assert code == 400


def test_ping_marks_the_window_alive(app):
    _, url, _, srv = app
    assert srv.kafa_ctx.last_ping == 0
    code, r = _call(url + "/api/ping")
    assert code == 200 and r["app"] == "kafa" and srv.kafa_ctx.last_ping > 0


def test_program_serves_its_own_font(app):
    """글꼴은 프로그램이 함께 준다(오프라인) — 정해진 woff2 만, 폴더 밖은 안 된다."""
    _, url, _, _ = app
    with urllib.request.urlopen(url + "/fonts/Pretendard-Regular.subset.woff2", timeout=10) as r:
        assert r.headers["Content-Type"] == "font/woff2" and r.read(4) == b"wOF2"
    for bad in ("/fonts/../app.html", "/fonts/OFL.txt", "/fonts/nope.woff2", "/fonts/..%2Fapp.html"):
        try:
            urllib.request.urlopen(url + bad, timeout=10)
            raise AssertionError(bad)
        except urllib.error.HTTPError as e:
            assert e.code == 404
    page = urllib.request.urlopen(url + "/", timeout=10).read().decode("utf-8")
    assert "/fonts/Pretendard-Regular.subset.woff2" in page and "fonts.googleapis" not in page


def test_wehago_link_opens_in_the_browser(app, tmp_path):
    """위하고 바로가기 — config/links.yaml 의 https 주소만 연다(로그인은 사람이)."""
    _, url, opened, _ = app
    code, ls = _call(url + "/api/links")
    assert code == 200 and ls["links"]["wehago"]["url"].startswith("https://") and "wehago" in ls["links"]["wehago"]["url"]
    code, r = _call(url + "/api/open-link", {"what": "wehago"})
    assert code == 200 and r["name"] == "위하고" and opened[-1] == ls["links"]["wehago"]["url"]
    assert _call(url + "/api/open-link", {"what": "file:///C:/Windows"})[0] == 400

    from types import SimpleNamespace

    from kafa.screen.actions import ActionError, open_link
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    (cfg / "links.yaml").write_text("links:\n  x: {이름: 엑스, 주소: 'http://example.com'}\n", encoding="utf-8")
    with pytest.raises(ActionError):                                           # https 가 아니면 안 연다
        open_link(SimpleNamespace(config_dir=str(cfg), opener=opened.append), "x")


def test_removing_things_goes_to_the_trash(app, tmp_path):
    """삭제 — 넣은 파일 · 답지 · 업로드본 · 수임처 · 대행사 조회 파일. 모두 _내부/휴지통 으로 옮긴다."""
    import xlwt
    base, url, _, srv = app
    trash = base / "_내부" / "휴지통"
    data = base64.b64encode(_xlsx_bytes(tmp_path, [_todo()])).decode()
    for n in ("3월.xlsx", "4월.xlsx", "5월.xlsx"):                          # 같은 자료 셋 — 겹침 경고는 넘기고 넣는다
        _call(url + "/api/upload", {"client": "고객A", "filename": n, "data": data, "force": True})
    assert _call(url + "/api/remove-file", {"client": "고객A", "filename": "3월.xlsx"})[0] == 200
    assert len(list((trash / "받은자료" / "고객A").glob("*_3월.xlsx"))) == 1
    code, r = _call(url + "/api/remove-all-files", {"client": "고객A"})
    assert code == 200 and r["removed"] == 2 and not list((base / "1_받은자료" / "고객A").glob("*.xlsx"))

    # 답지 버리기
    _call(url + "/api/upload", {"client": "고객A", "filename": "6월.xlsx", "data": data, "force": True})
    assert _call(url + "/api/prepare", {})[0] == 200
    assert (base / "3_전표검토" / "전표검토.xlsx").exists()
    assert _call(url + "/api/discard-sheet", {})[0] == 200
    assert not (base / "3_전표검토" / "전표검토.xlsx").exists() and list((trash / "전표검토").glob("*_전표검토.xlsx"))
    assert _call(url + "/api/discard-sheet", {})[0] == 400
    assert (base / "1_받은자료" / "고객A" / "6월.xlsx").exists()             # 넣은 파일은 그대로

    # 업로드본 지우기
    _call(url + "/api/prepare", {})
    assert _call(url + "/api/finish", {})[1]["ok"]
    code, up = _call(url + "/api/uploads")
    u = up["uploads"][0]
    assert _call(url + "/api/remove-upload", {"client": "..", "period": "..", "name": u["name"]})[0] == 400
    assert _call(url + "/api/remove-upload", {"client": u["client"], "period": u["period"], "name": "x.txt"})[0] == 400
    code, r = _call(url + "/api/remove-upload", u)
    assert code == 200 and r["removed"] >= 2                                   # .xls 와 검토 리포트를 같이
    assert _call(url + "/api/uploads")[1]["uploads"] == [] and not (base / "4_업로드본" / u["client"]).exists()
    assert list((trash / "업로드본" / u["client"] / u["period"]).glob("*_upload.xls"))

    # 수임처 지우기 — 조사표 속성 · 카드번호 · 빈 받은자료 폴더(처리 이력은 남긴다)
    p = tmp_path / "조사표.xls"
    wb = xlwt.Workbook()
    ws = wb.add_sheet("수임처")
    for i, row in enumerate([["수임처 이름", "개인/법인", "직원 있나요?"], ["가나상사", "법인", "유"], ["다라식당", "개인", "무"]]):
        for j, v in enumerate(row):
            ws.write(i, j, v)
    wb.save(str(p))
    _call(url + "/api/import-survey", {"filename": "조사표.xls", "data": base64.b64encode(p.read_bytes()).decode()})
    _call(url + "/api/card-add", {"client": "가나상사", "number": "9410000000001111", "label": ""})
    _call(url + "/api/upload", {"client": "가나상사", "filename": "7월.xlsx", "data": data, "force": True})
    (base / "1_받은자료" / "가나상사" / "Thumbs.db").write_bytes(b"x")         # Windows 숨은 파일
    code, r = _call(url + "/api/remove-client", {"client": "가나상사"})          # 넣은 파일이 있어도 폴더째 휴지통으로
    assert code == 200 and r["removed"] == ["조사표 속성", "카드번호", "받은자료 폴더(넣은 파일 1개)"]
    moved = list((trash / "수임처묶음").glob("*_가나상사"))                    # 한 번 지운 것 = 한 묶음
    assert moved and (moved[0] / "폴더" / "7월.xlsx").exists() and (moved[0] / "폴더" / "Thumbs.db").exists()
    names = [c["name"] for c in _call(url + "/api/clients")[1]["clients"]]
    assert "가나상사" not in names and "다라식당" in names
    kept = list((trash / "수임처묶음").glob("*/기록.yaml"))
    assert kept and "9410" not in kept[0].read_text(encoding="utf-8")         # 카드번호는 휴지통에도 남기지 않는다
    assert _call(url + "/api/remove-client", {"client": "없는곳"})[0] == 400

    # 대행사 조회 파일 지우기
    rows = [_todo(vendor="토스페이먼츠")]
    code, st = _call(url + "/api/pg-file-load", {"filename": "11월.xlsx", "data": base64.b64encode(_xlsx_bytes(tmp_path, rows)).decode()})
    assert code == 200 and st["file"] == "11월.xlsx"
    assert _call(url + "/api/pg-file-export", {})[0] == 200
    assert _call(url + "/api/pg-file-remove", {})[0] == 200
    assert _call(url + "/api/pg-file")[1]["file"] is None
    assert not list((base / "5_대행사조회").rglob("*.xlsx")) and len(list((trash / "대행사조회").glob("*.xlsx"))) == 2
    assert _call(url + "/api/pg-file-remove", {})[0] == 400
    assert _call(url + "/api/open", {"what": "trash"})[0] == 200


def test_client_management_screen(app):
    """수임처 관리 — 새 수임처 · 상세 · 속성 저장(식대 계정은 코드표로) · 같은 이름은 거절."""
    base, url, _, _ = app
    code, r = _call(url + "/api/client-add", {"client": "마바상회", "fields": {"client_type": "individual", "has_employees": False}})
    assert code == 200 and r["name"] == "마바상회" and r["client_type"] == "individual" and not r["has_employees"]
    assert (base / "1_받은자료" / "마바상회").is_dir()
    assert _call(url + "/api/client-add", {"client": "마바상회", "fields": {}})[0] == 400
    assert _call(url + "/api/client-add", {"client": "", "fields": {}})[0] == 400
    code, r = _call(url + "/api/client-save", {"client": "마바상회", "fields": {
        "client_type": "corporate", "has_employees": True, "note": "가족만 일함", "meal_account": "접대비",
        "cargo_vehicle": True, "restaurant": False}})
    assert code == 200 and r["client_type"] == "corporate" and r["note"] == "가족만 일함"
    assert "접대비" in r["meal_account"] and r["cargo_vehicle"] and not r["restaurant"]
    code, r = _call(url + "/api/client-save", {"client": "마바상회", "fields": {"meal_account": "없는계정xyz"}})
    assert code == 400 and "식대 계정" in r["error"]
    code, r = _call(url + "/api/client-save", {"client": "마바상회", "fields": {"client_type": "foreign"}})
    assert code == 400
    code, d = _call(url + "/api/client?client=" + urllib.parse.quote("마바상회"))
    assert code == 200 and d["registered"] and d["cards"] == [] and d["waiting"] == 0
    code, r = _call(url + "/api/client-save", {"client": "마바상회", "fields": {"meal_account": "", "cargo_vehicle": False}})
    assert r["meal_account"] == "" and not r["cargo_vehicle"]
    from kafa.config_loader import client_profile, load_clients
    load_clients.cache_clear()
    prof = client_profile("마바상회")
    assert prof["client_type"] == "corporate" and "meal_account" not in prof and "cargo_vehicle" not in prof
    got = {c["name"]: c for c in _call(url + "/api/clients")[1]["clients"]}
    assert got["마바상회"]["kind"] == "법인" and got["마바상회"]["employees"] == "있음"
    assert _call(url + "/api/client?client=" + urllib.parse.quote("없는곳"))[0] == 400
    assert _call(url + "/api/accounts")[0] == 200


def test_pg_file_survives_a_restart_and_can_still_be_removed(tmp_path):
    """대행사 조회 '파일로 한꺼번에' — 프로그램을 다시 켜도 넣은 파일이 보이고 지울 수 있다(조회 기록은 휴지통에)."""
    import json

    from kafa.desk import Paths
    from kafa.screen import actions as a
    from kafa.screen.server import Ctx
    base = tmp_path / "kafa"
    Paths(base).ensure()
    ctx = Ctx(base=base)
    a.pg_file_load(ctx, "11월.xlsx", base64.b64encode(_xlsx_bytes(tmp_path, [_todo(vendor="토스페이먼츠")])).decode(), "가나상사")
    sp = base / "_내부" / "pg_lookup.json"
    sp.write_text(json.dumps({"파일:11월.xlsx#2": {"status": "found"}, "다른#1": {}}, ensure_ascii=False), encoding="utf-8")
    again = Ctx(base=base)                                  # 다시 켰다 — 메모리에는 없다
    st = a.pg_file_state(again)
    assert st["file"] == "11월.xlsx" and st["client"] == "가나상사" and st["targets"]
    a.pg_file_remove(again)
    assert a.pg_file_state(Ctx(base=base))["file"] is None
    assert list(json.loads(sp.read_text(encoding="utf-8"))) == ["다른#1"]
    kept = list((base / "_내부" / "휴지통" / "대행사조회").glob("*.json"))
    assert kept and "파일:11월.xlsx#2" in kept[0].read_text(encoding="utf-8")
    # 휴지통에서 되살리면 화면에 다시 보이고(어느 수임처 파일인지 · 조회 기록까지) 기록 파일은 치운다
    it = next(x for x in a.trash_list(ctx)["items"] if x["name"] == "11월.xlsx")
    a.trash_restore(Ctx(base=base), it["id"])
    st = a.pg_file_state(Ctx(base=base))
    assert st["file"] == "11월.xlsx" and st["client"] == "가나상사"
    assert "파일:11월.xlsx#2" in json.loads(sp.read_text(encoding="utf-8"))
    assert not list((base / "_내부" / "휴지통" / "대행사조회").glob("*.json"))


# ── 알림 영역 아이콘 · 옛 코드로 떠 있을 때(2026-12-19 사용자) ──

class _FakeIcon:
    made = []

    def __init__(self, name, image, title, menu):
        self.name, self.title, self.menu, self.stopped, self.detached = name, title, menu, False, False
        _FakeIcon.made.append(self)

    def run_detached(self):
        self.detached = True

    def stop(self):
        self.stopped = True


def _loader():
    return (_FakeIcon, lambda *items: list(items),
            lambda text, fn, default=False: (text, fn, default), lambda path: object())


def test_tray_menu_open_restart_quit_and_falls_back_quietly():
    from kafa import tray
    calls = []
    t = tray.start(lambda: calls.append("open"), lambda: calls.append("restart"), lambda: calls.append("quit"), loader=_loader)
    icon = _FakeIcon.made[-1]
    assert icon.detached and "창을 닫아도" in icon.title
    assert [(text, default) for text, _, default in icon.menu] == [("kafa 열기", True), ("다시 시작", False), ("끝내기", False)]
    for _, fn, _ in icon.menu:
        fn()
    assert calls == ["open", "restart", "quit"]
    t.stop()
    assert icon.stopped
    assert tray.start(lambda: None, lambda: None, lambda: None, platform="linux") is None      # Windows 가 아니면 예전처럼
    def broken():
        raise ImportError("pystray")
    assert tray.start(lambda: None, lambda: None, lambda: None, loader=broken) is None        # 못 띄우면 예전처럼


def test_with_a_tray_icon_closing_the_window_keeps_running_until_quit(tmp_path):
    """아이콘이 있으면 창 신호가 없어도 꺼지지 않고, 아이콘 › 끝내기로 끈다(아이콘도 내린다). 하던 일이 있으면 끄지 않고 알리기만."""
    held = {}

    def tray(open_window, restart, quit_app):
        held["quit"], held["restart"] = quit_app, restart
        held["icon"] = _FakeIcon("kafa", None, "", [])
        held["icon"].notes = []
        held["icon"].notify = lambda m, t: held["icon"].notes.append(t)
        return held["icon"]
    got = {}
    out = {}
    th = threading.Thread(target=lambda: out.setdefault("rc", run(tmp_path / "kafa", port=0, window=False, idle=0.2, first=0.3,
                                                                    update=False, tray=tray, ready=lambda u: got.setdefault("url", u))))
    th.start()
    time.sleep(2.0)                                                          # 창 신호 기다림(0.3초)을 한참 넘겨도
    port = int(got["url"].rsplit(":", 1)[1].strip("/"))
    assert th.is_alive() and find_running(port)["app"] == "kafa"
    code, r = _call(f"http://127.0.0.1:{port}/api/app")
    assert r["tray"] is True
    from kafa.screen import actions as a                                       # 하던 일이 있는 것처럼
    real = a.busy_reason
    a.busy_reason = lambda ctx: "처리하기 · 업로드본 만들기 같은 작업이 진행 중입니다"
    try:
        held["quit"]()
        held["restart"]()
        time.sleep(0.5)
        assert th.is_alive() and held["icon"].notes == ["kafa 끝내기", "kafa 다시 시작"]   # 작업 중 — 끊지 않고 알리기만
    finally:
        a.busy_reason = real
    held["quit"]()
    th.join(10)
    assert not th.is_alive() and out["rc"] == 0 and held["icon"].stopped


def test_missing_address_on_stale_code_asks_the_screen_to_restart(app):
    """화면(app.html)은 디스크에서 읽어 새것인데 프로그램이 옛 코드면 새 주소를 모른다 — '없는 주소' 대신 다시 시작하라고(stale)."""
    _, url, _, srv = app
    assert _call(url + "/api/nope") == (404, {"error": "없는 주소입니다."})
    srv.kafa_ctx.code_version = {"commit": "0000000"}                      # 켜질 때의 커밋이 디스크와 다르다
    from kafa.update import version
    if not version().get("commit"):
        pytest.skip("git 설치가 아님")
    code, r = _call(url + "/api/nope")
    assert code == 404 and r["stale"] and "다시 시작합니다" in r["error"]
    code, r = _call(url + "/api/nope", {})
    assert code == 404 and r["stale"]


def test_relaunch_restarts_a_program_running_old_code(app, monkeypatch):
    """바탕화면 아이콘을 다시 눌렀는데 떠 있는 것이 옛 코드면(업데이트 · git 으로 바꾼 뒤) 창만 열지 않고 다시 시작시킨다."""
    import kafa.app as kapp
    _, _, _, srv = app
    port = srv.server_address[1]
    from kafa.update import version
    disk = version().get("commit")
    if not disk:
        pytest.skip("git 설치가 아님")
    asked = []
    monkeypatch.setattr(kapp, "restart_running", lambda p, want: asked.append((p, want)) or True)
    srv.kafa_ctx.code_version = {"commit": disk}
    assert find_running(port)["commit"] == disk
    run(port=port, opener=lambda u: None)
    assert asked == []                                                       # 같은 코드면 창만
    srv.kafa_ctx.code_version = {"commit": "0000000"}
    run(port=port, opener=lambda u: None)
    assert asked == [(port, disk)]


def test_restart_is_refused_while_work_runs(app):
    _, url, _, srv = app
    srv.kafa_ctx.restart = lambda: (_ for _ in ()).throw(AssertionError("다시 시작하면 안 됨"))
    srv.kafa_ctx.lock.acquire()
    try:
        code, r = _call(url + "/api/restart", {})
        assert code == 400 and "끝난 뒤" in r["error"]
    finally:
        srv.kafa_ctx.lock.release()


def test_second_launch_on_a_taken_port_opens_the_first_instead_of_another(app, monkeypatch):
    """업데이트를 받는 사이 다른 kafa 가 먼저 그 포트를 잡았으면 둘째는 뜨지 않고 그 창만 연다(아이콘이 둘 남지 않게)."""
    import kafa.app as kapp
    _, _, _, srv = app
    port = srv.server_address[1]
    seen = iter([None, None])                                                # 처음 두 번은 '없음'(경쟁) — 그 뒤엔 진짜로 묻는다
    real = kapp.find_running
    monkeypatch.setattr(kapp, "find_running", lambda p, timeout=1.0: next(seen, "real") and real(p, timeout))
    opened, made = [], []

    class Up:
        @staticmethod
        def apply():
            from kafa.update import UpdateInfo
            return UpdateInfo()

        @staticmethod
        def record(base, info):
            pass
    assert run(port=port, opener=opened.append, updater=Up, tray=lambda *a: made.append(1)) == 0
    assert opened == [f"http://127.0.0.1:{port}/"] and made == []


def test_failed_dependency_install_is_retried_next_time(tmp_path):
    from kafa import update
    root = tmp_path / "r"
    (root / ".git").mkdir(parents=True)
    update._pending_file(root).write_text('["pystray>=0.19"]', encoding="utf-8")
    calls = []

    def bad(pk):
        calls.append(pk)
        raise OSError("오프라인")
    update._retry_pending(root, bad)
    assert update._pending_file(root).exists()                               # 또 실패 — 남겨 둔다
    update._retry_pending(root, lambda pk: calls.append(pk))
    assert not update._pending_file(root).exists() and calls == [["pystray>=0.19"], ["pystray>=0.19"]]


def test_pg_file_list_and_reopen(tmp_path):
    """'파일로 한꺼번에' — 앞에 넣은 파일이 목록에 남고 눌러서 다시 연다(두 번째 써 보기: 앞 파일을 다시 볼 길이 없었다)."""
    from kafa.desk import Paths
    from kafa.screen import actions as a
    from kafa.screen.server import Ctx
    base = tmp_path / "kafa"
    Paths(base).ensure()
    ctx = Ctx(base=base)
    a.pg_file_load(ctx, "다온 11월.xlsx", base64.b64encode(_xlsx_bytes(tmp_path, [_todo(vendor="토스페이먼츠")])).decode())
    st = a.pg_file_load(ctx, "가나 11월.xlsx", base64.b64encode(_xlsx_bytes(tmp_path, [_todo(vendor="토스페이먼츠", day="03-16")])).decode())
    assert st["file"] == "가나 11월.xlsx" and {x["name"] for x in st["files"]} == {"다온 11월.xlsx", "가나 11월.xlsx"}
    st = a.pg_file_reopen(ctx, "다온 11월.xlsx")
    assert st["file"] == "다온 11월.xlsx" and st["targets"]
    assert len(list((base / "5_대행사조회" / "받은파일").iterdir())) == 2              # 다시 열어도 사본이 늘지 않는다
    with pytest.raises(a.ActionError):
        a.pg_file_reopen(ctx, "../없는.xlsx")
