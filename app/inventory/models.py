from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.urls import reverse


class Category(models.Model):
    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True)

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "categories"

    def __str__(self) -> str:
        return self.name


class Supplier(models.Model):
    name = models.CharField(max_length=150, unique=True)
    contact_email = models.EmailField(blank=True)
    phone = models.CharField(max_length=50, blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class Product(models.Model):
    """A yarn product. quantity_on_hand changes only through StockMovement records."""

    class Weight(models.TextChoices):
        LACE = "lace", "Lace"
        FINGERING = "fingering", "Fingering"
        SPORT = "sport", "Sport"
        DK = "dk", "DK"
        WORSTED = "worsted", "Worsted"
        ARAN = "aran", "Aran"
        BULKY = "bulky", "Bulky"
        SUPER_BULKY = "super_bulky", "Super bulky"

    sku = models.CharField("SKU", max_length=40, unique=True)
    name = models.CharField(max_length=150)
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name="products")
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, related_name="products")
    fibre = models.CharField(max_length=100)
    weight = models.CharField(max_length=20, choices=Weight.choices)
    colour = models.CharField(max_length=60)
    unit_price = models.DecimalField(
        max_digits=8, decimal_places=2, validators=[MinValueValidator(Decimal("0"))]
    )
    # editable=False keeps it out of every ModelForm (and so read-only in the UI);
    # PositiveIntegerField adds a database CHECK (>= 0) as a last line of defence.
    quantity_on_hand = models.PositiveIntegerField(default=0, editable=False)
    reorder_level = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return f"{self.name} ({self.sku})"

    def get_absolute_url(self) -> str:
        return reverse("inventory:product_detail", args=[self.pk])

    @property
    def is_low_stock(self) -> bool:
        return self.quantity_on_hand <= self.reorder_level


class StockMovement(models.Model):
    class MovementType(models.TextChoices):
        RECEIVE = "receive", "Receive"
        CONSUME = "consume", "Sell / consume"
        ADJUST = "adjust", "Adjust"

    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name="movements")
    movement_type = models.CharField(max_length=10, choices=MovementType.choices)
    quantity = models.IntegerField(
        help_text="Units received or consumed; for adjustments, a signed correction."
    )
    note = models.CharField(max_length=255, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="stock_movements",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self) -> str:
        return f"{self.get_movement_type_display()} {self.quantity} x {self.product.sku}"

    @property
    def effect(self) -> int:
        """Signed change this movement applies to quantity on hand."""
        if self.movement_type == self.MovementType.CONSUME:
            return -self.quantity
        return self.quantity
