import json
import logging

from flask import Blueprint, jsonify, request

bp = Blueprint("webhooks", __name__)
logger = logging.getLogger(__name__)


@bp.post("/webhooks/alertmanager")
def alertmanager_webhook():
    payload = request.get_json(silent=True) or {}
    alerts = payload.get("alerts", [])
    logger.info("alertmanager payload: %s", json.dumps(payload))
    return jsonify(received=len(alerts)), 202
