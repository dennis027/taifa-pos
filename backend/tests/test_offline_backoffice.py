"""Back-office changes made on a device while offline arrive as sync events."""
from decimal import Decimal
from datetime import timedelta

from django.utils import timezone

from apps.accounts.models import User
from apps.catalog.models import Product, ProductCategory
from apps.core.ids import uuid7
from apps.inventory.models import InventoryBalance, StockSession
from apps.sync.models import SyncInboundEvent

from .conftest import event, stock
from .test_sync import push


def new_item(w, **extra):
    pid, sid = str(uuid7()), str(uuid7())
    payload = {
        "product_id": pid, "name": "Heineken 330ml", "kind": "stock_item", "base_unit": "btl",
        "location_id": str(w.counter.pk), "category_id": str(ProductCategory.objects.filter(organization=w.org).first().pk),
        "pack_unit": "crate", "pack_size": "24", "min_stock": "24", "cost_per_base": "150", "opening_qty": "48",
        "servings": [{"id": sid, "name": "Bottle", "qty": "1", "price": "300"}], **extra,
    }
    return pid, sid, payload


def test_item_created_offline_keeps_device_ids(world, device_client):
    w = world
    pid, sid, payload = new_item(w)
    [r] = push(device_client, [event(w, "catalog.item_created", payload, user=w.manager)])
    assert r["status"] == "accepted", r
    product = Product.objects.get(pk=pid)
    assert product.name == "Heineken 330ml"
    assert str(product.servings.get().pk) == sid
    assert InventoryBalance.objects.get(product=product, location=w.counter).qty_on_hand == 48


def test_item_created_needs_catalog_permission(world, device_client):
    w = world
    pid, _, payload = new_item(w)
    [r] = push(device_client, [event(w, "catalog.item_created", payload, user=w.cashier)])
    assert r["status"] == "rejected" and "catalog.manage" in r["reason"]
    assert not Product.objects.filter(pk=pid).exists()


def test_duplicate_item_name_is_rejected_not_retried(world, device_client):
    w = world
    _, _, payload = new_item(w, name=w.tusker.name)
    [r] = push(device_client, [event(w, "catalog.item_created", payload, user=w.manager)])
    assert r["status"] == "rejected" and "already exists" in r["reason"]


def test_stock_level_set_remove_and_restore(world, device_client):
    w = world
    stock(w, w.counter, w.tusker, 10)
    results = push(device_client, [
        event(w, "stock.level_set", {"product_id": str(w.tusker.pk), "location_id": str(w.counter.pk), "quantity": "7",
                                     "reason": "Counted it"}, user=w.manager),
    ])
    assert results[0]["status"] == "accepted"
    assert InventoryBalance.objects.get(product=w.tusker, location=w.counter).qty_on_hand == 7

    results = push(device_client, [
        event(w, "catalog.item_removed", {"product_id": str(w.tusker.pk), "reason": "Not selling it"}, user=w.manager),
        event(w, "catalog.item_restored", {"product_id": str(w.tusker.pk)}, user=w.manager),
    ])
    assert [r["status"] for r in results] == ["accepted", "accepted"]
    w.tusker.refresh_from_db()
    assert w.tusker.is_active


def test_staff_added_offline_can_log_in_and_pin_is_not_stored(world, device_client):
    w = world
    uid = str(uuid7())
    [r] = push(device_client, [event(w, "staff.added", {"user_id": uid, "name": "Mary W.", "role": "Waiter", "pin": "4321"},
                                     user=w.manager)])
    assert r["status"] == "accepted", r
    mary = User.objects.get(pk=uid)
    assert mary.check_pin("4321")
    stored = SyncInboundEvent.objects.get(type="staff.added").payload
    assert "pin" not in stored and stored["pin_changed"] is True

    [r] = push(device_client, [event(w, "staff.updated", {"user_id": uid, "pin": "9876", "role": "Storekeeper"}, user=w.manager)])
    assert r["status"] == "accepted", r
    mary.refresh_from_db()
    assert mary.check_pin("9876")
    assert "pin" not in SyncInboundEvent.objects.get(type="staff.updated").payload


def test_staff_changes_need_admin_and_rejected_pin_is_not_stored(world, device_client):
    w = world
    [r] = push(device_client, [event(w, "staff.added", {"user_id": str(uuid7()), "name": "Eve", "role": "Administrator",
                                                        "pin": "1234"}, user=w.cashier)])
    assert r["status"] == "rejected" and "admin.users" in r["reason"]
    assert "pin" not in SyncInboundEvent.objects.get(type="staff.added").payload


def test_stocktake_counted_offline(world, device_client):
    w = world
    stock(w, w.counter, w.tusker, 24)
    sid = str(uuid7())
    [r] = push(device_client, [event(w, "stocktake.submitted", {
        "session_id": sid, "location_id": str(w.counter.pk), "kind": "spot",
        "counts": [{"product_id": str(w.tusker.pk), "counted_qty": "22", "breakdown": {"base": "22"}}],
    }, user=w.storekeeper)])
    assert r["status"] == "accepted", r
    session = StockSession.objects.get(pk=sid)
    assert session.status == "submitted"
    line = session.lines.get()
    assert line.expected_qty == Decimal("24") and line.variance_qty == Decimal("-2")


def test_offline_stocktake_uses_original_cutoff_not_submission_time(world, device_client):
    from apps.inventory.models import MovementType
    from apps.inventory.services import MovementSpec, post_movements

    w = world
    started_at = timezone.now() - timedelta(minutes=10)
    post_movements([MovementSpec(w.counter, w.tusker, MovementType.OPENING_BALANCE, Decimal("24"), unit_cost=0)],
                   branch=w.branch, business_day=w.branch.business_day_for(started_at - timedelta(minutes=1)),
                   occurred_at=started_at - timedelta(minutes=1), source_type="test", source_id="count-opening")
    post_movements([MovementSpec(w.counter, w.tusker, MovementType.SALE, Decimal("-5"))],
                   branch=w.branch, business_day=w.branch.business_day_for(started_at + timedelta(minutes=2)),
                   occurred_at=started_at + timedelta(minutes=2), source_type="test", source_id="count-sale")
    sid = str(uuid7())
    [result] = push(device_client, [event(w, "stocktake.submitted", {
        "session_id": sid, "location_id": str(w.counter.pk), "kind": "spot", "cutoff_at": started_at.isoformat(),
        "counts": [{"product_id": str(w.tusker.pk), "counted_qty": "24"}],
    }, user=w.storekeeper)])
    assert result["status"] == "accepted", result
    session = StockSession.objects.get(pk=sid)
    assert session.cutoff_at == started_at
    line = session.lines.get()
    assert line.expected_qty == Decimal("24") and line.variance_qty == Decimal("0")


def test_pull_sends_role_permissions(world, device_client):
    r = device_client.get("/api/sync/pull/")
    roles = r.json()["role_permissions"]
    assert "pos.access" in roles["Waiter"] and "admin.users" in roles["Administrator"]


def test_shift_reviewed_offline(world, device_client):
    from apps.cash.models import CashierShift

    w = world
    shift_id = str(uuid7())
    results = push(device_client, [
        event(w, "shift.opened", {"shift_id": shift_id, "number": "TA-P01-S9", "opening_float": "1000"}, user=w.cashier),
        event(w, "shift.closed", {"shift_id": shift_id, "counted_cash": "1000"}, user=w.cashier),
        event(w, "shift.reviewed", {"shift_id": shift_id, "approve": False, "note": "Recount"}, user=w.cashier),
        event(w, "shift.reviewed", {"shift_id": shift_id, "approve": True, "note": "OK"}, user=w.manager),
    ])
    assert [r["status"] for r in results] == ["accepted", "accepted", "rejected", "accepted"], results
    assert CashierShift.objects.get(pk=shift_id).status == "approved"


def test_count_started_online_submitted_offline(world, device_client):
    from apps.inventory import services as inv

    w = world
    stock(w, w.counter, w.tusker, 24)
    session = inv.start_session(location=w.counter, kind="spot", counted_by=w.storekeeper)
    original_cutoff = session.cutoff_at
    counts = [{"product_id": str(w.tusker.pk), "counted_qty": "23"}]
    payload = {"session_id": str(session.pk), "location_id": str(w.counter.pk), "kind": "spot", "counts": counts}
    [r] = push(device_client, [event(w, "stocktake.submitted", payload, user=w.storekeeper)])
    assert r["status"] == "accepted", r
    session.refresh_from_db()
    assert session.status == "submitted" and session.cutoff_at == original_cutoff
    assert session.lines.get().counted_qty == 23
    assert StockSession.objects.count() == 1
