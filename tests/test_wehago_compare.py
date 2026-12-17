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
