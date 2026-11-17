import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

spec=importlib.util.spec_from_file_location('resilience_ops',Path(__file__).parents[1]/'deploy/identity/resilience_ops.py')
ops=importlib.util.module_from_spec(spec)
spec.loader.exec_module(ops)


class ResilienceTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir='.local/resilience-20261026')
        self.root=Path(self.temp.name)
        self.key=self.root/'key'
        self.key.write_text('ab'*32)
        self.patches=[patch.object(ops,'ROOT',self.root),patch.object(ops,'KEY',self.key)]
        for p in self.patches:p.start()

    def tearDown(self):
        for p in self.patches:p.stop()
        self.temp.cleanup()

    def test_key_scope(self):
        for key in ['other/x','bi-isolated/../x','bi-isolated/x?acl','bi-isolated/x\\y']:
            with self.assertRaises(ValueError):ops.key_path(key)

    def test_verified_retry_is_idempotent_and_conflict_rejected(self):
        with patch.object(ops,'request',side_effect=[(b'',{}),(b'cipher',{})]) as request:
            first=ops.upload('bi-isolated/test.enc',b'cipher')
            self.assertEqual(first,ops.upload('bi-isolated/test.enc',b'cipher'))
            self.assertEqual(request.call_count,2)
            with self.assertRaises(ValueError):ops.upload('bi-isolated/test.enc',b'changed')

    def test_readback_mismatch_does_not_ack(self):
        with patch.object(ops,'request',side_effect=[(b'',{}),(b'tampered',{})]):
            with self.assertRaises(ValueError):ops.upload('bi-isolated/test.enc',b'cipher')
        self.assertFalse((self.root/'uploads.json').exists())

    def test_upload_failure_does_not_ack(self):
        with patch.object(ops,'request',side_effect=RuntimeError('OSS HTTP 403')):
            with self.assertRaises(RuntimeError):ops.upload('bi-isolated/test.enc',b'cipher')
        self.assertFalse((self.root/'uploads.json').exists())

    def test_budget_guard_precedes_network(self):
        (self.root/'uploads.json').write_text(json.dumps({'previous':{'bytes':5*1024**3}}))
        with patch.object(ops,'request') as request:
            with self.assertRaises(ValueError):ops.upload('bi-isolated/test.enc',b'cipher')
            request.assert_not_called()

    def test_authentication_rejects_tampering(self):
        with self.assertRaises(ValueError):ops.verify(b'cipher','0'*64)

    def test_remote_listing_pagination(self):
        pages=[(b'<ListBucketResult><IsTruncated>true</IsTruncated><NextMarker>a</NextMarker><Contents><Key>bi-isolated/wal/a.enc</Key></Contents></ListBucketResult>',{}),
               (b'<ListBucketResult><IsTruncated>false</IsTruncated><Contents><Key>bi-isolated/wal/b.enc</Key></Contents></ListBucketResult>',{})]
        with patch.object(ops,'request',side_effect=pages):
            self.assertEqual(ops.remote_keys('bi-isolated/wal/'),['bi-isolated/wal/a.enc','bi-isolated/wal/b.enc'])

    def test_remote_listing_rejects_outside_requested_prefix(self):
        with patch.object(ops,'request',return_value=(b'<ListBucketResult><Contents><Key>bi-isolated/other/a.enc</Key></Contents></ListBucketResult>',{})):
            with self.assertRaises(ValueError):ops.remote_keys('bi-isolated/wal/')

    def test_remote_listing_rejects_stuck_pagination(self):
        page=(b'<ListBucketResult><IsTruncated>true</IsTruncated><NextMarker>a</NextMarker></ListBucketResult>',{})
        with patch.object(ops,'request',return_value=page):
            with self.assertRaises(ValueError):ops.remote_keys('bi-isolated/wal/')


if __name__=='__main__':unittest.main()
