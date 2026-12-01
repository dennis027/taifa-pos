"""Shared API helpers: branch resolution, permission classes, CSV responses."""
import csv

from django.http import HttpResponse
from rest_framework import exceptions, permissions

from apps.accounts.models import UserBranchRole, has_perm

from .devices import device_from_request
from .models import Branch


def branch_for(request) -> Branch:
    """Branch from the device header, else ?branch=<id|code>, else the user's only branch."""
    device = getattr(request, "device", None) or device_from_request(request)
    if device is not None:
        request.device = device
        return device.branch
    user = request.user
    ref = request.query_params.get("branch") if hasattr(request, "query_params") else None
    qs = Branch.objects.filter(organization=user.organization, is_active=True)
    if ref:
        branch = qs.filter(code=ref).first() or (qs.filter(pk=ref).first() if len(ref) > 10 else None)
        if branch is None:
            raise exceptions.NotFound("Unknown branch")
        return branch
    if user.is_superuser or UserBranchRole.objects.filter(user=user, branch__isnull=True).exists():
        if qs.count() == 1:
            return qs.first()
        raise exceptions.ValidationError({"branch": "Specify ?branch=<code>"})
    ids = set(UserBranchRole.objects.filter(user=user).values_list("branch_id", flat=True))
    if len(ids) != 1:
        raise exceptions.ValidationError({"branch": "Specify ?branch=<code>"})
    return qs.get(pk=ids.pop())


def require_perm(code: str):
    class _Perm(permissions.BasePermission):
        message = f"Permission '{code}' required."

        def has_permission(self, request, view):
            user = request.user
            if not getattr(user, "pk", None):
                return False
            return has_perm(user, branch_for(request), code)

    _Perm.__name__ = f"Perm_{code.replace('.', '_')}"
    return _Perm


def csv_response(filename: str, header: list[str], rows) -> HttpResponse:
    resp = HttpResponse(content_type="text/csv")
    resp["Content-Disposition"] = f'attachment; filename="{filename}"'
    w = csv.writer(resp)
    w.writerow(header)
    for r in rows:
        w.writerow(r)
    return resp
