from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import TCFChallenge, TCFChallengeAttempt, TCFDailyProgress
from .services.daily_tcf import SKILLS, daily_audio_name
from .services.daily_tcf_bank import TOPICS
from .services.tcf_challenge import comparison, practice_material


@override_settings(ALLOWED_HOSTS=["immigration97.com"])
class TCFChallengeTests(TestCase):
    def setUp(self):
        self.host = {"secure": True, "HTTP_HOST": "immigration97.com"}
        self.home = reverse("preparation_tests:tcf_challenge")
        self.report_url = reverse("preparation_tests:tcf_challenge_report")
        self.today = timezone.localdate()
        self.user = get_user_model().objects.create_user(username="challenge-learner")
        media_root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(override_settings(MEDIA_ROOT=media_root))
        for topic in TOPICS:
            path = media_root / daily_audio_name(topic["co"]["document"])
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"audio placeholder")

    def enroll(self):
        self.client.force_login(self.user)
        response = self.client.post(self.home, {"target_level": "B2", "exam_date": self.today + timedelta(days=20)}, **self.host)
        self.assertRedirects(response, self.home, fetch_redirect_response=False)
        return TCFChallenge.objects.get(user=self.user)

    def session_url(self, day, skill):
        return reverse("preparation_tests:tcf_challenge_session", args=[day, skill])

    def complete(self, day, skill, correct=True):
        url = self.session_url(day, skill)
        view = self.client.get(url, **self.host)
        self.assertEqual(view.status_code, 200)
        key = view.context["daily"]["key"]
        self.assertEqual(self.client.post(url, {"action": "start", "day": key}, **self.host).status_code, 302)
        attempt = TCFChallengeAttempt.objects.get(day=day, skill=skill)
        material = practice_material(day, skill, attempt.topic_index)
        active = self.client.get(url, **self.host)
        payload = {"action": "submit", "day": key}
        if skill in ("ce", "co"):
            self.assertNotIn("answer", active.context["daily"]["questions"][0])
            if skill == "co":
                self.assertNotContains(active, material["document"])
            if correct:
                payload.update({f"answer_{i}": item["answer"] for i, item in enumerate(material["questions"])})
        else:
            payload["production"] = "Je présente mon idée principale puis je donne une raison et un exemple précis."
        self.assertEqual(self.client.post(url, payload, **self.host).status_code, 302)
        return self.client.get(url, **self.host)

    def test_public_entry_and_access_isolation(self):
        self.assertContains(self.client.get(self.home, **self.host), "Objectif Jour J")
        self.assertContains(self.client.get(reverse("preparation_tests:tcf_hub"), **self.host), self.home)
        self.enroll()
        self.assertEqual(self.client.get(self.report_url, **self.host).status_code, 404)
        self.assertEqual(self.client.get(self.session_url(14, "ce"), **self.host).status_code, 404)
        self.complete(1, "ce")
        other = get_user_model().objects.create_user(username="other-learner")
        self.client.force_login(other)
        self.assertEqual(self.client.get(self.session_url(1, "ce"), **self.host).status_code, 404)
        self.assertFalse(TCFDailyProgress.objects.exists())

    def test_targeted_days_and_end_to_end_comparison(self):
        challenge = self.enroll()
        for skill in SKILLS:
            self.complete(1, skill, correct=skill != "ce")
        self.assertTrue(self.client.get(self.home, **self.host).context["waiting"])
        seen = set()
        for day in range(2, 14):
            with patch("preparation_tests.views_tcf_challenge.timezone.localdate", return_value=self.today + timedelta(days=day - 1)):
                home = self.client.get(self.home, **self.host)
                task, = home.context["tasks"]
                if day == 2:
                    self.assertEqual(task["skill"], "ce")
                    self.assertContains(self.client.get(self.session_url(day, "ce"), **self.host), "À retravailler dans cette séance")
                self.assertNotIn(task["skill"], seen)
                seen.add(task["skill"])
                self.complete(day, task["skill"])
                if len(seen) == 4:
                    seen.clear()
        with patch("preparation_tests.views_tcf_challenge.timezone.localdate", return_value=self.today + timedelta(days=13)):
            for skill in SKILLS:
                self.complete(14, skill)
            final_listening = challenge.attempts.get(day=14, skill="co")
            final_listening.state["overtime"] = True
            final_listening.save(update_fields=["state"])
            dashboard = self.client.get(self.home, **self.host)
        self.assertContains(dashboard, "Défi terminé")
        self.assertContains(dashboard, "Mes prochaines révisions")
        self.assertContains(dashboard, self.report_url)
        self.assertEqual([step["skill"] for step in dashboard.context["revision_plan"]], ["ee", "eo", "co"])
        self.assertEqual(dashboard.context["revision_plan"][0]["url"], self.session_url(14, "ee"))
        self.assertContains(dashboard, "Oral du jour 1")
        self.assertContains(dashboard, "Oral du jour 14")
        report = self.client.get(self.report_url, **self.host)
        self.assertEqual(report.status_code, 200)
        self.assertEqual(report["Content-Type"], "application/pdf")
        self.assertIn("immigration97-bilan-objectif-jour-j.pdf", report["Content-Disposition"])
        self.assertIn("no-store", report["Cache-Control"])
        self.assertTrue(b"".join(report.streaming_content).startswith(b"%PDF-"))
        other = get_user_model().objects.create_user(username="another-report-reader")
        self.client.force_login(other)
        self.assertEqual(self.client.get(self.report_url, **self.host).status_code, 404)
        rows = {row["skill"]: row for row in comparison(challenge, challenge.attempts.all())}
        self.assertEqual(rows["ce"]["difference"], 3)
        self.assertNotEqual(rows["eo"]["before_recording"], rows["eo"]["after_recording"])
        for skill in SKILLS:
            first = challenge.attempts.get(day=1, skill=skill)
            final = challenge.attempts.get(day=14, skill=skill)
            self.assertNotEqual(first.topic_index, final.topic_index)
            self.assertEqual(practice_material(1, skill, first.topic_index)["duration"],
                             practice_material(14, skill, final.topic_index)["duration"])

    def test_written_feedback_is_saved_and_retry_reuses_it(self):
        self.enroll()
        self.complete(1, "ee")
        url = reverse("preparation_tests:tcf_challenge_correction", args=[1, "ee"])
        feedback = {"score": 81, "feedback": "Exemple concret.", "coaching": {"version": "v1", "priorities": []}}
        with patch("preparation_tests.views_tcf_challenge.evaluate_daily_production", return_value=feedback) as evaluate:
            self.assertEqual(self.client.post(url, **self.host).json()["result"], feedback)
            self.assertEqual(self.client.post(url, **self.host).json()["result"], feedback)
        evaluate.assert_called_once()
        self.assertContains(self.client.get(self.session_url(1, "ee"), **self.host), "Exemple concret.")

    def test_oral_recording_can_be_transcribed_in_the_challenge(self):
        self.enroll()
        self.complete(1, "eo")
        url = reverse("preparation_tests:tcf_challenge_correction", args=[1, "eo"])
        audio = SimpleUploadedFile("reply.webm", b"audio", content_type="audio/webm")
        transcript = "Le bénévolat aide les jeunes à rencontrer des gens et à découvrir leurs intérêts."
        with patch("preparation_tests.views_tcf_challenge.transcribe_daily_audio", return_value=transcript), patch(
            "preparation_tests.views_tcf_challenge.evaluate_daily_production", return_value={"score": 75}
        ):
            response = self.client.post(url, {"audio": audio}, **self.host)
        self.assertEqual(response.json()["transcript"], transcript)
        self.assertEqual(TCFChallengeAttempt.objects.get(day=1, skill="eo").state["production"], transcript)
        self.assertFalse(TCFDailyProgress.objects.exists())
