"""Checks that the webhook fixtures are safe to publish and have the fields the design needs."""

import json
import re
from pathlib import Path
from typing import Any

import pytest

WEBHOOKS = Path(__file__).parent / "fixtures" / "webhooks"
FIXTURES = sorted(WEBHOOKS.glob("*.json"))


def load(name: str) -> dict[str, Any]:
    payload: dict[str, Any] = json.loads((WEBHOOKS / name).read_bytes())
    return payload


@pytest.mark.parametrize("path", FIXTURES, ids=lambda path: path.name)
def test_fixture_has_no_private_values(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    emails = set(re.findall(r"[\w.+-]+@[\w-]+\.[\w.-]+", text))
    assert emails <= {"dev@example.com", "git@github.com"}
    assert set(re.findall(r"\bIv[0-9A-Za-z.]{10,}", text)) <= {"Iv00EXAMPLECLIENTID0"}
    assert "ngrok" not in text


@pytest.mark.parametrize("conclusion", ["success", "failure"])
def test_completed_run_has_the_fields_we_rely_on(conclusion: str) -> None:
    payload = load(f"workflow_run.completed.{conclusion}.json")
    run = payload["workflow_run"]

    assert payload["action"] == "completed"
    assert run["conclusion"] == conclusion
    assert run["run_attempt"] == 1
    assert len(run["head_sha"]) == 40
    assert run["head_repository"]["id"] == payload["repository"]["id"]  # not a fork
    assert run["pull_requests"] == []
    assert payload["installation"]["id"]


def test_requested_and_completed_describe_the_same_run() -> None:
    requested = load("workflow_run.requested.json")["workflow_run"]
    completed = load("workflow_run.completed.success.json")["workflow_run"]

    assert requested["id"] == completed["id"]
    assert requested["conclusion"] is None


def test_rerun_keeps_the_run_id_and_changes_the_attempt() -> None:
    first = load("workflow_run.completed.pull_request.attempt_1.json")["workflow_run"]
    second = load("workflow_run.completed.pull_request.attempt_2.json")["workflow_run"]

    assert first["id"] == second["id"]
    assert first["head_sha"] == second["head_sha"]
    assert (first["run_attempt"], first["conclusion"]) == (1, "success")
    assert (second["run_attempt"], second["conclusion"]) == (2, "failure")


def test_pull_request_run_lists_its_pr() -> None:
    run = load("workflow_run.completed.pull_request.attempt_1.json")["workflow_run"]

    assert run["event"] == "pull_request"
    assert [pr["number"] for pr in run["pull_requests"]] == [1]
    assert run["pull_requests"][0]["head"]["sha"] == run["head_sha"]


def test_push_to_main_lists_no_pr() -> None:
    run = load("workflow_run.completed.push.json")["workflow_run"]

    assert run["event"] == "push"
    assert run["head_branch"] == "main"
    assert run["pull_requests"] == []


def test_installation_matches_the_designed_permissions() -> None:
    payload = load("installation.created.json")

    assert payload["action"] == "created"
    assert payload["installation"]["permissions"] == {
        "actions": "read",
        "metadata": "read",
        "pull_requests": "write",
    }
    assert payload["installation"]["events"] == ["workflow_run"]


def test_added_repository_belongs_to_the_same_installation() -> None:
    created = load("installation.created.json")
    added = load("installation_repositories.added.json")

    assert added["action"] == "added"
    assert added["installation"]["id"] == created["installation"]["id"]
    assert added["installation"]["account"]["login"]
    [repository] = added["repositories_added"]
    assert repository.keys() == created["repositories"][0].keys()
    assert repository["id"] != created["repositories"][0]["id"]


def test_run_id_is_too_big_for_a_32_bit_integer() -> None:

    run = load("workflow_run.completed.success.json")["workflow_run"]
    assert run["id"] > 2_147_483_647
