"""Messagerie: private conversations between members and administrators.

Members can write, attach a link (video, article or anywhere else) and
record or upload an audio message. Threads refresh by polling, so both
sides stay in sync without a page reload. Messages older than two weeks
are erased automatically (see ``Thread.purge_old``).
"""

from pathlib import Path
from urllib.parse import urlparse

from django.contrib import messages
from django.contrib.auth.models import User
from django.db.models import F, Max
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from core.permissions import get_profile, login_required, user_can_write, write_required
from videos import r2_storage
from videos.r2_storage import StorageError

from .models import RETENTION_DAYS, Message, Thread

MAX_AUDIO_BYTES = 25 * 1024 * 1024
MAX_PHOTO_BYTES = 12 * 1024 * 1024
MAX_VIDEO_BYTES = 50 * 1024 * 1024
AUDIO_EXTENSIONS = {".mp3", ".wav", ".ogg", ".oga", ".m4a", ".webm", ".aac", ".opus"}
VIDEO_EXTENSIONS = {".mp4", ".webm", ".mov", ".m4v", ".ogg"}


def _contacts_for(request):
    """People this user may start a conversation with: everyone else.

    Any two visitors can message each other (guests included — they are
    the site's ordinary users), most recently active first so the people
    actually around are at the top.
    """
    return list(
        User.objects.exclude(pk=request.user.pk)
        .annotate(last_seen_at=Max("presence__last_seen"))
        .order_by(F("last_seen_at").desc(nulls_last=True), "username")[:100]
    )


def _online_user_ids():
    from dashboard.models import VisitorPresence

    cutoff = timezone.now() - timezone.timedelta(minutes=2)
    return set(
        VisitorPresence.objects.filter(last_seen__gte=cutoff).values_list("user_id", flat=True)
    )


def _preview(message):
    if message.body:
        return message.body[:90]
    if message.image_file_id:
        return "📷 " + _("Photo")
    if message.video_file_id:
        return "🎥 " + _("Video")
    if message.audio_file_id:
        return "🎤 " + _("Audio message")
    if message.link_url:
        return "🔗 " + (message.link_title or message.link_url)
    return ""


def _can_access(request, thread):
    return (
        thread.participants.filter(pk=request.user.pk).exists()
        or user_can_write(request.user)
    )


def _thread_rows(request, threads):
    rows = []
    for thread in threads:
        last = thread.messages.last()
        rows.append(
            {
                "thread": thread,
                "other": thread.other_participant(request.user),
                "preview": _preview(last) if last else "",
                "unread": thread.unread_count_for(request.user),
            }
        )
    return rows


@login_required
def inbox(request):
    Thread.purge_old()
    threads = (
        request.user.messagerie_threads.select_related()
        .prefetch_related("participants", "messages__sender")
        .order_by("-updated_at")
    )
    online_ids = _online_user_ids()
    contacts = []
    for user in _contacts_for(request):
        user.is_online = user.pk in online_ids
        contacts.append(user)
    total_unread = sum(row["unread"] for row in _thread_rows(request, threads))
    return render(
        request,
        "messagerie/inbox.html",
        {
            "rows": _thread_rows(request, threads),
            "contacts": contacts,
            "total_unread": total_unread,
            "retention_days": RETENTION_DAYS,
        },
    )


@login_required
@require_POST
def new_thread(request):
    other_id = (request.POST.get("user") or "").strip()
    allowed_ids = {user.pk for user in _contacts_for(request)}
    if not other_id.isdigit() or int(other_id) not in allowed_ids:
        messages.error(request, _("Choose a person to message."))
        return redirect("messagerie:inbox")
    other = get_object_or_404(User, pk=int(other_id))
    thread = Thread.direct_between(request.user, other)
    if thread is None:
        thread = Thread.objects.create()
        thread.participants.add(request.user, other)
    return redirect("messagerie:thread", pk=thread.pk)


@login_required
def start_conversation(request, user_id):
    """Open (or create) the direct conversation with one person.

    A plain link from the people list — tapping a person lands straight
    in the conversation, with no form to get wrong.
    """
    if int(user_id) == request.user.pk:
        return redirect("messagerie:inbox")
    other = get_object_or_404(User, pk=user_id)
    thread = Thread.direct_between(request.user, other)
    if thread is None:
        thread = Thread.objects.create()
        thread.participants.add(request.user, other)
    return redirect("messagerie:thread", pk=thread.pk)


@login_required
def thread_detail(request, pk):
    thread = get_object_or_404(Thread.objects.prefetch_related("participants"), pk=pk)
    if not _can_access(request, thread):
        raise Http404
    thread.mark_read(request.user)
    return render(
        request,
        "messagerie/thread.html",
        {
            "thread": thread,
            "other": thread.other_participant(request.user),
            "messages": thread.messages.select_related("sender"),
            "online_ids": _online_user_ids(),
        },
    )


def _valid_link(url):
    if not url:
        return ""
    if url.startswith("/"):
        return url
    parsed = urlparse(url)
    if parsed.scheme in ("http", "https") and parsed.netloc:
        return url
    return None


@login_required
@require_POST
def send_message(request, pk):
    thread = get_object_or_404(Thread, pk=pk)
    if not _can_access(request, thread):
        raise Http404

    body = (request.POST.get("body") or "").strip()[:2000]
    link_url_raw = (request.POST.get("link_url") or "").strip()[:500]
    link_title = (request.POST.get("link_title") or "").strip()[:200]
    link_url = _valid_link(link_url_raw) if link_url_raw else ""
    if link_url_raw and link_url is None:
        messages.error(request, _("That link does not look valid."))
        return redirect("messagerie:thread", pk=pk)

    audio_result = None
    upload = request.FILES.get("audio")
    if upload:
        suffix = Path(upload.name or "").suffix.lower()
        content_type = (upload.content_type or "").lower()
        if suffix not in AUDIO_EXTENSIONS and not content_type.startswith("audio/"):
            messages.error(request, _("That file is not an audio recording."))
            return redirect("messagerie:thread", pk=pk)
        if upload.size and upload.size > MAX_AUDIO_BYTES:
            messages.error(request, _("That recording is too large (25 MB maximum)."))
            return redirect("messagerie:thread", pk=pk)
        try:
            audio_result = r2_storage.upload_audio(upload.read(), upload.name or "message.webm", folder="messagerie")
        except StorageError as exc:
            messages.error(request, str(exc))
            return redirect("messagerie:thread", pk=pk)

    photo_result = None
    photo = request.FILES.get("photo")
    if photo:
        if photo.size and photo.size > MAX_PHOTO_BYTES:
            messages.error(request, _("That picture is too large. Please choose a smaller one."))
            return redirect("messagerie:thread", pk=pk)
        raw_photo = photo.read()
        if not raw_photo or not r2_storage.is_image(raw_photo):
            messages.error(request, _("That file is not a picture the site can show. Please choose a JPEG or PNG image."))
            return redirect("messagerie:thread", pk=pk)
        try:
            photo_result = r2_storage.upload_thumbnail(raw_photo, photo.name or "photo", folder="messagerie")
        except StorageError as exc:
            messages.error(request, str(exc))
            return redirect("messagerie:thread", pk=pk)

    video_result = None
    video = request.FILES.get("video")
    if video:
        suffix = Path(video.name or "").suffix.lower()
        content_type = (video.content_type or "").lower()
        if suffix not in VIDEO_EXTENSIONS and not content_type.startswith("video/"):
            messages.error(request, _("That file is not a video."))
            return redirect("messagerie:thread", pk=pk)
        if video.size and video.size > MAX_VIDEO_BYTES:
            messages.error(request, _("That video is too large (50 MB maximum)."))
            return redirect("messagerie:thread", pk=pk)
        try:
            video_result = r2_storage.upload_video(video.read(), video.name or "video.mp4", folder="messagerie")
        except StorageError as exc:
            messages.error(request, str(exc))
            return redirect("messagerie:thread", pk=pk)

    if not body and not link_url and not audio_result and not photo_result and not video_result:
        messages.error(request, _("Write a message, record audio, attach a photo or video, or add a link first."))
        return redirect("messagerie:thread", pk=pk)

    if user_can_write(request.user) and not thread.participants.filter(pk=request.user.pk).exists():
        thread.participants.add(request.user)

    Message.objects.create(
        thread=thread,
        sender=request.user,
        body=body,
        link_url=link_url or "",
        link_title=link_title if link_url else "",
        audio_file_id=audio_result["path"] if audio_result else "",
        audio_url=audio_result["url"] if audio_result else "",
        image_file_id=photo_result["path"] if photo_result else "",
        image_url=photo_result["url"] if photo_result else "",
        video_file_id=video_result["path"] if video_result else "",
        video_url=video_result["url"] if video_result else "",
    )
    Thread.objects.filter(pk=thread.pk).update(updated_at=timezone.now())
    return redirect("messagerie:thread", pk=pk)


@login_required
def poll_messages(request, pk):
    """New messages since ``?after=<id>`` for the open thread (JSON)."""
    if not request.user.is_authenticated:
        return JsonResponse({"error": "forbidden"}, status=403)
    thread = get_object_or_404(Thread, pk=pk)
    if not _can_access(request, thread):
        return JsonResponse({"error": "forbidden"}, status=403)
    try:
        after_id = int(request.GET.get("after") or 0)
    except (TypeError, ValueError):
        after_id = 0
    thread.mark_read(request.user)
    messages_data = [
        {
            "id": msg.id,
            "sender": msg.sender.get_username(),
            "mine": msg.sender_id == request.user.pk,
            "body": msg.body,
            "audio_url": msg.audio_display_url,
            "image_url": msg.image_display_url,
            "video_url": msg.video_display_url,
            "link_url": msg.link_url,
            "link_title": msg.link_title,
            "created_at": msg.created_at.isoformat(),
        }
        for msg in thread.messages.filter(id__gt=after_id).select_related("sender")
    ]
    return JsonResponse({"messages": messages_data})


@login_required
@require_POST
def delete_message(request, pk):
    message = get_object_or_404(Message, pk=pk, sender=request.user)
    message.delete_stored_audio()
    message.delete()
    return redirect("messagerie:thread", pk=message.thread_id)


@write_required
def admin_inbox(request):
    """Every conversation, for administrators keeping an eye on the service."""
    Thread.purge_old()
    threads = Thread.objects.prefetch_related("participants").order_by("-updated_at")
    rows = []
    for thread in threads:
        last = thread.messages.last()
        rows.append(
            {
                "thread": thread,
                "names": ", ".join(u.get_username() for u in thread.participants.all()),
                "count": thread.messages.count(),
                "preview": _preview(last) if last else "",
            }
        )
    return render(
        request,
        "messagerie/admin_inbox.html",
        {"rows": rows, "total_threads": len(rows)},
    )
