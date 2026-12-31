from django.contrib import admin
from django.urls import include, path
from library_app import views

urlpatterns = [
    path("admin/", admin.site.urls),
    path("accounts/", include("allauth.urls")),
    path("my-account/", views.my_account, name="my_account"),
    path("", views.home, name="home"),
    path("dashboard/", views.dashboard, name="dashboard"),
    path("staff-management/", views.staff_management, name="staff_management"),
    path("staff/accept/<str:token>/", views.accept_staff_invitation, name="staff_invitation_accept"),
    path("books/", views.books, name="books"),
    path("borrow/<int:book_id>/", views.request_book, name="request_book"),
    path("members/", views.members, name="members"),
    path("transactions/", views.transactions, name="transactions"),
]
