"""스캔 · 사진(글자가 없는 PDF · 그림 파일)의 글자 읽기(OCR) — 이 PC 안에서만.

보안 제0원칙: 카드 명세서는 원천 세무데이터다 — 밖의 글자 읽기 서비스(클라우드 OCR · 클로드)에 보내지 않는다.
여기 엔진은 모두 이 PC 의 프로그램이다(설정 rules.yaml `personal_card.ocr.engine`).
- windows   : Windows 10/11 에 들어 있는 글자 읽기(Windows.Media.Ocr) — Windows PowerShell 로 부른다(따로 설치 없음).
              한국어 Windows 면 한국어 글자 읽기가 이미 깔려 있다. 아버님 PC 기본.
- tesseract : tesseract 프로그램이 깔려 있으면(개발 · 시험 환경 — 한국어 kor 데이터가 있어야 가맹점이 읽힌다).
- auto      : windows → tesseract 순서로 되는 것. off 면 읽지 않는다.
엔진은 단어마다 글자 · 상자(x, y, 너비, 높이)를 준다. 표의 칸이 따로 읽혀도 같은 높이끼리 한 줄로 다시 묶어
'날짜 … 가맹점 … 금액' 줄을 만든다(kafa/personal_card.py 가 글자 PDF 와 같은 방식으로 읽는다).
"""
from __future__ import annotations

import json
import math
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from kafa.config_loader import load_rules
from kafa.quiet import hidden

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp"}
ENGINES = ("windows", "tesseract")


class OcrError(RuntimeError):
    """담당자에게 그대로 보여 줄 문장."""


@dataclass
class Word:
    text: str
    x: float
    y: float
    w: float
    h: float


@dataclass
class Page:
    lines: list = field(default_factory=list)      # 엔진이 묶은 줄 — list[list[Word]]
    angle: float = 0.0                              # 기울기(도) — 엔진이 알려 주면


@dataclass
class Result:
    lines: list[str]
    engine: str
    pages: int


def settings(config_dir: str | None = None) -> dict:
    return dict((load_rules(config_dir).get("personal_card") or {}).get("ocr") or {})


# ── 줄 다시 묶기 ──
def group_lines(page: Page) -> list[str]:
    """엔진이 준 줄들을 같은 높이끼리 한 줄로 — 표의 칸(날짜 · 가맹점 · 금액)이 따로 읽혀도 한 줄이 되게.
    기울어진 스캔은 엔진이 알려 준 각도만큼 되돌려 높이를 잰다."""
    rad = math.radians(page.angle or 0.0)
    cos, sin = math.cos(rad), math.sin(rad)
    pieces = []
    for line in page.lines:
        ws = [w for w in line if str(w.text).strip()]
        if not ws:
            continue
        ys, xs = [], []
        for w in ws:
            cx, cy = w.x + w.w / 2, w.y + w.h / 2
            xs.append(cx * cos + cy * sin)          # -angle 만큼 돌린 좌표
            ys.append(-cx * sin + cy * cos)
        hs = sorted(w.h for w in ws)
        h = hs[len(hs) // 2] or 1.0
        pieces.append({"y": sum(ys) / len(ys), "x": min(xs), "h": h, "text": _join(ws, h)})
    if not pieces:
        return []
    hs = sorted(p["h"] for p in pieces)
    tol = (hs[len(hs) // 2] or 1.0) * 0.55
    pieces.sort(key=lambda p: (p["y"], p["x"]))
    rows: list[list[dict]] = []
    for p in pieces:
        if rows and abs(p["y"] - sum(q["y"] for q in rows[-1]) / len(rows[-1])) <= tol:
            rows[-1].append(p)
        else:
            rows.append([p])
    return [" ".join(q["text"] for q in sorted(r, key=lambda q: q["x"])) for r in rows]


def _hangul(ch: str) -> bool:
    return "\uac00" <= ch <= "\ud7a3"


def _join(words: list[Word], h: float) -> str:
    """엔진이 준 차례 그대로 잇는다. 한글 글자를 낱자마다 따로 주는 엔진이 있어(tesseract) 한글끼리 거의 붙어 있으면
    띄우지 않는다('가 상 편의점' → '가상편의점'). 금액의 천 단위가 바로 옆에 따로 읽히면('33' '000') 쉼표로 잇는다 —
    상자 사이가 좁을 때만(칸이 다른 숫자 '33,000  330' 은 멀리 떨어져 있어 잇지 않는다). 영문은 늘 띄운다."""
    out = words[0].text.strip()
    for prev, w in zip(words, words[1:]):
        t = w.text.strip()
        gap = w.x - (prev.x + prev.w)
        a, b = out[-1:], t[:1]
        if gap < h * 0.4 and _hangul(b) and (_hangul(a) or a.isdigit()):          # '가 상' · '2026 년'
            out += t
        elif gap < h * 0.6 and re.fullmatch(r"-?\d{1,3}", prev.text.strip()) and re.fullmatch(r"\d{3}원?", t) \
                and not re.search(r"[\d,.]", out[:-len(prev.text.strip())][-1:] or " "):
            out += "," + t                                                         # '33' '000' → '33,000'
        else:
            out += " " + t
    return out


_DIGITISH = re.compile(r"^[\dOoIl|.,\-/:₩원]+$")


def fix_digits(line: str) -> str:
    """글자 읽기가 숫자에서 흔히 틀리는 것만 — 숫자 칸(숫자 · 구분 기호뿐인 덩어리)에서 O→0, l·I·|→1,
    '12.000'(천 단위 점) → '12,000', '12, 000'(쉼표 뒤 띄어 읽음) → '12,000', 점이 빠진 날짜 '2026.1105' → '2026.11.05',
    ₩ 떼기. 가맹점 글자는 건드리지 않는다. 쉼표 없이 띄어 읽은 '33 000' 은 상자 사이를 아는 _join 이 잇는다."""
    line = re.sub(r"(\d),\s+(\d{3})(?!\d)", r"\1,\2", line)
    out = []
    for tok in line.split():
        if _DIGITISH.match(tok) and sum(c.isdigit() for c in tok) >= 2:
            tok = tok.translate(str.maketrans({"O": "0", "o": "0", "I": "1", "l": "1", "|": "1", "₩": ""}))
            d = re.fullmatch(r"(20\d{2})[./\-]?(\d{2})[./\-]?(\d{2})\.?", tok)      # 점 하나 빠진 날짜 '2026.1105' · '20261105'
            if d and 1 <= int(d.group(2)) <= 12 and 1 <= int(d.group(3)) <= 31:
                tok = f"{d.group(1)}.{d.group(2)}.{d.group(3)}"
            if not re.fullmatch(r"\d{2,4}\.\d{1,2}\.\d{1,2}\.?", tok):     # 날짜(2026.12.01 · 26.12.01)는 그대로
                tok = re.sub(r"(?<=\d)\.(?=\d{3}(?!\d))", ",", tok)
        out.append(tok)
    return " ".join(out)


# ── 그림 준비(PDF 쪽 → 그림, 사진 돌림 · 흑백 · 크기 · 조각) ──
@dataclass
class Shot:
    """엔진에 줄 그림 한 장 — 쪽(page)의 한 조각. 조각의 단어 좌표 + dy = 쪽 좌표, 가운데가 keep 안에 드는 단어만 쓴다."""
    path: Path
    page: int
    dy: float = 0.0
    keep: tuple = (float("-inf"), float("inf"))


def _pil():
    try:
        from PIL import Image, ImageOps
    except ImportError as e:
        raise OcrError("그림을 다루는 부품(Pillow)이 없습니다. 프로그램을 업데이트한 뒤 다시 해 주세요.") from e
    return Image, ImageOps


def _too_many(path: Path, n: int, max_pages: int):
    if n > max_pages:
        raise OcrError(f"{path.name}: {n}쪽 — 한 번에 {max_pages}쪽까지 읽습니다. 나눠서 넣어 주세요.")


def _broken(path: Path) -> OcrError:
    return OcrError(f"{path.name}: 그림을 읽지 못했습니다(깨졌거나 덜 받은 파일). 다시 받아 넣어 주세요.")


def _pdf_pages(path: Path, dpi: int, max_pages: int, max_px: int):
    """PDF 쪽을 하나씩 그림으로(메모리에 한 쪽만). 긴 변은 max_px 를 넘지 않게."""
    try:
        import pypdfium2 as pdfium
    except ImportError:
        pdfium = None
    if pdfium is not None:
        try:
            doc = pdfium.PdfDocument(str(path))
        except Exception as e:  # noqa: BLE001 — 깨진 · 암호 걸린 PDF
            raise OcrError(f"{path.name}: PDF 를 열지 못했습니다(암호가 걸렸거나 깨진 파일).") from e
        try:
            _too_many(path, len(doc), max_pages)
            for i in range(len(doc)):
                try:
                    page = doc[i]
                    w, h = page.get_size()
                    scale = min(dpi / 72, max_px / max(w, h, 1))
                    yield page.render(scale=scale).to_pil()
                except OcrError:
                    raise
                except Exception as e:  # noqa: BLE001
                    raise _broken(path) from e
        finally:
            doc.close()
        return
    from pypdf import PdfReader                       # 그리는 부품이 없으면 쪽마다 가장 큰 그림을 꺼낸다(스캔 PDF 는 쪽 = 그림 하나)
    try:
        reader = PdfReader(str(path))
        _too_many(path, len(reader.pages), max_pages)
        for p in reader.pages:
            imgs = []
            for im in p.images:
                try:
                    imgs.append(im.image)
                except Exception:  # noqa: BLE001 — 못 푸는 압축(JBIG2 등)
                    continue
            if imgs:
                yield max(imgs, key=lambda i: i.size[0] * i.size[1])
    except OcrError:
        raise
    except Exception as e:  # noqa: BLE001
        raise OcrError(f"{path.name}: PDF 를 열지 못했습니다(암호가 걸렸거나 깨진 파일).") from e


def _image_frames(path: Path, max_pages: int):
    """그림 파일 → 쪽. 여러 쪽은 TIFF 만(휴대폰 JPG 안의 보조 그림 · 미리보기는 쪽이 아니다)."""
    Image, ImageOps = _pil()
    try:
        im = Image.open(path)
        n = getattr(im, "n_frames", 1) if (im.format or "").upper() == "TIFF" else 1
        _too_many(path, n, max_pages)
        for i in range(n):
            im.seek(i)
            yield ImageOps.exif_transpose(im.copy())     # 휴대폰 사진의 돌림 정보
    except OcrError:
        raise
    except Exception as e:  # noqa: BLE001 — 열리지 않거나 덜 받은 그림
        raise _broken(path) from e


def _gray(im):
    """흑백(L)으로 — 16비트 흑백은 눈금을 줄이고, 투명한 바탕은 흰 바탕으로(그대로 바꾸면 새하얗거나 새까매진다)."""
    Image, _ = _pil()
    if im.mode in ("I;16", "I;16B", "I;16L", "I"):
        lo, hi = im.getextrema()
        span = max(hi - lo, 1)
        return im.point(lambda v: (v - lo) * 255 / span).convert("L") if im.mode == "I" else \
            im.convert("I").point(lambda v: (v - lo) * 255 / span).convert("L")
    if im.mode in ("RGBA", "LA", "PA") or (im.mode == "P" and "transparency" in im.info):
        rgba = im.convert("RGBA")
        bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        bg.alpha_composite(rgba)
        return bg.convert("L")
    return im.convert("L")


TILE_OVERLAP = 200


def prepare(path: str | Path, out_dir: Path, *, dpi: int = 300, max_side: int = 0, max_pages: int = 30,
            max_px: int = 6000) -> list[Shot]:
    """PDF 쪽 · 그림 파일 → 흑백 PNG 조각들. max_side(Windows 글자 읽기의 한도)가 있으면 너비는 그만큼으로 줄이고,
    더 긴 세로는 줄이지 않고 겹치게 잘라 읽는다(긴 휴대폰 캡처의 글자가 뭉개지지 않게). 쪽은 하나씩 그려 메모리를 아낀다."""
    src = Path(path)
    Image, _ = _pil()
    frames = _pdf_pages(src, dpi, max_pages, max_px) if src.suffix.lower() == ".pdf" else _image_frames(src, max_pages)
    shots: list[Shot] = []
    for no, im in enumerate(frames, 1):
        try:
            im = _gray(im)
            if max(im.size) > max_px:                   # 아주 큰 그림은 먼저 줄인다
                k = max_px / max(im.size)
                im = im.resize((max(1, int(im.size[0] * k)), max(1, int(im.size[1] * k))), Image.LANCZOS)
            if max_side and im.size[0] > max_side:
                k = max_side / im.size[0]
                im = im.resize((max_side, max(1, int(im.size[1] * k))), Image.LANCZOS)
            height = im.size[1]
            if not max_side or height <= max_side:
                p = out_dir / f"page_{no:03d}_01.png"
                im.save(p)
                shots.append(Shot(p, no))
                continue
            step = max_side - TILE_OVERLAP
            tops = list(range(0, max(height - max_side, 0) + 1, step))
            if tops[-1] + max_side < height:
                tops.append(height - max_side)
            for t, top in enumerate(tops):
                lo = float("-inf") if t == 0 else top + TILE_OVERLAP / 2
                hi = float("inf") if t == len(tops) - 1 else tops[t + 1] + TILE_OVERLAP / 2
                p = out_dir / f"page_{no:03d}_{t + 1:02d}.png"
                im.crop((0, top, im.size[0], top + max_side)).save(p)
                shots.append(Shot(p, no, dy=float(top), keep=(lo, hi)))
        except OcrError:
            raise
        except Exception as e:  # noqa: BLE001
            raise _broken(src) from e
    return shots


def merge_shots(shots: list[Shot], pages: list[Page]) -> list[Page]:
    """조각마다 읽은 것 → 쪽마다 하나로(겹친 곳은 가운데가 그 조각 몫인 단어만)."""
    if len(pages) != len(shots):
        raise OcrError(f"글자 읽기 결과가 그림 수와 맞지 않습니다({len(pages)}/{len(shots)}).")
    out: dict[int, Page] = {}
    for shot, pg in zip(shots, pages):
        page = out.setdefault(shot.page, Page(angle=pg.angle))
        for line in pg.lines:
            kept = [Word(w.text, w.x, w.y + shot.dy, w.w, w.h) for w in line
                    if shot.keep[0] <= w.y + shot.dy + w.h / 2 < shot.keep[1]]
            if kept:
                page.lines.append(kept)
    return [out[k] for k in sorted(out)]


# ── 엔진: Windows 내장 글자 읽기 ──
_PS = r"""
param([string]$Dir, [string]$Out, [string]$Lang)
$ErrorActionPreference = 'Stop'
function Done($obj) { [IO.File]::WriteAllText($Out, (ConvertTo-Json -InputObject $obj -Depth 8 -Compress), (New-Object Text.UTF8Encoding($false))) }
try {
  Add-Type -AssemblyName System.Runtime.WindowsRuntime
  $null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
  $null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
  $null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics, ContentType = WindowsRuntime]
  $null = [Windows.Globalization.Language, Windows.Globalization, ContentType = WindowsRuntime]
  $asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
      $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
  function Await($op, [Type]$t) { $task = $asTask.MakeGenericMethod($t).Invoke($null, @($op)); $null = $task.Wait(-1); $task.Result }
  $engine = $null
  if ($Lang) {
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language]::new($Lang))
    if ($null -eq $engine) {
      $pre = $Lang.Split('-')[0]
      foreach ($l in [Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages) {
        if ($null -eq $engine -and $l.LanguageTag.Split('-')[0] -eq $pre) { $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($l) }
      }
    }
  }
  if ($null -eq $engine) { Done @{ error = 'nolang'; langs = @([Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages | ForEach-Object { $_.LanguageTag }) }; exit 0 }
  $pages = New-Object System.Collections.ArrayList
  foreach ($f in (Get-ChildItem -LiteralPath $Dir -Filter '*.png' | Sort-Object Name)) {
    $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($f.FullName)) ([Windows.Storage.StorageFile])
    $stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
    $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
    $res = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
    $lines = New-Object System.Collections.ArrayList
    foreach ($ln in $res.Lines) {
      $words = New-Object System.Collections.ArrayList
      foreach ($w in $ln.Words) { $r = $w.BoundingRect; $null = $words.Add(@{ t = $w.Text; x = $r.X; y = $r.Y; w = $r.Width; h = $r.Height }) }
      $null = $lines.Add(@{ words = $words })
    }
    $angle = 0.0
    if ($null -ne $res.TextAngle) { $angle = [double]$res.TextAngle }
    $null = $pages.Add(@{ angle = $angle; lines = $lines })
    $stream.Dispose()
  }
  Done @{ max = [Windows.Media.Ocr.OcrEngine]::MaxImageDimension; pages = $pages }
} catch { Done @{ error = 'fail'; message = $_.Exception.Message } }
"""


def _as_list(v) -> list:
    if v is None:
        return []
    return v if isinstance(v, list) else [v]       # PowerShell 은 한 개짜리 배열을 풀어 버릴 때가 있다


def parse_windows(data: dict) -> list[Page]:
    """Windows 글자 읽기 결과(JSON) → Page 목록. 오류면 OcrError."""
    if data.get("error") == "nolang":
        have = ", ".join(_as_list(data.get("langs"))) or "없음"
        raise OcrError("이 PC 의 Windows 에 한국어 글자 읽기가 없습니다(있는 언어: " + have + "). "
                       "설정 › 시간 및 언어 › 언어 › 한국어 › 언어 옵션에서 '광학 문자 인식'을 설치한 뒤 다시 해 주세요.")
    if data.get("error"):
        raise OcrError(f"Windows 글자 읽기가 실패했습니다: {data.get('message') or data.get('error')}")
    pages = []
    for pg in _as_list(data.get("pages")):
        lines = []
        for ln in _as_list((pg or {}).get("lines")):
            words = [Word(str(w.get("t") or ""), float(w.get("x") or 0), float(w.get("y") or 0), float(w.get("w") or 0),
                          float(w.get("h") or 0)) for w in _as_list((ln or {}).get("words")) if isinstance(w, dict)]
            if words:
                lines.append(words)
        pages.append(Page(lines=lines, angle=float((pg or {}).get("angle") or 0)))
    return pages


def windows_ok() -> bool:
    return sys.platform.startswith("win") and bool(shutil.which("powershell"))


def run_windows(folder: Path, *, language: str = "ko", timeout: int = 300) -> list[Page]:
    script = folder / "_ocr.ps1"
    out = folder / "_ocr.json"
    script.write_text(_PS, encoding="utf-8-sig")      # BOM — Windows PowerShell 5.1 이 한글 · 기호를 바르게 읽게
    cmd = ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(script),
           "-Dir", str(folder), "-Out", str(out), "-Lang", language]
    try:
        subprocess.run(cmd, capture_output=True, timeout=timeout, check=False, **hidden())
    except subprocess.TimeoutExpired as e:
        raise OcrError("Windows 글자 읽기가 너무 오래 걸립니다 — 쪽을 나눠서 넣어 주세요.") from e
    except OSError as e:
        raise OcrError(f"Windows 글자 읽기를 부르지 못했습니다: {e}") from e
    if not out.exists():
        raise OcrError("Windows 글자 읽기가 결과를 내지 않았습니다(이 Windows 에서 쓸 수 없는 것 같습니다).")
    return parse_windows(json.loads(out.read_text(encoding="utf-8-sig") or "{}"))


# ── 엔진: tesseract(개발 · 시험 환경) ──
def tesseract_langs() -> set[str]:
    try:
        p = subprocess.run(["tesseract", "--list-langs"], capture_output=True, text=True, timeout=30, check=False, **hidden())
    except (OSError, subprocess.TimeoutExpired):
        return set()
    return {ln.strip() for ln in (p.stdout + p.stderr).splitlines()[1:] if ln.strip() and " " not in ln.strip()}


def parse_tsv(text: str) -> Page:
    """tesseract TSV → Page(엔진의 줄 = 블록 · 문단 · 줄 번호)."""
    lines: dict[tuple, list[Word]] = {}
    rows = text.splitlines()
    head = rows[0].split("\t") if rows else []
    for raw in rows[1:]:
        cells = raw.split("\t")
        if len(cells) != len(head):
            continue
        r = dict(zip(head, cells))
        if r.get("level") != "5" or not (r.get("text") or "").strip():
            continue
        key = (r.get("page_num"), r.get("block_num"), r.get("par_num"), r.get("line_num"))
        lines.setdefault(key, []).append(Word(r["text"].strip(), float(r["left"]), float(r["top"]), float(r["width"]),
                                              float(r["height"])))
    return Page(lines=list(lines.values()))


def tesseract_ok() -> bool:
    return bool(shutil.which("tesseract"))


def run_tesseract(images: list[Path], *, timeout: int = 300) -> list[Page]:
    """그림마다 Page 하나(차례 그대로)."""
    langs = tesseract_langs()
    lang = "+".join(x for x in ("kor", "eng") if x in langs) or "eng"
    pages = []
    for img in images:
        try:
            p = subprocess.run(["tesseract", str(img), "stdout", "-l", lang, "--psm", "6", "tsv"], capture_output=True,
                               timeout=timeout, check=False, **hidden())
        except (OSError, subprocess.TimeoutExpired) as e:
            raise OcrError(f"tesseract 글자 읽기가 실패했습니다: {e}") from e
        if p.returncode != 0:
            raise OcrError("tesseract 글자 읽기가 실패했습니다: " + p.stderr.decode("utf-8", "replace")[-300:])
        pages.append(parse_tsv(p.stdout.decode("utf-8", "replace")))
    return pages


# ── 바깥에서 부르는 것 ──
def pick_engine(config_dir: str | None = None) -> str | None:
    """쓸 엔진 이름 — 없으면 None."""
    want = str(settings(config_dir).get("engine") or "auto").strip().lower()
    if want == "off":
        return None
    order = ENGINES if want == "auto" else (want,)
    for name in order:
        if name == "windows" and windows_ok():
            return "windows"
        if name == "tesseract" and tesseract_ok():
            return "tesseract"
    return None


def read(path: str | Path, *, config_dir: str | None = None) -> Result:
    """스캔 PDF · 사진 → 줄 글자(쪽 순서). 엔진이 없거나 실패하면 OcrError(담당자에게 그대로 보여 줄 문장)."""
    src = Path(path)
    cfg = settings(config_dir)
    engine = pick_engine(config_dir)
    if engine is None:
        raise OcrError(f"{src.name}: 글자가 없는 스캔 · 사진입니다 — 이 PC 에서 글자 읽기를 쓸 수 없어 읽지 못합니다. "
                       "카드사 엑셀로 받아 주세요.")
    dpi = int(cfg.get("dpi") or 300)
    max_pages = int(cfg.get("max_pages") or 30)
    max_side = int(cfg.get("windows_max_side") or 2600) if engine == "windows" else 0
    with tempfile.TemporaryDirectory(prefix="kafa-ocr-") as d:
        folder = Path(d)
        shots = prepare(src, folder, dpi=dpi, max_side=max_side, max_pages=max_pages, max_px=int(cfg.get("max_pixels") or 6000))
        if not shots:
            raise OcrError(f"{src.name}: 읽을 그림이 없습니다.")
        if engine == "windows":
            raw = run_windows(folder, language=str(cfg.get("language") or "ko"))
        else:
            raw = run_tesseract([x.path for x in shots])
    pages = merge_shots(shots, raw)
    lines = [fix_digits(ln) for pg in pages for ln in group_lines(pg)]
    return Result(lines=[ln for ln in lines if ln.strip()], engine=engine, pages=len(pages))
