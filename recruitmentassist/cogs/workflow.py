"""Discord ticket workflow. No applicant data is sent to external services."""
import logging
import re
import unicodedata
import io
import json
import discord
from discord.ext import commands
from asgiref.sync import sync_to_async
from django.conf import settings
from recruitmentassist import workflow as store
from recruitmentassist.identity import authorized

log = logging.getLogger(__name__)
db = sync_to_async
MENTIONS = discord.AllowedMentions.none()


async def staff(ctx, admin=False):
    if not ctx.guild or ctx.guild.id != int(settings.DISCORD_GUILD_ID):
        return False
    if await db(authorized)(ctx.author.id, True):
        return True
    return not admin and await db(authorized)(ctx.author.id)


def private_channel(guild, channel, roles):
    # A managed bot-specific role is safe; shared bot roles are not.
    allowed = {r.id for r in roles} | {guild.me.id}
    allowed.update(r.id for r in guild.me.roles if r.is_bot_managed()
                   and getattr(r.tags, "bot_id", None) == guild.me.id
                   and all(m.id == guild.me.id for m in r.members))
    if channel.permissions_for(guild.default_role).view_channel:
        raise ValueError(f"#{channel.name}: deny @everyone View Channel.")
    for target, overwrite in channel.overwrites.items():
        if overwrite.view_channel is True and target.id not in allowed:
            raise ValueError(f"#{channel.name}: unexpected View Channel grant for {target.name} (ID {target.id}).")
    for role in guild.roles:
        if role.id not in allowed and not role.permissions.administrator and channel.permissions_for(role).view_channel:
            raise ValueError(f"#{channel.name}: exposes non-staff role {role.name} (ID {role.id}).")
    for member in channel.members:
        if member.id != guild.me.id and not member.guild_permissions.administrator and not any(r in member.roles for r in roles):
            raise ValueError(f"#{channel.name}: exposes non-staff member ID {member.id}.")
    if not all(channel.permissions_for(r).view_channel for r in roles):
        raise ValueError(f"#{channel.name}: both staff roles need View Channel.")


def destinations(guild, cfg):
    ticket = guild.get_channel(cfg.ticket_category_id)
    tracking = guild.get_channel(cfg.tracking_channel_id)
    archive = guild.get_channel(cfg.archive_category_id)
    roles = [guild.get_role(cfg.recruiter_role_id), guild.get_role(cfg.command_role_id)]
    if not isinstance(ticket, discord.CategoryChannel):
        raise ValueError("Active ticket destination must be a category.")
    panel = guild.get_channel(cfg.panel_channel_id)
    if not isinstance(panel, discord.TextChannel):
        raise ValueError("Panel destination must be a text channel.")
    if not isinstance(tracking, discord.TextChannel):
        raise ValueError("Tracking destination must be a text channel.")
    if not isinstance(archive, (discord.CategoryChannel, discord.TextChannel)):
        raise ValueError("Archive must be a category or private transcript text channel.")
    if any(r is None or r.is_default() for r in roles):
        raise ValueError("Recruiter and Command roles must exist and cannot be @everyone.")
    if ticket.id == archive.id:
        raise ValueError("Active and archive categories must be different; alternatively select a transcript text channel.")
    if tracking.id == archive.id or cfg.panel_channel_id in (tracking.id, archive.id):
        raise ValueError("Panel, tracking and transcript channels must be distinct.")
    p = panel.permissions_for(guild.me)
    if not (p.view_channel and p.send_messages and p.embed_links):
        raise ValueError(f"#{panel.name}: bot needs View Channel, Send Messages and Embed Links.")
    private_channel(guild, tracking, roles)
    p = tracking.permissions_for(guild.me)
    if not (p.view_channel and p.send_messages and p.create_public_threads and p.send_messages_in_threads and p.manage_threads and p.read_message_history):
        raise ValueError(f"#{tracking.name}: bot lacks tracking thread or history permissions.")
    if not all(tracking.permissions_for(r).send_messages_in_threads for r in roles):
        raise ValueError(f"#{tracking.name}: staff need Send Messages in Threads.")
    if not ticket.permissions_for(guild.me).manage_channels:
        raise ValueError("Bot needs Manage Channels in the active category.")
    if isinstance(archive, discord.CategoryChannel):
        if not archive.permissions_for(guild.me).manage_channels:
            raise ValueError("Bot needs Manage Channels in archive category.")
    else:
        private_channel(guild, archive, roles)
        p = archive.permissions_for(guild.me)
        if not (p.view_channel and p.send_messages and p.attach_files and p.read_message_history):
            raise ValueError(f"#{archive.name}: bot needs View Channel, Send Messages, Attach Files and Read Message History.")
    return ticket, tracking, archive, roles


def ticket_name(display_name, case_id):
    suffix = f"-app-{case_id}"
    normalized = unicodedata.normalize("NFKC", display_name).lower()
    name = re.sub(r"[^\w-]+", "-", normalized)
    name = re.sub(r"[-_]+", "-", name).strip("-")
    # Keep Discord's 100-character channel limit and the unique case suffix.
    name = name[:100 - len(suffix)].rstrip("-") or "player"
    return name + suffix


def applicant_allowed(member, roles):
    if getattr(settings, "RECRUITMENT_ALLOW_STAFF_TEST_APPLICATIONS", False) is True:
        return True
    return not (member.guild_permissions.administrator or any(r in member.roles for r in roles))


async def transcript_bytes(channel, case_id, byte_limit):
    # Bound memory and fail closed rather than truncate a conversation.
    rows = []
    has_attachments = False
    used = 0
    limit = min(byte_limit, 8 * 1024 * 1024)
    async for message in channel.history(limit=None, oldest_first=True):
        row = {
            "id": message.id, "author_id": message.author.id,
            "author": str(message.author), "created_at": message.created_at.isoformat(),
            "edited_at": message.edited_at.isoformat() if message.edited_at else None,
            "content": message.content,
            "attachments": [{"filename": a.filename, "url": a.url, "size": a.size} for a in message.attachments],
            "components": [c.to_dict() for c in message.components],
            "embeds": [e.to_dict() for e in message.embeds],
        }
        has_attachments = has_attachments or bool(message.attachments or getattr(message, "stickers", None) or getattr(message, "poll", None) or message.type != discord.MessageType.default and message.type != discord.MessageType.reply)
        encoded = json.dumps(row, ensure_ascii=False).encode("utf-8")
        used += len(encoded) + 2
        if used > limit - 512:
            raise ValueError("Transcript exceeds safe upload size; original ticket retained.")
        rows.append(row)
    data = json.dumps({"case_id": case_id, "channel_id": channel.id, "messages": rows},
                      ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(data) > limit:
        raise ValueError("Transcript exceeds safe upload size; original ticket retained.")
    return data, has_attachments


class ApplicationPanel(discord.ui.View):
    def __init__(self, cog):
        super().__init__(timeout=None)
        self.cog = cog

    @discord.ui.button(label="Open Application", style=discord.ButtonStyle.success, custom_id="recruitmentassist:apply:v1")
    async def apply(self, button, interaction):
        await interaction.response.defer(ephemeral=True)
        try:
            await self.cog.open_case(interaction)
        except ValueError as exc:
            await interaction.followup.send(str(exc), ephemeral=True)
        except Exception:
            log.exception("Recruitment ticket creation failed")
            await interaction.followup.send("Ticket creation incomplete. Contact recruitment; do not create another ticket.", ephemeral=True)


class WorkflowCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        # AuthBot loads extensions synchronously before its event loop starts.
        self.panel = None
        self.closing = set()

    def ensure_panel(self):
        if self.panel is None:
            panel = ApplicationPanel(self)
            self.bot.add_view(panel)
            self.panel = panel
        return self.panel

    @commands.Cog.listener()
    async def on_ready(self):
        # Register persistent component callbacks once, including after restart.
        self.ensure_panel()

    def cog_unload(self):
        if self.panel is not None:
            self.panel.stop()
            self.panel = None

    tickets = discord.SlashCommandGroup("recruitment-ticket", "Recruitment ticket workflow", guild_ids=[int(settings.DISCORD_GUILD_ID)])

    @tickets.command(name="setup", description="Configure recruitment tickets (Command)")
    async def configure(self, ctx, panel: discord.TextChannel, category: discord.CategoryChannel,
                        tracking: discord.TextChannel, archive: discord.Option(discord.SlashCommandOptionType.channel, channel_types=[discord.ChannelType.category, discord.ChannelType.text]),
                        recruiter: discord.Role, command: discord.Role, form_id: int,
                        application_url: str, dossier_url_template: str):
        await ctx.defer(ephemeral=True)
        if not await staff(ctx, True):
            return await ctx.followup.send("Command authorization required.", ephemeral=True)
        from recruitmentassist.models import RecruitmentConfiguration
        try:
            store.validate_urls(application_url, dossier_url_template)
            await db(store.validate_routes)(form_id, application_url, dossier_url_template)
            values = dict(panel_channel_id=panel.id, ticket_category_id=category.id,
                          tracking_channel_id=tracking.id, archive_category_id=archive.id,
                          recruiter_role_id=recruiter.id, command_role_id=command.id,
                          application_form_id=form_id, application_url=application_url,
                          dossier_url_template=dossier_url_template, enabled=False, panel_message_id=None)
            destinations(ctx.guild, RecruitmentConfiguration(guild_id=ctx.guild.id, **values))
            from recruitmentassist.models import RecruitmentCase
            if await db(RecruitmentCase.objects.filter(guild_id=ctx.guild.id, closed_at__isnull=True).exists)():
                raise ValueError("Close active cases before reconfiguring.")
            await db(RecruitmentConfiguration.objects.update_or_create)(guild_id=ctx.guild.id, defaults=values)
            await ctx.followup.send("Saved; publish the panel to enable applications.", ephemeral=True)
        except ValueError as exc:
            await ctx.followup.send(str(exc), ephemeral=True)

    @tickets.command(name="diagnose", description="Inspect saved configuration and permissions (Command)")
    async def diagnose(self, ctx):
        await ctx.defer(ephemeral=True)
        if not await staff(ctx, True):
            return await ctx.followup.send("Command authorization required.", ephemeral=True)
        cfg = await db(store.config)(ctx.guild.id)
        if not cfg:
            return await ctx.followup.send("No saved configuration. Run setup first.", ephemeral=True)
        report = [
            f"Enabled: {cfg.enabled} | Form: {cfg.application_form_id}",
            f"Staff test applications: {getattr(settings, 'RECRUITMENT_ALLOW_STAFF_TEST_APPLICATIONS', False) is True}",
            f"Panel: <#{cfg.panel_channel_id}> | Active: <#{cfg.ticket_category_id}>",
            f"Tracking: <#{cfg.tracking_channel_id}> | Archive: <#{cfg.archive_category_id}>",
            f"Recruiter: <@&{cfg.recruiter_role_id}> | Command: <@&{cfg.command_role_id}>",
            f"Application: {cfg.application_url}",
            f"Dossier: {cfg.dossier_url_template}",
        ]
        try:
            destinations(ctx.guild, cfg)
            await db(store.validate_routes)(cfg.application_form_id, cfg.application_url, cfg.dossier_url_template)
            report.append("Destination permissions and Auth routes: PASS")
        except ValueError as exc:
            report.append(str(exc))
        await ctx.followup.send("\n".join(report)[:1900], ephemeral=True, allowed_mentions=MENTIONS)

    @tickets.command(name="panel", description="Publish permanent application panel (Command)")
    async def publish(self, ctx):
        await ctx.defer(ephemeral=True)
        if not await staff(ctx, True):
            return await ctx.followup.send("Command authorization required.", ephemeral=True)
        cfg = await db(store.config)(ctx.guild.id)
        if not cfg:
            return await ctx.followup.send("Run setup first.", ephemeral=True)
        try:
            destinations(ctx.guild, cfg)
            channel = ctx.guild.get_channel(cfg.panel_channel_id)
            if not isinstance(channel, discord.TextChannel):
                raise ValueError("Panel channel missing.")
            message = await channel.send(embed=discord.Embed(title="Join Aegis Victorium", description="Open a private application ticket to speak with recruitment and complete your Alliance Auth application."), view=self.ensure_panel(), allowed_mentions=MENTIONS)
            from recruitmentassist.models import RecruitmentConfiguration
            await db(RecruitmentConfiguration.objects.filter(pk=cfg.pk).update)(panel_message_id=message.id, enabled=True)
            await ctx.followup.send("Application panel published.", ephemeral=True)
        except ValueError as exc:
            await ctx.followup.send(str(exc), ephemeral=True)

    @tickets.command(name="disable", description="Disable new applications (Command)")
    async def disable(self, ctx):
        if not await staff(ctx, True):
            return await ctx.respond("Command authorization required.", ephemeral=True)
        from recruitmentassist.models import RecruitmentConfiguration
        await db(RecruitmentConfiguration.objects.filter(guild_id=ctx.guild.id).update)(enabled=False)
        await ctx.respond("New applications disabled; existing tickets remain.", ephemeral=True)

    async def open_case(self, interaction):
        guild = interaction.guild
        member = interaction.user
        if not guild or guild.id != int(settings.DISCORD_GUILD_ID) or not isinstance(member, discord.Member) or member.bot:
            raise ValueError("Application unavailable here.")
        cfg = await db(store.config)(guild.id)
        if not cfg or not cfg.enabled or interaction.channel_id != cfg.panel_channel_id or interaction.message.id != cfg.panel_message_id:
            raise ValueError("This application panel is no longer active.")
        try:
            category, tracking, _, roles = destinations(guild, cfg)
        except ValueError:
            log.warning("Recruitment destinations failed validation in guild %s", guild.id)
            raise ValueError("Application temporarily unavailable. Contact recruitment.") from None
        if not applicant_allowed(member, roles):
            raise ValueError("Staff cannot open applicant tickets from this panel.")
        case, created = await db(store.reserve)(guild.id, member.id)
        if not created:
            existing = guild.get_channel(case.ticket_channel_id) if case.ticket_channel_id else None
            text = f"Your existing ticket: {existing.mention}" if existing and existing.permissions_for(member).view_channel else "An application is already reserved. Contact recruitment."
            return await interaction.followup.send(text, ephemeral=True)
        # Persist each resource as soon as Discord returns it. Failed reservations
        # are retained so a retry cannot create duplicate or orphaned channels.
        overwrites = {guild.default_role: discord.PermissionOverwrite(view_channel=False),
                      guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True, manage_channels=True),
                      member: discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True, create_public_threads=False, create_private_threads=False)}
        for role in roles:
            overwrites[role] = discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True)
        channel = await guild.create_text_channel(ticket_name(member.display_name, case.pk), category=category, overwrites=overwrites, topic=f"Ticket Owner: <@{member.id}> | Recruitment case {case.pk}")
        await db(store.update_case)(case.pk, ticket_channel_id=channel.id)
        thread = await tracking.create_thread(name=f"tracking-{case.pk}", type=discord.ChannelType.public_thread, auto_archive_duration=1440)
        await db(store.update_case)(case.pk, tracking_thread_id=thread.id)
        view = discord.ui.View()
        view.add_item(discord.ui.Button(label="Complete Auth application", url=cfg.application_url))
        msg = await channel.send(embed=discord.Embed(title=f"Application #{case.pk}", description="Register on Auth, link Discord, register your characters and complete the application form. Recruitment will assist you here."), view=view, allowed_mentions=MENTIONS)
        await db(store.update_case)(case.pk, ticket_message_id=msg.id)
        msg = await thread.send(f"Case #{case.pk} | Applicant ID: {member.id} | Ticket: {channel.mention}\nAwaiting Auth application. Use /recruitment-ticket link.", allowed_mentions=MENTIONS)
        await db(store.update_case)(case.pk, tracking_message_id=msg.id)
        await interaction.followup.send(f"Your application ticket: {channel.mention}", ephemeral=True)

    @tickets.command(name="link", description="Link a verified AA Recruitment application")
    async def link(self, ctx, application_id: int):
        await ctx.defer(ephemeral=True)
        if not await staff(ctx):
            return await ctx.followup.send("Recruiter authorization required.", ephemeral=True)
        cfg = await db(store.config)(ctx.guild.id)
        case = await db(store.case_for_channel)(ctx.guild.id, ctx.channel.id)
        if not cfg or not case:
            return await ctx.followup.send("Run in a configured open ticket or tracking thread.", ephemeral=True)
        try:
            destinations(ctx.guild, cfg)
            await db(store.link_application)(case.pk, application_id, cfg.application_form_id)
            await self.refresh_case(ctx, cfg, case)
        except ValueError as exc:
            await ctx.followup.send(str(exc), ephemeral=True)

    async def refresh_case(self, ctx, cfg, case):
        _, tracking, _, _ = destinations(ctx.guild, cfg)
        thread = await self.bot.fetch_channel(case.tracking_thread_id)
        if not isinstance(thread, discord.Thread) or thread.parent_id != tracking.id:
            raise ValueError("Tracking thread is missing or has moved.")
        status = await db(store.application_status)(case.pk)
        from recruitmentassist.models import RecruitmentCase
        current = await db(RecruitmentCase.objects.get)(pk=case.pk)
        message = await thread.fetch_message(case.tracking_message_id)
        view = discord.ui.View()
        if current.application_id:
            store.validate_urls(cfg.application_url, cfg.dossier_url_template)
            view.add_item(discord.ui.Button(label="Open AA Dossier", url=cfg.dossier_url_template.replace("{id}", str(current.application_id))))
        await message.edit(content=f"Case #{case.pk} | Ticket: <#{case.ticket_channel_id}>\n{status}", view=view, allowed_mentions=MENTIONS)
        await ctx.followup.send("Private tracking status updated.", ephemeral=True)

    @tickets.command(name="refresh", description="Refresh private application status")
    async def refresh(self, ctx):
        await ctx.defer(ephemeral=True)
        if not await staff(ctx):
            return await ctx.followup.send("Recruiter authorization required.", ephemeral=True)
        cfg = await db(store.config)(ctx.guild.id)
        case = await db(store.case_for_channel)(ctx.guild.id, ctx.channel.id)
        if not cfg or not case:
            return await ctx.followup.send("No active case here.", ephemeral=True)
        try:
            await self.refresh_case(ctx, cfg, case)
        except ValueError as exc:
            await ctx.followup.send(str(exc), ephemeral=True)

    @tickets.command(name="close", description="Archive ticket without changing Auth decision")
    async def close(self, ctx):
        await ctx.defer(ephemeral=True)
        if not await staff(ctx):
            return await ctx.followup.send("Recruiter authorization required.", ephemeral=True)
        cfg = await db(store.config)(ctx.guild.id)
        case = await db(store.case_for_channel)(ctx.guild.id, ctx.channel.id)
        if not cfg or not case:
            return await ctx.followup.send("No active case here.", ephemeral=True)
        if case.pk in self.closing:
            return await ctx.followup.send("Case closure is already in progress.", ephemeral=True)
        self.closing.add(case.pk)
        try:
            _, tracking, archive, roles = destinations(ctx.guild, cfg)
            channel = await self.bot.fetch_channel(case.ticket_channel_id)
            thread = await self.bot.fetch_channel(case.tracking_thread_id)
            if not isinstance(channel, discord.TextChannel) or channel.guild.id != ctx.guild.id or not isinstance(thread, discord.Thread) or thread.parent_id != tracking.id:
                raise ValueError("Case destinations invalid.")
            overwrites = {ctx.guild.default_role: discord.PermissionOverwrite(view_channel=False),
                          ctx.guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True, manage_channels=True, read_message_history=True)}
            for role in roles:
                overwrites[role] = discord.PermissionOverwrite(view_channel=True, send_messages=False, read_message_history=True)
            if isinstance(archive, discord.CategoryChannel):
                await channel.edit(category=archive, overwrites=overwrites, sync_permissions=False)
            else:
                if ctx.channel.id != thread.id:
                    raise ValueError("Run close from the private tracking thread for transcript archival.")
                # Freeze applicant access before reading history. Any failure leaves
                # the source intact for staff to reconcile; never delete on failure.
                await channel.edit(overwrites=overwrites)
                channel = await self.bot.fetch_channel(channel.id)
                private_channel(ctx.guild, channel, roles)
                p = channel.permissions_for(ctx.guild.me)
                if not (p.view_channel and p.read_message_history and p.manage_channels):
                    raise ValueError("Bot lacks source history or management permissions; original ticket retained.")
                if not self.bot.intents.message_content:
                    raise ValueError("Message Content intent required for complete transcripts.")
                data, has_attachments = await transcript_bytes(channel, case.pk, ctx.guild.filesize_limit)
                archive = await self.bot.fetch_channel(archive.id)
                private_channel(ctx.guild, archive, roles)
                message = await archive.send(
                    f"Recruitment case #{case.pk} | Applicant ID: {case.applicant_discord_id}",
                    file=discord.File(io.BytesIO(data), filename=f"recruitment-{case.pk}.json"),
                    allowed_mentions=MENTIONS,
                )
                saved = await archive.fetch_message(message.id)
                if not saved.attachments or await saved.attachments[0].read() != data:
                    raise ValueError("Transcript verification failed; original ticket retained.")
                await db(store.update_case)(case.pk, transcript_message_id=saved.id)
            await thread.edit(archived=True, locked=True)
            if isinstance(archive, discord.TextChannel):
                # Mark closed before deletion: failure leaves a private source,
                # never a dangling active reservation after successful deletion.
                from django.utils import timezone
                await db(store.update_case)(case.pk, active_key=None, closed_at=timezone.now())
                if not getattr(settings, "RECRUITMENT_DELETE_VERIFIED_TICKETS", False):
                    return await ctx.followup.send("Transcript verified and case closed. Private source retained (automatic deletion is disabled).", ephemeral=True)
                if has_attachments or channel.threads or any([t async for t in channel.archived_threads(limit=1)]):
                    return await ctx.followup.send("Transcript verified and case closed. Source retained privately because attachments, special messages or threads require preservation.", ephemeral=True)
                # Verify no message changed between the snapshot and closure.
                current_data, current_attachments = await transcript_bytes(channel, case.pk, ctx.guild.filesize_limit)
                if current_data != data or current_attachments:
                    return await ctx.followup.send("Transcript verified and case closed, but source changed during archival. Source retained for manual review.", ephemeral=True)
                try:
                    await channel.delete(reason=f"Verified recruitment transcript case {case.pk}")
                except discord.HTTPException:
                    log.exception("Archived ticket deletion failed for case %s", case.pk)
                    return await ctx.followup.send("Transcript verified and case closed; source channel remains private and requires manual deletion.", ephemeral=True)
            else:
                from django.utils import timezone
                await db(store.update_case)(case.pk, active_key=None, closed_at=timezone.now())
            await ctx.followup.send("Ticket archived; AA Recruitment decision unchanged.", ephemeral=True)
        except ValueError as exc:
            await ctx.followup.send(str(exc), ephemeral=True)
        except Exception:
            log.exception("Recruitment closure failed for case %s", case.pk)
            await ctx.followup.send("Closure incomplete. Check the private source and archive before retrying.", ephemeral=True)
        finally:
            self.closing.discard(case.pk)


def setup(bot):
    bot.add_cog(WorkflowCog(bot))
