from django.conf import settings
from django.db import models


class StaffProfile(models.Model):
    MARITAL_STATUS_CHOICES = [
        ("single", "Single"),
        ("married", "Married"),
        ("divorced", "Divorced"),
        ("widowed", "Widowed"),
        ("other", "Other"),
    ]

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="staff_profile",
    )
    full_name = models.CharField(max_length=200)
    date_of_birth = models.DateField()
    phone = models.CharField(max_length=32)
    national_id_encrypted = models.TextField()
    marital_status = models.CharField(max_length=20, choices=MARITAL_STATUS_CHOICES)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "library_app_staffprofile"
        ordering = ["full_name"]

    def __str__(self):
        return self.full_name


class StaffInvitation(models.Model):
    MARITAL_STATUS_CHOICES = StaffProfile.MARITAL_STATUS_CHOICES

    email = models.EmailField(max_length=254)
    full_name = models.CharField(max_length=200)
    date_of_birth = models.DateField()
    phone = models.CharField(max_length=32)
    national_id_encrypted = models.TextField()
    marital_status = models.CharField(max_length=20, choices=MARITAL_STATUS_CHOICES)
    token_hash = models.CharField(max_length=64, unique=True, editable=False)
    expires_at = models.DateTimeField()
    accepted_at = models.DateTimeField(blank=True, null=True)
    revoked_at = models.DateTimeField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_staff_invitations",
    )

    class Meta:
        db_table = "library_app_staffinvitation"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["email", "expires_at"], name="staff_inv_email_exp_idx"),
        ]

    def __str__(self):
        return f"{self.full_name} — {self.email}"


class MemberBorrowingRestriction(models.Model):
    """A librarian-created restriction that blocks new requests, never login."""
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="borrowing_restrictions",
    )
    transaction_id = models.BigIntegerField(blank=True, null=True)
    reason = models.CharField(max_length=500)
    staff_note = models.TextField(blank=True)
    dispute_note = models.TextField(blank=True)
    disputed_at = models.DateTimeField(blank=True, null=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_borrowing_restrictions",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="resolved_borrowing_restrictions",
    )
    resolved_at = models.DateTimeField(blank=True, null=True)
    resolution_note = models.CharField(max_length=500, blank=True)

    class Meta:
        db_table = "library_app_memberborrowingrestriction"
        ordering = ["-created_at"]
        indexes = [
            models.Index(
                fields=["user", "resolved_at"],
                name="member_restrict_user_idx",
            ),
        ]

    @property
    def is_active(self):
        return self.resolved_at is None

    def __str__(self):
        return f"Borrowing restriction for user {self.user_id}"


class LibraryAuditEvent(models.Model):
    """Append-only operational audit event; never store secrets or private payloads."""
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="library_audit_events",
    )
    subject = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        blank=True,
        null=True,
        related_name="library_audit_subject_events",
    )
    category = models.CharField(max_length=40)
    action = models.CharField(max_length=80)
    description = models.CharField(max_length=500)
    object_type = models.CharField(max_length=80, blank=True)
    object_id = models.CharField(max_length=80, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "library_app_libraryauditevent"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["created_at"], name="audit_event_created_idx"),
            models.Index(fields=["subject", "created_at"], name="audit_subject_time_idx"),
            models.Index(fields=["actor", "created_at"], name="audit_actor_time_idx"),
            models.Index(fields=["category", "created_at"], name="audit_category_time_idx"),
        ]

    def __str__(self):
        return f"{self.action} ({self.created_at:%Y-%m-%d %H:%M})"
