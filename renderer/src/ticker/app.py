"""HTTP endpoints: /ticker.png, /ticker.jpg, /overhead.json, /healthz.

    uv run uvicorn --factory ticker.app:create_app --port 8000

A background thread polls aircraft.json every POLL_S seconds and feeds it to
ticker.live; requests only render (at most once per profile per poll) and serve.

Environment:
  AIRCRAFT_URL   default http://ultrafeeder/data/aircraft.json (inside compose).
                 From the Mac: http://<hostname>:8080/data/aircraft.json
  POLL_S         default 5
  FEEDER_LAT, FEEDER_LONG, FEEDER_TZ   the station; read from the repo's .env
                 when not set
  HOME_AIRPORT, OTHER_AIRPORTS, AIRPORT_MAP_LABELS, BASEMAP   your region:
                 airports and the map; see ticker/region.py
  CACHE_DIR      adsbdb.sqlite, ticker.sqlite (pass history) and the UP NEXT
                 models; default renderer/.cache
  HISTORY        "off" keeps passes in memory only
  BACKUP_DIR     where a consistent copy of ticker.sqlite is written once a
                 day after 03:00, for the nightly pull to the NAS (unset: none)
  ROUTES         "on" (adsb.im, then adsbdb), "adsbdb" (adsbdb only) or "off"
  ADSBIM_CONTACT contact address for adsb.im's User-Agent (from .env, not git)
  GLOBE_HISTORY  readsb's globe_history directory; UP NEXT trains on its
                 heatmaps (unset: no UP NEXT)
  TRAIN_DAYS     default 14
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import logging
import multiprocessing
import os
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import HTMLResponse

from ticker.live import STALE_S, ImageFormat, Live
from ticker.render import RENDERER_DIR, load_profiles
from ticker.store import Store

log = logging.getLogger("ticker")

DEFAULT_PROFILE = "lcd_7in"
RETRAIN_S = 20 * 3600  # UP NEXT models retrain about daily
USER_AGENT = "plane-ticker/0.1 (hobby ADS-B kids' display)"


def create_app(live: Live | None = None, poll: bool = True) -> FastAPI:
    """Build the app. Tests pass their own Live and poll=False."""
    if live is None:
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
        logging.getLogger("httpx").setLevel(logging.WARNING)  # one line per poll otherwise
        live = _live_from_env()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        stop = threading.Event()
        if poll:
            url = os.environ.get("AIRCRAFT_URL", "http://ultrafeeder/data/aircraft.json")
            every = float(os.environ.get("POLL_S", "5"))
            threading.Thread(target=_poll, args=(live, url, every, stop),
                             name="poller", daemon=True).start()
            history = os.environ.get("GLOBE_HISTORY")
            if history:
                days = int(os.environ.get("TRAIN_DAYS", "14"))
                threading.Thread(target=_train, args=(live, Path(history), days, _cache_dir(), stop),
                                 name="trainer", daemon=True).start()
        yield
        stop.set()
        live.flush()  # docker stop / the 04:00 reboot: keep the last few minutes

    app = FastAPI(title="Plane Ticker renderer", lifespan=lifespan)
    app.state.live = live

    def _profile(name: str) -> str:
        if name not in live.profiles:
            raise HTTPException(404, f"unknown profile {name!r}; try one of {sorted(live.profiles)}")
        return name

    def _image(request: Request, profile: str, fmt: ImageFormat) -> Response:
        img = live.image(_profile(profile), fmt)
        if img is None:
            raise HTTPException(503, "no aircraft data yet")
        headers = {"ETag": img.etag, "Cache-Control": "no-cache"}
        if request.headers.get("if-none-match") == img.etag:
            return Response(status_code=304, headers=headers)
        return Response(img.body, media_type=img.media_type, headers=headers)

    # Plain `def`: FastAPI runs these in its thread pool, so a slow render
    # doesn't stall /healthz.
    @app.get("/ticker.png")
    def ticker_png(request: Request, profile: str = DEFAULT_PROFILE):
        return _image(request, profile, "png")

    @app.get("/ticker.jpg")
    def ticker_jpg(request: Request, profile: str = DEFAULT_PROFILE):
        return _image(request, profile, "jpeg")

    @app.get("/overhead.json")
    def overhead(profile: str = DEFAULT_PROFILE):
        scene = live.scene
        rows, upcoming = live.overhead(_profile(profile))
        return {
            "profile": profile,
            "now": scene.now if scene else None,
            "aircraft": [dataclasses.asdict(r) for r in rows],
            "up_next": [dataclasses.asdict(r) for r in upcoming],
            "special": ({"kind": scene.special.kind, "callsign": scene.special.callsign}
                        if scene and scene.special else None),
        }

    @app.get("/healthz")
    def healthz(response: Response):
        # Judged by the snapshot's own time, so a feed that keeps answering 200
        # with the same old aircraft.json (readsb stopped) still goes red.
        age = live.snapshot_age()
        ok = age is not None and age <= STALE_S
        if not ok:
            response.status_code = 503
        return {"ok": ok, "last_snapshot_age_s": None if age is None else round(age, 1)}

    @app.get("/", response_class=HTMLResponse)
    def index():
        links = "".join(
            f'<li><a href="ticker.png?profile={n}">{n}</a> ({p.width}×{p.height})</li>'
            for n, p in live.profiles.items())
        return (f"<!doctype html><title>Plane Ticker</title>"
                f"<meta http-equiv=refresh content=10>"
                f'<img src="ticker.png?profile={DEFAULT_PROFILE}" style="max-width:100%">'
                f"<ul>{links}</ul>")

    return app


def _live_from_env() -> Live:
    from ticker import region
    from ticker.preview import settings, station

    env = settings()  # the environment, then the repo's .env (when run outside compose)
    region.use(region.from_env(env))
    lat, lon = station()
    routes = None
    mode = os.environ.get("ROUTES", "on")
    if mode != "off":
        from ticker.enrich import AdsbIm, Adsbdb, RouteChain

        # check_same_thread is off: it's opened here and used from RouteChain's worker
        adsbdb = Adsbdb(_cache_dir() / "adsbdb.sqlite", check_same_thread=False)
        adsbim = None if mode == "adsbdb" else AdsbIm(
            _cache_dir() / "routes.sqlite", contact=os.environ.get("ADSBIM_CONTACT") or None)
        routes = RouteChain(adsbim, adsbdb, background=True)
    tz = ZoneInfo(env.get("FEEDER_TZ") or "America/Los_Angeles")
    store = (Store(_cache_dir() / "ticker.sqlite", backup_dir=os.environ.get("BACKUP_DIR") or None)
             if os.environ.get("HISTORY", "on") != "off" else None)
    profiles = load_profiles(map_planes=os.environ.get("DASHBOARD_MAP") or None)
    return Live(lat, lon, profiles, tz, routes, store)


def _cache_dir() -> Path:
    cache = Path(os.environ.get("CACHE_DIR", RENDERER_DIR / ".cache"))
    cache.mkdir(parents=True, exist_ok=True)
    return cache


def _train(live: Live, history: Path, days: int, cache: Path, stop: threading.Event) -> None:
    """Keep each UP NEXT zone's ArrivalModel fresh, trained on the station's own heatmaps.

    A saved model is used right away after a restart; it's retrained once it's
    older than RETRAIN_S. On the Pi, training on two weeks takes ~5 minutes and
    ~900 MB, so it runs in a child process at low priority: the poller keeps the
    GIL, and the memory goes back to the system when the child exits.
    """
    from ticker.heatmap import day_files
    from ticker.predict import ArrivalModel

    spawn = multiprocessing.get_context("spawn")
    lat, lon = live.station
    loaded: dict[Path, float] = {}  # model file -> mtime of the copy in use
    while not stop.is_set():
        for radius, ceiling in sorted(live.prediction_zones()):
            path = cache / f"arrival_model_{radius:g}km_{ceiling}ft.json"
            try:
                mtime = path.stat().st_mtime if path.exists() else None
                if mtime is not None and loaded.get(path) != mtime:
                    # Only a new file replaces the model: a new UpNext would drop
                    # the planes on screen and their smoothed ETAs.
                    try:
                        model = ArrivalModel.load(path)
                    except (OSError, ValueError, KeyError, TypeError) as e:
                        log.warning("UP NEXT model %s unreadable (%s); retraining", path, e)
                        mtime = None
                    else:
                        if (model.lat, model.lon) != (lat, lon):
                            log.info("UP NEXT model %s is for another station; retraining", path)
                            mtime = None
                        else:
                            live.set_model(model)
                            loaded[path] = mtime
                if mtime is not None and time.time() - mtime < RETRAIN_S:
                    continue
                today = dt.datetime.now(dt.UTC).date()
                files = [f for i in range(days, -1, -1)
                         for f in day_files(history, str(today - dt.timedelta(days=i)))]
                if not files:
                    # A new station, or a wrong mount. Keep any model there is (never
                    # overwrite it with an empty one); with none, an untrained model
                    # still gives the straight-line predictions.
                    log.warning("no heatmaps under %s for the last %d days; UP NEXT not trained",
                                history, days)
                    if (radius, ceiling) not in live.up_next:
                        live.set_model(ArrivalModel(lat, lon, radius, ceiling))
                    continue
                t0 = time.time()
                child = spawn.Process(target=_train_to_file, name="trainer",
                                      args=(lat, lon, radius, ceiling, files, path))
                child.start()
                child.join()
                if child.exitcode != 0:
                    raise RuntimeError(f"trainer exited with {child.exitcode}")
                model = ArrivalModel.load(path)
                live.set_model(model)
                loaded[path] = path.stat().st_mtime
                log.info("trained UP NEXT for %gkm/%dft on %d heatmap files in %.0fs (%d cells)",
                         radius, ceiling, len(files), time.time() - t0, len(model.cells))
            except Exception:
                log.exception("training UP NEXT for %gkm/%dft failed", radius, ceiling)
        stop.wait(3600)


def _train_to_file(lat, lon, radius, ceiling, files: list[Path], path: Path) -> None:
    """Runs in the child process. Writes to a temp file, so a crash never leaves half a model."""
    from ticker.heatmap import snapshots
    from ticker.predict import ArrivalModel

    try:
        os.nice(10)
    except OSError:  # some sandboxes refuse; training still works, just not niced
        pass
    tmp = path.with_suffix(".tmp")
    ArrivalModel(lat, lon, radius, ceiling).train(snapshots(files)).save(tmp)
    os.replace(tmp, path)


def _poll(live: Live, url: str, every: float, stop: threading.Event) -> None:
    backoff = every
    with httpx.Client(timeout=5, headers={"User-Agent": USER_AGENT}) as client:
        while not stop.is_set():
            try:
                r = client.get(url)
                r.raise_for_status()
                snapshot = r.json()
                if not _looks_like_snapshot(snapshot):
                    raise ValueError("not an aircraft.json snapshot")
                if live.scene is None or _snapshot_time(snapshot) > live.scene.now:
                    live.ingest(snapshot)  # an unchanged (or older) snapshot is skipped
                backoff = every
            except Exception as e:  # keep serving the last scene; /healthz goes red
                log.warning("poll %s failed: %s", url, e)
                backoff = min(backoff * 2, 60)
            stop.wait(backoff)


def _snapshot_time(snapshot: dict) -> float:
    now = float(snapshot["now"])
    return now / 1000 if now > 1e11 else now  # adsb.lol sends milliseconds


def _looks_like_snapshot(snapshot) -> bool:
    return (isinstance(snapshot, dict) and isinstance(snapshot.get("now"), (int, float))
            and isinstance(snapshot.get("aircraft", snapshot.get("ac")), list))
