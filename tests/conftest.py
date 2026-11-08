import pytest

from app.main import create_app


@pytest.fixture
def client():
    app = create_app()
    app.config.update(TEST=True)
    return app.test_client()
