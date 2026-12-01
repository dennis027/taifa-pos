from django.contrib import admin

from .models import MpesaTransaction, Order, OrderLine, Payment, Receipt


class RO:
    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_add_permission(self, request, obj=None):
        return False


class LineInline(RO, admin.TabularInline):
    model = OrderLine
    fields = ("description", "qty", "unit_price", "discount_amount", "line_total", "status", "added_by", "added_at")


class PaymentInline(RO, admin.TabularInline):
    model = Payment
    fields = ("method", "amount", "status", "reference", "received_by", "occurred_at")


@admin.register(Order)
class OrderAdmin(RO, admin.ModelAdmin):
    list_display = ("number", "business_day", "order_type", "table_label", "status", "total", "paid_total",
                    "opened_by")
    list_filter = ("branch", "status", "business_day")
    search_fields = ("number", "table_label", "customer_name")
    inlines = [LineInline, PaymentInline]


@admin.register(Payment)
class PaymentAdmin(RO, admin.ModelAdmin):
    list_display = ("occurred_at", "order", "method", "amount", "status", "reference", "received_by")
    list_filter = ("method", "status")
    search_fields = ("reference", "order__number")


@admin.register(MpesaTransaction)
class MpesaAdmin(RO, admin.ModelAdmin):
    list_display = ("created_at", "kind", "mpesa_receipt_number", "amount", "status", "payment")
    list_filter = ("kind", "status")
    search_fields = ("mpesa_receipt_number", "checkout_request_id")


@admin.register(Receipt)
class ReceiptAdmin(RO, admin.ModelAdmin):
    list_display = ("number", "order", "kind", "issued_by", "issued_at")
