"""Кадры render_screens (PPM 320x240) -> PNG x2 для README (docs/img/screens/).

    wsl sh firmware/host/render/render.sh
    uv run --no-project --with pillow python firmware/host/render/to_png.py <папка с .ppm> docs/img/screens
"""
import sys
from pathlib import Path

from PIL import Image

src, out = Path(sys.argv[1]), Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
for ppm in sorted(src.glob("*.ppm")):
    img = Image.open(ppm).convert("RGB").resize((640, 480), Image.NEAREST)
    img.save(out / (ppm.stem + ".png"), optimize=True)
    print(out / (ppm.stem + ".png"))
