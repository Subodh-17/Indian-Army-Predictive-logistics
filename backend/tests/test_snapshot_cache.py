"""Audit W-5 / AC-5: single-flight snapshot & engine cache, mutation invalidation, bounded TTL/LRU, byte-identical golden responses, and timing benchmark.

Concurrency tests synchronise on cache state (`stats()` counters, gate events) instead of sleeping, so thread scheduling cannot change
their outcome.
"""
from __future__ import annotations

import statistics
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from app import repository as repo
from app.errors import NotReadyError
from app.services import engine, snapshot_cache
from app.services.domain import Params
from app.services.snapshot_cache import SnapshotCache


def _wait_until(pred, timeout: float = 5.0) -> bool:
    """Poll `pred` until it is true (deterministic hand-off point for the thread tests)."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(0.001)
    return False


# ------------------------------------------------------------------------------------------------ unit tests (no DB needed)
def test_single_flight_coalesces_ten_concurrent_cold_requests(snap):
    load_calls = 0
    compute_calls = 0
    count_lock = threading.Lock()
    entered = threading.Event()
    proceed = threading.Event()

    def slow_load(_db):
        nonlocal load_calls
        with count_lock:
            load_calls += 1
        entered.set()
        assert proceed.wait(timeout=5.0)
        return snap

    def track_compute(s, p):
        nonlocal compute_calls
        with count_lock:
            compute_calls += 1
        return engine.compute(s, p)

    cache = SnapshotCache(
        ttl_s=30.0,
        version_fn=lambda _db: (1, 0, "inv", "fc"),
        snapshot_fn=slow_load,
        compute_fn=track_compute,
    )

    with ThreadPoolExecutor(max_workers=10) as pool:
        futures = [pool.submit(cache.get_or_load, None, Params()) for _ in range(10)]  # type: ignore[arg-type]
        assert entered.wait(timeout=5.0)
        # Release the leader only once all nine others have joined its in-flight fill.
        assert _wait_until(lambda: cache.stats()["coalesced"] == 9)
        proceed.set()
        results = [f.result(timeout=5.0) for f in futures]

    assert load_calls == 1
    assert compute_calls == 1
    assert all(r[1] is results[0][1] for r in results)
    st = cache.stats()
    assert st["misses"] == 1
    assert st["coalesced"] == 9


def test_single_flight_errors_are_never_cached_and_waiters_recover(snap):
    attempts = 0
    lock = threading.Lock()
    gate = threading.Event()

    def flaky_load(_db):
        nonlocal attempts
        with lock:
            attempts += 1
            first = attempts == 1
        if first:
            assert gate.wait(timeout=5.0)
            raise NotReadyError("forecasts still bootstrapping")
        return snap

    cache = SnapshotCache(ttl_s=30.0, version_fn=lambda _db: (1, 0, "inv", "fc"), snapshot_fn=flaky_load)

    with ThreadPoolExecutor(max_workers=5) as pool:
        leader = pool.submit(cache.get_or_load, None, Params())  # type: ignore[arg-type]
        assert _wait_until(lambda: cache.stats()["misses"] == 1)
        waiters = [pool.submit(cache.get_or_load, None, Params()) for _ in range(4)]  # type: ignore[arg-type]
        assert _wait_until(lambda: cache.stats()["coalesced"] == 4)
        gate.set()
        for f in [leader, *waiters]:
            with pytest.raises(NotReadyError):
                f.result(timeout=5.0)

    # The error was never cached: the next request is a fresh, successful fill.
    s_ok, r_ok = cache.get_or_load(None, Params())  # type: ignore[arg-type]
    assert r_ok.risk_index >= 0 and s_ok is snap
    assert attempts == 2


def test_invalidation_during_inflight_fill_prevents_stale_writeback(snap):
    load_calls = 0
    started = threading.Event()
    release = threading.Event()

    def gated_load(_db):
        nonlocal load_calls
        load_calls += 1
        if load_calls == 1:
            started.set()
            assert release.wait(timeout=5.0)
        return snap

    cache = SnapshotCache(
        ttl_s=30.0,
        version_fn=lambda _db: (1, 0, "inv", "fc"),
        snapshot_fn=gated_load,
    )

    with ThreadPoolExecutor(max_workers=1) as pool:
        fut = pool.submit(cache.get_or_load, None, Params())  # type: ignore[arg-type]
        assert started.wait(timeout=5.0)
        cache.invalidate()
        release.set()
        fut.result(timeout=5.0)

    # Pre-invalidation fill must NOT populate post-invalidation entries
    assert cache.stats()["result_entries"] == 0
    assert cache.stats()["snapshot_entries"] == 0
    cache.get_or_load(None, Params())  # type: ignore[arg-type]
    assert load_calls == 2


def test_request_started_after_invalidate_never_joins_a_pre_invalidation_fill():
    """A write that commits (and invalidates) while a fill is running must not let later requests receive that fill's data."""
    gate = threading.Event()
    loads: list[int] = []

    def load(_db):
        loads.append(1)
        if len(loads) == 1:
            assert gate.wait(timeout=5.0)
            return "PRE_WRITE_SNAPSHOT"
        return "POST_WRITE_SNAPSHOT"

    cache = SnapshotCache(version_fn=lambda _db: ("same-token",), snapshot_fn=load, compute_fn=lambda s, p: ("RES", s))

    with ThreadPoolExecutor(max_workers=2) as pool:
        before = pool.submit(cache.get_or_load, None, Params())  # type: ignore[arg-type]
        assert _wait_until(lambda: len(loads) == 1)
        cache.invalidate()                                    # the write commits here
        after = pool.submit(cache.get_or_load, None, Params())  # type: ignore[arg-type]
        assert _wait_until(lambda: len(loads) == 2)           # started its own fill instead of joining
        gate.set()
        assert before.result(timeout=5.0)[0] == "PRE_WRITE_SNAPSHOT"   # began before the write: either state is acceptable
        assert after.result(timeout=5.0)[0] == "POST_WRITE_SNAPSHOT"

    assert cache.stats()["coalesced"] == 0
    assert cache.get_or_load(None, Params())[0] == "POST_WRITE_SNAPSHOT"  # type: ignore[arg-type]
    assert len(loads) == 2                                     # and the post-write fill was the one stored


def test_detached_fill_finishing_late_does_not_release_the_newer_fill():
    """After invalidate(), the old leader must remove only its own in-flight entry, never the newer leader's."""
    gate_old, gate_new = threading.Event(), threading.Event()
    loads: list[str] = []

    def load(_db):
        n = len(loads) + 1
        loads.append(f"L{n}")
        assert (gate_old if n == 1 else gate_new).wait(timeout=5.0)
        return f"SNAP{n}"

    cache = SnapshotCache(version_fn=lambda _db: ("same-token",), snapshot_fn=load, compute_fn=lambda s, p: ("RES", s))

    with ThreadPoolExecutor(max_workers=3) as pool:
        old = pool.submit(cache.get_or_load, None, Params())  # type: ignore[arg-type]
        assert _wait_until(lambda: len(loads) == 1)
        cache.invalidate()
        new = pool.submit(cache.get_or_load, None, Params())  # type: ignore[arg-type]
        assert _wait_until(lambda: len(loads) == 2)
        gate_old.set()
        assert old.result(timeout=5.0)[0] == "SNAP1"
        third = pool.submit(cache.get_or_load, None, Params())  # type: ignore[arg-type]
        assert _wait_until(lambda: cache.stats()["coalesced"] == 1)   # joined the newer fill
        gate_new.set()
        assert new.result(timeout=5.0)[0] == "SNAP2"
        assert third.result(timeout=5.0)[0] == "SNAP2"

    assert loads == ["L1", "L2"]


def test_bounded_ttl_and_lru_capacity_eviction(snap):
    now = [100.0]
    loads = 0
    computes = 0

    def load_fn(_db):
        nonlocal loads
        loads += 1
        return snap

    def compute_fn(s, p):
        nonlocal computes
        computes += 1
        return engine.compute(s, p)

    cache = SnapshotCache(
        ttl_s=30.0,
        max_entries=3,
        clock=lambda: now[0],
        version_fn=lambda _db: (1, 0, "inv", "fc"),
        snapshot_fn=load_fn,
        compute_fn=compute_fn,
    )

    cache.get_or_load(None, Params(demand=0.0))  # type: ignore[arg-type]
    cache.get_or_load(None, Params(demand=0.0))  # type: ignore[arg-type]
    assert loads == 1 and computes == 1

    # Advancing just under 30s remains cached; reaching >= 30s expires TTL
    now[0] = 129.9
    cache.get_or_load(None, Params(demand=0.0))  # type: ignore[arg-type]
    assert loads == 1 and computes == 1

    now[0] = 130.0
    cache.get_or_load(None, Params(demand=0.0))  # type: ignore[arg-type]
    assert loads == 2 and computes == 2

    # Different scenario params reuse fresh snapshot without reloading DB snapshot, and evict beyond max_entries=3
    for d in (0.1, 0.2, 0.3, 0.4):
        cache.get_or_load(None, Params(demand=d))  # type: ignore[arg-type]
    assert cache.stats()["result_entries"] == 3
    assert loads == 2


def test_lru_evicts_the_least_recently_used_result_and_snapshot(snap):
    ver = ["v1"]
    loads: list[str] = []

    def load(_db):
        loads.append(ver[0])
        return snap

    cache = SnapshotCache(max_entries=2, version_fn=lambda _db: ver[0], snapshot_fn=load, compute_fn=lambda s, p: ("RES", p.demand))
    a, b, c = Params(demand=0.1), Params(demand=0.2), Params(demand=0.3)

    # Results: a, b, then a hit makes b the least recently used, so c evicts b (FIFO would evict a).
    cache.get_or_load(None, a)  # type: ignore[arg-type]
    cache.get_or_load(None, b)  # type: ignore[arg-type]
    cache.get_or_load(None, a)  # type: ignore[arg-type]
    cache.get_or_load(None, c)  # type: ignore[arg-type]
    hits, misses = cache.stats()["hits"], cache.stats()["misses"]
    cache.get_or_load(None, a)  # type: ignore[arg-type]
    assert cache.stats()["hits"] == hits + 1
    cache.get_or_load(None, b)  # type: ignore[arg-type]
    assert cache.stats()["misses"] == misses + 1

    # Snapshots: v1, v2, then reusing v1 makes v2 the least recently used, so v3 evicts v2.
    ver[0] = "v2"
    cache.get_or_load(None, a)  # type: ignore[arg-type]
    ver[0] = "v1"
    cache.get_or_load(None, Params(demand=0.4))  # type: ignore[arg-type]
    ver[0] = "v3"
    cache.get_or_load(None, a)  # type: ignore[arg-type]
    ver[0] = "v1"
    cache.get_or_load(None, Params(demand=0.45))  # type: ignore[arg-type]
    ver[0] = "v2"
    cache.get_or_load(None, Params(demand=0.46))  # type: ignore[arg-type]
    assert loads == ["v1", "v2", "v3", "v2"]
    assert cache.stats()["snapshot_entries"] == 2 and cache.stats()["result_entries"] == 2



def test_derived_result_ttl_cannot_exceed_parent_snapshot_ttl(snap):
    now = [100.0]
    loads = 0
    computes = 0

    def load_fn(_db):
        nonlocal loads
        loads += 1
        return snap

    def compute_fn(s, p):
        nonlocal computes
        computes += 1
        return engine.compute(s, p)

    cache = SnapshotCache(
        ttl_s=30.0,
        clock=lambda: now[0],
        version_fn=lambda _db: ("v1",),
        snapshot_fn=load_fn,
        compute_fn=compute_fn,
    )
    cache.get_or_load(None, Params(demand=0.0))  # type: ignore[arg-type]
    now[0] = 129.9
    cache.get_or_load(None, Params(demand=0.1))  # type: ignore[arg-type]
    assert loads == 1 and computes == 2
    now[0] = 130.0
    cache.get_or_load(None, Params(demand=0.1))  # type: ignore[arg-type]
    assert loads == 2 and computes == 3


def test_version_read_rechecks_if_invalidated_before_lock():
    versions = iter(["V_old", "V_new"])
    loads: list[str] = []
    entered = threading.Event()
    proceed = threading.Event()

    def ver_fn(_db):
        v = next(versions)
        if v == "V_old":
            entered.set()
            assert proceed.wait(timeout=5.0)
        return (v,)

    cache = SnapshotCache(version_fn=ver_fn, snapshot_fn=lambda _db: (loads.append("L") or "SNAP"), compute_fn=lambda s, p: ("RES", s))

    # Simulates invalidate() running while version_fn was still returning V_old.
    cache_invalidation_done = threading.Event()
    def trigger():
        assert entered.wait(timeout=5.0)
        cache.invalidate()
        cache_invalidation_done.set()
        proceed.set()

    with ThreadPoolExecutor(max_workers=2) as pool:
        inv = pool.submit(trigger)
        res = pool.submit(cache.get_or_load, None, Params())  # type: ignore[arg-type]
        inv.result(timeout=5.0)
        assert cache_invalidation_done.is_set()
        assert res.result(timeout=5.0)[0] == "SNAP"

    assert ("V_old",) not in cache._snapshots
    assert ("V_new",) in cache._snapshots
    assert (("V_old",), (0.0, 0.0, 0.0, 1.0)) not in cache._results
    assert (("V_new",), (0.0, 0.0, 0.0, 1.0)) in cache._results

# ---------------------------------------------------------------------------- live PostGIS & API integration tests (AC-5)
def test_consecutive_gets_call_load_snapshot_once_and_reuse_snapshot_across_scenarios(client, monkeypatch):
    calls = {"load": 0}
    real_load = repo.load_snapshot

    def counting_load(db):
        calls["load"] += 1
        return real_load(db)

    monkeypatch.setattr(repo, "load_snapshot", counting_load)

    for path in ("/api/dashboard/summary", "/api/dashboard", "/api/priority", "/api/allocation", "/api/alerts", "/api/inventory", "/api/locations"):
        r = client.get(path)
        assert r.status_code == 200
    assert calls["load"] == 1

    # Switching scenario parameters reuses cached DB Snapshot without another load_snapshot()
    assert client.get("/api/dashboard?demand=0.2&weather=0.5").status_code == 200
    assert client.get("/api/priority?demand=0.2&weather=0.5").status_code == 200
    assert calls["load"] == 1


def test_every_mutation_path_invalidates_the_cache_even_when_the_version_token_does_not_change(client, operator_client, monkeypatch):
    """The version token is frozen here, so a GET can only see a write if that write called invalidate()."""
    loads = {"n": 0}
    real_load = repo.load_snapshot

    def counting_load(db):
        loads["n"] += 1
        return real_load(db)

    frozen = SnapshotCache(ttl_s=30.0, version_fn=lambda _db: ("frozen-token",), snapshot_fn=counting_load)
    monkeypatch.setattr(snapshot_cache, "_default_cache", frozen)

    assert client.post("/api/iot/reset").status_code == 200

    def _base_food_stock() -> float:
        rows = client.get("/api/inventory?location=Base_01&supply=Food").json()
        assert len(rows) == 1
        return float(rows[0]["stock"])

    def _inventory() -> dict:
        return {(r["location"], r["supply"]): r["stock"] for r in client.get("/api/inventory").json()}

    start_stock = _base_food_stock()
    warm = loads["n"]
    assert _base_food_stock() == start_stock and loads["n"] == warm        # warm: no reload without a write

    # 1. POST /api/iot/update (IoT scan ingest)
    r_upd = operator_client.post(
        "/api/iot/update",
        json={"device_id": "DEV-W5", "tag_id": "TAG-W5", "event_type": "ISSUE", "location_id": "Base_01", "supply_id": "Food", "quantity": 50},
    )
    assert r_upd.status_code == 200
    assert _base_food_stock() == pytest.approx(start_stock - 50.0, abs=0.5)

    # 2. POST /api/iot/simulate
    before_sim_inv = _inventory()
    assert operator_client.post("/api/iot/simulate", json={"count": 3}).status_code == 200
    assert _inventory() != before_sim_inv

    # 3. POST /api/iot/reset
    assert client.post("/api/iot/reset").status_code == 200
    assert _base_food_stock() == pytest.approx(start_stock, abs=0.5)

    # 4. POST /api/forecast/recompute: the next GET must reload the snapshot (new forecasts)
    assert client.get("/api/dashboard").status_code == 200
    before_fc = loads["n"]
    assert client.post("/api/forecast/recompute").status_code == 200
    assert client.get("/api/dashboard").status_code == 200
    assert loads["n"] == before_fc + 1

    # 5. POST /api/simulation/run writes only simulation_runs: the cache must stay warm
    inv_before_run, loads_before_run = frozen.stats()["invalidations"], loads["n"]
    assert operator_client.post("/api/simulation/run", json={"demand_increase": 0.15}).status_code == 200
    assert client.get("/api/dashboard").status_code == 200
    assert frozen.stats()["invalidations"] == inv_before_run
    assert loads["n"] == loads_before_run


def test_out_of_order_iot_commits_change_the_version_token(client):
    """Sequence ids are not commit-ordered: the event with the lower id can commit last. The token must still change."""
    from app.database import SessionLocal, set_db_context

    def _ev(loc: str, tag: str) -> dict:
        return {"device_id": "DEV-W5-ORDER", "tag_id": tag, "event_type": "RECEIVE", "location_id": loc, "supply_id": "Food", "quantity": 1}

    def _token():
        with SessionLocal() as s:
            set_db_context(s, role="evaluator")
            return snapshot_cache.db_version_token(s)

    assert client.post("/api/iot/reset").status_code == 200
    s1, s2 = SessionLocal(), SessionLocal()
    try:
        set_db_context(s1, role="operator")
        set_db_context(s2, role="operator")
        first = repo.apply_iot_event(s1, _ev("Base_01", "TAG-LOW"), commit=False)     # takes the lower id, commits last
        second = repo.apply_iot_event(s2, _ev("Base_02", "TAG-HIGH"), commit=False)   # different row: not serialised
        assert first["id"] < second["id"]
        s2.commit()
        mid = _token()
        s1.commit()
        after = _token()
    finally:
        s1.rollback()
        s2.rollback()
        s1.close()
        s2.close()
        client.post("/api/iot/reset")

    assert after[0] == mid[0]                  # max(id) alone cannot see the second commit
    assert after != mid


def test_response_json_is_byte_identical_with_and_without_cache(client, monkeypatch):
    assert client.post("/api/iot/reset").status_code == 200
    endpoints = (
        "/api/dashboard/summary",
        "/api/dashboard",
        "/api/priority",
        "/api/allocation",
        "/api/alerts",
        "/api/inventory",
        "/api/locations",
        "/api/routes",
        "/api/vehicles",
        "/api/dashboard?demand=0.2&weather=0.5&road=0.3&vehicles=0.8",
    )

    # Uncached baseline (TTL=0 forces direct DB load + compute on every request)
    uncached_cache = SnapshotCache(ttl_s=0.0)
    monkeypatch.setattr(snapshot_cache, "_default_cache", uncached_cache)
    uncached_bodies = {}
    for ep in endpoints:
        r = client.get(ep)
        assert r.status_code == 200
        uncached_bodies[ep] = r.content

    # Cached warm vs cold
    warm_cache = SnapshotCache(ttl_s=30.0)
    monkeypatch.setattr(snapshot_cache, "_default_cache", warm_cache)
    for ep in endpoints:
        r_cold = client.get(ep)
        r_warm = client.get(ep)
        assert r_cold.status_code == 200 and r_warm.status_code == 200
        assert r_cold.content == uncached_bodies[ep], f"Cold cached mismatch on {ep}"
        assert r_warm.content == uncached_bodies[ep], f"Warm cached mismatch on {ep}"


def test_live_postgis_concurrent_cold_requests_single_flight_and_timing(app_ctx, client, monkeypatch, capsys):
    from app.database import SessionLocal, set_db_context

    calls = {"load": 0, "compute": 0}
    lock = threading.Lock()
    barrier = threading.Barrier(10)
    real_load = repo.load_snapshot
    real_compute = engine.compute

    def tracked_load(db):
        with lock:
            calls["load"] += 1
        return real_load(db)

    def tracked_compute(s, p):
        with lock:
            calls["compute"] += 1
        return real_compute(s, p)

    local_cache = SnapshotCache(ttl_s=30.0)
    monkeypatch.setattr(repo, "load_snapshot", tracked_load)
    monkeypatch.setattr(engine, "compute", tracked_compute)

    def worker():
        barrier.wait(timeout=5.0)
        with SessionLocal() as db:
            set_db_context(db, role="evaluator")
            return local_cache.get_or_load(db, Params())

    with ThreadPoolExecutor(max_workers=10) as pool:
        results = [f.result(timeout=15.0) for f in [pool.submit(worker) for _ in range(10)]]

    assert calls["load"] == 1
    assert calls["compute"] == 1
    assert all(r[1].risk_index == results[0][1].risk_index for r in results)

    # Informational timing only (no assertion: CI timing is too noisy to gate on). Both sides get a warm-up pass, the order alternates,
    # and the median of several passes is reported.
    monkeypatch.undo()
    paths = ("/api/dashboard", "/api/priority", "/api/allocation", "/api/alerts", "/api/inventory")
    uncached, cached = SnapshotCache(ttl_s=0.0), SnapshotCache(ttl_s=30.0)

    def _pass(cache) -> float:
        monkeypatch.setattr(snapshot_cache, "_default_cache", cache)
        t0 = time.perf_counter()
        for p in paths:
            assert client.get(p).status_code == 200
        return (time.perf_counter() - t0) * 1000.0

    _pass(uncached)
    _pass(cached)
    samples: dict[str, list[float]] = {"uncached": [], "cached": []}
    for i in range(6):
        order = (("uncached", uncached), ("cached", cached)) if i % 2 == 0 else (("cached", cached), ("uncached", uncached))
        for name, cache in order:
            samples[name].append(_pass(cache))
    u, c = statistics.median(samples["uncached"]), statistics.median(samples["cached"])
    assert cached.stats()["hits"] > 0
    with capsys.disabled():
        print(f" [W-5 PostGIS timing] median of 6 passes x {len(paths)} GETs: uncached={u:.1f}ms cached={c:.1f}ms ratio={u / max(c, 0.01):.1f}x")
