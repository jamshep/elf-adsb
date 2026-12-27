# How Plane Ticker works

This is the technical tour: what runs where, how data moves, what gets written to disk, and why it's built this way. It assumes you're comfortable with Docker Compose, Python, and home networking. To set the station up, see the README's [quick start](../README.md#quick-start). For what's planned next, see the [roadmap](roadmap.md).

![Architecture: an antenna and USB receiver feed a Raspberry Pi running ultrafeeder, piaware, and the ticker renderer. ultrafeeder and piaware feed four tracking networks. The renderer reads aircraft.json every 5 s, looks up routes from adsb.im and adsbdb, and serves an image the kids' display fetches every 10 s. A devbox pulls the Pi's history nightly and copies it to a NAS.](images/architecture.svg)

The magenta line is the path that matters most: a plane overhead to a picture on the kids' wall. Everything else either feeds the community or keeps history.

## At a glance

| Part | What it is | Where |
|---|---|---|
| Antenna + Pro Stick Plus | 1090 MHz antenna, coax to an RTL-SDR with a built-in SAW filter and LNA | USB 2 port on the Pi |
| Raspberry Pi 4 | Raspberry Pi OS Lite 64-bit on a high-endurance microSD, on WiFi | Indoor bench |
| `ultrafeeder` | readsb decoder, tar1090 map, graphs1090, and an MLAT client and hub | Container, `:8080` |
| `piaware` | FlightAware feeder | Container |
| `fr24feed` | Flightradar24 feeder, **off** (compose profile `fr24`) | Container |
| `renderer` | This repo's Python service: tracks overhead planes, draws the display images | Container, `:8090` |
| Kids' display | Elecrow CrowPanel Advance 7″ (ESP32-S3, 800×480) running ESPHome | Wall, WiFi |
| devbox | Ubuntu LXC container on the homelab; runs the nightly backup | Home LAN |
| NAS | SMB share that holds the backups | Home LAN |

Everything on the Pi is one Compose project (`compose.yaml`). Settings and keys live in `.env`, which is gitignored; `.env.example` documents each variable.

## Radio and decoding

Aircraft broadcast ADS-B position reports on 1090 MHz. The Pro Stick Plus already filters and amplifies, so there's no external LNA, and readsb runs with `READSB_GAIN=auto`. The container gets the stick through `/dev/bus/usb` and a `device_cgroup_rules` entry rather than `devices:`, which upstream recommends because the dongle then survives a hot-plug.

ultrafeeder (from [sdr-enthusiasts](https://github.com/sdr-enthusiasts/docker-adsb-ultrafeeder)) bundles:

- **readsb**: decodes and tracks. It writes `aircraft.json` (the live picture) into tmpfs, and daily heatmaps into `data/ultrafeeder/globe_history/`.
- **tar1090**: the live map at `http://<hostname>:8080/`. `TAR1090_ENABLE_AC_DB=true` makes readsb add registration, ICAO type, description, and operator (`r`, `t`, `desc`, `ownOp`) to each aircraft. The renderer relies on these fields for its names.
- **graphs1090**: message rate, range, signal, and system graphs at `/graphs1090`, stored as RRD files in `data/ultrafeeder/graphs1090/`.
- **mlat-client and an MLAT hub**: for multilateration (below).

## Feeding the networks

| Network | How | MLAT |
|---|---|---|
| adsb.lol, airplanes.live, adsb.fi | ultrafeeder's `ULTRAFEEDER_CONFIG`: Beast out (`beast_reduce_plus_out`) | Yes, with `--privacy`, so the station isn't pinned on their coverage maps |
| FlightAware | piaware, reading Beast from ultrafeeder | Yes; FlightAware's MLAT results come back into ultrafeeder's hub on port 31004 |
| Flightradar24 | `fr24feed`, set up but off | No: fr24feed's MLAT needs its own bundled decoder |

MLAT (multilateration) locates aircraft that don't broadcast their own position, from the time differences between receivers that heard the same message. That's why the station's coordinates and height in `.env` have to be precise: they're the receiver's position for those time differences.

## The renderer

`renderer/` is a Python 3.12 package (`ticker`), managed with uv and run by uvicorn in its own container. It serves:

| Endpoint | Returns |
|---|---|
| `GET /ticker.png?profile=lcd_7in` | The display image for a profile (also `/ticker.jpg`), with an ETag |
| `GET /overhead.json?profile=…` | The same scene as JSON: the overhead list, UP NEXT, any special aircraft |
| `GET /healthz` | `200` when the latest snapshot, by its own timestamp, is under 60 s old, otherwise `503` |
| `GET /` | A browser preview that refreshes every 10 s, with links to every profile |

### The loop

A background thread polls `http://ultrafeeder/data/aircraft.json` every 5 s (`POLL_S`); that's the renderer's only live feed. Each snapshot goes through `Live.ingest()`:

1. **Overhead tracking** (`state.OverheadTracker`): a plane is *overhead* while it's inside the profile's zone: within 5 km and below 10,000 ft for the wall display. A *pass* is one airframe under one callsign inside that zone, keyed on hex + callsign because airframes take a new flight number on the ground. A gap of over 10 minutes starts a new pass.
2. **Names** (`names.py`): airline codes become airline names, ICAO types become plain models ("Boeing 737-900"), and airports become city names. Type and registration come from the tar1090 database fields already in `aircraft.json`, with no network call.
3. **Routes** (`enrich.RouteChain`): see below.
4. **Special aircraft** (`events.SpotWatch`): Boeing test flights (callsign `BOE…` or Boeing as owner) get a card within 15 nm and a "LOOK UP!" card when overhead below 25,000 ft. Chinooks (ICAO type `H47`) get an army-green card within 10 nm and "LOOK UP!" within 4 km below 5,000 ft. A Chinook wins if both are around. A Boeing test flight can circle nearby for hours, so while other planes are around (a pass in the last 5 minutes, or anything in UP NEXT) its standard card takes turns with the usual main card, 20 seconds each (`dashboard.BOEING_TURN_S`). Chinooks and the "LOOK UP!" cards keep the spot to themselves. Every one of these cards takes only the big spot, so UP NEXT and JUST NOW stay on the screen; the "LOOK UP!" card fills it in the style's colors (blue for Boeing, army green for a Chinook), and both cards show the tail number when the database has one (`dashboard.spot_tail_number`).
5. **UP NEXT** (`predict.py`): see below.
6. **Scene**: the result is one immutable `Scene` that every profile renders from.

A reply that isn't an aircraft list, or is no newer than the last snapshot, is skipped. So if readsb stops and ultrafeeder keeps serving its last `aircraft.json`, the scene ages: after 60 s, `/healthz` returns `503` and the image's footer reads "No new plane data since 9:42" in place of the day's count. The planes on screen then age with the clock ("12 min ago", never "RIGHT NOW"), and UP NEXT and the Boeing or Chinook card are left out until data comes back.

### Routes

Route databases look routes up by callsign and are often stale. So the renderer asks two sources and then checks the answer against where the plane actually is:

- **adsb.im** first (`POST http://adsb.im/api/0/routeset`, the API tar1090 uses). Lookups are queued and sent from a worker thread in batches of up to 100 callsigns, at most one batch every 30 s, with backoff on errors, so rendering never waits on the network. Answers are cached for 6 h, misses for 1 h. Requests carry the plane's position and a contact address in the User-Agent (`ADSBIM_CONTACT`, from `.env`). An answer marked `plausible: false` counts as no route.
- **adsbdb** (`/v0/callsign/{callsign}`) only when adsb.im has no route, never while an adsb.im lookup is still pending, unless adsb.im's requests are failing. It's asked from its own worker thread, so a slow answer never holds up the poll.
- **The position check** (`routes.check`): a route the plane is nowhere near is dropped. A plane descending near the home airport (`HOME_AIRPORT`) becomes "? → Seattle", whatever the database says. Every route shown is then localized (`ticker.region`): the home airport takes its configured city name, and `OTHER_AIRPORTS` show by code only, so Boeing Field reads "BFI" rather than a second "Seattle". In the first live comparison, adsbdb disagreed with adsb.im on 5 of 6 SEA arrivals, and adsb.im had them right.

Both caches are SQLite files in `data/renderer/` (`routes.sqlite`, `adsbdb.sqlite`).

### UP NEXT

Arrivals don't fly straight at the house: they fly a downwind leg away from the runway, turn, and come back down the final approach. Five minutes out, a plane that will pass overhead can be pointing away from us, so straight-line extrapolation can't see it coming. `predict.ArrivalModel` learns from history instead. For each ~1 km grid cell, heading sector, and altitude band near the station, it records how often planes there went on to pass overhead, and how long that took. A plane in a cell that usually leads overhead gets that cell's median ETA. A straight-line closest-approach check covers traffic the model hasn't seen.

The model trains on the station's own readsb heatmaps (the last 14 days, `TRAIN_DAYS`), in a separate niced process. On the Pi that takes about 5 minutes and peaks near 1 GB, after which the renderer settles around 90 MB. The model is saved to `data/renderer/` and retrained once it's 20 hours old. In north flow nothing passes overhead, so the same cells stop predicting once the model has seen north-flow days.

### Rendering and caching

Pillow draws each profile's image at most once per scene, and every display gets the same bytes with an ETag. Profiles live in `renderer/profiles.toml`:

| Profile | Size | Layout | Overhead zone |
|---|---|---|---|
| `lcd_7in` | 800×480 color | dashboard | 5 km, 10,000 ft |
| `lcd_wide` | 1024×600 color | dashboard | 5 km, 10,000 ft |
| `lcd` | 320×240 color | rows | 5 km, 15,000 ft |
| `inkplate` | 600×600 grayscale | rows | 5 km, 15,000 ft |

The dashboard layout (`dashboard.py`) has a big card for the latest plane: a north-up map 5 miles around the house, built from a public-domain regional basemap (`assets/map/<BASEMAP>.json`; `scripts/build_basemap.py` makes one for any US area, and a station outside the basemap gets a plain panel), with the plane at its real position and heading and its last 5 minutes of path. Under the number tiles, to the right of the route, the card shows the plane's tail number (the registration, `r` in `aircraft.json`). It's left out when the registration is already the plane's name (no flight number), and when the route needs the room at full size, such as a route with a stop in the middle (`dashboard.tail_number`, `_route_width`). Beside the card are four rows, each with a silhouette and a tail fin in the airline's colors: UP NEXT takes a row per prediction (up to three), and JUST NOW (the latest planes before the main one) fills the rest, so 3+1, 2+2, or 1+3 (the rows have no room for a tail number); with nothing up next it's "Quiet skies right now" and three JUST NOW (`dashboard.just_now_rows`). The planes are color-coded: green for the main card's plane, cyan, violet, and pink for UP NEXT, and orange, coral, and sand for JUST NOW, newest first. Each plane keeps its color in the list and on the map, which shows all of them with their paths. The map zooms out from 5 to 8 miles when that fits everything, and any plane beyond that sits on the edge in its real direction. A JUST NOW plane drops off the map once its path is more than 10 minutes old. `DASHBOARD_MAP` in `.env` switches every profile between this view (`all`, the default) and the original one (`one`: just the main plane, in white, on a fixed 5-mile map); it sets the profiles' `map_planes`, and `docker compose up -d renderer` applies it. The Boeing and Chinook cards' maps show only their own plane either way. The basemap is regional and only centered on the station at render time, so the repo never pins the house.

### Threads and processes

- **uvicorn**: serves requests; they only read the current scene and render (cached per scene).
- **Poller thread**: fetches `aircraft.json` and runs `ingest()`, including the SQLite flushes.
- **adsb.im worker thread**: sends the batched route lookups.
- **Trainer**: a child process (spawned, `nice 10`) for UP NEXT, so training never stalls the poller.

## The display

The CrowPanel runs ESPHome (`firmware/crowpanel/plane-ticker.yaml`, built with `uvx esphome`). An `online_image` fetches `/ticker.png?profile=lcd_7in` every 10 s and draws it full screen. It sends back the ETag, so an unchanged image costs a `304` and no redraw. Downloading and decoding a ~70 KB frame takes about 2.5–6 s on the ESP32-S3. The backlight dims from 20:00 to 07:00 local time.

The firmware knows only the renderer's URL and its profile name. Every layout change happens on the Pi, and the panel never needs reflashing for one.

ESPHome was chosen over ESP-IDF + LVGL because it has this panel built in (`mipi_rgb` model `CROWPANEL-ADVANCE-7`). The display sits on the same VLAN as the Pi: on the IoT VLAN, the firewall blocked its connections to port 8090.

## Storage and the microSD

The Pi boots and runs from a high-endurance microSD, so frequent writes are kept off it:

| What | Where | Write pattern |
|---|---|---|
| readsb live JSON | tmpfs | Constant, but in RAM |
| Container logs | json-file driver, 3 × 10 MB per container | Capped |
| Heatmaps and saved tracks | `data/ultrafeeder/globe_history/` | About 1.2 MB a day |
| graphs1090 RRDs | `data/ultrafeeder/graphs1090/` | Fixed size, rewritten often: most of the ~3 GB a day of card writes |
| Pass history | `data/renderer/ticker.sqlite` | A small transaction every 5 min, and on shutdown |
| Route caches | `data/renderer/routes.sqlite`, `adsbdb.sqlite` | One small write per new callsign |
| UP NEXT model | `data/renderer/arrival_model_*.json` | About 2 MB, rewritten daily |
| Backup copy | `data/renderer-backup/ticker.sqlite` | About 6 MB, once a day |

The renderer keeps its working set in memory. At startup it reloads the last 36 hours from `ticker.sqlite`, so a restart keeps the list and today's counts. Nothing is ever deleted from the history.

## Backups

The Pi has no route to the NAS and never depends on it. Instead the devbox pulls:

1. **03:00:** the renderer writes a consistent copy of `ticker.sqlite` to `data/renderer-backup/`, using SQLite's backup API and then an atomic rename. If it was down at 03:00, it writes one about a minute after it's running again.
2. **03:40:** a systemd timer on the devbox runs `scripts/pull-to-nas.sh`. It rsyncs the dated heatmap folders, the graphs1090 RRDs, and the backup copy over SSH. The Pi's `authorized_keys` limits that key to `rrsync -ro` of `data/` from the devbox's address only. If the history copy is missing, more than 26 h old, or fails SQLite's `quick_check`, the run still copies the rest to the NAS and then exits with an error, so the timer's status shows it. A copy that fails `quick_check` isn't pushed, so it never replaces the good one on the NAS.
3. **Then:** the same script copies the mirror to the NAS with rclone's userspace SMB client. The devbox is an unprivileged LXC container, which can't mount CIFS.

A failed night loses nothing: the next run copies whatever's missing. SQLite never runs over a network share, and the live database file is never copied. To restore the history, stop the renderer and copy the backup back to `data/renderer/ticker.sqlite`.

## Operations

- **Deploy the renderer:** `scripts/deploy-renderer.sh <hostname>` rsyncs `renderer/` and `compose.yaml` to `~/plane-ticker` on the Pi, rebuilds the image there, restarts the container, and waits for `/healthz`. The Pi's copy isn't a git checkout, and its `.env` and `data/` are left alone.
- **Prepare a fresh Pi:** `scripts/prepare-pi.sh` installs Docker and the backup tools, blacklists the DVB drivers that would grab the RTL-SDR, turns on unattended security upgrades, makes the journal persistent (Pi OS keeps it in RAM), and on WiFi installs `wifi-watch`, which logs the link every minute and the nearby access points every 10 minutes (`journalctl -u wifi-watch`).
- **Updates and reboots:** unattended-upgrades reboots the Pi at 04:00 after anything that needs it, such as a kernel or WiFi firmware update. Every container restarts on its own (`restart: unless-stopped`). A WiFi firmware update only takes effect at that reboot, so a WiFi problem can appear days after the update that caused it.
- **Image updates:** the sdr-enthusiasts images are pinned in `compose.yaml` to a `latest-build-N` tag plus its digest, so nothing changes until someone edits the pin; the steps are in the file's header comment.
- **Health:** `/healthz` on the renderer, Docker healthchecks on each container, graphs1090 for the radio, and each network's own feeder status page.

## Built vs. planned

The project brief in `CLAUDE.md` describes some things that aren't built yet:

| Feature | Status |
|---|---|
| Go-around detection | Written and tested against a recorded windy night (`events.GoAroundDetector`), but **not shown on the display yet** |
| Hybrid feed: adsb.lol near the airport, where our antenna loses low arrivals | **Not built.** adsb.lol is used only by `scripts/record_adsblol.py` to record test fixtures; the live feed is ultrafeeder alone |
| `/stats.png`, `/stats.json` | Not built |
| "Look up in 30 seconds!", holding patterns, new-airframe events | Not built (UP NEXT covers part of the first) |
| Outdoor install (mast, enclosure, grounding) | Deferred; the station runs indoors |

## Design choices, briefly

- **Dumb displays.** Displays fetch a finished image and draw it. Layouts change on the Pi, and the same renderer can drive a 7″ LCD, an e-paper panel, or a browser.
- **Render once, serve the same bytes.** One render per scene per profile, with ETags, keeps the Pi idle and the display's WiFi traffic low.
- **Local data first.** Names come from the tar1090 database already in the feed. Only routes need the network, and that happens off the render path.
- **Card-friendly writes.** tmpfs for live data, capped logs, batched SQLite writes. The SSD option was shelved because the card is coping.
- **Pull, don't push, backups.** The Pi holds no NAS credentials and can't reach it. A read-only key on a host that can is enough.
- **The station is the source of truth.** UP NEXT trains on the station's own history, so it fits the arrival paths over this particular house.
