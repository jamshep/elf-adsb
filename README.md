# Plane Ticker

A home ADS-B station on a Raspberry Pi 4 that does two things:

- **It drives a wall display for kids.** It decodes 1090 MHz traffic, works out which aircraft are passing overhead, and renders a dashboard for an ESP32 panel: airline, aircraft type, route, altitude, and a live map. It also predicts the next arrivals and puts up a special "LOOK UP!" card for Boeing test flights and Chinook helicopters.
- **It feeds the tracking networks.** It sends its data, with MLAT, to adsb.lol, airplanes.live, adsb.fi, and FlightAware.

![The 7-inch wall display on a desk, live: American 767 landing at 3,750 ft one mile away, a map with the planes around it, three arrivals up next with their countdowns, and the plane that just went by](docs/images/device.jpg)

This page assumes you know what ADS-B is and are comfortable with Docker Compose, Python, and your home network.

## How it fits together

![Architecture: an antenna and USB receiver feed a Raspberry Pi running ultrafeeder, piaware, and the ticker renderer. ultrafeeder and piaware feed four tracking networks. The renderer reads aircraft.json every 5 s, looks up routes from adsb.im and adsbdb, and serves an image the kids' display fetches every 10 s. A devbox pulls the Pi's history nightly and copies it to a NAS.](docs/images/architecture.svg)

| Service | Image | Port | Role |
|---|---|---|---|
| `ultrafeeder` | `ghcr.io/sdr-enthusiasts/docker-adsb-ultrafeeder` | 8080 | readsb decoder (autogain), tar1090 map, graphs1090, and an MLAT client and hub; Beast + MLAT to adsb.lol, airplanes.live, adsb.fi |
| `piaware` | `ghcr.io/sdr-enthusiasts/docker-piaware` | — | FlightAware feeder; its MLAT results go back into ultrafeeder |
| `renderer` | built from `renderer/` | 8090 | Python 3.12 / FastAPI / Pillow: the overhead tracker, routes, UP NEXT, and the display images |
| `fr24feed` | `ghcr.io/sdr-enthusiasts/docker-flightradar24` | 8754 | Flightradar24, **off** (compose profile `fr24`) |

### Design decisions

- **The display is for kids.** It answers "what plane is that?" and nothing more: airline names instead of ICAO codes, cities instead of airport codes, plain model names ("Boeing 737-900"), a map of the neighborhood, and big cards for the exciting ones. It isn't a flight tracker. tar1090 on `:8080` is the map for grown-ups, and there's no plan for a custom map UI.
- **The display is dumb.** All the logic (which planes, what to say, the layout, the map) runs on the Pi and comes out as one pre-rendered PNG. The panel fetches it every 10 s and draws it. The firmware knows only the renderer's URL and its profile name, so a layout change never needs a reflash, and a new display needs only a profile.
- **One render, shared.** The renderer draws once per data change and serves the same bytes, with an ETag, to every display.
- **Spare the microSD.** Live data sits in tmpfs and logs are capped, and history is written in batches.
- **Pulled backups.** A separate host pulls history read-only every night, so the Pi holds no backup credentials.

The dashboard, and the "LOOK UP!" card for a Boeing test flight right above the house:

![The wall display: the plane overhead right now on a map, its height and speed, the next planes on their way, and the ones that just went by, each in its own color on the map and in the list](docs/images/dashboard.png)

![The "LOOK UP!" card for a Boeing test flight right above the house, with the next and latest planes still listed beside it](docs/images/look-up.png)

[`docs/architecture.md`](docs/architecture.md) covers it all in depth: the renderer's loop, threads, and caching; microSD writes; the backup chain; and a table of what's built vs. planned.

## Quick start

**Hardware:** a Raspberry Pi 4, a FlightAware Pro Stick Plus (it has its own filter and LNA, so don't add another amplifier), a 1090 MHz antenna, and coax. The display is an Elecrow CrowPanel Advance 7″ (ESP32-S3, 800×480); the renderer also has profiles for 320×240 LCDs and a 600×600 e-paper panel.

1. **Prepare the Pi.** Flash Raspberry Pi OS Lite 64-bit, with SSH, hostname, and WiFi set in Imager. Copy the repo to `~/plane-ticker`, then run:
   ```bash
   sudo scripts/prepare-pi.sh && sudo reboot
   ```
   The script installs Docker, blacklists the DVB drivers that would grab the RTL-SDR, and turns on unattended upgrades, with a reboot at 04:00 when one is needed. Connect the stick's coax before its USB, and unplug in the opposite order.
2. **Configure.** Run `cp .env.example .env` and fill it in. The comments in it explain each value. MLAT needs a precise `FEEDER_LAT`, `FEEDER_LONG`, and `FEEDER_ALT_M` (height above the WGS84 ellipsoid). `PIAWARE_FEEDER_ID` comes from piaware's first run, `ADSBIM_CONTACT` is the contact address for adsb.im's route API, and `DASHBOARD_MAP` picks the dashboard map: `all` (every plane, color-coded, the default) or `one` (just the main plane). The airports and the map's background are set in the region settings (next section).
3. **Start it and check reception:**
   ```bash
   docker compose up -d
   scripts/bench-check.sh http://<hostname>:8080 30
   ```
   Claiming the feeders (FlightAware, and FR24 when you turn it on) is covered in [`docs/roadmap.md`](docs/roadmap.md), Phase 2.
4. **Flash the display** (on a Mac or PC with [uv](https://docs.astral.sh/uv/)):
   ```bash
   cd firmware/crowpanel
   cp secrets.yaml.example secrets.yaml     # ticker_url, 2.4 GHz WiFi, OTA/API keys
   uvx esphome run plane-ticker.yaml        # USB the first time, OTA after
   ```
   The panel must reach the Pi on TCP 8090. If they're on different VLANs, allow that port through. See [`firmware/README.md`](firmware/README.md).

There's also a Mac-only bench setup, where native readsb feeds ultrafeeder in Docker (`compose.mac.yaml`, `scripts/mac-readsb.sh`), described in [`docs/phase-1-bench-test.md`](docs/phase-1-bench-test.md).

## Your region

The project was built under Seattle's arrivals, but nothing in the code assumes Seattle. Four optional settings in `.env` describe your area (details in `renderer/src/ticker/region.py`):

| Setting | Example (Seattle) | What it does |
|---|---|---|
| `HOME_AIRPORT` | `SEA,Seattle,47.4502,-122.3088` | Your main airline airport: code, city, lat, lon. Routes show it by city ("Denver → Seattle"). A low airliner descending near it with no believable route is shown as landing there, since route databases are often stale. |
| `OTHER_AIRPORTS` | `BFI,PAE` | Other airports nearby, shown by code only. Without this, Boeing Field would show as a second "Seattle", the city its route data gives. |
| `AIRPORT_MAP_LABELS` | `SEA=Sea-Tac,BFI=Boeing Field` | Names drawn by airports' runways on the map. Empty labels the airports above with their codes. |
| `BASEMAP` | `puget_sound` | The map's background, a file in `renderer/assets/map/`. Only the Puget Sound one ships with the repo. |

To make a basemap for your area (US only, from public-domain Census TIGER water and roads and OurAirports runways), run this on any machine with uv:

```bash
uv run scripts/build_basemap.py              # around FEEDER_LAT/FEEDER_LONG in .env
```

It writes `renderer/assets/map/local.json` (gitignored), covering at least 15 miles each way, snapped outward to a 0.1° grid. Set `BASEMAP=local`, then deploy. Outside the US you get runways but no water or roads. If the basemap doesn't cover the station, the map panel is plain and the renderer logs a warning.

A few things stay Seattle-flavored without being tied to it: the kid-friendly airline and model names in `names.py` cover what flies over Seattle (anything else gets the aircraft database's or the route service's name), and the Boeing test flight card only fires for Boeing's own flights. UP NEXT learns your local arrival patterns from your station's own history, so it needs no settings.

## Endpoints

| URL | What |
|---|---|
| `:8080/` | tar1090 live map. Also `/graphs1090`, and the raw feed at `/data/aircraft.json` |
| `:8090/ticker.png?profile=lcd_7in` | A display image (also `.jpg`). Profiles are in `renderer/profiles.toml`: `lcd_7in`, `lcd_wide`, `lcd`, `inkplate` |
| `:8090/overhead.json?profile=…` | The same scene as JSON: overhead list, UP NEXT, special aircraft |
| `:8090/healthz` | `200` while the latest snapshot, by its own timestamp, is under 60 s old, otherwise `503` |
| `:8090/` | Browser preview, refreshes every 10 s |

## Developing the renderer

Everything Python goes through uv:

```bash
cd renderer
uv run pytest                                   # tests, with fixtures cut from real captures
uv run python -m ticker.preview --synthetic     # edge-case scenes -> renderer/preview/
uv run python -m ticker.preview --heatmap 2026-12-08 --at 17:30   # replay a day of the station's heatmaps
AIRCRAFT_URL=http://<hostname>:8080/data/aircraft.json \
  uv run uvicorn --factory ticker.app:create_app --port 8000   # run locally against the live station
```

The renderer's environment variables (`CACHE_DIR`, `HISTORY`, `ROUTES`, `BACKUP_DIR`, `GLOBE_HISTORY`, `TRAIN_DAYS`, …) are documented at the top of `renderer/src/ticker/app.py`. `--heatmap` reads `recordings/globe_history/` (a copy of the station's) and tar1090's `aircraft.csv.gz` and `icao_aircraft_types2.js` from `recordings/tar1090/`, copied out of the ultrafeeder container (CLAUDE.md §8). `recordings/` is gitignored.

To ship a change, run:

```bash
scripts/deploy-renderer.sh <hostname>
```

It rsyncs `renderer/` and `compose.yaml` to the Pi, rebuilds the image there, restarts the container, and waits for `/healthz`. The Pi's copy isn't a git checkout, and its `.env` and `data/` are left alone. Displays pick up the change on their next poll. To change a setting instead (`DASHBOARD_MAP`, say), edit `~/plane-ticker/.env` on the Pi and run `docker compose up -d renderer` there.

## Operations

- **Health:** run `scripts/bench-check.sh` for reception, `docker compose ps` for container health, and check `/healthz` and graphs1090.
- **Logs:** `docker logs renderer --tail 50`. Container logs are capped at 3 × 10 MB each.
- **Data:** everything persistent is under `~/plane-ticker/data/` on the Pi:
  - readsb heatmaps and graphs1090 RRDs
  - `renderer/ticker.sqlite`: the pass history, never pruned
  - route caches and the UP NEXT model
  - `renderer-backup/`: a consistent daily copy of the history
- **Backups:** `scripts/pull-to-nas.sh` runs on another host. At 03:40 it pulls `data/` over SSH with a key the Pi limits to `rrsync -ro`, then copies it to an SMB share with rclone. Setup notes are at the top of the script.
- **Updates:** unattended-upgrades reboots the Pi at 04:00 when a kernel or firmware update needs it, and every container restarts on its own. A WiFi firmware update only takes effect at that reboot, so if WiFi goes bad days later, look back at what was installed. `prepare-pi.sh` makes the journal persistent and installs `wifi-watch`, which logs the WiFi link every minute (`journalctl -u wifi-watch`), so there's a record to look back at.
- **Images:** the sdr-enthusiasts images are pinned in `compose.yaml` to a build tag plus its digest. Nothing changes on a pull until the pin is edited; the header comment there has the steps.
- **Display firmware:** only display-side changes (WiFi, the 20:00–07:00 dimming) need it: `uvx esphome run plane-ticker.yaml` in `firmware/crowpanel/` updates over WiFi, and `uvx esphome logs plane-ticker.yaml` shows what the panel is doing.

## Troubleshooting

| Problem | Check |
|---|---|
| No planes on the map | Coax seated, stick visible in `lsusb` (Realtek), then `scripts/bench-check.sh`. Radio problems are covered in [`docs/phase-1-bench-test.md`](docs/phase-1-bench-test.md#troubleshooting). |
| Display shows "Can't reach the plane ticker" | It can't connect to the Pi on TCP 8090. Check `/healthz`, and that the panel is on the Pi's VLAN or allowed through to that port. |
| Display stays blank | Power: it needs a real 5 V / 2 A supply, and a laptop's USB port may not be enough. Then `uvx esphome logs plane-ticker.yaml`. |
| Mac doesn't see the panel over USB | Its CH340K needs WCH's macOS driver. See [`firmware/README.md`](firmware/README.md). |
| A plane shows `?` or "local flight" for its route | Normal for private aircraft and some flights: neither route service knows every callsign, and routes that don't fit the plane's position are dropped. |
| Hardly any planes overhead | SEA has probably turned to north flow (northerly wind), when its arrivals don't pass over the house. It lands south most of the time. |

## Repository

| Path | Contents |
|---|---|
| `compose.yaml`, `.env.example` | The stack and its documented settings (`.env` is gitignored) |
| `renderer/` | The `ticker` package, `profiles.toml`, fonts, flags, and the basemap in `assets/`, and tests with fixtures |
| `firmware/crowpanel/` | ESPHome config for the 7″ panel (`secrets.yaml` is gitignored) |
| `scripts/` | Pi prep, deploy, bench check, backup pull, the adsb.lol recorder, and generators for the basemap, flags, and country table |
| `docs/` | [Architecture](docs/architecture.md), [roadmap](docs/roadmap.md), the [bench test](docs/phase-1-bench-test.md), and a [windy night of go-arounds](docs/2026-11-07-windy-night.md) |
| `CLAUDE.md` | The working project brief: goals, decisions, current status, open questions |
| `LICENSE` | MIT, for everything except the bundled fonts and flags (SIL OFL) and one adsb.lol test fixture (ODbL) |

The `ticker` package (`renderer/src/ticker/`), one job per module:

| Module | Job |
|---|---|
| `app.py` | FastAPI endpoints, the poller thread, and the UP NEXT trainer process; env vars documented at the top |
| `live.py` | Snapshots in, a `Scene` and cached images out; SQLite flushes and the daily backup copy |
| `feed.py` | Parses `aircraft.json` (and adsb.lol's same format); distance maths |
| `state.py` | Overhead passes per zone |
| `store.py` | SQLite pass history and the backup copy |
| `enrich.py`, `routes.py` | Route lookups (adsb.im batched, then adsbdb, cached), and the check of each route against the plane's position |
| `names.py` | Kid-friendly airline, model, and city names |
| `region.py` | Your region from `.env`: the home airport, airports shown by code, map labels, the basemap |
| `events.py` | Boeing test flight and Chinook watches; a go-around detector that isn't wired in yet |
| `predict.py`, `heatmap.py` | The UP NEXT arrival model, and the readsb heatmap reader it trains on |
| `render.py`, `dashboard.py` | Pillow layouts: rows for small panels, and the 800×480 dashboard |
| `basemap.py`, `silhouettes.py`, `liveries.py`, `countries.py` | The map, plane art, tail fins, and flags |
| `preview.py` | Offline rendering from recordings, heatmaps, or synthetic scenes |

## Data sources and licenses

- **Positions:** this station's antenna, plus MLAT results from the networks it feeds.
- **Registration, type, and operator:** the tar1090 aircraft database built into ultrafeeder (`TAR1090_ENABLE_AC_DB=true`).
- **Routes:** [adsb.im](https://adsb.im)'s route API first, then [adsbdb](https://www.adsbdb.com). Both are batched, rate-limited, and cached. They're free services, so keep it gentle.
- **Map:** US Census TIGER/Line water and roads, and [OurAirports](https://ourairports.com) runways, all public domain. `scripts/build_basemap.py` rebuilds it.
- **Test fixtures:** this station's own captures, plus one night of [adsb.lol](https://adsb.lol) API data under the ODbL 1.0 (see [`renderer/tests/fixtures/README.md`](renderer/tests/fixtures/README.md)).
- **Fonts:** [Atkinson Hyperlegible](https://www.brailleinstitute.org/freefont/) (SIL OFL, `renderer/assets/fonts/OFL.txt`). Flags: see `renderer/assets/flags/OFL.txt`.

## License and disclaimer

The code, configuration, and docs in this repo are under the [MIT License](LICENSE). The bundled fonts and flags keep their own SIL Open Font License (the `OFL.txt` beside each), the basemap data is public domain, and the adsb.lol test fixture (`renderer/tests/fixtures/sea_goarounds_20261107.jsonl.gz`) is under the [Open Database License 1.0](https://opendatacommons.org/licenses/odbl/1.0/): it contains information from adsb.lol, made available here under the ODbL.

This is a personal project, made solely for fun and learning. It isn't for navigation or anything safety-related. It isn't affiliated with or endorsed by Boeing, any airline, FlightAware, Flightradar24, or the other networks and services it feeds or uses. Their names and the airlines' colors appear only to describe the aircraft overhead.
