from django.contrib import admin

from .models import Category, Product, StockMovement, Supplier


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ["name"]
    search_fields = ["name"]


@admin.register(Supplier)
class SupplierAdmin(admin.ModelAdmin):
    list_display = ["name", "contact_email", "phone"]
    search_fields = ["name", "contact_email"]


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = [
        "sku",
        "name",
        "category",
        "supplier",
        "weight",
        "quantity_on_hand",
        "reorder_level",
    ]
    list_filter = ["category", "supplier", "weight"]
    search_fields = ["sku", "name"]
    # Shown but never editable: stock changes only through movements.
    readonly_fields = ["quantity_on_hand", "created_at", "updated_at"]


@admin.register(StockMovement)
class StockMovementAdmin(admin.ModelAdmin):
    """Read-only audit trail. Movements are recorded through the app, which keeps
    quantity on hand in step; adding or editing them here would bypass that."""

    list_display = ["created_at", "product", "movement_type", "quantity", "created_by", "note"]
    list_filter = ["movement_type"]
    search_fields = ["product__sku", "product__name", "note"]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
