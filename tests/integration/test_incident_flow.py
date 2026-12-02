from datetime import datetime, timezone

import pytest
import uuid
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.database.models import AlertEvent, Incident
from app.database.session import get_session
from app.services import incident_service as svc

GROUP = '{}:{alertname="InstanceDown"}'

def payload(status="firing", group=GROUP, alertname="InstanceDown", extra=()):
    ends = "0001-01-01T00:00:00Z" if status == "firing" else "2026-11-11T13:15:00Z"
    alerts = [
        {
            "status": status,
            "labels": {"alertname": name, "severity": sev, "service": "loki"},
            "startsAt": "2026-11-11T13:08:34.308123456Z",
            "endsAt": ends,
        }
        for name, sev in [(alertname, "critical"), *extra]
    ]
    return {
        "status": status,
        "groupKey": group,
        "groupLabels": {"service": "loki"},
        "commonLabels": {"service": "loki"},
        "commonAnnotations": {"summary": "loki is down"} if not extra else {},
        "alerts": alerts,
    }


def count(model):
    with get_session() as s:
        return s.scalar(select(func.count()).select_from(model))

def test_alerts_for_one_service_become_one_incident(client):
    body = payload(extra=[("ScrapeFailing", "warning")])
    assert client.post("/webhooks/alertmanager", json=body).get_json()["action"] == "created"
    with get_session() as s:
        incident = s.scalar(select(Incident))
        assert incident.title == "loki: InstanceDown, ScrapeFailing"
        assert incident.severity == "critical"  # highest of the group
    assert count(Incident) == 1


def test_group_is_ignored_only_if_every_alert_is_ignorable(client):
    only_watchdog = payload(alertname="Watchdog")
    mixed = payload(alertname="Watchdog", extra=[("InstanceDown", "critical")])
    assert client.post("/webhooks/alertmanager", json=only_watchdog).get_json()["action"] == "ignored"
    assert client.post("/webhooks/alertmanager", json=mixed).get_json()["action"] == "created"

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


def state():
    with get_session() as s:
        i = s.scalar(select(Incident))
        return i.status, i.reopen_count, i.alert_resolved_at, i.closed_at, i.closed_by


def fire(client):
    return client.post("/webhooks/alertmanager", json=payload())


def resolve(client):
    return client.post("/webhooks/alertmanager", json=payload("resolved"))


def test_resolved_moves_incident_to_monitoring(client):
    fire(client)
    assert resolve(client).get_json()["action"] == "monitoring"
    status, _, alert_resolved_at, closed_at, _ = state()
    assert status == "monitoring"
    assert alert_resolved_at is not None
    assert closed_at is None


def test_duplicate_resolved_changes_nothing(client):
    fire(client)
    resolve(client)
    before = state()
    assert resolve(client).get_json()["action"] == "updated"
    assert state() == before
    assert count(AlertEvent) == 3


def test_refire_during_monitoring_reopens_same_incident(client):
    fire(client)
    resolve(client)
    assert fire(client).get_json()["action"] == "reopened"
    status, reopen_count, alert_resolved_at, _, _ = state()
    assert (status, reopen_count, alert_resolved_at) == ("open", 1, None)
    assert count(Incident) == 1


def test_close_from_monitoring(client):
    incident_id = fire(client).get_json()["incident_id"]
    resolve(client)
    response = client.post(f"/incidents/{incident_id}/close", json={"closed_by": "flash"})
    assert response.status_code == 200
    status, _, _, closed_at, closed_by = state()
    assert (status, closed_by) == ("closed", "flash")
    assert closed_at is not None


def test_cannot_close_while_alert_is_firing(client):
    incident_id = fire(client).get_json()["incident_id"]
    response = client.post(f"/incidents/{incident_id}/close", json={"closed_by": "flash"})
    assert response.status_code == 409
    assert state()[0] == "open"


def test_close_is_idempotent(client):
    incident_id = fire(client).get_json()["incident_id"]
    resolve(client)
    client.post(f"/incidents/{incident_id}/close", json={"closed_by": "flash"})
    response = client.post(f"/incidents/{incident_id}/close", json={"closed_by": "flash"})
    assert response.status_code == 200
    assert response.get_json()["action"] == "already_closed"


def test_close_unknown_incident_returns_404(client):
    response = client.post(f"/incidents/{uuid.uuid4()}/close", json={"closed_by": "flash"})
    assert response.status_code == 404


def test_close_requires_closed_by(client):
    response = client.post(f"/incidents/{uuid.uuid4()}/close", json={})
    assert response.status_code == 400


def test_alert_after_close_creates_new_incident(client):
    incident_id = fire(client).get_json()["incident_id"]
    resolve(client)
    client.post(f"/incidents/{incident_id}/close", json={"closed_by": "flash"})
    assert fire(client).get_json()["action"] == "created"
    assert count(Incident) == 2


def test_database_allows_new_incident_after_close():
    now = datetime.now(timezone.utc)
    with get_session() as s:
        s.add(Incident(group_key="g", title="a", status="closed", started_at=now))
        s.add(Incident(group_key="g", title="b", started_at=now))
        s.commit()  # no error: closed incidents don't count


def test_database_rejects_second_incident_while_monitoring():
    now = datetime.now(timezone.utc)
    with get_session() as s:
        s.add(Incident(group_key="g", title="a", status="monitoring", started_at=now))
        s.commit()
        s.add(Incident(group_key="g", title="b", started_at=now))
        with pytest.raises(IntegrityError):
            s.commit()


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

    real = svc._active_incident
    calls = {"n": 0}

    def blind_first_lookup(session, group_key):
        calls["n"] += 1
        return None if calls["n"] == 1 else real(session, group_key)

    monkeypatch.setattr(svc, "_active_incident", blind_first_lookup)
    with get_session() as s:
        result = svc.process_alertmanager_payload(s, payload(), set())

    assert result.action == "updated"
    assert count(Incident) == 1
