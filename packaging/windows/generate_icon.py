"""Generate multi-size Windows icon (`packaging/windows/vitalis.ico`) using Pillow."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

OUT_PATH = Path(__file__).resolve().with_name("vitalis.ico")
ICON_SIZES = [(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]


def render_icon(size: int = 512) -> Image.Image:
    """Render a crisp dark-slate rounded square with a sky-blue pulse waveform."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    pad = int(size * 0.06)
    radius = int(size * 0.22)
    draw.rounded_rectangle(
        [pad, pad, size - pad, size - pad],
        radius=radius,
        fill=(15, 23, 42, 255),
        outline=(56, 189, 248, 180),
        width=max(2, int(size * 0.025)),
    )

    # Subtle inner highlight ring
    inner = pad + int(size * 0.05)
    draw.rounded_rectangle(
        [inner, inner, size - inner, size - inner],
        radius=int(size * 0.17),
        outline=(30, 58, 138, 140),
        width=max(1, int(size * 0.012)),
    )

    # Vital pulse polyline (clean geometric 'V' heartbeat mark)
    pts = [
        (0.16, 0.56),
        (0.30, 0.56),
        (0.38, 0.36),
        (0.47, 0.72),
        (0.57, 0.26),
        (0.66, 0.62),
        (0.73, 0.52),
        (0.84, 0.52),
    ]
    scaled = [(x * size, y * size) for x, y in pts]

    # Soft glow underlay
    draw.line(scaled, fill=(14, 165, 233, 95), width=max(4, int(size * 0.11)), joint="curve")
    # Crisp foreground stroke
    draw.line(scaled, fill=(125, 211, 252, 255), width=max(2, int(size * 0.062)), joint="curve")
    return img


def main() -> None:
    base = render_icon(512)
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    base.save(OUT_PATH, format="ICO", sizes=ICON_SIZES)
    print(f"Wrote {OUT_PATH} ({OUT_PATH.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
