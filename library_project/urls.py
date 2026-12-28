from django.urls import path
from library_app import views

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("books/", views.books, name="books"),
    path("members/", views.members, name="members"),
    path("transactions/", views.transactions, name="transactions"),
]
