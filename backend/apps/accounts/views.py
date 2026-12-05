from datetime import timedelta

from django.conf import settings
from django.contrib.auth import authenticate
from django.db import transaction
from django.utils import timezone
from rest_framework import permissions
from rest_framework.decorators import api_view, authentication_classes, permission_classes, throttle_classes
from rest_framework.exceptions import AuthenticationFailed, NotFound
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle
from rest_framework_simplejwt.tokens import RefreshToken

from apps.core.api import branch_for
from apps.core.devices import DeviceAuthentication, create_demo_device, register_device

from .models import LoginEvent, User, effective_permissions, has_perm


class LoginThrottle(AnonRateThrottle):
    rate = "20/min"


class DemoDeviceThrottle(AnonRateThrottle):
    rate = "10/hour"


def _tokens(user):
    refresh = RefreshToken.for_user(user)
    return {"access": str(refresh.access_token), "refresh": str(refresh)}


def _user_payload(user, branch):
    perms = effective_permissions(user, branch) if branch else {}
    return {"id": str(user.pk), "username": user.username, "name": user.display_name(),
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
@throttle_classes([LoginThrottle])
def pin_login(request):
    user = _check_pin(request, request.data.get("user_id"), request.data.get("pin", ""))
    return Response({**_tokens(user), "user": _user_payload(user, request.device.branch)})


@api_view(["POST"])
@authentication_classes([DeviceAuthentication])
@permission_classes([permissions.IsAuthenticated])
@throttle_classes([LoginThrottle])
def verify_pin(request):
    """Manager approval check (online path). Offline approvals are verified on the device and synced."""
    user = _check_pin(request, request.data.get("user_id"), request.data.get("pin", ""))
    code = request.data.get("permission", "")
    return Response({"ok": True, "authorized": has_perm(user, request.device.branch, code),
                     "user": _user_payload(user, request.device.branch)})


@api_view(["GET"])
def me(request):
    try:
        branch = branch_for(request)
    except Exception:
        branch = None
    return Response(_user_payload(request.user, branch))
