"""받은자료 폴더를 탐색기에서 지웠을 때 — 수임처 관리 목록 · 상세가 깨지지 않고 '폴더 없음'을 알린다. 합성 데이터만."""
import shutil

import pytest

from kafa import client_info as ci
from kafa.desk import Paths, prepare
from kafa.screen import actions as a
from kafa.screen.actions import ActionError
from kafa.screen.server import Ctx
from tests.test_desk import _todo, _xlsx


@pytest.fixture
def base(tmp_path):
    b = tmp_path / "kafa"
    Paths(b).ensure()
    _xlsx(b / "1_받은자료" / "고객A" / "3월.xlsx", [_todo()])
    return b


def test_detail_still_opens_when_folder_was_deleted_by_hand(base):
    prepare(base)                                                     # 전표 검토에 고객A 건이 있다
    shutil.rmtree(base / "1_받은자료" / "고객A")
    d = a.client_detail(Ctx(base=base), "고객A")
    assert d["folder_missing"] and d["files"] == [] and d["sheet"]["rows"] == 1
    assert d["info_fields"] and d["history"] is not None
    a.add_client_folder(Ctx(base=base), "고객A")                      # '폴더 다시 만들기'
    assert not a.client_detail(Ctx(base=base), "고객A")["folder_missing"]


def test_list_keeps_client_with_basic_info_and_marks_missing_folder(base):
    ci.save("고객B", {"bizno": "1234567891"})
    rows = {c["name"]: c for c in a.clients_overview(Ctx(base=base))}
    assert rows["고객A"]["folder"] is True
    assert rows["고객B"]["folder"] is False and rows["고객B"]["waiting"] == 0


def test_unknown_client_says_so_in_korean(base):
    with pytest.raises(ActionError) as e:
        a.client_detail(Ctx(base=base), "없는수임처")
    assert "없는수임처" in str(e.value) and "다시 골라" in str(e.value)


def _names(base):
    return {c["name"] for c in a.clients_overview(Ctx(base=base))}


def test_client_with_history_stays_in_list_but_removed_one_does_not_come_back(base):
    prepare(base)                                                     # 전표 검토에 고객A 건
    shutil.rmtree(base / "1_받은자료" / "고객A")                     # 손으로 지움 → 목록에 남고 '폴더 없음'
    rows = {c["name"]: c for c in a.clients_overview(Ctx(base=base))}
    assert rows["고객A"]["folder"] is False
    a.add_client_folder(Ctx(base=base), "고객A")
    a.remove_client(Ctx(base=base), "고객A")                          # 프로그램에서 삭제 → 휴지통
    assert "고객A" not in _names(base)
    shutil.rmtree(base / "_내부" / "휴지통")                          # 휴지통을 비워도(완전 삭제) 되살아나지 않는다
    assert "고객A" not in _names(base)
    with pytest.raises(ActionError):
        a.client_detail(Ctx(base=base), "고객A")


def test_same_name_made_again_clears_the_removed_mark(base):
    prepare(base)
    a.remove_client(Ctx(base=base), "고객A")
    assert "고객A" not in _names(base)
    a.add_client_folder(Ctx(base=base), "고객A")                      # 같은 이름으로 다시 만들었다
    assert "고객A" in _names(base)
    shutil.rmtree(base / "1_받은자료" / "고객A")                     # 그 뒤 폴더를 손으로 지워도 이력으로 남는다
    assert {c["name"]: c for c in a.clients_overview(Ctx(base=base))}["고객A"]["folder"] is False


def test_client_left_only_in_history_can_be_removed_from_list(base):
    prepare(base)
    shutil.rmtree(base / "1_받은자료" / "고객A")
    r = a.remove_client(Ctx(base=base), "고객A")
    assert r["removed"] == ["수임처 목록에서"] and "고객A" not in _names(base)
