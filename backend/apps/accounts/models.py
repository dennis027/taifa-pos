from decimal import Decimal

from django.contrib.auth.hashers import check_password, make_password
from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils import timezone

from apps.core.ids import uuid7
from apps.core.models import Branch, Device, Organization, TimeStamped


class User(AbstractUser):
    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    organization = models.ForeignKey(Organization, on_delete=models.PROTECT, null=True, blank=True)
    full_name = models.CharField(max_length=150, blank=True)
    phone = models.CharField(max_length=30, blank=True)
    pin_hash = models.CharField(max_length=200, blank=True)
    failed_pin_attempts = models.PositiveIntegerField(default=0)
    locked_until = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True, db_index=True)

    def display_name(self) -> str:
        return self.full_name or self.get_full_name() or self.username

    def set_pin(self, pin: str):
        if not (pin.isdigit() and 4 <= len(pin) <= 6):
            raise ValueError("PIN must be 4-6 digits")
        self.pin_hash = make_password(pin)

    def check_pin(self, pin: str) -> bool:
        return bool(self.pin_hash) and check_password(pin, self.pin_hash)

    def is_locked(self) -> bool:
        return bool(self.locked_until and self.locked_until > timezone.now())

    def __str__(self):
        return self.display_name()


class Permission(models.Model):
    code = models.CharField(max_length=60, unique=True)
    description = models.CharField(max_length=200)

    def __str__(self):
        return self.code


class Role(TimeStamped):
    organization = models.ForeignKey(Organization, on_delete=models.PROTECT, related_name="roles")
    name = models.CharField(max_length=80)
    permissions = models.ManyToManyField(Permission, through="RolePermission", related_name="roles")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["organization", "name"], name="uniq_role_name")]

    def __str__(self):
        return self.name


class RolePermission(models.Model):
    role = models.ForeignKey(Role, on_delete=models.CASCADE)
    permission = models.ForeignKey(Permission, on_delete=models.CASCADE)
    limit_value = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True,
        help_text="Optional limit, e.g. max discount percent for sales.discount",
    )

    class Meta:
        constraints = [models.UniqueConstraint(fields=["role", "permission"], name="uniq_role_perm")]


class UserBranchRole(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="branch_roles")
    branch = models.ForeignKey(
        Branch, on_delete=models.CASCADE, null=True, blank=True,
        help_text="Leave empty for an organization-wide assignment.",
    )
    role = models.ForeignKey(Role, on_delete=models.PROTECT)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "branch", "role"], name="uniq_user_branch_role")]


def effective_permissions(user: User, branch: Branch | None) -> dict[str, Decimal | None]:
    """Map permission code -> limit (None = unlimited) for this user at this branch."""
    from .permissions import ALL

    if not user.is_active:
        return {}
    if user.is_superuser:
        return {code: None for code in ALL}
    qs = RolePermission.objects.filter(role__userbranchrole__user=user).select_related("permission")
    if branch is not None:
        qs = qs.filter(models.Q(role__userbranchrole__branch=branch) | models.Q(role__userbranchrole__branch__isnull=True))
    perms: dict[str, Decimal | None] = {}
    for rp in qs:
        code = rp.permission.code
        if code in perms and perms[code] is None:
            continue
        if rp.limit_value is None or code not in perms:
            perms[code] = rp.limit_value
        else:
            perms[code] = max(perms[code], rp.limit_value)
    return perms


def has_perm(user: User, branch: Branch | None, code: str) -> bool:
    return code in effective_permissions(user, branch)


class LoginEvent(models.Model):
    class Method(models.TextChoices):
        PASSWORD = "password"
        PIN = "pin"
        OFFLINE_PIN = "offline_pin"

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    user = models.ForeignKey(User, on_delete=models.PROTECT, null=True, blank=True)
    username_attempted = models.CharField(max_length=150, blank=True)
    device = models.ForeignKey(Device, on_delete=models.PROTECT, null=True, blank=True)
    method = models.CharField(max_length=20, choices=Method.choices)
    success = models.BooleanField()
    reason = models.CharField(max_length=100, blank=True)
    ip = models.GenericIPAddressField(null=True, blank=True)
    occurred_at = models.DateTimeField(default=timezone.now, db_index=True)


class ApprovalRecord(models.Model):
    """A manager override. Created online or offline (synced via approval.granted)."""

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT)
    permission_code = models.CharField(max_length=60)
    requested_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="approvals_requested")
    approved_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="approvals_given")
    reason = models.CharField(max_length=300, blank=True)
    subject_type = models.CharField(max_length=50, blank=True)
    subject_id = models.CharField(max_length=64, blank=True)
    details = models.JSONField(default=dict, blank=True)
    device = models.ForeignKey(Device, on_delete=models.PROTECT, null=True, blank=True)
    occurred_at = models.DateTimeField(default=timezone.now)
    approver_was_authorized = models.BooleanField(default=True)
    used_at = models.DateTimeField(null=True, blank=True)
