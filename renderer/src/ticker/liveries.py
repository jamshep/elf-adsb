"""Airline tail fins: a side-view fin painted in each airline's colors.

These are simple color impressions (a fin, a band, a stripe, a dot), drawn
here, not airline logos. They help a kid match "the one with the teal tail" to
what they see out of the window, without shipping anyone's trademarked artwork.
"""

from __future__ import annotations

from functools import cache

from PIL import Image, ImageDraw

# code -> (fin color, accent color(s), style)
# Styles: plain, band, split, tip, dot, stripes
LIVERIES: dict[str, tuple[str, str | tuple[str, ...], str]] = {
    "ASA": ("#01426A", "#48A9C5", "band"),  # Alaska: navy, teal
    "QXE": ("#01426A", "#48A9C5", "band"),  # Horizon flies in Alaska colors
    "SKW": ("#F2F4F7", "#1D4F91", "tip"),  # SkyWest (often painted for a partner)
    "SWA": ("#304CB2", ("#C4122F", "#FFBF27"), "stripes"),  # Southwest: blue, red, gold
    "DAL": ("#0B2C5A", "#C8102E", "split"),  # Delta: navy, red
    "UAL": ("#0B2447", "#2E7DD7", "band"),  # United: dark and bright blue
    "AAL": ("#B6BFC6", ("#C30019", "#F2F4F7", "#0078D2"), "stripes"),  # American
    "ACA": ("#1A1A1A", "#D22630", "dot"),  # Air Canada: black, red
    "JZA": ("#1A1A1A", "#D22630", "dot"),
    "WJA": ("#00AEC7", "#002D5C", "tip"),  # WestJet: teal, navy
    "FFT": ("#1C6B3A", "#F2F4F7", "tip"),  # Frontier: green
    "JBU": ("#003876", "#0081C9", "band"),  # JetBlue
    "NKS": ("#FFE600", "#1A1A1A", "tip"),  # Spirit: yellow
    "HAL": ("#5B2A86", "#E2457A", "dot"),  # Hawaiian: purple, pink
    "SCX": ("#F26F21", "#1C2A4A", "split"),  # Sun Country: orange, navy
    "AAY": ("#0A2D6E", "#F7941D", "band"),  # Allegiant
    "FDX": ("#4D148C", "#FF6600", "split"),  # FedEx: purple, orange
    "UPS": ("#4A2A1C", "#FFB500", "tip"),  # UPS: brown, gold
    "GTI": ("#1D3C6E", "#F2F4F7", "band"),  # Atlas
    "KAL": ("#8FC3EA", "#C8102E", "dot"),  # Korean Air: sky blue
    "AAR": ("#8A8F96", "#E35205", "band"),  # Asiana
    "CPA": ("#006564", "#F2F4F7", "band"),  # Cathay Pacific: green
    "JAL": ("#F2F4F7", "#C8102E", "dot"),  # Japan Airlines: white, red
    "ANA": ("#F2F4F7", "#0B2A6F", "tip"),  # ANA: white, blue
    "EVA": ("#00704A", "#F58220", "band"),  # EVA: green, orange
    "CAL": ("#F2F4F7", "#E8789E", "dot"),  # China Airlines: plum blossom pink
    "SIA": ("#0B2A5B", "#F5B335", "band"),  # Singapore: navy, gold
    "BAW": ("#0A2B5C", "#C8102E", "split"),  # British Airways
    "DLH": ("#05164D", "#FFAD00", "dot"),  # Lufthansa: navy, yellow
    "AFR": ("#F2F4F7", ("#002157", "#E1000F"), "stripes"),  # Air France
    "KLM": ("#00A1DE", "#F2F4F7", "tip"),  # KLM: sky blue
    "ICE": ("#002F6C", "#FFC72C", "band"),  # Icelandair: blue, yellow
    "EIN": ("#00805B", "#F2F4F7", "tip"),  # Aer Lingus: green
    "VIR": ("#C8102E", "#F2F4F7", "band"),  # Virgin Atlantic: red
    "UAE": ("#F2F4F7", ("#D71921", "#00843D"), "stripes"),  # Emirates
    "QTR": ("#5C0632", "#BFC5CC", "band"),  # Qatar: maroon
    "THY": ("#C8102E", "#F2F4F7", "dot"),  # Turkish: red
    "BOE": ("#0033A0", "#F2F4F7", "band"),  # Boeing test flights
}
MILITARY = ("#5B6B4E", "#F2F4F7", "dot")
UNKNOWN = ("#4A5A70", "#8A9BB0", "tip")

FIN = [(0.06, 0.98), (0.50, 0.06), (0.80, 0.06), (0.96, 0.98)]  # nose to the left
SS = 4


def _rgb(hex_: str) -> tuple[int, int, int]:
    return tuple(int(hex_[i:i + 2], 16) for i in (1, 3, 5))


@cache
def tail(code: str | None, size: int, military: bool = False,
         outline: tuple[int, int, int] = (230, 236, 242)) -> Image.Image:
    """An RGBA size x size tail fin in the airline's colors."""
    base, accent, style = MILITARY if military else LIVERIES.get(code or "", UNKNOWN)
    big = size * SS
    paint = Image.new("RGBA", (big, big), _rgb(base))
    d = ImageDraw.Draw(paint)
    P = lambda pts: [(x * big, y * big) for x, y in pts]  # noqa: E731
    if style == "band":
        d.polygon(P([(0, 0.62), (1, 0.30), (1, 0.50), (0, 0.82)]), fill=_rgb(accent))
    elif style == "split":
        d.polygon(P([(0, 0.66), (1, 0.38), (1, 1), (0, 1)]), fill=_rgb(accent))
    elif style == "tip":
        d.polygon(P([(0, 0), (1, 0), (1, 0.30), (0, 0.38)]), fill=_rgb(accent))
    elif style == "dot":
        d.ellipse(P([(0.44, 0.34), (0.80, 0.70)]), fill=_rgb(accent))
    elif style == "stripes":
        colors = accent if isinstance(accent, tuple) else (accent,)
        for i, c in enumerate(colors):
            y = 0.52 + i * 0.13
            d.polygon(P([(0, y + 0.08), (1, y - 0.08), (1, y + 0.02), (0, y + 0.18)]), fill=_rgb(c))

    fin = Image.new("L", (big, big))
    ImageDraw.Draw(fin).polygon(P(FIN), fill=255)
    out = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    out.paste(paint, (0, 0), fin)
    ImageDraw.Draw(out).polygon(P(FIN), outline=outline + (255,), width=max(SS, round(big * 0.035)))
    return out.resize((size, size), Image.LANCZOS)
