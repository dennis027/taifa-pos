"""Device registration and authentication (X-Device-Token header)."""
import hashlib
import secrets
from datetime import timedelta

from django.utils import timezone
from rest_framework import authentication, exceptions

from .models import Device


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def issue_registration_code(device: Device, hours: int = 24) -> str:
    code = "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(8))
    device.registration_code = code
    device.registration_expires_at = timezone.now() + timedelta(hours=hours)
    device.status = Device.Status.PENDING
    device.token_hash = ""
    device.save()
    return code


def register_device(code: str) -> tuple[Device, str]:
    device = (
        Device.objects.select_related("branch")
        .filter(registration_code=code.strip().upper(), status=Device.Status.PENDING)
        .first()
    )
    if not device or not device.registration_expires_at or device.registration_expires_at < timezone.now():
        raise exceptions.ValidationError({"code": "Invalid or expired registration code."})
    token = secrets.token_urlsafe(32)
    device.token_hash = hash_token(token)
    device.registration_code = ""
    device.registration_expires_at = None
    device.status = Device.Status.ACTIVE
    device.last_seen_at = timezone.now()
    device.save()
    return device, token


def device_from_request(request) -> Device | None:
    token = request.headers.get("X-Device-Token")
    if not token:
        return None
    device = (
        Device.objects.select_related("branch", "branch__organization", "default_location")
        .filter(token_hash=hash_token(token))
        .first()
    )
    if not device or device.status != Device.Status.ACTIVE:
        raise exceptions.AuthenticationFailed("Device is not registered or has been revoked.")
    return device


class DeviceAuthentication(authentication.BaseAuthentication):
    """Authenticates the *device* only (used by sync, which carries events from many users)."""

    def authenticate(self, request):
        device = device_from_request(request)
        if device is None:
            return None
        request.device = device
        return (DeviceUser(device), device)

    def authenticate_header(self, request):
        return "Device"


class DeviceUser:
    """Minimal user-like principal for device-authenticated requests."""

    is_authenticated = True
    is_active = True
    is_superuser = False
    is_staff = False

    def __init__(self, device: Device):
        self.device = device
        self.pk = None
        self.id = None
