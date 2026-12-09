"""Audit W-5 / AC-5: single-flight snapshot & engine cache, mutation invalidation, bounded TTL/LRU, byte-identical golden responses, and timing benchmark."""
from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from app import repository as repo
from app.errors import NotReadyError
from app.services import engine, snapshot_cache
from app.services.domain import Params
from app.services.snapshot_cache import SnapshotCache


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
        version_fn=lambda _db: (1, "inv", "fc"),
        snapshot_fn=slow_load,
        compute_fn=track_compute,
    )

    barrier = threading.Barrier(10)

    def worker():
        barrier.wait(timeout=5.0)
        return cache.get_or_load(None, Params())  # type: ignore[arg-type]

    with ThreadPoolExecutor(max_workers=10) as pool:
        futures = [pool.submit(worker) for _ in range(10)]
        assert entered.wait(timeout=5.0)
        # Allow waiting threads a moment to park on inflight.event before releasing leader
        time.sleep(0.05)
        proceed.set()
        results = [f.result(timeout=5.0) for f in futures]

    assert load_calls == 1
    assert compute_calls == 1
    assert all(r[1].risk_index == results[0][1].risk_index for r in results)
    st = cache.stats()
    assert st["misses"] == 1
    assert st["coalesced"] == 9


def test_single_flight_errors_are_never_cached_and_waiters_recover(snap):
    attempts = 0

    def flaky_load(_db):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            time.sleep(0.05)
            raise NotReadyError("forecasts still bootstrapping")
        return snap

    cache = SnapshotCache(
        ttl_s=30.0,
        version_fn=lambda _db: (1, "inv", "fc"),
        snapshot_fn=flaky_load,
    )

    barrier = threading.Barrier(5)

    def call():
        barrier.wait(timeout=5.0)
        return cache.get_or_load(None, Params())  # type: ignore[arg-type]

    with ThreadPoolExecutor(max_workers=5) as pool:
        futures = [pool.submit(call) for _ in range(5)]
        errors = []
        for f in futures:
            with pytest.raises(NotReadyError):
                f.result(timeout=5.0)
            errors.append(True)

    assert len(errors) == 5
    # Subsequent request succeeds cleanly with a fresh fill (error was never cached)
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
        version_fn=lambda _db: (1, "inv", "fc"),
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
        version_fn=lambda _db: (1, "inv", "fc"),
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


# ---------------------------------------------------------------------------- live PostGIS & API integration tests (AC-5)
def test_consecutive_gets_call_load_snapshot_once_and_reuse_snapshot_across_scenarios(client, monkeypatch):
    snapshot_cache.invalidate()
    calls = {"load": 0}
    real_load = repo.load_snapshot

    def counting_load(db):
        calls["load"] += 1
        return real_load(db)

    monkeypatch.setattr(repo, "load_snapshot", counting_load)

    for path in ("/api/dashboard", "/api/priority", "/api/allocation", "/api/alerts", "/api/inventory", "/api/locations"):
        r = client.get(path)
        assert r.status_code == 200
    assert calls["load"] == 1

    # Switching scenario parameters reuses cached DB Snapshot without another load_snapshot()
    assert client.get("/api/dashboard?demand=0.2&weather=0.5").status_code == 200
    assert client.get("/api/priority?demand=0.2&weather=0.5").status_code == 200
    assert calls["load"] == 1


def test_every_mutation_path_invalidates_cache_and_updates_subsequent_gets(client, operator_client):
    assert client.post("/api/iot/reset").status_code == 200

    def _base_food_stock() -> float:
        rows = client.get("/api/inventory?location=Base_01&supply=Food").json()
        assert len(rows) == 1
        return float(rows[0]["stock"])

    start_stock = _base_food_stock()

    # 1. POST /api/iot/update (IoT scan ingest)
    r_upd = operator_client.post(
        "/api/iot/update",
        json={"device_id": "DEV-W5", "tag_id": "TAG-W5", "event_type": "CONSUMED", "location_id": "Base_01", "supply_id": "Food", "quantity": 50},
    )
    assert r_upd.status_code == 200
    after_upd = _base_food_stock()
    assert after_upd == pytest.approx(start_stock - 50.0, abs=0.5)

    # 2. POST /api/iot/simulate
    before_sim_inv = {(r["location"], r["supply"]): r["stock"] for r in client.get("/api/inventory").json()}
    r_sim = operator_client.post("/api/iot/simulate", json={"count": 3})
    assert r_sim.status_code == 200
    after_sim_inv = {(r["location"], r["supply"]): r["stock"] for r in client.get("/api/inventory").json()}
    assert after_sim_inv != before_sim_inv

    # 3. POST /api/iot/reset
    r_rst = client.post("/api/iot/reset")
    assert r_rst.status_code == 200
    assert _base_food_stock() == pytest.approx(start_stock, abs=0.5)

    # 4. POST /api/forecast/recompute invalidates cache + updates version token
    inv_before = snapshot_cache.stats()["invalidations"]
    r_fc = client.post("/api/forecast/recompute")
    assert r_fc.status_code == 200
    assert snapshot_cache.stats()["invalidations"] >= inv_before + 1
    assert client.get("/api/dashboard").status_code == 200

    # 5. POST /api/simulation/run invalidates cache cleanly
    inv_before_run = snapshot_cache.stats()["invalidations"]
    r_run = operator_client.post("/api/simulation/run", json={"demand_increase": 0.15})
    assert r_run.status_code == 200
    assert snapshot_cache.stats()["invalidations"] >= inv_before_run + 1


def test_response_json_is_byte_identical_with_and_without_cache(client, monkeypatch):
    assert client.post("/api/iot/reset").status_code == 200
    endpoints = (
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


def test_live_postgis_concurrent_cold_requests_single_flight_and_speedup(app_ctx, client, monkeypatch, capsys):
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

    # Measure before (uncached) vs after (warm cached) end-to-end HTTP endpoints latency on PostGIS
    monkeypatch.undo()
    paths = ("/api/dashboard", "/api/priority", "/api/allocation", "/api/alerts", "/api/inventory")

    uncached_cache = SnapshotCache(ttl_s=0.0)
    monkeypatch.setattr(snapshot_cache, "_default_cache", uncached_cache)
    t0 = time.perf_counter()
    for _ in range(2):
        for p in paths:
            assert client.get(p).status_code == 200
    uncached_ms = (time.perf_counter() - t0) * 1000.0

    warm_cache = SnapshotCache(ttl_s=30.0)
    monkeypatch.setattr(snapshot_cache, "_default_cache", warm_cache)
    assert client.get("/api/dashboard").status_code == 200  # warm fill
    t1 = time.perf_counter()
    for _ in range(2):
        for p in paths:
            assert client.get(p).status_code == 200
    cached_ms = (time.perf_counter() - t1) * 1000.0

    with capsys.disabled():
        print(f" [W-5 PostGIS PERF] 10 requests: uncached={uncached_ms:.1f}ms cached={cached_ms:.1f}ms speedup={uncached_ms / max(cached_ms, 0.01):.1f}x")
    assert cached_ms < uncached_ms
