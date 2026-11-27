"""Génère les visuels de démonstration (aucune image clinique).

Les images sont volontairement abstraites et marquées « DÉMO » : elles servent
uniquement à montrer la mise en page du fil et de la fiche cas.

Usage : python3 tools/make_demo_images.py
"""
from __future__ import annotations

import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "seed_images"
W, H = 1000, 620

LABELS = [
    "NEURO",
    "THORAX",
    "OSTÉO",
    "CARDIO",
    "PÉDIATRIE",
    "NEURO",
    "ÉCHOGRAPHIE",
    "THORAX",
    "OSTÉO",
    "DIVERS",
]

PALETTES = [
    (34, 211, 238),
    (96, 165, 250),
    (251, 191, 36),
    (244, 114, 182),
    (167, 139, 250),
    (45, 212, 191),
    (148, 163, 184),
    (248, 113, 113),
    (163, 230, 53),
    (251, 146, 60),
]

FONT_FILES = [
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/Library/Fonts/Arial Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
]
FONT_REGULAR = [
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/Library/Fonts/Arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
]


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    candidates = FONT_FILES if bold else FONT_REGULAR
    for path in candidates:
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def vertical_gradient(width: int, height: int, top, bottom) -> Image.Image:
    strip = Image.new("RGB", (1, height))
    for y in range(height):
        ratio = y / max(1, height - 1)
        strip.putpixel(
            (0, y),
            tuple(int(top[i] * (1 - ratio) + bottom[i] * ratio) for i in range(3)),
        )
    return strip.resize((width, height), Image.BICUBIC)


def add_glow(base: Image.Image, color, index: int) -> Image.Image:
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    cx = W * (0.46 + 0.03 * (index % 3))
    cy = H * 0.5
    for radius, alpha in ((360, 55), (260, 45), (170, 40)):
        draw.ellipse(
            [cx - radius, cy - radius * 0.68, cx + radius, cy + radius * 0.68],
            fill=(*color, alpha),
        )
    layer = layer.filter(ImageFilter.GaussianBlur(70))
    return Image.alpha_composite(base.convert("RGBA"), layer).convert("RGB")


def add_structures(base: Image.Image, color, index: int) -> Image.Image:
    rng = random.Random(1000 + index)
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    cx, cy = W * 0.5, H * 0.52

    # « champ » principal : une ellipse sombre cerclée.
    draw.ellipse(
        [cx - 300, cy - 205, cx + 300, cy + 205],
        fill=(*[int(c * 0.18) for c in color], 130),
        outline=(*color, 95),
        width=3,
    )
    draw.ellipse(
        [cx - 245, cy - 165, cx + 245, cy + 165],
        outline=(*color, 45),
        width=2,
    )
    draw.ellipse(
        [cx - 175, cy - 118, cx + 175, cy + 118],
        outline=(*color, 30),
        width=1,
    )

    # Structures internes douces.
    for _ in range(7):
        px = cx + rng.uniform(-190, 190)
        py = cy + rng.uniform(-125, 125)
        rx = rng.uniform(18, 62)
        ry = rng.uniform(12, 42)
        alpha = rng.randint(25, 70)
        draw.ellipse(
            [px - rx, py - ry, px + rx, py + ry],
            fill=(*[min(255, int(c * 1.15)) for c in color], alpha),
            outline=(*color, min(150, alpha + 45)),
            width=1,
        )

    # Petites marques brillantes.
    for _ in range(16):
        px = cx + rng.uniform(-250, 250)
        py = cy + rng.uniform(-160, 160)
        size = rng.uniform(1.2, 3.2)
        draw.ellipse(
            [px - size, py - size, px + size, py + size],
            fill=(235, 245, 255, rng.randint(90, 170)),
        )

    layer = layer.filter(ImageFilter.GaussianBlur(2.2))
    return Image.alpha_composite(base.convert("RGBA"), layer).convert("RGB")


def add_grid(base: Image.Image, color) -> Image.Image:
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    step = 50
    for x in range(0, W, step):
        draw.line([(x, 0), (x, H)], fill=(*color, 8), width=1)
    for y in range(0, H, step):
        draw.line([(0, y), (W, y)], fill=(*color, 8), width=1)
    return Image.alpha_composite(base.convert("RGBA"), layer).convert("RGB")


def add_noise(base: Image.Image) -> Image.Image:
    noise = Image.effect_noise((W, H), 17).convert("L")
    noise = Image.merge("RGB", (noise, noise, noise))
    return Image.blend(base, noise, 0.045)


def add_vignette(base: Image.Image) -> Image.Image:
    mask = Image.new("L", (W, H), 0)
    draw = ImageDraw.Draw(mask)
    draw.ellipse([-W * 0.18, -H * 0.3, W * 1.18, H * 1.3], fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(110))
    black = Image.new("RGB", (W, H), (2, 4, 8))
    return Image.composite(base, black, mask)


def add_text(base: Image.Image, label: str, index: int) -> Image.Image:
    draw = ImageDraw.Draw(base)
    small = font(17)
    tiny = font(13)
    big = font(56, bold=True)

    def shadow_text(position, text, fnt, fill):
        x, y = position
        draw.text((x + 2, y + 2), text, font=fnt, fill=(0, 0, 0))
        draw.text((x, y), text, font=fnt, fill=fill)

    shadow_text((38, 30), "RADCASE · DÉMO", small, (220, 235, 250))
    right = "VISUEL NON CLINIQUE"
    bbox = draw.textbbox((0, 0), right, font=tiny)
    shadow_text((W - 38 - (bbox[2] - bbox[0]), 34), right, tiny, (200, 215, 235))

    # Bandeau bas.
    band_top = H - 138
    band = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    band_draw = ImageDraw.Draw(band)
    band_draw.rectangle([0, band_top, W, H], fill=(3, 7, 13, 190))
    base = Image.alpha_composite(base.convert("RGBA"), band).convert("RGB")
    draw = ImageDraw.Draw(base)

    shadow_text((38, band_top + 24), label, big, (245, 250, 255))
    shadow_text(
        (40, band_top + 92),
        "Image générée pour la démonstration — aucune donnée patient",
        tiny,
        (175, 192, 214),
    )
    counter = f"{index:02d} / 10"
    bbox = draw.textbbox((0, 0), counter, font=tiny)
    shadow_text((W - 38 - (bbox[2] - bbox[0]), band_top + 92), counter, tiny, (175, 192, 214))

    # Cadre fin.
    draw.rectangle([0, 0, W - 1, H - 1], outline=(255, 255, 255, 25), width=1)
    return base


def make_image(index: int, label: str, color) -> Image.Image:
    top = (5, 9, 16)
    bottom = tuple(max(3, int(c * 0.10)) for c in color)
    image = vertical_gradient(W, H, top, bottom)
    image = add_glow(image, color, index)
    image = add_structures(image, color, index)
    image = add_grid(image, color)
    image = add_noise(image)
    image = add_vignette(image)
    image = add_text(image, label, index)
    return image


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for index, (label, color) in enumerate(zip(LABELS, PALETTES), start=1):
        image = make_image(index, label, color)
        path = OUT / f"demo_{index:02d}.jpg"
        image.save(path, "JPEG", quality=88, optimize=True, progressive=True)
        print(f"écrit {path.relative_to(ROOT)} ({path.stat().st_size // 1024} Ko)")


if __name__ == "__main__":
    main()
