from django.contrib.auth.models import AbstractBaseUser, BaseUserManager
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower
from django.utils import timezone

from tradepilot_apps.common.model_helpers import case_insensitive, validated_filter, validated_named_filters, validated_ordering
from tradepilot_apps.common.models import TimestampedModel
from tradepilot_apps.common.normalizers import normalize_email


class UserRole(models.TextChoices):
    ADMIN = "ADMIN"
    MANAGER = "MANAGER"
    SALES = "SALES"


class UserManager(BaseUserManager):
    use_in_migrations = True

    def _create_user(self, email: str, password: str | None, **extra_fields) -> "User":
        email = normalize_email(email)
        if not email:
            raise ValueError("An email address is required")
        user = self.model(email=email, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(self, email: str, password: str | None = None, **extra_fields) -> "User":
        extra_fields.setdefault("role", UserRole.SALES)
        return self._create_user(email, password, **extra_fields)

    def create_superuser(self, email: str, password: str | None = None, **extra_fields) -> "User":
        extra_fields["role"] = UserRole.ADMIN
        return self._create_user(email, password, **extra_fields)

    def get_by_natural_key(self, email: str) -> "User":
        return self.get(email=normalize_email(email))


class User(AbstractBaseUser, TimestampedModel):
    user_id = models.BigAutoField(primary_key=True)
    email = models.EmailField(max_length=254, unique=True, verbose_name="Email")
    name = models.CharField(max_length=255, verbose_name="Name")
    role = models.CharField(
        max_length=30, choices=UserRole.choices, default=UserRole.SALES, verbose_name="Role"
    )
    is_active = models.BooleanField(default=True, verbose_name="Is active")

    objects = UserManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["name"]

    class Meta:
        db_table = "users"
        ordering = ["email"]
        constraints = [
            # Backs up normalize_email: even a write that skips save() cannot create a case-variant duplicate.
            models.UniqueConstraint(Lower("email"), name="users_email_lower_unique"),
        ]

    def __str__(self) -> str:
        return self.email

    def save(self, *args, **kwargs) -> None:
        self.email = normalize_email(self.email)
        super().save(*args, **kwargs)

    @property
    def is_staff(self) -> bool:
        """Only ADMIN users may open the Django admin site."""
        return self.is_active and self.role == UserRole.ADMIN

    def has_perm(self, perm: str, obj=None) -> bool:
        return self.is_staff

    def has_module_perms(self, app_label: str) -> bool:
        return self.is_staff

    def record_login(self) -> None:
        self.last_login = timezone.now()
        self.save(update_fields=["last_login", "updated_at"])

    @staticmethod
    def get_active(user_id: int) -> "User | None":
        return User.objects.filter(user_id=user_id, is_active=True).first()

    @staticmethod
    def get(user_id: int, values: list[str]) -> dict | None:
        return User.objects.filter(user_id=user_id, is_active=True).values(*values).first()

    FILTERABLE = {"role", "is_active"}

    @staticmethod
    def get_all(
        values: list[str],
        ordering: str | None = None,
        filter_key: str = "",
        filter_value: str = "",
        search_key: str = "",
        from_date=None,
        to_date=None,
        named_filters: dict | None = None,
        full_view: bool = False,
    ) -> list[dict]:
        """People, by name. Without `full_view` (anyone but an ADMIN) only active people are listed and the search looks
        at names only, so nothing about an address or a closed account can be probed."""
        filters = validated_filter(filter_key, filter_value, User.FILTERABLE, User)
        filters.update(validated_named_filters(named_filters, User.FILTERABLE))
        if not full_view:
            filters["is_active"] = True
        users = User.objects.filter(**filters)
        if search_key.strip():
            term = search_key.strip()
            match = Q(name__icontains=term)
            users = users.filter(match | Q(email__icontains=term) if full_view else match)
        if from_date and full_view:
            users = users.filter(created_at__gte=from_date)
        if to_date and full_view:
            users = users.filter(created_at__lte=to_date)
        order = validated_ordering(User, ordering) if ordering else ["name", "user_id"]
        return list(users.order_by(*case_insensitive(order, {"name"})).values(*values))
