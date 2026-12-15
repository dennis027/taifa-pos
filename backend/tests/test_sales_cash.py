from decimal import Decimal

from apps.accounts.models import ApprovalRecord
from apps.cash import services as cash
from apps.core.ids import uuid7
from apps.sales import mpesa
from apps.sales import services as sales
from apps.sales.models import Payment
from apps.sync.models import SyncAlert

from .conftest import ctx, stock


def test_split_payment_cash_and_unverified_mpesa_then_c2b_confirms(world):
    w = world
    stock(w, w.counter, w.tusker, 100)
    c = ctx(w)
    shift = cash.open_shift(c, shift_id=uuid7(), number="S1", opening_float=1000)
    order = sales.open_order(c, order_id=uuid7(), number="N1", shift=shift)
    sales.add_line(c, order, line_id=uuid7(), serving=w.tusker_btl, qty=9)
    order.refresh_from_db()
    assert order.total == Decimal("3150.00")
    sales.add_payment(c, order, payment_id=uuid7(), method="cash", amount=1150, tendered=1200, change_given=50,
                      shift=shift)
    p2 = sales.add_payment(c, order, payment_id=uuid7(), method="mpesa", amount=2000, reference="rkl7x2abc",
                           shift=shift)
    order.refresh_from_db()
    # Never treat an unconfirmed M-Pesa payment as paid.
    assert p2.status == Payment.Status.UNVERIFIED
    assert order.status == "awaiting_verification" and order.paid_total == Decimal("1150")
    mpesa.handle_c2b_confirmation({"TransID": "RKL7X2ABC", "TransAmount": "2000.00", "MSISDN": "254712345678",
                                   "TransTime": "20261201211500"}, branch=w.branch)
    order.refresh_from_db()
    p2.refresh_from_db()
    assert p2.status == Payment.Status.CONFIRMED
    assert order.status == "paid" and order.balance == 0
    # duplicate C2B notification is idempotent
    mpesa.handle_c2b_confirmation({"TransID": "RKL7X2ABC", "TransAmount": "2000.00"}, branch=w.branch)


def test_mpesa_code_cannot_be_used_twice(world):
    w = world
    c = ctx(w)
    mpesa.handle_c2b_confirmation({"TransID": "QWE123", "TransAmount": "350"}, branch=w.branch)
    o1 = sales.open_order(c, order_id=uuid7(), number="N1")
    sales.add_line(c, o1, line_id=uuid7(), serving=w.tusker_btl, qty=1)
    p1 = sales.add_payment(c, o1, payment_id=uuid7(), method="mpesa", amount=350, reference="QWE123")
    o2 = sales.open_order(c, order_id=uuid7(), number="N2")
    sales.add_line(c, o2, line_id=uuid7(), serving=w.tusker_btl, qty=1)
    p2 = sales.add_payment(c, o2, payment_id=uuid7(), method="mpesa", amount=350, reference="QWE123")
    assert p1.status == "confirmed" and p2.status == "unverified"
    assert SyncAlert.objects.filter(kind="mpesa_unverified").exists()


def test_stk_callback_confirms_pending_payment(world, settings):
    w = world
    from apps.sales.models import MpesaTransaction
    txn = MpesaTransaction.objects.create(branch=w.branch, kind="stk", checkout_request_id="ws_CO_1", amount=350)
    c = ctx(w)
    o = sales.open_order(c, order_id=uuid7(), number="N1")
    sales.add_line(c, o, line_id=uuid7(), serving=w.tusker_btl, qty=1)
    p = sales.add_payment(c, o, payment_id=uuid7(), method="mpesa", amount=350, reference="ws_CO_1")
    assert p.status == "pending"
    cb = {"Body": {"stkCallback": {"CheckoutRequestID": "ws_CO_1", "ResultCode": 0, "ResultDesc": "ok",
                                   "CallbackMetadata": {"Item": [{"Name": "MpesaReceiptNumber", "Value": "RX1"},
                                                                 {"Name": "Amount", "Value": 350}]}}}}
    mpesa.handle_stk_callback(cb)
    mpesa.handle_stk_callback(cb)  # duplicate callback ignored
    p.refresh_from_db()
    o.refresh_from_db()
    assert p.status == "confirmed" and p.reference == "RX1" and o.status == "paid"


def test_shift_expected_cash_formula(world):
    w = world
    stock(w, w.counter, w.tusker, 100)
    c = ctx(w)
    shift = cash.open_shift(c, shift_id=uuid7(), number="S1", opening_float=7000)
    order = sales.open_order(c, order_id=uuid7(), number="N1", shift=shift)
    sales.add_line(c, order, line_id=uuid7(), serving=w.tusker_btl, qty=10)
    sales.add_payment(c, order, payment_id=uuid7(), method="cash", amount=3500, shift=shift)
    approval = ApprovalRecord.objects.create(branch=w.branch, permission_code="cash.withdrawal",
                                             requested_by=w.cashier, approved_by=w.manager, subject_type="shift",
                                             subject_id=str(shift.pk), approver_was_authorized=True)
    cash.drawer_movement(c, shift, movement_id=uuid7(), kind="withdrawal", amount=2000, approval_id=approval.pk)
    cash.drawer_movement(ctx(w, w.manager), shift, movement_id=uuid7(), kind="expense", amount=300,
                         note="Ice", category="supplies")
    # Expected = 7000 + 3500 - 2000 - 300 = 8200
    assert cash.expected_cash(shift) == Decimal("8200")
    cash.close_shift(c, shift, counted_cash=8100, explanation="Gave wrong change")
    shift.refresh_from_db()
    assert shift.difference == Decimal("-100") and shift.status == "closed"
    assert SyncAlert.objects.filter(kind="cash_difference").exists()
    # cashier cannot approve own shift; manager can
    import pytest
    with pytest.raises(cash.ShiftError):
        cash.review_shift(shift, reviewer=w.cashier, approve=True)
    cash.review_shift(shift, reviewer=w.manager, approve=True)


def test_shift_cannot_close_with_unsettled_orders(world):
    import pytest

    w = world
    c = ctx(w)
    shift = cash.open_shift(c, shift_id=uuid7(), number="S-open-order", opening_float=0)
    order = sales.open_order(c, order_id=uuid7(), number="N-open-order", shift=shift)
    with pytest.raises(cash.ShiftError, match="1 order"):
        cash.close_shift(c, shift, counted_cash=0)

    sales.add_line(c, order, line_id=uuid7(), serving=w.tusker_btl, qty=1)
    sales.add_payment(c, order, payment_id=uuid7(), method="cash", amount=100, shift=shift)
    order.refresh_from_db()
    # A partially paid order also prevents close.
    with pytest.raises(cash.ShiftError, match="1 order"):
        cash.close_shift(c, shift, counted_cash=100)
    # Pending M-Pesa covering the remainder is still unsettled until Safaricom confirms it.
    sales.add_payment(c, order, payment_id=uuid7(), method="mpesa", amount=250, reference="manual-code", shift=shift)
    order.refresh_from_db()
    assert order.status == "awaiting_verification"
    with pytest.raises(cash.ShiftError, match="1 order"):
        cash.close_shift(c, shift, counted_cash=100)


def test_closed_shift_rejects_late_cash_payment_but_keeps_mpesa_callback(world):
    import pytest

    from apps.sales.models import MpesaTransaction

    w = world
    c = ctx(w)
    shift = cash.open_shift(c, shift_id=uuid7(), number="S-closed", opening_float=0)
    order = sales.open_order(c, order_id=uuid7(), number="N-closed", shift=shift)
    sales.add_line(c, order, line_id=uuid7(), serving=w.tusker_btl, qty=1)
    sales.add_payment(c, order, payment_id=uuid7(), method="cash", amount=350, shift=shift)
    cash.close_shift(c, shift, counted_cash=350)
    late_order = sales.open_order(c, order_id=uuid7(), number="N-late")
    sales.add_line(c, late_order, line_id=uuid7(), serving=w.tusker_btl, qty=1)
    with pytest.raises(cash.ShiftError, match="closed"):
        sales.add_payment(c, late_order, payment_id=uuid7(), method="cash", amount=350, shift=shift)

    # A pending M-Pesa add-on can be confirmed after close without changing drawer cash.
    txn = MpesaTransaction.objects.create(branch=w.branch, kind="stk", checkout_request_id="ws_CO_LATE", amount=50,
                                          status=MpesaTransaction.Status.PENDING)
    pending = sales.add_payment(c, order, payment_id=uuid7(), method="mpesa", amount=50,
                                reference="ws_CO_LATE")
    txn.status = MpesaTransaction.Status.CONFIRMED
    txn.save(update_fields=["status"])
    sales.apply_mpesa_result(txn)
    pending.refresh_from_db()
    assert pending.status == Payment.Status.CONFIRMED
    assert cash.expected_cash(shift) == Decimal("350")


def test_one_open_shift_per_cashier(world):
    import pytest
    c = ctx(world)
    cash.open_shift(c, shift_id=uuid7(), number="S1", opening_float=0)
    with pytest.raises(cash.ShiftError):
        cash.open_shift(c, shift_id=uuid7(), number="S2", opening_float=0)


def test_discount_above_limit_raises_alert_unless_approved(world):
    import pytest

    from apps.sales.services import SalesError

    w = world
    c = ctx(w)
    order = sales.open_order(c, order_id=uuid7(), number="N1")
    sales.add_line(c, order, line_id=uuid7(), serving=w.tusker_btl, qty=1, discount_amount=10)  # 2.9% ok (limit 5)
    assert not SyncAlert.objects.filter(kind="discount_limit").exists()
    with pytest.raises(SalesError, match="manager approval"):
        sales.add_line(c, order, line_id=uuid7(), serving=w.tusker_btl, qty=1, discount_amount=100)  # 28%
    assert not SyncAlert.objects.filter(kind="discount_limit").exists()
    approval = ApprovalRecord.objects.create(branch=w.branch, permission_code="sales.discount.unlimited",
                                             requested_by=w.cashier, approved_by=w.manager, subject_type="order",
                                             subject_id=str(order.pk), approver_was_authorized=True)
    sales.add_line(c, order, line_id=uuid7(), serving=w.tusker_btl, qty=1, discount_amount=100,
                   approval_id=approval.pk)
    assert not SyncAlert.objects.filter(kind="discount_limit").exists()


def test_void_after_payment_needs_approval(world):
    import pytest

    w = world
    from apps.sales.services import SalesError

    c = ctx(w)
    order = sales.open_order(c, order_id=uuid7(), number="N1")
    l1 = sales.add_line(c, order, line_id=uuid7(), serving=w.tusker_btl, qty=2)
    sales.void_line(c, sales.add_line(c, order, line_id=uuid7(), serving=w.tusker_btl, qty=1), reason="mistake")
    assert not SyncAlert.objects.filter(kind="revoked_user_action").exists()  # before payment: free
    shift = cash.open_shift(c, shift_id=uuid7(), number="S-void", opening_float=0)
    sales.add_payment(c, order, payment_id=uuid7(), method="cash", amount=100, shift=shift)
    with pytest.raises(SalesError, match="manager approval"):
        sales.void_line(c, l1, reason="after pay")
    l1.refresh_from_db()
    assert l1.status == "active"
    assert not SyncAlert.objects.filter(kind="revoked_user_action").exists()
