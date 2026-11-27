"""Detection and alert routes."""
from typing import Literal, Optional

from fastapi import APIRouter, Query
from backend.services.simulation import get_simulation_service

router = APIRouter()


@router.get("/status")
def get_detection_status():
    svc = get_simulation_service()
    return svc.get_detection_status()


@router.get("/alerts")
def get_alerts(
    limit: int = Query(default=50, le=200),
    status: Optional[Literal["ACTIVE", "RESOLVED"]] = None,
):
    """
    Deduplicated anomaly episodes: ONE entry per anomaly, updated in place while it is active
    (ACTIVE first, then newest). Each entry has a stable `id`, `first_seen`, `last_seen`,
    `occurrence_count` and `status`.
    """
    svc = get_simulation_service()
    return svc.get_recent_alerts(limit=limit, status=status)


@router.get("/events")
def get_events(
    limit: int = Query(default=200, le=1000),
    status: Optional[Literal["ACTIVE", "RESOLVED"]] = None,
    experiment_id: Optional[str] = None,
):
    """Persisted anomaly episodes from SQLite (survives restarts)."""
    svc = get_simulation_service()
    return svc.get_anomaly_events_from_db(limit=limit, status=status, experiment_id=experiment_id)
