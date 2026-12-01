from django.shortcuts import get_object_or_404
from rest_framework import permissions
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from apps.accounts.models import has_perm
from apps.core.api import branch_for, require_perm

from . import services
from .models import CashierShift


@api_view(["GET"])
def shift_list(request):
    branch = branch_for(request)
    qs = CashierShift.objects.filter(branch=branch).select_related("cashier")
    if not has_perm(request.user, branch, "cash.review_shift"):
        qs = qs.filter(cashier=request.user)  # cashiers only see their own shifts
    if request.query_params.get("status"):
        qs = qs.filter(status=request.query_params["status"])
    return Response([services.shift_summary(s) for s in qs.order_by("-opened_at")[:100]])


@api_view(["GET"])
def shift_detail(request, pk):
    branch = branch_for(request)
    shift = get_object_or_404(CashierShift, pk=pk, branch=branch)
    if shift.cashier_id != request.user.pk and not has_perm(request.user, branch, "cash.review_shift"):
        raise PermissionDenied("Not your shift")
    return Response(services.shift_summary(shift))


@api_view(["POST"])
@permission_classes([permissions.IsAuthenticated, require_perm("cash.review_shift")])
def shift_review(request, pk):
    shift = get_object_or_404(CashierShift, pk=pk, branch=branch_for(request))
    try:
        shift = services.review_shift(shift, reviewer=request.user, approve=bool(request.data.get("approve")),
                                      note=request.data.get("note", ""))
    except services.ShiftError as e:
        raise ValidationError({"detail": str(e)})
    return Response(services.shift_summary(shift))


@api_view(["POST"])
@permission_classes([permissions.IsAuthenticated, require_perm("cash.reopen_shift")])
def shift_reopen(request, pk):
    shift = get_object_or_404(CashierShift, pk=pk, branch=branch_for(request))
    try:
        shift = services.reopen_shift(shift, user=request.user, reason=request.data.get("reason", ""))
    except services.ShiftError as e:
        raise ValidationError({"detail": str(e)})
    return Response(services.shift_summary(shift))
