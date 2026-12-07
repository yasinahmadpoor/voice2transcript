"""Admin provider removal with retained-job protection and permanent seed intent."""

import json
from pathlib import Path

from django.db import connections

from ..models import TranscriptionJob, TranscriptionSettings
from .providers import provider_write
from .seeding import GEMINI_SEED_KEY


class ProviderDeletionError(Exception):
    pass


def provider_deletion_reason(provider):
    if provider.is_default:
        return "Choose another default provider before deleting this one."
    alias = provider._state.db or "default"
    if "jobs" not in connections[alias].introspection.table_names():
        return ""
    candidates = TranscriptionJob.objects.using(alias).filter(
        status__in=["queued", "processing", "cancelling", "failed", "cancelled"]
    ).values_list("settings", "status", "input_path")
    for raw, status, input_path in candidates.iterator():
        if status in {"failed", "cancelled"} and not Path(input_path).is_file():
            continue
        try:
            settings = json.loads(raw)
            reference = settings.get("provider", "env")
        except (ValueError, AttributeError, TypeError):
            return "A recording has unreadable provider settings. Remove or repair it before deleting providers."
        if str(reference).lstrip("0") == str(provider.pk) or (
            reference == "env" and provider.seed_key == GEMINI_SEED_KEY
        ):
            return "This provider is still needed by queued, running, or retryable recordings. Complete or remove those recordings first."
    return ""


def delete_providers(queryset):
    with provider_write(using=queryset.db):
        providers = list(queryset.select_for_update())
        for provider in providers:
            reason = provider_deletion_reason(provider)
            if reason:
                raise ProviderDeletionError(f"{provider.name}: {reason}")
        if any(provider.seed_key == GEMINI_SEED_KEY for provider in providers):
            TranscriptionSettings.objects.using(queryset.db).update_or_create(
                pk=1, defaults={"gemini_seed_deleted": True}
            )
        queryset.delete()
