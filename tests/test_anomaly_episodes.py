"""
Tests for anomaly episode tracking (deduplication, debounce, resolution, independence),
its SQLite persistence, and the guarantee that real attack detections (R007, R004,
R001-R006) are never suppressed by it.
"""

import sqlite3
import sys
import time
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent
for _p in (str(_ROOT), str(_ROOT / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from twinguard.database.db import DatabaseManager
from twinguard.detection.correlation import CyberPhysicalCorrelator
from twinguard.detection.episodes import (
    ML_RULE_ID,
    SOURCE_ML,
    SOURCE_NETWORK,
    SOURCE_RULE_ENGINE,
    STATUS_ACTIVE,
    STATUS_RESOLVED,
    AnomalyEpisodeManager,
    AsyncEpisodeSink,
    EpisodeConfig,
    EpisodeKey,
    Observation,
    network_subject,
    scan_observations,
)
from twinguard.detection.rules import RuleBasedDetector

EXP = "EXP-TEST-0001"
DT = 0.1  # one PLC scan


# ----------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------

class DbSink:
    """Synchronous sink writing straight into SQLite (deterministic for tests)."""

    def __init__(self, db):
        self.db = db
        self.saves = 0

    def save(self, event):
        self.saves += 1
        self.db.save_anomaly_event(event)


@pytest.fixture
def db(tmp_path):
    d = DatabaseManager(tmp_path / "t.db")
    d.create_experiment(EXP, "test")
    return d


def make_manager(db=None, **cfg):
    base = dict(persistence_scans=3, clear_scans=5, persist_interval_sec=0.0, signal_overrides={})
    base.update(cfg)
    sink = DbSink(db) if db is not None else None
    return AnomalyEpisodeManager(EpisodeConfig(**base), sink=sink, experiment_id=EXP), sink


def rule_obs(rule_id="R002", score=0.05, residual=20.0, severity="CRITICAL", level=40.0, subject=""):
    return Observation(
        key=EpisodeKey(SOURCE_RULE_ENGINE, rule_id, subject),
        rule_name=f"RULE_{rule_id}", severity=severity, category="HYBRID",
        explanation=f"{rule_id} active", anomaly_score=score, residual=residual, sensor_level=level,
    )


def net_obs(rule_id="R007", ip="192.168.56.101", reg=40003):
    return Observation(
        key=EpisodeKey(SOURCE_NETWORK, rule_id, network_subject(rule_id, ip, reg, 6)),
        rule_name="UNAUTHORIZED_REGISTER_WRITE", severity="HIGH", category="CYBER",
        explanation=f"Unauthorized write from {ip}", anomaly_score=0.9,
        details={"client_ip": ip, "register_address": reg},
    )


def run_scans(mgr, n, obs_factory, start=1000.0):
    """Feeds n scans; obs_factory(i) returns the observations active at scan i."""
    changes = []
    for i in range(n):
        changes += mgr.observe_scan(start + i * DT, obs_factory(i))
    return changes


def rows(db, where="1=1"):
    return db.get_connection().execute(f"SELECT * FROM anomaly_events WHERE {where}").fetchall()


# ----------------------------------------------------------------------
# 1. Persistent anomaly creates only one event
# ----------------------------------------------------------------------

def test_persistent_anomaly_creates_exactly_one_event(db):
    mgr, _ = make_manager(db)
    changes = run_scans(mgr, 200, lambda i: [rule_obs()])  # 20 s of continuous anomaly

    assert [c.action for c in changes].count("OPENED") == 1
    assert len(mgr.get_events()) == 1
    assert len(rows(db)) == 1, "must not write one DB row per PLC scan"


# ----------------------------------------------------------------------
# 2. Persistent anomaly updates the same event
# ----------------------------------------------------------------------

def test_persistent_anomaly_updates_same_event_with_latest_values(db):
    mgr, _ = make_manager(db)
    # Values drift every scan: score rises, residual rises, severity escalates at the end.
    def factory(i):
        return [rule_obs(score=0.01 * i, residual=10.0 + i, level=50.0 - i,
                         severity="HIGH" if i < 40 else "CRITICAL")]
    changes = run_scans(mgr, 50, factory)

    ids = {c.event["id"] for c in changes}
    assert len(ids) == 1, "all changes must refer to the same event"

    ev = mgr.get_events()[0]
    assert ev["status"] == STATUS_ACTIVE
    assert ev["anomaly_score"] == pytest.approx(0.49)
    assert ev["residual"] == pytest.approx(59.0)
    assert ev["sensor_level"] == pytest.approx(1.0)
    assert ev["severity"] == "CRITICAL"
    assert ev["last_seen"] == pytest.approx(1000.0 + 49 * DT)
    assert ev["first_seen"] == pytest.approx(1000.0), "first_seen is the first active scan, not confirmation time"
    assert ev["occurrence_count"] == 50

    row = rows(db)[0]  # the DB row is the same event, updated in place
    assert len(rows(db)) == 1
    assert row["event_id"] == ev["id"]
    assert row["anomaly_score"] == pytest.approx(0.49)
    assert row["severity"] == "CRITICAL"
    assert row["last_seen"] == pytest.approx(ev["last_seen"])


def test_db_updates_are_throttled_but_memory_is_live():
    class Sink:
        saves = 0
        def save(self, e): Sink.saves += 1
    mgr = AnomalyEpisodeManager(
        EpisodeConfig(persistence_scans=1, clear_scans=5, persist_interval_sec=1.0, signal_overrides={}),
        sink=Sink(), experiment_id=EXP)
    run_scans(mgr, 100, lambda i: [rule_obs(score=float(i))])  # 10 s of scans
    assert mgr.get_events()[0]["anomaly_score"] == 99.0, "in-memory view is updated every scan"
    assert Sink.saves <= 12, f"DB writes must be throttled (~1/s), got {Sink.saves}"


# ----------------------------------------------------------------------
# 3. Cleared anomaly resolves its episode
# ----------------------------------------------------------------------

def test_cleared_anomaly_resolves_episode(db):
    mgr, _ = make_manager(db, clear_scans=5)
    run_scans(mgr, 20, lambda i: [rule_obs()])
    assert mgr.active_count() == 1

    clear_start = 1000.0 + 20 * DT
    changes = []
    for i in range(10):
        changes += mgr.observe_scan(clear_start + i * DT, [])

    resolved = [c for c in changes if c.action == "RESOLVED"]
    assert len(resolved) == 1
    ev = mgr.get_events()[0]
    assert ev["status"] == STATUS_RESOLVED
    assert ev["resolved_at"] is not None
    assert ev["details"]["resolution"] == "cleared"
    assert mgr.active_count() == 0

    row = rows(db)[0]
    assert row["status"] == STATUS_RESOLVED and row["resolved_at"] is not None


def test_short_gap_within_grace_period_does_not_split_the_episode(db):
    """An anomaly that flickers must stay ONE event (this is what stops flapping duplicates)."""
    mgr, _ = make_manager(db, clear_scans=5)
    pattern = [True] * 10 + [False] * 3 + [True] * 10 + [False] * 4 + [True] * 10
    changes = run_scans(mgr, len(pattern), lambda i: [rule_obs()] if pattern[i] else [])
    assert [c.action for c in changes].count("OPENED") == 1
    assert [c.action for c in changes].count("RESOLVED") == 0
    assert len(rows(db)) == 1


# ----------------------------------------------------------------------
# 4. Reappearing anomaly creates a new event
# ----------------------------------------------------------------------

def test_reappearing_anomaly_creates_new_event(db):
    mgr, _ = make_manager(db, clear_scans=5)
    t = 1000.0
    for _ in range(10):
        mgr.observe_scan(t, [rule_obs()]); t += DT
    for _ in range(10):
        mgr.observe_scan(t, []); t += DT          # clears -> RESOLVED
    for _ in range(10):
        mgr.observe_scan(t, [rule_obs()]); t += DT  # comes back

    events = mgr.get_events()
    assert len(events) == 2
    assert events[0]["status"] == STATUS_ACTIVE      # ACTIVE listed first
    assert events[1]["status"] == STATUS_RESOLVED
    assert events[0]["id"] != events[1]["id"]
    assert events[0]["first_seen"] > events[1]["resolved_at"] - 1e-9
    assert len(rows(db)) == 2
    assert len(rows(db, "status='ACTIVE'")) == 1


# ----------------------------------------------------------------------
# 5. Independent anomalies produce independent events
# ----------------------------------------------------------------------

def test_different_rules_are_independent_events(db):
    mgr, _ = make_manager(db)
    run_scans(mgr, 20, lambda i: [rule_obs("R002"), rule_obs("R004", severity="MEDIUM"), rule_obs("R005")])
    events = mgr.get_events()
    assert {e["rule_id"] for e in events} == {"R002", "R004", "R005"}
    assert len({e["id"] for e in events}) == 3
    assert len(rows(db)) == 3


def test_clearing_one_anomaly_does_not_resolve_another(db):
    mgr, _ = make_manager(db, clear_scans=3)
    # R002 persists the whole time; R004 stops after 10 scans.
    run_scans(mgr, 30, lambda i: [rule_obs("R002")] + ([rule_obs("R004")] if i < 10 else []))
    by_rule = {e["rule_id"]: e for e in mgr.get_events()}
    assert by_rule["R004"]["status"] == STATUS_RESOLVED
    assert by_rule["R002"]["status"] == STATUS_ACTIVE


def test_same_rule_from_different_sources_or_subjects_never_merge():
    mgr, _ = make_manager(persistence_scans=1)
    scan = [
        rule_obs("R004"),                       # rule engine R004
        net_obs("R004", ip="10.0.0.5", reg=None),  # network detector R004, different source
    ]
    mgr.observe_scan(1000.0, scan)
    mgr.observe_event(1000.0, net_obs("R007", ip="10.0.0.5", reg=40003))
    mgr.observe_event(1000.0, net_obs("R007", ip="10.0.0.5", reg=40004))   # different register
    mgr.observe_event(1000.0, net_obs("R007", ip="10.0.0.9", reg=40003))   # different attacker
    assert len(mgr.get_events(100)) == 5
    assert len({e["id"] for e in mgr.get_events(100)}) == 5


def test_ml_signal_is_independent_of_rule_signals():
    mgr, _ = make_manager(persistence_scans=1)
    ml = Observation(EpisodeKey(SOURCE_ML, ML_RULE_ID), "ML_ISOLATION_FOREST", "MEDIUM", "ML", "ml", 0.07)
    mgr.observe_scan(1000.0, [rule_obs("R003"), ml])
    assert {e["rule_id"] for e in mgr.get_events()} == {"R003", ML_RULE_ID}


# ----------------------------------------------------------------------
# 6. R007 and other attack detections are not suppressed
# ----------------------------------------------------------------------

def test_r007_opens_immediately_even_with_aggressive_debounce():
    mgr, _ = make_manager(persistence_scans=1000, clear_scans=1000)
    change = mgr.observe_event(1000.0, net_obs("R007"))
    assert change.action == "OPENED"
    assert len(mgr.get_events()) == 1


def test_r007_not_suppressed_while_other_episodes_are_active(db):
    mgr, _ = make_manager(db)
    run_scans(mgr, 30, lambda i: [rule_obs("R003"), rule_obs("R002")])  # busy anomaly stream
    assert mgr.active_count() == 2

    change = mgr.observe_event(1000.0 + 30 * DT, net_obs("R007"))
    assert change.action == "OPENED"
    rule_ids = {e["rule_id"] for e in mgr.get_events()}
    assert {"R002", "R003", "R007"} <= rule_ids
    assert len(rows(db, "rule_id='R007'")) == 1


def test_r007_not_suppressed_during_another_episode_cooldown(db):
    """R002 just cleared (inside its grace window); a new R007 must still open instantly."""
    mgr, _ = make_manager(db, clear_scans=50)
    run_scans(mgr, 20, lambda i: [rule_obs("R002")])
    run_scans(mgr, 5, lambda i: [], start=1000.0 + 20 * DT)  # R002 is now in grace period
    change = mgr.observe_event(1000.0 + 26 * DT, net_obs("R007", reg=40002))
    assert change.action == "OPENED"


def test_repeated_r007_from_same_source_updates_one_event_then_new_one_after_quiet(db):
    mgr, _ = make_manager(db, event_clear_sec=15.0)
    first = mgr.observe_event(1000.0, net_obs("R007"))
    again = mgr.observe_event(1006.0, net_obs("R007"))
    assert first.action == "OPENED" and again.action == "UPDATED"
    assert first.event["id"] == again.event["id"]
    assert again.event["occurrence_count"] == 2

    assert mgr.expire(1010.0) == []                       # still within 15 s of last write
    resolved = mgr.expire(1022.0)                         # 16 s of silence
    assert [c.action for c in resolved] == ["RESOLVED"]

    reopened = mgr.observe_event(1030.0, net_obs("R007"))  # attacker returns
    assert reopened.action == "OPENED"
    assert reopened.event["id"] != first.event["id"]
    assert len(rows(db, "rule_id='R007'")) == 2


def test_transient_anomaly_shorter_than_threshold_creates_no_event(db):
    mgr, _ = make_manager(db, persistence_scans=5)
    pattern = ([True] * 4 + [False]) * 10         # 4-scan blips, never reaching 5
    run_scans(mgr, len(pattern), lambda i: [rule_obs()] if pattern[i] else [])
    assert mgr.get_events() == []
    assert rows(db) == []


def test_anomaly_reaching_threshold_creates_event_with_true_start_time():
    mgr, _ = make_manager(persistence_scans=5)
    changes = run_scans(mgr, 5, lambda i: [rule_obs()])
    assert [c.action for c in changes].count("OPENED") == 1
    assert mgr.get_events()[0]["first_seen"] == pytest.approx(1000.0)


def test_per_signal_override_and_defaults():
    cfg = EpisodeConfig.from_dict(None)
    assert cfg.persistence_for("R002") == 5
    assert cfg.persistence_for("R003") == 10      # noisy rule needs a longer streak
    assert cfg.persistence_for(ML_RULE_ID) == 10
    cfg2 = EpisodeConfig.from_dict({"persistence_scans": 2, "signals": {"R002": {"persistence_scans": 7}}})
    assert cfg2.persistence_for("R002") == 7 and cfg2.persistence_for("R001") == 2
    assert cfg2.persistence_for("R003") == 10     # built-in override kept unless YAML replaces it
    assert EpisodeConfig.from_dict({"persistence_scans": 0}).persistence_for("R001") == 1  # clamped


# ----------------------------------------------------------------------
# 8. Real rules R001-R006 still produce events (including R004 flood)
# ----------------------------------------------------------------------

@pytest.mark.parametrize("rule_id,features", [
    ("R001", {"sensor_level": 88.0, "pump_state": 1, "level_rate": 0.0, "process_residual": 0.5}),
    ("R002", {"sensor_level": 20.0, "pump_state": 0, "level_rate": 0.0, "process_residual": 35.0}),
    ("R003", {"sensor_level": 50.0, "pump_state": 0, "level_rate": 12.0, "process_residual": 0.5}),
    ("R004", {"sensor_level": 50.0, "pump_state": 0, "level_rate": 0.0, "process_residual": 0.5, "request_rate": 150.0}),
    ("R005", {"sensor_level": 50.0, "pump_state": 0, "level_rate": 0.0, "process_residual": 0.5, "setpoint": 98.0}),
])
def test_real_rules_still_create_events(rule_id, features):
    detector = RuleBasedDetector(high_threshold=80.0)
    correlator = CyberPhysicalCorrelator()
    mgr, _ = make_manager(persistence_scans=EpisodeConfig.from_dict(None).persistence_for(rule_id))
    n = EpisodeConfig.from_dict(None).persistence_for(rule_id)
    for i in range(n):
        results = detector.evaluate(features)
        corr = correlator.correlate(results, False, 0.0, features)
        mgr.observe_scan(1000.0 + i * DT, scan_observations(results, False, 0.0, corr, features))
    events = mgr.get_events()
    assert rule_id in {e["rule_id"] for e in events}, f"{rule_id} must still raise a SOC event"
    ev = next(e for e in events if e["rule_id"] == rule_id)
    assert ev["source"] == SOURCE_RULE_ENGINE and ev["status"] == STATUS_ACTIVE


def test_real_r006_frozen_sensor_still_creates_event():
    detector = RuleBasedDetector()
    correlator = CyberPhysicalCorrelator()
    mgr, _ = make_manager(persistence_scans=5)
    feats = {"sensor_level": 45.0, "pump_state": 1, "level_rate": 0.0, "process_residual": 0.5}
    for i in range(40):  # R006 needs 15 static scans, then 5 more to persist
        results = detector.evaluate(feats)
        corr = correlator.correlate(results, False, 0.0, feats)
        mgr.observe_scan(1000.0 + i * DT, scan_observations(results, False, 0.0, corr, feats))
    assert "R006" in {e["rule_id"] for e in mgr.get_events()}


def test_scan_observations_split_rules_and_ml_and_keep_context():
    detector = RuleBasedDetector()
    correlator = CyberPhysicalCorrelator()
    feats = {"sensor_level": 20.0, "pump_state": 0, "level_rate": 0.0, "process_residual": 35.0, "request_rate": 5.0}
    results = detector.evaluate(feats)
    corr = correlator.correlate(results, True, 0.2, feats)
    obs = scan_observations(results, True, 0.2, corr, feats)
    keys = {o.key.as_str() for o in obs}
    assert f"{SOURCE_RULE_ENGINE}|R002|" in keys and f"{SOURCE_ML}|{ML_RULE_ID}|" in keys
    r2 = next(o for o in obs if o.key.rule_id == "R002")
    assert r2.residual == 35.0 and r2.severity == "CRITICAL"
    assert r2.details["correlation_category"] == "CYBER_PHYSICAL_ATTACK"
    # Nothing active -> nothing reported
    assert scan_observations(detector.evaluate({"sensor_level": 55.0}), False, 0.0,
                             correlator.correlate([], False, 0.0, {}), {}) == []


# ----------------------------------------------------------------------
# 9. Database guarantees
# ----------------------------------------------------------------------

def test_database_rejects_second_active_event_for_same_key(db):
    mgr, _ = make_manager(persistence_scans=1)
    mgr.observe_scan(1000.0, [rule_obs("R002")])
    existing = mgr.get_events()[0]
    db.save_anomaly_event(existing)
    dup = {**existing, "id": "deadbeefdead"}
    with pytest.raises(sqlite3.IntegrityError):
        db.save_anomaly_event(dup)


def test_save_is_idempotent_and_resolved_rows_do_not_block_new_active(db):
    mgr, _ = make_manager(db, persistence_scans=1, clear_scans=1)
    mgr.observe_scan(1000.0, [rule_obs()])
    mgr.observe_scan(1000.1, [])
    mgr.observe_scan(1000.2, [rule_obs()])           # new event for the same key
    assert len(rows(db)) == 2
    assert len(rows(db, "status='ACTIVE'")) == 1


def test_orphaned_active_events_are_closed_on_startup(db):
    mgr, _ = make_manager(db, persistence_scans=1)
    mgr.observe_scan(1000.0, [rule_obs()])           # process "crashes" while active
    assert db.close_orphaned_anomaly_events(2000.0) == 1
    row = rows(db)[0]
    assert row["status"] == STATUS_RESOLVED and row["resolved_at"] == 2000.0
    assert db.get_anomaly_events(status=STATUS_ACTIVE) == []
    assert db.get_anomaly_events()[0]["details"]["resolution"] == "orphaned"


def test_reset_all_data_clears_anomaly_events(db):
    mgr, _ = make_manager(db, persistence_scans=1)
    mgr.observe_scan(1000.0, [rule_obs()])
    assert rows(db)
    db.reset_all_data()
    assert rows(db) == []


def test_close_resolves_active_events_on_shutdown(db):
    mgr, _ = make_manager(db, persistence_scans=1)
    mgr.observe_scan(1000.0, [rule_obs()])
    mgr.close(2000.0)
    ev = mgr.get_events()[0]
    assert ev["status"] == STATUS_RESOLVED and ev["details"]["resolution"] == "monitor_stopped"
    assert rows(db)[0]["status"] == STATUS_RESOLVED


# ----------------------------------------------------------------------
# 10. Async sink: the simulation loop must never wait on the database
# ----------------------------------------------------------------------

def test_async_sink_does_not_block_and_preserves_order():
    received = []

    def slow_target(event):
        time.sleep(0.05)
        received.append(event["n"])

    sink = AsyncEpisodeSink(slow_target)
    t0 = time.perf_counter()
    for n in range(10):
        sink.save({"id": "x", "n": n})
    enqueue_time = time.perf_counter() - t0
    assert enqueue_time < 0.1, f"save() must not wait for the slow DB write ({enqueue_time:.3f}s)"
    assert sink.flush(5.0)
    assert received == list(range(10)), "FIFO order is required so RESOLVED never precedes OPENED"
    sink.close()


def test_async_sink_survives_target_errors():
    seen = []

    def flaky(event):
        if event["n"] == 1:
            raise RuntimeError("disk full")
        seen.append(event["n"])

    sink = AsyncEpisodeSink(flaky)
    for n in range(4):
        sink.save({"id": "x", "n": n})
    assert sink.flush(5.0)
    assert seen == [0, 2, 3]
    sink.close()


def test_manager_with_async_sink_persists_one_row(db):
    sink = AsyncEpisodeSink(db.save_anomaly_event)
    mgr = AnomalyEpisodeManager(
        EpisodeConfig(persistence_scans=3, clear_scans=5, persist_interval_sec=0.0, signal_overrides={}),
        sink=sink, experiment_id=EXP)
    run_scans(mgr, 100, lambda i: [rule_obs(score=i / 100)])
    mgr.close(2000.0)  # flushes and stops the writer
    assert len(rows(db)) == 1
    assert rows(db)[0]["status"] == STATUS_RESOLVED


def test_per_scan_overhead_is_small():
    """Sanity bound only (not a benchmark): tracking must be far below the 100 ms scan budget."""
    mgr, _ = make_manager(persistence_scans=3)
    obs = [rule_obs("R002"), rule_obs("R005"), rule_obs("R003")]
    t0 = time.perf_counter()
    n = 2000
    for i in range(n):
        mgr.observe_scan(1000.0 + i * DT, obs)
    per_scan = (time.perf_counter() - t0) / n
    assert per_scan < 0.005, f"{per_scan * 1e6:.0f} us per scan is too slow"


# ----------------------------------------------------------------------
# 11. Service accessors
# ----------------------------------------------------------------------

def test_service_recent_alerts_returns_deduplicated_episodes(db):
    from backend.services.simulation import SimulationService
    svc = SimulationService()
    assert svc.get_recent_alerts() == []                       # before start()
    svc.db = db
    svc.episodes = AnomalyEpisodeManager(EpisodeConfig(persistence_scans=1, persist_interval_sec=0.0),
                                         sink=DbSink(db), experiment_id=EXP)
    run_scans(svc.episodes, 50, lambda i: [rule_obs()])
    alerts = svc.get_recent_alerts(limit=50)
    assert len(alerts) == 1, "50 scans of one anomaly must be ONE alert, not 50"
    assert svc.get_recent_alerts(status=STATUS_RESOLVED) == []
    persisted = svc.get_anomaly_events_from_db()
    assert len(persisted) == 1 and persisted[0]["event_id"] == alerts[0]["id"]
