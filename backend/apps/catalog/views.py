from decimal import Decimal, InvalidOperation

from django.shortcuts import get_object_or_404
from rest_framework import permissions
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from apps.core.api import branch_for, require_perm
from apps.core.models import StockLocation

from . import services
from .models import Product, ProductCategory, Unit

MANAGE = [permissions.IsAuthenticated, require_perm("catalog.manage")]


def _dec(v, field):
    try:
        return Decimal(str(v if v not in (None, "") else 0))
    except (InvalidOperation, TypeError):
        raise ValidationError({field: "Invalid number"})


@api_view(["GET"])
@permission_classes(MANAGE)
def options(request):
    branch = branch_for(request)
    return Response({
        "categories": [{"id": str(c.pk), "name": c.name, "department_kind": c.department_kind}
                       for c in ProductCategory.objects.filter(organization=branch.organization)],
        "units": [{"code": u.code, "name": u.name, "dimension": u.dimension} for u in Unit.objects.order_by("dimension", "code")],
        "locations": [{"id": str(l.pk), "name": l.name, "kind": l.kind} for l in branch.locations.filter(is_active=True)],
    })


@api_view(["GET", "POST"])
@permission_classes(MANAGE)
def products(request):
    branch = branch_for(request)
    if request.method == "GET":
        qs = Product.objects.filter(organization=branch.organization, kind__in=["stock_item", "ingredient"])
        if request.query_params.get("archived") == "1":
            qs = qs.filter(is_active=False)
        return Response([{"id": str(p.pk), "name": p.name, "sku": p.sku, "is_active": p.is_active,
                          "category": p.category.name, "base_unit": p.base_unit.code}
                         for p in qs.select_related("category", "base_unit").order_by("name")])
    d = request.data
    location = get_object_or_404(StockLocation, pk=d.get("location_id"), branch=branch)
    try:
        p = services.create_stock_item(
            branch=branch, user=request.user, name=str(d.get("name", "")), kind=d.get("kind", "stock_item"),
            base_unit=d.get("base_unit", ""), location=location, category_id=d.get("category_id"),
            new_category=str(d.get("new_category", "")), sku=str(d.get("sku", "")), pack_unit=d.get("pack_unit") or "",
            pack_size=_dec(d.get("pack_size"), "pack_size") or None, min_stock=_dec(d.get("min_stock"), "min_stock"),
            cost_per_base=_dec(d.get("cost_per_base"), "cost_per_base"), opening_qty=_dec(d.get("opening_qty"), "opening_qty"),
            servings=d.get("servings") or [],
        )
    except services.CatalogError as e:
        raise ValidationError({"detail": str(e)})
    return Response({"id": str(p.pk), "name": p.name, "sku": p.sku}, status=201)


@api_view(["DELETE"])
@permission_classes(MANAGE)
def product_remove(request, pk):
    branch = branch_for(request)
    product = get_object_or_404(Product, pk=pk, organization=branch.organization)
    try:
        result = services.remove_stock_item(branch=branch, user=request.user, product=product,
                                            reason=str(request.data.get("reason", "")))
    except services.CatalogError as e:
        raise ValidationError({"detail": str(e)})
    return Response({"result": result})


@api_view(["POST"])
@permission_classes(MANAGE)
def product_restore(request, pk):
    branch = branch_for(request)
    product = get_object_or_404(Product, pk=pk, organization=branch.organization)
    try:
        services.restore_stock_item(branch=branch, user=request.user, product=product)
    except services.CatalogError as e:
        raise ValidationError({"detail": str(e)})
    return Response({"result": "restored"})


@api_view(["POST"])
@permission_classes(MANAGE)
def stock_level(request, pk):
    branch = branch_for(request)
    product = get_object_or_404(Product, pk=pk, organization=branch.organization)
    location = get_object_or_404(StockLocation, pk=request.data.get("location_id"), branch=branch)
    try:
        delta = services.set_stock_level(branch=branch, user=request.user, product=product, location=location,
                                         quantity=_dec(request.data.get("quantity"), "quantity"),
                                         reason=str(request.data.get("reason", "")))
    except services.CatalogError as e:
        raise ValidationError({"detail": str(e)})
    return Response({"change": str(delta)})
