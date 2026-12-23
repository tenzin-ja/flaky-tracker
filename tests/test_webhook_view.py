"""Checks the webhook endpoint's own job: limits, routing and status codes.

Signature checking and recording are replaced here. `test_webhook_security.py`
tests the real ones.
"""

from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest.mock import Mock, patch
from uuid import UUID

import pytest
from django.test import Client

from webhooks import views

WEBHOOKS = Path(__file__).parent / "fixtures" / "webhooks"
GUID = "72d3162e-cc78-11e3-81ab-4c9367dc0958"


@pytest.fixture
def verify() -> Iterator[Mock]:
    with patch.object(views, "verify_signature", return_value=True) as mock:
        yield mock


@pytest.fixture
def record() -> Iterator[Mock]:
    with patch.object(views, "record_delivery", return_value=True) as mock:
        yield mock


def send(client: Client, body: bytes, *, event: str = "workflow_run", guid: str = GUID) -> Any:
    return client.post(
        "/webhooks/github",
        data=body,
        content_type="application/json",
        headers={"X-GitHub-Event": event, "X-GitHub-Delivery": guid},
    )


def fixture(name: str) -> bytes:
    return (WEBHOOKS / name).read_bytes()


@pytest.mark.django_db
@pytest.mark.parametrize(("is_new", "status"), [(True, 202), (False, 200)])
def test_completed_run_is_recorded(
    client: Client, verify: Mock, record: Mock, is_new: bool, status: int
) -> None:
    record.return_value = is_new

    response = send(client, fixture("workflow_run.completed.push.json"))

    assert response.status_code == status
    record.assert_called_once()
    recorded = record.call_args.kwargs
    assert recorded["guid"] == UUID(GUID)
    assert (recorded["event"], recorded["action"]) == ("workflow_run", "completed")
    assert isinstance(recorded["installation_id"], int)


def test_signature_is_checked_against_the_exact_body(
    client: Client, verify: Mock, record: Mock
) -> None:
    verify.return_value = False
    body = b'{ "spacing":   "matters" }'

    assert send(client, body).status_code == 401
    assert verify.call_args.args[0] == body
    record.assert_not_called()


@pytest.mark.parametrize(
    ("event", "name"),
    [("ping", "ping.json"), ("workflow_run", "workflow_run.requested.json")],
)
def test_events_we_do_not_use_are_ignored(
    client: Client, verify: Mock, record: Mock, event: str, name: str
) -> None:
    assert send(client, fixture(name), event=event).status_code == 204
    record.assert_not_called()


@pytest.mark.parametrize("body", [b"", b"not json", b"\xff", b"[]"])
def test_unreadable_body_is_rejected(
    client: Client, verify: Mock, record: Mock, body: bytes
) -> None:
    assert send(client, body).status_code == 400
    record.assert_not_called()


def test_delivery_id_must_be_a_uuid(client: Client, verify: Mock, record: Mock) -> None:
    body = fixture("workflow_run.completed.push.json")

    assert send(client, body, guid="not-a-uuid").status_code == 400
    record.assert_not_called()


def test_body_over_5_mb_is_rejected_before_the_signature_check(
    client: Client, verify: Mock, record: Mock
) -> None:
    limit = 5 * 1024 * 1024

    assert send(client, b"x" * (limit + 1)).status_code == 413
    verify.assert_not_called()

    send(client, b"x" * limit)
    verify.assert_called_once()


def test_only_post_is_allowed(client: Client) -> None:
    assert client.get("/webhooks/github").status_code == 405


def test_csrf_token_is_not_required(verify: Mock, record: Mock) -> None:
    client = Client(enforce_csrf_checks=True)

    assert send(client, fixture("ping.json"), event="ping").status_code == 204
