"""답지 화면(로컬 브라우저 프로그램) — 서버 API 왕복. 합성 데이터만."""
import json
import threading
import urllib.error
import urllib.request

import openpyxl
import pytest

from kafa.desk import Paths, read_sheet
from kafa.screen.server import make_server

_COLS = ["연도", "일자", "Code", "거래처", "구분", "품명", "공급가액", "세액", "비과세",
         "합계", "국세청", "업태", "종목", "유형", "차변계정", "대변계정", "관리",
         "전표상태", "사업자등록번호"]


def _xlsx(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(_COLS)
    for r in rows:
        ws.append(r)
    wb.save(path)


def _todo(vendor, bizno, 업태, 종목, 일자, 합계):
    return ["2026", 일자, "A", vendor, "법인", "", 합계 - 합계 // 11, 합계 // 11, 0, 합계,
            "공제", 업태, 종목, "카과", "", "", "", "미추천", bizno]


@pytest.fixture
def srv(tmp_path):
    b = tmp_path / "kafa"
    Paths(b).ensure()
    _xlsx(b / "1_받은자료" / "고객A" / "3월.xlsx",
          [_todo("가나다인쇄소", "222-22-22227", "제조", "인쇄", "03-15", 22000),
           _todo("라마바약국", "333-33-33336", "보건", "약국", "03-20", 5500)])
    s = make_server(b, port=0)
    t = threading.Thread(target=s.serve_forever, daemon=True)
    t.start()
    yield b, f"http://127.0.0.1:{s.server_address[1]}"
    s.shutdown()
    s.server_close()


def _call(url, body=None, *, guard=True, host=None):
    req = urllib.request.Request(url, method="POST" if body is not None else "GET",
                                 data=json.dumps(body).encode() if body is not None else None)
    req.add_header("Content-Type", "application/json")
    if guard:
        req.add_header("X-Kafa", "1")
    if host:
        req.add_header("Host", host)
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, json.loads(r.read() or b"{}") if "json" in r.headers.get("Content-Type", "") \
                else r.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def test_page_and_empty_state(srv):
    _, url = srv
    code, page = _call(url + "/")
    assert code == 200 and "전표 검토" in page and "X-Kafa" in page
    code, st = _call(url + "/api/state")
    assert code == 200 and st["sheet"] is None and st["rows"] == []


def test_prepare_edit_save_and_finish(srv):
    base, url = srv
    code, rep = _call(url + "/api/prepare", {})
    assert code == 200 and rep["rows"] == 2 and rep["unresolved"] == 2
    code, st = _call(url + "/api/state")
    assert code == 200 and st["has_type"] and len(st["rows"]) == 2 and st["accounts"]
    assert st["clients"] == [{"name": "고객A", "rows": 2, "left": 2, "profile": st["clients"][0]["profile"]}]
    rows = {r["vendor"]: r for r in st["rows"]}
    p, ph = rows["가나다인쇄소"], rows["라마바약국"]
    assert p["source"] == "없음" and p["type_suggested"] == "카과"

    code, res = _call(url + "/api/save", {"changes": [
        {"file": p["file"], "row": p["row"], "chosen": "도서인쇄비", "type_chosen": "일반"},
        {"file": ph["file"], "row": ph["row"], "exclude": True, "memo": "업무무관"}]})
    assert code == 200 and res["saved"] == 2
    assert res["names"] == {f"{p['file']}#{p['row']}": "(판)도서인쇄비"}          # 이름 일부로 적은 것은 정식 이름을 돌려준다(세 번째 써 보기 중간)
    got = {r["file"] + str(r["row"]): r for r in read_sheet(base / "3_전표검토" / "전표검토.xlsx")}
    a, b = got[p["file"] + str(p["row"])], got[ph["file"] + str(ph["row"])]
    assert a["chosen"] == "(판)도서인쇄비" and a["type_chosen"] == "일반"      # 이름 일부도 정식 이름으로
    assert b["exclude"] == "예" and b["memo"] == "업무무관"
    ws = openpyxl.load_workbook(base / "3_전표검토" / "전표검토.xlsx")["전표검토"]
    assert ws.data_validations.dataValidation                                    # 엑셀 목록은 그대로

    code, fin = _call(url + "/api/finish", {})
    assert code == 200 and fin["ok"] and fin["answered"] == 1 and fin["excluded"] == 1
    assert fin["outcomes"][0]["written"] == 1 and fin["uploads"] == 1
    _, st = _call(url + "/api/state")
    assert st["sheet"] is None                                                   # 답지는 보관함으로


def test_wrong_values_are_refused_and_nothing_is_written(srv):
    base, url = srv
    _call(url + "/api/prepare", {})
    _, st = _call(url + "/api/state")
    r = st["rows"][0]
    before = (base / "3_전표검토" / "전표검토.xlsx").read_bytes()
    code, res = _call(url + "/api/save", {"changes": [
        {"file": r["file"], "row": r["row"], "chosen": "촬영비"},
        {"file": r["file"], "row": r["row"], "type_chosen": "공제"}]})
    assert code == 400 and not res["ok"] and len(res["errors"]) == 2
    assert "촬영비" in res["errors"][0]["message"]
    assert (base / "3_전표검토" / "전표검토.xlsx").read_bytes() == before


def test_wrong_account_shows_on_open_and_finish_points_at_the_row(srv):
    """엑셀에서 대변 쪽 계정(262)을 적어 넣었다 — 화면을 열 때부터 그 건을 짚고, 업로드본 만들기는 그 행을 돌려준다."""
    base, url = srv
    _call(url + "/api/prepare", {})
    path = base / "3_전표검토" / "전표검토.xlsx"
    wb = openpyxl.load_workbook(path)
    ws = wb["전표검토"]
    head = [c.value for c in ws[1]]
    ws.cell(2, head.index("확정 계정") + 1).value = "262"
    wb.save(path)
    _, st = _call(url + "/api/state")
    bad = [r for r in st["rows"] if r.get("problem")]
    assert len(bad) == 1 and bad[0]["problem"]["field"] == "chosen" and "대변 쪽 계정" in bad[0]["problem"]["message"]
    code, fin = _call(url + "/api/finish", {})
    assert code == 400 and not fin["ok"] and [e["key"] for e in fin["errors"]] == [bad[0]["key"]]
    assert path.exists()                                                          # 만들지 않았다


def test_source_tells_wehago_filled_rows_from_recommendations(tmp_path):
    """확인 표시로 올라온 위하고 분류 건은 '위하고'(확신 없음), 추정한 건은 '이력' · '클로드', 계정이 없으면 '없음'."""
    from kafa.desk import Paths, prepare
    from kafa.screen.server import sheet_state, Ctx
    b = tmp_path / "kafa"
    Paths(b).ensure()
    xlsx = b / "1_받은자료" / "고객A" / "3월.xlsx"
    xlsx.parent.mkdir(parents=True)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["연도", "일자", "Code", "거래처", "구분", "품명", "공급가액", "세액", "비과세", "합계", "국세청", "업태",
               "종목", "유형", "차변계정", "대변계정", "관리", "전표상태", "사업자등록번호"])
    ws.append(["2026", "03-01", "A", "토스페이먼츠(주)", "법인", "", 10000, 1000, 0, 11000, "공제", "서비스", "전자결제",
               "카과", "(판)소모품비", "", "", "", "111-11-11119"])                    # 위하고가 채웠는데 결제대행사
    ws.append(["2026", "03-02", "A", "가나다인쇄소", "법인", "", 20000, 2000, 0, 22000, "공제", "제조", "인쇄",
               "카과", "", "", "", "미추천", "222-22-22227"])                          # 추천 없음
    wb.save(xlsx)
    prepare(b)
    st = sheet_state(Ctx(base=b))
    rows = {r["vendor"]: r for r in st["rows"]}
    t = rows["토스페이먼츠(주)"]
    assert t["source"] == "위하고" and t["conf"] == "" and t["suggested"] == "(판)소모품비"
    assert t["basis"].startswith("위하고가 채운 계정") and "확인:" in t["basis"]
    assert rows["가나다인쇄소"]["source"] == "없음"
    assert all(isinstance(r["sheet_row"], int) and r["sheet_row"] >= 2 for r in st["rows"])


def test_source_tells_confirmed_from_automatic_wehago_rows(tmp_path):
    """위하고가 채운 계정이라도 전표상태가 '전표확정'이면 담당자가 확정한 값 — '확정'으로 따로, '확정가능'은 '위하고'(자동)."""
    from kafa.desk import Paths, prepare
    from kafa.screen.server import sheet_state, Ctx
    b = tmp_path / "kafa"
    Paths(b).ensure()
    xlsx = b / "1_받은자료" / "고객A" / "3월.xlsx"
    xlsx.parent.mkdir(parents=True)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["연도", "일자", "Code", "거래처", "구분", "품명", "공급가액", "세액", "비과세", "합계", "국세청", "업태",
               "종목", "유형", "차변계정", "대변계정", "관리", "전표상태", "사업자등록번호"])
    ws.append(["2026", "03-01", "A", "토스페이먼츠(주)", "법인", "", 10000, 1000, 0, 11000, "공제", "서비스", "전자결제",
               "카과", "(판)소모품비", "", "", "전표확정", "111-11-11119"])
    ws.append(["2026", "03-02", "A", "(주)케이지이니시스", "법인", "", 20000, 2000, 0, 22000, "공제", "서비스", "전자결제",
               "카과", "(판)도서인쇄비", "", "", "확정가능", "222-22-22227"])
    wb.save(xlsx)
    assert prepare(b).reference == 1
    rows = {r["vendor"]: r for r in sheet_state(Ctx(base=b))["rows"]}
    # 이미 전표확정한 건은 참고로만 읽어 전표 검토에 올리지 않는다(confirm_source.reference_confirmed) — 확인 표시(결제대행사)가 있어도
    assert "토스페이먼츠(주)" not in rows
    assert rows["(주)케이지이니시스"]["source"] == "위하고"


def test_old_sheet_without_marker_is_read_as_wehago_when_there_is_no_confidence():
    from kafa.screen.server import _source_of
    assert _source_of("확인: 결제대행사", "(판)소모품비", "") == "위하고"
    assert _source_of("거래처 이력 3건", "(판)소모품비", "80%") == "이력"
    assert _source_of("AI(Claude) 추정: 인쇄 업종", "(판)도서인쇄비", "70%") == "클로드"
    assert _source_of("규칙으로 정한 계정: 교통", "(판)여비교통비", "") == "규칙"
    assert _source_of("위하고에서 전표확정한 계정 / 확인: 결제대행사", "(판)소모품비", "") == "확정"
    assert _source_of("추천 없음", "", "") == "없음"


def test_requests_from_other_sites_are_refused(srv):
    _, url = srv
    code, _ = _call(url + "/api/prepare", {}, guard=False)
    assert code == 403
    code, _ = _call(url + "/api/state", host="evil.example")
    assert code == 403
