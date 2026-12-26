# Phase 1: Bench Test

**Goal:** Pi + Pro Stick + antenna in an upstairs window, running ultrafeeder only, with planes on the tar1090 map.

**Done when:** `scripts/bench-check.sh` passes and tar1090 shows real traffic.

## Before you start

You need:

- The N-male → SMA-male pigtail. It's the only way to join the antenna (N-female) to the Pro Stick (SMA-female).
- A high-endurance microSD. The Pi boots and runs from it. (The SSD plan is shelved for now; see `CLAUDE.md`.)

## 0. Optional: bench test on the Mac first

You can prove the antenna, pigtail, and Pro Stick and get the real tar1090 map before the Pi is ready. Docker Desktop can't pass USB into containers, so native readsb owns the stick and ultrafeeder pulls its Beast feed (`compose.mac.yaml`).

1. **SDR++ sanity check.** RTL-SDR, 2.4 MHz, tune to `001.090.000.000` (1090 MHz, not 1.09), gain ~36 dB, Bias T and AGCs off. Set the waterfall Min/Max just above the noise floor (about −85 / −55). Short horizontal dashes around 1090 are aircraft replies. They vanish when you unscrew the antenna. Quit SDR++ afterward.
2. **Decode natively.** `brew install readsb jq`, then `rtl_test -s 2400000` for 30 s (few or no lost bytes). `rtl_test -t` ending in "No E4000 tuner found" is normal for the R820T.
3. **Run the stack.** Fill in `FEEDER_LAT`, `FEEDER_LONG`, and `FEEDER_ALT_M` in `.env`, then:

   ```bash
   scripts/mac-readsb.sh                     # terminal 1; add --interactive for the live table
   docker compose -f compose.yaml -f compose.mac.yaml up -d ultrafeeder
   scripts/bench-check.sh http://localhost:8080 30
   ```

   Map at <http://localhost:8080>. Record fixtures as in step 7 using `localhost:8080`. Don't enable feeding from this setup.

4. **Stop and unplug.** Stop the container, then Ctrl-C `mac-readsb.sh` (or `pkill -f "readsb --device-type rtlsdr"` if it's in the background). Unplug the USB before the coax, to avoid static into the receiver input.

   ```bash
   docker compose -f compose.yaml -f compose.mac.yaml down
   ```

   To restart later, plug in (coax first, then USB) and repeat step 3. Map history and graphs persist in `./data/`.

First run on 2026-11-08: SDR++ showed clean bursts at 1090. readsb decoded positions within a minute, including a south-flow SEA arrival at 3,775 ft. RSSI was −12 to −20 dBFS.

## 1. Flash the OS

In Raspberry Pi Imager, choose **Raspberry Pi OS Lite (64-bit)**. The current release is based on Debian 13 Trixie. Target the microSD. In the customization screen set:

- Hostname of your choice, e.g., `adsb`. The rest of this guide writes it as `<hostname>`: use whichever form resolves on your network, the bare name if your router registers DHCP names in DNS, or `<hostname>.local` (mDNS).
- Username, and your SSH public key (key-only auth)
- WiFi credentials and country
- Locale and timezone

Put the card in the Pi and power it on. The first boot takes a few minutes while it expands the filesystem and applies your settings.

## 2. Check the Pi

```bash
ssh <hostname>
lsblk                    # root filesystem should be on mmcblk0p2
vcgencmd get_throttled   # want throttled=0x0
iw dev wlan0 link        # note the band and signal; prefer 5 GHz
```

If `get_throttled` isn't `0x0`, sort out power first. Otherwise you'll end up chasing odd USB and SDR faults later.

## 3. Copy the repo and prepare the host

From your Mac, in the repo root:

```bash
rsync -a --exclude .venv --exclude data --exclude .git --exclude recordings \
  --exclude CLAUDE.local.md --exclude firmware --exclude .cache ./ <hostname>:plane-ticker/
```

That brings your `.env` along, on purpose. It leaves out what the Pi doesn't need, including private notes and `firmware/` (its `secrets.yaml` holds the display's WiFi and OTA passwords).

Plug in the Pro Stick only **after** the reboot below, on a **black USB 2 port**, on the USB extension.

```bash
ssh <hostname>
cd plane-ticker
scripts/prepare-pi.sh
sudo reboot
```

## 4. Configure

```bash
cd plane-ticker
[ -f .env ] || cp .env.example .env    # rsync already copied your Mac's .env, if you have one
nano .env
```

Make sure `FEEDER_LAT`, `FEEDER_LONG`, and `FEEDER_ALT_M` match where the Pi's antenna sits. If you copied the `.env` from the Mac bench test, update them if the antenna has moved: a different floor changes the altitude, and MLAT will care once you're feeding. Leave the Phase 2 section blank.

## 5. Start it

Set the antenna upright in the window, connect the pigtail, then:

```bash
lsusb | grep -i 0bda:2832    # the Pro Stick
docker compose up -d
docker compose logs -f ultrafeeder
```

Look for rtlsdr opening the device without errors. To test the stick directly:

```bash
docker compose stop ultrafeeder
docker compose run --rm --no-deps --entrypoint rtl_test ultrafeeder -t
docker compose start ultrafeeder
```

## 6. Verify

```bash
scripts/bench-check.sh http://localhost:8080 30
```

Then open on your Mac:

- Map: <http://<hostname>:8080>
- Graphs: <http://<hostname>:8080/graphs1090/>

Compare the map with a public tracker for your area. A window antenna will miss whatever the house blocks, so expect a lopsided range. That's fine here: the real antenna test is Phase 4.

Let it run for a day so autogain can settle and graphs1090 builds a baseline to compare with in Phase 4.

First Pi run on 2026-11-08 (indoor window, before autogain settled): `bench-check` passed with 59 messages/s, 14 aircraft, all with positions, the strongest signal at −4.9 dBFS, and the farthest at 26.6 nm. Keep these for comparison in Phase 4.

## 7. Before moving on

Record some real fixtures for Phase 3 while traffic is overhead, a few times across the day:

```bash
curl -s http://<hostname>:8080/data/aircraft.json \
  > renderer/tests/fixtures/aircraft_$(date +%Y%m%d_%H%M).json
```

Tick the first success criterion in `CLAUDE.md`.

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| `usb_claim_interface error -6` or `Device or resource busy` | A kernel DVB driver holds the stick | Confirm `/etc/modprobe.d/exclusions-rtl2832.conf` exists, then reboot |
| No SDR found | Stick not visible or device rule not applied | Check `lsusb`, reseat it, restart the container |
| Container running, 0 messages | Loose coax, or no line of sight | Check the pigtail, move the antenna to a better window |
| Messages but no positions | Weak signal or early start | Wait 10 minutes for autogain, try a window facing a flight path |
| Strongest signal near 0 dBFS | Overload | Let autogain settle. Don't add an LNA or force gain to max. |
| `bench-check` says location missing | `.env` not filled in | Set the location, then `docker compose up -d` |
| Drops or undervoltage warnings | Weak PSU or a thin USB-C cable | Use the official PSU and a short, good cable |
| Slow or flaky WiFi | Weak signal or a crowded 2.4 GHz band | Use 5 GHz if your access point reaches |
