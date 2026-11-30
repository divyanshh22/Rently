"""
Generate consistent product thumbnails for seed data.

Creates 800x600 (4:3) images: soft neutral background, accent circle,
simple line-art icon per category and the product name — matching the
design system (no gradients, one accent colour).

Run:  python scripts/generate_seed_images.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PIL import Image, ImageDraw

W, H = 800, 600
BG = (247, 248, 250)          # --surface
ACCENT = (79, 70, 229)        # --accent
ACCENT_SOFT = (238, 242, 255) # accent tint
LINE = (79, 70, 229)

OUT_DIR = Path(__file__).resolve().parents[1] / "uploads" / "products" / "seed"

# product slug -> category icon drawer
PRODUCTS = {
    "macbook-pro-14": "laptop",
    "dell-xps-15": "laptop",
    "sony-a7-iii-kit": "camera",
    "canon-eos-r6": "camera",
    "playstation-5": "controller",
    "nintendo-switch-oled": "controller",
    "office-chair-ergo": "chair",
    "three-seater-sofa": "chair",
    "iphone-14-pro": "phone",
    "ipad-air-5": "phone",
    "mountain-bike-29": "bike",
    "camping-tent-4p": "tent",
    "bosch-drill-set": "drill",
    "angle-grinder": "drill",
    "fender-stratocaster": "guitar",
    "yamaha-psr-keyboard": "guitar",
}

CX, CY = 400, 300   # icon centre (label bar removed — cards show the title)


# ---------------------------------------------------------------- icons
def icon_laptop(d):
    d.rounded_rectangle([CX - 130, CY - 95, CX + 130, CY + 60], radius=10,
                        outline=LINE, width=10)
    d.rectangle([CX - 90, CY - 60, CX + 90, CY + 25], fill=ACCENT_SOFT)
    d.rounded_rectangle([CX - 165, CY + 75, CX + 165, CY + 105], radius=12,
                        outline=LINE, width=10)


def icon_camera(d):
    d.rounded_rectangle([CX - 150, CY - 70, CX + 150, CY + 95], radius=18,
                        outline=LINE, width=10)
    d.polygon([(CX - 60, CY - 70), (CX - 30, CY - 110), (CX + 40, CY - 110),
               (CX + 60, CY - 70)], outline=LINE, width=10)
    d.ellipse([CX - 65, CY - 25, CX + 65, CY + 105], outline=LINE, width=10)
    d.ellipse([CX - 30, CY + 10, CX + 30, CY + 70], fill=ACCENT_SOFT)
    d.ellipse([CX + 95, CY - 45, CX + 125, CY - 15], fill=ACCENT)


def icon_controller(d):
    d.rounded_rectangle([CX - 170, CY - 70, CX + 170, CY + 80], radius=55,
                        outline=LINE, width=10)
    # d-pad
    d.rectangle([CX - 120, CY - 25, CX - 60, CY + 5], fill=LINE)
    d.rectangle([CX - 100, CY - 45, CX - 70, CY + 25], fill=LINE)
    # buttons
    d.ellipse([CX + 55, CY - 45, CX + 95, CY - 5], outline=LINE, width=8)
    d.ellipse([CX + 95, CY + 5, CX + 135, CY + 45], outline=LINE, width=8)


def icon_chair(d):
    d.rounded_rectangle([CX - 90, CY - 140, CX + 30, CY + 10], radius=16,
                        outline=LINE, width=10)
    d.rounded_rectangle([CX - 110, CY + 20, CX + 130, CY + 65], radius=14,
                        fill=ACCENT_SOFT, outline=LINE, width=10)
    d.line([(CX - 85, CY + 65), (CX - 115, CY + 150)], fill=LINE, width=10)
    d.line([(CX + 105, CY + 65), (CX + 135, CY + 150)], fill=LINE, width=10)
    d.line([(CX - 85, CY + 65), (CX - 85, CY + 150)], fill=LINE, width=10)
    d.line([(CX + 105, CY + 65), (CX + 105, CY + 150)], fill=LINE, width=10)


def icon_phone(d):
    d.rounded_rectangle([CX - 80, CY - 140, CX + 80, CY + 150], radius=24,
                        outline=LINE, width=10)
    d.rectangle([CX - 25, CY - 122, CX + 25, CY - 104], fill=LINE)
    d.rounded_rectangle([CX - 55, CY - 75, CX + 55, CY + 110], radius=8,
                        fill=ACCENT_SOFT)


def icon_bike(d):
    r = 85
    d.ellipse([CX - 175, CY - 45, CX - 5, CY + 125], outline=LINE, width=10)
    d.ellipse([CX + 5, CY - 45, CX + 175, CY + 125], outline=LINE, width=10)
    d.line([(CX - 90, CY + 40), (CX - 20, CY - 55)], fill=LINE, width=10)
    d.line([(CX - 20, CY - 55), (CX + 90, CY + 40)], fill=LINE, width=10)
    d.line([(CX - 90, CY + 40), (CX + 40, CY + 40)], fill=LINE, width=10)
    d.line([(CX + 40, CY + 40), (CX + 90, CY - 55)], fill=LINE, width=10)
    d.line([(CX - 45, CY - 55), (CX + 5, CY - 55)], fill=LINE, width=10)
    _ = r


def icon_tent(d):
    d.polygon([(CX, CY - 140), (CX - 170, CY + 130), (CX + 170, CY + 130)],
              outline=LINE, width=10)
    d.polygon([(CX, CY - 60), (CX - 70, CY + 130), (CX + 70, CY + 130)],
              fill=ACCENT_SOFT, outline=LINE, width=8)
    d.line([(CX - 195, CY + 130), (CX + 195, CY + 130)], fill=LINE, width=10)


def icon_drill(d):
    d.rounded_rectangle([CX - 150, CY - 80, CX + 60, CY + 40], radius=16,
                        outline=LINE, width=10)
    d.rectangle([CX + 60, CY - 45, CX + 150, CY - 5], fill=ACCENT_SOFT,
                outline=LINE, width=8)
    d.line([(CX + 150, CY - 25), (CX + 195, CY - 25)], fill=LINE, width=10)
    d.polygon([(CX - 90, CY + 40), (CX - 20, CY + 40), (CX - 45, CY + 140),
               (CX - 95, CY + 140)], outline=LINE, width=10)


def icon_guitar(d):
    d.ellipse([CX - 130, CY - 30, CX + 60, CY + 165], outline=LINE, width=10)
    d.ellipse([CX - 105, CY - 130, CX + 35, CY + 30], outline=LINE, width=10)
    d.rectangle([CX - 55, CY - 210, CX + 5, CY - 100], fill=ACCENT_SOFT,
                outline=LINE, width=8)
    d.ellipse([CX - 55, CY - 45, CX - 5, CY + 5], fill=LINE)
    d.line([(CX - 50, CY - 210), (CX, CY - 110)], fill=LINE, width=6)


ICONS = {
    "laptop": icon_laptop, "camera": icon_camera, "controller": icon_controller,
    "chair": icon_chair, "phone": icon_phone, "bike": icon_bike,
    "tent": icon_tent, "drill": icon_drill, "guitar": icon_guitar,
}


def make_image(slug: str, icon_name: str) -> Path:
    """Icon-only artwork: the card already shows category + title,
    so printing the name again inside the image would duplicate it."""
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)

    # soft accent disc behind the icon (flat colour, no gradient)
    d.ellipse([CX - 215, CY - 215, CX + 215, CY + 215], fill=ACCENT_SOFT)

    ICONS[icon_name](d)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUT_DIR / f"{slug}.jpg"
    img.save(path, "JPEG", quality=88)
    return path


def main():
    written = []
    for slug, icon in PRODUCTS.items():
        written.append(make_image(slug, icon))
    print(f"Generated {len(written)} images in {OUT_DIR}")


if __name__ == "__main__":
    main()
