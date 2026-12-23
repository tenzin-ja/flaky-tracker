from django.apps import AppConfig


class WebhooksConfig(AppConfig):
    """GitHub webhooks: received deliveries, installations and repositories."""

    name = "webhooks"
