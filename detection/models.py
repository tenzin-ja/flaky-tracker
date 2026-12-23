from django.db import models

from ingest.models import Test


class FlakeEvent(models.Model):
    """A test that both passed and failed on the same code, counted once per group."""

    test = models.ForeignKey(Test, on_delete=models.CASCADE, related_name="flake_events")
    group_key = models.CharField(max_length=128)
    occurred_at = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["test", "group_key"], name="flake_event_unique_per_group"
            ),
        ]
        indexes = [
            models.Index(fields=["test", "-occurred_at"], name="flake_event_history_idx"),
        ]

    def __str__(self) -> str:
        return f"test {self.test_id} in {self.group_key}"
