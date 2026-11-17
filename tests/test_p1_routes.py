from fastapi.testclient import TestClient
from core.http import create_app


def test_tenant_management_routes_require_authentication():
    with TestClient(create_app('api')) as client:
        response = client.get('/api/v1/tenants/11111111-1111-4111-8111-111111111111/brands')
        assert response.status_code == 503
        assert response.json()['detail']['code'] == 'OIDC_NOT_CONFIGURED'
