"""휴지통 — 지운 것 보기 · 되살리기. 합성 값만."""
import base64

import pytest

from kafa import client_info as ci
from kafa.desk import Paths
from kafa.screen import actions as a
from kafa.screen.server import Ctx


def _ctx(tmp_path):
    base = tmp_path / "kafa"
    Paths(base).ensure()
    return Ctx(base=base), base


def _wehago_bytes(vendor="가나다인쇄소") -> bytes:
    """합성 위하고 다운로드본 한 장(넣을 때 위하고 자료인지 보니 진짜 엑셀이어야 한다)."""
    import tempfile
    from pathlib import Path

    from tests.test_desk import _todo, _xlsx
    d = Path(tempfile.mkdtemp())
    _xlsx(d / "x.xlsx", [_todo(vendor=vendor)])
    return (d / "x.xlsx").read_bytes()


def _put(ctx, client, name="11월.xlsx", data=None):
    return a.save_upload(ctx, client, name, base64.b64encode(data or _wehago_bytes()).decode(), force=True)


def test_deleted_file_is_listed_and_comes_back(tmp_path):
    ctx, base = _ctx(tmp_path)
    first = _wehago_bytes("처음가게")
    _put(ctx, "가상상사", data=first)
    a.remove_waiting(ctx, "가상상사", "11월.xlsx")
    assert not (base / "1_받은자료" / "가상상사" / "11월.xlsx").exists()
    items = a.trash_list(ctx)["items"]
    it = next(x for x in items if x["kind"] == "넣은 파일")
    assert it["name"] == "11월.xlsx" and it["client"] == "가상상사" and it["restorable"] and it["when"]
    r = a.trash_restore(ctx, it["id"])
    assert r["ok"] and (base / "1_받은자료" / "가상상사" / "11월.xlsx").read_bytes() == first
    assert not [x for x in a.trash_list(ctx)["items"] if x["kind"] == "넣은 파일"]


def test_same_name_gets_a_restored_tag(tmp_path):
    ctx, base = _ctx(tmp_path)
    first, new = _wehago_bytes("처음가게"), _wehago_bytes("새가게")
    _put(ctx, "가상상사", data=first)
    a.remove_waiting(ctx, "가상상사", "11월.xlsx")
    _put(ctx, "가상상사", data=new)                                      # 같은 이름을 다시 넣었다
    it = next(x for x in a.trash_list(ctx)["items"] if x["kind"] == "넣은 파일")
    a.trash_restore(ctx, it["id"])
    assert (base / "1_받은자료" / "가상상사" / "11월.xlsx").read_bytes() == new
    assert (base / "1_받은자료" / "가상상사" / "11월 (되살림).xlsx").read_bytes() == first


def test_deleted_client_comes_back_with_its_info_and_folder(tmp_path):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {"client_type": "corporate"}, new=True)
    ci.save("가상상사", {"bizno": "2222222227", "tel": "02-111-1111"})
    _put(ctx, "가상상사")
    a.remove_client(ctx, "가상상사")
    assert "가상상사" not in {c["name"] for c in a.clients_overview(ctx)}
    it = next(x for x in a.trash_list(ctx)["items"] if x["kind"] == "수임처")
    assert it["name"] == "가상상사" and {"폴더", "기록"} <= set(it["parts"])
    r = a.trash_restore(ctx, it["id"])
    assert "받은자료 1개" in r["what"] and "기본 정보" in r["what"]   # 삭제 창 · 휴지통 줄과 같은 '받은자료 N개'(열 번째 써 보기 낮음)
    assert (base / "1_받은자료" / "가상상사" / "11월.xlsx").exists()
    assert ci.load_all()["가상상사"]["tel"] == "02-111-1111"
    assert "가상상사" in {c["name"] for c in a.clients_overview(ctx)}         # 삭제 기록도 지웠다
    assert not [x for x in a.trash_list(ctx)["items"] if x["kind"] == "수임처"]


def test_old_review_sheet_is_not_restored_over_the_current_one(tmp_path):
    ctx, base = _ctx(tmp_path)
    sheet = base / "3_전표검토" / "전표검토.xlsx"
    sheet.write_bytes(b"old")
    a.discard_sheet(ctx)
    sheet.write_bytes(b"current")
    it = next(x for x in a.trash_list(ctx)["items"] if x["kind"] == "전표 검토")
    with pytest.raises(a.ActionError, match="지금 전표 검토가 있어"):
        a.trash_restore(ctx, it["id"])
    sheet.unlink()
    a.trash_restore(ctx, it["id"])
    assert sheet.read_bytes() == b"old"


def test_restore_refuses_paths_outside_the_trash(tmp_path):
    ctx, base = _ctx(tmp_path)
    for bad in ("", "../1_받은자료", "/etc/passwd", "없는것"):
        with pytest.raises(a.ActionError):
            a.trash_restore(ctx, bad)


# ── 2026-12-14 휴지통 검토에서 나온 것 ──

def test_names_ending_in_digits_keep_their_name(tmp_path):
    ctx, base = _ctx(tmp_path)
    _put(ctx, "가상상사", "신한카드_202611.xlsx")
    a.remove_waiting(ctx, "가상상사", "신한카드_202611.xlsx")
    it = next(x for x in a.trash_list(ctx)["items"] if x["kind"] == "넣은 파일")
    assert it["name"] == "신한카드_202611.xlsx"
    a.trash_restore(ctx, it["id"])
    assert (base / "1_받은자료" / "가상상사" / "신한카드_202611.xlsx").exists()


def test_same_second_collisions_keep_the_original_name(tmp_path):
    ctx, base = _ctx(tmp_path)
    d = tmp_path / "x"
    d.mkdir()
    out = []
    for _ in range(3):
        f = d / "11월_2.xlsx"
        f.write_bytes(b"PK")
        out.append(a._to_trash(ctx, f, "받은자료/가상상사", stamp="20261214-101500"))
    assert [a._split_stamp(p.name)[1] for p in out] == ["11월_2.xlsx"] * 3


def test_client_with_digit_suffix_is_not_merged_into_another(tmp_path):
    ctx, base = _ctx(tmp_path)
    for n in ("상사", "상사_2"):
        a.client_save(ctx, n, {"client_type": "corporate"}, new=True)
    mine = _wehago_bytes("내가게")
    _put(ctx, "상사_2", data=mine)
    a.remove_client(ctx, "상사_2")
    it = next(x for x in a.trash_list(ctx)["items"] if x["kind"] == "수임처")
    assert it["name"] == "상사_2"
    a.trash_restore(ctx, it["id"])
    assert (base / "1_받은자료" / "상사_2" / "11월.xlsx").read_bytes() == mine
    assert not (base / "1_받은자료" / "상사" / "11월.xlsx").exists()


def test_restore_does_not_overwrite_info_entered_again(tmp_path):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {"client_type": "corporate"}, new=True)
    ci.save("가상상사", {"bizno": "2222222227", "tel": "02-111-1111"})
    a.remove_client(ctx, "가상상사")
    a.client_save(ctx, "가상상사", {"client_type": "corporate"}, new=True)
    ci.save("가상상사", {"bizno": "2222222227", "tel": "02-999-9999", "ceo_rrn": "9001011000000"})
    it = next(x for x in a.trash_list(ctx)["items"] if x["kind"] == "수임처")
    r = a.trash_restore(ctx, it["id"])
    assert r == {"ok": False, "ask_merge": "가상상사"}                       # 같은 이름이 있으면 말없이 합치지 않고 묻는다(네 번째 써 보기 중간)
    assert ci.load_all()["가상상사"]["tel"] == "02-999-9999"
    a.trash_restore(ctx, it["id"], merge=True)                              # 합쳐 되살리기
    now = ci.load_all()["가상상사"]
    assert now["tel"] == "02-999-9999" and now.get("ceo_rrn")


def test_existing_upload_folder_is_merged_not_left_behind(tmp_path):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {"client_type": "corporate"}, new=True)
    up = base / "4_업로드본" / "가상상사"
    up.mkdir(parents=True)
    (up / "x_upload.xls").write_bytes(b"old")
    a.remove_client(ctx, "가상상사")
    up.mkdir(parents=True)
    (up / "x_upload.xls").write_bytes(b"new")
    it = next(x for x in a.trash_list(ctx)["items"] if x["kind"] == "수임처")
    r = a.trash_restore(ctx, it["id"])
    assert "업로드본" in r["what"]
    assert (up / "x_upload.xls").read_bytes() == b"new" and (up / "x_upload (되살림).xls").read_bytes() == b"old"
    assert not [x for x in a.trash_list(ctx)["items"] if x["kind"] == "수임처"]


def test_requests_and_answers_come_back_to_their_places(tmp_path):
    import json
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {"client_type": "corporate"}, new=True)
    ask = base / "5_대행사조회" / "자료요청"
    (ask / "받은답").mkdir(parents=True)
    (ask / "자료요청_001_가상상사.xlsx").write_bytes(b"req")
    (ask / "받은답" / "답변.xlsx").write_bytes(b"ans")
    entry = {"client": "가상상사", "file": "답변.xlsx", "date": "2026-11-02", "amount": 1000}
    (base / "_내부" / "client_answers.json").write_text(json.dumps({"answers": [entry]}, ensure_ascii=False), encoding="utf-8")
    a.remove_client(ctx, "가상상사")
    assert not (ask / "받은답" / "답변.xlsx").exists() and a._load_answers(ctx) == []
    it = next(x for x in a.trash_list(ctx)["items"] if x["kind"] == "수임처")
    assert "자료요청" in it["parts"]
    a.trash_restore(ctx, it["id"])
    assert (ask / "받은답" / "답변.xlsx").read_bytes() == b"ans"
    assert (ask / "자료요청_001_가상상사.xlsx").read_bytes() == b"req"
    assert a._load_answers(ctx) == [entry]


def test_category_folders_cannot_be_restored_wholesale(tmp_path):
    ctx, base = _ctx(tmp_path)
    for c in ("가상상사", "나상사"):
        _put(ctx, c)
        a.remove_waiting(ctx, c, "11월.xlsx")
    for bad in ("받은자료", "받은자료/가상상사", "전표검토", "수임처/업로드본", "수임처묶음"):
        with pytest.raises(a.ActionError):
            a.trash_restore(ctx, bad)
    assert not (base / "1_받은자료" / "받은자료").exists()


def test_failed_restore_can_be_retried(tmp_path, monkeypatch):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {"client_type": "corporate"}, new=True)
    _put(ctx, "가상상사")
    a.remove_client(ctx, "가상상사")
    it = next(x for x in a.trash_list(ctx)["items"] if x["kind"] == "수임처")
    real = a._move

    def locked(src, dest):
        raise a.ActionError("열려 있습니다")
    monkeypatch.setattr(a, "_move", locked)
    with pytest.raises(a.ActionError):
        a.trash_restore(ctx, it["id"])
    assert "가상상사" in {c["name"] for c in a.clients_overview(ctx)}      # 삭제 표시는 먼저 지웠다
    monkeypatch.setattr(a, "_move", real)
    a.trash_restore(ctx, it["id"])
    assert (base / "1_받은자료" / "가상상사" / "11월.xlsx").exists()
    assert not [x for x in a.trash_list(ctx)["items"] if x["kind"] == "수임처"]


def test_chart_restore_swaps_with_the_current_chart_in_one_step(tmp_path):
    """계정표 휴지통 줄은 수임처 · 계정 수로 보이고, 지금 표가 있으면 replace 로 한 번에 바꾼다 — 지금 표는 휴지통으로(두 번째 써 보기)."""
    from kafa import client_accounts
    ctx, _base = _ctx(tmp_path)
    old = {"source": "계정3.csv", "imported_at": "", "kind": "csv", "accounts": {101: "현금", 850: "배달수수료", 856: "가상수수료"}, "credit": [], "custom": {}}
    new = {"source": "새표.csv", "imported_at": "", "kind": "csv", "accounts": {811: "(판)복리후생비"}, "credit": [], "custom": {}}
    client_accounts.save("가상인쇄소", old)
    assert a._backup_chart(ctx, "가상인쇄소", client_accounts.load("가상인쇄소"))
    client_accounts.save("가상인쇄소", new)
    it = next(x for x in a.trash_list(ctx)["items"] if x["sub"] == "계정과목")
    assert it["client"] == "가상인쇄소" and it["name"].startswith("계정표(가져온 3) · 계정3.csv") and it["busy"]   # 수는 어디서나 '가져온 N · 직접 추가 N'(열 번째 써 보기 낮음)
    with pytest.raises(a.ActionError):
        a.trash_restore(ctx, it["id"])                                   # 묻지 않고 덮지 않는다
    r = a.trash_restore(ctx, it["id"], replace=True)
    assert r["note"] and set(client_accounts.load("가상인쇄소")["accounts"]) == {101, 850, 856}
    back = [x for x in a.trash_list(ctx)["items"] if x["sub"] == "계정과목"]
    assert len(back) == 1 and back[0]["name"].startswith("계정표(가져온 1) · 새표.csv")   # 바꾸기 전 표도 휴지통에


def test_card_copy_gives_full_number_only(tmp_path, monkeypatch):
    """조회 화면에 넣을 카드번호 — 전체 번호만 돌려주고, 가운데를 가린 번호는 거절(두 번째 써 보기)."""
    from kafa.lookup import cards
    ctx, _base = _ctx(tmp_path)
    cards.add_card("가상상사", "9410000000001111", "법인")
    cards.add_card("가상상사", "9410-00**-****-2222", "가린 번호")
    got = a.card_copy(ctx, "가상상사", 0)
    assert got["number"] == "9410000000001111" and "*" in got["masked"]
    with pytest.raises(a.ActionError):
        a.card_copy(ctx, "가상상사", 1)
    with pytest.raises(a.ActionError):
        a.card_copy(ctx, "가상상사", 9)


def test_survey_template_makes_a_blank_form(tmp_path):
    """빈 조사표 양식 — kafa 폴더에 만들고 연다(조사표 양식으로 다시 읽힌다)."""
    from kafa.clients import parse_template
    ctx, base = _ctx(tmp_path)
    opened = []
    ctx.opener = opened.append
    r = a.survey_template(ctx)
    p = base / r["file"]
    assert p.exists() and opened == [p] and parse_template(p) == {}
    a.client_save(ctx, "합성상사", {}, new=True)                         # 지금 수임처 이름은 미리 채운다(네 번째 써 보기 낮음) — 값은 비워 둔다
    p2 = base / a.survey_template(ctx)["file"]
    assert p2 != p and parse_template(p2) == {"합성상사": {}}


def test_untouched_prefilled_survey_changes_nothing(tmp_path, monkeypatch):
    """이름을 미리 채운 조사표를 손대지 않고 다시 넣으면 아무것도 바뀌지 않는다 — 그 사이 이름을 바꾼 곳이 옛 이름으로 다시 생기지 않는다.
    값을 적은 줄만 가져오고, 작성방법 시트에 이름을 미리 채웠다고 적는다(검토 후속)."""
    import base64

    import openpyxl
    monkeypatch.setenv("KAFA_CLIENTS", str(tmp_path / "c.yaml"))
    ctx, base = _ctx(tmp_path)
    ctx.opener = lambda p: None
    a.client_save(ctx, "합성상사", {"client_type": "corporate"}, new=True)
    a.client_save(ctx, "옛이름상회", {}, new=True)
    p = base / a.survey_template(ctx)["file"]
    wb = openpyxl.load_workbook(p)
    assert any("이름은 미리 채워" in str(r[0] or "") for r in wb["작성방법"].iter_rows(values_only=True))
    a.rename_client(ctx, "옛이름상회", "새이름상회")
    before = sorted(c["name"] for c in a.clients_overview(ctx))
    data = base64.b64encode(p.read_bytes()).decode()
    with pytest.raises(a.ActionError, match="적은 값이 없습니다"):
        a.import_survey(ctx, p.name, data, preview=True)
    with pytest.raises(a.ActionError, match="적은 값이 없습니다"):
        a.import_survey(ctx, p.name, data)
    assert sorted(c["name"] for c in a.clients_overview(ctx)) == before
    assert not (base / "1_받은자료" / "옛이름상회").exists()
    # 한 줄만 적으면 그 줄만 — 이름만 있는 줄은 건너뛴 수로 알린다
    ws = wb["수임처"] if "수임처" in wb.sheetnames else wb.worksheets[0]
    for row in ws.iter_rows(min_row=2):
        if row[0].value == "합성상사":
            row[2].value = "예"
    wb.save(p)
    data = base64.b64encode(p.read_bytes()).decode()
    pv = a.import_survey(ctx, p.name, data, preview=True)
    assert pv["new_count"] == 0 and pv["changed"] == ["합성상사"] and pv["name_only"] == 1
    r = a.import_survey(ctx, p.name, data)
    assert r["clients"] == 1 and r["name_only"] == 1
    assert sorted(c["name"] for c in a.clients_overview(ctx)) == before
    assert not (base / "1_받은자료" / "옛이름상회").exists()


def _sheet_with(ctx, base, client, file_rel, chosen="(판)소모품비", memo="합성 메모"):
    """처리하기를 거친 것처럼 — 넣은 파일의 처리 기록과 전표 검토 한 줄(고친 계정 · 메모)."""
    import json

    import openpyxl
    sheet = base / "3_전표검토" / "전표검토.xlsx"
    sheet.parent.mkdir(parents=True, exist_ok=True)
    if sheet.exists():
        wb = openpyxl.load_workbook(sheet)
        ws = wb.active
    else:
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "전표검토"
        ws.append(["수임처", "파일", "행", "거래일자", "거래처", "합계", "추천 계정", "확정 계정", "올리지 않음", "메모", "추천 유형", "확정 유형"])
    ws.append([client, file_rel, 2, "2026-11-02", "합성가게", 11000, "", chosen, "", memo, "카과", "카과"])
    wb.save(sheet)
    st = (base / "1_받은자료" / file_rel).stat()
    store = base / "_내부" / "processed_files.json"
    data = json.loads(store.read_text(encoding="utf-8")) if store.exists() else {}
    data[file_rel] = [st.st_mtime_ns, st.st_size]
    store.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return sheet


def _sheet_rows(sheet):
    from kafa.desk import read_sheet
    return read_sheet(sheet) if sheet.exists() else []


def test_deleted_file_takes_its_review_rows_to_the_trash_and_back(tmp_path):
    """넣은 파일을 지우면 그 파일의 전표 검토(고친 계정 · 메모 · 확정 표시)도 휴지통에 — 되살리면 함께(네 번째 써 보기 중간)."""
    ctx, base = _ctx(tmp_path)
    _put(ctx, "가상상사")
    _put(ctx, "나상사")
    sheet = _sheet_with(ctx, base, "가상상사", "가상상사/11월.xlsx")
    _sheet_with(ctx, base, "나상사", "나상사/11월.xlsx", chosen="(판)도서인쇄비")
    pv = a.remove_waiting(ctx, "가상상사", "11월.xlsx", preview=True)
    assert pv["rows"] == 1 and pv["keys"] == ["가상상사/11월.xlsx#2"]
    r = a.remove_waiting(ctx, "가상상사", "11월.xlsx", reviewed={"가상상사/11월.xlsx#2": "2026-11-02|11000", "나상사/11월.xlsx#2": "x"})
    assert r["sheet_rows"] == 1
    assert [x["client"] for x in _sheet_rows(sheet)] == ["나상사"]
    items = [x for x in a.trash_list(ctx)["items"] if x["sub"] == "받은자료"]
    assert len(items) == 1 and items[0]["name"] == "11월.xlsx"              # 옆에 둔 전표 검토는 따로 줄이 생기지 않는다
    assert "가상상사/11월.xlsx" not in a.processed_files(a._paths(ctx))
    back = a.trash_restore(ctx, items[0]["id"])
    assert "전표 검토 1건" in back["what"] and back["reviewed_back"] == {"가상상사/11월.xlsx#2": "2026-11-02|11000"}
    row = next(x for x in _sheet_rows(sheet) if x["client"] == "가상상사")
    assert row["chosen"] == "(판)소모품비" and row["memo"] == "합성 메모" and row["file"] == "가상상사/11월.xlsx"
    assert "가상상사/11월.xlsx" in a.processed_files(a._paths(ctx))          # 다시 '처리함'(줄이 돌아왔으니)
    assert not list((base / "_내부" / "휴지통" / "받은자료").rglob("*.전표검토.*"))


def test_restored_file_under_a_new_name_keeps_its_rows_apart(tmp_path):
    """같은 이름 파일을 다시 넣은 뒤 되살리면 '(되살림)' 파일로 — 옛 줄은 그 새 이름에 붙고 지금 파일 줄은 그대로."""
    ctx, base = _ctx(tmp_path)
    _put(ctx, "가상상사", data=_wehago_bytes("처음가게"))
    sheet = _sheet_with(ctx, base, "가상상사", "가상상사/11월.xlsx", memo="옛 메모")
    a.remove_waiting(ctx, "가상상사", "11월.xlsx")
    _put(ctx, "가상상사", data=_wehago_bytes("새가게"))
    _sheet_with(ctx, base, "가상상사", "가상상사/11월.xlsx", memo="새 메모")
    it = next(x for x in a.trash_list(ctx)["items"] if x["sub"] == "받은자료")
    a.trash_restore(ctx, it["id"])
    rows = {x["file"]: x["memo"] for x in _sheet_rows(sheet)}
    assert rows == {"가상상사/11월.xlsx": "새 메모", "가상상사/11월 (되살림).xlsx": "옛 메모"}


def test_file_restore_without_a_review_sheet_says_so(tmp_path):
    ctx, base = _ctx(tmp_path)
    _put(ctx, "가상상사")
    sheet = _sheet_with(ctx, base, "가상상사", "가상상사/11월.xlsx")
    a.remove_waiting(ctx, "가상상사", "11월.xlsx")
    sheet.unlink()
    it = next(x for x in a.trash_list(ctx)["items"] if x["sub"] == "받은자료")
    r = a.trash_restore(ctx, it["id"])
    # 지금 전표 검토가 없으면 함께 지운 줄로 새로 만들어 붙인다 — 예전에는 '처리하기를 누르세요'만 했다(열한 번째 써 보기 중간)
    assert r.get("sheet_back") and "전표 검토 1건" in r["say"] and not r.get("note")
    assert [x["memo"] for x in _sheet_rows(sheet)] == ["합성 메모"] and "가상상사/11월.xlsx" in a.processed_files(a._paths(ctx))


def test_deleted_client_review_rows_come_back(tmp_path):
    """수임처 삭제 — 그 수임처의 전표 검토 건은 묶음에 한 벌, 되살리면 지금 전표 검토에 다시 붙는다(창의 말과 같게)."""
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {"client_type": "corporate"}, new=True)
    _put(ctx, "가상상사")
    _put(ctx, "나상사")
    sheet = _sheet_with(ctx, base, "가상상사", "가상상사/11월.xlsx")
    _sheet_with(ctx, base, "나상사", "나상사/11월.xlsx")
    a.remove_client(ctx, "가상상사", reviewed={"가상상사/11월.xlsx#2": "fp", "나상사/11월.xlsx#2": "x"})
    assert [x["client"] for x in _sheet_rows(sheet)] == ["나상사"]
    it = next(x for x in a.trash_list(ctx)["items"] if x["kind"] == "수임처")
    assert "전표 검토" in it["parts"]
    r = a.trash_restore(ctx, it["id"])
    assert "전표 검토 1건" in r["what"] and r["reviewed_back"] == {"가상상사/11월.xlsx#2": "fp"}
    row = next(x for x in _sheet_rows(sheet) if x["client"] == "가상상사")
    assert row["chosen"] == "(판)소모품비" and row["memo"] == "합성 메모"
    assert "가상상사/11월.xlsx" in a.processed_files(a._paths(ctx))


def test_same_name_client_restore_asks_before_merging(tmp_path):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "한빛상사", {"client_type": "corporate"}, new=True)
    a.remove_client(ctx, "한빛상사")
    a.client_save(ctx, "한빛상사", {"client_type": "individual"}, new=True)   # 같은 이름으로 새로 만들었다
    it = next(x for x in a.trash_list(ctx)["items"] if x["kind"] == "수임처")
    assert a.trash_restore(ctx, it["id"]) == {"ok": False, "ask_merge": "한빛상사"}
    assert [x for x in a.trash_list(ctx)["items"] if x["kind"] == "수임처"]   # 묻기만 — 휴지통에 그대로
    r = a.trash_restore(ctx, it["id"], merge=True)
    assert r["ok"]
    assert a._client_store()[2]["한빛상사"]["client_type"] == "individual"   # 지금 값은 그대로


def _trash_side_files(base):
    return sorted(p.name for p in (base / "_내부" / "휴지통").rglob("*.전표검토.*"))


def test_file_delete_keeps_review_rows_when_the_file_cannot_move(tmp_path, monkeypatch):
    """넣은 파일이 엑셀에서 열려 옮기지 못하면 전표 검토 줄 · 처리 기록은 그대로, 옆 파일도 남지 않는다
    (검토 후속 — 줄을 먼저 빼서 다시 지울 때 고친 칸 · 확정 표시가 사라졌다)."""
    ctx, base = _ctx(tmp_path)
    _put(ctx, "가상상사")
    sheet = _sheet_with(ctx, base, "가상상사", "가상상사/11월.xlsx")

    def locked(src, dest):
        raise a.ActionError("'11월.xlsx' 파일이 다른 프로그램(엑셀 · 탐색기)에서 열려 있습니다.")
    monkeypatch.setattr(a, "_move", locked)
    with pytest.raises(a.ActionError):
        a.remove_waiting(ctx, "가상상사", "11월.xlsx", reviewed={"가상상사/11월.xlsx#2": "fp"})
    assert [x["client"] for x in _sheet_rows(sheet)] == ["가상상사"]
    assert (base / "1_받은자료" / "가상상사" / "11월.xlsx").exists()
    assert "가상상사/11월.xlsx" in a.processed_files(a._paths(ctx))
    assert _trash_side_files(base) == []
    monkeypatch.undo()
    r = a.remove_waiting(ctx, "가상상사", "11월.xlsx", reviewed={"가상상사/11월.xlsx#2": "fp"})   # 닫고 다시 — 줄이 함께 간다
    assert r["sheet_rows"] == 1


def test_file_delete_puts_the_file_back_when_the_sheet_is_open(tmp_path, monkeypatch):
    """전표 검토가 엑셀에서 열려 줄을 빼지 못하면 옮긴 파일을 제자리로 · 옆 파일은 지운다."""
    ctx, base = _ctx(tmp_path)
    _put(ctx, "가상상사")
    sheet = _sheet_with(ctx, base, "가상상사", "가상상사/11월.xlsx")

    def open_sheet(ctx_, match):
        raise a.ActionError("전표 검토 파일이 엑셀에서 열려 있습니다.")
    monkeypatch.setattr(a, "_drop_sheet_rows", open_sheet)
    with pytest.raises(a.ActionError):
        a.remove_waiting(ctx, "가상상사", "11월.xlsx")
    assert (base / "1_받은자료" / "가상상사" / "11월.xlsx").exists()
    assert [x["client"] for x in _sheet_rows(sheet)] == ["가상상사"]
    assert _trash_side_files(base) == [] and not [x for x in a.trash_list(ctx)["items"] if x["sub"] == "받은자료"]


def test_file_restore_with_the_sheet_open_can_be_retried(tmp_path, monkeypatch):
    """되살릴 때 전표 검토가 엑셀에서 열려 있으면 파일을 옮기기 전에 멈춘다 — 휴지통 줄 · 옆 파일이 그대로라 다시 누를 수 있다
    (검토 후속 — 파일만 돌아오고 고친 줄 · 확정 표시는 휴지통에 숨은 채 남았다)."""
    import openpyxl
    ctx, base = _ctx(tmp_path)
    _put(ctx, "가상상사")
    sheet = _sheet_with(ctx, base, "가상상사", "가상상사/11월.xlsx")
    a.remove_waiting(ctx, "가상상사", "11월.xlsx", reviewed={"가상상사/11월.xlsx#2": "fp"})
    it = next(x for x in a.trash_list(ctx)["items"] if x["sub"] == "받은자료")
    real = openpyxl.load_workbook

    def opened(path, *aa, **kw):
        if str(path) == str(sheet):
            raise PermissionError("열려 있음")
        return real(path, *aa, **kw)
    monkeypatch.setattr(openpyxl, "load_workbook", opened)
    with pytest.raises(a.ActionError):
        a.trash_restore(ctx, it["id"])
    assert not (base / "1_받은자료" / "가상상사" / "11월.xlsx").exists()
    assert [x["id"] for x in a.trash_list(ctx)["items"] if x["sub"] == "받은자료"] == [it["id"]]
    assert len(_trash_side_files(base)) == 2
    monkeypatch.undo()
    back = a.trash_restore(ctx, it["id"])
    assert "전표 검토 1건" in back["what"] and back["reviewed_back"] == {"가상상사/11월.xlsx#2": "fp"}
    assert _trash_side_files(base) == []


def test_file_restore_takes_rows_back_out_when_the_file_cannot_move(tmp_path, monkeypatch):
    """줄을 붙인 뒤 파일을 옮기지 못하면 붙인 줄을 다시 뺀다 — 휴지통 줄은 그대로."""
    ctx, base = _ctx(tmp_path)
    _put(ctx, "가상상사")
    sheet = _sheet_with(ctx, base, "가상상사", "가상상사/11월.xlsx")
    _put(ctx, "나상사")
    _sheet_with(ctx, base, "나상사", "나상사/11월.xlsx")
    a.remove_waiting(ctx, "가상상사", "11월.xlsx")
    it = next(x for x in a.trash_list(ctx)["items"] if x["sub"] == "받은자료")

    def locked(src, dest):
        raise a.ActionError("열려 있음")
    monkeypatch.setattr(a, "_move", locked)
    with pytest.raises(a.ActionError):
        a.trash_restore(ctx, it["id"])
    assert [x["client"] for x in _sheet_rows(sheet)] == ["나상사"]
    assert [x["id"] for x in a.trash_list(ctx)["items"] if x["sub"] == "받은자료"] == [it["id"]]


def test_restored_file_does_not_double_the_same_transactions(tmp_path):
    """'(되살림)'으로 돌아온 파일의 줄 가운데 같은 거래(거래열쇠)가 이미 전표 검토에 있으면 붙이지 않는다 — 같은 건이 두 번 보였다(검토 후속)."""
    import openpyxl
    ctx, base = _ctx(tmp_path)
    _put(ctx, "가상상사")
    sheet = base / "3_전표검토" / "전표검토.xlsx"
    sheet.parent.mkdir(parents=True, exist_ok=True)
    head = ["수임처", "파일", "행", "거래일자", "거래처", "합계", "추천 계정", "확정 계정", "올리지 않음", "메모", "추천 유형", "확정 유형", "거래열쇠"]

    def write(rows):
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "전표검토"
        ws.append(head)
        for r in rows:
            ws.append(r)
        wb.save(sheet)
    write([["가상상사", "가상상사/11월.xlsx", 2, "2026-11-02", "합성가게", 11000, "", "(판)소모품비", "", "옛 메모", "카과", "카과", "tx-a"],
           ["가상상사", "가상상사/11월.xlsx", 3, "2026-11-03", "합성가게", 22000, "", "(판)소모품비", "", "", "카과", "카과", "tx-b"]])
    a.remove_waiting(ctx, "가상상사", "11월.xlsx")
    _put(ctx, "가상상사")                                                       # 같은 파일을 다시 넣고 처리했다
    write([["가상상사", "가상상사/11월.xlsx", 2, "2026-11-02", "합성가게", 11000, "", "(판)소모품비", "", "", "카과", "카과", "tx-a"]])
    it = next(x for x in a.trash_list(ctx)["items"] if x["sub"] == "받은자료")
    assert a.trash_restore(ctx, it["id"])["ask_same"]                           # 같은 파일이 이미 있으면 먼저 묻는다(열한 번째 써 보기 중간)
    r = a.trash_restore(ctx, it["id"], same_ok=True)
    rows = [(x["file"], x["tx"]) for x in _sheet_rows(sheet)]
    assert rows == [("가상상사/11월.xlsx", "tx-a"), ("가상상사/11월 (되살림).xlsx", "tx-b")]
    assert "같은 거래 1건" in r["note"]


def test_client_delete_with_the_sheet_open_leaves_no_empty_group(tmp_path, monkeypatch):
    """수임처 삭제가 전표 검토가 열려 있어 멈추면 빈 묶음 폴더가 남지 않는다(검토 후속)."""
    import openpyxl
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {"client_type": "corporate"}, new=True)
    _put(ctx, "가상상사")
    sheet = _sheet_with(ctx, base, "가상상사", "가상상사/11월.xlsx")
    real = openpyxl.load_workbook

    def opened(path, *aa, **kw):
        if str(path) == str(sheet):
            raise PermissionError("열려 있음")
        return real(path, *aa, **kw)
    monkeypatch.setattr(openpyxl, "load_workbook", opened)
    with pytest.raises(a.ActionError):
        a.remove_client(ctx, "가상상사")
    group = base / "_내부" / "휴지통" / a.CLIENT_GROUP
    assert not group.exists() or not any(group.iterdir())


def test_client_detail_delete_route_keeps_confirm_marks(tmp_path):
    """상세 화면의 삭제(/api/remove-client)도 화면의 '확정' 표시를 함께 넘긴다 — 되살리면 확정 그대로(검토 후속)."""
    from kafa.screen.server import _post_routes
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {"client_type": "corporate"}, new=True)
    _put(ctx, "가상상사")
    _sheet_with(ctx, base, "가상상사", "가상상사/11월.xlsx")
    heavy, light = _post_routes(ctx, {"client": "가상상사", "reviewed": {"가상상사/11월.xlsx#2": "fp"}})
    (heavy.get("/api/remove-client") or light.get("/api/remove-client"))()
    it = next(x for x in a.trash_list(ctx)["items"] if x["kind"] == "수임처")
    assert a.trash_restore(ctx, it["id"])["reviewed_back"] == {"가상상사/11월.xlsx#2": "fp"}
