def lookup(discord_ids):
    from django.db import connections
    from allianceauth.services.modules.discord.models import DiscordUser
    from allianceauth.authentication.models import CharacterOwnership, OwnershipRecord
    connections.close_all()
    try:
        result = []
        for account in DiscordUser.objects.filter(uid__in=discord_ids).select_related('user__profile__main_character'):
            main = account.user.profile.main_character
            chars = list(CharacterOwnership.objects.filter(user=account.user).values_list('character__character_id', 'character__character_name'))
            historical = list(OwnershipRecord.objects.filter(user_id=account.user_id).values_list('character__character_id', 'character__character_name').distinct())
            result.append(dict(uid=int(account.uid), main=(main.character_id, main.character_name) if main else None, characters=chars, historical=historical))
        return result
    finally:
        connections.close_all()


def authorized(uid, admin=False):
    from django.conf import settings
    from django.db import connections
    from allianceauth.services.modules.discord.models import DiscordUser
    connections.close_all()
    try:
        account = DiscordUser.objects.select_related('user').filter(uid=uid, user__is_active=True).first()
        return bool(account and account.user.has_perm('discord.access_discord') and account.user.groups.filter(id__in=getattr(settings, 'RECRUITMENT_ADMIN_GROUP_IDS' if admin else 'RECRUITMENT_ALLOWED_GROUP_IDS', [])).exists())
    finally:
        connections.close_all()
