import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database.models import AlertEvent, Incident, IncidentStatus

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


SEVERITY_RANK = {"critical": 3, "warning": 2, "info": 1}


def _alertnames(payload: dict) -> list[str]:
    return sorted({a.get("labels", {}).get("alertname", "unknown") for a in payload.get("alerts", [])})


def _severity(payload: dict) -> str:
    levels = [a.get("labels", {}).get("severity", "unknown") for a in payload.get("alerts", [])]
    return max(levels, key=lambda s: SEVERITY_RANK.get(s, 0), default="unknown")


def _title(payload: dict) -> str:
    names = _alertnames(payload)
    summary = payload.get("commonAnnotations", {}).get("summary")
    if len(names) == 1 and summary:
        return summary[:255]
    service = payload.get("groupLabels", {}).get("service")
    prefix = f"{service}: " if service else ""
    return (prefix + ", ".join(names))[:255]  # the column is 255 chars

def process_alertmanager_payload(session: Session, payload: dict, ignored: set[str]) -> Result:
    labels = payload.get("commonLabels", {})
    names = set(_alertnames(payload))
    if names and names <= ignored:
        return Result("ignored")
    labels = {**payload.get("commonLabels", {}), **payload.get("groupLabels", {})}
    if payload["status"] == "firing":
        return _handle_firing(session, payload, labels)
    return _handle_resolved(session, payload)


def _active_incident(session: Session, group_key: str) -> Incident | None:
    # FOR UPDATE locks the row, so two workers handling the same incident take turns.
    return session.scalar(
        select(Incident)
        .where(Incident.group_key == group_key, Incident.status != IncidentStatus.CLOSED)
        .with_for_update()
    )


def _handle_firing(session: Session, payload: dict, labels: dict) -> Result:
    group_key = payload["groupKey"]
    incident = _active_incident(session, group_key)
    action = "updated"

    if incident is None:
        starts = _times(payload.get("alerts", []), "startsAt")
        incident = Incident(
            group_key=group_key,
            title=_title(payload),
            severity=_severity(payload),
            labels=labels,
            started_at=min(starts) if starts else datetime.now(timezone.utc),
        )
        try:
            with session.begin_nested():
                session.add(incident)
            action = "created"
        except IntegrityError:
            incident = _active_incident(session, group_key)
            if incident is None:
                return Result("ignored")
    elif incident.status == IncidentStatus.MONITORING:
        # The problem came back before anyone closed it: same incident, not a new one.
        incident.status = IncidentStatus.OPEN
        incident.alert_resolved_at = None
        incident.reopen_count += 1
        action = "reopened"

    session.add(AlertEvent(incident_id=incident.id, status="firing", payload=payload))
    session.commit()
    return Result(action, str(incident.id))


def _handle_resolved(session: Session, payload: dict) -> Result:
    incident = _active_incident(session, payload["groupKey"])
    if incident is None:
        logger.warning("resolved notification for unknown group %s", payload["groupKey"])
        return Result("ignored")

    action = "updated"
    if incident.status == IncidentStatus.OPEN:
        ends = _times(payload.get("alerts", []), "endsAt")
        incident.status = IncidentStatus.MONITORING
        incident.alert_resolved_at = max(ends) if ends else datetime.now(timezone.utc)
        action = "monitoring"
    # A repeated resolved notification is recorded but changes nothing.
    session.add(AlertEvent(incident_id=incident.id, status="resolved", payload=payload))
    session.commit()
    return Result(action, str(incident.id))


def close_incident(session: Session, incident_id: UUID, closed_by: str) -> Result:
    incident = session.scalar(select(Incident).where(Incident.id == incident_id).with_for_update())
    if incident is None:
        return Result("not_found", str(incident_id))
    if incident.status == IncidentStatus.CLOSED:
        return Result("already_closed", str(incident.id))
    if incident.status == IncidentStatus.OPEN:
        return Result("not_closable", str(incident.id))  # alert is still firing

    incident.status = IncidentStatus.CLOSED
    incident.closed_at = datetime.now(timezone.utc)
    incident.closed_by = closed_by
    session.commit()
    return Result("closed", str(incident.id))
