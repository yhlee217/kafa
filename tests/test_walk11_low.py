"""전체 시스템 열한 번째 써 보기 — 낮음(화면 전환 · 기능 · 숫자) 고침(2026-12-27). 합성 값만."""
import base64
import json

from kafa.screen import actions as a
from kafa.screen.server import run_prepare
from tests.test_walk10 import NEW, OLD, _b64, _board, _build, _ctx, _group, _todo, _ups, nov  # noqa: F401


# ── 기능 · 숫자 ①: 차례가 아닌 달은 미리 넣어도 '덜 끝남'에 세지 않는다 ──

def test_walk11_low_early_month_is_not_counted_unfinished(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상물산", {}, new=True)
    _build(ctx, base, "가상물산", "11월.xlsx", OLD)
    a.progress_mark(ctx, "가상물산", "2026-11", True, all_files=True)
    before = a.progress(ctx, "2026-11")
    g0 = next(g for g in before["vat"] if g["clients"])
    # 12월 파일을 미리 넣고 처리해도 덜 끝난 곳은 그대로(0곳) — 이름은 '미리 넣은 자료 검토 중'으로
    assert a.save_upload(ctx, "가상물산", "12월.xlsx", _b64([_todo("가상주유소", "444-44-44445", "12-03", 55000)]), period="2026-12")["ok"]
    run_prepare(ctx)
    after = a.progress(ctx, "2026-11")
    me = next(c for c in after["clients"] if c["client"] == "가상물산")
    if not me["vat"] or "2026-12" not in [m["period"] for m in me["vat"]["months"]]:
        return                                              # 오늘 날짜로 다음 신고에 12월이 없으면 볼 것이 없다
    assert me["vat"]["left"] == 0 and me["vat"]["early"] == 1
    g = next(x for x in after["vat"] if x["name"] == g0["name"])
    assert g["unfinished"] == g0["unfinished"] == 0
    assert "가상물산" in g.get("early_names", []) and "가상물산" in g["future_only_names"]


# ── ②: 직접 하신 일 — 처리하기 · 파일 넣기 · 답 · 승인번호 · 같은 사무실 이름 ──

def test_walk11_low_screen_notes_cover_more_work():
    from kafa.screen.server import _more_lines, _restore_line
    lines = _more_lines("가상물산", {"client": "가상물산"}, {"ok": True, "client": "가상물산", "rows": 4,
                                                          "unmarked": [{"client": "가상물산", "period": "2026-11", "rows": 2}]})
    assert lines["/api/prepare"].startswith("담당자가 가상물산 처리하기를 했습니다(전표 검토 4건)")
    assert "2026년 11월분의 끝 표시가 풀렸습니다" in lines["/api/prepare"]
    up = _more_lines("가상물산", {}, {"ok": True, "client": "가상물산", "file": "홍길동_11월.xlsx", "months": {"2026-11": 3}})["/api/upload"]
    assert up == "담당자가 가상물산에 받은 파일 1개를 넣었습니다(11월분)" and "홍길동" not in up
    assert _more_lines("가상물산", {}, {"ok": False, "duplicate": {}})["/api/upload"] == ""
    ans = _more_lines("가상물산", {}, {"ok": True, "attached": 2, "changed": ["가게A → 가게B"]})
    assert ans["/api/pg-answer-add"] == "담당자가 가상물산 결제 2건의 산 곳 · 산 것을 적었습니다(전에 적은 것을 바꾼 건 1건)"
    assert "가게" not in ans["/api/pg-orders-apply"]
    appr = _more_lines("", {"key": "k", "approval": "30012345"}, {"ok": True, "approval": "30012345"})["/api/pg-approval"]
    assert appr == "담당자가 대행사 건에 승인번호를 적었습니다" and "3001" not in appr
    assert _more_lines("", {"name": "한빛 세무회계"}, {"ok": True, "changed": False})["/api/office"] == ""
    assert _more_lines("", {"word": "가나"}, {"ok": True, "client_of": "가상물산"})["/api/assistant-alias-remove"] \
        == "담당자가 가상물산을 부르던 기억한 이름 하나를 지웠습니다"
    # 업로드본 되살림 — '(함께 지운 2개 포함)' 대신 무엇이 돌아왔는지
    say = _restore_line({"ok": True, "what": "업로드본 '가상물산_업로드.xls'(함께 지운 2개 포함)",
                         "say": "가상물산 2026년 11월분 업로드본을 되살렸습니다 — 검토 리포트 2개도 함께 돌아왔습니다"})
    assert say == "담당자가 휴지통에서 가상물산 2026년 11월분 업로드본을 되살렸습니다 — 검토 리포트 2개도 함께 돌아왔습니다"
    # 파일 이름이 든 말은 쓰지 않는다
    assert "홍길동" not in _restore_line({"ok": True, "what": "받은 파일", "say": "가상물산 홍길동.xlsx를 되살렸습니다"})


def test_walk11_low_office_save_says_if_changed(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    ctx, _ = _ctx(tmp_path)
    assert a.office_save(ctx, "한빛 세무회계")["changed"] is True
    assert a.office_save(ctx, "한빛 세무회계")["changed"] is False


def test_walk11_low_alias_remove_tells_whose(tmp_path, monkeypatch):
    from kafa import assistant
    from kafa.screen import assistant_actions as AA
    store = {"가나": "가상물산"}
    monkeypatch.setattr(assistant, "load_aliases", lambda: dict(store))
    monkeypatch.setattr(assistant, "remove_alias", lambda w: store.pop(w, None))
    ctx, _ = _ctx(tmp_path)
    r = AA.alias_remove(ctx, "가나")
    assert r["client_of"] == "가상물산" and "가나" not in store


# ── ④: 검토 리포트 — 담당자가 바꾼 유형 ──

def test_walk11_low_review_reason_says_person_changed_type():
    from kafa.recommend.explain import explain
    from kafa.rules.models import ClassifiedRow, InputRow
    src = InputRow(연도="2026", 일자="11-03", 거래처="가상정육점", 유형="카면", 원래유형="카과")
    assert "위하고 유형 '카과' → 담당자가 '카면'으로 바꿈" in explain(ClassifiedRow(유형코드=58, 판정근거=["VAT-001"], source=src))
    src2 = InputRow(연도="2026", 일자="11-03", 거래처="가상정육점", 유형="카과")
    assert explain(ClassifiedRow(유형코드=57, 판정근거=["VAT-001"], source=src2)) == "위하고 유형 '카과'를 코드로 바꿈"


# ── ⑤: 파일로 한꺼번에 — 전표 검토에 없는 줄 · 전에 찾은 것 ──

def test_walk11_low_file_rows_without_sheet_use_found_before(tmp_path, monkeypatch):
    from kafa.lookup import pg_auto
    ctx, _ = _ctx(tmp_path)
    saved = {"sheet-1": {"status": pg_auto.FOUND, "date": "2026-11-25", "amount": 11000, "site": "toss", "client": "가상물산",
                         "merchant": "가상가게", "product": "문구"}}
    monkeypatch.setattr(pg_auto, "load_results", lambda base: saved)
    monkeypatch.setattr(a, "_load_answers", lambda ctx: [])
    rows = [{"key": "f1", "date": "2026-11-25", "amount": 11000, "site": "toss", "status": "대기"},
            {"key": "f2", "date": "2026-11-24", "amount": 5500, "site": "toss", "status": "대기"},
            {"key": "f3", "date": "2026-11-26", "amount": 2200, "site": "toss", "status": "대기"}]
    a._file_found_before(ctx, {"targets": [], "client": "가상물산"}, rows, {"f3": ("k3", "가상물산")})
    by = {d["key"]: d for d in rows}
    assert by["f1"]["status"] == pg_auto.FOUND and by["f1"]["merchant"] == "가상가게" and by["f1"]["no_sheet"]
    assert by["f2"]["status"] == "대기" and by["f2"]["no_sheet"]
    assert "no_sheet" not in by["f3"]                           # 전표 검토 건과 이어진 줄


# ── ⑩ · ⑪ · ⑫: 수임처 관리 ──

def test_walk11_low_wehago_import_counts_unmasked_rrn():
    from kafa.screen import wehago_clients as wc

    def rec(name, bizno, rrn):
        return {"item": f"{name}  {bizno}", "labels": {"사업자등록번호": bizno, "대표자명": "가대표", "주민등록번호": rrn, "수임여부": "수임"}}
    data = {"source": wc.SOURCE, "version": 1, "expected": 2, "read": 2, "stopped": False,
            "records": [rec("가상상사", "2222222227", "******-*******"), rec("가상인쇄", "1111111119", "")]}
    assert wc.summary(wc.plan(data, {}))["rrn"] == 0
    data["records"][0]["labels"]["주민등록번호"] = "9001011234567"
    assert wc.summary(wc.plan(data, {}))["rrn"] == 1


def test_walk11_low_list_knows_former_names(tmp_path, nov):
    ctx, _ = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {}, new=True)
    a.rename_client(ctx, "가상상사", "가상물산")
    a.rename_client(ctx, "가상물산", "가상물산본점")
    got = {c["name"]: c for c in a.clients_overview(ctx)}
    assert set(got["가상물산본점"]["former"]) == {"가상상사", "가상물산"}


def test_walk11_low_merge_moves_archive_and_restore_sends_it_back(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상물산", {}, new=True)
    a.client_save(ctx, "가상인쇄소", {}, new=True)
    _build(ctx, base, "가상물산", "11월.xlsx", OLD)
    _build(ctx, base, "가상인쇄소", "11월.xlsx", NEW)
    arch = a._paths(ctx).internal / "_archive"
    mine = sorted(p.relative_to(arch / "가상물산") for p in (arch / "가상물산").rglob("*") if p.is_file())
    assert mine
    r = a.merge_clients(ctx, "가상물산", "가상인쇄소", same_ok=True)
    assert r["archive_files"] >= 1 and "보관함 원본" in json.dumps(r, ensure_ascii=False)
    assert not any((arch / "가상물산").rglob("*.xlsx")) if (arch / "가상물산").exists() else True
    back = a.trash_restore(ctx, _group(ctx)["id"])
    assert back["ok"] and "보관함 원본 1개" in back["parts"]
    again = sorted(p.relative_to(arch / "가상물산") for p in (arch / "가상물산").rglob("*") if p.is_file())
    assert again == mine
    left = [p for p in (arch / "가상인쇄소").rglob("*.xlsx")]
    assert len(left) == 1                                       # 가상인쇄소 자신의 원본만


def test_walk11_low_upload_line_counts_months_not_names():
    from kafa.screen.server import _upload_line
    assert _upload_line("가상물산", {"ok": True, "client": "가상물산", "files": ["a.xlsx", "b.xlsx"], "months": ["2026-12", "2026-11"]}) \
        == "담당자가 가상물산에 받은 파일 2개를 넣었습니다(11월분, 12월분)"
    assert base64 and _upload_line("가상물산", {"ok": False}) == ""


def test_walk11_low_screen_note_lines_do_not_trip_on_other_shapes():
    """직접 하신 일 표는 길마다 다 만든다 — 처리하기 결과(files 가 수)에도 넘어지지 않는다(화면 시험에서 '처리 중 문제')."""
    from kafa.screen.server import _more_lines
    lines = _more_lines("가상상사", {}, {"ok": True, "files": 3, "attached": "x", "months": 5})
    assert lines["/api/prepare"].startswith("담당자가 가상상사 처리하기를 했습니다")
    assert lines["/api/upload"] == "담당자가 가상상사에 받은 파일 1개를 넣었습니다"
