from django.contrib import admin

from webhooks.models import Delivery, Installation, Repository


@admin.register(Installation)
class InstallationAdmin(admin.ModelAdmin):  # type: ignore[type-arg]
    list_display = ["id", "account_login", "suspended_at", "created_at"]
    search_fields = ["account_login"]


@admin.register(Repository)
class RepositoryAdmin(admin.ModelAdmin):  # type: ignore[type-arg]
    list_display = ["id", "full_name", "is_private", "created_at"]
    list_filter = ["is_private"]
    search_fields = ["full_name"]
    raw_id_fields = ["installation"]


@admin.register(Delivery)
class DeliveryAdmin(admin.ModelAdmin):  # type: ignore[type-arg]
    list_display = ["guid", "event", "action", "installation_id", "received_at"]
    list_filter = ["event"]
    search_fields = ["guid"]
