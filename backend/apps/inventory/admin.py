from django.contrib import admin

from .models import GoodsReceivedNote, GRNLine, InventoryBalance, StockMovement, StockSession, Supplier, Wastage


class ReadOnly(admin.ModelAdmin):
    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_add_permission(self, request):
        return False


@admin.register(StockMovement)
class StockMovementAdmin(ReadOnly):
    list_display = ("occurred_at", "location", "product", "movement_type", "qty", "unit_cost", "source_type", "actor")
    list_filter = ("branch", "location", "movement_type")
    search_fields = ("product__name", "source_id")
    date_hierarchy = "occurred_at"


@admin.register(InventoryBalance)
class InventoryBalanceAdmin(ReadOnly):
    list_display = ("location", "product", "qty_on_hand", "last_movement_at")
    list_filter = ("location",)
    search_fields = ("product__name",)


@admin.register(Supplier)
class SupplierAdmin(admin.ModelAdmin):
    list_display = ("name", "contact_person", "phone", "kra_pin", "is_active")
    search_fields = ("name",)


class GRNLineInline(admin.TabularInline):
    model = GRNLine
    extra = 0

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(GoodsReceivedNote)
class GRNAdmin(ReadOnly):
    list_display = ("number", "branch", "location", "supplier", "received_by", "received_at")
    inlines = [GRNLineInline]


@admin.register(Wastage)
class WastageAdmin(ReadOnly):
    list_display = ("occurred_at", "location", "recorded_by", "status", "note")
    list_filter = ("status", "location")


@admin.register(StockSession)
class StockSessionAdmin(ReadOnly):
    list_display = ("business_day", "location", "kind", "status", "counted_by", "reviewed_by")
    list_filter = ("status", "kind", "location")
