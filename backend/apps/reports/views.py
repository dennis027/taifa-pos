from datetime import timedelta
from decimal import Decimal

from django.db.models import Count, F, Q, Sum
from django.utils import timezone
from django.utils.dateparse import parse_date
from rest_framework import permissions
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from apps.cash.models import CashierShift, Expense
from apps.core.api import branch_for, csv_response, require_perm
from apps.inventory.models import InventoryBalance, MovementType, StockMovement, WastageLine
from apps.inventory.services import avg_cost
from apps.sales.models import Order, OrderLine, Payment
from apps.sync.models import SyncAlert

ZERO = Decimal("0")


def _range(request, branch):
    p = request.query_params
    today = branch.business_day_for()
    start = parse_date(p.get("from") or p.get("date") or "") or today
    end = parse_date(p.get("to") or p.get("date") or "") or start
    return start, end


def _d(v):
    return str((v or ZERO).quantize(Decimal("0.01")))


@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated, require_perm("reports.view")])
def sales_summary(request):
    """Daily/weekly/monthly sales: ?from=YYYY-MM-DD&to=YYYY-MM-DD (business days, inclusive)."""
    branch = branch_for(request)
    start, end = _range(request, branch)
    orders = Order.objects.filter(branch=branch, business_day__range=(start, end)).exclude(status="cancelled")
    lines = OrderLine.objects.filter(order__in=orders, status="active")
    payments = Payment.objects.filter(order__in=orders).exclude(status__in=["failed", "reversed"])

    revenue = lines.aggregate(s=Sum("line_total"))["s"] or ZERO
    cost = lines.aggregate(s=Sum("cost_amount"))["s"] or ZERO
    tax = lines.aggregate(s=Sum("tax_amount"))["s"] or ZERO
    wastage = WastageLine.objects.filter(wastage__branch=branch, wastage__business_day__range=(start, end)).aggregate(
        s=Sum("cost_value"))["s"] or ZERO
    expenses = Expense.objects.filter(branch=branch, business_day__range=(start, end)).exclude(
        status="rejected").aggregate(s=Sum("amount"))["s"] or ZERO
    by_dept = lines.values(kind=F("product__category__department_kind")).annotate(s=Sum("line_total"))
    top = (lines.values("product_id", name=F("product__name")).annotate(qty=Sum("qty"), revenue=Sum("line_total"),
                                                                         cost=Sum("cost_amount"))
           .order_by("-revenue")[:20])
    by_method = payments.values("method", "status").annotate(s=Sum("amount"), n=Count("id"))
    by_order_opener = (orders.values("opened_by_id", name=F("opened_by__full_name"), username=F("opened_by__username"))
                  .annotate(total=Sum("total"), n=Count("id")).order_by("-total"))
    by_day = orders.values("business_day").annotate(s=Sum("total"), n=Count("id")).order_by("business_day")
    voided = OrderLine.objects.filter(order__branch=branch, order__business_day__range=(start, end), status="voided")
    data = {
        "branch": branch.code, "from": start.isoformat(), "to": end.isoformat(),
        "revenue": _d(revenue), "tax": _d(tax), "net_of_tax": _d(revenue - tax),
        "cost_of_sales": _d(cost), "gross_profit_estimate": _d(revenue - tax - cost),
        "wastage_cost": _d(wastage), "expenses": _d(expenses),
        "net_operating_profit_estimate": _d(revenue - tax - cost - wastage - expenses),
        "orders": orders.count(),
        "open_orders": orders.filter(status__in=["open", "partially_paid", "awaiting_verification"]).count(),
        "outstanding_balance": _d(orders.filter(status__in=["open", "partially_paid", "awaiting_verification"])
                                  .aggregate(s=Sum("balance"))["s"]),
        "discounts": _d(lines.aggregate(s=Sum("discount_amount"))["s"]),
        "voids": {"count": voided.count(), "value": _d(voided.aggregate(s=Sum("line_total"))["s"])},
        "by_department": [{"department": r["kind"], "revenue": _d(r["s"])} for r in by_dept],
        "by_payment_method": [{"method": r["method"], "status": r["status"], "amount": _d(r["s"]), "count": r["n"]}
                              for r in by_method],
        "by_order_opener": [{"user_id": str(r["opened_by_id"]), "name": r["name"] or r["username"], "order_value": _d(r["total"]),
                     "orders_opened": r["n"]} for r in by_order_opener],
        "by_day": [{"business_day": r["business_day"].isoformat(), "total": _d(r["s"]), "orders": r["n"]}
                   for r in by_day],
        "top_products": [{"product_id": str(r["product_id"]), "name": r["name"], "qty": str(r["qty"].normalize()),
                          "revenue": _d(r["revenue"]), "cost": _d(r["cost"])} for r in top],
    }
    if request.query_params.get("format") == "csv":
        return csv_response(f"product-sales-{start}-{end}.csv", ["product", "qty", "revenue", "cost"],
                            [(r["name"], r["qty"], r["revenue"], r["cost"]) for r in data["top_products"]])
    return Response(data)


@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated, require_perm("reports.view")])
def dashboard(request):
    branch = branch_for(request)
    today = branch.business_day_for()
    week_start = today - timedelta(days=today.weekday())
    month_start = today.replace(day=1)

    def total(start):
        return _d(Order.objects.filter(branch=branch, business_day__range=(start, today)).exclude(
            status="cancelled").aggregate(s=Sum("total"))["s"])

    balances = InventoryBalance.objects.filter(location__branch=branch).select_related("product", "location")
    stock_value = ZERO
    low = []
    for b in balances:
        stock_value += max(b.qty_on_hand, ZERO) * avg_cost(branch, b.product)
        if b.product.min_stock and b.qty_on_hand <= b.product.min_stock:
            low.append({"product": b.product.name, "location": b.location.name, "qty": str(b.qty_on_hand.normalize())})
    since = today - timedelta(days=30)
    moved = set(StockMovement.objects.filter(branch=branch, business_day__gte=since,
                                             movement_type__in=[MovementType.SALE, MovementType.RECIPE_CONSUMPTION])
                .values_list("product_id", flat=True))
    slow = [b.product.name for b in balances if b.qty_on_hand > 0 and b.product_id not in moved][:20]
    return Response({
        "business_day": today.isoformat(),
        "sales_today": total(today), "sales_week": total(week_start), "sales_month": total(month_start),
        "stock_value": _d(stock_value), "low_stock": low[:50], "slow_movers_30d": slow,
        "shifts_awaiting_review": CashierShift.objects.filter(branch=branch, status="closed").count(),
        "open_alerts": SyncAlert.objects.filter(branch=branch, resolved=False).count(),
        "critical_alerts": SyncAlert.objects.filter(branch=branch, resolved=False, severity="critical").count(),
    })


# --- Analytics -------------------------------------------------------------------

def _period_stats(branch, start, end) -> dict:
    orders = Order.objects.filter(branch=branch, business_day__range=(start, end)).exclude(status="cancelled")
    lines = OrderLine.objects.filter(order__in=orders, status="active")
    agg = lines.aggregate(rev=Sum("line_total"), cost=Sum("cost_amount"), tax=Sum("tax_amount"),
                          disc=Sum("discount_amount"), items=Sum("qty"))
    revenue = agg["rev"] or ZERO
    n_orders = orders.filter(total__gt=0).count()
    wastage = WastageLine.objects.filter(wastage__branch=branch, wastage__business_day__range=(start, end)).aggregate(
        s=Sum("cost_value"))["s"] or ZERO
    return {
        "revenue": revenue, "orders": n_orders,
        "avg_ticket": (revenue / n_orders).quantize(Decimal("0.01")) if n_orders else ZERO,
        "gross_profit": revenue - (agg["tax"] or ZERO) - (agg["cost"] or ZERO),
        "items_sold": agg["items"] or ZERO, "discounts": agg["disc"] or ZERO, "wastage": wastage,
        "voids": OrderLine.objects.filter(order__branch=branch, order__business_day__range=(start, end),
                                          status="voided").count(),
    }


@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated, require_perm("reports.view")])
def analytics(request):
    """Analytics for business days ?from=&to= (inclusive), compared with the preceding period of equal length."""
    from apps.core.models import NAIROBI
    from apps.inventory.models import StockCountLine
    from django.db.models.functions import ExtractHour

    branch = branch_for(request)
    start, end = _range(request, branch)
    if end < start:
        start, end = end, start
    if (end - start).days > 366:
        start = end - timedelta(days=366)
    days = (end - start).days + 1
    prev_end = start - timedelta(days=1)
    prev_start = prev_end - timedelta(days=days - 1)

    cur, prev = _period_stats(branch, start, end), _period_stats(branch, prev_start, prev_end)
    orders = Order.objects.filter(branch=branch, business_day__range=(start, end)).exclude(status="cancelled")
    lines = OrderLine.objects.filter(order__in=orders, status="active")

    by_day = {r["order__business_day"]: r for r in lines.values("order__business_day").annotate(
        rev=Sum("line_total"), cost=Sum("cost_amount"), tax=Sum("tax_amount"))}
    orders_by_day = dict(orders.filter(total__gt=0).values_list("business_day").annotate(n=Count("id")))
    daily = []
    for i in range(days):
        d = start + timedelta(days=i)
        r = by_day.get(d)
        rev = r["rev"] if r else ZERO
        daily.append({"day": d.isoformat(), "revenue": _d(rev), "orders": orders_by_day.get(d, 0),
                      "gross_profit": _d(rev - (r["tax"] or ZERO) - (r["cost"] or ZERO)) if r else "0.00"})

    hourly = {h: ZERO for h in range(24)}
    for r in lines.annotate(h=ExtractHour("added_at", tzinfo=NAIROBI)).values("h").annotate(s=Sum("line_total")):
        hourly[r["h"]] = r["s"] or ZERO

    payments = (Payment.objects.filter(order__in=orders, status="confirmed").values("method")
                .annotate(s=Sum("amount"), n=Count("id")))
    pending = Payment.objects.filter(order__in=orders, status__in=["pending", "unverified"]).aggregate(
        s=Sum("amount"), n=Count("id"))

    top = (lines.values("product_id", name=F("product__name"), category=F("product__category__name"))
           .annotate(qty=Sum("qty"), revenue=Sum("line_total"), cost=Sum("cost_amount"), tax=Sum("tax_amount"))
           .order_by("-revenue")[:10])
    categories = (lines.values(name=F("product__category__name"), dept=F("product__category__department_kind"))
                  .annotate(revenue=Sum("line_total")).order_by("-revenue"))

    staff_by_id = {}
    opened = (orders.values("opened_by_id", full=F("opened_by__full_name"), username=F("opened_by__username"))
              .annotate(order_value=Sum("total"), orders_opened=Count("id")))
    for r in opened:
        staff_by_id[r["opened_by_id"]] = {
            "user_id": r["opened_by_id"], "name": r["full"] or r["username"],
            "order_value_opened": r["order_value"] or ZERO, "orders_opened": r["orders_opened"],
            "items_entered": ZERO, "discounts_on_active_lines": ZERO,
            "confirmed_collections": ZERO, "confirmed_payments": 0,
        }
    line_activity = (OrderLine.objects.filter(order__in=orders)
                     .values("added_by_id", full=F("added_by__full_name"), username=F("added_by__username"))
                     .annotate(items=Sum("qty"), discounts=Sum("discount_amount", filter=Q(status=OrderLine.Status.ACTIVE))))
    for r in line_activity:
        row = staff_by_id.setdefault(r["added_by_id"], {
            "user_id": r["added_by_id"], "name": r["full"] or r["username"],
            "order_value_opened": ZERO, "orders_opened": 0, "items_entered": ZERO,
            "discounts_on_active_lines": ZERO, "confirmed_collections": ZERO, "confirmed_payments": 0,
        })
        row["items_entered"] = r["items"] or ZERO
        row["discounts_on_active_lines"] = r["discounts"] or ZERO
    collections = (Payment.objects.filter(order__in=orders, status=Payment.Status.CONFIRMED)
                   .values("received_by_id", full=F("received_by__full_name"), username=F("received_by__username"))
                   .annotate(amount=Sum("amount"), payments=Count("id")))
    for r in collections:
        row = staff_by_id.setdefault(r["received_by_id"], {
            "user_id": r["received_by_id"], "name": r["full"] or r["username"],
            "order_value_opened": ZERO, "orders_opened": 0, "items_entered": ZERO,
            "discounts_on_active_lines": ZERO, "confirmed_collections": ZERO, "confirmed_payments": 0,
        })
        row["confirmed_collections"] = r["amount"] or ZERO
        row["confirmed_payments"] = r["payments"]
    staff = [{**r,
              "order_value_opened": _d(r["order_value_opened"]),
             "items_entered": str(r["items_entered"].normalize()) if r["items_entered"] else "0",
              "discounts_on_active_lines": _d(r["discounts_on_active_lines"]),
              "confirmed_collections": _d(r["confirmed_collections"])}
             for r in sorted(staff_by_id.values(), key=lambda row: row["confirmed_collections"], reverse=True)]

    wastage_by_reason = (WastageLine.objects.filter(wastage__branch=branch, wastage__business_day__range=(start, end))
                         .values("reason").annotate(value=Sum("cost_value"), n=Count("id")).order_by("-value"))
    variance = ZERO
    for cl in StockCountLine.objects.filter(session__branch=branch, session__status="approved",
                                            session__business_day__range=(start, end)):
        variance += (cl.variance_qty or ZERO) * cl.unit_cost

    def pct(a, b):
        return None if not b else round(float((Decimal(a) - Decimal(b)) / Decimal(b) * 100), 1)

    return Response({
        "branch": branch.code, "from": start.isoformat(), "to": end.isoformat(), "days": days,
        "previous": {"from": prev_start.isoformat(), "to": prev_end.isoformat()},
        "kpis": {k: {"value": _d(v) if isinstance(v, Decimal) else v,
                     "previous": _d(prev[k]) if isinstance(prev[k], Decimal) else prev[k],
                     "change_pct": pct(v, prev[k])} for k, v in cur.items()},
        "daily": daily,
        "hourly": [{"hour": h, "revenue": _d(v)} for h, v in hourly.items()],
        "payment_mix": [{"method": r["method"], "amount": _d(r["s"]), "count": r["n"]} for r in payments],
        "payments_unverified": {"amount": _d(pending["s"]), "count": pending["n"] or 0},
        "departments": [{"department": r["dept"], "revenue": _d(r["revenue"])} for r in
                        lines.values(dept=F("product__category__department_kind")).annotate(revenue=Sum("line_total"))
                        .order_by("-revenue")],
        "categories": [{"name": r["name"], "department": r["dept"], "revenue": _d(r["revenue"])} for r in categories],
        "top_products": [{
            "product_id": str(r["product_id"]), "name": r["name"], "category": r["category"],
            "qty": str(r["qty"].normalize()), "revenue": _d(r["revenue"]), "cost": _d(r["cost"]),
            "margin_pct": round(float((r["revenue"] - r["tax"] - r["cost"]) / (r["revenue"] - r["tax"]) * 100), 1)
            if r["revenue"] and r["revenue"] - r["tax"] else None,
        } for r in top],
        "staff": staff,
        "losses": {
            "wastage_total": _d(cur["wastage"]),
            "wastage_by_reason": [{"reason": r["reason"], "value": _d(r["value"]), "count": r["n"]}
                                  for r in wastage_by_reason],
            "count_variance_value": _d(variance), "voids": cur["voids"],
        },
    })
