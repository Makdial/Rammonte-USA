from django.urls import path

from . import views

app_name = "messagerie"

urlpatterns = [
    path("", views.inbox, name="inbox"),
    path("new/", views.new_thread, name="new_thread"),
    path("new/<int:user_id>/", views.start_conversation, name="start"),
    path("admin/", views.admin_inbox, name="admin_inbox"),
    path("<int:pk>/", views.thread_detail, name="thread"),
    path("<int:pk>/send/", views.send_message, name="send"),
    path("<int:pk>/poll/", views.poll_messages, name="poll"),
    path("message/<int:pk>/delete/", views.delete_message, name="delete_message"),
]
