"""업무 비서 '파일 넣기' 3단계 — 모르는 표의 가린 요약 · 칸 대응 검사 · 이 PC 에서 바꾸기 · 기억(kafa/screen/file_ai.py). 합성 자료만."""
import base64
import json

import openpyxl
import pytest

from kafa.assistant import Names
from kafa.desk import Paths
from kafa.screen import assistant_actions as asst
from kafa.screen import file_ai
from kafa.screen.server import Ctx


def _odd(path, rows=None):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["카드 사용 내역 (2026.11)"])
    ws.append([])
    ws.append(["사용날", "쓴곳", "쓴돈", "상태", "담당"])
    for r in rows or [["2026.11.03", "가나상사 매점", "12,000", "정상", "김합성"],
                      ["2026.11.04", "합성마트", "-3,000", "취소", "이가상"],
                      ["2026.11.05", "합성카페", "5,500", "취소", "김합성"],
                      ["", "날짜없음", "1,000", "정상", "김합성"]]:
        ws.append(r)
    wb.save(path)
    return path


def test_summary_masks_text_amounts_and_unknown_values(tmp_path):
    p = _odd(tmp_path / "odd.xlsx")
    s = file_ai.summary(p, names=Names(["가나상사"], []))
    t = s["text"]
    assert s["head"] == ["사용날", "쓴곳", "쓴돈", "상태", "담당"] and s["rows"] == 4    # 제목 줄은 건너뜀
    assert "C3 쓴돈: 금액, 음수 1줄" in t and "값: 정상 · 취소" in t                        # 안전한 낱말은 그대로
    assert "김합성" not in t and "이가상" not in t and "(값1) · (값2)" in t                 # 사람 이름일 수 있는 값은 (값N)
    assert "가나상사" not in t and "합성마트" not in t and "12,000" not in t and "| # |" in t
    assert s["labels"]["4"] == {"(값1)": "김합성", "(값2)": "이가상"}
    assert file_ai.summary(p, names=Names(), samples=False)["text"].count("|") == 0


def test_validate_keeps_only_known_fields_and_needs_date_amount():
    m = file_ai.validate({"target": "statement", "columns": [{"to": "날짜", "from": "C1"}, {"to": "금액", "from": "C3"},
                                                             {"to": "이상한칸", "from": "C2"}, {"to": "가맹점", "from": "C99"},
                                                             {"to": "가맹점", "from": "C2", "how": "exec"}],
                          "negate": {"from": "C4", "equals": ["취소"]}, "confidence": 3}, 5)
    assert [(c["to"], c["from_index"], c["how"]) for c in m["columns"]] == [("날짜", 0, "date"), ("금액", 2, "amount"), ("가맹점", 1, "copy")]
    assert m["negate"] == {"from_index": 3, "equals": ["취소"]} and m["confidence"] == 1.0
    with pytest.raises(file_ai.FileAIError):
        file_ai.validate({"target": "statement", "columns": [{"to": "날짜", "from": "C1"}]}, 5)
    assert file_ai.unlabel({"filter": {"from_index": 4, "equals": ["(값2)"]}}, {"4": {"(값2)": "이가상"}})["filter"]["equals"] == ["이가상"]
    assert file_ai.parse_ai('여기 있습니다 ```json\n{"target": "columns"}\n```')["target"] == "columns"


def test_convert_to_statement_is_read_by_personal_card_and_pg(tmp_path):
    from kafa.lookup.statements import read_statement
    from kafa.personal_card import read_card
    p = _odd(tmp_path / "odd.xlsx")
    m = {"target": "statement", "columns": [{"to": "날짜", "from_index": 0}, {"to": "가맹점", "from_index": 1}, {"to": "금액", "from_index": 2}],
         "negate": {"from_index": 3, "equals": ["취소"]}}
    r = file_ai.convert(p, m, tmp_path / "out")
    assert r["rows"] == 3 and r["cancels"] == 2 and r["total"] == "3500" and r["bad_count"] == 1 and r["bad"][0]["why"] == "날짜 없음"
    assert len(read_statement(r["file"])) == 3 and len(read_card(r["file"]).rows) == 3
    c = file_ai.convert(p, {"target": "columns", "columns": [{"to": "날짜", "from_index": 0}, {"to": "금액", "from_index": 2}],
                            "filter": {"from_index": 3, "equals": ["정상"]}}, tmp_path / "out")
    ws = openpyxl.load_workbook(c["file"]).active
    assert [list(x) for x in ws.iter_rows(values_only=True)] == [["날짜", "금액"], ["2026.11.03", "12,000"], [None, "1,000"]]


def test_actions_remember_the_mapping_and_forget(tmp_path):
    b = tmp_path / "kafa"
    Paths(b).ensure()
    ctx = Ctx(base=b)
    p = _odd(tmp_path / "odd.xlsx")
    data = base64.b64encode(p.read_bytes()).decode()
    s = asst.file_summary(ctx, p.name, data)
    assert s["remembered"] is None and not s["guess"]["complete"]
    m = {"target": "statement", "columns": [{"to": "날짜", "from_index": 0}, {"to": "금액", "from_index": 2}], "negate": None}
    r = asst.file_convert(ctx, p.name, data, m)
    assert r["rows"] == 3 and r["name"].endswith("_이용내역.xlsx") and base64.b64decode(r["data"])[:2] == b"PK"
    assert (b / "_내부" / "업무비서" / "파일" / r["name"]).exists()
    again = asst.file_summary(ctx, p.name, data)
    assert again["remembered"]["columns"][1]["from_index"] == 2                       # 같은 칸 모양 — AI 에게 묻지 않고 채움
    assert asst.file_forget(ctx, again["sig"])["removed"] == 1 and asst.file_summary(ctx, p.name, data)["remembered"] is None


def test_map_columns_sends_only_the_masked_summary_and_translates_labels(tmp_path):
    b = tmp_path / "kafa"
    Paths(b).ensure()
    (b / "1_받은자료" / "가나상사").mkdir(parents=True)
    ctx = Ctx(base=b)
    seen = {}

    def runner(system, prompt, names, ask_id):
        seen["system"], seen["prompt"] = system, prompt
        return {"result": json.dumps({"target": "columns", "columns": [{"to": "날짜", "from": "C1"}, {"to": "금액", "from": "C3"}],
                                      "filter": {"from": "C5", "equals": ["(값2)"]}, "confidence": 0.9, "note": "합성"}), "is_error": False}
    ctx.assistant_runner = runner
    p = _odd(tmp_path / "odd.xlsx")
    s = asst.file_summary(ctx, p.name, base64.b64encode(p.read_bytes()).decode())
    edited = s["text"] + "\n메모: 가나상사 것 123-45-67890"                              # 화면에서 고친 글도 한 번 더 가린다
    r = asst.file_map(ctx, edited, "statement", "날짜랑 금액만", len(s["head"]), s["labels"])
    assert "JSON" in seen["system"] and "가나상사" not in seen["prompt"] and "123-45-67890" not in seen["prompt"]
    m = r["mapping"]
    assert m["target"] == "statement" and [c["to"] for c in m["columns"]] == ["날짜", "금액"]   # 고른 양식으로(AI 가 바꿔 말해도)
    assert m["filter"] == {"from_index": 4, "equals": ["이가상"]}                         # (값2) → 이 PC 에서 되돌림


def test_ask_with_a_file_summary_says_it_is_a_file(tmp_path):
    from kafa.assistant import Conversation, ask
    b = tmp_path / "kafa"
    Paths(b).ensure()
    ctx = Ctx(base=b)
    seen = {}
    conv = Conversation()
    ask(ctx, conv, "", attach="C1 사용날: 날짜", attach_kind="file",
        runner=lambda s, p, n, i: seen.update(prompt=p) or {"result": "카드 이용내역 같습니다.", "is_error": False})
    assert "함께 보낸 파일 요약" in seen["prompt"] and "파일이 무엇인지" in seen["prompt"]
    assert "[파일 요약 1줄 함께 보냄]" in conv.turns[0]["text"]


def test_text_starting_with_a_date_and_headerless_rows_are_not_sent(tmp_path):
    """검토 후속 — '2026-12-01 홍길동 회식' 같은 글은 날짜가 아니라 (글), 머리줄 없는 표의 첫 줄(이름)은 칸 이름으로 보내지 않고 빠뜨리지도 않는다."""
    p = tmp_path / "memo.csv"
    p.write_text("일자,메모,금액\n2026-12-01,2026-12-01 홍길동 회식,12000\n2026-12-02,2026/12/02 12:30 김합성 출장,5000\n", encoding="utf-8")
    t = file_ai.summary(p, names=Names())["text"]
    assert "홍길동" not in t and "김합성" not in t and "2026-12-01 | (글) | #" in t
    q = tmp_path / "nohead.csv"
    q.write_text("2026-12-01,가나식당,홍길동,12000\n2026-12-02,다라마트,김합성,23000\n2026-12-03,바사카페,박,5000\n", encoding="utf-8")
    s = file_ai.summary(q, names=Names())
    assert s["head"] == ["(칸1)", "(칸2)", "(칸3)", "(칸4)"] and s["rows"] == 3
    assert "가나식당" not in s["text"] and "홍길동" not in s["text"]
    r = file_ai.convert(q, {"target": "statement", "columns": [{"to": "날짜", "from_index": 0}, {"to": "금액", "from_index": 3}]}, tmp_path / "o")
    assert r["rows"] == 3 and r["total"] == "40000"                                  # 첫 거래도 빠지지 않는다


def test_xls_dates_formula_text_long_filter_and_empty_result(tmp_path):
    import datetime as dt

    import xlwt
    wb = xlwt.Workbook()
    ws = wb.add_sheet("s")
    style = xlwt.easyxf(num_format_str="YYYY-MM-DD")
    for j, h in enumerate(["이용일", "가맹점명", "이용금액"]):
        ws.write(0, j, h)
    long = "합성" * 30
    for i, (d, v, a) in enumerate([(dt.date(2026, 12, 1), "=1+2", 1000), (dt.date(2026, 12, 2), long, 2000)], start=1):
        ws.write(i, 0, d, style)
        ws.write(i, 1, v)
        ws.write(i, 2, a)
    wb.save(str(tmp_path / "옛.xls"))
    s = file_ai.summary(tmp_path / "옛.xls", names=Names())
    assert "C1 이용일: 날짜" in s["text"] and s["guess"]["complete"]                 # 일련번호가 아니라 날짜로
    r = file_ai.convert(tmp_path / "옛.xls", s["guess"], tmp_path / "o")
    assert r["rows"] == 2 and r["months"] == {"2026-12": 2}
    cell = openpyxl.load_workbook(r["file"]).active["B2"]
    assert cell.value == "=1+2" and cell.data_type == "s"                             # 수식이 되지 않는다
    f = file_ai.convert(tmp_path / "옛.xls", {"target": "columns", "columns": [{"to": "가게", "from_index": 1}],
                                              "filter": {"from_index": 1, "equals": [long]}}, tmp_path / "o")
    assert f["rows"] == 1                                                             # 긴 값도 자르지 않는다
    with pytest.raises(file_ai.FileAIError):
        file_ai.convert(tmp_path / "옛.xls", {"target": "columns", "columns": [{"to": "가게", "from_index": 1}],
                                              "filter": {"from_index": 1, "equals": ["없는값"]}}, tmp_path / "o")


def test_remembered_mapping_is_found_for_a_ragged_csv(tmp_path):
    b = tmp_path / "kafa"
    Paths(b).ensure()
    ctx = Ctx(base=b)
    rows = ["사용날,가게,얼마"] + [f"2026-12-{1 + i % 28:02d},합성{i},{1000 + i}" for i in range(80)] + ["2026-12-05,끝,500,덤"]
    p = tmp_path / "ragged.csv"
    p.write_text("\n".join(rows) + "\n", encoding="utf-8")
    data = base64.b64encode(p.read_bytes()).decode()
    asst.file_convert(ctx, p.name, data, {"target": "statement", "columns": [{"to": "날짜", "from_index": 0}, {"to": "금액", "from_index": 2}]})
    assert asst.file_summary(ctx, p.name, data)["remembered"] is not None


def test_file_summary_is_sent_as_shown(tmp_path):
    """사람이 본 요약과 보낸 글이 같다 — 칸 설명이 사진용 가림으로 (가림)이 되지 않는다(검토 후속)."""
    from kafa.assistant import Conversation, map_columns
    b = tmp_path / "kafa"
    Paths(b).ensure()
    ctx = Ctx(base=b)
    seen = {}
    text = "표 1개 · 칸 2개 · 3줄\nC1 가맹점명: 글, 평균 4.0자, 값 3가지\nC2 승인번호: 금액"
    map_columns(ctx, Conversation(), text, "statement",
                runner=lambda s, p, n, i: seen.update(p=p) or {"result": '{"target":"statement","columns":[]}', "is_error": False})
    assert "C1 가맹점명: 글, 평균 4.0자, 값 3가지" in seen["p"] and "(가림)" not in seen["p"]
