"""수임처 기본 정보 — 형식 정리 · 경고 · 주민번호 가림 · 이 PC 파일 · 삭제/이름 바꾸기와 함께 · 처리에는 안 쓰임. 합성 값만."""
import json
import threading
import urllib.parse
from pathlib import Path

from kafa import client_info as ci

RRN = "9001011234567"          # 가짜


def test_clean_formats_and_warns_without_blocking():
    v, warn = ci.clean({"bizno": "2222222227", "ceo_rrn": RRN, "corp_no": "1101111234567", "opened": "20200105",
                        "engaged": "수임", "tel": " 02  123 4567 ", "fax": ""})
    assert v["bizno"] == "222-22-22227" and v["ceo_rrn"] == "900101-1234567" and v["opened"] == "2020-01-05"
    assert v["tel"] == "02 123 4567" and "fax" not in v and v["corp_no"] == "110111-1234567"
    v, warn = ci.clean({"bizno": "123", "ceo_rrn": "12", "closed": "작년", "engaged": "모름"})
    assert v["bizno"] == "123" and len(warn) == 4                          # 저장은 하고 경고만
    assert ci.masked({"ceo_rrn": "900101-1234567"})["ceo_rrn"] == "900101-1******"


def _only_in_vendor_mask(root, module: str) -> None:
    """업무 비서(assistant.py)는 이 모듈을 가릴 이름 모으기(_vendors) 안에서만 쓴다 — 읽은 이름은 가리는 데만, 밖으로는 안 나간다."""
    import inspect
    from kafa import assistant
    src = (root / "assistant.py").read_text(encoding="utf-8")
    body = inspect.getsource(assistant._vendors)
    assert src.count(module) == body.count(module) > 0, module


def test_saved_on_this_pc_only_and_not_used_by_processing():
    ci.save("가나상사", {"bizno": "2222222227", "ceo_rrn": RRN})
    p = ci.info_path()
    assert p.name == "client_info.yaml" and "_home" in str(p) and ci.get("가나상사")["ceo_rrn"] == "900101-1234567"
    root = Path(__file__).resolve().parents[1] / "kafa"
    users = [f.relative_to(root).as_posix() for f in root.rglob("*.py")
             if "client_info" in f.read_text(encoding="utf-8") and f.name != "client_info.py"]
    # 화면만 — 처리 · 추천 · 클로드는 읽지 않는다. host_picks 는 보내기 전 가릴 이름(대표자 · 세무서 담당자)으로만(값을 보내지 않고 지운다)
    assert users and all(u.startswith("screen/") or u in ("assistant.py", "recommend/host_picks.py") for u in users), users
    _only_in_vendor_mask(root, "client_info")                             # 업무 비서는 대표자 이름을 '가리려고'만(보내지 않는다)
    assert ci.rename("가나상사", "가나상사(주)") and ci.get("가나상사") == {}
    gone = ci.remove("가나상사(주)")
    assert "ceo_rrn" not in gone and gone["bizno"] == "222-22-22227" and ci.load_all() == {}


def test_screen_basic_info_flow(tmp_path):
    from kafa.screen.server import make_server
    from tests.test_app import _call
    base = tmp_path / "kafa"
    srv = make_server(base, port=0, opener=lambda p: None)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}"
    q = urllib.parse.quote("가나상사")
    try:
        _call(url + "/api/client-add", {"client": "가나상사", "fields": {"client_type": "individual"}})
        code, form = _call(url + "/api/client-info?client=" + q)
        assert code == 200 and form["values"] == {} and len(form["fields"]) == len(ci.FIELDS)
        assert {f["group"] for f in form["fields"]} == {"사업자", "대표자", "연락처", "사업장", "세무서", "수임"}
        code, r = _call(url + "/api/client-info-save", {"client": "가나상사", "client_type": "corporate",
                         "fields": {"bizno": "2222222227", "ceo_rrn": RRN, "ceo": "홍길동", "engaged": "수임", "opened": "2020.01.05"}})
        assert code == 200 and r["warnings"] == [] and r["client_type"] == "corporate"
        assert r["info"]["ceo_rrn"] == "900101-1******" and RRN not in json.dumps(r)     # 상세에는 가려서
        code, form = _call(url + "/api/client-info?client=" + q)
        assert form["values"]["ceo_rrn"] == "900101-1234567"                             # 수정 창에서만 전부
        got = {c["name"]: c for c in _call(url + "/api/clients")[1]["clients"]}
        assert got["가나상사"]["bizno"] == "222-22-22227" and got["가나상사"]["engaged"] == "수임"
        code, r = _call(url + "/api/client-info-save", {"client": "가나상사", "fields": {"bizno": "1234567890"}})
        assert r["warnings"] and "맞지 않는 번호" in r["warnings"][0]
        assert _call(url + "/api/client-info-save", {"client": "없는곳", "fields": {}})[0] == 400
        code, r = _call(url + "/api/client-rename", {"client": "가나상사", "new": "가나상사(주)"})
        assert code == 200 and ci.get("가나상사(주)")["bizno"] == "123-45-67890"
        code, r = _call(url + "/api/remove-client", {"client": "가나상사(주)"})
        assert code == 200 and "기본 정보" in r["removed"][0] and ci.get("가나상사(주)") == {}
        trash = list((base / "_내부" / "휴지통" / "수임처묶음").glob("*/기록.yaml"))
        assert trash and "1234567" not in trash[0].read_text(encoding="utf-8")          # 주민번호는 휴지통에도 없다
    finally:
        srv.shutdown()
        srv.server_close()
