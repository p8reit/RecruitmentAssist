import unittest
from recruitmentassist.identity import unique_owner

class HistoricalOwnerTests(unittest.TestCase):
    def test_no_owner(self):
        self.assertIsNone(unique_owner([]))
    def test_duplicate_records(self):
        self.assertEqual(unique_owner([42,42]),42)
    def test_multiple_owners(self):
        with self.assertRaises(ValueError):
            unique_owner([42,43])
