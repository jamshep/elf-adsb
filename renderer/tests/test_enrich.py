import json

import httpx

from ticker.enrich import AdsbIm, RouteChain
from ticker.routes import Route

SEA_HNL = {"callsign": "ASA301", "_airport_codes_iata": "SEA-HNL", "plausible": True, "airline_code": "ASA",
           "_airports": [{"iata": "SEA", "icao": "KSEA", "location": "Seattle", "lat": 47.449, "lon": -122.309},
                         {"iata": "HNL", "icao": "PHNL", "location": "Honolulu", "lat": 21.3187, "lon": -157.922}]}


def server(answers, seen):
    def handle(request):
        seen.append(request)
        asked = [p["callsign"] for p in json.loads(request.content)["planes"]]
        return httpx.Response(200, json=[answers[c] for c in asked if c in answers])
    return httpx.Client(transport=httpx.MockTransport(handle))


def adsbim(tmp_path, answers, seen, contact="ops@example.org"):
    a = AdsbIm(tmp_path / "routes.sqlite", contact=contact, client=server(answers, seen), start=False)
    a.client.headers["User-Agent"] = f"plane-ticker/0.1 (test; {contact})"
    return a


def test_queue_then_batch_then_hit(tmp_path):
    seen = []
    a = adsbim(tmp_path, {"ASA301": SEA_HNL}, seen)
    assert a.lookup("ASA301", {"lat": 46.98, "lon": -124.02}) == ("pending", None)
    assert a.lookup("N123AB", {"lat": 47.6, "lon": -122.3}) == ("pending", None)
    assert seen == []  # lookup() never touches the network
    assert a.flush_once() == 1
    [req] = seen
    assert req.url == "http://adsb.im/api/0/routeset"
    assert json.loads(req.content) == {"planes": [{"callsign": "ASA301", "lat": 46.98, "lng": -124.02},
                                                  {"callsign": "N123AB", "lat": 47.6, "lng": -122.3}]}
    status, route = a.lookup("ASA301")
    assert status == "hit" and [(s.code, s.city) for s in route.stops] == [("SEA", "Seattle"), ("HNL", "Honolulu")]
    assert route.stops[0].lat == 47.449  # positions, for routes.check()
    assert a.lookup("N123AB") == ("miss", None)
    assert a.flush_once() == 0  # nothing left to ask


def test_answers_survive_a_restart(tmp_path):
    a = adsbim(tmp_path, {"ASA301": SEA_HNL}, [])
    a.lookup("ASA301")
    a.flush_once()
    b = adsbim(tmp_path, {}, seen := [])
    assert b.lookup("ASA301")[0] == "hit" and seen == []


def test_batches_are_capped(tmp_path):
    seen = []
    a = adsbim(tmp_path, {}, seen)
    for i in range(AdsbIm.BATCH + 5):
        a.lookup(f"TST{i}")
    a.flush_once()
    assert len(json.loads(seen[0].content)["planes"]) == AdsbIm.BATCH
    a.flush_once()
    assert len(json.loads(seen[1].content)["planes"]) == 5


def test_implausible_and_unknown(tmp_path):
    odd = dict(SEA_HNL, callsign="ASA9", plausible=False)
    empty = {"callsign": "XYZ1", "_airports": [], "_airport_codes_iata": "unknown"}
    a = adsbim(tmp_path, {"ASA9": odd, "XYZ1": empty}, [])
    a.lookup("ASA9"), a.lookup("XYZ1")
    a.flush_once()
    assert a.lookup("ASA9") == ("implausible", None)
    assert a.lookup("XYZ1") == ("miss", None)


def test_errors_keep_the_queue(tmp_path):
    def handle(request):
        return httpx.Response(503)
    a = AdsbIm(tmp_path / "r.sqlite", client=httpx.Client(transport=httpx.MockTransport(handle)), start=False)
    a.lookup("ASA301")
    try:
        a.flush_once()
    except httpx.HTTPStatusError:
        pass
    assert a.lookup("ASA301") == ("pending", None)


class FakeAdsbdb:
    def __init__(self):
        self.calls = []

    def route(self, callsign, aircraft=None):
        self.calls.append(callsign)
        return Route.of("Somebody", ("LAX", "Los Angeles"), ("JFK", "New York"))


def test_chain_falls_back_only_on_a_miss(tmp_path):
    a = adsbim(tmp_path, {"ASA301": SEA_HNL}, [])
    fallback = FakeAdsbdb()
    chain = RouteChain(a, fallback)
    assert chain.route("ASA301") is None and chain.route("N123AB") is None  # pending: no flash of adsbdb
    assert fallback.calls == []
    a.flush_once()
    assert chain.route("ASA301").stops[-1].city == "Honolulu"
    assert chain.route("N123AB").stops[-1].city == "New York"  # adsb.im doesn't know it
    chain.route("N123AB")
    assert fallback.calls == ["N123AB"]  # memoized


def test_chain_without_adsbim_is_adsbdb():
    fallback = FakeAdsbdb()
    assert RouteChain(None, fallback).route("ASA1").stops[0].code == "LAX"
