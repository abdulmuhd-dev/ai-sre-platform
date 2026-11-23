import os

# Must be set before the app modules are imported, so settings point at the test DB.
os.environ["DATABASE_URL"] = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+psycopg://sre:sre@localhost:5432/ai_sre_test"
)

import pytest
from sqlalchemy import text

from app.database.models import Base
from app.database.session import get_engine
from app.main import create_app


@pytest.fixture(scope="session", autouse=True)
def _schema():
    Base.metadata.drop_all(get_engine())
    Base.metadata.create_all(get_engine())


@pytest.fixture(autouse=True)
def _clean_tables():
    with get_engine().begin() as conn:
        conn.execute(text("TRUNCATE alert_events, incidents CASCADE"))


@pytest.fixture
def client():
    app = create_app()
    app.config.update(TEST=True)
    return app.test_client()
