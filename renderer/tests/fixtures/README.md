# Test fixtures

Real captures, cut small, plus one hand-made file. Each `.jsonl.gz` line is one aircraft.json-style snapshot.

| File | What | Source and license |
|---|---|---|
| `aircraft_synthetic.json` | Hand-made aircraft.json with edge cases | Written for these tests; MIT, like the rest of the repo |
| `sea_goarounds_20261107.jsonl.gz` | 20:40–21:30 PST on a windy night with seven go-arounds at SEA ([write-up](../../../docs/2026-11-07-windy-night.md)) | Raw responses from adsb.lol's `/v2/point` API around a public point downtown (47.60, −122.30), plus a `_fetched` timestamp. **Open Database License (ODbL) 1.0**, not MIT: see below |
| `boeing_boe003_20261118.jsonl.gz` | A Boeing 777-9 test flight (BOE003) | This station's own receptions, cut from its readsb heatmaps; MIT |
| `chinook_12-08883_20261202.jsonl.gz` | An Army CH-47 Chinook passing by | This station's own receptions, the helicopter's positions only; MIT |

## adsb.lol data (ODbL)

`sea_goarounds_20261107.jsonl.gz` contains information from [adsb.lol](https://adsb.lol), which is made available here under the [Open Database License (ODbL) 1.0](https://opendatacommons.org/licenses/odbl/1.0/). adsb.lol publishes its API data under that license ([adsb.lol API docs](https://www.adsb.lol/docs/open-data/api/)).

The ODbL is share-alike: if you redistribute this file or a database made from it, keep it under the ODbL and keep this notice. That applies only to this file. The repo's MIT license covers the code that reads it.
