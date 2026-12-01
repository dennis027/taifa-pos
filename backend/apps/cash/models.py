from django.conf import settings
from django.db import models

from apps.catalog.models import MONEY
from apps.core.ids import uuid7
from apps.core.models import Branch, Device, TimeStamped


class CashierShift(TimeStamped):
    class Status(models.TextChoices):
        OPEN = "open", "Open"
        CLOSED = "closed", "Closed – awaiting review"
        APPROVED = "approved", "Approved"
        RETURNED = "returned", "Returned to cashier"

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT)
    device = models.ForeignKey(Device, on_delete=models.PROTECT, null=True, blank=True)
    cashier = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="shifts")
    number = models.CharField(max_length=40)
    business_day = models.DateField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN, db_index=True)
    opened_at = models.DateTimeField()
    opening_float = models.DecimalField(**MONEY)
    opening_denominations = models.JSONField(default=dict, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    counted_cash = models.DecimalField(**MONEY, null=True, blank=True)
    closing_denominations = models.JSONField(default=dict, blank=True)
    expected_cash = models.DecimalField(**MONEY, null=True, blank=True)
    difference = models.DecimalField(**MONEY, null=True, blank=True)
    device_expected_cash = models.DecimalField(**MONEY, null=True, blank=True,
                                               help_text="What the device computed at close (for comparison)")
    explanation = models.CharField(max_length=500, blank=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                    related_name="+")
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_note = models.CharField(max_length=300, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["branch", "number"], name="uniq_shift_number"),
            models.UniqueConstraint(fields=["cashier"], condition=models.Q(status="open"),
                                    name="one_open_shift_per_cashier"),
        ]

    def __str__(self):
        return f"{self.number} {self.cashier}"


class CashMovement(models.Model):
    class Kind(models.TextChoices):
        FLOAT_IN = "float_in", "Opening float"
        CASH_SALE = "cash_sale", "Cash sale"
        CASH_REFUND = "cash_refund", "Cash refund"
        EXPENSE = "expense", "Expense paid from drawer"
        WITHDRAWAL = "withdrawal", "Authorized withdrawal / safe drop"
        PAY_IN = "pay_in", "Cash paid in"

    SIGN = {"float_in": 1, "cash_sale": 1, "pay_in": 1, "cash_refund": -1, "expense": -1, "withdrawal": -1}

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    shift = models.ForeignKey(CashierShift, on_delete=models.PROTECT, related_name="cash_movements")
    kind = models.CharField(max_length=15, choices=Kind.choices)
    amount = models.DecimalField(**MONEY, help_text="Signed: + into drawer, − out of drawer")
    reference_type = models.CharField(max_length=30, blank=True)
    reference_id = models.CharField(max_length=64, blank=True)
    note = models.CharField(max_length=300, blank=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    approval = models.ForeignKey("accounts.ApprovalRecord", on_delete=models.PROTECT, null=True, blank=True)
    occurred_at = models.DateTimeField()


class Expense(TimeStamped):
    class Category(models.TextChoices):
        ELECTRICITY = "electricity"
        WATER = "water"
        RENT = "rent"
        SALARIES = "salaries"
        TRANSPORT = "transport"
        REPAIRS = "repairs"
        CLEANING = "cleaning"
        ENTERTAINMENT = "entertainment"
        SUPPLIES = "supplies"
        OTHER = "other"

    class Status(models.TextChoices):
        PENDING = "pending"
        APPROVED = "approved"
        REJECTED = "rejected"

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT)
    category = models.CharField(max_length=20, choices=Category.choices)
    amount = models.DecimalField(**MONEY)
    description = models.CharField(max_length=300)
    payment_method = models.CharField(max_length=10, default="cash")
    paid_from_shift = models.ForeignKey(CashierShift, on_delete=models.PROTECT, null=True, blank=True,
                                        related_name="expenses")
    payee = models.CharField(max_length=100, blank=True)
    attachment = models.FileField(upload_to="expenses/", blank=True)
    business_day = models.DateField()
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    occurred_at = models.DateTimeField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True,
                                    related_name="+")

    class Meta:
        constraints = [models.CheckConstraint(condition=models.Q(amount__gt=0), name="expense_amount_positive")]
