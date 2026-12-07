import itertools
from decimal import Decimal

import pytest

from inventory.models import Category, Product, Supplier

PASSWORD = "correct-horse-battery-staple"


@pytest.fixture
def user(django_user_model):
    return django_user_model.objects.create_user(username="clerk", password=PASSWORD)


@pytest.fixture
def staff_user(django_user_model):
    return django_user_model.objects.create_user(
        username="manager", password=PASSWORD, is_staff=True
    )


@pytest.fixture
def auth_client(client, user):
    client.force_login(user)
    return client


@pytest.fixture
def category(db):
    return Category.objects.create(name="Wool")


@pytest.fixture
def supplier(db):
    return Supplier.objects.create(name="Highland Mills")


@pytest.fixture
def make_product(db, category, supplier):
    counter = itertools.count(1)

    def _make(**overrides):
        n = next(counter)
        fields = {
            "sku": f"SKU-{n:03d}",
            "name": f"Test Yarn {n}",
            "category": category,
            "supplier": supplier,
            "fibre": "Merino",
            "weight": Product.Weight.DK,
            "colour": "Red",
            "unit_price": Decimal("9.50"),
            "reorder_level": 5,
        }
        fields.update(overrides)
        return Product.objects.create(**fields)

    return _make
