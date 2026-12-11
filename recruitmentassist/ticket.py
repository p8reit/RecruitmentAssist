"""Conservative identity extraction from ticket evidence, independent of Auth."""
import re

OWNER = re.compile(r"(?:ticket\s+(?:owner|creator)|opened\s+by|created\s+by|applicant)\s*:\s*<@!?(\d+)>", re.I)
MAIN = re.compile(r"^\s*(?:\*\*)?(?:main(?:\s+character)?|eve\s+character(?:\s+name)?)(?:\*\*)?\s*:\s*(?:\*\*)?\s*([A-Za-z0-9][A-Za-z0-9 '\-]{1,36})\s*$", re.I | re.M)


def choose_applicant(authors, mentions, owner_ids, explicit=None):
    candidates = set(authors) | set(mentions) | set(owner_ids)
    if explicit is not None:
        if explicit not in candidates:
            raise ValueError("Selected applicant was not found in ticket evidence.")
        return explicit, "Explicit selection"
    owners = set(owner_ids)
    if len(owners) == 1:
        return next(iter(owners)), "Ticket owner metadata"
    if len(owners) > 1:
        return None, "Conflicting ticket owner metadata"
    if len(candidates) == 1:
        return next(iter(candidates)), "Unique ticket participant"
    return None, "No unique applicant; select applicant or provide main and discord_name"


def owner_ids(text):
    return {int(value) for value in OWNER.findall(text or "")}


def main_names(texts):
    names = {}
    for text in texts:
        for match in MAIN.findall(text or ""):
            name = match.strip()
            names[name.casefold()] = name
    return list(names.values())
