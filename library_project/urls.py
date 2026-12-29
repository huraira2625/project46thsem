from django.urls import include, path
from library_app import views

urlpatterns = [
    path("accounts/", include("allauth.urls")),
    path("", views.dashboard, name="dashboard"),
    path("books/", views.books, name="books"),
    path("members/", views.members, name="members"),
    path("transactions/", views.transactions, name="transactions"),
]
