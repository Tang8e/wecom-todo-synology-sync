# -*- coding: utf-8 -*-
"""把用户提供的蓝色对勾图片生成 Android 启动图标（奶白色背景）。

需要 Pillow：python -3 或 python 运行环境有 PIL 即可。
输出：android/app/src/main/res/mipmap-*/ic_launcher.png、ic_launcher_round.png、
      mipmap-anydpi-v26/ic_launcher.xml、values/colors.xml
"""
import pathlib
import sys
from PIL import Image, ImageDraw

SRC = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else pathlib.Path(
    r"C:/Users/Administrator/.workbuddy/clipboard-images/clipboard-2026-12-25T07-22-31-129Z-8f114144.png"
)
RES = pathlib.Path(__file__).resolve().parent / "android" / "app" / "src" / "main" / "res"
CREAM = (255, 253, 245, 255)  # 奶白色

DENSITIES = {
    "mdpi": 48,
    "hdpi": 72,
    "xhdpi": 96,
    "xxhdpi": 144,
    "xxxhdpi": 192,
}


def mark_layer() -> Image.Image:
    im = Image.open(SRC).convert("RGBA")
    alpha = im.getchannel("A")
    bbox = alpha.point(lambda x: 255 if x > 4 else 0).getbbox()
    if bbox:
        im = im.crop(bbox)
    return im


def paste_centered(canvas: Image.Image, mark: Image.Image, ratio: float) -> None:
    size = canvas.width
    max_w = max(1, int(size * ratio))
    max_h = max(1, int(size * ratio))
    scale = min(max_w / mark.width, max_h / mark.height)
    w = max(1, round(mark.width * scale))
    h = max(1, round(mark.height * scale))
    scaled = mark.resize((w, h), Image.Resampling.LANCZOS)
    canvas.alpha_composite(scaled, ((size - w) // 2, (size - h) // 2))


def main() -> int:
    mark = mark_layer()
    for density, size in DENSITIES.items():
        d = RES / ("mipmap-" + density)
        d.mkdir(parents=True, exist_ok=True)
        # 方形启动图标
        icon = Image.new("RGBA", (size, size), CREAM)
        paste_centered(icon, mark, 0.76)
        icon.save(d / "ic_launcher.png", "PNG")
        # 圆形启动图标
        circ = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        mask = Image.new("L", (size, size), 0)
        ImageDraw.Draw(mask).ellipse((0, 0, size - 1, size - 1), fill=255)
        base = Image.new("RGBA", (size, size), CREAM)
        paste_centered(base, mark, 0.70)
        circ.paste(base, (0, 0), mask)
        circ.save(d / "ic_launcher_round.png", "PNG")
        print(d.name, size)

    # 自适应图标前景（透明底，仅对勾；放在 66% 安全区内）
    fg = Image.new("RGBA", (432, 432), (0, 0, 0, 0))
    paste_centered(fg, mark, 0.60)
    xx = RES / "mipmap-xxxhdpi"
    xx.mkdir(parents=True, exist_ok=True)
    fg.save(xx / "ic_launcher_foreground.png", "PNG")

    v26 = RES / "mipmap-anydpi-v26"
    v26.mkdir(parents=True, exist_ok=True)
    (v26 / "ic_launcher.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<adaptive-icon xmlns:android="http://schemas.android.com/apk/res/android">\n'
        '    <background android:drawable="@color/ic_launcher_background" />\n'
        '    <foreground android:drawable="@mipmap/ic_launcher_foreground" />\n'
        '</adaptive-icon>\n', encoding="utf-8")
    (v26 / "ic_launcher_round.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<adaptive-icon xmlns:android="http://schemas.android.com/apk/res/android">\n'
        '    <background android:drawable="@color/ic_launcher_background" />\n'
        '    <foreground android:drawable="@mipmap/ic_launcher_foreground" />\n'
        '</adaptive-icon>\n', encoding="utf-8")

    values = RES / "values"
    values.mkdir(parents=True, exist_ok=True)
    (values / "colors.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<resources>\n'
        '    <color name="ic_launcher_background">#FFFDF5</color>\n'
        '</resources>\n', encoding="utf-8")
    print("图标生成完成，奶白色背景 #FFFDF5")
    return 0


if __name__ == "__main__":
    sys.exit(main())
