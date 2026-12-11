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


def unique_owner(owner_ids):
    owners = set(owner_ids)
    if len(owners) > 1:
        raise ValueError('Multiple ownership accounts found for this main. Use a confirmed applicant account; historical ownership will not be merged.')
    return next(iter(owners), None)


def lookup_main(main, discord_ids):
    """Resolve an explicitly confirmed main; never merge different owners."""
    from django.db import connections
    from allianceauth.eveonline.models import EveCharacter
    from allianceauth.authentication.models import CharacterOwnership, OwnershipRecord
    from allianceauth.services.modules.discord.models import DiscordUser
    connections.close_all()
    try:
        matches = list(EveCharacter.objects.filter(character_name__iexact=main.strip()).values_list('character_id', 'character_name')[:2])
        if len(matches) != 1:
            raise ValueError('Main not uniquely found in Auth character records. Check the exact name.')
        character_id, name = matches[0]
        current = CharacterOwnership.objects.filter(character__character_id=character_id)
        history = OwnershipRecord.objects.filter(character__character_id=character_id)
        owners = set(current.values_list('user_id', flat=True)) | set(history.values_list('user_id', flat=True))
        linked = list(DiscordUser.objects.filter(uid__in=discord_ids, user_id__in=owners).values_list('user_id', 'uid')[:2])
        if len(linked) > 1:
            raise ValueError('Several ticket participants have ownership records for this main. Select applicant explicitly.')
        owner = linked[0][0] if linked else unique_owner(owners)
        if owner is None:
            return dict(uid=None, main=(character_id, name), characters=[], historical=[], recovered=True)
        uid = int(linked[0][1]) if linked else None
        # An unlinked historical owner cannot establish present ownership of the applicant.
        chars = list(CharacterOwnership.objects.filter(user_id=owner).values_list('character__character_id', 'character__character_name'))
        historical = list(OwnershipRecord.objects.filter(user_id=owner).values_list('character__character_id', 'character__character_name').distinct())
        if not linked:
            historical = list(set(historical + chars))
            chars = []
        return dict(uid=uid, main=(character_id, name), characters=chars, historical=historical, recovered=True)
    finally:
        connections.close_all()
