"""Route sources: adsb.im (primary, batched) and adsbdb (fallback), both cached in SQLite.

RouteChain is what Live uses: adsb.im first; adsbdb only when adsb.im has no
route for the callsign (not while an adsb.im lookup is still pending, so a
stale adsbdb route never flashes up for half a minute), or while adsb.im's
requests are failing.

adsbdb:

Endpoints, checked against the live API on 2026-10-31:
  GET https://api.adsbdb.com/v0/aircraft/{hex}
      -> response.aircraft: type, icao_type, manufacturer, registration,
         registered_owner, ...
  GET https://api.adsbdb.com/v0/callsign/{callsign}
      -> response.flightroute: airline.name, origin.municipality,
         destination.municipality, ...

A miss is HTTP 404 with {"response": "unknown callsign"}. Cache misses too:
private GA flights have no route and will never get one. Network errors are
not cached, so the next lookup retries.

Routes only: type and registration come from aircraft.json (tar1090's database).

adsb.im (AdsbIm), the route API tar1090 uses, checked 2026-12-05:
  POST http://adsb.im/api/0/routeset  {"planes": [{"callsign", "lat", "lng"}, ...]}
      -> [{"callsign", "_airports": [{"iata", "icao", "location", "lat", "lon", ...}],
           "_airport_codes_iata": "SEA-HNL", "plausible": true, ...}, ...]
  Plain http, as adsb.im asks of tar1090. tar1090 sends up to 100 callsigns a
  batch and caches answers for 6 h. We send at most one batch per 30 s, with a
  contact address (ADSBIM_CONTACT) in the User-Agent, from a background thread,
  so rendering never waits on it. "plausible": false means adsb.im itself
  doubts the route for that position; it's treated as no route.
"""

from __future__ import annotations

import json
import logging
import queue
import sqlite3
import threading
import time
from pathlib import Path

import httpx

from ticker.routes import Route, Stop

API = "https://api.adsbdb.com/v0"
USER_AGENT = "plane-ticker/0.1 (hobby ADS-B kids' display)"
log = logging.getLogger("ticker.routes")


class Adsbdb:
    def __init__(self, db_path: Path | str, client: httpx.Client | None = None,
                 check_same_thread: bool = True):
        self.db = sqlite3.connect(db_path, check_same_thread=check_same_thread)
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS cache (key TEXT PRIMARY KEY, body TEXT, fetched REAL)"
        )
        self.client = client or httpx.Client(timeout=10, headers={"User-Agent": USER_AGENT})

    def route(self, callsign: str | None, aircraft: dict | None = None) -> Route | None:
        if not callsign:
            return None
        body = self._get(f"callsign/{callsign}")
        fr = (body or {}).get("flightroute") if isinstance(body, dict) else None
        if not fr:
            return None
        # "For a small number of flightroutes, midpoints are also included" (adsbdb
        # README). Its placement isn't spelled out, so accept it in either spot.
        mid = fr.get("midpoint") or body.get("midpoint")
        stops = tuple(_stop(a) for a in (fr.get("origin"), mid, fr.get("destination")) if a)
        return Route(airline=(fr.get("airline") or {}).get("name"), stops=stops)

    def _get(self, path: str) -> dict | None:
        row = self.db.execute("SELECT body FROM cache WHERE key = ?", (path,)).fetchone()
        if row:
            return json.loads(row[0])
        try:
            r = self.client.get(f"{API}/{path}")
        except httpx.HTTPError:
            return None
        if r.status_code == 404:
            body = None
        elif r.is_success:
            body = r.json().get("response")
        else:
            return None  # 429/5xx: don't cache, retry later
        self.db.execute("INSERT OR REPLACE INTO cache VALUES (?, ?, ?)",
                        (path, json.dumps(body), time.time()))
        self.db.commit()
        return body


def _stop(a: dict) -> Stop:
    return Stop(a.get("iata_code") or a.get("icao_code"), a.get("municipality"),
                a.get("latitude"), a.get("longitude"))


class AdsbIm:
    """adsb.im's route API: queued, batched, cached, and off the render path.

    lookup() never touches the network. It answers from the cache, or queues the
    callsign (with the plane's position, which adsb.im checks the route against)
    for the worker thread, which sends one batch every MIN_INTERVAL_S at most.
    """

    URL = "http://adsb.im/api/0/routeset"
    BATCH = 100
    MIN_INTERVAL_S = 30
    HIT_TTL_S = 6 * 3600  # flight numbers get reused for other routes; tar1090 rechecks after 6 h
    MISS_TTL_S = 3600
    BACKOFF_S = (60, 120, 300, 600)

    def __init__(self, db_path: Path | str, contact: str | None = None,
                 client: httpx.Client | None = None, start: bool = True):
        self.db = sqlite3.connect(db_path, check_same_thread=False)
        self.db.execute("CREATE TABLE IF NOT EXISTS adsbim (callsign TEXT PRIMARY KEY, body TEXT, fetched REAL)")
        ua = f"plane-ticker/0.1 (hobby ADS-B kids' display; {contact})" if contact else USER_AGENT
        self.client = client or httpx.Client(timeout=15, headers={"User-Agent": ua})
        self._lock = threading.Lock()
        self._queue: dict[str, tuple[float | None, float | None]] = {}  # callsign -> (lat, lon)
        self._mem: dict[str, tuple[dict | None, float]] = {}  # callsign -> (route body, fetched)
        self._wake = threading.Event()
        self._last_request = 0.0
        self._failures = 0
        if start:
            threading.Thread(target=self._worker, name="adsbim", daemon=True).start()

    def lookup(self, callsign: str, aircraft: dict | None = None) -> tuple[str, Route | None]:
        """("hit", route), ("miss", None), ("implausible", None) or ("pending", None)."""
        cached = self._cached(callsign)
        if cached is not None:
            body, fetched = cached
            fresh = time.time() - fetched < (self.HIT_TTL_S if body else self.MISS_TTL_S)
            if not fresh:
                self._enqueue(callsign, aircraft)
            if body is None:
                return "miss", None
            if body.get("plausible") is False:
                return "implausible", None
            return "hit", _adsbim_route(body)  # a stale hit is still shown while it's refreshed
        self._enqueue(callsign, aircraft)
        return "pending", None

    def flush_once(self) -> int:
        """Send one batch from the queue. Returns how many callsigns were answered."""
        with self._lock:
            batch = dict(list(self._queue.items())[: self.BATCH])
        if not batch:
            return 0
        planes = [{"callsign": cs, "lat": lat, "lng": lon} for cs, (lat, lon) in batch.items()]
        self._last_request = time.time()
        r = self.client.post(self.URL, json={"planes": planes})
        r.raise_for_status()
        data = r.json()
        if not isinstance(data, list):  # e.g. {"error": "overloaded"}: retry, don't cache misses
            raise TypeError(f"unexpected adsb.im reply: {str(data)[:100]}")
        answers = {a["callsign"]: a for a in data if isinstance(a, dict) and a.get("callsign")}
        now = time.time()
        rows = []
        for cs in batch:
            body = answers.get(cs)
            if body is not None and not _adsbim_route(body).stops:
                body = None  # adsb.im knows the callsign but not where it flies
            rows.append((cs, json.dumps(body) if body else None, now))
            self._mem[cs] = (body, now)
        with self._lock:
            for cs in batch:
                self._queue.pop(cs, None)
            self.db.executemany("INSERT OR REPLACE INTO adsbim VALUES (?, ?, ?)", rows)
            self.db.commit()
        return len(answers)

    def _cached(self, callsign: str) -> tuple[dict | None, float] | None:
        hit = self._mem.get(callsign)
        if hit is None:
            with self._lock:
                row = self.db.execute("SELECT body, fetched FROM adsbim WHERE callsign = ?",
                                      (callsign,)).fetchone()
            if row is None:
                return None
            hit = self._mem[callsign] = (json.loads(row[0]) if row[0] else None, row[1])
        return hit

    def _enqueue(self, callsign: str, aircraft: dict | None) -> None:
        a = aircraft or {}
        with self._lock:
            new = callsign not in self._queue
            self._queue[callsign] = (a.get("lat"), a.get("lon"))
        if new:
            self._wake.set()

    @property
    def failing(self) -> bool:
        """Whether the last request failed (RouteChain then asks adsbdb meanwhile)."""
        return self._failures > 0

    def attempt(self) -> None:
        """flush_once(), counting failures for the backoff. Never raises."""
        try:
            n = self.flush_once()
            self._failures = 0
            log.info("adsb.im answered %d callsign(s)", n)
        except Exception as e:  # keep the queue; try again after a backoff
            self._failures += 1
            self._last_request = time.time()
            self._wake.set()
            log.warning("adsb.im route lookup failed (%d in a row): %s", self._failures, e)

    def _worker(self) -> None:
        while True:
            self._wake.wait()
            wait = self._last_request + self.MIN_INTERVAL_S - time.time()
            if self._failures:
                wait = max(wait, self._last_request
                           + self.BACKOFF_S[min(self._failures, len(self.BACKOFF_S)) - 1] - time.time())
            if wait > 0:
                time.sleep(wait)  # let more callsigns join the batch
            self._wake.clear()
            self.attempt()
            with self._lock:
                if self._queue:
                    self._wake.set()


def _adsbim_route(body: dict) -> Route:
    stops = tuple(Stop(a.get("iata") or a.get("icao"), a.get("location"), a.get("lat"), a.get("lon"))
                  for a in body.get("_airports") or [])
    return Route(airline=None, stops=stops)  # names.AIRLINES has the airline names


class RouteChain:
    """adsb.im first; adsbdb when adsb.im has no route for the callsign, or is failing.

    With background=True (the live renderer), adsbdb is asked from a worker
    thread, so a slow adsbdb never holds up the poller: route() answers from
    memory and the route appears on a later poll.
    """

    RETRY_MISS_S = 600  # adsbdb errors and misses look alike; ask again after this
    MAX_MEMO = 5000

    def __init__(self, primary: AdsbIm | None, fallback: Adsbdb | None, background: bool = False):
        self.primary, self.fallback = primary, fallback
        self._memo: dict[str, tuple[Route | None, float]] = {}
        self._lock = threading.Lock()
        self._asked: set[str] = set()
        self._todo: queue.Queue[str] | None = None
        if background and fallback:
            self._todo = queue.Queue()
            threading.Thread(target=self._fallback_worker, name="adsbdb", daemon=True).start()

    def route(self, callsign: str | None, aircraft: dict | None = None) -> Route | None:
        if not callsign:
            return None
        if self.primary:
            status, route = self.primary.lookup(callsign, aircraft)
            if status == "hit":
                return route
            if status == "implausible" or (status == "pending" and not self.primary.failing):
                return None
        if not self.fallback:
            return None
        if len(self._memo) > self.MAX_MEMO:
            self._memo.clear()  # adsbdb's SQLite cache still has the hits
        memo = self._memo.get(callsign)
        if memo and (memo[0] is not None or time.time() - memo[1] < self.RETRY_MISS_S):
            return memo[0]
        if self._todo is None:
            return self._ask_fallback(callsign)
        with self._lock:
            if callsign not in self._asked:
                self._asked.add(callsign)
                self._todo.put(callsign)
        return None

    def _ask_fallback(self, callsign: str) -> Route | None:
        try:
            route = self.fallback.route(callsign)
        except Exception as e:  # e.g. a reply that isn't JSON: no route this time
            log.warning("adsbdb lookup for %s failed: %s", callsign, e)
            route = None
        self._memo[callsign] = (route, time.time())
        return route

    def _fallback_worker(self) -> None:
        while True:
            callsign = self._todo.get()
            self._ask_fallback(callsign)
            with self._lock:
                self._asked.discard(callsign)
