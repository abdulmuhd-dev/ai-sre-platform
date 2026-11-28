from flask import Blueprint, jsonify, request

from app.database.session import get_session
from app.services.incident_service import close_incident

bp = Blueprint("incidents", __name__)

STATUS_CODES = {"closed": 200, "already_closed": 200, "not_found": 404, "not_closable": 409}


@bp.post("/incidents/<uuid:incident_id>/close")
def close(incident_id):
    body = request.get_json(silent=True) or {}
    closed_by = str(body.get("closed_by", "")).strip()
    if not closed_by:
        return jsonify(error="closed_by is required"), 400

    with get_session() as session:
        result = close_incident(session, incident_id, closed_by)
    return jsonify(action=result.action, incident_id=result.incident_id), STATUS_CODES[result.action]
