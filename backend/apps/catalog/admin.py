from django.contrib import admin

from .models import (
    BranchProduct, PriceHistory, PriceList, PriceListItem, Product, ProductCategory, ProductPackaging,
    ProductServing, Recipe, RecipeIngredient, RecipeVersion, TaxRate, Unit,
)


@admin.register(Unit)
class UnitAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "dimension")


@admin.register(TaxRate)
class TaxRateAdmin(admin.ModelAdmin):
    list_display = ("name", "code", "rate")


@admin.register(ProductCategory)
class ProductCategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "parent", "department_kind", "sort")


class PackagingInline(admin.TabularInline):
    model = ProductPackaging
    extra = 0


class ServingInline(admin.TabularInline):
    model = ProductServing
    extra = 0
    exclude = ("id",)


class BranchProductInline(admin.TabularInline):
    model = BranchProduct
    extra = 0
    readonly_fields = ("avg_cost",)


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ("name", "sku", "category", "kind", "base_unit", "is_active")
    list_filter = ("category", "kind", "is_active")
    search_fields = ("name", "sku")
    inlines = [PackagingInline, ServingInline, BranchProductInline]


class PriceItemInline(admin.TabularInline):
    model = PriceListItem
    extra = 0
    autocomplete_fields = ("serving",)


@admin.register(ProductServing)
class ProductServingAdmin(admin.ModelAdmin):
    search_fields = ("product__name", "name")
    list_display = ("__str__", "qty_in_base", "is_default")


@admin.register(PriceList)
class PriceListAdmin(admin.ModelAdmin):
    list_display = ("name", "branch", "is_default", "version")
    readonly_fields = ("version",)
    inlines = [PriceItemInline]


@admin.register(PriceHistory)
class PriceHistoryAdmin(admin.ModelAdmin):
    list_display = ("effective_at", "branch", "serving", "old_price", "new_price")

    def has_change_permission(self, request, obj=None):
        return False


class IngredientInline(admin.TabularInline):
    model = RecipeIngredient
    extra = 0
    autocomplete_fields = ("ingredient",)


@admin.action(description="Activate selected version (retires the current one)")
def activate(modeladmin, request, queryset):
    for v in queryset:
        v.activate()


@admin.register(RecipeVersion)
class RecipeVersionAdmin(admin.ModelAdmin):
    list_display = ("__str__", "status", "activated_at")
    list_filter = ("status",)
    inlines = [IngredientInline]
    actions = [activate]
    readonly_fields = ("status", "activated_at")

    def get_inline_instances(self, request, obj=None):
        if obj and obj.status != RecipeVersion.Status.DRAFT:
            return []  # published versions are immutable; create a new version instead
        return super().get_inline_instances(request, obj)


@admin.register(Recipe)
class RecipeAdmin(admin.ModelAdmin):
    list_display = ("product",)
