"""이미 위하고에서 전표확정한 행 — 다시 올리지 않고 참고로만 읽는다(confirm_source.reference_confirmed). 합성 데이터만."""
import shutil
from decimal import Decimal
from pathlib import Path

from kafa.cli import classify_rows, process_rows
from kafa.recommend.explain import explain
from kafa.report.vat_summary import build_vat_summary
from kafa.rules.models import InputRow
from kafa.store.db import VoucherStore


def _row(status="전표확정", 차변계정="(판)소모품비", 유형="카과", 거래처="합성문구", bizno="111-11-11119", 일자="03-15"):
    return InputRow(연도="2026", 일자=일자, 거래처=거래처, 품명="문구", 공급가액=Decimal(10000), 세액=Decimal(1000),
                    합계=Decimal(11000), 국세청="공제", 유형=유형, 차변계정=차변계정, 전표상태=status,
                    사업자등록번호=bizno, 업태="도소매", 종목="문구")


def test_confirmed_row_is_read_for_reference_only(tmp_path):
    rows = [_row(), _row(status="확정가능", 거래처="합성서점", bizno="222-22-22227")]
    res = process_rows(rows, tmp_path / "a_upload.xls", client_type="corporate")
    ref, other = res["classified"]
    assert ref.skipped and ref.reference and not ref.dropped
    assert ref.skip_reason == "전표확정(참고)" and "REF-001" in ref.판정근거
    assert "참고로만" in explain(ref)
    assert ref.차변계정코드 == 830                      # 계정은 읽어 둔다(처리 이력 · 추천 재료)
    assert not other.skipped
    assert res["written"] == 1 and res["skipped"] == 1   # 업로드본에는 확정가능 한 건만 — 대사도 맞는다


def test_reference_rows_go_into_history_as_the_officers_decision(tmp_path):
    out, _ = classify_rows([_row()], client_type="corporate")
    store = VoucherStore(tmp_path / "v.db")
    store.upsert_vouchers("합성수임처", "2026-03", out, source_file="a.xlsx")
    row = store._conn.execute("SELECT skipped, skip_reason, 확정출처 FROM vouchers").fetchone()
    assert row == (0, "", "전표확정")
    assert [r[0] for r in store.type_records("합성수임처")] == ["합성문구"]


def test_reference_rows_still_count_in_the_vat_summary():
    out, _ = classify_rows([_row(), _row(status="확정가능", 거래처="합성서점", bizno="222-22-22227")],
                           client_type="corporate")
    assert build_vat_summary(out).written == 2


def test_confirmed_rows_still_teach_the_same_vendor_type():
    """같은 파일의 전표확정 행은 그 가맹점 유형의 근거 — 처리 전 행의 유형 추천에 그대로 쓰인다."""
    done = [_row(일자=f"03-0{i}") for i in range(1, 3)]
    new = _row(status="미추천", 차변계정="", 유형="일반", 일자="03-20")
    out, _ = classify_rows(done + [new], client_type="corporate")
    assert all(c.reference for c in out[:2])
    assert "TYPE-HIST" in out[-1].판정근거 and out[-1].유형코드 == 57


def test_rows_decided_in_the_desk_sheet_are_uploaded():
    """전표 검토로 정한 행(담당자확정)은 참고가 아니다 — 업로드본에 들어가야 한다."""
    out, _ = classify_rows([_row(status="담당자확정")], client_type="corporate")
    assert not out[0].skipped


def test_switch_off_in_config(tmp_path):
    cfg = tmp_path / "config"
    shutil.copytree(Path(__file__).resolve().parents[1] / "config", cfg)
    rules = cfg / "rules.yaml"
    text = rules.read_text(encoding="utf-8")
    assert "  reference_confirmed: true" in text
    rules.write_text(text.replace("  reference_confirmed: true", "  reference_confirmed: false"), encoding="utf-8")
    out, _ = classify_rows([_row()], client_type="corporate", config_dir=str(cfg))
    assert not out[0].skipped and not out[0].reference
