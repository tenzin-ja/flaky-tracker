from django.db import models


class Installation(models.Model):
    """One account that installed the GitHub App. Deleting it deletes all its data."""

    id = models.BigIntegerField(primary_key=True)  # GitHub's installation ID
    account_login = models.CharField(max_length=255)
    suspended_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return self.account_login


class Repository(models.Model):
    """One repository the App can access. Removing access deletes the row."""

    id = models.BigIntegerField(primary_key=True)  # GitHub's repository ID
    installation = models.ForeignKey(
        Installation, on_delete=models.CASCADE, related_name="repositories"
    )
    full_name = models.CharField(max_length=255)
    is_private = models.BooleanField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name_plural = "repositories"

    def __str__(self) -> str:
        return self.full_name


class Delivery(models.Model):
    """One webhook delivery. Its primary key rejects a delivery sent twice."""

    guid = models.UUIDField(primary_key=True)  # X-GitHub-Delivery header
    event = models.CharField(max_length=100)
    action = models.CharField(max_length=100, blank=True, default="")
    # Not a foreign key: the delivery can arrive before the installation is
    # recorded, and it must outlive an uninstall to keep rejecting repeats.
    installation_id = models.BigIntegerField(null=True, blank=True)
    received_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name_plural = "deliveries"

    def __str__(self) -> str:
        return f"{self.event} {self.guid}"
