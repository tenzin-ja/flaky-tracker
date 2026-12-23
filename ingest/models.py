from django.db import models

from webhooks.models import Repository


class WorkflowRun(models.Model):
    """One attempt of one workflow run.

    "Re-run" on GitHub keeps `run_id` and increases `run_attempt`, so each
    attempt gets its own row and their results can be compared.
    """

    class Status(models.TextChoices):
        PENDING = "pending"
        PROCESSING = "processing"
        PROCESSED = "processed"
        PARTIAL = "partial"
        UNSUPPORTED = "unsupported"
        REJECTED = "rejected"
        FAILED = "failed"

    class DiagnosticCode(models.TextChoices):
        """Why a run ended the way it did. Never contains report content."""

        TESTS_NOT_RERUN = "tests_not_rerun"
        REPORT_MISSING = "report_missing"

    repo = models.ForeignKey(Repository, on_delete=models.CASCADE, related_name="workflow_runs")
    run_id = models.BigIntegerField()  # GitHub's run ID, shared by all attempts
    run_attempt = models.PositiveIntegerField()
    workflow_id = models.BigIntegerField()
    workflow_name = models.CharField(max_length=1024)  # display only; it can change
    event = models.CharField(max_length=100)
    head_sha = models.CharField(max_length=64)
    pr_number = models.PositiveIntegerField(null=True, blank=True)
    run_started_at = models.DateTimeField()

    status = models.CharField(max_length=20, choices=Status, default=Status.PENDING)
    claimed_at = models.DateTimeField(null=True, blank=True)  # when the job is started by a worker
    attempts = models.PositiveIntegerField(default=0)  # times processing was started
    diagnostic_code = models.CharField(
        max_length=50, choices=DiagnosticCode, blank=True, default=""
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["run_id", "run_attempt"], name="workflow_run_unique_attempt"
            ),
            # GitHub counts attempts from 1. PositiveIntegerField still allows 0.
            models.CheckConstraint(
                condition=models.Q(run_attempt__gte=1), name="workflow_run_attempt_from_one"
            ),
        ]
        indexes = [
            # The sweep looks for runs that have been waiting too long.
            models.Index(fields=["status", "created_at"], name="workflow_run_sweep_idx"),
        ]

    def __str__(self) -> str:
        return f"run {self.run_id} attempt {self.run_attempt}"


class Artifact(models.Model):
    """One test report artifact that was handled for a run attempt."""

    class Status(models.TextChoices):
        COMPLETE = "complete"
        PARTIAL = "partial"
        REJECTED = "rejected"

    id = models.BigIntegerField(primary_key=True)  # GitHub's artifact ID
    workflow_run = models.ForeignKey(
        WorkflowRun, on_delete=models.CASCADE, related_name="artifacts"
    )
    name = models.CharField(max_length=255)
    suite = models.CharField(max_length=255)
    attempt = models.PositiveIntegerField()  # from the artifact name's suffix
    size_bytes = models.PositiveBigIntegerField()
    status = models.CharField(max_length=20, choices=Status)
    reject_reason = models.CharField(max_length=255, blank=True, default="")
    processed_at = models.DateTimeField()

    def __str__(self) -> str:
        return self.name


class Test(models.Model):
    """One test, identified by repository, workflow, suite and test key."""

    repo = models.ForeignKey(Repository, on_delete=models.CASCADE, related_name="tests")
    workflow_id = models.BigIntegerField()
    suite = models.CharField(max_length=255)
    # SHA-256 of the full key. The text columns below may be truncated, so two
    # long names could look the same there but still have different hashes.
    key_hash = models.CharField(max_length=64)
    test_key = models.CharField(max_length=1024)
    file = models.CharField(max_length=1024, blank=True, default="")
    classname = models.CharField(max_length=1024, blank=True, default="")
    name = models.CharField(max_length=1024)
    first_seen_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["repo", "workflow_id", "suite", "key_hash"], name="test_unique_identity"
            ),
        ]

    def __str__(self) -> str:
        return self.test_key


class TestResult(models.Model):
    """What one test did in one run attempt."""

    class Outcome(models.TextChoices):
        PASSED = "passed"
        FAILED = "failed"
        SKIPPED = "skipped"

    # No index of its own: the constraint and both indexes below start with it.
    test = models.ForeignKey(Test, on_delete=models.CASCADE, related_name="results", db_index=False)
    workflow_run = models.ForeignKey(
        WorkflowRun, on_delete=models.CASCADE, related_name="test_results"
    )
    artifact = models.ForeignKey(Artifact, on_delete=models.CASCADE, related_name="test_results")
    outcome = models.CharField(max_length=10, choices=Outcome)
    # A runner can retry a test within one attempt, so each outcome is counted.
    passed_count = models.PositiveIntegerField(default=0)
    failed_count = models.PositiveIntegerField(default=0)
    skipped_count = models.PositiveIntegerField(default=0)
    duration_ms = models.PositiveBigIntegerField(null=True, blank=True)
    occurred_at = models.DateTimeField()  # the attempt's run_started_at
    group_key = models.CharField(max_length=128)  # results with the same key ran the same code

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["test", "workflow_run"], name="test_result_unique_per_attempt"
            ),
        ]
        indexes = [
            models.Index(fields=["test", "-occurred_at"], name="test_result_history_idx"),
            models.Index(fields=["test", "group_key"], name="test_result_group_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.outcome} (test {self.test_id}, workflow run {self.workflow_run_id})"
