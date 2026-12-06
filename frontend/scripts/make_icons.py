"""Draw Vitta's app icons (a "V" on the forest-green square) as PNGs.

The V is drawn as two strokes rather than set in a font, so the icon has no font licensing
question and stays crisp at small sizes. Re-run after changing colours:

    python scripts/make_icons.py      (needs Pillow)
"""

from pathlib import Path

from PIL import Image, ImageDraw

FOREST = (33, 76, 59)
PAPER = (244, 240, 232)
LIME = (200, 227, 107)
ROOT = Path(__file__).resolve().parent.parent
SCALE = 4  # draw large, then downsample, for smooth edges


def draw(size: int, *, maskable: bool, rounded: bool) -> Image.Image:
    big = size * SCALE
    image = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    pen = ImageDraw.Draw(image)
    if rounded:
        pen.rounded_rectangle((0, 0, big - 1, big - 1), radius=round(big * 0.22), fill=FOREST)
    else:
        pen.rectangle((0, 0, big, big), fill=FOREST)
    # Maskable icons can be cropped to a circle by the OS: keep the V in the middle 60%.
    span = 0.42 if maskable else 0.56
    width = big * span
    left, right = (big - width) / 2, (big + width) / 2
    top, bottom = big * (0.5 - span * 0.46), big * (0.5 + span * 0.46)
    stroke = big * span * 0.19
    middle = big / 2
    # One filled shape: outer edges down to a single point, inner edges to a raised notch.
    pen.polygon(
        [
            (left, top),
            (left + stroke, top),
            (middle, bottom - stroke * 1.7),
            (right - stroke, top),
            (right, top),
            (middle, bottom),
        ],
        fill=PAPER,
    )
    dot = stroke * 0.42
    cx, cy = right + dot * 0.3, top - dot * 1.9
    pen.ellipse((cx - dot, cy - dot, cx + dot, cy + dot), fill=LIME)
    return image.resize((size, size), Image.LANCZOS)


def main() -> None:
    icons = ROOT / "public" / "icons"
    icons.mkdir(parents=True, exist_ok=True)
    draw(192, maskable=False, rounded=True).save(icons / "icon-192.png")
    draw(512, maskable=False, rounded=True).save(icons / "icon-512.png")
    draw(512, maskable=True, rounded=False).save(icons / "maskable-512.png")
    # Next.js file conventions: app/icon.png (favicon) and app/apple-icon.png (home screen).
    draw(64, maskable=False, rounded=True).save(ROOT / "app" / "icon.png")
    draw(180, maskable=False, rounded=False).convert("RGB").save(ROOT / "app" / "apple-icon.png")
    print("icons written")


if __name__ == "__main__":
    main()
