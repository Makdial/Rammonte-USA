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

    @property
    def biography_paragraphs(self):
        return [p.strip() for p in self.biography.split("\n\n") if p.strip()] or (
            [self.biography.strip()] if self.biography.strip() else []
        )

    @property
    def achievement_list(self):
        return [line.strip() for line in self.achievements.splitlines() if line.strip()]
