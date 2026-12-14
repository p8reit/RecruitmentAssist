"""Discord ticket workflow. No applicant data is sent to external services."""
import logging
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


def destinations(guild, cfg):
    ticket = guild.get_channel(cfg.ticket_category_id)
    tracking = guild.get_channel(cfg.tracking_channel_id)
    archive = guild.get_channel(cfg.archive_category_id)
    roles = [guild.get_role(cfg.recruiter_role_id), guild.get_role(cfg.command_role_id)]
    if not isinstance(ticket, discord.CategoryChannel) or not isinstance(archive, discord.CategoryChannel) or not isinstance(tracking, discord.TextChannel):
        raise ValueError("Ticket, tracking or archive destination is missing.")
    if ticket.id == archive.id or any(r is None or r.is_default() for r in roles):
        raise ValueError("Invalid categories or staff roles.")
    # Allow only explicitly approved roles and the bot in the tracking parent.
    allowed = {r.id for r in roles} | {guild.me.id}
    if tracking.permissions_for(guild.default_role).view_channel:
        raise ValueError("Tracking parent must deny @everyone View Channel.")
    for target, overwrite in tracking.overwrites.items():
        if overwrite.view_channel is True and target.id not in allowed:
            raise ValueError("Tracking parent has an unexpected View Channel grant.")
    for role in guild.roles:
        if role.id not in allowed and not role.permissions.administrator and tracking.permissions_for(role).view_channel:
            raise ValueError("Tracking parent exposes a non-staff role.")
    for member in tracking.members:
        if member.id != guild.me.id and not member.guild_permissions.administrator and not any(r in member.roles for r in roles):
            raise ValueError("Tracking parent exposes a non-staff member.")
    p = tracking.permissions_for(guild.me)
    if not (p.view_channel and p.send_messages and p.create_public_threads and p.send_messages_in_threads and p.manage_threads):
        raise ValueError("Bot lacks tracking thread permissions.")
    if not all(tracking.permissions_for(r).view_channel and tracking.permissions_for(r).send_messages_in_threads for r in roles):
        raise ValueError("Staff roles need tracking access and thread messaging.")
    if not all(c.permissions_for(guild.me).manage_channels for c in (ticket, archive)):
        raise ValueError("Bot needs Manage Channels in ticket and archive categories.")
    return ticket, tracking, archive, roles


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
                        tracking: discord.TextChannel, archive: discord.CategoryChannel,
                        recruiter: discord.Role, command: discord.Role, form_id: int,
                        application_url: str, dossier_url_template: str):
        await ctx.defer(ephemeral=True)
        if not await staff(ctx, True):
            return await ctx.followup.send("Command authorization required.", ephemeral=True)
        from recruitmentassist.models import RecruitmentConfiguration
        from aa_recruitment.models import ApplicationForm
        try:
            store.validate_urls(application_url, dossier_url_template)
            if not await db(ApplicationForm.objects.filter(pk=form_id).exists)():
                raise ValueError("Application form not found.")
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
        category, tracking, _, roles = destinations(guild, cfg)
        if member.guild_permissions.administrator or any(r in member.roles for r in roles):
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
        channel = await guild.create_text_channel(f"application-{case.pk}", category=category, overwrites=overwrites, topic=f"Ticket Owner: <@{member.id}> | Recruitment case {case.pk}")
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
            await channel.edit(category=archive, overwrites=overwrites, sync_permissions=False)
            await thread.edit(archived=True, locked=True)
            from django.utils import timezone
            await db(store.update_case)(case.pk, active_key=None, closed_at=timezone.now())
            await ctx.followup.send("Ticket archived; AA Recruitment decision unchanged.", ephemeral=True)
        except ValueError as exc:
            await ctx.followup.send(str(exc), ephemeral=True)


def setup(bot):
    bot.add_cog(WorkflowCog(bot))
