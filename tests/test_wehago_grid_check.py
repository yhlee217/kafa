"""tools/wehago_grid_check.py — 위하고 표 읽기 파일 점검(건수 · 분포만, 값은 안 찍음). 합성 자료만."""
import json
import runpy
from pathlib import Path

CHECK = runpy.run_path(str(Path(__file__).resolve().parents[1] / "tools" / "wehago_grid_check.py"))


def _file(tmp_path):
    rows = [{"seq": "0001", "date": "20261103", "vendor": "가상상사(주)", "bizno": "1234567891", "total": 55000, "supply": 50000, "vat": 5000,
             "type": "57", "debit_name": "(제)촬영비", "debit_code": "51100", "status": "3", "card_code": "9900000001", "vendor_code": "0000012345"},
            {"seq": "0002", "date": "20261103", "vendor": "가상상사", "bizno": "2222222227", "total": 55000, "supply": 50000, "vat": 5000,
             "type": "57", "debit_name": "", "debit_code": "", "status": "1", "card_code": "9900000002"},
            {"seq": "0003", "date": "20261201", "vendor": "나상사", "bizno": "", "total": -11000, "supply": -11000, "vat": 0,
             "type": "3", "debit_name": "소모품비", "debit_code": "", "status": "3", "card_code": ""}]
    p = tmp_path / "kafa_위하고표_t.json"
    p.write_text(json.dumps({"kind": "kafa-wehago-grid", "version": 1, "origin": "https://smarta.wehago.com", "count": 3, "data_count": 3,
                             "unsaved": 0, "company_bizno": "1234567891", "rows": rows}, ensure_ascii=False), encoding="utf-8")
    return p


def test_prints_counts_and_distributions_only(tmp_path, capsys):
    assert CHECK["main"]([str(_file(tmp_path))]) == 0
    out = capsys.readouterr().out
    assert "줄 3 (파일 count 3 · 자료 줄 3 · 저장 안 된 줄 0)" in out and "열린 회사 사업자번호 있음" in out
    assert "달별 줄: 2026-11 2 · 2026-12 1" in out and "유형: 카과 2 · 일반 1" in out
    assert "(제)촬영비 1" in out and "(빈 — 미추천?) 1" in out and "차변 이름은 있는데 코드 빈칸 1" in out
    assert "합계 음수(취소) 1" in out and "카과 세액≈(합계-비과세)/11 맞음 2 / 안 맞음 0" in out
    assert "같은 건(날짜 · 거래처 · 합계)이 여럿인 묶음 1개(2줄) — 사업자번호로 갈리는 묶음 1개" in out
    assert "카드 Code: 빈칸 1 · 서로 다른 것 2개" in out and "줄 번호(seq): 빈칸 0 · 겹친 줄 0" in out
    assert "상태 1: 1줄 — 차변 코드 빈칸 1 · 차변 이름 '미추천' 0" in out and "상태 3: 2줄 — 차변 코드 빈칸 1" in out
    assert "차변 이름 → 위하고 코드: (제)촬영비 51100" in out
    for v in ("가상상사", "나상사", "1234567891", "2222222227", "55000", "50000", "9900000001", "0000012345", "0001"):
        assert v not in out, v


def test_refuses_other_files(tmp_path, capsys):
    p = tmp_path / "x.json"
    p.write_text('{"rows": []}', encoding="utf-8")
    assert CHECK["main"]([str(p)]) == 2 and "아닙니다" in capsys.readouterr().out
