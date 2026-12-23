from django.contrib import admin

from comments.models import PrComment, PrCommentSection


@admin.register(PrComment)
class PrCommentAdmin(admin.ModelAdmin):  # type: ignore[type-arg]
    list_display = ["id", "repo", "pr_number", "comment_id", "updated_at"]
    list_select_related = ["repo"]
    raw_id_fields = ["repo"]


@admin.register(PrCommentSection)
class PrCommentSectionAdmin(admin.ModelAdmin):  # type: ignore[type-arg]
    list_display = ["id", "pr_comment", "workflow_id", "workflow_run", "run_attempt"]
    list_select_related = ["pr_comment", "workflow_run"]
    raw_id_fields = ["pr_comment", "workflow_run"]
