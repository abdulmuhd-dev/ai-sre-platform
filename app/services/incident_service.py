import logging
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database.models import AlertEvent, Incident

logger = logging.getLogger(__name__)

ZERO_TIME = "0001-01-01"  # Alertmanager's "no end time" value for firing alerts


@dataclass
class Result:
    action: str
    incident_id: str | None = None


def _parse_time(value: str | None) -> datetime | None:
    if not value or value.startswith(ZERO_TIME):
        return None
    return datetime.fromisoformat(value)


def _times(alerts: list[dict], key: str) -> list[datetime]:
    return [t for a in alerts if (t := _parse_time(a.get(key)))]


def _open_incident(session: Session, group_key: str) -> Incident | None:
    return session.scalar(
        select(Incident).where(Incident.group_key == group_key, Incident.status != "resolved")
    )


def process_alertmanager_payload(session: Session, payload: dict, ignored: set[str]) -> Result:
    labels = payload.get("commonLabels", {})
    if labels.get("alertname") in ignored:
        return Result("ignored")
    if payload["status"] == "firing":
        return _handle_firing(session, payload, labels)
    return _handle_resolved(session, payload)


def _handle_firing(session: Session, payload: dict, labels: dict) -> Result:
    group_key = payload["groupKey"]
    incident = _open_incident(session, group_key)
    action = "updated"

    if incident is None:
        starts = _times(payload.get("alerts", []), "startsAt")
        incident = Incident(
            group_key=group_key,
            title=payload.get("commonAnnotations", {}).get("summary") or labels.get("alertname", "unknown"),
            severity=labels.get("severity", "unknown"),
            labels=labels,
            started_at=min(starts) if starts else datetime.now(timezone.utc),
        )
        try:
            with session.begin_nested():  # savepoint, so a collision doesn't poison the session
                session.add(incident)
            action = "created"
        except IntegrityError:
            # Another worker inserted the same group between our SELECT and INSERT.
            incident = _open_incident(session, group_key)
            if incident is None:
                return Result("ignored")

    session.add(AlertEvent(incident_id=incident.id, status="firing", payload=payload))
    session.commit()
    return Result(action, str(incident.id))


def _handle_resolved(session: Session, payload: dict) -> Result:
    incident = _open_incident(session, payload["groupKey"])
    if incident is None:
        logger.warning("resolved notification for unknown group %s", payload["groupKey"])
        return Result("ignored")

    ends = _times(payload.get("alerts", []), "endsAt")
    incident.status = "resolved"
    incident.resolved_at = max(ends) if ends else datetime.now(timezone.utc)
    session.add(AlertEvent(incident_id=incident.id, status="resolved", payload=payload))
    session.commit()
    return Result("resolved", str(incident.id))
