"""휴지통 — 지운 것 보기 · 되살리기. 합성 값만."""
import base64

import pytest

from kafa import client_info as ci
from kafa.desk import Paths
from kafa.screen import actions as a
from kafa.screen.server import Ctx


def _ctx(tmp_path):
    base = tmp_path / "kafa"
    Paths(base).ensure()
    return Ctx(base=base), base


def _put(ctx, client, name="11월.xlsx", data=b"PK-synthetic"):
    return a.save_upload(ctx, client, name, base64.b64encode(data).decode(), force=True)


def test_deleted_file_is_listed_and_comes_back(tmp_path):
    ctx, base = _ctx(tmp_path)
    _put(ctx, "가상상사")
    a.remove_waiting(ctx, "가상상사", "11월.xlsx")
    assert not (base / "1_받은자료" / "가상상사" / "11월.xlsx").exists()
    items = a.trash_list(ctx)["items"]
    it = next(x for x in items if x["kind"] == "넣은 파일")
    assert it["name"] == "11월.xlsx" and it["client"] == "가상상사" and it["restorable"] and it["when"]
    r = a.trash_restore(ctx, it["id"])
    assert r["ok"] and (base / "1_받은자료" / "가상상사" / "11월.xlsx").read_bytes() == b"PK-synthetic"
    assert not [x for x in a.trash_list(ctx)["items"] if x["kind"] == "넣은 파일"]


def test_same_name_gets_a_restored_tag(tmp_path):
    ctx, base = _ctx(tmp_path)
    _put(ctx, "가상상사")
    a.remove_waiting(ctx, "가상상사", "11월.xlsx")
    _put(ctx, "가상상사", data=b"new")                                  # 같은 이름을 다시 넣었다
    it = next(x for x in a.trash_list(ctx)["items"] if x["kind"] == "넣은 파일")
    a.trash_restore(ctx, it["id"])
    assert (base / "1_받은자료" / "가상상사" / "11월.xlsx").read_bytes() == b"new"
    assert (base / "1_받은자료" / "가상상사" / "11월 (되살림).xlsx").read_bytes() == b"PK-synthetic"


def test_deleted_client_comes_back_with_its_info_and_folder(tmp_path):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {"client_type": "corporate"}, new=True)
    ci.save("가상상사", {"bizno": "2222222227", "tel": "02-111-1111"})
    _put(ctx, "가상상사")
    a.remove_client(ctx, "가상상사")
    assert "가상상사" not in {c["name"] for c in a.clients_overview(ctx)}
    it = next(x for x in a.trash_list(ctx)["items"] if x["kind"] == "수임처")
    assert it["name"] == "가상상사" and {"폴더", "기록"} <= set(it["parts"])
    r = a.trash_restore(ctx, it["id"])
    assert "받은자료 폴더" in r["what"] and "기본 정보" in r["what"]
    assert (base / "1_받은자료" / "가상상사" / "11월.xlsx").exists()
    assert ci.load_all()["가상상사"]["tel"] == "02-111-1111"
    assert "가상상사" in {c["name"] for c in a.clients_overview(ctx)}         # 삭제 기록도 지웠다
    assert not [x for x in a.trash_list(ctx)["items"] if x["kind"] == "수임처"]


def test_old_review_sheet_is_not_restored_over_the_current_one(tmp_path):
    ctx, base = _ctx(tmp_path)
    sheet = base / "3_전표검토" / "전표검토.xlsx"
    sheet.write_bytes(b"old")
    a.discard_sheet(ctx)
    sheet.write_bytes(b"current")
    it = next(x for x in a.trash_list(ctx)["items"] if x["kind"] == "전표 검토")
    with pytest.raises(a.ActionError, match="지금 전표 검토가 있어"):
        a.trash_restore(ctx, it["id"])
    sheet.unlink()
    a.trash_restore(ctx, it["id"])
    assert sheet.read_bytes() == b"old"


def test_restore_refuses_paths_outside_the_trash(tmp_path):
    ctx, base = _ctx(tmp_path)
    for bad in ("", "../1_받은자료", "/etc/passwd", "없는것"):
        with pytest.raises(a.ActionError):
            a.trash_restore(ctx, bad)
