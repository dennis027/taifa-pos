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
        role, created = Role.objects.get_or_create(organization=org, name=name)
        if not created:
            continue  # never overwrite roles an admin has customised
        for code, limit in codes.items():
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
