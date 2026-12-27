"""전체 시스템 열 번째 써 보기 — 중간(화면 · 메시지) 반박 검토 뒤 고침, 서버 쪽(2026-12-27). 합성 값만."""
import json

import pytest

from kafa.desk import Paths
from kafa.screen import actions as a
from kafa.screen.server import Ctx


@pytest.fixture(autouse=True)
def _home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("KAFA_CLIENTS", str(tmp_path / "home" / "c.yaml"))
    (tmp_path / "home").mkdir()


def _ctx(tmp_path):
    base = tmp_path / "kafa"
    Paths(base).ensure()
    return Ctx(base=base), base


def _conv(ctx):
    from kafa.screen import assistant_actions as AA
    return AA._conv(ctx)


def _notes(ctx):
    return [t["text"] for t in _conv(ctx).turns if t["role"] == "note"]


# ── 1. 직접 하신 일 줄에 받은 파일 이름 · 번호를 넣지 않는다 ──

def test_remove_file_line_has_no_file_name(tmp_path):
    from kafa.screen.server import _screen_note
    ctx, _ = _ctx(tmp_path)
    _notes(ctx)
    _screen_note(ctx, "/api/remove-file", {"client": "가상상사", "filename": "홍길동_개인카드_이용내역.xlsx"}, {"ok": True, "sheet_rows": 3})
    line = _notes(ctx)[-1]
    assert "홍길동" not in line and ".xlsx" not in line
    assert line == "담당자가 가상상사 넣은 파일 1개를 휴지통으로 옮겼습니다(전표 검토 3건도 함께)"


def test_restore_and_mark_lines_drop_file_names():
    from kafa.screen.server import _mark_line, _restore_line
    got = _restore_line({"ok": True, "what": "가상상사 넣은 파일 '홍길동_1234-5678-9012-3456.xlsx'"})
    assert "홍길동" not in got and "1234" not in got and got == "담당자가 휴지통에서 가상상사 넣은 파일을 되살렸습니다"
    got = _restore_line({"ok": True, "what": "업로드본 '김철수_11월_upload.xls'", "reference": True})
    assert "김철수" not in got and got.startswith("담당자가 업로드본을 참고용으로 되살렸습니다")
    one = _mark_line("가상상사", {"period": "2026-11", "on": True, "names": ["홍길동_11월_upload.xls", "b.xls"]}, {})
    assert "홍길동" not in one and one == "담당자가 가상상사 2026년 11월분 업로드본 2개를 '위하고에 올림'으로 표시했습니다"


def test_every_journal_line_masks_number_runs(tmp_path):
    """일정 제목에 카드 · 사업자번호를 적어 두어도 직접 하신 일 줄에는 # 로."""
    from kafa.screen.server import _screen_note
    ctx, _ = _ctx(tmp_path)
    _notes(ctx)
    _screen_note(ctx, "/api/schedule-add-event", {}, {"ok": True, "phrase": "2027년 1월 5일(화) 15:00 카드 1234-5678-9012-3456 해지"})
    line = _notes(ctx)[-1]
    assert "1234-5678" not in line and "#" in line and "1월 5일(화) 15:00" in line


# ── 2. 카드 등록 줄 — 카드번호가 수임처 번호가 되지 않는다 ──

def test_card_add_many_does_not_number_cards_as_clients(tmp_path):
    from kafa.screen.server import _screen_note
    ctx, _ = _ctx(tmp_path)
    conv = _conv(ctx)
    data = {"ok": True, "found": 2, "unusable": 0, "added": ["1234-****-****-5678", "4321-****-****-8765"], "duplicates": []}
    _screen_note(ctx, "/api/card-add-many", {"client": "가상상사"}, data)
    _screen_note(ctx, "/api/card-import", {"client": "가상상사"}, data)
    assert _notes(ctx)[-1] == "담당자가 가상상사에 카드 2장을 등록했습니다"
    assert not any("****" in k for k in conv.tokens), conv.tokens
    assert "가상상사" in conv.tokens


# ── 3. 사무실 이름을 지우면 '지웠습니다' ──

def test_office_line_says_removed_when_blank(tmp_path):
    from kafa.screen.server import _screen_note
    ctx, _ = _ctx(tmp_path)
    _notes(ctx)
    _screen_note(ctx, "/api/office", {"name": ""}, {"ok": True, "office": ""})
    assert _notes(ctx)[-1] == "담당자가 사무실 이름을 지웠습니다"
    _screen_note(ctx, "/api/office", {"name": "가상세무"}, {"ok": True, "office": "가상세무"})
    assert _notes(ctx)[-1] == "담당자가 사무실 이름을 저장했습니다"


# ── 10. 부가세 줄 — 한 곳에 쓰기 전 · 해지 뒤 달이 함께면 달마다 까닭 ──

def test_vat_group_splits_skip_months_by_reason(tmp_path, monkeypatch):
    from kafa import client_info as ci
    from kafa import progress as pg
    monkeypatch.setattr(pg, "default_period", lambda today=None: "2026-11")
    ctx, _ = _ctx(tmp_path)
    a.client_save(ctx, "가상인쇄", {"client_type": "corporate"}, new=True)
    ci.save("가상인쇄", {"engaged": "해지", "terminated_on": "2026-11-15"})
    g = a.progress(ctx, "2026-11")["vat"][0]
    assert g["clients"] == 1 and g["skip_months"] == ["2026-10", "2026-12"]
    assert g["skip_split"] == {"before": ["2026-10"], "after": ["2026-12"]}


# ── 13. 같은 대표 묶음 — 폐업은 '폐업', 해지는 '해지' ──

def test_group_ended_why_tells_closed_from_terminated(tmp_path):
    from kafa import client_info
    ctx, _ = _ctx(tmp_path)
    for n in ("가상상사", "가상상사2호점", "가상상사3호점"):
        a.client_save(ctx, n, {"client_type": "individual"}, new=True)
    client_info.save("가상상사", {"ceo": "가상대표"})
    client_info.save("가상상사2호점", {"ceo": "가상대표", "closed": "2026-10-31", "engaged": "수임"})
    client_info.save("가상상사3호점", {"ceo": "가상대표", "engaged": "해지", "terminated_on": "2026-10-01"})
    me = next(c for c in a.clients_overview(ctx) if c["name"] == "가상상사")
    assert set(me["group_ended"]) == {"가상상사2호점", "가상상사3호점"}
    assert me["group_ended_why"] == {"가상상사2호점": "폐업", "가상상사3호점": "해지"}
    assert a.client_detail(ctx, "가상상사")["group_ended_why"]["가상상사2호점"] == "폐업"


# ── 14. 업로드본 꼬리표 — 예전 이름은 이름 바꾸기 기록이 있을 때만 ──

def _xls(path):
    import xlwt
    wb = xlwt.Workbook(encoding="cp949")
    wb.add_sheet("업로드").write(0, 0, "x")
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(path))


def test_upload_old_name_known_only_for_renames(tmp_path):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상프린팅", {"client_type": "corporate"}, new=True)
    a.rename_client(ctx, "가상프린팅", "가상인쇄")
    a.client_save(ctx, "가상물산", {"client_type": "corporate"}, new=True)
    a.merge_clients(ctx, "가상물산", "가상인쇄", type_ok=True)
    data = json.loads((base / "_내부" / a.RENAMED_FILE).read_text(encoding="utf-8"))
    assert data["가상프린팅"]["how"] == "rename" and data["가상물산"]["how"] == "merge"
    d = base / "4_업로드본" / "가상인쇄" / "2026-11"
    for n in ("가상프린팅_11월_upload.xls", "가상물산_11월_upload.xls", "가상다온_11월_upload.xls"):
        _xls(d / n)
    ups = {u["name"]: u for u in a.list_uploads(ctx) if u["client"] == "가상인쇄"}
    assert ups["가상프린팅_11월_upload.xls"]["old_known"] is True
    assert ups["가상물산_11월_upload.xls"]["old_known"] is False       # 합친 곳은 예전 이름이 아니다(합치기 기록이 없던 때 옮겨 온 파일)
    assert ups["가상다온_11월_upload.xls"]["old_known"] is False


def test_merge_after_rename_marks_chained_record_as_merge(tmp_path):
    """이름을 바꾼 곳을 다른 곳에 합치면 그 옛 이름도 남긴 쪽의 예전 이름이 아니다."""
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상가", {"client_type": "individual"}, new=True)
    a.rename_client(ctx, "가상가", "가상나")
    a.client_save(ctx, "가상다", {"client_type": "individual"}, new=True)
    a.merge_clients(ctx, "가상나", "가상다", type_ok=True)
    assert a._former_names(ctx, "가상다") == set()
    data = json.loads((base / "_내부" / a.RENAMED_FILE).read_text(encoding="utf-8"))
    assert data["가상가"]["to"] == "가상다" and data["가상가"]["how"] == "merge"
