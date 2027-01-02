from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("library_app", "0004_member_restrictions_and_audit_log"),
    ]

    operations = [
        migrations.AddField(
            model_name="memberborrowingrestriction",
            name="dispute_note",
            field=models.TextField(blank=True),
        ),
        migrations.AddField(
            model_name="memberborrowingrestriction",
            name="disputed_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
