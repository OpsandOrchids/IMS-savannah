"""Catalogue, movements, low-stock report and access control (inventory-management spec)."""

import pytest
from django.urls import reverse

from inventory.models import Category, Product, Supplier

pytestmark = pytest.mark.django_db


# --- Authenticated access ------------------------------------------------------------
@pytest.mark.parametrize(
    "url_name",
    [
        "inventory:product_list",
        "inventory:product_create",
        "inventory:low_stock",
        "inventory:category_list",
        "inventory:category_create",
        "inventory:supplier_list",
        "inventory:supplier_create",
    ],
)
def test_anonymous_visitor_is_redirected_to_login(client, url_name):
    url = reverse(url_name)
    response = client.get(url)
    assert response.status_code == 302
    assert response.url.startswith(reverse("login"))


def test_anonymous_visitor_cannot_open_product_pages(client, make_product):
    product = make_product()
    for name in [
        "product_detail",
        "product_update",
        "product_delete",
        "movement_create",
    ]:
        response = client.get(reverse(f"inventory:{name}", args=[product.pk]))
        assert response.status_code == 302, name
        assert response.url.startswith(reverse("login")), name


def test_logged_in_user_sees_product_list(auth_client, make_product):
    product = make_product(name="Merino DK")
    response = auth_client.get(reverse("inventory:product_list"))
    assert response.status_code == 200
    assert product.name in response.content.decode()


# --- Product catalogue ------------------------------------------------------------------
def product_payload(category, supplier, **overrides):
    payload = {
        "sku": "CY-NEW-001",
        "name": "New Yarn",
        "category": category.pk,
        "supplier": supplier.pk,
        "fibre": "Cotton",
        "weight": Product.Weight.ARAN,
        "colour": "White",
        "unit_price": "5.00",
        "reorder_level": 3,
    }
    payload.update(overrides)
    return payload


def test_create_product_starts_with_zero_stock(auth_client, category, supplier):
    response = auth_client.post(
        reverse("inventory:product_create"), product_payload(category, supplier)
    )
    product = Product.objects.get(sku="CY-NEW-001")
    assert response.status_code == 302
    assert response.url == product.get_absolute_url()
    assert product.quantity_on_hand == 0


def test_create_product_ignores_submitted_quantity(auth_client, category, supplier):
    auth_client.post(
        reverse("inventory:product_create"),
        product_payload(category, supplier, quantity_on_hand=500),
    )
    assert Product.objects.get(sku="CY-NEW-001").quantity_on_hand == 0


def test_duplicate_sku_is_rejected(auth_client, category, supplier, make_product):
    make_product(sku="CY-DUP-001")
    response = auth_client.post(
        reverse("inventory:product_create"),
        product_payload(category, supplier, sku="CY-DUP-001"),
    )
    assert response.status_code == 200
    assert "sku" in response.context["form"].errors
    assert "already exists" in response.context["form"].errors["sku"][0]
    assert Product.objects.filter(sku="CY-DUP-001").count() == 1


def test_product_edit_form_has_no_quantity_field(auth_client, make_product):
    product = make_product(quantity_on_hand=7)
    response = auth_client.get(reverse("inventory:product_update", args=[product.pk]))
    assert response.status_code == 200
    assert "quantity_on_hand" not in response.context["form"].fields


# --- Categories and suppliers -------------------------------------------------------------
def test_create_category_and_supplier(auth_client):
    auth_client.post(reverse("inventory:category_create"), {"name": "Silk"})
    auth_client.post(reverse("inventory:supplier_create"), {"name": "Silk Road Co"})
    assert Category.objects.filter(name="Silk").exists()
    assert Supplier.objects.filter(name="Silk Road Co").exists()


def test_delete_unused_supplier(auth_client):
    supplier = Supplier.objects.create(name="Unused Supplier")
    response = auth_client.post(reverse("inventory:supplier_delete", args=[supplier.pk]))
    assert response.status_code == 302
    assert not Supplier.objects.filter(pk=supplier.pk).exists()


def test_delete_supplier_in_use_is_refused(auth_client, supplier, make_product):
    product = make_product(name="Blocking Yarn")
    response = auth_client.post(reverse("inventory:supplier_delete", args=[supplier.pk]))
    assert response.status_code == 409
    assert Supplier.objects.filter(pk=supplier.pk).exists()
    assert product.name in response.content.decode()


def test_delete_category_in_use_is_refused(auth_client, category, make_product):
    product = make_product(name="Blocking Yarn")
    response = auth_client.post(reverse("inventory:category_delete", args=[category.pk]))
    assert response.status_code == 409
    assert Category.objects.filter(pk=category.pk).exists()
    assert product.name in response.content.decode()


# --- Stock movements --------------------------------------------------------------------
def test_record_receive_through_the_ui(auth_client, user, make_product):
    product = make_product(quantity_on_hand=5)
    url = reverse("inventory:movement_create", args=[product.pk])
    response = auth_client.post(url, {"movement_type": "receive", "quantity": 10, "note": "PO 7"})
    assert response.status_code == 302
    product.refresh_from_db()
    assert product.quantity_on_hand == 15
    movement = product.movements.get()
    assert movement.created_by == user
    assert movement.note == "PO 7"


def test_over_consumption_through_the_ui_shows_error(auth_client, make_product):
    product = make_product(quantity_on_hand=5)
    url = reverse("inventory:movement_create", args=[product.pk])
    response = auth_client.post(url, {"movement_type": "consume", "quantity": 8})
    assert response.status_code == 200
    assert "Only 5 on hand" in response.content.decode()
    product.refresh_from_db()
    assert product.quantity_on_hand == 5


def test_movement_history_is_shown_on_product_page(auth_client, make_product):
    product = make_product()
    auth_client.post(
        reverse("inventory:movement_create", args=[product.pk]),
        {"movement_type": "receive", "quantity": 12, "note": "Delivery 42"},
    )
    response = auth_client.get(product.get_absolute_url())
    assert "Delivery 42" in response.content.decode()


# --- Low-stock report -----------------------------------------------------------------
def test_low_stock_view(auth_client, make_product):
    at_level = make_product(name="At Level", reorder_level=4, quantity_on_hand=4)
    below = make_product(name="Below Level", reorder_level=10, quantity_on_hand=1)
    above = make_product(name="Above Level", reorder_level=4, quantity_on_hand=9)

    response = auth_client.get(reverse("inventory:low_stock"))
    listed = list(response.context["products"])

    assert at_level in listed
    assert below in listed
    assert above not in listed
    # Ordered by shortfall: below (9 short) before at-level (0 short).
    assert listed.index(below) < listed.index(at_level)
