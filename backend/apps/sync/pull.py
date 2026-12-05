"""Pull feed: reference data + derived state a device needs to run offline."""

from datetime import timedelta

from django.db.models import Max, Q
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.accounts.models import User, effective_permissions
from apps.accounts.staff import pin_stamp
from apps.cash.models import CashierShift
from apps.catalog.models import (
    BranchProduct, PriceList, PriceListItem, Product, ProductCategory, ProductPackaging, ProductServing,
    RecipeVersion,
)
from apps.core.models import Device
from apps.inventory.models import InventoryBalance
from apps.sales.models import Order


def _s(v):
    return None if v is None else str(v)


def _catalog_stamp(branch):
    stamps = [
        Product.objects.filter(organization=branch.organization).aggregate(m=Max("updated_at"))["m"],
        ProductServing.objects.filter(product__organization=branch.organization).aggregate(m=Max("updated_at"))["m"],
        ProductPackaging.objects.filter(product__organization=branch.organization).aggregate(m=Max("updated_at"))["m"],
        ProductCategory.objects.filter(organization=branch.organization).aggregate(m=Max("updated_at"))["m"],
        PriceList.objects.filter(branch=branch).aggregate(m=Max("updated_at"))["m"],
        PriceListItem.objects.filter(price_list__branch=branch).aggregate(m=Max("updated_at"))["m"],
        BranchProduct.objects.filter(branch=branch).aggregate(m=Max("updated_at"))["m"],
        RecipeVersion.objects.filter(recipe__product__organization=branch.organization).aggregate(
            m=Max("updated_at"))["m"],
        branch.updated_at,
    ]
    return max(s for s in stamps if s)


def build_pull(device: Device, since: str | None) -> dict:
    branch = device.branch
    org = branch.organization
    now = timezone.now()
    since_dt = parse_datetime(since) if since else None
    # Overlap the window slightly so rows committed during the previous pull are not missed.
    window = since_dt - timedelta(seconds=5) if since_dt else None
    out: dict = {"server_time": now.isoformat(), "full": since_dt is None}

    catalog_changed = since_dt is None or _catalog_stamp(branch) > window
    out["catalog_changed"] = catalog_changed
    if catalog_changed:
        out["branch"] = {
            "id": str(branch.pk), "code": branch.code, "name": branch.name, "address": branch.address,
            "phone": branch.phone, "business_day_cutoff": branch.business_day_cutoff.strftime("%H:%M"),
            "receipt_footer": branch.receipt_footer, "mpesa_till": branch.mpesa_till,
            "organization": org.name, "kra_pin": org.kra_pin,
        }
        out["device"] = {"id": str(device.pk), "code": device.code, "name": device.name,
                         "default_location_id": _s(device.default_location_id)}
        out["departments"] = [{"id": str(d.pk), "kind": d.kind, "name": d.name} for d in branch.departments.all()]
        out["locations"] = [
            {"id": str(l.pk), "name": l.name, "kind": l.kind, "department_id": str(l.department_id),
             "allows_sales": l.allows_sales}
            for l in branch.locations.filter(is_active=True)
        ]
        out["categories"] = [
            {"id": str(c.pk), "name": c.name, "parent_id": _s(c.parent_id), "department_kind": c.department_kind,
             "sort": c.sort}
            for c in ProductCategory.objects.filter(organization=org)
        ]
        bps = {bp.product_id: bp for bp in BranchProduct.objects.filter(branch=branch)}
        price_list = PriceList.objects.filter(branch=branch, is_default=True).first()
        prices = {}
        if price_list:
            prices = dict(PriceListItem.objects.filter(price_list=price_list).values_list("serving_id", "price"))
        out["price_list_version"] = price_list.version if price_list else 0
        recipes = {}
        for v in RecipeVersion.objects.filter(status="active", recipe__product__organization=org).select_related(
                "recipe").prefetch_related("ingredients"):
            recipes[v.recipe.product_id] = {
                "version_id": str(v.pk), "version_no": v.version_no,
                "ingredients": [{"product_id": str(i.ingredient_id), "qty": str(i.qty_in_base)}
                                for i in v.ingredients.all()],
            }
        products = []
        for p in Product.objects.filter(organization=org).select_related("base_unit", "tax_rate").prefetch_related(
                "servings", "packagings__unit"):
            bp = bps.get(p.pk)
            products.append({
                "id": str(p.pk), "sku": p.sku, "name": p.name, "category_id": str(p.category_id), "kind": p.kind,
                "base_unit": p.base_unit.code, "tax_rate": _s(p.tax_rate.rate if p.tax_rate else 0),
                "is_active": p.is_active and (bp.is_available if bp else True),
                "min_stock": str(p.min_stock), "image": p.image.url if p.image else None,
                "sale_location_id": _s(bp.sale_location_id) if bp else None,
                "allow_negative": bp.allow_negative if bp else True,
                "recipe": recipes.get(p.pk),
                "packagings": [
                    {"id": pk.pk, "unit": pk.unit.code, "qty": str(pk.qty_in_base), "barcode": pk.barcode,
                     "is_purchase_unit": pk.is_purchase_unit, "is_count_unit": pk.is_count_unit}
                    for pk in p.packagings.all()
                ],
                "servings": [
                    {"id": str(s.pk), "name": s.name, "qty": str(s.qty_in_base), "barcode": s.barcode,
                     "is_default": s.is_default, "price": _s(prices.get(s.pk)), "is_active": s.is_active}
                    for s in p.servings.all()
                ],
            })
        out["products"] = products

    users = User.objects.filter(organization=org)
    if window:
        users = users.filter(updated_at__gt=window)
    out["users"] = []
    for u in users:
        perms = effective_permissions(u, branch)
        if not perms and u.is_active:
            continue
        out["users"].append({
            "id": str(u.pk), "username": u.username, "name": u.display_name(), "is_active": u.is_active,
            "has_pin": bool(u.pin_hash), "pin_stamp": pin_stamp(u), "permissions": {k: _s(v) for k, v in perms.items()},
        })

    # What each job may do, so a device can give staff added offline the right access straight away.
    from apps.accounts.models import RolePermission
    from apps.accounts.staff import ROLES

    role_perms: dict[str, dict] = {r: {} for r in ROLES}
    for rp in RolePermission.objects.filter(role__organization=org, role__name__in=ROLES).select_related("role", "permission"):
        role_perms[rp.role.name][rp.permission.code] = _s(rp.limit_value)
    out["role_permissions"] = role_perms

    out["balances"] = [
        {"location_id": str(b.location_id), "product_id": str(b.product_id), "qty": str(b.qty_on_hand)}
        for b in InventoryBalance.objects.filter(location__branch=branch)
    ]

    orders = Order.objects.filter(branch=branch)
    if window:
        orders = orders.filter(updated_at__gt=window)
    else:
        orders = orders.filter(Q(status__in=["open", "partially_paid", "awaiting_verification"]) |
                               Q(updated_at__gt=now - timedelta(hours=24)))
    out["orders"] = [serialize_order(o) for o in orders.prefetch_related("lines", "payments")[:500]]

    out["shifts"] = [
        {"id": str(s.pk), "number": s.number, "cashier_id": str(s.cashier_id), "status": s.status,
         "opened_at": s.opened_at.isoformat(), "opening_float": str(s.opening_float),
         "business_day": s.business_day.isoformat()}
        for s in CashierShift.objects.filter(branch=branch, status__in=["open", "returned"])
    ]
    from .models import SyncAlert
    out["open_alerts"] = SyncAlert.objects.filter(branch=branch, resolved=False).count()
    return out


def serialize_order(o: Order) -> dict:
    return {
        "id": str(o.pk), "number": o.number, "short_no": o.short_no, "order_type": o.order_type,
        "table_label": o.table_label, "customer_name": o.customer_name, "status": o.status,
        "opened_by": str(o.opened_by_id), "shift_id": _s(o.shift_id), "device_id": _s(o.device_id),
        "opened_at": o.opened_at.isoformat(), "business_day": o.business_day.isoformat(), "note": o.note,
        "total": str(o.total), "paid_total": str(o.paid_total), "pending_total": str(o.pending_total),
        "balance": str(o.balance), "updated_at": o.updated_at.isoformat(),
        "lines": [
            {"id": str(l.pk), "serving_id": str(l.serving_id), "product_id": str(l.product_id),
             "description": l.description, "qty": str(l.qty), "unit_price": str(l.unit_price),
             "discount_amount": str(l.discount_amount), "line_total": str(l.line_total), "status": l.status,
             "is_complimentary": l.is_complimentary, "note": l.note, "added_at": l.added_at.isoformat(),
             "tax_rate": str(l.tax_rate)}
            for l in o.lines.all()
        ],
        "payments": [
            {"id": str(p.pk), "method": p.method, "amount": str(p.amount), "status": p.status,
             "reference": p.reference, "tendered": str(p.tendered), "change_given": str(p.change_given),
             "occurred_at": p.occurred_at.isoformat()}
            for p in o.payments.all()
        ],
    }
