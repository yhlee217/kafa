"""처음 보는 가게 — 대행사 조회 · 수임처 답으로 찾은 **상품**으로 클로드에게 묻고, 답이 그 대행사 건의 추천이 된다. 합성 데이터만."""
import json

from kafa.desk import CLAUDE, QUESTION_FILE, Paths, prepare
from kafa.screen.server import Ctx, sheet_state
from tests.test_desk import _sheet, _todo, _xlsx


def _setup(tmp_path):
    b = tmp_path / "kafa"
    Paths(b).ensure()
    _xlsx(b / "1_받은자료" / "고객A" / "3월.xlsx", [
        _todo(vendor="토스페이먼츠(주)", bizno="333-33-33331", 업태="서비스", 종목="전자지급결제대행", 일자="03-10", 합계=55000),
        _todo(vendor="네이버파이낸셜(주)", bizno="333-33-33333", 업태="서비스", 종목="전자지급결제대행", 일자="03-12", 합계=39000),
        _todo(vendor="다날", bizno="333-33-33339", 업태="서비스", 종목="전자지급결제대행", 일자="03-13", 합계=33000)])
    prepare(b)
    keys = {r["vendor"]: r["key"] for r in sheet_state(Ctx(base=b))["rows"]}
    (b / "_내부" / "pg_lookup.json").write_text(json.dumps({
        keys["토스페이먼츠(주)"]: {"status": "찾음", "site": "토스페이먼츠", "date": "2026-03-10", "amount": 55000,
                                 "merchant": "합성문구", "product": "합성문구 A4 복사용지 500매"},   # 상품에 가게 이름이 섞여도
        keys["다날"]: {"status": "찾음", "site": "다날", "date": "2026-03-13", "amount": 33000,
                     "merchant": "합성상점", "product": ""}}, ensure_ascii=False), encoding="utf-8")       # 상품이 없으면 묻지 않는다
    (b / "_내부" / "client_answers.json").write_text(json.dumps({"answers": [
        {"client": "고객A", "date": "2026-03-12", "amount": 39000, "site": "네이버파이낸셜",
         "merchant": "합성마트", "product": "A4 복사용지 500매"}]}, ensure_ascii=False), encoding="utf-8")
    return b


def test_found_product_becomes_one_question_without_names(tmp_path):
    b = _setup(tmp_path)
    rep = prepare(b)
    text = (b / CLAUDE / QUESTION_FILE).read_text(encoding="utf-8")
    qs = json.loads(text)["questions"]
    paper = [q for q in qs if "복사용지" in q["품명"]]
    assert len(paper) == 1 and paper[0]["rows"] == 2                     # 같은 상품 — 질문 하나(토스 · 네이버 두 건)
    assert paper[0]["업태"] == "" and paper[0]["종목"] == ""                # 대행사 업종은 묻지 않는다
    for pii in ("합성문구", "합성마트", "합성상점", "토스페이먼츠", "333-33-3333", "55000", "고객A"):
        assert pii not in text                                            # 가게 이름 · 사업자번호 · 금액 · 수임처는 없다
    assert rep.questions == 1                                             # 다날(상품 없음)은 묻지 않는다


def test_answer_for_the_product_fills_the_agent_rows(tmp_path):
    b = _setup(tmp_path)
    prepare(b)
    qs = json.loads((b / CLAUDE / QUESTION_FILE).read_text(encoding="utf-8"))["questions"]
    qid = next(q["id"] for q in qs if "복사용지" in q["품명"])
    (b / CLAUDE / "클로드_답.txt").write_text(json.dumps({"answers": [
        {"id": qid, "code": 830, "confidence": 0.9, "why": "사무용 소모품"}]}), encoding="utf-8")
    prepare(b)
    _, _, _, rows = _sheet(b)
    got = {r["거래처"]: r for r in rows}
    for v in ("토스페이먼츠(주)", "네이버파이낸셜(주)"):
        assert got[v]["추천 계정"] == "(판)소모품비" and got[v]["근거"].startswith("AI(Claude)")
        assert "확인" in got[v]["근거"]                                    # 대행사 건이라는 확인 표시는 그대로
    assert not got["다날"]["추천 계정"]
