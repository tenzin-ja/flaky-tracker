from django.contrib import admin

from ingest.models import Artifact, Test, TestResult, WorkflowRun

# raw_id_fields shows a foreign key as an ID box. The default is a dropdown
# that loads every row of the other table.


@admin.register(WorkflowRun)
class WorkflowRunAdmin(admin.ModelAdmin):  # type: ignore[type-arg]
    list_display = [
        "id",
        "repo",
        "run_id",
        "run_attempt",
        "event",
        "status",
        "diagnostic_code",
        "claimed_at",
        "created_at",
    ]
    list_filter = ["status", "diagnostic_code", "event"]
    list_select_related = ["repo"]
    search_fields = ["=run_id", "head_sha"]
    raw_id_fields = ["repo"]


@admin.register(Artifact)
class ArtifactAdmin(admin.ModelAdmin):  # type: ignore[type-arg]
    list_display = ["id", "name", "workflow_run", "status", "size_bytes", "processed_at"]
    list_filter = ["status"]
    list_select_related = ["workflow_run"]
    search_fields = ["name"]
    raw_id_fields = ["workflow_run"]


@admin.register(Test)
class TestAdmin(admin.ModelAdmin):  # type: ignore[type-arg]
    list_display = ["id", "test_key", "repo", "suite", "first_seen_at"]
    list_select_related = ["repo"]
    search_fields = ["test_key"]
    raw_id_fields = ["repo"]


@admin.register(TestResult)
class TestResultAdmin(admin.ModelAdmin):  # type: ignore[type-arg]
    list_display = ["id", "test", "workflow_run", "outcome", "group_key", "occurred_at"]
    list_filter = ["outcome"]
    list_select_related = ["test", "workflow_run"]
    raw_id_fields = ["test", "workflow_run", "artifact"]
