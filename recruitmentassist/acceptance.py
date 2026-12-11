"""Validate an acceptance message before posting anything."""


def acceptance_text(text):
    if not text.strip():
        raise ValueError("Acceptance template is empty.")
    if len(text.encode("utf-16-le")) // 2 > 2000:
        raise ValueError("Acceptance template exceeds Discord's message limit. Use post:False to copy the complete template.")
    return text


def can_post(channel, recruiter, bot, guild_id):
    if channel.guild.id != guild_id:
        return False
    for member in (recruiter, bot):
        permissions = channel.permissions_for(member)
        if not (permissions.view_channel and permissions.send_messages):
            return False
    return True
