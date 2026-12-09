"""Exercise the private approval surface in a container with all networking disabled."""
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from approval_app import app
from core.config import settings
from order import ORDER_SHA


class ApprovalHttpTest(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict('os.environ', OIDC_CLIENT_ID='bi-platform', OIDC_ISSUER='https://issuer.test.invalid',
                              APP_ORIGIN='https://control.test.invalid')
        self.env.start()
        settings.cache_clear()
        self.addCleanup(settings.cache_clear)
        self.addCleanup(self.env.stop)
        self.client = TestClient(app, base_url='https://control.test.invalid')

    def test_review_then_separate_confirmation(self):
        page = self.client.get('/access')
        self.assertEqual(page.status_code, 200)
        self.assertIn(ORDER_SHA, page.text)
        self.assertIn('示例甲', page.text)
        self.assertEqual(self.client.get('/approve').status_code, 405)

    def test_no_public_tenant_or_general_admin_routes(self):
        for route in ['/api/v1/system/status', '/api/platform/v1/audit-events', '/source-session/']:
            self.assertEqual(self.client.get(route).status_code, 404)

    def test_session_and_origin_required(self):
        self.assertEqual(self.client.post('/approve', json={'digest': ORDER_SHA}).status_code, 403)
        result = self.client.post('/approve', headers={'origin':'https://control.test.invalid'}, json={'digest':ORDER_SHA})
        self.assertEqual(result.status_code, 401)

    def test_pending_store_discourages_relogin(self):
        with patch('approval_app.engine') as db:
            db.return_value.connect.return_value.__enter__.return_value.scalar.return_value = None
            response = self.client.get('/approval-status')
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()['detail']['code'], 'APPROVAL_STORE_PENDING')

    def test_ready_store_still_needs_session(self):
        with patch('approval_app.require_approval_store'):
            response = self.client.get('/approval-status')
        self.assertEqual(response.status_code, 401)

    def test_reject_source_login_client(self):
        with patch.dict('os.environ', OIDC_CLIENT_ID='bi-tenant'):
            settings.cache_clear()
            self.assertEqual(self.client.get('/access').status_code, 503)
