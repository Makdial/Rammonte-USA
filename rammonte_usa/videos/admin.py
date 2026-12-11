from django.contrib import admin

from .models import (
    Category,
    Comment,
    Playlist,
    PlaylistItem,
    SubCategory,
    SubtitleTrack,
    Video,
    VideoLike,
)


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "order")
    list_editable = ("order",)
    search_fields = ("name", "slug")
    actions = ["restore_default_categories"]

    @admin.action(description="Restore the default Fazakkir categories")
    def restore_default_categories(self, request, queryset):
        created, existing = Category.seed_defaults()
        self.message_user(
            request,
            f"{created} default categories restored, {existing} already present.",
        )


@admin.register(SubCategory)
class SubCategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "category", "order")
    list_editable = ("order",)
    list_filter = ("category",)
    search_fields = ("name", "slug", "description")
    prepopulated_fields = {"slug": ("name",)}


@admin.register(Video)
class VideoAdmin(admin.ModelAdmin):
    list_display = (
        "title",
        "user",
        "audio_status",
        "views",
        "likes",
        "dislikes",
        "created_at",
    )
    list_filter = ("created_at", "user", "audio_status", "categories", "subcategories")
    # "orators" is the reverse side of Orator.videos, so it is assigned from
    # the Orator admin page (and the upload/edit forms), not from here.
    filter_horizontal = ("categories", "subcategories")
    search_fields = ("title", "description", "user__username", "youtube_url", "zoom_url")
    readonly_fields = ("views", "likes", "dislikes", "created_at", "updated_at")
    date_hierarchy = "created_at"

    @admin.display(description="MP3")
    def audio_status(self, obj):
        return obj.get_audio_status_display() if obj.audio_status else "-"


@admin.register(VideoLike)
class VideoLikeAdmin(admin.ModelAdmin):
    list_display = ("user", "video", "value", "created_at")
    list_filter = ("value", "created_at")
    search_fields = ("user__username", "video__title")


@admin.register(SubtitleTrack)
class SubtitleTrackAdmin(admin.ModelAdmin):
    list_display = ("video", "language_code", "label", "is_lyrics", "updated_at")
    list_filter = ("language_code", "is_lyrics")
    search_fields = ("video__title", "label")


@admin.register(Comment)
class CommentAdmin(admin.ModelAdmin):
    list_display = ("user", "video", "short_body", "created_at")
    list_filter = ("created_at",)
    search_fields = ("user__username", "video__title", "body")
    date_hierarchy = "created_at"

    @admin.display(description="Comment")
    def short_body(self, obj):
        return obj.body[:60]


class PlaylistItemInline(admin.TabularInline):
    model = PlaylistItem
    extra = 0
    autocomplete_fields = ("video",)


@admin.register(Playlist)
class PlaylistAdmin(admin.ModelAdmin):
    list_display = ("title", "user", "is_public", "video_count", "updated_at")
    list_filter = ("is_public", "created_at")
    search_fields = ("title", "user__username")
    inlines = (PlaylistItemInline,)

    @admin.display(description="Videos")
    def video_count(self, obj):
        return obj.items.count()


@admin.register(PlaylistItem)
class PlaylistItemAdmin(admin.ModelAdmin):
    list_display = ("playlist", "video", "position", "added_at")
    search_fields = ("playlist__title", "video__title")
