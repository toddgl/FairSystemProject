# registration/services/billing.py

from decimal import Decimal
from dataclasses import dataclass

from fairs.models import InventoryItem, InventoryItemFair, SiteAllocation
from registration.models import (
    AdditionalSiteRequirement,
    PowerConnection,
)


@dataclass
class BillableItem:
    inventory_item: InventoryItem
    quantity: Decimal
    unit_cost: Decimal

    @property
    def total(self):
        return self.quantity * self.unit_cost


class RegistrationBillingService:

    def __init__(self, fair):
        self.fair = fair

    # -----------------------------
    # helpers
    # -----------------------------

    def _is_persisted(self, registration):
        return registration.pk is not None

    def _price(self, inventory_item):
        item = InventoryItemFair.objects.get(
            fair=self.fair,
            inventory_item=inventory_item,
        )
        return item.price * item.price_rate

    def _price_by_name(self, name):
        inventory_item = InventoryItem.objects.get(item_name=name)
        return inventory_item, self._price(inventory_item)

    # -----------------------------
    # site size helper
    # -----------------------------

    def _get_site_size(self, registration):
        """
        Determine site size for billing.

        Priority:
        1. Allocated site (persisted registrations only)
        2. Requested site_size on registration
        """

        # ----- allocated site -----
        if registration.pk:
            allocation = (
                SiteAllocation.currentallocationsmgr
                .filter(stall_registration=registration)
                .first()
            )

            if allocation and allocation.event_site.site.site_size:
                return allocation.event_site.site.site_size

        # ----- requested site size -----
        return getattr(registration, "site_size", None)

    # -----------------------------
    # main builder
    # -----------------------------

    def build_items(self, registration, power_quantities=None):
        items = []

        # ---------------- SITE ----------------
        site_size = self._get_site_size(registration)
        if site_size:
            site_item = site_size

            items.append(
                BillableItem(
                    inventory_item=site_item,
                    quantity=Decimal(1),
                    unit_cost=self._price(site_item),
                )
            )

        # ---------------- CATEGORY ----------------
        category = registration.stall_category
        if category and category.has_inventory_item:
            items.append(
                BillableItem(
                    inventory_item=category.inventory_item,
                    quantity=Decimal(1),
                    unit_cost=self._price(category.inventory_item),
                )
            )

        # ---------------- TRESTLES ----------------
        if registration.trestle_quantity > 0:
            item, price = self._price_by_name("Trestle Table")

            items.append(
                BillableItem(
                    inventory_item=item,
                    quantity=Decimal(registration.trestle_quantity),
                    unit_cost=price,
                )
            )

        # ---------------- VEHICLE ----------------
        if registration.vehicle_length and registration.vehicle_length > 6:
            item, price = self._price_by_name("Over 6m vehicle on site")

            items.append(
                BillableItem(
                    inventory_item=item,
                    quantity=Decimal(1),
                    unit_cost=price,
                )
            )



        # ---------------- POWER ----------------

        power_qty = 0
        request_32a = False

        if (
            registration.uses_electrical_equipment
            and registration.power_source == "fair"
        ):
            if power_quantities is not None:
                # Application preview: use values supplied by the form.
                # A requested 32A connection is included whether
                # or not it has been approved.
                power_qty = (
                    power_quantities.get("fair_16a", 0)
                    + power_quantities.get("fair_15a", 0)
                )

                request_32a = power_quantities.get(
                    "fair_32a_5pin", False
                )

            elif self._is_persisted(registration):
                # Invoice calculation: use saved PowerConnection records.
                power_connections = registration.power_connections.all()

                power_qty = sum(
                    connection.quantity
                    for connection in power_connections.filter(
                        connection_type__in=[
                            "fair_16a",
                            "fair_15a",
                        ]
                    )
                )

                # Only approved 32A connections are invoiced.
                request_32a = power_connections.filter(
                    connection_type="fair_32a_5pin",
                    approval_status="approved",
                ).exists()

        # Ordinary 16A and 15A connections.
        if power_qty:
            item, price = self._price_by_name("Power Point")

            items.append(
                BillableItem(
                    inventory_item=item,
                    quantity=Decimal(power_qty),
                    unit_cost=price,
                )
            )

        # Separate 32A 5-pin inventory item.
        if request_32a:
            item, price = self._price_by_name(
                "32A 5-Pin Power Connection"
            )

            items.append(
                BillableItem(
                    inventory_item=item,
                    quantity=Decimal(1),
                    unit_cost=price,
                )
            )


        # ---------------- ADDITIONAL SITES ----------------
        additional_sites = []

        if self._is_persisted(registration):
            additional_sites = AdditionalSiteRequirement.objects.filter(
                stall_registration=registration
        )

        for extra in additional_sites:
            items.append(
                BillableItem(
                    inventory_item=extra.site_size,
                    quantity=Decimal(extra.site_quantity),
                    unit_cost=self._price(extra.site_size),
                )
            )

        return items

    # -----------------------------
    # total calculator
    # -----------------------------

    def calculate_total(self, registration, power_quantities=None):
        items = self.build_items(registration, power_quantities)
        return sum(i.total for i in items), items

    def calculate(self, registration):
        total, items = self.calculate_total(registration)

        return {
            "total": total,
            "breakdown": items,
        }