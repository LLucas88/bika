import importlib.util
import unittest
from datetime import datetime, timezone
from pathlib import Path

spec = importlib.util.spec_from_file_location('dispatch', str(Path(__file__).resolve().parents[1] / 'cloud_reauth_dispatch.py'))
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class DispatchTest(unittest.TestCase):
    def test_only_fresh_approved_new_event(self):
        marker = {'at': '2026-11-05T09:02:32.100Z', 'brand': '演示品牌丙', 'test_only': True}
        now = datetime(2026, 11, 5, 9, 30, tzinfo=timezone.utc)
        self.assertTrue(module.eligible(marker, {}, now))
        self.assertFalse(module.eligible(marker, {'at': marker['at']}, now))
        for change in [{'brand': 'other'}, {'test_only': False}, {'at': 'invalid'},
                       {'at': '2026-11-04T09:00:00.000Z'}, {'at': '2026-11-06T09:00:00.000Z'}]:
            self.assertFalse(module.eligible(dict(marker, **change), {}, now))
        self.assertFalse(module.eligible({}, {}, now))


if __name__ == '__main__':
    unittest.main()
