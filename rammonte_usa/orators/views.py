"""Orator directory and profile pages, mirroring fazakkirdmwm.com/orators/."""

from django.db.models import Count, Sum
from django.shortcuts import get_object_or_404, render

from videos.models import Video

from .models import Orator


def orator_list(request):
    orators = Orator.objects.annotate(
        video_count=Count("videos", distinct=True),
        total_views=Sum("videos__views"),
    )
    return render(request, "orators/list.html", {"orators": orators})


def orator_detail(request, slug):
    orator = get_object_or_404(Orator, slug=slug)
    videos = (
        orator.videos.select_related("user")
        .prefetch_related("categories")
        .order_by("-views", "-created_at")
    )
    return render(
        request,
        "orators/detail.html",
        {
            "orator": orator,
            "videos": videos,
            "video_count": videos.count(),
            "total_views": videos.aggregate(total=Sum("views"))["total"] or 0,
        },
    )
