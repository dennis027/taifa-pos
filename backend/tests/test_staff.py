import pytest
from rest_framework.test import APIClient

from apps.accounts.models import User, has_perm


@pytest.fixture
def admin_client(world):
    c = APIClient()
    c.credentials(HTTP_X_DEVICE_TOKEN=world.device_token)
    c.force_authenticate(world.manager)  # Administrator
    return c


def test_admin_adds_waiter_who_can_log_in_with_pin(world, admin_client):
    r = admin_client.post("/api/staff/", {"name": "Mary W", "role": "Waiter", "pin": "4321"}, format="json")
    assert r.status_code == 201, r.content
    mary = User.objects.get(pk=r.json()["id"])
    assert mary.check_pin("4321") and not mary.has_usable_password()
    assert has_perm(mary, world.branch, "pos.access") and not has_perm(mary, world.branch, "admin.users")
    login = APIClient()
    login.credentials(HTTP_X_DEVICE_TOKEN=world.device_token)
    assert login.post("/api/auth/pin-login/", {"user_id": str(mary.pk), "pin": "4321"}, format="json").status_code == 200
    pull = login.get("/api/sync/pull/")
    assert any(u["id"] == str(mary.pk) and u["pin_stamp"] for u in pull.json()["users"])


def test_reset_pin_change_role_and_deactivate(world, admin_client):
    uid = admin_client.post("/api/staff/", {"name": "Tom", "role": "Waiter", "pin": "1111"}, format="json").json()["id"]
    r = admin_client.patch(f"/api/staff/{uid}/", {"pin": "2468", "role": "Storekeeper"}, format="json")
    assert r.status_code == 200 and r.json()["role"] == "Storekeeper"
    tom = User.objects.get(pk=uid)
    assert tom.check_pin("2468") and has_perm(tom, world.branch, "inventory.receive")
    assert admin_client.patch(f"/api/staff/{uid}/", {"is_active": False}, format="json").json()["is_active"] is False


def test_rules_protect_admins(world, admin_client):
    assert admin_client.post("/api/staff/", {"name": "X", "role": "Waiter", "pin": "12"}, format="json").status_code == 400
    me = str(world.manager.pk)
    assert admin_client.patch(f"/api/staff/{me}/", {"is_active": False}, format="json").status_code == 400
    assert admin_client.patch(f"/api/staff/{me}/", {"role": "Waiter"}, format="json").status_code == 400


def test_waiter_cannot_manage_staff(world):
    c = APIClient()
    c.credentials(HTTP_X_DEVICE_TOKEN=world.device_token)
    c.force_authenticate(world.cashier)
    assert c.get("/api/staff/").status_code == 403


def test_seed_tops_up_existing_standard_roles(world):
    from apps.accounts.models import Role, RolePermission
    from apps.core.seeding import seed_roles

    waiter = Role.objects.get(organization=world.org, name="Waiter")
    RolePermission.objects.filter(role=waiter).exclude(permission__code="pos.access").delete()
    seed_roles(world.org)
    codes = set(RolePermission.objects.filter(role=waiter).values_list("permission__code", flat=True))
    assert {"pos.access", "sales.take_payment", "cash.open_shift"} <= codes
