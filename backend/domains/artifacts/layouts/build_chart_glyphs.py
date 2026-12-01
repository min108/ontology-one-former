"""Build the offline, 200 dpi Word chart glyphs from the project's SIL-licensed Noto font.

Development only: Python with Pillow, fontTools and Brotli. Production reads the
resulting fixed-size glyph masks and does not depend on the host's font installation.
"""

import io
import struct
import zlib
from pathlib import Path

from fontTools.ttLib import TTFont
from PIL import Image, ImageDraw, ImageFont

ASSETS = Path(__file__).resolve().parent
SOURCE = ASSETS.parents[3] / "frontend/public/fonts/cn-sans-400.woff2"


def build() -> bytes:
    source = TTFont(SOURCE)
    source.flavor = None
    stream = io.BytesIO()
    source.save(stream)
    stream.seek(0)
    face = ImageFont.truetype(stream, 26)
    width, height = 28, 34
    masks = bytearray((width, height))
    palette = [round(i * 15 / 255) for i in range(256)]
    for code in sorted(source.getBestCmap()):
        char = chr(code)
        tile = Image.new("L", (width, height))
        ImageDraw.Draw(tile).text((0, 26), char, fill=255, font=face, anchor="ls")
        advance = max(1, min(width, round(face.getlength(char))))
        masks.extend(struct.pack(">IB", code, advance))
        masks.extend(tile.point(palette).tobytes())
    return zlib.compress(masks, 9)


if __name__ == "__main__":
    (ASSETS / "chart-glyphs.zlib").write_bytes(build())
