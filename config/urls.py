from django.contrib import admin
from django.urls import path

from core.views import healthz
from webhooks.views import github_webhook

urlpatterns = [
    path("admin/", admin.site.urls),
    path("healthz", healthz, name="healthz"),
    path("webhooks/github", github_webhook, name="github-webhook"),
]
