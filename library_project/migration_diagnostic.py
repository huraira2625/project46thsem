import hmac
import os

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.http import HttpResponseNotFound, JsonResponse
from django.views.decorators.http import require_GET


ALLOWED_MIGRATION_APPS = {
    "contenttypes", "auth", "account", "admin", "sessions", "socialaccount"
}


def database_snapshot():
    with connection.cursor() as cursor:
        cursor.execute("SELECT current_database(), current_schema()")
        database_name, schema_name = cursor.fetchone()

    tables = set(connection.introspection.table_names())
    custom_tables = {}
    for table in ("books", "members", "transactions"):
        if table in tables:
            quoted = connection.ops.quote_name(table)
            with connection.cursor() as cursor:
                cursor.execute(f"SELECT COUNT(*) FROM {quoted}")
                custom_tables[table] = cursor.fetchone()[0]
        else:
            custom_tables[table] = None

    return {
        "database": database_name,
        "schema": schema_name,
        "django_migrations_table_exists": "django_migrations" in tables,
        "allauth_socialapp_table_exists": "socialaccount_socialapp" in tables,
        "custom_tables": custom_tables,
    }


@require_GET
def migration_diagnostic(request):
    expected = os.environ.get("MIGRATION_DIAGNOSTIC_TOKEN", "")
    supplied = request.GET.get("token", "")
    if not expected or not hmac.compare_digest(supplied, expected):
        return HttpResponseNotFound()

    executor = MigrationExecutor(connection)
    targets = executor.loader.graph.leaf_nodes()
    plan = executor.migration_plan(targets)

    if request.GET.get("action") == "apply":
        confirmation = request.GET.get("confirm", "")
        if confirmation != "apply-django-auth-migrations":
            return JsonResponse({"error": "Explicit confirmation is required."}, status=400)

        unexpected_apps = sorted({
            migration.app_label
            for migration, backwards in plan
            if migration.app_label not in ALLOWED_MIGRATION_APPS
        })
        if unexpected_apps:
            return JsonResponse({
                "error": "Migration plan contains apps outside the approved allowlist.",
                "unexpected_apps": unexpected_apps,
            }, status=409)

        executor.migrate(targets)
        executor = MigrationExecutor(connection)
        plan = executor.migration_plan(executor.loader.graph.leaf_nodes())
        result = {
            "status": "migrations_applied",
            **database_snapshot(),
            "remaining_pending_migrations": [
                f"{migration.app_label}.{migration.name}"
                for migration, backwards in plan
            ],
        }
    else:
        result = {
            **database_snapshot(),
            "applied_migrations": sorted(
                f"{app}.{name}"
                for app, name in executor.loader.applied_migrations
            ),
            "pending_migrations": [
                f"{migration.app_label}.{migration.name}"
                for migration, backwards in plan
            ],
        }

    response = JsonResponse(result)
    response["Cache-Control"] = "no-store, max-age=0"
    response["X-Robots-Tag"] = "noindex, nofollow"
    return response
