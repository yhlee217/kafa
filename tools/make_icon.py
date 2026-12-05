"""kafa 프로그램 아이콘(kafa/screen/kafa.ico) 만들기 — 개발용, 한 번. Pillow 가 있어야 한다(설치 의존성 아님).

    python tools/make_icon.py

화면 왼쪽 위 로고와 같은 모양: 청록 둥근 네모 + 흰 K(글꼴 없이 도형으로 — 라이선스 걱정 없음).
"""
from __future__ import annotations

import sys
from pathlib import Path

ACCENT = (14, 106, 98, 255)      # app.html --accent #0e6a62
WHITE = (255, 255, 255, 255)
SIZES = [16, 24, 32, 48, 64, 128, 256]
OUT = Path(__file__).resolve().parents[1] / "kafa" / "screen" / "kafa.ico"


def draw(size: int = 1024):
    from PIL import Image, ImageDraw
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    s = size / 1024
    d.rounded_rectangle([0, 0, size - 1, size - 1], radius=int(220 * s), fill=ACCENT)

    def poly(pts):
        d.polygon([(x * s, y * s) for x, y in pts], fill=WHITE)
    poly([(290, 240), (430, 240), (430, 784), (290, 784)])            # 세로 획
    poly([(430, 450), (600, 240), (765, 240), (430, 650)])            # 위 팔
    poly([(515, 515), (775, 784), (610, 784), (430, 600)])            # 아래 다리
    return img


def main() -> int:
    big = draw()
    big.save(OUT, format="ICO", sizes=[(n, n) for n in SIZES])
    print(f"아이콘: {OUT} ({OUT.stat().st_size:,} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
