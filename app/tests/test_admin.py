"""Admin is restricted to staff (inventory-management: Authenticated access)."""

import pytest
from django.urls import reverse

pytestmark = pytest.mark.django_db


def test_anonymous_visitor_is_sent_to_admin_login(client):
    response = client.get(reverse("admin:index"))
    assert response.status_code == 302
    assert response.url.startswith(reverse("admin:login"))


def test_non_staff_user_is_denied_admin(client, user):
    client.force_login(user)
    response = client.get(reverse("admin:index"))
    assert response.status_code == 302
    assert response.url.startswith(reverse("admin:login"))


def test_staff_user_can_open_admin(client, staff_user):
    client.force_login(staff_user)
    response = client.get(reverse("admin:index"))
    assert response.status_code == 200


def test_stock_movements_cannot_be_added_in_admin(client, django_user_model):
    superuser = django_user_model.objects.create_superuser("root", password="x-unused-pw-1")
    client.force_login(superuser)
    response = client.get(reverse("admin:inventory_stockmovement_add"))
    assert response.status_code == 403
