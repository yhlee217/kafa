"""전체 시스템 세 번째 써 보기 — 중간(2026-12-23). 서버 쪽 고친 것만, 합성 값만."""
import json

import pytest

from kafa.desk import Paths
from kafa.screen import actions as a
from kafa.screen.server import Ctx


@pytest.fixture
def ctx(tmp_path):
    from kafa.screen.server import run_prepare
    from tests.test_desk import _todo, _xlsx
    base = tmp_path / "kafa"
    Paths(base).ensure()
    c = Ctx(base=base)
    for n in ("가상A", "가상B"):
        a.client_save(c, n, {}, new=True)
    _xlsx(base / "1_받은자료" / "가상A" / "3월.xlsx",
          [_todo(vendor="가상문구A", bizno="111-11-11119", 업태="도소매", 종목="문구", 일자="03-03", 합계=11000)])
    _xlsx(base / "1_받은자료" / "가상B" / "3월.xlsx",
          [_todo(vendor="가상공구B", bizno="222-22-22227", 업태="제조", 종목="공구", 일자="03-04", 합계=22000)])
    run_prepare(c)
    return c


def test_guessed_company_type_is_not_saved_as_a_choice(tmp_path):
    """이름으로 짐작한 회사구분은 기본 정보를 저장해도 짐작 그대로 — 사람이 고른 것만 저장(대변 인출금 ↔ 미지급비용이 갈린다)."""
    base = tmp_path / "kafa"
    Paths(base).ensure()
    c = Ctx(base=base)
    a.client_save(c, "가상상회", {}, new=True)
    form = a.client_info_form(c, "가상상회")
    assert form["type_by_name"] is True and form["client_type"] == "individual"
    a.client_info_save(c, "가상상회", None, {"tel": "02-123-4567"})          # 화면은 누르지 않았으면 회사구분을 보내지 않는다
    d = a.client_detail(c, "가상상회")
    assert d["type_by_name"] is True and d["surveyed"] is False
    a.client_info_save(c, "가상상회", "individual", {})                      # 직접 누르면 그 값으로 굳는다
    assert a.client_detail(c, "가상상회")["type_by_name"] is False


def test_question_count_leaves_out_rows_already_decided(ctx):
    """'AI에게 물을 것'은 담당자가 계정을 고른 건만 걸린 질문은 뺀다."""
    from kafa.desk import QUESTION_FILE
    from kafa.recommend.host_picks import KEY_DIR, QUESTION_ROWS
    paths = a._paths(ctx)
    qfile = paths.claude / QUESTION_FILE
    qfile.parent.mkdir(parents=True, exist_ok=True)
    qfile.write_text(json.dumps({"questions": [{"id": "q1"}, {"id": "q2"}, {"id": "q3"}]}), encoding="utf-8")
    rows = [{"file": "가상A/3월.xlsx", "row": 1, "chosen": "", "exclude": ""},
            {"file": "가상B/3월.xlsx", "row": 1, "chosen": "(판)소모품비", "exclude": ""}]
    side = paths.internal / KEY_DIR / QUESTION_ROWS
    side.parent.mkdir(parents=True, exist_ok=True)
    side.write_text(json.dumps({"q1": ["가상A/3월.xlsx#1"], "q2": ["가상B/3월.xlsx#1"]}), encoding="utf-8")
    assert a._question_count(qfile) == 3
    assert a._question_count(qfile, rows, paths.internal) == 2            # q2 는 이미 고름, q3 은 건 기록이 없어 센다


def test_prepare_keeps_question_rows_locally(ctx):
    """처리하기가 질문 id → 건 키를 이 PC 안(_ai 밖 _exam)에만 남긴다 — 질문 파일(보내는 것) · _ai 폴더(Cowork 연결)에는 넣지 않는다."""
    from kafa.desk import QUESTION_FILE
    from kafa.recommend.host_picks import KEY_DIR, QUESTION_ROWS, ai_dir
    paths = a._paths(ctx)
    side = paths.internal / KEY_DIR / QUESTION_ROWS
    assert side.exists() and not (ai_dir(paths.internal) / QUESTION_ROWS).exists()
    keys = json.loads(side.read_text(encoding="utf-8"))
    q = paths.claude / QUESTION_FILE
    if q.exists():
        sent = q.read_text(encoding="utf-8")
        assert "가상A/" not in sent and "가상B/" not in sent
        ids = {x["id"] for x in json.loads(sent)["questions"]}
        assert ids == set(keys)
        assert all(k.split("#")[0] in ("가상A/3월.xlsx", "가상B/3월.xlsx") for v in keys.values() for k in v)


def test_type_only_change_is_in_the_fix_list():
    """계정은 비었어도 유형을 바꿔 올린 줄(카과 → 일반)은 고칠 줄로 — '계정 없음'으로 빠지면 신고 금액 변경을 놓친다."""
    from kafa.wehago_compare import Line, compare
    before = [Line(idx=0, date="2026-11-03", vendor="가상정육", total=33000, acct="미추천", vtype="카과", kafa_acct=None, kafa_type="일반"),
              Line(idx=1, date="2026-11-04", vendor="가상문구", total=5000, acct="미추천", vtype="카과", kafa_acct=None, kafa_type="카과")]
    after = [Line(idx=0, date="2026-11-03", vendor="가상정육", total=33000, acct="미추천", vtype="카과"),
             Line(idx=1, date="2026-11-04", vendor="가상문구", total=5000, acct="미추천", vtype="카과")]
    r = compare(before, after)
    st = {x["idx"]: x for x in r.after}
    assert st[0]["state"] == "diff" and st[0]["diff"] == ["type"] and st[0]["kafa"] == ["", "일반"]
    assert st[1]["state"] == "no_kafa"


def test_merge_preview_names_the_changed_company_type(ctx):
    a.client_save(ctx, "가상B", {"client_type": "corporate"})
    ch = a.merge_preview(ctx, "가상B", "가상A")["changes"]
    # 다섯 번째 써 보기 뒤: 사람이 정한 값(가상B 법인)이 남는 이름의 짐작을 이기고, 바뀐 구분은 확인 안내와 함께 한 줄로
    assert any(x.startswith("구분: 개인 → 법인") and "기본 정보" in x for x in ch), ch
    a.client_save(ctx, "가상A", {"client_type": "corporate"})
    assert a.merge_preview(ctx, "가상B", "가상A")["changes"] == []


def test_new_client_past_months_are_not_counted_unfinished(tmp_path):
    """아무 기록이 없는 새 수임처는 이번 차례 달 앞의 신고 기간 달을 '확인 안 함'으로 — '덜 끝남'으로 세지 않는다."""
    base = tmp_path / "kafa"
    Paths(base).ensure()
    c = Ctx(base=base)
    a.client_save(c, "가상새곳", {"client_type": "individual"}, new=True)      # 개인 → 반기(여러 달)
    d = a.progress(c)
    me = next(x for x in d["clients"] if x["client"] == "가상새곳")
    months = (me["vat"] or {}).get("months") or []
    past = [m for m in months if m["period"] < d["current"]]
    assert past and {m["state"] for m in past} == {"skip"}
    assert all(m["state"] in ("none", "future") for m in months if m["period"] >= d["current"])


def test_restoring_a_client_sheet_with_nothing_left_keeps_the_trash_row(ctx):
    """다시 처리해 같은 건이 이미 있으면 '0건 되살림' 대신 알리고 휴지통 줄을 남긴다. 휴지통 줄에 건수 · 달."""
    from kafa.screen.server import run_prepare
    a.discard_sheet(ctx, "가상A")
    item = next(i for i in a.trash_list(ctx)["items"] if "삭제전" in i.get("name", ""))
    assert item["rows"] == 1 and item["months"]
    run_prepare(ctx)                                                         # 다시 처리 — 같은 건이 다시 생긴다
    with pytest.raises(a.ActionError, match="되살릴 건이 없습니다"):
        a.trash_restore(ctx, item["id"])
    assert any(i["id"] == item["id"] for i in a.trash_list(ctx)["items"])


def test_chart_preview_shows_a_code_that_moved(tmp_path):
    """같은 이름 계정의 코드가 다른 줄(잡비 848 → 856)을 미리보기 · 상세 표에 — 말없이 사라졌다. 미리보기와 칩의 '수임처 표에 없음'은 같은 셈."""
    import base64
    import io

    from tests.test_client_accounts import _smarta
    base = tmp_path / "kafa"
    Paths(base).ensure()
    c = Ctx(base=base)
    a.add_client_folder(c, "고객Q")
    buf = io.BytesIO()
    _smarta(buf, [[101, "현금", "일반", "사용", "차변", 101], [856, "잡    비", "일반", "사용", "차변", 856]])
    data = base64.b64encode(buf.getvalue()).decode()
    pv = a.client_accounts_preview(c, "고객Q", "추출.xlsx", data)
    assert pv["moved_n"] == 1 and pv["moved"][0]["base"] == 848 and pv["moved"][0]["code"] == 856
    a.client_accounts_import(c, "고객Q", "추출.xlsx", data)
    rows = a.account_chart(c, "고객Q")["rows"]
    hit = next(r for r in rows if r["code"] == 856)
    assert hit["source"] == "코드가 다름" and hit["base_code"] == 848
    assert sum(1 for r in rows if r["source"] == "수임처 표에 없음") == pv["gone_n"]


def test_withdrawal_is_nondeductible_and_not_hinted():
    """인출금 · 가수금을 고르면 불공제(유형 '일반') — 카과 그대로 올라가 매입세액공제되지 않게(검토 후속)."""
    from kafa.config_loader import load_rules
    by = (load_rules(None).get("non_deductible") or {}).get("by_account") or {}
    assert by.get("인출금") == "불공제" and by.get("가수금") == "불공제"


def test_ceo_name_inside_vendor_name_masks_the_whole_vendor():
    """대표 이름이 든 상호('홍길동정밀')는 상호째 가린다 — '(대표)정밀'로 나머지가 새지 않게(검토 후속)."""
    from kafa.recommend.host_picks import clean_note
    out = clean_note("홍길동정밀 외주비는 외주가공비, 홍길동 개인 지출은 인출금", "가상상사",
                     names={"홍길동정밀"}, people={"홍길동": "(대표)"})
    assert "정밀" not in out and "홍길동" not in out and "(대표) 개인" in out


def test_basics_reimport_with_leading_zero_is_not_counted_as_changed():
    from kafa import client_basics as cb
    cb.upsert("가상가", "일반", [{"code": "101", "name": "에이"}])
    r = cb.upsert("가상가", "일반", [{"code": "00101", "name": "에이"}])
    assert r["updated"] == 0 and r["added"] == 0
