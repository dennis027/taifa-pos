import logging

from django.conf import settings
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import permissions
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from apps.accounts.models import has_perm
from apps.core.api import branch_for
from apps.core.devices import DeviceAuthentication
from apps.core.models import Branch
from apps.sync.pull import serialize_order

from . import mpesa
from .models import MpesaTransaction, Order

log = logging.getLogger(__name__)


def _check_secret(secret):
    if secret != settings.MPESA["CALLBACK_SECRET"]:
        raise Http404()


@api_view(["POST"])
@authentication_classes([DeviceAuthentication])
@permission_classes([permissions.IsAuthenticated])
def mpesa_stk(request):
    """Start an STK push. The POS then records the payment with reference=CheckoutRequestID."""
    try:
        txn = mpesa.stk_push(branch=request.device.branch, phone=str(request.data.get("phone", "")),
                             amount=request.data.get("amount", 0),
                             account_reference=str(request.data.get("account_reference", "TAIFA")))
    except mpesa.MpesaError as e:
        raise ValidationError({"detail": str(e)})
    except Exception as e:  # network errors to Daraja
        log.exception("STK push failed")
        raise ValidationError({"detail": f"Could not reach M-Pesa: {type(e).__name__}"})
    return Response({"checkout_request_id": txn.checkout_request_id, "status": txn.status})


@api_view(["GET"])
@authentication_classes([DeviceAuthentication])
@permission_classes([permissions.IsAuthenticated])
def mpesa_status(request, checkout_id):
    txn = get_object_or_404(MpesaTransaction, checkout_request_id=checkout_id)
    return Response({"status": txn.status, "receipt": txn.mpesa_receipt_number, "amount": str(txn.amount),
                     "result_desc": txn.result_desc})


@api_view(["GET"])
@authentication_classes([DeviceAuthentication])
@permission_classes([permissions.IsAuthenticated])
def mpesa_unmatched(request):
    """Confirmed C2B payments (customer paid the till directly) not yet matched to an order."""
    since = timezone.now() - timezone.timedelta(hours=12)
    qs = MpesaTransaction.objects.filter(kind="c2b", status="confirmed", payment__isnull=True,
                                         created_at__gte=since, branch=request.device.branch)
    return Response([{"receipt": t.mpesa_receipt_number, "amount": str(t.amount), "phone": t.phone,
                      "name": t.payer_name, "time": (t.transaction_time or t.created_at).isoformat()}
                     for t in qs.order_by("-created_at")[:50]])


@api_view(["POST"])
@authentication_classes([])
@permission_classes([permissions.AllowAny])
def mpesa_callback(request, secret):
    _check_secret(secret)
    mpesa.handle_stk_callback(request.data)
    return Response({"ResultCode": 0, "ResultDesc": "Accepted"})


@api_view(["POST"])
@authentication_classes([])
@permission_classes([permissions.AllowAny])
def mpesa_c2b_validate(request, secret):
    _check_secret(secret)
    return Response({"ResultCode": 0, "ResultDesc": "Accepted"})


@api_view(["POST"])
@authentication_classes([])
@permission_classes([permissions.AllowAny])
def mpesa_c2b_confirm(request, secret):
    _check_secret(secret)
    shortcode = str(request.data.get("BusinessShortCode", ""))
    branch = Branch.objects.filter(mpesa_till=shortcode).first() if shortcode else None
    mpesa.handle_c2b_confirmation(request.data, branch=branch)
    return Response({"ResultCode": 0, "ResultDesc": "Accepted"})


@api_view(["GET"])
def order_list(request):
    branch = branch_for(request)
    qs = Order.objects.filter(branch=branch).prefetch_related("lines", "payments")
    p = request.query_params
    if p.get("date"):
        qs = qs.filter(business_day=p["date"])
    if p.get("status"):
        qs = qs.filter(status=p["status"])
    if not has_perm(request.user, branch, "sales.view_all"):
        qs = qs.filter(opened_by=request.user)
    return Response([serialize_order(o) for o in qs.order_by("-opened_at")[:200]])


@api_view(["GET"])
def order_receipts(request, pk):
    branch = branch_for(request)
    order = get_object_or_404(Order, pk=pk, branch=branch)
    if order.opened_by_id != request.user.pk and not has_perm(request.user, branch, "sales.view_all"):
        raise Http404()
    return Response([{"id": str(r.pk), "number": r.number, "kind": r.kind, "issued_at": r.issued_at.isoformat(),
                      "snapshot": r.snapshot} for r in order.receipts.order_by("issued_at")])
