# Generated for member borrowing restrictions and operational audit history.
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("library_app", "0003_staff_invitation_foundation"),
    ]

    operations = [
        migrations.CreateModel(
            name="MemberBorrowingRestriction",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("transaction_id", models.BigIntegerField(blank=True, null=True)),
                ("reason", models.CharField(max_length=500)),
                ("staff_note", models.TextField(blank=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("resolved_at", models.DateTimeField(blank=True, null=True)),
                ("resolution_note", models.CharField(blank=True, max_length=500)),
                ("created_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="created_borrowing_restrictions", to=settings.AUTH_USER_MODEL)),
                ("resolved_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="resolved_borrowing_restrictions", to=settings.AUTH_USER_MODEL)),
                ("user", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="borrowing_restrictions", to=settings.AUTH_USER_MODEL)),
            ],
            options={
                "db_table": "library_app_memberborrowingrestriction",
                "ordering": ["-created_at"],
                "indexes": [
                    models.Index(fields=["user", "resolved_at"], name="member_restrict_user_idx"),
                ],
            },
        ),
        migrations.CreateModel(
            name="LibraryAuditEvent",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("category", models.CharField(max_length=40)),
                ("action", models.CharField(max_length=80)),
                ("description", models.CharField(max_length=500)),
                ("object_type", models.CharField(blank=True, max_length=80)),
                ("object_id", models.CharField(blank=True, max_length=80)),
                ("metadata", models.JSONField(blank=True, default=dict)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("actor", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="library_audit_events", to=settings.AUTH_USER_MODEL)),
                ("subject", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="library_audit_subject_events", to=settings.AUTH_USER_MODEL)),
            ],
            options={
                "db_table": "library_app_libraryauditevent",
                "ordering": ["-created_at"],
                "indexes": [
                    models.Index(fields=["created_at"], name="audit_event_created_idx"),
                    models.Index(fields=["subject", "created_at"], name="audit_subject_time_idx"),
                    models.Index(fields=["actor", "created_at"], name="audit_actor_time_idx"),
                    models.Index(fields=["category", "created_at"], name="audit_category_time_idx"),
                ],
            },
        ),
        migrations.RunSQL(
            sql="""
                CREATE OR REPLACE FUNCTION library_app_reject_audit_mutation()
                RETURNS trigger AS $func$
                BEGIN
                    RAISE EXCEPTION 'Library audit events are append-only';
                END;
                $func$ LANGUAGE plpgsql;

                CREATE TRIGGER library_audit_events_append_only
                BEFORE UPDATE OR DELETE ON library_app_libraryauditevent
                FOR EACH ROW EXECUTE FUNCTION library_app_reject_audit_mutation();
            """,
            reverse_sql="""
                DROP TRIGGER IF EXISTS library_audit_events_append_only
                    ON library_app_libraryauditevent;
                DROP FUNCTION IF EXISTS library_app_reject_audit_mutation();
            """,
        ),
    ]
