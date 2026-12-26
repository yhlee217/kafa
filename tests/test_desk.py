"""아버님 PC 용 — 처리하기 → (클로드) → 전표 검토 → 업로드본 만들기 → 다음 달에 배운 계정. 합성 데이터만."""
import json
import sqlite3

import openpyxl
import pytest

from kafa import desk
from kafa.desk import (
    CLAUDE,
    PROMPT_FILE,
    QUESTION_FILE,
    DeskError,
    Paths,
    extract_answers,
    finish,
    prepare,
    setup,
)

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


def _done(vendor="행복문구", bizno="111-11-11119", 일자="03-01"):
    return ["2026", 일자, "A", vendor, "법인", "", 10000, 1000, 0, 11000, "공제",
            "도매", "문구", "카과", "(판)소모품비", "", "", "", bizno]


def _todo(vendor="가나다인쇄소", bizno="222-22-22227", 업태="제조", 종목="인쇄", 일자="03-15",
          합계=22000):
    return ["2026", 일자, "A", vendor, "법인", "", 합계 - 합계 // 11, 합계 // 11, 0, 합계,
            "공제", 업태, 종목, "카과", "", "", "", "미추천", bizno]


@pytest.fixture
def base(tmp_path):
    b = tmp_path / "kafa"
    Paths(b).ensure()
    _xlsx(b / "1_받은자료" / "고객A" / "3월.xlsx",
          [_done(), _todo(), _todo(vendor="라마바약국", bizno="333-33-33336", 업태="보건",
                                   종목="약국", 일자="03-20", 합계=5500)])
    return b


def _sheet(base):
    wb = openpyxl.load_workbook(base / "3_전표검토" / "전표검토.xlsx")
    ws = wb["전표검토"]
    head = [c.value for c in ws[1]]
    rows = [dict(zip(head, [c.value for c in r])) for r in ws.iter_rows(min_row=2)]
    return wb, ws, head, rows


def _set(base, vendor, **cells):
    wb, ws, head, _ = _sheet(base)
    for r in ws.iter_rows(min_row=2):
        if r[head.index("거래처")].value == vendor:
            for k, v in cells.items():
                r[head.index(k)].value = v
    wb.save(base / "3_전표검토" / "전표검토.xlsx")


# ── 처리하기 ──

def test_prepare_writes_sheet_and_claude_files(base):
    rep = prepare(base)
    assert rep.files == 1 and rep.rows == 2 and rep.unresolved == 2 and rep.questions == 2
    wb, ws, _, rows = _sheet(base)
    assert {r["거래처"] for r in rows} == {"가나다인쇄소", "라마바약국"}     # 처리된 행은 안 나온다
    assert all(r["수임처"] == "고객A" and r["파일"] == "고객A/3월.xlsx" for r in rows)
    from openpyxl.utils import get_column_letter
    from kafa.desk import COLUMNS
    assert all(ws.column_dimensions[get_column_letter(COLUMNS.index(n) + 1)].hidden for n in ("파일", "행"))
    assert "계정목록" in wb.sheetnames and ws.data_validations.dataValidation
    # 클로드 파일: 질문지(이름·사업자번호·금액 없음)와 붙여넣을 말
    q = (base / CLAUDE / QUESTION_FILE).read_text(encoding="utf-8")
    for pii in ("가나다인쇄소", "222-22-22227", "고객A", "22000"):
        assert pii not in q
    assert "카페" in (base / CLAUDE / PROMPT_FILE).read_text(encoding="utf-8")   # 판단 기준
    assert (base / "1_받은자료" / "고객A" / "3월.xlsx").exists()                # 원본 그대로


def test_claude_answer_text_fills_the_sheet(base):
    prepare(base)
    qs = json.loads((base / CLAUDE / QUESTION_FILE).read_text(encoding="utf-8"))["questions"]
    qid = next(q["id"] for q in qs if q["종목"] == "인쇄")
    # 클로드 대화창에서 복사해 메모장에 붙인 글(설명 + 코드 블록)
    (base / CLAUDE / "클로드_답.txt").write_text(
        "답입니다.\n```json\n" + json.dumps({"answers": [
            {"id": qid, "code": 826, "confidence": 0.9, "why": "인쇄물"}]}) + "\n```\n",
        encoding="utf-8")
    rep = prepare(base)
    assert rep.claude_notes and "계정 1건" in rep.claude_notes[0]
    assert not (base / CLAUDE / "클로드_답.txt").exists()                     # _반영됨 으로
    _, _, _, rows = _sheet(base)
    printing = next(r for r in rows if r["거래처"] == "가나다인쇄소")
    assert printing["확정 계정"] == "(판)도서인쇄비" and printing["근거"].startswith("AI 추정")
    assert rep.ai_filled == 1 and rep.questions == 1                          # 약국만 남음


def test_reprepare_keeps_fathers_edits(base):
    prepare(base)
    _set(base, "라마바약국", **{"확정 계정": "(판)복리후생비", "메모": "직원 약"})
    rep = prepare(base)
    _, _, _, rows = _sheet(base)
    r = next(r for r in rows if r["거래처"] == "라마바약국")
    assert r["확정 계정"] == "(판)복리후생비" and r["메모"] == "직원 약" and rep.kept == 1


def _to_old_names(base):
    """2026-12 이전 이름(3_답지/답지.xlsx, 시트 '답지')으로 되돌려 둔다."""
    new = base / "3_전표검토"
    wb = openpyxl.load_workbook(new / "전표검토.xlsx")
    wb["전표검토"].title = "답지"
    old = base / "3_답지"
    new.rename(old)
    wb.save(old / "답지.xlsx")
    (old / "전표검토.xlsx").unlink()


def test_refund_row_shows_the_expense_account_not_the_card_side(tmp_path):
    """환불(음수)은 차 · 대변이 뒤바뀐다 — 전표 검토에는 비용 계정(소모품비)을 보여야지 미지급비용(262)이 아니다.
    그대로 업로드본을 만들면 막히지 않고, 업로드본에서 다시 뒤집힌다."""
    b = tmp_path / "kafa"
    Paths(b).ensure()
    _xlsx(b / "1_받은자료" / "고객A" / "3월.xlsx",
          [_done(), _todo(vendor="행복문구", bizno="111-11-11119", 업태="도매", 종목="문구", 일자="03-09", 합계=-11000)])
    prepare(b)
    _, _, _, rows = _sheet(b)
    r = next(r for r in rows if r["거래처"] == "행복문구")
    assert r["확정 계정"] == "(판)소모품비" and r["추천 계정"] == "(판)소모품비"
    rep = finish(b)
    assert rep.result.ok and rep.answered == 1


def test_wrong_account_in_sheet_reports_rows_to_fix(base):
    prepare(base)
    _set(base, "가나다인쇄소", **{"확정 계정": "262"})
    with pytest.raises(DeskError) as e:
        finish(base)
    assert "미지급비용" in str(e.value) and "식대" not in str(e.value)
    (p,) = e.value.problems
    assert p["field"] == "chosen" and p["file"] == "고객A/3월.xlsx" and isinstance(p["row"], int)
    assert "대변 쪽 계정" in p["message"]


def test_old_sheet_folder_is_moved_to_new_name_and_edits_kept(base):
    prepare(base)
    _set(base, "라마바약국", **{"확정 계정": "(판)복리후생비"})
    _to_old_names(base)
    rep = prepare(base)                                               # 켜질 때(ensure) 새 이름으로 옮긴다
    assert not (base / "3_답지").exists() and rep.sheet == base / "3_전표검토" / "전표검토.xlsx"
    _, _, _, rows = _sheet(base)
    assert next(r for r in rows if r["거래처"] == "라마바약국")["확정 계정"] == "(판)복리후생비" and rep.kept == 1


def test_old_sheet_that_cannot_be_moved_is_still_found(base, monkeypatch):
    prepare(base)
    _set(base, "라마바약국", **{"확정 계정": "(판)복리후생비"})
    _to_old_names(base)

    def locked(src, dst):
        raise PermissionError("엑셀에서 열려 있음")
    monkeypatch.setattr(desk.shutil, "move", locked)
    assert desk.find_sheet(Paths(base).ensure()) == base / "3_답지" / "답지.xlsx"   # 옛 자리도 본다
    rep = prepare(base)
    _, _, _, rows = _sheet(base)
    assert next(r for r in rows if r["거래처"] == "라마바약국")["확정 계정"] == "(판)복리후생비" and rep.kept == 1


# ── 업로드본 만들기 ──

def test_finish_makes_upload_and_learns(base):
    prepare(base)
    _set(base, "가나다인쇄소", **{"확정 계정": "도서인쇄비"})        # 이름 일부도 받는다
    _set(base, "라마바약국", **{"올리지 않음": "예"})
    out = base / "4_업로드본" / "고객A" / "2026-03"
    out.mkdir(parents=True)
    (out / "3월_upload.xls").write_bytes(b"old")                         # 이름을 바꾸기 전에 만든 것
    (out / "고객A_9월_upload.xls").write_bytes(b"keep")
    rep = finish(base)
    assert rep.result.ok and rep.answered == 1 and rep.excluded == 1
    assert not (out / "3월_upload.xls").exists()                         # 새것으로 바뀐다(둘이 남지 않게)
    assert (out / "고객A_9월_upload.xls").read_bytes() == b"keep"        # 수임처 이름으로 시작하는 파일은 지우지 않는다
    assert (out / "고객A_3월_upload.xls").exists() and (out / "고객A_3월_upload_review.txt").exists()   # 이름 앞에 수임처
    assert rep.result.outcomes[0].written == 2 and rep.result.outcomes[0].skipped == 1
    assert rep.archived and rep.archived.exists() and not (base / "3_전표검토" / "전표검토.xlsx").exists()
    assert not (base / "1_받은자료" / "고객A" / "3월.xlsx").exists()            # 보관함으로

    con = sqlite3.connect(base / "_내부" / "kafa.db")
    got = dict(con.execute("SELECT 거래처, 차변계정코드 FROM vouchers WHERE skipped=0").fetchall())
    verdict = con.execute("SELECT 판정유형 FROM vouchers WHERE 거래처='가나다인쇄소'").fetchone()[0]
    skip = con.execute("SELECT skip_reason FROM vouchers WHERE 거래처='라마바약국'").fetchone()[0]
    con.close()
    assert got["가나다인쇄소"] == 826 and verdict == "rule_confirmed"          # 아버님 답 = 처리된 행
    assert skip == "담당자제외"

    # 다음 달 — 같은 가맹점은 아버님이 고른 계정이 미리 채워진다
    _xlsx(base / "1_받은자료" / "고객A" / "4월.xlsx", [_todo(일자="04-02")])
    prepare(base)
    _, _, _, rows = _sheet(base)
    assert rows[0]["거래처"] == "가나다인쇄소" and rows[0]["확정 계정"] == "(판)도서인쇄비"


def test_finish_refuses_unknown_account_and_keeps_everything(base):
    prepare(base)
    _set(base, "가나다인쇄소", **{"확정 계정": "촬영비"})
    with pytest.raises(DeskError) as e:
        finish(base)
    assert "촬영비" in str(e.value)
    assert (base / "1_받은자료" / "고객A" / "3월.xlsx").exists()
    assert (base / "3_전표검토" / "전표검토.xlsx").exists()


def test_changed_file_is_not_processed_with_old_answers(base):
    prepare(base)
    _set(base, "가나다인쇄소", **{"확정 계정": "(판)도서인쇄비", "합계": 99999})
    rep = finish(base)
    assert not rep.result.ok and "전표 검토와 파일 내용이 다릅니다" in next(iter(rep.result.failures.values()))
    assert (base / "1_받은자료" / "고객A" / "3월.xlsx").exists()
    assert (base / "3_전표검토" / "전표검토.xlsx").exists()                            # 고쳐서 다시


def test_finish_without_sheet_says_what_to_do(tmp_path):
    with pytest.raises(DeskError) as e:
        finish(tmp_path / "kafa")
    assert "처리하기" in str(e.value)


# ── 처음 한 번 ──

def test_setup_makes_folders_and_imports_without_batch_files(tmp_path):
    from kafa.store.db import VoucherStore
    src_db = tmp_path / "kafa.db"
    store = VoucherStore(src_db)
    store.upsert_client("고객A")
    store.upsert_client("고객B")
    store.close()
    src_clients = tmp_path / "clients.yaml"
    src_clients.write_text("clients:\n  고객A: {client_type: individual}\n", encoding="utf-8")

    b = tmp_path / "kafa"
    notes = setup(b, import_db=src_db, import_clients=src_clients, python=r"C:\Python312\python.exe")
    assert (b / "_내부" / "kafa.db").exists()
    assert (b / "1_받은자료" / "고객A").is_dir() and (b / "1_받은자료" / "고객B").is_dir()
    assert not list(b.glob("*.bat"))                  # 배치 파일은 만들지 않는다 — 프로그램(kafa-app)에서 한다
    from kafa.config_loader import client_profile
    assert client_profile("고객A")["client_type"] == "individual"
    assert any("수임처 2곳" in n for n in notes)
    # 두 번째 setup 은 이력을 덮어쓰지 않는다
    assert any("그대로" in n for n in setup(b, import_db=src_db))


def test_extract_answers_variants():
    body = {"answers": [{"id": "a", "code": 830}]}
    assert extract_answers(json.dumps(body)) == body
    assert extract_answers(json.dumps(body["answers"])) == body
    assert extract_answers("설명\n```json\n" + json.dumps(body) + "\n```") == body
    assert extract_answers("앞말 " + json.dumps(body) + " 뒷말") == body
    assert extract_answers("답이 없습니다") is None


def test_cli_prepare_and_finish(base, capsys):
    from kafa.desk_cli import main
    assert main(["prepare", "--base", str(base)]) == 0
    said = capsys.readouterr().out
    assert "확인할 건 2건" in said and "AI에게 물을 것이 2가지" in said
    _set(base, "가나다인쇄소", **{"확정 계정": "(판)도서인쇄비"})
    assert main(["finish", "--base", str(base)]) == 0
    assert "업로드본" in capsys.readouterr().out
    assert desk.find_sheet(Paths(base)) is None


def test_fathers_type_goes_up_and_is_learned_next_month(tmp_path):
    """확정 유형 — 아버님이 고른 유형으로 올라가고, 처리 이력에 '담당자'로 남아 다음 달 같은 가맹점에 쓰인다."""
    b = tmp_path / "kafa"
    Paths(b).ensure()
    _xlsx(b / "1_받은자료" / "고객A" / "3월.xlsx",
          [_todo(일자="03-15"), _todo(일자="03-16")])          # 위하고 기본값은 카과(국세청 공제)
    prepare(b)
    _, _, _, rows = _sheet(b)
    assert {r["추천 유형"] for r in rows} == {"카과"} and {r["확정 유형"] for r in rows} == {"카과"}
    _set(b, "가나다인쇄소", **{"확정 계정": "(판)도서인쇄비", "확정 유형": "일반"})
    assert finish(b).result.ok

    con = sqlite3.connect(b / "_내부" / "kafa.db")
    got = con.execute("SELECT 유형코드, 공제여부, 전표상태, 확정출처 FROM vouchers").fetchall()
    con.close()
    assert set(got) == {(3, "불공제", "담당자확정", "담당자")}

    _xlsx(b / "1_받은자료" / "고객A" / "4월.xlsx", [_todo(일자="04-02")])
    prepare(b)
    _, _, _, rows = _sheet(b)
    assert rows[0]["추천 유형"] == "일반" and rows[0]["확정 계정"] == "(판)도서인쇄비"


def test_type_cell_is_checked_and_ignored_without_an_account(base):
    prepare(base)
    _set(base, "가나다인쇄소", **{"확정 계정": "(판)도서인쇄비", "확정 유형": "공제"})
    with pytest.raises(DeskError) as e:
        finish(base)
    assert "확정 유형" in str(e.value) and "카과" in str(e.value)



def test_vendor_written_as_null_is_read_as_empty_and_shown_by_bizno(tmp_path):
    """위하고 '엑셀변환'이 이름 없는 거래처를 'null' 로 적는다 — 'null' 이 거래처 이름으로 따라가지 않게."""
    from kafa.io_wehago.reader import read_download_xlsx
    b = tmp_path / "kafa"
    Paths(b).ensure()
    f = b / "1_받은자료" / "고객A" / "3월.xlsx"
    _xlsx(f, [_todo(vendor="null", bizno="333-33-33336"), _todo(vendor="NULL", bizno="")])
    assert [r.거래처 for r in read_download_xlsx(f)] == ["", ""]
    prepare(b)
    _, _, _, rows = _sheet(b)
    assert sorted(r["거래처"] for r in rows) == ["(이름 없음 · 333-33-33336)", "(이름 없음)"]
    assert finish(b).result.ok


def test_null_like_vendor_words_never_reach_the_sheet_upload_or_history(tmp_path):
    """위하고가 이름 없는 거래처를 'null' 로 적는다 — 눈에 안 보이는 글자 · 괄호 · 대소문자가 섞여도 빈 값으로(전표 검토 · 업로드본 · 처리 이력)."""
    from decimal import Decimal

    from kafa.io_wehago.reader import _s, blank_word
    from kafa.io_wehago.writer import to_output_row
    from kafa.rules.engine import classify_row
    from kafa.rules.models import InputRow
    from kafa.store.db import VoucherStore
    for w in ("null", "NULL", " null ", "​null", "null﻿", "(null)", "[null]", "'null'", "None", "nan", "undefined", "nil"):
        assert blank_word(w) and _s(w) == "", repr(w)
    for w in ("Nullsoft", "가나상사", "널", "0"):
        assert not blank_word(w) and _s(w) == w
    row = InputRow(연도="2026", 일자="03-01", 거래처="null", 합계=Decimal(1100), 공급가액=Decimal(1000), 세액=Decimal(100),
                   유형="카과", 차변계정="(판)소모품비", 전표상태="확정가능", 사업자등록번호="111-11-11119")
    c = classify_row(row, client_type="corporate")
    assert to_output_row(c).거래처 == ""
    from kafa.desk import sheet_row
    assert sheet_row("가", "가/a.xlsx", c, {}) is None or "null" not in sheet_row("가", "가/a.xlsx", c, {}).vendor
    # 예전에 'null' 로 쌓인 처리 이력도 열 때 빈 값으로
    db = tmp_path / "k.db"
    with VoucherStore(db) as st:
        st.upsert_vouchers("가", "2026-03", [c])
        st._conn.execute("UPDATE vouchers SET 거래처='null '")
        st._conn.commit()
    with VoucherStore(db) as st:
        assert [v for (v,) in st._conn.execute("SELECT 거래처 FROM vouchers")] == [""]


# ── 수임처 하나씩(2026-12-14) ──

def _two(base):
    _xlsx(base / "1_받은자료" / "고객B" / "3월.xlsx",
          [_todo(vendor="사아자꽃집", bizno="444-44-44445", 업태="소매", 종목="화훼", 일자="03-05", 합계=33000)])
    prepare(base)


def test_finish_one_client_leaves_the_others_untouched(base):
    _two(base)
    _set(base, "가나다인쇄소", **{"확정 계정": "도서인쇄비"})
    _set(base, "라마바약국", **{"올리지 않음": "예"})
    _set(base, "사아자꽃집", **{"확정 계정": "262", "메모": "B 메모"})       # 다른 수임처의 고칠 곳 — 고객A 는 막히지 않는다
    rep = finish(base, clients=["고객A"])
    assert rep.result.ok and rep.answered == 1 and rep.excluded == 1
    assert [o.client for o in rep.result.outcomes] == ["고객A"]
    assert (base / "4_업로드본" / "고객A" / "2026-03" / "고객A_3월_upload.xls").exists()
    assert not (base / "4_업로드본" / "고객B").exists()
    assert not (base / "1_받은자료" / "고객A" / "3월.xlsx").exists()             # 고객A 만 보관함으로
    assert (base / "1_받은자료" / "고객B" / "3월.xlsx").exists()
    _, _, _, rows = _sheet(base)                                                # 전표 검토에는 고객B 행만, 고친 칸 그대로
    assert [r["수임처"] for r in rows] == ["고객B"] and rows[0]["확정 계정"] == "262" and rows[0]["메모"] == "B 메모"
    assert rep.archived and rep.archived.exists() and "고객A" in rep.archived.name   # 고객A 행은 _반영됨 에 따로
    with pytest.raises(DeskError) as e:                                         # 고객B 는 여전히 고칠 곳 때문에 안 된다
        finish(base, clients=["고객B"])
    assert e.value.problems
    _set(base, "사아자꽃집", **{"확정 계정": "(판)접대비"})
    rep_b = finish(base, clients=["고객B"])
    assert rep_b.result.ok and not (base / "3_전표검토" / "전표검토.xlsx").exists()   # 남은 수임처가 없으면 통째로 _반영됨


def test_prepare_one_client_keeps_other_rows_and_edits(base):
    _two(base)
    _set(base, "가나다인쇄소", **{"확정 계정": "(판)도서인쇄비"})
    _set(base, "사아자꽃집", **{"메모": "B 메모"})
    _xlsx(base / "1_받은자료" / "고객A" / "3월_추가.xlsx", [_todo(vendor="차카타문구", bizno="555-55-55554", 업태="도매", 종목="문구", 일자="03-25")])
    rep = prepare(base, clients=["고객A"])
    _, _, _, rows = _sheet(base)
    vendors = {r["거래처"]: r for r in rows}
    assert {"가나다인쇄소", "라마바약국", "차카타문구", "사아자꽃집"} <= set(vendors)
    assert vendors["가나다인쇄소"]["확정 계정"] == "(판)도서인쇄비"                 # 다시 처리한 수임처의 고친 칸
    assert vendors["사아자꽃집"]["메모"] == "B 메모"                              # 손대지 않은 수임처 행 그대로
    assert rep.rows == 3                                                          # 이번에 처리한 수임처 몫만 센다
    with pytest.raises(DeskError):
        finish(base, clients=["없는곳"])


def test_one_client_by_display_name_with_odd_characters(tmp_path):
    """화면이 보낸 이름에 폴더 이름으로 못 쓰는 글자가 있어도 그 수임처 폴더 · 행으로 맞춘다(행을 지우지 않는다)."""
    from kafa.screen.server import _only
    b = tmp_path / "kafa"
    Paths(b).ensure()
    _xlsx(b / "1_받은자료" / "가나_다라" / "3월.xlsx", [_todo()])
    _xlsx(b / "1_받은자료" / "고객B" / "3월.xlsx", [_todo(vendor="사아자꽃집", bizno="444-44-44445", 업태="소매", 종목="화훼")])
    prepare(b)
    _set(b, "가나다인쇄소", **{"확정 계정": "(판)도서인쇄비", "메모": "아버님 메모"})
    only = _only("가나/다라")
    assert "가나_다라" in only
    rep = prepare(b, clients=only)
    assert rep.files == 1
    r = next(x for x in _sheet(b)[3] if x["거래처"] == "가나다인쇄소")
    assert r["확정 계정"] == "(판)도서인쇄비" and r["메모"] == "아버님 메모"
    rep = finish(b, clients=only)
    assert rep.result.ok and [o.client for o in rep.result.outcomes] == ["가나_다라"]
    assert [x["수임처"] for x in _sheet(b)[3]] == ["고객B"]
    with pytest.raises(DeskError, match="받은 자료 파일이 없습니다"):     # 파일이 없으면 행을 꺼내지 않고 멈춘다
        finish(b, clients=["고객C"])


def test_one_client_without_review_rows_can_still_be_uploaded(base):
    _xlsx(base / "1_받은자료" / "고객B" / "3월.xlsx", [_done(vendor="위하고가정함", bizno="666-66-66663")])
    prepare(base)
    assert not any(r["수임처"] == "고객B" for r in _sheet(base)[3])           # 검토할 건이 없다
    rep = finish(base, clients=["고객B"])
    assert rep.result.ok and [o.client for o in rep.result.outcomes] == ["고객B"]
    assert {r["수임처"] for r in _sheet(base)[3]} == {"고객A"}                   # 고객A 행 그대로


def test_one_client_prepare_keeps_other_clients_questions(base):
    import json as _json
    _xlsx(base / "1_받은자료" / "고객B" / "3월.xlsx", [_done(vendor="위하고가정함", bizno="666-66-66663")])
    prepare(base)
    qfile = base / "_내부" / "_ai" / "questions.json"
    before = {q["id"] for q in _json.loads(qfile.read_text(encoding="utf-8"))["questions"]}
    assert before                                                            # 고객A 에 물을 것이 있다
    prepare(base, clients=["고객B"])                                         # 고객B 는 물을 것이 없다
    after = {q["id"] for q in _json.loads(qfile.read_text(encoding="utf-8"))["questions"]}
    assert before <= after


def test_sheet_date_cells_come_back_as_text():
    import datetime as _dt
    from kafa.desk import _day
    assert _day(_dt.datetime(2026, 3, 5)) == "2026-03-05"
    assert _day(46086.0) == "2026-03-05"                                    # 옛 .xls 날짜 일련번호
    assert _day("2026-03-05") == "2026-03-05"


def test_old_claude_folder_moves_to_the_ai_folder(tmp_path):
    """화면의 '클로드' 표시를 AI 로(2026-12-16) — 옛 폴더 2_클로드 의 답 · 반영된 답은 2_AI 로 옮기고, 옛 질문 파일은 버린다."""
    b = tmp_path / "kafa"
    old = b / "2_클로드"
    (old / "_반영됨").mkdir(parents=True)
    (old / "클로드에게_보낼_질문.json").write_text("{}", encoding="utf-8")
    (old / "클로드_답_1.txt").write_text("답", encoding="utf-8")
    (old / "_반영됨" / "옛답.json").write_text("{}", encoding="utf-8")
    p = Paths(b).ensure()
    assert p.claude.name == CLAUDE == "2_AI" and not old.exists()
    assert (p.claude / "클로드_답_1.txt").exists() and (p.claude / "_반영됨" / "옛답.json").exists()
    assert not (p.claude / "클로드에게_보낼_질문.json").exists()


def test_upload_names_always_carry_the_client(base):
    """'고객A_3월'과 '3월'을 같이 넣어도 업로드본 이름이 겹쳐 덮어쓰지 않는다 — 수임처는 한 번만 붙이고, 겹치면 '_2'
    (사용성 점검 6차 검토 · 다섯 번째 써 보기 검토)."""
    _xlsx(base / "1_받은자료" / "고객A" / "고객A_3월.xlsx",
          [_todo(vendor="사아자문구", bizno="444-44-44445", 일자="03-25", 합계=7700)])
    prepare(base)
    rep = finish(base)
    assert rep.result.ok
    out = base / "4_업로드본" / "고객A" / "2026-03"
    names = sorted(p.name for p in out.glob("*.xls"))
    assert names == ["고객A_3월_2_upload.xls", "고객A_3월_upload.xls"]



def test_sheet_shows_supply_vat_service_and_keeps_them_when_rewritten(base):
    """공급가액 · 세액 · 비과세가 전표 검토에 보인다(담당자 2026-12-20 — 공제 판단용). 다시 읽어 옮겨 적어도 남고, 화면 API 도 준다."""
    from decimal import Decimal

    from kafa.desk import read_sheet_rows, write_sheet
    from kafa.screen.server import Ctx, sheet_state
    prepare(base)
    _, _, head, rows = _sheet(base)
    assert head.index("공급가액") < head.index("세액") < head.index("비과세") < head.index("합계")
    for r in rows:
        assert Decimal(str(r["공급가액"])) + Decimal(str(r["세액"])) + Decimal(str(r["비과세"] or 0)) == Decimal(str(r["합계"]))
    path = base / "3_전표검토" / "전표검토.xlsx"
    before = {(x.file, x.row): (x.supply, x.vat, x.service) for x in read_sheet_rows(path)}
    write_sheet(path, read_sheet_rows(path), ["(판)소모품비"])          # 수임처 하나만 다시 쓸 때처럼 옮겨 적기
    after = {(x.file, x.row): (x.supply, x.vat, x.service) for x in read_sheet_rows(path)}
    assert before == after and all(v[0] != "" for v in after.values())
    st = sheet_state(Ctx(base=base))
    assert st["has_amounts"] and all({"supply", "vat", "service"} <= set(r) for r in st["rows"])
