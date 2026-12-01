import shutil
import subprocess
import tempfile
from datetime import timedelta
from pathlib import Path
from unittest import skipUnless
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .film_models import FilmAccess, FilmAvatar, FilmCharacter, FilmEpisode, FilmProject, FilmScene, FilmShot, FilmTake
from .services import film_media, film_production, film_script


@override_settings(OPENAI_API_KEY="test-openai", HF_API_KEY="test-higgsfield")
class FilmProductionTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.owner = user_model.objects.create_user(username="director", is_staff=True)
        self.other = user_model.objects.create_user(username="other", is_staff=True)
        self.person = user_model.objects.create_user(username="visitor")
        self.client.force_login(self.owner)
        self.project = FilmProject.objects.create(
            owner=self.owner, title="Les voisins de Douala", kind=FilmProject.Kind.SERIES, brief="Deux voisins ouvrent une librairie.",
        )
        self.episode = self.project.episodes.create(title="La première clé", duration=60, subtitle_language="Anglais")
        self.url = reverse("adgen:film_episode", args=[self.episode.pk])

    def step(self):
        FilmEpisode.objects.filter(pk=self.episode.pk).update(next_step_at=timezone.now())
        film_production.run_step(self.episode.pk)
        self.episode.refresh_from_db()

    def test_customer_can_create_avatar_clip_and_finalize_one_draft(self):
        user = self.person
        grant = FilmAccess.objects.create(user=user, video_seconds=10, voice_characters=60, script_requests=2)
        avatar = FilmAvatar.objects.create(
            name="Nadine", look="Veste indigo", pronunciation="Na-dine", portrait="film/authorized.jpg",
            published=True, consent_confirmed=True,
        )
        hidden = FilmAvatar.objects.create(name="Privé", look="Portrait retiré", portrait="film/private.jpg")
        self.client.force_login(user)
        quick = reverse("adgen:film_quick")
        self.assertContains(self.client.get(reverse("adgen:films")), "Créer un clip avec un avatar")
        self.assertNotContains(self.client.get(quick), hidden.name)
        data = {"title": "Mon clip", "avatar": avatar.pk, "direction": "Travelling devant la librairie", "engine": "seedance", "duration": 5}
        self.assertEqual(self.client.post(quick, {**data, "avatar": hidden.pk}).status_code, 400)
        self.assertEqual(self.client.post(quick, data).status_code, 302)
        self.episode = FilmEpisode.objects.get(project__owner=user)
        self.assertEqual(self.episode.project.characters.get().pronunciation, "Na-dine")
        shot = FilmShot.objects.get(scene__episode=self.episode)
        locked_url = reverse("adgen:film_shot", args=[self.episode.pk, shot.pk])
        scene_url = reverse("adgen:film_scene", args=[self.episode.pk, shot.scene_id])
        self.assertContains(self.client.get(scene_url), "Décor et raccords")
        self.episode.max_video_seconds = 10
        self.episode.save(update_fields=["max_video_seconds"])

        def complete(take):
            take.video = "film/complete.mp4"
            take.state = FilmTake.State.READY
            take.save(update_fields=["state", "video"])
            return True

        with patch.object(film_media, "submit_take", side_effect=["draft-id", "final-id"]) as submit, patch.object(film_media, "poll_take", side_effect=complete):
            self.assertEqual(self.client.post(locked_url, {"action": "draft", "confirm_take": "yes"}).status_code, 302)
            self.step()
            self.step()
            draft = shot.takes.get(kind=FilmTake.Kind.DRAFT)
            shot.refresh_from_db()
            self.assertIsNone(shot.selected_take_id)
            self.assertEqual(draft.request_id, "draft-id")
            self.assertEqual(self.client.post(locked_url, {"action": "select", "take": draft.pk}).status_code, 404)
            self.assertContains(self.client.get(locked_url), "Finaliser cette prise en 1080p")
            final_form = {"action": "finalize", "take": draft.pk, "confirm_take": "yes"}
            self.assertEqual(self.client.post(locked_url, final_form).status_code, 302)
            self.step()
            self.step()
            self.assertEqual(self.client.post(locked_url, final_form).status_code, 302)
            self.assertEqual(submit.call_count, 2)
        shot.refresh_from_db()
        final = shot.selected_take
        self.assertEqual((final.request_id, final.source_draft_id), ("final-id", draft.pk))
        self.assertEqual(self.client.post(locked_url, {"action": "select", "take": final.pk, "review_notes": "Raccord conforme"}).status_code, 302)
        grant.refresh_from_db()
        final.refresh_from_db()
        self.assertEqual(grant.video_seconds, 0)
        self.assertEqual(final.review_notes, "Raccord conforme")
        self.assertContains(self.client.get(reverse("adgen:film_episode", args=[self.episode.pk])), "Estimation par minute")
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(scene_url).status_code, 404)

    def test_seedance_draft_and_final_use_distinct_provider_payloads(self):
        scene = FilmScene.objects.create(episode=self.episode, number=1, title="Décor", outline="Test", written=True)
        shot = FilmShot.objects.create(scene=scene, number=1, duration=5, direction="Plan fixe")
        draft = FilmTake.objects.create(shot=shot, engine=shot.engine, kind=FilmTake.Kind.DRAFT, request_id="the-draft")
        final = FilmTake.objects.create(shot=shot, engine=shot.engine, kind=FilmTake.Kind.FINAL, source_draft=draft)
        with patch.object(film_media, "_submit", return_value="another-request") as submit:
            film_media.submit_take(draft)
            first_url, _, first_payload, _ = submit.call_args.args
            self.assertTrue(first_url.endswith("/text-to-video"))
            self.assertTrue(first_payload["draft"])
            film_media.submit_take(final)
            final_url, _, final_payload, _ = submit.call_args.args
            self.assertTrue(final_url.endswith("/finalize-draft"))
            self.assertEqual(final_payload, {"draft_id": "the-draft", "resolution": "1080p"})

    def test_only_future_schedule_and_owner_can_produce(self):
        self.assertContains(self.client.get(reverse("adgen:films")), self.project.title)
        self.assertContains(self.client.get(reverse("adgen:film_project", args=[self.project.pk])), "Personnages et voix")
        start = timezone.now() + timedelta(hours=3)
        data = {
            "action": "program", "scheduled_for": start.isoformat(), "automatic": "on",
            "max_video_seconds": 60, "max_voice_characters": 500, "confirm": "on",
        }
        self.assertEqual(self.client.post(self.url, {**data, "confirm": ""}).status_code, 400)
        self.assertEqual(self.client.post(self.url, data).status_code, 302)
        self.episode.refresh_from_db()
        self.assertEqual(self.episode.state, FilmEpisode.State.WRITING)
        with patch.object(film_script, "write_outline") as writer:
            film_production.run_step(self.episode.pk)
            writer.assert_not_called()
        self.assertEqual(self.client.post(self.url, {"action": "pause"}).status_code, 302)
        self.episode.refresh_from_db()
        self.assertEqual(self.episode.state, FilmEpisode.State.PAUSED)
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.assertEqual(self.client.post(self.url, {"action": "retry", "confirm_retry": "yes"}).status_code, 404)
        self.client.force_login(self.person)
        films = reverse("adgen:films")
        self.assertContains(
            self.client.get(films),
            f'href="{reverse("video_ads_landing")}?format=film#brief-video"',
            status_code=403,
        )
        self.assertEqual(self.client.post(films).status_code, 404)

    def test_30_minute_outline_and_automatic_pipeline(self):
        self.assertEqual(len(film_script.scene_durations(1800)), 20)
        self.assertEqual(film_script.shot_durations(1800), [15] * 120)
        actor = FilmCharacter.objects.create(project=self.project, name="Amina", description="Porte une veste bleue.")
        FilmEpisode.objects.filter(pk=self.episode.pk).update(
            state=FilmEpisode.State.WRITING, automatic=True, max_video_seconds=60, max_voice_characters=500,
        )
        outline = {"scenes": [{"title": "La librairie", "outline": "Amina ouvre la porte."}]}
        items = [{"direction": "Plan large du quartier.", "cast": []} for _ in range(4)]
        items[0].update(dialogue="La librairie ouvre.", caption="The bookshop is opening.", speaker=actor.pk, cast=[actor.pk])
        with patch.object(film_script, "call_openai_json", side_effect=[outline, {"continuity": "Porte ouverte", "shots": items}]) as llm:
            for _ in range(3):
                self.step()
            self.assertEqual(llm.call_count, 2)
        self.assertEqual(self.episode.state, FilmEpisode.State.PRODUCTION)

        def voice(shot):
            from audio_studio.models import VoiceOverJob
            shot.voice = VoiceOverJob.objects.create(
                user=self.owner, script=shot.dialogue, status="done", audio_file="voice.mp3",
            )
            shot.save(update_fields=["voice"])

        def poll(take):
            take.video = "ready.mp4"
            take.state = FilmTake.State.READY
            take.save(update_fields=["state", "video"])
            return True

        def normalize(shot):
            shot.segment = "segment.mp4"
            shot.save(update_fields=["segment"])

        def assemble(episode, shots):
            self.assertEqual(sum(shot.play_duration for shot in shots), 60)
            episode.master = "film.mp4"

        with (
            patch.object(film_media, "render_voice", side_effect=voice) as narrate,
            patch.object(film_media, "submit_take", return_value="provider-request") as submit,
            patch.object(film_media, "poll_take", side_effect=poll),
            patch.object(film_media, "normalize_shot", side_effect=normalize),
            patch.object(film_media, "assemble_episode", side_effect=assemble),
            patch.object(film_production.shutil, "which", return_value="ffmpeg"),
        ):
            for _ in range(16):
                self.step()
            self.assertEqual(submit.call_count, 4)
            narrate.assert_called_once()
        self.assertEqual(self.episode.state, FilmEpisode.State.DONE)
        self.assertEqual(self.episode.video_seconds_used, 60)
        self.assertEqual(self.episode.voice_characters_used, len(items[0]["dialogue"]))
        self.assertContains(self.client.get(self.url), "Télécharger le master horizontal")
        social = self.client.get(reverse("social_studio:new_brief"), {"film": self.episode.pk})
        self.assertEqual(social.context["form"].initial["title"], f"{self.project.title} · {self.episode.title}")

    def test_spending_cap_and_uncertain_submission_never_resubmits(self):
        self.episode.state = FilmEpisode.State.PRODUCTION
        self.episode.max_video_seconds = 5
        self.episode.save()
        scene = FilmScene.objects.create(episode=self.episode, number=1, title="Test", outline="Test", written=True)
        shot = FilmShot.objects.create(scene=scene, number=1, duration=15, direction="Plan large.")
        with patch.object(film_media, "submit_take", side_effect=OSError) as submit, patch.object(film_production.shutil, "which", return_value="ffmpeg"):
            self.step()
            self.assertEqual(self.episode.state, FilmEpisode.State.FAILED)
            submit.assert_not_called()
            self.episode.max_video_seconds = 15
            self.episode.save(update_fields=["max_video_seconds"])
            self.client.post(self.url, {"action": "retry", "confirm_retry": "yes"})
            self.step()
            self.assertEqual(shot.takes.get().state, FilmTake.State.SUBMITTING)
            self.client.post(self.url, {"action": "retry", "confirm_retry": "yes"})
            self.step()
            submit.assert_called_once()
        self.assertEqual(self.episode.video_seconds_used, 15)
        self.assertIn("Envoi vidéo incertain", self.episode.error)
        shot_url = reverse("adgen:film_shot", args=[self.episode.pk, shot.pk])
        self.assertContains(self.client.get(shot_url), "Écarter la prise incertaine")
        self.assertEqual(self.client.post(shot_url, {"action": "abandon_uncertain"}).status_code, 404)
        self.assertEqual(self.client.post(shot_url, {"action": "abandon_uncertain", "confirm_abandon": "yes"}).status_code, 302)
        self.assertEqual(shot.takes.get().state, FilmTake.State.FAILED)
        self.episode.refresh_from_db()
        self.assertEqual(self.episode.video_seconds_used, 15)

    @skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg requis")
    def test_real_assembler_creates_master_teaser_and_two_subtitles(self):
        scene = FilmScene.objects.create(episode=self.episode, number=1, title="Test", outline="Test", written=True)
        shot = FilmShot.objects.create(scene=scene, number=1, duration=4, trim_to=2, direction="Plan large.", dialogue="Bienvenue", caption="Welcome")
        take = FilmTake.objects.create(shot=shot, engine=shot.engine, state=FilmTake.State.READY)
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "test.mp4"
            subprocess.run([
                "ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i", "color=red:s=256x144:r=25", "-t", "1",
                "-c:v", "libx264", str(source),
            ], check=True, timeout=20)
            take.video.save("test.mp4", ContentFile(source.read_bytes()))
            shot.selected_take = take
            shot.save()
            try:
                film_media.normalize_shot(shot)
                film_media.assemble_episode(self.episode, [shot])
                self.assertTrue(self.episode.master.storage.exists(self.episode.master.name))
                self.assertTrue(self.episode.teaser.storage.exists(self.episode.teaser.name))
                with self.episode.translated_subtitles.open("rb") as translated:
                    self.assertIn(b"00:00:02,000\nWelcome", translated.read())
            finally:
                for field in (take.video, shot.segment, self.episode.master, self.episode.teaser, self.episode.subtitles, self.episode.translated_subtitles):
                    if field:
                        field.delete(save=False)
