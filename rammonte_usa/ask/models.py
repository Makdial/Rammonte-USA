from django.conf import settings
from django.db import models


class AskInteraction(models.Model):
    """One question put to Ask DMWM and the answer it was given."""

    question = models.TextField()
    answer = models.TextField(blank=True)
    language = models.CharField(max_length=10, blank=True)
    # Cited site content the answer relied on: [{kind, title, url, excerpt}]
    sources = models.JSONField(default=list, blank=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="ask_interactions",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.question[:80]


class AskFeedback(models.Model):
    """Was an answer helpful? Optionally with a correction from the visitor."""

    interaction = models.ForeignKey(
        AskInteraction, on_delete=models.CASCADE, related_name="feedback"
    )
    helpful = models.BooleanField(default=True)
    comment = models.TextField(blank=True)
    suggested_answer = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{'helpful' if self.helpful else 'not helpful'}: {self.interaction_id}"
