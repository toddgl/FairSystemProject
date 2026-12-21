
# registration/services/power_connections.py


from django.db import transaction

from registration.models import (
    StallRegistration,
    PowerConnection,
    PowerConnectionType,
    GeneratorApprovalStatus,
    PowerSource,
)



@transaction.atomic
def sync_power_connections(registration):
    """
    Synchronise PowerConnection records with the saved electrical
    selections on a StallRegistration.

    Existing approval statuses are preserved when a connection
    already exists. New approval-required connections are created
    with PENDING status.
    """

    # Lock the registration while synchronising its connections.
    registration = (
        registration.__class__.objects
        .select_for_update()
        .get(pk=registration.pk)
    )

    desired = {}

    if registration.uses_electrical_equipment:

        if registration.power_source == PowerSource.FAIR:

            if registration.caravan_socket_16a:
                desired["fair_16a"] = registration.caravan_socket_16a

            if registration.three_pin_15a:
                desired["fair_15a"] = registration.three_pin_15a

            if registration.fair_32a_5pin:
                desired["fair_32a_5pin"] = 1

        elif registration.power_source == PowerSource.GENERATOR:
            desired["generator"] = 1

        elif registration.power_source == PowerSource.BATTERY:
            desired["solid_state"] = 1

    # Retrieve existing connections.
    existing = {
        connection.connection_type: connection
        for connection in PowerConnection.objects.filter(
            registration=registration
        )
    }

    # Remove connections no longer required.
    for connection_type, connection in existing.items():
        if connection_type not in desired:
            connection.delete()

    # Create or update required connections.
    for connection_type, quantity in desired.items():

        connection = existing.get(connection_type)

        if connection:
            # Preserve existing approval status and notes.
            if connection.quantity != quantity:
                connection.quantity = quantity
                connection.save(update_fields=["quantity"])

        else:
            approval_status = (
                GeneratorApprovalStatus.PENDING
                if connection_type in (
                    PowerConnectionType.GENERATOR_REQUEST,
                    PowerConnectionType.FAIR_32A_5PIN,
                )
                else GeneratorApprovalStatus.NOT_REQUIRED
            )

            PowerConnection.objects.create(
                registration=registration,
                connection_type=connection_type,
                quantity=quantity,
                approval_status=approval_status,
            )
