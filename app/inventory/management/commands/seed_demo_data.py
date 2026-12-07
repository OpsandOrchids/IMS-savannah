"""Create demo categories, suppliers and products. Safe to run repeatedly."""

from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db import transaction

from inventory.models import Category, Product, StockMovement, Supplier
from inventory.services import record_movement

CATEGORIES = {
    "Wool": "Animal fibres: merino, alpaca, mohair.",
    "Cotton": "Plant fibres for summer garments and dishcloths.",
    "Blends": "Mixed-fibre yarns.",
}

SUPPLIERS = {
    "Highland Mills": ("orders@highland-mills.example", "+44 20 7946 0001"),
    "Coastal Fibres": ("sales@coastal-fibres.example", "+254 20 000 0002"),
    "Savannah Spinners": ("hello@savannah-spinners.example", "+254 20 000 0003"),
}

# sku, name, category, supplier, fibre, weight, colour, price, reorder level, initial stock
PRODUCTS = [
    ("CY-MER-DK-RED", "Merino DK", "Wool", "Highland Mills", "100% merino", "dk", "Ruby red", "8.50", 10, 40),
    ("CY-MER-DK-NVY", "Merino DK", "Wool", "Highland Mills", "100% merino", "dk", "Navy", "8.50", 10, 6),
    ("CY-ALP-LC-GRY", "Alpaca Lace", "Wool", "Highland Mills", "100% baby alpaca", "lace", "Dove grey", "11.00", 5, 3),
    ("CY-COT-AR-WHT", "Cotton Aran", "Cotton", "Coastal Fibres", "100% cotton", "aran", "White", "5.75", 15, 60),
    ("CY-COT-DK-SUN", "Cotton DK", "Cotton", "Coastal Fibres", "100% cotton", "dk", "Sunflower", "4.95", 12, 12),
    ("CY-BLD-WS-OCH", "Savannah Worsted", "Blends", "Savannah Spinners", "70% wool / 30% silk", "worsted", "Ochre", "9.80", 8, 0),
    ("CY-BLD-BK-TEA", "Chunky Twist", "Blends", "Savannah Spinners", "50% wool / 50% acrylic", "bulky", "Teal", "7.20", 6, 25),
]  # fmt: skip


class Command(BaseCommand):
    help = "Seed demo categories, suppliers and products (idempotent)."

    @transaction.atomic
    def handle(self, *args, **options):
        categories = {
            name: Category.objects.get_or_create(name=name, defaults={"description": desc})[0]
            for name, desc in CATEGORIES.items()
        }
        suppliers = {
            name: Supplier.objects.get_or_create(
                name=name, defaults={"contact_email": email, "phone": phone}
            )[0]
            for name, (email, phone) in SUPPLIERS.items()
        }

        created = 0
        for sku, name, cat, sup, fibre, weight, colour, price, reorder, stock in PRODUCTS:
            product, was_created = Product.objects.get_or_create(
                sku=sku,
                defaults={
                    "name": name,
                    "category": categories[cat],
                    "supplier": suppliers[sup],
                    "fibre": fibre,
                    "weight": weight,
                    "colour": colour,
                    "unit_price": Decimal(price),
                    "reorder_level": reorder,
                },
            )
            # Initial stock goes through a movement, like any other stock change, and
            # only for newly created products, so re-running never double-counts.
            if was_created:
                created += 1
                if stock:
                    record_movement(
                        product=product,
                        movement_type=StockMovement.MovementType.RECEIVE,
                        quantity=stock,
                        note="Initial stock (demo seed)",
                    )

        self.stdout.write(
            self.style.SUCCESS(
                f"Demo data ready: {len(categories)} categories, {len(suppliers)} suppliers, "
                f"{created} new products ({Product.objects.count()} total)."
            )
        )
