"""스캔 · 사진 명세서의 글자 읽기(kafa/ocr.py) → 대표자 개인카드. 합성 그림 · 합성 값만."""
import base64
import json
import sys

import pytest

from kafa import ocr
from kafa import personal_card as pc

PIL = pytest.importorskip("PIL")
FONT = "kafa/screen/fonts/Pretendard-Regular.subset.woff2"
ROWS = [("2026.11.03", "가상편의점", "11,000"), ("2026.11.05", "가상식당 본점", "33,000"), ("2026.11.07", "가상문구", "-5,500")]


def W(t, x, y, w=60, h=30):
    return ocr.Word(t, x, y, w, h)


def statement_image(path, rows=ROWS, *, title="가상카드 이용대금 명세서 2026년 11월", angle=-0.8, latin=False):
    from PIL import Image, ImageDraw, ImageFont
    from pathlib import Path
    font = ImageFont.truetype(str(Path(__file__).resolve().parents[1] / FONT), 34)
    img = Image.new("L", (1700, 200 + 90 * len(rows)), 255)
    d = ImageDraw.Draw(img)
    d.text((80, 60), title, font=font, fill=0)
    for i, (a, b, c) in enumerate(rows):
        y = 150 + 90 * i
        d.text((80, y), a, font=font, fill=0)
        d.text((520, y), b, font=font, fill=0)
        d.text((1300, y), c, font=font, fill=0)
    if angle:
        img = img.rotate(angle, expand=True, fillcolor=255)
    img.save(path)
    return path


def fake_engine(monkeypatch, pages, seen=None):
    """엔진 대신 정해 둔 결과(쪽마다 Page)를 준다 — 이 PC 에 엔진이 없어도 시험."""
    monkeypatch.setattr(ocr, "pick_engine", lambda config_dir=None: "tesseract")

    def run(images, **_):
        if seen is not None:
            seen.extend(images)
        return pages
    monkeypatch.setattr(ocr, "run_tesseract", run)


# ── 줄 다시 묶기 ──
def test_columns_read_apart_become_one_row():
    page = ocr.Page(lines=[[W("2026.11.03", 80, 100), W("가상편의점", 520, 102)], [W("11,000", 1300, 104)],
                           [W("2026.11.05", 80, 190), W("가상식당", 520, 191)], [W("33,000", 1300, 189)]])
    assert ocr.group_lines(page) == ["2026.11.03 가상편의점 11,000", "2026.11.05 가상식당 33,000"]


def test_skewed_scan_is_straightened_by_the_engine_angle():
    import math
    t = math.tan(math.radians(2.0))                 # 시계 방향 2도 — 오른쪽 칸이 아래로 처진다
    rows = []
    for i, (a, b, c) in enumerate([("11.03", "가", "1,000"), ("11.04", "나", "2,000")]):
        y = 100 + 40 * i
        rows += [[W(a, 80, y + 80 * t)], [W(b, 500, y + 500 * t)], [W(c, 1500, y + 1500 * t)]]
    page = ocr.Page(lines=rows, angle=2.0)
    assert ocr.group_lines(page) == ["11.03 가 1,000", "11.04 나 2,000"]
    assert ocr.group_lines(ocr.Page(lines=rows)) != ["11.03 가 1,000", "11.04 나 2,000"]     # 각도를 모르면 섞인다


def test_hangul_split_per_syllable_is_joined_but_latin_keeps_spaces():
    line = [W("가", 0, 0, 24), W("상", 28, 0, 24), W("편의점", 56, 0, 70), W("GS25", 200, 0, 60), W("Store", 270, 0, 70)]
    assert ocr.group_lines(ocr.Page(lines=[line])) == ["가상편의점 GS25 Store"]


def test_thousands_read_apart_are_joined_only_when_the_boxes_touch():
    near = [W("11.05", 0, 0, 80), W("가상", 120, 0, 50), W("33", 300, 0, 30), W("000", 336, 0, 45)]
    assert ocr.group_lines(ocr.Page(lines=[near])) == ["11.05 가상 33,000"]
    far = [W("11.05", 0, 0, 80), W("가상", 120, 0, 50), W("33,000", 300, 0, 80), W("330", 420, 0, 45), W("500", 600, 0, 45)]
    assert ocr.group_lines(ocr.Page(lines=[far])) == ["11.05 가상 33,000 330 500"]
    chained = [W("1,234", 0, 0, 70), W("000", 74, 0, 45)]                  # 이미 천 단위가 있는 금액 뒤에는 잇지 않는다
    assert ocr.group_lines(ocr.Page(lines=[chained])) == ["1,234 000"]


@pytest.mark.parametrize("raw,want", [
    ("2026.11.05 가상 12.000", "2026.11.05 가상 12,000"),        # 천 단위 점
    ("2026.1105 가상 1,000", "2026.11.05 가상 1,000"),           # 점 빠진 날짜
    ("11.05 가상 l2,5OO", "11.05 가상 12,500"),                  # l → 1, O → 0
    ("11.05 가상 12, 000원", "11.05 가상 12,000원"),              # 쉼표 뒤 띄어 읽음
    ("11.05 IKEA Olleh 3,500", "11.05 IKEA Olleh 3,500"),        # 가맹점 글자는 그대로
    ("₩12,000 가상", "12,000 가상"),
    ("11.05 가상식당 33,000 330 32,670", "11.05 가상식당 33,000 330 32,670"),   # 다른 칸의 숫자는 붙이지 않는다
])
def test_fix_digits(raw, want):
    assert ocr.fix_digits(raw) == want


# ── 엔진 결과 읽기 ──
def test_windows_result_shapes():
    one = {"pages": {"angle": 1.5, "lines": {"words": {"t": "가상", "x": 1, "y": 2, "w": 3, "h": 4}}}}   # PowerShell 이 풀어 버린 한 개짜리
    pages = ocr.parse_windows(one)
    assert len(pages) == 1 and pages[0].angle == 1.5 and pages[0].lines[0][0].text == "가상"
    with pytest.raises(ocr.OcrError, match="한국어 글자 읽기가 없습니다.*en-US"):
        ocr.parse_windows({"error": "nolang", "langs": "en-US"})
    with pytest.raises(ocr.OcrError, match="실패.*boom"):
        ocr.parse_windows({"error": "fail", "message": "boom"})


def test_windows_runner_builds_the_command(tmp_path, monkeypatch):
    seen = {}

    def fake_run(cmd, **kw):
        seen["cmd"] = cmd
        (tmp_path / "_ocr.json").write_text(json.dumps({"pages": [{"angle": 0, "lines": [{"words": [
            {"t": "11.03", "x": 0, "y": 0, "w": 50, "h": 20}, {"t": "가상", "x": 80, "y": 0, "w": 40, "h": 20},
            {"t": "1,000", "x": 300, "y": 0, "w": 50, "h": 20}]}]}]}), encoding="utf-8")
    monkeypatch.setattr(ocr.subprocess, "run", fake_run)
    pages = ocr.run_windows(tmp_path, language="ko")
    assert seen["cmd"][0] == "powershell" and "-File" in seen["cmd"] and seen["cmd"][-1] == "ko"
    assert (tmp_path / "_ocr.ps1").read_bytes().startswith(b"\xef\xbb\xbf")        # BOM — PowerShell 5.1
    assert ocr.group_lines(pages[0]) == ["11.03 가상 1,000"]


def test_tesseract_tsv():
    tsv = "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n" \
          "5\t1\t1\t1\t1\t1\t10\t10\t20\t30\t90\t가\n5\t1\t1\t1\t1\t2\t32\t10\t20\t30\t90\t상\n" \
          "5\t1\t1\t1\t2\t1\t10\t60\t60\t30\t90\t1,000\n4\t1\t1\t1\t2\t0\t10\t60\t60\t30\t-1\t\n"
    page = ocr.parse_tsv(tsv)
    assert [[w.text for w in ln] for ln in page.lines] == [["가", "상"], ["1,000"]]


def test_engine_choice(monkeypatch, tmp_path):
    monkeypatch.setattr(ocr, "windows_ok", lambda: False)
    monkeypatch.setattr(ocr, "tesseract_ok", lambda: True)
    assert ocr.pick_engine() == "tesseract"
    monkeypatch.setattr(ocr, "settings", lambda config_dir=None: {"engine": "off"})
    assert ocr.pick_engine() is None
    monkeypatch.setattr(ocr, "settings", lambda config_dir=None: {"engine": "windows"})
    assert ocr.pick_engine() is None                       # Windows 가 아닌데 windows 만 쓰라면 — 없음


# ── 그림 준비 ──
def test_prepare_pdf_and_photo(tmp_path):
    from PIL import Image
    img = statement_image(tmp_path / "s.png", angle=0)
    Image.open(img).convert("RGB").save(tmp_path / "s.pdf")                 # 그림만 든 PDF(스캔본)
    out = tmp_path / "o1"
    out.mkdir()
    pages = ocr.prepare(tmp_path / "s.pdf", out, dpi=150)
    assert len(pages) == 1 and Image.open(pages[0].path).mode == "L"
    big = Image.new("RGB", (4000, 3000), "white")
    exif = big.getexif()
    exif[0x0112] = 6                                       # 휴대폰 사진 — 90도 돌려 찍음
    big.save(tmp_path / "photo.jpg", exif=exif)
    out2 = tmp_path / "o2"
    out2.mkdir()
    p = ocr.prepare(tmp_path / "photo.jpg", out2, max_side=2600)
    assert [Image.open(x.path).size for x in p] == [(2600, 2600), (2600, 2600)]   # 돌려 세우고(3000x4000) 너비 2600 → 세로 3466 은 두 조각
    assert p[1].dy == 866 and p[0].keep[1] == p[1].keep[0]
    Image.open(img).convert("RGB").save(tmp_path / "two.pdf", save_all=True, append_images=[Image.open(img).convert("RGB")])
    with pytest.raises(ocr.OcrError, match="2쪽.*1쪽까지"):
        ocr.prepare(tmp_path / "two.pdf", out2, max_pages=1)


# ── 개인카드로 ──
def test_scanned_pdf_goes_through_ocr_and_is_marked(tmp_path, monkeypatch):
    from PIL import Image

    from kafa.cli import classify_rows
    from kafa.io_wehago.reader import read_download_xlsx
    Image.new("RGB", (800, 600), "white").save(tmp_path / "scan.pdf")
    page = ocr.Page(lines=[[W("가상카드", 10, 10), W("2026년", 100, 10), W("11월", 200, 10)],
                           [W("No", 10, 60), W("11.03", 50, 60), W("14:22", 120, 60), W("가상편의점", 200, 60)], [W("11.000", 600, 61)],
                           [W("11.07", 50, 110), W("가상문구", 200, 110), W("취소", 400, 110)], [W("5,5OO", 600, 110)],
                           [W("합계", 50, 160)], [W("5.500", 600, 160)]])
    seen = []
    fake_engine(monkeypatch, [page], seen)
    got = pc.read_card(tmp_path / "scan.pdf")
    assert got.ocr and got.pages == 1 and len(seen) == 1
    assert [(r.날짜, r.가맹점, int(r.금액)) for r in got.rows] == [("2026-11-03", "가상편의점", 11000), ("2026-11-07", "가상문구 취소", -5500)]
    out = pc.convert(got.rows, tmp_path / "개인카드_scan.xlsx", ocr=True)
    rows = read_download_xlsx(out.path)
    assert {r.관리 for r in rows} == {"대표자 개인카드(글자 읽기)"}
    done, _ = classify_rows(list(rows), client_type="individual")
    assert all(any("글자 읽기" in x and "원본과 맞춰" in x for x in c.review_reasons) for c in done)
    assert all(any("대표자 개인카드 — 세액" in x for x in c.review_reasons) for c in done)


def test_text_pdf_and_excel_are_not_marked_as_ocr(tmp_path):
    from tests.test_personal_card import simple_pdf, statement_xlsx
    (tmp_path / "t.pdf").write_bytes(simple_pdf(["2026.11.03 GS25 Store 11,000"]))
    assert pc.read_card(tmp_path / "t.pdf").how == "글자"
    assert pc.read_card(statement_xlsx(tmp_path / "s.xlsx")).how == "표"


def test_no_engine_or_nothing_found_says_why(tmp_path, monkeypatch):
    statement_image(tmp_path / "s.png")
    monkeypatch.setattr(ocr, "pick_engine", lambda config_dir=None: None)
    with pytest.raises(pc.PersonalCardError, match="글자 읽기를 쓸 수 없어"):
        pc.read_card(tmp_path / "s.png")
    fake_engine(monkeypatch, [ocr.Page(lines=[[W("흐릿한", 0, 0)]])])
    with pytest.raises(pc.PersonalCardError, match="글자 읽기로 읽었는데"):
        pc.read_card(tmp_path / "s.png")
    (tmp_path / "a.heic").write_bytes(b"x")
    with pytest.raises(pc.PersonalCardError, match="HEIC"):
        pc.read_card(tmp_path / "a.heic")


def test_screen_preview_shows_ocr_and_more_rows(tmp_path, monkeypatch):
    from kafa.desk import Paths
    from kafa.screen import actions as a
    from kafa.screen.server import Ctx
    base = tmp_path / "kafa"
    Paths(base).ensure()
    ctx = Ctx(base=base)
    lines = [[W(f"11.{d:02d}", 50, 40 * d), W(f"가상가게{d}", 200, 40 * d), W(f"{d},000", 600, 40 * d)] for d in range(1, 13)]
    fake_engine(monkeypatch, [ocr.Page(lines=[[W("2026년", 0, 0), W("11월", 80, 0)]] + lines)])
    b64 = base64.b64encode(statement_image(tmp_path / "명세서.jpg").read_bytes()).decode()
    pv = a.personal_card_add(ctx, "가상개인", "명세서.jpg", b64, preview=True)
    assert pv["ocr"] and pv["rows"] == 12 and len(pv["sample"]) == 12 and pv["pages"] == 1
    r = a.personal_card_add(ctx, "가상개인", "명세서.jpg", b64)
    assert r["ok"] and r["ocr"] and r["file"] == "개인카드_명세서.xlsx"
    assert (base / "_내부" / "개인카드원본" / "가상개인" / "명세서.jpg").exists()
    with pytest.raises(a.ActionError, match="HEIC"):
        a.personal_card_add(ctx, "가상개인", "사진.heic", b64, preview=True)


# ── 실제 엔진(이 PC 에 있을 때만) ──
@pytest.mark.skipif(not ocr.tesseract_ok() or "kor" not in ocr.tesseract_langs(), reason="tesseract(한국어) 없음")
def test_real_tesseract_reads_a_synthetic_scan(tmp_path, monkeypatch):
    from PIL import Image
    img = statement_image(tmp_path / "s.png")
    Image.open(img).convert("RGB").save(tmp_path / "s.pdf")
    monkeypatch.setattr(ocr, "windows_ok", lambda: False)
    for f in ("s.png", "s.pdf"):
        got = pc.read_card(tmp_path / f)
        assert got.ocr and got.engine == "tesseract"
        assert [(r.날짜, int(r.금액)) for r in got.rows] == [("2026-11-03", 11000), ("2026-11-05", 33000), ("2026-11-07", -5500)]
        assert got.rows[0].가맹점 == "가상편의점"


@pytest.mark.skipif(not sys.platform.startswith("win") or not ocr.windows_ok(), reason="Windows 에서만")
def test_real_windows_ocr_reads_a_synthetic_scan(tmp_path):
    """Windows 내장 글자 읽기를 실제로 — CI 의 Windows 에는 한국어가 없을 수 있어 영문으로, 언어가 하나도 없으면 건너뛴다."""
    rows = [("2026.11.03", "GS25 STORE", "11,000"), ("2026.11.05", "CAFE ONE", "33,000")]
    img = statement_image(tmp_path / "s.png", rows=rows, title="CARD STATEMENT 2026", angle=0)
    folder = tmp_path / "w"
    folder.mkdir()
    ocr.prepare(img, folder, max_side=2600)
    try:
        pages = ocr.run_windows(folder, language="ko")
    except ocr.OcrError as e:
        if "한국어 글자 읽기가 없습니다" not in str(e):
            raise
        try:
            pages = ocr.run_windows(folder, language="en-US")
        except ocr.OcrError as e2:
            if "한국어 글자 읽기가 없습니다" in str(e2):
                pytest.skip("이 Windows 에 글자 읽기 언어가 없음")
            raise
    lines = [ocr.fix_digits(x) for x in ocr.group_lines(pages[0])]
    got = pc.parse_lines(lines, "s.png")
    assert [(r.날짜, int(r.금액)) for r in got] == [("2026-11-03", 11000), ("2026-11-05", 33000)], lines


# ── 긴 캡처 · 여러 모양의 그림 · 깨진 그림 ──
def test_tall_capture_is_cut_into_overlapping_pieces_without_shrinking(tmp_path):
    from PIL import Image
    Image.new("L", (1080, 6000), 255).save(tmp_path / "cap.png")
    shots = ocr.prepare(tmp_path / "cap.png", tmp_path, max_side=2600)
    assert [Image.open(x.path).size for x in shots] == [(1080, 2600)] * 3 and [x.dy for x in shots] == [0, 2400, 3400]
    # 겹친 곳의 같은 줄은 한 번만 — 가운데가 그 조각 몫인 것만
    pages = [ocr.Page(lines=[[W("11.03", 0, 2450), W("1,000", 600, 2450)]]),          # 쪽 좌표 2465 — 첫 조각 몫(2500 전)
             ocr.Page(lines=[[W("11.03", 0, 50), W("1,000", 600, 50)], [W("11.04", 0, 400), W("2,000", 600, 400)]]),
             ocr.Page(lines=[[W("11.04", 0, -600), W("2,000", 600, -600)], [W("11.05", 0, 2000), W("3,000", 600, 2000)]])]
    merged = ocr.merge_shots(shots, pages)
    assert len(merged) == 1
    assert ocr.group_lines(merged[0]) == ["11.03 1,000", "11.04 2,000", "11.05 3,000"]
    with pytest.raises(ocr.OcrError, match="맞지 않습니다"):
        ocr.merge_shots(shots, pages[:2])


def test_image_modes_and_extra_frames(tmp_path):
    from PIL import Image
    g16 = Image.new("I;16", (200, 100), 65535)
    g16.paste(8000, (50, 40, 150, 60))
    g16.save(tmp_path / "g16.png")
    rgba = Image.new("RGBA", (200, 100), (0, 0, 0, 0))
    rgba.paste((0, 0, 0, 255), (50, 40, 150, 60))
    rgba.save(tmp_path / "t.png")
    for name in ("g16.png", "t.png"):
        out = tmp_path / name.split(".")[0]
        out.mkdir()
        im = Image.open(ocr.prepare(tmp_path / name, out)[0].path)
        assert im.getpixel((5, 5)) > 200 and im.getpixel((100, 50)) < 60, name     # 흰 바탕 · 검은 글자 그대로
    main, extra = Image.new("RGB", (800, 600), "white"), Image.new("RGB", (200, 150), "white")
    main.save(tmp_path / "phone.jpg", format="MPO", save_all=True, append_images=[extra])      # 휴대폰 JPG 안의 보조 그림(MPO)
    out = tmp_path / "mpo"
    out.mkdir()
    assert len(ocr.prepare(tmp_path / "phone.jpg", out)) == 1


def test_broken_image_says_so(tmp_path, monkeypatch):
    from PIL import Image
    Image.new("RGB", (800, 600), "white").save(tmp_path / "ok.jpg", quality=95)
    raw = (tmp_path / "ok.jpg").read_bytes()
    (tmp_path / "cut.jpg").write_bytes(raw[: len(raw) // 2])                    # 덜 받은 사진
    fake_engine(monkeypatch, [])
    with pytest.raises(pc.PersonalCardError, match="그림을 읽지 못했습니다"):
        pc.read_card(tmp_path / "cut.jpg")


def test_scan_with_a_little_text_still_goes_through_ocr(tmp_path, monkeypatch):
    from tests.test_personal_card import simple_pdf
    (tmp_path / "s.pdf").write_bytes(simple_pdf(["Scanned with ScanApp", "page 1"]))
    fake_engine(monkeypatch, [ocr.Page(lines=[[W("2026.11.03", 0, 0, 100), W("가상", 150, 0), W("1,000", 400, 0)]])])
    got = pc.read_card(tmp_path / "s.pdf")
    assert got.ocr and [(r.날짜, int(r.금액)) for r in got.rows] == [("2026-11-03", 1000)]
    monkeypatch.setattr(ocr, "pick_engine", lambda config_dir=None: None)
    with pytest.raises(pc.PersonalCardError, match="이용 건을 하나도.*글자 읽기도 해 봤지만"):
        pc.read_card(tmp_path / "s.pdf")


def test_statement_lines_that_are_not_purchases():
    rows = pc.parse_lines(["결제일 2026.12.25 결제금액 1,234,567", "출금일 2026.12.25 가상은행 1,234,567", "기간 2026.11.01 ~ 2026.11.30",
                           "3 2026.11.03 가상가게 1,000", "취소 2026.11.04 가상가게 1,000"], "x")
    assert [(r.날짜, r.가맹점, int(r.금액)) for r in rows] == [("2026-11-03", "가상가게", 1000), ("2026-11-04", "가상가게", -1000)]


def test_january_statement_keeps_december_in_the_year_before():
    rows = pc.parse_lines(["가상카드 2027년 1월 이용대금 명세서", "12.28 가상식당 33,000", "01.03 가상문구 5,000"], "x")
    assert [r.날짜 for r in rows] == ["2026-12-28", "2027-01-03"]
