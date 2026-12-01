"""Seed permissions/roles, and optionally a demo branch with products, recipes, users and a device.

    python manage.py taifa_seed            # permissions + roles for every organization
    python manage.py taifa_seed --demo     # + demo organization, branch, catalogue, stock, users, device
"""
from datetime import time
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import Permission, Role, RolePermission, User, UserBranchRole
from apps.accounts.permissions import DEFAULT_ROLES, PERMISSIONS
from apps.catalog.models import (
    BranchProduct, PriceList, PriceListItem, Product, ProductCategory, ProductPackaging, ProductServing, Recipe,
    RecipeIngredient, RecipeVersion, TaxRate, Unit,
)
from apps.core.devices import issue_registration_code
from apps.core.models import Branch, Department, Device, Organization, StockLocation
from apps.inventory.models import MovementType
from apps.inventory.services import MovementSpec, post_movements

UNITS = [("btl", "Bottle", "count"), ("crate", "Crate", "count"), ("carton", "Carton", "count"),
         ("pc", "Piece", "count"), ("pack", "Pack", "count"), ("plate", "Plate", "count"),
         ("ml", "Millilitre", "volume"), ("l", "Litre", "volume"), ("g", "Gram", "mass"), ("kg", "Kilogram", "mass")]


def seed_permissions():
    for code, desc in PERMISSIONS.items():
        Permission.objects.update_or_create(code=code, defaults={"description": desc})


def seed_roles(org):
    perms = {p.code: p for p in Permission.objects.all()}
    for name, codes in DEFAULT_ROLES.items():
        role, created = Role.objects.get_or_create(organization=org, name=name)
        if not created:
            continue  # never overwrite roles an admin has customised
        for code, limit in codes.items():
            RolePermission.objects.create(role=role, permission=perms[code],
                                          limit_value=None if limit is None else Decimal(str(limit)))


class Command(BaseCommand):
    help = "Seed permissions, roles and (with --demo) demo data"

    def add_arguments(self, parser):
        parser.add_argument("--demo", action="store_true")

    @transaction.atomic
    def handle(self, *args, demo=False, **opts):
        seed_permissions()
        for org in Organization.objects.all():
            seed_roles(org)
        if demo:
            self.demo()
        self.stdout.write(self.style.SUCCESS("Seed complete"))

    def demo(self):
        if Organization.objects.filter(name="Taifa Demo").exists():
            self.stdout.write("Demo data already present")
            return
        org = Organization.objects.create(name="Taifa Demo", kra_pin="P000000000X")
        seed_roles(org)
        branch = Branch.objects.create(organization=org, code="TA", name="Taifa Club A", address="Kasarani, Nairobi",
                                       phone="0700 000 000", business_day_cutoff=time(6, 0), mpesa_till="174379")
        bar = Department.objects.create(branch=branch, kind="bar", name="Bar")
        rest = Department.objects.create(branch=branch, kind="restaurant", name="Restaurant")
        store = StockLocation.objects.create(department=bar, name="Main Store", kind="store", allows_sales=False)
        counter = StockLocation.objects.create(department=bar, name="Bar Counter 1", kind="counter")
        kitchen = StockLocation.objects.create(department=rest, name="Kitchen", kind="kitchen")

        units = {c: Unit.objects.get_or_create(code=c, defaults={"name": n, "dimension": d})[0] for c, n, d in UNITS}
        vat = TaxRate.objects.create(organization=org, name="VAT 16%", code="B", rate=Decimal("16"))
        price_list = PriceList.objects.create(branch=branch, name="Standard", is_default=True)

        def cat(name, kind, sort):
            return ProductCategory.objects.create(organization=org, name=name, department_kind=kind, sort=sort)

        cats = {n: cat(n, "bar", i) for i, n in enumerate(["Beers", "Spirits", "Wines", "Soft drinks", "Water"])}
        cats |= {n: cat(n, "restaurant", 10 + i) for i, n in enumerate(["Meals", "Snacks"])}
        cats["Ingredients"] = cat("Ingredients", "restaurant", 99)

        def product(sku, name, category, base, kind="stock_item", location=counter, packs=(), servings=(), cost=0,
                    opening=0, min_stock=0):
            p = Product.objects.create(organization=org, category=cats[category], sku=sku, name=name, kind=kind,
                                       base_unit=units[base], tax_rate=vat if kind != "ingredient" else None,
                                       min_stock=Decimal(min_stock))
            for unit, qty in packs:
                ProductPackaging.objects.create(product=p, unit=units[unit], qty_in_base=Decimal(qty))
            for i, (sname, qty, price) in enumerate(servings):
                s = ProductServing.objects.create(product=p, name=sname, qty_in_base=Decimal(qty), is_default=i == 0,
                                                  sort=i)
                PriceListItem.objects.create(price_list=price_list, serving=s, price=Decimal(price))
            BranchProduct.objects.create(branch=branch, product=p, sale_location=location, avg_cost=Decimal(cost))
            if opening:
                post_movements([MovementSpec(location, p, MovementType.OPENING_BALANCE, Decimal(opening),
                                             unit_cost=Decimal(cost))],
                               branch=branch, business_day=branch.business_day_for(), occurred_at=timezone.now(),
                               source_type="seed", source_id="demo")
            return p

        product("BR-TUS500", "Tusker Lager 500ml", "Beers", "btl", packs=[("crate", 25)],
                servings=[("Bottle", 1, 350)], cost=230, opening=250, min_stock=50)
        product("BR-GUI500", "Guinness 500ml", "Beers", "btl", packs=[("crate", 24)],
                servings=[("Bottle", 1, 400)], cost=270, opening=60, min_stock=48)
        product("BR-WC500", "White Cap 500ml", "Beers", "btl", packs=[("crate", 25)],
                servings=[("Bottle", 1, 350)], cost=235, opening=30, min_stock=50)
        product("BR-PIL500", "Pilsner 500ml", "Beers", "btl", packs=[("crate", 25)],
                servings=[("Bottle", 1, 330)], cost=215, opening=0, min_stock=25)
        product("SP-GIL750", "Gilbey's Gin 750ml", "Spirits", "ml", packs=[("btl", 750)],
                servings=[("Single tot (30ml)", 30, 150), ("Double (60ml)", 60, 300), ("Bottle", 750, 2800)],
                cost="1.6", opening=5250, min_stock=1500)
        product("SP-KC750", "Kenya Cane 750ml", "Spirits", "ml", packs=[("btl", 750)],
                servings=[("Single tot (30ml)", 30, 120), ("Bottle", 750, 1500)], cost="1.2", opening=3000,
                min_stock=1500)
        product("WN-4TH750", "Fourth Street Red 750ml", "Wines", "ml", packs=[("btl", 750)],
                servings=[("Glass (150ml)", 150, 300), ("Bottle", 750, 1400)], cost="1.0", opening=4500)
        product("SD-COK300", "Coca-Cola 300ml", "Soft drinks", "btl", packs=[("crate", 24)],
                servings=[("Bottle", 1, 80)], cost=40, opening=96, min_stock=24)
        product("WT-DAS500", "Dasani 500ml", "Water", "btl", packs=[("carton", 24)],
                servings=[("Bottle", 1, 70)], cost=35, opening=48, min_stock=24)

        beef = product("IN-BEEF", "Beef", "Ingredients", "g", kind="ingredient", location=kitchen,
                       packs=[("kg", 1000)], cost="0.65", opening=12000, min_stock=5000)
        rice = product("IN-RICE", "Rice", "Ingredients", "g", kind="ingredient", location=kitchen,
                       packs=[("kg", 1000)], cost="0.18", opening=20000, min_stock=5000)
        oil = product("IN-OIL", "Cooking oil", "Ingredients", "ml", kind="ingredient", location=kitchen,
                      packs=[("l", 1000)], cost="0.30", opening=10000, min_stock=2000)
        spice = product("IN-SPICE", "Spices (mixed)", "Ingredients", "g", kind="ingredient", location=kitchen,
                        packs=[("kg", 1000)], cost="0.80", opening=2000, min_stock=500)
        potato = product("IN-POTATO", "Potatoes", "Ingredients", "g", kind="ingredient", location=kitchen,
                         packs=[("kg", 1000)], cost="0.10", opening=30000, min_stock=10000)

        def meal(sku, name, category, price, ingredients):
            p = product(sku, name, category, "plate", kind="menu_item", location=kitchen,
                        servings=[("Plate", 1, price)])
            recipe = Recipe.objects.create(product=p)
            v = RecipeVersion.objects.create(recipe=recipe, version_no=1)
            for ing, qty in ingredients:
                RecipeIngredient.objects.create(version=v, ingredient=ing, qty_in_base=Decimal(qty))
            v.activate()

        meal("ML-BEEF", "Beef plate", "Meals", 600, [(beef, 250), (rice, 150), (oil, 20), (spice, 10)])
        meal("SN-CHIPS", "Chips masala", "Snacks", 250, [(potato, 300), (oil, 40), (spice, 5)])

        roles = {r.name: r for r in Role.objects.filter(organization=org)}

        def user(username, name, role, pin, password=None, superuser=False):
            u = User(username=username, full_name=name, organization=org, is_superuser=superuser, is_staff=superuser)
            u.set_password(password) if password else u.set_unusable_password()
            u.set_pin(pin)
            u.save()
            UserBranchRole.objects.create(user=u, branch=branch, role=roles[role])
            return u

        user("admin", "System Admin", "Super Administrator", "9999", password="taifa-admin-123", superuser=True)
        user("grace", "Grace M. (Manager)", "Business Manager", "1234", password="taifa-manager-123")
        user("jane", "Jane W. (Cashier)", "Cashier", "1111")
        user("peter", "Peter K. (Bar)", "Bar Attendant", "2222")
        user("sam", "Sam O. (Store)", "Storekeeper", "3333", password="taifa-store-123")

        device = Device.objects.create(branch=branch, code="P01", name="Bar POS 1", default_location=counter)
        code = issue_registration_code(device, hours=24 * 30)
        self.stdout.write(self.style.SUCCESS(
            "\nDemo data created.\n"
            "  Back-office /admin:  admin / taifa-admin-123   (manager: grace / taifa-manager-123)\n"
            "  POS PINs:            Jane 1111 (cashier) · Peter 2222 (bar) · Grace 1234 (manager) · Sam 3333\n"
            f"  Device registration code for 'Bar POS 1': {code}\n"
            "  (Demo credentials — change them before real use.)"))
