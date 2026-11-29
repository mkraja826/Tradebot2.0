import unittest
from btc_v2_research.book_state import BookState

def msg(kind="snapshot",uid=10,seq=20,b=None,a=None):
    return {"topic":"orderbook.50.BTCUSDT","type":kind,"data":{"s":"BTCUSDT","u":uid,"seq":seq,"b":b if b is not None else [["99","2"]],"a":a if a is not None else [["101","2"]]}}

class BookStateTests(unittest.TestCase):
    def test_snapshot(self):
        self.assertEqual(BookState().apply(msg())["mid"],100)
    def test_delta(self):
        book=BookState()
        book.apply(msg())
        result=book.apply(msg("delta",11,21,[["99","0"],["98","3"]],[]))
        self.assertEqual(result["mid"],99.5)
    def test_delta_without_snapshot(self):
        with self.assertRaises(ValueError):
            BookState().apply(msg("delta"))
    def test_regression_resets(self):
        book=BookState()
        book.apply(msg())
        with self.assertRaises(ValueError):
            book.apply(msg("delta",9,19))
        self.assertIsNone(book.update_id)
    def test_crossed_resets(self):
        book=BookState()
        book.apply(msg())
        with self.assertRaises(ValueError):
            book.apply(msg("delta",11,21,[["102","1"]],[]))
        self.assertIsNone(book.update_id)
