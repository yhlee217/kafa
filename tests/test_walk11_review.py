"""전체 시스템 열한 번째 써 보기 — 높음 고침의 반박 검토 뒤 고침(2026-12-27). 합성 값만."""
import json

import pytest

from kafa.screen import actions as a
from kafa.store.db import VoucherStore
from tests.test_walk10 import NEW, OLD, _build, _ctx, _ups, nov  # noqa: F401 — nov 는 fixture


def _group_of(ctx, dirname):
    return next(x for x in a.trash_list(ctx)["items"] if x["sub"] == "수임처묶음" and x["id"].endswith("_" + dirname))


def _dup(ctx, folder):
    p = a._paths(ctx).internal / folder / "_state" / "dup.json"
    return set(json.loads(p.read_text(encoding="utf-8"))) if p.exists() else set()


def _hist(ctx):
    with VoucherStore(a._paths(ctx).internal / "kafa.db") as s:
        return {r[0]: r[1] for r in s._conn.execute("SELECT client_id, COUNT(*) FROM vouchers GROUP BY client_id")}


def _rows(ctx, client):
    """그 곳 이력 — 전표 키까지(같은 자료를 다시 넣어도 겹치지 않게 키도 합치기 전 그대로)."""
    with VoucherStore(a._paths(ctx).internal / "kafa.db") as s:
        return sorted(s._conn.execute("SELECT 거래처, 합계, 확정출처, 차변계정코드, voucher_key FROM vouchers WHERE client_id=?",
                                      (client,)).fetchall())


# ── ① 이어 합친 것(갑→을, 을→병)을 어느 차례로 되살려도 제자리로 ──

def _chain(tmp_path):
    ctx, base = _ctx(tmp_path)
    for n in ("가상갑", "가상을", "가상병"):
        a.client_save(ctx, n, {}, new=True)
    _build(ctx, base, "가상갑", "11월.xlsx", OLD)
    _build(ctx, base, "가상을", "11월.xlsx", [NEW[0]])
    _build(ctx, base, "가상병", "11월.xlsx", [NEW[1]])
    before = {n: (_dup(ctx, n), set(_ups(ctx, n)), _rows(ctx, n)) for n in ("가상갑", "가상을", "가상병")}
    a.merge_clients(ctx, "가상갑", "가상을", same_ok=True)
    a.merge_clients(ctx, "가상을", "가상병", same_ok=True)
    return ctx, before


@pytest.mark.parametrize("order", [("가상갑", "가상을"), ("가상을", "가상갑")])
def test_chained_merges_restore_in_any_order(tmp_path, nov, order):
    ctx, before = _chain(tmp_path)
    for n in order:
        assert a.trash_restore(ctx, _group_of(ctx, n)["id"])["ok"]
    assert _hist(ctx) == {"가상갑": 2, "가상을": 1, "가상병": 1}
    for n, (dup, ups, rows) in before.items():
        assert _dup(ctx, n) == dup, n
        assert set(_ups(ctx, n)) == ups, n
        assert _rows(ctx, n) == rows, n


@pytest.mark.parametrize("order", list(__import__("itertools").permutations(("가상갑", "가상을", "가상병"))))
def test_three_chained_merges_restore_in_any_order(tmp_path, nov, order):
    ctx, base = _ctx(tmp_path)
    names = ("가상갑", "가상을", "가상병", "가상정")
    for n in names:
        a.client_save(ctx, n, {}, new=True)
    rows = [*OLD, *NEW]
    for n, r in zip(names, rows):
        _build(ctx, base, n, "11월.xlsx", [r])
    before = {n: (_dup(ctx, n), set(_ups(ctx, n)), _rows(ctx, n)) for n in names}
    for d, k in zip(names, names[1:]):
        a.merge_clients(ctx, d, k, same_ok=True)
    for n in order:
        assert a.trash_restore(ctx, _group_of(ctx, n)["id"])["ok"]
    assert _hist(ctx) == {n: 1 for n in names}
    for n, (dup, ups, rws) in before.items():
        assert (_dup(ctx, n), set(_ups(ctx, n)), _rows(ctx, n)) == (dup, ups, rws), n


def test_chained_restore_says_only_its_own_history(tmp_path, nov):
    ctx, _ = _chain(tmp_path)
    a.trash_restore(ctx, _group_of(ctx, "가상갑")["id"])
    back = a.trash_restore(ctx, _group_of(ctx, "가상을")["id"])
    assert "처리 이력 1건" in back["parts"]


# ── ② 두 곳에 같은 거래가 있었으면 — 합쳤다 되살리면 두 곳 이력이 합치기 전 그대로 ──

def _shared(tmp_path, drop_src, keep_src):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상갑", {}, new=True)
    a.client_save(ctx, "가상을", {}, new=True)
    _build(ctx, base, "가상갑", "11월.xlsx", OLD)
    _build(ctx, base, "가상을", "11월.xlsx", OLD + [NEW[0]])
    with VoucherStore(a._paths(ctx).internal / "kafa.db") as s:
        s._conn.execute("UPDATE vouchers SET 확정출처=? WHERE client_id='가상갑'", (drop_src,))
        s._conn.execute("UPDATE vouchers SET 확정출처=? WHERE client_id='가상을'", (keep_src,))
        s._conn.commit()
    return ctx


@pytest.mark.parametrize("srcs", [("담당자", "위하고"), ("담당자", "담당자"), ("위하고", "담당자")])
def test_merge_restore_keeps_both_histories_when_they_shared_trades(tmp_path, nov, srcs):
    ctx = _shared(tmp_path, *srcs)
    gap, eul = _rows(ctx, "가상갑"), _rows(ctx, "가상을")
    assert len(gap) == 2 and len(eul) == 3
    a.merge_clients(ctx, "가상갑", "가상을", same_ok=True)
    assert _hist(ctx) == {"가상을": 3}                                    # 합친 동안은 같은 거래가 한 번만
    if srcs == ("담당자", "위하고"):                                       # 담당자가 정한 쪽이 남는다
        assert {r[2] for r in _rows(ctx, "가상을") if r[0] in ("가상문구", "가상인쇄")} == {"담당자"}
    back = a.trash_restore(ctx, _group_of(ctx, "가상갑")["id"])
    assert back["ok"]
    assert _rows(ctx, "가상갑") == gap
    assert _rows(ctx, "가상을") == eul
    assert "처리 이력 2건" in back["parts"]


def test_store_merge_split_roundtrip_with_shared_rows(tmp_path):
    """저장소만 — 같은 거래가 두 곳에, 없어지는 쪽이 더 나을 때 · 아닐 때 모두."""
    from kafa.security import hash_id
    for better in ("담당자", "위하고"):
        p = tmp_path / f"{better}.db"
        with VoucherStore(p) as s:
            cols = "voucher_key, client_id, period, 거래일자, 거래처, 사업자번호, 합계, 품명, skipped, 확정출처"
            for cl, v, src in [("갑", "가상문구", better), ("을", "가상문구", "위하고"), ("을", "가상약국", "위하고")]:
                key = hash_id("|".join([cl, "2026-11-02", v, "", "1100", ""]), salt="voucher", length=20)
                s._conn.execute(f"INSERT INTO vouchers({cols}) VALUES(?,?,?,?,?,?,?,?,0,?)",
                                (key, cl, "2026-11", "2026-11-02", v, "", "1100", "", src))
            s._conn.commit()
            snap = lambda: sorted(s._conn.execute("SELECT client_id, 거래처, 확정출처 FROM vouchers"))   # noqa: E731
            was = snap()
            moved: dict = {}
            s.merge_client("갑", "을", moved)
            assert len(s._conn.execute("SELECT 1 FROM vouchers").fetchall()) == 2
            assert len(moved) == 1
            assert s.split_client(moved, "갑") == 1
            assert snap() == was, better


@pytest.mark.parametrize("order", [("가상갑", "가상을"), ("가상을", "가상갑")])
@pytest.mark.parametrize("srcs", [("담당자", "위하고"), ("위하고", "담당자")])
def test_chained_merges_with_shared_trade_restore_in_any_order(tmp_path, nov, order, srcs):
    ctx, base = _ctx(tmp_path)
    names = ("가상갑", "가상을", "가상병")
    for n in names:
        a.client_save(ctx, n, {}, new=True)
    _build(ctx, base, "가상갑", "11월.xlsx", OLD)
    _build(ctx, base, "가상을", "11월.xlsx", [OLD[0], NEW[0]])
    _build(ctx, base, "가상병", "11월.xlsx", [OLD[0], NEW[1]])
    with VoucherStore(a._paths(ctx).internal / "kafa.db") as s:
        s._conn.execute("UPDATE vouchers SET 확정출처=? WHERE client_id='가상갑'", (srcs[0],))
        s._conn.execute("UPDATE vouchers SET 확정출처=? WHERE client_id<>'가상갑'", (srcs[1],))
        s._conn.commit()
    before = {n: _rows(ctx, n) for n in names}
    a.merge_clients(ctx, "가상갑", "가상을", same_ok=True)
    a.merge_clients(ctx, "가상을", "가상병", same_ok=True)
    assert _hist(ctx) == {"가상병": 4}
    for n in order:
        assert a.trash_restore(ctx, _group_of(ctx, n)["id"])["ok"]
    assert {n: _rows(ctx, n) for n in names} == before
