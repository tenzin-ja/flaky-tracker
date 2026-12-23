from django.db import models

from ingest.models import WorkflowRun
from webhooks.models import Repository


class PrComment(models.Model):
    """The App's one comment on a pull request."""

    repo = models.ForeignKey(Repository, on_delete=models.CASCADE, related_name="pr_comments")
    pr_number = models.PositiveIntegerField()
    # GitHub's comment ID. Null until the comment has been posted.
    comment_id = models.BigIntegerField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["repo", "pr_number"], name="pr_comment_unique_per_pr"),
        ]

    def __str__(self) -> str:
        return f"repository {self.repo_id} PR {self.pr_number}"


class PrCommentSection(models.Model):
    """One workflow's part of the comment, and the run attempt it shows."""

    pr_comment = models.ForeignKey(PrComment, on_delete=models.CASCADE, related_name="sections")
    workflow_id = models.BigIntegerField()
    workflow_run = models.ForeignKey(
        WorkflowRun, on_delete=models.CASCADE, related_name="comment_sections"
    )
    # Copied from the run to decide whether a newer attempt may replace the section.
    head_sha = models.CharField(max_length=64)
    run_attempt = models.PositiveIntegerField()
    run_started_at = models.DateTimeField()
    body_markdown = models.TextField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["pr_comment", "workflow_id"], name="pr_comment_section_unique_workflow"
            ),
        ]

    def __str__(self) -> str:
        return f"workflow {self.workflow_id}"
