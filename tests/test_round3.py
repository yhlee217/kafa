"""사용성 점검 3차(H6~H9 + 해지 일자 · 다른 달 파일) — 합성 자료만."""
import pytest

from kafa import client_info as ci
from kafa.desk import Paths, prepare
from kafa.screen import actions as a
from kafa.screen.server import Ctx
from tests.test_desk import _todo, _xlsx


@pytest.fixture
def ctx(tmp_path):
    b = tmp_path / "kafa"
    Paths(b).ensure()
    return Ctx(base=b)


def test_close_date_with_dots_is_understood():
    assert ci._date("2026.8.20") == ("2026-08-20", "")
    assert ci._date("2025. 12. 20.") == ("2025-12-20", "")
    assert ci._date("2026/1/5") == ("2026-01-05", "")
    assert ci._date("20260131") == ("2026-01-31", "")
    assert ci._date("어제")[1]                                            # 모르는 것은 알린다


def test_names_with_folder_characters_are_refused_and_split_ones_offer_merge(ctx):
    with pytest.raises(a.ActionError, match="가상_치킨"):
        a.client_save(ctx, "가상/치킨", {}, new=True)                    # H9 — 목록 이름과 폴더 이름이 갈라지지 않게
    a.client_save(ctx, "가상_치킨", {}, new=True)
    with pytest.raises(a.ActionError, match="쓸 수 없습니다"):
        a.rename_client(ctx, "가상_치킨", "가상:치킨")
    # 이미 갈라진 것(예전에 만들어진 '가상/치킨' 속성) — 같은 수임처로 알리고 한 폴더로 합친다
    from kafa.clients_cli import _save
    out, defaults, profiles = a._client_store()
    profiles["가상/치킨"] = {"client_type": "individual"}
    _save(out, profiles, defaults)
    assert {"keep": "가상_치킨", "drop": "가상/치킨"} in a.duplicate_clients(ctx)
    (ctx.base / "1_받은자료" / "가상_치킨" / "11월.xlsx").write_bytes(b"x")
    r = a.merge_clients(ctx, "가상/치킨", "가상_치킨")
    assert r["ok"] and (ctx.base / "1_받은자료" / "가상_치킨" / "11월.xlsx").exists()   # 같은 폴더 — 옮기지 않는다
    assert "가상/치킨" not in [c["name"] for c in a.clients_overview(ctx)]


def test_adding_an_account_over_an_existing_code_asks_first(ctx):
    a.client_save(ctx, "가나상사", {}, new=True)
    r = a.client_accounts_add(ctx, "가나상사", "촬영비", "811")         # 811 = (판)복리후생비 — H7
    assert r["ok"] is False and r["exists"]["code"] == 811 and "복리후생비" in r["exists"]["name"]
    from kafa import client_accounts
    assert not (client_accounts.load("가나상사") or {}).get("custom")      # 아직 저장하지 않았다
    r = a.client_accounts_add(ctx, "가나상사", "촬영비", "811", force=True)
    assert r["ok"] and r["code"] == 811
    with pytest.raises(a.ActionError, match="대변 쪽"):
        a.client_accounts_add(ctx, "가나상사", "외상", "262", force=True)   # 미지급비용 — 비용 계정으로 쓰지 않는다
    assert a.client_accounts_add(ctx, "가나상사", "촬영비2", "806")["ok"]   # 없는 코드는 바로


def test_new_client_without_type_follows_the_name(ctx):
    from kafa.config_loader import client_profile, load_clients
    a.client_save(ctx, "(주)가상상사", {"has_employees": True}, new=True)   # 화면이 개인/법인을 보내지 않으면(H8)
    load_clients.cache_clear()
    assert client_profile("(주)가상상사").get("client_type") == "corporate"


def test_waiting_files_count_in_their_own_month_and_last_month_is_reminded(ctx, monkeypatch):
    """11월 파일을 처리해 전표 검토에 있는데 달이 12월로 넘어가면 — 12월 '처리 전'으로 세지 않고, 홈에 '11월이 덜 끝남'(H6).
    12월 거래 파일은 12월로만 센다."""
    from kafa import progress as pg
    b = ctx.base
    _xlsx(b / "1_받은자료" / "고객A" / "11월.xlsx", [_todo(일자="11-03"), _todo(vendor="라마바약국", bizno="333-33-33336", 일자="11-20")])
    prepare(b)
    _xlsx(b / "1_받은자료" / "고객A" / "12월.xlsx", [_todo(vendor="겨울문구", bizno="444-44-44445", 일자="12-02")])
    monkeypatch.setattr(pg, "default_period", lambda today=None: "2026-12")
    dec = a.progress(ctx, "2026-12")
    me = next(c for c in dec["clients"] if c["client"] == "고객A")
    assert me["waiting"] == 1 and me["stage"] == "received"            # 12월 파일 하나만(처리한 11월 파일은 빼고)
    assert {"period": "2026-11", "clients": ["고객A"], "why": {"고객A": "전표 검토 남음"}} in dec["behind"]   # 남은 일까지(세 번째 써 보기)
    nov = a.progress(ctx, "2026-11")
    me = next(c for c in nov["clients"] if c["client"] == "고객A")
    assert me["stage"] == "review" and me["waiting"] == 0
    files = {f["name"]: f for f in a.client_detail(ctx, "고객A")["files"]}
    assert files["11월.xlsx"]["processed"] and files["11월.xlsx"]["month"] == "2026-11"
    assert not files["12월.xlsx"]["processed"] and files["12월.xlsx"]["month"] == "2026-12"
    assert (b / "_내부" / "file_months.json").exists()                  # 한 번 읽은 달은 기억(진행표가 느려지지 않게)


def test_same_folder_merge_keeps_the_shared_files(ctx):
    """'가상/치킨' ↔ '가상_치킨' 합치기 — 같은 파일을 가리키는 계정과목 · 급여 · 대행사 조회 기록은 그대로 남는다(3차 검토 — 지워졌다)."""
    import json
    from kafa import client_accounts
    from kafa.clients_cli import _save
    from kafa.payroll import people, store
    a.client_save(ctx, "가상_치킨", {}, new=True)
    assert a.client_accounts_add(ctx, "가상_치킨", "촬영비", "806")["ok"]
    people.save_person("가상_치킨", "1", "가", "802")
    sp = ctx.base / "_내부" / "pg_lookup.json"
    sp.write_text(json.dumps({"가상_치킨/11월.xlsx#3": {"status": "찾음"}}, ensure_ascii=False), encoding="utf-8")
    out, defaults, profiles = a._client_store()
    profiles["가상/치킨"] = {}
    _save(out, profiles, defaults)
    a.merge_clients(ctx, "가상/치킨", "가상_치킨")
    assert client_accounts.load("가상_치킨")["custom"]
    assert store.load("가상_치킨")["people"]
    assert "가상_치킨/11월.xlsx#3" in json.loads(sp.read_text(encoding="utf-8"))


def test_next_month_and_marked_month_files_count_in_the_current_month(ctx, monkeypatch):
    """이번 차례보다 뒤 달 파일 · 이미 '올렸음' 표시한 달의 늦은 파일은 이번 차례 달로 센다(3차 검토 — 어디에도 안 보였다)."""
    from kafa import progress as pg
    b = ctx.base
    monkeypatch.setattr(pg, "default_period", lambda today=None: "2026-11")
    _xlsx(b / "1_받은자료" / "고객A" / "12월.xlsx", [_todo(일자="12-02"), _todo(vendor="라", bizno="333-33-33336", 일자="12-05")])
    _xlsx(b / "1_받은자료" / "고객A" / "10월 추가.xlsx", [_todo(vendor="마", bizno="444-44-44445", 일자="10-29")])
    pg.set_mark(b / "_내부", "2026-10", "고객A", True)                  # 10월은 이미 올렸음 표시 — 늦은 10월 파일은 11월로
    nov = a.progress(ctx, "2026-11")
    me = next(c for c in nov["clients"] if c["client"] == "고객A")
    assert me["stage"] == "received" and me["waiting"] >= 1
    files = {f["name"]: f for f in a.client_detail(ctx, "고객A")["files"]}
    assert files["12월.xlsx"]["period"] == "2026-11" and files["12월.xlsx"]["month"] == "2026-12"


def test_account_exists_check_compares_the_whole_name(ctx):
    a.client_save(ctx, "가나상사", {}, new=True)
    assert a.client_accounts_add(ctx, "가나상사", "교통비", "812")["ok"] is False      # (판)여비교통비 — 끝만 같아도 묻는다
    assert a.client_accounts_add(ctx, "가나상사", "수수료", "831")["ok"] is False
    with pytest.raises(a.ActionError, match="이미 계정표에 있는"):                      # 같은 이름 · 코드는 넣지 않는다(전체 써 보기 낮음 — '다른 것'으로 칠해졌다)
        a.client_accounts_add(ctx, "가나상사", "여비교통비", "812")


def test_name_ending_with_a_dot_says_so(ctx):
    with pytest.raises(a.ActionError, match="끝에 점"):
        a.client_save(ctx, "ABC Co., Ltd.", {}, new=True)


def test_two_month_file_uses_the_same_month_as_the_upload(ctx):
    from kafa.desk import Paths as P
    b = ctx.base
    f = b / "1_받은자료" / "고객A" / "걸친.xlsx"
    _xlsx(f, [_todo(일자="10-30"), _todo(vendor="나", bizno="333-33-33336", 일자="11-02")])
    assert a.file_month(P(b).ensure(), f) == "2026-10"                    # 건수가 같으면 먼저 나온 달(업로드본 기간과 같게)


def test_prepare_tells_old_xls_files_apart(ctx):
    from kafa.screen.server import run_prepare
    d = ctx.base / "1_받은자료" / "고객X"
    d.mkdir(parents=True)
    (d / "카드.xls").write_bytes(b"old")
    r = run_prepare(ctx, client="고객X")
    assert r["files"] == 0 and r["unsupported"] == 1 and r["new_files"] == 0


def test_round5_review_processed_and_preview(ctx):
    """5차 검토 — 처리하기가 읽었지만 전표 검토에 남을 건이 없는 파일도 '처리함', 삭제 미리보기는 비운 칸도 고친 칸으로,
    옛 형식 전표 검토는 빠지지 않는다고, 우연한 한 건 겹침은 '수임처를 잘못 고름'이 아니다."""
    import base64
    import shutil
    import openpyxl
    from kafa.screen.server import run_prepare
    from tests.test_desk import _done
    b = ctx.base
    _xlsx(b / "1_받은자료" / "고객A" / "다정함.xlsx", [_done(), _done(vendor="나", bizno="333-33-33336")])   # 위하고가 다 정함
    _xlsx(b / "1_받은자료" / "고객A" / "할것.xlsx", [_todo()])
    run_prepare(ctx, client="고객A")
    files = {f["name"]: f for f in a.waiting_files(ctx, "고객A")}
    assert files["다정함.xlsx"]["processed"] and files["할것.xlsx"]["processed"]
    sheet = b / "3_전표검토" / "전표검토.xlsx"
    wb = openpyxl.load_workbook(sheet); ws = wb.active
    head = {c.value: c.column for c in ws[1]}
    ws.cell(2, head["추천 계정"]).value = "(판)소모품비"
    ws.cell(2, head["확정 계정"]).value = None                              # 추천이 있는데 비웠다(담당자비움)
    wb.save(sheet)
    pv = a.remove_waiting(ctx, "고객A", "할것.xlsx", preview=True)
    assert pv["rows"] == 1 and pv["edited"] == 1 and pv["keys"]
    shutil.copy(sheet, sheet.with_suffix(".xls"))                            # 옛 형식이 더 최근이면
    import os, time
    os.utime(sheet.with_suffix(".xls"), (time.time() + 5, time.time() + 5))
    assert a.remove_waiting(ctx, "고객A", "할것.xlsx", preview=True).get("legacy")
    sheet.with_suffix(".xls").unlink()
    # 한 건만 우연히 다른 수임처와 겹침 — 잘못 고른 것이 아니다
    many = [_todo(vendor=f"가게{i}", bizno="444-44-44445", 일자="03-02") for i in range(5)]
    _xlsx(b / "x" / "m.xlsx", many)
    shared = [_todo(vendor="가게0", bizno="444-44-44445", 일자="03-02")]
    _xlsx(b / "x" / "s.xlsx", shared)
    a.save_upload(ctx, "고객B", "공유.xlsx", base64.b64encode((b / "x" / "s.xlsx").read_bytes()).decode())
    r = a.save_upload(ctx, "고객C", "많음.xlsx", base64.b64encode((b / "x" / "m.xlsx").read_bytes()).decode())
    assert r["duplicate"]["other_any"] and not r["duplicate"]["other_client"]
