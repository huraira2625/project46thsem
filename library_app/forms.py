from django import forms
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from .models import StaffProfile

class StaffInvitationForm(forms.Form):
    full_name = forms.CharField(max_length=200, label="Full legal name")
    date_of_birth = forms.DateField(label="Date of birth", widget=forms.DateInput(attrs={"type":"date"}))
    phone = forms.CharField(max_length=32, label="Phone number")
    national_id = forms.CharField(max_length=64, label="National ID number", strip=True)
    marital_status = forms.ChoiceField(choices=StaffProfile.MARITAL_STATUS_CHOICES, label="Marital status")
    email = forms.EmailField(max_length=254, label="Staff member's own email")

    def clean_full_name(self):
        value = " ".join(self.cleaned_data["full_name"].split())
        if len(value) < 2:
            raise ValidationError("Enter the staff member's full legal name.")
        return value

    def clean_date_of_birth(self):
        value = self.cleaned_data["date_of_birth"]
        from django.utils import timezone
        if value >= timezone.localdate():
            raise ValidationError("Date of birth must be in the past.")
        return value

    def clean_phone(self):
        value = self.cleaned_data["phone"].strip()
        if len(value) < 7:
            raise ValidationError("Enter a valid phone number.")
        return value

    def clean_national_id(self):
        value = self.cleaned_data["national_id"].strip()
        if len(value) < 5:
            raise ValidationError("Enter a valid national ID number.")
        return value

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if get_user_model().objects.filter(email__iexact=email).exists():
            raise ValidationError("An account already exists with this email address.")
        return email
