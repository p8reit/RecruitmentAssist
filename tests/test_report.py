import unittest
from recruitmentassist.report import registration, report

class ReportTests(unittest.TestCase):
    def test_registration(self):
        self.assertEqual(registration('[A](https://evewho.com/character/1) Registered [B](https://evewho.com/character/2)'), ((1,'A'),(2,'B')))
    def test_report(self):
        result = report('PI','A','discord',['A','B','B'],'Too new',['B','C'])
        self.assertIn('**Alts:**\nB',result)
        self.assertIn('Historical associations (not current ownership):**\nC',result)
    def test_bad_event(self):
        self.assertIsNone(registration('A Registered B'))
