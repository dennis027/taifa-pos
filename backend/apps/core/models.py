from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import models
from django.utils import timezone

from .ids import uuid7

NAIROBI = ZoneInfo("Africa/Nairobi")


class TimeStamped(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True, db_index=True)

    class Meta:
        abstract = True


class Organization(TimeStamped):
    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    name = models.CharField(max_length=200)
    kra_pin = models.CharField(max_length=20, blank=True)
    vat_registered = models.BooleanField(default=True)

    def __str__(self):
        return self.name


class Branch(TimeStamped):
    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    organization = models.ForeignKey(Organization, on_delete=models.PROTECT, related_name="branches")
    code = models.CharField(max_length=6, help_text="Short code used in document numbers, e.g. TA")
    name = models.CharField(max_length=200)
    address = models.CharField(max_length=300, blank=True)
    phone = models.CharField(max_length=30, blank=True)
    business_day_cutoff = models.TimeField(
        default=time(6, 0),
        help_text="Sales before this local time belong to the previous business day.",
    )
    receipt_footer = models.CharField(max_length=200, blank=True, default="Asante! Karibu tena.")
    mpesa_till = models.CharField(max_length=20, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["organization", "code"], name="uniq_branch_code")]
        verbose_name_plural = "branches"

    def __str__(self):
        return f"{self.name} ({self.code})"

    def business_day_for(self, moment: datetime | None = None) -> date:
        return business_day_for(moment or timezone.now(), self.business_day_cutoff)


def business_day_for(moment: datetime, cutoff: time) -> date:
    local = moment.astimezone(NAIROBI)
    if local.time() < cutoff:
        return local.date() - timedelta(days=1)
    return local.date()


class Department(TimeStamped):
    class Kind(models.TextChoices):
        BAR = "bar", "Bar"
        RESTAURANT = "restaurant", "Restaurant"
        OTHER = "other", "Other"

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="departments")
    kind = models.CharField(max_length=20, choices=Kind.choices)
    name = models.CharField(max_length=100)

    def __str__(self):
        return f"{self.branch.code} · {self.name}"


class StockLocation(TimeStamped):
    class Kind(models.TextChoices):
        STORE = "store", "Store"
        COUNTER = "counter", "Counter"
        KITCHEN = "kitchen", "Kitchen"
        TRANSIT = "transit", "In transit"

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="locations")
    department = models.ForeignKey(Department, on_delete=models.PROTECT, related_name="locations")
    name = models.CharField(max_length=100)
    kind = models.CharField(max_length=20, choices=Kind.choices, default=Kind.COUNTER)
    allows_sales = models.BooleanField(default=True)
    is_active = models.BooleanField(default=True)

    def save(self, *args, **kwargs):
        self.branch_id = self.department.branch_id
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.branch.code} · {self.name}"


class Device(TimeStamped):
    class Kind(models.TextChoices):
        POS = "pos", "POS terminal"
        BACKOFFICE = "backoffice", "Back-office"
        KDS = "kds", "Kitchen display"

    class Status(models.TextChoices):
        PENDING = "pending", "Awaiting registration"
        ACTIVE = "active", "Active"
        REVOKED = "revoked", "Revoked"

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="devices")
    code = models.CharField(max_length=6, help_text="Short code used in document numbers, e.g. P03")
    name = models.CharField(max_length=100)
    kind = models.CharField(max_length=20, choices=Kind.choices, default=Kind.POS)
    default_location = models.ForeignKey(
        StockLocation, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    registration_code = models.CharField(max_length=12, blank=True, db_index=True)
    registration_expires_at = models.DateTimeField(null=True, blank=True)
    token_hash = models.CharField(max_length=128, blank=True, db_index=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    last_seen_at = models.DateTimeField(null=True, blank=True)
    last_device_seq = models.BigIntegerField(default=0)
    registered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )

    class Meta:
        constraints = [models.UniqueConstraint(fields=["branch", "code"], name="uniq_device_code")]

    def __str__(self):
        return f"{self.branch.code}-{self.code} {self.name}"
