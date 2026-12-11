import logging
from pathlib import Path
from datetime import timedelta
from io import BytesIO
import re
import discord
from discord.ext import commands
from asgiref.sync import sync_to_async
from django.conf import settings
from recruitmentassist.identity import lookup, lookup_main, authorized
from recruitmentassist.report import report, registration
from recruitmentassist.acceptance import acceptance_text, can_post
from recruitmentassist.ticket import choose_applicant, owner_ids, main_names

logger = logging.getLogger(__name__)


def readable(channel, member):
    if not channel or not isinstance(channel, discord.TextChannel):
        return False
    p = channel.permissions_for(member)
    return p.view_channel and p.read_message_history


async def permitted(ctx, admin=False):
    return bool(ctx.guild and str(ctx.guild.id) == str(settings.DISCORD_GUILD_ID) and await sync_to_async(authorized)(ctx.author.id, admin))


async def reply(ctx, text):
    await ctx.followup.send(text[:1900], ephemeral=True, allowed_mentions=discord.AllowedMentions.none())


async def copyable(ctx, text):
    fence = chr(96) * 3
    if len(text) <= 1850 and fence not in text:
        await reply(ctx, fence + '\n' + text + '\n' + fence)
    else:
        await ctx.followup.send('Copy the attached report.', file=discord.File(BytesIO(text.encode()), filename='recruitment-report.txt'), ephemeral=True, allowed_mentions=discord.AllowedMentions.none())


class RecruitmentAssistCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    recruitment = discord.SlashCommandGroup('recruitment', 'Recruitment reports', guild_ids=[int(settings.DISCORD_GUILD_ID)])

    async def collect(self, ctx, channel, applicant, main=None, discord_name=None, *, partial=False):
        channel = channel or ctx.channel
        if not readable(channel, ctx.author) or channel.guild.id != ctx.guild.id or not readable(channel, ctx.guild.me):
            raise ValueError('Ticket history is not accessible to both recruiter and bot.')
        messages = [m async for m in channel.history(limit=500)]
        if len(messages) == 500:
            first = [m async for m in channel.history(limit=50, oldest_first=True)]
            messages = list({m.id: m for m in messages + first}.values())
        people = {m.author.id: m.author for m in messages if not m.author.bot}
        mentions = {u.id: u for m in messages for u in m.mentions if not u.bot}
        trusted = set(getattr(settings, 'RECRUITMENT_TICKET_BOT_IDS', []))
        owners = owner_ids(channel.topic or '')
        for m in sorted(messages, key=lambda m: m.created_at)[:50]:
            if m.author.id in trusted and m.author.bot:
                owners.update(owner_ids(m.content))
                for embed in m.embeds:
                    owners.update(owner_ids(embed.description))
                    for field in embed.fields:
                        owners.update(owner_ids(f'{field.name}: {field.value}'))
        ids = set(people) | set(mentions) | owners
        staff = {ctx.author.id}
        for uid in ids:
            if await sync_to_async(authorized)(uid):
                staff.add(uid)
        uid, identity_source = choose_applicant(set(people)-staff, set(mentions)-staff,
                                                owners-staff, applicant.id if applicant else None)
        accounts = await sync_to_async(lookup)([uid]) if uid else []
        account = accounts[0] if len(accounts) == 1 else None
        linked = bool(account)
        member = (ctx.guild.get_member(uid) or people.get(uid) or mentions.get(uid)) if uid else None
        if uid and member is None:
            try:
                member = await self.bot.fetch_user(uid)
            except discord.HTTPException:
                pass
        username = discord_name.strip() if discord_name and discord_name.strip() else (member.name if member else None)
        candidates = main_names([m.content for m in messages if uid and m.author.id == uid])
        issue = None
        if main and main.strip():
            if not username:
                issue = 'Supply discord_name to confirm the applicant.'
            else:
                try:
                    recovered = await sync_to_async(lookup_main)(main, [uid] if linked else [])
                    if linked and recovered['uid'] != uid:
                        raise ValueError('Main conflicts with the linked Auth account.')
                    account = recovered
                except ValueError as exc:
                    issue = str(exc)
        elif not account or not account['main']:
            if len(candidates) == 1:
                issue = f'Ticket main candidate: {candidates[0]}. Confirm with main: before recovering historical ownership.'
            else:
                issue = 'Main unavailable or ambiguous. Supply main: with the confirmed EVE character name.'
        if not uid and not (main and discord_name):
            issue = identity_source
        if not username:
            issue = (issue or '') + ' Discord username unavailable; supply discord_name.'
        info = dict(uid=uid, username=username, source=identity_source, linked=linked,
                    candidates=candidates, participants=len(ids), issue=issue)
        if issue or not account or not account['main']:
            if partial:
                if not readable(ctx.guild.get_channel(channel.id), ctx.author) or not readable(ctx.guild.get_channel(channel.id), ctx.guild.me):
                    raise ValueError('Source channel permissions changed.')
                return None, info, {}, {}, [], len(messages), 0
            raise ValueError(f'Discord: {username or "Unknown"} | ID: {uid or "Unknown"}. {issue or "Main unavailable."}')
        account['ticket_identity'] = info
        current = dict(account['characters'])
        historical = {cid: name for cid, name in account['historical'] if cid not in current and cid != account['main'][0]}
        native_count = len(historical)
        event_channel = ctx.guild.get_channel(getattr(settings,'RECRUITMENT_AUTH_EVENTS_CHANNEL_ID',0))
        sources = [channel]
        if readable(event_channel, ctx.author) and readable(event_channel, ctx.guild.me):
            trusted = set(getattr(settings,'RECRUITMENT_AUTH_EVENT_AUTHOR_IDS',[]))
            if trusted:
                sources.append(event_channel)
                after = discord.utils.utcnow() - timedelta(days=90)
                async for m in event_channel.history(limit=2000, after=after):
                    if m.author.id not in trusted:
                        continue
                    for e in m.embeds:
                        if e.title != 'New Character Registered':
                            continue
                        event = registration(e.description or '')
                        if event and event[0][0] == account['main'][0] and event[1][0] not in current and event[1][0] != account['main'][0]:
                            historical.setdefault(event[1][0], event[1][1])
        tracking = []
        main_id, main_name = account['main']
        slug = re.sub(r'[^a-z0-9]+', '-', main_name.casefold()).strip('-')
        for category_id in getattr(settings, 'RECRUITMENT_TRACKING_CATEGORY_IDS', []):
            category = ctx.guild.get_channel(category_id)
            if not isinstance(category, discord.CategoryChannel):
                continue
            for candidate in category.text_channels:
                if candidate.id == channel.id or candidate.name != slug:
                    continue
                if not readable(candidate, ctx.author) or not readable(candidate, ctx.guild.me):
                    continue
                history = [m async for m in candidate.history(limit=500)]
                character_link = re.compile(r'https://evewho\.com/character/' + str(main_id) + r'(?![0-9])')
                if any(any(u.id == account['uid'] for u in m.mentions) or character_link.search(m.content) for m in history):
                    tracking.extend(history)
                    sources.append(candidate)
        notes = []
        for m in sorted(messages + tracking, key=lambda m: m.created_at, reverse=True):
            if not m.author.bot and m.content and await sync_to_async(authorized)(m.author.id):
                notes.append(m)
                if len(notes) >= 5:
                    break
        if not all(readable(ctx.guild.get_channel(c.id), ctx.author) and readable(ctx.guild.get_channel(c.id), ctx.guild.me) for c in sources):
            raise ValueError('Source channel permissions changed. Run the command again.')
        return account, username, current, historical, notes, len(messages), native_count

    @recruitment.command(name='reject', description='Prepare a private rejection report')
    async def reject(self, ctx: discord.ApplicationContext,
                     channel: discord.Option(discord.TextChannel, description='Applicant ticket') = None,
                     applicant: discord.Option(discord.User, description='Applicant override') = None,
                     corporation: discord.Option(str) = None,
                     reason: discord.Option(str, description='Recruiter-approved rejection summary') = None,
                     main: discord.Option(str, description='Confirmed historical main') = None,
                     discord_name: discord.Option(str, description='Confirmed Discord username') = None):
        await ctx.defer(ephemeral=True)
        try:
            if not await permitted(ctx):
                return await reply(ctx,'Recruiter authorization required.')
            account, username, current, historical, notes, count, native_count = await self.collect(ctx, channel, applicant, main, discord_name)
            if not await permitted(ctx):
                return await reply(ctx,'Authorization changed.')
            if not reason or not reason.strip():
                evidence = '\n'.join(f'{m.author.name}: {m.content[:250]}' for m in notes)
                return await reply(ctx, 'Supply reason: with the confirmed rejection summary. Recent recruiter notes (not a decision):\n'+evidence)
            corp = corporation or getattr(settings,'RECRUITMENT_DEFAULT_CORPORATION','')
            if not corp:
                return await reply(ctx,'Specify corporation.')
            if account.get('recovered') or discord_name:
                await reply(ctx, 'Manual identity override: confirm the main, Discord name and historical associations before sharing.')
            await copyable(ctx, report(corp, account['main'][1], username, current.values(), reason, historical.values(), current_known=bool(account['uid'])))
        except ValueError as exc:
            await reply(ctx,str(exc))
        except Exception as exc:
            logger.error('Recruitment report failed: %s',type(exc).__name__)
            await reply(ctx,'Recruitment report unavailable; check server logs.')

    @recruitment.command(name='accept', description='Post or copy the configured acceptance template')
    async def accept(self, ctx: discord.ApplicationContext,
                     corporation: discord.Option(str) = None,
                     channel: discord.Option(discord.TextChannel, description='Acceptance destination (defaults to current channel)') = None,
                     post: discord.Option(bool, description='Post to channel instead of returning a private copy') = True):
        await ctx.defer(ephemeral=True)
        if not await permitted(ctx):
            return await reply(ctx,'Recruiter authorization required.')
        corp = corporation or getattr(settings,'RECRUITMENT_DEFAULT_CORPORATION','')
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,20}',corp):
            return await reply(ctx,'Invalid corporation ticker.')
        root = Path(getattr(settings,'RECRUITMENT_TEMPLATE_DIR',Path.home()/'.config/recruitmentassist/templates'))
        try:
            text = (root/(corp+'.md')).read_text(encoding='utf-8')
        except (OSError, UnicodeError):
            return await reply(ctx,'Acceptance template not configured or unreadable.')
        if not text.strip():
            return await reply(ctx,'Acceptance template is empty.')
        if not post:
            return await copyable(ctx,text)
        destination = channel or ctx.channel
        if not isinstance(destination, discord.TextChannel) or not can_post(destination,ctx.author,ctx.guild.me,ctx.guild.id):
            return await reply(ctx,'Both recruiter and bot need permission to view and send messages in the destination text channel.')
        try:
            acceptance_text(text)
        except ValueError as exc:
            return await reply(ctx,str(exc))
        if not await permitted(ctx):
            return await reply(ctx,'Authorization changed.')
        try:
            await destination.send(text, allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException:
            return await reply(ctx,'Acceptance message could not be posted. Check the channel permissions before retrying.')
        await reply(ctx,f'Acceptance message posted in {destination.mention}.')


    @recruitment.command(name='diagnose', description='Inspect applicant matching')
    async def diagnose(self, ctx: discord.ApplicationContext, channel: discord.Option(discord.TextChannel) = None, applicant: discord.Option(discord.User) = None,
                       main: discord.Option(str, description='Confirmed historical main') = None,
                       discord_name: discord.Option(str, description='Confirmed Discord username') = None):
        await ctx.defer(ephemeral=True)
        try:
            if not await permitted(ctx, admin=True):
                return await reply(ctx,'Recruiter authorization required.')
            account, username, current, historical, notes, count, native_count = await self.collect(ctx,channel,applicant,main,discord_name,partial=True)
            if not await permitted(ctx, admin=True):
                return await reply(ctx,'Authorization changed.')
            info = account['ticket_identity'] if account else username
            lines = [f"Ticket messages inspected: {count}",
                     f"Participants: {info['participants']}",
                     f"Discord: {info['username'] or 'Unknown'}",
                     f"Discord ID: {info['uid'] or 'Unknown'}",
                     f"Identity source: {info['source']}",
                     f"Auth Discord association: {'Found' if info['linked'] else 'Not found'}"]
            if account:
                lines.extend([f"Main: {account['main'][1]}",
                              f"Current characters: {len(current)}",
                              f"Historical associations: {len(historical)} (Auth records: {native_count})",
                              f"Recruiter notes found: {len(notes)}"])
            else:
                lines.append(info['issue'] or 'Character identity incomplete.')
            await reply(ctx,"\n".join(lines))
        except ValueError as exc:
            await reply(ctx,str(exc))
        except Exception as exc:
            logger.error('Recruitment diagnostic failed: %s',type(exc).__name__)
            await reply(ctx,'Diagnostic failed; check server logs.')


def setup(bot):
    bot.add_cog(RecruitmentAssistCog(bot))
