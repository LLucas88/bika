import tempfile
import unittest
from pathlib import Path

from order import fingerprint, read_order, check_confirmation, ORDER_SHA


class OrderTest(unittest.TestCase):
    def test_reject_edited_order(self):
        with tempfile.TemporaryDirectory() as folder:
            order = Path(folder, "order.json")
            order.write_bytes(b'{"account":"primary"}')
            with self.assertRaises(ValueError):
                read_order(order)

    def test_fresh_owner_required(self):
        check_confirmation(ORDER_SHA, 'platform_owner', True, 100, 120)
        for args in [(ORDER_SHA,'platform_owner',False,100,120),
                     (ORDER_SHA,'platform_owner',True,100,401),
                     (ORDER_SHA,'platform_owner',True,101,100),
                     (ORDER_SHA,'platform_owner',True,None,120),
                     (ORDER_SHA,'data_integrator',True,100,120),
                     ('other','platform_owner',True,100,120)]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                check_confirmation(*args)

    def test_file_digest(self):
        with tempfile.TemporaryDirectory() as folder:
            f = Path(folder,'snapshot')
            f.write_bytes(b'abc')
            self.assertEqual(fingerprint(f), 'ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad')
