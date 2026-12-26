"""전체 시스템 여섯 번째 써 보기 — 낮음 고침(2026-12-26). 합성 값만(이름 · 번호 · 금액은 지어낸 것)."""
from decimal import Decimal

import pytest

from kafa.desk import Paths
from kafa.screen import actions as a
from kafa.screen.server import Ctx


def _ctx(tmp_path):
    base = tmp_path / "kafa"
    Paths(base).ensure()
    return Ctx(base=base), base


# ── 업무 비서: 수임처 삭제 · 넣은 파일 전체 삭제도 '직접 하신 일'에 ──

def test_screen_notes_for_removing_clients_and_all_files(tmp_path):
    from kafa.screen import assistant_actions as AA
    from kafa.screen.server import _screen_note
    ctx, _ = _ctx(tmp_path)
    conv = AA._conv(ctx)
    _screen_note(ctx, "/api/remove-client", {"client": "가상상사"}, {"ok": True})
    _screen_note(ctx, "/api/remove-clients", {"clients": ["가상상사", "나라인쇄"]}, {"ok": True})
    _screen_note(ctx, "/api/remove-all-files", {"client": "가상상사"}, {"ok": True, "removed": 3})
    _screen_note(ctx, "/api/remove-all-files", {"client": "가상상사", "preview": True}, {"ok": True, "preview": True})
    notes = [t["text"] for t in conv.turns if t["role"] == "note"]
    assert notes[0] == "담당자가 수임처 가상상사를 지웠습니다(휴지통)"
    assert notes[1] == "담당자가 수임처 2곳을 지웠습니다(휴지통)"
    assert notes[2].startswith("담당자가 가상상사 넣은 파일 3개를 지웠습니다")
    assert len(notes) == 3                                                   # 미리 보기는 적지 않는다


# ── 보드 · 작업 화면: 업로드본이 둘 이상이면 수를 ──

def test_stage_label_counts_uploads_and_marked_without_nested_parens():
    from kafa.progress import stage_of
    kw = dict(waiting=0, sheet_rows=0, sheet_pick=0, processed=1, marked="")
    assert stage_of(**kw, uploads=1)[1] == "업로드본 있음 — 위하고에 올리기"
    assert stage_of(**kw, uploads=2)[1] == "업로드본 2개 — 모두 위하고에 올리기"
    done = stage_of(**{**kw, "marked": "2026-12-26 10:00"}, uploads=0, kafa_work=False)[1]
    assert done == "끝 — 위하고에서 처리 · 12월 26일(토) 표시" and "((" not in done and "))" not in done


# ── 검토 리포트: 낯선 낱말 · 담당자 확정 · 조사 ──

def _row(status="", verdict=None, basis=("VAT-001",), vtype="카과"):
    from kafa.rules.models import ClassifiedRow, Deduct, InputRow, Verdict
    src = InputRow(연도="2026", 일자="11-15", 거래처="가상문구", 사업자등록번호="111-11-11111", 품명="x",
                   공급가액=Decimal("10000"), 세액=Decimal("1000"), 합계=Decimal("11000"), 유형=vtype, 전표상태=status)
    return ClassifiedRow(유형코드=57, 차변계정코드=830, 대변계정코드=338, 공제여부=Deduct.DEDUCTIBLE, source=src,
                         판정유형=verdict or Verdict.RULE_CONFIRMED, 판정근거=list(basis))


def test_review_report_counts_desk_rows_and_uses_plain_words(tmp_path):
    import csv
    import io

    from kafa.config_loader import status_settings
    from kafa.report.review import build_review, render_report, write_review_csv
    from kafa.rules.models import Verdict
    desk = status_settings()[1]
    rows = [_row(desk), _row(desk, Verdict.RECOMMENDED), _row(""), _row("", Verdict.UNRESOLVED)]
    rows[1].needs_review = True                                                # 담당자가 고른 건은 검토 표시가 남아도 '담당자 확정'
    rep = build_review(rows)
    assert (rep.desk_done, rep.auto_done, rep.needs_human) == (2, 1, 1)
    txt = render_report(rep)
    assert "자동처리율" in txt and "담당자 확정 2" in txt and "확인할 것 1" in txt
    for word in ("스킵", "반전", "의제후보", "사람확인"):
        assert word not in txt.split("\n\n")[0], word
    assert "뺀 건" in txt and "환불 · 취소" in txt and "의제 매입 후보" in txt
    p = write_review_csv(rows, tmp_path / "r.csv")
    head, *lines = list(csv.reader(io.StringIO(p.read_text(encoding="utf-8-sig"))))
    col = head.index("판정유형")
    assert [x[col] for x in lines] == ["담당자 확정", "담당자 확정", "규칙 확정", "미해소"]


def test_explain_vat_josa_follows_batchim():
    from kafa.recommend.explain import _eul, explain
    assert _eul("카과") == "를" and _eul("일반") == "을" and _eul("ABC") == "을(를)"
    text = explain(_row(vtype="카과"))
    assert "'카과'를 코드로" in text and "'카과'을" not in text
    assert "'일반'을 코드로" in explain(_row(vtype="일반"))


# ── 대행사 조회 ──

def test_file_client_is_guessed_only_when_all_matches_are_one_client(tmp_path, monkeypatch):
    """수임처를 고르지 않고 넣은 파일 — 맞는 건이 둘 이상이고 모두 한 수임처일 때만 그 수임처로 잇는다(다른 수임처 건과 섞이지 않게)."""
    from kafa.lookup import approvals
    from kafa.lookup.pg_file import FileRow
    from kafa.screen import server
    ctx, _ = _ctx(tmp_path)
    kcp = "엔에이치엔한국사이버결제"
    sheet = [{"key": "가상상사/11월.xlsx#3", "date": "2026-11-24", "total": 55000, "vendor": kcp, "client": "가상상사"},
             {"key": "가상상사/11월.xlsx#4", "date": "2026-11-25", "total": 11000, "vendor": kcp, "client": "가상상사"}]
    monkeypatch.setattr(server, "sheet_state", lambda _ctx: {"rows": sheet})
    monkeypatch.setattr(approvals, "for_rows", lambda _i, _r: {"가상상사/11월.xlsx#3": "30012345"})

    def rows():
        return [FileRow(row=1, date="2026-11-24", amount=55000, vendor=kcp), FileRow(row=2, date="2026-11-25", amount=11000, vendor=kcp)]
    got = rows()
    a._file_approvals(ctx, got, "")
    assert got[0].approval == "30012345"                                    # 두 건 모두 가상상사 — 이어 붙인다
    one = rows()[:1]
    a._file_approvals(ctx, one, "")
    assert one[0].approval == ""                                            # 한 건만 맞으면 수임처를 짐작하지 않는다
    sheet.append({"key": "다른곳/11월.xlsx#1", "date": "2026-11-25", "total": 11000, "vendor": kcp, "client": "다른곳"})
    sheet[1]["date"] = "2026-11-26"                                         # 둘째 건은 이제 다른 수임처와만 맞는다
    mixed = rows()
    a._file_approvals(ctx, mixed, "")
    assert mixed[0].approval == ""                                          # 맞는 건의 수임처가 섞이면 잇지 않는다


def test_file_result_excel_writes_real_dates(tmp_path):
    import openpyxl

    from kafa.lookup.pg_auto import Target
    from kafa.lookup.pg_file import write_results
    t = Target(key="파일:1", file="x.xlsx", row=1, client="", date="2026-11-24", amount=55000, vendor="토스페이먼츠(주)", site="토스페이먼츠",
               driver="toss", auto=True)
    out = write_results(tmp_path, "11월.xlsx", [t], {})
    ws = openpyxl.load_workbook(out).active
    cell = ws.cell(2, 2)
    assert not isinstance(cell.value, str) and str(cell.value)[:10] == "2026-11-24" and cell.number_format == "yyyy-mm-dd"


def test_ask_items_group_by_app_then_date():
    from kafa.lookup.ask import collect_rows
    rows = [{"client_id": "c1", "수임처": "가상상사", "거래일자": d, "합계": str(n), "대행사": v}
            for d, n, v in (("2026-11-16", 12900, "쿠팡"), ("2026-11-12", 33000, "카카오페이"), ("2026-11-10", 45900, "쿠팡"))]
    got = collect_rows(rows)
    if not got:
        pytest.skip("설정에 쿠팡 · 카카오페이 앱 주문 경로가 없다")
    seq = [(x.창구, x.거래일자) for x in got[0].항목]
    apps = [s[0] for s in seq]
    assert apps == sorted(apps, key=apps.index)                             # 같은 앱은 한 묶음
    assert [d for _, d in seq if _ == apps[0]] == sorted(d for _, d in seq if _ == apps[0])
    assert seq[0][1] == "2026-11-10"                                        # 첫 결제가 이른 앱부터


# ── 수임처 관리 ──

def test_remove_preview_lists_only_what_exists(tmp_path):
    ctx, base = _ctx(tmp_path)
    a.add_client_folder(ctx, "가상상사")
    got = a.remove_preview(ctx, ["가상상사"])
    assert "주민등록번호" not in " ".join(got["lost"]) and not any("급여" in x for x in got["keep"])
    assert got["sheet"] == []
    from kafa.lookup.cards import save_cards
    save_cards({"가상상사": [{"number": "9410123456781111", "label": "합성"}]})
    got = a.remove_preview(ctx, ["가상상사"])
    assert got["lost"][0] == "카드번호 1장"
    from kafa.screen.server import _get_routes
    via = _get_routes(ctx, {"clients": ["가상상사\n없는곳"]})["/api/remove-preview"]()   # 화면은 이름을 줄로 나눠 보낸다
    assert via["lost"][0] == "카드번호 1장"


def test_compare_snapshot_file_moves_with_client_and_comes_back(tmp_path):
    from kafa.wehago_compare import _snap_path
    ctx, base = _ctx(tmp_path)
    a.add_client_folder(ctx, "가상상사")
    snap = _snap_path(Paths(base).internal, "가상상사")
    snap.parent.mkdir(parents=True, exist_ok=True)
    snap.write_text('{"x": 1}', encoding="utf-8")
    assert "대조표 기록" in a.remove_preview(ctx, ["가상상사"])["keep"]
    r = a.remove_client(ctx, "가상상사")
    assert not snap.exists() and any("대조표" in x for x in r["removed"])
    it = next(x for x in a.trash_list(ctx)["items"] if x["kind"] == "수임처")
    assert "대조표" in it["labels"]
    a.trash_restore(ctx, it["id"])
    assert snap.exists() and snap.read_text(encoding="utf-8") == '{"x": 1}'


def test_person_account_outside_imported_chart_asks_first():
    from kafa import client_accounts as ca
    from kafa.payroll import people as pp
    ca.save("가상상사", {"accounts": {801: "임원급여", 811: "복리후생비"}, "custom": {}, "credit": [], "source": "합성", "kind": "simple"})
    assert pp.outside_chart("가상상사", [802, 801]) == [802]
    got = pp.save_person("가상상사", "1", "", "802")
    assert got.get("ask_outside") == 802 and not pp.people("가상상사")        # 묻기만 하고 저장하지 않는다
    pp.save_person("가상상사", "1", "", "802", force=True)
    assert pp.people("가상상사")[0]["account"] == 802
    assert pp.outside_chart("다른곳", [802]) == []                           # 가져온 표가 없으면 묻지 않는다


def test_surname_title_is_masked_before_ai():
    from kafa.recommend.host_picks import clean_note_report
    sent, found = clean_note_report("현장 식대는 복리후생비 · 김대표 식대는 아님 · 박실장님이 산 공구", "가상상사")
    assert "김대표" not in sent and "박실장" not in sent
    assert "(대표) 식대는" in sent and "(직원)이 산" in sent
    assert set(found) >= {"김대표", "박실장님"}
    assert clean_note_report("대표 식대 · 병원장 회식", "가상상사")[1] == []    # 성 없는 자리 말 · 낱말 속 자리 말은 그대로


# ── 휴지통: 넣은 파일 줄에 함께 들어간 전표 검토 ──

def test_trash_file_row_shows_sheet_rows(tmp_path):
    import json
    ctx, base = _ctx(tmp_path)
    d = Paths(base).internal / a.TRASH / "받은자료" / "가상상사" / "2026-11"
    d.mkdir(parents=True)
    f = d / "20261226-101500_11월.xlsx"
    f.write_bytes(b"x")
    f.with_name(f.name + a.SHEET_SIDE_INFO).write_text(json.dumps({"rel": "가상상사/11월.xlsx", "rows": 5,
                                                                  "reviewed": {"가상상사/11월.xlsx#2": 1, "가상상사/11월.xlsx#3": 1}}), encoding="utf-8")
    it = next(x for x in a.trash_list(ctx)["items"] if x["sub"] == "받은자료")
    assert (it["sheet_rows"], it["sheet_done"]) == (5, 2)
