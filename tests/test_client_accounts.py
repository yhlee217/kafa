"""수임처별 계정과목 — 같은 코드라도 수임처마다 이름이 다르거나 따로 만든 계정(촬영비)이 있다. 합성 데이터만."""
import base64
import io
import sqlite3

import openpyxl
import pytest

from kafa import client_accounts as ca
from kafa.clients import resolve_account_text
from kafa.config_loader import load_account_codes, load_credit_side_codes, using_client
from kafa.desk import DeskError, Paths, finish, prepare
from kafa.io_wehago.account_sheet import parse_chart
from kafa.screen import actions as a
from kafa.screen.server import Ctx, save_changes, sheet_state
from tests.test_desk import _done, _set, _sheet, _todo, _xlsx


def _smarta(path, rows):
    """SmartA '계정과목 및 적요 추출' 비슷한 표(합성)."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "계정과목"
    ws.append(["코드", "계정과목명", "구분", "사용여부", "차대구분", "표준코드"])
    for r in rows:
        ws.append(r)
    wb.save(path)
    return path


ROWS = [[811, "복  리  후  생  비", "일반", "사용", "차변", 811],
        [262, "미 지 급 비 용", "일반", "사용", "대변", 262],
        [810, "촬    영    비", "일반", "사용", "차변", 810],
        [809, "회 사 설정계정과목", "일반", "사용", "차변", 809],
        [846, "수   주   비", "일반", "미사용", "차변", 846],
        [845, "거래처접대비", "일반", "사용", "차변", 845]]


def test_parse_smarta_extract(tmp_path):
    c = parse_chart(_smarta(tmp_path / "추출.xlsx", ROWS))
    assert c["kind"] == "smarta" and c["credit"] == [262]
    assert c["accounts"] == {811: "(판)복리후생비", 262: "미지급비용", 810: "(판)촬영비", 845: "(판)거래처접대비"}


def test_parse_upload_template_sheet(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "계정과목(참고용)"
    ws.append(["자산", None, "판관비", None])
    ws.append(["코드", "계정과목", "코드", "계정과목"])
    ws.append([101, "현   금", 811, "복리후생비"])
    ws.append([122, "소 모 품", 810, "회 사 설정계정과목"])
    wb.save(tmp_path / "양식.xlsx")
    c = parse_chart(tmp_path / "양식.xlsx")
    assert c["kind"] == "template" and c["accounts"] == {101: "현금", 122: "소모품", 811: "(판)복리후생비"}


def test_overlay_only_inside_the_client(tmp_path):
    ca.import_file("고객A", _smarta(tmp_path / "추출.xlsx", ROWS), "추출.xlsx")
    base = load_account_codes()
    assert "(판)촬영비" not in base and base["(판)인적용역료"] == 845
    with using_client("고객A"):
        m = load_account_codes()
        assert m["(판)촬영비"] == 810 and m["(판)거래처접대비"] == 845
        assert "(판)인적용역료" not in m                                # 이 수임처에서 845 는 다른 이름
        assert m["(판)복리후생비"] == 811 and 262 in load_credit_side_codes()
        assert resolve_account_text("촬영비")[0] == 810
    with using_client("고객B"):
        assert resolve_account_text("촬영비")[0] is None                  # 다른 수임처엔 없다
    assert load_account_codes() is base


def test_deduct_rule_follows_the_client_names(tmp_path):
    """접대비 → 불공제는 계정 이름으로 정한다 — 수임처마다 이름이 달라도 섞이지 않게."""
    from kafa.rules.deductibility import _account_decisions
    ca.import_file("고객A", _smarta(tmp_path / "추출.xlsx", ROWS), "추출.xlsx")
    assert _account_decisions(None).get(845) is None                   # 기본표의 845 는 인적용역료
    with using_client("고객A"):
        assert _account_decisions(None).get(845) == "불공제"            # 고객A 의 845 는 거래처접대비
    assert _account_decisions(None).get(845) is None


def test_custom_account_flows_from_review_to_upload(tmp_path):
    b = tmp_path / "kafa"
    Paths(b).ensure()
    filled = _done(vendor="행복스튜디오", bizno="555-55-55556")
    filled[14] = "(판)촬영비"                                           # 위하고가 그 수임처 계정으로 채운 행
    _xlsx(b / "1_받은자료" / "고객A" / "3월.xlsx", [filled, _todo()])
    _xlsx(b / "1_받은자료" / "고객B" / "3월.xlsx", [_todo(vendor="라마바사진", bizno="333-33-33336")])
    ca.add_custom("고객A", "촬영비", 810)
    prepare(b)
    _, _, _, rows = _sheet(b)
    assert {r["거래처"] for r in rows} == {"가나다인쇄소", "라마바사진"}   # 위하고가 채운 촬영비 행은 매핑돼 검토에 안 올라온다
    _set(b, "가나다인쇄소", **{"확정 계정": "촬영비"})                    # 고객A — 그 수임처 계정
    _set(b, "라마바사진", **{"확정 계정": "촬영비"})                      # 고객B — 없는 계정
    with pytest.raises(DeskError) as e:
        finish(b)
    assert [p["file"] for p in e.value.problems] == ["고객B/3월.xlsx"]
    _set(b, "라마바사진", **{"확정 계정": ""})
    fin = finish(b)
    assert fin.result.ok
    con = sqlite3.connect(b / "_내부" / "kafa.db")
    got = dict(con.execute("SELECT 거래처, 차변계정코드 FROM vouchers WHERE client_id='고객A'").fetchall())
    assert got == {"행복스튜디오": 810, "가나다인쇄소": 810}


def test_screen_lists_and_checks_per_client(tmp_path):
    b = tmp_path / "kafa"
    Paths(b).ensure()
    _xlsx(b / "1_받은자료" / "고객A" / "3월.xlsx", [_todo()])
    _xlsx(b / "1_받은자료" / "고객B" / "3월.xlsx", [_todo(vendor="라마바사진", bizno="333-33-33336")])
    ca.add_custom("고객A", "촬영비", 810)
    prepare(b)
    ctx = Ctx(base=b)
    st = sheet_state(ctx)
    assert list(st["client_accounts"]) == ["고객A"] and "(판)촬영비" in st["client_accounts"]["고객A"]
    assert "(판)촬영비" not in st["accounts"]
    rows = {r["client"]: r for r in st["rows"]}
    ok = save_changes(ctx, [{"file": rows["고객A"]["file"], "row": rows["고객A"]["row"], "chosen": "촬영비"}])
    assert ok["ok"]
    bad = save_changes(ctx, [{"file": rows["고객B"]["file"], "row": rows["고객B"]["row"], "chosen": "촬영비"}])
    assert not bad["ok"] and bad["errors"][0]["key"] == rows["고객B"]["key"]
    # 한 칸이 틀려도 나머지(다른 건의 메모 · 같은 건의 다른 칸)는 저장된다(2026-12-16 사용성 점검 H3)
    mixed = save_changes(ctx, [{"file": rows["고객B"]["file"], "row": rows["고객B"]["row"], "chosen": "촬영비", "memo": "같은 건 메모"},
                               {"file": rows["고객A"]["file"], "row": rows["고객A"]["row"], "memo": "다른 건 메모"}])
    assert not mixed["ok"] and mixed["saved"] == 2 and [e["field"] for e in mixed["errors"]] == ["chosen"]
    memos = {r["client"]: r["memo"] for r in sheet_state(Ctx(base=b))["rows"]}
    assert memos == {"고객A": "다른 건 메모", "고객B": "같은 건 메모"}


def test_client_detail_import_add_reset_rename_remove(tmp_path):
    b = tmp_path / "kafa"
    Paths(b).ensure()
    ctx = Ctx(base=b)
    a.add_client_folder(ctx, "고객A")
    buf = io.BytesIO()
    _smarta(buf, ROWS)
    r = a.client_accounts_import(ctx, "고객A", "추출.xlsx", base64.b64encode(buf.getvalue()).decode())
    assert r["count"] == 4 and r["kind"] == "smarta"
    renamed = {x["code"]: x for x in r["accounts"]["renamed"]}
    assert renamed[845] == {"code": 845, "name": "(판)거래처접대비", "base": "(판)인적용역료"}
    assert {"code": 810, "name": "(판)촬영비"} in r["accounts"]["new"]
    r = a.client_accounts_add(ctx, "고객A", "드론촬영비", "959")
    assert {"name": "드론촬영비", "code": 959} in r["accounts"]["custom"]
    with pytest.raises(a.ActionError):
        a.client_accounts_add(ctx, "고객A", "이상한", "abc")
    assert a.client_detail(ctx, "고객A")["accounts"]["count"] == 4
    a.rename_client(ctx, "고객A", "고객가")
    assert ca.load("고객가") and not ca.path_for("고객A").exists()
    a.client_accounts_reset(ctx, "고객가")
    assert ca.load("고객가") is None and list((b / "_내부" / "휴지통" / "계정과목").glob("*.yaml"))
    ca.add_custom("고객가", "촬영비", 810)
    a.remove_client(ctx, "고객가")                                       # 수임처 삭제 — 계정표도 휴지통 yaml 로
    assert ca.load("고객가") is None
    kept = next((b / "_내부" / "휴지통" / "수임처묶음").glob("*/기록.yaml")).read_text(encoding="utf-8")
    assert "촬영비" in kept


def test_account_written_as_a_code_is_read_directly(tmp_path):
    from kafa.rules.accounts import map_account_name_to_code
    from kafa.rules.models import Verdict
    assert map_account_name_to_code("811").value == 811
    r = map_account_name_to_code("810")
    assert r.value is None and r.verdict == Verdict.UNRESOLVED and "등록" in r.note
    ca.add_custom("고객A", "촬영비", 810)
    with using_client("고객A"):
        assert map_account_name_to_code("810").value == 810


@pytest.mark.parametrize("filled, hint", [("(판)촬영비", {"name": "(판)촬영비"}), ("810", {"code": 810})])
def test_unknown_wehago_account_is_shown_as_is_and_registered(tmp_path, filled, hint):
    """위하고가 채웠는데 계정표에 없는 계정(이름 · 숫자) — 추측해 덮어쓰지 않고 그대로 올려 등록하게 한다."""
    b = tmp_path / "kafa"
    Paths(b).ensure()
    row = _done(vendor="행복스튜디오", bizno="555-55-55556")
    row[14] = filled
    _xlsx(b / "1_받은자료" / "고객A" / "3월.xlsx", [row, _done()])        # 같은 파일에 소모품비 이력(시드)이 있어도
    prepare(b)
    _, _, _, rows = _sheet(b)
    r = next(x for x in rows if x["거래처"] == "행복스튜디오")
    assert r["추천 계정"] == filled and r["확정 계정"] == filled          # 위하고가 적은 그대로
    st = sheet_state(Ctx(base=b))
    p = next(x for x in st["rows"] if x["vendor"] == "행복스튜디오")["problem"]
    assert p["register"] == hint
    ca.add_custom("고객A", "촬영비", 810)                                 # 등록하면
    st = sheet_state(Ctx(base=b))
    assert not next(x for x in st["rows"] if x["vendor"] == "행복스튜디오").get("problem")
    assert finish(b).result.ok


def test_register_hint_skips_credit_side_and_ambiguous():
    from kafa.screen.server import register_hint
    assert register_hint("262", "대변 쪽 계정") is None
    assert register_hint("810", "없는 코드") == {"code": 810}
    assert register_hint("복리", "여러 계정이 맞습니다: …") is None
    assert register_hint("드론비", "없습니다") == {"name": "드론비"}


def test_account_chart_for_code_help(tmp_path):
    b = tmp_path / "kafa"
    Paths(b).ensure()
    ca.import_file("고객A", _smarta(tmp_path / "추출.xlsx", ROWS), "추출.xlsx")
    ca.add_custom("고객A", "드론촬영비", 959)
    rows = {r["code"]: r for r in a.account_chart(Ctx(base=b), "고객A")["rows"]}
    assert rows[262]["side"] == "대변" and rows[811]["source"] == "기본"
    assert rows[845] == {"code": 845, "name": "(판)거래처접대비", "side": "차변", "source": "수임처 이름", "used": 0, "base_name": "(판)인적용역료"}
    assert rows[810]["source"] == "수임처 표" and rows[959]["source"] == "직접 추가"
    imported = set(ca.load("고객A")["accounts"])
    gone = [c for c, r in rows.items() if r["source"] == "수임처 표에 없음"]       # 기본에만 있고 가져온 수임처 표에는 없는 것
    assert gone and not (set(gone) & imported) and 959 not in gone
    base = {r["code"]: r for r in a.account_chart(Ctx(base=b))["rows"]}
    assert 810 not in base and base[845]["name"] == "(판)인적용역료"
