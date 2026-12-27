"""전체 시스템 열 번째 써 보기 — 낮음 고침의 반박 검토 뒤 고침, 서버 쪽(2026-12-27). 합성 값만."""
import base64
import io

import openpyxl
import pytest

from kafa.desk import Paths
from kafa.io_wehago.account_sheet import parse_chart
from kafa.screen import actions as a
from kafa.screen.server import Ctx, run_prepare, sheet_state
from tests.test_walk10_low import _todo, _xlsx


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    h = tmp_path / "home"
    h.mkdir()
    monkeypatch.setenv("HOME", str(h))
    monkeypatch.setenv("USERPROFILE", str(h))
    monkeypatch.setenv("KAFA_CLIENTS", str(h / "c.yaml"))
    return h


def _ctx(tmp_path):
    base = tmp_path / "kafa"
    Paths(base).ensure()
    return Ctx(base=base), base


# ── 1. 여러 곳 삭제 창: 아주 지워지는 것은 곳마다 '아주 지움' 쪽에 ──

def test_walk10_review4_remove_preview_keeps_lost_items_out_of_trash_list(tmp_path):
    from kafa import client_info as ci
    ctx, _ = _ctx(tmp_path)
    for n in ("가상상사", "가상식당"):
        a.client_save(ctx, n, {"client_type": "corporate"}, new=True)
    ci.save("가상상사", {"ceo_rrn": "900101-1000001", "tel": "02-111-1111"})
    pv = a.remove_preview(ctx, ["가상상사", "가상식당"])
    per = {c["name"]: c for c in pv["per"]}
    lost = "대표자 주민등록번호(되살린 뒤 다시 넣어야 합니다)"
    assert lost not in per["가상상사"]["more"]                 # '휴지통으로' 쪽에 넣지 않는다
    assert per["가상상사"]["lost"] == [lost]
    assert per["가상식당"].get("lost", []) == []
    assert lost in pv["lost"]                                 # 한 곳 창의 '아주 지움' 줄은 그대로


# ── 5. 계정표 미리보기: 빈 자리 줄은 실제 수 ──

def _chart_b64(rows):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "계정과목"
    ws.append(["코드", "계정과목명", "사용여부", "차대구분"])
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return base64.b64encode(buf.getvalue()).decode()


def test_walk10_review4_blank_rows_keep_the_real_count(tmp_path):
    rows = [[811, "복리후생비", "사용", "차변"], [830, "소모품비", "사용", "차변"]]
    rows += [[900 + i, "회사설정계정과목", "사용", "차변"] for i in range(40)]
    data = _chart_b64(rows)
    p = tmp_path / "c.xlsx"
    p.write_bytes(base64.b64decode(data))
    ch = parse_chart(p)
    assert len(ch["blank"]) == 5 and ch["blank_n"] == 40          # 보기는 다섯 줄만, 수는 모두
    ctx, _ = _ctx(tmp_path)
    a.client_save(ctx, "가상인쇄", {"client_type": "corporate"}, new=True)
    pv = a.client_accounts_preview(ctx, "가상인쇄", "가상_계정.xlsx", data)
    assert pv["blank_n"] == 40 and len(pv["blank"]) == 5


# ── 6. 한 건 조회가 채우는 승인번호: 수임처 · 대행사까지 알고, 번호 없는 같은 건도 센다 ──

def test_walk10_review4_known_approvals_carry_client_site_and_blank_twins(tmp_path):
    ctx, base = _ctx(tmp_path)
    for n in ("가상상사", "가상물산"):
        a.client_save(ctx, n, {"client_type": "corporate"}, new=True)
    _xlsx(base / "1_받은자료" / "가상상사" / "11월.xlsx", [_todo("NHN KCP", "111-11-11119", "11-02", 90000, "서비스", "결제대행")])
    _xlsx(base / "1_받은자료" / "가상물산" / "11월.xlsx", [_todo("NHN KCP", "111-11-11119", "11-02", 90000, "서비스", "결제대행"),
                                                      _todo("가상문구", "333-33-33336", "11-02", 90000)])
    run_prepare(ctx)
    rows = sheet_state(ctx)["rows"]
    kcp = next(r for r in rows if r["client"] == "가상상사" and "KCP" in r["vendor"])
    a.pg_approval_save(ctx, kcp["key"], "30012345")
    known = a.pg_one_state(ctx)["approvals"]
    from kafa.lookup.stage2 import route_for
    kcp_site = route_for("NHN KCP", config_dir=ctx.config_dir)[1]["창구"]
    site = {x["name"] for x in a.pg_sites(ctx)["sites"] if x["approval"]}
    assert kcp_site in site
    assert {"date": "2026-11-02", "amount": 90000, "client": "가상상사", "site": kcp_site, "no": "30012345"} in known
    twins = [x for x in known if x["client"] == "가상물산"]
    assert len(twins) == 1 and twins[0]["no"] == ""             # 번호를 안 적은 같은 결제일 · 금액 건(다른 수임처)도 — 화면이 하나로 짐작하지 않게
    assert all(x["site"] in site for x in known)                # 승인번호가 꼭 필요한 대행사 건만(가상문구는 빠짐)
