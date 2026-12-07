"""Inspect jobs and use queue operations without editing live worker state."""

from collections import Counter
from datetime import UTC, datetime, time, timedelta
from threading import Lock
from zoneinfo import ZoneInfo

from django.conf import settings
from django.contrib import admin, messages
from django.contrib.admin.actions import delete_selected as standard_delete_selected
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Q
from django.core.exceptions import PermissionDenied
from django.http import Http404, JsonResponse
from django.shortcuts import redirect
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.http import require_POST, require_safe

from apps.transcriptions.services.queue import JobConflict, JobNotFound, QueueFull

from .models import (
    ModelProvider,
    TranscriptionCompletion,
    TranscriptionJob,
    TranscriptionSettings,
)
from .forms import ModelProviderAdminForm
from .services.runtime import get_queue
from .services.connection_test import check_connection
from .services.seeding import GEMINI_SEED_KEY
from .services.providers import provider_change_lock, provider_write
from .services.provider_deletion import (
    ProviderDeletionError,
    delete_providers,
    provider_deletion_reason,
)

_connection_test_lock = Lock()
_statistics_timezone = ZoneInfo("Asia/Tehran")

admin.site.site_header = "Voice to Transcript administration"
admin.site.site_title = "Voice to Transcript"
admin.site.index_title = "Administration"


@admin.register(ModelProvider)
class ModelProviderAdmin(admin.ModelAdmin):
    form = ModelProviderAdminForm
    change_form_template = "admin/transcriptions/modelprovider/change_form.html"
    list_display = ["name", "kind", "model", "is_enabled", "is_default", "has_api_key"]
    readonly_fields = ["is_default", "has_api_key", "seed_key"]
    fields = [
        "name",
        "kind",
        "base_url",
        "api_key",
        "clear_api_key",
        "has_api_key",
        "model",
        "fallback_model",
        "is_enabled",
        "is_default",
        "seed_key",
    ]
    actions = ["use_as_default", "use_seeded_gemini_default", "delete_selected"]

    def get_urls(self):
        return [
            path(
                "<int:object_id>/test-connection/",
                self.admin_site.admin_view(self.test_connection),
                name="web_modelprovider_test_connection",
            ),
        ] + super().get_urls()

    @method_decorator(require_POST)
    def test_connection(self, request, object_id):
        if not self.has_change_permission(request):
            raise PermissionDenied
        provider = self.get_object(request, str(object_id))
        if provider is None:
            raise Http404
        status = 200
        if not _connection_test_lock.acquire(blocking=False):
            result = {
                "ok": False,
                "message": "Another model connection test is running. Try again shortly.",
            }
            status = 429
        else:
            try:
                result = check_connection(provider)
            finally:
                _connection_test_lock.release()
        if request.headers.get("Accept") == "application/json":
            return JsonResponse(result, status=status)
        self.message_user(
            request,
            result["message"],
            messages.SUCCESS if result["ok"] else messages.ERROR,
        )
        return redirect(reverse("admin:web_modelprovider_change", args=[provider.pk]))

    def has_module_permission(self, request):
        return request.user.is_superuser

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_add_permission(self, request):
        return request.user.is_superuser

    def has_change_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser

    def get_deleted_objects(self, objs, request):
        deleted, model_count, permissions, protected = super().get_deleted_objects(objs, request)
        for provider in objs:
            reason = provider_deletion_reason(provider)
            if reason:
                protected.append(f"{provider.name}: {reason}")
        return deleted, model_count, permissions, protected

    def delete_model(self, request, obj):
        delete_providers(self.model.objects.filter(pk=obj.pk))

    def delete_queryset(self, request, queryset):
        delete_providers(queryset)

    def delete_view(self, request, object_id, extra_context=None):
        # Keep the lock outside Django's deletion transaction through its commit.
        context = provider_write() if request.method == "POST" else provider_change_lock
        with context:
            try:
                return super().delete_view(request, object_id, extra_context)
            except ProviderDeletionError as error:
                self.message_user(request, str(error), messages.ERROR)
                return redirect(reverse("admin:web_modelprovider_changelist"))

    @admin.action(description="Delete selected model providers", permissions=["delete"])
    def delete_selected(self, request, queryset):
        try:
            with provider_write():
                return standard_delete_selected(self, request, queryset)
        except ProviderDeletionError as error:
            self.message_user(request, str(error), messages.ERROR)

    @admin.display(boolean=True, description="API key saved")
    def has_api_key(self, obj):
        return bool(obj.api_key_encrypted)

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        if (
            obj.is_enabled
            and not ModelProvider.objects.filter(is_default=True).exists()
        ):
            obj.make_default()

    @admin.action(description="Use selected provider as the default")
    def use_as_default(self, request, queryset):
        if queryset.count() != 1 or not queryset.first().is_enabled:
            self.message_user(
                request, "Select exactly one enabled provider.", messages.ERROR
            )
            return
        queryset.first().make_default()
        self.message_user(request, "Default provider updated for new transcriptions.")

    @admin.action(description="Use seeded Gemini as the default")
    def use_seeded_gemini_default(self, request, queryset):
        provider = ModelProvider.objects.filter(
            seed_key=GEMINI_SEED_KEY, is_enabled=True
        ).first()
        if provider is None:
            self.message_user(
                request,
                "Seeded Gemini is unavailable. Choose an enabled provider as default, or add a new Gemini provider in admin.",
                messages.ERROR,
            )
            return
        provider.make_default()
        self.message_user(
            request, "New transcriptions default to the saved Gemini provider."
        )


@admin.register(TranscriptionSettings)
class TranscriptionSettingsAdmin(admin.ModelAdmin):
    list_display = ["__str__", "active_chunk_concurrency"]
    fields = ["chunk_concurrency", "environment_default"]
    readonly_fields = ["environment_default"]

    def has_module_permission(self, request):
        return request.user.is_superuser

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_change_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_add_permission(self, request):
        return request.user.is_superuser and not self.model.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.display(description="Environment default")
    def environment_default(self, obj):
        return settings.TRANSCRIPTION_CHUNK_CONCURRENCY

    @admin.display(description="Active chunk concurrency")
    def active_chunk_concurrency(self, obj):
        return obj.chunk_concurrency or self.environment_default(obj)


@admin.register(TranscriptionCompletion)
class TranscriptionStatisticsAdmin(admin.ModelAdmin):
    def get_urls(self):
        return [
            path(
                "",
                self.admin_site.admin_view(self.changelist_view),
                name="web_transcriptioncompletion_changelist",
            )
        ]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    @method_decorator(require_safe)
    def changelist_view(self, request, extra_context=None):
        if not self.has_view_permission(request):
            raise PermissionDenied
        today = timezone.now().astimezone(_statistics_timezone).date()
        days = [today - timedelta(days=offset) for offset in range(30)]
        start = datetime.combine(days[-1], time.min, _statistics_timezone).timestamp()
        end = datetime.combine(
            today + timedelta(days=1), time.min, _statistics_timezone
        ).timestamp()
        completions = self.get_queryset(request)
        with transaction.atomic():
            total_completed = completions.count()
            timestamps = completions.filter(
                finished_at__gte=start, finished_at__lt=end
            ).values_list("finished_at", flat=True)
            counts = Counter(
                datetime.fromtimestamp(timestamp, _statistics_timezone).date()
                for timestamp in timestamps.iterator()
            )
        request.current_app = self.admin_site.name
        return TemplateResponse(
            request,
            "admin/transcriptions/statistics.html",
            {
                **self.admin_site.each_context(request),
                "title": "Transcription statistics",
                "total_completed": total_completed,
                "completed_today": counts[today],
                "daily_counts": [(day, counts[day]) for day in days],
            },
        )


@admin.register(TranscriptionJob)
class TranscriptionJobAdmin(admin.ModelAdmin):
    list_display = ["filename", "owner_name", "status", "created", "interrupted"]
    list_filter = ["status", "interrupted"]
    search_fields = ["id", "filename", "owner"]
    readonly_fields = [field.name for field in TranscriptionJob._meta.fields]
    actions = [
        "retry_transcriptions",
        "restart_transcriptions",
        "cancel_transcriptions",
        "remove_recordings",
    ]

    @admin.display(description="Owner", ordering="owner")
    def owner_name(self, job):
        if job.owner.startswith("user:"):
            user = get_user_model().objects.filter(pk=job.owner[5:]).first()
            return user.get_username() if user else f"Deleted account ({job.owner})"
        return job.owner

    def get_search_results(self, request, queryset, search_term):
        results, duplicates = super().get_search_results(request, queryset, search_term)
        ids = (
            get_user_model()
            .objects.filter(username__icontains=search_term)
            .values_list("pk", flat=True)
        )
        return queryset.filter(
            Q(pk__in=results.values("pk")) | Q(owner__in=[f"user:{pk}" for pk in ids])
        ), duplicates

    @admin.display(description="Created", ordering="created_at")
    def created(self, job):
        return datetime.fromtimestamp(job.created_at, UTC)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.action(
        description="Resume or retry selected transcriptions", permissions=["retry"]
    )
    def retry_transcriptions(self, request, queryset):
        self.queue_action(request, queryset, "retry")

    def has_retry_permission(self, request):
        return request.user.is_superuser

    @admin.action(
        description="Restart selected transcriptions from beginning",
        permissions=["retry"],
    )
    def restart_transcriptions(self, request, queryset):
        self.queue_action(request, queryset, "retry", restart=True)

    @admin.action(description="Cancel selected transcriptions", permissions=["cancel"])
    def cancel_transcriptions(self, request, queryset):
        self.queue_action(request, queryset, "cancel")

    def has_cancel_permission(self, request):
        return request.user.is_superuser

    @admin.action(
        description="Remove selected recordings and results", permissions=["remove"]
    )
    def remove_recordings(self, request, queryset):
        self.queue_action(request, queryset, "delete")

    def has_remove_permission(self, request):
        return request.user.is_superuser

    def queue_action(self, request, queryset, operation, **options):
        queue = get_queue()
        succeeded = 0
        for job in queryset:
            try:
                getattr(queue, operation)(job.id, job.owner, **options)
                succeeded += 1
            except (JobConflict, JobNotFound, QueueFull) as exc:
                self.message_user(request, f"{job.filename}: {exc}", messages.WARNING)
        if succeeded:
            self.message_user(
                request, f"{succeeded} recording(s) updated.", messages.SUCCESS
            )
