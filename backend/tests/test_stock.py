from datetime import datetime, time
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from apps.audit.models import ImmutableError
from apps.core.ids import uuid7
from apps.core.models import business_day_for
from apps.inventory import services as inv
from apps.inventory.models import InventoryBalance, MovementType, StockMovement
from apps.sales import services as sales
from apps.sales.models import OrderLine

from .conftest import ctx, stock


def bal(location, product):
    return InventoryBalance.objects.get(location=location, product=product).qty_on_hand


def test_crate_example_from_brief(world):
    """10 crates opening + 5 crates received - 48 bottles sold = 312 bottles = 13 crates (not 7)."""
    w = world
    crate = w.tusker.packagings.get(unit__code="crate")
    stock(w, w.counter, w.tusker, 10 * 24, cost="230")
    inv.post_grn(grn_id=uuid7(), branch=w.branch, location=w.counter, number="GRN-1", received_by=w.storekeeper,
                 lines=[{"product": w.tusker, "packaging": crate, "qty": 5, "unit_cost": 24 * 250}])
    c = ctx(w)
    order = sales.open_order(c, order_id=uuid7(), number="TA-P01-000001")
    sales.add_line(c, order, line_id=uuid7(), serving=w.tusker_btl, qty=48)
    assert bal(w.counter, w.tusker) == 312
    assert inv.describe_qty(w.tusker, Decimal(312)) == "13 crate"
    # WAC: (240*230 + 120*250) / 360 = 236.6667
    assert w.tusker.branch_settings.get().avg_cost == Decimal("236.6667")


def test_spirit_tots_deduct_ml(world):
    w = world
    stock(w, w.counter, w.gin, 5250)
    c = ctx(w)
    order = sales.open_order(c, order_id=uuid7(), number="N1")
    sales.add_line(c, order, line_id=uuid7(), serving=w.gin_single, qty=11)  # 330 ml
    sales.add_line(c, order, line_id=uuid7(), serving=w.gin_double, qty=1)  # 60 ml
    assert bal(w.counter, w.gin) == 4860
    assert inv.describe_qty(w.gin, Decimal(4830)) == "6 btl + 330 ml"
    # 750 / 30 = 25 theoretical servings per bottle
    assert w.gin.packagings.get().qty_in_base / w.gin_single.qty_in_base == 25


def test_recipe_deducts_ingredients_and_costs_line(world):
    w = world
    stock(w, w.kitchen, w.beef, 12000)
    stock(w, w.kitchen, w.rice, 20000)
    c = ctx(w)
    order = sales.open_order(c, order_id=uuid7(), number="N1")
    line = sales.add_line(c, order, line_id=uuid7(), serving=w.plate_s, qty=3)
    assert bal(w.kitchen, w.beef) == 12000 - 750
    assert bal(w.kitchen, w.rice) == 20000 - 450
    line.refresh_from_db()
    assert line.recipe_version == w.recipe_v1
    assert line.cost_amount == Decimal("577.50")  # 750*0.65 + 450*0.2
    types = set(StockMovement.objects.filter(source_id=str(line.pk)).values_list("movement_type", flat=True))
    assert types == {MovementType.RECIPE_CONSUMPTION}


def test_void_reverses_stock_or_records_wastage(world):
    w = world
    stock(w, w.kitchen, w.beef, 1000)
    stock(w, w.kitchen, w.rice, 1000)
    c = ctx(w)
    order = sales.open_order(c, order_id=uuid7(), number="N1")
    l1 = sales.add_line(c, order, line_id=uuid7(), serving=w.plate_s, qty=1)
    l2 = sales.add_line(c, order, line_id=uuid7(), serving=w.plate_s, qty=1)
    sales.void_line(c, l1, reason="customer changed mind")
    assert bal(w.kitchen, w.beef) == 750
    sales.void_line(c, l2, reason="cooked, customer left", wasted=True)
    # Wasted: stock stays consumed, but as wastage (not a sale)
    assert bal(w.kitchen, w.beef) == 750
    assert StockMovement.objects.filter(movement_type="wastage", product=w.beef).count() == 1
    order.refresh_from_db()
    assert order.total == 0


def test_wastage_reduces_stock_but_is_not_a_sale(world):
    w = world
    stock(w, w.counter, w.tusker, 24)
    inv.record_wastage(wastage_id=uuid7(), branch=w.branch, location=w.counter, recorded_by=w.cashier,
                       lines=[{"product": w.tusker, "qty": 2, "reason": "breakage"}])
    assert bal(w.counter, w.tusker) == 22
    assert not OrderLine.objects.exists()


def test_count_session_is_blind_and_posts_adjustment(world):
    w = world
    stock(w, w.counter, w.tusker, 312)
    s = inv.start_session(location=w.counter, kind="closing", counted_by=w.storekeeper)
    inv.submit_counts(s, counts=[{"product": w.tusker, "counted_qty": 308}], user=w.storekeeper)
    s.refresh_from_db()
    line = s.lines.get()
    assert line.expected_qty == 312 and line.variance_qty == -4
    with pytest.raises(inv.StockError):
        inv.review_session(s, reviewer=w.storekeeper, approve=True)  # counter can't approve own count
    inv.review_session(s, reviewer=w.manager, approve=True)
    assert bal(w.counter, w.tusker) == 308
    adj = StockMovement.objects.get(movement_type="adjustment")
    assert adj.qty == -4 and adj.occurred_at == s.cutoff_at


def test_ledger_is_immutable(world):
    w = world
    stock(w, w.counter, w.tusker, 10)
    mv = StockMovement.objects.first()
    mv.qty = 99
    with pytest.raises(ImmutableError):
        mv.save()
    with pytest.raises(ImmutableError):
        mv.delete()


def test_business_day_cutoff():
    tz = ZoneInfo("Africa/Nairobi")
    assert business_day_for(datetime(2026, 12, 5, 2, 30, tzinfo=tz), time(6, 0)).isoformat() == "2026-12-04"
    assert business_day_for(datetime(2026, 12, 5, 6, 0, tzinfo=tz), time(6, 0)).isoformat() == "2026-12-05"


@pytest.mark.django_db
def test_postgres_trigger_blocks_raw_ledger_updates(world):
    from django.db import connection, transaction
    from django.db.utils import DatabaseError

    if connection.vendor != "postgresql":
        pytest.skip("DB-level immutability trigger is PostgreSQL-only")
    stock(world, world.counter, world.tusker, 10)
    with pytest.raises(DatabaseError, match="append-only"):
        with transaction.atomic(), connection.cursor() as cur:
            cur.execute("UPDATE inventory_stockmovement SET qty = 999")


@pytest.mark.django_db
def test_new_organization_gets_default_roles_units_and_vat(django_capture_on_commit_callbacks):
    from apps.accounts.models import Role
    from apps.catalog.models import TaxRate, Unit
    from apps.core.models import Organization

    with django_capture_on_commit_callbacks(execute=True):
        org = Organization.objects.create(name="Fresh Org")
    names = set(Role.objects.filter(organization=org).values_list("name", flat=True))
    assert names == {"Administrator", "Waiter", "Storekeeper"}
    assert TaxRate.objects.filter(organization=org, rate=16).count() == 1
    assert Unit.objects.filter(code__in=["btl", "crate", "ml", "kg"]).count() == 4
    waiter = Role.objects.get(organization=org, name="Waiter")
    assert set(waiter.permissions.values_list("code", flat=True)) >= {"pos.access", "sales.take_payment", "cash.open_shift"}
    assert not waiter.permissions.filter(code__in=["sales.void_line", "inventory.receive", "reports.view"]).exists()



@pytest.mark.django_db
def test_consolidate_legacy_roles_keeps_users(world):
    from apps.accounts.models import Role, RolePermission, UserBranchRole, has_perm
    from apps.accounts.models import Permission
    from apps.core.seeding import consolidate_roles

    legacy = Role.objects.create(organization=world.org, name="Cashier")
    RolePermission.objects.create(role=legacy, permission=Permission.objects.get(code="pos.access"))
    UserBranchRole.objects.filter(user=world.storekeeper).delete()
    UserBranchRole.objects.create(user=world.storekeeper, branch=world.branch, role=legacy)
    moved = consolidate_roles(world.org)
    assert any("Cashier -> Waiter" in m for m in moved)
    assert not Role.objects.filter(organization=world.org, name="Cashier").exists()
    assert has_perm(world.storekeeper, world.branch, "sales.take_payment")
