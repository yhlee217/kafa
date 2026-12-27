"""전체 시스템 열 번째 써 보기 — 중간(기능 · 숫자) 서버 쪽 고침(2026-12-27). 합성 값만."""
import base64
import io
import json
from datetime import date
from types import SimpleNamespace

import openpyxl
import pytest

from kafa.desk import QUESTION_FILE, Paths
from kafa.screen import actions as a
from kafa.screen.server import Ctx, run_finish, run_prepare, save_changes, sheet_state

_COLS = ["연도", "일자", "Code", "거래처", "구분", "품명", "공급가액", "세액", "비과세",
         "합계", "국세청", "업태", "종목", "유형", "차변계정", "대변계정", "관리",
         "전표상태", "사업자등록번호"]


def _todo(vendor, bizno, 일자, 합계, 업태="제조", 종목="인쇄"):
    return ["2026", 일자, "A", vendor, "법인", "", 합계 - 합계 // 11, 합계 // 11, 0, 합계,
            "공제", 업태, 종목, "카과", "", "", "", "미추천", bizno]


def _xlsx(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(_COLS)
    for r in rows:
        ws.append(r)
    wb.save(path)


def _ctx(tmp_path):
    base = tmp_path / "kafa"
    Paths(base).ensure()
    return Ctx(base=base), base


@pytest.fixture
def nov(monkeypatch):
    from kafa import progress as pg
    monkeypatch.setattr(pg, "default_period", lambda today=None: "2026-11")
    real = pg.next_vat
    monkeypatch.setattr(pg, "next_vat", lambda cycle, today=None, **k: real(cycle, today or date(2026, 12, 27), **k))


def _rows(ctx, client=None):
    return [r for r in sheet_state(ctx)["rows"] if client is None or r["client"] == client]


# ── ① 진행표: 그 달 자료가 있으면 다음 달도 '진행 중' ──

def test_walk10_mid_next_month_with_work_is_doing_not_future(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상물산", {"client_type": "corporate"}, new=True)
    _xlsx(base / "1_받은자료" / "가상물산" / "12월.xlsx", [_todo("가상주유소", "444-44-44445", "12-03", 55000)])
    run_prepare(ctx, client="가상물산")
    c = {x["client"]: x for x in a.progress(ctx, "2026-11")["clients"]}["가상물산"]
    st = {m["period"]: m["state"] for m in c["vat"]["months"]}
    assert st["2026-12"] == "doing"


# ── ② 물을 것: 업로드본으로 간 건 · 지운 수임처의 질문은 세지 않는다 ──

def _open_count(ctx):
    return a.claude_state(ctx)["questions"]


def test_walk10_mid_questions_of_uploaded_month_are_done(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {"client_type": "corporate"}, new=True)
    _xlsx(base / "1_받은자료" / "가상상사" / "11월.xlsx",
          [_todo("가상정비", "222-22-22227", "11-02", 22000, "서비스", "정비"),
           _todo("가상철물", "333-33-33336", "11-03", 11000, "소매", "철물")])
    run_prepare(ctx, client="가상상사")
    assert _open_count(ctx) == 2
    res = run_finish(ctx, client="가상상사", reviewed=[], period="2026-11")
    assert res["ok"], res
    _xlsx(base / "1_받은자료" / "가상상사" / "12월.xlsx", [_todo("가상주차", "444-44-44445", "12-05", 5500, "서비스", "주차")])
    run_prepare(ctx, client="가상상사")
    assert _open_count(ctx) == 1                                      # 남은 것은 12월 주차 한 가지


def test_walk10_mid_questions_of_deleted_client_are_dropped(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    for n, biz, item in (("가상상사", "222-22-22227", "정비"), ("가상프린팅", "333-33-33336", "화훼")):
        a.client_save(ctx, n, {"client_type": "corporate"}, new=True)
        _xlsx(base / "1_받은자료" / n / "11월.xlsx", [_todo("가상" + item, biz, "11-02", 22000, "서비스", item)])
    run_prepare(ctx)
    assert _open_count(ctx) == 2
    a.remove_client(ctx, "가상프린팅")
    assert _open_count(ctx) == 1


def test_walk10_mid_renamed_client_questions_still_count(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {"client_type": "corporate"}, new=True)
    _xlsx(base / "1_받은자료" / "가상상사" / "11월.xlsx", [_todo("가상정비", "222-22-22227", "11-02", 22000, "서비스", "정비")])
    run_prepare(ctx)
    a.rename_client(ctx, "가상상사", "가상물산")
    assert _open_count(ctx) == 1


# ── ③ 다시 처리: 이미 고른 건의 질문은 물을 것에서 뺀다 ──

def test_walk10_mid_reprocess_does_not_count_questions_of_chosen_rows(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {"client_type": "corporate"}, new=True)
    _xlsx(base / "1_받은자료" / "가상상사" / "11월.xlsx",
          [_todo("가상정비", "222-22-22227", "11-02", 22000, "서비스", "정비"),
           _todo("가상철물", "333-33-33336", "11-03", 11000, "소매", "철물")])
    r = run_prepare(ctx, client="가상상사")
    assert r["questions"] == 2 and r["own_questions"] == 2
    one = next(x for x in _rows(ctx) if x["vendor"] == "가상정비")
    save_changes(ctx, [{"file": one["file"], "row": one["row"], "chosen": "차량유지비"}])
    r = run_prepare(ctx, client="가상상사")
    assert r["questions"] == 1 and r["own_questions"] == 1


# ── ④ 찾은 가게를 확정하면 대행사 건에 추천(서버) ──

def test_walk10_mid_found_store_hint_after_confirming_that_store(tmp_path):
    ctx, base = _ctx(tmp_path)
    _xlsx(base / "1_받은자료" / "가상인쇄" / "3월.xlsx",
          [_todo("(주)케이지이니시스", "444-44-44445", "03-03", 55000),
           _todo("가상꽃집", "555-55-55554", "03-05", 33000, "소매", "꽃")])
    run_prepare(ctx)
    rows = {r["vendor"]: r for r in _rows(ctx)}
    pk = rows["(주)케이지이니시스"]["key"]
    a.pg_answer_add(ctx, "가상인쇄", [{"key": pk, "merchant": "가상꽃집", "product": ""}])
    assert pk not in a.pg_results(ctx)["hints"]
    fl = rows["가상꽃집"]
    save_changes(ctx, [{"file": fl["file"], "row": fl["row"], "chosen": "복리후생비"}])
    h = a.pg_results(ctx)["hints"][pk]
    assert h["code"] == 811 and h["now"] == 1


# ── ⑥ AI 답 넣기: 넣는 자리에서 나눠 센다 ──

def _questions(base):
    return json.loads((base / "2_AI" / QUESTION_FILE).read_text(encoding="utf-8"))["questions"]


def test_walk10_mid_answer_paste_splits_fill_bad_low_stray(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {"client_type": "corporate"}, new=True)
    _xlsx(base / "1_받은자료" / "가상상사" / "11월.xlsx",
          [_todo("가상정비", "222-22-22227", "11-02", 22000, "서비스", "정비"),
           _todo("가상철물", "333-33-33336", "11-03", 11000, "소매", "철물"),
           _todo("가상커피", "444-44-44445", "11-04", 5500, "음식", "커피"),
           _todo("가상주차", "555-55-55554", "11-05", 3300, "서비스", "주차")])
    run_prepare(ctx)
    qs = [q["id"] for q in _questions(base)]
    assert len(qs) == 4
    text = json.dumps({"answers": [{"id": qs[0], "code": 822, "confidence": 0.8},
                                   {"id": qs[1], "code": 830, "confidence": 0.7},
                                   {"id": qs[2], "code": 99999, "confidence": 0.9},
                                   {"id": qs[3], "code": 811, "confidence": 0.3},
                                   {"id": "없는번호", "code": 830, "confidence": 0.9}]})
    r = a.save_claude_answer(ctx, text)
    assert (r["asked"], r["got"], r["fill"], r["bad_code"], r["low"], r["stray"]) == (4, 4, 2, 1, 1, 1)
    assert a.claude_state(ctx)["questions"] == 2                      # 넣는 즉시 다시 센다 — 확신이 낮은 · 틀린 코드는 물을 것에 남는다
    rep = run_prepare(ctx)
    notes = " ".join(rep["claude_notes"])
    assert "Claude" not in notes and ".txt" not in notes and ".json" not in notes
    assert "계정 2건" in notes
    assert rep["questions"] == 2                                      # 커피(0.3) · 틀린 코드 질문은 다시 묻는다


def test_walk10_mid_answer_paste_with_nothing_usable_is_refused(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    _xlsx(base / "1_받은자료" / "가상상사" / "11월.xlsx", [_todo("가상정비", "222-22-22227", "11-02", 22000, "서비스", "정비")])
    run_prepare(ctx)
    qid = _questions(base)[0]["id"]
    with pytest.raises(a.ActionError) as e:
        a.save_claude_answer(ctx, json.dumps({"answers": [{"id": qid, "code": 822, "confidence": 0.2}]}))
    assert "확신이 낮아" in str(e.value)
    assert not [p for p in (base / "2_AI").iterdir() if p.name.startswith("AI_답")]


# ── ⑦ 연결되지 않는 AI 키는 저장하지 않는다 ──

def test_walk10_mid_key_that_fails_auth_is_not_saved(tmp_path, monkeypatch):
    import anthropic
    import httpx2 as httpx

    from kafa.recommend import claude_auto as ca
    monkeypatch.setenv("KAFA_CLIENTS", str(tmp_path / "home" / "c.yaml"))
    ctx, _ = _ctx(tmp_path)
    req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    e = anthropic.AuthenticationError("x", response=httpx.Response(401, request=req), body=None)
    ctx.claude_client = SimpleNamespace(messages=SimpleNamespace(create=lambda **k: (_ for _ in ()).throw(e)))
    with pytest.raises(a.ActionError) as got:
        a.claude_key_save(ctx, "sk-ant-NOT-A-REAL-KEY-0000-aaaaaaaaaa", test=True)
    assert got.value.why == "key" and "저장하지 않았습니다" in str(got.value)
    assert not ca.key_status()["has_key"]


# ── ⑧ 위하고 수임처 가져오기: 사업자번호만 같은 낯선 곳은 묻고, 바뀌는 칸을 보인다 ──

def _wehago_file(records):
    data = {"source": "kafa-wehago-clients", "expected": len(records), "records": records}
    return base64.b64encode(json.dumps(data, ensure_ascii=False).encode("utf-8")).decode()


def test_walk10_mid_wehago_import_asks_when_only_bizno_matches(tmp_path, monkeypatch):
    from kafa import client_info as ci
    from kafa.screen import wehago_clients
    ctx, _ = _ctx(tmp_path)
    a.client_save(ctx, "가상식당", {"client_type": "individual"}, new=True)
    ci.save("가상식당", {"bizno": "220-81-62517", "ceo": "김가나", "engaged": "해지", "terminated_on": "2026-12-20"})
    cfg = wehago_clients.settings()
    name_label = (cfg.get("name_labels") or ["상호"])[0]
    fmap = {v: k for k, v in (cfg.get("fields") or {}).items()}
    labels = {name_label: "(주)가상푸른", fmap["bizno"]: "220-81-62517", fmap["engaged"]: "수임"}
    if "ceo" in fmap:
        labels[fmap["ceo"]] = "김푸른"
    kind_label = (cfg.get("kind_labels") or [None])[0]
    corp_word = next((k for k, v in (cfg.get("kind_values") or {}).items() if v == "corporate"), None)
    if kind_label and corp_word:
        labels[kind_label] = corp_word
    data = _wehago_file([{"labels": labels}])
    pv = a.wehago_clients_preview(ctx, "w.json", data)
    m = pv["matched"][0]
    assert m["name"] == "가상식당" and m["doubt"]
    assert any(c.startswith("수임 여부 해지→수임") for c in m["changes"])
    r = a.wehago_clients_import(ctx, "w.json", data)
    assert r["held"] == ["가상식당"] and ci.get("가상식당")["engaged"] == "해지"   # 묻지 않으면 넣지 않는다
    r = a.wehago_clients_import(ctx, "w.json", data, same_ok=["가상식당"])
    got = ci.get("가상식당")
    assert got["engaged"] == "수임" and not got.get("terminated_on")             # 수임으로 바뀌면 해지 일자도 지운다


def test_walk10_mid_wehago_same_name_bizno_is_not_doubtful(tmp_path):
    from kafa import client_info as ci
    from kafa.screen import wehago_clients
    ctx, _ = _ctx(tmp_path)
    a.client_save(ctx, "가상푸른", {"client_type": "corporate"}, new=True)
    ci.save("가상푸른", {"bizno": "220-81-62517"})
    cfg = wehago_clients.settings()
    fmap = {v: k for k, v in (cfg.get("fields") or {}).items()}
    labels = {(cfg.get("name_labels") or ["상호"])[0]: "(주)가상푸른", fmap["bizno"]: "220-81-62517"}
    pv = a.wehago_clients_preview(ctx, "w.json", _wehago_file([{"labels": labels}]))
    assert not pv["matched"][0]["doubt"]


# ── ⑨ 수임처 계정표에 없는 계정 ──

def test_walk10_mid_row_outside_client_chart_is_marked(tmp_path):
    from kafa import client_accounts
    ctx, base = _ctx(tmp_path)
    _xlsx(base / "1_받은자료" / "가상상사" / "11월.xlsx", [_todo("가상주유소", "222-22-22227", "11-02", 55000, "소매", "주유")])
    client_accounts.save("가상상사", {"accounts": {830: "소모품비", 811: "복리후생비"}, "source": "SmartA"})
    run_prepare(ctx)
    one = _rows(ctx)[0]
    save_changes(ctx, [{"file": one["file"], "row": one["row"], "chosen": "822"}])
    st = sheet_state(ctx)
    assert st["rows"][0].get("outside") == 822
    assert set(st["client_own"]["가상상사"]) == {"811", "830"}


# ── ⑩ 조사표: 휴지통에 있는 예전 이름을 알아본다 ──

def _survey(p, rows):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["수임처 이름", "개인/법인", "직원 있나요?", "업종(선택)", "비고(선택)"])
    for r in rows:
        ws.append(list(r))
    wb.save(p)
    return base64.b64encode(p.read_bytes()).decode()


def test_walk10_mid_survey_finds_old_name_in_trash(tmp_path):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {"client_type": "corporate"}, new=True)
    a.rename_client(ctx, "가상상사", "가상물산")
    a.remove_client(ctx, "가상물산")
    data = _survey(tmp_path / "s.xlsx", [("가상상사", "법인", "있음", "", ""), ("새봄식당", "개인", "없음", "", "")])
    pv = a.import_survey(ctx, "s.xlsx", data, preview=True)
    assert pv["new"] == ["새봄식당"]
    t = pv["trashed"][0]
    assert t["name"] == "가상상사" and t["trash"] == "가상물산" and t["old"]
    r = a.import_survey(ctx, "s.xlsx", data)                          # 고르지 않으면 넣지 않는다
    names = {c["name"] for c in a.clients_overview(ctx)}
    assert "가상상사" not in names and r["held_trash"]
    r = a.import_survey(ctx, "s.xlsx", data, trash={"가상상사": "restore"})
    names = {c["name"] for c in a.clients_overview(ctx)}
    assert "가상물산" in names and "가상상사" not in names and r["restored"] == ["가상물산"]


# ── ⑪ 처리 이력: 칸의 합이 건수 ──

def test_walk10_mid_history_columns_add_up(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    _xlsx(base / "1_받은자료" / "가상상사" / "11월.xlsx",
          [_todo("가상정비", "222-22-22227", "11-02", 22000, "서비스", "정비"),
           _todo("가상철물", "333-33-33336", "11-03", 11000, "소매", "철물"),
           ["2026", "11-04", "A", "가상문구", "법인", "", 10000, 1000, 0, 11000, "공제", "도매", "문구", "카과",
            "(판)소모품비", "", "", "확정가능", "666-66-66663"]])
    run_prepare(ctx)
    one = next(x for x in _rows(ctx) if x["vendor"] == "가상정비")
    save_changes(ctx, [{"file": one["file"], "row": one["row"], "chosen": "차량유지비"}])
    res = run_finish(ctx, reviewed=[one["key"]], period="2026-11")
    assert res["ok"], res
    m = a.client_detail(ctx, "가상상사")["history"]["months"][0]
    assert m["vouchers"] == 3
    assert m["father"] + m["recommended"] + m["wehago"] + m["unresolved"] == m["vouchers"]
    assert (m["father"], m["wehago"], m["unresolved"]) == (1, 1, 1)
