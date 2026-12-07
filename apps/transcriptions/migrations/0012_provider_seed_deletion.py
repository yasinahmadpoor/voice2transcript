from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("web", "0011_user_transcription_preferences")]

    operations = [
        migrations.AddField(
            model_name="transcriptionsettings",
            name="gemini_seed_deleted",
            field=models.BooleanField(default=False, editable=False),
        ),
    ]
