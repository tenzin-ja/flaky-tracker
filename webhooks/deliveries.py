from uuid import UUID

from django.db import IntegrityError, transaction

from webhooks.models import Delivery


def record_delivery(*, guid: UUID, event: str, action: str, installation_id: int | None) -> bool:
    """Record a webhook delivery. Return False if it was already recorded.

    The caller has already opened a transaction and keeps using it afterwards.
    """
    try:
        with transaction.atomic():
            Delivery.objects.create(
                guid=guid, event=event, action=action, installation_id=installation_id
            )
    except IntegrityError:
        return False

    return True
