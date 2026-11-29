from django.contrib.auth.base_user import BaseUserManager
from django.contrib.auth.models import AbstractUser
from django.db import models
from django.conf import settings
from django.core.exceptions import ValidationError
from django.utils import timezone


def validate_string_list(value):
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise ValidationError("Enter a list of strings.")


class UserManager(BaseUserManager):
    """Creates users with email as the identifier instead of username."""

    use_in_migrations = True

    def _create_user(self, email, password, **extra_fields):
        if not email:
            raise ValueError("Users must have an email address")
        email = self.normalize_email(email)
        user = self.model(email=email, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(self, email, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", False)
        extra_fields.setdefault("is_superuser", False)
        return self._create_user(email, password, **extra_fields)

    def create_superuser(self, email, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        if extra_fields.get("is_staff") is not True:
            raise ValueError("Superuser must have is_staff=True.")
        if extra_fields.get("is_superuser") is not True:
            raise ValueError("Superuser must have is_superuser=True.")
        return self._create_user(email, password, **extra_fields)


class User(AbstractUser):
    """A Forkcast account.

    Starts as Django's built-in user (username, password, first/last name,
    email, is_staff, is_superuser) but logs in with email instead of username.
    Add project-specific fields here as normal migrations.
    """

    email = models.EmailField("email address", unique=True)
    # Simulated students created by `manage.py seed_synthetic` for demo/evaluation data.
    is_synthetic = models.BooleanField(default=False)

    USERNAME_FIELD = "email"
    EMAIL_FIELD = "email"
    REQUIRED_FIELDS = ["username"]

    objects = UserManager()

    def __str__(self):
        return self.email


class Survey(models.Model):
    """One optional dining preference survey per student."""

    student = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="survey",
    )
    date_taken = models.DateField(default=timezone.localdate)
    dietary_restrictions = models.JSONField(
        default=list, blank=True, validators=[validate_string_list]
    )
    favorite_cuisines = models.JSONField(
        default=list, blank=True, validators=[validate_string_list]
    )
    allergies = models.JSONField(default=list, blank=True, validators=[validate_string_list])
    disliked_ingredients = models.JSONField(default=list, blank=True, validators=[validate_string_list])
    spice_preference = models.CharField(
        max_length=10, default="any",
        choices=[("any", "No preference"), ("none", "Not spicy"), ("mild", "Mild"), ("medium", "Medium"), ("hot", "Hot")],
    )
    meal_priorities = models.JSONField(default=list, blank=True, validators=[validate_string_list])
    other_preferences = models.TextField(blank=True)

    def __str__(self):
        return f"Survey for {self.student.email}"
