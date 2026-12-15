"""Persistence and explicit identity matching for the Discord workflow."""
from urllib.parse import urlsplit


def active_key(guild_id, applicant_id):
    return f"{int(guild_id)}:{int(applicant_id)}"


def validate_urls(application_url, dossier_template):
    from django.conf import settings
    # Require the explicitly configured Auth origin; never accept arbitrary redirects.
    origin = urlsplit(settings.RECRUITMENT_AUTH_ORIGIN)
    if origin.scheme != "https" or not origin.netloc or origin.username or origin.password:
        raise ValueError("Configure a valid HTTPS RECRUITMENT_AUTH_ORIGIN.")
    if dossier_template.count("{id}") != 1 or "{" in dossier_template.replace("{id}", "") or "}" in dossier_template.replace("{id}", ""):
        raise ValueError("Dossier URL must contain exactly one {id}.")
    for value in (application_url, dossier_template.replace("{id}", "1")):
        parts = urlsplit(value)
        if (parts.scheme, parts.netloc) != (origin.scheme, origin.netloc) or parts.username or parts.password:
            raise ValueError("Both URLs must point to the configured Auth origin.")


def reserve(guild_id, applicant_id):
    from recruitmentassist.models import RecruitmentCase
    return RecruitmentCase.objects.get_or_create(
        active_key=active_key(guild_id, applicant_id),
        defaults=dict(guild_id=guild_id, applicant_discord_id=applicant_id),
    )


def config(guild_id):
    from recruitmentassist.models import RecruitmentConfiguration
    return RecruitmentConfiguration.objects.filter(guild_id=guild_id).first()


def update_case(case_id, **fields):
    from django.utils import timezone
    from recruitmentassist.models import RecruitmentCase
    RecruitmentCase.objects.filter(pk=case_id).update(updated_at=timezone.now(), **fields)


def case_for_channel(guild_id, channel_id):
    from django.db.models import Q
    from recruitmentassist.models import RecruitmentCase
    return RecruitmentCase.objects.filter(
        Q(ticket_channel_id=channel_id) | Q(tracking_thread_id=channel_id),
        guild_id=guild_id, closed_at__isnull=True,
    ).first()


def link_application(case_id, application_id, form_id):
    from django.db import transaction
    from allianceauth.services.modules.discord.models import DiscordUser
    from aa_recruitment.models import Application
    from recruitmentassist.models import RecruitmentCase
    with transaction.atomic():
        case = RecruitmentCase.objects.select_for_update().get(pk=case_id, closed_at__isnull=True)
        accounts = list(DiscordUser.objects.filter(uid=case.applicant_discord_id, user__is_active=True).values_list("user_id", flat=True)[:2])
        if len(accounts) != 1:
            raise ValueError("Applicant must link a unique active Auth account.")
        app = Application.objects.filter(pk=application_id, user_id=accounts[0], form_id=form_id).first()
        if app is None:
            raise ValueError("Application does not belong to this Discord applicant and configured form.")
        if case.application_id and case.application_id != app.pk:
            raise ValueError("Case already linked to another application.")
        if RecruitmentCase.objects.filter(application_id=app.pk).exclude(pk=case.pk).exists():
            raise ValueError("Application already linked to another case.")
        case.application_id = app.pk
        case.save(update_fields=["application_id", "updated_at"])
        return app.pk


def application_status(case_id):
    from recruitmentassist.models import RecruitmentCase
    from aa_recruitment.models import Application, VettingReport
    case = RecruitmentCase.objects.get(pk=case_id)
    app = Application.objects.filter(pk=case.application_id).first()
    if app is None:
        return "Awaiting linked Auth application"
    report = VettingReport.objects.filter(application=app).first()
    return f"Application #{app.pk} | {app.get_status_display()} | " + (
        "Vetting report available" if report else "Vetting report not available"
    )


def validate_routes(form_id, application_url, dossier_template):
    from django.urls import resolve, Resolver404
    from aa_recruitment.models import ApplicationForm
    validate_urls(application_url, dossier_template)
    form = ApplicationForm.objects.filter(pk=form_id).first()
    if form is None:
        raise ValueError("Application form not found.")
    try:
        applicant = resolve(urlsplit(application_url).path)
        dossier = resolve(urlsplit(dossier_template.replace("{id}", "987654321")).path)
    except Resolver404 as exc:
        raise ValueError("Application or dossier URL does not resolve in this Auth installation.") from exc
    for match in (applicant, dossier):
        if not getattr(match.func, "__module__", "").startswith("aa_recruitment."):
            raise ValueError("Both URLs must resolve to AA Recruitment views.")
    if applicant.kwargs.get("slug") != form.slug or not applicant.route.endswith("apply/<slug:slug>/"):
        raise ValueError("Application URL must target the selected recruitment form.")
    if dossier.kwargs.get("application_id") != 987654321 or not dossier.route.endswith("recruiter/application/<int:application_id>/"):
        raise ValueError("Dossier URL must target the recruiter application detail.")
