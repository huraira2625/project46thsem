import hmac
import os

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.http import HttpResponseNotFound, JsonResponse
from django.views.decorators.http import require_GET


@require_GET
def migration_diagnostic(request):
    expected = os.environ.get("MIGRATION_DIAGNOSTIC_TOKEN", "")
    supplied = request.GET.get("token", "")
    if not expected or not hmac.compare_digest(supplied, expected):
        return HttpResponseNotFound()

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

    executor = MigrationExecutor(connection)
    applied = sorted(
        f"{app}.{name}"
        for app, name in executor.loader.applied_migrations
    )
    plan = [
        f"{migration.app_label}.{migration.name}"
        for migration, backwards in executor.migration_plan(
            executor.loader.graph.leaf_nodes()
        )
    ]

    response = JsonResponse({
        "database": database_name,
        "schema": schema_name,
        "django_migrations_table_exists": "django_migrations" in tables,
        "allauth_socialapp_table_exists": "socialaccount_socialapp" in tables,
        "custom_tables": custom_tables,
        "applied_migrations": applied,
        "pending_migrations": plan,
    })
    response["Cache-Control"] = "no-store, max-age=0"
    response["X-Robots-Tag"] = "noindex, nofollow"
    return response
