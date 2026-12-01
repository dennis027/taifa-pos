"""M-Pesa Daraja integration: STK Push, STK callback, C2B confirmation.

Callbacks need a public HTTPS URL, so in production these endpoints run at HQ. Payments are only
marked confirmed once Daraja says so — a code typed by a cashier stays 'unverified' until matched.
"""
import base64
import logging
from datetime import datetime
from decimal import Decimal

import requests
from django.conf import settings
from django.core.cache import cache
from django.db import IntegrityError, transaction

from .models import MpesaTransaction
from .services import apply_mpesa_result

log = logging.getLogger(__name__)

BASE = {"sandbox": "https://sandbox.safaricom.co.ke", "production": "https://api.safaricom.co.ke"}


class MpesaError(Exception):
    pass


def _cfg():
    cfg = settings.MPESA
    if not cfg["ENABLED"]:
        raise MpesaError("M-Pesa integration is disabled on this server")
    return cfg


def _token() -> str:
    cfg = _cfg()
    tok = cache.get("mpesa_token")
    if tok:
        return tok
    r = requests.get(f"{BASE[cfg['ENV']]}/oauth/v1/generate?grant_type=client_credentials",
                     auth=(cfg["CONSUMER_KEY"], cfg["CONSUMER_SECRET"]), timeout=15)
    r.raise_for_status()
    data = r.json()
    cache.set("mpesa_token", data["access_token"], int(data.get("expires_in", 3599)) - 60)
    return data["access_token"]


def normalize_phone(phone: str) -> str:
    digits = "".join(ch for ch in phone if ch.isdigit())
    if digits.startswith("0") and len(digits) == 10:
        digits = "254" + digits[1:]
    elif len(digits) == 9:
        digits = "254" + digits
    if not (digits.startswith("254") and len(digits) == 12):
        raise MpesaError("Enter a valid Safaricom number, e.g. 0712345678")
    return digits


def stk_push(*, branch, phone: str, amount: Decimal, account_reference: str) -> MpesaTransaction:
    cfg = _cfg()
    phone = normalize_phone(phone)
    amount_int = int(Decimal(amount).quantize(Decimal("1")))
    if amount_int < 1:
        raise MpesaError("Amount must be at least KSh 1")
    ts = datetime.now().strftime("%Y%m%d%H%M%S")
    password = base64.b64encode(f"{cfg['SHORTCODE']}{cfg['PASSKEY']}{ts}".encode()).decode()
    body = {
        "BusinessShortCode": cfg["SHORTCODE"], "Password": password, "Timestamp": ts,
        "TransactionType": cfg["TRANSACTION_TYPE"], "Amount": amount_int, "PartyA": phone,
        "PartyB": branch.mpesa_till or cfg["SHORTCODE"], "PhoneNumber": phone,
        "CallBackURL": f"{cfg['CALLBACK_BASE_URL']}/api/payments/mpesa/callback/{cfg['CALLBACK_SECRET']}/",
        "AccountReference": account_reference[:12], "TransactionDesc": "Taifa payment",
    }
    r = requests.post(f"{BASE[cfg['ENV']]}/mpesa/stkpush/v1/processrequest", json=body,
                      headers={"Authorization": f"Bearer {_token()}"}, timeout=20)
    data = r.json() if r.content else {}
    if r.status_code != 200 or data.get("ResponseCode") != "0":
        raise MpesaError(data.get("errorMessage") or data.get("ResponseDescription") or "STK push failed")
    return MpesaTransaction.objects.create(
        branch=branch, kind=MpesaTransaction.Kind.STK, merchant_request_id=data.get("MerchantRequestID", ""),
        checkout_request_id=data["CheckoutRequestID"], phone=phone[-4:].rjust(12, "*"), amount=amount_int,
        account_reference=account_reference, raw={"request_response": data},
    )


def handle_stk_callback(payload: dict) -> MpesaTransaction | None:
    cb = (payload.get("Body") or {}).get("stkCallback") or {}
    checkout_id = cb.get("CheckoutRequestID")
    if not checkout_id:
        return None
    with transaction.atomic():
        txn = MpesaTransaction.objects.select_for_update().filter(checkout_request_id=checkout_id).first()
        if txn is None:
            log.warning("STK callback for unknown CheckoutRequestID %s", checkout_id)
            return None
        if txn.status != MpesaTransaction.Status.PENDING:
            return txn  # duplicate callback — idempotent
        items = {i.get("Name"): i.get("Value") for i in (cb.get("CallbackMetadata") or {}).get("Item", [])}
        txn.result_code = str(cb.get("ResultCode", ""))
        txn.result_desc = str(cb.get("ResultDesc", ""))[:200]
        txn.raw = {**txn.raw, "callback": payload}
        if txn.result_code == "0":
            txn.status = MpesaTransaction.Status.CONFIRMED
            txn.mpesa_receipt_number = items.get("MpesaReceiptNumber")
            if items.get("Amount") is not None:
                txn.amount = Decimal(str(items["Amount"]))
        else:
            txn.status = MpesaTransaction.Status.FAILED
        try:
            txn.save()
        except IntegrityError:
            log.error("Duplicate M-Pesa receipt %s", txn.mpesa_receipt_number)
            raise
    apply_mpesa_result(txn)
    return txn


def handle_c2b_confirmation(payload: dict, branch=None) -> MpesaTransaction:
    receipt = payload.get("TransID")
    if not receipt:
        raise MpesaError("TransID missing")
    existing = MpesaTransaction.objects.filter(mpesa_receipt_number=receipt).first()
    if existing:
        return existing
    try:
        when = datetime.strptime(str(payload.get("TransTime")), "%Y%m%d%H%M%S")
    except ValueError:
        when = None
    from django.utils import timezone
    txn = MpesaTransaction.objects.create(
        branch=branch, kind=MpesaTransaction.Kind.C2B, mpesa_receipt_number=receipt,
        amount=Decimal(str(payload.get("TransAmount", "0"))), status=MpesaTransaction.Status.CONFIRMED,
        phone=str(payload.get("MSISDN", ""))[-4:].rjust(12, "*"),
        payer_name=" ".join(filter(None, [payload.get("FirstName"), payload.get("LastName")]))[:100],
        account_reference=str(payload.get("BillRefNumber", ""))[:40],
        transaction_time=timezone.make_aware(when) if when else None, raw=payload,
    )
    apply_mpesa_result(txn)
    return txn
