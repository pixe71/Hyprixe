"""Check the pixels drawn by the shared Rofi wallpaper panel."""

from base64 import b64encode
from typing import cast


def check_rofi_previews():
    marker = (19, 31, 253)
    formats = {
        "16-9": (768, 432), "16-10": (768, 480), "21-9": (840, 360),
        "4-3": (720, 540), "portrait": (432, 768), "square": (600, 600),
    }
    directory = in_session('mktemp -d "$XDG_RUNTIME_DIR/hyprixe-rofi-preview.XXXXXXXX"').strip()

    def store(name, image):
        png = BytesIO()
        image.save(png, "PNG")
        path = f"{directory}/{name}.png"
        data = b64encode(png.getvalue()).decode()
        in_session(f"printf %s {quote(data)} | base64 -d > {quote(path)}")
        return path

    solid = store("solid", Image.new("RGB", (320, 240), marker))
    gradients = {}
    vertical = Image.linear_gradient("L").point(lambda value: 16 + value * 223 // 255)
    for name, size in formats.items():
        gradients[name] = store(name, Image.merge("RGB", (
            vertical.transpose(Image.Transpose.ROTATE_90).resize(size),
            vertical.resize(size), Image.new("L", size, marker[2]),
        )))

    def capture(menu, filename, label, panel):
        theme = f'wallpaper-panel {{ background-image: url("{filename}", height); }}'
        command = f'rofi -hyprixe-launcher -config "$XDG_CONFIG_HOME/hypr/rofi/config-{menu}.rasi" '
        command += "-theme-str " + quote(theme)
        if menu == "launcher":
            command += " -show drun"
        else:
            command = "printf '%s\\n' 'Example window' | " + command + " -dmenu -i"
        start_in_session(command)
        wait_session(layer("rofi"))
        try:
            for _ in range(10):
                image = screenshot(label)
                if panel is None:
                    delta = ImageChops.difference(image, Image.new("RGB", image.size, marker))
                    red, green, blue = delta.split()
                    mask = ImageChops.lighter(ImageChops.lighter(red, green), blue)
                    bounds = mask.point(lambda value: 255 if value <= 2 else 0).getbbox()
                    if bounds and bounds[2] - bounds[0] > 120 and bounds[3] - bounds[1] > 120:
                        return bounds
                else:
                    left, top, right, bottom = panel
                    pixel = image.getpixel((right - 20, (top + bottom) // 2))
                    if isinstance(pixel, tuple) and abs(pixel[2] - marker[2]) <= 2:
                        return image
                sleep(0.3)
            raise AssertionError(f"Rofi did not paint the wallpaper in {label}")
        finally:
            machine.send_key("esc")
            wait_session(layer("rofi", 0))

    monitor = json.loads(in_session("hyprctl monitors -j"))[0]
    original = monitor["width"], monitor["height"]
    alternate = (1024, 768) if original != (1024, 768) else (1280, 800)

    def resolution(size):
        width, height = size
        config = (f'hl.monitor({{ output = {json.dumps(monitor["name"])}, '
                  f'mode = "{width}x{height}@60", position = "auto", scale = 1 }})')
        in_session("hyprctl eval " + quote(config))
        wait_session(f"hyprctl monitors -j | jq -e '.[0] | .width == {width} and .height == {height}'")

    for screen in (original, alternate):
        if screen != original:
            resolution(screen)
        for menu in ("launcher", "windows"):
            prefix = f"rofi-cover-{screen[0]}x{screen[1]}-{menu}"
            panel = capture(menu, solid, prefix + "-bounds", None)
            left, top, right, bottom = panel
            width, height = right - left, bottom - top
            for name, (source_width, source_height) in formats.items():
                image = capture(menu, gradients[name], prefix + "-" + name, panel)
                cover = max(width / source_width, height / source_height)
                for x in (8, width // 3, 2 * width // 3, width - 8):
                    for y in (16, height // 2, height - 16):
                        sx = 0.5 + (x + 0.5 - width / 2) / (cover * source_width)
                        sy = 0.5 + (y + 0.5 - height / 2) / (cover * source_height)
                        expected = (16 + 223 * sx, 16 + 223 * sy, marker[2])
                        actual = cast(tuple[int, int, int], image.getpixel((left + x, top + y)))
                        assert max(abs(a - b) for a, b in zip(actual, expected)) <= 5, (
                            prefix, name, (x, y), actual, expected,
                        )
                print(f"Rofi centered cover verified for {prefix}-{name}")
