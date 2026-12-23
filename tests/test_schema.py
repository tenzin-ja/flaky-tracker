"""Checks the rules the database itself enforces: constraints and cascades.

Models are used through their modules because pytest would try to collect an
imported class named `Test` as a test.
"""

import uuid
from datetime import UTC, datetime

import pytest
from django.apps import apps
from django.contrib import admin
from django.db import IntegrityError, transaction

from comments import models as comments
from detection import models as detection
from ingest import models as ingest
from webhooks import models as webhooks

pytestmark = pytest.mark.django_db

STARTED_AT = datetime(2026, 12, 16, 0, 57, 43, tzinfo=UTC)
PROJECT_APPS = {"webhooks", "ingest", "detection", "comments"}


@pytest.fixture
def repo() -> webhooks.Repository:
    installation = webhooks.Installation.objects.create(id=1, account_login="example-dev")
    return webhooks.Repository.objects.create(
        id=10, installation=installation, full_name="example-dev/playground", is_private=False
    )


def make_run(
    repo: webhooks.Repository, *, run_id: int = 4000, run_attempt: int = 1
) -> ingest.WorkflowRun:
    return ingest.WorkflowRun.objects.create(
        repo=repo,
        run_id=run_id,
        run_attempt=run_attempt,
        workflow_id=7,
        workflow_name="CI",
        event="pull_request",
        head_sha="a" * 40,
        run_started_at=STARTED_AT,
    )


def make_artifact(run: ingest.WorkflowRun, *, artifact_id: int) -> ingest.Artifact:
    return ingest.Artifact.objects.create(
        id=artifact_id,
        workflow_run=run,
        name=f"test-results-unit-{run.run_attempt}",
        suite="unit",
        attempt=run.run_attempt,
        size_bytes=1,
        status=ingest.Artifact.Status.COMPLETE,
        processed_at=STARTED_AT,
    )


def make_test(repo: webhooks.Repository, *, suite: str = "unit") -> ingest.Test:
    return ingest.Test.objects.create(
        repo=repo,
        workflow_id=7,
        suite=suite,
        key_hash="b" * 64,
        test_key="tests.test_auth::test_login",
        name="test_login",
    )


def make_result(
    test: ingest.Test, artifact: ingest.Artifact, outcome: ingest.TestResult.Outcome
) -> ingest.TestResult:
    return ingest.TestResult.objects.create(
        test=test,
        workflow_run=artifact.workflow_run,
        artifact=artifact,
        outcome=outcome,
        occurred_at=STARTED_AT,
        group_key="run:4000",
    )


def make_section(
    pr_comment: comments.PrComment, run: ingest.WorkflowRun
) -> comments.PrCommentSection:
    return comments.PrCommentSection.objects.create(
        pr_comment=pr_comment,
        workflow_id=run.workflow_id,
        workflow_run=run,
        head_sha=run.head_sha,
        run_attempt=run.run_attempt,
        run_started_at=run.run_started_at,
        body_markdown="1 of 3 tests failed",
    )


def test_repeated_delivery_is_rejected() -> None:
    guid = uuid.uuid4()
    webhooks.Delivery.objects.create(guid=guid, event="workflow_run")

    with pytest.raises(IntegrityError), transaction.atomic():
        webhooks.Delivery.objects.create(guid=guid, event="workflow_run")

    assert webhooks.Delivery.objects.count() == 1


def test_each_attempt_of_a_run_gets_its_own_row(repo: webhooks.Repository) -> None:
    make_run(repo, run_attempt=1)
    make_run(repo, run_attempt=2)

    assert ingest.WorkflowRun.objects.filter(run_id=4000).count() == 2


def test_same_attempt_twice_is_rejected(repo: webhooks.Repository) -> None:
    make_run(repo, run_attempt=1)

    with pytest.raises(IntegrityError, match="workflow_run_unique_attempt"), transaction.atomic():
        make_run(repo, run_attempt=1)


def test_attempt_zero_is_rejected(repo: webhooks.Repository) -> None:
    with pytest.raises(IntegrityError, match="workflow_run_attempt_from_one"), transaction.atomic():
        make_run(repo, run_attempt=0)


def test_new_run_waits_to_be_processed(repo: webhooks.Repository) -> None:
    run = make_run(repo)

    assert run.status == ingest.WorkflowRun.Status.PENDING
    assert run.claimed_at is None


def test_same_artifact_for_a_later_attempt_is_rejected(repo: webhooks.Repository) -> None:
    """GitHub can list attempt 1's artifact again, with the same ID, in attempt 2."""
    make_artifact(make_run(repo, run_attempt=1), artifact_id=500)
    second = make_run(repo, run_attempt=2)

    with pytest.raises(IntegrityError, match="ingest_artifact_pkey"), transaction.atomic():
        make_artifact(second, artifact_id=500)


def test_same_test_twice_is_rejected(repo: webhooks.Repository) -> None:
    make_test(repo)

    with pytest.raises(IntegrityError, match="test_unique_identity"), transaction.atomic():
        make_test(repo)


def test_same_name_in_another_suite_is_another_test(repo: webhooks.Repository) -> None:
    make_test(repo, suite="unit")
    make_test(repo, suite="integration")

    assert ingest.Test.objects.count() == 2


def test_both_outcomes_are_kept_across_attempts(repo: webhooks.Repository) -> None:
    test = make_test(repo)
    first = make_artifact(make_run(repo, run_attempt=1), artifact_id=500)
    second = make_artifact(make_run(repo, run_attempt=2), artifact_id=501)

    make_result(test, first, ingest.TestResult.Outcome.FAILED)
    make_result(test, second, ingest.TestResult.Outcome.PASSED)

    outcomes = test.results.order_by("workflow_run__run_attempt").values_list("outcome", flat=True)
    assert list(outcomes) == ["failed", "passed"]


def test_second_result_in_one_attempt_is_rejected(repo: webhooks.Repository) -> None:
    test = make_test(repo)
    artifact = make_artifact(make_run(repo), artifact_id=500)
    make_result(test, artifact, ingest.TestResult.Outcome.FAILED)

    with (
        pytest.raises(IntegrityError, match="test_result_unique_per_attempt"),
        transaction.atomic(),
    ):
        make_result(test, artifact, ingest.TestResult.Outcome.PASSED)


def test_flake_is_counted_once_per_group(repo: webhooks.Repository) -> None:
    test = make_test(repo)
    detection.FlakeEvent.objects.create(test=test, group_key="run:4000", occurred_at=STARTED_AT)
    detection.FlakeEvent.objects.create(test=test, group_key="run:4001", occurred_at=STARTED_AT)

    with pytest.raises(IntegrityError, match="flake_event_unique_per_group"), transaction.atomic():
        detection.FlakeEvent.objects.create(test=test, group_key="run:4000", occurred_at=STARTED_AT)


def test_pull_request_has_one_comment(repo: webhooks.Repository) -> None:
    comments.PrComment.objects.create(repo=repo, pr_number=1)

    with pytest.raises(IntegrityError, match="pr_comment_unique_per_pr"), transaction.atomic():
        comments.PrComment.objects.create(repo=repo, pr_number=1)


def test_workflow_has_one_section_per_comment(repo: webhooks.Repository) -> None:
    pr_comment = comments.PrComment.objects.create(repo=repo, pr_number=1)
    make_section(pr_comment, make_run(repo, run_attempt=1))
    second = make_run(repo, run_attempt=2)

    with (
        pytest.raises(IntegrityError, match="pr_comment_section_unique_workflow"),
        transaction.atomic(),
    ):
        make_section(pr_comment, second)


def test_uninstall_deletes_everything_except_deliveries(repo: webhooks.Repository) -> None:
    webhooks.Delivery.objects.create(guid=uuid.uuid4(), event="workflow_run", installation_id=1)
    run = make_run(repo)
    test = make_test(repo)
    make_result(test, make_artifact(run, artifact_id=500), ingest.TestResult.Outcome.FAILED)
    detection.FlakeEvent.objects.create(test=test, group_key="run:4000", occurred_at=STARTED_AT)
    make_section(comments.PrComment.objects.create(repo=repo, pr_number=1), run)

    webhooks.Installation.objects.get(id=1).delete()

    left = {
        model.__name__
        for model in apps.get_models()
        if model._meta.app_label in PROJECT_APPS and model._default_manager.exists()
    }
    assert left == {"Delivery"}


def test_run_id_and_comment_id_always_mean_githubs_ids() -> None:
    """Foreign keys are named workflow_run and pr_comment, never run or comment."""
    columns = {
        (model.__name__, field.column)
        for model in apps.get_models()
        if model._meta.app_label in PROJECT_APPS
        for field in model._meta.concrete_fields
    }

    assert {name for name, column in columns if column == "run_id"} == {"WorkflowRun"}
    assert {name for name, column in columns if column == "workflow_run_id"} == {
        "Artifact",
        "TestResult",
        "PrCommentSection",
    }
    assert {name for name, column in columns if column == "comment_id"} == {"PrComment"}
    assert {name for name, column in columns if column == "pr_comment_id"} == {"PrCommentSection"}


def test_every_model_is_in_the_admin() -> None:
    missing = [
        model.__name__
        for model in apps.get_models()
        if model._meta.app_label in PROJECT_APPS and not admin.site.is_registered(model)
    ]
    assert missing == []
