"""Device registration and authentication (X-Device-Token header)."""
import hashlib
import secrets
from datetime import timedelta

from django.utils import timezone
from rest_framework import authentication, exceptions

from .models import Branch, Device, StockLocation


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def issue_registration_code(device: Device, hours: int = 24) -> str:
    code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(8))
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


def create_demo_device(branch_code: str) -> tuple[Device, str]:
    """Demo servers only (DEMO_DEVICE_SIGNUP): a new POS device in the demo branch, registered at once.

    Each visitor gets their own device, as the device code is part of every document number.
    """
    branch = Branch.objects.filter(code=branch_code).order_by("created_at").first()
    if branch is None:
        raise exceptions.NotFound("The demo branch does not exist on this server.")
    template = Device.objects.filter(branch=branch).exclude(default_location=None).order_by("created_at").first()
    location = template.default_location if template else StockLocation.objects.filter(department__branch=branch).first()
    taken = set(Device.objects.filter(branch=branch).values_list("code", flat=True))
    code = ""
    while not code or code in taken:  # "D" + 4 characters: about a million codes
        code = "D" + "".join(secrets.choice(CODE_ALPHABET) for _ in range(4))
    device = Device.objects.create(branch=branch, code=code, name=f"Demo tablet {code}", default_location=location)
    return register_device(issue_registration_code(device, hours=1))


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
