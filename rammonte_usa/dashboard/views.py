"""Views for the administrator dashboard.

The dashboard groups the things an administrator needs in one place: the media
library, the users, the comments and how much room is left in the storage.
Deletes here reuse the existing ``videos`` endpoints so every removal is
reflected in the database and in Cloudflare R2.
"""
from __future__ import annotations

import datetime
import json
import logging

from django.utils import timezone

from django.contrib import messages
from django.contrib.auth.models import User
from django.db import IntegrityError, transaction
from django.db.models import Count, Max, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.text import slugify
from django.utils.translation import gettext, gettext as _
from django.views.decorators.http import require_POST

from core.permissions import login_required, read_required, user_can_write, write_required
from videos import r2_storage
from videos.audio_tasks import (
    audio_sweep_status,
    eligible_audio_queryset,
    start_audio_sweep,
)
from orators.models import Orator
from videos.models import (
    Category,
    Comment,
    SubCategory,
    Video,
    VideoCategoryOrder,
    VideoSubcategoryOrder,
    apply_scope_order,
)
from videos.sorting import apply_sort, sort_options
from videos.transcription import (
    audio_sweep_status as subtitle_sweep_status,
    subtitle_progress,
    start_subtitle_sweep,
)

from .models import ActivityLog, StorageMonitor, VisitorPresence
from .notifications import send_test_email
from .storage import build_report, check_and_notify, format_bytes

logger = logging.getLogger(__name__)


def _audio_badge(video) -> tuple[str, str]:
    """Return ``(label, css_class)`` describing a video's MP3 state."""
    if video.has_audio:
        return _("Ready"), "badge-ok"
    if video.audio_status == "processing":
        return _("Generating"), "badge-warning"
    if video.audio_status == "failed":
        return _("Failed"), "badge-critical"
    if video.audio_status == "none":
        return _("No audio track"), "muted"
    return _("Not generated"), "muted"


def _caption_badge(video) -> tuple[str, str]:
    """Return ``(label, css_class)`` describing a video's captions.

    The languages are named, so the dashboard shows what a video actually has
    rather than only that something happened.
    """
    codes = sorted(
        code for code in video.subtitle_tracks.values_list("language_code", flat=True)
    )
    if codes:
        # Lyrics ride along with the source language, so list them last.
        named = [code for code in codes if code != "lyrics"]
        if "lyrics" in codes:
            named.append(_("lyrics"))
        return ", ".join(named), "badge-ok"
    if video.auto_subtitle_status == "processing":
        return _("Working"), "badge-warning"
    if video.auto_subtitle_status == "failed":
        return _("Failed"), "badge-critical"
    return _("None"), "muted"


def _to_int(value, default: int) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def _gb_to_bytes(value, default: int) -> int:
    """Interpret a user supplied value as a number of gigabytes."""
    try:
        gigabytes = float(str(value).strip())
    except (TypeError, ValueError):
        return default
    if gigabytes <= 0:
        return default
    return int(gigabytes * 1024 ** 3)


@read_required
def categories(request):
    """Dashboard page for managing video categories.

    Read-only staff can see the list; read & write staff can create a
    category, or edit one by posting its id with the form (the page reuses a
    single form for both, filling it in when "Edit" is clicked).
    """
    if request.method == "POST":
        if not user_can_write(request.user):
            messages.error(request, _("Only administrators can manage categories."))
            return redirect("dashboard:categories")

        category_id = (request.POST.get("id") or "").strip()
        name = (request.POST.get("name") or "").strip()
        slug = slugify(request.POST.get("slug") or name)
        description = (request.POST.get("description") or "").strip()
        order = _to_int(request.POST.get("order"), 0)

        if not name or not slug:
            messages.error(request, _("Give the category a name and a slug."))
            return redirect("dashboard:categories")

        clash = Category.objects.filter(Q(slug=slug) | Q(name=name))
        if category_id:
            clash = clash.exclude(pk=category_id)
        if clash.exists():
            messages.error(
                request, _("A category with that name or slug already exists.")
            )
            return redirect("dashboard:categories")

        try:
            if category_id:
                category = Category.objects.get(pk=category_id)
                category.name = name
                category.slug = slug
                category.description = description
                category.order = order
                category.save()
                messages.success(request, _("Category updated."))
            else:
                Category.objects.create(
                    name=name, slug=slug, description=description, order=order
                )
                messages.success(request, _("Category created."))
        except (Category.DoesNotExist, IntegrityError, ValueError):
            messages.error(request, _("That category could not be saved."))
        return redirect("dashboard:categories")

    category_list = Category.objects.annotate(
        video_count=Count("videos")
    ).order_by("order", "name")

    subcategory_list = (
        SubCategory.objects.select_related("category")
        .annotate(video_count=Count("videos"))
        .order_by("category__order", "category__name", "order", "name")
    )

    return render(
        request,
        "dashboard/categories.html",
        {
            "category_list": category_list,
            "subcategory_list": subcategory_list,
            "active_tab": "categories",
        },
    )


@write_required
@require_POST
def restore_default_categories(request):
    """Bring back the default Fazakkir categories an admin may have deleted.

    Existing categories (including ones created in the dashboard) and their
    video assignments are left exactly as they are.
    """
    created, _existing = Category.seed_defaults()
    if created:
        messages.success(
            request,
            _("%(created)s of the default categories were missing and have been brought back.")
            % {"created": created},
        )
    else:
        messages.success(request, _("All default Fazakkir categories are already there."))
    return redirect("dashboard:categories")


@write_required
def category_edit(request, category_id):
    """Edit one category on its own page (read & write staff only)."""
    category = get_object_or_404(Category, pk=category_id)

    if request.method == "POST":
        name = (request.POST.get("name") or "").strip()
        slug = slugify(request.POST.get("slug") or name)
        description = (request.POST.get("description") or "").strip()
        order = _to_int(request.POST.get("order"), 0)

        if not name or not slug:
            messages.error(request, _("Give the category a name and a slug."))
            return redirect("dashboard:category_edit", category_id=category.id)

        clash = Category.objects.filter(Q(slug=slug) | Q(name=name)).exclude(
            pk=category.id
        )
        if clash.exists():
            messages.error(
                request, _("A category with that name or slug already exists.")
            )
            return redirect("dashboard:category_edit", category_id=category.id)

        category.name = name
        category.slug = slug
        category.description = description
        category.order = order
        try:
            category.save()
        except IntegrityError:
            messages.error(request, _("That category could not be saved."))
            return redirect("dashboard:category_edit", category_id=category.id)
        messages.success(request, _("Category updated."))
        return redirect("dashboard:categories")

    return render(
        request,
        "dashboard/category_edit.html",
        {"category": category, "active_tab": "categories"},
    )


@write_required
@require_POST
def delete_category(request):
    """Delete a category. Videos are kept; they just lose the category.

    The dashboard script posts with ``via=ajax`` and gets JSON back; a plain
    form post (no JavaScript) redirects to the list with a message instead.
    """
    ajax = request.POST.get("via") == "ajax"

    def fail(message, status):
        if ajax:
            return JsonResponse({"success": False, "error": message}, status=status)
        messages.error(request, message)
        return redirect("dashboard:categories")

    category_id = request.POST.get("id")
    if not category_id:
        try:
            payload = json.loads(request.body or "{}")
        except (TypeError, ValueError):
            payload = {}
        if isinstance(payload, dict):
            category_id = payload.get("id")
    if not category_id:
        return fail(_("Category ID required."), 400)

    try:
        Category.objects.get(id=category_id).delete()
    except Category.DoesNotExist:
        return fail(_("Category not found."), 404)
    except (TypeError, ValueError):
        return fail(_("Invalid category."), 400)

    if ajax:
        return JsonResponse({"success": True, "message": _("Category deleted.")})
    messages.success(request, _("Category deleted."))
    return redirect("dashboard:categories")


@write_required
@require_POST
def subcategory_create(request):
    """Create an (optional) subcategory under the chosen category."""
    try:
        category = Category.objects.get(pk=request.POST.get("category_id"))
    except (Category.DoesNotExist, TypeError, ValueError):
        messages.error(request, _("Choose a category for this subcategory."))
        return redirect("dashboard:categories")

    name = (request.POST.get("name") or "").strip()
    slug = slugify(request.POST.get("slug") or name)
    if not name or not slug:
        messages.error(request, _("Give the subcategory a name and a slug."))
        return redirect("dashboard:categories")

    clash = SubCategory.objects.filter(category=category).filter(
        Q(slug=slug) | Q(name=name)
    )
    if clash.exists():
        messages.error(
            request,
            _("A subcategory with that name or slug already exists in this category."),
        )
        return redirect("dashboard:categories")

    try:
        SubCategory.objects.create(
            category=category,
            name=name,
            slug=slug,
            description=(request.POST.get("description") or "").strip(),
            order=_to_int(request.POST.get("order"), 0),
        )
    except IntegrityError:
        messages.error(
            request,
            _("A subcategory with that name or slug already exists in this category."),
        )
        return redirect("dashboard:categories")
    messages.success(request, _("Subcategory created."))
    return redirect("dashboard:categories")


@write_required
def subcategory_edit(request, subcategory_id):
    """Edit one subcategory on its own page, including moving it to another category."""
    subcategory = get_object_or_404(SubCategory, pk=subcategory_id)

    if request.method == "POST":
        try:
            category = Category.objects.get(pk=request.POST.get("category_id"))
        except (Category.DoesNotExist, TypeError, ValueError):
            messages.error(request, _("Choose a category for this subcategory."))
            return redirect("dashboard:subcategory_edit", subcategory_id=subcategory.id)

        name = (request.POST.get("name") or "").strip()
        slug = slugify(request.POST.get("slug") or name)
        if not name or not slug:
            messages.error(request, _("Give the subcategory a name and a slug."))
            return redirect("dashboard:subcategory_edit", subcategory_id=subcategory.id)

        clash = (
            SubCategory.objects.filter(category=category)
            .filter(Q(slug=slug) | Q(name=name))
            .exclude(pk=subcategory.id)
        )
        if clash.exists():
            messages.error(
                request,
                _("A subcategory with that name or slug already exists in this category."),
            )
            return redirect("dashboard:subcategory_edit", subcategory_id=subcategory.id)

        subcategory.category = category
        subcategory.name = name
        subcategory.slug = slug
        subcategory.description = (request.POST.get("description") or "").strip()
        subcategory.order = _to_int(request.POST.get("order"), 0)
        try:
            subcategory.save()
        except IntegrityError:
            messages.error(
                request,
                _("A subcategory with that name or slug already exists in this category."),
            )
            return redirect("dashboard:subcategory_edit", subcategory_id=subcategory.id)
        messages.success(request, _("Subcategory updated."))
        return redirect("dashboard:categories")

    return render(
        request,
        "dashboard/subcategory_edit.html",
        {
            "subcategory": subcategory,
            "categories": Category.objects.order_by("order", "name"),
            "active_tab": "categories",
        },
    )


@write_required
@require_POST
def subcategory_delete(request):
    """Delete a subcategory. Videos are kept; they just lose it."""
    ajax = request.POST.get("via") == "ajax"

    def fail(message, status):
        if ajax:
            return JsonResponse({"success": False, "error": message}, status=status)
        messages.error(request, message)
        return redirect("dashboard:categories")

    subcategory_id = request.POST.get("id")
    if not subcategory_id:
        return fail(_("Subcategory ID required."), 400)

    try:
        SubCategory.objects.get(id=subcategory_id).delete()
    except SubCategory.DoesNotExist:
        return fail(_("Subcategory not found."), 404)
    except (TypeError, ValueError):
        return fail(_("Invalid subcategory."), 400)

    if ajax:
        return JsonResponse({"success": True, "message": _("Subcategory deleted.")})
    messages.success(request, _("Subcategory deleted."))
    return redirect("dashboard:categories")


MAX_ORATOR_PHOTO_BYTES = 12 * 1024 * 1024  # 12 MB, like video thumbnails


def _save_orator_portrait(request, orator):
    """Apply an uploaded profile photo (or its removal) to ``orator``.

    Returns an error message to show the administrator, or ``None`` when
    the photo was stored (or no photo field was submitted). The picture
    goes to object storage like thumbnails; an administrator never has to
    redeploy the site to change a portrait.
    """
    upload = request.FILES.get("portrait")
    if upload:
        if upload.size and upload.size > MAX_ORATOR_PHOTO_BYTES:
            return _("That picture is too large. Please choose a smaller one.")
        raw = upload.read()
        if not raw or not r2_storage.is_image(raw):
            return _("That file is not a picture the site can show. Please choose a JPEG or PNG image.")
        try:
            result = r2_storage.upload_thumbnail(
                raw, upload.name or "portrait", folder="orators"
            )
        except r2_storage.StorageError as exc:
            return str(exc)
        old_file_id = orator.profile_photo_file_id
        orator.profile_photo_file_id = result["path"]
        orator.profile_photo_url = result["url"]
        orator.save(update_fields=["profile_photo_file_id", "profile_photo_url"])
        if old_file_id and old_file_id != result["path"]:
            try:
                r2_storage.delete_file(old_file_id)
            except Exception:  # noqa: BLE001 - cleanup must never block the save
                pass
        return None

    if request.POST.get("clear_portrait") and orator.profile_photo_file_id:
        old_file_id = orator.profile_photo_file_id
        orator.profile_photo_file_id = ""
        orator.profile_photo_url = ""
        orator.save(update_fields=["profile_photo_file_id", "profile_photo_url"])
        try:
            r2_storage.delete_file(old_file_id)
        except Exception:  # noqa: BLE001 - cleanup must never block the save
            pass
    return None


@read_required
def orators(request):
    """Dashboard page for managing orators (add new ones, see their totals).

    Read-only staff can see the list; read & write staff can also create an
    orator here and edit or delete any of them.
    """
    if request.method == "POST":
        if not user_can_write(request.user):
            messages.error(request, _("Only administrators can manage orators."))
            return redirect("dashboard:orators")

        name = (request.POST.get("name") or "").strip()
        slug = slugify(request.POST.get("slug") or name)
        if not name:
            messages.error(request, _("Give the orator a name."))
            return redirect("dashboard:orators")

        clash = Orator.objects.filter(Q(slug=slug) | Q(name=name))
        if clash.exists():
            messages.error(
                request, _("An orator with that name or slug already exists.")
            )
            return redirect("dashboard:orators")

        try:
            orator = Orator.objects.create(
                name=name,
                slug=slug,
                tagline=(request.POST.get("tagline") or "").strip(),
                summary=(request.POST.get("summary") or "").strip(),
                biography=(request.POST.get("biography") or "").strip(),
                achievements=(request.POST.get("achievements") or "").strip(),
                wikipedia_url=(request.POST.get("wikipedia_url") or "").strip(),
                image=(request.POST.get("image") or "").strip(),
                order=_to_int(request.POST.get("order"), 0),
            )
        except IntegrityError:
            messages.error(
                request, _("An orator with that name or slug already exists.")
            )
            return redirect("dashboard:orators")
        photo_error = _save_orator_portrait(request, orator)
        if photo_error:
            messages.error(request, photo_error)
            return redirect("dashboard:orators")
        messages.success(request, _("Orator created."))
        return redirect("dashboard:orators")

    orator_list = Orator.objects.annotate(video_count=Count("videos")).order_by(
        "order", "name"
    )
    return render(
        request,
        "dashboard/orators.html",
        {"orator_list": orator_list, "active_tab": "orators"},
    )


@write_required
def orator_edit(request, orator_id):
    """Edit one orator on its own page (read & write staff only)."""
    orator = get_object_or_404(Orator, pk=orator_id)

    if request.method == "POST":
        name = (request.POST.get("name") or "").strip()
        slug = slugify(request.POST.get("slug") or name)
        if not name:
            messages.error(request, _("Give the orator a name."))
            return redirect("dashboard:orator_edit", orator_id=orator.id)

        clash = Orator.objects.filter(Q(slug=slug) | Q(name=name)).exclude(
            pk=orator.id
        )
        if clash.exists():
            messages.error(
                request, _("An orator with that name or slug already exists.")
            )
            return redirect("dashboard:orator_edit", orator_id=orator.id)

        orator.name = name
        orator.slug = slug
        orator.tagline = (request.POST.get("tagline") or "").strip()
        orator.summary = (request.POST.get("summary") or "").strip()
        orator.biography = (request.POST.get("biography") or "").strip()
        orator.achievements = (request.POST.get("achievements") or "").strip()
        orator.wikipedia_url = (request.POST.get("wikipedia_url") or "").strip()
        orator.image = (request.POST.get("image") or "").strip()
        orator.order = _to_int(request.POST.get("order"), 0)
        try:
            orator.save()
        except IntegrityError:
            messages.error(
                request, _("An orator with that name or slug already exists.")
            )
            return redirect("dashboard:orator_edit", orator_id=orator.id)
        photo_error = _save_orator_portrait(request, orator)
        if photo_error:
            messages.error(request, photo_error)
            return redirect("dashboard:orator_edit", orator_id=orator.id)
        messages.success(request, _("Orator updated."))
        return redirect("dashboard:orators")

    return render(
        request,
        "dashboard/orator_edit.html",
        {"orator": orator, "active_tab": "orators"},
    )


@write_required
@require_POST
def orator_delete(request):
    """Delete an orator. Videos are kept; they just lose this orator."""
    ajax = request.POST.get("via") == "ajax"

    def fail(message, status):
        if ajax:
            return JsonResponse({"success": False, "error": message}, status=status)
        messages.error(request, message)
        return redirect("dashboard:orators")

    orator_id = request.POST.get("id")
    if not orator_id:
        return fail(_("Orator ID required."), 400)

    try:
        Orator.objects.get(id=orator_id).delete()
    except Orator.DoesNotExist:
        return fail(_("Orator not found."), 404)
    except (TypeError, ValueError):
        return fail(_("Invalid orator."), 400)

    if ajax:
        return JsonResponse({"success": True, "message": _("Orator deleted.")})
    messages.success(request, _("Orator deleted."))
    return redirect("dashboard:orators")


@read_required
def home(request):
    # Measure *and* refresh the alert state whenever an administrator looks at
    # the dashboard, so freeing space re-arms the email notification.
    report = check_and_notify()
    monitor = StorageMonitor.load()

    # Enhanced statistics
    stats = {
        "videos": Video.objects.count(),
        "users": User.objects.exclude(profile__is_guest=True).count(),
        "comments": Comment.objects.count(),
        "objects": report.object_count,
        "categories": Category.objects.count(),
        "total_views_today": ActivityLog.objects.filter(
            kind=ActivityLog.KIND_VIEW,
            created_at__gte=timezone.now() - datetime.timedelta(days=1)
        ).count(),
        "total_audio_plays_today": ActivityLog.objects.filter(
            kind=ActivityLog.KIND_AUDIO,
            created_at__gte=timezone.now() - datetime.timedelta(days=1)
        ).count(),
    }

    return render(
        request,
        "dashboard/home.html",
        {
            "report": report,
            "monitor": monitor,
            "stats": stats,
            "top_videos": report.videos[:8],
            "media_used_display": format_bytes(report.media_used),
            "media_quota_display": format_bytes(report.media_quota),
            "media_free_display": format_bytes(report.media_free),
            "db_size_display": format_bytes(report.db_size),
            "db_quota_display": format_bytes(report.db_quota),
            "db_free_display": format_bytes(report.db_free),
            "orphan_display": format_bytes(report.orphan_bytes),
            "quota_gb": round(report.media_quota / 1024 ** 3, 2),
            "db_quota_gb": round(report.db_quota / 1024 ** 3, 2),
            "active_tab": "home",
        },
    )


@read_required
def video_manage(request):
    report = build_report()
    query = (request.GET.get("q") or "").strip()

    videos = Video.objects.select_related("user").annotate(
        comment_total=Count("comments")
    )
    if query:
        videos = videos.filter(
            Q(title__icontains=query) | Q(user__username__icontains=query)
        )
    videos, sort_key = apply_sort(videos, request.GET.get("sort"))
    subcategory_list = SubCategory.objects.select_related("category").order_by(
        "category__order", "category__name", "order", "name"
    )

    rows = []
    for video in videos:
        paths = [video.file_id, video.thumbnail_file_id, video.audio_file_id]
        total = sum(report.sizes.get(path, 0) for path in paths if path)
        audio_label, audio_class = _audio_badge(video)
        caption_label, caption_class = _caption_badge(video)
        rows.append(
            {
                "video": video,
                "bytes": total,
                "size_display": format_bytes(total),
                "comment_total": video.comment_total,
                "audio_label": audio_label,
                "audio_class": audio_class,
                "caption_label": caption_label,
                "caption_class": caption_class,
            }
        )

    return render(
        request,
        "dashboard/videos.html",
        {
            "report": report,
            "rows": rows,
            "query": query,
            "sort": sort_key,
            "sort_options": sort_options(),
            "categories": Category.objects.order_by("order", "name"),
            "subcategory_list": subcategory_list,
            "total_videos": len(rows),
            "missing_audio": eligible_audio_queryset().count(),
            "no_audio_count": Video.objects.filter(audio_status="none").count(),
            "active_tab": "videos",
        },
    )


@write_required
@require_POST
def bulk_categorize(request):
    """Categorize many existing videos at once from the Videos page.

    ``action=add`` adds the chosen category/subcategory, ``replace`` sets
    exactly the chosen ones, and ``remove`` takes the chosen ones away.
    A subcategory always implies its parent category.
    """
    ids = []
    for raw in request.POST.getlist("video_ids"):
        try:
            ids.append(int(raw))
        except (TypeError, ValueError):
            continue
    videos = Video.objects.filter(id__in=ids)
    if not videos.exists():
        messages.error(request, _("Select at least one video."))
        return redirect("dashboard:videos")

    action = request.POST.get("action") or "add"
    if action not in ("add", "replace", "remove"):
        action = "add"

    category = Category.objects.filter(pk=request.POST.get("category_id")).first()
    subcategory = (
        SubCategory.objects.select_related("category")
        .filter(pk=request.POST.get("subcategory_id"))
        .first()
    )
    if not category and not subcategory:
        messages.error(request, _("Choose a category or a subcategory first."))
        return redirect("dashboard:videos")

    count = videos.count()
    for video in videos:
        if action == "add":
            if category:
                video.categories.add(category)
            if subcategory:
                video.subcategories.add(subcategory)
                video.categories.add(subcategory.category)
        elif action == "replace":
            category_ids = set()
            if category:
                category_ids.add(category.id)
            if subcategory:
                category_ids.add(subcategory.category_id)
            video.subcategories.set([subcategory] if subcategory else [])
            video.categories.set(category_ids)
        else:  # remove
            if subcategory:
                video.subcategories.remove(subcategory)
            if category:
                # A subcategory without its parent category would be orphaned.
                video.subcategories.remove(*category.subcategories.all())
                video.categories.remove(category)

    messages.success(request, _("%(count)s videos updated.") % {"count": count})
    return redirect("dashboard:videos")


@read_required
def video_order(request):
    """Let an administrator arrange the order of the home page.

    The rows are listed in exactly the order visitors see, so what is dragged
    here is what everybody gets.
    """
    videos = Video.objects.all()
    return render(
        request,
        "dashboard/order.html",
        {
            "videos": videos,
            "total_videos": videos.count(),
            "active_tab": "order",
        },
    )


@write_required
@require_POST
def video_order_save(request):
    """Store the order the administrator dropped the rows into."""
    try:
        payload = json.loads(request.body or "[]")
    except (TypeError, ValueError):
        payload = None

    if not isinstance(payload, list) or not payload:
        return JsonResponse(
            {"success": False, "error": _("Nothing to reorder.")}, status=400
        )

    # Only rows that really exist may be numbered, and each at most once, so a
    # hand-written request cannot renumber a video that was not on the page.
    by_id = {str(video.id): video for video in Video.objects.all()}
    ordered = []
    seen = set()
    for raw in payload:
        key = str(raw)
        if key in by_id and key not in seen:
            seen.add(key)
            ordered.append(by_id[key])

    if not ordered:
        return JsonResponse(
            {"success": False, "error": _("Nothing to reorder.")}, status=400
        )

    with transaction.atomic():
        for index, video in enumerate(ordered, start=1):
            if video.position != index:
                video.position = index
                video.save(update_fields=["position"])

    return JsonResponse(
        {"success": True, "count": len(ordered), "message": _("Order saved.")}
    )


def _category_order_scope(request):
    """Resolve ``?scope=category-<id>|subcategory-<id>`` to (kind, object).

    Falls back to the first category (in display order) so the page opens
    on something arrangeable; ``(None, None)`` when no category exists yet.
    """
    raw = (request.GET.get("scope") or "").strip()
    kind, _, raw_id = raw.partition("-")
    scope = None
    if raw_id.isdigit():
        if kind == "category":
            scope = Category.objects.filter(pk=int(raw_id)).first()
            kind = "category" if scope else ""
        elif kind == "subcategory":
            scope = SubCategory.objects.select_related("category").filter(
                pk=int(raw_id)
            ).first()
            kind = "subcategory" if scope else ""
    if scope is None:
        scope = Category.objects.order_by("order", "name").first()
        kind = "category" if scope else ""
    return (kind, scope) if scope else (None, None)


def _scope_videos(kind, scope):
    """The scope's videos, already in the order visitors see them."""
    if kind == "category":
        return apply_scope_order(
            Video.objects.filter(categories=scope).distinct(),
            VideoCategoryOrder,
            category=scope,
        )
    return apply_scope_order(
        Video.objects.filter(subcategories=scope).distinct(),
        VideoSubcategoryOrder,
        subcategory=scope,
    )


@read_required
def category_video_order(request):
    """Let an administrator arrange a category's or subcategory's videos.

    Each scope keeps its own order (see ``VideoCategoryOrder``), so what is
    arranged here is what visitors see on that category page — the home
    page order is untouched.
    """
    kind, scope = _category_order_scope(request)
    videos = list(_scope_videos(kind, scope)) if scope else []
    return render(
        request,
        "dashboard/category_order.html",
        {
            "videos": videos,
            "total_videos": len(videos),
            "scope_kind": kind,
            "scope": scope,
            "scope_value": f"{kind}-{scope.pk}" if scope else "",
            "categories": Category.objects.order_by("order", "name").prefetch_related(
                "subcategories"
            ),
            "active_tab": "category_order",
        },
    )


@write_required
@require_POST
def category_video_order_save(request):
    """Store the order dropped on the category-order page for one scope."""
    try:
        payload = json.loads(request.body or "{}")
    except (TypeError, ValueError):
        payload = None

    if not isinstance(payload, dict):
        return JsonResponse(
            {"success": False, "error": _("Nothing to reorder.")}, status=400
        )

    kind = payload.get("kind")
    scope = None
    if kind == "category":
        scope = Category.objects.filter(pk=payload.get("id")).first()
        order_model, scope_field = VideoCategoryOrder, "category"
        in_scope = Video.objects.filter(categories=scope) if scope else None
    elif kind == "subcategory":
        scope = SubCategory.objects.filter(pk=payload.get("id")).first()
        order_model, scope_field = VideoSubcategoryOrder, "subcategory"
        in_scope = Video.objects.filter(subcategories=scope) if scope else None
    if scope is None or not isinstance(payload.get("ids"), list) or not payload["ids"]:
        return JsonResponse(
            {"success": False, "error": _("Nothing to reorder.")}, status=400
        )

    # Only videos that really are in this scope may be numbered, each at
    # most once — the same guard as the home-order save.
    by_id = {str(video.id): video for video in in_scope}
    ordered = []
    seen = set()
    for raw in payload["ids"]:
        key = str(raw)
        if key in by_id and key not in seen:
            seen.add(key)
            ordered.append(by_id[key])

    if not ordered:
        return JsonResponse(
            {"success": False, "error": _("Nothing to reorder.")}, status=400
        )

    with transaction.atomic():
        for index, video in enumerate(ordered, start=1):
            order_model.objects.update_or_create(
                video=video,
                **{scope_field: scope},
                defaults={"position": index},
            )

    return JsonResponse(
        {"success": True, "count": len(ordered), "message": _("Order saved.")}
    )


@read_required
def comment_manage(request):
    query = (request.GET.get("q") or "").strip()

    comments = Comment.objects.select_related("user", "video").order_by("-created_at")
    if query:
        comments = comments.filter(
            Q(body__icontains=query)
            | Q(user__username__icontains=query)
            | Q(user__first_name__icontains=query)
        )

    return render(
        request,
        "dashboard/comments.html",
        {
            "comments": comments,
            "query": query,
            "total_comments": comments.count(),
            "active_tab": "comments",
        },
    )


@write_required
@require_POST
def cleanup(request):
    """Delete objects in the bucket that no video row references."""
    report = build_report()

    removed = 0
    freed = 0
    errors = 0
    for orphan in report.orphans:
        try:
            r2_storage.delete_file(orphan["key"])
            removed += 1
            freed += orphan["size"]
        except r2_storage.StorageError:
            errors += 1
            logger.warning("Could not delete orphaned object %r", orphan["key"], exc_info=True)

    # Re-measure so the page reflects the reclaimed space right away.
    build_report()

    return JsonResponse(
        {
            "success": True,
            "removed": removed,
            "errors": errors,
            "freed": freed,
            "freed_display": format_bytes(freed),
        }
    )


@write_required
@require_POST
def settings_update(request):
    monitor = StorageMonitor.load()

    quota_gb = request.POST.get("quota_gb")
    db_quota_gb = request.POST.get("db_quota_gb")
    threshold = _to_int(request.POST.get("alert_threshold_percent"), monitor.alert_threshold_percent)
    email = (request.POST.get("notify_email") or "").strip() or monitor.notify_email

    threshold = min(max(threshold, 1), 100)

    monitor.quota_bytes = _gb_to_bytes(quota_gb, monitor.quota_bytes)
    monitor.db_quota_bytes = _gb_to_bytes(db_quota_gb, monitor.db_quota_bytes)
    monitor.alert_threshold_percent = threshold
    monitor.notify_email = email
    monitor.save(
        update_fields=[
            "quota_bytes",
            "db_quota_bytes",
            "alert_threshold_percent",
            "notify_email",
        ]
    )

    # Re-evaluate the alert state against the (possibly new) threshold.
    report = check_and_notify()

    return JsonResponse(
        {
            "success": True,
            "message": _("Storage settings saved."),
            "alert_state": report.alert_state,
        }
    )


@write_required
@require_POST
def test_email(request):
    monitor = StorageMonitor.load()
    report = build_report(monitor)
    sent, error = send_test_email(monitor, report)

    if sent:
        return JsonResponse(
            {"success": True, "message": _("Test email sent to %(email)s.") % {"email": monitor.notify_email}}
        )
    return JsonResponse(
        {"success": False, "error": error or _("Could not send the email.")},
        status=400,
    )


@write_required
@require_POST
def audio_generate(request):
    """Start converting every video that is missing an MP3, in the background."""
    started = start_audio_sweep()
    return JsonResponse(
        {
            "success": True,
            "started": started,
            "message": _("Generating missing MP3s in the background.")
            if started
            else _("An MP3 generation run is already in progress."),
        }
    )


@write_required
@require_POST
def subtitle_generate(request):
    """Start generating the captions of every video, in the background."""
    started = start_subtitle_sweep()
    return JsonResponse(
        {
            "success": True,
            "started": started,
            "message": gettext("Generating subtitles in the background.")
            if started
            else gettext("A subtitle run is already in progress."),
        }
    )


@read_required
def subtitle_status(request):
    """Report the progress of the bulk caption run.

    The counters come from the database rather than the thread that runs the
    sweep: gunicorn serves from two workers, so half the requests land in a
    process that never started the run and would always answer "not running".
    """
    state = subtitle_sweep_status()
    counted = subtitle_progress()
    return JsonResponse(
        {
            # A run is in flight when a video is marked processing, whatever
            # worker answers this request.
            "running": bool(state["running"] or counted["processing"]),
            "total": counted["total"] or state["total"],
            "done": counted["done"],
            "succeeded": counted["succeeded"],
            "failed": counted["failed"],
            "processing": counted["processing"],
        }
    )


@read_required
def audio_status(request):
    """Report how many videos still need an MP3 and the progress of a run."""
    state = audio_sweep_status()
    return JsonResponse(
        {
            "missing": eligible_audio_queryset().count(),
            "processing": Video.objects.filter(audio_status="processing").count(),
            "no_audio": Video.objects.filter(audio_status="none").count(),
            "running": state["running"],
            "total": state["total"],
            "done": state["done"],
            "succeeded": state["succeeded"],
            "failed": state["failed"],
        }
    )


@login_required
@require_POST
def presence_ping(request):
    """Heartbeat from the page script: "this user is here, on this page"."""
    path = ""
    title = ""
    if request.body:
        try:
            payload = json.loads(request.body)
        except (TypeError, ValueError):
            payload = {}
        if isinstance(payload, dict):
            path = str(payload.get("path") or "")
            title = str(payload.get("title") or "")
    path = path or request.POST.get("path", "")
    title = title or request.POST.get("title", "")
    VisitorPresence.touch(request, path=path, title=title)
    return JsonResponse({"ok": True})


@read_required
def usage(request):
    """Daily usage: active users (guest vs registered) and top played videos."""
    today = timezone.localdate()
    date_str = (request.GET.get("date") or "").strip()
    try:
        selected = datetime.date.fromisoformat(date_str) if date_str else today
    except ValueError:
        selected = today

    day_start = timezone.make_aware(datetime.datetime.combine(selected, datetime.time.min))
    day_end = day_start + datetime.timedelta(days=1)
    day_logs = ActivityLog.objects.filter(created_at__gte=day_start, created_at__lt=day_end)

    user_ids = [uid for uid in day_logs.values_list("user_id", flat=True).distinct() if uid is not None]
    from accounts.models import Profile

    guest_user_ids = set(Profile.objects.filter(is_guest=True).values_list("user_id", flat=True))
    active_guests = sum(1 for uid in user_ids if uid in guest_user_ids)
    active_registered = sum(1 for uid in user_ids if uid not in guest_user_ids)

    top_views = list(
        day_logs.filter(kind=ActivityLog.KIND_VIEW)
        .exclude(video__isnull=True)
        .values("video__id", "video__title")
        .annotate(count=Count("id"))
        .order_by("-count")[:10]
    )
    top_audio = list(
        day_logs.filter(kind=ActivityLog.KIND_AUDIO)
        .exclude(video__isnull=True)
        .values("video__id", "video__title")
        .annotate(count=Count("id"))
        .order_by("-count")[:10]
    )

    series = []
    for i in range(13, -1, -1):
        d = today - datetime.timedelta(days=i)
        ds = timezone.make_aware(datetime.datetime.combine(d, datetime.time.min))
        de = ds + datetime.timedelta(days=1)
        logs = ActivityLog.objects.filter(created_at__gte=ds, created_at__lt=de)
        uids = set(uid for uid in logs.values_list("user_id", flat=True) if uid is not None)
        series.append(
            {
                "date": d,
                "users": len(uids),
                "views": logs.filter(kind=ActivityLog.KIND_VIEW).count(),
                "audio": logs.filter(kind=ActivityLog.KIND_AUDIO).count(),
            }
        )

    # Where the app is being used, all time: every recorded view, audio play
    # and sign-in grouped by the visitor's country. Rows recorded before
    # locations existed have no country and simply do not appear here.
    from .geo import country_centroid

    country_stats = []
    for row in (
        ActivityLog.objects.exclude(country_code="")
        .values("country_code")
        .annotate(
            country_name=Max("country_name"),
            total=Count("id"),
            views=Count("id", filter=Q(kind=ActivityLog.KIND_VIEW)),
            audio=Count("id", filter=Q(kind=ActivityLog.KIND_AUDIO)),
            logins=Count("id", filter=Q(kind=ActivityLog.KIND_LOGIN)),
            users=Count("user", distinct=True),
            last_seen=Max("created_at"),
        )
        .order_by("-total")
    ):
        centroid = country_centroid(row["country_code"])
        country_stats.append(
            {
                "code": row["country_code"],
                "name": row["country_name"] or row["country_code"],
                "lat": centroid[0] if centroid else None,
                "lon": centroid[1] if centroid else None,
                "total": row["total"],
                "views": row["views"],
                "audio": row["audio"],
                "logins": row["logins"],
                "users": row["users"],
                "last_seen": row["last_seen"].isoformat() if row["last_seen"] else "",
            }
        )

    top_cities = list(
        ActivityLog.objects.exclude(city="")
        .values("city", "country_code", "country_name")
        .annotate(total=Count("id"))
        .order_by("-total")[:10]
    )

    # Hourly breakdown of the selected day (events by kind + active users).
    from django.db.models.functions import ExtractHour

    hourly_by_hour = {
        row["hour"]: row
        for row in day_logs.annotate(hour=ExtractHour("created_at"))
        .values("hour")
        .annotate(
            events=Count("id"),
            views=Count("id", filter=Q(kind=ActivityLog.KIND_VIEW)),
            audio=Count("id", filter=Q(kind=ActivityLog.KIND_AUDIO)),
            reads=Count("id", filter=Q(kind=ActivityLog.KIND_READ)),
            logins=Count("id", filter=Q(kind=ActivityLog.KIND_LOGIN)),
            users=Count("user", distinct=True),
        )
    }
    hourly_max = max((row["events"] for row in hourly_by_hour.values()), default=0)
    hourly = []
    for hour in range(24):
        row = hourly_by_hour.get(
            hour,
            {"events": 0, "views": 0, "audio": 0, "reads": 0, "logins": 0, "users": 0},
        )
        hourly.append(
            {
                "label": f"{hour:02d}:00",
                **row,
                "pct": round(row["events"] * 100 / hourly_max) if hourly_max else 0,
            }
        )

    # Who is here right now (heartbeat rows from the last two minutes) and
    # the most recent visitors overall.
    recent_visitors = list(
        VisitorPresence.objects.select_related("user").order_by("-last_seen")[:50]
    )
    online_users = [p for p in recent_visitors if p.is_online]

    # Latest activity across the app: watches, listens, article reads,
    # sign-ins and blog comments, newest first.
    activity_feed = []
    for log in ActivityLog.objects.select_related("user", "video", "article").order_by("-created_at")[:30]:
        target_title = ""
        target_url = ""
        if log.video_id:
            target_title = log.video.title
            target_url = reverse("videos:detail", args=[log.video_id])
        elif log.article_id:
            target_title = log.article.title
            target_url = log.article.get_absolute_url()
        activity_feed.append(
            {
                "when": log.created_at,
                "user": log.user,
                "kind": log.kind,
                "target_title": target_title,
                "target_url": target_url,
                "location": " ".join(p for p in [log.city, log.country_name] if p),
            }
        )
    from blog.models import Comment as BlogComment

    for comment in BlogComment.objects.select_related("user", "article").order_by("-created_at")[:15]:
        activity_feed.append(
            {
                "when": comment.created_at,
                "user": comment.user,
                "kind": "comment",
                "target_title": comment.article.title,
                "target_url": comment.article.get_absolute_url() + "#comments",
                "location": "",
            }
        )
    activity_feed.sort(key=lambda row: row["when"], reverse=True)
    activity_feed = activity_feed[:25]

    return render(
        request,
        "dashboard/usage.html",
        {
            "active_tab": "usage",
            "country_stats": country_stats,
            "country_stats_json": json.dumps(country_stats),
            "top_cities": top_cities,
            "selected": selected,
            "today": today,
            "active_users": len(user_ids),
            "active_guests": active_guests,
            "active_registered": active_registered,
            "total_views": day_logs.filter(kind=ActivityLog.KIND_VIEW).count(),
            "total_audio": day_logs.filter(kind=ActivityLog.KIND_AUDIO).count(),
            "top_views": top_views,
            "top_audio": top_audio,
            "series": series,
            "hourly": hourly,
            "recent_visitors": recent_visitors,
            "online_users": online_users,
            "activity_feed": activity_feed,
        },
    )
