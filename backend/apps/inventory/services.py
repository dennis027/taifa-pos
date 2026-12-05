"""Stock ledger services. All stock changes go through post_movements()."""

from dataclasses import dataclass
from decimal import Decimal

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from apps.audit.models import audit
from apps.catalog.models import BranchProduct, Product, ProductPackaging
from apps.core.models import Branch, StockLocation

from .models import (
    GoodsReceivedNote, GRNLine, InventoryBalance, MovementType, StockCountLine, StockMovement,
    StockSession, Wastage, WastageLine,
)

ZERO = Decimal("0")


class StockError(Exception):
    pass


@dataclass
class MovementSpec:
    location: StockLocation
    product: Product
    movement_type: str
    qty: Decimal  # signed, base units
    unit_cost: Decimal | None = None
    note: str = ""
    reverses: StockMovement | None = None


@dataclass
class PostResult:
    movements: list[StockMovement]
    went_negative: list[tuple[StockLocation, Product, Decimal]]


def avg_cost(branch: Branch, product: Product) -> Decimal:
    bp = BranchProduct.objects.filter(branch=branch, product=product).only("avg_cost").first()
    return bp.avg_cost if bp else ZERO


@transaction.atomic
def post_movements(specs: list[MovementSpec], *, branch: Branch, business_day, occurred_at, source_type: str,
                   source_id, actor=None, device=None, origin_event_id=None) -> PostResult:
    """Write ledger lines and update balances atomically.

    Balance rows are locked in a fixed (location, product) order to avoid deadlocks
    when concurrent transactions touch overlapping products.
    """
    specs = [s for s in specs if s.qty != 0 and s.product.tracks_stock]
    specs.sort(key=lambda s: (str(s.location.pk), str(s.product.pk)))
    movements, negative = [], []
    for spec in specs:
        bal, _ = InventoryBalance.objects.select_for_update().get_or_create(
            location=spec.location, product=spec.product
        )
        before = bal.qty_on_hand
        cost = spec.unit_cost if spec.unit_cost is not None else avg_cost(branch, spec.product)
        mv = StockMovement.objects.create(
            branch=branch, location=spec.location, product=spec.product, movement_type=spec.movement_type,
            qty=spec.qty, unit_cost=cost, business_day=business_day, occurred_at=occurred_at,
            source_type=source_type, source_id=str(source_id), actor=actor, device=device,
            origin_event_id=origin_event_id, reverses=spec.reverses, note=spec.note[:200],
        )
        bal.qty_on_hand = before + spec.qty
        bal.last_movement_at = occurred_at
        bal.save(update_fields=["qty_on_hand", "last_movement_at", "updated_at"])
        if before >= 0 > bal.qty_on_hand:
            negative.append((spec.location, spec.product, bal.qty_on_hand))
        movements.append(mv)
    return PostResult(movements, negative)


def reverse_movements(original: list[StockMovement], *, movement_type: str, **kwargs) -> PostResult:
    specs = [
        MovementSpec(m.location, m.product, movement_type, -m.qty, unit_cost=m.unit_cost, reverses=m)
        for m in original
    ]
    return post_movements(specs, **kwargs)


def qty_at(location: StockLocation, product: Product, moment) -> Decimal:
    return (
        StockMovement.objects.filter(location=location, product=product, occurred_at__lte=moment)
        .aggregate(s=Sum("qty"))["s"] or ZERO
    )


def to_base(product: Product, qty: Decimal, packaging: ProductPackaging | None) -> Decimal:
    if packaging is None:
        return qty
    if packaging.product_id != product.pk:
        raise StockError("Packaging does not belong to product")
    return qty * packaging.qty_in_base


def describe_qty(product: Product, qty: Decimal) -> str:
    """Human display: 312 btl with crate=24 -> '13 crate'; 4830 ml with bottle=750 -> '6 bottle + 330 ml'."""
    packs = [p for p in product.packagings.all() if p.is_count_unit and p.qty_in_base > 1]
    base = product.base_unit.code
    if not packs or qty < 0:
        return f"{qty.normalize():f} {base}"
    pack = max(packs, key=lambda p: p.qty_in_base)
    whole, rest = divmod(qty, pack.qty_in_base)
    parts = []
    if whole:
        parts.append(f"{whole.normalize():f} {pack.unit.code}")
    if rest or not parts:
        parts.append(f"{rest.normalize():f} {base}")
    return " + ".join(parts)


# --- Goods receiving ---------------------------------------------------------

@transaction.atomic
def post_grn(*, grn_id, branch: Branch, location: StockLocation, number: str, received_by, lines: list[dict],
             supplier=None, delivery_note_no="", note="", occurred_at=None, device=None,
             origin_event_id=None) -> GoodsReceivedNote:
    occurred_at = occurred_at or timezone.now()
    grn = GoodsReceivedNote.objects.create(
        id=grn_id, branch=branch, location=location, supplier=supplier, number=number,
        delivery_note_no=delivery_note_no, received_by=received_by, received_at=occurred_at,
        business_day=branch.business_day_for(occurred_at), device=device, note=note,
    )
    specs = []
    for line in lines:
        product: Product = line["product"]
        packaging = line.get("packaging")
        qty_packs = Decimal(line["qty"])
        if qty_packs <= 0:
            raise StockError("Received quantity must be positive")
        qty_base = to_base(product, qty_packs, packaging)
        cost_per_pack = Decimal(line.get("unit_cost") or 0)
        cost_per_base = (cost_per_pack / (packaging.qty_in_base if packaging else 1)).quantize(Decimal("0.0001"))
        GRNLine.objects.create(
            grn=grn, product=product, packaging=packaging, qty_packs=qty_packs, qty_in_base=qty_base,
            unit_cost=cost_per_base, line_cost=(cost_per_pack * qty_packs).quantize(Decimal("0.01")),
        )
        _update_wac(branch, product, qty_base, cost_per_base)
        specs.append(MovementSpec(location, product, MovementType.PURCHASE_RECEIPT, qty_base, unit_cost=cost_per_base))
    post_movements(specs, branch=branch, business_day=grn.business_day, occurred_at=occurred_at,
                   source_type="grn", source_id=grn.pk, actor=received_by, device=device,
                   origin_event_id=origin_event_id)
    audit("grn.posted", grn, user=received_by, device=device, branch=branch,
          after={"number": number, "lines": len(lines)}, reference=origin_event_id or number)
    return grn


def _update_wac(branch: Branch, product: Product, qty: Decimal, cost: Decimal):
    bp, _ = BranchProduct.objects.select_for_update().get_or_create(branch=branch, product=product)
    on_hand = InventoryBalance.objects.filter(location__branch=branch, product=product).aggregate(
        s=Sum("qty_on_hand"))["s"] or ZERO
    on_hand = max(on_hand, ZERO)
    total = on_hand + qty
    if total > 0:
        bp.avg_cost = ((on_hand * bp.avg_cost + qty * cost) / total).quantize(Decimal("0.0001"))
        bp.save(update_fields=["avg_cost", "updated_at"])


# --- Wastage -------------------------------------------------------------------

@transaction.atomic
def record_wastage(*, wastage_id, branch: Branch, location: StockLocation, recorded_by, lines: list[dict],
                   note="", occurred_at=None, device=None, origin_event_id=None) -> Wastage:
    """Wastage reduces stock immediately (it physically happened) and awaits manager review."""
    occurred_at = occurred_at or timezone.now()
    w = Wastage.objects.create(
        id=wastage_id, branch=branch, location=location, business_day=branch.business_day_for(occurred_at),
        recorded_by=recorded_by, occurred_at=occurred_at, device=device, note=note,
    )
    specs = []
    for line in lines:
        product: Product = line["product"]
        qty = Decimal(line["qty"])
        if qty <= 0:
            raise StockError("Wastage quantity must be positive")
        cost = avg_cost(branch, product)
        WastageLine.objects.create(wastage=w, product=product, qty_in_base=qty, reason=line["reason"],
                                   cost_value=(qty * cost).quantize(Decimal("0.01")))
        specs.append(MovementSpec(location, product, MovementType.WASTAGE, -qty, note=line["reason"]))
    result = post_movements(specs, branch=branch, business_day=w.business_day, occurred_at=occurred_at,
                            source_type="wastage", source_id=w.pk, actor=recorded_by, device=device,
                            origin_event_id=origin_event_id)
    audit("wastage.recorded", w, user=recorded_by, device=device, branch=branch,
          after={"lines": [{"product": str(l["product"].pk), "qty": str(l["qty"]), "reason": l["reason"]}
                           for l in lines]},
          reference=origin_event_id or "")
    w._post_result = result
    return w


@transaction.atomic
def review_wastage(wastage: Wastage, *, reviewer, approve: bool, note=""):
    if wastage.status != Wastage.Status.PENDING:
        raise StockError("Wastage already reviewed")
    if reviewer.pk == wastage.recorded_by_id:
        raise StockError("You cannot review your own wastage entry")
    wastage.status = Wastage.Status.APPROVED if approve else Wastage.Status.REJECTED
    wastage.reviewed_by, wastage.reviewed_at, wastage.review_note = reviewer, timezone.now(), note
    wastage.save()
    audit("wastage.reviewed", wastage, user=reviewer, branch=wastage.branch,
          after={"status": wastage.status}, reason=note)


# --- Stock counts ----------------------------------------------------------------

@transaction.atomic
def start_session(*, location: StockLocation, kind: str, counted_by, business_day=None, session_id=None,
                  cutoff_at=None) -> StockSession:
    """session_id and cutoff_at come from a device when the count was done offline (sync event)."""
    now = cutoff_at or timezone.now()
    s = StockSession.objects.create(**({"pk": session_id} if session_id else {}),
        branch=location.branch, location=location, kind=kind, counted_by=counted_by, cutoff_at=now,
        business_day=business_day or location.branch.business_day_for(now),
    )
    audit("count.started", s, user=counted_by, branch=location.branch, after={"kind": kind})
    return s


@transaction.atomic
def submit_counts(session: StockSession, *, counts: list[dict], user) -> StockSession:
    """counts: [{product, counted_qty (base units), breakdown?, explanation?}] — blind entry."""
    session = StockSession.objects.select_for_update().get(pk=session.pk)
    if session.status != StockSession.Status.COUNTING:
        raise StockError("Session is not open for counting")
    for c in counts:
        product: Product = c["product"]
        counted = Decimal(c["counted_qty"])
        if counted < 0:
            raise StockError("Counted quantity cannot be negative")
        StockCountLine.objects.update_or_create(
            session=session, product=product,
            defaults={"counted_qty": counted, "breakdown": c.get("breakdown") or {},
                      "explanation": c.get("explanation", "")},
        )
    _recompute_expected(session)
    session.status = StockSession.Status.SUBMITTED
    session.submitted_at = timezone.now()
    session.save()
    audit("count.submitted", session, user=user, branch=session.branch, after={"lines": len(counts)})
    return session


def _recompute_expected(session: StockSession):
    for line in session.lines.select_related("product"):
        line.expected_qty = qty_at(session.location, line.product, session.cutoff_at)
        line.variance_qty = line.counted_qty - line.expected_qty
        line.unit_cost = avg_cost(session.branch, line.product)
        line.save()


@transaction.atomic
def review_session(session: StockSession, *, reviewer, approve: bool, explanations: dict | None = None,
                   note: str = "") -> StockSession:
    """Approve: post one adjustment movement per variance line, dated at the count cut-off."""
    session = StockSession.objects.select_for_update().get(pk=session.pk)
    if session.status != StockSession.Status.SUBMITTED:
        raise StockError("Only submitted sessions can be reviewed")
    if reviewer.pk == session.counted_by_id and approve:
        raise StockError("The counter cannot approve their own count")
    for product_id, text in (explanations or {}).items():
        session.lines.filter(product_id=product_id).update(explanation=text[:300])
    if approve:
        # Late-synced offline movements may have arrived since submit: recompute first.
        _recompute_expected(session)
        specs = [
            MovementSpec(session.location, line.product, MovementType.ADJUSTMENT, line.variance_qty,
                         note=(line.explanation or f"{session.kind} count variance")[:200])
            for line in session.lines.select_related("product") if line.variance_qty
        ]
        post_movements(specs, branch=session.branch, business_day=session.business_day,
                       occurred_at=session.cutoff_at, source_type="stock_session", source_id=session.pk,
                       actor=reviewer)
    session.status = StockSession.Status.APPROVED if approve else StockSession.Status.REJECTED
    session.reviewed_by, session.reviewed_at, session.review_note = reviewer, timezone.now(), note
    session.save()
    audit("count.reviewed", session, user=reviewer, branch=session.branch,
          after={"status": session.status}, reason=note)
    return session


def session_report(session: StockSession) -> list[dict]:
    """Movement breakdown since the previous approved session for this location."""
    prev = (
        StockSession.objects.filter(location=session.location, status=StockSession.Status.APPROVED,
                                    cutoff_at__lt=session.cutoff_at)
        .order_by("-cutoff_at").first()
    )
    start = prev.cutoff_at if prev else None
    rows = []
    for line in session.lines.select_related("product", "product__base_unit"):
        mv = StockMovement.objects.filter(location=session.location, product=line.product,
                                          occurred_at__lte=session.cutoff_at)
        opening = ZERO
        if start:
            opening = qty_at(session.location, line.product, start)
            mv = mv.filter(occurred_at__gt=start)
        by_type = {r["movement_type"]: r["s"] for r in mv.values("movement_type").annotate(s=Sum("qty"))}
        sold = by_type.get(MovementType.SALE, ZERO) + by_type.get(MovementType.RECIPE_CONSUMPTION, ZERO) + \
            by_type.get(MovementType.SALE_REVERSAL, ZERO)
        received = sum((v for k, v in by_type.items() if k in (
            MovementType.PURCHASE_RECEIPT, MovementType.TRANSFER_IN, MovementType.CUSTOMER_RETURN,
            MovementType.OPENING_BALANCE)), ZERO)
        out = sum((v for k, v in by_type.items() if k in (MovementType.TRANSFER_OUT, MovementType.PURCHASE_RETURN)),
                  ZERO)
        rows.append({
            "product_id": str(line.product.pk), "product": line.product.name, "unit": line.product.base_unit.code,
            "opening": opening, "received": received, "sold": -sold,
            "wastage": -by_type.get(MovementType.WASTAGE, ZERO), "transferred_out": -out,
            "adjustments": by_type.get(MovementType.ADJUSTMENT, ZERO),
            "expected": line.expected_qty, "counted": line.counted_qty, "variance": line.variance_qty,
            "variance_value": line.variance_value, "explanation": line.explanation,
            "counted_display": describe_qty(line.product, line.counted_qty),
        })
    return rows
