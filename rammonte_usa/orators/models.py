from django.db import models
from django.urls import reverse


class Orator(models.Model):
    """A speaker whose talks are preserved on the site (see fazakkirdmwm.com/orators/).

    Videos are linked explicitly by administrators — on the upload/edit forms,
    in Django admin, or in this model's admin page — so a profile shows
    exactly the talks that orator gave.
    """

    name = models.CharField(max_length=200, unique=True)
    slug = models.SlugField(max_length=120, unique=True)
    tagline = models.CharField(max_length=300, blank=True)
    summary = models.TextField(blank=True)
    # One paragraph per line/blank line; rendered as separate <p> elements.
    biography = models.TextField(blank=True, help_text="One paragraph per block.")
    # One achievement per line.
    achievements = models.TextField(blank=True, help_text="One achievement per line.")
    wikipedia_url = models.URLField(max_length=500, blank=True)
    # Static-files path of the portrait, e.g. "img/orators/sy-al-maktoum.jpg".
    # Left blank it defaults to img/orators/<slug>.jpg.
    image = models.CharField(
        max_length=300,
        blank=True,
        help_text="Portrait path under static/, e.g. img/orators/sy-al-maktoum.jpg.",
    )
    # An uploaded profile photo in object storage (R2), like video
    # thumbnails. When set it wins over the static portrait path above, so
    # an administrator can change the photo from the dashboard without a
    # redeploy.
    profile_photo_file_id = models.CharField(
        max_length=200, blank=True, default="", help_text="Uploaded profile photo (storage path)."
    )
    profile_photo_url = models.URLField(
        max_length=500, blank=True, default="", help_text="Stored URL of the uploaded profile photo."
    )
    order = models.PositiveIntegerField(default=0, help_text="Lower numbers appear first")
    videos = models.ManyToManyField(
        "videos.Video",
        blank=True,
        related_name="orators",
        help_text="Talks by this orator.",
    )

    class Meta:
        ordering = ["order", "name"]

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse("orators:detail", args=[self.slug])

    @property
    def image_path(self):
        return self.image or f"img/orators/{self.slug}.jpg"

    def delete(self, *args, **kwargs):
        # Remove the uploaded photo from storage with the orator, so a
        # deleted profile does not leave its picture behind in the bucket.
        if self.profile_photo_file_id:
            try:
                from videos.r2_storage import delete_file

                delete_file(self.profile_photo_file_id)
            except Exception:  # noqa: BLE001 - cleanup must never block a delete
                pass
        return super().delete(*args, **kwargs)

    @property
    def portrait_url(self):
        """URL of the portrait, or "" when no portrait file exists.

        An uploaded profile photo wins; otherwise the static portrait is
        used. Orators created by writing a name on an upload form may have
        neither, and ``{% static %}`` raises under the manifest staticfiles
        storage instead of 404ing — so templates must not render
        ``image_path`` directly. "", and the template shows the initials
        fallback instead.
        """
        if self.profile_photo_file_id or self.profile_photo_url:
            from videos.r2_storage import resolve_url

            return resolve_url(self.profile_photo_file_id, self.profile_photo_url)
        from django.contrib.staticfiles import finders
        from django.contrib.staticfiles.storage import staticfiles_storage
        from django.templatetags.static import get_static_prefix

        if not finders.find(self.image_path):
            return ""
        try:
            return staticfiles_storage.url(self.image_path)
        except (OSError, ValueError):
            return f"{get_static_prefix()}{self.image_path}"

    @property
    def initials(self):
        """First letters of the first and last name words, for avatar fallbacks
        when an orator has no portrait file (e.g. one created by writing a
        name on an upload form)."""
        words = self.name.split()
        if not words:
            return "?"
        if len(words) == 1:
            return words[0][:2].upper()
        return (words[0][0] + words[-1][0]).upper()

    @property
    def featured_media(self):
        """Latest video/audio talks attached by the list view (newest first)."""
        return getattr(self, "_featured_media", [])

    @featured_media.setter
    def featured_media(self, value):
        self._featured_media = value

    @property
    def biography_paragraphs(self):
        return [p.strip() for p in self.biography.split("\n\n") if p.strip()] or (
            [self.biography.strip()] if self.biography.strip() else []
        )

    @property
    def achievement_list(self):
        return [line.strip() for line in self.achievements.splitlines() if line.strip()]
