
# test AlertManager webhooks
def test_webhook_accepts_alertmanager_payload(client):
    body = {"alerts": [{"labels": {"alertname": "X"}}]}
    response = client.post("/webhooks/alertmanager", json=body)
    assert response.status_code == 202
    assert response.get_json() == {"received": 1}
