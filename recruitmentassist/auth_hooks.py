from allianceauth import hooks


@hooks.register("discord_cogs_hook")
def register_cogs():
    return ["recruitmentassist.cogs.recruitment", "recruitmentassist.cogs.workflow"]
