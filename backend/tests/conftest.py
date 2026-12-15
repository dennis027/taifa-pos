import hashlib
from decimal import Decimal

import pytest
from django.core.signing import dumps as signed_dumps
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import Role, RolePermission, User, UserBranchRole
from apps.catalog.models import (
    BranchProduct, PriceList, PriceListItem, Product, ProductCategory, ProductPackaging, ProductServing, Recipe,
    RecipeIngredient, RecipeVersion, TaxRate, Unit,
)
from apps.core.devices import issue_registration_code, register_device
from apps.core.ids import uuid7
from apps.core.management.commands.taifa_seed import seed_permissions, seed_roles
from apps.core.models import Branch, Department, Device, Organization, StockLocation
from apps.inventory.models import MovementType
from apps.inventory.services import MovementSpec, post_movements
from apps.sales.services import Ctx


class World:
    pass


@pytest.fixture
def world(db):
    w = World()
    seed_permissions()
    w.org = Organization.objects.create(name="Test Org")
    seed_roles(w.org)
    w.branch = Branch.objects.create(organization=w.org, code="TA", name="Club A")
    w.bar = Department.objects.create(branch=w.branch, kind="bar", name="Bar")
    w.rest = Department.objects.create(branch=w.branch, kind="restaurant", name="Restaurant")
    w.counter = StockLocation.objects.create(department=w.bar, name="Bar Counter 1")
    w.kitchen = StockLocation.objects.create(department=w.rest, name="Kitchen", kind="kitchen")
    u = {c: Unit.objects.create(code=c, name=c, dimension=d) for c, d in
         [("btl", "count"), ("crate", "count"), ("ml", "volume"), ("g", "mass"), ("plate", "count")]}
    w.units = u
    vat = TaxRate.objects.create(organization=w.org, name="VAT", code="B", rate=Decimal("16"))
    w.price_list = PriceList.objects.create(branch=w.branch)
    cat = ProductCategory.objects.create(organization=w.org, name="Beers")

    def product(name, base, kind="stock_item", location=None, servings=(), cost="0", packs=()):
        p = Product.objects.create(organization=w.org, category=cat, sku=name[:10], name=name, kind=kind,
                                   base_unit=u[base], tax_rate=vat)
        for unit, q in packs:
            ProductPackaging.objects.create(product=p, unit=u[unit], qty_in_base=Decimal(q))
        out = []
        for i, (sn, q, price) in enumerate(servings):
            s = ProductServing.objects.create(product=p, name=sn, qty_in_base=Decimal(q), is_default=i == 0)
            PriceListItem.objects.create(price_list=w.price_list, serving=s, price=Decimal(price))
            out.append(s)
        BranchProduct.objects.create(branch=w.branch, product=p, sale_location=location or w.counter,
                                     avg_cost=Decimal(cost))
        return p, out

    w.tusker, (w.tusker_btl,) = product("Tusker", "btl", servings=[("Bottle", 1, "350")], cost="230",
                                        packs=[("crate", 24)])
    w.gin, (w.gin_single, w.gin_double) = product("Gin", "ml", servings=[("Single", 30, "150"), ("Double", 60, "300")],
                                                  cost="1.6", packs=[("btl", 750)])
    w.beef, _ = product("Beef", "g", kind="ingredient", location=w.kitchen, cost="0.65")
    w.rice, _ = product("Rice", "g", kind="ingredient", location=w.kitchen, cost="0.2")
    w.plate, (w.plate_s,) = product("Beef plate", "plate", kind="menu_item", location=w.kitchen,
                                    servings=[("Plate", 1, "600")])
    recipe = Recipe.objects.create(product=w.plate)
    v = RecipeVersion.objects.create(recipe=recipe, version_no=1)
    RecipeIngredient.objects.create(version=v, ingredient=w.beef, qty_in_base=250)
    RecipeIngredient.objects.create(version=v, ingredient=w.rice, qty_in_base=150)
    v.activate()
    w.recipe_v1 = v

    roles = {r.name: r for r in Role.objects.filter(organization=w.org)}

    def user(name, role, pin):
        usr = User.objects.create(username=name, full_name=name.title(), organization=w.org)
        usr.set_pin(pin)
        usr.set_password(f"{name}-password-1")
        usr.save()
        UserBranchRole.objects.create(user=usr, branch=w.branch, role=roles[role])
        return usr

    w.cashier = user("jane", "Waiter", "1111")
    w.manager = user("grace", "Administrator", "1234")
    w.storekeeper = user("sam", "Storekeeper", "3333")
    w.device = Device.objects.create(branch=w.branch, code="P01", name="POS 1", default_location=w.counter)
    code = issue_registration_code(w.device)
    w.device, w.device_token = register_device(code)
    w.device.refresh_from_db()
    w.seq = 0
    return w


def stock(w, location, product, qty, cost=None):
    post_movements([MovementSpec(location, product, MovementType.OPENING_BALANCE, Decimal(qty),
                                 unit_cost=Decimal(cost) if cost else None)],
                   branch=w.branch, business_day=w.branch.business_day_for(), occurred_at=timezone.now(),
                   source_type="test", source_id="t")


def ctx(w, user=None, **kw):
    return Ctx(branch=w.branch, actor=user or w.cashier, device=w.device, **kw)


def event(w, type_, payload, user=None, occurred_at=None):
    w.seq += 1
    actor = user or w.cashier
    return {"event_id": str(uuid7()), "device_seq": w.seq, "type": type_,
            "occurred_at": (occurred_at or timezone.now()).isoformat(),
            "actor_user_id": str(actor.pk),
            "actor_token": signed_dumps({"user_id": str(actor.pk), "device_id": str(w.device.pk),
                          "pin_stamp": hashlib.sha256(actor.pin_hash.encode()).hexdigest()[:12]},
                         salt="taifa.offline-event"),
            "payload": payload}


@pytest.fixture
def device_client(world):
    c = APIClient()
    c.credentials(HTTP_X_DEVICE_TOKEN=world.device_token)
    return c
