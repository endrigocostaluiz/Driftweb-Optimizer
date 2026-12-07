"""Generate high-DPI multi-resolution Windows icon for Driftweb Optimizer."""

from __future__ import annotations

from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter


def _lerp_color(c1: tuple[int, int, int, int], c2: tuple[int, int, int, int], t: float) -> tuple[int, int, int, int]:
    t = max(0.0, min(1.0, t))
    return tuple(int(round(a + (b - a) * t)) for a, b in zip(c1, c2))  # type: ignore[return-value]


def _vertical_gradient(size: int, top: tuple[int, int, int, int], bottom: tuple[int, int, int, int]) -> Image.Image:
    grad = Image.new("RGBA", (size, size))
    px = grad.load()
    for y in range(size):
        col = _lerp_color(top, bottom, y / max(1, size - 1))
        for x in range(size):
            px[x, y] = col
    return grad


def _diagonal_gradient(size: int, start: tuple[int, int, int, int], end: tuple[int, int, int, int]) -> Image.Image:
    grad = Image.new("RGBA", (size, size))
    px = grad.load()
    denom = max(1, 2 * (size - 1))
    for y in range(size):
        for x in range(size):
            t = (x + y) / denom
            px[x, y] = _lerp_color(start, end, t)
    return grad


def build_icon_image(master_size: int = 1024) -> Image.Image:
    s = master_size

    # 1. Outer rounded squircle mask
    margin = int(s * 0.06)
    radius = int(s * 0.22)
    mask = Image.new("L", (s, s), 0)
    mask_draw = ImageDraw.Draw(mask)
    mask_draw.rounded_rectangle((margin, margin, s - margin, s - margin), radius=radius, fill=255)

    # 2. Dark obsidian background gradient inside squircle
    bg = _vertical_gradient(s, (10, 16, 30, 255), (17, 29, 50, 255))
    squircle = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    squircle.paste(bg, (0, 0), mask)

    # 3. Soft emerald + cyan radial ambient glow inside squircle
    glow = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(glow)
    gdraw.ellipse((int(s * 0.14), int(s * 0.08), int(s * 0.78), int(s * 0.72)), fill=(16, 185, 129, 75))
    gdraw.ellipse((int(s * 0.30), int(s * 0.32), int(s * 0.90), int(s * 0.92)), fill=(56, 189, 248, 65))
    glow = glow.filter(ImageFilter.GaussianBlur(radius=int(s * 0.11)))
    squircle = Image.alpha_composite(squircle, Image.composite(glow, Image.new("RGBA", (s, s), (0, 0, 0, 0)), mask))

    # 4. Crisp subtle rim highlight
    rim = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    rdraw = ImageDraw.Draw(rim)
    stroke_w = max(2, int(s * 0.014))
    rdraw.rounded_rectangle(
        (margin + stroke_w // 2, margin + stroke_w // 2, s - margin - stroke_w // 2, s - margin - stroke_w // 2),
        radius=radius,
        outline=(110, 231, 210, 88),
        width=stroke_w,
    )
    squircle = Image.alpha_composite(squircle, rim)

    # 5. Subtle circular optimization ring behind the lightning bolt
    ring = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    ring_draw = ImageDraw.Draw(ring)
    ring_pad = int(s * 0.21)
    ring_w = max(3, int(s * 0.028))
    ring_draw.arc((ring_pad, ring_pad, s - ring_pad, s - ring_pad), start=-45, end=215, fill=(56, 189, 248, 95), width=ring_w)
    ring_draw.arc((ring_pad, ring_pad, s - ring_pad, s - ring_pad), start=235, end=300, fill=(16, 185, 129, 120), width=ring_w)
    squircle = Image.alpha_composite(squircle, ring)

    # 6. Hero geometric lightning bolt (emerald -> cyan diagonal gradient) + drop shadow
    bolt_norm = [
        (0.555, 0.195),
        (0.305, 0.535),
        (0.485, 0.535),
        (0.430, 0.805),
        (0.700, 0.455),
        (0.515, 0.455),
    ]
    bolt_pts = [(int(x * s), int(y * s)) for x, y in bolt_norm]

    bolt_shadow = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    sdraw = ImageDraw.Draw(bolt_shadow)
    shadow_pts = [(x, y + int(s * 0.018)) for x, y in bolt_pts]
    sdraw.polygon(shadow_pts, fill=(0, 0, 0, 145))
    bolt_shadow = bolt_shadow.filter(ImageFilter.GaussianBlur(radius=int(s * 0.025)))
    squircle = Image.alpha_composite(squircle, bolt_shadow)

    bolt_mask = Image.new("L", (s, s), 0)
    ImageDraw.Draw(bolt_mask).polygon(bolt_pts, fill=255)
    bolt_grad = _diagonal_gradient(s, (52, 211, 153, 255), (56, 189, 248, 255))
    bolt_layer = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    bolt_layer.paste(bolt_grad, (0, 0), bolt_mask)

    # Top-left bright specular edge on bolt
    spec = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    ImageDraw.Draw(spec).line([bolt_pts[0], bolt_pts[1], bolt_pts[2]], fill=(240, 253, 250, 160), width=max(2, int(s * 0.008)))
    bolt_layer = Image.alpha_composite(bolt_layer, Image.composite(spec, Image.new("RGBA", (s, s), (0, 0, 0, 0)), bolt_mask))

    return Image.alpha_composite(squircle, bolt_layer)


def main() -> None:
    root = Path(__file__).resolve().parent.parent
    assets_dir = root / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)

    master = build_icon_image(1024)
    png_path = assets_dir / "driftweb-optimizer.png"
    ico_path = assets_dir / "driftweb-optimizer.ico"

    preview = master.resize((256, 256), Image.Resampling.LANCZOS)
    preview.save(png_path, format="PNG")

    ico_sizes = [(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)]
    master.save(ico_path, format="ICO", sizes=ico_sizes)
    print(f"Generated {ico_path} and {png_path}")


if __name__ == "__main__":
    main()
