"""Orator directory and profile pages, mirroring fazakkirdmwm.com/orators/."""

from django.db.models import Count, OuterRef, Q, Subquery, Sum
from django.shortcuts import get_object_or_404, render

from videos.models import Video
from videos.sorting import apply_sort, normalize_sort, sort_options

from .models import Orator

# How many of an orator's newest talks headline their directory card.
FEATURED_MEDIA_PER_ORATOR = 3


def _latest_media_subquery(offset=0):
    return Subquery(
        Video.objects.filter(orators__id=OuterRef("pk"))
        .order_by("-created_at", "-id")
        .values("pk")[offset : offset + 1]
    )


def orator_list(request):
    orators = list(
        Orator.objects.annotate(
            video_count=Count("videos", distinct=True),
            # Mirrors Video.is_audio_only: flagged audio, or no video file.
            audio_count=Count(
                "videos",
                filter=Q(videos__media_type="audio") | Q(videos__file_id=""),
                distinct=True,
            ),
            total_views=Sum("videos__views"),
            **{
                f"_media_{i}": _latest_media_subquery(i)
                for i in range(FEATURED_MEDIA_PER_ORATOR)
            },
        )
    )
    # One query for every featured talk, then hand each orator theirs.
    featured_ids = [
        media_id
        for orator in orators
        for i in range(FEATURED_MEDIA_PER_ORATOR)
        if (media_id := getattr(orator, f"_media_{i}"))
    ]
    if featured_ids:
        by_id = {video.pk: video for video in Video.objects.filter(pk__in=featured_ids)}
        for orator in orators:
            orator.featured_media = [
                by_id[media_id]
                for i in range(FEATURED_MEDIA_PER_ORATOR)
                if (media_id := getattr(orator, f"_media_{i}")) and media_id in by_id
            ]
    return render(request, "orators/list.html", {"orators": orators})


def orator_detail(request, slug):
    orator = get_object_or_404(Orator, slug=slug)
    # Profiles default to most-viewed, like the live site; any sort can be picked.
    sort_key = normalize_sort(request.GET.get("sort"))
    if sort_key == "featured":
        sort_key = "views_desc"
    base = orator.videos.select_related("user").prefetch_related("categories", "orators")
    videos, sort_key = apply_sort(base, sort_key)
    return render(
        request,
        "orators/detail.html",
        {
            "orator": orator,
            "videos": videos,
            "video_count": videos.count(),
            "audio_count": base.filter(
                Q(media_type="audio") | Q(file_id="")
            ).count(),
            "total_views": videos.aggregate(total=Sum("views"))["total"] or 0,
            "sort": sort_key,
            "sort_options": sort_options(),
        },
    )
