from django.contrib import admin

from detection.models import FlakeEvent


@admin.register(FlakeEvent)
class FlakeEventAdmin(admin.ModelAdmin):  # type: ignore[type-arg]
    list_display = ["id", "test", "group_key", "occurred_at"]
    list_select_related = ["test"]
    raw_id_fields = ["test"]
