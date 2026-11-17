"""Public HTTP seam: truthful readiness and fail-closed identity before P1."""
from fastapi.testclient import TestClient

from core.http import create_app
from core.authz.identity import VerifiedIdentity, authenticated_identity
from uuid import uuid4
import pytest


@pytest.fixture
def identity():
    return VerifiedIdentity(uuid4(), "https://test-issuer.invalid", "synthetic-subject", False)


def test_identity_fixture_does_not_grant_platform_access(identity):
    app = create_app("platform-api")
    app.dependency_overrides[authenticated_identity] = lambda: identity
    with TestClient(app) as client:
        assert client.get("/api/platform/v1/identity").status_code == 403
    app.dependency_overrides.clear()


def test_test_identity_does_not_enable_business_authorization(identity):
    app = create_app("api")
    app.dependency_overrides[authenticated_identity] = lambda: identity
    with TestClient(app) as client:
        assert client.get("/api/v1/metrics/query").status_code == 404
    app.dependency_overrides.clear()


def test_p0_auth_cannot_be_enabled_by_headers():
    with TestClient(create_app("api")) as client:
        result = client.get("/api/v1/me/tenants", headers={"Authorization": "Bearer invented", "X-Tenant-ID": "A", "X-User-ID": "admin"})
        assert result.status_code == 503
        assert result.json()["detail"]["code"] == "OIDC_NOT_CONFIGURED"
        assert client.post("/api/auth/login", json={"email": "admin@example.com", "password": "password"}).status_code in (403, 404)


def test_platform_is_fail_closed_and_no_public_business_routes():
    with TestClient(create_app("platform-api")) as client:
        assert client.get("/api/platform/v1/identity").status_code == 503
        assert client.get("/api/platform/v1/source-connections").status_code == 503


def test_liveness_is_not_dependency_readiness():
    with TestClient(create_app("api")) as client:
        assert client.get("/health/live").json() == {"status": "alive", "stage": "P5"}

