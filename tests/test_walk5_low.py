"""전체 시스템 다섯 번째 써 보기 — 낮음 고침(2026-12-26). 합성 값만."""
import base64
import csv
import io
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

from kafa.desk import Paths
from kafa.screen import actions as a
from kafa.screen.server import Ctx


def _ctx(tmp_path):
    base = tmp_path / "kafa"
    Paths(base).ensure()
    return Ctx(base=base), base


# ── 자료 넣기: 달을 나눈 파일 이름에 달이 두 번 들어가지 않는다 ──

def test_month_dest_does_not_repeat_the_month(tmp_path):
    assert a._names_month("가나상사_12월", "2026-12")
    assert a._names_month("신용카드_2026-12", "2026-12")
    assert not a._names_month("가나상사_2월", "2026-12")          # 12월이 아닌 2월
    assert a._month_dest(tmp_path, "가나상사_12월", "2026-12").name == "가나상사_12월.xlsx"
    assert a._month_dest(tmp_path, "가나상사_신용카드", "2026-12").name == "가나상사_신용카드_2026년12월.xlsx"
    (tmp_path / "가나상사_12월.xlsx").write_bytes(b"x")
    assert a._month_dest(tmp_path, "가나상사_12월", "2026-12").name == "가나상사_12월 (2).xlsx"


# ── 홈: kafa 기록 없이 '끝'만 표시한 달은 '위하고에서 처리' ──

def test_marked_month_without_kafa_work_says_done_in_wehago():
    from kafa.progress import stage_of
    kw = dict(waiting=0, sheet_rows=0, sheet_pick=0, uploads=0, processed=0, marked="2026-12-26 10:00")
    assert stage_of(**kw, kafa_work=False)[1].startswith("끝 — 위하고에서 처리 · ")   # 여섯 번째 써 보기 낮음: 괄호 겹침을 풀었다
    assert stage_of(**kw)[1].endswith("위하고에 올림")


# ── 전표 검토: 유형 칸에 '면세' · '과세' ──

def test_type_entry_accepts_words():
    from kafa.screen.server import type_entry_codes
    got = type_entry_codes(None, ["카과", "카면", "일반"])
    assert got["면세"] == "카면" and got["과세"] == "카과"


# ── 업로드본: 원본 이름에 수임처가 있으면 다시 붙이지 않는다 ──

def test_upload_prefix_single_prefix_and_never_overwrites(tmp_path):
    from kafa.desk import _upload_prefix
    paths = Paths(tmp_path / "kafa").ensure()
    o = SimpleNamespace(client="가나상사", file="가나상사_11월_추가.xlsx", period="2026-11", archived="가나상사_11월_추가.xlsx")
    assert _upload_prefix(paths, o, set()) == "가나상사_11월_추가"
    # 이번에 짝('11월_추가')이 먼저 그 이름을 가졌으면 '_2'
    twin = SimpleNamespace(client="가나상사", file="11월_추가.xlsx", period="2026-11", archived="11월_추가.xlsx")
    taken: set = set()
    assert _upload_prefix(paths, twin, taken) == "가나상사_11월_추가"
    assert _upload_prefix(paths, o, taken) == "가나상사_11월_추가_2"
    # 그 달 폴더에 기록 없는(다른 원본이 만든) 같은 이름 업로드본이 있으면 덮어쓰지 않는다 — 짝이 받은자료에 남아 있어도
    dest = paths.uploads / "가나상사" / "2026-11"
    dest.mkdir(parents=True)
    (dest / "가나상사_11월_추가_upload.xls").write_bytes(b"old")
    assert _upload_prefix(paths, o, set()) == "가나상사_11월_추가_2"
    # 다른 달은 상관없다
    assert _upload_prefix(paths, SimpleNamespace(**{**vars(o), "period": "2026-12"}), set()) == "가나상사_11월_추가"


def _two_sources(tmp_path):
    from kafa.desk import finish, prepare
    from tests.test_desk import _done, _xlsx
    ctx, b = _ctx(tmp_path)
    folder = b / "1_받은자료" / "가나상사"
    _xlsx(folder / "11월.xlsx", [_done(vendor="가상문구", bizno="111-11-11119", 일자="11-03")])
    _xlsx(folder / "가나상사_11월.xlsx", [_done(vendor="가상약국", bizno="333-33-33336", 일자="11-05")])
    prepare(b)
    rep = finish(b)
    assert rep.result.ok
    return ctx, b, rep


def test_counterpart_uploads_keep_both_and_each_undoes_its_own_source(tmp_path):
    """'11월'과 '가나상사_11월'을 함께 넣어도 업로드본 둘이 다 남고, 둘 다 되돌리기가 제 원본을 찾는다(다섯 번째 써 보기 검토)."""
    from kafa.desk import upload_sources_path
    from kafa.jsonstore import load_json
    ctx, b, rep = _two_sources(tmp_path)
    period = rep.result.outcomes[0].period
    out = b / "4_업로드본" / "가나상사" / period
    names = sorted(p.name for p in out.glob("*.xls"))
    assert names == ["가나상사_11월_2_upload.xls", "가나상사_11월_upload.xls"]
    rec = load_json(upload_sources_path(Paths(b), "가나상사"), {})
    assert {v["file"] for v in rec.values()} == {"11월.xlsx", "가나상사_11월.xlsx"}
    inbox = b / "1_받은자료" / "가나상사"
    by_name = {f"{period}/{Path(n).stem}": rec[f"{period}/{Path(n).stem}"]["file"] for n in names}
    first, second = names
    r = a.undo_upload(ctx, "가나상사", period, first)
    assert r["ok"] and r["file"] == by_name[f"{period}/{Path(first).stem}"] and (inbox / r["file"]).exists()
    r2 = a.undo_upload(ctx, "가나상사", period, second)
    assert r2["ok"] and r2["file"] != r["file"] and (inbox / r2["file"]).exists()
    assert not (out.is_dir() and list(out.glob("*.xls")))
    assert load_json(upload_sources_path(Paths(b), "가나상사"), {}) == {}


# ── 검토 리포트: 영어 판정 · 코드 · 체크섬 말 ──

def test_review_csv_uses_korean_verdicts_and_codes_last(tmp_path):
    from kafa.report.review import build_review, write_review_csv
    from kafa.rules.models import ClassifiedRow, Deduct, InputRow, Verdict
    src = InputRow(연도="2026", 일자="11-15", 거래처="가상문구", 사업자등록번호="111-11-11111", 품명="x",
                   공급가액=Decimal("10000"), 세액=Decimal("1000"), 합계=Decimal("11000"))
    rows = [ClassifiedRow(유형코드=57, 차변계정코드=830, 대변계정코드=338, 공제여부=Deduct.DEDUCTIBLE, source=src,
                          판정유형=Verdict.UNRESOLVED, 판정근거=["DED-006", "VAT-001"])]
    p = write_review_csv(rows, tmp_path / "r.csv")
    head, line = list(csv.reader(io.StringIO(p.read_text(encoding="utf-8-sig"))))
    assert head[-1] == "규칙ID(참고)" and line[-1] == "DED-006,VAT-001"
    assert line[head.index("판정유형")] == "미해소"
    rep = build_review(rows)
    assert any("사업자번호 모양이 맞지 않음" in x for x in rep.suspect_vendor_lines)
    assert not any("체크섬" in x for x in rep.suspect_vendor_lines)


# ── 대행사 조회: '파일로 한꺼번에'가 전표 검토의 승인번호 · 찾은 가게를 잇는다 ──

def test_file_rows_take_approval_written_in_review():
    from kafa.lookup.pg_file import FileRow, fill_approvals, match_sheet
    rows = [FileRow(row=1, date="2026-11-24", amount=55000, vendor="엔에이치엔한국사이버결제"),
            FileRow(row=2, date="2026-11-25", amount=11000, vendor="엔에이치엔한국사이버결제")]
    sheet = [{"key": "가상상사/11월.xlsx#3", "date": "2026-11-24", "total": 55000, "vendor": "엔에이치엔한국사이버결제", "client": "가상상사"},
             {"key": "가상상사/11월.xlsx#4", "date": "2026-11-25", "total": 11000, "vendor": "엔에이치엔한국사이버결제", "client": "가상상사"},
             {"key": "가상상사/11월.xlsx#5", "date": "2026-11-25", "total": 11000, "vendor": "엔에이치엔한국사이버결제", "client": "가상상사"}]
    assert fill_approvals(rows, sheet, {"가상상사/11월.xlsx#3": "30012345", "가상상사/11월.xlsx#4": "30099999"}) == 1
    assert rows[0].approval == "30012345" and rows[1].approval == ""      # 같은 날 · 같은 금액이 둘이면 잇지 않는다
    assert match_sheet([("k", "2026-11-24", 55000, "엔에이치엔한국사이버결제")], sheet, client="다른곳") == {}


def test_file_approvals_only_within_the_files_client(tmp_path, monkeypatch):
    """파일을 막 넣어 수임처를 모르면 전표 검토의 승인번호 · 찾은 가게를 잇지 않는다 — 다른 수임처의 같은 날 · 같은 금액 건이
    붙지 않게. 수임처가 정해지면 그 수임처 건만(다섯 번째 써 보기 검토)."""
    from kafa.lookup import approvals
    from kafa.lookup.pg_file import FileRow
    from kafa.screen import server
    ctx, _ = _ctx(tmp_path)
    sheet = [{"key": "다른곳/11월.xlsx#3", "date": "2026-11-24", "total": 55000, "vendor": "엔에이치엔한국사이버결제", "client": "다른곳"}]
    monkeypatch.setattr(server, "sheet_state", lambda _ctx: {"rows": sheet})
    monkeypatch.setattr(approvals, "for_rows", lambda _i, _r: {"다른곳/11월.xlsx#3": "30012345"})

    def rows():
        return [FileRow(row=1, date="2026-11-24", amount=55000, vendor="엔에이치엔한국사이버결제")]
    for client, want in (("", ""), ("가상상사", ""), ("다른곳", "30012345")):
        got = rows()
        a._file_approvals(ctx, got, client)
        assert got[0].approval == want, client
    items = [{"key": "k1", "date": "2026-11-24", "amount": 55000, "site": "KCP", "status": ""}]
    assert a._file_found_in_sheet(ctx, {"client": "", "targets": []}, items) == {}


# ── 수임처: 직접 추가로 기본 코드를 가린 줄 ──

def test_custom_account_over_base_code_names_the_base(tmp_path):
    from kafa import client_accounts
    from kafa.config_loader import _base_account_codes
    ctx, _ = _ctx(tmp_path)
    base = _base_account_codes(ctx.config_dir)
    code = base["외주가공비"] if "외주가공비" in base else next(iter(base.values()))
    client_accounts.save("가상상사", {"custom": {"인쇄외주비": code}})
    row = next(r for r in a.account_chart(ctx, "가상상사")["rows"] if r["code"] == code)
    assert row["source"] == "직접 추가" and row["base_name"] and row["base_name"] != "인쇄외주비"


# ── 수임처 삭제: 7_급여전표 폴더도 휴지통으로, 되살리면 돌아온다 · 잃은 것은 있던 것만 ──

def test_remove_client_moves_payroll_folder_and_restores(tmp_path):
    ctx, base = _ctx(tmp_path)
    a.add_client_folder(ctx, "가상상사")
    pay = base / a.PAYROLL_FOLDER / "가상상사"
    pay.mkdir(parents=True)
    (pay / "4대보험회사분_2026-11.xlsx").write_bytes(b"x")
    r = a.remove_client(ctx, "가상상사")
    assert "급여 전표 폴더" in r["removed"] and not pay.exists()
    it = next(x for x in a.trash_list(ctx)["items"] if x["kind"] == "수임처")
    assert "급여 전표 1개" in it["labels"]
    back = a.trash_restore(ctx, it["id"])
    assert (pay / "4대보험회사분_2026-11.xlsx").exists()
    assert "카드번호" not in back.get("note", "")                         # 카드를 넣은 적이 없으면 '다시 넣어 주세요'에 없다
    assert back["merged"] is False and back["client"] == "가상상사"


def test_group_labels_count_files_and_rows(tmp_path):
    g = tmp_path / "g"
    (g / "폴더").mkdir(parents=True)
    (g / "폴더" / "11월.xlsx").write_bytes(b"x")
    (g / a.GROUP_SHEET).write_bytes(b"x")
    labels = a._group_labels(g, {"sheet": {"rows": 5}, "info": {"가상상사": {"ceo": "대표"}}, "clients": {"가상상사": {}}})
    assert labels[:3] == ["받은자료 1개", "전표 검토 5건", "기본 정보"]
    assert "조사표 속성" not in labels                                   # 빈 속성은 담긴 것이 아니다


def test_has_jong():
    assert a._has_jong("카드번호") is False and a._has_jong("위하고 기초정보") is False
    assert a._has_jong("대표자 주민등록번호") is False and a._has_jong("적어 둔 승인번호") is False
    assert a._has_jong("계정과목") is True


# ── 조사표: 업종은 비고가 아니라 기본 정보 업종(종목) 빈 칸에 ──

def _survey_b64(rows):
    import openpyxl

    from kafa.clients import COLUMNS, SHEET
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = SHEET
    ws.append(COLUMNS)
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return base64.b64encode(buf.getvalue()).decode()


def test_survey_industry_fills_blank_biz_item_only(tmp_path):
    from kafa import client_info
    ctx, _ = _ctx(tmp_path)
    client_info.save("나라식당", {"biz_item": "한식"})
    data = _survey_b64([["가상인쇄", "개인", "예", "인쇄", "가족"], ["나라식당", "개인", "예", "분식", ""]])
    pv = a.import_survey(ctx, "조사표.xlsx", data, preview=True)
    assert pv["new_count"] == 2
    r = a.import_survey(ctx, "조사표.xlsx", data)
    assert r["industry_filled"] == 1
    assert client_info.get("가상인쇄")["biz_item"] == "인쇄" and client_info.get("나라식당")["biz_item"] == "한식"
    from kafa.config_loader import load_clients
    load_clients.cache_clear() if hasattr(load_clients, "cache_clear") else None
    prof = load_clients()["clients"]["가상인쇄"]
    assert prof.get("note") == "가족" and "industry" not in prof


# ── 자료요청서 엑셀: 날짜는 날짜 칸으로 ──

def test_request_sheet_writes_real_dates():
    from datetime import date

    from kafa.lookup.ask import _as_date
    assert _as_date("2026-11-05") == date(2026, 11, 5)
    assert _as_date("모름") == "모름"


def test_run_prepare_reports_new_clients_key():
    import inspect

    from kafa.screen import server
    assert '"new_clients"' in inspect.getsource(server.run_prepare)
    assert Path(server.__file__).exists()
