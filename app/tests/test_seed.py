import pytest
from django.core.management import call_command

from inventory.models import Category, Product, StockMovement, Supplier

pytestmark = pytest.mark.django_db


def counts():
    return (
        Category.objects.count(),
        Supplier.objects.count(),
        Product.objects.count(),
        StockMovement.objects.count(),
    )


def test_seed_demo_data_is_idempotent():
    call_command("seed_demo_data")
    first = counts()
    assert first[0] > 0 and first[2] > 0

    call_command("seed_demo_data")
    assert counts() == first


def test_seeded_stock_comes_from_movements():
    call_command("seed_demo_data")
    for product in Product.objects.all():
        total = sum(m.effect for m in product.movements.all())
        assert product.quantity_on_hand == total
