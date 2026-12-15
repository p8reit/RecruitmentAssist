from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("recruitmentassist", "0001_initial")]
    operations = [
        migrations.AddField(
            model_name="recruitmentcase",
            name="transcript_message_id",
            field=models.BigIntegerField(null=True, blank=True),
        ),
    ]
