# Plane Ticker — Project Brief

*Last updated: 2026-12-10*

A home ADS-B station plus little displays for my kids that show the planes flying over our house: aircraft type, flight number, origin → destination. The station also feeds community and commercial ADS-B aggregators.

This file is the working brief for Claude Code sessions. Hardware decisions are settled unless they're listed under Open Questions.

Site-specific details (hostname, install spot, where the arrivals pass relative to the house, home network) are in `CLAUDE.local.md`, which is gitignored. Keep them out of tracked files. @CLAUDE.local.md

## Where things stand (2026-12-19)

- **Station:** running indoors on WiFi since mid-November. It feeds adsb.lol, airplanes.live, and adsb.fi (Beast + MLAT with `--privacy`) and FlightAware (piaware, MLAT). FR24 is set up but off (compose profile `fr24`). Images are pinned (2026-12-19) to build tag + digest in `compose.yaml`: ultrafeeder `latest-build-987` and piaware `latest-build-680`, the builds running since November, and fr24feed `latest-build-878`, never yet run.
- **Renderer:** live on the Pi at `:8090` since 2026-12-04. It shows a map card for the latest plane, UP NEXT (trained on the station's own heatmaps, up to three) and JUST NOW (the rest of four rows, up to three), color-coded and all on the map (2026-12-11; `DASHBOARD_MAP=one` in `.env` brings back the single-plane map), and Boeing test flight and Chinook cards. Pass history is in SQLite (2026-12-05), with a daily backup copy for the NAS (2026-12-10). **Not built**, though described below: the adsb.lol hybrid feed, a go-around card (detection exists, not wired in), `/stats.*`, "Look up in 30 seconds!", and the holding and new-airframe events. `docs/architecture.md` has a built-vs-planned table, checked against the code.
- **Display:** one CrowPanel Advance 7" (ESPHome) on the same network as the Pi, polling `/ticker.png?profile=lcd_7in` every 10 s. Its renderer URL is in `firmware/crowpanel/secrets.yaml`, not in git.
- **Backups:** a separate host pulls `data/` every night and copies it to a NAS (`scripts/pull-to-nas.sh`): heatmaps, graphs1090 RRDs and, from 2026-12-11, the renderer's history. This station's backup host is described in `CLAUDE.local.md`.
- **Region (2026-12-19):** nothing in the renderer assumes Seattle any more. `HOME_AIRPORT`, `OTHER_AIRPORTS`, `AIRPORT_MAP_LABELS` and `BASEMAP` in `.env` (`ticker/region.py`) set the home airport (shown by city, and used for "? → Seattle"), the airports shown by code (BFI, PAE), map labels, and the basemap; `scripts/build_basemap.py` builds one for any US area. The shipped `puget_sound.json` stays the example.
- **Docs:** `README.md` is the overview, quick start, and troubleshooting, written for moderately technical readers (ADS-B, Docker Compose, Python, home networking); the beginner guide was folded into it on 2026-12-19; `docs/architecture.md` (with `docs/images/architecture.svg`) is the in-depth tour.
- **Ops lesson (2026-12-10):** a ~5 h WiFi outage, most likely from a Pi 4 WiFi firmware update that an unattended 04:00 reboot had loaded a week earlier. WiFi firmware and kernel updates take effect only at the next reboot, so a WiFi problem can appear days after the update that caused it. Since 2026-12-19 `scripts/prepare-pi.sh` keeps a persistent journal and runs `wifi-watch`, so there's a record to look back at. The investigation is in `CLAUDE.local.md`.
- **Next candidates:** wire go-arounds into the display; the adsb.lol hybrid feed; FR24; script the backup host's setup.

---

## 1. Goals

- **Primary:** kid-friendly displays that answer "what plane is that?" for aircraft overhead.
- **Secondary:** a solid ADS-B station feeding aggregators with MLAT enabled.
- **Non-goals (for now):** a custom map UI (tar1090 covers that), and 978 MHz UAT.

### Success criteria
- [x] Receiver decodes 1090 MHz traffic and shows it on the local tar1090 map (Pi, 2026-11-08)
- [ ] Feeding adsb.lol, airplanes.live, adsb.fi, FR24, FlightAware, with MLAT working. *Four of five since 2026-11-21, MLAT synced on all four; FR24 is off.*
- [x] Renderer serves a ticker image showing recent overhead planes with type, callsign, and route (Pi, `:8090`, 2026-12-04)
- [x] At least one physical display pulling from the renderer (CrowPanel ESP32-S3, 2026-12-05)
- [ ] Whole stack rebuildable from this repo in minutes. *Gap: the backup host's setup (documented in `scripts/pull-to-nas.sh`, done by hand). The WiFi diagnostics and image pins went in on 2026-12-19.*

---

## 2. Hardware

### Have
| Item | Notes |
|---|---|
| FlightAware 1090 MHz antenna | 26" / 66 cm, 5.5 dBi, N-female, includes mast bracket (2.5–4 cm) |
| FlightAware Pro Stick Plus | RTL2832U/R820T2 + built-in 1090 SAW filter + LNA. SMA-female. **Do not add an external LNA.** Don't max the gain; use autogain. |
| Raspberry Pi 4 (4GB) kit | Includes PSU, fan, heatsinks. **Don't use a metal case inside the outdoor enclosure** (it blocks WiFi). |
| High-endurance microSD | Boot and data drive. Chosen over the SSD on 2026-11-08 |
| Elecrow CrowPanel Advance 7.0" HMI, ESP32-S3, hardware V1.5 | First display, arrived 2026-11 (the order was meant to be the ESP32-P4 "Advanced 7-inch" board; esptool on 2026-12-05 showed an ESP32-S3, and it was kept). ESP32-S3-WROOM-1-N16R8: 16 MB flash, 8 MB PSRAM, **2.4 GHz WiFi only**. 800×480 IPS over 16-bit parallel RGB (ESPHome `mipi_rgb` model `CROWPANEL-ADVANCE-7`), GT911 touch on I2C 15/16, backlight set by an STC8H1K28 helper at I2C `0x30` (0 brightest … 244 dimmest, 245 off), SD slot, speaker, mic. USB-C goes through a CH340K (needs WCH's macOS driver). 5 V / 2 A. Profile `lcd_7in`, firmware in `firmware/crowpanel/`. [Repo](https://github.com/Elecrow-RD/CrowPanel-Advance-7-HMI-ESP32-S3-AI-Powered-IPS-Touch-Screen-800x480) |
| Spare ~256GB enterprise SATA SSDs | **Shelved for now.** Revisit if the card wears out or fills up. That would need a USB 3 → SATA adapter (ASMedia, UASP), with a check of the drive's 5V draw |

### Still to buy
Only the display(s) are needed now. The rest is for the outdoor install, deferred on 2026-11-21.

| Item | Notes |
|---|---|
| Short coax pigtail | N-male → SMA-male, LMR/CFD-240, ~1–3 ft. Used for bench testing and as the final arrestor → stick jumper. |
| Mast coax run | LMR/CFD-240 is fine at ~10–12 ft; LMR-400 if longer. N-male ↔ N-male. Final length is set after testing. |
| N-female ↔ N-female barrel *or* lightning arrestor | The arrestor (gas-discharge, rated for 1090 MHz) goes at the box |
| Outdoor enclosure | Polycarbonate/ABS (not metal), IP65+, ~10×8×4" (smaller works now that the SSD is out), mounting plate, PG7/PG9 cable glands facing down, breather vent + desiccant |
| In-use ("bubble") cover for the GFCI outlet | If not already present |
| Mast + 2 wall standoff brackets | 1–1.25" galvanized, ~10 ft, so the antenna clears the gutter by 1–2 ft and sits 1–2 ft out from it |
| Grounding | 8 ft copper-clad rod + listed bronze clamp at the antenna corner; #6 bare Cu bond (buried) back to the service ground/IBT. Mast, box, and arrestor bond to the local rod. **Not** to the outlet ground. |
| More displays | Only if the first one earns it. See Open Questions. |

### Physical install plan
**Deferred 2026-11-21.** The station stays at its indoor bench position indefinitely and feeds from there. This plan is kept for if the outdoor install resumes.

- **Location:** an outside corner of the house with an outdoor GFCI nearby (exact spot in `CLAUDE.local.md`).
- **Antenna:** on a wall-standoff mast in clear siding, raised above the gutter line.
- **Box:** chest height on the siding near the mast. The Pi and the Pro Stick (on a USB extension) sit inside, with a short coax down the mast.
- **Power:** official Pi PSU at the GFCI under a bubble cover, with a short USB-C cable (≤6 ft) into the box.
- **Network:** Pi on WiFi through the exterior wall. **Check signal strength at the spot first**, and prefer 5 GHz. Put the Pro Stick on a USB 2 (black) port.

### Where the planes are
The house sits under SEA's **south-flow final**. Arrivals pass close by at **~4,000 ft, roughly one every 90 s** (exact geometry in `CLAUDE.local.md`). In north flow (northerly wind) this stream isn't overhead at all, so the ticker's traffic depends on SEA's flow direction. SEA lands south most of the time. Every SEA arrival on the night of 2026-11-07 used runway 16.

---

## 3. Architecture

`docs/architecture.md` is the detailed tour, checked against the code. In the sketch below, the arrestor, local rod, and outdoor box are the deferred outdoor plan: the station runs indoors.

Everything runs on the Pi 4.

```
[1090 antenna on mast]
      │ coax
[arrestor] ─ ground ─ [local rod] ═#6═ [service ground]
      │ pigtail
[Pro Stick Plus] ─ USB2 ext ─┐
                             │
                       [Raspberry Pi 4, microSD, outdoor box, WiFi]
                        ├── ultrafeeder (readsb + tar1090 + graphs1090 + mlat-hub)
                        │     └── feeds: adsb.lol, airplanes.live, adsb.fi (+ MLAT)
                        ├── piaware container ──► FlightAware
                        ├── fr24feed container ──► Flightradar24
                        └── ticker-renderer (Python/uv)
                              ├── reads aircraft.json from ultrafeeder
                              ├── enriches via adsbdb (cached)
                              └── serves PNG/JSON to displays
                                       ▲
              WiFi HTTP GETs  ─────────┘
        [Display 1]  [Display 2]  [tablet browsing tar1090]
```

**Design principles**
- Displays stay dumb: fetch a pre-rendered image, draw it, sleep. Layout changes never require reflashing.
- Render once per data change and serve the same bytes to every display.
- The Pi runs from a high-endurance microSD, so keep frequent writes off it. readsb's live JSON is in tmpfs, container logs are capped, and database writes are batched.
- History lives on the Pi. Each night a separate host pulls it (rsync over SSH, with a key the Pi limits to read-only `rrsync` of `data/`) and copies it to a NAS over SMB with rclone (`scripts/pull-to-nas.sh`), so the Pi holds no backup credentials. The station never depends on the NAS being up, and SQLite never runs over a network share.
- The renderer can move to another host later (e.g., a homelab server); displays only need a URL change.

---

## 4. Software Plan

### 4a. Base OS
- Raspberry Pi OS Lite (64-bit, current release), flashed to a high-endurance microSD with Raspberry Pi Imager
- Headless: SSH key, hostname, WiFi creds set in Imager. The docs write the hostname as `<hostname>`. On this network use the bare name, not `.local` (why: `CLAUDE.local.md`, Home network)
- Docker + Docker Compose plugin

### 4b. ADS-B stack (Docker Compose, sdr-enthusiasts images)
- `ghcr.io/sdr-enthusiasts/docker-adsb-ultrafeeder`: readsb with RTL-SDR input, tar1090 map, graphs1090, autogain, MLAT client/hub, and net-connectors to the community aggregators via `ULTRAFEEDER_CONFIG`
  - adsb.lol, airplanes.live, adsb.fi (beast out + MLAT for each)
- `ghcr.io/sdr-enthusiasts/docker-piaware`: FlightAware (needs a feeder ID after the first run)
- `ghcr.io/sdr-enthusiasts/docker-flightradar24`: FR24 (needs a sharing key; sign up first)
- Config in `.env`: `FEEDER_LAT`, `FEEDER_LONG`, `FEEDER_ALT_M`, `FEEDER_TZ=America/Los_Angeles`, feeder name, UUIDs, keys, and renderer settings (`ADSBIM_CONTACT`, `DASHBOARD_MAP`). **`.env` is gitignored.**
- MLAT needs precise lat/lon/elevation; turn on the privacy flag where offered.
- Verify current env var names against the sdr-enthusiasts docs; don't trust memory.

### 4c. Ticker renderer (`renderer/`)
- Python, managed with **uv**. Suggested deps: `httpx`, `pillow`, `fastapi` + `uvicorn` (or something lighter), `pydantic`
- Containerized and added to the same compose file
- **Loop:**
  1. Poll `http://ultrafeeder/data/aircraft.json` (or the equivalent tar1090 path) every ~5 s. Merge in adsb.lol for the airport zones (see **Hybrid feed** below)
  2. Filter to an "overhead" zone (radius + altitude ceiling, configurable; start with ~5 km / 10,000 ft, since overhead traffic is ~4,000 ft)
  3. For new contacts, enrich:
     - type, registration, operator: **first** from the tar1090-db fields already in `aircraft.json` (`r`, `t`, and locally `desc`/`ownOp`; `TAR1090_ENABLE_AC_DB=true`). adsbdb `/v0/aircraft/{hex}` only for misses
     - route by callsign → adsb.im's batched route API, then adsbdb (`/v0/callsign/{callsign}`, verified 2026-10-31) as a fallback, as a list of stops with IATA codes (plus `midpoint` when adsbdb has one). **Routes are often stale**, so `routes.py` checks each one against the plane's position: a route the plane isn't near is dropped, and a plane descending near the home airport (`HOME_AIRPORT`) shows as "? → Seattle SEA"
     - **cache indefinitely** in SQLite; handle misses gracefully (private GA has no route)
  4. Record **passes** (every overhead pass, never deduped), a **logbook** (deduped: the same airframe counts again after 2 h or under a new flight number) and **events** (below). Key on hex + callsign: airframes switch to their next flight number on the ground
  5. Detect **events**: `go_around` (any aborted landing; touch-and-goes and bounces are deliberately not distinguished; `events.py`; detection is built and tested but not wired into the live renderer or shown yet, as of 2026-12-10), later `boeing_test` (callsign `BOE*` or the Boeing company as owner, `BOEING CO`; not the Boeing Employees Flying Association's Cessnas; a missing DB record alone is too common to count), `chinook` (ICAO type `H47`; the Army flies them out of JBLM, and the station heard 5 in its first 4 weeks; near within 10 nm, "LOOK UP!" within 4 km below 5,000 ft; `events.ChinookWatch`), `holding`, `new_airframe`. Boeing tests and Chinooks share `events.SpotWatch` and `dashboard.SPOT_STYLES`; a Chinook wins when both are around
     - **Boeing test flights** (`BoeingWatch`, built 2026-11-21): callsign `BOE…` or Boeing as operator. Two triggers: within **15 nm** shows the standard card in the big-card spot (while it's up, the plane overhead right now moves to the side list as "now"; since 2026-12-11 it takes turns with the usual main card, 20 s each, whenever there's other traffic, i.e., a pass in the last 5 min or anything in UP NEXT, because a test flight circling for hours hid everything else. Chinooks and "LOOK UP!" cards don't take turns); within the **overhead radius, up to 25,000 ft**, shows a special "LOOK UP!" card (full screen until 2026-12-19; now it fills the big-card spot in Boeing blue and the side list stays, so other planes still show). The ICAO address gives the state of registration (`countries.py`), so a foreign one is "Brand-new plane for South Korea!". First 10 days of history: 80 BOE flights (~8 per weekday), the standard card would be up 1–3.6 h a day, and the overhead one fired ~once a day.
  6. Re-render only when the list or an active event changes
- **Endpoints:**
  - `GET /ticker.png?w=600&h=600&profile=inkplate`: grayscale, sized per display
  - `GET /ticker.png?profile=lcd`: color variant
  - `GET /overhead.json`: raw list, for debugging or future live displays
  - `GET /stats.png` / `/stats.json`: planes today, highest, fastest, heaviest, rarest type
  - `GET /healthz`
- **Display profiles** in a config file: size, color mode, rows, overhead radius, title (e.g., per-kid names)
- **Persistence:** SQLite on the microSD; keep a recent window in memory and flush every few minutes. Done 2026-12-05 (`store.py`): every pass and Boeing sighting goes to `data/renderer/ticker.sqlite` every 5 min and on shutdown, and startup reloads the last 36 h, so restarts keep the list and today's counts. Nothing is deleted. Backed up since 2026-12-10 (before that it never was): after 03:00 each day the renderer writes a consistent copy (SQLite's backup API, then a rename) to `data/renderer-backup/ticker.sqlite`, which the nightly pull picks up at 03:40. Restore by stopping the renderer and copying it back to `data/renderer/`.
- **Hybrid feed** (*not built yet*, checked 2026-12-10: the live renderer polls only ultrafeeder; adsb.lol is used only by `scripts/record_adsblol.py`. `docs/architecture.md` keeps a built-vs-planned table)**:** the local antenna is primary overhead (at ~4,000 ft it hears everything). adsb.lol `/v2/point/{lat}/{lon}/{radius_nm}` (readsb format, list under `ac`, `now` in ms; `feed.iter_positions` reads both) covers the airport zones, where it sees SEA arrivals down to ~700 ft, and the whole area when the local feed is stale. Freshest position wins, local preferred within ~2 s; tag every position with its source ("our antenna heard it!").
  - **adsb.lol rate limit:** none is published, but 5 s polling got HTTP 429 about once a minute (~11 req/min allowed). Poll every **10 s**, back off on errors, honest User-Agent, no personal email.

### 4d. Display layout (v1 draft)
```
┌──────────────────────────────┐
│ ✈ OVER OUR HOUSE       9:42   │
├──────────────────────────────┤
│ Alaska 1234   Boeing 737-900  │
│ Seattle → Anchorage  12,400 ft│
├──────────────────────────────┤
│ Delta 567     Airbus A321neo  │
│ Seattle → Atlanta     8,900 ft│
├──────────────────────────────┤
│ N123AB        Cessna 172      │
│ local flight          2,100 ft│
└──────────────────────────────┘
```
- Kid-friendly: airline names over ICAO codes, city names over IATA codes, plain model names
- Map box: a north-up map 5 miles around the house (water with names, highways, runways), from a regional public-domain basemap (`BASEMAP`; `scripts/build_basemap.py` builds one for any US area, and the shipped `assets/map/puget_sound.json` covers Tacoma to Everett) that's centered on the station only at render time, so the repo never pins the house. Every card with a plane and a position uses it (the main card, the Boeing and Chinook cards, the "LOOK UP!" card), with the plane at its real spot and heading and its last 5 minutes of path; a plane beyond 5 miles sits on the edge in its real direction. (It replaced the main card's silhouette-to-scale with a school bus, 2026-12-05.) Since 2026-12-11 the main card's map also shows the side list's planes, color-coded to match it (`dashboard.CURRENT_COLOR`, `UP_NEXT_COLORS`, `JUST_NOW_COLORS`), and zooms out to 8 miles when that fits them all (`MAP_STEPS_MI`). `DASHBOARD_MAP` (`all` | `one`) in `.env` picks the view for every profile (`Profile.map_planes`); `one` is the original single-plane map.
- Tail number on the main card (2026-12-19), under the tiles beside the route, so a kid can spot the same airframe coming back. Hidden when it's already the name (no flight number) or the route needs the room (e.g., a stop in the middle); not on the side rows, which are full
- Category icons (jet / turboprop / heli / small plane)
- Highlight special ones: military, heavies, helicopters
- Event cards are rendered images, so displays stay dumb. Keep each card up long enough for an Inkplate's 3–5 min wake cycle, then fall back to a "spotted today" line:
  - **"🔄 Trying again!"** for a go-around, framed as a safe pilot decision
  - **"BOEING TEST FLIGHT!"** card, and a "LOOK UP!" one when it's overhead; both show the tail number
  - **"CHINOOK HELICOPTER"** card, army green, and a "LOOK UP!" one that says to listen for the two rotors (added 2026-12-05; a kid here loves them). Since 2026-12-19 the "LOOK UP!" cards take the big-card spot instead of the whole screen, so UP NEXT and JUST NOW stay up
  - **"Look up in 30 seconds!"**: predicted from the arrival stream as planes turn onto final
  - "Landing south tonight", from the arrival direction

### 4e. Display firmware (`firmware/`, later)
- **If Inkplate:** Arduino/MicroPython. Wake → WiFi → GET PNG → draw → deep sleep (3–5 min; off overnight). Battery % in a corner.
- **CrowPanel Advance 7.0" ESP32-S3 (the first display):** ESPHome (`firmware/crowpanel/plane-ticker.yaml`, built with `uvx esphome`). An `online_image` fetches `/ticker.png?profile=lcd_7in` every 10 s and draws it full screen; it sends the renderer's ETag back, so an unchanged image is a 304 and no redraw. Chosen 2026-12-05 over ESP-IDF + LVGL because ESPHome has the panel built in.
- **If LCD (wall-powered):** poll every ~5–10 s for a near-live view, with a "look up now!" alert when a plane is directly overhead
- Either way, the firmware only knows the renderer URL and its profile name

---

## 5. Repo Layout
```
plane-ticker/
├── CLAUDE.md, README.md   # this brief; the overview, quick start + troubleshooting
├── LICENSE                # MIT (bundled fonts and flags: SIL OFL)
├── compose.yaml           # ultrafeeder, piaware, renderer; fr24feed under profile fr24
├── compose.mac.yaml       # bench test on the Mac (native readsb + ultrafeeder)
├── .env.example           # documented placeholders, no secrets
├── renderer/              # Python 3.12, uv; Dockerfile builds on the Pi
│   ├── src/ticker/
│   │   ├── app.py         # HTTP endpoints, poller thread, UP NEXT trainer process
│   │   ├── live.py        # snapshots in, Scene + cached images out; SQLite flush + backup
│   │   ├── feed.py        # parse aircraft.json (and adsb.lol's same format)
│   │   ├── state.py       # overhead passes per zone
│   │   ├── names.py       # kid-friendly airline, model, and city names
│   │   ├── region.py      # HOME_AIRPORT, OTHER_AIRPORTS, map labels, BASEMAP from .env
│   │   ├── enrich.py      # routes: adsb.im (batched) then adsbdb, cached in SQLite
│   │   ├── routes.py      # route vs. position sanity check
│   │   ├── events.py      # go-around detector (not live yet) and the Boeing and Chinook watches
│   │   ├── predict.py     # UP NEXT arrival model
│   │   ├── heatmap.py     # read readsb heatmaps as snapshots
│   │   ├── store.py       # SQLite history + daily backup copy
│   │   ├── render.py, dashboard.py   # Pillow layouts: rows, and the 800x480 dashboard
│   │   ├── basemap.py, silhouettes.py, liveries.py, countries.py   # map, plane art, tail fins, flags
│   │   └── preview.py     # render from recordings or heatmaps, offline
│   ├── profiles.toml      # display profiles
│   ├── assets/            # fonts, flags, map
│   └── tests/             # pytest; fixtures cut from real captures
├── firmware/crowpanel/    # ESPHome config for the 7" display (secrets.yaml gitignored)
├── firmware/cyd/          # ESPHome config for a 2.8" Cheap Yellow Display (320x240, just for fun)
├── scripts/               # prepare-pi, deploy-renderer, pull-to-nas, bench-check, recorders, generators
├── recordings/            # raw captures (gitignored; cut fixtures from these)
└── docs/                  # architecture, roadmap, bench test, the windy-night write-up, images
```

---

## 6. Phases

1. **Bench test (indoors):** Pi + Pro Stick + antenna in an upstairs window. Bring up ultrafeeder only and confirm planes on tar1090. *Done 2026-11-08.*
2. **Feeding:** add aggregators + piaware + fr24, and confirm each shows as feeding with MLAT synced. *Four of five since 2026-11-21; images pinned 2026-12-19; FR24 remains.*
3. **Renderer MVP:** develop against recorded `aircraft.json` fixtures, then point it at the live feed. Get `/ticker.png` rendering correctly. *Done: live 2026-12-04, history 2026-12-05, backed up 2026-12-10.*
4. **On-site test** *(deferred 2026-11-21)*: box contents running off the outdoor GFCI. Compare plane counts and message rates with the antenna (a) low, near the box, (b) at the soffit, (c) above the gutter. Check WiFi strength.
5. **Display:** pick Inkplate vs. LCD; firmware MVP pulling `/ticker.png`. *Done 2026-12-05 (CrowPanel 7", ESPHome).*
6. **Outdoor install** *(deferred 2026-11-21)*: mast, enclosure, cabling, arrestor, grounding, weatherproofing.
7. **Polish:** stats page, icons, per-kid profiles, a "look up now" alert, history/analytics. *Started: map card (color-coded with every plane on it, 2026-12-11), silhouettes and tail fins, UP NEXT, Boeing and Chinook "LOOK UP!" cards, SQLite history.*

---

## 7. Open Questions
- [x] Display: Inkplate 4 TEMPERA (cordless, calm, ~$130, limited stock) vs. ESP32 LCD (cheap, live, needs power)? **Going LCD, plugged in all the time:** the first panel is an 800×480 CrowPanel ESP32-S3 (profile `lcd_7in`), so frequent updates and a denser layout are fine.
- [ ] How many displays, and where?
- [ ] Overhead-zone definition: radius, altitude ceiling (overhead arrivals are ~4,000 ft; 5 km / 10,000 ft looks right)
- [ ] Final coax lengths (after the on-site test; deferred)
- [ ] Is there an IBT at the meter, or clamp to the existing rod/GEC? (Outdoor install; deferred)
- [x] Route data quality: adsbdb only, or cross-check another source? **Evidence says cross-check:** on 2026-11-07 adsbdb listed ASA391 as San Diego → Portland while it landed at SEA, and its routes for ASA322 (Los Angeles → New York) and ASA122 (Burbank → Portland, on a 787-9) didn't fit what the aircraft were doing either. Candidates: VRS standing data (offline), adsb.im route API.
  **Decided 2026-12-05: adsb.im first, adsbdb as fallback** (`enrich.RouteChain`). adsb.im's route API (`POST http://adsb.im/api/0/routeset`, the one tar1090 uses) is queued and batched off the render path (≤100 callsigns, at most one request per 30 s, answers cached 6 h, misses 1 h, backoff on errors). It sends the plane's position and a contact address (`ADSBIM_CONTACT` in `.env`, never in git) in the User-Agent. Its airports come with coordinates and a `plausible` flag; `plausible: false` counts as no route. adsbdb is asked only when adsb.im has no route, never while a lookup is pending. On the first live batch (2026-12-05 16:53), adsbdb disagreed on 5 of 6 arrivals (e.g., DAL2606 "MSP → EWR" and DAL877 "LGA → ATL" while landing at SEA); adsb.im had all of them ending at SEA. `routes.py`'s own position check still applies to both. Earlier: adsbdb only (2026-11-21), because adsb.im then answered 403 without a contact address; it no longer does.
- [ ] Request a free adsb.lol API key (or rely on the feeder relationship) once the station is feeding?

---

## 8. Conventions for Claude Code
- Python: **uv** for everything (`uv init`, `uv add`, `uv run`). No pip/venv/poetry.
- Docker Compose v2 (`compose.yaml`), pinned image tags once things work
- No secrets in git; `.env` is gitignored, `.env.example` documents each var
- Prefer small, testable modules; include sample `aircraft.json` fixtures for offline dev
- The station's own history is in readsb heatmaps (`globe_history/…/heatmap/*.bin.ttf`); `ticker.heatmap` reads them as `aircraft.json`-style snapshots, and `preview --heatmap YYYY-MM-DD` replays them. tar1090's `aircraft.csv.gz` (registration, type, description) and `icao_aircraft_types2.js` (ICAO Doc 8643 class and wake category) come from the ultrafeeder container. Copy them to `recordings/tar1090/` for offline work; don't commit them
- Verify third-party API paths and container env vars against current docs before coding

---

## 9. References
- sdr-enthusiasts ultrafeeder: https://github.com/sdr-enthusiasts/docker-adsb-ultrafeeder
- awesome-adsb (index of tools/aggregators): https://github.com/rickstaa/awesome-adsb
- adsb.lol docs: https://www.adsb.lol/docs/get-started/introduction/
- adsb.im (alt turnkey image): https://github.com/dirkhh/adsb-feeder-image
- adsbdb API: https://www.adsbdb.com
- FlightAware 1090 antenna: https://flightaware.store/products/antenna-1090mhz
- Inkplate 4 TEMPERA: https://soldered.com/product/inkplate-4-tempera
- Prior art: https://github.com/norbert586/overhead-web, https://github.com/parrothd/flight-display
