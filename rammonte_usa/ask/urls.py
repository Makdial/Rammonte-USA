from django.urls import path

from . import views

app_name = "ask"

urlpatterns = [
    path("", views.ask_page, name="page"),
    path("send/", views.ask_send, name="send"),
    path("feedback/", views.ask_feedback, name="feedback"),
]
