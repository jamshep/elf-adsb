#!/usr/bin/env python3
"""Extract country flags from Noto Color Emoji into renderer/assets/flags/{cc}.png.

Pillow can't draw flag emoji without text shaping (libraqm): a flag is a
ligature of two regional-indicator letters. So pull each flag's bitmap out of
the font once and ship small PNGs instead. Re-run only to pick up new flags.

    curl -fsSLO https://github.com/googlefonts/noto-emoji/raw/main/2D/fonts/NotoColorEmoji-flagsonly.ttf
    uv run --no-project --with fonttools --with pillow scripts/extract_flags.py NotoColorEmoji-flagsonly.ttf

Noto Color Emoji is under the SIL Open Font License 1.1; renderer/assets/flags/OFL.txt
carries it.
"""

from __future__ import annotations

import argparse
import io
from pathlib import Path

from fontTools.ttLib import TTFont
from PIL import Image

OUT = Path(__file__).resolve().parents[1] / "renderer/assets/flags"
HEIGHT = 64  # px; the dashboard draws them at up to ~60 px on the 1024x600 panel
RI_A = 0x1F1E6  # REGIONAL INDICATOR SYMBOL LETTER A


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("font", type=Path, help="NotoColorEmoji-flagsonly.ttf (or the full font)")
    args = ap.parse_args()

    font = TTFont(args.font)
    cmap = font.getBestCmap()
    letters = {cmap[RI_A + i]: chr(65 + i) for i in range(26) if RI_A + i in cmap}
    ligatures = {}
    for lookup in font["GSUB"].table.LookupList.Lookup:
        for sub in lookup.SubTable:
            sub = getattr(sub, "ExtSubTable", sub)
            for first, entries in getattr(sub, "ligatures", {}).items():
                for lig in entries:
                    seq = [first, *lig.Component]
                    if len(seq) == 2 and all(g in letters for g in seq):
                        ligatures["".join(letters[g] for g in seq).lower()] = lig.LigGlyph

    strike = font["CBDT"].strikeData[0]
    OUT.mkdir(parents=True, exist_ok=True)
    for code, glyph in sorted(ligatures.items()):
        bitmap = strike[glyph]
        bitmap.decompile()
        img = Image.open(io.BytesIO(bitmap.imageData)).convert("RGBA")
        img = img.crop(img.getbbox())
        img = img.resize((round(img.width * HEIGHT / img.height), HEIGHT), Image.LANCZOS)
        # A 64-color palette keeps the shading at about half the size of full RGBA.
        img.quantize(64, method=Image.Quantize.FASTOCTREE).save(OUT / f"{code}.png", optimize=True)
    print(f"{len(ligatures)} flags -> {OUT}")


if __name__ == "__main__":
    main()
