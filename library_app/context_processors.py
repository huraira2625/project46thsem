import os


def social_login_availability(request):
    """Expose only OAuth providers whose client credentials are configured."""
    return {
        "social_login": {
            "google": bool(os.environ.get("GOOGLE_CLIENT_ID") and os.environ.get("GOOGLE_CLIENT_SECRET")),
            "facebook": bool(os.environ.get("META_CLIENT_ID") and os.environ.get("META_CLIENT_SECRET")),
            "reddit": bool(os.environ.get("REDDIT_CLIENT_ID") and os.environ.get("REDDIT_CLIENT_SECRET")),
            "github": bool(os.environ.get("GITHUB_CLIENT_ID") and os.environ.get("GITHUB_CLIENT_SECRET")),
        }
    }


def library_access(request):
    """Expose staff-only navigation without granting permissions in templates."""
    user = request.user
    staff = user.is_authenticated and (
        user.is_superuser or user.is_staff
        or user.groups.filter(name__in=("superadmin", "librarian")).exists()
    )
    return {"has_library_staff_access": staff}
