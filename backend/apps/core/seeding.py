"""Reference data every organization needs: permissions, default roles, units and a VAT rate."""
from decimal import Decimal

UNITS = [("btl", "Bottle", "count"), ("crate", "Crate", "count"), ("carton", "Carton", "count"),
         ("pc", "Piece", "count"), ("pack", "Pack", "count"), ("plate", "Plate", "count"),
         ("ml", "Millilitre", "volume"), ("l", "Litre", "volume"), ("g", "Gram", "mass"), ("kg", "Kilogram", "mass")]


def seed_permissions():
    from apps.accounts.models import Permission
    from apps.accounts.permissions import PERMISSIONS

    for code, desc in PERMISSIONS.items():
        Permission.objects.update_or_create(code=code, defaults={"description": desc})


def seed_units():
    from apps.catalog.models import Unit

    for code, name, dimension in UNITS:
        Unit.objects.get_or_create(code=code, defaults={"name": name, "dimension": dimension})


def seed_roles(org):
    from apps.accounts.models import Permission, Role, RolePermission
    from apps.accounts.permissions import DEFAULT_ROLES

    if not Permission.objects.exists():
        seed_permissions()
    perms = {p.code: p for p in Permission.objects.all()}
    for name, codes in DEFAULT_ROLES.items():
        role, _ = Role.objects.get_or_create(organization=org, name=name)
        # Add any default permission the role is missing; never remove or change ones already there,
        # so an admin's customisations survive.
        have = set(RolePermission.objects.filter(role=role).values_list("permission__code", flat=True))
        for code, limit in codes.items():
            if code not in have:
                RolePermission.objects.create(role=role, permission=perms[code],
                                              limit_value=None if limit is None else Decimal(str(limit)))


def seed_organization_defaults(org):
    """Default roles and a VAT 16% tax rate (prices tax-inclusive). Safe to run repeatedly."""
    from apps.catalog.models import TaxRate

    seed_units()
    seed_roles(org)
    if not TaxRate.objects.filter(organization=org).exists():
        TaxRate.objects.create(organization=org, name="VAT 16%", code="B", rate=Decimal("16"))


def consolidate_roles(org) -> list[str]:
    """Move users from legacy roles to the three standard roles, then delete the legacy roles."""
    from apps.accounts.models import Role, UserBranchRole
    from apps.accounts.permissions import LEGACY_ROLES

    seed_roles(org)
    targets = {r.name: r for r in Role.objects.filter(organization=org, name__in=set(LEGACY_ROLES.values()))}
    moved = []
    for old_name, new_name in LEGACY_ROLES.items():
        old = Role.objects.filter(organization=org, name=old_name).first()
        if old is None:
            continue
        for ubr in UserBranchRole.objects.filter(role=old):
            UserBranchRole.objects.get_or_create(user_id=ubr.user_id, branch_id=ubr.branch_id, role=targets[new_name])
            ubr.delete()
            moved.append(f"{ubr.user} : {old_name} -> {new_name}")
        old.delete()
    return moved


def simplify_locations(branch) -> list[str]:
    """Keep one stock location per department, named after it ("Bar", "Restaurant").

    Stock held at any other location in the department is moved in with transfer movements (the ledger keeps
    the history), products and devices are re-pointed, and the extra locations are deactivated.
    """
    from django.utils import timezone

    from apps.catalog.models import BranchProduct
    from apps.inventory.models import InventoryBalance, MovementType
    from apps.inventory.services import MovementSpec, post_movements

    from .models import Device, StockLocation

    out, now = [], timezone.now()
    for dept in branch.departments.all():
        locs = list(StockLocation.objects.filter(department=dept, is_active=True))
        if not locs:
            continue
        rank = {"counter": 0, "kitchen": 0, "store": 2, "transit": 3}
        main = min(locs, key=lambda l: (not l.allows_sales, rank.get(l.kind, 1), l.created_at))
        if main.name != dept.name or not main.allows_sales:
            out.append(f"{branch.code}: '{main.name}' renamed to '{dept.name}'")
            main.name, main.allows_sales = dept.name, True
            main.save(update_fields=["name", "allows_sales", "updated_at"])
        for loc in locs:
            if loc.pk == main.pk:
                continue
            specs = []
            for bal in InventoryBalance.objects.filter(location=loc).exclude(qty_on_hand=0).select_related("product"):
                specs += [MovementSpec(loc, bal.product, MovementType.TRANSFER_OUT, -bal.qty_on_hand, note=f"Merged into {main.name}"),
                          MovementSpec(main, bal.product, MovementType.TRANSFER_IN, bal.qty_on_hand, note=f"Merged from {loc.name}")]
            if specs:
                post_movements(specs, branch=branch, business_day=branch.business_day_for(now), occurred_at=now,
                               source_type="location_merge", source_id=loc.pk)
            BranchProduct.objects.filter(sale_location=loc).update(sale_location=main, updated_at=now)
            Device.objects.filter(default_location=loc).update(default_location=main, updated_at=now)
            loc.is_active = False
            loc.save(update_fields=["is_active", "updated_at"])
            out.append(f"{branch.code}: '{loc.name}' merged into '{main.name}' ({len(specs) // 2} items moved)")
    return out
