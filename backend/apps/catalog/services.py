"""Managing stock items from the app: add, adjust quantity, remove (delete or archive), restore."""
import re
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from apps.audit.models import audit
from apps.core.models import Branch, StockLocation
from apps.inventory.models import GRNLine, InventoryBalance, MovementType, StockMovement, WastageLine
from apps.inventory.services import MovementSpec, avg_cost, post_movements

from .models import (
    BranchProduct, PriceHistory, PriceList, PriceListItem, Product, ProductCategory, ProductPackaging, ProductServing, RecipeIngredient,
    TaxRate, Unit,
)

ZERO = Decimal("0")


class CatalogError(Exception):
    pass


def _sku(org, name: str) -> str:
    base = re.sub(r"[^A-Z0-9]+", "-", name.upper()).strip("-")[:16] or "ITEM"
    sku, n = base, 1
    while Product.objects.filter(organization=org, sku=sku).exists():
        n += 1
        sku = f"{base}-{n}"
    return sku


@transaction.atomic
def create_stock_item(*, branch: Branch, user, name: str, kind: str, base_unit: str, location: StockLocation,
                      category_id=None, new_category: str = "", sku: str = "", pack_unit: str = "", pack_size=None,
                      min_stock=0, cost_per_base=0, opening_qty=0, servings=(), tax: bool = True,
                      product_id=None, new_category_id=None) -> Product:
    """Ids are given when the item was created on a device offline (sync event), so they match the device's copy.
    Each serving may carry its own "id" for the same reason."""
    org = branch.organization
    name = name.strip()
    if not name:
        raise CatalogError("Name is required")
    if kind not in (Product.Kind.STOCK_ITEM, Product.Kind.INGREDIENT):
        raise CatalogError("Type must be 'stock_item' or 'ingredient'")
    if location.branch_id != branch.pk:
        raise CatalogError("Location belongs to another branch")
    if Product.objects.filter(organization=org, name__iexact=name, is_active=True).exists():
        raise CatalogError(f"An active item called “{name}” already exists")
    unit = Unit.objects.filter(code=base_unit).first()
    if unit is None:
        raise CatalogError(f"Unknown unit {base_unit}")
    if new_category.strip():
        category = ProductCategory.objects.filter(organization=org, name=new_category.strip()).first()
        if category is None:
            category = ProductCategory.objects.create(
                **({"pk": new_category_id} if new_category_id else {}), organization=org, name=new_category.strip(),
                department_kind="restaurant" if kind == Product.Kind.INGREDIENT else location.department.kind)
    else:
        category = ProductCategory.objects.filter(pk=category_id, organization=org).first()
        if category is None:
            raise CatalogError("Choose a category")
    sku = (sku or "").strip().upper() or _sku(org, name)
    if Product.objects.filter(organization=org, sku=sku).exists():
        raise CatalogError(f"SKU {sku} is already used")

    product = Product.objects.create(
        **({"pk": product_id} if product_id else {}), organization=org, category=category, sku=sku, name=name, kind=kind, base_unit=unit,
        tax_rate=TaxRate.objects.filter(organization=org).order_by("-rate").first() if tax and kind == "stock_item" else None,
        min_stock=Decimal(str(min_stock or 0)),
    )
    if pack_unit and pack_size:
        pu = Unit.objects.filter(code=pack_unit).first()
        if pu is None:
            raise CatalogError(f"Unknown pack unit {pack_unit}")
        if pu.pk == unit.pk:
            raise CatalogError("Pack unit must differ from the base unit")
        ProductPackaging.objects.create(product=product, unit=pu, qty_in_base=Decimal(str(pack_size)))

    if kind == Product.Kind.STOCK_ITEM:
        if not servings:
            raise CatalogError("Add at least one selling size with a price")
        price_list, _ = PriceList.objects.get_or_create(branch=branch, is_default=True, defaults={"name": "Standard"})
        for i, s in enumerate(servings):
            qty, price = Decimal(str(s.get("qty") or 0)), Decimal(str(s.get("price") or 0))
            if qty <= 0 or price <= 0 or not str(s.get("name", "")).strip():
                raise CatalogError("Each selling size needs a name, a quantity and a price")
            sv = ProductServing.objects.create(**({"pk": s["id"]} if s.get("id") else {}), product=product, name=s["name"].strip()[:50], qty_in_base=qty,
                                               is_default=i == 0, sort=i, barcode=str(s.get("barcode", ""))[:40])
            PriceListItem.objects.create(price_list=price_list, serving=sv, price=price)

    cost = Decimal(str(cost_per_base or 0))
    BranchProduct.objects.create(branch=branch, product=product, sale_location=location, avg_cost=cost)
    opening = Decimal(str(opening_qty or 0))
    if opening < 0:
        raise CatalogError("Opening quantity cannot be negative")
    if opening > 0:
        post_movements([MovementSpec(location, product, MovementType.OPENING_BALANCE, opening, unit_cost=cost,
                                     note="Opening stock when item was added")],
                       branch=branch, business_day=branch.business_day_for(), occurred_at=timezone.now(),
                       source_type="product", source_id=product.pk, actor=user)
    audit("product.created", product, user=user, branch=branch,
          after={"name": name, "sku": sku, "kind": kind, "opening_qty": opening, "location": location.name})
    return product


def _has_history(product: Product) -> bool:
    from apps.sales.models import OrderLine

    return (StockMovement.objects.filter(product=product).exists() or OrderLine.objects.filter(product=product).exists()
            or GRNLine.objects.filter(product=product).exists() or WastageLine.objects.filter(product=product).exists()
            or RecipeIngredient.objects.filter(ingredient=product).exists())


@transaction.atomic
def remove_stock_item(*, branch: Branch, user, product: Product, reason: str) -> str:
    """Delete an unused item; archive one with history (writing off any stock left at this branch)."""
    if not reason.strip():
        raise CatalogError("A reason is required")
    if RecipeIngredient.objects.filter(ingredient=product, version__status="active").exists():
        names = ", ".join(sorted({ri.version.recipe.product.name for ri in RecipeIngredient.objects.filter(
            ingredient=product, version__status="active").select_related("version__recipe__product")}))
        raise CatalogError(f"{product.name} is used in active recipes ({names}). Update those recipes first.")
    before = {"name": product.name, "sku": product.sku, "active": product.is_active}
    if not _has_history(product):
        audit("product.deleted", product, user=user, branch=branch, before=before, reason=reason)
        PriceHistory.objects.filter(serving__product=product).delete()
        PriceListItem.objects.filter(serving__product=product).delete()
        BranchProduct.objects.filter(product=product).delete()
        InventoryBalance.objects.filter(product=product).delete()
        product.delete()
        # Deletions leave no updated_at behind; touch the price lists so devices re-pull the catalogue.
        PriceList.objects.filter(branch__organization=branch.organization).update(updated_at=timezone.now())
        return "deleted"
    now = timezone.now()
    specs = [MovementSpec(b.location, product, MovementType.ADJUSTMENT, -b.qty_on_hand, note=f"Item removed: {reason}"[:200])
             for b in InventoryBalance.objects.filter(product=product, location__branch=branch).select_related("location")
             if b.qty_on_hand != 0]
    if specs:
        post_movements(specs, branch=branch, business_day=branch.business_day_for(now), occurred_at=now,
                       source_type="product_removal", source_id=product.pk, actor=user)
    product.is_active = False
    product.save(update_fields=["is_active", "updated_at"])
    ProductServing.objects.filter(product=product).update(is_active=False, updated_at=now)
    BranchProduct.objects.filter(product=product).update(is_available=False, updated_at=now)
    audit("product.archived", product, user=user, branch=branch, before=before,
          after={"active": False, "written_off": [str(-s.qty) for s in specs]}, reason=reason)
    return "archived"


@transaction.atomic
def restore_stock_item(*, branch: Branch, user, product: Product) -> Product:
    if product.is_active:
        return product
    if Product.objects.filter(organization=product.organization, name__iexact=product.name, is_active=True).exists():
        raise CatalogError(f"An active item called “{product.name}” already exists")
    now = timezone.now()
    product.is_active = True
    product.save(update_fields=["is_active", "updated_at"])
    ProductServing.objects.filter(product=product).update(is_active=True, updated_at=now)
    BranchProduct.objects.filter(product=product).update(is_available=True, updated_at=now)
    audit("product.restored", product, user=user, branch=branch, after={"active": True})
    return product


@transaction.atomic
def set_stock_level(*, branch: Branch, user, product: Product, location: StockLocation, quantity, reason: str) -> Decimal:
    """Set the quantity on hand (base units). Posts an audited adjustment for the difference — nothing is overwritten."""
    if not reason.strip():
        raise CatalogError("A reason is required")
    if location.branch_id != branch.pk:
        raise CatalogError("Location belongs to another branch")
    if not product.tracks_stock:
        raise CatalogError("This item does not track stock")
    target = Decimal(str(quantity))
    if target < 0:
        raise CatalogError("Quantity cannot be negative")
    bal = InventoryBalance.objects.select_for_update().filter(location=location, product=product).first()
    current = bal.qty_on_hand if bal else ZERO
    delta = target - current
    if delta:
        now = timezone.now()
        post_movements([MovementSpec(location, product, MovementType.ADJUSTMENT, delta, note=reason[:200])],
                       branch=branch, business_day=branch.business_day_for(now), occurred_at=now,
                       source_type="manual_adjustment", source_id=product.pk, actor=user)
        audit("stock.adjusted", product, user=user, branch=branch, before={"qty": current, "location": location.name},
              after={"qty": target, "value_change": (delta * avg_cost(branch, product)).quantize(Decimal("0.01"))},
              reason=reason)
    return delta
