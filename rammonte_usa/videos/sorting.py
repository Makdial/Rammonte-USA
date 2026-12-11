"""Ascending/descending ordering for video (and audio) listings.

Every listing page — home, category, trending, channel, search, orator
profiles, shorts and the dashboard — accepts the same ``?sort=`` values so
visitors (and administrators) can flip a list from its default order to
newest/oldest, most/least viewed, title A–Z/Z–A, or longest/shortest.
Audio-only uploads are ``Video`` rows too, so they sort right alongside
videos. Unknown durations (0) always sort last in duration orderings.
"""

from django.db.models import Case, IntegerField, Value, When
from django.utils.translation import gettext as _

SORT_KEYS = (
    "featured",
    "newest",
    "oldest",
    "views_desc",
    "views_asc",
    "title_asc",
    "title_desc",
    "duration_desc",
    "duration_asc",
)

SORT_LABELS = {
    "featured": _("Featured"),
    "newest": _("Newest first"),
    "oldest": _("Oldest first"),
    "views_desc": _("Most viewed"),
    "views_asc": _("Least viewed"),
    "title_asc": _("Title A–Z"),
    "title_desc": _("Title Z–A"),
    "duration_desc": _("Longest first"),
    "duration_asc": _("Shortest first"),
}


def normalize_sort(value):
    """Return ``value`` if it is a known sort key, else ``"featured"``."""
    return value if value in SORT_KEYS else "featured"


def sort_options(include_duration=True):
    """``(key, label)`` pairs for a sort dropdown.

    Shorts have no duration, so their dropdown omits the duration choices.
    """
    keys = SORT_KEYS if include_duration else tuple(
        key for key in SORT_KEYS if not key.startswith("duration")
    )
    return [(key, SORT_LABELS[key]) for key in keys]


def apply_sort(queryset, value, *, include_duration=True):
    """Order ``queryset`` by the sort key; return ``(queryset, key)``.

    ``featured`` leaves the queryset's existing ordering untouched (the
    model's home-page order for videos), so pages that pre-order their
    results keep working when no sort is chosen.
    """
    key = normalize_sort(value)
    if key == "duration_desc" and not include_duration:
        key = "featured"
    if key == "duration_asc" and not include_duration:
        key = "featured"

    if key == "newest":
        return queryset.order_by("-created_at"), key
    if key == "oldest":
        return queryset.order_by("created_at"), key
    if key == "views_desc":
        return queryset.order_by("-views", "-created_at"), key
    if key == "views_asc":
        return queryset.order_by("views", "-created_at"), key
    if key == "title_asc":
        return queryset.order_by("title"), key
    if key == "title_desc":
        return queryset.order_by("-title"), key

    unknown_duration_last = Case(
        When(duration_seconds=0, then=Value(1)),
        default=Value(0),
        output_field=IntegerField(),
    )
    if key == "duration_desc":
        return queryset.order_by(unknown_duration_last, "-duration_seconds"), key
    if key == "duration_asc":
        return queryset.order_by(unknown_duration_last, "duration_seconds"), key

    return queryset, key
