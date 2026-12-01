from datetime import timedelta
from decimal import Decimal

from django.utils import timezone

from apps.core.ids import uuid7
from apps.inventory.models import InventoryBalance
from apps.sales.models import Order
from apps.sync.models import SyncAlert, SyncInboundEvent

from .conftest import event, stock


def push(client, events, **extra):
    r = client.post("/api/sync/push/", {"events": events, **extra}, format="json")
    assert r.status_code == 200, r.content
    return r.json()["results"]


def sale_events(w, qty=2, price="350.00"):
    order_id, shift_id = str(uuid7()), str(uuid7())
    return order_id, [
        event(w, "shift.opened", {"shift_id": shift_id, "number": "TA-P01-S1", "opening_float": "5000"}),
        event(w, "order.opened", {"order_id": order_id, "number": f"TA-P01-{w.seq:06d}", "short_no": 1,
                                  "shift_id": shift_id}),
        event(w, "order.line_added", {"order_id": order_id, "line_id": str(uuid7()),
                                      "serving_id": str(w.tusker_btl.pk), "qty": str(qty), "unit_price": price,
                                      "price_list_version": w.price_list.version}),
        event(w, "order.payment_added", {"order_id": order_id, "payment_id": str(uuid7()), "method": "cash",
                                         "amount": str(Decimal(price) * qty), "tendered": "1000",
                                         "shift_id": shift_id}),
    ]


def test_requires_device_token(client, db):
    assert client.post("/api/sync/push/", {"events": []}, content_type="application/json").status_code in (401, 403)


def test_push_applies_sale_and_is_idempotent(world, device_client):
    w = world
    stock(w, w.counter, w.tusker, 24)
    order_id, events = sale_events(w)
    results = push(device_client, events)
    assert [r["status"] for r in results] == ["accepted"] * 4
    # Retry the whole batch (e.g. response lost on a flaky network): nothing is applied twice.
    again = push(device_client, events)
    assert [r["status"] for r in again] == ["duplicate"] * 4
    assert InventoryBalance.objects.get(product=w.tusker).qty_on_hand == 22
    order = Order.objects.get(pk=order_id)
    assert order.status == "paid" and order.total == Decimal("700.00")
    assert SyncInboundEvent.objects.count() == 4


def test_event_for_unknown_order_is_deferred_then_applied(world, device_client):
    w = world
    order_id, events = sale_events(w)
    shift, opened, line, pay = events
    r = push(device_client, [line])
    assert r[0]["status"] == "retry"
    push(device_client, [shift, opened])
    assert push(device_client, [line, pay])[0]["status"] in ("accepted", "accepted_with_alert")
    assert Order.objects.get(pk=order_id).status == "paid"


def test_bad_event_rejected_and_alerted(world, device_client):
    w = world
    r = push(device_client, [event(w, "order.line_added", {"order_id": None})])
    assert r[0]["status"] == "rejected"
    assert SyncAlert.objects.filter(kind="rejected_event").exists()
    r = push(device_client, [event(w, "no.such.type", {})])
    assert r[0]["status"] == "rejected"


def test_offline_sale_with_stale_price_and_negative_stock_is_kept_with_alerts(world, device_client):
    w = world
    # Price changed at HQ after the device last pulled (v1 -> v2).
    item = w.price_list.items.get(serving=w.tusker_btl)
    item.price = Decimal("380")
    item.save()
    order_id, events = sale_events(w, qty=3, price="350.00")
    events[2]["payload"]["price_list_version"] = 1
    results = push(device_client, events)
    assert results[2]["status"] == "accepted_with_alert"
    kinds = {a["kind"] for a in results[2]["alerts"]}
    assert {"stale_price", "negative_stock"} <= kinds
    assert InventoryBalance.objects.get(product=w.tusker).qty_on_hand == -3  # sale happened; kept


def test_two_devices_pay_same_order_offline_raises_overpaid(world, device_client):
    w = world
    order_id, events = sale_events(w, qty=1)
    push(device_client, events)
    extra = event(w, "order.payment_added", {"order_id": order_id, "payment_id": str(uuid7()), "method": "cash",
                                             "amount": "350"})
    r = push(device_client, [extra])
    assert r[0]["status"] == "accepted_with_alert"
    assert SyncAlert.objects.filter(kind="overpaid_order").exists()


def test_sequence_gap_and_clock_skew_alerts(world, device_client):
    w = world
    _, events = sale_events(w)
    w.seq += 5
    late = event(w, "order.updated", {"order_id": events[1]["payload"]["order_id"], "note": "x"})
    push(device_client, events[:2] + [late], sent_at=(timezone.now() + timedelta(hours=1)).isoformat())
    kinds = set(SyncAlert.objects.values_list("kind", flat=True))
    assert {"sequence_gap", "clock_skew"} <= kinds


def test_offline_manager_approval_is_verified_server_side(world, device_client):
    w = world
    order_id, events = sale_events(w, qty=1)
    push(device_client, events)
    approval_id = str(uuid7())
    # A waiter (not an administrator) "approves" — must be flagged.
    bad = event(w, "approval.granted", {"approval_id": approval_id, "permission_code": "sales.void_line",
                                        "approved_by": str(w.cashier.pk), "reason": "test"})
    r = push(device_client, [bad])
    assert r[0]["status"] == "accepted_with_alert"
    assert SyncAlert.objects.filter(kind="unauthorized_approval").exists()


def test_pull_returns_catalog_users_stock_and_orders(world, device_client):
    w = world
    stock(w, w.counter, w.tusker, 24)
    order_id, events = sale_events(w)
    push(device_client, events)
    data = device_client.get("/api/sync/pull/").json()
    assert data["branch"]["code"] == "TA"
    names = {p["name"] for p in data["products"]}
    assert {"Tusker", "Gin", "Beef plate"} <= names
    plate = next(p for p in data["products"] if p["name"] == "Beef plate")
    assert len(plate["recipe"]["ingredients"]) == 2
    users = {u["username"]: u for u in data["users"]}
    assert "pos.access" in users["jane"]["permissions"]
    assert "pin_hash" not in users["jane"]
    assert any(o["id"] == order_id for o in data["orders"])
    # The pull window overlaps by 5s for safety, so ask from a point after this test's writes.
    since = (timezone.now() + timedelta(seconds=10)).isoformat()
    inc = device_client.get("/api/sync/pull/", {"since": since}).json()
    assert inc["catalog_changed"] is False and "products" not in inc


def test_pin_login_and_lockout(world, device_client):
    w = world
    r = device_client.post("/api/auth/pin-login/", {"user_id": str(w.cashier.pk), "pin": "1111"}, format="json")
    assert r.status_code == 200 and r.json()["access"]
    for _ in range(5):
        device_client.post("/api/auth/pin-login/", {"user_id": str(w.cashier.pk), "pin": "0000"}, format="json")
    r = device_client.post("/api/auth/pin-login/", {"user_id": str(w.cashier.pk), "pin": "1111"}, format="json")
    assert r.status_code in (401, 403) and "locked" in r.json()["detail"].lower()


def test_count_api_hides_expected_from_counter(world):
    from rest_framework.test import APIClient
    w = world
    stock(w, w.counter, w.tusker, 50)
    c = APIClient()
    c.credentials(HTTP_X_DEVICE_TOKEN=w.device_token)
    c.force_authenticate(w.storekeeper)
    s = c.post("/api/inventory/sessions/", {"location_id": str(w.counter.pk), "kind": "closing"}, format="json").json()
    r = c.post(f"/api/inventory/sessions/{s['id']}/submit/",
               {"counts": [{"product_id": str(w.tusker.pk), "counted_qty": "48"}]}, format="json").json()
    assert "expected" not in r["lines"][0]
    c.force_authenticate(w.manager)
    r = c.get(f"/api/inventory/sessions/{s['id']}/").json()
    assert r["lines"][0]["expected"] == "50.0000" and r["lines"][0]["variance"] == "-2.0000"
    r = c.post(f"/api/inventory/sessions/{s['id']}/review/", {"approve": True}, format="json")
    assert r.status_code == 200 and r.json()["status"] == "approved"


def test_reports_sales_summary(world, device_client):
    from rest_framework.test import APIClient
    w = world
    stock(w, w.counter, w.tusker, 24)
    push(device_client, sale_events(w)[1])
    c = APIClient()
    c.credentials(HTTP_X_DEVICE_TOKEN=w.device_token)
    c.force_authenticate(w.manager)
    r = c.get("/api/reports/sales/").json()
    assert r["revenue"] == "700.00" and r["orders"] == 1
    assert r["by_payment_method"][0]["method"] == "cash"
    c.force_authenticate(w.cashier)
    assert c.get("/api/reports/sales/").status_code == 403


def test_analytics_period_comparison_and_breakdowns(world, device_client):
    from datetime import timedelta

    from rest_framework.test import APIClient
    w = world
    stock(w, w.counter, w.tusker, 48)
    push(device_client, sale_events(w)[1])  # 2 × Tusker @350, cash
    c = APIClient()
    c.credentials(HTTP_X_DEVICE_TOKEN=w.device_token)
    c.force_authenticate(w.manager)
    today = w.branch.business_day_for()
    r = c.get("/api/reports/analytics/", {"from": (today - timedelta(days=6)).isoformat(), "to": today.isoformat()}).json()
    assert r["days"] == 7 and len(r["daily"]) == 7 and len(r["hourly"]) == 24
    assert r["kpis"]["revenue"]["value"] == "700.00" and r["kpis"]["revenue"]["change_pct"] is None
    assert r["kpis"]["orders"]["value"] == 1 and r["kpis"]["avg_ticket"]["value"] == "700.00"
    assert r["daily"][-1]["revenue"] == "700.00"
    assert sum(float(h["revenue"]) for h in r["hourly"]) == 700
    assert r["payment_mix"] == [{"method": "cash", "amount": "700.00", "count": 1}]
    assert r["top_products"][0]["name"] == "Tusker" and r["top_products"][0]["qty"] == "2"
    assert r["staff"][0]["orders"] == 1
    assert r["previous"]["to"] == (today - timedelta(days=7)).isoformat()
    c.force_authenticate(w.cashier)
    assert c.get("/api/reports/analytics/").status_code == 403
