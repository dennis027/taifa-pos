from decimal import Decimal, InvalidOperation

from django.db.models import Sum
from django.shortcuts import get_object_or_404
from django.utils.dateparse import parse_date
from rest_framework import permissions
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from apps.accounts.models import has_perm
from apps.catalog.models import Product
from apps.core.api import branch_for, csv_response, require_perm
from apps.core.models import StockLocation

from . import services
from .models import InventoryBalance, StockMovement, StockSession, Wastage


def _dec(v, field):
    try:
        return Decimal(str(v))
    except (InvalidOperation, TypeError):
        raise ValidationError({field: "Invalid number"})


@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated, require_perm("inventory.view")])
def stock(request):
    branch = branch_for(request)
    qs = InventoryBalance.objects.filter(location__branch=branch).select_related(
        "product", "product__base_unit", "location").prefetch_related("product__packagings__unit")
    if request.query_params.get("location"):
        qs = qs.filter(location_id=request.query_params["location"])
    return Response([
        {"location_id": str(b.location_id), "location": b.location.name, "product_id": str(b.product_id),
         "product": b.product.name, "qty": str(b.qty_on_hand), "unit": b.product.base_unit.code,
         "display": services.describe_qty(b.product, b.qty_on_hand), "min_stock": str(b.product.min_stock),
         "low": b.qty_on_hand <= b.product.min_stock,
         "value": str((b.qty_on_hand * services.avg_cost(branch, b.product)).quantize(Decimal("0.01")))}
        for b in qs.order_by("location__name", "product__name")
    ])


@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated, require_perm("inventory.view")])
def movements(request):
    branch = branch_for(request)
    qs = StockMovement.objects.filter(branch=branch).select_related("product", "location", "actor")
    p = request.query_params
    if p.get("product"):
        qs = qs.filter(product_id=p["product"])
    if p.get("location"):
        qs = qs.filter(location_id=p["location"])
    if p.get("from"):
        qs = qs.filter(business_day__gte=parse_date(p["from"]))
    if p.get("to"):
        qs = qs.filter(business_day__lte=parse_date(p["to"]))
    if p.get("type"):
        qs = qs.filter(movement_type=p["type"])
    qs = qs.order_by("-occurred_at")[:2000]
    rows = [(m.occurred_at.isoformat(), m.business_day.isoformat(), m.location.name, m.product.name,
             m.get_movement_type_display(), str(m.qty), str(m.unit_cost), m.source_type, m.source_id,
             str(m.actor or ""), m.note) for m in qs]
    header = ["occurred_at", "business_day", "location", "product", "type", "qty", "unit_cost", "source_type",
              "source_id", "actor", "note"]
    if p.get("format") == "csv":
        return csv_response("stock-movements.csv", header, rows)
    return Response([dict(zip(header, r)) for r in rows])


def _session_json(session: StockSession, user):
    reveal = session.status != StockSession.Status.COUNTING and (
        has_perm(user, session.branch, "inventory.count.approve"))
    data = {
        "id": str(session.pk), "location_id": str(session.location_id), "location": session.location.name,
        "kind": session.kind, "status": session.status, "business_day": session.business_day.isoformat(),
        "cutoff_at": session.cutoff_at.isoformat(), "counted_by": str(session.counted_by),
        "reviewed_by": str(session.reviewed_by) if session.reviewed_by else None,
    }
    if reveal:
        rows = services.session_report(session)
        data["lines"] = [{k: (str(v) if isinstance(v, Decimal) else v) for k, v in r.items()} for r in rows]
        data["total_variance_value"] = str(sum((r["variance_value"] for r in rows), Decimal("0")))
    else:
        # Blind count: counters never see expected quantities.
        data["lines"] = [{"product_id": str(l.product_id), "counted": str(l.counted_qty), "breakdown": l.breakdown}
                         for l in session.lines.all()]
    return data


@api_view(["GET", "POST"])
@permission_classes([permissions.IsAuthenticated, require_perm("inventory.count")])
def sessions(request):
    branch = branch_for(request)
    if request.method == "POST":
        location = get_object_or_404(StockLocation, pk=request.data.get("location_id"), branch=branch)
        kind = request.data.get("kind", "closing")
        if kind not in StockSession.Kind.values:
            raise ValidationError({"kind": "invalid"})
        if StockSession.objects.filter(location=location, status=StockSession.Status.COUNTING).exists():
            raise ValidationError({"location_id": "A count is already in progress for this location"})
        try:
            s = services.start_session(location=location, kind=kind, counted_by=request.user)
        except Exception as e:  # IntegrityError: one opening/closing per day
            raise ValidationError({"detail": f"Could not start count: {e}"})
        return Response(_session_json(s, request.user), status=201)
    qs = StockSession.objects.filter(branch=branch).select_related("location", "counted_by", "reviewed_by")
    if request.query_params.get("status"):
        qs = qs.filter(status=request.query_params["status"])
    return Response([_session_json(s, request.user) | {"lines": None} for s in qs.order_by("-cutoff_at")[:100]])


@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated, require_perm("inventory.count")])
def session_detail(request, pk):
    s = get_object_or_404(StockSession, pk=pk, branch=branch_for(request))
    return Response(_session_json(s, request.user))


@api_view(["POST"])
@permission_classes([permissions.IsAuthenticated, require_perm("inventory.count")])
def session_submit(request, pk):
    branch = branch_for(request)
    s = get_object_or_404(StockSession, pk=pk, branch=branch)
    counts = []
    for c in request.data.get("counts", []):
        product = get_object_or_404(Product, pk=c.get("product_id"), organization=branch.organization)
        counts.append({"product": product, "counted_qty": _dec(c.get("counted_qty"), "counted_qty"),
                       "breakdown": c.get("breakdown") or {}, "explanation": c.get("explanation", "")})
    try:
        s = services.submit_counts(s, counts=counts, user=request.user)
    except services.StockError as e:
        raise ValidationError({"detail": str(e)})
    return Response(_session_json(s, request.user))


@api_view(["POST"])
@permission_classes([permissions.IsAuthenticated, require_perm("inventory.count.approve")])
def session_review(request, pk):
    s = get_object_or_404(StockSession, pk=pk, branch=branch_for(request))
    try:
        s = services.review_session(s, reviewer=request.user, approve=bool(request.data.get("approve")),
                                    explanations=request.data.get("explanations") or {},
                                    note=request.data.get("note", ""))
    except services.StockError as e:
        raise ValidationError({"detail": str(e)})
    return Response(_session_json(s, request.user))


@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated, require_perm("inventory.wastage.approve")])
def wastage_list(request):
    branch = branch_for(request)
    qs = Wastage.objects.filter(branch=branch).select_related("location", "recorded_by").prefetch_related(
        "lines__product")
    if request.query_params.get("status"):
        qs = qs.filter(status=request.query_params["status"])
    return Response([
        {"id": str(w.pk), "location": w.location.name, "recorded_by": str(w.recorded_by), "status": w.status,
         "occurred_at": w.occurred_at.isoformat(), "note": w.note,
         "value": str(sum((l.cost_value for l in w.lines.all()), Decimal("0"))),
         "lines": [{"product": l.product.name, "qty": str(l.qty_in_base), "reason": l.reason,
                    "value": str(l.cost_value)} for l in w.lines.all()]}
        for w in qs.order_by("-occurred_at")[:200]
    ])


@api_view(["POST"])
@permission_classes([permissions.IsAuthenticated, require_perm("inventory.wastage.approve")])
def wastage_review(request, pk):
    w = get_object_or_404(Wastage, pk=pk, branch=branch_for(request))
    try:
        services.review_wastage(w, reviewer=request.user, approve=bool(request.data.get("approve")),
                                note=request.data.get("note", ""))
    except services.StockError as e:
        raise ValidationError({"detail": str(e)})
    return Response({"status": w.status})
