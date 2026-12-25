"""대조표 줄 잇기(kafa/wehago_compare.py) — 합성 자료만."""
from kafa.wehago_compare import Line, compare, key, vendor_core


def B(i, d, v, t, acct, vt, kacct, ktype, **kw):
    return Line(idx=i, date=d, vendor=v, total=t, acct=acct, vtype=vt, kafa_acct=kacct, kafa_type=ktype, **kw)


def A(i, d, v, t, acct, vt, **kw):
    return Line(idx=i, date=d, vendor=v, total=t, acct=acct, vtype=vt, **kw)


def test_same_key_ignores_spacing_corp_marks_and_date_shape():
    assert key(Line(0, "2026.11.03", "(주)합성 카페", 12500)) == key(Line(1, "2026-11-03", "합성카페 주식회사", 12500))
    assert vendor_core("ＡＢＣ（주）") == "abc"
    assert key(Line(0, "2026-11-03", "합성카페", 12500)) != key(Line(1, "2026-11-03", "합성카페", -12500))   # 결제 ↔ 취소(D8)


def test_one_to_one_same_diff_and_fixed():
    before = [B(0, "2026-11-02", "새벽정육점", 86000, "미추천", "카과", "(판)복리후생비", "카과"),
              B(1, "2026-11-03", "합성카페", 12500, "(판)접대비", "카과", "(판)접대비", "일반")]
    after = [A(0, "2026-11-02", "새벽정육점", 86000, "(판)복리후생비", "카과"),
             A(1, "2026-11-03", "합성카페", 12500, "(판)접대비", "카과")]
    r = compare(before, after)
    assert [x["state"] for x in r.after] == ["same", "diff"] and r.after[1]["diff"] == ["type"]
    assert [x["fixed"] for x in r.before] == [True, False] and r.summary["fixed"] == 1


def test_duplicates_split_by_business_number_then_by_value_count():
    before = [B(0, "2026-11-05", "한결인쇄", 4500, "미추천", "카과", "(판)소모품비", "카과", bizno="1"),
              B(1, "2026-11-05", "한결인쇄", 4500, "미추천", "카과", "(판)복리후생비", "카과", bizno="2")]
    after = [A(0, "2026-11-05", "한결인쇄", 4500, "(판)복리후생비", "카과", bizno="2"),
             A(1, "2026-11-05", "한결인쇄", 4500, "(판)소모품비", "카과", bizno="1")]
    r = compare(before, after)                                     # D2 — 사업자번호로 1:1
    assert [(x["before"], x["state"]) for x in r.after] == [(1, "same"), (0, "same")]
    assert [x["same"] for x in r.after] == ["1/2", "2/2"]
    # 보조 열쇠가 없으면 값 개수로(D4) — 순서가 달라도 같은 값끼리
    before = [B(0, "d", "편의점", 2000, "미추천", "카과", "소모품비", "카과"), B(1, "d", "편의점", 2000, "미추천", "카과", "소모품비", "카과"),
              B(2, "d", "편의점", 2000, "미추천", "카과", "복리후생비", "카과")]
    after = [A(0, "d", "편의점", 2000, "복리후생비", "카과"), A(1, "d", "편의점", 2000, "소모품비", "카과"), A(2, "d", "편의점", 2000, "미추천", "카과")]
    r = compare(before, after)
    assert [x["state"] for x in r.after] == ["same", "same", "diff"]
    assert "값 개수로 비교" in r.after[0]["note"]


def test_one_side_only_skip_and_no_kafa():
    before = [B(0, "d", "통행료", 3300, "미추천", "일반", "여비교통비", "일반"),
              B(1, "d", "통행료", 3300, "미추천", "일반", "여비교통비", "일반"),
              B(2, "d", "합성마트", 27500, "미추천", "카과", "소모품비", "카과"),
              B(3, "d", "합성상점", 9000, "미추천", "카과", "접대비", "일반", skip=True),
              B(4, "d", "합성문구", 1000, "미추천", "카과", None, None)]
    after = [A(0, "d", "통행료", 3300, "여비교통비", "일반"), A(1, "d", "통행료", 3300, "여비교통비", "일반"),
             A(2, "d", "통행료", 3300, "미추천", "일반", status="중복전표"),
             A(3, "d", "합성상점", 9000, "미추천", "카과"), A(4, "d", "합성문구", 1000, "미추천", "카과"),
             A(5, "d", "새가게", 5000, "미추천", "카과")]
    r = compare(before, after)
    st = {x["idx"]: (x["state"], x["note"]) for x in r.after}
    assert st[0][0] == st[1][0] == "same"
    assert st[2] == ("only_after", "위하고 중복전표")                         # D5
    assert st[3][0] == "skip" and st[4][0] == "no_kafa" and st[5] == ("only_after", "kafa 처리 뒤 들어온 줄")
    assert next(x for x in r.before if x["idx"] == 2)["state"] == "only_before"   # D6 — 개인카드 등
    assert r.summary["only_after"] == 2 and r.summary["only_before"] == 1 and r.summary["groups"] == 1


def test_account_names_compared_through_the_given_normaliser():
    codes = {"(판)복리후생비": "811", "복리후생비": "811", "811": "811"}
    before = [B(0, "d", "가게", 1000, "미추천", "카과", "(판)복리후생비", "카과")]
    after = [A(0, "d", "가게", 1000, "811", "카과")]
    assert compare(before, after).after[0]["state"] == "diff"                 # 이름 ↔ 코드 — 그대로면 다르다
    r = compare(before, after, norm_acct=lambda v: codes.get(str(v), str(v)))
    assert r.after[0]["state"] == "same"


# ── 서버: 처리하기 → 대조표(고치기 전) → 고친 뒤 파일 넣기 ──

def test_compare_state_before_and_after_with_collect_log(tmp_path):
    import base64

    from kafa.desk import Paths, prepare
    from kafa.screen import actions as a
    from kafa.screen.server import Ctx, save_changes, sheet_state
    from tests.test_desk import _done, _todo, _xlsx
    b = tmp_path / "kafa"
    Paths(b).ensure()
    ctx = Ctx(base=b)
    src = tmp_path / "3월.xlsx"
    rows = [_done(), _todo(), _todo(vendor="라마바약국", bizno="333-33-33336", 업태="보건", 종목="약국", 일자="03-20", 합계=5500)]
    _xlsx(src, rows)
    r = a.save_upload(ctx, "고객A", "3월.xlsx", base64.b64encode(src.read_bytes()).decode())
    assert r["ok"]
    ev = a.compare_state(ctx, "고객A", "2026-03")["events"]
    assert [(e["what"], e["how"], e["rows"]) for e in ev] == [("수집", "직접 넣기", 3)]      # 수집 일자 · 시각 기억
    prepare(b)
    st = a.compare_state(ctx, "고객A", "2026-03")
    assert st["after"] is None and len(st["before"]) == 3 and st["has_snapshot"]
    # 전표 검토에서 계정을 정한다 → 대조표의 kafa 값으로
    sheet = sheet_state(ctx)["rows"]
    todo = next(x for x in sheet if x["vendor"] == "가나다인쇄소")
    assert save_changes(ctx, [{"file": todo["file"], "row": todo["row"], "chosen": "(판)도서인쇄비"}])["ok"]
    st = a.compare_state(ctx, "고객A", "2026-03")
    assert next(x for x in st["before"] if x["vendor"] == "가나다인쇄소")["kafa"][0] == "(판)도서인쇄비"
    # 위하고에서 고치고(인쇄소만) 다시 받은 파일 — 약국은 그대로, 새 줄 하나
    fixed = [list(x) for x in rows]
    fixed[1][14] = "도서인쇄비"                                        # 위하고는 '(판)' 없이 — 같은 계정(코드로 비교, 검토)
    fixed.append(_todo(vendor="새가게", bizno="444-44-44445", 일자="03-28", 합계=3300))
    after = tmp_path / "다시.xlsx"
    _xlsx(after, fixed)
    st = a.compare_after(ctx, "고객A", "2026-03", "다시.xlsx", base64.b64encode(after.read_bytes()).decode())
    by = {x["vendor"]: x["state"] for x in st["after"]}
    assert by["가나다인쇄소"] == "same" and by["새가게"] == "only_after"
    assert by["행복문구"] == "same"                                    # 위하고가 채운 줄 — kafa 도 그 값
    assert by["라마바약국"] in ("diff", "no_kafa")                       # 아직 미추천(kafa 값과 다르거나 kafa 도 계정 없음)
    assert next(x for x in st["before"] if x["vendor"] == "가나다인쇄소")["fixed"] is True
    assert [e["what"] for e in st["events"]][-1] == "다시 받음"
    import pytest as _pt
    with _pt.raises(a.ActionError):
        a.compare_after(ctx, "고객A", "2026-04", "다시.xlsx", base64.b64encode(after.read_bytes()).decode())   # 그 달 거래 없음


def test_records_survive_finish_reuse_and_rename(tmp_path):
    """검토 후속 — 업로드본 만들기 뒤에도 '위하고 원래 값'은 처리하기 때 것, 같은 이름의 새 파일이 앞 기록을 지우지 않음, 이름 바꾸기에 따라감,
    같은 계정을 다르게 적어도 같음, 중복으로 빠진 줄은 고치기 전에 넣지 않음."""
    from types import SimpleNamespace as NS

    from kafa import wehago_compare as wc
    from kafa.rules.models import ClassifiedRow, InputRow

    def cr(acct, k, skip_reason=""):
        src = InputRow(연도="2026", 일자="03-15", 거래처="가나다인쇄소", 합계=22000, 차변계정=acct, 유형="카과", raw_index=0)
        return ClassifiedRow(차변계정코드=k, 유형코드=57, source=src, skipped=bool(skip_reason), skip_reason=skip_reason)
    wc.save_snapshot(tmp_path, "고객A", "3월.xlsx", [cr("", None)], "prepare")
    wc.save_snapshot(tmp_path, "고객A", "3월.xlsx", [cr("(판)도서인쇄비", 826)], "finish")   # 업로드본 만들기 — 줄에 정한 값이 얹혀 옴
    row = wc.load_snapshot(tmp_path, "고객A")["3월.xlsx"]["rows"]["0"]
    assert row["w_acct"] == "" and row["k_acct"] == 826                      # 위하고 원래 값은 처리하기 때 것
    wc.save_snapshot(tmp_path, "고객A", "3월.xlsx", [cr("", None)], "prepare")   # 같은 이름의 새 파일
    snap = wc.load_snapshot(tmp_path, "고객A")
    assert len(snap) == 2 and any("@" in k for k in snap)
    wc.log_event(tmp_path, "고객A", "2026-03", "수집", how="직접 넣기", rows=1)
    wc.move_client(tmp_path, "고객A", "고객B")
    assert wc.load_snapshot(tmp_path, "고객A") == {} and len(wc.load_snapshot(tmp_path, "고객B")) == 2
    assert wc.events(tmp_path, "고객B", "2026-03")[0]["how"] == "직접 넣기"
    del NS


def test_account_key_code_first_then_bare_name():
    from kafa.wehago_compare import AcctKey
    assert AcctKey(826, "(판)도서인쇄비") == AcctKey(None, "도서인쇄비")        # 한쪽을 모르면 표시 뗀 이름으로
    assert AcctKey(826, "(판)도서인쇄비") != AcctKey(526, "(제)도서인쇄비")     # 둘 다 알면 코드로(판관 ≠ 제조)
    assert AcctKey(None, "") == AcctKey(None, "")


def test_compare_after_takes_the_wehago_grid_read_file(tmp_path, monkeypatch):
    """S1 — 위하고 표 읽기 파일(kafa_위하고표_….json, 콘솔 스크립트가 받은 것)도 '고친 뒤'로. 날짜 YYYYMMDD · 유형 코드 · 차변계정 이름을
    대조표 모양으로. 열린 회사 사업자번호가 그 수임처와 다르면 넣지 않는다. 엑셀과 한 달에 하나만(나중에 넣은 것)."""
    import base64
    import json

    import pytest as _pt

    from kafa.desk import Paths, prepare
    from kafa.io_wehago.reader import read_download_xlsx
    from kafa.rules.vat_type import label_to_code
    from kafa.screen import actions as a
    from kafa.screen.server import Ctx, save_changes, sheet_state
    from tests.test_desk import _done, _todo, _xlsx
    b = tmp_path / "kafa"
    Paths(b).ensure()
    ctx = Ctx(base=b)
    src = tmp_path / "3월.xlsx"
    rows = [_done(), _todo()]
    _xlsx(src, rows)
    assert a.save_upload(ctx, "고객A", "3월.xlsx", base64.b64encode(src.read_bytes()).decode())["ok"]
    prepare(b)
    todo = next(x for x in sheet_state(ctx)["rows"] if x["vendor"] == "가나다인쇄소")
    assert save_changes(ctx, [{"file": todo["file"], "row": todo["row"], "chosen": "(판)도서인쇄비"}])["ok"]
    fixed = [list(x) for x in rows]
    fixed[1][14] = "도서인쇄비"
    xl = tmp_path / "다시.xlsx"
    _xlsx(xl, fixed)

    def grid(company=""):
        out = []
        for i, r in enumerate(read_download_xlsx(xl)):
            d = f"{r.연도}{r.일자}".replace("-", "")
            out.append({"seq": f"{i + 1:04d}", "date": d, "vendor": r.거래처, "total": float(r.합계), "type": str(label_to_code(r.유형) or ""),
                        "debit_name": r.차변계정 or "", "bizno": r.사업자등록번호, "item": r.품명, "supply": float(r.공급가액), "vat": float(r.세액)})
        body = {"kind": "kafa-wehago-grid", "version": 1, "run": "t", "period": "2026-03", "company_bizno": company, "count": len(out), "rows": out}
        return base64.b64encode(json.dumps(body, ensure_ascii=False).encode()).decode()

    monkeypatch.setattr(a, "clients_overview", lambda ctx: [{"name": "고객A", "bizno": "123-45-67890"}])
    st = a.compare_after(ctx, "고객A", "2026-03", "kafa_위하고표_t.json", grid("3333333331"))   # 고른 수임처를 믿는다 — 넣고 알림
    assert "다릅니다" in st["warn"]
    with _pt.raises(a.ActionError, match="위하고 표 읽기 파일이 아닙니다"):
        a.compare_after(ctx, "고객A", "2026-03", "x.json", base64.b64encode(b'{"rows": []}').decode())
    st = a.compare_after(ctx, "고객A", "2026-03", "kafa_위하고표_t.json", grid("1234567890"))
    by = {x["vendor"]: x for x in st["after"]}
    assert by["가나다인쇄소"]["state"] == "same" and by["행복문구"]["state"] == "same" and "warn" not in st
    assert by["가나다인쇄소"]["type"] in ("카과", "일반", "카면")                  # 코드(57 …)를 이름으로
    assert [e["how"] for e in st["events"]][-1] == "위하고 표 읽기"
    st = a.compare_after(ctx, "고객A", "2026-03", "kafa_위하고표_t.json", grid(""))   # 회사 확인 못 함 — 넣되 알림
    assert st["warn"] and [e["how"] for e in st["events"]][-1] == "위하고 표 읽기(회사 확인 못 함)"
    a.compare_after(ctx, "고객A", "2026-03", "다시.xlsx", base64.b64encode(xl.read_bytes()).decode())
    from kafa.wehago_compare import SNAP_DIR
    snap = b / "_내부" / SNAP_DIR / "고객A"
    assert (snap / "2026-03_고친뒤.xlsx").exists() and not (snap / "2026-03_고친뒤.json").exists()   # 한 달에 하나
    with _pt.raises(a.ActionError, match="2026년 4월 거래가 없습니다"):
        a.compare_after(ctx, "고객A", "2026-04", "kafa_위하고표_t.json", grid("1234567890"))


def test_tiebreak_ignores_bizno_hyphens_and_amount_shape():
    """같은 건 여럿 — 사업자번호 하이픈 · 금액 모양('4091.0')만 달라도 같은 값으로 가른다(엑셀 ↔ 위하고 표 읽기, 검토 후속).
    계정이 서로 바뀌어 들어간 것을 '같음'으로 숨기지 않는다."""
    before = [B(0, "2026-03-05", "가게", 4500, "", "", "소모품비", "카과", bizno="111-11-11119", supply="4091.0"),
              B(1, "2026-03-05", "가게", 4500, "", "", "복리후생비", "카과", bizno="222-22-22227", supply="4091.0")]
    after = [A(0, "2026-03-05", "가게", 4500, "복리후생비", "카과", bizno="1111111119", supply="4091"),
             A(1, "2026-03-05", "가게", 4500, "소모품비", "카과", bizno="2222222227", supply="4091")]
    r = compare(before, after)
    assert [x["state"] for x in r.after] == ["diff", "diff"]


def test_grid_lines_blank_pending_debit_and_mark_unknown_status():
    from kafa.screen.actions import _grid_lines
    rows = [{"date": "20260305", "vendor": "가게", "total": 4500, "type": "57", "debit_name": "미추천", "debit_code": "", "status": "3"},
            {"date": "20260306", "vendor": "가게", "total": 1100, "type": "3", "debit_name": "현금", "debit_code": "10100", "status": "9"}]
    a, b = _grid_lines(rows, "2026-03", {57: "카과", 3: "일반"}, {"9": "중복전표"})
    assert (a.acct, a.vtype, a.status) == ("", "카과", "#3") and (b.acct, b.vtype, b.status) == ("현금", "일반", "중복전표")


def test_grid_lines_use_the_hidden_account_code():
    """위하고 숨은 계정 코드(5자리) ÷ 100 = kafa 코드(2026-12-19 실화면) — 이름이 띄어쓰기 · 표기로 달라도 그 수임처 계정표 이름으로 맞춘다."""
    from kafa.screen.actions import _grid_lines
    rows = [{"date": "20261003", "vendor": "가게", "total": 1100, "type": "3", "debit_name": "(제)여비교통 비", "debit_code": "51200", "status": "1"},
            {"date": "20261004", "vendor": "가게", "total": 1100, "type": "3", "debit_name": "(제)촬영비", "debit_code": "52800", "status": "1"},
            {"date": "20261005", "vendor": "가게", "total": 1100, "type": "3", "debit_name": "미추천", "debit_code": "", "status": "5"}]
    from kafa.desk import _names
    from kafa.rules.accounts import map_account_name_to_code
    resolve = lambda n: getattr(map_account_name_to_code(str(n)), "value", None)   # noqa: E731
    a, b, c = _grid_lines(rows, "2026-10", {3: "일반"}, {"5": "미추천"}, _names(None), 100, resolve)
    assert a.acct == _names(None)[512] and (c.acct, c.status) == ("", "미추천")
    assert b.acct == "(제)촬영비"                       # 기본표의 528(포장비)로 바꾸지 않는다 — 수임처 전용 계정(검토)


def test_fix_list_from_first_values_then_from_the_latest_grid_read(tmp_path, monkeypatch):
    """고칠 목록(S2) — 표 읽기가 없으면 처음 받은 값과 kafa 값이 다른 줄, 있으면 그 달 가장 최근 표 읽기와 다른 줄만 위하고 화면 줄 차례대로."""
    import base64
    import json

    from kafa.desk import Paths, prepare
    from kafa.io_wehago.reader import read_download_xlsx
    from kafa.rules.vat_type import label_to_code
    from kafa.screen import actions as a
    from kafa.screen.server import Ctx, save_changes, sheet_state
    from tests.test_desk import _done, _todo, _xlsx
    b = tmp_path / "kafa"
    Paths(b).ensure()
    ctx = Ctx(base=b)
    src = tmp_path / "3월.xlsx"
    rows = [_done(), _todo(), _todo(vendor="라마바약국", bizno="333-33-33336", 업태="보건", 종목="약국", 일자="03-20", 합계=5500)]
    _xlsx(src, rows)
    assert a.save_upload(ctx, "고객A", "3월.xlsx", base64.b64encode(src.read_bytes()).decode())["ok"]
    prepare(b)
    sheet = {x["vendor"]: x for x in sheet_state(ctx)["rows"]}
    assert save_changes(ctx, [{"file": sheet["가나다인쇄소"]["file"], "row": sheet["가나다인쇄소"]["row"], "chosen": "(판)도서인쇄비"},
                              {"file": sheet["라마바약국"]["file"], "row": sheet["라마바약국"]["row"], "chosen": "(판)복리후생비"}])["ok"]
    fl = a.fix_list(ctx, "고객A", "2026-03")
    assert fl["source"] == "collected" and {x["vendor"] for x in fl["items"]} == {"가나다인쇄소", "라마바약국"}
    first = next(x for x in fl["items"] if x["vendor"] == "가나다인쇄소")
    assert first["what"] == ["acct"] and first["kafa"][0] == "(판)도서인쇄비" and first["now"][0] == ""

    # 위하고에서 인쇄소만 손으로 고친 뒤 표를 읽어 자료 넣기로 — 약국만 남는다, 화면 줄 차례(pos)
    grid = []
    for i, r in enumerate(read_download_xlsx(src)):
        acct = "도서인쇄비" if r.거래처 == "가나다인쇄소" else (r.차변계정 or "")
        grid.append({"seq": f"{i + 1:04d}", "date": f"{r.연도}{r.일자}".replace("-", ""), "vendor": r.거래처, "total": float(r.합계),
                     "type": str(label_to_code(r.유형) or ""), "debit_name": acct, "bizno": r.사업자등록번호})
    body = {"kind": "kafa-wehago-grid", "version": 1, "company_bizno": "", "read_at": "2026-12-19T03:00:00Z", "rows": [{"date": "20260101", "vendor": "x", "total": 1}] + grid}
    monkeypatch.setattr(a, "clients_overview", lambda ctx: [{"name": "고객A", "bizno": ""}])
    a.save_upload(ctx, "고객A", "kafa_위하고표_t.json", base64.b64encode(json.dumps(body, ensure_ascii=False).encode()).decode())
    fl = a.fix_list(ctx, "고객A", "2026-03")
    assert fl["source"] == "grid" and fl["read_at"].startswith("2026-12-19") and not fl["partial"]
    x = fl["items"][0]
    assert [i["vendor"] for i in fl["items"]] == ["라마바약국"] and (x["pos"], x["mpos"], x["seq"]) == (4, 3, "0003")   # 표 · 이 달 차례 · 위하고 번호
    assert fl["range"] == ["2026-01-01", "2026-03-20"] and fl["read_rows"] == 4
    assert fl["counts"]["fix"] == 1 and fl["counts"]["same"] >= 2 and not fl["missing"]

    # 더 최근이지만 그 달 일부만 담은 표 읽기(대행사 조회용 등)는 고르지 않는다(검토)
    part = {**body, "read_at": "2026-12-20T03:00:00Z", "rows": [grid[2]]}
    a.save_upload(ctx, "고객A", "kafa_위하고표_p.json", base64.b64encode(json.dumps(part, ensure_ascii=False).encode()).decode())
    fl = a.fix_list(ctx, "고객A", "2026-03")
    assert fl["read_at"].startswith("2026-12-19") and not fl["missing"]

    # 다시 받은 엑셀(고친 뒤)이 더 최근이면 그것으로 — 대조표와 같은 기준(검토)
    fixed = [list(x) for x in rows]
    fixed[1][14] = "도서인쇄비"
    fixed[2][14] = "(판)복리후생비"
    xl = tmp_path / "다시.xlsx"
    _xlsx(xl, fixed)
    import os
    import time as _t
    a.compare_after(ctx, "고객A", "2026-03", "다시.xlsx", base64.b64encode(xl.read_bytes()).decode())
    xp = b / "_내부" / "대조" / "고객A" / "2026-03_고친뒤.xlsx"
    os.utime(xp, (_t.time() + 10 ** 7, _t.time() + 10 ** 7))
    fl = a.fix_list(ctx, "고객A", "2026-03")
    assert fl["source"] == "xlsx" and fl["counts"]["fix"] == 0 and not fl["items"]


def test_fix_list_counts_unknown_lines_and_no_snapshot(tmp_path, monkeypatch):
    """kafa 가 모르는 위하고 줄(처리 뒤 들어온 줄)은 수로 — '모두 같음'으로 숨기지 않는다. 처리 기록이 없는 달은 has_snapshot False."""
    import base64
    import json

    from kafa.desk import Paths, prepare
    from kafa.screen import actions as a
    from kafa.screen.server import Ctx
    from tests.test_desk import _done, _xlsx
    b = tmp_path / "kafa"
    Paths(b).ensure()
    ctx = Ctx(base=b)
    src = tmp_path / "3월.xlsx"
    _xlsx(src, [_done()])
    a.save_upload(ctx, "고객A", "3월.xlsx", base64.b64encode(src.read_bytes()).decode())
    prepare(b)
    assert a.fix_list(ctx, "고객A", "2026-04")["has_snapshot"] is False
    from kafa.io_wehago.reader import read_download_xlsx
    r = read_download_xlsx(src)[0]
    rows = [{"date": f"{r.연도}{r.일자}".replace("-", ""), "vendor": r.거래처, "total": float(r.합계), "type": "57", "debit_name": r.차변계정},
            {"date": f"{r.연도}0329", "vendor": "새가게", "total": 3300.0, "type": "57", "debit_name": ""}]
    monkeypatch.setattr(a, "clients_overview", lambda ctx: [{"name": "고객A", "bizno": ""}])
    body = {"kind": "kafa-wehago-grid", "version": 1, "read_at": "2026-12-19T03:00:00Z", "rows": rows}
    a.save_upload(ctx, "고객A", "kafa_위하고표_t.json", base64.b64encode(json.dumps(body, ensure_ascii=False).encode()).decode())
    fl = a.fix_list(ctx, "고객A", "2026-03")
    assert fl["counts"]["only_after"] == 1 and fl["has_snapshot"]


def test_fix_list_uploaded_looks_only_at_files_of_that_month(tmp_path):
    """'uploaded'(위하고에서 직접 채우라는 안내)는 그 달 줄이 든 파일의 업로드본만 본다 — 다른 달을 올렸다고 이 달 안내가 바뀌지 않는다(검토 후속)."""
    import base64

    from kafa.desk import Paths, prepare
    from kafa.screen import actions as a
    from kafa.screen.server import Ctx
    from kafa.wehago_compare import _save, _snap_path, load_snapshot
    from tests.test_desk import _done, _xlsx
    b = tmp_path / "kafa"
    Paths(b).ensure()
    ctx = Ctx(base=b)
    src = tmp_path / "3월.xlsx"
    _xlsx(src, [_done()])
    a.save_upload(ctx, "고객A", "3월.xlsx", base64.b64encode(src.read_bytes()).decode())
    prepare(b)
    internal = b / "_내부"
    snap = load_snapshot(internal, "고객A")
    assert a.fix_list(ctx, "고객A", "2026-03")["uploaded"] is False
    # 2월 파일만 업로드본을 만든 기록 — 3월 안내는 그대로
    snap["2월.xlsx"] = {"stage": "finish", "at": "2026-12-01 09:00", "rows": {"0": {"date": "2026-02-10", "vendor": "x", "total": 1000}}}
    _save(_snap_path(internal, "고객A"), snap)
    assert a.fix_list(ctx, "고객A", "2026-03")["uploaded"] is False
    # 3월 줄이 든 파일의 업로드본이면 그 달은 올린 것
    snap["2월.xlsx"]["rows"]["1"] = {"date": "2026-03-02", "vendor": "y", "total": 2000}
    _save(_snap_path(internal, "고객A"), snap)
    assert a.fix_list(ctx, "고객A", "2026-03")["uploaded"] is True
    # 대조표 머리 '받은 파일 N개' — 그 달 줄이 든 파일 수(같은 파일을 다시 넣어 수집 기록이 늘어도 그대로)
    assert a.compare_state(ctx, "고객A", "2026-03")["files"] == 2
    assert a.compare_state(ctx, "고객A", "2026-02")["files"] == 1
    from kafa.wehago_compare import log_event
    for _ in range(3):
        log_event(internal, "고객A", "2026-03", "수집", "직접 넣기", 1, "3월.xlsx")
    assert a.compare_state(ctx, "고객A", "2026-03")["files"] == 2
