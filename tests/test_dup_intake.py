"""자료가 중복으로 들어올 때 — 자료 넣기에서 알리고, 전표 검토 · 업로드본은 한 번만. 합성 데이터만."""
import base64
import io

import openpyxl

from kafa.desk import Paths, finish, prepare
from kafa.screen import actions as a
from kafa.screen.server import Ctx
from tests.test_desk import _COLS, _done, _set, _sheet, _todo, _xlsx

A = [_done(), _todo(), _todo(vendor="라마바약국", bizno="333-33-33336", 업태="보건", 종목="약국", 일자="03-20", 합계=5500)]


def _bytes(rows):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(_COLS)
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return base64.b64encode(buf.getvalue()).decode()


def test_same_file_twice_shows_once_and_the_shown_row_is_what_gets_uploaded(tmp_path):
    b = tmp_path / "kafa"
    Paths(b).ensure()
    _xlsx(b / "1_받은자료" / "고객A" / "3월.xlsx", A)
    _xlsx(b / "1_받은자료" / "고객A" / "3월 (1).xlsx", A)                   # 같은 자료를 한 번 더 받았다
    rep = prepare(b)
    _, _, _, rows = _sheet(b)
    assert len(rows) == 2 and rep.dup_skipped == 3                            # 전표 검토엔 한 번만
    _set(b, "가나다인쇄소", **{"확정 계정": "도서인쇄비"})                    # 보이는 줄에서 고른 계정이
    _set(b, "라마바약국", **{"확정 계정": "복리후생비"})
    fin = finish(b)
    assert fin.result.ok and fin.answered == 2
    written = sum(o.written for o in fin.result.outcomes)
    assert written == 3 and sum(o.dup for o in fin.result.outcomes) == 3     # 업로드본에도 한 번만, 고른 계정으로
    from kafa.store.db import VoucherStore
    with VoucherStore(b / "_내부" / "kafa.db") as db:
        assert db.count() == 3


def test_overlapping_period_files_show_each_trade_once(tmp_path):
    b = tmp_path / "kafa"
    Paths(b).ensure()
    _xlsx(b / "1_받은자료" / "고객A" / "3월 전반.xlsx", A[:2])
    _xlsx(b / "1_받은자료" / "고객A" / "3월 전체.xlsx", A)
    rep = prepare(b)
    _, _, _, rows = _sheet(b)
    assert sorted(r["거래처"] for r in rows) == ["가나다인쇄소", "라마바약국"] and rep.dup_skipped == 2


def test_intake_warns_about_waiting_done_and_other_client_overlaps(tmp_path):
    b = tmp_path / "kafa"
    Paths(b).ensure()
    ctx = Ctx(base=b)
    assert a.save_upload(ctx, "고객A", "3월.xlsx", _bytes(A))["ok"]
    r = a.save_upload(ctx, "고객A", "3월 다시.xlsx", _bytes(A))              # 넣어 둔 파일과 같다
    assert not r["ok"] and r["duplicate"] == {"rows": 3, "other_client": False, "other_any": False, "new": 0, "new_names": [], "own": 3, "found": [
        {"kind": "waiting", "client": "고객A", "file": "3월.xlsx", "rows": 3}]}
    assert not (b / "1_받은자료" / "고객A" / "3월 다시.xlsx").exists()
    prepare(b)
    finish(b)                                                                  # 업로드본을 만들었다 → dup.json
    r = a.save_upload(ctx, "고객B", "3월.xlsx", _bytes(A[1:]))               # 다른 수임처에 잘못 넣음
    assert r["duplicate"]["found"] == [{"kind": "done", "client": "고객A", "rows": 2}]
    assert r["duplicate"]["other_client"]                                       # 다른 수임처 것과만 겹친다 — 수임처를 잘못 골랐을 수 있다
    assert r["duplicate"]["own"] == 0                                           # 고객B 것과는 겹치지 않는다 — 처리해도 빠지지 않는다
    r = a.save_upload(ctx, "고객B", "3월.xlsx", _bytes(A[1:]), force=True)   # 그래도 넣기
    assert r["ok"] and (b / "1_받은자료" / "고객B" / "3월.xlsx").exists()
    other = [_todo(vendor="새가게", bizno="444-44-44445", 일자="04-02")]
    assert a.save_upload(ctx, "고객A", "4월.xlsx", _bytes(other))["ok"]      # 겹치지 않으면 그냥 넣는다


def test_same_day_same_shop_same_amount_twice_is_not_a_duplicate(tmp_path):
    b = tmp_path / "kafa"
    Paths(b).ensure()
    ctx = Ctx(base=b)
    assert a.save_upload(ctx, "고객A", "3월.xlsx", _bytes([_todo(), _todo()]))["ok"]
    prepare(b)
    _, _, _, rows = _sheet(b)
    assert len(rows) == 2                                                      # 같은 파일 안의 정상 반복 결제
