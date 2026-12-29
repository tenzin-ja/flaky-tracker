import json
import logging
from typing import Any
from uuid import UUID

from django.conf import settings
from django.core.exceptions import RequestDataTooBig
from django.db import transaction
from django.http import HttpRequest, HttpResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from webhooks.deliveries import record_delivery
from webhooks.installations import save_installation
from webhooks.signatures import verify_signature

logger = logging.getLogger(__name__)


@csrf_exempt  # GitHub can't send a CSRF token. The signature proves who sent the request.
@require_POST
def github_webhook(request: HttpRequest) -> HttpResponse:
    """Receive a GitHub webhook, record it and answer quickly."""
    try:
        body = request.body  # the exact bytes GitHub signed
    except RequestDataTooBig:
        return HttpResponse(status=413)

    signature = request.headers.get("X-Hub-Signature-256")
    if not verify_signature(body, signature, settings.GITHUB_WEBHOOK_SECRET):
        logger.warning("Rejected a webhook with a missing or wrong signature")
        return HttpResponse(status=401)

    try:
        guid = UUID(request.headers.get("X-GitHub-Delivery", ""))
        payload = json.loads(body)
    except ValueError:
        return HttpResponse(status=400)
    if not isinstance(payload, dict):
        return HttpResponse(status=400)

    event = request.headers.get("X-GitHub-Event", "")
    action = payload.get("action")
    repositories: list[dict[str, Any]] | None = None
    match event, action:
        case "workflow_run", "completed":
            pass
        case "installation", "created":
            repositories = payload["repositories"]
        case "installation_repositories", "added":
            repositories = payload["repositories_added"]
        case _:
            return HttpResponse(status=204)

    # One transaction: if saving fails, the delivery isn't recorded either, so it
    # can be redelivered.
    with transaction.atomic():
        is_new = record_delivery(
            guid=guid,
            event=event,
            action=action,
            installation_id=_installation_id(payload),
        )
        if is_new and repositories is not None:
            save_installation(payload["installation"], repositories)

    logger.info("Webhook delivery %s: %s", guid, "recorded" if is_new else "already recorded")
    return HttpResponse(status=202 if is_new else 200)


def _installation_id(payload: dict[str, Any]) -> int | None:
    installation = payload.get("installation")
    return installation.get("id") if isinstance(installation, dict) else None
