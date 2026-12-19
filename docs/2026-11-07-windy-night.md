# Windy night at SEA, 2026-11-07

We recorded adsb.lol overnight (19:29 to 07:00 PST) on a gusty, low-pressure night (QNH ~1006 hPa) to get real go-arounds for testing, before the station hardware existed.

- **Capture:** `scripts/record_adsblol.py` polled a single `/v2/point` query centered between SEA and Kenmore with a 20 nm radius. That's about 4,400 snapshots and 7.6 MB gzipped, kept in `recordings/` (gitignored).
- **Fixture:** 20:40 to 21:30 is in `renderer/tests/fixtures/sea_goarounds_20261107.jsonl.gz`: 299 snapshots, 220 KB. Each line is one raw API response plus `_fetched` (unix ms).

## Go-arounds: seven in 21 minutes

| Time (PST) | Flight | Hex | Type | Lowest point | Climbed to |
|---|---|---|---|---|---|
| 20:44 | ASA82 | a7fdab | B737 | 1,175 ft, 2.6 nm out | 4,275 ft |
| 20:47 | ASA322 | a2c087 | B739 | 1,050 ft, 2.2 nm | 6,175 ft |
| 20:49 | AAL1211 | a1427f | A321 | 1,425 ft, 3.2 nm | 4,250 ft |
| 20:52 | SKW4618 | a2e9a3 | E75L | 1,200 ft, 2.6 nm | 4,225 ft |
| 20:56 | ASA569 | ac7a5b | B39M | 925 ft, 1.9 nm | 4,650 ft |
| 20:58 | UAL762 | a59197 | A320 | 1,800 ft, 4.5 nm | 4,250 ft |
| 21:05 | SWA225 | ac7d90 | B737 | 725 ft, 1.2 nm | 3,325 ft |

Altitudes are barometric. With QNH 1006 they read about 200 ft above true altitude, and SEA's elevation is 433 ft.

- SEA nearly stopped landing. A normal pace is 6 to 7 landings per 10 minutes, but only 4 landed between 20:40 and 21:00. The pace was back to normal by about 21:30, which looks like a burst of gusts or wind shear.
- SWA225 landed at 21:18 and UAL762 at 21:22, each after a loop north. ASA322 climbed away south and never came back into the recorded area, so it possibly diverted (unconfirmed). There were no other go-arounds all night.
- Every SEA arrival all night (149) used runway 16 (south flow).

## Lessons

1. **Judge each approach on its own low point.** The first detector took each flight's overall minimum altitude. For a plane that goes around and then lands, that minimum is the landing, so it missed 6 of 7.
2. **Callsigns change on the ground.** Several of these airframes later left under their next flight number (for example, a7fdab arrived as ASA82 and left as ASA347). Key the logbook and events on hex + callsign, and take the callsign at the moment of the event.
3. **adsb.lol sees the low end of SEA arrivals** (SWA225 at 725 ft, 1.2 nm out). A home antenna probably won't, which is the reason for the hybrid feed.
4. **adsb.lol rate-limits at about 11 requests per minute.** 5 s polling got one 429 every minute. 10 s polling had one 429 all night.
5. **adsbdb routes are unreliable for Alaska.** ASA391 was listed as SAN → PDX while it landed at SEA, and ASA322 and ASA122 also didn't fit. Cross-check routes.
6. **"Not in the aircraft DB" is common.** adsb.lol had no type for several ordinary SkyWest, Horizon, and Delta jets, so it can't on its own be a sign of a new Boeing airframe.
7. **adsb.lol's point data carries `r`, `t`, `dbFlags`** but not `desc` or `ownOp`. Kid-friendly model and operator names need tar1090-db locally or adsbdb.

## Also seen

Ex-Hawaiian A330s and 787-9s flying as Alaska (N375HA, N399HA, N780HA, N782HA). Widebodies included a Turkish A350, Singapore A350, Korean A350 and 777-300ER, China Airlines A350, EVA 787-10s, a BA 787-10, and Delta A350s. Overnight freighters included a Cathay 747-8F, a Cargolux 747-400F, AeroLogic, China Cargo, and China Southern 777Fs, and several FedEx, UPS, ABX, and ATI 767s. There was also an Air Methods EC135 air ambulance (N959AL). The most common type was the E175 (47 of 273 aircraft). No Boeing test flights (BOE callsigns) were seen.
