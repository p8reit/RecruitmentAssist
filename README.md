# RecruitmentAssist 0.1.0a6

Alliance Auth / AuthBot alpha. Rejection reports remain private and read-only. Acceptance templates may be posted by explicit command invocation. No DMs, external AI or new ESI scopes.

Install into the Auth venv with pip --no-deps --no-build-isolation, add recruitmentassist to INSTALLED_APPS, configure settings below, validate cog loading, restart AuthBot and sync commands.

Required local settings (replace empty lists with verified IDs):

```python
RECRUITMENT_ALLOWED_GROUP_IDS = []
RECRUITMENT_ADMIN_GROUP_IDS = []
RECRUITMENT_TRACKING_CATEGORY_IDS = []
RECRUITMENT_AUTH_EVENTS_CHANNEL_ID = 0
RECRUITMENT_AUTH_EVENT_AUTHOR_IDS = []
RECRUITMENT_TICKET_BOT_IDS = []  # optional trusted ticket opening bot IDs
RECRUITMENT_DEFAULT_CORPORATION = 'AEVIC'
```

Commands may run in any channel in the configured Discord guild. Ticket collection supports text channels readable by both recruiter and bot, regardless of category. Recruitment/diagnostic group authorization still applies. Tracking categories remain configured for supplemental ticket discovery only. The old RECRUITMENT_TICKET_CATEGORY_IDS setting is no longer used.

Acceptance templates: ~/.config/recruitmentassist/templates/AEVIC.md, or configure RECRUITMENT_TEMPLATE_DIR.

/recruitment diagnose [channel] [applicant] reports Discord identity even when Auth is missing.
/recruitment reject [channel] [applicant] [corporation] [reason] returns copyable Markdown. Without reason it shows recent authorized recruiter notes and asks for a confirmed summary. /recruitment accept [corporation] [channel] [post] posts the template to the selected or current text channel by default. Both recruiter and bot must have view and send permissions. Mentions are suppressed. Use post:False for a private copy, including templates exceeding the 2,000-character message limit.

Alpha limitations: Discord identity is resolved separately using labeled ticket owner metadata or a unique non-recruiter participant. Trusted ticket bot IDs enable labeled opening-message parsing. Unlinked main names extracted from applicant messages are candidates requiring recruiter confirmation with main:. Departed applicants can use explicit main and discord_name if needed. Unlinked historical ownership is never represented as current ownership. Multiple owners are rejected unless a selected linked applicant resolves ambiguity; native OwnershipRecord associations are included separately from current ownership; historical Discord events are supplemental only, matched to current main ID and trusted sender. Ticket and tracking searches limited to 500 messages each; registration lookup limited to 2,000 events in 90 days. Exact tracking channel slug plus explicit identity evidence required. Dyno events and direct ESI enrichment not implemented. No automated narrative generation. Validate model paths and Pycord registration against the live installation. Do not publish private recruitment data in source control.
