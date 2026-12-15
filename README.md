# RecruitmentAssist 0.2.0a2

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


## Experimental ticket workflow

Requires AA Recruitment 1.3.0, Pycord 2.8.1, and the recruitmentassist migration.
Set RECRUITMENT_AUTH_ORIGIN = "https://your-auth-domain" in local.py.
Use existing RECRUITMENT_ADMIN_GROUP_IDS for Command and existing
RECRUITMENT_ALLOWED_GROUP_IDS for recruiters. Existing commands unchanged.

Create a test application category, separate archive category, and a staff-only
tracking text channel (deny @everyone View Channel; allow Recruitment,
Command and the bot only). Discord administrators bypass channel permissions.
The bot needs Manage Channels, Manage Threads, Create Public Threads and
Send Messages in Threads. Tracking uses public threads inside the restricted
parent, so staff can see all cases without per-user thread invitations.
Do not relax the parent permissions.

Run /recruitment-ticket setup with actual Auth form ID, HTTPS applicant form URL
and recruiter dossier URL template containing {id}. Then /recruitment-ticket panel.
Only the most recently published panel works. /recruitment-ticket disable stops
new cases. /recruitment-ticket link application_id verifies the applicant's
linked DiscordUser and the configured form before linking. /recruitment-ticket
refresh updates the staff report; close archives both resources without changing
the Auth verdict.

Initial alpha: linking is manual, no automatic vetting or application creation.
A failed creation retains the unique active reservation to prevent duplicates;
an administrator must inspect and reconcile partial resources before clearing it.
No automatic cleanup of orphaned channels. Do not deploy before migration,
permission isolation and restart tests pass. Keep Ticket Tool enabled during tests.

0.2.0a2 defers persistent view registration to the running event loop. The startup lifecycle regression test requires the AuthBot runtime dependencies. No new migration is needed.
