"""
Anomaly Episode Tracking for TwinGuard-OT.

The detectors (rule engine, Isolation Forest, correlator) are *level* detectors:
they report "anomalous" on every PLC scan for as long as the condition holds.
Turning each of those per-scan verdicts into a SOC alert floods the dashboard
(10 alerts/second for a single incident). This module converts the per-scan
stream into **episodes**:

* An episode is identified by a stable key ``(source, rule_id, subject)``.
  Different rules, detector sources, or network subjects never merge.
* A scan-based signal must stay active for ``persistence_scans`` consecutive
  scans before an episode is confirmed (debounce). Transient blips are dropped.
* While active, the *same* event is updated in place (latest score, residual,
  severity, last-seen, occurrence count). No new record per scan.
* After ``clear_scans`` consecutive inactive scans the episode is RESOLVED.
  If the signal comes back later, a NEW event is created.
* Event-driven signals (network incidents such as R007) have no debounce: the
  first occurrence opens an event immediately. They resolve after
  ``event_clear_sec`` without a repeat.

The manager is deliberately free of I/O. Persistence goes through an optional
sink, and ``AsyncEpisodeSink`` moves SQLite writes onto a worker thread so the
simulation loop never blocks on disk.
"""

from __future__ import annotations

import logging
import queue
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Callable, Deque, Dict, Iterable, List, Optional, Protocol

logger = logging.getLogger("twinguard.episodes")

# Detector sources
SOURCE_RULE_ENGINE = "rule_engine"
SOURCE_ML = "ml_detector"
SOURCE_NETWORK = "network_detector"

ML_RULE_ID = "ML_ISOLATION"

STATUS_ACTIVE = "ACTIVE"
STATUS_RESOLVED = "RESOLVED"


# ----------------------------------------------------------------------
# Configuration
# ----------------------------------------------------------------------

@dataclass
class EpisodeConfig:
    """
    Tunables for episode tracking.

    Counts are in PLC scans (~100 ms each in the simulation loop).
    ``signal_overrides`` maps a rule_id to per-signal overrides, e.g.
    ``{"R003": {"persistence_scans": 8}}``.
    """
    persistence_scans: int = 5
    clear_scans: int = 30
    event_clear_sec: float = 15.0
    persist_interval_sec: float = 1.0
    max_in_memory: int = 200
    # Noisy signals need a longer streak. Measured on the live pipeline in normal operation:
    # R003 fires on ~14% of scans (streaks up to 7) and the Isolation Forest on ~19%,
    # while genuine attacks keep R002/R005/R006/ML active for 100+ consecutive scans.
    signal_overrides: Dict[str, Dict[str, int]] = field(default_factory=lambda: {
        "R003": {"persistence_scans": 10},
        ML_RULE_ID: {"persistence_scans": 10},
    })

    @classmethod
    def from_dict(cls, cfg: Optional[Dict[str, Any]]) -> "EpisodeConfig":
        """Builds a config from the ``detection.episodes`` YAML block (all keys optional)."""
        cfg = cfg or {}
        base = cls()
        # Per-signal YAML entries are merged over the built-in overrides.
        overrides = {k: dict(v) for k, v in base.signal_overrides.items()}
        for k, v in (cfg.get("signals") or {}).items():
            overrides.setdefault(str(k), {}).update({kk: int(vv) for kk, vv in (v or {}).items()})
        return cls(
            persistence_scans=max(1, int(cfg.get("persistence_scans", base.persistence_scans))),
            clear_scans=max(1, int(cfg.get("clear_scans", base.clear_scans))),
            event_clear_sec=max(0.0, float(cfg.get("event_clear_sec", base.event_clear_sec))),
            persist_interval_sec=max(0.0, float(cfg.get("persist_interval_sec", base.persist_interval_sec))),
            max_in_memory=max(1, int(cfg.get("max_in_memory", base.max_in_memory))),
            signal_overrides=overrides,
        )

    def persistence_for(self, rule_id: str) -> int:
        return max(1, int(self.signal_overrides.get(rule_id, {}).get("persistence_scans", self.persistence_scans)))

    def clear_for(self, rule_id: str) -> int:
        return max(1, int(self.signal_overrides.get(rule_id, {}).get("clear_scans", self.clear_scans)))


# ----------------------------------------------------------------------
# Data model
# ----------------------------------------------------------------------

@dataclass(frozen=True)
class EpisodeKey:
    """Identity of an anomaly signal. Two observations merge only if all parts match."""
    source: str
    rule_id: str
    subject: str = ""

    def as_str(self) -> str:
        return f"{self.source}|{self.rule_id}|{self.subject}"


@dataclass
class Observation:
    """One detector verdict ("this signal is active right now") with its context."""
    key: EpisodeKey
    rule_name: str
    severity: str
    category: str
    explanation: str
    anomaly_score: float = 0.0
    residual: float = 0.0
    sensor_level: float = 0.0
    details: Dict[str, Any] = field(default_factory=dict)


@dataclass
class AnomalyEpisode:
    """A confirmed anomaly episode (one SOC event)."""
    event_id: str
    experiment_id: str
    key: EpisodeKey
    rule_name: str
    status: str
    severity: str
    category: str
    explanation: str
    anomaly_score: float
    residual: float
    sensor_level: float
    first_seen: float
    last_seen: float
    occurrence_count: int
    resolved_at: Optional[float] = None
    event_driven: bool = False
    details: Dict[str, Any] = field(default_factory=dict)
    last_persisted: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        end = self.resolved_at if self.resolved_at is not None else self.last_seen
        return {
            "id": self.event_id,
            "experiment_id": self.experiment_id,
            "source": self.key.source,
            "rule_id": self.key.rule_id,
            "rule_name": self.rule_name,
            "subject": self.key.subject,
            "status": self.status,
            "severity": self.severity,
            "category": self.category,
            "explanation": self.explanation,
            "anomaly_score": round(float(self.anomaly_score), 4),
            "residual": round(float(self.residual), 2),
            "sensor_level": round(float(self.sensor_level), 2),
            "first_seen": self.first_seen,
            "last_seen": self.last_seen,
            "resolved_at": self.resolved_at,
            "duration_sec": round(max(0.0, end - self.first_seen), 3),
            "occurrence_count": self.occurrence_count,
            "timestamp": self.first_seen,  # legacy alias of the old per-scan alert field
            "details": dict(self.details),
        }


@dataclass
class EpisodeChange:
    """Lifecycle transition reported to callers/tests."""
    action: str  # "OPENED" | "UPDATED" | "RESOLVED"
    event: Dict[str, Any]


class EpisodeSink(Protocol):
    def save(self, event: Dict[str, Any]) -> None: ...


# ----------------------------------------------------------------------
# Async persistence
# ----------------------------------------------------------------------

_STOP = object()


class AsyncEpisodeSink:
    """
    Runs ``target(event_snapshot)`` on a dedicated worker thread (FIFO order).

    ``save`` never blocks the caller: it enqueues a snapshot. This keeps SQLite
    commits off the PLC simulation loop. ``flush`` waits for the queue to drain.
    """

    def __init__(self, target: Callable[[Dict[str, Any]], None], maxsize: int = 5000,
                 name: str = "EpisodeWriter") -> None:
        self._target = target
        self._queue: "queue.Queue[Any]" = queue.Queue(maxsize=maxsize)
        self.dropped = 0
        self._thread = threading.Thread(target=self._run, name=name, daemon=True)
        self._thread.start()

    def save(self, event: Dict[str, Any]) -> None:
        try:
            self._queue.put_nowait(event)
        except queue.Full:
            self.dropped += 1
            logger.error("Episode persistence queue full; dropped snapshot for %s", event.get("id"))

    def _run(self) -> None:
        while True:
            item = self._queue.get()
            try:
                if item is _STOP:
                    return
                self._target(item)
            except Exception:  # never let a DB error kill the writer
                logger.exception("Failed to persist anomaly event %s", getattr(item, "get", lambda k: None)("id"))
            finally:
                self._queue.task_done()

    def flush(self, timeout: float = 5.0) -> bool:
        deadline = time.time() + timeout
        while self._queue.unfinished_tasks and time.time() < deadline:
            time.sleep(0.005)
        return self._queue.unfinished_tasks == 0

    def close(self, timeout: float = 5.0) -> None:
        self.flush(timeout)
        try:
            self._queue.put_nowait(_STOP)
        except queue.Full:
            pass
        self._thread.join(timeout=timeout)


# ----------------------------------------------------------------------
# Manager
# ----------------------------------------------------------------------

@dataclass
class _Pending:
    streak: int
    first_ts: float
    obs: Observation


@dataclass
class _Tracked:
    episode: AnomalyEpisode
    inactive_streak: int = 0


class AnomalyEpisodeManager:
    """
    Turns per-scan anomaly verdicts into deduplicated, debounced episodes.

    Thread-safe: ``observe_*`` is called from the simulation thread while API
    threads call ``get_events``.
    """

    def __init__(
        self,
        config: Optional[EpisodeConfig] = None,
        sink: Optional[EpisodeSink] = None,
        experiment_id: str = "EXP-LIVE-0000",
    ) -> None:
        self.config = config or EpisodeConfig()
        self.sink = sink
        self.experiment_id = experiment_id
        self._lock = threading.Lock()
        self._pending: Dict[str, _Pending] = {}
        self._active: Dict[str, _Tracked] = {}
        self._events: Deque[AnomalyEpisode] = deque(maxlen=self.config.max_in_memory)

    # -- public API -----------------------------------------------------

    def observe_scan(self, ts: float, observations: Iterable[Observation]) -> List[EpisodeChange]:
        """
        Feed ONE scan's active signals (call every scan, even with an empty list,
        so that clearing can be detected).
        """
        changes: List[EpisodeChange] = []
        seen: Dict[str, Observation] = {o.key.as_str(): o for o in observations}

        with self._lock:
            # 1) Existing episodes: refresh if present, count inactivity otherwise.
            for ks, tr in list(self._active.items()):
                if tr.episode.event_driven:
                    continue
                if ks in seen:
                    tr.inactive_streak = 0
                    self._refresh(tr.episode, seen[ks], ts, changes)
                else:
                    tr.inactive_streak += 1
                    if tr.inactive_streak >= self.config.clear_for(tr.episode.key.rule_id):
                        self._resolve(ks, ts, "cleared", changes)

            # 2) Debounce candidates.
            for ks, obs in seen.items():
                if ks in self._active:
                    continue
                pend = self._pending.get(ks)
                if pend is None:
                    pend = _Pending(streak=0, first_ts=ts, obs=obs)
                    self._pending[ks] = pend
                pend.streak += 1
                pend.obs = obs
                if pend.streak >= self.config.persistence_for(obs.key.rule_id):
                    del self._pending[ks]
                    self._open(obs, first_seen=pend.first_ts, ts=ts,
                               count=pend.streak, event_driven=False, changes=changes)

            # 3) A candidate that was not active this scan is a transient: forget it.
            for ks in [k for k in self._pending if k not in seen]:
                del self._pending[ks]

            # 4) Event-driven episodes expire on inactivity.
            self._expire_locked(ts, changes)
        return changes

    def observe_event(self, ts: float, obs: Observation) -> EpisodeChange:
        """
        Record a discrete event (e.g. a network incident). No debounce: the first
        occurrence opens an event immediately; repeats of the same key update it.
        """
        ks = obs.key.as_str()
        changes: List[EpisodeChange] = []
        with self._lock:
            tr = self._active.get(ks)
            if tr is not None:
                self._refresh(tr.episode, obs, ts, changes, force_persist=True)
            else:
                self._open(obs, first_seen=ts, ts=ts, count=1, event_driven=True, changes=changes)
        return changes[0]

    def expire(self, ts: float) -> List[EpisodeChange]:
        """Resolve event-driven episodes that have been quiet for ``event_clear_sec``."""
        changes: List[EpisodeChange] = []
        with self._lock:
            self._expire_locked(ts, changes)
        return changes

    def get_events(self, limit: int = 50, status: Optional[str] = None) -> List[Dict[str, Any]]:
        """Newest-first snapshots. ACTIVE events are listed before RESOLVED ones."""
        with self._lock:
            events = [e for e in self._events if status is None or e.status == status]
            snaps = [e.to_dict() for e in events]
        snaps.sort(key=lambda d: (d["status"] != STATUS_ACTIVE, -d["first_seen"]))
        return snaps[:limit]

    def active_count(self) -> int:
        with self._lock:
            return len(self._active)

    def close(self, ts: Optional[float] = None) -> List[EpisodeChange]:
        """Resolve everything still active (monitor shutdown) and flush the sink."""
        ts = time.time() if ts is None else ts
        changes: List[EpisodeChange] = []
        with self._lock:
            for ks in list(self._active):
                self._resolve(ks, ts, "monitor_stopped", changes)
            self._pending.clear()
        if isinstance(self.sink, AsyncEpisodeSink):
            self.sink.close()
        return changes

    # -- internals (lock held) ------------------------------------------

    def _open(self, obs: Observation, first_seen: float, ts: float, count: int,
              event_driven: bool, changes: List[EpisodeChange]) -> None:
        ep = AnomalyEpisode(
            event_id=uuid.uuid4().hex[:12],
            experiment_id=self.experiment_id,
            key=obs.key,
            rule_name=obs.rule_name,
            status=STATUS_ACTIVE,
            severity=obs.severity,
            category=obs.category,
            explanation=obs.explanation,
            anomaly_score=obs.anomaly_score,
            residual=obs.residual,
            sensor_level=obs.sensor_level,
            first_seen=first_seen,
            last_seen=ts,
            occurrence_count=count,
            event_driven=event_driven,
            details=dict(obs.details),
        )
        self._active[obs.key.as_str()] = _Tracked(episode=ep)
        self._events.appendleft(ep)
        self._persist(ep, ts)
        changes.append(EpisodeChange("OPENED", ep.to_dict()))

    def _refresh(self, ep: AnomalyEpisode, obs: Observation, ts: float,
                 changes: List[EpisodeChange], force_persist: bool = False) -> None:
        ep.last_seen = ts
        ep.occurrence_count += 1
        ep.severity = obs.severity
        ep.category = obs.category
        ep.explanation = obs.explanation
        ep.anomaly_score = obs.anomaly_score
        ep.residual = obs.residual
        ep.sensor_level = obs.sensor_level
        ep.details = dict(obs.details)
        if force_persist or ts - ep.last_persisted >= self.config.persist_interval_sec:
            self._persist(ep, ts)
        changes.append(EpisodeChange("UPDATED", ep.to_dict()))

    def _resolve(self, ks: str, ts: float, reason: str, changes: List[EpisodeChange]) -> None:
        tr = self._active.pop(ks, None)
        if tr is None:
            return
        ep = tr.episode
        ep.status = STATUS_RESOLVED
        ep.resolved_at = ts
        ep.details = {**ep.details, "resolution": reason}
        self._persist(ep, ts)
        changes.append(EpisodeChange("RESOLVED", ep.to_dict()))

    def _expire_locked(self, ts: float, changes: List[EpisodeChange]) -> None:
        for ks, tr in list(self._active.items()):
            if tr.episode.event_driven and ts - tr.episode.last_seen >= self.config.event_clear_sec:
                self._resolve(ks, ts, "cleared", changes)

    def _persist(self, ep: AnomalyEpisode, ts: float) -> None:
        ep.last_persisted = ts
        if self.sink is None:
            return
        try:
            self.sink.save(ep.to_dict())
        except Exception:
            logger.exception("Episode sink failed for %s", ep.event_id)


# ----------------------------------------------------------------------
# Pure helpers: detector output -> observations
# ----------------------------------------------------------------------

def scan_observations(rule_results: Iterable[Any], ml_anomaly: bool, ml_score: float,
                      corr: Any, features: Dict[str, Any]) -> List[Observation]:
    """
    Converts one scan's detector output into per-signal observations:
    every triggered rule is its own signal, and the ML flag is another one.
    The correlator's overall verdict is kept as context in ``details``.
    """
    residual = float(features.get("process_residual", 0.0))
    level = float(features.get("sensor_level", 0.0))
    context = {
        "correlation_category": getattr(corr, "category", None),
        "correlation_severity": getattr(corr, "severity", None),
        "active_rules": list(getattr(corr, "active_rules", []) or []),
    }
    out: List[Observation] = []
    for r in rule_results:
        if not r.triggered:
            continue
        out.append(Observation(
            key=EpisodeKey(SOURCE_RULE_ENGINE, r.rule_id),
            rule_name=r.rule_name, severity=r.severity, category=r.category,
            explanation=r.explanation, anomaly_score=float(ml_score),
            residual=residual, sensor_level=level,
            details={**context, "metric_value": r.metric_value, "threshold_value": r.threshold_value},
        ))
    if ml_anomaly:
        out.append(Observation(
            key=EpisodeKey(SOURCE_ML, ML_RULE_ID),
            rule_name="ML_ISOLATION_FOREST", severity="MEDIUM", category="ML",
            explanation=f"ML Isolation Forest flagged multidimensional anomaly (score={ml_score:.3f}).",
            anomaly_score=float(ml_score), residual=residual, sensor_level=level,
            details=dict(context),
        ))
    return out


def network_subject(rule_id: str, src_ip: str, register_address: Any = None,
                    function_code: Any = None) -> str:
    """Discriminator that mirrors NetworkDetector's own dedup keys, so unrelated sources never merge."""
    if rule_id == "R007":
        return f"{src_ip}|{register_address}"
    if rule_id == "R008":
        return f"{src_ip}|fc{function_code}"
    return str(src_ip)
