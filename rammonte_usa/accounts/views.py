import logging

from django.contrib.auth import login, views as auth_views
from django.contrib.auth.models import User
from django.db.models import Count
from django.http import JsonResponse
from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST
from django.views.generic import CreateView

from core.permissions import read_required, write_required

from .forms import CustomUserCreationForm
from .models import Profile

logger = logging.getLogger(__name__)


def _record_sign_in(request, user):
    """Note where an administrator signed in from, for the usage map."""
    try:
        from dashboard.models import ActivityLog

        ActivityLog.record(kind=ActivityLog.KIND_LOGIN, user=user, request=request)
    except Exception:  # noqa: BLE001 - usage logging must never block a sign-in
        logger.debug("Could not record sign-in activity", exc_info=True)


class RegisterView(CreateView):
    form_class = CustomUserCreationForm
    success_url = reverse_lazy('accounts:login')
    template_name = "accounts/register.html"

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            return redirect("/")
        return super().dispatch(request, *args, **kwargs)

    def form_valid(self, form):
        response = super().form_valid(form)
        # Only the administrator may hold a real session; freshly registered
        # accounts are not superusers, so do not log them in automatically.
        if getattr(self.object, "is_superuser", False):
            login(self.request, self.object)
            _record_sign_in(self.request, self.object)
            return redirect("/")
        messages.error(
            self.request, _("Only the administrator can sign in.")
        )
        return redirect("accounts:login")


class AdminLoginView(auth_views.LoginView):
    template_name = "accounts/login.html"
    redirect_authenticated_user = True

    def form_valid(self, form):
        user = form.get_user()
        if not getattr(user, "is_superuser", False):
            form.add_error(None, _("Only the administrator can sign in."))
            return self.form_invalid(form)
        response = super().form_valid(form)
        _record_sign_in(self.request, user)
        return response


# --- User management (administrators) --------------------------------------

def _profile_for(user) -> Profile:
    profile, _created = Profile.objects.get_or_create(user=user)
    return profile


def _target_guard(request, target: User):
    """Return an error string when ``request.user`` may not touch ``target``."""
    if target.id == request.user.id:
        return _("You cannot change your own account here.")
    if target.is_superuser and not request.user.is_superuser:
        return _("Only a superuser can manage another superuser.")
    return ""


@read_required
def manage_users(request):
    users = (
        User.objects.exclude(profile__is_guest=True)
        .annotate(video_total=Count("videos", distinct=True))
        .order_by("-is_superuser", "username")
    )
    rows = []
    for u in users:
        profile = _profile_for(u)
        rows.append(
            {
                "id": u.id,
                "username": u.username,
                "email": u.email,
                "is_superuser": u.is_superuser,
                "is_active": u.is_active,
                "video_total": u.video_total,
                "access_level": profile.access_level,
                "access_label": profile.get_access_level_display(),
                "is_self": u.id == request.user.id,
                "protected": u.is_superuser and not request.user.is_superuser,
            }
        )

    return render(
        request,
        "accounts/manage_users.html",
        {
            "rows": rows,
            "access_choices": Profile.Access.choices,
            "total_users": len(rows),
        },
    )


@write_required
@require_POST
def create_admin(request):
    email = (request.POST.get("email") or "").strip()
    password = request.POST.get("password") or ""
    password2 = request.POST.get("password2") or ""
    access_level = request.POST.get("access_level") or Profile.Access.WRITE

    if not email or "@" not in email:
        messages.error(request, _("A valid email address is required."))
        return redirect("accounts:manage_users")

    if len(password) < 8:
        messages.error(request, _("Password must be at least 8 characters."))
        return redirect("accounts:manage_users")

    if password != password2:
        messages.error(request, _("Passwords do not match."))
        return redirect("accounts:manage_users")

    if access_level not in Profile.Access.values:
        access_level = Profile.Access.WRITE

    if User.objects.filter(username=email).exists() or User.objects.filter(email=email).exists():
        messages.error(request, _("A user with that email already exists."))
        return redirect("accounts:manage_users")

    user = User.objects.create_user(username=email, email=email, password=password)
    user.is_staff = access_level == Profile.Access.WRITE
    user.save(update_fields=["is_staff"])

    profile = _profile_for(user)
    profile.access_level = access_level
    profile.save(update_fields=["access_level"])

    messages.success(request, _("Administrator account created for %(email)s.") % {"email": email})
    return redirect("accounts:manage_users")


@write_required
@require_POST
def user_set_blocked(request, user_id):
    target = get_object_or_404(User, id=user_id)
    error = _target_guard(request, target)
    if error:
        return JsonResponse({"success": False, "error": error}, status=403)

    blocked = request.POST.get("blocked") == "1"
    target.is_active = not blocked
    target.save(update_fields=["is_active"])

    return JsonResponse(
        {
            "success": True,
            "blocked": blocked,
            "message": _("User blocked") if blocked else _("User unblocked"),
        }
    )


@write_required
@require_POST
def user_set_access(request, user_id):
    target = get_object_or_404(User, id=user_id)
    error = _target_guard(request, target)
    if error:
        return JsonResponse({"success": False, "error": error}, status=403)

    level = request.POST.get("access_level", "")
    if level not in Profile.Access.values:
        return JsonResponse(
            {"success": False, "error": _("Invalid access level.")}, status=400
        )

    profile = _profile_for(target)
    profile.access_level = level
    profile.save(update_fields=["access_level"])

    # ``is_staff`` unlocks the Django admin; only read & write users get it so
    # read-only users cannot change data through the stock admin.
    target.is_staff = bool(target.is_superuser) or level == Profile.Access.WRITE
    target.save(update_fields=["is_staff"])

    return JsonResponse(
        {
            "success": True,
            "message": _("Access updated"),
            "access_level": level,
            "label": profile.get_access_level_display(),
        }
    )


@write_required
@require_POST
def user_delete(request, user_id):
    target = get_object_or_404(User, id=user_id)
    error = _target_guard(request, target)
    if error:
        return JsonResponse({"success": False, "error": error}, status=403)

    # Remove the R2 objects of every video this user uploaded, then let the
    # database CASCADE clean up the videos, comments, likes and playlists.
    for video in target.videos.all():
        video.delete_stored_files()

    username = target.username
    logger.info("User %r (id=%s) deleted by %r", username, target.id, request.user.username)
    target.delete()

    return JsonResponse(
        {"success": True, "message": _("User deleted"), "username": username}
    )
