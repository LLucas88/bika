import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cloud_ingestion_status import snapshot


class ReceiptScopeTest(unittest.TestCase):
    def test_only_approved_feed_and_isolated_receipt_metadata(self):
        db = sqlite3.connect(':memory:')
        db.execute('CREATE TABLE uploads(captured_at TEXT,status TEXT,batch_id TEXT,feed TEXT,test_only INT,private_data TEXT)')
        for row in [('2026-11-01', 'succeeded', 'allowed-old', 'quark_all_v1', 1, 'never-expose'),
                    ('2026-11-02', 'pending', 'allowed-new', 'quark_all_v1', 1, 'never-expose'),
                    ('2026-11-03', 'succeeded', 'other-feed', 'other', 1, 'never-expose'),
                    ('2026-11-04', 'succeeded', 'formal', 'quark_all_v1', 0, 'never-expose')]:
            db.execute('INSERT INTO uploads VALUES (?,?,?,?,?,?)', row)
        data = snapshot(db)
        self.assertEqual(data['latest']['batch_id'], 'allowed-new')
        self.assertEqual(data['last_success']['batch_id'], 'allowed-old')
        self.assertNotIn('never-expose', str(data))
        self.assertTrue(data['queue_available'])
        db.close()


if __name__ == '__main__':
    unittest.main()
