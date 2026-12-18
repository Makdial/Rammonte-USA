"""Private conversations between members (and with administrators).

Messages may carry text, an audio recording/file, and a link (to a video,
a blog article, or anywhere else). Everything here is temporary by
design: messages older than ``RETENTION_DAYS`` are erased and emptied
threads removed — see :meth:`Thread.purge_old` — so the Messagerie
resets itself every two weeks.
"""

from django.conf import settings
from django.db import models
from django.utils import timezone

from videos import r2_storage

RETENTION_DAYS = 14


class Thread(models.Model):
    participants = models.ManyToManyField(
        settings.AUTH_USER_MODEL, related_name="messagerie_threads"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]

    def __str__(self):
        names = ", ".join(u.get_username() for u in self.participants.all())
        return f"Thread: {names}"

    def other_participant(self, user):
        for participant in self.participants.all():
            if participant.pk != user.pk:
                return participant
        return None

    def unread_count_for(self, user):
        mark = self.read_marks.filter(user=user).first()
        qs = self.messages.exclude(sender=user)
        if mark:
            qs = qs.filter(created_at__gt=mark.last_read_at)
        else:
            qs = qs.all()
        return qs.count()

    def mark_read(self, user):
        ReadMark.objects.update_or_create(
            thread=self, user=user, defaults={"last_read_at": timezone.now()}
        )

    @classmethod
    def direct_between(cls, user_a, user_b):
        """The existing two-person thread for a pair, if there is one.

        Checked in Python rather than with a Count annotation: annotating
        over the same joins used by the two filters miscounts participants
        and never matches, which created a duplicate thread on every tap.
        """
        pair = {user_a.pk, user_b.pk}
        candidates = (
            cls.objects.filter(participants=user_a)
            .filter(participants=user_b)
            .prefetch_related("participants")
        )
        for thread in candidates:
            if {u.pk for u in thread.participants.all()} == pair:
                return thread
        return None

    @classmethod
    def purge_old(cls, days=RETENTION_DAYS):
        """Erase messages older than ``days`` and any threads left empty.

        Returns ``(messages_deleted, threads_deleted)``.
        """
        cutoff = timezone.now() - timezone.timedelta(days=days)
        old = Message.objects.filter(created_at__lt=cutoff)
        audio_paths = list(
            old.exclude(audio_file_id="").values_list("audio_file_id", flat=True)
        ) + list(old.exclude(image_file_id="").values_list("image_file_id", flat=True)) + list(
            old.exclude(video_file_id="").values_list("video_file_id", flat=True)
        )
        messages_deleted, _ = old.delete()
        for path in audio_paths:
            try:
                r2_storage.delete_file(path)
            except Exception:  # noqa: BLE001 - cleanup must never block the purge
                pass
        threads_deleted, _ = cls.objects.filter(messages__isnull=True).delete()
        return messages_deleted, threads_deleted


class Message(models.Model):
    thread = models.ForeignKey(Thread, on_delete=models.CASCADE, related_name="messages")
    sender = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="sent_messages"
    )
    body = models.TextField(blank=True, max_length=2000)
    audio_file_id = models.CharField(max_length=200, blank=True, default="")
    audio_url = models.URLField(max_length=500, blank=True, default="")
    image_file_id = models.CharField(max_length=200, blank=True, default="")
    image_url = models.URLField(max_length=500, blank=True, default="")
    video_file_id = models.CharField(max_length=200, blank=True, default="")
    video_url = models.URLField(max_length=500, blank=True, default="")
    link_url = models.URLField(max_length=500, blank=True, default="")
    link_title = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]

    def __str__(self):
        return self.body[:60] or f"Message {self.pk}"

    @property
    def audio_display_url(self):
        return r2_storage.resolve_url(self.audio_file_id, self.audio_url)

    @property
    def image_display_url(self):
        return r2_storage.resolve_url(self.image_file_id, self.image_url)

    @property
    def video_display_url(self):
        return r2_storage.resolve_url(self.video_file_id, self.video_url)

    def delete_stored_audio(self):
        for file_id in (self.audio_file_id, self.image_file_id, self.video_file_id):
            if file_id:
                try:
                    r2_storage.delete_file(file_id)
                except Exception:  # noqa: BLE001
                    pass


class ReadMark(models.Model):
    thread = models.ForeignKey(Thread, on_delete=models.CASCADE, related_name="read_marks")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="messagerie_read_marks"
    )
    last_read_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["thread", "user"], name="unique_thread_readmark"),
        ]
