from flask import Blueprint, jsonify

bp = Blueprint("health", __name__)


@bp.get("/healthz")
def liveness():
    return jsonify(status="ok"), 200


@bp.get("/readyz")
def readiness():
    return jsonify(status="ready"), 200
