"""위하고에서 전표확정한 건(참고 행)을 따로 보기 — 처리하기가 모아 두고, 전표 검토 화면이 읽기 전용으로. 합성 값만."""
import openpyxl

from kafa.desk import Paths, prepare
from kafa.screen.server import Ctx, sheet_state

HEAD = ["연도", "일자", "Code", "거래처", "구분", "품명", "공급가액", "세액", "비과세", "합계", "국세청", "업태",
        "종목", "유형", "차변계정", "대변계정", "관리", "전표상태", "사업자등록번호"]


def make_file(base, client="고객R", name="3월.xlsx"):
    p = base / "1_받은자료" / client / name
    p.parent.mkdir(parents=True, exist_ok=True)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(HEAD)
    ws.append(["2026", "03-01", "A", "확정가게", "법인", "", 10000, 1000, 0, 11000, "공제", "도소매", "문구",
               "카과", "(판)소모품비", "", "", "전표확정", "111-11-11119"])
    ws.append(["2026", "03-02", "A", "null", "법인", "", 20000, 2000, 0, 22000, "공제", "도소매", "문구",
               "카과", "(판)소모품비", "", "", "전표확정", "222-22-22227"])
    ws.append(["2026", "03-03", "A", "미정가게", "법인", "", 5000, 500, 0, 5500, "공제", "음식점업", "한식",
               "카과", "", "", "", "미추천", "333-33-33336"])
    wb.save(p)
    return p


def test_confirmed_rows_are_kept_apart_for_viewing(tmp_path):
    base = tmp_path / "kafa"
    Paths(base).ensure()
    f = make_file(base)
    rep = prepare(base)
    assert rep.reference == 2
    st = sheet_state(Ctx(base=base))
    vendors = {r["vendor"] for r in st["rows"]}
    assert "미정가게" in vendors and "확정가게" not in vendors          # 전표 검토에는 처리할 건만
    refs = st["reference"]
    assert [r["vendor"] for r in refs] == ["확정가게", "(이름 없음 · 222-22-22227)"]
    assert refs[0]["account"] == "(판)소모품비" and refs[0]["type"] == "카과" and refs[0]["client"] == "고객R"
    f.unlink()                                                             # 파일을 지우면 그 참고 건도 안 보인다
    assert sheet_state(Ctx(base=base))["reference"] == []
