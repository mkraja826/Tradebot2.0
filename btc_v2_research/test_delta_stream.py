import unittest
import zlib
from btc_v2_research.delta_stream import DeltaBook

def message(action="snapshot",seq=10):
    return {"type":"ob_updates","sy":"BTCUSD","seq":seq,"ts":10,"action":action,
            "a":[["101.0","3"]],"b":[["99.0","2"]],
            "cs":zlib.crc32(b"101.0:3|99.0:2")}

class DeltaBookTests(unittest.TestCase):
    def test_raw_decimal_representation_and_increment(self):
        book=DeltaBook()
        self.assertTrue(book.apply(message())["checksum_verified"])
        row=message("update",11)
        row.update(b=[["99.0","5"]],cs=zlib.crc32(b"101.0:3|99.0:5"))
        self.assertEqual(book.apply(row)["last_update_changes"]["b"]["added_contracts"],3)
    def test_gap_and_corruption_require_snapshot(self):
        for row in (message("update",12),{**message("update",11),"cs":0}):
            book=DeltaBook()
            book.apply(message())
            with self.assertRaises(ValueError): book.apply(row)
            self.assertIsNone(book.sequence)
            with self.assertRaises(ValueError): book.apply(message("update",12))
