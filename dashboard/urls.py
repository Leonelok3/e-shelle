"""dashboard/urls.py"""
from django.urls import path
from . import views
from .monthly import monthly_goal

app_name = "dashboard"

urlpatterns = [
    path("",                 views.index,         name="index"),
    path("notifications/",   views.notifications, name="notifications"),
    path("mon-mois/", monthly_goal, name="monthly_goal"),
]
