from django.conf import settings
from django.core.serializers.json import DjangoJSONEncoder
from django.db import models

from apps.audit.models import ImmutableModel
from apps.core.ids import uuid7
from apps.core.models import Branch, Device


class SyncInboundEvent(ImmutableModel):
    """Every event a device pushed. UNIQUE(event_id) makes push idempotent."""

    class Status(models.TextChoices):
        ACCEPTED = "accepted"
        ACCEPTED_WITH_ALERT = "accepted_with_alert"
        REJECTED = "rejected"

    event_id = models.UUIDField(primary_key=True)
    device = models.ForeignKey(Device, on_delete=models.PROTECT, related_name="events")
    device_seq = models.BigIntegerField()
    type = models.CharField(max_length=60, db_index=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True)
    payload = models.JSONField(encoder=DjangoJSONEncoder)
    occurred_at = models.DateTimeField()
    received_at = models.DateTimeField(auto_now_add=True)
    status = models.CharField(max_length=20, choices=Status.choices)
    result = models.JSONField(default=dict, encoder=DjangoJSONEncoder)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["device", "device_seq"], name="uniq_device_seq")]
        indexes = [models.Index(fields=["device", "received_at"])]


class SyncAlert(models.Model):
    class Kind(models.TextChoices):
        NEGATIVE_STOCK = "negative_stock", "Negative stock"
        STALE_PRICE = "stale_price", "Sold at outdated price"
        PRICE_OVERRIDE = "price_override", "Price differs from price list"
        DISCOUNT_LIMIT = "discount_limit", "Discount above limit without approval"
        OVERPAID_ORDER = "overpaid_order", "Order overpaid"
        LINE_AFTER_CLOSE = "line_after_close", "Item added after order was paid"
        INACTIVE_PRODUCT = "inactive_product", "Inactive product sold"
        REVOKED_USER_ACTION = "revoked_user_action", "Action by inactive/unauthorized user"
        UNAUTHORIZED_APPROVAL = "unauthorized_approval", "Approval by user without permission"
        CLOCK_SKEW = "clock_skew", "Device clock skew"
        SEQUENCE_GAP = "sequence_gap", "Missing device events"
        REJECTED_EVENT = "rejected_event", "Event rejected"
        CASH_DIFFERENCE = "cash_difference", "Shift cash difference"
        MPESA_UNVERIFIED = "mpesa_unverified", "M-Pesa payment could not be verified"

    class Severity(models.TextChoices):
        INFO = "info"
        WARNING = "warning"
        CRITICAL = "critical"

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT)
    kind = models.CharField(max_length=30, choices=Kind.choices, db_index=True)
    severity = models.CharField(max_length=10, choices=Severity.choices, default=Severity.WARNING)
    message = models.CharField(max_length=400)
    subject_type = models.CharField(max_length=40, blank=True)
    subject_id = models.CharField(max_length=64, blank=True)
    event_id = models.UUIDField(null=True, blank=True)
    device = models.ForeignKey(Device, on_delete=models.PROTECT, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    resolved = models.BooleanField(default=False, db_index=True)
    resolved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    resolution_note = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-created_at"]
