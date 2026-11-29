"""Compare Wayland screencopies with the nominal 24 px Breeze cursor frames."""

from base64 import b64decode
from io import BytesIO
from pathlib import Path
from struct import unpack_from
from time import sleep

from PIL import Image


def breeze_pixels(path):
    raw = Path(path).read_bytes()
    count, = unpack_from("<I", raw, 12)
    offset = next(offset for kind, size, offset in
                  (unpack_from("<III", raw, 16 + 12 * i) for i in range(count))
                  if kind == 0xfffd0002 and size == 24)
    width, height, hot_x, hot_y = unpack_from("<IIII", raw, offset + 16)
    pixels = unpack_from(f"<{width * height}I", raw, offset + 36)
    return [
        ((i % width - hot_x, i // width - hot_y),
         ((pixel >> 16) & 255, (pixel >> 8) & 255, pixel & 255))
        for i, pixel in enumerate(pixels) if pixel >> 24 == 255
    ]


def check_image(dispatch, in_session, out_dir, icons, label, x, y, *shapes):
    dispatch(f"hl.dsp.cursor.move({{ x = {x}, y = {y} }})")
    sleep(0.6)
    capture = b64decode(in_session(f"grim -c -s 1 -g '{x - 32},{y - 16} 64x64' - | base64 -w0"))
    picture = Image.open(BytesIO(capture)).convert("RGB")
    picture.resize((384, 384), Image.Resampling.NEAREST).save(Path(out_dir) / f"{label}.png")
    scores = {}
    for shape in shapes:
        reference = breeze_pixels(Path(icons) / shape)
        matches = 0
        for (dx, dy), expected in reference:
            actual = picture.getpixel((32 + dx, 16 + dy))
            assert isinstance(actual, tuple)
            matches += max(abs(a - b) for a, b in zip(actual, expected)) <= 2
        scores[shape] = matches / len(reference)
    print(f"Breeze pixels {label}: {scores}")
    assert max(scores.values()) >= 0.96, (label, scores)
