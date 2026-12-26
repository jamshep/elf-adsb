"""Kid-friendly names: airline codes to names, ICAO types to plain models.

describe() turns one aircraft.json entry (plus an optional adsbdb route) into
the TickerRow that render.py draws. Tables are deliberately small: they cover
what flies over the station, and anything missing falls back gracefully.
"""

from __future__ import annotations

import gzip
import json
import re
from pathlib import Path

from ticker.countries import country_code
from ticker.feed import bearing_deg, distance_nm
from ticker.render import TickerRow
from ticker.routes import Route, check

KM_PER_NM = 1.852

# ICAO airline designator -> short name a kid would recognize from the livery.
AIRLINES = {
    "ASA": "Alaska", "QXE": "Horizon", "SKW": "SkyWest", "SWA": "Southwest",
    "DAL": "Delta", "UAL": "United", "AAL": "American", "ACA": "Air Canada",
    "JZA": "Air Canada Express", "WJA": "WestJet", "FFT": "Frontier", "JBU": "JetBlue",
    "NKS": "Spirit", "HAL": "Hawaiian", "SCX": "Sun Country", "AAY": "Allegiant",
    "ENY": "Envoy", "RPA": "Republic", "FDX": "FedEx", "UPS": "UPS", "GTI": "Atlas Air",
    "CKS": "Kalitta", "ABX": "ABX Air", "PAC": "Polar", "KAL": "Korean Air",
    "AAR": "Asiana", "JAL": "Japan Airlines", "ANA": "ANA", "EVA": "EVA Air",
    "CAL": "China Airlines", "CPA": "Cathay Pacific", "SIA": "Singapore",
    "BAW": "British Airways", "DLH": "Lufthansa", "AFR": "Air France", "KLM": "KLM",
    "ICE": "Icelandair", "EIN": "Aer Lingus", "CFG": "Condor", "VIR": "Virgin Atlantic",
    "UAE": "Emirates", "QTR": "Qatar", "THY": "Turkish", "HVN": "Vietnam Airlines",
    "SAS": "SAS", "FIN": "Finnair", "AMX": "Aeromexico", "VOI": "Volaris",
    "KAP": "Cape Air", "BOE": "Boeing",
}

# ICAO type designator -> plain model name.
TYPES = {
    "A319": "Airbus A319", "A320": "Airbus A320", "A321": "Airbus A321",
    "A20N": "Airbus A320neo", "A21N": "Airbus A321neo", "BCS1": "Airbus A220-100",
    "BCS3": "Airbus A220-300", "A332": "Airbus A330", "A333": "Airbus A330",
    "A339": "Airbus A330neo", "A359": "Airbus A350", "A35K": "Airbus A350-1000",
    "A388": "Airbus A380", "B712": "Boeing 717", "B737": "Boeing 737-700",
    "B738": "Boeing 737-800", "B739": "Boeing 737-900", "B38M": "Boeing 737 MAX 8",
    "B39M": "Boeing 737 MAX 9", "B3XM": "Boeing 737 MAX 10", "B752": "Boeing 757",
    "B753": "Boeing 757", "B762": "Boeing 767", "B763": "Boeing 767", "B764": "Boeing 767",
    "B772": "Boeing 777", "B77L": "Boeing 777", "B77W": "Boeing 777-300ER",
    "B778": "Boeing 777-8", "B779": "Boeing 777-9", "B37M": "Boeing 737 MAX 7", "B744": "Boeing 747",
    "B748": "Boeing 747-8", "B788": "Boeing 787 Dreamliner", "B789": "Boeing 787 Dreamliner",
    "B78X": "Boeing 787 Dreamliner", "E170": "Embraer 170", "E75L": "Embraer 175",
    "E75S": "Embraer 175", "E190": "Embraer 190", "E195": "Embraer 195",
    "E290": "Embraer E190-E2", "E295": "Embraer E195-E2", "CRJ2": "Bombardier CRJ200",
    "CRJ7": "Bombardier CRJ700", "CRJ9": "Bombardier CRJ900", "DH8A": "Dash 8",
    "DH8B": "Dash 8", "DH8C": "Dash 8", "DH8D": "Dash 8 Q400", "AT72": "ATR 72",
    "AT76": "ATR 72", "C208": "Cessna Caravan", "PC12": "Pilatus PC-12",
    "C152": "Cessna 152", "C172": "Cessna 172", "C182": "Cessna 182", "C206": "Cessna 206",
    "PA28": "Piper Cherokee", "PA32": "Piper Saratoga", "SR20": "Cirrus SR20",
    "SR22": "Cirrus SR22", "BE36": "Beech Bonanza", "BE20": "King Air", "B350": "King Air",
    "DHC2": "Beaver floatplane", "DHC3": "Otter floatplane", "DHC6": "Twin Otter",
    "C17": "C-17 Globemaster", "K35R": "KC-135 tanker", "P8": "P-8 Poseidon",
    "C130": "C-130 Hercules", "C30J": "C-130J Hercules", "E6": "E-6 Mercury",
    "EC35": "Airbus H135", "EC45": "Airbus H145", "AS50": "Airbus AStar",
    "B06": "Bell 206", "B407": "Bell 407", "R22": "Robinson R22", "R44": "Robinson R44",
    "R66": "Robinson R66", "S76": "Sikorsky S-76", "H60": "Black Hawk", "H47": "CH-47 Chinook", "CH47": "CH-47 Chinook",
    "GLF4": "Gulfstream IV", "GLF5": "Gulfstream V", "GLF6": "Gulfstream G650",
    "GLEX": "Bombardier Global", "CL35": "Challenger 350", "C68A": "Citation Latitude",
    "C56X": "Citation Excel", "LJ45": "Learjet 45", "C25C": "Citation CJ4",
    "H25B": "Hawker 800", "FA20": "Falcon 20", "GL5T": "Bombardier Global 5000",
    "E145": "Embraer 145", "C210": "Cessna 210",
}

HELICOPTERS = {"EC35", "EC45", "AS50", "B06", "B407", "R22", "R44", "R66", "S76", "H60", "H47", "CH47"}
TURBOPROPS = {"DH8A", "DH8B", "DH8C", "DH8D", "AT72", "AT76", "C208", "PC12", "BE20", "B350",
              "DHC6", "C130", "C30J"}
SMALL = {"C152", "C172", "C182", "C206", "C210", "PA28", "PA32", "SR20", "SR22", "BE36", "DHC2", "DHC3"}
HEAVIES = {"A332", "A333", "A339", "A359", "A35K", "A388", "B762", "B763", "B764", "B772",
           "B77L", "B77W", "B778", "B779", "B744", "B748", "B788", "B789", "B78X", "C17", "K35R"}

AIRLINE_CALLSIGN = re.compile(r"^([A-Z]{3})(\d{1,4}[A-Z]{0,2})$")

# ICAO Doc 8643 type table, as shipped by tar1090 (icao_aircraft_types2.js):
# type -> [description, class, wake category]. Class is e.g., "L1P" (landplane,
# 1 piston engine), "H2T" (helicopter, 2 turbines), "L2J" (twin jet); wake is
# L/M/H/J. Optional: without it, the hand tables above still work.
TYPE_TABLE: dict[str, list] = {}


def load_type_table(path: Path) -> None:
    raw = path.read_bytes()
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    TYPE_TABLE.update(json.loads(raw))


def tidy(desc: str | None) -> str | None:
    """"CESSNA 340 Super" -> "Cessna 340 Super"; keeps short codes like "MAX"."""
    if not desc:
        return None
    return " ".join(w.capitalize() if w.isalpha() and w.isupper() and len(w) > 3 else w
                    for w in desc.split())


def classify(icao_type: str | None, category: str | None) -> tuple[str, str | None, bool]:
    """(icon, effective ADS-B category, heavy) from the type, the category, or both."""
    cls, wake = None, None
    if icao_type in TYPE_TABLE:
        _, cls, wake = TYPE_TABLE[icao_type]
    if icao_type in HELICOPTERS or category == "A7" or (cls or "").startswith("H"):
        icon, cat = "heli", "A7"
    elif icao_type in TURBOPROPS or (cls and cls[2:] == "T" and cls[1] != "1"):
        icon, cat = "turboprop", "TP"  # not an ADS-B category: picks the turboprop silhouette
    elif icao_type in SMALL or category == "A1" or (cls and (cls[2:] == "P" or cls[1:] == "1T")):
        icon, cat = "small", category or "A1"
    else:
        icon = "jet"
        cat = category or {"H": "A5", "J": "A5", "M": "A3", "L": "A2"}.get(wake or "", None)
    heavy = icao_type in HEAVIES or category == "A5" or wake in ("H", "J")
    return icon, cat, heavy
DB_FLAG_MILITARY = 1


def describe(aircraft: dict, route: Route | None = None, *, alt_ft: int | None = None,
             seen_ago_s: float = 0, station: tuple[float, float] | None = None) -> TickerRow:
    callsign = (aircraft.get("flight") or "").strip() or None
    icao_type = aircraft.get("t")
    category = aircraft.get("category")
    military = bool((aircraft.get("dbFlags") or 0) & DB_FLAG_MILITARY)

    icon, category, heavy = classify(icao_type, category)
    badge = "MILITARY" if military else "BIG JET" if heavy else None

    view = check(route, aircraft, light=icon in ("small", "heli"))
    if view:
        note = None
    elif icon in ("small", "heli") and not military:
        note = "local flight"
    else:
        note = "route unknown"

    m = AIRLINE_CALLSIGN.match(callsign or "")
    dist = bearing = None
    if station and "lat" in aircraft and "lon" in aircraft:
        dist = distance_nm(*station, aircraft["lat"], aircraft["lon"]) * KM_PER_NM
        bearing = bearing_deg(*station, aircraft["lat"], aircraft["lon"])
    vert = aircraft.get("baro_rate", aircraft.get("geom_rate"))

    return TickerRow(
        title=_title(callsign, aircraft.get("r"), aircraft["hex"], route.airline if route else None),
        model=(TYPES.get(icao_type) or tidy(aircraft.get("desc"))
               or tidy(TYPE_TABLE.get(icao_type or "", [None])[0]) or "Mystery plane"),
        stops=view.stops if view else (),
        leg=view.leg if view else None,
        note=note,
        alt_ft=alt_ft if alt_ft is not None else _alt(aircraft),
        seen_ago_s=seen_ago_s,
        icon=icon,
        badge=badge,
        type_code=icao_type,
        category=category,
        airline_code=m.group(1) if m else None,
        military=military,
        track=aircraft.get("track", aircraft.get("true_heading")),
        speed_kt=aircraft.get("gs"),
        vert_fpm=int(vert) if isinstance(vert, (int, float)) else None,
        distance_km=dist,
        bearing_deg=bearing,
        flag=_flag_for(aircraft["hex"], aircraft.get("r")),
        reg=(aircraft.get("r") or "").strip() or None,
    )


def _flag_for(hex_: str, reg: str | None) -> str | None:
    code = country_code(hex_, reg)
    return None if code in (None, "us") else code


def _title(callsign: str | None, reg: str | None, hex_: str, route_airline: str | None) -> str:
    if callsign and (m := AIRLINE_CALLSIGN.match(callsign)):
        prefix, number = m.groups()
        name = AIRLINES.get(prefix) or route_airline
        if name:
            return f"{name} {number}"
    return callsign or reg or hex_.upper()


def _alt(aircraft: dict) -> int | None:
    alt = aircraft.get("alt_baro")
    return int(alt) if isinstance(alt, (int, float)) else None
