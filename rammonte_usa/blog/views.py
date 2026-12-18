"""Public blog pages and the blog section of the admin dashboard.

Everything public reads through :meth:`Article.live` so drafts and
scheduled articles can never appear in listings, search, related picks or
the sitemap. Management views reuse the dashboard's read/write staff
gates (``core.permissions``) like every other dashboard page.
"""

import json
import logging
from xml.sax.saxutils import escape as xml_escape

from django.contrib import messages
from django.contrib.auth.models import User
from django.core.paginator import Paginator
from django.db import IntegrityError
from django.db.models import Count, F, Q, Sum
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.text import slugify
from django.utils.translation import get_language
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from core.permissions import login_required, read_required, write_required
from videos import r2_storage
from videos.models import Video

from .forms import ArticleForm, CategoryForm, CommentForm, NewsletterForm
from .models import (
    Article,
    Bookmark,
    Category,
    Comment,
    MediaItem,
    Subscriber,
    Tag,
    _new_token,
)
from .sanitize import sanitize_html
from .translate import schedule_article_translation, translate_article, translations_enabled

logger = logging.getLogger(__name__)

MAX_COVER_BYTES = 12 * 1024 * 1024


def _live_qs():
    return (
        Article.live()
        .select_related("author", "category")
        .prefetch_related("tags", "translations")
    )


def _display_language(request, article):
    """The language this reader asked for: an explicit ``?lang=`` on the
    article page wins, then the site language they switched to."""
    codes = dict(Article.LANGUAGE_CHOICES)
    requested = (request.GET.get("lang") or "").strip().lower()
    if requested in codes:
        return requested
    site_language = get_language() or ""
    return site_language if site_language in codes else article.language


def _ensure_translation(article, language):
    """Generate (once) and cache the translation this reader switched to.

    Runs synchronously for the single requested language so the reader
    sees the translation immediately; afterwards it is served from the
    database like any other translation.
    """
    if language == article.language or article.translations.filter(language=language).exists():
        return
    if not translations_enabled():
        return
    try:
        translate_article(article, languages=[language])
    except Exception:  # noqa: BLE001 - fall back to the original language
        logger.exception("On-demand translation of article %s to %s failed", article.pk, language)
        return
    cache = getattr(article, "_prefetched_objects_cache", None)
    if cache:
        cache.pop("translations", None)


def _localize(articles, language=None):
    """Switch each article's text fields to the reader's language when a
    translation exists (see Article.apply_translation)."""
    language = language or get_language()
    for article in articles:
        article.apply_translation(language)
    return articles


def _paginate(request, queryset, per_page=12):
    paginator = Paginator(queryset, per_page)
    return paginator.get_page(request.GET.get("page"))


def _live_filter(prefix="articles__"):
    now = timezone.now()
    return Q(**{f"{prefix}status": Article.STATUS_PUBLISHED}) & (
        Q(**{f"{prefix}publish_at__isnull": True})
        | Q(**{f"{prefix}publish_at__lte": now})
    )


# --- Public pages ----------------------------------------------------------


def blog_list(request, category_slug=None, tag_slug=None):
    """Blog home: hero search, featured, categories, latest, most-read."""
    category_slug = category_slug or (request.GET.get("category") or "").strip()
    tag_slug = tag_slug or (request.GET.get("tag") or "").strip()
    author_name = (request.GET.get("author") or "").strip()
    query = (request.GET.get("q") or "").strip()
    sort = (request.GET.get("sort") or "newest").strip()

    articles = _live_qs()
    selected_category = None
    selected_tag = None
    if category_slug:
        selected_category = get_object_or_404(Category, slug=category_slug)
        articles = articles.filter(category=selected_category)
    if tag_slug:
        selected_tag = get_object_or_404(Tag, slug=tag_slug)
        articles = articles.filter(tags=selected_tag)
    if author_name:
        articles = articles.filter(author__username=author_name)
    if query:
        articles = articles.filter(
            Q(title__icontains=query)
            | Q(subtitle__icontains=query)
            | Q(excerpt__icontains=query)
            | Q(content__icontains=query)
            | Q(author__username__icontains=query)
            | Q(category__name__icontains=query)
            | Q(tags__name__icontains=query)
        ).distinct()

    if sort == "popular":
        articles = articles.order_by("-views", "-publish_at", "-created_at")
    elif sort == "oldest":
        articles = articles.order_by(F("publish_at").asc(nulls_last=True), "created_at")
    elif sort == "title":
        articles = articles.order_by("title")
    else:
        sort = "newest"
        articles = articles.order_by("-publish_at", "-created_at")

    filtered = bool(query or category_slug or tag_slug or author_name or sort != "newest")
    page = _paginate(request, articles)
    page_params = request.GET.copy()
    page_params.pop("page", None)
    page_qs = page_params.urlencode()

    featured = (
        []
        if filtered
        else list(_live_qs().filter(featured=True).order_by("-views")[:4])
    )
    categories = list(
        Category.objects.annotate(
            article_count=Count("articles", filter=_live_filter(), distinct=True)
        )
    )
    popular = list(_live_qs().order_by("-views")[:5])
    suggestions = list(
        _live_qs().order_by("-publish_at", "-created_at").values_list("title", flat=True)[:8]
    )
    continue_videos = list(
        Video.objects.select_related("user")
        .prefetch_related("orators")
        .order_by("-created_at")[:4]
    )

    _localize(page.object_list)
    _localize(featured)
    _localize(popular)

    return render(
        request,
        "blog/list.html",
        {
            "page": page,
            "articles": page.object_list,
            "featured": featured,
            "categories": categories,
            "popular": popular,
            "continue_videos": continue_videos,
            "suggestions": suggestions,
            "selected_category": selected_category,
            "selected_tag": selected_tag,
            "query": query,
            "author_name": author_name,
            "sort": sort,
            "filtered": filtered,
            "page_qs": page_qs,
            "newsletter_form": NewsletterForm(),
        },
    )


def _render_detail(request, article, *, preview=False):
    if article.is_live and not preview:
        Article.objects.filter(pk=article.pk).update(views=F("views") + 1)
        article.views += 1
        from dashboard.models import ActivityLog

        ActivityLog.record(
            kind=ActivityLog.KIND_READ,
            user=request.user if request.user.is_authenticated else None,
            article=article,
            request=request,
        )

    related = list(
        _live_qs()
        .filter(category=article.category_id)
        .exclude(pk=article.pk)
        .order_by("-views", "-publish_at")[:3]
    )
    if len(related) < 3:
        extra = list(
            _live_qs().exclude(pk=article.pk).exclude(pk__in=[a.pk for a in related]).order_by("-views")[: 3 - len(related)]
        )
        related.extend(extra)

    # Blog categories and video categories are separate taxonomies; link
    # them by name when a video category happens to share the blog
    # category's name, otherwise fall back to recent recordings.
    video_category = None
    if article.category_id:
        from videos.models import Category as VideoCategory

        video_category = VideoCategory.objects.filter(
            name__iexact=article.category.name
        ).first()
    if video_category is not None:
        related_videos = list(
            Video.objects.filter(categories=video_category)
            .select_related("user")
            .prefetch_related("orators")
            .order_by("-views")[:4]
        )
    else:
        related_videos = []
    if len(related_videos) < 4:
        related_videos += list(
            Video.objects.exclude(pk__in=[v.pk for v in related_videos])
            .select_related("user")
            .prefetch_related("orators")
            .order_by("-created_at")[: 4 - len(related_videos)]
        )

    # Show the article in the reader's chosen language, translating it on
    # demand the first time anyone switches to that language. This also
    # drives the reading direction and lang attributes.
    display_language = _display_language(request, article)
    if not preview:
        _ensure_translation(article, display_language)
    applied_language = article.apply_translation(display_language)
    _localize(related, display_language)
    # Older posts were saved before bare paragraphs were wrapped in <p> at
    # save time; paragraphize (and re-sanitize) at render so every article
    # reads in proper paragraphs however it was authored.
    article.content = sanitize_html(article.content)

    canonical = article.canonical_url or request.build_absolute_uri(article.get_absolute_url())
    cover = article.cover_display_url
    og_image = cover if cover.startswith("http") else request.build_absolute_uri(cover) if cover else ""
    structured = {
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": "Article",
                "headline": article.title,
                "description": article.meta_description or article.excerpt,
                "author": {"@type": "Person", "name": article.author.get_username()},
                "datePublished": article.publish_at.isoformat() if article.publish_at else article.created_at.isoformat(),
                "dateModified": article.updated_at.isoformat(),
                "mainEntityOfPage": canonical,
                **({"image": og_image} if og_image else {}),
            },
            {
                "@type": "BreadcrumbList",
                "itemListElement": [
                    {"@type": "ListItem", "position": 1, "name": "Blog", "item": request.build_absolute_uri(reverse("blog:list"))},
                    {"@type": "ListItem", "position": 2, "name": article.title, "item": canonical},
                ],
            },
        ],
    }

    comments = (
        []
        if preview
        else list(article.comments.filter(is_approved=True).select_related("user"))
    )
    bookmarked = bool(
        request.user.is_authenticated
        and Bookmark.objects.filter(user=request.user, article=article).exists()
    )
    return render(
        request,
        "blog/detail.html",
        {
            "article": article,
            "preview": preview,
            "comments": comments,
            "comment_form": CommentForm(),
            "bookmarked": bookmarked,
            "related": related,
            "related_videos": related_videos,
            "canonical_url": canonical,
            "og_image": og_image,
            "structured_data": json.dumps(structured),
            "display_language": applied_language,
            "language_options": [
                {"code": code, "label": label, "active": code == applied_language}
                for code, label in Article.LANGUAGE_CHOICES
            ],
        },
    )


def blog_detail(request, slug):
    article = get_object_or_404(_live_qs(), slug=slug)
    return _render_detail(request, article)


@login_required
def blog_bookmarks(request):
    articles = (
        _live_qs()
        .filter(bookmarks__user=request.user)
        .distinct()
        .order_by("-bookmarks__created_at")
    )
    page = _paginate(request, articles)
    _localize(page.object_list)
    return render(
        request,
        "blog/bookmarks.html",
        {"page": page, "articles": page.object_list},
    )


@require_POST
@login_required
def bookmark_toggle(request, slug):
    article = get_object_or_404(Article, slug=slug)
    bookmark, created = Bookmark.objects.get_or_create(user=request.user, article=article)
    if not created:
        bookmark.delete()
        messages.success(request, _("Removed from your bookmarks."))
    else:
        messages.success(request, _("Saved to your bookmarks."))
    target = request.POST.get("next") or article.get_absolute_url()
    if not target.startswith("/"):
        target = article.get_absolute_url()
    return redirect(target)


@require_POST
@login_required
def comment_create(request, slug):
    article = get_object_or_404(Article, slug=slug)
    if not article.allow_comments:
        messages.error(request, _("Comments are turned off for this article."))
        return redirect(article.get_absolute_url())
    form = CommentForm(request.POST)
    if form.is_valid():
        comment = form.save(commit=False)
        comment.article = article
        comment.user = request.user
        comment.save()
        messages.success(request, _("Comment submitted for approval. Thank you!"))
    else:
        messages.error(request, _("Please write something before posting."))
    return redirect(article.get_absolute_url() + "#comments")


def author_detail(request, username):
    author = get_object_or_404(User, username=username)
    articles = _live_qs().filter(author=author)
    page = _paginate(request, articles)
    _localize(page.object_list)
    return render(
        request,
        "blog/author.html",
        {
            "author_user": author,
            "author_display": author.get_full_name() or author.get_username(),
            "page": page,
            "articles": page.object_list,
        },
    )


@require_POST
def newsletter_subscribe(request):
    form = NewsletterForm(request.POST)
    if form.is_valid():
        email = form.cleaned_data["email"].lower()
        try:
            subscriber, created = Subscriber.objects.get_or_create(email=email)
        except IntegrityError:
            subscriber = Subscriber.objects.get(email=email)
            created = False
        if not subscriber.is_subscribed:
            subscriber.is_subscribed = True
            subscriber.unsubscribed_at = None
            subscriber.token = _new_token()
            subscriber.save(update_fields=["is_subscribed", "unsubscribed_at", "token"])
            created = True
        if created:
            messages.success(request, _("You're subscribed. Welcome to the DMWM USA newsletter."))
        else:
            messages.info(request, _("That email is already subscribed."))
    else:
        messages.error(request, _("Please enter a valid email address."))
    target = request.POST.get("next") or reverse("blog:list")
    if not target.startswith("/"):
        target = reverse("blog:list")
    return redirect(target + "#newsletter")


def newsletter_unsubscribe(request, token):
    subscriber = get_object_or_404(Subscriber, token=token)
    if request.method == "POST":
        subscriber.is_subscribed = False
        subscriber.unsubscribed_at = timezone.now()
        subscriber.save(update_fields=["is_subscribed", "unsubscribed_at"])
        messages.success(request, _("You've been unsubscribed."))
        return redirect("blog:list")
    return render(request, "blog/unsubscribe.html", {"subscriber": subscriber})


def sitemap_xml(request):
    base = request.build_absolute_uri("/")
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
    ]
    def add_url(path, lastmod=None):
        loc = xml_escape(request.build_absolute_uri(path))
        mod = f"<lastmod>{lastmod.date().isoformat()}</lastmod>" if lastmod else ""
        lines.append(f"<url><loc>{loc}</loc>{mod}</url>")

    add_url(reverse("blog:list"))
    for category in Category.objects.all():
        add_url(category.get_absolute_url())
    for article in Article.live().values("slug", "updated_at"):
        add_url(reverse("blog:detail", args=[article["slug"]]), article["updated_at"])
    lines.append("</urlset>")
    return HttpResponse("\n".join(lines), content_type="application/xml")


# --- Dashboard management ---------------------------------------------------


def _save_cover(request, article):
    """Store/clear the cover upload on ``article`` (unsaved).

    Returns an error message, or ``None``. The caller saves the article.
    """
    upload = request.FILES.get("cover")
    if upload:
        if upload.size and upload.size > MAX_COVER_BYTES:
            return _("That picture is too large. Please choose a smaller one.")
        raw = upload.read()
        if not raw or not r2_storage.is_image(raw):
            return _("That file is not a picture the site can show. Please choose a JPEG or PNG image.")
        try:
            result = r2_storage.upload_thumbnail(raw, upload.name or "cover", folder="blog")
        except r2_storage.StorageError as exc:
            return str(exc)
        old_file_id = article.cover_file_id
        article.cover_file_id = result["path"]
        article.cover_url = result["url"]
        if old_file_id and old_file_id != result["path"]:
            try:
                r2_storage.delete_file(old_file_id)
            except Exception:  # noqa: BLE001
                pass
        return None
    if request.POST.get("clear_cover") and article.cover_file_id:
        old_file_id = article.cover_file_id
        article.cover_file_id = ""
        article.cover_url = ""
        try:
            r2_storage.delete_file(old_file_id)
        except Exception:  # noqa: BLE001
            pass
    return None


def _apply_tags(article, tags_text):
    tags = []
    for name in (t.strip() for t in (tags_text or "").split(",")):
        if name:
            tag, _ = Tag.objects.get_or_create(name=name[:80])
            tags.append(tag)
    article.tags.set(tags)


@read_required
def manage_overview(request):
    now = timezone.now()
    stats = {
        "total": Article.objects.count(),
        "published": Article.live().count(),
        "drafts": Article.objects.filter(status=Article.STATUS_DRAFT).count(),
        "scheduled": Article.objects.filter(
            status=Article.STATUS_PUBLISHED, publish_at__gt=now
        ).count(),
        "views": Article.objects.aggregate(total=Sum("views"))["total"] or 0,
        "categories": Category.objects.count(),
        "subscribers": Subscriber.objects.filter(is_subscribed=True).count(),
        "pending_comments": Comment.objects.filter(is_approved=False).count(),
    }
    return render(
        request,
        "blog/manage.html",
        {
            "stats": stats,
            "pending_review": Article.objects.filter(status=Article.STATUS_DRAFT)
            .select_related("author", "category")
            .order_by("created_at")[:20],
            "recent_articles": Article.objects.select_related("author", "category").order_by("-updated_at")[:8],
            "most_read": Article.objects.order_by("-views")[:5],
            "active_tab": "blog",
        },
    )


@write_required
def article_create(request):
    form = ArticleForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        article = form.save(commit=False)
        error = _save_cover(request, article)
        if error:
            messages.error(request, error)
        else:
            article.save()
            form.save_m2m()
            _apply_tags(article, form.cleaned_data.get("tags_text", ""))
            messages.success(request, _("Article saved."))
            return redirect("blog:manage")
    return render(request, "blog/article_form.html", {"form": form, "article": None, "active_tab": "blog"})


@write_required
def article_edit(request, slug):
    article = get_object_or_404(Article, slug=slug)
    form = ArticleForm(request.POST or None, instance=article)
    if request.method == "POST" and form.is_valid():
        updated = form.save(commit=False)
        error = _save_cover(request, updated)
        if error:
            messages.error(request, error)
        else:
            updated.save()
            form.save_m2m()
            _apply_tags(updated, form.cleaned_data.get("tags_text", ""))
            messages.success(request, _("Article saved."))
            return redirect("blog:manage")
    return render(request, "blog/article_form.html", {"form": form, "article": article, "active_tab": "blog"})


@write_required
@require_POST
def article_delete(request, slug):
    article = get_object_or_404(Article, slug=slug)
    article.delete_stored_cover()
    article.delete()
    messages.success(request, _("Article deleted."))
    return redirect("blog:manage")


@write_required
@require_POST
def article_publish(request, slug):
    """Publish an article after review (admins only).

    A scheduled article is published immediately, not left waiting.
    """
    article = get_object_or_404(Article, slug=slug)
    now = timezone.now()
    article.status = Article.STATUS_PUBLISHED
    if article.publish_at is None or article.publish_at > now:
        article.publish_at = now
    article.save(update_fields=["status", "publish_at", "updated_at"])
    messages.success(request, _("Article published."))
    return redirect("blog:manage")


@write_required
@require_POST
def article_unpublish(request, slug):
    """Take an article back to draft so the public can no longer see it."""
    article = get_object_or_404(Article, slug=slug)
    article.status = Article.STATUS_DRAFT
    article.save(update_fields=["status", "updated_at"])
    messages.success(request, _("Article unpublished. It is now a draft."))
    return redirect("blog:manage")


@write_required
@require_POST
def article_retranslate(request, slug):
    """Regenerate this article's translations in the background."""
    article = get_object_or_404(Article, slug=slug)
    if schedule_article_translation(article.pk, force=True):
        messages.success(request, _("Translations are being updated."))
    else:
        messages.info(request, _("Translations are already being updated."))
    return redirect("blog:manage")


@write_required
def article_preview(request, slug):
    article = get_object_or_404(
        Article.objects.select_related("author", "category").prefetch_related("tags"),
        slug=slug,
    )
    return _render_detail(request, article, preview=True)


@read_required
def category_manage(request):
    categories = Category.objects.annotate(
        article_count=Count("articles", distinct=True)
    )
    return render(
        request,
        "blog/manage_categories.html",
        {"categories": categories, "active_tab": "blog"},
    )


@write_required
def category_create(request):
    form = CategoryForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, _("Category saved."))
        return redirect("blog:manage_categories")
    return render(request, "blog/category_form.html", {"form": form, "category": None, "active_tab": "blog"})


@write_required
def category_edit(request, pk):
    category = get_object_or_404(Category, pk=pk)
    form = CategoryForm(request.POST or None, instance=category)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, _("Category saved."))
        return redirect("blog:manage_categories")
    return render(request, "blog/category_form.html", {"form": form, "category": category, "active_tab": "blog"})


@write_required
@require_POST
def category_delete(request, pk):
    category = get_object_or_404(Category, pk=pk)
    category.delete()
    messages.success(request, _("Category deleted."))
    return redirect("blog:manage_categories")


@read_required
def comment_manage_blog(request):
    pending = list(
        Comment.objects.filter(is_approved=False).select_related("user", "article").order_by("created_at")[:50]
    )
    approved = list(
        Comment.objects.filter(is_approved=True).select_related("user", "article").order_by("-created_at")[:20]
    )
    return render(
        request,
        "blog/manage_comments.html",
        {"pending": pending, "approved": approved, "active_tab": "blog"},
    )


@write_required
@require_POST
def comment_approve(request, pk):
    comment = get_object_or_404(Comment, pk=pk)
    comment.is_approved = True
    comment.save(update_fields=["is_approved"])
    messages.success(request, _("Comment approved."))
    return redirect("blog:manage_comments")


@write_required
@require_POST
def comment_delete_blog(request, pk):
    comment = get_object_or_404(Comment, pk=pk)
    comment.delete()
    messages.success(request, _("Comment deleted."))
    return redirect("blog:manage_comments")


def _is_guest(request):
    from core.permissions import get_profile

    return bool(request.user.is_authenticated and get_profile(request.user).is_guest)


@login_required
def my_articles(request):
    """A signed-in visitor's own articles (staff manage theirs in the dashboard).

    Every visitor here has an account (guests are created automatically),
    and articles are signed with that account's name.
    """
    articles = (
        Article.objects.filter(author=request.user)
        .select_related("category")
        .order_by("-updated_at")
    )
    return render(
        request,
        "blog/my_articles.html",
        {"page": _paginate(request, articles), "articles": articles},
    )


def _member_form(request, instance=None):
    """Article form for members: no author choice, no status or featuring —
    publishing stays with administrators."""
    form = ArticleForm(request.POST or None, instance=instance)
    for field in ("author", "status", "featured", "publish_at"):
        form.fields.pop(field, None)
    return form


@login_required
def article_write(request):
    """Visitors write articles; they start as drafts for admin review."""
    form = _member_form(request)
    if request.method == "POST" and form.is_valid():
        article = form.save(commit=False)
        article.author = request.user
        article.status = Article.STATUS_DRAFT
        error = _save_cover(request, article)
        if error:
            messages.error(request, error)
        else:
            article.save()
            form.save_m2m()
            _apply_tags(article, form.cleaned_data.get("tags_text", ""))
            messages.success(request, _("Article submitted for review. An administrator will publish it."))
            return redirect("blog:my_articles")
    return render(request, "blog/write_form.html", {"form": form, "article": None})


@login_required
def my_article_edit(request, slug):
    article = get_object_or_404(Article, slug=slug, author=request.user)
    form = _member_form(request, instance=article)
    if request.method == "POST" and form.is_valid():
        updated = form.save(commit=False)
        error = _save_cover(request, updated)
        if error:
            messages.error(request, error)
        else:
            updated.save()
            form.save_m2m()
            _apply_tags(updated, form.cleaned_data.get("tags_text", ""))
            messages.success(request, _("Article saved."))
            return redirect("blog:my_articles")
    return render(request, "blog/write_form.html", {"form": form, "article": article})


@login_required
@require_POST
def my_article_delete(request, slug):
    article = get_object_or_404(Article, slug=slug, author=request.user)
    article.delete_stored_cover()
    article.delete()
    messages.success(request, _("Article deleted."))
    return redirect("blog:my_articles")


# --- Media library -----------------------------------------------------------


def _can_use_media(request):
    # Every signed-in visitor (guests included) may pick from and add to
    # the library; administrators curate it from the dashboard media page.
    return request.user.is_authenticated


@login_required
def reference_videos(request):
    """JSON search over this site's videos/audio for the editor's
    reference picker. External sites (e.g. fazakkirdmwm.com) are linked by
    pasting their URL in the picker instead."""
    query = (request.GET.get("q") or "").strip()
    videos = Video.objects.select_related("user").order_by("-created_at")
    if query:
        videos = videos.filter(title__icontains=query)
    items = [
        {
            "id": video.id,
            "title": video.title,
            "url": reverse("videos:detail", args=[video.id]),
            "duration": video.duration_formatted,
            "audio_only": video.is_audio_only,
        }
        for video in videos[:20]
    ]
    return JsonResponse({"items": items})


@login_required
def media_picker(request):
    """JSON list of library pictures for the editor's media picker."""
    if not _can_use_media(request):
        return JsonResponse({"error": _("Sign in to use the media library.")}, status=403)
    items = [
        {"id": item.id, "title": item.title, "url": item.display_url}
        for item in MediaItem.objects.all()[:60]
    ]
    return JsonResponse({"items": items})


@login_required
@require_POST
def media_upload(request):
    """Upload a picture into the library (picker AJAX or dashboard form)."""
    if not _can_use_media(request):
        return JsonResponse({"error": _("Sign in to use the media library.")}, status=403)
    upload = request.FILES.get("file")
    if not upload:
        return JsonResponse({"error": _("Choose a picture to upload.")}, status=400)
    if upload.size and upload.size > MAX_COVER_BYTES:
        return JsonResponse(
            {"error": _("That picture is too large. Please choose a smaller one.")}, status=400
        )
    raw = upload.read()
    if not raw or not r2_storage.is_image(raw):
        return JsonResponse(
            {"error": _("That file is not a picture the site can show. Please choose a JPEG or PNG image.")},
            status=400,
        )
    try:
        result = r2_storage.upload_thumbnail(raw, upload.name or "picture", folder="media")
    except r2_storage.StorageError as exc:
        return JsonResponse({"error": str(exc)}, status=502)
    from pathlib import Path as _Path

    item = MediaItem.objects.create(
        title=_Path(upload.name or "picture").stem[:200],
        file_id=result["path"],
        url=result["url"],
        uploaded_by=request.user,
    )
    next_url = request.POST.get("next") or ""
    if next_url.startswith("/"):
        messages.success(request, _("Picture uploaded."))
        return redirect(next_url)
    return JsonResponse(
        {"id": item.id, "title": item.title, "url": item.display_url}, status=201
    )


@read_required
def manage_media(request):
    items = MediaItem.objects.select_related("uploaded_by")[:100]
    return render(
        request,
        "blog/manage_media.html",
        {"items": items, "active_tab": "blog"},
    )


@write_required
@require_POST
def media_delete(request, pk):
    item = get_object_or_404(MediaItem, pk=pk)
    item.delete_stored_file()
    item.delete()
    messages.success(request, _("Picture deleted."))
    return redirect("blog:manage_media")


@read_required
def subscriber_list(request):
    subscribers = Subscriber.objects.order_by("-created_at")[:200]
    return render(
        request,
        "blog/manage_subscribers.html",
        {
            "subscribers": subscribers,
            "active_count": Subscriber.objects.filter(is_subscribed=True).count(),
            "active_tab": "blog",
        },
    )
