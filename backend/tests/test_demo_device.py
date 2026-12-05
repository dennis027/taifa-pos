from django.core.cache import cache
from rest_framework.test import APIClient

from apps.core.models import Device


def post_demo():
    return APIClient().post("/api/devices/demo/", format="json")


def test_demo_signup_is_off_by_default(world, settings):
    settings.TAIFA = {**settings.TAIFA, "DEMO_DEVICE_SIGNUP": False}
    assert post_demo().status_code == 404


def test_demo_signup_registers_a_new_device_each_time(world, settings):
    cache.clear()
    settings.TAIFA = {**settings.TAIFA, "DEMO_DEVICE_SIGNUP": True, "DEMO_BRANCH_CODE": world.branch.code}
    first, second = post_demo(), post_demo()
    assert first.status_code == second.status_code == 200
    assert first.data["device_code"] != second.data["device_code"]
    assert first.data["branch_code"] == world.branch.code

    device = Device.objects.get(code=first.data["device_code"], branch=world.branch)
    assert device.status == Device.Status.ACTIVE
    assert device.default_location_id == world.device.default_location_id

    # The returned token works for sync.
    client = APIClient()
    client.credentials(HTTP_X_DEVICE_TOKEN=first.data["device_token"])
    assert client.get("/api/sync/pull/").status_code == 200


def test_demo_signup_without_demo_branch(world, settings):
    cache.clear()
    settings.TAIFA = {**settings.TAIFA, "DEMO_DEVICE_SIGNUP": True, "DEMO_BRANCH_CODE": "ZZ"}
    assert post_demo().status_code == 404
