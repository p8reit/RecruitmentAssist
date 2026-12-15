import unittest
from unittest.mock import patch
import sys
from types import SimpleNamespace

from recruitmentassist.workflow import active_key, validate_urls


class WorkflowTests(unittest.TestCase):
    def test_active_key_is_scoped_to_guild_and_member(self):
        self.assertEqual(active_key(1, 2), "1:2")
        self.assertNotEqual(active_key(1, 2), active_key(2, 1))

    def test_urls(self):
        settings = SimpleNamespace(RECRUITMENT_AUTH_ORIGIN="https://auth.example.org")
        with patch.dict(sys.modules, {"django.conf": SimpleNamespace(settings=settings)}):
            validate_urls("https://auth.example.org/apply/", "https://auth.example.org/recruiter/{id}/")
            for bad in ("https://evil.example.org/{id}", "http://auth.example.org/{id}",
                        "https://auth.example.org/no-id", "https://auth.example.org/{id}/{id}",
                        "https://auth.example.org/{id}/{other}"):
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    validate_urls("https://auth.example.org/apply/", bad)
            with self.assertRaises(ValueError):
                validate_urls("https://evil.example.org/apply/", "https://auth.example.org/{id}")


if __name__ == "__main__":
    unittest.main()
