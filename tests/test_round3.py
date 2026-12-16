"""사용성 점검 3차(H6~H9 + 해지 일자 · 다른 달 파일) — 합성 자료만."""
import pytest

from kafa import client_info as ci
from kafa.desk import Paths, prepare
from kafa.screen import actions as a
from kafa.screen.server import Ctx
from tests.test_desk import _todo, _xlsx


@pytest.fixture
def ctx(tmp_path):
    b = tmp_path / "kafa"
    Paths(b).ensure()
    return Ctx(base=b)


def test_close_date_with_dots_is_understood():
    assert ci._date("2026.8.20") == ("2026-08-20", "")
    assert ci._date("2025. 12. 20.") == ("2025-12-20", "")
    assert ci._date("2026/1/5") == ("2026-01-05", "")
    assert ci._date("20260131") == ("2026-01-31", "")
    assert ci._date("어제")[1]                                            # 모르는 것은 알린다


def test_names_with_folder_characters_are_refused_and_split_ones_offer_merge(ctx):
    with pytest.raises(a.ActionError, match="가상_치킨"):
        a.client_save(ctx, "가상/치킨", {}, new=True)                    # H9 — 목록 이름과 폴더 이름이 갈라지지 않게
    a.client_save(ctx, "가상_치킨", {}, new=True)
    with pytest.raises(a.ActionError, match="쓸 수 없습니다"):
        a.rename_client(ctx, "가상_치킨", "가상:치킨")
    # 이미 갈라진 것(예전에 만들어진 '가상/치킨' 속성) — 같은 수임처로 알리고 한 폴더로 합친다
    from kafa.clients_cli import _save
    out, defaults, profiles = a._client_store()
    profiles["가상/치킨"] = {"client_type": "individual"}
    _save(out, profiles, defaults)
    assert {"keep": "가상_치킨", "drop": "가상/치킨"} in a.duplicate_clients(ctx)
    (ctx.base / "1_받은자료" / "가상_치킨" / "11월.xlsx").write_bytes(b"x")
    r = a.merge_clients(ctx, "가상/치킨", "가상_치킨")
    assert r["ok"] and (ctx.base / "1_받은자료" / "가상_치킨" / "11월.xlsx").exists()   # 같은 폴더 — 옮기지 않는다
    assert "가상/치킨" not in [c["name"] for c in a.clients_overview(ctx)]


def test_adding_an_account_over_an_existing_code_asks_first(ctx):
    a.client_save(ctx, "가나상사", {}, new=True)
    r = a.client_accounts_add(ctx, "가나상사", "촬영비", "811")         # 811 = (판)복리후생비 — H7
    assert r["ok"] is False and r["exists"]["code"] == 811 and "복리후생비" in r["exists"]["name"]
    from kafa import client_accounts
    assert not (client_accounts.load("가나상사") or {}).get("custom")      # 아직 저장하지 않았다
    r = a.client_accounts_add(ctx, "가나상사", "촬영비", "811", force=True)
    assert r["ok"] and r["code"] == 811
    with pytest.raises(a.ActionError, match="대변 쪽"):
        a.client_accounts_add(ctx, "가나상사", "외상", "262", force=True)   # 미지급비용 — 비용 계정으로 쓰지 않는다
    assert a.client_accounts_add(ctx, "가나상사", "촬영비2", "806")["ok"]   # 없는 코드는 바로


def test_new_client_without_type_follows_the_name(ctx):
    from kafa.config_loader import client_profile, load_clients
    a.client_save(ctx, "(주)가상상사", {"has_employees": True}, new=True)   # 화면이 개인/법인을 보내지 않으면(H8)
    load_clients.cache_clear()
    assert client_profile("(주)가상상사").get("client_type") == "corporate"


def test_waiting_files_count_in_their_own_month_and_last_month_is_reminded(ctx, monkeypatch):
    """11월 파일을 처리해 전표 검토에 있는데 달이 12월로 넘어가면 — 12월 '처리 전'으로 세지 않고, 홈에 '11월이 덜 끝남'(H6).
    12월 거래 파일은 12월로만 센다."""
    from kafa import progress as pg
    b = ctx.base
    _xlsx(b / "1_받은자료" / "고객A" / "11월.xlsx", [_todo(일자="11-03"), _todo(vendor="라마바약국", bizno="333-33-33336", 일자="11-20")])
    prepare(b)
    _xlsx(b / "1_받은자료" / "고객A" / "12월.xlsx", [_todo(vendor="겨울문구", bizno="444-44-44445", 일자="12-02")])
    monkeypatch.setattr(pg, "default_period", lambda today=None: "2026-12")
    dec = a.progress(ctx, "2026-12")
    me = next(c for c in dec["clients"] if c["client"] == "고객A")
    assert me["waiting"] == 1 and me["stage"] == "received"            # 12월 파일 하나만(처리한 11월 파일은 빼고)
    assert {"period": "2026-11", "clients": ["고객A"]} in dec["behind"]
    nov = a.progress(ctx, "2026-11")
    me = next(c for c in nov["clients"] if c["client"] == "고객A")
    assert me["stage"] == "review" and me["waiting"] == 0
    files = {f["name"]: f for f in a.client_detail(ctx, "고객A")["files"]}
    assert files["11월.xlsx"]["processed"] and files["11월.xlsx"]["month"] == "2026-11"
    assert not files["12월.xlsx"]["processed"] and files["12월.xlsx"]["month"] == "2026-12"
    assert (b / "_내부" / "file_months.json").exists()                  # 한 번 읽은 달은 기억(진행표가 느려지지 않게)
