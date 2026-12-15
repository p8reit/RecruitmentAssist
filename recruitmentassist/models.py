from django.db import models


class RecruitmentConfiguration(models.Model):
    guild_id = models.BigIntegerField(unique=True)
    panel_channel_id = models.BigIntegerField()
    panel_message_id = models.BigIntegerField(null=True, blank=True)
    ticket_category_id = models.BigIntegerField()
    tracking_channel_id = models.BigIntegerField()
    archive_category_id = models.BigIntegerField()
    recruiter_role_id = models.BigIntegerField()
    command_role_id = models.BigIntegerField()
    application_form_id = models.PositiveBigIntegerField()
    application_url = models.URLField()
    dossier_url_template = models.CharField(max_length=500)
    enabled = models.BooleanField(default=False)


class RecruitmentCase(models.Model):
    guild_id = models.BigIntegerField()
    applicant_discord_id = models.BigIntegerField()
    # MariaDB supports multiple NULLs in a unique index, but not partial indexes.
    active_key = models.CharField(max_length=64, unique=True, null=True, blank=True)
    ticket_channel_id = models.BigIntegerField(null=True, blank=True, unique=True)
    tracking_thread_id = models.BigIntegerField(null=True, blank=True, unique=True)
    application_id = models.PositiveBigIntegerField(null=True, blank=True, unique=True)
    ticket_message_id = models.BigIntegerField(null=True, blank=True)
    tracking_message_id = models.BigIntegerField(null=True, blank=True)
    transcript_message_id = models.BigIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    closed_at = models.DateTimeField(null=True, blank=True)
