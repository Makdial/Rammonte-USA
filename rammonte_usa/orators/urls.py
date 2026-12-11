from django.urls import path

from . import views

app_name = "orators"

urlpatterns = [
    path("", views.orator_list, name="list"),
    path("<slug:slug>/", views.orator_detail, name="detail"),
]
