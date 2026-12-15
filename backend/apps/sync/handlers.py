"""Event type -> service call. Every device write arrives through here (online or after being offline)."""

from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.accounts import staff as staff_svc
from apps.accounts.models import ApprovalRecord, User, has_perm
from apps.audit.models import audit
from apps.cash import services as cash
from apps.cash.models import CashierShift
from apps.catalog import services as catalog
from apps.catalog.models import Product, ProductPackaging, ProductServing
from apps.core.models import Department, StockLocation
from apps.inventory import services as inv
from apps.inventory.models import Supplier
from apps.sales import services as sales
from apps.sales.models import Order, OrderLine


class EventRejected(Exception):
    """Permanent: the event can never be applied (bad data)."""


class EventDeferred(Exception):
    """Temporary: a dependency hasn't arrived yet (e.g. order from another device). Device retries later."""


def _get(model, ctx, pk, *, deferred=False, label=None, **extra):
    if not pk:
        raise EventRejected(f"{label or model.__name__} id is required")
    filters = {"pk": pk, **extra}
    if hasattr(model, "branch_id"):
        filters["branch"] = ctx.branch
    obj = model.objects.filter(**filters).first()
    if obj is None:
        if deferred:
            raise EventDeferred(f"{label or model.__name__} {pk} not known yet")
        raise EventRejected(f"Unknown {label or model.__name__} {pk}")
    return obj


def _org_filter(model, ctx, pk, label):
    obj = model.objects.filter(pk=pk, organization=ctx.branch.organization).first()
    if obj is None:
        raise EventRejected(f"Unknown {label} {pk}")
    return obj


def _serving(ctx, pk):
    s = ProductServing.objects.select_related("product", "product__tax_rate").filter(
        pk=pk, product__organization=ctx.branch.organization).first()
    if s is None:
        raise EventRejected(f"Unknown serving {pk}")
    return s


def _opt_shift(ctx, pk):
    return _get(CashierShift, ctx, pk, deferred=True, label="shift") if pk else None


def h_approval_granted(ctx, p):
    rec = ApprovalRecord.objects.select_for_update().filter(pk=p.get("approval_id"), branch=ctx.branch).first()
    if rec is None:
        raise EventRejected("Approval must be verified online by the server before it can be used")
    if (str(rec.approved_by_id) != str(p.get("approved_by"))
            or rec.requested_by_id != ctx.actor.pk
            or not ctx.actor.is_active
            or not rec.approved_by.is_active
            or rec.permission_code != p.get("permission_code")
            or not has_perm(rec.approved_by, ctx.branch, rec.permission_code)
            or rec.subject_type != p.get("subject_type", "")
            or rec.subject_id != str(p.get("subject_id", ""))):
        raise EventRejected("Approval event does not match the server-verified approval")
    details = rec.details or {}
    if details.get("event_recorded"):
        return
    details["event_recorded"] = True
    rec.details = details
    rec.save(update_fields=["details"])
    audit("approval.granted", rec, user=rec.approved_by, device=ctx.device, branch=ctx.branch,
          after={"permission": rec.permission_code, "requested_by": str(ctx.actor)}, reason=rec.reason,
          occurred_at=ctx.occurred_at, reference=ctx.event_id or "")


def h_shift_opened(ctx, p):
    _require(ctx, "cash.open_shift")
    try:
        cash.open_shift(ctx, shift_id=p["shift_id"], number=p["number"], opening_float=p["opening_float"],
                        denominations=p.get("denominations"))
    except cash.ShiftError as e:
        raise EventRejected(str(e))


def h_shift_closed(ctx, p):
    _require(ctx, "cash.open_shift")
    shift = _get(CashierShift, ctx, p.get("shift_id"), deferred=True, label="shift")
    try:
        cash.close_shift(ctx, shift, counted_cash=p["counted_cash"], denominations=p.get("denominations"),
                         explanation=p.get("explanation", ""), device_expected=p.get("device_expected_cash"))
    except cash.ShiftError as e:
        raise EventRejected(str(e))


def h_cash_movement(ctx, p):
    _require(ctx, "cash.open_shift")
    shift = _get(CashierShift, ctx, p.get("shift_id"), deferred=True, label="shift")
    if p.get("kind") not in ("withdrawal", "expense", "pay_in"):
        raise EventRejected("Only withdrawal / expense / pay_in can be recorded directly")
    try:
        cash.drawer_movement(ctx, shift, movement_id=p["movement_id"], kind=p["kind"], amount=p["amount"],
                             note=p.get("note", ""), category=p.get("category", "other"),
                             approval_id=p.get("approval_id"))
    except cash.ShiftError as e:
        raise EventRejected(str(e))


def h_order_opened(ctx, p):
    _require(ctx, "pos.access")
    if Order.objects.filter(pk=p.get("order_id")).exists():
        raise EventRejected("Order already exists")
    dept = Department.objects.filter(pk=p["department_id"], branch=ctx.branch).first() if p.get("department_id") else None
    sales.open_order(ctx, order_id=p["order_id"], number=p["number"], short_no=int(p.get("short_no") or 0),
                     order_type=p.get("order_type", "walk_in"), table_label=p.get("table_label", ""),
                     customer_name=p.get("customer_name", ""), shift=_opt_shift(ctx, p.get("shift_id")),
                     department=dept, note=p.get("note", ""))


def h_order_updated(ctx, p):
    _require(ctx, "pos.access")
    order = _get(Order, ctx, p.get("order_id"), deferred=True, label="order")
    before = {"table": order.table_label, "customer": order.customer_name, "note": order.note}
    for field_name, key in (("table_label", "table_label"), ("customer_name", "customer_name"), ("note", "note"),
                            ("order_type", "order_type")):
        if key in p:
            setattr(order, field_name, p[key])
    order.save()
    audit("order.updated", order, user=ctx.actor, device=ctx.device, branch=ctx.branch, before=before,
          after={"table": order.table_label, "customer": order.customer_name, "note": order.note},
          occurred_at=ctx.occurred_at, reference=ctx.event_id or "")


def h_line_added(ctx, p):
    _require(ctx, "pos.access")
    order = _get(Order, ctx, p.get("order_id"), deferred=True, label="order")
    if OrderLine.objects.filter(pk=p.get("line_id")).exists():
        raise EventRejected("Line already exists")
    sales.add_line(ctx, order, line_id=p["line_id"], serving=_serving(ctx, p.get("serving_id")), qty=p["qty"],
                   unit_price=p.get("unit_price"), discount_amount=Decimal(str(p.get("discount_amount") or 0)),
                   is_complimentary=bool(p.get("is_complimentary")), note=p.get("note", ""),
                   price_list_version=p.get("price_list_version"), approval_id=p.get("approval_id"))


def h_line_qty_changed(ctx, p):
    _require(ctx, "pos.access")
    line = _get(OrderLine, ctx, p.get("line_id"), deferred=True, label="line")
    if line.order.branch_id != ctx.branch.pk:
        raise EventRejected("Line belongs to another branch")
    sales.change_line_qty(ctx, line, qty=p["qty"], approval_id=p.get("approval_id"))


def h_line_voided(ctx, p):
    _require(ctx, "pos.access")
    line = _get(OrderLine, ctx, p.get("line_id"), deferred=True, label="line")
    if line.order.branch_id != ctx.branch.pk:
        raise EventRejected("Line belongs to another branch")
    sales.void_line(ctx, line, reason=p.get("reason", ""), approval_id=p.get("approval_id"),
                    wasted=bool(p.get("wasted")))


def h_payment_added(ctx, p):
    _require(ctx, "sales.take_payment")
    order = _get(Order, ctx, p.get("order_id"), deferred=True, label="order")
    try:
        sales.add_payment(ctx, order, payment_id=p["payment_id"], method=p["method"], amount=p["amount"],
                          tendered=p.get("tendered"), change_given=p.get("change_given") or 0,
                          reference=p.get("reference", ""), phone=p.get("phone", ""),
                          shift=_opt_shift(ctx, p.get("shift_id")))
    except cash.ShiftError as e:
        raise EventRejected(str(e))


def h_order_cancelled(ctx, p):
    _require(ctx, "pos.access")
    order = _get(Order, ctx, p.get("order_id"), deferred=True, label="order")
    sales.cancel_order(ctx, order, reason=p.get("reason", ""), approval_id=p.get("approval_id"))


def h_receipt_issued(ctx, p):
    _require(ctx, "pos.access")
    order = _get(Order, ctx, p.get("order_id"), deferred=True, label="order")
    sales.issue_receipt(ctx, order, receipt_id=p["receipt_id"], number=p["number"], kind=p.get("kind", "sale"),
                        snapshot=p.get("snapshot"))


def h_wastage_recorded(ctx, p):
    _require(ctx, "inventory.wastage")
    location = _get(StockLocation, ctx, p.get("location_id"), label="location")
    lines = [{"product": _org_filter(Product, ctx, l["product_id"], "product"), "qty": l["qty"],
              "reason": l["reason"]} for l in p.get("lines", [])]
    if not lines:
        raise EventRejected("Wastage has no lines")
    w = inv.record_wastage(wastage_id=p["wastage_id"], branch=ctx.branch, location=location,
                           recorded_by=ctx.actor, lines=lines, note=p.get("note", ""),
                           occurred_at=ctx.occurred_at, device=ctx.device, origin_event_id=ctx.event_id)
    from apps.sync.models import SyncAlert
    for loc, product, qty in w._post_result.went_negative:
        ctx.alert(SyncAlert.Kind.NEGATIVE_STOCK, f"{product.name} at {loc.name} is now {qty.normalize():f}", product)


def h_grn_posted(ctx, p):
    _require(ctx, "inventory.receive")
    location = _get(StockLocation, ctx, p.get("location_id"), label="location")
    supplier = None
    if p.get("supplier_id"):
        supplier = _org_filter(Supplier, ctx, p["supplier_id"], "supplier")
    lines = []
    for l in p.get("lines", []):
        product = _org_filter(Product, ctx, l["product_id"], "product")
        packaging = None
        if l.get("packaging_id"):
            packaging = ProductPackaging.objects.filter(pk=l["packaging_id"], product=product).first()
            if packaging is None:
                raise EventRejected("Unknown packaging")
        lines.append({"product": product, "packaging": packaging, "qty": l["qty"], "unit_cost": l.get("unit_cost")})
    if not lines:
        raise EventRejected("GRN has no lines")
    inv.post_grn(grn_id=p["grn_id"], branch=ctx.branch, location=location, number=p["number"],
                 received_by=ctx.actor, lines=lines, supplier=supplier,
                 delivery_note_no=p.get("delivery_note_no", ""), note=p.get("note", ""),
                 occurred_at=ctx.occurred_at, device=ctx.device, origin_event_id=ctx.event_id)


# ---- Back-office changes made on a device (also offline). Unlike sales, these check the actor's permission here,
# ---- because the API views that normally guard them are bypassed.

def _require(ctx, code):
    if not has_perm(ctx.actor, ctx.branch, code):
        raise EventRejected(f"{ctx.actor} does not have permission {code}")


def _business(fn):
    """Business-rule errors (duplicate name, bad PIN...) can never succeed on retry: reject the event."""
    def wrapped(ctx, p):
        try:
            return fn(ctx, p)
        except (catalog.CatalogError, staff_svc.StaffError, inv.StockError) as e:
            raise EventRejected(str(e))
    return wrapped


@_business
def h_item_created(ctx, p):
    _require(ctx, "catalog.manage")
    location = _get(StockLocation, ctx, p.get("location_id"), label="location")
    if Product.objects.filter(pk=p.get("product_id")).exists():
        return  # already created (e.g. replayed after the API call itself succeeded)
    catalog.create_stock_item(
        branch=ctx.branch, user=ctx.actor, name=str(p.get("name", "")), kind=str(p.get("kind", "")),
        base_unit=str(p.get("base_unit", "")), location=location, category_id=p.get("category_id"),
        new_category=str(p.get("new_category", "")), new_category_id=p.get("new_category_id"), sku=str(p.get("sku", "")),
        pack_unit=str(p.get("pack_unit", "")), pack_size=p.get("pack_size") or None, min_stock=p.get("min_stock") or 0,
        cost_per_base=p.get("cost_per_base") or 0, opening_qty=p.get("opening_qty") or 0,
        servings=p.get("servings") or [], product_id=p.get("product_id"))


@_business
def h_stock_level_set(ctx, p):
    _require(ctx, "catalog.manage")
    product = _org_filter(Product, ctx, p.get("product_id"), "product")
    location = _get(StockLocation, ctx, p.get("location_id"), label="location")
    catalog.set_stock_level(branch=ctx.branch, user=ctx.actor, product=product, location=location,
                            quantity=p.get("quantity"), reason=str(p.get("reason", "")))


@_business
def h_item_removed(ctx, p):
    _require(ctx, "catalog.manage")
    product = Product.objects.filter(pk=p.get("product_id"), organization=ctx.branch.organization).first()
    if product is None:
        return  # already deleted
    catalog.remove_stock_item(branch=ctx.branch, user=ctx.actor, product=product, reason=str(p.get("reason", "")))


@_business
def h_item_restored(ctx, p):
    _require(ctx, "catalog.manage")
    product = _org_filter(Product, ctx, p.get("product_id"), "product")
    catalog.restore_stock_item(branch=ctx.branch, user=ctx.actor, product=product)


def _take_pin(p) -> str | None:
    """Remove the PIN from the payload before it is stored with the event (stored payloads are kept for audit)."""
    pin = p.pop("pin", None)
    if pin:
        p["pin_changed"] = True
    return str(pin) if pin else None


@_business
def h_staff_added(ctx, p):
    pin = _take_pin(p)
    _require(ctx, "admin.users")
    if User.objects.filter(pk=p.get("user_id")).exists():
        return
    staff_svc.add_staff(branch=ctx.branch, actor=ctx.actor, name=str(p.get("name", "")), role=str(p.get("role", "")),
                        pin=pin or "", user_id=p.get("user_id"))


@_business
def h_staff_updated(ctx, p):
    pin = _take_pin(p)
    _require(ctx, "admin.users")
    user = User.objects.filter(pk=p.get("user_id"), organization=ctx.branch.organization).first()
    if user is None:
        raise EventRejected(f"Unknown staff member {p.get('user_id')}")
    staff_svc.update_staff(branch=ctx.branch, actor=ctx.actor, user=user, name=p.get("name"), role=p.get("role"),
                           pin=pin, active=p.get("is_active"), unlock=bool(p.get("unlock")))


def h_shift_reviewed(ctx, p):
    _require(ctx, "cash.review_shift")
    shift = _get(CashierShift, ctx, p.get("shift_id"), deferred=True, label="shift")
    try:
        cash.review_shift(shift, reviewer=ctx.actor, approve=bool(p.get("approve")), note=str(p.get("note", "")))
    except cash.ShiftError as e:
        raise EventRejected(str(e))


@_business
def h_stocktake_submitted(ctx, p):
    _require(ctx, "inventory.count")
    from apps.inventory.models import StockSession

    counts = [{"product": _org_filter(Product, ctx, c.get("product_id"), "product"), "counted_qty": str(c.get("counted_qty")),
               "breakdown": c.get("breakdown") or {}} for c in p.get("counts", [])]
    if not counts:
        raise EventRejected("The count has no items")
    existing = StockSession.objects.filter(pk=p.get("session_id"), branch=ctx.branch).first()
    if existing is not None:
        # Started online, submitted offline: fill in that count (once).
        if existing.status == StockSession.Status.COUNTING:
            inv.submit_counts(existing, counts=counts, user=ctx.actor)
        return
    location = _get(StockLocation, ctx, p.get("location_id"), label="location")
    kind = p.get("kind")
    if kind not in StockSession.Kind.values:
        raise EventRejected(f"Unknown count kind {kind}")
    raw_cutoff = p.get("cutoff_at")
    if raw_cutoff is None:
        cutoff_at = ctx.occurred_at
    elif not isinstance(raw_cutoff, str) or (cutoff_at := parse_datetime(raw_cutoff)) is None:
        raise EventRejected("Count cut-off timestamp is invalid")
    if timezone.is_naive(cutoff_at):
        cutoff_at = timezone.make_aware(cutoff_at)
    if cutoff_at > timezone.now() + timedelta(seconds=settings.TAIFA["CLOCK_SKEW_ALERT_SECONDS"]):
        raise EventRejected("Count cut-off cannot be in the future")
    session = inv.start_session(location=location, kind=kind, counted_by=ctx.actor, session_id=p.get("session_id"),
                                cutoff_at=cutoff_at)
    inv.submit_counts(session, counts=counts, user=ctx.actor)


HANDLERS = {
    "approval.granted": h_approval_granted,
    "shift.opened": h_shift_opened,
    "shift.closed": h_shift_closed,
    "cash.movement": h_cash_movement,
    "order.opened": h_order_opened,
    "order.updated": h_order_updated,
    "order.line_added": h_line_added,
    "order.line_qty_changed": h_line_qty_changed,
    "order.line_voided": h_line_voided,
    "order.payment_added": h_payment_added,
    "order.cancelled": h_order_cancelled,
    "receipt.issued": h_receipt_issued,
    "wastage.recorded": h_wastage_recorded,
    "grn.posted": h_grn_posted,
    "catalog.item_created": h_item_created,
    "catalog.item_removed": h_item_removed,
    "catalog.item_restored": h_item_restored,
    "stock.level_set": h_stock_level_set,
    "staff.added": h_staff_added,
    "staff.updated": h_staff_updated,
    "stocktake.submitted": h_stocktake_submitted,
    "shift.reviewed": h_shift_reviewed,
}
