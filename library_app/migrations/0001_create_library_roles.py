from django.db import migrations


def create_library_roles(apps, schema_editor):
    Group = apps.get_model("auth", "Group")
    for name in ("borrower", "librarian", "superadmin"):
        Group.objects.get_or_create(name=name)


def remove_library_roles(apps, schema_editor):
    Group = apps.get_model("auth", "Group")
    Group.objects.filter(name__in=("borrower", "librarian", "superadmin")).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("auth", "0012_alter_user_first_name_max_length"),
    ]

    operations = [
        migrations.RunPython(create_library_roles, remove_library_roles),
    ]
