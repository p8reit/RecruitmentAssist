"""Exercise AuthBot's synchronous extension loading and async view lifecycle."""
import importlib.util
import subprocess
import sys
import textwrap
import unittest


@unittest.skipUnless(
    all(importlib.util.find_spec(name) for name in ("discord", "django", "asgiref")),
    "Requires the AuthBot runtime dependencies",
)
class WorkflowLifecycleTests(unittest.TestCase):
    def test_synchronous_cog_initialization_and_async_panel(self):
        # Use an isolated process so minimal Django settings do not affect other tests.
        script = textwrap.dedent("""
            import asyncio
            from unittest.mock import Mock
            from django.conf import settings
            settings.configure(DISCORD_GUILD_ID=123)
            import discord
            from recruitmentassist.cogs.workflow import WorkflowCog, transcript_bytes, private_channel, applicant_allowed, ticket_name

            from types import SimpleNamespace
            role = object()
            member = SimpleNamespace(guild_permissions=SimpleNamespace(administrator=False), roles=[role])
            assert not applicant_allowed(member, [role])
            assert applicant_allowed(member, [])
            member.guild_permissions.administrator = True
            assert not applicant_allowed(member, [])
            settings.RECRUITMENT_ALLOW_STAFF_TEST_APPLICATIONS = True
            assert applicant_allowed(member, [role])
            settings.RECRUITMENT_ALLOW_STAFF_TEST_APPLICATIONS = False
            assert not applicant_allowed(member, [role])

            assert ticket_name("Twiggs McGee", 12) == "twiggs-mcgee-app-12"
            assert ticket_name("Captain__Steve!", 13) == "captain-steve-app-13"
            assert ticket_name("!!!", 14) == "player-app-14"
            assert ticket_name("ＡＢＣ", 15) == "abc-app-15"
            long_name = ticket_name("a" * 200, 123)
            assert len(long_name) == 100 and long_name.endswith("-app-123")

            bot = Mock()
            cog = WorkflowCog(bot)
            assert cog.panel is None
            bot.add_view.assert_not_called()
            group = next(c for c in cog.get_commands() if c.name == "recruitment-ticket")
            options = group.to_dict()["options"]
            setup = next(c for c in options if c["name"] == "setup")
            archive = next(o for o in setup["options"] if o["name"] == "archive")
            assert set(archive["channel_types"]) == {0, 4}, archive
            assert any(c["name"] == "diagnose" for c in options)

            async def ready():
                await cog.on_ready()
                panel = cog.panel
                assert panel is not None
                assert panel.is_persistent()
                assert panel.children[0].custom_id == "recruitmentassist:apply:v1"
                await cog.on_ready()
                assert cog.ensure_panel() is panel
                bot.add_view.assert_called_once_with(panel)
                cog.cog_unload()
                assert cog.panel is None
                from datetime import datetime, timezone
                from types import SimpleNamespace
                import json
                msg = SimpleNamespace(id=1, author=SimpleNamespace(id=2),
                    created_at=datetime.now(timezone.utc), edited_at=None,
                    content="test message", attachments=[], components=[], embeds=[],
                    type=discord.MessageType.default)
                async def history(**kwargs):
                    yield msg
                channel = SimpleNamespace(id=3, history=history)
                data, retained = await transcript_bytes(channel, 4, 8192)
                assert json.loads(data)["messages"][0]["content"] == "test message"
                assert not retained
                msg.attachments = [SimpleNamespace(filename="test.png", url="https://example.invalid/file", size=12)]
                data, retained = await transcript_bytes(channel, 4, 8192)
                assert retained
                try:
                    await transcript_bytes(channel, 4, 100)
                except ValueError:
                    pass
                else:
                    raise AssertionError("Oversized transcript accepted")

            asyncio.run(ready())
        """)
        result = subprocess.run(
            [sys.executable, "-c", script],
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
