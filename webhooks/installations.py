from typing import Any

from webhooks.models import Installation, Repository


def save_installation(installation: dict[str, Any], repositories: list[dict[str, Any]]) -> None:
    """Create or update an installation and the repositories an event lists for it.

    Events can arrive late or in any order, so each one is saved on its own terms.
    The caller has already opened a transaction.
    """
    # This also locks the installation's row, so two events for it can't mix.
    saved, _ = Installation.objects.update_or_create(
        id=installation["id"],
        defaults={"account_login": installation["account"]["login"]},
    )

    # A repository keeps its ID when it's renamed or when the App is reinstalled,
    # so an existing row is updated and keeps its history.
    Repository.objects.bulk_create(
        [
            Repository(
                id=repository["id"],
                installation=saved,
                full_name=repository["full_name"],
                is_private=repository["private"],
            )
            for repository in repositories
        ],
        update_conflicts=True,
        unique_fields=["id"],
        update_fields=["installation", "full_name", "is_private"],
    )
