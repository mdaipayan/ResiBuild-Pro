"""Fonts bundled with the app (assets/fonts, DejaVu — free licence, see LICENSE-DejaVu.txt).

Cloud servers often have no TrueType fonts; Pillow then falls back to a tiny bitmap font
without Unicode (dashes and arrows become boxes). Always load the bundled files first.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

_DIR = Path(__file__).resolve().parent.parent / "assets" / "fonts"
_SYS = Path("/usr/share/fonts/truetype/dejavu")


@lru_cache(maxsize=64)
def font(size: int, bold: bool = False):
    from PIL import ImageFont
    name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    for folder in (_DIR, _SYS):
        p = folder / name
        if p.exists():
            return ImageFont.truetype(str(p), int(size))
    return ImageFont.load_default(size=int(size))
