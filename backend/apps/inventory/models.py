from decimal import Decimal

from django.conf import settings
from django.db import models
from django.utils import timezone

from apps.audit.models import ImmutableModel
from apps.catalog.models import MONEY, QTY, Product, ProductPackaging
from apps.core.ids import uuid7
from apps.core.models import Branch, Device, StockLocation, TimeStamped


class MovementType(models.TextChoices):
    OPENING_BALANCE = "opening_balance", "Opening balance (initial load)"
    PURCHASE_RECEIPT = "purchase_receipt", "Goods received"
    PURCHASE_RETURN = "purchase_return", "Returned to supplier"
    SALE = "sale", "Sale"
    RECIPE_CONSUMPTION = "recipe_consumption", "Recipe consumption"
    SALE_REVERSAL = "sale_reversal", "Sale reversal (void)"
    CUSTOMER_RETURN = "customer_return", "Customer return"
    WASTAGE = "wastage", "Wastage"
    TRANSFER_OUT = "transfer_out", "Transfer out"
    TRANSFER_IN = "transfer_in", "Transfer in"
    ADJUSTMENT = "adjustment", "Count adjustment"


class StockMovement(ImmutableModel):
    """The stock ledger. The ONLY way stock changes. Never updated or deleted."""

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT)
    location = models.ForeignKey(StockLocation, on_delete=models.PROTECT, related_name="movements")
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name="movements")
    movement_type = models.CharField(max_length=30, choices=MovementType.choices)
    qty = models.DecimalField(**QTY, help_text="Signed, base units")
    unit_cost = models.DecimalField(max_digits=14, decimal_places=4, default=0)
    business_day = models.DateField()
    occurred_at = models.DateTimeField()
    received_at = models.DateTimeField(auto_now_add=True)
    source_type = models.CharField(max_length=40)
    source_id = models.CharField(max_length=64)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True)
    device = models.ForeignKey(Device, on_delete=models.PROTECT, null=True, blank=True)
    origin_event_id = models.UUIDField(null=True, blank=True)
    reverses = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True)
    note = models.CharField(max_length=200, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["location", "product", "occurred_at"]),
            models.Index(fields=["branch", "business_day", "movement_type"]),
            models.Index(fields=["source_type", "source_id"]),
        ]
        constraints = [models.CheckConstraint(condition=~models.Q(qty=0), name="movement_qty_nonzero")]


class InventoryBalance(models.Model):
    """Projection of StockMovement, updated in the same transaction."""

    location = models.ForeignKey(StockLocation, on_delete=models.PROTECT, related_name="balances")
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name="balances")
    qty_on_hand = models.DecimalField(**QTY, default=0)
    last_movement_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True, db_index=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["location", "product"], name="uniq_balance")]


class Supplier(TimeStamped):
    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    organization = models.ForeignKey("core.Organization", on_delete=models.PROTECT)
    name = models.CharField(max_length=150)
    contact_person = models.CharField(max_length=100, blank=True)
    phone = models.CharField(max_length=30, blank=True)
    email = models.EmailField(blank=True)
    kra_pin = models.CharField(max_length=20, blank=True)
    is_active = models.BooleanField(default=True)

    def __str__(self):
        return self.name


class GoodsReceivedNote(TimeStamped):
    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT)
    location = models.ForeignKey(StockLocation, on_delete=models.PROTECT)
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, null=True, blank=True)
    number = models.CharField(max_length=40)
    delivery_note_no = models.CharField(max_length=60, blank=True)
    received_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    received_at = models.DateTimeField(default=timezone.now)
    business_day = models.DateField()
    device = models.ForeignKey(Device, on_delete=models.PROTECT, null=True, blank=True)
    note = models.CharField(max_length=300, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["branch", "number"], name="uniq_grn_number")]


class GRNLine(models.Model):
    grn = models.ForeignKey(GoodsReceivedNote, on_delete=models.PROTECT, related_name="lines")
    product = models.ForeignKey(Product, on_delete=models.PROTECT)
    packaging = models.ForeignKey(ProductPackaging, on_delete=models.PROTECT, null=True, blank=True)
    qty_packs = models.DecimalField(**QTY)
    qty_in_base = models.DecimalField(**QTY)
    unit_cost = models.DecimalField(max_digits=14, decimal_places=4, help_text="Per base unit")
    line_cost = models.DecimalField(**MONEY)


class Wastage(TimeStamped):
    class Status(models.TextChoices):
        PENDING = "pending"
        APPROVED = "approved"
        REJECTED = "rejected"

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT)
    location = models.ForeignKey(StockLocation, on_delete=models.PROTECT)
    business_day = models.DateField()
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    occurred_at = models.DateTimeField()
    device = models.ForeignKey(Device, on_delete=models.PROTECT, null=True, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                    related_name="+")
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_note = models.CharField(max_length=300, blank=True)
    note = models.CharField(max_length=300, blank=True)


class WastageLine(models.Model):
    class Reason(models.TextChoices):
        SPILLAGE = "spillage"
        BREAKAGE = "breakage"
        EXPIRED = "expired"
        DAMAGED = "damaged"
        KITCHEN_WASTE = "kitchen_waste"
        COMPLIMENTARY = "complimentary"
        STAFF_CONSUMPTION = "staff_consumption"
        VOID_AFTER_PREP = "void_after_prep"

    wastage = models.ForeignKey(Wastage, on_delete=models.PROTECT, related_name="lines")
    product = models.ForeignKey(Product, on_delete=models.PROTECT)
    qty_in_base = models.DecimalField(**QTY)
    reason = models.CharField(max_length=30, choices=Reason.choices)
    cost_value = models.DecimalField(**MONEY, default=0)


class StockSession(TimeStamped):
    """An opening/closing/spot count of one location. Blind: expected qty is computed server-side."""

    class Kind(models.TextChoices):
        OPENING = "opening"
        CLOSING = "closing"
        SPOT = "spot"

    class Status(models.TextChoices):
        COUNTING = "counting"
        SUBMITTED = "submitted"
        APPROVED = "approved"
        REJECTED = "rejected"

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT)
    location = models.ForeignKey(StockLocation, on_delete=models.PROTECT, related_name="sessions")
    business_day = models.DateField()
    kind = models.CharField(max_length=10, choices=Kind.choices)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.COUNTING)
    cutoff_at = models.DateTimeField(help_text="Movements after this moment are excluded from expected stock")
    counted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    submitted_at = models.DateTimeField(null=True, blank=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                    related_name="+")
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_note = models.CharField(max_length=300, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["location", "business_day", "kind"],
                condition=models.Q(kind__in=["opening", "closing"]) & ~models.Q(status="rejected"),
                name="one_opening_closing_per_day",
            )
        ]


class StockCountLine(models.Model):
    session = models.ForeignKey(StockSession, on_delete=models.CASCADE, related_name="lines")
    product = models.ForeignKey(Product, on_delete=models.PROTECT)
    counted_qty = models.DecimalField(**QTY)
    breakdown = models.JSONField(default=dict, blank=True, help_text='e.g. {"crate": 12, "btl": 20}')
    expected_qty = models.DecimalField(**QTY, null=True, blank=True)
    variance_qty = models.DecimalField(**QTY, null=True, blank=True)
    unit_cost = models.DecimalField(max_digits=14, decimal_places=4, default=0)
    explanation = models.CharField(max_length=300, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["session", "product"], name="uniq_count_line")]

    @property
    def variance_value(self) -> Decimal:
        return ((self.variance_qty or Decimal(0)) * self.unit_cost).quantize(Decimal("0.01"))
