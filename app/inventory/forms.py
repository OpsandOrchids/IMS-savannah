from django import forms

from .models import Category, Product, StockMovement, Supplier


class CategoryForm(forms.ModelForm):
    class Meta:
        model = Category
        fields = ["name", "description"]


class SupplierForm(forms.ModelForm):
    class Meta:
        model = Supplier
        fields = ["name", "contact_email", "phone"]


class ProductForm(forms.ModelForm):
    # quantity_on_hand is not editable (editable=False): it only changes through
    # stock movements, so it never appears here.
    class Meta:
        model = Product
        fields = [
            "sku",
            "name",
            "category",
            "supplier",
            "fibre",
            "weight",
            "colour",
            "unit_price",
            "reorder_level",
        ]


class StockMovementForm(forms.Form):
    movement_type = forms.ChoiceField(choices=StockMovement.MovementType.choices)
    quantity = forms.IntegerField(
        help_text="Positive for receive and consume. For adjust, use a signed correction "
        "(e.g. -2 after a stock count)."
    )
    note = forms.CharField(max_length=255, required=False)

    def clean(self):
        cleaned = super().clean()
        movement_type = cleaned.get("movement_type")
        quantity = cleaned.get("quantity")
        if quantity is None:
            return cleaned
        if quantity == 0:
            self.add_error("quantity", "Quantity must not be zero.")
        elif movement_type != StockMovement.MovementType.ADJUST and quantity < 0:
            self.add_error("quantity", "Quantity must be positive for receive and consume.")
        return cleaned
