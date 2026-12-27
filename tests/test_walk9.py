"""전체 시스템 아홉 번째 써 보기 — 높음(기능 · 숫자) 고침(2026-12-27). 합성 값만."""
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


def _row(vendor, bizno, 일자, 합계, *, 세액=None, 국세청="공제", 유형="카과", 업태="소매", 종목="잡화", 차변="", 상태="미추천"):
    tax = 합계 // 11 if 세액 is None else 세액
    return ["2026", 일자, "A", vendor, "법인", "", 합계 - tax, tax, 0, 합계,
            국세청, 업태, 종목, 유형, 차변, "", "", 상태, bizno]


def _ctx(tmp_path):
    base = tmp_path / "kafa"
    Paths(base).ensure()
    return Ctx(base=base), base


@pytest.fixture
def nov(monkeypatch):
    from kafa import progress as pg
    monkeypatch.setattr(pg, "default_period", lambda today=None: "2026-11")


def _upload_rows(path):
    import xlrd
    ws = xlrd.open_workbook(str(path)).sheet_by_index(0)
    head = [str(ws.cell_value(0, c)).strip() for c in range(ws.ncols)]
    return [dict(zip(head, ws.row_values(r))) for r in range(1, ws.nrows)]


def _uploaded(ctx, client):
    xls = next((a._paths(ctx).uploads / client / "2026-11").glob("*.xls"))
    return {r.get("거래처(가맹점명)") or r.get("거래처"): r for r in _upload_rows(xls)}


def _rows(ctx):
    return {r["vendor"]: r for r in sheet_state(ctx)["rows"]}


# ── 높음 ①: 담당자가 고른 카면은 국세청 '불공제'여도 업로드본에 카면(58) ──

def test_staff_chosen_exempt_type_wins_over_nts_column(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    a.add_client_folder(ctx, "가상상사")
    _xlsx(base / "1_받은자료" / "가상상사" / "11월.xlsx",
          [_row("가상정육", "333-33-33336", "11-03", 30000, 세액=0, 국세청="불공제", 업태="도소매", 종목="식육"),
           _row("가상문구", "222-22-22227", "11-04", 11000)])
    run_prepare(ctx)
    rows = _rows(ctx)
    meat, pen = rows["가상정육"], rows["가상문구"]
    save_changes(ctx, [{"file": meat["file"], "row": meat["row"], "type_chosen": "카면", "chosen": "복리후생비"},
                       {"file": pen["file"], "row": pen["row"], "chosen": "소모품비"}])
    res = run_finish(ctx, client="가상상사", reviewed=[meat["key"], pen["key"]], period="2026-11")
    assert res["ok"], res
    up = _uploaded(ctx, "가상상사")
    assert int(up["가상정육"]["유형"]) == 58
    assert int(up["가상문구"]["유형"]) == 57


def test_engine_keeps_staff_exempt_type_with_nts_non_deductible():
    from decimal import Decimal

    from kafa.report.vat_summary import build_vat_summary
    from kafa.rules.engine import classify_row
    from kafa.rules.models import InputRow
    src = InputRow(연도="2026", 일자="11-03", 거래처="가상정육", 공급가액=Decimal(30000), 세액=Decimal(0),
                   합계=Decimal(30000), 국세청="불공제", 유형="카면", 차변계정="복리후생비", 전표상태="담당자확정")
    c = classify_row(src)
    assert c.유형코드 == 58
    s = build_vat_summary([c])
    assert s.면세_건수 == 1 and s.면세_금액 == 30000 and s.불공제_건수 == 0
    # 담당자가 정하지 않은(위하고 그대로) 행은 예전 그대로 — 국세청 불공제면 일반
    raw = InputRow(연도="2026", 일자="11-03", 거래처="가상정육", 공급가액=Decimal(30000), 세액=Decimal(0),
                   합계=Decimal(30000), 국세청="불공제", 유형="카면", 차변계정="복리후생비", 전표상태="확정가능")
    assert classify_row(raw).유형코드 == 3


# ── 높음 ②: 위하고 건(세액 있음)을 카면으로 — 저절로 바꾸지 않고, 담당자가 [세액 0으로 올리기]를 누른 건만 세액 0 ──

def test_taxed_exempt_is_counted_in_review_bucket_not_lost():
    from decimal import Decimal

    from kafa.report.vat_summary import build_vat_summary, render_vat_summary
    from kafa.rules.engine import classify_row
    from kafa.rules.models import InputRow
    src = InputRow(연도="2026", 일자="11-05", 거래처="가상마트", 공급가액=Decimal(18182), 세액=Decimal(1818),
                   합계=Decimal(20000), 국세청="공제", 유형="카면", 차변계정="소모품비", 전표상태="담당자확정")
    c = classify_row(src)
    assert c.유형코드 == 58
    s = build_vat_summary([c])
    assert s.면세_건수 == 0 and s.과세공제_세액 == 0
    assert s.검토_건수 == 1 and s.검토_세액 == 1818 and s.카면세액_건수 == 1
    assert "카면인데 세액이 있는 건 1건" in render_vat_summary(s)


def test_zero_vat_only_on_explicit_click_and_survives_reprocessing(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    a.add_client_folder(ctx, "가상상회")
    _xlsx(base / "1_받은자료" / "가상상회" / "11월.xlsx",
          [_row("가상마트", "444-44-44445", "11-05", 20000, 세액=1818), _row("가상빵집", "555-55-55554", "11-06", 11000)])
    run_prepare(ctx)
    rows = _rows(ctx)
    mart, bread = rows["가상마트"], rows["가상빵집"]
    # 카면만 고르면 금액은 그대로(저절로 바꾸지 않는다)
    res = save_changes(ctx, [{"file": mart["file"], "row": mart["row"], "type_chosen": "카면", "chosen": "소모품비"}])
    assert mart["key"] not in (res.get("amounts") or {})
    assert _rows(ctx)["가상마트"]["vat"] == "1818"
    # 누르면 세액 0 · 공급가액 = 합계, 원래 세액은 남겨 둔다
    res = save_changes(ctx, [{"file": mart["file"], "row": mart["row"], "zero_vat": True}])
    am = res["amounts"][mart["key"]]
    assert (am["supply"], am["vat"], am["zero"]) == (20000, 0, True) and "0원" in am["note"]
    now = _rows(ctx)["가상마트"]
    assert now["vat"] == "0" and now["supply"] == "20000" and now["zero_vat"] == "1818"
    # 처리하기를 다시 해도 그대로
    run_prepare(ctx)
    again = _rows(ctx)["가상마트"]
    assert again["type_chosen"] == "카면" and again["vat"] == "0" and again["zero_vat"] == "1818"
    # 업로드본 — 58 · 공급가액 20,000 · 세액 0
    save_changes(ctx, [{"file": bread["file"], "row": bread["row"], "chosen": "소모품비"}])
    res = run_finish(ctx, client="가상상회", reviewed=[mart["key"], bread["key"]], period="2026-11")
    assert res["ok"], res
    up = _uploaded(ctx, "가상상회")
    m = up["가상마트"]
    assert int(m["유형"]) == 58 and int(m["공급가액"]) == 20000 and int(m["세액"]) == 0


def test_zero_vat_goes_back_when_type_is_no_longer_exempt(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    a.add_client_folder(ctx, "가상상회")
    _xlsx(base / "1_받은자료" / "가상상회" / "11월.xlsx", [_row("가상마트", "444-44-44445", "11-05", 20000, 세액=1818)])
    run_prepare(ctx)
    mart = _rows(ctx)["가상마트"]
    save_changes(ctx, [{"file": mart["file"], "row": mart["row"], "type_chosen": "카면", "zero_vat": True}])
    assert _rows(ctx)["가상마트"]["vat"] == "0"
    back = save_changes(ctx, [{"file": mart["file"], "row": mart["row"], "type_chosen": "카과"}])["amounts"][mart["key"]]
    assert (back["supply"], back["vat"], back["zero"]) == (18182, 1818, False)
    now = _rows(ctx)["가상마트"]
    assert now["vat"] == "1818" and now["zero_vat"] == ""


def test_exempt_with_tax_left_as_is_keeps_tax_in_upload(tmp_path, nov):
    """[세액 0으로 올리기]를 누르지 않은 세액 있는 카면은 원본 세액 그대로 — 부가세 집계는 확인 칸에 남는다."""
    ctx, base = _ctx(tmp_path)
    a.add_client_folder(ctx, "가상상회")
    _xlsx(base / "1_받은자료" / "가상상회" / "11월.xlsx", [_row("가상마트", "444-44-44445", "11-05", 20000, 세액=1818)])
    run_prepare(ctx)
    mart = _rows(ctx)["가상마트"]
    save_changes(ctx, [{"file": mart["file"], "row": mart["row"], "type_chosen": "카면", "chosen": "소모품비"}])
    assert run_finish(ctx, client="가상상회", reviewed=[mart["key"]], period="2026-11")["ok"]
    m = _uploaded(ctx, "가상상회")["가상마트"]
    assert int(m["유형"]) == 58 and int(m["세액"]) == 1818
    review = next((a._paths(ctx).uploads / "가상상회" / "2026-11").glob("*_review.txt")).read_text(encoding="utf-8")
    assert "카면인데 세액" in review
    vat = next((a._paths(ctx).internal / "가상상회").rglob("*_vat.txt")).read_text(encoding="utf-8")
    assert "카면인데 세액이 있는 건 1건" in vat


# ── 높음 ③: 불공제 계정이 '일반'으로 바꾼 유형 — 공제 계정으로 다시 고르면 돌아온다(업로드본 쪽) ──

def test_forced_general_type_goes_back_with_deductible_account(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    a.add_client_folder(ctx, "가상상사")
    _xlsx(base / "1_받은자료" / "가상상사" / "11월.xlsx",
          [_row("가상식당", "666-66-66663", "11-07", 48000, 세액=4363, 업태="음식점", 종목="한식"),
           _row("가상분식", "777-77-77772", "11-08", 22000, 업태="음식점", 종목="분식"),
           _row("가상국밥", "888-88-88881", "11-09", 33000, 업태="음식점", 종목="한식")])
    run_prepare(ctx)
    rows = _rows(ctx)
    food, snack, soup = rows["가상식당"], rows["가상분식"], rows["가상국밥"]
    # 화면이 접대비를 고르며 '일반'으로 바꾸고 바꾸기 전 유형(카과)을 적는다 → 엑셀 · 다른 길로 계정만 복리후생비로 돌아온 경우
    save_changes(ctx, [{"file": food["file"], "row": food["row"], "chosen": "접대비", "type_chosen": "일반", "type_prev": "카과"}])
    assert _rows(ctx)["가상식당"]["type_prev"] == "카과"
    save_changes(ctx, [{"file": food["file"], "row": food["row"], "chosen": "복리후생비"}])
    # 담당자가 직접 일반을 고른 건(바꾸기 전 유형 칸이 빈다)은 그대로 일반
    save_changes(ctx, [{"file": snack["file"], "row": snack["row"], "chosen": "복리후생비", "type_chosen": "일반", "type_prev": ""}])
    # 접대비 그대로면 일반
    save_changes(ctx, [{"file": soup["file"], "row": soup["row"], "chosen": "접대비", "type_chosen": "일반", "type_prev": "카과"}])
    keys = [food["key"], snack["key"], soup["key"]]
    assert run_finish(ctx, client="가상상사", reviewed=keys, period="2026-11")["ok"]
    up = _uploaded(ctx, "가상상사")
    assert int(up["가상식당"]["유형"]) == 57 and up["가상식당"]["공제여부"] == "공제"
    assert int(up["가상분식"]["유형"]) == 3
    assert int(up["가상국밥"]["유형"]) == 3 and up["가상국밥"]["공제여부"] == "불공제"


def test_recommended_entertainment_remembers_type_before_general(tmp_path, nov):
    """추천이 접대비라 처리하기가 '일반'으로 둔 건도 바꾸기 전 유형을 남긴다 — 화면이 공제 계정으로 바꿀 때 돌린다."""
    from decimal import Decimal

    from kafa.desk import sheet_row
    from kafa.rules.engine import classify_row
    from kafa.rules.models import InputRow
    src = InputRow(연도="2026", 일자="11-07", 거래처="가상식당", 공급가액=Decimal(43637), 세액=Decimal(4363), 합계=Decimal(48000),
                   국세청="공제", 유형="카과", 차변계정="(판)접대비(기업업무추진비)", 전표상태="확정가능", raw_index=2)
    c = classify_row(src)
    c.needs_review = True
    r = sheet_row("가상상사", "가상상사/11월.xlsx", c, {813: "(판)접대비"})
    assert r.type_chosen == "일반" and r.type_prev == "카과"


# ── 높음 ④: 결제대행 · 간편결제 건은 대행사 사업자번호 이력으로 채우지 않는다 · 확인 요청은 담당자가 정한 건만 뺀다 ──

def _pg(vendor, bizno, 일자, 합계):
    return _row(vendor, bizno, 일자, 합계, 업태="서비스", 종목="전자지급결제대행")


def test_pg_history_is_only_a_hint_and_still_asked(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    a.add_client_folder(ctx, "가상상사")
    inbox = base / "1_받은자료" / "가상상사"
    _xlsx(inbox / "11월_1.xlsx", [_pg("네이버파이낸셜(주)", "999-99-99990", "11-02", 39000), _row("가상문구", "222-22-22227", "11-03", 11000)])
    run_prepare(ctx)
    rows = _rows(ctx)
    keys = [r["key"] for r in rows.values()]
    save_changes(ctx, [{"file": r["file"], "row": r["row"], "chosen": "소모품비"} for r in rows.values()])
    assert run_finish(ctx, client="가상상사", reviewed=keys, period="2026-11")["ok"]
    # 같은 달 새 파일 — 네이버 건은 '계정 없음'(이력은 참고로만), 가상문구는 이력 추천 그대로
    _xlsx(inbox / "11월_2.xlsx", [_pg("네이버파이낸셜(주)", "999-99-99990", "11-20", 22000), _row("가상문구", "222-22-22227", "11-21", 5500)])
    run_prepare(ctx)
    now = _rows(ctx)
    naver, pen = now["네이버파이낸셜(주)"], now["가상문구"]
    assert naver["chosen"] == "" and naver["source"] == "없음" and not naver["conf"]
    assert "참고" in naver["basis"] and "소모품비" in naver["basis"]
    assert pen["chosen"] and pen["source"] == "이력"
    # 수임처 확인 요청 · 전표 검토 위 줄에 남는다
    asks = a.pg_requests(ctx)
    assert sum(c["count"] for c in asks["clients"]) == 1
    assert naver["key"] in a.pg_results(ctx)["asks_open"]


def test_prefilled_pg_row_stays_in_ask_list_until_staff_decides(tmp_path, nov):
    """미리 채워진 계정(추천 · 위하고)은 '고른 건'이 아니다 — 담당자가 확정하거나 직접 고른 건만 확인 요청에서 뺀다."""
    from kafa.screen import reviewed_store
    ctx, base = _ctx(tmp_path)
    a.add_client_folder(ctx, "가상상사")
    _xlsx(base / "1_받은자료" / "가상상사" / "11월.xlsx",
          [_pg("네이버파이낸셜(주)", "999-99-99990", "11-02", 39000)[:14] + ["(판)소모품비", "", "", "확정가능", "999-99-99990"]])
    run_prepare(ctx)
    naver = _rows(ctx)["네이버파이낸셜(주)"]
    assert naver["chosen"]                                         # 위하고가 채운 계정
    assert sum(c["count"] for c in a.pg_requests(ctx)["clients"]) == 1
    assert naver["key"] in a.pg_results(ctx)["asks_open"]
    reviewed_store.update(a._paths(ctx).internal, {naver["key"]: "2026-11-02|39000"})
    assert sum(c["count"] for c in a.pg_requests(ctx)["clients"]) == 0
    assert naver["key"] not in a.pg_results(ctx)["asks_open"]
    assert sum(c["count"] for c in a.pg_requests(ctx, include_chosen=True)["clients"]) == 1


def test_found_shop_uses_that_shops_history_not_the_pg():
    from decimal import Decimal

    from kafa.cli import classify_rows
    from kafa.recommend.seed import SeedIndex
    from kafa.rules.models import InputRow
    seed = SeedIndex()
    seed.add(vendor="네이버파이낸셜(주)", bizno="9999999990", account_code=830, 업태="서비스", 종목="전자지급결제대행")
    seed.add(vendor="가상꽃집", bizno="1112223334", account_code=811, 업태="소매", 종목="꽃")
    base = dict(연도="2026", 일자="11-20", 거래처="네이버파이낸셜(주)", 사업자등록번호="999-99-99990", 공급가액=Decimal(20000),
                세액=Decimal(2000), 합계=Decimal(22000), 국세청="공제", 업태="서비스", 종목="전자지급결제대행", 유형="카과", 전표상태="미추천")
    plain, _ = classify_rows([InputRow(**base, raw_index=2)], seed=seed)
    assert plain[0].차변계정코드 is None and "참고" in plain[0].추천근거
    found, _ = classify_rows([InputRow(**base, raw_index=2, 실제가맹점="가상꽃집")], seed=seed)
    assert found[0].차변계정코드 == 811


# ── 높음 ⑤: 조사표 가져오기 되돌리기 — 가져오기가 한 것만, 그 뒤 한 일이 있는 곳은 묻고, 지운 곳은 휴지통 묶음으로 ──

def _survey(tmp_path, rows):
    import base64

    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["수임처 이름", "개인/법인", "직원 있나요?", "업종(선택)", "비고(선택)"])
    for r in rows:
        ws.append(r)
    p = tmp_path / "s.xlsx"
    wb.save(p)
    return "s.xlsx", base64.b64encode(p.read_bytes()).decode()


def _kinds(ctx):
    return {c["name"]: c["kind"] for c in a.clients_overview(ctx)}


def test_survey_undo_only_undoes_what_it_did(tmp_path):
    from kafa import client_info as ci
    from kafa.config_loader import load_clients
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "있던곳", {"client_type": "corporate"}, new=True)
    a.client_save(ctx, "다른곳", {"client_type": "corporate", "has_employees": False}, new=True)
    ci.save("다른곳", {"ceo": "가상대표"})
    a.import_survey(ctx, *_survey(tmp_path, [["있던곳", "개인", "없음", "", ""], ["새봄식당", "개인", "없음", "", ""],
                                             ["새곳", "법인", "있음", "", ""]]))
    assert _kinds(ctx)["있던곳"] == "개인"
    # 가져온 뒤 한 일 — 새봄식당 대표자 · 개업일, 조사표에 없던 다른곳의 직원, 있던곳의 직원
    a.client_info_save(ctx, "새봄식당", None, {"ceo": "가상주인", "opened": "2026-01-02"})
    a.client_save(ctx, "다른곳", {"has_employees": True})
    a.client_save(ctx, "있던곳", {"has_employees": True})
    pre = a.import_undo(ctx, preview=True)
    by = {c["name"]: c for c in pre["clients"]}
    assert set(by) == {"있던곳", "새봄식당", "새곳"}                    # 조사표에 없던 곳은 없다
    assert by["새곳"]["ask"] is False and by["새곳"]["added"]
    assert by["새봄식당"]["ask"] and "대표자 이름" in by["새봄식당"]["line"] and "개업 연월일" in by["새봄식당"]["line"]
    assert by["있던곳"]["ask"] and by["있던곳"]["edited"] == ["직원"] and "구분" in by["있던곳"]["reverts"]
    # 고르지 않으면 묻는 곳은 그대로, 나머지만
    r = a.import_undo(ctx, include=["있던곳"])
    assert r["removed_names"] == ["새곳"] and r["kept"] == ["새봄식당"] and r["restored"] == ["있던곳"]
    load_clients.cache_clear()
    names = _kinds(ctx)
    assert names["있던곳"] == "법인" and "새곳" not in names and names["새봄식당"] == "개인"
    profiles = a._client_store()[2]
    assert profiles["있던곳"]["has_employees"] is True                 # 가져온 뒤 고친 칸은 그대로
    assert profiles["다른곳"]["has_employees"] is True and ci.get("다른곳") == {"ceo": "가상대표"}
    assert ci.get("새봄식당")["ceo"] == "가상주인"
    assert a.import_undo_state() is None


def test_undone_new_client_goes_to_trash_with_its_info(tmp_path):
    from kafa import client_info as ci
    ctx, base = _ctx(tmp_path)
    a.import_survey(ctx, *_survey(tmp_path, [["새봄식당", "법인", "있음", "", "음식점"]]))
    a.client_info_save(ctx, "새봄식당", None, {"ceo": "가상주인", "opened": "2026-01-02"})
    r = a.import_undo(ctx, include=["새봄식당"])
    assert r["removed_names"] == ["새봄식당"] and "새봄식당" not in _kinds(ctx) and "새봄식당" not in ci.load_all()
    item = next(x for x in a.trash_list(ctx)["items"] if "새봄식당" in str(x.get("name")))
    a.trash_restore(ctx, item["id"])
    assert _kinds(ctx)["새봄식당"] == "법인"
    assert ci.get("새봄식당")["ceo"] == "가상주인" and ci.get("새봄식당")["opened"] == "2026-01-02"


def test_merged_away_client_is_left_alone(tmp_path):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "푸른상사", {"client_type": "corporate", "has_employees": True}, new=True)
    a.import_survey(ctx, *_survey(tmp_path, [["(주)새봄식당", "개인", "없음", "", ""]]))
    a.merge_clients(ctx, "(주)새봄식당", "푸른상사", type_ok=True)
    pre = a.import_undo(ctx, preview=True)
    item = next(c for c in pre["clients"] if c["name"] == "(주)새봄식당")
    assert "푸른상사" in item["gone"] and not item["ask"]
    r = a.import_undo(ctx)
    assert r["removed"] == 0 and r["skipped"]
    prof = a._client_store()[2]["푸른상사"]
    assert prof["client_type"] == "corporate" and prof["has_employees"] is True


def test_added_client_with_uploads_is_asked_with_what_was_done(tmp_path):
    ctx, base = _ctx(tmp_path)
    a.import_survey(ctx, *_survey(tmp_path, [["새곳", "법인", "있음", "", ""]]))
    up = a._paths(ctx).uploads / "새곳" / "2026-11"
    up.mkdir(parents=True)
    for i in range(3):
        (up / f"새곳_{i}_upload.xls").write_bytes(b"x")
    pre = a.import_undo(ctx, preview=True)
    assert pre["clients"][0]["ask"] and pre["clients"][0]["line"] == "새곳 — 업로드본 3개"
    r = a.import_undo(ctx)
    assert r["kept"] == ["새곳"] and "새곳" in _kinds(ctx)


# ── 반박 검토 뒤 고침 ──

def _history_entertainment(ctx, base, client, vendor, bizno):
    """그 거래처를 접대비로 처리한 이력을 남기고, 같은 달 새 파일을 넣어 처리한다 — 새 건은 이력으로 접대비 추천 · 유형 일반(바꾸기 전 카과)."""
    inbox = base / "1_받은자료" / client
    _xlsx(inbox / "11월_1.xlsx", [_row(vendor, bizno, "11-02", 44000, 업태="음식점", 종목="한식")])
    run_prepare(ctx)
    r = _rows(ctx)[vendor]
    save_changes(ctx, [{"file": r["file"], "row": r["row"], "chosen": "접대비", "type_chosen": "일반", "type_prev": "카과"}])
    assert run_finish(ctx, client=client, reviewed=[r["key"]], period="2026-11")["ok"]
    _xlsx(inbox / "11월_2.xlsx", [_row(vendor, bizno, "11-20", 55000, 업태="음식점", 종목="한식")])
    run_prepare(ctx)
    now = _rows(ctx)[vendor]
    assert "접대비" in now["chosen"] and now["type_chosen"] == "일반" and now["type_prev"] == "카과"
    return now


@pytest.mark.parametrize("cleared", ["담당자", ""])
def test_staff_chosen_general_survives_reprocessing(tmp_path, nov, cleared):
    """① 담당자가 일반을 직접 고른 뒤(추천과 같은 일반) 계정을 공제 계정으로 — 다시 처리해도 업로드본은 일반 · 불공제.
    cleared '' 는 이번 고침 전 화면이 바꾸기 전 유형을 비우기만 하던 전표 검토."""
    from kafa.desk import TYPE_MINE
    ctx, base = _ctx(tmp_path)
    a.add_client_folder(ctx, "가상상사")
    r = _history_entertainment(ctx, base, "가상상사", "가상한정식", "121-21-21214")
    save_changes(ctx, [{"file": r["file"], "row": r["row"], "type_chosen": "일반", "type_prev": cleared}])
    save_changes(ctx, [{"file": r["file"], "row": r["row"], "chosen": "복리후생비"}])
    run_prepare(ctx)
    again = _rows(ctx)["가상한정식"]
    assert again["type_chosen"] == "일반" and "복리후생비" in again["chosen"]
    assert again["type_prev"] == (TYPE_MINE if cleared else "")
    # 같은 거래가 다른 이름 파일로 다시 들어와도(옛 파일은 지움) 그대로
    inbox = base / "1_받은자료" / "가상상사"
    (inbox / "11월_2.xlsx").rename(inbox / "11월_다시.xlsx")
    run_prepare(ctx)
    moved = _rows(ctx)["가상한정식"]
    assert moved["file"].endswith("11월_다시.xlsx") and moved["type_chosen"] == "일반"
    assert run_finish(ctx, client="가상상사", reviewed=[moved["key"]], period="2026-11")["ok"]
    up = _uploaded(ctx, "가상상사")["가상한정식"]
    assert int(up["유형"]) == 3 and up["공제여부"] == "불공제"


def test_cleared_account_keeps_forced_general(tmp_path, nov):
    """② 프로그램이 '일반'으로 바꾼 건의 계정을 비우고 확정 — 화면처럼 업로드본도 일반(바꾸기 전 유형으로 돌리지 않는다)."""
    ctx, base = _ctx(tmp_path)
    a.add_client_folder(ctx, "가상상사")
    _xlsx(base / "1_받은자료" / "가상상사" / "11월.xlsx", [_row("가상식당", "666-66-66663", "11-07", 48000, 업태="음식점", 종목="한식")])
    run_prepare(ctx)
    food = _rows(ctx)["가상식당"]
    save_changes(ctx, [{"file": food["file"], "row": food["row"], "chosen": "접대비", "type_chosen": "일반", "type_prev": "카과"}])
    save_changes(ctx, [{"file": food["file"], "row": food["row"], "chosen": ""}])
    assert run_finish(ctx, client="가상상사", reviewed=[food["key"]], period="2026-11")["ok"]
    assert int(_uploaded(ctx, "가상상사")["가상식당"]["유형"]) == 3


def _drop_cols(path, names):
    wb = openpyxl.load_workbook(path)
    ws = wb.active
    for name in names:
        col = next(c.column for c in ws[1] if c.value == name)
        ws.delete_cols(col)
    wb.save(path)


def test_old_sheet_gets_hidden_columns_on_save(tmp_path, nov):
    """③ 이번 고침 전에 만든 전표 검토(숨김 칸 없음) — [세액 0으로 올리기] · 일반 전 유형이 말없이 버려지지 않는다."""
    from kafa.desk import PREV_COL, ZERO_COL, find_sheet
    from kafa.screen import server
    ctx, base = _ctx(tmp_path)
    a.add_client_folder(ctx, "가상상회")
    _xlsx(base / "1_받은자료" / "가상상회" / "11월.xlsx",
          [_row("가상마트", "444-44-44445", "11-05", 20000, 세액=1818), _row("가상식당", "666-66-66663", "11-07", 48000)])
    run_prepare(ctx)
    sheet = find_sheet(a._paths(ctx))
    _drop_cols(sheet, [ZERO_COL, PREV_COL])
    server._WB_CACHE.clear()
    rows = _rows(ctx)
    mart, food = rows["가상마트"], rows["가상식당"]
    res = save_changes(ctx, [{"file": mart["file"], "row": mart["row"], "type_chosen": "카면", "zero_vat": True},
                             {"file": food["file"], "row": food["row"], "chosen": "접대비", "type_chosen": "일반", "type_prev": "카과"}])
    am = res["amounts"][mart["key"]]
    assert (am["supply"], am["vat"], am["zero"]) == (20000, 0, True)
    now = _rows(ctx)
    assert now["가상마트"]["vat"] == "0" and now["가상마트"]["zero_vat"] == "1818"
    assert now["가상식당"]["type_prev"] == "카과"
    wb = openpyxl.load_workbook(sheet)
    ws = wb.active
    head = {c.value: c.column_letter for c in ws[1]}
    assert ws.column_dimensions[head[ZERO_COL]].hidden and ws.column_dimensions[head[PREV_COL]].hidden
    save_changes(ctx, [{"file": food["file"], "row": food["row"], "chosen": "소모품비"}])
    assert run_finish(ctx, client="가상상회", reviewed=[mart["key"], food["key"]], period="2026-11")["ok"]
    up = _uploaded(ctx, "가상상회")
    assert int(up["가상마트"]["유형"]) == 58 and int(up["가상마트"]["세액"]) == 0


def test_zero_then_keep_taxed_in_one_save(tmp_path, nov):
    """③ [세액 0으로 올리기] 뒤 [카과로 두기]가 한 번에 저장돼도 — 카과 · 세액 그대로(화면에 세액 0 을 알리지 않는다)."""
    ctx, base = _ctx(tmp_path)
    a.add_client_folder(ctx, "가상상회")
    _xlsx(base / "1_받은자료" / "가상상회" / "11월.xlsx", [_row("가상마트", "444-44-44445", "11-05", 20000, 세액=1818)])
    run_prepare(ctx)
    mart = _rows(ctx)["가상마트"]
    save_changes(ctx, [{"file": mart["file"], "row": mart["row"], "type_chosen": "카면"}])
    res = save_changes(ctx, [{"file": mart["file"], "row": mart["row"], "zero_vat": True, "type_chosen": "카과"}])
    assert mart["key"] not in (res.get("amounts") or {})
    now = _rows(ctx)["가상마트"]
    assert now["type_chosen"] == "카과" and now["vat"] == "1818" and now["zero_vat"] == ""
    # 이미 세액 0 인데 한 번 더(화면이 늦게 안 것) — 받아들였다고 돌려준다
    save_changes(ctx, [{"file": mart["file"], "row": mart["row"], "type_chosen": "카면", "zero_vat": True}])
    twice = save_changes(ctx, [{"file": mart["file"], "row": mart["row"], "zero_vat": True}])["amounts"][mart["key"]]
    assert twice["zero"] is True and twice["vat"] == 0 and twice["changed"] is False


def test_undo_asks_before_dropping_cards_basics_and_approvals(tmp_path):
    """④ 새로 더한 곳의 카드번호 · 위하고 기초정보 · 적어 둔 승인번호는 휴지통에 남지 않는다 — 가져온 뒤 한 일로 세어 묻는다(번호는 보이지 않는다)."""
    from kafa import client_basics
    from kafa.lookup import approvals
    from kafa.lookup.cards import load_cards, save_cards
    ctx, base = _ctx(tmp_path)
    a.import_survey(ctx, *_survey(tmp_path, [["새곳", "법인", "있음", "", ""], ["빈곳", "법인", "있음", "", ""]]))
    save_cards({"새곳": [{"number": "9410123456781234"}, {"number": "9410876543214321"}]})
    client_basics._save_all({"새곳": {"일반": [{"이름": "가상거래처"}]}})
    approvals.put(a._paths(ctx).internal, {"새곳/11월.xlsx#2": ("12345678", "2026-11-02|39000")})
    pre = {c["name"]: c for c in a.import_undo(ctx, preview=True)["clients"]}
    item = pre["새곳"]
    assert item["ask"] and "카드번호 2장" in item["line"] and "위하고 기초정보" in item["line"] and "적어 둔 승인번호 1건" in item["line"]
    assert item["lost"] == ["카드번호 2장", "위하고 기초정보", "적어 둔 승인번호 1건"]
    assert "1234" not in item["line"] and "4321" not in item["line"]
    assert pre["빈곳"]["ask"] is False and pre["빈곳"]["lost"] == []
    r = a.import_undo(ctx)                                  # 고르지 않으면 그대로
    assert r["kept"] == ["새곳"] and len(load_cards()["새곳"]) == 2 and client_basics.get("새곳")


def test_restore_keeps_general_for_no_vat_and_no_staff_welfare(tmp_path, nov):
    """⑤ 바꾸기 전 유형으로 돌릴 때도 다른 '일반' 규칙 — 직원 없는 곳의 복리후생비(DED-009)면 일반 그대로, 소모품비면 카과."""
    from kafa.rules.deductibility import restore_type
    assert restore_type("카과", amounts=("30000", "0", "0", "30000")) == "일반"           # 세액 없는 카과(DED-008)
    assert restore_type("카과", amounts=("27273", "2727", "0", "30000")) == "카과"
    assert restore_type("카과", account_code=811, profile={"has_employees": False}) == "일반"
    assert restore_type("카과", account_code=811, profile={"has_employees": True}) == "카과"
    assert restore_type("카과", account_code=830, profile={"has_employees": False}) == "카과"
    assert restore_type("카면", account_code=811, profile={"has_employees": False}) == "카면"
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {"client_type": "corporate", "has_employees": False}, new=True)
    a.add_client_folder(ctx, "가상상사")
    _xlsx(base / "1_받은자료" / "가상상사" / "11월.xlsx",
          [_row("가상식당", "666-66-66663", "11-07", 48000, 업태="음식점", 종목="한식"),
           _row("가상국밥", "888-88-88881", "11-09", 33000, 업태="음식점", 종목="한식")])
    run_prepare(ctx)
    rows = _rows(ctx)
    food, soup = rows["가상식당"], rows["가상국밥"]
    for r, acct in ((food, "복리후생비"), (soup, "소모품비")):
        save_changes(ctx, [{"file": r["file"], "row": r["row"], "chosen": "접대비", "type_chosen": "일반", "type_prev": "카과"}])
        save_changes(ctx, [{"file": r["file"], "row": r["row"], "chosen": acct}])
    st = sheet_state(ctx)
    assert st["type_restore"]["no_staff"] == ["가상상사"] and "811" in st["type_restore"]["welfare_codes"]
    assert run_finish(ctx, client="가상상사", reviewed=[food["key"], soup["key"]], period="2026-11")["ok"]
    up = _uploaded(ctx, "가상상사")
    assert int(up["가상식당"]["유형"]) == 3 and up["가상식당"]["공제여부"] == "불공제"
    assert int(up["가상국밥"]["유형"]) == 57


def test_no_vat_row_does_not_remember_raw_type_before_general():
    """⑤ 세액 없는 카과 건에 접대비가 추천돼 '일반' — 계정 규칙이 없었어도 DED-008 로 일반이라 돌릴 유형을 남기지 않는다."""
    from decimal import Decimal

    from kafa.desk import sheet_row
    from kafa.rules.engine import classify_row
    from kafa.rules.models import InputRow
    src = InputRow(연도="2026", 일자="11-07", 거래처="가상포차", 공급가액=Decimal(30000), 세액=Decimal(0), 합계=Decimal(30000),
                   국세청="공제", 유형="카과", 차변계정="(판)접대비(기업업무추진비)", 전표상태="확정가능", raw_index=2)
    c = classify_row(src)
    c.needs_review = True
    r = sheet_row("가상상사", "가상상사/11월.xlsx", c, {813: "(판)접대비"})
    assert r.type_chosen == "일반" and r.type_prev == ""


def test_staff_picked_checks_mark_fingerprint(tmp_path, nov):
    """⑥ 확정 표시는 지금 거래(날짜 | 합계)와 맞을 때만 — 다른 거래의 옛 표시로 확인 요청에서 빠지지 않는다. 묶어 둔 '?…' 표시도 같은 셈."""
    from kafa.screen import reviewed_store
    ctx, base = _ctx(tmp_path)
    a.add_client_folder(ctx, "가상상사")
    _xlsx(base / "1_받은자료" / "가상상사" / "11월.xlsx",
          [_pg("네이버파이낸셜(주)", "999-99-99990", "11-02", 39000)[:14] + ["(판)소모품비", "", "", "확정가능", "999-99-99990"]])
    run_prepare(ctx)
    naver = _rows(ctx)["네이버파이낸셜(주)"]
    reviewed_store.update(a._paths(ctx).internal, {naver["key"]: "2026-10-30|12000"})        # 다른 거래의 표시
    assert sum(c["count"] for c in a.pg_requests(ctx)["clients"]) == 1
    held = f"?2026-11-02|39000|{naver['chosen']}|0|{naver['type_chosen']}"
    reviewed_store.update(a._paths(ctx).internal, {naver["key"]: held})                       # 휴지통에서 되살린 같은 값
    assert sum(c["count"] for c in a.pg_requests(ctx)["clients"]) == 0
