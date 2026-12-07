"""Stock changes only through movements; no negative stock (inventory-management spec)."""

import pytest
from django.core.exceptions import ValidationError

from inventory.models import StockMovement
from inventory.services import InsufficientStockError, record_movement

pytestmark = pytest.mark.django_db

RECEIVE = StockMovement.MovementType.RECEIVE
CONSUME = StockMovement.MovementType.CONSUME
ADJUST = StockMovement.MovementType.ADJUST


def test_new_product_starts_with_zero_stock(make_product):
    assert make_product().quantity_on_hand == 0


def test_receive_increases_stock_and_records_history(make_product, user):
    product = make_product(quantity_on_hand=5)
    movement = record_movement(product=product, movement_type=RECEIVE, quantity=10, user=user)
    product.refresh_from_db()
    assert product.quantity_on_hand == 15
    assert list(product.movements.all()) == [movement]
    assert movement.created_by == user
    assert movement.effect == 10


def test_consume_decreases_stock(make_product):
    product = make_product(quantity_on_hand=5)
    movement = record_movement(product=product, movement_type=CONSUME, quantity=3)
    product.refresh_from_db()
    assert product.quantity_on_hand == 2
    assert movement.effect == -3


@pytest.mark.parametrize(("correction", "expected"), [(-2, 3), (4, 9)])
def test_adjust_applies_signed_correction(make_product, correction, expected):
    product = make_product(quantity_on_hand=5)
    record_movement(product=product, movement_type=ADJUST, quantity=correction)
    product.refresh_from_db()
    assert product.quantity_on_hand == expected


def test_over_consumption_is_rejected(make_product):
    product = make_product(quantity_on_hand=5)
    with pytest.raises(InsufficientStockError, match="Only 5 on hand"):
        record_movement(product=product, movement_type=CONSUME, quantity=8)
    product.refresh_from_db()
    assert product.quantity_on_hand == 5
    assert not product.movements.exists()


def test_adjust_below_zero_is_rejected(make_product):
    product = make_product(quantity_on_hand=2)
    with pytest.raises(InsufficientStockError):
        record_movement(product=product, movement_type=ADJUST, quantity=-3)
    product.refresh_from_db()
    assert product.quantity_on_hand == 2


@pytest.mark.parametrize(
    ("movement_type", "quantity"),
    [(RECEIVE, 0), (ADJUST, 0), (RECEIVE, -1), (CONSUME, -1), ("bogus", 1)],
)
def test_invalid_movements_are_rejected(make_product, movement_type, quantity):
    product = make_product(quantity_on_hand=5)
    with pytest.raises(ValidationError):
        record_movement(product=product, movement_type=movement_type, quantity=quantity)
    assert not product.movements.exists()


def test_caller_instance_is_refreshed(make_product):
    product = make_product(quantity_on_hand=1)
    record_movement(product=product, movement_type=RECEIVE, quantity=2)
    assert product.quantity_on_hand == 3
