import hmac
import os

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET


@never_cache
@require_GET
def migration_diagnostic(request):
    expected = os.environ.get("MIGRATION_DIAGNOSTIC_TOKEN", "")
    supplied = request.GET.get("token", "")
    if not expected or not supplied or not hmac.compare_digest(expected, supplied):
        return JsonResponse({"detail": "Not found."}, status=404)

    with connection.cursor() as cursor:
        cursor.execute("SELECT current_database(), current_schema()")
        database, schema = cursor.fetchone()
        tables = set(connection.introspection.table_names(cursor))

        custom_tables = {}
        for table in ("books", "members", "transactions"):
            if table in tables:
                cursor.execute(f'SELECT COUNT(*) FROM "{table}"')
                custom_tables[table] = cursor.fetchone()[0]
            else:
                custom_tables[table] = None

        marker_present = False
        if "books" in tables:
            cursor.execute(
                "SELECT EXISTS(SELECT 1 FROM books WHERE isbn = %s)",
                ["PREVIEW-TEST-001"],
            )
            marker_present = cursor.fetchone()[0]

    executor = MigrationExecutor(connection)
    applied = executor.loader.applied_migrations
    plan = executor.migration_plan(executor.loader.graph.leaf_nodes())

    return JsonResponse(
        {
            "database": database,
            "schema": schema,
            "custom_tables": custom_tables,
            "preview_test_book_present": marker_present,
            "applied_migration_count": len(applied),
            "pending_migrations": [
                {"app": migration.app_label, "name": migration.name}
                for migration, backwards in plan
            ],
        },
        headers={"Cache-Control": "no-store"},
    )
