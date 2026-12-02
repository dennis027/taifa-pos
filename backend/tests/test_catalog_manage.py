from decimal import Decimal

import pytest
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.catalog.models import Product
from apps.inventory.models import InventoryBalance, StockMovement


@pytest.fixture
def admin_client(world):
    c = APIClient()
    c.credentials(HTTP_X_DEVICE_TOKEN=world.device_token)
    c.force_authenticate(world.manager)  # Administrator role
    return c


def new_item(world, client, **extra):
    body = {"name": "Heineken 330ml", "kind": "stock_item", "base_unit": "btl", "location_id": str(world.counter.pk),
            "new_category": "Imported beers", "pack_unit": "crate", "pack_size": "24", "min_stock": "24",
            "cost_per_base": "180", "opening_qty": "48", "servings": [{"name": "Bottle", "qty": "1", "price": "300"}]}
    body.update(extra)
    return client.post("/api/catalog/products/", body, format="json")


def test_add_stock_item_with_opening_stock(world, admin_client):
    r = new_item(world, admin_client)
    assert r.status_code == 201, r.content
    p = Product.objects.get(pk=r.json()["id"])
    assert p.sku == "HEINEKEN-330ML" and p.packagings.get().qty_in_base == 24
    assert InventoryBalance.objects.get(product=p, location=world.counter).qty_on_hand == 48
    assert StockMovement.objects.get(product=p).movement_type == "opening_balance"
    # It reaches devices through the pull feed with its price.
    from rest_framework.test import APIClient
    dev = APIClient(); dev.credentials(HTTP_X_DEVICE_TOKEN=world.device_token)
    item = next(x for x in dev.get("/api/sync/pull/").json()["products"] if x["id"] == str(p.pk))
    assert item["servings"][0]["price"] == "300.00"
    assert new_item(world, admin_client).status_code == 400  # duplicate active name


def test_waiter_and_storekeeper_cannot_manage_items(world):
    for user in (world.cashier, world.storekeeper):
        c = APIClient(); c.credentials(HTTP_X_DEVICE_TOKEN=world.device_token); c.force_authenticate(user)
        assert new_item(world, c).status_code == 403


def test_unused_item_is_deleted_used_item_is_archived(world, admin_client):
    unused = new_item(world, admin_client, name="Mistake item", opening_qty="0").json()["id"]
    dev = APIClient(); dev.credentials(HTTP_X_DEVICE_TOKEN=world.device_token)
    since = dev.get("/api/sync/pull/").json()["server_time"]
    r = admin_client.delete(f"/api/catalog/products/{unused}/", {"reason": "typo"}, format="json")
    assert r.json() == {"result": "deleted"} and not Product.objects.filter(pk=unused).exists()
    inc = dev.get("/api/sync/pull/", {"since": since}).json()  # devices learn about the deletion
    assert inc["catalog_changed"] and unused not in {p["id"] for p in inc["products"]}

    used = new_item(world, admin_client).json()["id"]  # has opening stock = history
    r = admin_client.delete(f"/api/catalog/products/{used}/", {"reason": "discontinued"}, format="json")
    assert r.json() == {"result": "archived"}
    p = Product.objects.get(pk=used)
    assert not p.is_active and not p.servings.filter(is_active=True).exists()
    assert InventoryBalance.objects.get(product=p).qty_on_hand == 0  # remaining 48 written off
    assert StockMovement.objects.filter(product=p, movement_type="adjustment", qty=Decimal(-48)).exists()
    assert AuditLog.objects.filter(action="product.archived", entity_id=used, reason="discontinued").exists()
    r = admin_client.post(f"/api/catalog/products/{used}/restore/")
    assert r.status_code == 200 and Product.objects.get(pk=used).is_active


def test_reason_required_and_recipe_ingredient_protected(world, admin_client):
    assert admin_client.delete(f"/api/catalog/products/{world.beef.pk}/", {"reason": ""}, format="json").status_code == 400
    r = admin_client.delete(f"/api/catalog/products/{world.beef.pk}/", {"reason": "x"}, format="json")
    assert r.status_code == 400 and "recipes" in r.json()["detail"]


def test_set_stock_level_posts_audited_adjustment(world, admin_client):
    pid = new_item(world, admin_client).json()["id"]
    r = admin_client.post(f"/api/catalog/products/{pid}/stock-level/",
                          {"location_id": str(world.counter.pk), "quantity": "40", "reason": "Recount after delivery"}, format="json")
    assert r.json() == {"change": "-8.0000"}
    assert InventoryBalance.objects.get(product_id=pid).qty_on_hand == 40
    assert AuditLog.objects.filter(action="stock.adjusted", entity_id=pid).exists()
    assert admin_client.post(f"/api/catalog/products/{pid}/stock-level/",
                             {"location_id": str(world.counter.pk), "quantity": "40"}, format="json").status_code == 400


def test_simplify_locations_merges_into_one_bar(world):
    from apps.core.models import StockLocation
    from apps.core.seeding import simplify_locations
    from apps.inventory.models import MovementType
    from apps.inventory.services import MovementSpec, post_movements
    from django.utils import timezone

    store = StockLocation.objects.create(department=world.bar, name="Main Store", kind="store", allows_sales=False)
    post_movements([MovementSpec(store, world.tusker, MovementType.OPENING_BALANCE, Decimal("48")),
                    MovementSpec(world.counter, world.tusker, MovementType.OPENING_BALANCE, Decimal("10"))],
                   branch=world.branch, business_day=world.branch.business_day_for(), occurred_at=timezone.now(),
                   source_type="test", source_id="t")
    lines = simplify_locations(world.branch)
    assert any("merged" in l for l in lines)
    active = {l.name: l for l in StockLocation.objects.filter(branch=world.branch, is_active=True)}
    assert set(active) == {"Bar", "Restaurant"}
    assert active["Bar"].pk == world.counter.pk
    assert InventoryBalance.objects.get(location=world.counter, product=world.tusker).qty_on_hand == 58
    assert InventoryBalance.objects.get(location=store, product=world.tusker).qty_on_hand == 0
    assert StockMovement.objects.filter(location=store, movement_type="transfer_out").count() == 1
    assert simplify_locations(world.branch) == []  # idempotent
