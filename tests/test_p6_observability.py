"""HTTP boundary: metrics authentication, bounded labels and truthful failures."""
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from core.config import settings
from core.http import create_app

TOKEN = "synthetic-metrics-token-for-tests-only"


@pytest.fixture(autouse=True)
def config(monkeypatch):
    monkeypatch.setenv("METRICS_TOKEN", TOKEN)
    settings.cache_clear()
    yield
    settings.cache_clear()


def scrape(client):
    response = client.get("/internal/metrics", headers={"Authorization": f"Bearer {TOKEN}"})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    return response.text


def test_metrics_disabled_by_default(monkeypatch):
    monkeypatch.delenv("METRICS_TOKEN")
    settings.cache_clear()
    with TestClient(create_app("api")) as client:
        assert client.get("/internal/metrics").status_code == 404


def test_metrics_require_separate_token():
    with TestClient(create_app("api")) as client:
        assert client.get("/internal/metrics").status_code == 401
        assert client.get("/internal/metrics", headers={"Authorization": "Bearer wrong"}).status_code == 401
        assert "bi_http_requests_total" in scrape(client)
        assert "/internal/metrics" not in scrape(client)


def test_metrics_bound_labels_and_capture_failures():
    app = create_app("api")

    @app.get("/probe/{object_id}")
    def probe(object_id: str):
        if object_id == "crash":
            raise RuntimeError("private-exception")
        raise HTTPException(403)

    with TestClient(app, raise_server_exceptions=False) as client:
        assert client.get("/probe/private-tenant?secret=private-query").status_code == 403
        assert client.get("/probe/crash").status_code == 500
        assert client.get("/unknown-private-id").status_code == 404
        body = scrape(client)
        for private in ["private-tenant", "private-query", "unknown-private-id", "private-exception", TOKEN]:
            assert private not in body
        assert 'route="/probe/{object_id}",status="500"} 1.0' in body
        assert 'route="unmatched",status="404"} 1.0' in body
        assert "bi_http_rejections_total" in body
        assert "bi_http_duration_seconds_bucket" in body


def test_app_registries_do_not_share_requests():
    with TestClient(create_app("api")) as first, TestClient(create_app("platform-api")) as second:
        first.get("/health/live")
        assert 'route="/health/live"' in scrape(first)
        assert 'route="/health/live"' not in scrape(second)
