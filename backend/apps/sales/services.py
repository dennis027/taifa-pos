"""Order, line, payment and receipt services.

Rule of thumb: these functions record *facts* that already happened at the till. They only
refuse input that is malformed or impossible; policy problems (stale price, missing approval,
negative stock, overpayment) are accepted and raised as alerts for a manager.
"""

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal

from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone

from apps.accounts.models import ApprovalRecord, User, effective_permissions, has_perm
from apps.audit.models import audit
from apps.catalog.models import BranchProduct, PriceList, Product, ProductServing, price_for
from apps.core.ids import uuid7
from apps.core.models import Branch, Device, StockLocation
from apps.inventory.models import MovementType, StockMovement, WastageLine
from apps.inventory.services import MovementSpec, post_movements, record_wastage
from apps.sync.alerts import raise_alert
from apps.sync.models import SyncAlert

from .models import MpesaTransaction, Order, OrderLine, Payment, Receipt

ZERO = Decimal("0")
CENT = Decimal("0.01")


class SalesError(Exception):
    """Input that cannot be recorded at all (unknown order, negative qty...)."""


@dataclass
class Ctx:
    branch: Branch
    actor: User
    device: Device | None = None
    occurred_at: datetime = field(default_factory=timezone.now)
    event_id: object = None

    def perms(self):
        if not hasattr(self, "_perms"):
            self._perms = effective_permissions(self.actor, self.branch)
        return self._perms

    def alert(self, kind, message, subject=None, severity=SyncAlert.Severity.WARNING):
        return raise_alert(self.branch, kind, message, subject=subject, severity=severity,
                           event_id=self.event_id, device=self.device)


def check_authority(ctx: Ctx, code: str, approval_id, subject, what: str) -> ApprovalRecord | None:
    """Return a matching one-use approval, or reject an action that lacks authority."""
    if code in ctx.perms():
        return None
    approval = None
    if approval_id:
        approval = ApprovalRecord.objects.filter(pk=approval_id, branch=ctx.branch).first()
    subject_type = "order" if isinstance(subject, Order) else "shift" if hasattr(subject, "cashier_id") else ""
    valid = (
        approval is not None
        and approval.permission_code == code
        and approval.approver_was_authorized
        and approval.approved_by.is_active
        and approval.requested_by.is_active
        and ctx.actor.is_active
        and approval.requested_by_id == ctx.actor.pk
        and approval.subject_type == subject_type
        and approval.subject_id == str(subject.pk)
        and has_perm(approval.approved_by, ctx.branch, code)
        and approval.used_at is None
    )
    if valid:
        # Consume inside the caller's transaction so this and the protected
        # action commit or roll back together. The conditional update is the
        # single-use gate when concurrent requests race for the same approval.
        used_at = timezone.now()
        consumed = ApprovalRecord.objects.filter(
            pk=approval.pk, branch=ctx.branch, used_at__isnull=True,
        ).update(used_at=used_at)
        if consumed == 1:
            approval.used_at = used_at
            return approval
    ctx.alert(SyncAlert.Kind.UNAUTHORIZED_APPROVAL if approval else SyncAlert.Kind.REVOKED_USER_ACTION,
              f"{what} by {ctx.actor} without '{code}' permission or a matching unused approval", subject,
              SyncAlert.Severity.CRITICAL)
    raise SalesError(f"{what} requires permission '{code}' or a valid unused manager approval")


def _sale_location(ctx: Ctx, product: Product) -> StockLocation | None:
    bp = BranchProduct.objects.filter(branch=ctx.branch, product=product).select_related("sale_location").first()
    if bp and bp.sale_location:
        return bp.sale_location
    return ctx.device.default_location if ctx.device else None


def _business_day(ctx: Ctx, shift=None):
    # Business day follows the shift (a server-known entity) rather than the raw device clock.
    if shift is not None:
        return shift.business_day
    return ctx.branch.business_day_for(ctx.occurred_at)


# --- Orders --------------------------------------------------------------------

@transaction.atomic
def open_order(ctx: Ctx, *, order_id, number: str, short_no: int = 0, order_type="walk_in", table_label="",
               customer_name="", shift=None, department=None, note="") -> Order:
    if Order.objects.filter(pk=order_id).exists():
        raise SalesError("Order already exists")
    if not number:
        raise SalesError("Order number is required")
    if shift is not None:
        from apps.cash.models import CashierShift
        current_shift = CashierShift.objects.filter(pk=shift.pk, branch=ctx.branch).first()
        if current_shift is None or current_shift.status != CashierShift.Status.OPEN:
            raise SalesError("Orders cannot be opened on a closed or invalid shift")
        shift = current_shift
    order = Order.objects.create(
        id=order_id, branch=ctx.branch, department=department, business_day=_business_day(ctx, shift),
        number=number, short_no=short_no, order_type=order_type, table_label=table_label,
        customer_name=customer_name, opened_by=ctx.actor, shift=shift, device=ctx.device,
        opened_at=ctx.occurred_at, note=note,
    )
    audit("order.opened", order, user=ctx.actor, device=ctx.device, branch=ctx.branch,
          after={"number": number, "type": order_type, "table": table_label}, reference=ctx.event_id or number,
          occurred_at=ctx.occurred_at)
    return order


@transaction.atomic
def add_line(ctx: Ctx, order: Order, *, line_id, serving: ProductServing, qty, unit_price=None,
             discount_amount=ZERO, is_complimentary=False, note="", price_list_version=None,
             approval_id=None) -> OrderLine:
    qty = Decimal(str(qty))
    if qty <= 0:
        raise SalesError("Quantity must be positive")
    if order.status == Order.Status.CANCELLED:
        raise SalesError("Order is cancelled")
    if OrderLine.objects.filter(pk=line_id).exists():
        raise SalesError("Line already exists")
    product = serving.product
    list_price = price_for(serving, ctx.branch)
    price = Decimal(str(unit_price)) if unit_price is not None else list_price
    if price is None:
        raise SalesError(f"No price for {serving}")

    if not product.is_active or not serving.is_active:
        ctx.alert(SyncAlert.Kind.INACTIVE_PRODUCT, f"Inactive product sold: {serving}", order)
    if list_price is not None and price != list_price:
        current_version = PriceList.objects.filter(branch=ctx.branch, is_default=True).values_list(
            "version", flat=True).first()
        if price_list_version and current_version and int(price_list_version) < current_version:
            ctx.alert(SyncAlert.Kind.STALE_PRICE,
                      f"{serving} sold at {price} (price list v{price_list_version}); current price {list_price}",
                      order, SyncAlert.Severity.INFO)
        else:
            check_authority(ctx, "sales.price_override", approval_id, order, f"Price override on {serving}")
    if order.status == Order.Status.PAID:
        ctx.alert(SyncAlert.Kind.LINE_AFTER_CLOSE, f"Item added to {order.number} after it was fully paid", order)

    line = OrderLine(
        id=line_id, order=order, product=product, serving=serving, description=str(serving), qty=qty,
        unit_price=price, list_price=list_price, discount_amount=Decimal(str(discount_amount or 0)),
        tax_rate=product.tax_rate.rate if product.tax_rate else ZERO, is_complimentary=is_complimentary,
        note=note, added_by=ctx.actor, added_at=ctx.occurred_at, device=ctx.device,
        price_list_version=price_list_version,
    )
    line.compute()
    _check_discount(ctx, order, line, approval_id)
    if is_complimentary:
        check_authority(ctx, "sales.complimentary", approval_id, order, f"Complimentary {serving}")

    specs, location, recipe_version = _consumption_specs(ctx, product, serving, qty)
    line.deduct_location, line.recipe_version = location, recipe_version
    line.save()
    _post_line_stock(ctx, order, line, specs)
    recompute_order(ctx, order)
    audit("order.line_added", line, user=ctx.actor, device=ctx.device, branch=ctx.branch,
          after={"order": order.number, "item": line.description, "qty": qty, "price": price,
                 "discount": line.discount_amount}, reference=ctx.event_id or "", occurred_at=ctx.occurred_at)
    return line


def _check_discount(ctx: Ctx, order: Order, line: OrderLine, approval_id):
    if line.discount_amount <= 0 or line.is_complimentary:
        return
    gross = line.qty * line.unit_price
    pct = (line.discount_amount / gross * 100) if gross else Decimal(100)
    perms = ctx.perms()
    if "sales.discount.unlimited" in perms:
        return
    limit = perms.get("sales.discount", ZERO) if "sales.discount" in perms else ZERO
    limit = limit if limit is not None else Decimal(100)
    if pct <= limit:
        return
    try:
        check_authority(ctx, "sales.discount.unlimited", approval_id, order, "Discount above limit")
        return
    except SalesError:
        raise SalesError(
            f"Discount exceeds your {limit}% limit and needs a valid manager approval"
        ) from None


def _consumption_specs(ctx: Ctx, product: Product, serving: ProductServing, qty: Decimal):
    location = _sale_location(ctx, product)
    base_qty = qty * serving.qty_in_base
    if product.kind == Product.Kind.MENU_ITEM:
        recipe = getattr(product, "recipe", None)
        version = recipe.active_version() if recipe else None
        if not version:
            return [], location, None
        specs = [
            MovementSpec(location, ing.ingredient, MovementType.RECIPE_CONSUMPTION, -(ing.qty_in_base * base_qty))
            for ing in version.ingredients.select_related("ingredient")
        ]
        return specs, location, version
    if product.tracks_stock:
        return [MovementSpec(location, product, MovementType.SALE, -base_qty)], location, None
    return [], location, None


def _post_line_stock(ctx: Ctx, order: Order, line: OrderLine, specs):
    if not specs:
        return
    if line.deduct_location is None:
        raise SalesError(f"No stock location configured for {line.description}")
    result = post_movements(specs, branch=ctx.branch, business_day=order.business_day,
                            occurred_at=ctx.occurred_at, source_type="order_line", source_id=line.pk,
                            actor=ctx.actor, device=ctx.device, origin_event_id=ctx.event_id)
    for location, product, qty in result.went_negative:
        ctx.alert(SyncAlert.Kind.NEGATIVE_STOCK, f"{product.name} at {location.name} is now {qty.normalize():f}",
                  product)
    cost = sum((-m.qty * m.unit_cost for m in StockMovement.objects.filter(
        source_type="order_line", source_id=str(line.pk))), ZERO)
    OrderLine.objects.filter(pk=line.pk).update(cost_amount=cost.quantize(CENT))


def _line_movements(line: OrderLine):
    return list(StockMovement.objects.filter(source_type="order_line", source_id=str(line.pk))
                .select_related("location", "product"))


def _order_is_committed(order: Order) -> bool:
    return order.payments.exclude(status=Payment.Status.FAILED).exists() or order.receipts.exists()


@transaction.atomic
def change_line_qty(ctx: Ctx, line: OrderLine, *, qty, approval_id=None) -> OrderLine:
    qty = Decimal(str(qty))
    line = OrderLine.objects.select_for_update().select_related("order", "serving", "product").get(pk=line.pk)
    if qty <= 0:
        raise SalesError("Use void to remove a line")
    if line.status != OrderLine.Status.ACTIVE:
        raise SalesError("Line is voided")
    delta = qty - line.qty
    if delta == 0:
        return line
    if delta < 0 and _order_is_committed(line.order):
        check_authority(ctx, "sales.void_line", approval_id, line.order,
                        f"Quantity reduced on {line.description} after payment/print")
    before = line.qty
    line.qty = qty
    line.compute()
    line.save()
    if delta > 0:
        specs, _, _ = _consumption_specs(ctx, line.product, line.serving, delta)
        specs = [MovementSpec(line.deduct_location, s.product, s.movement_type, s.qty) for s in specs]
    else:
        specs, _, _ = _consumption_specs(ctx, line.product, line.serving, -delta)
        specs = [MovementSpec(line.deduct_location, s.product, MovementType.SALE_REVERSAL, -s.qty) for s in specs]
    _post_line_stock(ctx, line.order, line, specs)
    recompute_order(ctx, line.order)
    audit("order.line_qty_changed", line, user=ctx.actor, device=ctx.device, branch=ctx.branch,
          before={"qty": before}, after={"qty": qty}, reference=ctx.event_id or "", occurred_at=ctx.occurred_at)
    return line


@transaction.atomic
def void_line(ctx: Ctx, line: OrderLine, *, reason: str, approval_id=None, wasted=False) -> OrderLine:
    """Void a line. If `wasted` (e.g. food already cooked), the stock is recorded as wastage, not returned."""
    line = OrderLine.objects.select_for_update().select_related("order").get(pk=line.pk)
    if line.status == OrderLine.Status.VOIDED:
        return line
    if not reason:
        raise SalesError("A void reason is required")
    if _order_is_committed(line.order):
        check_authority(ctx, "sales.void_line", approval_id, line.order, f"Void of {line.description}")
    movements = _line_movements(line)
    net: dict = {}
    for m in movements:
        key = (m.location, m.product)
        net[key] = net.get(key, ZERO) + m.qty
    specs = [MovementSpec(loc, prod, MovementType.SALE_REVERSAL, -q) for (loc, prod), q in net.items() if q]
    if specs:
        post_movements(specs, branch=ctx.branch, business_day=line.order.business_day,
                       occurred_at=ctx.occurred_at, source_type="order_line", source_id=line.pk,
                       actor=ctx.actor, device=ctx.device, origin_event_id=ctx.event_id)
    if wasted and specs:
        loc = specs[0].location
        record_wastage(
            wastage_id=uuid7(), branch=ctx.branch,
            location=loc, recorded_by=ctx.actor, occurred_at=ctx.occurred_at, device=ctx.device,
            note=f"Void after preparation: {line.order.number} {line.description}",
            lines=[{"product": s.product, "qty": s.qty, "reason": WastageLine.Reason.VOID_AFTER_PREP}
                   for s in specs if s.location == loc],
        )
    line.status = OrderLine.Status.VOIDED
    line.void_reason = reason[:300]
    line.save()
    recompute_order(ctx, line.order)
    audit("order.line_voided", line, user=ctx.actor, device=ctx.device, branch=ctx.branch,
          before={"status": "active"}, after={"status": "voided", "wasted": wasted}, reason=reason,
          reference=ctx.event_id or "", occurred_at=ctx.occurred_at)
    return line


@transaction.atomic
def cancel_order(ctx: Ctx, order: Order, *, reason: str, approval_id=None) -> Order:
    order = Order.objects.select_for_update().get(pk=order.pk)
    if order.status == Order.Status.CANCELLED:
        return order
    if order.payments.filter(status__in=[Payment.Status.CONFIRMED, Payment.Status.PENDING,
                                         Payment.Status.UNVERIFIED]).exists():
        raise SalesError("Order has payments; refund them before cancelling")
    if order.lines.filter(status=OrderLine.Status.ACTIVE).exists():
        check_authority(ctx, "sales.cancel_order", approval_id, order, f"Cancellation of {order.number}")
    for line in order.lines.filter(status=OrderLine.Status.ACTIVE):
        void_line(ctx, line, reason=f"Order cancelled: {reason}", approval_id=approval_id)
    order.refresh_from_db()
    order.status = Order.Status.CANCELLED
    order.cancelled_reason = reason[:300]
    order.closed_at = ctx.occurred_at
    order.save()
    audit("order.cancelled", order, user=ctx.actor, device=ctx.device, branch=ctx.branch, reason=reason,
          reference=ctx.event_id or "", occurred_at=ctx.occurred_at)
    return order


def recompute_order(ctx: Ctx | None, order: Order) -> Order:
    order = Order.objects.select_for_update().get(pk=order.pk)
    lines = order.lines.filter(status=OrderLine.Status.ACTIVE)
    agg = lines.aggregate(total=Sum("line_total"), disc=Sum("discount_amount"), tax=Sum("tax_amount"))
    order.total = agg["total"] or ZERO
    order.discount_total = agg["disc"] or ZERO
    order.tax_total = agg["tax"] or ZERO
    order.subtotal = order.total + order.discount_total
    pays = order.payments.values("status").annotate(s=Sum("amount"))
    by_status = {p["status"]: p["s"] for p in pays}
    order.paid_total = by_status.get(Payment.Status.CONFIRMED, ZERO)
    order.pending_total = by_status.get(Payment.Status.PENDING, ZERO) + by_status.get(Payment.Status.UNVERIFIED, ZERO)
    order.balance = order.total - order.paid_total
    if order.status != Order.Status.CANCELLED:
        if order.total > 0 and order.paid_total >= order.total:
            order.status = Order.Status.PAID
            order.closed_at = order.closed_at or (ctx.occurred_at if ctx else timezone.now())
        elif order.total > 0 and order.paid_total + order.pending_total >= order.total:
            order.status = Order.Status.AWAITING_VERIFICATION
        elif order.paid_total > 0 or order.pending_total > 0:
            order.status = Order.Status.PARTIALLY_PAID
        else:
            order.status = Order.Status.OPEN
        if order.status != Order.Status.PAID:
            order.closed_at = None
    order.save()
    if ctx is not None and order.paid_total > order.total and not SyncAlert.objects.filter(
            kind=SyncAlert.Kind.OVERPAID_ORDER, subject_id=str(order.pk), resolved=False).exists():
        ctx.alert(SyncAlert.Kind.OVERPAID_ORDER,
                  f"{order.number} overpaid by {order.paid_total - order.total} — refund or credit required",
                  order, SyncAlert.Severity.CRITICAL)
    return order


# --- Payments ----------------------------------------------------------------------

@transaction.atomic
def add_payment(ctx: Ctx, order: Order, *, payment_id, method: str, amount, tendered=None, change_given=ZERO,
                reference="", phone="", shift=None, mpesa_status=None) -> Payment:
    from apps.cash.models import CashierShift
    from apps.cash.services import ShiftError, record_cash_movement

    amount = Decimal(str(amount))
    if amount <= 0:
        raise SalesError("Payment amount must be positive")
    if method not in Payment.Method.values:
        raise SalesError(f"Unknown payment method {method}")
    if method == Payment.Method.CASH and shift is None:
        raise SalesError("Cash payments must be recorded against an open shift")
    if shift is not None:
        shift = CashierShift.objects.select_for_update().filter(pk=shift.pk, branch=ctx.branch).first()
        if shift is None or shift.status != CashierShift.Status.OPEN:
            raise ShiftError("Payments cannot be recorded on a closed or invalid shift")
    if Payment.objects.filter(pk=payment_id).exists():
        raise SalesError("Payment already exists")
    if order.status == Order.Status.CANCELLED:
        raise SalesError("Order is cancelled")
    reference = (reference or "").strip()
    if method == Payment.Method.MPESA and "_" not in reference:
        reference = reference.upper()  # M-Pesa receipt codes are upper-case; STK CheckoutRequestIDs are not

    status = Payment.Status.CONFIRMED
    txn = None
    if method == Payment.Method.MPESA:
        txn = _find_mpesa(ctx.branch, reference, amount)
        if txn and txn.status == MpesaTransaction.Status.CONFIRMED and txn.payment_id is None:
            status = Payment.Status.CONFIRMED
        elif txn and txn.status == MpesaTransaction.Status.PENDING:
            status = Payment.Status.PENDING
        elif txn and txn.payment_id is not None:
            status = Payment.Status.UNVERIFIED
            ctx.alert(SyncAlert.Kind.MPESA_UNVERIFIED,
                      f"M-Pesa code {reference} was already used on another payment", order,
                      SyncAlert.Severity.CRITICAL)
            txn = None
        else:
            status = Payment.Status.UNVERIFIED
            txn = None

    payment = Payment.objects.create(
        id=payment_id, branch=ctx.branch, order=order, shift=shift, method=method, amount=amount,
        tendered=Decimal(str(tendered)) if tendered is not None else amount,
        change_given=Decimal(str(change_given or 0)), status=status, reference=reference, phone=phone,
        received_by=ctx.actor, occurred_at=ctx.occurred_at, device=ctx.device,
        confirmed_at=timezone.now() if status == Payment.Status.CONFIRMED else None,
    )
    if txn is not None:
        txn.payment = payment
        txn.save(update_fields=["payment", "updated_at"])
    if method == Payment.Method.CASH and shift is not None:
        record_cash_movement(ctx, shift, kind="cash_sale", amount=amount, reference_type="payment",
                             reference_id=payment.pk, note=order.number)
    recompute_order(ctx, order)
    audit("payment.recorded", payment, user=ctx.actor, device=ctx.device, branch=ctx.branch,
          after={"order": order.number, "method": method, "amount": amount, "status": status, "ref": reference},
          reference=ctx.event_id or "", occurred_at=ctx.occurred_at)
    return payment


def _find_mpesa(branch: Branch, reference: str, amount: Decimal) -> MpesaTransaction | None:
    if not reference:
        return None
    return (MpesaTransaction.objects.select_for_update()
            .filter(Q(mpesa_receipt_number=reference.upper()) | Q(checkout_request_id=reference))
            .filter(Q(branch=branch) | Q(branch__isnull=True)).first())


@transaction.atomic
def apply_mpesa_result(txn: MpesaTransaction) -> Payment | None:
    """Called when a Daraja callback / C2B confirmation arrives: confirm or fail the matching payment."""
    txn = MpesaTransaction.objects.select_for_update().get(pk=txn.pk)
    payment = txn.payment
    if payment is None and txn.mpesa_receipt_number:
        payment = (Payment.objects.select_for_update()
                   .filter(method=Payment.Method.MPESA, status=Payment.Status.UNVERIFIED,
                           reference__in=[txn.mpesa_receipt_number, txn.checkout_request_id or "-"])
                   .first())
        if payment:
            txn.payment = payment
            txn.save(update_fields=["payment", "updated_at"])
    if payment is None:
        return None
    if txn.status == MpesaTransaction.Status.CONFIRMED:
        if payment.amount != txn.amount:
            raise_alert(payment.branch, SyncAlert.Kind.MPESA_UNVERIFIED,
                        f"M-Pesa {txn.mpesa_receipt_number} amount {txn.amount} ≠ recorded {payment.amount}",
                        subject=payment.order, severity=SyncAlert.Severity.CRITICAL)
            return payment
        payment.status = Payment.Status.CONFIRMED
        payment.confirmed_at = timezone.now()
        if txn.mpesa_receipt_number:
            payment.reference = txn.mpesa_receipt_number
    elif txn.status == MpesaTransaction.Status.FAILED:
        payment.status = Payment.Status.FAILED
    payment.save()
    recompute_order(None, payment.order)
    audit("payment.mpesa_result", payment, branch=payment.branch,
          after={"status": payment.status, "receipt": txn.mpesa_receipt_number})
    return payment


# --- Receipts ------------------------------------------------------------------------

@transaction.atomic
def issue_receipt(ctx: Ctx, order: Order, *, receipt_id, number: str, kind="sale", snapshot=None,
                  reprint_of=None) -> Receipt:
    if Receipt.objects.filter(pk=receipt_id).exists():
        raise SalesError("Receipt already exists")
    receipt = Receipt.objects.create(
        id=receipt_id, branch=ctx.branch, order=order, number=number, kind=kind, issued_by=ctx.actor,
        issued_at=ctx.occurred_at, device=ctx.device, snapshot=snapshot or build_snapshot(order),
        reprint_of=reprint_of,
    )
    audit("receipt.issued", receipt, user=ctx.actor, device=ctx.device, branch=ctx.branch,
          after={"number": number, "kind": kind, "order": order.number}, reference=ctx.event_id or "",
          occurred_at=ctx.occurred_at)
    return receipt


def build_snapshot(order: Order) -> dict:
    order.refresh_from_db()
    branch = order.branch
    return {
        "business": branch.organization.name, "branch": branch.name, "address": branch.address,
        "phone": branch.phone, "kra_pin": branch.organization.kra_pin, "order_number": order.number,
        "short_no": order.short_no, "table": order.table_label, "order_type": order.order_type,
        "cashier": str(order.opened_by), "opened_at": order.opened_at.isoformat(),
        "lines": [
            {"description": l.description, "qty": str(l.qty.normalize()), "unit_price": str(l.unit_price),
             "discount": str(l.discount_amount), "total": str(l.line_total), "tax_rate": str(l.tax_rate),
             "complimentary": l.is_complimentary}
            for l in order.lines.filter(status=OrderLine.Status.ACTIVE).order_by("added_at")
        ],
        "subtotal": str(order.subtotal), "discount": str(order.discount_total), "tax": str(order.tax_total),
        "total": str(order.total),
        "payments": [
            {"method": p.method, "amount": str(p.amount), "tendered": str(p.tendered),
             "change": str(p.change_given), "reference": p.reference, "status": p.status}
            for p in order.payments.exclude(status=Payment.Status.FAILED).order_by("occurred_at")
        ],
        "paid": str(order.paid_total), "pending": str(order.pending_total), "balance": str(order.balance),
        "footer": branch.receipt_footer,
    }
