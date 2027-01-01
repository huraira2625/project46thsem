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
