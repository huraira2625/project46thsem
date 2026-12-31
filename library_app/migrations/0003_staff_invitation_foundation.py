# Generated manually for the staff onboarding foundation.
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("library_app", "0002_member_borrowing"),
    ]

    operations = [
        migrations.CreateModel(
            name="StaffProfile",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("full_name", models.CharField(max_length=200)),
                ("date_of_birth", models.DateField()),
                ("phone", models.CharField(max_length=32)),
                ("national_id_encrypted", models.TextField()),
                ("marital_status", models.CharField(choices=[("single", "Single"), ("married", "Married"), ("divorced", "Divorced"), ("widowed", "Widowed"), ("other", "Other")], max_length=20)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("user", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="staff_profile", to=settings.AUTH_USER_MODEL)),
            ],
            options={
                "db_table": "library_app_staffprofile",
                "ordering": ["full_name"],
            },
        ),
        migrations.CreateModel(
            name="StaffInvitation",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("email", models.EmailField(max_length=254)),
                ("full_name", models.CharField(max_length=200)),
                ("date_of_birth", models.DateField()),
                ("phone", models.CharField(max_length=32)),
                ("national_id_encrypted", models.TextField()),
                ("marital_status", models.CharField(choices=[("single", "Single"), ("married", "Married"), ("divorced", "Divorced"), ("widowed", "Widowed"), ("other", "Other")], max_length=20)),
                ("token_hash", models.CharField(editable=False, max_length=64, unique=True)),
                ("expires_at", models.DateTimeField()),
                ("accepted_at", models.DateTimeField(blank=True, null=True)),
                ("revoked_at", models.DateTimeField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("created_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="created_staff_invitations", to=settings.AUTH_USER_MODEL)),
            ],
            options={
                "db_table": "library_app_staffinvitation",
                "ordering": ["-created_at"],
            },
        ),
        migrations.AddIndex(
            model_name="staffinvitation",
            index=models.Index(fields=["email", "expires_at"], name="staff_inv_email_exp_idx"),
        ),
    ]
