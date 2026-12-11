"""Orator directory and profile pages, mirroring fazakkirdmwm.com/orators/."""

from django.db.models import Count, Sum
from django.shortcuts import get_object_or_404, render

from videos.models import Video
from videos.sorting import apply_sort, normalize_sort, sort_options

from .models import Orator


def orator_list(request):
    orators = Orator.objects.annotate(
        video_count=Count("videos", distinct=True),
        total_views=Sum("videos__views"),
    )
    return render(request, "orators/list.html", {"orators": orators})


def orator_detail(request, slug):
    orator = get_object_or_404(Orator, slug=slug)
    # Profiles default to most-viewed, like the live site; any sort can be picked.
    sort_key = normalize_sort(request.GET.get("sort"))
    if sort_key == "featured":
        sort_key = "views_desc"
    videos, sort_key = apply_sort(
        orator.videos.select_related("user").prefetch_related("categories", "orators"),
        sort_key,
    )
    return render(
        request,
        "orators/detail.html",
        {
            "orator": orator,
            "videos": videos,
            "video_count": videos.count(),
            "total_views": videos.aggregate(total=Sum("views"))["total"] or 0,
            "sort": sort_key,
            "sort_options": sort_options(),
        },
    )
