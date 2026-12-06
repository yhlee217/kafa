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
    assert _call(url + "/api/folder", {"client": "고객A"}) == (200, {"ok": True, "client": "고객A"})
    data = base64.b64encode(_xlsx_bytes(tmp_path, [_todo()])).decode()
    code, r = _call(url + "/api/upload", {"client": "고객A", "filename": "C:\\받은\\3월.xlsx", "data": data})
    assert code == 200 and r["file"] == "3월.xlsx"
    code, r = _call(url + "/api/upload", {"client": "고객A", "filename": "3월.xlsx", "data": data})
    assert r["file"] == "3월 (2).xlsx"                                         # 같은 이름은 번호를 붙인다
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
    q = json.loads((base / "2_클로드" / c["question_file"]).read_text(encoding="utf-8"))["questions"][0]
    assert "가나다인쇄소" not in json.dumps(q, ensure_ascii=False)               # 질문 파일엔 이름이 없다
    code, r = _call(url + "/api/claude-answer", {"text": "아무 말"})
    assert code == 400 and "답을 찾지 못했습니다" in r["error"]
    text = "답입니다\n```json\n" + json.dumps({"answers": [{"id": q["id"], "code": 826, "confidence": 0.9}]}) + "\n```"
    code, r = _call(url + "/api/claude-answer", {"text": text})
    assert code == 200 and r["answers"] == 1
    code, rep = _call(url + "/api/prepare", {})                                  # 처리하기가 답을 반영
    assert rep["ai_filled"] == 2 and rep["claude_notes"]
    code, fin = _call(url + "/api/finish", {})
    assert fin["ok"] and fin["uploads"] == 1
    code, up = _call(url + "/api/uploads")
    assert [(u["client"], u["name"]) for u in up["uploads"]] == [("고객A", "3월_upload.xls")]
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
    assert got["가나상사"]["registered"] and got["다라식당"]["profile"] == "개인 · 직원 없음"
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
