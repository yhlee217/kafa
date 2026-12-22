"""전표 검토 답은 제 줄에 — 거래열쇠로 대신 쓰는 답이 중복전표 · 전표확정 · 겹쳐 빠질 줄로 새지 않는다(2026-12-22 반박 검토 재현, 합성 자료)."""
import json
import openpyxl, xlrd, pytest
from kafa import progress as pg
from kafa.desk import Paths, find_sheet, read_sheet
from kafa.screen.server import Ctx, run_prepare, run_finish
from kafa.screen import actions as a
from tests.test_desk import _todo, _xlsx


def _set(b, match, col, val):
    sheet = find_sheet(Paths(b))
    wb = openpyxl.load_workbook(sheet); ws = wb.active
    head = [c.value for c in ws[1]]
    n = 0
    for row in ws.iter_rows(min_row=2):
        d = dict(zip(head, [c.value for c in row]))
        if match(d):
            row[head.index(col)].value = val; n += 1
    wb.save(sheet)
    return n


def _uploaded(b):
    out = []
    for p in (b / "4_업로드본").rglob("*.xls"):
        wb = xlrd.open_workbook(str(p)); ws = wb.sheet_by_index(0)
        out += [ws.row_values(i) for i in range(1, ws.nrows)]
    return out


def _row(m, day, total, status="미추천", vendor="톨게이트"):
    r = _todo(vendor=vendor, bizno="444-44-44444", 일자=f"{m[5:]}-{day}", 합계=total)
    r[0] = m[:4]
    r[17] = status
    return r


def test_dupstatus_row_before_original_steals_answer(tmp_path):
    """위하고 '중복전표' 행이 원래 행보다 앞에 있어도 담당자 답은 원래 행에만(반박 검토 — 거래열쇠 대체가 가져갔다)."""
    b = tmp_path / "kafa"; Paths(b).ensure(); ctx = Ctx(base=b)
    now = pg.default_period()
    f = b / "1_받은자료" / "고객A" / "이번달.xlsx"
    _xlsx(f, [_row(now, "05", 2000, status="중복전표"), _row(now, "05", 2000), _row(now, "06", 3300, vendor="다른가게")])
    r = run_prepare(ctx, client="고객A", auto=False)
    rows = read_sheet(find_sheet(Paths(b)))
    _ = ([(x["file"], x["row"], x["total"]) for x in rows])
    assert _set(b, lambda d: str(d["합계"]).replace(",", "") in ("2000", "2000.0"), "올리지 않음", "예") == 1
    out = run_finish(ctx, client="고객A")
    _ = (out)
    up = _uploaded(b)
    _ = (up)
    assert sum(o["written"] for o in out["outcomes"]) == 1, "excluded toll uploaded"


def test_reference_row_before_original_steals_answer(tmp_path):
    b = tmp_path / "kafa"; Paths(b).ensure(); ctx = Ctx(base=b)
    now = pg.default_period()
    f = b / "1_받은자료" / "고객A" / "이번달.xlsx"
    _xlsx(f, [_row(now, "05", 2000, status="전표확정"), _row(now, "05", 2000), _row(now, "06", 3300, vendor="다른가게")])
    run_prepare(ctx, client="고객A", auto=False)
    rows = read_sheet(find_sheet(Paths(b)))
    _ = ([(x["file"], x["row"], x["total"]) for x in rows])
    assert _set(b, lambda d: str(d["합계"]).replace(",", "") in ("2000", "2000.0"), "올리지 않음", "예") == 1
    out = run_finish(ctx, client="고객A")
    _ = (out)
    assert sum(o["written"] for o in out["outcomes"]) == 1


def test_cross_file_occurrence(tmp_path):
    """앞 파일에 한 번, 뒤 파일에 두 번 — 뒤 파일의 둘째 건(전표 검토에 있는 것)의 답을 첫째(겹쳐 빠질 건)가 가져간다."""
    b = tmp_path / "kafa"; Paths(b).ensure(); ctx = Ctx(base=b)
    now = pg.default_period()
    d = b / "1_받은자료" / "고객A"
    _xlsx(d / "가.xlsx", [_row(now, "05", 2000)])
    _xlsx(d / "나.xlsx", [_row(now, "05", 2000), _row(now, "05", 2000)])
    run_prepare(ctx, client="고객A", auto=False)
    rows = read_sheet(find_sheet(Paths(b)))
    _ = ([(x["file"], x["row"], x["total"]) for x in rows])
    assert _set(b, lambda d: d["파일"] == "고객A/나.xlsx", "올리지 않음", "예") == 1
    out = run_finish(ctx, client="고객A")
    _ = (out)
    assert sum(o["written"] for o in out["outcomes"]) == 1


def test_decision_follows_the_transaction_after_file_deleted_and_redownloaded(tmp_path):
    """'올리지 않음'은 거래를 따라간다 — 처리한 파일을 지우고, 위하고가 계정을 채운(검토 줄이 아닌) 새 파일로 다시 받아
    달을 골라 업로드본을 만들어도 빠진다(반박 검토: 지운 파일 줄에 붙은 결정이 사라졌다)."""
    b = tmp_path / "kafa"; Paths(b).ensure(); ctx = Ctx(base=b)
    now = pg.default_period()
    d = b / "1_받은자료" / "고객A"
    rows = [_row(now, "05", 2000, vendor="가게1"), _row(now, "06", 3000, vendor="가게2"), _row(now, "07", 4000, vendor="가게3")]
    _xlsx(d / "이번달.xlsx", rows)
    run_prepare(ctx, client="고객A", auto=False)
    assert _set(b, lambda x: x["거래처"] == "가게2", "올리지 않음", "예") == 1
    run_prepare(ctx, client="고객A", auto=False)                   # 결정이 거래로 기억된다
    (d / "이번달.xlsx").unlink()
    filled = []
    for r in rows:
        r = list(r)
        r[14], r[17] = "(판)소모품비", ""                                  # 위하고가 계정을 채워 검토 줄이 아니다
        filled.append(r)
    _xlsx(d / "이번달_다시.xlsx", filled)
    run_prepare(ctx, client="고객A", auto=False)
    out = run_finish(ctx, client="고객A", period=now)
    assert out["ok"] and sum(o["written"] for o in out["outcomes"]) == 2


def test_two_identical_charges_keep_their_own_decision(tmp_path):
    """같은 날 같은 곳 같은 금액 두 번 — 한 건에 고른 '올리지 않음'이 다른 건으로 번지지 않는다(반박 검토)."""
    b = tmp_path / "kafa"; Paths(b).ensure(); ctx = Ctx(base=b)
    now = pg.default_period()
    d = b / "1_받은자료" / "고객A"
    _xlsx(d / "a.xlsx", [_row(now, "05", 5500, vendor="커피집"), _row(now, "05", 5500, vendor="커피집"), _row(now, "06", 11000, vendor="문구")])
    run_prepare(ctx, client="고객A", auto=False)
    sheet = find_sheet(Paths(b))
    wb = openpyxl.load_workbook(sheet); ws = wb.active
    head = [c.value for c in ws[1]]
    hit = [r for r in ws.iter_rows(min_row=2) if r[head.index("거래처")].value == "커피집"]
    hit[1][head.index("올리지 않음")].value = "예"
    wb.save(sheet)
    run_prepare(ctx, client="고객A", auto=False)
    rows = read_sheet(find_sheet(Paths(b)))
    assert sum(1 for r in rows if r["exclude"]) == 1
    out = run_finish(ctx, client="고객A")
    assert sum(o["written"] for o in out["outcomes"]) == 2


def test_unprocessed_file_in_a_sub_folder_blocks_finish(tmp_path):
    """수임처 폴더 아래 하위 폴더 · 받은자료 바로 아래 파일도 처리하기 전이면 업로드본을 만들지 않는다(반박 검토)."""
    b = tmp_path / "kafa"; Paths(b).ensure(); ctx = Ctx(base=b)
    now = pg.default_period()
    d = b / "1_받은자료" / "고객A"
    _xlsx(d / "이번달.xlsx", [_row(now, "05", 2000)])
    run_prepare(ctx, client="고객A", auto=False)
    _xlsx(d / "sub" / "늦게.xlsx", [_row(now, "09", 7000, vendor="늦은가게")])
    with pytest.raises(a.ActionError, match="처리하기를 먼저"):
        run_finish(ctx, client="고객A")


def test_screen_delete_of_the_broken_file_keeps_the_exclusion(tmp_path):
    """화면에서 읽지 못한 파일을 지워도(처리하기 뒤에 고친 것까지) '올리지 않음'이 다른 파일의 같은 거래를 따라간다(반박 검토)."""
    b = tmp_path / "kafa"; Paths(b).ensure(); ctx = Ctx(base=b)
    now = pg.default_period()
    d = b / "1_받은자료" / "고객A"
    rows = [_row(now, "05", 2000, vendor="X"), _row(now, "06", 3000, vendor="Y"), _row(now, "07", 4000, vendor="Z")]
    _xlsx(d / "a.xlsx", rows)
    run_prepare(ctx, client="고객A", auto=False)
    (d / "a.xlsx").write_bytes(b"not an excel file")
    _xlsx(d / "a_new.xlsx", rows)
    run_prepare(ctx, client="고객A", auto=False)
    assert _set(b, lambda x: x["거래처"] == "Y", "올리지 않음", "예") == 1       # 처리하기 뒤에 고침
    a.remove_waiting(ctx, "고객A", "a.xlsx")
    run_prepare(ctx, client="고객A", auto=False)
    out = run_finish(ctx, client="고객A")
    assert out["ok"] and sum(o["written"] for o in out["outcomes"]) == 2
