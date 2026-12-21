"""Draw the Inkfont application icon (assets/app.ico)."""

import os

from PIL import Image, ImageDraw, ImageFilter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "assets", "app.ico")
S = 4  # supersampling


def rounded(draw, box, radius, fill):
    draw.rounded_rectangle(box, radius=radius, fill=fill)


def main():
    size = 256 * S
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    # dark rounded tile
    rounded(d, (8 * S, 8 * S, 248 * S, 248 * S), 52 * S, (10, 16, 26, 255))
    # subtle inner edge
    d.rounded_rectangle((9 * S, 9 * S, 247 * S, 247 * S), radius=51 * S,
                        outline=(40, 56, 78, 255), width=2 * S)

    # ink drop / nib
    drop = [
        (128 * S, 38 * S),
        (163 * S, 86 * S),
        (188 * S, 128 * S),
        (190 * S, 157 * S),
        (178 * S, 188 * S),
        (153 * S, 209 * S),
        (128 * S, 217 * S),
        (103 * S, 209 * S),
        (78 * S, 188 * S),
        (66 * S, 157 * S),
        (68 * S, 128 * S),
        (93 * S, 86 * S),
    ]
    d.polygon(drop, fill=(122, 166, 255, 255))
    # top-left highlight
    d.polygon([(128 * S, 44 * S), (112 * S, 88 * S), (128 * S, 120 * S),
               (144 * S, 88 * S)], fill=(176, 204, 255, 255))
    # pen stroke inside
    d.arc((78 * S, 88 * S, 178 * S, 208 * S), 205, 330,
          fill=(13, 22, 38, 255), width=9 * S)
    d.arc((92 * S, 106 * S, 164 * S, 188 * S), 230, 315,
          fill=(255, 255, 255, 140), width=3 * S)

    img = img.resize((256, 256), Image.LANCZOS)
    # soft outer shade
    shadow = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    sd.rounded_rectangle((12, 12, 244, 244), radius=50, fill=(0, 0, 0, 90))
    shadow = shadow.filter(ImageFilter.GaussianBlur(9))
    base = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    base.alpha_composite(shadow)
    base.alpha_composite(img)

    base.save(OUT, sizes=[(16, 16), (24, 24), (32, 32), (48, 48),
                          (64, 64), (128, 128), (256, 256)])
    print("icon:", OUT)


if __name__ == "__main__":
    main()
