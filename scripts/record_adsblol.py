#!/usr/bin/env python3
"""Record adsb.lol point-query snapshots to gzipped JSONL, one file per hour.

Used to capture real traffic (e.g., SEA go-arounds on a windy night) as
offline fixtures for the renderer, before the local receiver exists.

Politeness: one request per --interval seconds (default 10; 5 s hits their limit), honest
User-Agent, exponential back-off on any error (honors Retry-After), and a
hard stop time so it never runs forever.

    uv run --no-project scripts/record_adsblol.py --until 07:00

Each output line is the raw API response plus a "_fetched" unix-ms field.
"""

from __future__ import annotations

import argparse
import datetime as dt
import gzip
import json
import time
import urllib.error
import urllib.request
from pathlib import Path

API = "https://api.adsb.lol/v2/point/{lat}/{lon}/{radius}"
USER_AGENT = "plane-ticker-recorder/0.1 (hobby fixture capture; 1 req/10s)"
MAX_BACKOFF = 300


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    # Default: centered between SEA and Kenmore so the south-flow final along
    # I-5, the base turn over Kenmore/Bothell, the I-405 downwind, SEA, and BFI
    # all fit in one query. Public coordinates, not the station location.
    p.add_argument("--lat", type=float, default=47.60)
    p.add_argument("--lon", type=float, default=-122.30)
    p.add_argument("--radius", type=int, default=20, help="nautical miles")
    p.add_argument("--interval", type=float, default=10.0, help="seconds (adsb.lol 429s at ~12/min)")
    p.add_argument("--until", default="07:00", help="local HH:MM to stop")
    p.add_argument("--out", type=Path, default=Path("recordings"))
    return p.parse_args()


def stop_time(hhmm: str) -> dt.datetime:
    now = dt.datetime.now()
    h, m = map(int, hhmm.split(":"))
    t = now.replace(hour=h, minute=m, second=0, microsecond=0)
    return t if t > now else t + dt.timedelta(days=1)


def fetch(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.load(resp)


def main() -> None:
    a = parse_args()
    url = API.format(lat=a.lat, lon=a.lon, radius=a.radius)
    end = stop_time(a.until)
    a.out.mkdir(parents=True, exist_ok=True)
    print(f"recording {url} every {a.interval}s until {end:%Y-%m-%d %H:%M}", flush=True)

    backoff = 0.0
    n_ok = n_err = 0
    while dt.datetime.now() < end:
        started = time.monotonic()
        try:
            data = fetch(url)
            data["_fetched"] = int(time.time() * 1000)
            path = a.out / f"adsblol_{dt.datetime.now():%Y%m%d_%H}.jsonl.gz"
            with gzip.open(path, "at", encoding="utf-8") as f:
                f.write(json.dumps(data, separators=(",", ":")) + "\n")
            n_ok += 1
            backoff = 0.0
            if n_ok % 120 == 0:
                print(f"{dt.datetime.now():%H:%M} ok={n_ok} err={n_err} ac={len(data.get('ac', []))}", flush=True)
        except Exception as e:  # network, HTTP, JSON: all treated the same
            n_err += 1
            retry_after = 0.0
            if isinstance(e, urllib.error.HTTPError):
                try:
                    retry_after = float(e.headers.get("Retry-After") or 0)
                except ValueError:
                    pass
            backoff = min(MAX_BACKOFF, max(retry_after, backoff * 2 or a.interval * 2))
            print(f"{dt.datetime.now():%H:%M:%S} error ({e!r}); backing off {backoff:.0f}s", flush=True)
        delay = max(backoff, a.interval - (time.monotonic() - started))
        time.sleep(max(0.0, delay))

    print(f"done: ok={n_ok} err={n_err}", flush=True)


if __name__ == "__main__":
    main()
