"""전체 시스템 여덟 번째 써 보기 — 낮음 고침(2026-12-26). 합성 값만."""
from decimal import Decimal
from types import SimpleNamespace

import openpyxl
import pytest

from kafa.desk import Paths
from kafa.screen import actions as a
from kafa.screen.server import Ctx, run_prepare, sheet_state

_COLS = ["연도", "일자", "Code", "거래처", "구분", "품명", "공급가액", "세액", "비과세",
         "합계", "국세청", "업태", "종목", "유형", "차변계정", "대변계정", "관리",
         "전표상태", "사업자등록번호"]


def _xlsx(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(_COLS)
    for r in rows:
        ws.append(r)
    wb.save(path)


def _todo(vendor, bizno, 일자, 합계):
    return ["2026", 일자, "A", vendor, "법인", "", 합계 - 합계 // 11, 합계 // 11, 0, 합계,
            "공제", "제조", "인쇄", "카과", "", "", "", "미추천", bizno]


def _ctx(tmp_path):
    base = tmp_path / "kafa"
    Paths(base).ensure()
    return Ctx(base=base), base


@pytest.fixture
def nov(monkeypatch):
    from kafa import progress as pg
    monkeypatch.setattr(pg, "default_period", lambda today=None: "2026-11")


# ── 검토 리포트: 제목 '검토할 것' · 정한 계정은 '확정함' · 자동처리율은 아래로 ──

def _row(status="", verdict=None):
    from kafa.rules.models import ClassifiedRow, Deduct, InputRow, Verdict
    src = InputRow(연도="2026", 일자="11-15", 거래처="가상문구", 사업자등록번호="111-11-11111", 품명="x",
                   공급가액=Decimal("10000"), 세액=Decimal("1000"), 합계=Decimal("11000"), 유형="카과", 전표상태=status)
    return ClassifiedRow(유형코드=57, 차변계정코드=830, 대변계정코드=338, 공제여부=Deduct.DEDUCTIBLE, source=src,
                         판정유형=verdict or Verdict.RECOMMENDED, 판정근거=["VAT-001"])


def test_review_report_title_confirmed_found_and_rate_at_bottom():
    from kafa.config_loader import status_settings
    from kafa.report.review import build_review, render_report
    desk = status_settings()[1]
    found = _row(desk)
    found.needs_review = True
    found.review_reasons = ["찾은 가게: 합성가게 · 토너"]
    other = _row("")
    other.needs_review = True
    other.review_reasons = ["확인 필요"]
    txt = render_report(build_review([found, other]))
    assert "검토할 것 (2)" in txt or "검토할 것(2)" in txt
    assert "계정 없음 · 검토" not in txt
    assert "찾은 가게: 합성가게 · 토너 — 확정함(차변 830)" in txt
    assert "확인 필요 — 확정함" not in txt                              # 담당자가 정하지 않은 건은 그대로
    head = txt.split("\n\n")[0]
    assert "자동처리율" not in head and txt.rstrip().splitlines()[-1].startswith("참고 — 자동처리율")


# ── 홈: 다른 달 전표 검토 · 쓰기 전 달은 '더 앞 달' ──

def test_progress_lists_other_month_review_and_older_months(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    a.add_client_folder(ctx, "가상상사")
    _xlsx(base / "1_받은자료" / "가상상사" / "11월.xlsx", [_todo("가상문구", "222-22-22227", "11-01", 33000)])
    _xlsx(base / "1_받은자료" / "가상상사" / "12월.xlsx", [_todo("가상정육", "333-33-33336", "12-03", 55000),
                                                       _todo("가상약국", "333-33-33336", "12-05", 5500)])
    run_prepare(ctx)
    d = a.progress(ctx)
    other = [x for x in d["other_months"] if x["client"] == "가상상사"]
    assert other and other[0]["period"] == "2026-12" and other[0]["rows"] == 2
    assert not set(d["older"]) & set(d["periods"])                        # 같은 달이 두 목록에 없다


# ── 업로드본 확인 창: 대행사 건은 다음 달에 자동으로 쓰지 않는다(agent 표시) ──

def test_sheet_rows_mark_payment_agent_rows(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    a.add_client_folder(ctx, "가상상사")
    _xlsx(base / "1_받은자료" / "가상상사" / "11월.xlsx", [_todo("가상문구", "222-22-22227", "11-01", 33000),
                                                       _todo("토스페이먼츠", "444-44-44444", "11-02", 44000)])
    run_prepare(ctx)
    rows = {r["vendor"]: r for r in sheet_state(ctx)["rows"]}
    assert rows["토스페이먼츠"].get("agent") or rows["토스페이먼츠"].get("seller_unknown")
    assert not rows["가상문구"].get("agent")


# ── 대행사 조회: 결과 엑셀 '카드' 칸 · 띠의 [그 건 보기] 키 ──

def test_result_excel_fills_registered_card_masked(tmp_path):
    from kafa.lookup.pg_file import _card_for, write_results
    t = SimpleNamespace(key="파일:x#2", row=2, date="2026-11-02", amount=44000, vendor="토스페이먼츠", site="토스페이먼츠",
                        client="가상상사", card_hint="", approval="")
    one = {"가상상사": ["1234-56**-****-3456"]}
    assert _card_for(t, one) == "1234-56**-****-3456"
    two = {"가상상사": ["1234-56**-****-3456", "9876-54**-****-1111"]}
    assert _card_for(t, two) == ""                                         # 여럿인데 끝자리를 모르면 비운다
    assert _card_for(SimpleNamespace(**{**vars(t), "card_hint": "****1111"}), two) == "9876-54**-****-1111"
    out = write_results(tmp_path, "x.xlsx", [t], {}, {}, one)
    ws = openpyxl.load_workbook(out).active
    head = [c.value for c in ws[1]]
    assert ws.cell(2, head.index("카드") + 1).value == "1234-****-****-3456"         # 엑셀에는 늘 앞 4 · 뒤 4자리만(검토 뒤 고침)


def test_manual_counts_carry_first_row_key():
    ctx = SimpleNamespace(config_dir=None)
    rows = [{"vendor": "엔에이치엔케이씨피", "client": "가상상사", "total": "33000", "key": "f#2"},
            {"vendor": "엔에이치엔케이씨피", "client": "가상상사", "total": "11000", "key": "f#3"}]
    got = a.pg_manual_counts(ctx, rows)
    if got:                                                                # KCP 가 '직접 찾을 곳'으로 설정돼 있을 때
        assert got[0]["keys"] == {"가상상사": "f#2"}


# ── 수임처: 합치기 되살림 알림 · 휴지통 종류 · 조사 ──

def test_ro_particle():
    assert a._ro("푸른상사") == "로" and a._ro("서울") == "로" and a._ro("가나상점") == "으로"


def test_account_import_preview_names_unused_rows(tmp_path):
    from kafa.io_wehago.account_sheet import parse_chart
    p = tmp_path / "계정.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["코드", "계정과목명", "사용여부", "차대구분"])
    ws.append([830, "소모품비", "사용", "차변"])
    ws.append([811, "복리후생비", "사용", "차변"])
    ws.append([899, "잡비", "미사용", "차변"])
    wb.save(p)
    chart = parse_chart(p)
    assert 899 not in chart["accounts"] and chart["unused"] == [{"code": 899, "name": "잡비"}]


# ── AI 키 시험: 까닭 갈래 ──

def test_key_test_reports_why(monkeypatch):
    import anthropic
    import httpx2 as httpx

    from kafa.recommend import claude_auto as ca

    def _err(cls, code, msg="x"):
        req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
        return cls(msg, response=httpx.Response(code, request=req), body=None)

    class Fake:
        def __init__(self, e):
            self.messages = SimpleNamespace(create=lambda **k: (_ for _ in ()).throw(e))

    for cls, code, why in ((anthropic.AuthenticationError, 401, "key"), (anthropic.PermissionDeniedError, 403, "permission"),
                           (anthropic.RateLimitError, 429, "busy"), (anthropic.InternalServerError, 500, "server")):
        with pytest.raises(ca.ClaudeKeyError) as got:
            ca.test_key(client=Fake(_err(cls, code)))
        assert got.value.why == why, cls
    with pytest.raises(ca.ClaudeKeyError) as got:
        ca.test_key(client=Fake(_err(anthropic.BadRequestError, 400, "Your credit balance is too low")))
    assert got.value.why == "permission"


def test_key_test_error_carries_why_to_the_screen(tmp_path):
    import anthropic
    import httpx2 as httpx

    from kafa.screen.server import _fail
    ctx, _ = _ctx(tmp_path)
    req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    e = anthropic.PermissionDeniedError("x", response=httpx.Response(403, request=req), body=None)
    ctx.claude_client = SimpleNamespace(messages=SimpleNamespace(create=lambda **k: (_ for _ in ()).throw(e)))
    with pytest.raises(a.ActionError) as got:
        a.claude_key_test(ctx)
    out = _fail(ctx, got.value)
    assert out["why"] == "permission" and "권한 · 결제" in out["error"]


# ── 받은 답: 바뀐 답 줄의 날짜 모양 ──

def test_kr_day_shape_used_for_changed_answer():
    from kafa.progress import kr_day
    assert kr_day("2026-12-05", today=__import__("datetime").date(2026, 12, 27)) == "12월 5일(토)"


# ── 휴지통: 넣은 파일 줄은 파일에서 읽은 달 ──

def test_trash_file_row_has_data_month(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    a.add_client_folder(ctx, "가상상사")
    _xlsx(base / "1_받은자료" / "가상상사" / "아무이름.xlsx", [_todo("가상문구", "222-22-22227", "11-01", 33000)])
    a.remove_waiting(ctx, "가상상사", "아무이름.xlsx")
    items = [it for it in a.trash_list(ctx)["items"] if it.get("sub") == "받은자료"]
    assert items and items[0].get("data_month") == "2026-11"


def test_restore_file_says_what_and_contents(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    a.add_client_folder(ctx, "가상상사")
    _xlsx(base / "1_받은자료" / "가상상사" / "11월.xlsx", [_todo("가상문구", "222-22-22227", "11-01", 33000)])
    run_prepare(ctx)
    a.remove_waiting(ctx, "가상상사", "11월.xlsx")
    it = next(x for x in a.trash_list(ctx)["items"] if x.get("sub") == "받은자료")
    r = a.trash_restore(ctx, it["id"])
    assert r["say"].startswith("가상상사 11월.xlsx를 되살렸습니다") and "전표 검토 1건 함께" in r["say"]


# ── 화면 기록: 합치기 · 가져오기 되돌리기 · 업로드본 되돌리기 · 같은 줄은 한 번 ──

class _Conv:
    def __init__(self):
        self.turns, self.proposals, self.held = [], {}, []

    def hold(self, who):
        self.held.append(who)


def test_screen_notes_for_merge_import_undo_and_upload_undo(tmp_path):
    from kafa.screen.server import _screen_note
    ctx, _ = _ctx(tmp_path)
    ctx.assistant = _Conv()
    _screen_note(ctx, "/api/client-merge", {"drop": "가상상점", "keep": "푸른상사"}, {"ok": True, "drop": "가상상점", "keep": "푸른상사"})
    _screen_note(ctx, "/api/import-undo", {}, {"ok": True, "removed": 2, "added": ["가상하나", "가상둘"]})
    _screen_note(ctx, "/api/undo-upload", {"client": "가상상사", "period": "2026-11"}, {"ok": True})
    _screen_note(ctx, "/api/undo-upload", {"client": "가상상사", "period": "2026-11"}, {"ok": True})
    texts = [t["text"] for t in ctx.assistant.turns]
    assert texts[0] == "담당자가 가상상점을 푸른상사로 합쳤습니다"
    assert "새로 더했던 2곳을 휴지통으로" in texts[1]
    assert texts[2].startswith("담당자가 가상상사 2026년 11월분 업로드본을 되돌렸습니다") and len(texts) == 3
    assert {"가상상점", "푸른상사", "가상하나", "가상둘", "가상상사"} <= set(ctx.assistant.held)


def test_group_corp_flag(tmp_path):
    ctx, _ = _ctx(tmp_path)
    for n in ("가상하나", "가상둘"):
        a.add_client_folder(ctx, n)
    rows = a.clients_overview(ctx)
    assert all("group_corp" in c for c in rows)


def test_masked_cards_reads_only_masked(monkeypatch):
    from kafa.lookup import cards
    monkeypatch.setattr(cards, "load_cards", lambda: {"가상상사": [{"number": "1234567812343456"}]})
    got = a._masked_cards()
    assert got == {"가상상사": ["1234-****-****-3456"]}
    assert "5678" not in str(got)


def test_merge_restore_names_only_moved_things_with_right_particle(tmp_path, nov):
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상점", {"client_type": "individual", "has_employees": False}, new=True)
    a.client_save(ctx, "푸른상사", {"client_type": "individual", "has_employees": False}, new=True)
    _xlsx(base / "1_받은자료" / "가상상점" / "11월.xlsx", [_todo("가상문구", "222-22-22227", "11-01", 33000)])
    a.merge_clients(ctx, "가상상점", "푸른상사", type_ok=True)
    group = next(x for x in a.trash_list(ctx)["items"] if x["sub"] == "수임처묶음")
    assert group.get("kind_label") == "합침(푸른상사로)" and group["kind"] == "수임처"
    back = a.trash_restore(ctx, group["id"])
    note = back.get("note", "")
    assert "합칠 때 푸른상사로 옮긴 넣은 파일 1개는 푸른상사에 그대로 둡니다." in note
    assert "(으)로" not in note and "처리 이력" not in note and "카드" not in note
    assert (base / "1_받은자료" / "가상상점").is_dir()                       # 빈 폴더 — '폴더 없음' 꼬리표가 붙지 않게
    assert next(c for c in a.clients_overview(ctx) if c["name"] == "가상상점")["folder"]


# ── 검토 뒤 고침(2026-12-27) ──

def test_masked_cards_masks_partly_masked_numbers(monkeypatch):
    """일부만 가린 번호('1234567890**3456' · '123456******7890' · 줄표)도 앞 4 · 뒤 4자리만 남긴다."""
    from kafa.lookup import cards
    monkeypatch.setattr(cards, "load_cards", lambda: {"가상상사": [{"number": "1234567890**3456"}, {"number": "123456******7890"},
                                                               {"number": "1234-56**-****-3456"}, {"number": ""}]})
    got = a._masked_cards()
    assert got == {"가상상사": ["1234-****-****-3456", "1234-****-****-7890", "1234-****-****-3456"]}


def test_result_excel_card_column_never_shows_more_than_eight_digits(tmp_path):
    import re

    from kafa.lookup.pg_file import write_results
    t = SimpleNamespace(key="파일:x#2", row=2, date="2026-11-02", amount=44000, vendor="토스페이먼츠", site="토스페이먼츠",
                        client="가상상사", card_hint="", approval="")
    t2 = SimpleNamespace(**{**vars(t), "key": "파일:x#3", "row": 3, "client": "가상둘"})
    out = write_results(tmp_path, "x.xlsx", [t, t2], {}, {"파일:x#3": {"card": "1234567890123456", "status": "찾음"}},
                        {"가상상사": ["1234567890**3456"]})
    ws = openpyxl.load_workbook(out).active
    i = [c.value for c in ws[1]].index("카드")
    cells = [str(r[i].value or "") for r in ws.iter_rows(min_row=2)]
    assert cells == ["1234-****-****-3456", "1234-****-****-3456"]
    assert all(len(re.sub(r"\D", "", c)) <= 8 for c in cells)


def test_rate_limit_is_busy_and_not_stored_as_bad_key(monkeypatch, tmp_path):
    import anthropic
    import httpx2 as httpx

    from kafa.screen.server import _fail
    ctx, _ = _ctx(tmp_path)
    req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    e = anthropic.RateLimitError("x", response=httpx.Response(429, request=req), body=None)
    ctx.claude_client = SimpleNamespace(messages=SimpleNamespace(create=lambda **k: (_ for _ in ()).throw(e)))
    with pytest.raises(a.ActionError) as got:
        a.claude_key_test(ctx)
    out = _fail(ctx, got.value)
    assert out["why"] == "busy" and "잠시 뒤 다시 해 보세요" in out["error"] and "키" not in out["error"]
    assert "busy" not in a.KEY_BAD_WHY


def test_key_save_returns_test_result_with_why(monkeypatch, tmp_path):
    """키 등록도 [연결 시험]과 같은 갈래(why)를 준다 — 결제 · 권한 문제는 permission, 한도는 busy(키가 틀림으로 남기지 않음)."""
    import anthropic
    import httpx2 as httpx

    from kafa.recommend import claude_auto as ca
    monkeypatch.setenv("KAFA_CLIENTS", str(tmp_path / "home" / "c.yaml"))
    ctx, _ = _ctx(tmp_path)
    req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    key = "sk-ant-" + "a" * 60
    for cls, code, why, ok in ((anthropic.PermissionDeniedError, 403, "permission", False),
                               (anthropic.RateLimitError, 429, "busy", None)):
        e = cls("x", response=httpx.Response(code, request=req), body=None)
        ctx.claude_client = SimpleNamespace(messages=SimpleNamespace(create=lambda e=e, **k: (_ for _ in ()).throw(e)))
        r = a.claude_key_save(ctx, key, test=True)
        assert r["tested"]["why"] == why and r["tested"]["ok"] is ok, why
    # 틀린 키(401)는 저장하지 않고 막는다(열 번째 써 보기 중간 — tests/test_walk10_mid.py)
    e = anthropic.AuthenticationError("x", response=httpx.Response(401, request=req), body=None)
    ctx.claude_client = SimpleNamespace(messages=SimpleNamespace(create=lambda **k: (_ for _ in ()).throw(e)))
    with pytest.raises(a.ActionError) as got:
        a.claude_key_save(ctx, key, test=True)
    assert got.value.why == "key"
    ctx.claude_client = SimpleNamespace(messages=SimpleNamespace(create=lambda **k: SimpleNamespace(model="m")))
    assert a.claude_key_save(ctx, key, test=True)["tested"] == {"ok": True, "model": "m"}
    with pytest.raises(a.ActionError) as got:
        a.claude_key_save(ctx, "nope", test=True)
    assert got.value.why == "key"
    ca.remove_key()


def test_screen_note_repeats_kept_unless_immediate_double(tmp_path, monkeypatch):
    """같은 '직접 하신 일'도 사이에 다른 말이 있거나 몇 초 지나면 남긴다 — 바로 앞 줄과 같고 몇 초 안일 때만 한 번."""
    from kafa.screen import server
    ctx, _ = _ctx(tmp_path)
    ctx.assistant = _Conv()
    body, ok = {"client": "가상상사", "period": "2026-11"}, {"ok": True}
    now = [1000.0]
    monkeypatch.setattr(server.time, "time", lambda: now[0])
    server._screen_note(ctx, "/api/undo-upload", body, ok)
    server._screen_note(ctx, "/api/undo-upload", body, ok)            # 한 번 누른 것이 두 번 옴
    assert len(ctx.assistant.turns) == 1
    ctx.assistant.turns.append({"role": "user", "text": "다시 만들었어요"})
    server._screen_note(ctx, "/api/undo-upload", body, ok)            # 사이에 다른 말 — 정말 다시 한 일
    assert len(ctx.assistant.turns) == 3
    now[0] += 60
    server._screen_note(ctx, "/api/undo-upload", body, ok)            # 바로 앞 줄과 같아도 한참 뒤 — 남긴다
    assert len(ctx.assistant.turns) == 4


def test_merge_undo_counts_only_inbox_and_upload_files(tmp_path, nov):
    """되살릴 때 '옮긴 넣은 파일 · 업로드본'은 받은자료 엑셀과 업로드본만 센다(내부 기록 · dup.json · 중간 파일 빼고)."""
    ctx, base = _ctx(tmp_path)
    a.client_save(ctx, "가상상점", {"client_type": "individual", "has_employees": False}, new=True)
    a.client_save(ctx, "푸른상사", {"client_type": "individual", "has_employees": False}, new=True)
    _xlsx(base / "1_받은자료" / "가상상점" / "11월.xlsx", [_todo("가상문구", "222-22-22227", "11-01", 33000)])
    paths = Paths(base)
    (paths.internal / "가상상점" / "_state").mkdir(parents=True)
    (paths.internal / "가상상점" / "_state" / "upload_marks.json").write_text("{}", encoding="utf-8")
    (paths.internal / "가상상점" / "dup.json").write_text("[]", encoding="utf-8")
    (paths.internal / "가상상점" / "중간.csv").write_text("x", encoding="utf-8")
    up = paths.uploads / "가상상점" / "2026-11"
    up.mkdir(parents=True)
    (up / "가상상점_upload.xls").write_bytes(b"x")
    (up / "가상상점_review.txt").write_text("x", encoding="utf-8")
    r = a.merge_clients(ctx, "가상상점", "푸른상사", type_ok=True)
    assert r["inbox_files"] == 1 and r["upload_files"] == 1
    group = next(x for x in a.trash_list(ctx)["items"] if x["sub"] == "수임처묶음")
    note = a.trash_restore(ctx, group["id"]).get("note", "")
    # 업로드본은 되살린 곳으로 돌려보낸다(열 번째 써 보기 높음) — 남는 것은 넣은 파일뿐
    assert "합칠 때 푸른상사로 옮긴 넣은 파일 1개는 푸른상사에 그대로 둡니다." in note
    assert (up / "가상상점_upload.xls").exists() and (up / "가상상점_review.txt").exists()
