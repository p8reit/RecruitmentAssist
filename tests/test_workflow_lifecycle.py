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
            from recruitmentassist.cogs.workflow import WorkflowCog

            bot = Mock()
            cog = WorkflowCog(bot)
            assert cog.panel is None
            bot.add_view.assert_not_called()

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

            asyncio.run(ready())
        """)
        result = subprocess.run(
            [sys.executable, "-c", script],
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
