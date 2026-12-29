"""Checks that installation events save the installation and its repositories.

Events go through the real endpoint and database. Only the signature check is
replaced; `test_webhook_security.py` tests the real one.
"""

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest.mock import patch
from uuid import uuid4

import pytest
from django.test import Client

from webhooks import views
from webhooks.models import Delivery, Installation, Repository

WEBHOOKS = Path(__file__).parent / "fixtures" / "webhooks"

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def signature_is_valid() -> Iterator[None]:
    with patch.object(views, "verify_signature", return_value=True):
        yield


@pytest.fixture
def created() -> dict[str, Any]:
    return load("installation.created.json")


@pytest.fixture
def added() -> dict[str, Any]:
    return load("installation_repositories.added.json")


def load(name: str) -> dict[str, Any]:
    payload: dict[str, Any] = json.loads((WEBHOOKS / name).read_bytes())
    return payload


def send(client: Client, payload: dict[str, Any], guid: str | None = None) -> int:
    added = "repositories_added" in payload
    response = client.post(
        "/webhooks/github",
        data=json.dumps(payload),
        content_type="application/json",
        headers={
            "X-GitHub-Event": "installation_repositories" if added else "installation",
            "X-GitHub-Delivery": guid or str(uuid4()),
        },
    )
    return response.status_code


def test_created_saves_the_installation_and_its_repositories(
    client: Client, created: dict[str, Any]
) -> None:
    assert send(client, created) == 202

    installation = Installation.objects.get()
    assert installation.id == created["installation"]["id"]
    assert installation.account_login == "example-dev"
    repository = Repository.objects.get()
    assert repository.id == created["repositories"][0]["id"]
    assert repository.installation == installation
    assert repository.full_name == "example-dev/flaky-playground"
    assert repository.is_private is False


@pytest.mark.parametrize("created_first", [True, False])
def test_events_can_arrive_in_either_order(
    client: Client, created: dict[str, Any], added: dict[str, Any], created_first: bool
) -> None:
    for payload in [created, added] if created_first else [added, created]:
        assert send(client, payload) == 202

    installation = Installation.objects.get()
    assert set(installation.repositories.values_list("full_name", flat=True)) == {
        "example-dev/flaky-playground",
        "example-dev/second-repo",
    }


def test_reinstall_moves_the_existing_repository(client: Client, created: dict[str, Any]) -> None:
    send(client, created)
    before = Repository.objects.get()

    created["installation"]["id"] += 1  # a reinstall gets a new installation ID
    assert send(client, created) == 202

    after = Repository.objects.get()
    assert after.id == before.id
    assert after.installation_id == before.installation_id + 1
    assert after.created_at == before.created_at  # updated, not replaced


def test_renamed_repository_is_updated(client: Client, created: dict[str, Any]) -> None:
    send(client, created)

    created["repositories"][0].update(full_name="example-dev/new-name", private=True)
    send(client, created)

    repository = Repository.objects.get()
    assert (repository.full_name, repository.is_private) == ("example-dev/new-name", True)


def test_renamed_account_is_updated(client: Client, created: dict[str, Any]) -> None:
    send(client, created)

    created["installation"]["account"]["login"] = "new-login"
    send(client, created)

    assert Installation.objects.get().account_login == "new-login"


def test_repeated_delivery_does_not_bring_back_deleted_data(
    client: Client, created: dict[str, Any]
) -> None:
    guid = str(uuid4())
    assert send(client, created, guid) == 202
    Installation.objects.get().delete()

    assert send(client, created, guid) == 200
    assert not Installation.objects.exists()
    assert not Repository.objects.exists()


def test_failed_save_can_be_redelivered(client: Client, created: dict[str, Any]) -> None:
    client.raise_request_exception = False
    guid = str(uuid4())

    with patch.object(Repository.objects, "bulk_create", side_effect=RuntimeError):
        assert send(client, created, guid) == 500
    assert not Delivery.objects.exists()
    assert not Installation.objects.exists()

    assert send(client, created, guid) == 202
    assert Repository.objects.count() == 1


@pytest.mark.parametrize("action", ["deleted", "suspend", "unsuspend"])
def test_other_installation_actions_are_ignored_for_now(
    client: Client, created: dict[str, Any], action: str
) -> None:
    created["action"] = action

    assert send(client, created) == 204
    assert not Delivery.objects.exists()
    assert not Installation.objects.exists()


def test_removed_repositories_are_ignored_for_now(client: Client, added: dict[str, Any]) -> None:
    added["action"] = "removed"

    assert send(client, added) == 204
    assert not Repository.objects.exists()
