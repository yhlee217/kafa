"""전체 시스템 아홉 번째 써 보기 — 높음(화면) 고침(2026-12-27). 합성 값만.

- 수임처 합치기: 이름도 사업자번호도 다른 두 곳은 '정말 같은 사업자입니까?'를 물은 뒤(same_ok)에만 합친다.
- 합치기 미리보기: 두 곳 모두 파일이 있는 달(같은 달 파일이 여럿이 된다).
- 진행표 · 작업 화면 문구는 화면 시험(tests/test_screen_ui.py)에서 본다.
"""
import re
from pathlib import Path

import openpyxl
import pytest

from kafa.desk import Paths
from kafa.screen import actions as a
from kafa.screen.server import Ctx

_COLS = ["연도", "일자", "Code", "거래처", "구분", "품명", "공급가액", "세액", "비과세",
         "합계", "국세청", "업태", "종목", "유형", "차변계정", "대변계정", "관리",
         "전표상태", "사업자등록번호"]


def _xlsx(path: Path, day: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(_COLS)
    ws.append(["2026", day, "A", "가상가게", "법인", "", 10000, 1000, 0, 11000,
               "공제", "소매", "문구", "카과", "", "", "", "미추천", "111-11-11111"])
    wb.save(path)


def _ctx(tmp_path):
    base = tmp_path / "kafa"
    Paths(base).ensure()
    return Ctx(base=base, opener=lambda p: None), base


@pytest.mark.parametrize("drop,keep,strangers", [
    ("가상한빛", "다온인쇄", True),               # 이름이 전혀 다르다
    ("(주)가상 상사", "가상상사", False),          # 법인 표기 · 띄어쓰기만 다르다
    ("[(109)] 가상갈비", "가상갈비", False),       # 앞 코드만 다르다
    ("가상·치킨", "가상 치킨", False),              # 기호만 다르다
    ("가상물산", "가상물산2", False),               # 한쪽이 다른 쪽을 품는다
])
def test_merge_strangers_by_name(tmp_path, drop, keep, strangers):
    ctx, _ = _ctx(tmp_path)
    for n in (drop, keep):
        a.client_save(ctx, n, {}, new=True)
    assert a._merge_strangers(drop, keep) is strangers
    assert a.merge_preview(ctx, drop, keep)["strangers"] is strangers


def test_same_bizno_is_not_strangers(tmp_path):
    from kafa import client_info as ci
    ctx, _ = _ctx(tmp_path)
    for n in ("가상한빛", "가상푸른"):
        a.client_save(ctx, n, {}, new=True)
        ci.save(n, {"bizno": "220-81-62517"})                                  # 합성 번호(같은 사업자)
    assert a._merge_strangers("가상한빛", "가상푸른") is False
    a.merge_clients(ctx, "가상한빛", "가상푸른")                                 # 묻지 않아도 합친다


def test_merge_refuses_strangers_without_the_answer(tmp_path):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상한빛", {}, new=True)
    a.client_save(ctx, "가상푸른", {}, new=True)
    with pytest.raises(a.ActionError, match="이름도 사업자번호도 달라"):
        a.merge_clients(ctx, "가상한빛", "가상푸른")
    names = {c["name"] for c in a.clients_overview(ctx)}
    assert {"가상한빛", "가상푸른"} <= names                                    # 아무것도 옮기지 않았다
    r = a.merge_clients(ctx, "가상한빛", "가상푸른", same_ok=True)
    assert r["undo"] is True
    assert "가상한빛" not in {c["name"] for c in a.clients_overview(ctx)}


def test_type_conflict_answer_also_counts_as_same(tmp_path):
    """개인 · 법인이 달라 '같은 사업자가 맞나요?'에 답한 것(type_ok)은 같은 사업자라는 답 — 또 묻지 않는다."""
    ctx, _ = _ctx(tmp_path)
    a.client_save(ctx, "가상한빛", {"client_type": "corporate"}, new=True)
    a.client_save(ctx, "가상푸른", {"client_type": "individual"}, new=True)
    with pytest.raises(a.ActionError, match="같은 사업자"):
        a.merge_clients(ctx, "가상한빛", "가상푸른", same_ok=True)              # 구분 다름은 따로 묻는다(그대로)
    a.merge_clients(ctx, "가상한빛", "가상푸른", type_ok=True)


def test_merge_preview_lists_months_both_have(tmp_path):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상한빛", {}, new=True)
    a.client_save(ctx, "가상푸른", {}, new=True)
    _xlsx(base / "1_받은자료" / "가상한빛" / "11월.xlsx", "11-03")
    _xlsx(base / "1_받은자료" / "가상한빛" / "10월.xlsx", "10-03")
    _xlsx(base / "1_받은자료" / "가상푸른" / "11월분.xlsx", "11-20")
    pv = a.merge_preview(ctx, "가상한빛", "가상푸른")
    assert pv["same_months"] == [{"month": "2026-11", "files": 2}]          # 10월은 한쪽에만


def test_server_passes_the_same_ok_answer():
    """/api/client-merge 가 화면의 답(same_ok)을 merge_clients 에 넘긴다."""
    src = (Path(__file__).resolve().parents[1] / "kafa" / "screen" / "server.py").read_text(encoding="utf-8")
    at = src.index('"/api/client-merge":')
    assert re.search(r'same_ok=body\.get\("same_ok"\) is True', src[at:at + 400])
