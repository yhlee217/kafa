"""전체 시스템 아홉 번째 써 보기 — 중간(기능 · 숫자) 고침(2026-12-27). 합성 값만."""
import openpyxl
import pytest

from kafa.desk import Paths
from kafa.screen import actions as a
from kafa.screen import reviewed_store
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


def _row(vendor, bizno, 일자, 합계, *, 세액=None, 국세청="공제", 유형="카과", 업태="소매", 종목="잡화", 차변="", 상태="미추천", 연도="2026"):
    tax = 합계 // 11 if 세액 is None else 세액
    return [연도, 일자, "A", vendor, "법인", "", 합계 - tax, tax, 0, 합계,
            국세청, 업태, 종목, 유형, 차변, "", "", 상태, bizno]


def _ctx(tmp_path):
    base = tmp_path / "kafa"
    Paths(base).ensure()
    return Ctx(base=base), base


@pytest.fixture
def nov(monkeypatch):
    from kafa import progress as pg
    monkeypatch.setattr(pg, "default_period", lambda today=None: "2026-11")


def _rows(ctx):
    return {r["vendor"]: r for r in sheet_state(ctx)["rows"]}


def _confirm(ctx, rows):
    a.reviewed_update(ctx, put={r["key"]: f"{r['date']}|{r['total']}" for r in rows})


def _screen_save(ctx):
    """화면 saveReviewed 와 같은 셈 — 전표 검토에 없는 건의 그대로 표시('날짜|합계')는 지우고, 묶어 둔 표시('?…')는 둔다."""
    now = {r["key"] for r in sheet_state(ctx)["rows"]}
    marks = reviewed_store.load(a._paths(ctx).internal)
    drop = [k for k, v in marks.items() if k not in now and not v.startswith("?")]
    if drop:
        a.reviewed_update(ctx, drop=drop)


# ── 중간 ①: 업로드본을 되돌린 뒤 다시 처리해도 앞서 확정한 건은 '확정'으로 돌아온다 ──

def test_undo_upload_keeps_confirmed_rows_after_reprocess(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    a.add_client_folder(ctx, "가상상사")
    _xlsx(base / "1_받은자료" / "가상상사" / "11월.xlsx",
          [_row("가상정육", "333-33-33336", "11-03", 33000, 업태="도소매", 종목="식육"),
           _row("가상문구", "222-22-22227", "11-04", 11000),
           _row("가상꽃집", "444-44-44445", "11-05", 22000),
           _row("가상빈칸", "555-55-55554", "11-06", 5500)])
    run_prepare(ctx)
    rows = _rows(ctx)
    save_changes(ctx, [{"file": rows["가상정육"]["file"], "row": rows["가상정육"]["row"], "chosen": "복리후생비"},
                       {"file": rows["가상문구"]["file"], "row": rows["가상문구"]["row"], "chosen": "소모품비"},
                       {"file": rows["가상꽃집"]["file"], "row": rows["가상꽃집"]["row"], "chosen": "소모품비", "type_chosen": "일반"}])
    rows = _rows(ctx)
    _confirm(ctx, rows.values())                        # 넷 다 확정(가상빈칸은 계정을 비운 채)
    res = run_finish(ctx, client="가상상사", reviewed=[r["key"] for r in rows.values()], period="2026-11")
    assert res["ok"], res
    _screen_save(ctx)                                   # 그 뒤 다른 건을 확정하며 화면이 표시를 저장한다
    up = next((a._paths(ctx).uploads / "가상상사" / "2026-11").glob("*.xls"))
    got = a.undo_upload(ctx, "가상상사", "2026-11", up.name)
    assert got["ok"]
    run_prepare(ctx)
    marks = reviewed_store.load(a._paths(ctx).internal)
    after = _rows(ctx)
    for v in ("가상정육", "가상문구", "가상꽃집"):
        assert after[v]["chosen"], v
        assert a.reviewed_done(marks, after[v]), v
    assert not after["가상빈칸"]["chosen"] and not a.reviewed_done(marks, after["가상빈칸"])


# ── 중간 ③: 프로그램이 만든 요청서를 되받으면 같은 날 · 같은 금액 두 건도 그 건에 붙는다 ──

def _naver_two(tmp_path):
    ctx, base = _ctx(tmp_path)
    a.add_client_folder(ctx, "가상상회")
    _xlsx(base / "1_받은자료" / "가상상회" / "11월.xlsx",
          [_row("네이버파이낸셜", "555-55-55556", "11-12", 15000, 업태="서비스", 종목="전자지급결제대행"),
           _row("네이버파이낸셜", "555-55-55556", "11-12", 15000, 업태="서비스", 종목="전자지급결제대행"),
           _row("가상문구", "222-22-22227", "11-04", 11000)])
    run_prepare(ctx)
    return ctx, base


def _fill_request(path, answers, *, drop_key=False):
    wb = openpyxl.load_workbook(path)
    ws = wb["자료요청"]
    head = next(r for r in range(1, ws.max_row + 1) if ws.cell(r, 1).value == "결제일")
    cols = {ws.cell(head, c).value: c for c in range(1, ws.max_column + 1)}
    for i, (m, p) in enumerate(answers, start=1):
        ws.cell(head + i, cols["실제 구입처"], m)
        ws.cell(head + i, cols["무엇을 구입"], p)
        if drop_key and "kafa 열쇠" in cols:
            ws.cell(head + i, cols["kafa 열쇠"]).value = None
    wb.save(path)


def test_request_sheet_round_trip_links_same_day_same_amount(tmp_path, nov):
    import base64
    ctx, base = _naver_two(tmp_path)
    got = a.pg_request_export(ctx, "가상상회")
    path = base / "5_대행사조회" / "자료요청" / got["file"]
    wb = openpyxl.load_workbook(path)
    ws = wb["자료요청"]
    head = next(r for r in range(1, ws.max_row + 1) if ws.cell(r, 1).value == "결제일")
    keycol = next(c for c in range(1, ws.max_column + 1) if ws.cell(head, c).value == "kafa 열쇠")
    assert ws.column_dimensions[openpyxl.utils.get_column_letter(keycol)].hidden
    _fill_request(path, [("가상문구나라", "볼펜"), ("가상원두몰", "원두")])
    res = a.pg_answers_import(ctx, path.name, base64.b64encode(path.read_bytes()).decode())
    assert res["attached"] == 2 and res["unmatched"] == 0 and not res["ambiguous"], res
    memos = sorted(r["memo"] for r in sheet_state(ctx)["rows"] if r["vendor"].startswith("네이버"))
    assert any("가상문구나라" in m for m in memos) and any("가상원두몰" in m for m in memos)


def test_request_without_key_says_which_answers_are_ambiguous(tmp_path, nov):
    import base64
    ctx, base = _naver_two(tmp_path)
    got = a.pg_request_export(ctx, "가상상회")
    path = base / "5_대행사조회" / "자료요청" / got["file"]
    _fill_request(path, [("가상문구나라", "볼펜"), ("가상원두몰", "원두")], drop_key=True)
    res = a.pg_answers_import(ctx, path.name, base64.b64encode(path.read_bytes()).decode())
    assert res["attached"] == 0 and res["unmatched"] == 0
    assert len(res["ambiguous"]) == 2 and res["ambiguous"][0]["count"] == 2


# ── 중간 ④: 업로드본 목록의 한 줄만 '올렸음'으로 ──

def test_mark_one_upload_file_only(tmp_path, nov):
    from kafa import progress as pg
    ctx, base = _ctx(tmp_path)
    a.add_client_folder(ctx, "가상인쇄")
    d = a._paths(ctx).uploads / "가상인쇄" / "2026-11"
    d.mkdir(parents=True)
    for n in ("가상인쇄_11월_upload.xls", "가상인쇄_11월_추가_upload.xls"):
        (d / n).write_bytes(b"x")
    got = a.progress_mark(ctx, "가상인쇄", "2026-11", True, names=["가상인쇄_11월_upload.xls"])
    assert got["files"] == ["가상인쇄_11월_upload.xls"] and got["left_files"] == ["가상인쇄_11월_추가_upload.xls"]
    internal = a._paths(ctx).internal
    assert not (pg.load_marks(internal).get("2026-11") or {}).get("가상인쇄")     # 남은 파일이 있으니 달은 '끝'이 아니다
    fm = pg.load_file_marks(internal, "가상인쇄")
    assert set(fm) == {"2026-11/가상인쇄_11월_upload.xls"}
    got = a.progress_mark(ctx, "가상인쇄", "2026-11", True, names=["가상인쇄_11월_추가_upload.xls"])
    assert got["left_files"] == [] and (pg.load_marks(internal).get("2026-11") or {}).get("가상인쇄")


# ── 중간 ⑤: 합치기 — 전표 검토 건이 남은 쪽은 첫 창(미리보기)에서 바로 알린다 ──

def test_merge_preview_reports_pending_review_rows(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    for n in ("가상푸른", "가상푸른상사"):
        a.add_client_folder(ctx, n)
    _xlsx(base / "1_받은자료" / "가상푸른상사" / "11월.xlsx",
          [_row("가상문구", "222-22-22227", "11-04", 11000), _row("가상꽃집", "444-44-44445", "11-05", 22000)])
    run_prepare(ctx)
    rows = [r for r in sheet_state(ctx)["rows"] if r["client"] == "가상푸른상사"]
    _confirm(ctx, rows[:1])
    pv = a.merge_preview(ctx, "가상푸른상사", "가상푸른")
    assert pv["pending"] == {"가상푸른상사": {"rows": 2, "done": 1}}
    with pytest.raises(a.ActionError) as e:
        a.merge_clients(ctx, "가상푸른상사", "가상푸른")
    msg = str(e.value)
    assert "전표 검토 2건(확정 1)" in msg and "처리하기를 다시" not in msg


# ── 중간 ⑥: 자동 실행 예약 · 일정이 이름 바꾸기 · 합치기를 따라간다 ──

def test_schedule_follows_rename_and_merge(tmp_path, nov):
    from kafa import schedule
    from kafa.screen import assistant_actions as asst
    ctx, base = _ctx(tmp_path)
    for n in ("가상상사", "가상인쇄"):
        a.add_client_folder(ctx, n)
    internal = a._paths(ctx).internal
    schedule.add_run(internal, kind="prepare", when={"repeat": "once", "date": "2027-01-05", "time": "14:00"}, clients=["가상상사"])
    schedule.add_run(internal, kind="prepare", when={"repeat": "monthly", "day": 16, "time": "09:00"}, clients=["가상인쇄", "가상상사"])
    schedule.add_event(internal, date_="2027-01-06", title="가상 미팅", client="가상인쇄")
    assert a.remove_preview(ctx, ["가상인쇄"])["schedule"] == {"runs": 1, "events": 1}
    a.rename_client(ctx, "가상상사", "가상물산")
    runs = schedule.load(internal)["runs"]
    assert [r["clients"] for r in runs] == [["가상물산"], ["가상물산", "가상인쇄"]]
    a.merge_clients(ctx, "가상인쇄", "가상물산", same_ok=True)
    data = schedule.load(internal)
    assert [r["clients"] for r in data["runs"]] == [["가상물산"], ["가상물산"]]
    assert data["events"][0]["client"] == "가상물산"
    assert all(not r["missing"] for r in asst.state(ctx)["runs"])
    schedule.add_run(internal, kind="prepare", when={"repeat": "monthly", "day": 3, "time": "09:00"}, clients=["가상없는곳"])
    assert [r["missing"] for r in asst.state(ctx)["runs"] if r["missing"]] == [["가상없는곳"]]


# ── 중간 ⑦: 다 끝낸 건(확정 · 업로드본)만 걸린 질문은 'AI에게 물을 것'으로 세지 않고, 자동 묻기도 하지 않는다 ──

def test_ai_question_count_skips_finished_rows(tmp_path, nov, monkeypatch):
    import json

    from kafa.desk import QUESTION_FILE
    from kafa.recommend import claude_auto
    from kafa.recommend.host_picks import KEY_DIR, QUESTION_ROWS
    ctx, base = _ctx(tmp_path)
    a.add_client_folder(ctx, "가상상사")
    _xlsx(base / "1_받은자료" / "가상상사" / "11월.xlsx",
          [_row("가상정육", "333-33-33336", "11-03", 33000), _row("가상문구", "222-22-22227", "11-04", 11000)])
    run_prepare(ctx)
    rows = _rows(ctx)
    paths = a._paths(ctx)
    qfile = paths.claude / QUESTION_FILE
    qfile.write_text(json.dumps({"questions": [{"id": "q1"}, {"id": "q2"}, {"id": "q3"}]}), encoding="utf-8")
    (paths.internal / KEY_DIR).mkdir(parents=True, exist_ok=True)
    (paths.internal / KEY_DIR / QUESTION_ROWS).write_text(json.dumps(
        {"q1": [rows["가상정육"]["key"]], "q2": [rows["가상문구"]["key"]]}), encoding="utf-8")   # q3 은 건 기록 없음 — 그대로 센다
    assert a.claude_state(ctx)["questions"] == 3
    _confirm(ctx, [rows["가상정육"]])                    # 확정한 건(계정이 비어도)만 걸린 질문은 뺀다
    assert a.claude_state(ctx)["questions"] == 2
    asked = {}
    monkeypatch.setattr(a, "claude_auto_ready", lambda c: True)
    monkeypatch.setattr(claude_auto, "ask", lambda f, **k: asked.setdefault("only", k.get("only_ids")) and claude_auto.AutoResult())
    a.claude_auto_ask(ctx)
    assert asked["only"] == ["q2", "q3"]
    from kafa.desk import find_sheet
    find_sheet(paths).unlink()                          # 모두 업로드본으로 가 전표 검토가 없다
    assert a.claude_state(ctx)["questions"] == 1
    assert a.overview(ctx)["questions"] == 1


# ── 중간 ②: 다른 달 파일은 칸을 바꾸지 않고 배지로만 ──

def test_next_month_file_keeps_upload_column(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    a.add_client_folder(ctx, "가상상사")
    _xlsx(base / "1_받은자료" / "가상상사" / "11월.xlsx", [_row("가상문구", "222-22-22227", "11-04", 11000)])
    run_prepare(ctx)
    rows = _rows(ctx)
    save_changes(ctx, [{"file": rows["가상문구"]["file"], "row": rows["가상문구"]["row"], "chosen": "소모품비"}])
    assert run_finish(ctx, client="가상상사", reviewed=[rows["가상문구"]["key"]], period="2026-11")["ok"]
    _xlsx(base / "1_받은자료" / "가상상사" / "12월.xlsx", [_row("가상약국", "333-33-33336", "12-03", 5500)])
    me = next(c for c in a.progress(ctx, "2026-11")["clients"] if c["client"] == "가상상사")
    assert me["stage"] == "upload", me                   # '업로드 대기' 그대로 — [위하고에 올렸어요]도 남는다
    assert me["waiting_late"] == {"2026-12": 1} and me["waiting_own"] == 0


# ── 반박 검토 뒤 ①: 요청서 숨은 열쇠의 건이 지금 없으면 날짜 · 금액이 같은 다른 건에 잇지 않는다 ──

def test_request_answer_for_gone_row_does_not_land_on_twin(tmp_path, nov):
    import base64
    ctx, base = _naver_two(tmp_path)
    got = a.pg_request_export(ctx, "가상상회")
    path = base / "5_대행사조회" / "자료요청" / got["file"]
    naver = [r for r in sheet_state(ctx)["rows"] if r["vendor"].startswith("네이버")]
    _fill_request(path, [("가상문구나라", "볼펜"), ("가상원두몰", "원두")])
    save_changes(ctx, [{"file": naver[0]["file"], "row": naver[0]["row"], "exclude": True}])   # 한 건은 '올리지 않음'
    res = a.pg_answers_import(ctx, path.name, base64.b64encode(path.read_bytes()).decode())
    assert res["attached"] == 1, res
    assert [x["merchant"] for x in res["gone"]] == ["가상문구나라"], res
    assert res["unmatched"] == 0 and not res["ambiguous"]
    left = next(r for r in sheet_state(ctx)["rows"] if r["key"] == naver[1]["key"])
    assert "가상원두몰" in left["memo"] and "가상문구나라" not in left["memo"]


def test_link_answers_tx_without_candidate_keeps_fallback_only_for_rows_without_tx():
    from kafa.lookup.ask import gone_answers, link_answers
    row = {"key": "가상/11월.xlsx#2", "client": "가상", "date": "2026-11-12", "total": "15000", "vendor": "네이버파이낸셜"}
    ans = {"client": "가상", "date": "2026-11-12", "amount": 15000, "site": "네이버페이", "merchant": "가상문구나라", "tx": "T1"}
    assert link_answers([{**row, "tx": "T2"}], [ans]) == {}
    assert gone_answers([{**row, "tx": "T2"}], [ans], {})[0]["merchant"] == "가상문구나라"
    assert list(link_answers([row], [ans])) == [row["key"]]          # 열쇠가 없는 전표 검토(예전 것) — 하나뿐이면 예전처럼 잇는다


# ── 반박 검토 뒤 ②: 화면에서 한 건에 적은 답이 같은 날 같은 금액 다른 건의 답을 지우지 않는다 ──

def test_screen_answer_does_not_replace_twin_request_answer(tmp_path, nov):
    import base64
    import json
    ctx, base = _naver_two(tmp_path)
    got = a.pg_request_export(ctx, "가상상회")
    path = base / "5_대행사조회" / "자료요청" / got["file"]
    _fill_request(path, [("가상문구나라", "볼펜"), ("가상원두몰", "원두")])
    a.pg_answers_import(ctx, path.name, base64.b64encode(path.read_bytes()).decode())
    naver = {r["key"]: r for r in sheet_state(ctx)["rows"] if r["vendor"].startswith("네이버")}
    k1 = next(k for k, r in naver.items() if "가상문구나라" in r["memo"])
    k2 = next(k for k in naver if k != k1)
    res = a.pg_answer_add(ctx, "가상상회", [{"key": k1, "merchant": "가상문구나라", "product": "볼펜 · 공책"}])
    assert res["memo"] == 1, res
    stored = json.loads((a._paths(ctx).internal / a.ANSWERS_FILE).read_text(encoding="utf-8"))["answers"]
    assert {x["merchant"] for x in stored} == {"가상문구나라", "가상원두몰"}
    assert any(x.get("product") == "원두" for x in stored)
    rows = {r["key"]: r for r in sheet_state(ctx)["rows"]}
    assert "볼펜 · 공책" in rows[k1]["memo"] and "가상원두몰" in rows[k2]["memo"]
    assert res["changed"] and "볼펜 · 공책" in res["changed"][0]


# ── 반박 검토 뒤 ③: 이름을 바꾼 뒤에도 남은 질문을 AI에게 묻는다(질문 건 기록이 새 이름을 따라간다) ──

def _questions(ctx, rows_of):
    import json

    from kafa.desk import QUESTION_FILE
    from kafa.recommend.host_picks import KEY_DIR, QUESTION_ROWS
    paths = a._paths(ctx)
    (paths.claude / QUESTION_FILE).write_text(json.dumps({"questions": [{"id": q} for q in rows_of]}), encoding="utf-8")
    (paths.internal / KEY_DIR).mkdir(parents=True, exist_ok=True)
    (paths.internal / KEY_DIR / QUESTION_ROWS).write_text(json.dumps(rows_of), encoding="utf-8")
    return paths.internal / KEY_DIR / QUESTION_ROWS


def test_question_rows_follow_rename_and_stale_keys_still_ask(tmp_path, nov):
    import json
    ctx, base = _ctx(tmp_path)
    a.add_client_folder(ctx, "가상상사")
    _xlsx(base / "1_받은자료" / "가상상사" / "11월.xlsx",
          [_row("가상정육", "333-33-33336", "11-03", 33000), _row("가상문구", "222-22-22227", "11-04", 11000)])
    run_prepare(ctx)
    rows = _rows(ctx)
    qpath = _questions(ctx, {"q1": [rows["가상정육"]["key"]], "q2": [rows["가상문구"]["key"]]})
    _confirm(ctx, [rows["가상정육"]])
    assert a.claude_state(ctx)["questions"] == 1
    a.rename_client(ctx, "가상상사", "가상물산")
    keys = json.loads(qpath.read_text(encoding="utf-8"))
    assert all(k.startswith("가상물산/") for ks in keys.values() for k in ks)
    assert a.claude_state(ctx)["questions"] == 1                  # 확정한 건의 질문은 그대로 빠지고, 남은 건의 질문은 남는다
    qpath.write_text(json.dumps({"q1": ["없는곳/11월.xlsx#2"], "q2": [_rows(ctx)["가상문구"]["key"]]}), encoding="utf-8")
    assert a.claude_state(ctx)["questions"] == 2                  # 어느 건인지 모르게 된 기록 — 묻는 쪽으로


def test_question_rows_follow_merge(tmp_path, nov):
    import json
    ctx, base = _ctx(tmp_path)
    for n in ("가상푸른", "가상푸른상사"):
        a.add_client_folder(ctx, n)
    _xlsx(base / "1_받은자료" / "가상푸른" / "11월.xlsx", [_row("가상문구", "222-22-22227", "11-04", 11000)])
    qpath = _questions(ctx, {"q1": ["가상푸른/11월.xlsx#2"]})
    a.merge_clients(ctx, "가상푸른", "가상푸른상사", same_ok=True)
    assert json.loads(qpath.read_text(encoding="utf-8")) == {"q1": ["가상푸른상사/11월.xlsx#2"]}


# ── 반박 검토 뒤 ④: 합치기를 되돌리면 예약 · 일정의 이름도 합치기 전으로(그 뒤 고친 것은 그대로) ──

def test_merge_undo_restores_schedule(tmp_path, nov):
    from kafa import schedule
    ctx, base = _ctx(tmp_path)
    for n in ("가상인쇄", "가상물산", "가상상사"):
        a.add_client_folder(ctx, n)
    internal = a._paths(ctx).internal
    r1 = schedule.add_run(internal, kind="prepare", when={"repeat": "monthly", "day": 16, "time": "09:00"}, clients=["가상인쇄", "가상물산"])
    r2 = schedule.add_run(internal, kind="prepare", when={"repeat": "monthly", "day": 5, "time": "09:00"}, clients=["가상인쇄"])
    r3 = schedule.add_run(internal, kind="prepare", when={"repeat": "monthly", "day": 7, "time": "09:00"}, clients=["가상상사"])
    e1 = schedule.add_event(internal, date_="2027-01-06", title="가상 미팅", client="가상인쇄")
    e2 = schedule.add_event(internal, date_="2027-01-08", title="가상 점검", client="가상인쇄")
    a.merge_clients(ctx, "가상인쇄", "가상물산", same_ok=True)
    data = schedule.load(internal)
    assert [r["clients"] for r in data["runs"]] == [["가상물산"], ["가상물산"], ["가상상사"]]
    ids = lambda x: x["id"] if isinstance(x, dict) else x   # noqa: E731
    for r in data["runs"]:                                    # 합친 뒤 사람이 고친 예약 — 그대로 둔다
        if r["id"] == ids(r2):
            r["clients"] = ["가상상사"]
    for e in data["events"]:
        if e["id"] == ids(e2):
            e["client"] = "가상상사"
    schedule._save(internal, data)
    group = next(it for it in a.trash_list(ctx)["items"] if it.get("merged_into") == "가상물산")
    a.trash_restore(ctx, group["id"])
    data = schedule.load(internal)
    by = {r["id"]: r["clients"] for r in data["runs"]}
    assert by[ids(r1)] == ["가상물산", "가상인쇄"] and by[ids(r2)] == ["가상상사"] and by[ids(r3)] == ["가상상사"]
    ev = {e["id"]: e["client"] for e in data["events"]}
    assert ev[ids(e1)] == "가상인쇄" and ev[ids(e2)] == "가상상사"
