from django.contrib import admin

from .models import Message, Thread


class MessageInline(admin.TabularInline):
    model = Message
    extra = 0
    readonly_fields = ("sender", "created_at")


@admin.register(Thread)
class ThreadAdmin(admin.ModelAdmin):
    list_display = ("id", "participants_names", "updated_at")
    inlines = [MessageInline]
    filter_horizontal = ("participants",)

    def participants_names(self, obj):
        return ", ".join(u.get_username() for u in obj.participants.all())

    participants_names.short_description = "Participants"


@admin.register(Message)
class MessageAdmin(admin.ModelAdmin):
    list_display = ("id", "thread", "sender", "created_at")
    list_filter = ("created_at",)
