from fastapi.testclient import TestClient

from core.http import create_app


def test_unsolicited_oidc_callback_cannot_create_session():
    with TestClient(create_app('api')) as client:
        response = client.get('/auth/oidc/callback?code=forged&state=unrequested')
        assert response.status_code == 400
        assert '__Host-bi_tenant' not in response.cookies
