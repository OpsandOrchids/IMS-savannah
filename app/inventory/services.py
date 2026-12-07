"""Stock movement service: the only code path that changes quantity on hand."""

from django.contrib.auth.models import AbstractBaseUser
from django.core.exceptions import ValidationError
from django.db import transaction

from .models import Product, StockMovement


class InsufficientStockError(ValidationError):
    """Raised when a movement would make quantity on hand negative."""


def record_movement(
    *,
    product: Product,
    movement_type: str,
    quantity: int,
    user: AbstractBaseUser | None = None,
    note: str = "",
) -> StockMovement:
    """Record a stock movement and apply it to the product atomically.

    - receive / consume take a positive quantity; adjust takes a signed, non-zero one.
    - The product row is locked (SELECT ... FOR UPDATE) so concurrent movements cannot
      lose updates or race past the non-negative check.
    - On success the passed-in ``product`` instance is refreshed with the new quantity.
    """
    if movement_type not in StockMovement.MovementType.values:
        raise ValidationError(f"Unknown movement type {movement_type!r}.")
    if quantity == 0:
        raise ValidationError("Quantity must not be zero.")
    if movement_type != StockMovement.MovementType.ADJUST and quantity < 0:
        raise ValidationError("Quantity must be positive for receive and consume movements.")

    effect = -quantity if movement_type == StockMovement.MovementType.CONSUME else quantity

    with transaction.atomic():
        locked = Product.objects.select_for_update().get(pk=product.pk)
        new_quantity = locked.quantity_on_hand + effect
        if new_quantity < 0:
            raise InsufficientStockError(
                f"Only {locked.quantity_on_hand} on hand for {locked.sku}; "
                f"cannot remove {-effect}."
            )
        locked.quantity_on_hand = new_quantity
        locked.save(update_fields=["quantity_on_hand", "updated_at"])
        movement = StockMovement.objects.create(
            product=locked,
            movement_type=movement_type,
            quantity=quantity,
            note=note,
            created_by=user if user is not None and user.is_authenticated else None,
        )

    product.quantity_on_hand = new_quantity
    return movement
