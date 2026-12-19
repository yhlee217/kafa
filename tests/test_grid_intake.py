"""위하고 표 읽기 → 받은자료 → 처리하기 → 전표 검토(kafa/screen/grid_intake.py) — 합성 자료만.
번호표: 전표상태 1 확정가능 · 3 확정제외 · 5 미추천, 국세청 1 공제 · 2 불공제(2026-12-19 사용자), 유형 3 일반 · 57 카과."""
import json
import time

import pytest

from kafa.desk import Paths
from kafa.screen import actions as a
from kafa.screen import grid_inbox as gi
from kafa.screen import grid_intake as gt
from kafa.screen.server import Ctx

FIELDS = ["seq", "date", "vendor", "vendor_code", "bizno", "item", "supply", "vat", "service", "total", "nts", "bizcond", "bizcate",
          "type", "debit_name", "credit_name", "status"]


def _row(day="20261103", vendor="가나문구", total=11000, status="5", nts="1", typ="57", debit="미추천", item="", bizno="2222222227"):
    return {"seq": "0001", "date": day, "vendor": vendor, "vendor_code": "0000000101", "bizno": bizno, "item": item,
            "supply": round(total / 1.1), "vat": total - round(total / 1.1), "service": 0, "total": total, "nts": nts,
            "bizcond": "도소매", "bizcate": "문구", "type": typ, "debit_name": debit, "credit_name": "미지급비용", "status": status}


def _grid(rows, **kw):
    body = {"kind": "kafa-wehago-grid", "version": 1, "company_bizno": "", "company_name": "(주)고객A", "read_at": "2026-12-19T03:00:00Z",
            "purpose": "intake", "period": "2026-11", "via": "console", "fields": FIELDS, "rows": rows, **kw}
    return body


def _ctx(tmp_path, monkeypatch):
    b = tmp_path / "kafa"
    Paths(b).ensure()
    (b / "1_받은자료" / "고객A").mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(a, "clients_overview", lambda ctx: [{"name": "고객A", "bizno": ""}])
    import kafa.progress as pg
    monkeypatch.setattr(pg, "default_period", lambda today=None: "2026-11")
    ctx = Ctx(base=b, downloads=tmp_path / "dl")
    ctx.grid_sync = True                                                     # 처리하기를 바로(시험) — 실제는 잠금을 놓은 뒤 따로
    return ctx


def test_rows_become_the_download_shape_with_confirmed_labels(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path, monkeypatch)
    rows, why = gt.to_rows(ctx, _grid([_row(), _row(status="1", nts="2", typ="3", debit="소모품비")]))
    assert not why
    r0, r1 = rows
    assert (r0.연도, r0.일자, r0.전표상태, r0.국세청, r0.유형, r0.사업자등록번호) == ("2026", "11-03", "미추천", "공제", "카과", "222-22-22227")
    assert (r1.전표상태, r1.국세청, r1.유형, r1.차변계정) == ("확정가능", "불공제", "일반", "소모품비")
    rows, why = gt.to_rows(ctx, _grid([_row(status="4")]))                    # 모르는 번호(전표확정 · 중복전표 …) — 바꾸지 않는다
    assert not rows and "모르는 전표상태 번호 #4" in why[0]
    rows, why = gt.to_rows(ctx, _grid([_row(status="3")]))                    # 확정제외 — 처리 자료로 바꾸지 않는다(검토)
    assert not rows and "확정제외" in why[0]
    rows, why = gt.to_rows(ctx, _grid([_row(status="4", day="20261005"), _row()]), "2026-11")   # 다른 달의 모르는 번호는 이 달을 막지 않는다
    assert len(rows) == 1 and not why
    rows, why = gt.to_rows(ctx, _grid([_row()], fields=["date", "vendor", "total", "type"]))   # 옛 판(상태 · 국세청 칸 없음)
    assert not rows and "없는 칸" in why[0]


def test_intake_read_lands_in_inbox_and_opens_the_review(tmp_path, monkeypatch):
    """자료 넣기로 읽은 표 — 그 달 새 건만 받은자료에 넣고 그 수임처를 처리하기까지. 다시 읽으면 새 건이 없다고만."""
    ctx = _ctx(tmp_path, monkeypatch)
    g = _grid([_row(), _row(day="20261104", vendor="다라식당", total=22000, status="1", nts="2", typ="3", debit="복리후생비"),
               _row(day="20261005", vendor="지난달", total=5500)])
    r = gi.take_push(ctx, json.dumps(g, ensure_ascii=False), client="고객A")
    assert r["ok"] and any("새 건 2건" in e["text"] for e in r["events"])
    rev = [e for e in gi.events(ctx)["events"] if e["kind"] == "review"]
    assert rev and "처리했습니다" in rev[-1]["text"] and not ctx.lock.locked()
    files = list((ctx.base / "1_받은자료" / "고객A").glob("*_위하고표*.xlsx"))
    assert [f.name for f in files] == ["2026년11월_위하고표.xlsx"]
    from kafa.screen.server import sheet_state
    sheet = [x for x in sheet_state(ctx)["rows"] if x.get("client") == "고객A"]
    assert len(sheet) == 2                                                    # 전표 검토로 이어졌다(10월 건은 넣지 않음)
    r = gi.take_push(ctx, json.dumps({**g, "read_at": "2026-12-19T04:00:00Z"}, ensure_ascii=False), client="고객A")
    assert any("새 건이 없습니다" in e["text"] for e in r["events"])


def test_month_put_by_excel_is_left_alone(tmp_path, monkeypatch):
    """그 달을 엑셀로 넣었으면 표 읽기는 처리 자료로 넣지 않는다(같은 거래를 두 번 올리지 않게) — 결제 카드에만."""
    from kafa.wehago_compare import log_event
    ctx = _ctx(tmp_path, monkeypatch)
    log_event(a._paths(ctx).internal, "고객A", "2026-11", "수집", how="자료 넣기", rows=3, file="11월.xlsx")
    r = gt.put_month(ctx, "고객A", _grid([_row()]), "2026-11")
    assert "엑셀로 넣은 자료" in r["skip"]
    assert not list((ctx.base / "1_받은자료" / "고객A").glob("*.xlsx"))
    kind, text, later = gt.into_review(ctx, "고객A", _grid([_row()]), "2026-11")
    assert kind == "cards" and "처리 자료로는 넣지 않았습니다" in text and not later


def test_auto_prepare_off_only_puts_the_file(tmp_path, monkeypatch):
    ctx = _ctx(tmp_path, monkeypatch)
    monkeypatch.setattr(gt, "auto_prepare", lambda ctx: False)
    kind, text, later = gt.into_review(ctx, "고객A", _grid([_row()]), "2026-11")
    assert kind == "review" and "'처리하기'를 누르면" in text and not later
    assert list((ctx.base / "1_받은자료" / "고객A").glob("*_위하고표.xlsx"))


def test_review_findings_guard_the_books(tmp_path, monkeypatch):
    """(검토) 고른 수임처와 위하고 회사가 다르면 처리 자료로 넣지 않음 · 보관함의 엑셀(12-17 전 처리)도 엑셀 달 · 개인카드는 엑셀이 아님 ·
    표 읽기로 넣은 달에 엑셀을 또 넣지 않음 · 요청 없는 즐겨찾기 단추는 결제 카드만."""
    import base64

    from kafa.io_wehago import month_split
    from kafa.wehago_compare import log_event
    ctx = _ctx(tmp_path, monkeypatch)
    monkeypatch.setattr(a, "clients_overview", lambda ctx: [{"name": "고객A", "bizno": "111-11-11119"}, {"name": "고객B", "bizno": "333-33-33333"}])
    r = gi.take_push(ctx, json.dumps(_grid([_row()], company_bizno="3333333333", company_name=""), ensure_ascii=False), client="고객A")
    assert any("고른 수임처와 달라 처리 자료" in e["text"] for e in r["events"])
    assert not list((ctx.base / "1_받은자료" / "고객A").glob("*_위하고표*.xlsx"))
    rows, _ = gt.to_rows(ctx, _grid([_row()]))
    arch = ctx.base / "_내부" / "_archive" / "고객A"
    month_split.write(rows, arch / "11월_엑셀.xlsx")                                  # 12-17 전에 처리해 보관함에만 있는 엑셀
    assert "엑셀로 처리한" in gt.put_month(ctx, "고객A", _grid([_row()]), "2026-11")["skip"]
    (arch / "11월_엑셀.xlsx").rename(arch / "개인카드_11월.xlsx")                       # 개인카드는 겹칠 수 없다
    log_event(a._paths(ctx).internal, "고객A", "2026-11", "수집", how="개인카드", rows=1, file="개인카드_11월.xlsx")
    assert gt.put_month(ctx, "고객A", _grid([_row()]), "2026-11").get("new") == 1
    assert gt.grid_month(ctx, "고객A", "2026-11")
    xl = tmp_path / "11월.xlsx"
    month_split.write(rows, xl)
    with pytest.raises(a.ActionError, match="위하고 표 읽기로 이미 넣은 달"):
        a.save_upload(ctx, "고객A", "11월.xlsx", base64.b64encode(xl.read_bytes()).decode(), period="2026-11")
    monkeypatch.setattr(a, "clients_overview", lambda ctx: [{"name": "고객C", "bizno": ""}])
    (ctx.base / "1_받은자료" / "고객C").mkdir(parents=True, exist_ok=True)
    gi.take_push(ctx, json.dumps(_grid([_row()], purpose="button", via="button", company_name="고객C", period=""), ensure_ascii=False))
    assert not list((ctx.base / "1_받은자료" / "고객C").glob("*.xlsx"))                 # 요청 없는 단추 — 달을 짐작해 처리하지 않는다


def test_debit_code_picks_the_clients_account_name(tmp_path, monkeypatch):
    """(검토) 차변은 위하고 숨은 코드(÷100)가 그 수임처 계정표에 있으면 그 이름 — 이름만으로는 (제) · (판)이 갈릴 수 있다."""
    ctx = _ctx(tmp_path, monkeypatch)
    from kafa.desk import _names
    names = _names(ctx.config_dir)
    code = next(c for c, n in names.items() if "복리후생비" in n)
    r = dict(_row(status="1", debit="복리후생비"), debit_code=str(code * 100))
    rows, why = gt.to_rows(ctx, _grid([r], fields=FIELDS + ["debit_code"]), "2026-11", "고객A")
    assert not why and rows[0].차변계정 == names[code]
