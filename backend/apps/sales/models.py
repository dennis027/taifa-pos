from decimal import Decimal

from django.conf import settings
from django.core.serializers.json import DjangoJSONEncoder
from django.db import models
from django.utils import timezone

from apps.catalog.models import MONEY, QTY, Product, ProductServing, RecipeVersion
from apps.core.ids import uuid7
from apps.core.models import Branch, Department, Device, StockLocation, TimeStamped


class Order(TimeStamped):
    class Type(models.TextChoices):
        WALK_IN = "walk_in", "Walk-in"
        TABLE = "table", "Table"
        TAKEAWAY = "takeaway", "Takeaway"
        BAR_COUNTER = "bar_counter", "Bar counter"
        ROOM = "room", "Room / service"

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        PARTIALLY_PAID = "partially_paid", "Partially paid"
        AWAITING_VERIFICATION = "awaiting_verification", "Awaiting payment verification"
        PAID = "paid", "Paid"
        CANCELLED = "cancelled", "Cancelled"

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT)
    department = models.ForeignKey(Department, on_delete=models.PROTECT, null=True, blank=True)
    business_day = models.DateField(db_index=True)
    number = models.CharField(max_length=40)
    short_no = models.PositiveIntegerField(default=0)
    order_type = models.CharField(max_length=20, choices=Type.choices, default=Type.WALK_IN)
    table_label = models.CharField(max_length=30, blank=True)
    customer_name = models.CharField(max_length=100, blank=True)
    opened_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    shift = models.ForeignKey("cash.CashierShift", on_delete=models.PROTECT, null=True, blank=True,
                              related_name="orders")
    device = models.ForeignKey(Device, on_delete=models.PROTECT, null=True, blank=True)
    status = models.CharField(max_length=30, choices=Status.choices, default=Status.OPEN, db_index=True)
    note = models.CharField(max_length=300, blank=True)
    subtotal = models.DecimalField(**MONEY, default=0)
    discount_total = models.DecimalField(**MONEY, default=0)
    tax_total = models.DecimalField(**MONEY, default=0)
    total = models.DecimalField(**MONEY, default=0)
    paid_total = models.DecimalField(**MONEY, default=0, help_text="Confirmed payments only")
    pending_total = models.DecimalField(**MONEY, default=0, help_text="Unverified / pending payments")
    balance = models.DecimalField(**MONEY, default=0)
    opened_at = models.DateTimeField()
    closed_at = models.DateTimeField(null=True, blank=True)
    cancelled_reason = models.CharField(max_length=300, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["branch", "number"], name="uniq_order_number")]
        indexes = [models.Index(fields=["branch", "business_day", "status"])]

    def __str__(self):
        return self.number


class OrderLine(TimeStamped):
    class Status(models.TextChoices):
        ACTIVE = "active"
        VOIDED = "voided"

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name="lines")
    product = models.ForeignKey(Product, on_delete=models.PROTECT)
    serving = models.ForeignKey(ProductServing, on_delete=models.PROTECT)
    description = models.CharField(max_length=200)
    qty = models.DecimalField(**QTY)
    unit_price = models.DecimalField(**MONEY)
    list_price = models.DecimalField(**MONEY, null=True, blank=True, help_text="Price list price at the time")
    discount_amount = models.DecimalField(**MONEY, default=0)
    tax_rate = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    tax_amount = models.DecimalField(**MONEY, default=0)
    line_total = models.DecimalField(**MONEY, default=0)
    cost_amount = models.DecimalField(**MONEY, default=0)
    recipe_version = models.ForeignKey(RecipeVersion, on_delete=models.PROTECT, null=True, blank=True)
    deduct_location = models.ForeignKey(StockLocation, on_delete=models.PROTECT, null=True, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE)
    is_complimentary = models.BooleanField(default=False)
    note = models.CharField(max_length=200, blank=True)
    void_reason = models.CharField(max_length=300, blank=True)
    added_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    added_at = models.DateTimeField()
    device = models.ForeignKey(Device, on_delete=models.PROTECT, null=True, blank=True)
    price_list_version = models.PositiveIntegerField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=["product", "added_at"])]
        constraints = [models.CheckConstraint(condition=models.Q(qty__gt=0), name="line_qty_positive")]

    def compute(self):
        gross = (self.qty * self.unit_price).quantize(Decimal("0.01"))
        if self.is_complimentary:
            self.discount_amount = gross
        self.line_total = max(gross - self.discount_amount, Decimal("0"))
        rate = self.tax_rate or Decimal("0")
        self.tax_amount = (self.line_total * rate / (100 + rate)).quantize(Decimal("0.01")) if rate else Decimal(0)


class Payment(TimeStamped):
    class Method(models.TextChoices):
        CASH = "cash", "Cash"
        MPESA = "mpesa", "M-Pesa"
        CARD = "card", "Card"
        BANK = "bank", "Bank transfer"

    class Status(models.TextChoices):
        CONFIRMED = "confirmed", "Confirmed"
        PENDING = "pending", "Pending confirmation (STK sent)"
        UNVERIFIED = "unverified", "Unverified (manual M-Pesa code)"
        FAILED = "failed", "Failed"
        REVERSED = "reversed", "Reversed"

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT)
    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name="payments")
    shift = models.ForeignKey("cash.CashierShift", on_delete=models.PROTECT, null=True, blank=True,
                              related_name="payments")
    method = models.CharField(max_length=10, choices=Method.choices)
    amount = models.DecimalField(**MONEY, help_text="Amount applied to the order")
    tendered = models.DecimalField(**MONEY, default=0)
    change_given = models.DecimalField(**MONEY, default=0)
    status = models.CharField(max_length=12, choices=Status.choices)
    reference = models.CharField(max_length=60, blank=True, db_index=True)
    phone = models.CharField(max_length=20, blank=True)
    received_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    occurred_at = models.DateTimeField()
    confirmed_at = models.DateTimeField(null=True, blank=True)
    device = models.ForeignKey(Device, on_delete=models.PROTECT, null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=["shift", "method", "status"]), models.Index(fields=["branch", "occurred_at"])]
        constraints = [models.CheckConstraint(condition=models.Q(amount__gt=0), name="payment_amount_positive")]


class MpesaTransaction(TimeStamped):
    class Kind(models.TextChoices):
        STK = "stk"
        C2B = "c2b"

    class Status(models.TextChoices):
        PENDING = "pending"
        CONFIRMED = "confirmed"
        FAILED = "failed"

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, null=True, blank=True)
    kind = models.CharField(max_length=5, choices=Kind.choices)
    merchant_request_id = models.CharField(max_length=60, blank=True)
    checkout_request_id = models.CharField(max_length=60, null=True, blank=True, unique=True)
    mpesa_receipt_number = models.CharField(max_length=30, null=True, blank=True, unique=True)
    phone = models.CharField(max_length=20, blank=True)
    payer_name = models.CharField(max_length=100, blank=True)
    amount = models.DecimalField(**MONEY)
    account_reference = models.CharField(max_length=40, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    result_code = models.CharField(max_length=10, blank=True)
    result_desc = models.CharField(max_length=200, blank=True)
    raw = models.JSONField(default=dict, blank=True, encoder=DjangoJSONEncoder)
    payment = models.OneToOneField(Payment, on_delete=models.PROTECT, null=True, blank=True,
                                   related_name="mpesa_transaction")
    transaction_time = models.DateTimeField(null=True, blank=True)


class Receipt(models.Model):
    class Kind(models.TextChoices):
        SALE = "sale"
        INTERIM_BILL = "interim_bill"
        REPRINT = "reprint"

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT)
    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name="receipts")
    number = models.CharField(max_length=50)
    kind = models.CharField(max_length=15, choices=Kind.choices, default=Kind.SALE)
    issued_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    issued_at = models.DateTimeField(default=timezone.now)
    device = models.ForeignKey(Device, on_delete=models.PROTECT, null=True, blank=True)
    snapshot = models.JSONField(default=dict, encoder=DjangoJSONEncoder,
                                help_text="Exact receipt content as printed, so reprints are identical")
    reprint_of = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["branch", "number"], name="uniq_receipt_number")]
