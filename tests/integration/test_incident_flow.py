from datetime import datetime, timezone

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.database.models import AlertEvent, Incident
from app.database.session import get_session
from app.services import incident_service as svc

GROUP = '{}:{alertname="InstanceDown"}'


def payload(status="firing", group=GROUP, alertname="InstanceDown"):
    ends = "0001-01-01T00:00:00Z" if status == "firing" else "2026-11-11T13:15:00Z"
    return {
        "status": status,
        "groupKey": group,
        "commonLabels": {"alertname": alertname, "severity": "critical", "job": "loki"},
        "commonAnnotations": {"summary": "loki is down"},
        "alerts": [{"status": status, "startsAt": "2026-11-11T13:08:34.308123456Z", "endsAt": ends}],
    }


def count(model):
    with get_session() as s:
        return s.scalar(select(func.count()).select_from(model))


def test_firing_creates_incident(client):
    response = client.post("/webhooks/alertmanager", json=payload())
    assert response.status_code == 202
    assert response.get_json()["action"] == "created"
    with get_session() as s:
        incident = s.scalar(select(Incident))
        assert incident.status == "open"
        assert incident.severity == "critical"
        assert incident.title == "loki is down"


def test_repeat_notification_does_not_duplicate(client):
    client.post("/webhooks/alertmanager", json=payload())
    response = client.post("/webhooks/alertmanager", json=payload())
    assert response.get_json()["action"] == "updated"
    assert count(Incident) == 1
    assert count(AlertEvent) == 2


def test_resolved_closes_incident(client):
    client.post("/webhooks/alertmanager", json=payload())
    response = client.post("/webhooks/alertmanager", json=payload("resolved"))
    assert response.get_json()["action"] == "resolved"
    with get_session() as s:
        incident = s.scalar(select(Incident))
        assert incident.status == "resolved"
        assert incident.resolved_at is not None


def test_same_alert_after_resolution_is_a_new_incident(client):
    client.post("/webhooks/alertmanager", json=payload())
    client.post("/webhooks/alertmanager", json=payload("resolved"))
    client.post("/webhooks/alertmanager", json=payload())
    assert count(Incident) == 2


def test_resolved_for_unknown_group_is_ignored(client):
    response = client.post("/webhooks/alertmanager", json=payload("resolved"))
    assert response.status_code == 202
    assert response.get_json()["action"] == "ignored"
    assert count(Incident) == 0


def test_watchdog_is_ignored(client):
    response = client.post("/webhooks/alertmanager", json=payload(alertname="Watchdog"))
    assert response.get_json()["action"] == "ignored"
    assert count(Incident) == 0


@pytest.mark.parametrize("body", [{}, {"status": "firing"}, {"groupKey": "x", "status": "weird"}])
def test_invalid_payload_is_rejected(client, body):
    assert client.post("/webhooks/alertmanager", json=body).status_code == 400


def test_database_rejects_two_open_incidents_for_one_group():
    now = datetime.now(timezone.utc)
    with get_session() as s:
        s.add(Incident(group_key="g", title="a", started_at=now))
        s.commit()
        s.add(Incident(group_key="g", title="b", started_at=now))
        with pytest.raises(IntegrityError):
            s.commit()


def test_losing_the_insert_race_falls_back_to_existing_incident(monkeypatch):
    with get_session() as s:
        svc.process_alertmanager_payload(s, payload(), set())

    real = svc._open_incident
    calls = {"n": 0}

    def blind_first_lookup(session, group_key):
        calls["n"] += 1
        return None if calls["n"] == 1 else real(session, group_key)

    monkeypatch.setattr(svc, "_open_incident", blind_first_lookup)
    with get_session() as s:
        result = svc.process_alertmanager_payload(s, payload(), set())

    assert result.action == "updated"
    assert count(Incident) == 1
