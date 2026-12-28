"""Generate a true multi-size Windows .ico and web favicon from icon.png."""

import io
import os
import struct
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "icon.png")
ICO = os.path.join(HERE, "icon.ico")
FAVICON = os.path.join(HERE, "favicon.png")
SIZES = [16, 24, 32, 48, 64, 128, 256]


def build_ico(source: Image.Image, sizes: list[int]) -> bytes:
    """Write an ICO container with one PNG-compressed frame per size."""
    images = []
    for size in sizes:
        buf = io.BytesIO()
        source.resize((size, size), Image.Resampling.LANCZOS).save(buf, format="PNG")
        data = buf.getvalue()
        images.append((size, data))

    out = io.BytesIO()
    # ICONDIR: reserved=0, type=1 (icon), count
    out.write(struct.pack("<HHH", 0, 1, len(images)))
    offset = 6 + 16 * len(images)
    for size, data in images:
        dim = 0 if size == 256 else size
        out.write(struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(data), offset))
        offset += len(data)
    for _size, data in images:
        out.write(data)
    return out.getvalue()


def main():
    im = Image.open(SRC).convert("RGBA")
    with open(ICO, "wb") as f:
        f.write(build_ico(im, SIZES))
    im.resize((32, 32), Image.Resampling.LANCZOS).save(FAVICON, format="PNG")

    raw = open(ICO, "rb").read()
    _res, _typ, count = struct.unpack_from("<HHH", raw, 0)
    entries = [(raw[6 + i * 16] or 256, raw[7 + i * 16] or 256) for i in range(count)]
    print("ICO entries:", entries)
    print("Wrote", ICO, "and", FAVICON)


if __name__ == "__main__":
    main()
