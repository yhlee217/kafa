"""2026-12-15 설계 점검 반영 — 추천 관문 · 보내기 전 가림 · 안전장치 순서. 합성 데이터만."""
import ast
import json
import sqlite3
from pathlib import Path

import pytest

from kafa.desk import Paths, finish, prepare
from kafa.recommend import host_picks as hp
from kafa.recommend.claude_auto import outgoing
from kafa.recommend.features import make_features
from kafa.recommend.recommender import PickRecommender, Recommendation
from kafa.rules.models import InputRow
from kafa.security import has_number_run, mask_names, mask_numbers
from tests.test_desk import _done, _set, _sheet, _todo, _xlsx

# ── 보내기 전 가림 ──


@pytest.mark.parametrize("text,want", [
    ("사업자 123-45-67890", "사업자 #"),
    ("카드 1234-****-****-5678", "카드 #"),
    ("****-****-****-5678", "#"),
    ("연락 010.1234.5678", "연락 #"),
    ("123/45/67890", "#"),
    ("900101-1******", "#"),
    ("주문 1234-5678-9012", "주문 #"),
    ("A4 용지 500매", "A4 용지 500매"),             # 짧은 숫자(수량)는 남는다
    ("5만원 50,000원 이하는 소모품", "5만원 50,000원 이하는 소모품"),   # 금액(쉼표)은 남는다
    ("주문 12345", "주문 12345"),
])
def test_number_runs_are_masked(text, want):
    assert mask_numbers(text) == want
    assert not has_number_run(mask_numbers(text))


def test_known_names_are_masked_with_and_without_corp_marks():
    t = mask_names("(주)합성상사 건은 소모품, 합성상사 외 다른가게도", ["(주)합성상사", "다른가게", "가"])
    assert "합성상사" not in t and "다른가게" not in t and t.count("(상호)") == 3


def test_industry_fields_lose_number_runs():
    f = make_features(업태="소매 010-1234-5678", 종목="편의점", 품명="", 유형="카과")
    assert "010" not in f["업태"] and f["종목"] == "편의점"


def test_question_text_hides_other_vendor_names_but_keeps_the_id():
    """보내는 글에서는 이 파일의 다른 거래처 이름도 가리지만, 질문 id(서명)는 가리기 전 특징 그대로 — 적용 때 같은 키."""
    from kafa.rules.models import ClassifiedRow, Verdict
    a = InputRow(거래처="합성가게", 업태="소매", 종목="잡화", 품명="합성문구 볼펜", 유형="카과", raw_index=1)
    b = InputRow(거래처="합성문구", 업태="소매", 종목="문구", 품명="", 유형="카과", raw_index=2)
    rows = [ClassifiedRow(source=r, 판정유형=Verdict.UNRESOLVED) for r in (a, b)]
    qs = hp.QuestionSet()
    qs.add(rows, {})
    q = next(q for q in qs.questions.values() if "볼펜" in q["품명"])
    assert "합성문구" not in q["품명"] and "(상호)" in q["품명"]
    feats, _ = hp.question_features(a)
    assert q["id"] == hp.pick_signature(feats)


def test_note_hides_vendor_and_other_client_names():
    t = hp.clean_note("가나상사는 합성문구 건을 소모품으로, 다른수임처와 같게. 카드 1234-****-****-5678",
                      "가나상사", names={"합성문구", "다른수임처", "가나상사"})
    assert t.startswith("이 수임처는") and "합성문구" not in t and "다른수임처" not in t and "5678" not in t


def test_outgoing_sends_only_listed_fields_and_masks_again():
    qs = [{"id": "q1", "업태": "제조", "종목": "인쇄", "품명": "명함 123-45-67890", "유형": "카과",
           "rows": 3, "거래처": "새면안되는가게", "note": "카드 1234-****-****-5678"}]
    accs = [{"code": 811, "name": "(판)복리후생비", "used": 2, "비고": "x"}]
    body = json.dumps(outgoing(accs, qs), ensure_ascii=False)
    assert "새면안되는가게" not in body and "rows" not in body and "비고" not in body
    assert "67890" not in body and "5678" not in body
    assert outgoing(accs, qs)["questions"][0]["품명"] == "명함 #"


def test_mcp_analyze_skips_agents_and_masks(tmp_path):
    from kafa.service import analyze
    p = tmp_path / "in.xlsx"
    agent = ["2026", "03-02", "A", "토스페이먼츠", "법인", "", 1000, 100, 0, 1100, "공제",
             "서비스", "전자지급결제대행", "카과", "", "", "", "미추천", "444-44-44440"]
    _xlsx(p, [_todo(vendor="합성인쇄", 업태="제조 02-123-4567", 종목="인쇄"), agent])
    got = analyze(p)
    assert got["ok"] and len(got["needs_account"]) == 1
    blob = json.dumps(got, ensure_ascii=False)
    assert "토스페이먼츠" not in blob and "4567" not in blob


# ── 추천 관문 ──

class _Seed:
    def recommend_for(self, row):
        return Recommendation(None, 0.0, "근거 없음", resolved=False)


def _row(**kw):
    base = dict(연도="2026", 일자="03-01", 거래처="합성가게", 업태="제조", 종목="인쇄", 품명="", 유형="카과", raw_index=5)
    base.update(kw)
    return InputRow(**base)


def test_host_model_picks_get_the_same_floor_cap_and_agent_rule():
    code = next(iter(hp.account_names()))
    allowed = {code}
    no_conf = PickRecommender({5: {"account_code": code}}, allowed, _Seed()).recommend_for(_row())
    assert no_conf.resolved and no_conf.confidence == 0.6          # 확신을 안 적으면 0.6(질문지 답과 같다)
    high = PickRecommender({5: {"account_code": code, "confidence": 0.99}}, allowed, _Seed()).recommend_for(_row())
    assert high.resolved and high.confidence == 0.7                # 상한 — 0.85 를 넘어 대행사 검토가 풀리지 않게
    low = PickRecommender({5: {"account_code": code, "confidence": 0.3}}, allowed, _Seed()).recommend_for(_row())
    assert not low.resolved and hp.is_hint(low.basis)              # 낮은 확신은 적용하지 않고 근거 칸에만
    agent = PickRecommender({5: {"account_code": code, "confidence": 0.9}}, allowed, _Seed()).recommend_for(
        _row(거래처="토스페이먼츠", 업태="서비스", 종목="전자지급결제대행"))
    assert not agent.resolved                                      # 결제대행사 건엔 적용하지 않는다


def test_review_counts_ai_picks_as_needing_a_person():
    from kafa.report.review import build_review, render_report
    from kafa.rules.models import ClassifiedRow, Verdict
    ai = ClassifiedRow(source=_row(), 판정유형=Verdict.RECOMMENDED, 차변계정코드=811, 신뢰도=0.7,
                       추천근거=hp.BASIS_PREFIX + "인쇄")
    seed = ClassifiedRow(source=_row(raw_index=6), 판정유형=Verdict.RECOMMENDED, 차변계정코드=811, 신뢰도=0.9,
                         추천근거="시드 거래처 최빈(90%)")
    rep = build_review([ai, seed])
    assert rep.ai_unreviewed == 1 and rep.needs_human == 1 and rep.auto_done == 1
    assert "AI 추정 1건" in render_report(rep)


@pytest.fixture
def seeded(tmp_path):
    """같은 파일에 처리된 같은 가맹점 행이 있어 처리하기가 계정을 추천(미리 채움)하는 자료."""
    b = tmp_path / "kafa"
    Paths(b).ensure()
    _xlsx(b / "1_받은자료" / "고객A" / "3월.xlsx",
          [_done(vendor="가나다인쇄소", bizno="222-22-22227"), _todo()])
    return b


def _db(base, sql):
    con = sqlite3.connect(base / "_내부" / "kafa.db")
    try:
        return con.execute(sql).fetchall()
    finally:
        con.close()


def _todo_row(base):
    _, _, _, rows = _sheet(base)
    return next(r for r in rows if r["거래처"] == "가나다인쇄소")


def test_untouched_unconfirmed_recommendation_goes_up_but_is_not_learned_as_fathers(seeded):
    prepare(seeded)
    r = _todo_row(seeded)
    assert r["확정 계정"] and r["확정 계정"] == r["추천 계정"]
    rep = finish(seeded, reviewed=[])                       # 화면에서 확정을 누르지 않았다
    assert rep.result.ok and rep.kept == 1
    assert rep.reco == 1 and rep.decided == 0 and rep.blank == 0   # 결과 창의 셈 — 추천 그대로(두 번째 써 보기)
    got = _db(seeded, "SELECT 확정출처, 차변계정코드 FROM vouchers WHERE 전표상태='추천그대로'")
    assert len(got) == 1 and got[0][0] == "추천" and got[0][1] is not None      # 올라가되 '추천'으로


def test_confirmed_recommendation_is_learned_as_fathers(seeded):
    prepare(seeded)
    r = _todo_row(seeded)
    rep = finish(seeded, reviewed=[f"{r['파일']}#{int(r['행'])}"])
    assert rep.result.ok and rep.kept == 0
    assert rep.decided == 1 and rep.reco == 0                # 결과 창의 셈 — 담당자 확정
    assert _db(seeded, "SELECT 확정출처 FROM vouchers WHERE 전표상태='담당자확정'") == [("담당자",)]


def test_without_reviewed_list_old_behaviour_stays(seeded):
    prepare(seeded)
    rep = finish(seeded)                                    # kafa-desk 명령 — 예전처럼 전부 담당자
    assert rep.result.ok and rep.kept == 0
    assert _db(seeded, "SELECT 확정출처 FROM vouchers WHERE 전표상태='담당자확정'") == [("담당자",)]


def test_blanked_account_is_not_recommended_again(seeded):
    prepare(seeded)
    _set(seeded, "가나다인쇄소", **{"확정 계정": None})       # 담당자가 추천을 지웠다
    rep = finish(seeded, reviewed=[])
    assert rep.result.ok and rep.blank == 1 and rep.decided == 0   # 결과 창의 셈 — 계정 빈 건
    got = _db(seeded, "SELECT 차변계정코드, 확정출처 FROM vouchers WHERE 전표상태='담당자비움'")
    assert got == [(None, "")]                              # 시드가 다시 추천하지 않고 계정 없이


# ── 안전장치 순서 ──

def test_report_failure_holds_the_upload_and_keeps_no_dup_keys(tmp_path, monkeypatch):
    from kafa.cli import process_rows
    from kafa.dup_guard import DupGuard
    from kafa.io_wehago.reader import read_download_xlsx
    import kafa.report.vat_summary as vs
    src = tmp_path / "in.xlsx"
    _xlsx(src, [_done(), _todo()])
    rows = read_download_xlsx(src)
    dup = DupGuard(tmp_path / "dup.json")

    def boom(*a, **k):
        raise RuntimeError("리포트 실패")
    monkeypatch.setattr(vs, "render_vat_summary", boom)
    with pytest.raises(RuntimeError):
        process_rows(rows, tmp_path / "out" / "in_upload.xls", dup=dup)
    out = list((tmp_path / "out").glob("in_upload*"))
    assert out and not any(p.suffix == ".xls" for p in out)           # 업로드본은 보류(올릴 이름이 아니다)
    assert not (tmp_path / "dup.json").exists()                       # 중복 기록도 남기지 않았다


def test_batch_failed_file_keys_do_not_leak_into_the_next_files_save(tmp_path, monkeypatch):
    """앞 파일이 실패하면 그 키는 저장되지 않는다 — 다시 돌릴 때 전 행이 '중복'으로 빠지지 않게."""
    from kafa.io_wehago import writer
    from kafa.service import run_batch
    inbox = tmp_path / "in"
    _xlsx(inbox / "a.xlsx", [_todo(vendor="실패가게", bizno="555-55-55550")])
    _xlsx(inbox / "b.xlsx", [_done()])
    orig = writer.write_upload_xls

    def flaky(rows, path, **kw):
        if Path(path).name.startswith("a_"):
            raise ValueError("쓰기 실패")
        return orig(rows, path, **kw)
    monkeypatch.setattr(writer, "write_upload_xls", flaky)
    res = run_batch(inbox, tmp_path / "out", dup_store=str(tmp_path / "dup.json"))
    assert "a.xlsx" in res.failures and len(res.files) == 1
    monkeypatch.setattr(writer, "write_upload_xls", orig)
    again = run_batch(inbox / "a.xlsx", tmp_path / "out2", dup_store=str(tmp_path / "dup.json"))
    assert again.ok and again.files[0].written == 1 and again.files[0].skipped == 0


def test_mcp_convert_with_picks_reports_failure_instead_of_raising(tmp_path, monkeypatch):
    from kafa import service
    p = tmp_path / "in.xlsx"
    _xlsx(p, [_todo()])

    def bad(*a, **k):
        raise RuntimeError("대사 불일치 — 합성")
    monkeypatch.setattr(service, "_run_one", bad)
    got = service.convert(p, tmp_path / "o", recommendations=[{"id": 0, "account_code": 811}])
    assert got["ok"] is False and "in.xlsx" in got["failures"]


def test_missing_date_blocks_the_upload(tmp_path):
    from kafa.cli import process_rows
    from kafa.io_wehago.reader import read_download_xlsx
    src = tmp_path / "in.xlsx"
    _xlsx(src, [_done()])
    rows = read_download_xlsx(src)
    from dataclasses import replace
    rows = [replace(r, 연도="", 일자="") for r in rows]
    with pytest.raises(ValueError, match="필수값"):
        process_rows(rows, tmp_path / "out" / "in_upload.xls")


def test_rules_do_not_import_store_or_recommend():
    """룰 엔진은 설정(config_loader)만 — 처리 이력(store) · 추천(recommend)을 부르지 않는다(계층 역전 제거)."""
    bad = []
    for f in sorted(Path("kafa/rules").glob("*.py")):
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith(("kafa.store", "kafa.recommend")):
                bad.append(f"{f.name}:{node.lineno} {node.module}")
    assert not bad, bad


def test_status_helpers_still_importable_from_store():
    from kafa.config_loader import status_settings as a
    from kafa.store.db import status_settings as b
    assert a is b


# ── 검토(2026-12-15) 뒤 고친 것 ──

@pytest.mark.parametrize("text", ["010 - 1234 - 5678", "1234–5678–9012–3456", "123·45·67890", "카드1234-5678-9012-3456"])
def test_spaced_and_unicode_separated_numbers_are_masked(text):
    assert not any(ch.isdigit() for ch in mask_numbers(text))


def test_model_names_stay_readable():
    assert mask_numbers("KF94 마스크 50매") == "KF94 마스크 50매"


def test_mcp_error_drops_the_read_columns():
    from kafa.io_wehago.reader import InputFormatError
    from kafa.service import _safe_error
    e = InputFormatError("위하고 다운로드본 형식이 아님: 필수 컬럼 누락 ['연도']. (읽은 컬럼 일부: ['합성가게', '1234-5678-9012-3456'])")
    t = _safe_error(e)
    assert "합성가게" not in t and "5678" not in t and "필수 컬럼 누락" in t


def test_outgoing_masks_known_names_in_items_and_notes():
    qs = [{"id": "q", "업태": "소매", "종목": "잡화", "품명": "합성문구 볼펜", "유형": "카과", "note": "한빛 건은 소모품"}]
    body = outgoing([], qs, names={"합성문구", "한빛"})["questions"][0]
    assert "합성문구" not in body["품명"] and "한빛" not in body["note"]


@pytest.mark.parametrize("conf,applied", [("높음", False), (float("nan"), False), ("0.8", True), ("", True)])
def test_pick_confidence_must_be_a_number(conf, applied):
    code = next(iter(hp.account_names()))
    rec = PickRecommender({5: {"account_code": code, "confidence": conf}}, {code}, _Seed()).recommend_for(_row())
    assert rec.resolved is applied


def test_kept_rows_are_not_learned_as_history(seeded):
    from kafa.store.db import VoucherStore
    prepare(seeded)
    finish(seeded, reviewed=[])
    with VoucherStore(seeded / "_내부" / "kafa.db") as db:
        seeds = db.seed_records("고객A")
        prior = db.prior_records()
    assert len(seeds) == 1 and len(prior) == 1                 # 처리된 원래 행만 — 그대로 올린 추천은 배우지 않는다


def test_blanked_row_keeps_the_type_the_father_chose(tmp_path):
    """계정을 비우고 확정 유형을 바꾼 행 — 같은 가맹점 유형 이력이 덮지 않는다."""
    b = tmp_path / "kafa"
    Paths(b).ensure()
    confirmed = _done(vendor="가나다인쇄소", bizno="222-22-22227")
    confirmed[17] = "전표확정"
    _xlsx(b / "1_받은자료" / "고객A" / "3월.xlsx", [confirmed, list(confirmed), _todo()])
    prepare(b)
    _set(b, "가나다인쇄소", **{"확정 계정": None, "확정 유형": "일반"})
    assert finish(b, reviewed=[]).result.ok
    from kafa.config_loader import load_rules
    general = int(load_rules()["vat_type_codes"]["일반"])
    got = _db(b, "SELECT 유형코드 FROM vouchers WHERE 전표상태='담당자비움'")
    assert got == [(general,)]


def test_batch_says_when_everything_was_already_converted(tmp_path):
    from kafa.service import convert
    p = tmp_path / "in.xlsx"
    _xlsx(p, [_done()])
    dup = str(tmp_path / "dup.json")
    assert convert(p, tmp_path / "o1", dup_store=dup)["ok"]
    again = convert(p, tmp_path / "o2", dup_store=dup)
    assert again["files"][0]["dup_skipped"] == 1 and "이미 변환한 거래" in again["guidance"]


def test_no_module_defines_one_top_level_function_twice():
    """같은 파일에 같은 이름의 함수가 둘이면 뒤의 것이 앞의 것을 덮는다 — 2026-12-20 이름 가림(_known_names)이 다른 일의 같은 이름 함수에
    덮일 뻔했다(시험이 잡음). kafa 의 모든 파이썬 파일에서 막는다."""
    import ast
    import collections
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / "kafa"
    bad = []
    for p in root.rglob("*.py"):
        tree = ast.parse(p.read_text(encoding="utf-8"))
        c = collections.Counter(n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)))
        bad += [f"{p.relative_to(root)}: {k}" for k, v in c.items() if v > 1]
    assert not bad, bad


def test_app_prepare_note_declares_in_view_before_using_it_and_says_month_once():
    """화면 처리하기 결과: inView 를 선언하기 전에 부르면(TDZ) 대행사 건이 있을 때 결과 알림 대신 오류가 났다 ·
    '12월분분 파일'처럼 '분'이 겹쳤다(전체 시스템 네 번째 써 보기 중간 검토 후속)."""
    src = (Path(__file__).resolve().parents[1] / "kafa" / "screen" / "app.html").read_text(encoding="utf-8")
    decl = src.index("const inView = (k) =>")
    use = src.index("allAuto.filter((k) => inView(k))")
    assert decl < use
    assert '"")}분 파일 ${laterFiles' not in src
