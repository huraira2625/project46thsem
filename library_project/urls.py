from django.urls import include, path
from library_app import views
from library_app.diagnostics import migration_diagnostic

urlpatterns = [
    path("_internal/migration-check/", migration_diagnostic, name="migration-diagnostic"),
    path("accounts/", include("allauth.urls")),
    path("", views.dashboard, name="dashboard"),
    path("books/", views.books, name="books"),
    path("members/", views.members, name="members"),
    path("transactions/", views.transactions, name="transactions"),
]
