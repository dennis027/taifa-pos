import hashlib
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import authenticate
from django.core import signing
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework import authentication, permissions
from rest_framework.decorators import api_view, authentication_classes, permission_classes, throttle_classes
from rest_framework.exceptions import AuthenticationFailed, NotFound
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle, SimpleRateThrottle
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.tokens import RefreshToken

from apps.core.api import branch_for
from apps.core.devices import DeviceAuthentication, create_demo_device, device_from_request, register_device

from .models import ApprovalRecord, LoginEvent, User, effective_permissions, has_perm


class LoginThrottle(AnonRateThrottle):
    rate = "20/min"


class DeviceLoginThrottle(SimpleRateThrottle):
    rate = "20/min"

    def get_rate(self):
        return self.rate

    def get_cache_key(self, request, view):
        device = getattr(request, "device", None)
        if device is None:
            return None
        return self.cache_format % {"scope": "device-login", "ident": str(device.pk)}


class DeviceAndUserAuthentication(authentication.BaseAuthentication):
    """Require both a registered terminal and the currently signed-in staff JWT."""

    def authenticate(self, request):
        device = device_from_request(request)
        if device is None:
            raise AuthenticationFailed("A registered device is required")
        user_auth = JWTAuthentication().authenticate(request)
        if user_auth is None:
            raise AuthenticationFailed("A signed-in staff account is required")
        request.device = device
        return user_auth

    def authenticate_header(self, request):
        return "Bearer"


class DemoDeviceThrottle(AnonRateThrottle):
    rate = "10/hour"


def _tokens(user):
    refresh = RefreshToken.for_user(user)
    return {"access": str(refresh.access_token), "refresh": str(refresh)}


def _event_token(user, device):
    """Signed offline attribution proof, scoped to this user and registered device."""
    pin_stamp = hashlib.sha256(user.pin_hash.encode()).hexdigest()[:12]
    return signing.dumps({"user_id": str(user.pk), "device_id": str(device.pk), "pin_stamp": pin_stamp},
                         salt="taifa.offline-event")


def _user_payload(user, branch):
    perms = effective_permissions(user, branch) if branch else {}
    return {"id": str(user.pk), "username": user.username, "name": user.display_name(),
            "pin_stamp": hashlib.sha256(user.pin_hash.encode()).hexdigest()[:12] if user.pin_hash else "",
            "permissions": {k: (None if v is None else str(v)) for k, v in perms.items()}}


@api_view(["POST"])
@authentication_classes([])
@permission_classes([permissions.AllowAny])
@throttle_classes([LoginThrottle])
def device_register(request):
    return _registered(*register_device(str(request.data.get("code", ""))))


@api_view(["POST"])
@authentication_classes([])
@permission_classes([permissions.AllowAny])
@throttle_classes([DemoDeviceThrottle])
def device_demo(request):
    """Demo servers only: register this browser as a new demo tablet, without a code."""
    if not settings.TAIFA["DEMO_DEVICE_SIGNUP"]:
        raise NotFound()
    with transaction.atomic():
        return _registered(*create_demo_device(settings.TAIFA["DEMO_BRANCH_CODE"]))


def _registered(device, token):
    return Response({"device_token": token, "device_id": str(device.pk), "device_code": device.code,
                     "branch_id": str(device.branch_id), "branch_code": device.branch.code})


@api_view(["POST"])
@authentication_classes([])
@permission_classes([permissions.AllowAny])
@throttle_classes([LoginThrottle])
def password_login(request):
    username = request.data.get("username", "")
    user = authenticate(request, username=username, password=request.data.get("password", ""))
    ok = user is not None and user.is_active
    LoginEvent.objects.create(user=user if ok else User.objects.filter(username=username).first(),
                              username_attempted=username[:150], method="password", success=ok,
                              ip=request.META.get("REMOTE_ADDR"), reason="" if ok else "bad credentials")
    if not ok:
        raise AuthenticationFailed("Invalid username or password")
    try:
        branch = branch_for(request)
    except Exception:
        branch = None
    return Response({**_tokens(user), "user": _user_payload(user, branch)})


def _check_pin(request, user_id, pin) -> User:
    device = request.device
    user = User.objects.filter(pk=user_id, organization=device.branch.organization).first()
    if user is None or not user.is_active:
        raise AuthenticationFailed("Unknown or inactive user")
    if user.is_locked():
        raise AuthenticationFailed(f"Account locked until {timezone.localtime(user.locked_until):%H:%M}")
    ok = user.check_pin(str(pin))
    with transaction.atomic():
        if ok:
            user.failed_pin_attempts = 0
            user.locked_until = None
        else:
            user.failed_pin_attempts += 1
            if user.failed_pin_attempts >= settings.TAIFA["PIN_MAX_FAILURES"]:
                user.locked_until = timezone.now() + timedelta(minutes=settings.TAIFA["PIN_LOCK_MINUTES"])
                user.failed_pin_attempts = 0
        user.save(update_fields=["failed_pin_attempts", "locked_until", "updated_at"])
        LoginEvent.objects.create(user=user, device=device, method="pin", success=ok,
                                  ip=request.META.get("REMOTE_ADDR"), reason="" if ok else "bad pin")
    if not ok:
        raise AuthenticationFailed("Incorrect PIN")
    return user


@api_view(["POST"])
@authentication_classes([DeviceAuthentication])
@permission_classes([permissions.IsAuthenticated])
@throttle_classes([DeviceLoginThrottle])
def pin_login(request):
    pin = str(request.data.get("pin", ""))
    user_id = request.data.get("user_id")
    if user_id:
        user = _check_pin(request, user_id, pin)
    else:
        device = request.device
        candidates = User.objects.filter(
            Q(branch_roles__branch=device.branch) | Q(branch_roles__branch__isnull=True),
            organization=device.branch.organization,
            is_active=True,
        ).exclude(pin_hash="").distinct()
        matches = [candidate for candidate in candidates if candidate.check_pin(pin)]
        if len(matches) != 1:
            LoginEvent.objects.create(
                device=device,
                method="pin",
                success=False,
                ip=request.META.get("REMOTE_ADDR"),
                reason="ambiguous pin" if matches else "bad pin",
            )
            if matches:
                raise AuthenticationFailed("This PIN is assigned to more than one staff member. Ask an administrator to change one.")
            raise AuthenticationFailed("Incorrect PIN")
        user = _check_pin(request, matches[0].pk, pin)
    return Response({**_tokens(user), "event_token": _event_token(user, request.device),
                     "user": _user_payload(user, request.device.branch)})


@api_view(["POST"])
@authentication_classes([DeviceAndUserAuthentication])
@permission_classes([permissions.IsAuthenticated])
@throttle_classes([DeviceLoginThrottle])
def verify_pin(request):
    """Verify a manager PIN online and issue a one-use, subject-bound approval record."""
    from apps.cash.models import CashierShift
    from apps.sales.models import Order

    requester = request.user
    if not requester.is_active:
        raise AuthenticationFailed("Requesting account is inactive")
    code = str(request.data.get("permission", ""))
    user = _check_pin(request, request.data.get("user_id"), request.data.get("pin", ""))
    authorized = has_perm(user, request.device.branch, code)
    if not authorized:
        return Response({"ok": True, "authorized": False, "user": _user_payload(user, request.device.branch)})
    if user.pk == requester.pk:
        raise AuthenticationFailed("A staff member cannot approve their own action")

    subject_type = str(request.data.get("subject_type", ""))
    subject_id = str(request.data.get("subject_id", ""))
    models = {"order": Order, "shift": CashierShift}
    subject_model = models.get(subject_type)
    if subject_model is None or not subject_model.objects.filter(pk=subject_id, branch=request.device.branch).exists():
        raise NotFound("Approval subject was not found in this branch")
    requester_perms = effective_permissions(requester, request.device.branch)
    if not requester_perms:
        raise AuthenticationFailed("Requesting account has no role at this branch")

    record = ApprovalRecord.objects.create(
        branch=request.device.branch,
        permission_code=code,
        requested_by=requester,
        approved_by=user,
        reason=str(request.data.get("reason", ""))[:300],
        subject_type=subject_type,
        subject_id=subject_id,
        details={},
        device=request.device,
        occurred_at=timezone.now(),
        approver_was_authorized=True,
    )
    return Response({"ok": True, "authorized": True, "approval_id": str(record.pk),
                     "user": _user_payload(user, request.device.branch)})


@api_view(["GET"])
def me(request):
    try:
        branch = branch_for(request)
    except Exception:
        branch = None
    return Response(_user_payload(request.user, branch))
