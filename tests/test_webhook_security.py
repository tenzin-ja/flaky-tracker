"""Checks signature verification and duplicate deliveries.

Signatures are fixed values, so the tests don't repeat the code they check.
"""

from typing import Any
from uuid import UUID

import pytest
from django.test import Client, override_settings

from webhooks.deliveries import record_delivery
from webhooks.models import Delivery
from webhooks.signatures import verify_signature

# The example GitHub publishes for checking a webhook implementation.
GITHUB_KEY = "It's a Secret to Everybody"
GITHUB_BODY = b"Hello, World!"
GITHUB_SIGNATURE = "sha256=757107ea0eb2509fc211221cce984b8a37570b6d7586c22c46f4379c8b043e17"
# The same body signed with an empty secret, which anyone could do.
EMPTY_KEY_SIGNATURE = "sha256=2bbcfa9524f3218c7a34b30e6936f8b1a4516cb097f1a85a1c7d98b5977ec769"

SIGNING_KEY = "test-signing-key"
RUN_BODY = b'{"action":"completed","installation":{"id":42}}'
RUN_SIGNATURE = "sha256=c23ed9a56b6d85086ee4e974806e2d86aab7d27e92e381410a4fe7be5fd6048b"

GUID = UUID("72d3162e-cc78-11e3-81ab-4c9367dc0958")
OTHER_GUID = UUID("72d3162e-cc78-11e3-81ab-4c9367dc0959")


# --- verify_signature ---------------------------------------------------------


def test_correct_signature_is_accepted() -> None:
    assert verify_signature(GITHUB_BODY, GITHUB_SIGNATURE, GITHUB_KEY) is True


def test_changed_body_is_rejected() -> None:
    assert verify_signature(b"Hello, World?", GITHUB_SIGNATURE, GITHUB_KEY) is False


def test_signature_made_with_another_secret_is_rejected() -> None:
    assert verify_signature(GITHUB_BODY, GITHUB_SIGNATURE, "a different key") is False


def test_empty_secret_is_rejected_even_with_a_matching_signature() -> None:
    assert verify_signature(GITHUB_BODY, EMPTY_KEY_SIGNATURE, "") is False


@pytest.mark.parametrize(
    "header",
    [
        None,
        "",
        "sha256=",
        "sha256=é",  # compare_digest raises TypeError for non-ASCII strings
        GITHUB_SIGNATURE.removeprefix("sha256="),
        GITHUB_SIGNATURE[:-1],
    ],
)
def test_missing_or_malformed_header_is_rejected(header: str | None) -> None:
    assert verify_signature(GITHUB_BODY, header, GITHUB_KEY) is False


# --- record_delivery ----------------------------------------------------------


def record(guid: UUID) -> bool:
    return record_delivery(guid=guid, event="workflow_run", action="completed", installation_id=42)


@pytest.mark.django_db
def test_new_delivery_is_recorded() -> None:
    assert record(GUID) is True

    delivery = Delivery.objects.get()
    assert delivery.guid == GUID
    assert (delivery.event, delivery.action) == ("workflow_run", "completed")
    assert delivery.installation_id == 42


@pytest.mark.django_db
def test_repeated_delivery_is_reported_and_not_recorded_again() -> None:
    assert record(GUID) is True
    assert record(GUID) is False

    assert Delivery.objects.count() == 1


@pytest.mark.django_db
def test_different_deliveries_are_both_recorded() -> None:
    assert record(GUID) is True
    assert record(OTHER_GUID) is True


# --- both, through the endpoint -----------------------------------------------


def send(client: Client, *, signature: str) -> Any:
    return client.post(
        "/webhooks/github",
        data=RUN_BODY,
        content_type="application/json",
        headers={
            "X-GitHub-Event": "workflow_run",
            "X-GitHub-Delivery": str(GUID),
            "X-Hub-Signature-256": signature,
        },
    )


@pytest.mark.django_db
@override_settings(GITHUB_WEBHOOK_SECRET=SIGNING_KEY)
def test_redelivery_is_accepted_but_recorded_once(client: Client) -> None:
    assert send(client, signature=RUN_SIGNATURE).status_code == 202
    assert send(client, signature=RUN_SIGNATURE).status_code == 200

    assert Delivery.objects.count() == 1


@pytest.mark.django_db
@override_settings(GITHUB_WEBHOOK_SECRET=SIGNING_KEY)
def test_forged_webhook_is_rejected_and_not_recorded(client: Client) -> None:
    assert send(client, signature=GITHUB_SIGNATURE).status_code == 401

    assert not Delivery.objects.exists()
