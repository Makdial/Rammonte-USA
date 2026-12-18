from django.urls import path

from . import views

app_name = "dashboard"

urlpatterns = [
    path("", views.home, name="home"),
    path("videos/", views.video_manage, name="videos"),
    path("videos/categorize/", views.bulk_categorize, name="bulk_categorize"),
    path("videos/order/", views.video_order, name="video_order"),
    path("videos/order/save/", views.video_order_save, name="video_order_save"),
    path("videos/category-order/", views.category_video_order, name="category_video_order"),
    path("videos/category-order/save/", views.category_video_order_save, name="category_video_order_save"),
    path("videos/audio/generate/", views.audio_generate, name="audio_generate"),
    path("videos/audio/status/", views.audio_status, name="audio_status"),
    path("videos/subtitles/generate/", views.subtitle_generate, name="subtitle_generate"),
    path("videos/subtitles/status/", views.subtitle_status, name="subtitle_status"),
    path("comments/", views.comment_manage, name="comments"),
    path("usage/", views.usage, name="usage"),
    path("storage/cleanup/", views.cleanup, name="cleanup"),
    path("storage/settings/", views.settings_update, name="settings"),
    path("storage/test-email/", views.test_email, name="test_email"),
    path("categories/", views.categories, name="categories"),
    path("categories/restore-defaults/", views.restore_default_categories, name="restore_default_categories"),
    path("categories/<int:category_id>/edit/", views.category_edit, name="category_edit"),
    path("categories/subcategories/", views.subcategory_create, name="subcategory_create"),
    path("categories/subcategories/<int:subcategory_id>/edit/", views.subcategory_edit, name="subcategory_edit"),
    path("categories/subcategories/delete/", views.subcategory_delete, name="subcategory_delete"),
    path("orators/", views.orators, name="orators"),
    path("orators/<int:orator_id>/edit/", views.orator_edit, name="orator_edit"),
    path("orators/delete/", views.orator_delete, name="orator_delete"),
    path("categories/delete/", views.delete_category, name="delete_category"),
]
