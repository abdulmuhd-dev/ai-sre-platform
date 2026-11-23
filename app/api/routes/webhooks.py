import logging

from flask import Blueprint, jsonify, request

from app.core.config import get_settings
from app.database.session import get_session
from app.services.incident_service import process_alertmanager_payload

bp = Blueprint("webhooks", __name__)
logger = logging.getLogger(__name__)


@bp.post("/webhooks/alertmanager")
def alertmanager_webhook():
    payload = request.get_json(silent=True)
    if not payload or "groupKey" not in payload or payload.get("status") not in {"firing", "resolved"}:
        return jsonify(error="invalid alertmanager payload"), 400

    with get_session() as session:
        result = process_alertmanager_payload(session, payload, set(get_settings().ignored_alertnames))

    logger.info("alertmanager %s incident=%s", result.action, result.incident_id)
    return jsonify(action=result.action, incident_id=result.incident_id), 202
