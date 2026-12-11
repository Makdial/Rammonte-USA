from django.contrib import admin

from .models import AskFeedback, AskInteraction


@admin.register(AskInteraction)
class AskInteractionAdmin(admin.ModelAdmin):
    list_display = ("short_question", "language", "created_at")
    list_filter = ("language", "created_at")
    search_fields = ("question", "answer")
    readonly_fields = ("question", "answer", "language", "sources", "user", "created_at")

    @admin.display(description="Question")
    def short_question(self, obj):
        return obj.question[:80]


@admin.register(AskFeedback)
class AskFeedbackAdmin(admin.ModelAdmin):
    list_display = ("interaction", "helpful", "created_at")
    list_filter = ("helpful", "created_at")
    readonly_fields = ("interaction", "helpful", "comment", "suggested_answer", "created_at")
