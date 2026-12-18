from django.urls import path

from . import views

app_name = "blog"

urlpatterns = [
    path("", views.blog_list, name="list"),
    path("category/<slug:category_slug>/", views.blog_list, name="category"),
    path("tag/<slug:tag_slug>/", views.blog_list, name="tag"),
    path("author/<str:username>/", views.author_detail, name="author"),
    path("bookmarks/", views.blog_bookmarks, name="bookmarks"),
    path("write/", views.article_write, name="write"),
    path("my-articles/", views.my_articles, name="my_articles"),
    path("my-articles/<slug:slug>/edit/", views.my_article_edit, name="my_article_edit"),
    path("my-articles/<slug:slug>/delete/", views.my_article_delete, name="my_article_delete"),
    path("media/", views.media_picker, name="media_picker"),
    path("references/videos/", views.reference_videos, name="reference_videos"),
    path("media/upload/", views.media_upload, name="media_upload"),
    path("bookmark/<slug:slug>/toggle/", views.bookmark_toggle, name="bookmark_toggle"),
    path("article/<slug:slug>/comment/", views.comment_create, name="comment_create"),
    path("article/<slug:slug>/", views.blog_detail, name="detail"),
    path("newsletter/subscribe/", views.newsletter_subscribe, name="newsletter_subscribe"),
    path("newsletter/unsubscribe/<str:token>/", views.newsletter_unsubscribe, name="newsletter_unsubscribe"),
    path("sitemap.xml", views.sitemap_xml, name="sitemap"),
    # Dashboard management (staff only, enforced in the views).
    path("manage/", views.manage_overview, name="manage"),
    path("manage/new/", views.article_create, name="article_create"),
    path("manage/<slug:slug>/preview/", views.article_preview, name="article_preview"),
    path("manage/<slug:slug>/edit/", views.article_edit, name="article_edit"),
    path("manage/<slug:slug>/delete/", views.article_delete, name="article_delete"),
    path("manage/<slug:slug>/publish/", views.article_publish, name="article_publish"),
    path("manage/<slug:slug>/unpublish/", views.article_unpublish, name="article_unpublish"),
    path("manage/<slug:slug>/retranslate/", views.article_retranslate, name="article_retranslate"),
    path("manage/categories/", views.category_manage, name="manage_categories"),
    path("manage/categories/new/", views.category_create, name="category_create"),
    path("manage/categories/<int:pk>/edit/", views.category_edit, name="category_edit"),
    path("manage/categories/<int:pk>/delete/", views.category_delete, name="category_delete"),
    path("manage/comments/", views.comment_manage_blog, name="manage_comments"),
    path("manage/comments/<int:pk>/approve/", views.comment_approve, name="comment_approve"),
    path("manage/comments/<int:pk>/delete/", views.comment_delete_blog, name="comment_delete"),
    path("manage/subscribers/", views.subscriber_list, name="manage_subscribers"),
    path("manage/media/", views.manage_media, name="manage_media"),
    path("manage/media/<int:pk>/delete/", views.media_delete, name="media_delete"),
]
