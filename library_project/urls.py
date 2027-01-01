from django.contrib import admin
from django.urls import include, path
from library_app import views

urlpatterns = [
    path("admin/", admin.site.urls),
    path("accounts/", include("allauth.urls")),
    path("my-account/", views.my_account, name="my_account"),
    path("staff-key-check/", views.check_staff_encryption_key, name="check_staff_encryption_key"),
    path("", views.home, name="home"),
    path("dashboard/", views.dashboard, name="dashboard"),
    path("books/", views.books, name="books"),
    path("borrow/<int:book_id>/", views.request_book, name="request_book"),
    path("members/", views.members, name="members"),
    path("transactions/", views.transactions, name="transactions"),
]
