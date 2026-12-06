"""수임처 이름 바꾸기 — 처리 이력(전표 키 다시 계산) · 폴더 · 조사표 속성 · 카드 · 답지를 함께 옮긴다. 합성 데이터만."""
import base64
import json
import threading
import urllib.parse

from kafa.store.db import VoucherStore


def test_history_moves_with_new_keys_and_stays_idempotent(tmp_path):
    from decimal import Decimal

    from kafa.cli import classify_rows
    from kafa.rules.models import InputRow
    rows = [InputRow(연도="2026", 일자="03-15", 거래처="합성가게", 품명="", 공급가액=Decimal(1000), 세액=Decimal(100),
                     합계=Decimal(1100), 업태="소매", 종목="잡화", 유형="카과") for _ in range(2)]   # 같은 행 두 번(occurrence)
    classified, _ = classify_rows(rows)
    with VoucherStore(tmp_path / "kafa.db") as db:
        db.upsert_vouchers("가나", "2026-03", classified, source_file="a.xlsx")
        assert db.count("가나") == 2
        assert db.rename_client("가나", "가나상사") == 2
        assert db.count("가나") == 0 and db.count("가나상사") == 2 and db.has_client("가나상사")
        again = db.upsert_vouchers("가나상사", "2026-03", classified, source_file="a.xlsx")
        assert again.existing == 2 and db.count("가나상사") == 2               # 다시 넣어도 중복이 생기지 않는다
        try:
            db.rename_client("가나상사", "가나상사")
            raise AssertionError("same name")
        except ValueError:
            pass


def test_screen_rename_moves_everything_and_finish_still_matches(tmp_path):
    from kafa.screen.server import make_server
    from tests.test_app import _call, _todo, _xlsx_bytes
    base = tmp_path / "kafa"
    srv = make_server(base, port=0, opener=lambda p: None)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        assert _call(url + "/api/client-add", {"client": "가나", "fields": {"client_type": "individual"}})[0] == 200
        _call(url + "/api/client-prompt", {"client": "가나", "prompt": "가나는 인쇄 외주"})
        _call(url + "/api/card-add", {"client": "가나", "number": "9410000000001111", "label": ""})
        data = base64.b64encode(_xlsx_bytes(tmp_path, [_todo()])).decode()
        _call(url + "/api/upload", {"client": "가나", "filename": "3월.xlsx", "data": data})
        assert _call(url + "/api/prepare", {})[0] == 200
        code, st = _call(url + "/api/state")
        row = st["rows"][0]
        code, r = _call(url + "/api/save", {"changes": [{"file": row["file"], "row": row["row"], "chosen": "830"}]})
        assert code == 200

        assert _call(url + "/api/client-rename", {"client": "가나", "new": ""})[0] == 400
        assert _call(url + "/api/client-rename", {"client": "없는곳", "new": "x"})[0] == 400
        _call(url + "/api/client-add", {"client": "다라", "fields": {}})
        code, r = _call(url + "/api/client-rename", {"client": "가나", "new": "다라"})
        assert code == 400 and "이미 있는" in r["error"]
        code, r = _call(url + "/api/client-rename", {"client": "가나", "new": "가나상사"})
        assert code == 200 and r["name"] == "가나상사" and r["sheet_rows"] == 1 and r["folders"] >= 1
        assert (base / "1_받은자료" / "가나상사" / "3월.xlsx").exists() and not (base / "1_받은자료" / "가나").exists()
        names = [c["name"] for c in _call(url + "/api/clients")[1]["clients"]]
        assert "가나상사" in names and "가나" not in names
        code, d = _call(url + "/api/client?client=" + urllib.parse.quote("가나상사"))
        assert d["prompt"] == "가나는 인쇄 외주" and d["cards"][0]["masked"].endswith("1111")
        code, st = _call(url + "/api/state")
        assert st["rows"][0]["client"] == "가나상사" and st["rows"][0]["file"].startswith("가나상사/")
        assert st["rows"][0]["chosen"]                                          # 고친 칸은 그대로
        code, fin = _call(url + "/api/finish", {})
        assert fin["ok"] and fin["uploads"] == 1 and fin["answered"] == 1       # 답지가 새 경로로 맞는다
        with VoucherStore(base / "_내부" / "kafa.db") as db:
            assert db.count("가나상사") == 1 and db.count("가나") == 0
        code, r = _call(url + "/api/client-rename", {"client": "가나상사", "new": "가나상사(주)"})
        assert code == 200 and r["history"] == 1                                # 처리 이력도 따라간다
        assert (base / "4_업로드본" / "가나상사(주)").is_dir()
        assert json.dumps(_call(url + "/api/clients")[1], ensure_ascii=False).count("가나상사(주)") == 1
    finally:
        srv.shutdown()
        srv.server_close()
