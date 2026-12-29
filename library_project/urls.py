from django.urls import include, path
from library_app import views
from library_project.migration_diagnostic import migration_diagnostic

urlpatterns = [
    path("accounts/", include("allauth.urls")),
    path("__migration_diagnostic__/", migration_diagnostic, name="migration_diagnostic"),
    path("", views.dashboard, name="dashboard"),
    path("books/", views.books, name="books"),
    path("members/", views.members, name="members"),
    path("transactions/", views.transactions, name="transactions"),
]
