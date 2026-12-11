import unittest
from recruitmentassist.ticket import choose_applicant, owner_ids, main_names

class TicketTests(unittest.TestCase):
    def test_unique_departed_author(self):
        self.assertEqual(choose_applicant({42}, set(), set())[0], 42)
    def test_owner_metadata(self):
        self.assertEqual(owner_ids("Ticket owner: <@!42>"), {42})
        self.assertEqual(choose_applicant({42, 43}, set(), {42})[0], 42)
    def test_ambiguity(self):
        self.assertIsNone(choose_applicant({42,43}, set(), set())[0])
        self.assertIsNone(choose_applicant({42}, set(), {42,43})[0])
    def test_explicit(self):
        self.assertEqual(choose_applicant({42,43}, set(), set(), 43)[0], 43)
        with self.assertRaises(ValueError):
            choose_applicant({42}, set(), set(), 99)
    def test_main_labels(self):
        self.assertEqual(main_names(["**Main:** Isakai Yaken", "Main: isakai yaken"]), ["isakai yaken"])
        self.assertEqual(main_names(["I know Isakai Yaken"]), [])
