"""Process-local, single-flight snapshot and engine result cache (audit W-5 / F-07).

Keyed by a fast scalar database version token + scenario parameters, guarded by a lock and single-flight
coordination so concurrent cold requests trigger exactly one `load_snapshot` + `engine.compute`. Bounded
in both TTL (safety net) and entry count (LRU), and explicitly invalidated on every state mutation.

Coherence:
- In this process, `invalidate()` after each committed write drops stored entries and detaches in-flight
  fills, so a request that starts after the write never joins a fill that began before it.
- Across processes, only the version token detects writes. It includes `count(iot_events)` as well as
  `max(id)`: sequence ids are not commit-ordered, so two IoT writes committing out of id order can leave
  `max(id)` and `max(updated_at)` unchanged, but every committed insert changes the count.
- Tables the token does not cover (locations, supplies, routes, terrain, vehicles, weather, consumption)
  change only through CLI seeding / reset-database in another process; the TTL bounds staleness there.
"""
from __future__ import annotations

import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Callable

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import models as m
from . import engine
from .domain import Params, Snapshot

DEFAULT_TTL_S = 30.0
DEFAULT_MAX_ENTRIES = 64


def db_version_token(db: Session) -> tuple[int, int, str, str]:
    """Read a cheap single-round-trip DB state stamp across tables that can alter Snapshot."""
    iot_id, iot_n, inv_ts, fc_ts = db.execute(
        select(
            select(func.coalesce(func.max(m.IotEventRow.id), 0)).scalar_subquery(),
            select(func.count()).select_from(m.IotEventRow).scalar_subquery(),
            select(func.max(m.InventoryRow.updated_at)).scalar_subquery(),
            select(func.max(m.ForecastRow.generated_at)).scalar_subquery(),
        )
    ).one()
    return (
        int(iot_id or 0),
        int(iot_n or 0),
        inv_ts.isoformat() if inv_ts is not None else "",
        fc_ts.isoformat() if fc_ts is not None else "",
    )


def _default_load_snapshot(db: Session) -> Snapshot:
    from .. import repository as repo

    return repo.load_snapshot(db)


def _default_compute(snap: Snapshot, params: Params) -> engine.Result:
    return engine.compute(snap, params)


def _params_key(p: Params) -> tuple[float, float, float, float]:
    return (float(p.demand), float(p.weather), float(p.road), float(p.vehicles))


@dataclass(frozen=True)
class _SnapEntry:
    snap: Snapshot
    stored_at: float


@dataclass(frozen=True)
class _ResEntry:
    snap: Snapshot
    res: engine.Result
    stored_at: float


class _InFlight:
    def __init__(self) -> None:
        self.event = threading.Event()
        self.value: object = None
        self.error: BaseException | None = None


class SnapshotCache:
    """Thread-safe single-flight cache for DB `Snapshot` and scenario-computed `engine.Result`."""

    def __init__(
        self,
        *,
        ttl_s: float = DEFAULT_TTL_S,
        max_entries: int = DEFAULT_MAX_ENTRIES,
        clock: Callable[[], float] = time.monotonic,
        version_fn: Callable[[Session], object] = db_version_token,
        snapshot_fn: Callable[[Session], Snapshot] = _default_load_snapshot,
        compute_fn: Callable[[Snapshot, Params], engine.Result] = _default_compute,
    ) -> None:
        if max_entries < 1:
            raise ValueError("max_entries must be >= 1")
        self._ttl_s = float(ttl_s)
        self._max_entries = int(max_entries)
        self._clock = clock
        self._version_fn = version_fn
        self._snapshot_fn = snapshot_fn
        self._compute_fn = compute_fn

        self._lock = threading.Lock()
        self._generation = 0
        self._snapshots: OrderedDict[object, _SnapEntry] = OrderedDict()
        self._results: OrderedDict[tuple, _ResEntry] = OrderedDict()
        self._inflight_snap: dict[object, _InFlight] = {}
        self._inflight_res: dict[tuple, _InFlight] = {}

        self._hits = 0
        self._misses = 0
        self._coalesced = 0
        self._invalidations = 0

    @staticmethod
    def _release(table: dict, key: object, inflight: _InFlight) -> None:
        """Remove `inflight` from `table` only if it is still the registered fill for `key`."""
        if table.get(key) is inflight:
            del table[key]

    def _is_fresh(self, stored_at: float, now: float) -> bool:
        return self._ttl_s > 0.0 and (now - stored_at) < self._ttl_s

    def _read_version(self, db: Session) -> tuple[int, object]:
        with self._lock:
            gen = self._generation
        return gen, self._version_fn(db)

    def _get_or_load_snapshot_for_version(
        self, db: Session, ver: object, *, ver_gen: int, allow_retry: bool
    ) -> tuple[Snapshot, float]:
        while True:
            is_leader = False
            stale_ver = False
            with self._lock:
                if allow_retry and self._generation != ver_gen:
                    stale_ver = True
                else:
                    now = self._clock()
                    entry = self._snapshots.get(ver)
                    if entry is not None:
                        if self._is_fresh(entry.stored_at, now):
                            self._snapshots.move_to_end(ver)
                            return entry.snap, entry.stored_at
                        del self._snapshots[ver]

                    inflight = self._inflight_snap.get(ver)
                    if inflight is None:
                        inflight = _InFlight()
                        self._inflight_snap[ver] = inflight
                        gen = ver_gen
                        is_leader = True

            if stale_ver:
                ver_gen, ver = self._read_version(db)
                continue

            if not is_leader:
                inflight.event.wait()
                if inflight.error is not None:
                    raise inflight.error
                return inflight.value  # type: ignore[return-value]

            try:
                snap = self._snapshot_fn(db)
                done_at = self._clock()
                value = (snap, done_at)
                with self._lock:
                    self._release(self._inflight_snap, ver, inflight)
                    if self._generation == gen and self._ttl_s > 0.0:
                        self._snapshots[ver] = _SnapEntry(snap=snap, stored_at=done_at)
                        self._snapshots.move_to_end(ver)
                        while len(self._snapshots) > self._max_entries:
                            self._snapshots.popitem(last=False)
                    inflight.value = value
                    inflight.event.set()
                return value
            except BaseException as exc:
                with self._lock:
                    self._release(self._inflight_snap, ver, inflight)
                    inflight.error = exc
                    inflight.event.set()
                raise

    def get_snapshot(self, db: Session) -> Snapshot:
        """Return a fresh DB `Snapshot` for the current version token (single-flight)."""
        ver_gen, ver = self._read_version(db)
        return self._get_or_load_snapshot_for_version(db, ver, ver_gen=ver_gen, allow_retry=True)[0]

    def get_or_load(self, db: Session, params: Params | None = None) -> tuple[Snapshot, engine.Result]:
        """Return cached `(Snapshot, engine.Result)` for the current DB version and scenario `params`."""
        p = Params() if params is None else params
        ver_gen, ver = self._read_version(db)
        key = (ver, _params_key(p))

        while True:
            is_leader = False
            stale_ver = False
            with self._lock:
                if self._generation != ver_gen:
                    stale_ver = True
                else:
                    now = self._clock()
                    entry = self._results.get(key)
                    if entry is not None:
                        if self._is_fresh(entry.stored_at, now):
                            self._results.move_to_end(key)
                            self._hits += 1
                            return entry.snap, entry.res
                        del self._results[key]

                    inflight = self._inflight_res.get(key)
                    if inflight is not None:
                        self._coalesced += 1
                    else:
                        inflight = _InFlight()
                        self._inflight_res[key] = inflight
                        gen = ver_gen
                        is_leader = True
                        self._misses += 1

            if stale_ver:
                ver_gen, ver = self._read_version(db)
                key = (ver, _params_key(p))
                continue

            if not is_leader:
                inflight.event.wait()
                if inflight.error is not None:
                    raise inflight.error
                return inflight.value  # type: ignore[return-value]

            try:
                snap, snap_stored_at = self._get_or_load_snapshot_for_version(
                    db, ver, ver_gen=gen, allow_retry=False
                )
                res = self._compute_fn(snap, p)
                value = (snap, res)
                done_at = self._clock()
                with self._lock:
                    self._release(self._inflight_res, key, inflight)
                    if self._generation == gen and self._ttl_s > 0.0:
                        self._results[key] = _ResEntry(
                            snap=snap, res=res, stored_at=min(done_at, snap_stored_at)
                        )
                        self._results.move_to_end(key)
                        while len(self._results) > self._max_entries:
                            self._results.popitem(last=False)
                    inflight.value = value
                    inflight.event.set()
                return value
            except BaseException as exc:
                with self._lock:
                    self._release(self._inflight_res, key, inflight)
                    inflight.error = exc
                    inflight.event.set()
                raise

    def invalidate(self) -> None:
        """Invalidate all cached snapshots and engine results; safe while fills are in flight.

        In-flight fills are detached, not cancelled: requests already waiting on them still get their value, but
        later requests start a fresh fill instead of joining one that may have read pre-write data. The generation
        bump stops the detached fills from storing their results.
        """
        with self._lock:
            self._generation += 1
            self._snapshots.clear()
            self._results.clear()
            self._inflight_snap = {}
            self._inflight_res = {}
            self._invalidations += 1

    def stats(self) -> dict[str, int | float]:
        with self._lock:
            return {
                "hits": self._hits,
                "misses": self._misses,
                "coalesced": self._coalesced,
                "invalidations": self._invalidations,
                "snapshot_entries": len(self._snapshots),
                "result_entries": len(self._results),
                "ttl_s": self._ttl_s,
                "max_entries": self._max_entries,
            }


_default_cache = SnapshotCache()


def get_snapshot(db: Session) -> Snapshot:
    return _default_cache.get_snapshot(db)


def get_or_load(db: Session, params: Params | None = None) -> tuple[Snapshot, engine.Result]:
    return _default_cache.get_or_load(db, params)


def invalidate() -> None:
    _default_cache.invalidate()


def stats() -> dict[str, int | float]:
    return _default_cache.stats()
