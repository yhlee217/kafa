"""위하고 수임처관리 → kafa 수임처 기본 정보 가져오기(kafa/screen/wehago_clients.py). 합성 값만."""
import base64
import json

import pytest

from kafa import client_info as ci
from kafa.screen import wehago_clients as wc

RRN = "9001011234567"          # 가짜


def _rec(name, bizno, *, kind="법인", engaged="수임", extra=None, item=None):
    labels = {"사업자등록번호": bizno, "대표자명": "가대표", "주민등록번호": RRN, "사업장주소": "가상시 가상로 1",
              "수임여부": engaged, "회사구분": kind, "업태": "도소매", "특이칸": "아무값"}
    labels.update(extra or {})
    return {"item": item if item is not None else f"{name}  {bizno}", "labels": labels}


def _data(*recs, expected=None, stopped=False):
    return {"source": wc.SOURCE, "version": 1, "expected": expected or len(recs), "read": len(recs),
            "stopped": stopped, "records": list(recs)}


def test_parse_rejects_other_files():
    with pytest.raises(wc.ImportError_):
        wc.parse(b"not json")
    with pytest.raises(wc.ImportError_):
        wc.parse(json.dumps({"records": []}).encode())
    assert wc.parse(json.dumps(_data()).encode())["records"] == []


def test_plan_matches_by_bizno_then_name():
    known = {"가상상사 본점": "222-22-22227", "가상인쇄": "", "다른곳": ""}
    p = wc.plan(_data(_rec("가상상사", "2222222227"),
                      _rec("(주)가상인쇄", "1111111119", item=""),          # 이름 칸이 없으면 목록 줄 → 여기선 비어 있다
                      _rec("새가게", "3333333336", kind="개인", engaged="해지"),
                      _rec("", "4444444445", item="   "),
                      ), known)
    by = {e.wehago_name: e for e in p.entries}
    assert p.unnamed == 2                                       # 이름 칸 · 목록 줄 둘 다 없으면 못 쓴다
    assert by["가상상사"].match == "가상상사 본점" and by["가상상사"].how == "사업자번호"
    assert by["새가게"].match == "" and by["새가게"].closed and by["새가게"].kind == "individual"
    f = by["가상상사"].fields
    assert f["bizno"] == "222-22-22227" and f["ceo_rrn"] == "900101-1234567" and f["engaged"] == "수임"
    assert f["biz_addr"] == "가상시 가상로 1" and f["ceo"] == "가대표" and f["biz_type"] == "도소매"
    assert p.unused_labels == {"특이칸": 2}
    s = wc.summary(p)
    assert "900101" not in json.dumps(s, ensure_ascii=False) and "222-22" not in json.dumps(s, ensure_ascii=False)


def test_plan_name_from_label_and_corp_marks():
    p = wc.plan(_data(_rec("x", "1111111119", extra={"수임기업명": "(주)가상인쇄"}, item="코드 0001")), {"가상인쇄": ""})
    assert p.entries[0].wehago_name == "(주)가상인쇄" and p.entries[0].match == "가상인쇄" and p.entries[0].how == "이름"


def test_import_fills_info_adds_new_and_keeps_client_type(tmp_path):
    from kafa.desk import Paths
    from kafa.screen import actions as a
    from kafa.screen.server import Ctx
    base = tmp_path / "kafa"
    Paths(base).ensure()
    ctx = Ctx(base=base)
    a.client_save(ctx, "가상상사", {"client_type": "individual"}, new=True)      # 이미 개인으로 정함 → 바꾸지 않고 알림
    a.client_save(ctx, "가상인쇄", {}, new=True)
    ci.save("가상상사", {"tel": "02-111-1111", "bizno": "2222222227"})
    data = _data(_rec("가상상사", "2222222227", extra={"전화번호": ""}),
                 _rec("가상인쇄", "1111111119"),
                 _rec("새가게", "3333333336", kind="개인"),
                 _rec("닫은가게", "4444444445", engaged="해지"))
    b64 = base64.b64encode(json.dumps(data, ensure_ascii=False).encode()).decode()
    prev = a.wehago_clients_preview(ctx, "위하고_수임처정보_20261212.json", b64)
    assert [m["name"] for m in prev["matched"]] == ["가상상사", "가상인쇄"] and len(prev["new"]) == 2
    r = a.wehago_clients_import(ctx, "위하고_수임처정보_20261212.json", b64)
    assert r["filled"] == 2 and r["added"] == 1 and r["closed_left"] == 1 and r["differ"] == ["가상상사"]
    assert ci.get("가상상사")["tel"] == "02-111-1111"                 # 위하고에 값이 없는 칸은 그대로
    assert ci.get("가상상사")["ceo_rrn"] == "900101-1234567"
    assert ci.get("새가게")["bizno"] == "333-33-33336" and (base / "1_받은자료" / "새가게").is_dir()
    assert "닫은가게" not in ci.load_all()
    names = {c["name"]: c for c in a.clients_overview(ctx)}
    assert names["가상상사"]["kind"] == "개인" and names["가상인쇄"]["kind"] == "법인" and names["새가게"]["kind"] == "개인"
    with pytest.raises(a.ActionError):
        a.wehago_clients_preview(ctx, "x.xlsx", b64)


def test_no_prompt_for_browser_extension_ai():
    """브라우저 확장 AI 에게 맡기는 글은 없다 — 로그인한 위하고 화면(이름 · 번호)을 AI 가 보게 된다(보안 제0원칙, 2026-12-24 사용자)."""
    from pathlib import Path
    from kafa.screen import actions as _a
    assert not hasattr(wc, "prompt") and not (Path(wc.__file__).parent / "wehago_prompt.txt").exists()
    assert "prompt" not in _a.wehago_clients_script(type("C", (), {"config_dir": None})())
    html = (Path(wc.__file__).parent / "app.html").read_text(encoding="utf-8")
    assert "크롬 확장 클로드" not in html and "Claude in Chrome" not in html


def test_same_name_but_different_bizno_is_another_business():
    p = wc.plan(_data(_rec("한빛", "2222222227")), {"(주)한빛": "1111111119"})
    assert p.entries[0].match == "" and p.duplicate == 0


def test_masked_and_shaky_values_do_not_overwrite(tmp_path):
    from kafa.desk import Paths
    from kafa.screen import actions as a
    from kafa.screen.server import Ctx
    base = tmp_path / "kafa"
    Paths(base).ensure()
    ctx = Ctx(base=base)
    a.client_save(ctx, "가상상사", {}, new=True)
    ci.save("가상상사", {"ceo_rrn": RRN, "opened": "20200101"})
    data = _data(_rec("가상상사", "2222222227", extra={"주민등록번호": "900101-1******", "개업일": "작년"}))
    p = wc.plan(data, {"가상상사": ""})
    assert p.masked == 1 and "ceo_rrn" not in p.entries[0].fields and "opened" in p.entries[0].shaky
    b64 = base64.b64encode(json.dumps(data, ensure_ascii=False).encode()).decode()
    a.wehago_clients_import(ctx, "w.json", b64)
    got = ci.get("가상상사")
    assert got["ceo_rrn"] == "900101-1234567" and got["opened"] == "2020-01-01" and got["bizno"] == "222-22-22227"
    assert a.import_undo_state()["kind"] == "위하고"                                  # 가져오기 전 것을 남긴다


def test_name_from_list_row_skips_marks_and_status_words():
    assert wc._name_from_item("(주)  가상상사  1001") == "(주)가상상사"
    assert wc._name_from_item("폐업  가상상사") == "가상상사"
    assert wc._name_from_item("0001  면세  가상식당") == "가상식당"
    assert wc._name_from_item("에이/에스상사  123-45-67891") == "에이/에스상사"


def test_business_address_wins_whatever_the_screen_order():
    for labels in ({"주소": "대표 집", "사업장주소": "사업장"}, {"사업장주소": "사업장", "주소": "대표 집"}):
        p = wc.plan(_data({"item": "가상상사", "labels": labels}), {})
        assert p.entries[0].fields["biz_addr"] == "사업장"


def test_same_name_twice_without_bizno_match_is_left_out():
    recs = [_rec("새식당", "1111111119", engaged="해지"), _rec("새식당", "2208162517")]
    p = wc.plan(_data(*recs), {"새식당": ""})
    assert not p.matched and p.ambiguous == ["새식당", "새식당"]
    assert wc.summary(p)["ambiguous"] == ["새식당"]


def _v2(*recs, expected=None):
    return {"source": wc.SOURCE, "version": 2, "expected": expected or len(recs), "read": len(recs), "records": list(recs)}


def _drec(name, bizno, *, kind="법인", tax="1", **extra):
    data = {"no_biz": bizno, "nm_ceo": "가대표", "no_ceosoc": "900101-1******", "cd_biztyp": "921304",
            "nm_bizcond": "서비스외", "nm_item": "영상물제작외", "tel_com1": "070", "tel_com2": "1234", "tel_com3": "5678",
            "zip_com": "00000", "add_com1": "가상시 가상로", "add_com2": "1층", "ty_addtax": tax, "__kind": kind,
            "cno": "1000001", "code": "2000002", "cno_ent": "30000003", "project_no": "1000001", "nm_krcom": name}
    data.update(extra)
    return {"name": name, "data": data}


def test_one_shot_data_records_map_to_client_info_and_links():
    p = wc.plan(_v2(_drec("(주) 가상상사", "2222222227"), _drec("가상식당", "3333333336", kind="개인", tax="2")),
                {"가상상사": ""})
    by = {e.wehago_name: e for e in p.entries}
    e = by["(주) 가상상사"]
    assert e.match == "가상상사" and e.kind == "corporate"
    f = e.fields
    assert f["bizno"] == "222-22-22227" and f["ceo"] == "가대표" and "ceo_rrn" not in f      # 가려진 주민번호는 가져오지 않는다
    assert f["tel"] == "070-1234-5678" and f["biz_addr"] == "00000 가상시 가상로 1층" and f["tax_type"] == "일반과세"
    assert f["biz_type"] == "서비스외" and f["industry_code"] == "921304"
    assert e.links == {"cno": "1000001", "code": "2000002", "cno_ent": "30000003", "project_no": "1000001"}
    assert by["가상식당"].kind == "individual" and by["가상식당"].fields["tax_type"] == "간이과세"
    assert p.masked == 2


def test_one_shot_import_saves_links_and_sets_annual_vat_for_simplified(tmp_path):
    from kafa.desk import Paths
    from kafa.screen import actions as a
    from kafa.screen.server import Ctx
    base = tmp_path / "kafa"
    Paths(base).ensure()
    ctx = Ctx(base=base)
    data = _v2(_drec("가상식당", "3333333336", kind="개인", tax="2"))
    b64 = base64.b64encode(json.dumps(data, ensure_ascii=False).encode()).decode()
    r = a.wehago_clients_import(ctx, "w.json", b64)
    assert r["added"] == 1
    assert wc.load_links()["가상식당"]["cno_ent"] == "30000003"
    from kafa.config_loader import client_profile
    assert client_profile("가상식당").get("vat_cycle") == "연"
    a.rename_client(ctx, "가상식당", "가상식당2")
    assert "가상식당2" in wc.load_links() and "가상식당" not in wc.load_links()
    a.remove_client(ctx, "가상식당2")
    assert wc.load_links() == {}


def test_script_carries_data_keys():
    s = wc.script()
    assert "/*__DATA_KEYS__*/" not in s and '"no_biz"' in s and '"cno_ent"' in s and '"ty_addtax"' in s
    assert '"no_ceosoc"' in s                 # 담기는 하지만(가려져 있음) kafa 가 가져오지 않는다
    assert "fetch(" not in s and "XMLHttpRequest" not in s and "sendBeacon" not in s     # 어디로도 보내지 않는다
