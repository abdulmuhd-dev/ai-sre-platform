from flask import Flask

from app.api.routes.health import bp as health_bp
from app.api.routes.webhooks import bp as webhooks_bp
from app.api.routes.incidents import bp as incidents_bp
from app.core.config import get_settings
from app.core.logging import configure_logging


def create_app() -> Flask:
    settings = get_settings()
    configure_logging(settings.log_level)

    app = Flask(__name__)
    app.register_blueprint(health_bp)
    app.register_blueprint(webhooks_bp)
    app.register_blueprint(incidents_bp)
    return app
