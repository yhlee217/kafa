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


def _wehago_bytes(vendor="가나다인쇄소") -> bytes:
    """합성 위하고 다운로드본 한 장(넣을 때 위하고 자료인지 보니 진짜 엑셀이어야 한다)."""
    import tempfile
    from pathlib import Path

    from tests.test_desk import _todo, _xlsx
    d = Path(tempfile.mkdtemp())
    _xlsx(d / "x.xlsx", [_todo(vendor=vendor)])
    return (d / "x.xlsx").read_bytes()


def _put(ctx, client, name="11월.xlsx", data=None):
    return a.save_upload(ctx, client, name, base64.b64encode(data or _wehago_bytes()).decode(), force=True)


def test_deleted_file_is_listed_and_comes_back(tmp_path):
    ctx, base = _ctx(tmp_path)
    first = _wehago_bytes("처음가게")
    _put(ctx, "가상상사", data=first)
    a.remove_waiting(ctx, "가상상사", "11월.xlsx")
    assert not (base / "1_받은자료" / "가상상사" / "11월.xlsx").exists()
    items = a.trash_list(ctx)["items"]
    it = next(x for x in items if x["kind"] == "넣은 파일")
    assert it["name"] == "11월.xlsx" and it["client"] == "가상상사" and it["restorable"] and it["when"]
    r = a.trash_restore(ctx, it["id"])
    assert r["ok"] and (base / "1_받은자료" / "가상상사" / "11월.xlsx").read_bytes() == first
    assert not [x for x in a.trash_list(ctx)["items"] if x["kind"] == "넣은 파일"]


def test_same_name_gets_a_restored_tag(tmp_path):
    ctx, base = _ctx(tmp_path)
    first, new = _wehago_bytes("처음가게"), _wehago_bytes("새가게")
    _put(ctx, "가상상사", data=first)
    a.remove_waiting(ctx, "가상상사", "11월.xlsx")
    _put(ctx, "가상상사", data=new)                                      # 같은 이름을 다시 넣었다
    it = next(x for x in a.trash_list(ctx)["items"] if x["kind"] == "넣은 파일")
    a.trash_restore(ctx, it["id"])
    assert (base / "1_받은자료" / "가상상사" / "11월.xlsx").read_bytes() == new
    assert (base / "1_받은자료" / "가상상사" / "11월 (되살림).xlsx").read_bytes() == first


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


# ── 2026-12-14 휴지통 검토에서 나온 것 ──

def test_names_ending_in_digits_keep_their_name(tmp_path):
    ctx, base = _ctx(tmp_path)
    _put(ctx, "가상상사", "신한카드_202611.xlsx")
    a.remove_waiting(ctx, "가상상사", "신한카드_202611.xlsx")
    it = next(x for x in a.trash_list(ctx)["items"] if x["kind"] == "넣은 파일")
    assert it["name"] == "신한카드_202611.xlsx"
    a.trash_restore(ctx, it["id"])
    assert (base / "1_받은자료" / "가상상사" / "신한카드_202611.xlsx").exists()


def test_same_second_collisions_keep_the_original_name(tmp_path):
    ctx, base = _ctx(tmp_path)
    d = tmp_path / "x"
    d.mkdir()
    out = []
    for _ in range(3):
        f = d / "11월_2.xlsx"
        f.write_bytes(b"PK")
        out.append(a._to_trash(ctx, f, "받은자료/가상상사", stamp="20261214-101500"))
    assert [a._split_stamp(p.name)[1] for p in out] == ["11월_2.xlsx"] * 3


def test_client_with_digit_suffix_is_not_merged_into_another(tmp_path):
    ctx, base = _ctx(tmp_path)
    for n in ("상사", "상사_2"):
        a.client_save(ctx, n, {"client_type": "corporate"}, new=True)
    mine = _wehago_bytes("내가게")
    _put(ctx, "상사_2", data=mine)
    a.remove_client(ctx, "상사_2")
    it = next(x for x in a.trash_list(ctx)["items"] if x["kind"] == "수임처")
    assert it["name"] == "상사_2"
    a.trash_restore(ctx, it["id"])
    assert (base / "1_받은자료" / "상사_2" / "11월.xlsx").read_bytes() == mine
    assert not (base / "1_받은자료" / "상사" / "11월.xlsx").exists()


def test_restore_does_not_overwrite_info_entered_again(tmp_path):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {"client_type": "corporate"}, new=True)
    ci.save("가상상사", {"bizno": "2222222227", "tel": "02-111-1111"})
    a.remove_client(ctx, "가상상사")
    a.client_save(ctx, "가상상사", {"client_type": "corporate"}, new=True)
    ci.save("가상상사", {"bizno": "2222222227", "tel": "02-999-9999", "ceo_rrn": "9001011000000"})
    it = next(x for x in a.trash_list(ctx)["items"] if x["kind"] == "수임처")
    a.trash_restore(ctx, it["id"])
    now = ci.load_all()["가상상사"]
    assert now["tel"] == "02-999-9999" and now.get("ceo_rrn")


def test_existing_upload_folder_is_merged_not_left_behind(tmp_path):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {"client_type": "corporate"}, new=True)
    up = base / "4_업로드본" / "가상상사"
    up.mkdir(parents=True)
    (up / "x_upload.xls").write_bytes(b"old")
    a.remove_client(ctx, "가상상사")
    up.mkdir(parents=True)
    (up / "x_upload.xls").write_bytes(b"new")
    it = next(x for x in a.trash_list(ctx)["items"] if x["kind"] == "수임처")
    r = a.trash_restore(ctx, it["id"])
    assert "업로드본" in r["what"]
    assert (up / "x_upload.xls").read_bytes() == b"new" and (up / "x_upload (되살림).xls").read_bytes() == b"old"
    assert not [x for x in a.trash_list(ctx)["items"] if x["kind"] == "수임처"]


def test_requests_and_answers_come_back_to_their_places(tmp_path):
    import json
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {"client_type": "corporate"}, new=True)
    ask = base / "5_대행사조회" / "자료요청"
    (ask / "받은답").mkdir(parents=True)
    (ask / "자료요청_001_가상상사.xlsx").write_bytes(b"req")
    (ask / "받은답" / "답변.xlsx").write_bytes(b"ans")
    entry = {"client": "가상상사", "file": "답변.xlsx", "date": "2026-11-02", "amount": 1000}
    (base / "_내부" / "client_answers.json").write_text(json.dumps({"answers": [entry]}, ensure_ascii=False), encoding="utf-8")
    a.remove_client(ctx, "가상상사")
    assert not (ask / "받은답" / "답변.xlsx").exists() and a._load_answers(ctx) == []
    it = next(x for x in a.trash_list(ctx)["items"] if x["kind"] == "수임처")
    assert "자료요청" in it["parts"]
    a.trash_restore(ctx, it["id"])
    assert (ask / "받은답" / "답변.xlsx").read_bytes() == b"ans"
    assert (ask / "자료요청_001_가상상사.xlsx").read_bytes() == b"req"
    assert a._load_answers(ctx) == [entry]


def test_category_folders_cannot_be_restored_wholesale(tmp_path):
    ctx, base = _ctx(tmp_path)
    for c in ("가상상사", "나상사"):
        _put(ctx, c)
        a.remove_waiting(ctx, c, "11월.xlsx")
    for bad in ("받은자료", "받은자료/가상상사", "전표검토", "수임처/업로드본", "수임처묶음"):
        with pytest.raises(a.ActionError):
            a.trash_restore(ctx, bad)
    assert not (base / "1_받은자료" / "받은자료").exists()


def test_failed_restore_can_be_retried(tmp_path, monkeypatch):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상사", {"client_type": "corporate"}, new=True)
    _put(ctx, "가상상사")
    a.remove_client(ctx, "가상상사")
    it = next(x for x in a.trash_list(ctx)["items"] if x["kind"] == "수임처")
    real = a._move

    def locked(src, dest):
        raise a.ActionError("열려 있습니다")
    monkeypatch.setattr(a, "_move", locked)
    with pytest.raises(a.ActionError):
        a.trash_restore(ctx, it["id"])
    assert "가상상사" in {c["name"] for c in a.clients_overview(ctx)}      # 삭제 표시는 먼저 지웠다
    monkeypatch.setattr(a, "_move", real)
    a.trash_restore(ctx, it["id"])
    assert (base / "1_받은자료" / "가상상사" / "11월.xlsx").exists()
    assert not [x for x in a.trash_list(ctx)["items"] if x["kind"] == "수임처"]
