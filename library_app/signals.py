from django.contrib.auth.signals import user_logged_in, user_logged_out, user_login_failed
from django.dispatch import receiver

from library_app.audit import record_library_event


@receiver(user_logged_in)
def audit_login(sender, request, user, **kwargs):
    record_library_event(
        actor=user,
        subject=user,
        category="authentication",
        action="login_succeeded",
        description="The account signed in successfully.",
        object_type="user",
        object_id=user.pk,
    )


@receiver(user_logged_out)
def audit_logout(sender, request, user, **kwargs):
    if user is not None:
        record_library_event(
            actor=user,
            subject=user,
            category="authentication",
            action="logout",
            description="The account signed out.",
            object_type="user",
            object_id=user.pk,
        )


@receiver(user_login_failed)
def audit_failed_login(sender, credentials, request, **kwargs):
    # Never record submitted usernames, email addresses, passwords, or credentials.
    record_library_event(
        category="authentication",
        action="login_failed",
        description="A sign-in attempt failed.",
    )
