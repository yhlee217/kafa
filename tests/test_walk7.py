"""전체 시스템 일곱 번째 써 보기 — 높음 · 그와 묶인 중간 고침(2026-12-26). 합성 값만."""
import os
import time

import openpyxl
import pytest

from kafa.desk import Paths
from kafa.screen import actions as a
from kafa.screen.server import Ctx, run_finish, run_prepare, save_changes, sheet_state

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


def _todo(vendor, bizno, 일자, 합계):
    return ["2026", 일자, "A", vendor, "법인", "", 합계 - 합계 // 11, 합계 // 11, 0, 합계,
            "공제", "제조", "인쇄", "카과", "", "", "", "미추천", bizno]


def _ctx(tmp_path):
    base = tmp_path / "kafa"
    Paths(base).ensure()
    return Ctx(base=base), base


@pytest.fixture
def nov(monkeypatch):
    from kafa import progress as pg
    monkeypatch.setattr(pg, "default_period", lambda today=None: "2026-11")


def _build(ctx, base, client, fname, rows):
    _xlsx(base / "1_받은자료" / client / fname, rows)
    run_prepare(ctx)
    got = [r for r in sheet_state(ctx)["rows"] if r["client"] == client]
    save_changes(ctx, [{"file": r["file"], "row": r["row"], "chosen": "소모품비"} for r in got])
    res = run_finish(ctx, client=client, reviewed=[r["key"] for r in got], period="2026-11")
    assert res["ok"], res
    return res


def _ups(ctx, client="가상상사"):
    return {u["name"]: u["marked"] for u in a.list_uploads(ctx) if u["display"] == client and u["period"] == "2026-11"}


def _age(path, sec=120):
    """파일 시각을 앞으로 — 같은 분 안에서 표시 · 새 파일이 겹치지 않게."""
    t = time.time() - sec
    os.utime(path, (t, t))


# ── 높음: 새 업로드본을 만들어도 이미 올린 파일의 '올렸음'은 그대로(파일마다 기억) ──

def test_new_upload_keeps_uploaded_marks_per_file(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    a.add_client_folder(ctx, "가상상사")
    for i, (v, b, d) in enumerate([("가상인쇄", "222-22-22227", "11-05"), ("가상약국", "333-33-33336", "11-08"),
                                   ("가상철물", "222-22-22227", "11-11")]):
        _build(ctx, base, "가상상사", f"11월_{i}.xlsx", [_todo(v, b, d, 22000 + i * 1100)])
    up = a._paths(ctx).uploads / "가상상사" / "2026-11"
    for f in up.glob("*.xls"):
        _age(f)
    a.progress_mark(ctx, "가상상사", "2026-11", True)              # 3개 모두 올렸음
    assert all(_ups(ctx).values()) and len(_ups(ctx)) == 3
    # 새 자료 — 처리하면 달 표시는 풀리고(새 건), 업로드본 3개의 '올렸음'은 남는다
    r = _build(ctx, base, "가상상사", "11월_추가.xlsx", [_todo("가상문구", "333-33-33336", "11-20", 7700)])
    marks = _ups(ctx)
    assert len(marks) == 4 and sum(1 for v in marks.values() if v) == 3
    new = [n for n, v in marks.items() if not v]
    assert len(new) == 1 and "추가" in new[0]
    assert r["already"] == [{"client": "가상상사", "period": "2026-11", "done": 3}]   # 결과 창: 이미 올린 3개는 다시 올리지 마세요
    me = next(c for c in a.progress(ctx, "2026-11")["clients"] if c["client"] == "가상상사")
    assert me["stage"] == "upload" and me["uploads"] == 4 and me["uploads_done"] == 3
    assert "4개 중 1개 남음" in me["label"]
    st = a.upload_month_state(ctx, "2026-11")["clients"]["가상상사"]
    assert st == {"marked": "", "files": 4, "done": 3, "rows": 4}   # 건수도(열 번째 써 보기 낮음)
    # 새 파일만 지워도 앞 3개는 그대로
    a.remove_upload(ctx, "가상상사", "2026-11", new[0])
    assert sum(1 for v in _ups(ctx).values() if v) == 3
    # 되살리면 새 파일은 '올리세요' 그대로
    item = next(i for i in a.trash_list(ctx)["items"] if i.get("sub") == "업로드본")
    a.trash_restore(ctx, item["id"])
    assert _ups(ctx)[new[0]] == "" and sum(1 for v in _ups(ctx).values() if v) == 3


def test_mark_undo_and_single_unmark_touch_only_those_files(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    a.add_client_folder(ctx, "가상상사")
    _build(ctx, base, "가상상사", "11월_0.xlsx", [_todo("가상인쇄", "222-22-22227", "11-05", 22000)])
    _build(ctx, base, "가상상사", "11월_1.xlsx", [_todo("가상약국", "333-33-33336", "11-08", 5500)])
    up = a._paths(ctx).uploads / "가상상사" / "2026-11"
    first, second = sorted(f.name for f in up.glob("*.xls"))
    for f in up.glob("*.xls"):
        _age(f)
    from kafa import progress as pg
    pg.mark_files(a._paths(ctx).internal, a._paths(ctx).uploads, "가상상사", "2026-11", True)
    pg.mark_files(a._paths(ctx).internal, a._paths(ctx).uploads, "가상상사", "2026-11", False, [second])   # 앞 파일만 올렸음
    # 달 표시 — 새로 표시한 파일만 돌려준다(되돌리기는 그 파일만)
    got = a.progress_mark(ctx, "가상상사", "2026-11", True)
    assert got["files"] == [second]
    a.progress_mark(ctx, "가상상사", "2026-11", False, [second])
    assert _ups(ctx)[first] and not _ups(ctx)[second]
    # 파일 하나 풀기 — 그 파일만
    a.progress_mark(ctx, "가상상사", "2026-11", True)
    a.progress_mark(ctx, "가상상사", "2026-11", False, [first])
    assert not _ups(ctx)[first] and _ups(ctx)[second]
    # 이름 없이 풀면 달 표시만 — 파일 표시는 그대로(검토 뒤 고침), '이 달 전체 풀기'(all)만 그 달 모두
    a.progress_mark(ctx, "가상상사", "2026-11", True)
    a.progress_mark(ctx, "가상상사", "2026-11", False)
    assert all(_ups(ctx).values())
    assert not (pg.load_marks(a._paths(ctx).internal).get("2026-11") or {}).get("가상상사")
    a.progress_mark(ctx, "가상상사", "2026-11", False, all_files=True)
    assert not any(_ups(ctx).values())


def test_upload_made_after_month_mark_is_not_marked(tmp_path, nov):
    """대조표 · 위하고에서 끝낸 달에 만든 업로드본은 올리지 않았다 — '올렸음'이 아니다(일곱 번째 써 보기 중간)."""
    import json
    ctx, base = _ctx(tmp_path)
    a.add_client_folder(ctx, "가상상사")
    _xlsx(base / "1_받은자료" / "가상상사" / "11월.xlsx", [_todo("가상인쇄", "222-22-22227", "11-05", 22000)])
    run_prepare(ctx)
    internal = a._paths(ctx).internal
    (internal / "progress.json").write_text(json.dumps({"2026-11": {"가상상사": "2026-11-30 09:00"}}), encoding="utf-8")
    st = a.upload_month_state(ctx, "2026-11")["clients"]["가상상사"]
    assert st["marked"] and st["files"] == 0                     # 확인 창이 '이미 끝으로 표시'를 알린다
    got = [r for r in sheet_state(ctx)["rows"] if r["client"] == "가상상사"]
    save_changes(ctx, [{"file": r["file"], "row": r["row"], "chosen": "소모품비"} for r in got])
    res = run_finish(ctx, client="가상상사", reviewed=[r["key"] for r in got], period="2026-11")
    assert res["month_done"] == [{"client": "가상상사", "period": "2026-11"}]
    assert not any(_ups(ctx).values())
    # 만든 때는 kafa 의 만든 기록으로 — 파일 시각을 앞으로 돌려도(엑셀 저장 · 복사) '올렸음'이 되지 않는다
    f = next((a._paths(ctx).uploads / "가상상사" / "2026-11").glob("*.xls"))
    old = time.mktime(time.strptime("2026-11-29 10:00", "%Y-%m-%d %H:%M"))
    os.utime(f, (old, old))
    assert _ups(ctx)[f.name] == ""
    # 예전(달로만 표시한) 기록 · 만든 기록이 없는 파일 — 표시 전에 만든 파일은 '올렸음', 달 표시를 풀 때 파일 표시로 남는다
    from kafa import progress as pg
    pg.file_builds_path(internal, "가상상사").unlink()
    assert _ups(ctx)[f.name] == "2026-11-30 09:00"
    pg.freeze_file_marks(internal, a._paths(ctx).uploads, "가상상사", "2026-11", "2026-11-30 09:00")
    pg.set_mark(internal, "2026-11", "가상상사", False)
    assert _ups(ctx)[f.name]


def test_file_marks_follow_rename_and_merge_and_undo_uses_the_file(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상A", {}, new=True)
    a.client_save(ctx, "가상B", {}, new=True)
    _build(ctx, base, "가상A", "11월.xlsx", [_todo("가상인쇄", "222-22-22227", "11-05", 22000)])
    _build(ctx, base, "가상B", "11월.xlsx", [_todo("가상약국", "333-33-33336", "11-08", 5500)])
    for f in a._paths(ctx).uploads.rglob("*.xls"):
        _age(f)
    a.progress_mark(ctx, "가상B", "2026-11", True)
    a.rename_client(ctx, "가상B", "가상C")
    assert all(_ups(ctx, "가상C").values()) and _ups(ctx, "가상C")
    a.merge_clients(ctx, "가상C", "가상A", same_ok=True)
    marks = _ups(ctx, "가상A")
    assert len(marks) == 2 and sum(1 for v in marks.values() if v) == 1   # 가상C 에서 온 파일만 '올렸음'
    done = next(n for n, v in marks.items() if v)
    left = next(n for n, v in marks.items() if not v)
    with pytest.raises(a.ActionError, match="올렸음"):
        a.undo_upload(ctx, "가상A", "2026-11", done)
    # 같은 달 다른 파일이 '올렸음'이어도 올리지 않은 파일은 되돌리기에 막히지 않는다(올렸음 표시 때문에)
    try:
        a.undo_upload(ctx, "가상A", "2026-11", left)
    except a.ActionError as e:
        assert "올렸음" not in str(e)


def test_file_marks_survive_client_delete_and_restore(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상A", {}, new=True)
    _build(ctx, base, "가상A", "11월.xlsx", [_todo("가상인쇄", "222-22-22227", "11-05", 22000)])
    for f in a._paths(ctx).uploads.rglob("*.xls"):
        _age(f)
    a.progress_mark(ctx, "가상A", "2026-11", True)
    a.remove_client(ctx, "가상A")
    assert not _ups(ctx, "가상A")
    item = next(i for i in a.trash_list(ctx)["items"] if i.get("kind") == "수임처")
    a.trash_restore(ctx, item["id"])
    marks = _ups(ctx, "가상A")
    assert marks and all(marks.values())


# ── 중간: 같은 이름이 두 코드에 있는 계정표 — 코드마다 남는다 ──

def _chart_b64(rows):
    import base64
    import io
    buf = io.BytesIO()
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "계정과목"
    ws.append(["코드", "계정과목명", "구분", "사용여부", "차대구분", "표준코드"])
    for r in rows:
        ws.append(r)
    wb.save(buf)
    return base64.b64encode(buf.getvalue()).decode()


def test_two_codes_with_one_name_both_stay(tmp_path):
    from kafa.config_loader import load_account_codes, using_client
    ctx, _ = _ctx(tmp_path)
    a.add_client_folder(ctx, "다온인쇄")
    rows = [[533, "외 주 가 공 비", "일반", "사용", "차변", 533], [534, "외주가공비", "일반", "사용", "차변", 534],
            [830, "소모품비", "일반", "사용", "차변", 830]]
    pv = a.client_accounts_preview(ctx, "다온인쇄", "추출.xlsx", _chart_b64(rows))
    same = pv["same_name"]
    assert same and same[0]["codes"] == [533, 534]
    labels = dict(zip(same[0]["codes"], same[0]["labels"]))
    assert labels == {533: "(제)외주가공비", 534: "(제)외주가공비(534)"}   # 미리보기가 실제로 고를 이름을 그대로
    a.client_accounts_import(ctx, "다온인쇄", "추출.xlsx", _chart_b64(rows))
    with using_client("다온인쇄"):
        codes = load_account_codes()
    assert codes["(제)외주가공비"] == 533 and codes["(제)외주가공비(534)"] == 534
    assert "(제)시험비" not in codes                                   # 이 수임처에서는 534 가 외주가공비
    chart = a.account_chart(ctx, "다온인쇄")["rows"]
    got = {r["code"]: r["name"] for r in chart}
    assert got[533] == "(제)외주가공비" and got[534] == "(제)외주가공비(534)"
    summ = a.client_detail(ctx, "다온인쇄")["accounts"]
    assert any(x["code"] == 534 and x["name"] == "(제)외주가공비(534)" for x in summ["renamed"])
    assert any(x["code"] == 534 and x["name"] == "(제)외주가공비(534)" for x in pv["renamed"])   # 미리보기와 상세의 셈이 같다
    from kafa.clients import resolve_account_text
    from kafa.desk import _names
    with using_client("다온인쇄"):
        assert _names(None)[534] == "(제)외주가공비(534)" and _names(None)[533] == "(제)외주가공비"   # 전표 검토 코드 입력 · 목록
        assert resolve_account_text("(제)외주가공비(534)")[0] == 534
        assert resolve_account_text("534")[0] == 534


# ── 중간: 계정을 추가하면 확정한 건이 풀린다 — 묻고 · 까닭을 말하고 · 셈이 같게 ──

def test_adding_an_account_on_a_used_code_says_what_unconfirms(tmp_path, nov):
    from kafa.screen import reviewed_store
    ctx, base = _ctx(tmp_path)
    a.add_client_folder(ctx, "다온인쇄")
    _xlsx(base / "1_받은자료" / "다온인쇄" / "11월.xlsx",
          [_todo("가상문구", "222-22-22227", "11-05", 22000), _todo("가상종이", "333-33-33336", "11-08", 5500),
           _todo("가상약국", "333-33-33336", "11-09", 3300)])
    run_prepare(ctx)
    rows = sheet_state(ctx)["rows"]
    save_changes(ctx, [{"file": r["file"], "row": r["row"], "chosen": "(판)소모품비" if i < 2 else "(판)복리후생비"} for i, r in enumerate(rows)])
    rows = sheet_state(ctx)["rows"]
    internal = a._paths(ctx).internal
    reviewed_store.update(internal, put={r["key"]: f"{r['date']}|{r['total']}" for r in rows})
    got = a.client_accounts_add(ctx, "다온인쇄", "인쇄재료비", "830")
    assert got["exists"]["code"] == 830
    assert got["affected"] == {"rows": 2, "confirmed": 2, "names": ["(판)소모품비"]}   # 확인 창: 확정한 2건이 다시 확인할 건으로
    done = a.client_accounts_add(ctx, "다온인쇄", "인쇄재료비", "830", force=True)
    assert done["ok"] and done["recheck"] == 2 and done["unconfirmed"] == 2
    moved = [r for r in sheet_state(ctx)["rows"] if r["chosen"] == "(판)소모품비"]
    assert len(moved) == 2 and set(done["changed_keys"]) >= {r["key"] for r in moved}
    marks = reviewed_store.load(internal)
    assert not any(r["key"] in marks for r in moved)                 # 확정 표시도 거둠 — 건수 · 상세가 같게
    assert len(marks) == 1                                           # 복리후생비 건은 그대로
    prob = moved[0]["problem"]
    assert "830의 이름을 '(판)인쇄재료비'로 바꿔 써서" in prob["message"] and prob["register"] is None   # '등록하세요'가 아니라 실제 까닭
    # 가져오기 미리보기도 같은 셈
    pv = a.client_accounts_preview(ctx, "다온인쇄", "추출.xlsx", _chart_b64([[811, "직원복지비", "일반", "사용", "차변", 811]]))
    assert pv["affected"] == {"rows": 1, "confirmed": 1, "names": ["(판)복리후생비"]}
    assert len(reviewed_store.load(internal)) == 1                    # 미리보기는 아무것도 바꾸지 않는다
    imp = a.client_accounts_import(ctx, "다온인쇄", "추출.xlsx", _chart_b64([[811, "직원복지비", "일반", "사용", "차변", 811]]))
    assert imp["recheck"] == 1 and imp["unconfirmed"] == 1 and not reviewed_store.load(internal)


# ── 검토 뒤 고침(2026-12-26): 올렸음 표시가 말없이 '올리세요'로 돌아가지 않게 ──

def _set_json(path, data):
    import json
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def _three(ctx, base, client="가상상사"):
    for i, (v, b, d) in enumerate([("가상인쇄", "222-22-22227", "11-05"), ("가상약국", "333-33-33336", "11-08"),
                                   ("가상철물", "222-22-22227", "11-11")]):
        _build(ctx, base, client, f"11월_{i}.xlsx", [_todo(v, b, d, 22000 + i * 1100)])
    return sorted(f.name for f in (a._paths(ctx).uploads / client / "2026-11").glob("*.xls"))


def test_legacy_month_mark_is_frozen_before_marking_again(tmp_path, nov):
    """예전(달로만 표시) 기록의 달을 다시 표시하면 이미 올린 파일은 '새로 표시한 파일'이 아니다 — [되돌리기]가 그 파일을 풀지 않는다(1).
    이름 없이 풀면 달 표시만 — 이미 올린 파일 표시는 남는다(2)."""
    from kafa import progress as pg
    ctx, base = _ctx(tmp_path)
    a.add_client_folder(ctx, "가상상사")
    n0, n1, n2 = _three(ctx, base)
    internal = a._paths(ctx).internal
    _set_json(pg.file_builds_path(internal, "가상상사"), {f"2026-11/{n0}": "2026-11-20 10:00:00", f"2026-11/{n1}": "2026-11-21 10:00:00",
                                                         f"2026-11/{n2}": "2026-11-28 10:00:00"})
    _set_json(internal / "progress.json", {"2026-11": {"가상상사": "2026-11-25 09:00"}})   # 앞 둘을 올린 뒤 달로만 표시한 예전 기록
    assert [bool(_ups(ctx)[n]) for n in (n0, n1, n2)] == [True, True, False]
    got = a.progress_mark(ctx, "가상상사", "2026-11", True)
    assert got["files"] == [n2]                                    # 새로 표시한 것은 셋째 파일뿐
    a.progress_mark(ctx, "가상상사", "2026-11", False, got["files"])   # 알림의 [되돌리기]
    assert [bool(_ups(ctx)[n]) for n in (n0, n1, n2)] == [True, True, False]
    # 예전 기록의 달을 이름 없이 풀어도(대조표 되돌리기 · 다른 길) 앞 둘은 '올렸음' 그대로
    _set_json(pg.file_marks_path(internal, "가상상사"), {})
    _set_json(internal / "progress.json", {"2026-11": {"가상상사": "2026-11-25 09:00"}})
    assert a.progress_mark(ctx, "가상상사", "2026-11", False)["files"] == []
    assert [bool(_ups(ctx)[n]) for n in (n0, n1, n2)] == [True, True, False]
    # '이 달 전체 풀기'(화면이 먼저 묻는다)만 모두 푼다
    a.progress_mark(ctx, "가상상사", "2026-11", False, all_files=True)
    assert not any(_ups(ctx).values())


def test_merge_keeps_both_sides_legacy_month_marks(tmp_path, nov):
    """합치기 — 두 수임처 모두 예전(달로만 표시) 기록이면 둘 다 파일 표시로 남긴 뒤 합친다(3)."""
    from kafa import progress as pg
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상A", {}, new=True)
    a.client_save(ctx, "가상B", {}, new=True)
    _build(ctx, base, "가상A", "A11월.xlsx", [_todo("가상인쇄", "222-22-22227", "11-05", 22000)])
    _build(ctx, base, "가상B", "B11월.xlsx", [_todo("가상약국", "333-33-33336", "11-08", 5500)])
    internal = a._paths(ctx).internal
    na = next((a._paths(ctx).uploads / "가상A" / "2026-11").glob("*.xls")).name
    nb = next((a._paths(ctx).uploads / "가상B" / "2026-11").glob("*.xls")).name
    _set_json(pg.file_builds_path(internal, "가상A"), {f"2026-11/{na}": "2026-11-20 10:00:00"})
    _set_json(pg.file_builds_path(internal, "가상B"), {f"2026-11/{nb}": "2026-11-27 10:00:00"})
    # 남길 쪽(A)은 11-21, 없앨 쪽(B)은 11-28 에 달로만 표시 — 합친 뒤 A 의 표시만 남으면 B 파일(11-27 만듦)이 '올리세요'로 돌아갔다
    _set_json(internal / "progress.json", {"2026-11": {"가상A": "2026-11-21 09:00", "가상B": "2026-11-28 09:00"}})
    assert _ups(ctx, "가상A")[na] and _ups(ctx, "가상B")[nb]
    a.merge_clients(ctx, "가상B", "가상A", same_ok=True)
    marks = _ups(ctx, "가상A")
    assert set(marks) == {na, nb} and all(marks.values())


def test_restore_merges_file_marks_and_follows_renamed_uploads(tmp_path, nov):
    """수임처를 지웠다가 같은 이름으로 다시 만든 뒤 되살리기 — 업로드본 표시는 지금 것과 합치고, '(되살림)'이 붙은 업로드본도 표시를
    가져간다. 'upload_marks (되살림).json'이 따로 남지 않는다(4)."""
    from kafa import progress as pg
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상A", {}, new=True)
    _build(ctx, base, "가상A", "11월.xlsx", [_todo("가상인쇄", "222-22-22227", "11-05", 22000)])
    old = next((a._paths(ctx).uploads / "가상A" / "2026-11").glob("*.xls")).name
    a.progress_mark(ctx, "가상A", "2026-11", True)
    a.remove_client(ctx, "가상A")
    a.client_save(ctx, "가상A", {}, new=True)                       # 같은 이름으로 다시 — 같은 이름 업로드본(올리지 않음) · 다른 파일(올렸음)
    _build(ctx, base, "가상A", "11월.xlsx", [_todo("가상인쇄", "222-22-22227", "11-05", 22000)])
    _build(ctx, base, "가상A", "11월_b.xlsx", [_todo("가상약국", "333-33-33336", "11-08", 5500)])
    other = next(n for n in _ups(ctx, "가상A") if n != old)
    internal = a._paths(ctx).internal
    pg.save_file_marks(internal, "가상A", {f"2026-11/{other}": "2099-01-01 00:00:00"})
    assert not _ups(ctx, "가상A")[old] and _ups(ctx, "가상A")[other]
    gid = next(x["id"] for x in a.trash_list(ctx)["items"] if x["sub"] == "수임처묶음")
    res = a.trash_restore(ctx, gid)
    if res.get("ask_merge"):
        res = a.trash_restore(ctx, gid, merge=True)
    assert res["ok"]
    marks = _ups(ctx, "가상A")
    back = next(n for n in marks if "(되살림)" in n)
    assert marks[back] and marks[other] and not marks[old]          # 되살린 옛 파일은 '올렸음', 지금 같은 이름 파일은 그대로 '올리세요'
    state = internal / "가상A" / "_state"
    assert not [f.name for f in state.iterdir() if f.name.startswith(("upload_marks", "upload_builds")) and "되살림" in f.name]


def test_excel_resave_keeps_the_mark_but_a_kafa_rebuild_does_not(tmp_path, nov):
    """엑셀에서 열어 다시 저장(파일 시각만 바뀜)해도 '올렸음' 그대로 — kafa 가 다시 만든 파일만 풀린다(5)."""
    from kafa import progress as pg
    ctx, base = _ctx(tmp_path)
    a.add_client_folder(ctx, "가상상사")
    _build(ctx, base, "가상상사", "11월.xlsx", [_todo("가상인쇄", "222-22-22227", "11-05", 22000)])
    f = next((a._paths(ctx).uploads / "가상상사" / "2026-11").glob("*.xls"))
    a.progress_mark(ctx, "가상상사", "2026-11", True)
    later = time.time() + 3600
    os.utime(f, (later, later))                                      # 엑셀이 다시 저장한 것처럼
    with open(f, "ab") as fh:
        fh.write(b"")
    assert _ups(ctx)[f.name]
    a.progress_mark(ctx, "가상상사", "2026-11", False)                 # 새 자료로 달 표시만 풀린 것처럼
    assert _ups(ctx)[f.name]
    internal = a._paths(ctx).internal
    pg.save_file_marks(internal, "가상상사", {f"2026-11/{f.name}": "2026-11-30 10:00:00"})
    pg.note_file_builds(internal, "가상상사", "2026-11", [f.name])     # 표시한 뒤 kafa 가 같은 이름으로 다시 만들었다
    assert _ups(ctx)[f.name] == ""
    assert a.progress_mark(ctx, "가상상사", "2026-11", True)["files"] == [f.name]


def test_marked_then_deleted_upload_is_not_a_gap(tmp_path, nov):
    """올렸음으로 표시했던 업로드본을 지우면 빠진 건이 아니다(위하고에 이미 있다) — 달 표시가 없어도(6)."""
    from kafa import progress as pg
    ctx, base = _ctx(tmp_path)
    a.add_client_folder(ctx, "가상상사")
    n0, n1, n2 = _three(ctx, base)
    internal = a._paths(ctx).internal
    pg.save_file_marks(internal, "가상상사", {f"2026-11/{n0}": "2099-01-01 00:00:00", f"2026-11/{n1}": "2099-01-01 00:00:00"})
    a.remove_upload(ctx, "가상상사", "2026-11", n0)
    assert a.upload_gaps(ctx) == []
    a.remove_upload(ctx, "가상상사", "2026-11", n2)
    gaps = a.upload_gaps(ctx)
    assert len(gaps) == 1 and gaps[0]["names"] == [n2]


def test_chart_impact_counts_like_what_gets_unconfirmed(tmp_path, nov):
    """계정 추가 확인 창의 건수 — 전표 검토가 고칠 곳을 가리는 셈과 같게. 코드('830')로 고른 건은 추가 뒤에도 고를 수 있어 세지 않고,
    이름 일부('소모품비')는 실제로 풀리는 대로 센다(10)."""
    from kafa.screen import reviewed_store
    ctx, base = _ctx(tmp_path)
    a.add_client_folder(ctx, "다온인쇄")
    _xlsx(base / "1_받은자료" / "다온인쇄" / "11월.xlsx",
          [_todo("가상문구", "222-22-22227", "11-05", 22000), _todo("가상종이", "333-33-33336", "11-08", 5500),
           _todo("가상약국", "333-33-33336", "11-09", 3300)])
    run_prepare(ctx)
    rows = sheet_state(ctx)["rows"]
    # 엑셀에서 전표 검토의 확정 계정 칸에 코드 · 이름 일부를 직접 적은 것처럼
    from kafa.desk import find_sheet
    sheet = find_sheet(a._paths(ctx))
    wb = openpyxl.load_workbook(sheet)
    ws = wb.worksheets[0]
    col = next(c.column for c in ws[1] if c.value == "확정 계정")
    for r, c in zip(rows, ["830", "소모품비", "(판)복리후생비"]):
        ws.cell(row=r["sheet_row"], column=col, value=c)
    wb.save(sheet)
    rows = sheet_state(ctx)["rows"]
    assert sorted(r["chosen"] for r in rows) == sorted(["830", "소모품비", "(판)복리후생비"]) and not any(r.get("problem") for r in rows)
    internal = a._paths(ctx).internal
    reviewed_store.update(internal, put={r["key"]: f"{r['date']}|{r['total']}" for r in rows})
    got = a.client_accounts_add(ctx, "다온인쇄", "인쇄재료비", "830")
    assert got["affected"]["rows"] == 1 and got["affected"]["confirmed"] == 1 and got["affected"]["names"] == ["소모품비"]
    done = a.client_accounts_add(ctx, "다온인쇄", "인쇄재료비", "830", force=True)
    assert done["recheck"] == got["affected"]["rows"] and done["unconfirmed"] == got["affected"]["confirmed"]
