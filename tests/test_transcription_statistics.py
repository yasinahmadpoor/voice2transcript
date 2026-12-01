"""Verify the admin counts successful jobs by completion date."""

from datetime import UTC, date, datetime, timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase

from apps.transcriptions.models import TranscriptionCompletion


class TranscriptionStatisticsTests(TestCase):
    url = "/admin/web/transcriptioncompletion/"

    def test_counts_completions_across_tehran_midnight(self):
        admin = get_user_model().objects.create_superuser("statistics-admin")
        self.client.force_login(admin)
        midnight = datetime(2026, 1, 20, 20, 30, tzinfo=UTC)
        for finished_at in (
            midnight - timedelta(seconds=1),
            midnight,
            midnight + timedelta(hours=1),
            midnight - timedelta(days=40),
        ):
            TranscriptionCompletion.objects.create(finished_at=finished_at.timestamp())
        TranscriptionCompletion.objects.create(finished_at=None)

        self.assertContains(self.client.get("/admin/"), self.url)
        with patch("django.utils.timezone.now", return_value=midnight + timedelta(hours=6)):
            response = self.client.get(self.url)
        self.assertContains(response, "Transcription statistics")
        self.assertEqual(response.context["total_completed"], 5)
        self.assertEqual(response.context["completed_today"], 2)
        daily = dict(response.context["daily_counts"])
        self.assertEqual(len(daily), 30)
        self.assertEqual(daily[date(2026, 1, 21)], 2)
        self.assertEqual(daily[date(2026, 1, 20)], 1)
        self.assertEqual(daily[date(2026, 1, 19)], 0)

    def test_staff_without_view_permission_cannot_see_statistics(self):
        staff = get_user_model().objects.create_user("statistics-staff", is_staff=True)
        self.client.force_login(staff)
        self.assertEqual(self.client.get(self.url).status_code, 403)
