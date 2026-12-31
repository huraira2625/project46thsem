from django.contrib.auth.models import Group
from allauth.account.adapter import DefaultAccountAdapter
from allauth.socialaccount.adapter import DefaultSocialAccountAdapter
from django.urls import reverse
import os


def assign_borrower_role(user):
    """New self-registered accounts always receive the least-privileged role."""
    borrower_group, _ = Group.objects.get_or_create(name="borrower")
    user.groups.add(borrower_group)


class LibraryAccountAdapter(DefaultAccountAdapter):
    def get_email_confirmation_url(self, request, emailconfirmation):
        """Use the public Preview branch alias for email links when configured."""
        public_app_url = os.environ.get("PUBLIC_APP_URL", "").rstrip("/")
        if public_app_url:
            return f"{public_app_url}{reverse('account_confirm_email', args=[emailconfirmation.key])}"
        return super().get_email_confirmation_url(request, emailconfirmation)

    def save_user(self, request, user, form, commit=True):
        user = super().save_user(request, user, form, commit=commit)
        if commit:
            assign_borrower_role(user)
        return user


class LibrarySocialAccountAdapter(DefaultSocialAccountAdapter):
    def save_user(self, request, sociallogin, form=None):
        user = super().save_user(request, sociallogin, form=form)
        assign_borrower_role(user)
        return user
