"""Personal instructions, request precedence, and immutable job snapshots."""

import json
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase

from apps.transcriptions.defaults import API_DEFAULT_PROMPT
from apps.transcriptions.models import ModelProvider
from apps.transcriptions.services.queue import JobQueue


class PromptPreferencesTests(TestCase):
    url = "/transcription/preferences"

    def setUp(self):
        self.user = get_user_model().objects.create_user("prompt-owner")
        self.client.force_login(self.user)

    def save(self, prompt, client=None):
        return (client or self.client).put(
            self.url, json.dumps({"prompt": prompt}), content_type="application/json"
        )

    def preview(self, **data):
        return self.client.post(
            "/transcription/prompt-preview", json.dumps(data),
            content_type="application/json",
        )

    def test_save_persists_exact_text_across_sessions_and_is_private(self):
        initial = self.client.get(self.url)
        self.assertEqual(initial.status_code, 200)
        self.assertEqual(initial.json(), {
            "prompt": API_DEFAULT_PROMPT, "default_prompt": API_DEFAULT_PROMPT,
            "is_custom": False, "max_prompt_length": 20000,
        })
        prompt = "  دستور جلسه\nReturn <plain> text.\n"
        saved = self.save(prompt)
        self.assertEqual(saved.status_code, 200)
        self.assertTrue(saved.json()["is_custom"])
        fresh = Client()
        fresh.force_login(self.user)
        self.assertEqual(fresh.get(self.url).json()["prompt"], prompt)
        other = Client()
        other.force_login(get_user_model().objects.create_user("other-prompt-owner"))
        self.assertEqual(other.get(self.url).json()["prompt"], API_DEFAULT_PROMPT)
        self.save("Other instructions", other)
        other.delete(self.url)
        self.assertEqual(fresh.get(self.url).json()["prompt"], prompt)

    def test_restore_removes_override_and_tracks_current_default(self):
        self.save("Custom instructions")
        restored = self.client.delete(self.url)
        self.assertEqual(restored.status_code, 200)
        self.assertFalse(restored.json()["is_custom"])
        self.assertEqual(restored.json()["prompt"], API_DEFAULT_PROMPT)
        with patch("apps.transcriptions.defaults.API_DEFAULT_PROMPT", "New default"):
            self.assertEqual(self.client.get(self.url).json()["prompt"], "New default")
        self.assertEqual(self.client.delete(self.url).status_code, 200)

    def test_validation_does_not_replace_saved_instructions(self):
        self.assertEqual(self.save("x" * 20000).status_code, 200)
        self.save("Keep these")
        for body in ("{", "[]", "{}", '{"prompt":null}', '{"prompt":12}',
                     '{"prompt":""}', '{"prompt":"  \\n "}',
                     '{"prompt":"valid","user_id":1}',
                     json.dumps({"prompt": "x" * 20001})):
            with self.subTest(body=body[:70]):
                response = self.client.put(self.url, body, content_type="application/json")
                self.assertEqual(response.status_code, 422)
                self.assertEqual(self.client.get(self.url).json()["prompt"], "Keep these")
        self.assertEqual(self.client.put(self.url, "prompt=text", content_type="text/plain").status_code, 422)

    def test_authentication_and_cross_site_protection(self):
        for method in ("get", "put", "delete"):
            self.assertEqual(getattr(Client(), method)(self.url).status_code, 401)
        for method in ("put", "delete"):
            response = getattr(self.client, method)(
                self.url, "{}", content_type="application/json",
                HTTP_ORIGIN="https://other.example",
            )
            self.assertEqual(response.status_code, 403)

    def test_preview_uses_saved_prompt_but_explicit_prompt_takes_precedence(self):
        self.assertEqual(self.preview().json()["effective_prompt"], API_DEFAULT_PROMPT)
        self.save("Personal instructions")
        for fields in ({}, {"prompt": ""}):
            self.assertEqual(self.preview(**fields).json()["effective_prompt"], "Personal instructions")
        self.assertEqual(self.preview(prompt="One-off").json()["effective_prompt"], "One-off")
        self.assertEqual(self.client.get(self.url).json()["prompt"], "Personal instructions")

    def test_submission_resolves_prompt_and_retries_keep_original_snapshot(self):
        ModelProvider.objects.create(name="Provider", kind="gemini", model="primary", is_default=True)
        self.save("Personal instructions")
        with tempfile.TemporaryDirectory() as directory:
            queue = JobQueue(Path(directory), lambda *args: "Transcript")
            with patch("apps.transcriptions.views.get_queue", return_value=queue):
                for extra, expected in (({}, "Personal instructions"), ({"prompt": ""}, "Personal instructions"), ({"prompt": "One-off"}, "One-off")):
                    response = self.client.post("/jobs", {
                        "file": SimpleUploadedFile("recording.wav", b"audio"), **extra,
                    })
                    self.assertEqual(response.status_code, 202, response.content)
                    job_id = response.json()["id"]
                    context_url = f"/jobs/{job_id}/context"
                    before = self.client.get(context_url).json()
                    self.assertEqual(before["prompt"], expected)
                    self.assertEqual(before["effective_prompt"], expected)
                    queue.cancel(job_id, f"user:{self.user.pk}")
                    self.save("Changed preference")
                    self.assertEqual(self.client.post(f"/jobs/{job_id}/retry").status_code, 202)
                    self.assertEqual(self.client.get(context_url).json(), before)
                    self.save("Personal instructions")

    def test_preferences_are_documented(self):
        ModelProvider.objects.create(name="Provider", kind="gemini", model="primary", is_default=True)
        schema = self.client.get("/openapi.json").json()
        self.assertEqual(set(schema["paths"][self.url]), {"get", "put", "delete"})
        put = schema["paths"][self.url]["put"]
        self.assertIn("application/json", put["requestBody"]["content"])
        properties = put["responses"]["200"]["content"]["application/json"]["schema"]["properties"]
        self.assertEqual(set(properties), {"prompt", "default_prompt", "is_custom", "max_prompt_length"})
