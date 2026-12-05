"""Staff management from the app: add a waiter/storekeeper/admin, reset PIN, change role, unlock, deactivate."""
import hashlib
import re

from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import permissions
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from apps.audit.models import audit
from apps.core.api import branch_for, require_perm

from .models import LoginEvent, Role, User, UserBranchRole

ROLES = ("Waiter", "Storekeeper", "Administrator")
MANAGE = [permissions.IsAuthenticated, require_perm("admin.users")]


class StaffError(Exception):
    pass


def pin_stamp(user: User) -> str:
    """Changes whenever the PIN changes, so devices drop their cached offline PIN check."""
    return hashlib.sha256(user.pin_hash.encode()).hexdigest()[:12] if user.pin_hash else ""


def _check_pin(pin: str):
    if not (pin.isdigit() and 4 <= len(pin) <= 6):
        raise StaffError("PIN must be 4 to 6 numbers")


def _role(org, name: str) -> Role:
    if name not in ROLES:
        raise StaffError("Choose Waiter, Storekeeper or Administrator")
    role = Role.objects.filter(organization=org, name=name).first()
    if role is None:
        raise StaffError(f"Role {name} is missing — run taifa_seed")
    return role


def role_of(user: User, branch) -> str:
    names = set(UserBranchRole.objects.filter(user=user, branch__in=[branch, None]).values_list("role__name", flat=True))
    return next((r for r in reversed(ROLES) if r in names), next(iter(names), ""))


def _active_admins(branch):
    return User.objects.filter(is_active=True, branch_roles__role__name="Administrator",
                               branch_roles__branch__in=[branch, None], organization=branch.organization).distinct()


def _username(org, name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", ".", name.lower()).strip(".")[:20] or "staff"
    username, n = base, 1
    while User.objects.filter(username=username).exists():
        n += 1
        username = f"{base}{n}"
    return username


@transaction.atomic
def add_staff(*, branch, actor, name: str, role: str, pin: str, phone: str = "", user_id=None) -> User:
    org = branch.organization
    name = name.strip()
    if not name:
        raise StaffError("Enter the person's name")
    if User.objects.filter(organization=org, full_name__iexact=name, is_active=True).exists():
        raise StaffError(f"{name} is already on the staff list — use a different name (e.g. add a surname initial)")
    _check_pin(pin)
    r = _role(org, role)
    user = User(**({"pk": user_id} if user_id else {}), username=_username(org, name), full_name=name, phone=phone.strip(),
                organization=org)
    user.set_unusable_password()  # staff log in with name + PIN on the till
    user.set_pin(pin)
    user.save()
    UserBranchRole.objects.create(user=user, branch=branch, role=r)
    audit("user.created", user, user=actor, branch=branch, after={"name": name, "role": role})
    return user


@transaction.atomic
def update_staff(*, branch, actor, user: User, name=None, role=None, pin=None, active=None, unlock=False) -> User:
    changes = {}
    is_admin = _active_admins(branch).filter(pk=user.pk).exists()
    if name is not None and name.strip() and name.strip() != user.full_name:
        changes["name"] = [user.full_name, name.strip()]
        user.full_name = name.strip()
    if pin:
        _check_pin(pin)
        user.set_pin(pin)
        user.failed_pin_attempts, user.locked_until = 0, None
        changes["pin"] = "reset"
    if unlock:
        user.failed_pin_attempts, user.locked_until = 0, None
        changes["unlocked"] = True
    if role is not None and role != role_of(user, branch):
        r = _role(user.organization, role)
        if is_admin and role != "Administrator" and _active_admins(branch).count() <= 1:
            raise StaffError("You need at least one administrator. Make someone else an administrator first.")
        if user.pk == actor.pk and role != "Administrator":
            raise StaffError("You can't remove your own administrator role")
        UserBranchRole.objects.filter(user=user, branch=branch).delete()
        UserBranchRole.objects.create(user=user, branch=branch, role=r)
        changes["role"] = role
    if active is not None and bool(active) != user.is_active:
        if not active:
            if user.pk == actor.pk:
                raise StaffError("You can't turn off your own account")
            if is_admin and _active_admins(branch).count() <= 1:
                raise StaffError("You need at least one administrator")
        user.is_active = bool(active)
        changes["active"] = user.is_active
    if changes:
        user.save()  # bumps updated_at so every device picks up the change
        audit("user.updated", user, user=actor, branch=branch, after=changes)
    return user


def _row(u: User, branch) -> dict:
    return {"id": str(u.pk), "name": u.display_name(), "username": u.username, "phone": u.phone,
            "role": role_of(u, branch), "is_active": u.is_active, "locked": u.is_locked(), "has_pin": bool(u.pin_hash),
            "last_login": _last_login(u)}


def _last_login(u: User):
    ev = LoginEvent.objects.filter(user=u, success=True).order_by("-occurred_at").values_list("occurred_at", flat=True).first()
    last = max((t for t in (ev, u.last_login) if t), default=None)
    return last.isoformat() if last else None


@api_view(["GET", "POST"])
@permission_classes(MANAGE)
def staff(request):
    branch = branch_for(request)
    if request.method == "GET":
        users = (User.objects.filter(organization=branch.organization, branch_roles__branch__in=[branch, None])
                 .distinct().order_by("-is_active", "full_name"))
        return Response([_row(u, branch) for u in users])
    d = request.data
    try:
        u = add_staff(branch=branch, actor=request.user, name=str(d.get("name", "")), role=str(d.get("role", "")),
                      pin=str(d.get("pin", "")), phone=str(d.get("phone", "")))
    except StaffError as e:
        raise ValidationError({"detail": str(e)})
    return Response(_row(u, branch), status=201)


@api_view(["PATCH"])
@permission_classes(MANAGE)
def staff_member(request, pk):
    branch = branch_for(request)
    user = get_object_or_404(User, pk=pk, organization=branch.organization)
    d = request.data
    try:
        update_staff(branch=branch, actor=request.user, user=user, name=d.get("name"), role=d.get("role"),
                     pin=str(d["pin"]) if d.get("pin") else None, active=d.get("is_active"), unlock=bool(d.get("unlock")))
    except StaffError as e:
        raise ValidationError({"detail": str(e)})
    return Response(_row(user, branch))
