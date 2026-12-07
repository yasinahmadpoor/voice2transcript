"""Admin deletion, retained jobs, permanent seed suppression, and upload races."""

import io
import json
import os
import re
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import connection
from django.test import Client, SimpleTestCase, TransactionTestCase

from apps.transcriptions.models import ModelProvider, TranscriptionJob, TranscriptionSettings
from apps.transcriptions.services import jobs
from apps.transcriptions.services.queue import JobQueue
from apps.transcriptions.services.seeding import GEMINI_SEED_KEY, seed_gemini_provider
from common.http import APIError


class ProviderDeletionTests(TransactionTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.created_job_table = "jobs" not in connection.introspection.table_names()
        if cls.created_job_table:
            with connection.schema_editor() as editor:
                editor.create_model(TranscriptionJob)

    @classmethod
    def tearDownClass(cls):
        if cls.created_job_table:
            with connection.schema_editor() as editor:
                editor.delete_model(TranscriptionJob)
        super().tearDownClass()

    def setUp(self):
        TranscriptionJob.objects.all().delete()
        TranscriptionSettings.objects.get_or_create(pk=1)
        self.user = get_user_model().objects.create_superuser("deletion-admin")
        self.client.force_login(self.user)
        self.default = ModelProvider.objects.create(name="Keep default", kind="gemini", model="primary", is_default=True)
        self.provider = ModelProvider.objects.create(name="Removable", kind="gemini", model="other")
        self.provider.set_api_key("fake-delete-secret")
        self.provider.save()
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)

    def url(self, provider=None):
        return f"/admin/web/modelprovider/{(provider or self.provider).pk}/delete/"

    def recording(self, *, provider=None, status="queued", exists=True, settings=None):
        path = Path(self.directory.name) / f"{TranscriptionJob.objects.count()}.wav"
        if exists:
            path.write_bytes(b"synthetic")
        return TranscriptionJob.objects.create(
            id=f"job-{TranscriptionJob.objects.count()}", owner=f"user:{self.user.pk}",
            filename="Recording.wav", input_path=str(path),
            settings=json.dumps(settings if settings is not None else {"provider": str((provider or self.provider).pk)}),
            status=status, created_at=1, queued_at=1, transcript="Saved transcript" if status == "completed" else None,
        )

    def test_single_delete_requires_confirmation_and_does_not_expose_credentials(self):
        response = self.client.get(self.url())
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Removable")
        self.assertNotContains(response, "fake-delete-secret")
        self.assertTrue(ModelProvider.objects.filter(pk=self.provider.pk).exists())
        self.assertEqual(self.client.post(self.url(), {"post": "yes"}).status_code, 302)
        self.assertFalse(ModelProvider.objects.filter(pk=self.provider.pk).exists())

    def test_only_superusers_can_delete_and_csrf_is_required(self):
        staff = get_user_model().objects.create_user("staff", is_staff=True)
        staff.user_permissions.set(Permission.objects.filter(content_type__model="modelprovider"))
        self.client.force_login(staff)
        self.assertEqual(self.client.post(self.url(), {"post": "yes"}).status_code, 403)
        strict = Client(enforce_csrf_checks=True)
        strict.force_login(self.user)
        self.assertEqual(strict.post(self.url(), {"post": "yes"}).status_code, 403)
        page = strict.get(self.url())
        token = re.search(rb'name="csrfmiddlewaretoken" value="([^"]+)"', page.content)[1].decode()
        self.assertEqual(strict.post(self.url(), {"post": "yes", "csrfmiddlewaretoken": token}).status_code, 302)

    def test_default_provider_is_protected_until_another_is_selected(self):
        response = self.client.post(self.url(self.default), {"post": "yes"})
        self.assertContains(response, "Choose another default provider")
        self.assertTrue(ModelProvider.objects.filter(pk=self.default.pk).exists())
        self.provider.make_default()
        self.assertEqual(self.client.post(self.url(self.default), {"post": "yes"}).status_code, 302)

    def test_active_and_retryable_recordings_protect_their_provider(self):
        for status in ("queued", "processing", "cancelling", "failed", "cancelled"):
            with self.subTest(status=status):
                recording = self.recording(status=status)
                response = self.client.post(self.url(), {"post": "yes"})
                self.assertContains(response, "recordings")
                self.assertTrue(ModelProvider.objects.filter(pk=self.provider.pk).exists())
                recording.delete()

    def test_completed_and_expired_history_survive_deletion(self):
        completed = self.recording(status="completed")
        expired = self.recording(status="failed", exists=False)
        self.assertEqual(self.client.post(self.url(), {"post": "yes"}).status_code, 302)
        completed.refresh_from_db()
        self.assertEqual(completed.transcript, "Saved transcript")
        self.assertTrue(TranscriptionJob.objects.filter(pk=expired.pk).exists())

    def test_guards_are_rechecked_after_confirmation_page(self):
        self.assertEqual(self.client.get(self.url()).status_code, 200)
        self.recording()
        self.client.post(self.url(), {"post": "yes"})
        self.assertTrue(ModelProvider.objects.filter(pk=self.provider.pk).exists())

    def test_zero_padded_provider_references_are_protected_and_new_ids_are_canonical(self):
        from apps.transcriptions.forms import TranscriptionForm
        padded = f"000{self.provider.pk}"
        self.recording(settings={"provider": padded})
        self.client.post(self.url(), {"post": "yes"})
        self.assertTrue(ModelProvider.objects.filter(pk=self.provider.pk).exists())
        form = TranscriptionForm({"provider": padded}, {"file": SimpleUploadedFile("test.wav", b"audio")})
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["provider"], str(self.provider.pk))

    def test_bulk_deletion_is_confirmed_and_all_or_nothing(self):
        other = ModelProvider.objects.create(name="Other removable", kind="gemini", model="other")
        url = "/admin/web/modelprovider/"
        data = {"action": "delete_selected", "_selected_action": [str(self.provider.pk), str(self.default.pk)]}
        response = self.client.post(url, data | {"post": "yes"})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(ModelProvider.objects.filter(pk=self.provider.pk).exists())
        data["_selected_action"] = [str(self.provider.pk), str(other.pk)]
        self.assertEqual(self.client.post(url, data).status_code, 200)
        self.assertTrue(ModelProvider.objects.filter(pk=other.pk).exists())
        self.assertEqual(self.client.post(url, data | {"post": "yes"}).status_code, 302)
        self.assertFalse(ModelProvider.objects.filter(pk__in=[self.provider.pk, other.pk]).exists())

    def test_deleted_seed_stays_deleted_when_startup_command_runs_again(self):
        with patch.dict("os.environ", {"GEMINI_API_KEY": "fake-seed-key", "GOOGLE_API_KEY": ""}):
            provider, _ = seed_gemini_provider()
            self.assertEqual(self.client.post(self.url(provider), {"post": "yes"}).status_code, 302)
            self.assertTrue(TranscriptionSettings.objects.get(pk=1).gemini_seed_deleted)
            self.assertEqual(seed_gemini_provider(), (None, False))
            output = io.StringIO()
            call_command("seed_providers", stdout=output)
            self.assertIn("deleted", output.getvalue())
            self.assertFalse(ModelProvider.objects.filter(seed_key=GEMINI_SEED_KEY).exists())

    def test_legacy_env_and_missing_provider_jobs_protect_the_seed(self):
        self.provider.seed_key = GEMINI_SEED_KEY
        self.provider.save()
        for settings in ({}, {"provider": "env"}):
            with self.subTest(settings=settings):
                recording = self.recording(settings=settings)
                self.client.post(self.url(), {"post": "yes"})
                self.assertTrue(ModelProvider.objects.filter(pk=self.provider.pk).exists())
                recording.delete()

    def test_bulk_seed_deletion_is_permanent_and_blocked_batches_do_not_mark_it_deleted(self):
        self.provider.seed_key = GEMINI_SEED_KEY
        self.provider.save()
        data = {"action": "delete_selected", "post": "yes",
                "_selected_action": [str(self.provider.pk), str(self.default.pk)]}
        self.client.post("/admin/web/modelprovider/", data)
        self.assertFalse(TranscriptionSettings.objects.get(pk=1).gemini_seed_deleted)
        data["_selected_action"] = [str(self.provider.pk)]
        self.assertEqual(self.client.post("/admin/web/modelprovider/", data).status_code, 302)
        self.assertTrue(TranscriptionSettings.objects.get(pk=1).gemini_seed_deleted)
        self.assertEqual(seed_gemini_provider(), (None, False))

    def test_upload_rechecks_provider_after_file_write_before_enqueuing(self):
        from apps.transcriptions.services.provider_deletion import delete_providers
        queue = JobQueue(Path(self.directory.name), lambda *args: "unused")
        upload = SimpleUploadedFile("voice.wav", b"synthetic")
        def chunks(*args, **kwargs):
            delete_providers(ModelProvider.objects.filter(pk=self.provider.pk))
            yield b"synthetic"
        upload.chunks = chunks
        parameters = {"provider": str(self.provider.pk), "model": "other", "fallback_model": "", "chunk_minutes": 20,
                      "language_hint": "", "prompt": "Transcribe"}
        with self.assertRaises(APIError):
            jobs.submit_recording(queue, "user:1", upload, parameters)
        self.assertEqual(queue.list("user:1")["jobs"], [])
        self.assertEqual(list(queue.uploads.iterdir()), [])


class ProviderDeletionWALTests(SimpleTestCase):
    def test_single_and_bulk_deletion_tolerate_an_unrelated_queue_writer(self):
        script = textwrap.dedent('''
            import os, threading
            from pathlib import Path
            from unittest.mock import patch
            import django
            django.setup()
            from django.core.management import call_command
            from django.contrib.auth import get_user_model
            from django.test import Client
            from apps.transcriptions.models import ModelProvider
            from apps.transcriptions import admin as provider_admin
            from apps.transcriptions.services.provider_deletion import provider_deletion_reason
            from apps.transcriptions.services.queue import JobQueue
            call_command('migrate', verbosity=0, interactive=False)
            user = get_user_model().objects.create_superuser('wal-admin')
            client = Client(raise_request_exception=False)
            client.force_login(user)
            default = ModelProvider.objects.create(name='Default', kind='gemini', model='test', is_default=True)
            queue = JobQueue(Path(os.environ['JOB_DATA_DIR']), lambda *args: 'unused')
            for bulk in (False, True):
                provider = ModelProvider.objects.create(name='Delete '+str(bulk), kind='gemini', model='test')
                source = queue.uploads / ('unrelated-'+str(bulk)+'.wav')
                source.write_bytes(b'synthetic')
                queue.enqueue('job-'+str(bulk), 'owner', source.name, source, {'provider':str(default.pk)})
                done = threading.Event()
                writers = []
                errors = []
                def write():
                    try:
                        queue._claim()
                    except Exception as error:
                        errors.append(type(error).__name__)
                    finally:
                        done.set()
                def inspect(obj):
                    result = provider_deletion_reason(obj)
                    if not writers:
                        thread = threading.Thread(target=write)
                        writers.append(thread)
                        thread.start()
                        # Under the write reservation this waits briefly; without it,
                        # the worker commits and invalidates the admin read snapshot.
                        done.wait(0.15)
                    return result
                with patch.object(provider_admin, 'provider_deletion_reason', side_effect=inspect):
                    response = client.post('/admin/web/modelprovider/' if bulk else f'/admin/web/modelprovider/{provider.pk}/delete/',
                        {'action':'delete_selected','_selected_action':str(provider.pk),'post':'yes'} if bulk else {'post':'yes'})
                for thread in writers:
                    thread.join(5)
                assert response.status_code == 302, (bulk, response.status_code)
                assert done.is_set() and not errors, errors
                assert not ModelProvider.objects.filter(pk=provider.pk).exists()
            print('Single and bulk WAL deletion passed')
        ''')
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run(
                [sys.executable, "-c", script], cwd=Path(__file__).resolve().parents[1],
                env=os.environ | {"DJANGO_SETTINGS_MODULE": "config.settings.production", "JOB_DATA_DIR": directory,
                                  "DJANGO_SECRET_KEY": "wal-test-only-stable-key", "DJANGO_ALLOWED_HOSTS": "testserver"},
                capture_output=True, text=True, timeout=30,
            )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
