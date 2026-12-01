from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.utils import timezone

from apps.core.ids import uuid7
from apps.core.models import Branch, Organization, StockLocation, TimeStamped

QTY = {"max_digits": 18, "decimal_places": 4}
MONEY = {"max_digits": 14, "decimal_places": 2}


class Unit(TimeStamped):
    class Dimension(models.TextChoices):
        COUNT = "count"
        VOLUME = "volume"
        MASS = "mass"

    code = models.CharField(max_length=12, unique=True)
    name = models.CharField(max_length=40)
    dimension = models.CharField(max_length=10, choices=Dimension.choices)

    def __str__(self):
        return self.code


class TaxRate(TimeStamped):
    organization = models.ForeignKey(Organization, on_delete=models.PROTECT)
    name = models.CharField(max_length=50)
    code = models.CharField(max_length=5, help_text="eTIMS tax class, e.g. A / B / E")
    rate = models.DecimalField(max_digits=5, decimal_places=2, help_text="Percent, prices are tax-inclusive")

    def __str__(self):
        return f"{self.name} ({self.rate}%)"


class ProductCategory(TimeStamped):
    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    organization = models.ForeignKey(Organization, on_delete=models.PROTECT)
    parent = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True)
    name = models.CharField(max_length=80)
    department_kind = models.CharField(max_length=20, default="bar")
    sort = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["sort", "name"]
        verbose_name_plural = "product categories"

    def __str__(self):
        return self.name


class Product(TimeStamped):
    class Kind(models.TextChoices):
        STOCK_ITEM = "stock_item", "Stock item (sold as-is, e.g. beer)"
        MENU_ITEM = "menu_item", "Menu item (made from a recipe)"
        INGREDIENT = "ingredient", "Ingredient (not sold directly)"
        SERVICE = "service", "Service / non-stock"

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    organization = models.ForeignKey(Organization, on_delete=models.PROTECT)
    category = models.ForeignKey(ProductCategory, on_delete=models.PROTECT, related_name="products")
    sku = models.CharField(max_length=40)
    name = models.CharField(max_length=150)
    description = models.TextField(blank=True)
    kind = models.CharField(max_length=20, choices=Kind.choices, default=Kind.STOCK_ITEM)
    base_unit = models.ForeignKey(Unit, on_delete=models.PROTECT, related_name="+",
                                  help_text="Smallest unit stock is counted in (bottle, ml, g, pc)")
    tax_rate = models.ForeignKey(TaxRate, on_delete=models.PROTECT, null=True, blank=True)
    image = models.ImageField(upload_to="products/", blank=True)
    min_stock = models.DecimalField(**QTY, default=0, help_text="Base units")
    max_stock = models.DecimalField(**QTY, default=0, help_text="Base units")
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["organization", "sku"], name="uniq_product_sku")]
        ordering = ["name"]

    @property
    def tracks_stock(self) -> bool:
        return self.kind in (self.Kind.STOCK_ITEM, self.Kind.INGREDIENT)

    def __str__(self):
        return self.name


class ProductPackaging(TimeStamped):
    """Per-product unit conversion: 1 crate = 24 bottles, 1 bottle (spirit) = 750 ml."""

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="packagings")
    unit = models.ForeignKey(Unit, on_delete=models.PROTECT)
    qty_in_base = models.DecimalField(**QTY)
    is_purchase_unit = models.BooleanField(default=True)
    is_count_unit = models.BooleanField(default=True)
    barcode = models.CharField(max_length=40, blank=True, db_index=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["product", "unit"], name="uniq_product_packaging"),
            models.CheckConstraint(condition=models.Q(qty_in_base__gt=0), name="packaging_qty_positive"),
        ]
        ordering = ["-qty_in_base"]

    def __str__(self):
        return f"{self.unit.code} = {self.qty_in_base.normalize()} {self.product.base_unit.code}"


class ProductServing(TimeStamped):
    """What the POS sells: Bottle, Single tot (30 ml), Double (60 ml), Plate."""

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="servings")
    name = models.CharField(max_length=50)
    qty_in_base = models.DecimalField(**QTY, help_text="Base units deducted per serving sold")
    barcode = models.CharField(max_length=40, blank=True, db_index=True)
    is_default = models.BooleanField(default=False)
    sort = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["sort", "qty_in_base"]
        constraints = [models.CheckConstraint(condition=models.Q(qty_in_base__gt=0), name="serving_qty_positive")]

    def __str__(self):
        return f"{self.product.name} · {self.name}"


class BranchProduct(TimeStamped):
    """Per-branch availability, stock location for sales, and weighted average cost."""

    branch = models.ForeignKey(Branch, on_delete=models.PROTECT)
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name="branch_settings")
    is_available = models.BooleanField(default=True)
    sale_location = models.ForeignKey(StockLocation, on_delete=models.PROTECT, null=True, blank=True,
                                      help_text="Location stock is deducted from when sold")
    avg_cost = models.DecimalField(max_digits=14, decimal_places=4, default=0, help_text="WAC per base unit")
    allow_negative = models.BooleanField(default=True, help_text="Allow selling when stock shows zero")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["branch", "product"], name="uniq_branch_product")]


class PriceList(TimeStamped):
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="price_lists")
    name = models.CharField(max_length=80, default="Standard")
    is_default = models.BooleanField(default=True)
    version = models.PositiveIntegerField(default=1)

    def __str__(self):
        return f"{self.branch.code} · {self.name} v{self.version}"


class PriceListItem(TimeStamped):
    price_list = models.ForeignKey(PriceList, on_delete=models.CASCADE, related_name="items")
    serving = models.ForeignKey(ProductServing, on_delete=models.CASCADE, related_name="prices")
    price = models.DecimalField(**MONEY)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["price_list", "serving"], name="uniq_price_item")]

    def save(self, *args, **kwargs):
        with transaction.atomic():
            old = None
            if self.pk:
                old = PriceListItem.objects.filter(pk=self.pk).values_list("price", flat=True).first()
            super().save(*args, **kwargs)
            if old != self.price:
                PriceList.objects.filter(pk=self.price_list_id).update(
                    version=models.F("version") + 1, updated_at=timezone.now()
                )
                PriceHistory.objects.create(
                    branch_id=self.price_list.branch_id, serving_id=self.serving_id,
                    old_price=old, new_price=self.price,
                )


class PriceHistory(models.Model):
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT)
    serving = models.ForeignKey(ProductServing, on_delete=models.PROTECT)
    old_price = models.DecimalField(**MONEY, null=True)
    new_price = models.DecimalField(**MONEY)
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True)
    effective_at = models.DateTimeField(default=timezone.now)

    class Meta:
        verbose_name_plural = "price history"


class Recipe(TimeStamped):
    product = models.OneToOneField(Product, on_delete=models.PROTECT, related_name="recipe",
                                   limit_choices_to={"kind": Product.Kind.MENU_ITEM})

    def active_version(self):
        return self.versions.filter(status=RecipeVersion.Status.ACTIVE).first()

    def __str__(self):
        return f"Recipe: {self.product.name}"


class RecipeVersion(TimeStamped):
    class Status(models.TextChoices):
        DRAFT = "draft"
        ACTIVE = "active"
        RETIRED = "retired"

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    recipe = models.ForeignKey(Recipe, on_delete=models.PROTECT, related_name="versions")
    version_no = models.PositiveIntegerField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    note = models.CharField(max_length=200, blank=True)
    activated_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-version_no"]
        constraints = [
            models.UniqueConstraint(fields=["recipe", "version_no"], name="uniq_recipe_version"),
            models.UniqueConstraint(fields=["recipe"], condition=models.Q(status="active"),
                                    name="one_active_recipe_version"),
        ]

    def activate(self):
        """Retire the current active version and activate this one (history is kept)."""
        with transaction.atomic():
            RecipeVersion.objects.filter(recipe=self.recipe, status=self.Status.ACTIVE).exclude(pk=self.pk).update(
                status=self.Status.RETIRED, updated_at=timezone.now()
            )
            self.status = self.Status.ACTIVE
            self.activated_at = timezone.now()
            self.save()

    def __str__(self):
        return f"{self.recipe.product.name} v{self.version_no} ({self.status})"


class RecipeIngredient(TimeStamped):
    version = models.ForeignKey(RecipeVersion, on_delete=models.CASCADE, related_name="ingredients")
    ingredient = models.ForeignKey(Product, on_delete=models.PROTECT, related_name="used_in")
    qty_in_base = models.DecimalField(**QTY, help_text="Per portion, in the ingredient's base unit")

    def clean(self):
        if self.ingredient_id and not self.ingredient.tracks_stock:
            raise ValidationError("Ingredients must be stock-tracked products")
        if self.version_id and self.version.status != RecipeVersion.Status.DRAFT and self._state.adding:
            raise ValidationError("Only draft recipe versions can be edited; create a new version")


def price_for(serving: ProductServing, branch: Branch) -> Decimal | None:
    item = (
        PriceListItem.objects.filter(serving=serving, price_list__branch=branch, price_list__is_default=True)
        .values_list("price", flat=True)
        .first()
    )
    return item
