from decimal import Decimal

from django.db import transaction
from django.db.models import Count, Q, Sum
from django.utils import timezone

from apps.audit.models import audit
from apps.sync.models import SyncAlert

from .models import CashierShift, CashMovement, Expense

ZERO = Decimal("0")


class ShiftError(Exception):
    pass


@transaction.atomic
def open_shift(ctx, *, shift_id, number: str, opening_float, denominations=None) -> CashierShift:
    if CashierShift.objects.filter(pk=shift_id).exists():
        raise ShiftError("Shift already exists")
    if CashierShift.objects.filter(cashier=ctx.actor, status=CashierShift.Status.OPEN).exists():
        raise ShiftError(f"{ctx.actor} already has an open shift")
    opening_float = Decimal(str(opening_float))
    if opening_float < 0:
        raise ShiftError("Opening float cannot be negative")
    shift = CashierShift.objects.create(
        id=shift_id, branch=ctx.branch, device=ctx.device, cashier=ctx.actor, number=number,
        business_day=ctx.branch.business_day_for(ctx.occurred_at), opened_at=ctx.occurred_at,
        opening_float=opening_float, opening_denominations=denominations or {},
    )
    if opening_float:
        record_cash_movement(ctx, shift, kind="float_in", amount=opening_float, note="Opening float")
    audit("shift.opened", shift, user=ctx.actor, device=ctx.device, branch=ctx.branch,
          after={"number": number, "float": opening_float}, reference=ctx.event_id or "",
          occurred_at=ctx.occurred_at)
    return shift


def record_cash_movement(ctx, shift: CashierShift, *, kind: str, amount, reference_type="", reference_id="",
                         note="", approval=None, movement_id=None) -> CashMovement:
    shift = CashierShift.objects.select_for_update().filter(pk=shift.pk, branch=ctx.branch).first()
    if shift is None:
        raise ShiftError("Shift does not belong to this branch")
    if kind not in CashMovement.SIGN:
        raise ShiftError(f"Unknown cash movement kind {kind}")
    amount = abs(Decimal(str(amount)))
    if amount == 0:
        raise ShiftError("Amount must be non-zero")
    if shift.status != CashierShift.Status.OPEN:
        raise ShiftError("Shift is not open")
    kwargs = {"id": movement_id} if movement_id else {}
    mv = CashMovement.objects.create(
        shift=shift, kind=kind, amount=amount * CashMovement.SIGN[kind], reference_type=reference_type,
        reference_id=str(reference_id), note=note[:300], actor=ctx.actor, approval=approval,
        occurred_at=ctx.occurred_at, **kwargs,
    )
    return mv


@transaction.atomic
def drawer_movement(ctx, shift: CashierShift, *, movement_id, kind: str, amount, note="", category="other",
                    approval_id=None) -> CashMovement:
    """Mid-shift cash out/in: safe drop, expense paid from drawer, pay-in."""
    from apps.sales.services import check_authority

    if CashMovement.objects.filter(pk=movement_id).exists():
        raise ShiftError("Cash movement already exists")
    approval = None
    if kind == "withdrawal":
        approval = check_authority(ctx, "cash.withdrawal", approval_id, shift, "Cash withdrawal")
    elif kind == "expense":
        approval = check_authority(ctx, "cash.expense", approval_id, shift, "Expense from drawer")
    mv = record_cash_movement(ctx, shift, kind=kind, amount=amount, note=note, approval=approval,
                              movement_id=movement_id)
    if kind == "expense":
        exp = Expense.objects.create(
            branch=ctx.branch, category=category, amount=abs(Decimal(str(amount))), description=note or "Drawer expense",
            payment_method="cash", paid_from_shift=shift, business_day=shift.business_day,
            recorded_by=ctx.actor, occurred_at=ctx.occurred_at,
        )
        mv.reference_type, mv.reference_id = "expense", str(exp.pk)
        CashMovement.objects.filter(pk=mv.pk).update(reference_type="expense", reference_id=str(exp.pk))
    audit(f"cash.{kind}", mv, user=ctx.actor, device=ctx.device, branch=ctx.branch,
          after={"amount": mv.amount, "note": note}, reference=ctx.event_id or "", occurred_at=ctx.occurred_at)
    return mv


def expected_cash(shift: CashierShift) -> Decimal:
    return shift.cash_movements.aggregate(s=Sum("amount"))["s"] or ZERO


def shift_summary(shift: CashierShift) -> dict:
    from apps.sales.models import Order, OrderLine, Payment

    by_kind = {r["kind"]: r["s"] for r in shift.cash_movements.values("kind").annotate(s=Sum("amount"))}
    pays = shift.payments.values("method", "status").annotate(s=Sum("amount"), n=Count("id"))
    lines = OrderLine.objects.filter(order__shift=shift)
    return {
        "shift_id": str(shift.pk), "number": shift.number, "cashier": str(shift.cashier),
        "status": shift.status, "opened_at": shift.opened_at, "closed_at": shift.closed_at,
        "business_day": shift.business_day,
        "opening_float": shift.opening_float,
        "cash_sales": by_kind.get("cash_sale", ZERO),
        "pay_ins": by_kind.get("pay_in", ZERO),
        "cash_refunds": -by_kind.get("cash_refund", ZERO),
        "cash_expenses": -by_kind.get("expense", ZERO),
        "withdrawals": -by_kind.get("withdrawal", ZERO),
        "expected_cash": expected_cash(shift),
        "counted_cash": shift.counted_cash, "difference": shift.difference, "explanation": shift.explanation,
        "payments": [{"method": p["method"], "status": p["status"], "amount": p["s"], "count": p["n"]} for p in pays],
        "orders": shift.orders.exclude(status=Order.Status.CANCELLED).count(),
        "open_orders": shift.orders.filter(status__in=[Order.Status.OPEN, Order.Status.PARTIALLY_PAID,
                                                       Order.Status.AWAITING_VERIFICATION]).count(),
        "sales_total": shift.orders.exclude(status=Order.Status.CANCELLED).aggregate(s=Sum("total"))["s"] or ZERO,
        "discounts": lines.filter(status="active").aggregate(s=Sum("discount_amount"))["s"] or ZERO,
        "voids": lines.filter(status="voided").count(),
        "voided_value": lines.filter(status="voided").aggregate(s=Sum("line_total"))["s"] or ZERO,
        "cancelled_orders": shift.orders.filter(status=Order.Status.CANCELLED).count(),
        "reviewed_by": str(shift.reviewed_by) if shift.reviewed_by else None, "review_note": shift.review_note,
    }


@transaction.atomic
def close_shift(ctx, shift: CashierShift, *, counted_cash, denominations=None, explanation="",
                device_expected=None) -> CashierShift:
    shift = CashierShift.objects.select_for_update().get(pk=shift.pk)
    if shift.status not in (CashierShift.Status.OPEN, CashierShift.Status.RETURNED):
        raise ShiftError("Shift is not open")
    from apps.sales.models import Order

    outstanding = shift.orders.filter(status__in=[Order.Status.OPEN, Order.Status.PARTIALLY_PAID,
                                                   Order.Status.AWAITING_VERIFICATION]).count()
    if outstanding:
        raise ShiftError(f"Cannot close shift while {outstanding} order(s) are open or awaiting payment verification")
    if shift.cashier_id != ctx.actor.pk:
        from apps.sales.services import check_authority
        check_authority(ctx, "cash.review_shift", None, shift, "Closing another cashier's shift")
    counted = Decimal(str(counted_cash))
    shift.counted_cash = counted
    shift.closing_denominations = denominations or {}
    shift.expected_cash = expected_cash(shift)
    shift.difference = counted - shift.expected_cash
    shift.device_expected_cash = Decimal(str(device_expected)) if device_expected is not None else None
    shift.explanation = explanation[:500]
    shift.closed_at = ctx.occurred_at
    shift.status = CashierShift.Status.CLOSED
    shift.save()
    if shift.difference:
        ctx.alert(SyncAlert.Kind.CASH_DIFFERENCE,
                  f"Shift {shift.number} ({shift.cashier}) cash {'short' if shift.difference < 0 else 'over'} "
                  f"by {abs(shift.difference)}: {explanation or 'no explanation'}", shift,
                  SyncAlert.Severity.WARNING if abs(shift.difference) < 1000 else SyncAlert.Severity.CRITICAL)
    audit("shift.closed", shift, user=ctx.actor, device=ctx.device, branch=ctx.branch,
          after={"counted": counted, "expected": shift.expected_cash, "difference": shift.difference},
          reason=explanation, reference=ctx.event_id or "", occurred_at=ctx.occurred_at)
    return shift


@transaction.atomic
def review_shift(shift: CashierShift, *, reviewer, approve: bool, note="") -> CashierShift:
    shift = CashierShift.objects.select_for_update().get(pk=shift.pk)
    if shift.status != CashierShift.Status.CLOSED:
        raise ShiftError("Only closed shifts can be reviewed")
    if reviewer.pk == shift.cashier_id:
        raise ShiftError("You cannot review your own shift")
    if shift.difference and not shift.explanation and approve and not note:
        raise ShiftError("A note is required to approve a shift with an unexplained difference")
    shift.status = CashierShift.Status.APPROVED if approve else CashierShift.Status.RETURNED
    shift.reviewed_by, shift.reviewed_at, shift.review_note = reviewer, timezone.now(), note[:300]
    shift.save()
    audit("shift.reviewed", shift, user=reviewer, branch=shift.branch, after={"status": shift.status}, reason=note)
    return shift


@transaction.atomic
def reopen_shift(shift: CashierShift, *, user, reason: str) -> CashierShift:
    if not reason:
        raise ShiftError("A reason is required")
    shift = CashierShift.objects.select_for_update().get(pk=shift.pk)
    if shift.status not in (CashierShift.Status.CLOSED, CashierShift.Status.APPROVED):
        raise ShiftError("Shift is not closed")
    if CashierShift.objects.filter(cashier=shift.cashier, status=CashierShift.Status.OPEN).exists():
        raise ShiftError("Cashier already has another open shift")
    before = {"status": shift.status, "counted": shift.counted_cash}
    shift.status = CashierShift.Status.OPEN
    shift.save()
    audit("shift.reopened", shift, user=user, branch=shift.branch, before=before, after={"status": "open"},
          reason=reason)
    return shift
