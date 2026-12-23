import unittest
from clean_gold.pagination import collect_pages


class PaginationTests(unittest.TestCase):

    def test_empty(self):
        self.assertEqual(collect_pages(
            lambda after: {"result": [], "meta": {}}
        ), [])

    def test_multiple_pages(self):
        pages = {
            None: {"result": [1, 2],
                   "meta": {"after": "next"}},
            "next": {"result": [3], "meta": {}}
        }
        self.assertEqual(
            collect_pages(lambda after: pages[after]),
            [1, 2, 3]
        )

    def test_repeated_cursor(self):
        with self.assertRaises(ValueError):
            collect_pages(lambda after: {
                "result": [1],
                "meta": {"after": "same"}
            })

    def test_invalid_response(self):
        with self.assertRaises(ValueError):
            collect_pages(lambda after: None)

    def test_page_limit(self):
        with self.assertRaises(ValueError):
            collect_pages(lambda after: {
                "result": [1],
                "meta": {"after": "next"}
            }, max_pages=1)


if __name__ == "__main__":
    unittest.main()
