"""Blog articles for DMWM USA.

Articles reuse the site's existing accounts as authors and its R2 storage
for cover images, exactly like videos and orator portraits. An article is
publicly visible only when it is published and its publication time (if
set) has passed; drafts and scheduled pieces never leak into listings,
search or the sitemap.
"""

import math
import re
import uuid

from django.contrib.auth.models import User
from django.db import models
from django.urls import reverse
from django.utils import timezone
from django.utils.text import slugify

from videos import r2_storage


def _unique_slug(model, title, current_pk=None):
    base = (slugify(title) or "article")[:200]
    slug, i = base, 2
    qs = model.objects.filter(slug=slug)
    if current_pk:
        qs = qs.exclude(pk=current_pk)
    while qs.exists():
        slug = f"{base[:190]}-{i}"
        i += 1
        qs = model.objects.filter(slug=slug)
        if current_pk:
            qs = qs.exclude(pk=current_pk)
    return slug


class Category(models.Model):
    """A blog category (e.g. Quran and Tafsir), managed by administrators."""

    name = models.CharField(max_length=100, unique=True)
    slug = models.SlugField(max_length=120, unique=True, blank=True)
    description = models.TextField(blank=True)
    color = models.CharField(max_length=20, default="#7c3aed", help_text="Hex colour for the category chip.")
    icon = models.CharField(max_length=8, default="📖", help_text="One emoji shown on the category card.")
    order = models.PositiveIntegerField(default=0, help_text="Lower numbers appear first")
    seo_title = models.CharField(max_length=200, blank=True)
    meta_description = models.TextField(blank=True)

    class Meta:
        ordering = ["order", "name"]
        verbose_name = "Blog category"
        verbose_name_plural = "Blog categories"

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = _unique_slug(type(self), self.name, self.pk)
        super().save(*args, **kwargs)

    def get_absolute_url(self):
        return reverse("blog:list") + f"?category={self.slug}"


class Tag(models.Model):
    name = models.CharField(max_length=80, unique=True)
    slug = models.SlugField(max_length=100, unique=True, blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = _unique_slug(type(self), self.name, self.pk)
        super().save(*args, **kwargs)


def _strip_tags(html_text):
    return re.sub(r"<[^>]+>", " ", html_text or "")


class Article(models.Model):
    STATUS_DRAFT = "draft"
    STATUS_PUBLISHED = "published"
    STATUS_CHOICES = [
        (STATUS_DRAFT, "Draft"),
        (STATUS_PUBLISHED, "Published"),
    ]

    LANGUAGE_CHOICES = [
        ("en", "English"),
        ("fr", "Français"),
        ("ar", "العربية"),
        ("wo", "Wolof"),
        ("es", "Español"),
        ("it", "Italiano"),
    ]

    title = models.CharField(max_length=200)
    slug = models.SlugField(max_length=220, unique=True, blank=True)
    subtitle = models.CharField(max_length=300, blank=True)
    excerpt = models.CharField(max_length=400, blank=True, help_text="Short summary shown on cards. Leave empty to use the first words of the article.")
    # Article body as sanitized HTML (see blog.sanitize). Authors write it
    # in the dashboard editor; nothing unfiltered ever reaches readers.
    content = models.TextField(blank=True)
    cover_file_id = models.CharField(max_length=200, blank=True, default="")
    cover_url = models.URLField(max_length=500, blank=True, default="")
    author = models.ForeignKey(User, on_delete=models.CASCADE, related_name="blog_articles")
    category = models.ForeignKey(
        Category, null=True, blank=True, on_delete=models.SET_NULL, related_name="articles"
    )
    tags = models.ManyToManyField(Tag, blank=True, related_name="articles")
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=STATUS_DRAFT)
    publish_at = models.DateTimeField(
        null=True, blank=True, help_text="Leave empty to publish immediately. A future time schedules the article."
    )
    featured = models.BooleanField(default=False, help_text="Show in the featured section of the blog home page.")
    views = models.PositiveIntegerField(default=0)
    allow_comments = models.BooleanField(default=True)
    # One reference per line, e.g. "Quran 2:255" or "Sahih al-Bukhari 1".
    references = models.TextField(blank=True, help_text="One reference per line (Quran, Hadith, books, sources).")
    seo_title = models.CharField(max_length=200, blank=True)
    meta_description = models.TextField(blank=True)
    focus_keywords = models.CharField(max_length=300, blank=True, help_text="Comma-separated keywords.")
    canonical_url = models.URLField(max_length=500, blank=True)
    language = models.CharField(max_length=10, choices=LANGUAGE_CHOICES, default="en")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-publish_at", "-created_at"]

    def __str__(self):
        return self.title

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = _unique_slug(type(self), self.title, self.pk)
        if not self.excerpt:
            text = " ".join(_strip_tags(self.content).split())
            if text:
                self.excerpt = text[:400]
        super().save(*args, **kwargs)

    def get_absolute_url(self):
        return reverse("blog:detail", args=[self.slug])

    @classmethod
    def live(cls):
        """Articles visitors may see: published and due."""
        now = timezone.now()
        return cls.objects.filter(status=cls.STATUS_PUBLISHED).filter(
            models.Q(publish_at__isnull=True) | models.Q(publish_at__lte=now)
        )

    @property
    def is_live(self):
        return (
            self.status == self.STATUS_PUBLISHED
            and (self.publish_at is None or self.publish_at <= timezone.now())
        )

    @property
    def is_scheduled(self):
        return self.status == self.STATUS_PUBLISHED and (
            self.publish_at is not None and self.publish_at > timezone.now()
        )

    @property
    def cover_display_url(self):
        return r2_storage.resolve_url(self.cover_file_id, self.cover_url)

    def apply_translation(self, language):
        """Switch this instance's text fields to ``language``'s translation.

        Mutates only this in-memory instance (nothing is saved) and returns
        the language now being shown: the requested one when a translation
        exists, otherwise the article's original language.
        """
        if not language or language == self.language:
            return self.language
        translation = None
        translations = self._prefetched_objects_cache.get("translations") if hasattr(self, "_prefetched_objects_cache") else None
        if translations is not None:
            translation = next((t for t in translations if t.language == language), None)
        else:
            translation = self.translations.filter(language=language).first()
        if translation is None:
            return self.language
        self.title = translation.title or self.title
        self.subtitle = translation.subtitle or self.subtitle
        self.excerpt = translation.excerpt or self.excerpt
        self.content = translation.content or self.content
        self.references = translation.references or self.references
        self.meta_description = translation.meta_description or self.meta_description
        self.language = language
        return language

    @property
    def author_name(self):
        """The author's signing name: their full name when set, else username."""
        return self.author.get_full_name() or self.author.get_username()

    @property
    def reading_time_minutes(self):
        words = len(_strip_tags(self.content).split())
        return max(1, math.ceil(words / 200))

    @property
    def reference_list(self):
        return [line.strip() for line in self.references.splitlines() if line.strip()]

    def delete_stored_cover(self):
        if self.cover_file_id:
            try:
                r2_storage.delete_file(self.cover_file_id)
            except Exception:  # noqa: BLE001 - cleanup must never block a delete
                pass


class Bookmark(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="blog_bookmarks")
    article = models.ForeignKey(Article, on_delete=models.CASCADE, related_name="bookmarks")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["user", "article"], name="unique_article_bookmark"),
        ]


class Comment(models.Model):
    """A reader comment. Nothing is public until an administrator approves it."""

    article = models.ForeignKey(Article, on_delete=models.CASCADE, related_name="comments")
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="blog_comments")
    body = models.TextField(max_length=1000)
    is_approved = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]

    def __str__(self):
        return self.body[:60]


def _new_token():
    return uuid.uuid4().hex


class ArticleTranslation(models.Model):
    """One language's rendering of an article's text fields.

    Generated automatically when an article is published or edited (see
    ``blog.translate``); the article's own fields always hold the original
    language version, and readers simply see the row matching the language
    they chose in the site switcher — or the original when none exists yet.
    """

    article = models.ForeignKey(Article, on_delete=models.CASCADE, related_name="translations")
    language = models.CharField(max_length=10, choices=Article.LANGUAGE_CHOICES)
    title = models.CharField(max_length=200, blank=True)
    subtitle = models.CharField(max_length=300, blank=True)
    excerpt = models.CharField(max_length=400, blank=True)
    content = models.TextField(blank=True)
    references = models.TextField(blank=True)
    meta_description = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["language"]
        constraints = [
            models.UniqueConstraint(fields=["article", "language"], name="unique_article_translation"),
        ]

    def __str__(self):
        return f"{self.article.title} [{self.language}]"


class MediaItem(models.Model):
    """A picture uploaded to the blog media library.

    Authors (staff and members alike) pick from these in the editor's
    media picker instead of hunting for file URLs; administrators manage
    the whole library from the dashboard media page.
    """

    title = models.CharField(max_length=200, blank=True)
    file_id = models.CharField(max_length=200, blank=True, default="")
    url = models.URLField(max_length=500, blank=True, default="")
    uploaded_by = models.ForeignKey(
        User, null=True, blank=True, on_delete=models.SET_NULL, related_name="blog_media"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.title or self.file_id

    @property
    def display_url(self):
        return r2_storage.resolve_url(self.file_id, self.url)

    def delete_stored_file(self):
        if self.file_id:
            try:
                r2_storage.delete_file(self.file_id)
            except Exception:  # noqa: BLE001 - cleanup must never block a delete
                pass


class Subscriber(models.Model):
    email = models.EmailField(unique=True)
    token = models.CharField(max_length=64, unique=True, default=_new_token, editable=False)
    is_subscribed = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    unsubscribed_at = models.DateTimeField(null=True, blank=True)
