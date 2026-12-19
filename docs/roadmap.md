# Roadmap

How the project gets from an empty repo to displays on the kids' walls. `CLAUDE.md` holds the design; this file holds the order of work.

| # | Phase | Status | Needs first | Done when |
|---|---|---|---|---|
| 1 | Bench test | **Done 2026-11-08** (Pi on microSD, indoor window) | — | `bench-check.sh` passes, planes on tar1090 |
| 2 | Feeding | **Started 2026-11-21:** FlightAware, adsb.lol, airplanes.live, adsb.fi feeding; FR24 skipped for now; images pinned 2026-12-19 | Phase 1; FlightAware and FR24 accounts | All five aggregators show the station; MLAT synced |
| 3 | Renderer MVP | **Done:** live on the Pi at `:8090` since 2026-12-04 (`/ticker.png`, UP NEXT trained on the station's own heatmaps, and Boeing and Chinook cards); SQLite history 2026-12-05, backed up nightly from 2026-12-10. Not built: the adsb.lol hybrid feed, and showing go-arounds (the detector exists). See [architecture.md](architecture.md#built-vs-planned) | Overhead-zone decision | `/ticker.png` renders live data |
| 4 | On-site test | **Deferred 2026-11-21:** the indoor station stays put | Phases 1–2; WiFi check at the install spot | Antenna position and coax lengths chosen |
| 5 | Display | **Done 2026-12-05:** CrowPanel Advance 7" ESP32-S3 (800×480) running ESPHome (`firmware/crowpanel/`), fetching `/ticker.png?profile=lcd_7in` every 10 s | Display decision; Phase 3 | A physical display shows `/ticker.png` |
| 6 | Outdoor install | **Deferred 2026-11-21** with Phase 4 | Phase 4 results; remaining hardware | Station running outdoors, grounded, and weatherproofed |
| 7 | Polish | **Started:** map card (color-coded, every plane on the map, switchable with `DASHBOARD_MAP`), silhouettes and tail fins, and Boeing and Chinook "LOOK UP!" cards. Still to do: stats, per-kid profiles, go-around card | Phases 3 and 5 | Stats page, icons, per-kid profiles, "look up now" |

**Phases 4 and 6 are deferred to an undetermined later date** (decided 2026-11-21). The indoor bench station gives steady coverage, so it stays where it is and feeds from there. Nothing else waits on them: Phase 5 needs only Phase 3, and Phase 7 needs Phases 3 and 5. The plans below are kept for when they resume.

Phase 3 no longer waits on Phase 1: `scripts/record_adsblol.py` records adsb.lol in the same readsb format (see [2026-11-07-windy-night.md](2026-11-07-windy-night.md)).

## Phase 1: Bench test

Step-by-step in [phase-1-bench-test.md](phase-1-bench-test.md).

## Phase 2: Feeding

Run these on the Pi, in `~/plane-ticker`.

1. Generate the station UUID and add it to `.env` as `MULTIFEEDER_UUID`: `uuidgen`
2. Uncomment `ULTRAFEEDER_CONFIG` in `compose.yaml`. This sends data to adsb.lol, airplanes.live, and adsb.fi.
3. Get a FlightAware feeder ID, set `PIAWARE_FEEDER_ID`, then claim the feeder on FlightAware's PiAware claim page and set its location there (MLAT needs it):
   ```bash
   timeout 30 docker run --rm ghcr.io/sdr-enthusiasts/docker-piaware:latest | grep "my feeder ID"
   ```
4. Create a Flightradar24 account, then get a sharing key and set `FR24_SHARING_KEY`:
   ```bash
   docker run -it --rm --entrypoint /usr/bin/fr24feed \
     ghcr.io/sdr-enthusiasts/docker-flightradar24:latest --signup --configfile=/tmp/config.txt
   ```
   Answers: your account email; blank key; MLAT `no`; continue `yes`; receiver `4`; connection `1`; host `127.0.0.1`; port `30005`; then `no` twice.
5. Run `docker compose up -d`. ultrafeeder and piaware start by default. fr24feed has its own profile: set `COMPOSE_PROFILES=fr24` once `FR24_SHARING_KEY` is set (skipped for now, 2026-11-21).
6. Confirm each feed:
   - adsb.lol, airplanes.live, adsb.fi: their "am I feeding" pages
   - FlightAware: your stats page
   - FR24: <http://<hostname>:8754>
   - MLAT: `docker compose logs ultrafeeder | grep -i mlat`, watching for synced peers
7. Pin the three images to the tags you tested, in `compose.yaml`.

**FR24 will not have MLAT.** fr24feed's signup says MLAT requires its own bundled dump1090, and this stack relays Beast data from ultrafeeder, so `compose.yaml` sets `MLAT=no`. MLAT runs through FlightAware and the three community aggregators. The Secondary goal is unaffected, but the "with MLAT working" success criterion should be read that way.

**Privacy.** Aggregators receive the exact station location. `--privacy` hides the pin on MLAT coverage maps only. `FEEDER_NAME` is sent as the MLAT username, so keep it non-identifying.

## Phase 3: Renderer MVP

Work is on the Mac against recorded fixtures, in this order:

1. `feed.py`: parse aircraft, compute distance from the station, filter to the overhead zone. Handle `alt_baro: "ground"`, missing positions, and trailing spaces in `flight`.
2. `enrich.py`: adsbdb client with a SQLite cache, including cached misses. Prefer `r`, `t`, and `desc` from `aircraft.json` where they're enough.
3. `state.py`: rolling last-N list, closest approach.
4. `render.py`: the layout from `CLAUDE.md` 4d, with airline and city names rather than codes.
5. `app.py`: `/ticker.png`, `/overhead.json`, `/healthz`.
6. Add a `Dockerfile` and a `renderer` service in `compose.yaml`, then point it at `http://ultrafeeder/data/aircraft.json`.

Add dependencies with `uv add` as each module needs them. `/stats.*` waits for Phase 7.

Decide here: overhead-zone radius and ceiling, and whether adsbdb's route data is good enough alone. Routes are looked up by callsign and can be stale, so check them against real flights.

Fix up the `lcd` size in `profiles.toml` once a display is chosen.

## Phase 4: On-site test

*Deferred 2026-11-21.*

1. Check WiFi at the install spot: `iw dev wlan0 link` with the Pi in the box position. If 5 GHz doesn't reach, plan a fix before building anything.
2. Run the box contents from the GFCI, temporarily and in dry weather.
3. Compare antenna positions (a) low, near the box, (b) at the soffit, (c) above the gutter. Give each one an hour or more at a similar time of day, and compare aircraft count, message rate, and max range in graphs1090.
4. Record results in `docs/` and settle the final coax lengths.

## Phase 5: Display

1. Decide Inkplate vs. LCD, and how many, based on where they'll live.
2. Build the firmware MVP in `firmware/`. It only knows the renderer URL and its profile name.
3. Decide where displays sit on the network. On a separate VLAN, allow TCP 8090 to the Pi only.

## Phase 6: Outdoor install

*Deferred 2026-11-21, with Phase 4.*

1. Buy the remaining hardware to the lengths chosen in Phase 4.
2. Drive the rod, run the #6 bond, and resolve the IBT question.
3. Mount the mast, box, arrestor, and cable glands. Fit the breather vent and desiccant.
4. Update `FEEDER_LAT`, `FEEDER_LONG`, and `FEEDER_ALT_M` for the final antenna position, here and on the FlightAware site. Old values will hurt MLAT.
5. Re-run `bench-check.sh` and compare with the Phase 4 numbers.

## Phase 7: Polish

Stats page and endpoints, category icons, highlights for military and heavies, per-kid profiles, the "look up now" alert, and history.

## Verified on 2026-10-31

| Fact | How it was checked |
|---|---|
| Ultrafeeder boots from `compose.yaml`, tar1090 and graphs1090 serve, container reports healthy | Ran the real arm64 image on a Mac, with the USB device removed |
| `bench-check.sh` fails an idle station and passes a decoding one | Ran it against that container, before and after injecting ADS-B test frames |
| `aircraft.json` carries `r`, `t`, and `desc` | Read from the running container |
| `--privacy` reaches `mlat-client` | Read from its startup log, using a localhost test server |
| adsbdb paths and miss format | Called the live API |
| `prepare-pi.sh` completes and is safe to re-run | Ran twice in Debian Trixie, with Docker stubbed |

On 2026-11-08 `prepare-pi.sh` ran cleanly on the real Pi (Raspberry Pi OS Lite, Trixie, microSD). The automatic updates step, added afterward, was re-run and verified the same day: the log lists the Debian stable, Debian-Security, and Raspberry Pi Foundation `main` origins, and the first run upgraded the kernel and `rpi-eeprom`.

**Not yet tested:** real RTL-SDR access, `piaware`, and `fr24feed` (no keys yet; their config was checked to parse only), and live aggregator connections.
