import unittest
from types import SimpleNamespace as NS
from recruitmentassist.acceptance import acceptance_text, can_post


class AcceptanceTests(unittest.TestCase):
    def test_preserves_markdown(self):
        text = "**Welcome**\nhttps://example.org/\n"
        self.assertEqual(acceptance_text(text), text)

    def test_empty_and_oversize(self):
        for text in ("  ", "x" * 2001, "😀" * 1001):
            with self.assertRaises(ValueError):
                acceptance_text(text)
        self.assertEqual(acceptance_text("x" * 2000), "x" * 2000)

    def test_permissions_and_guild(self):
        channel = NS(guild=NS(id=1), permissions_for=lambda member: member)
        allowed = NS(view_channel=True, send_messages=True)
        denied = NS(view_channel=True, send_messages=False)
        self.assertTrue(can_post(channel, allowed, allowed, 1))
        self.assertFalse(can_post(channel, denied, allowed, 1))
        self.assertFalse(can_post(channel, allowed, denied, 1))
        self.assertFalse(can_post(channel, allowed, allowed, 2))
