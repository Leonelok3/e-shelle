import base64
import json
import math
import shutil
import struct
import subprocess
import wave
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import skipUnless
from unittest.mock import MagicMock, patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from adgen.models import AdCampaign, AdContent
from adgen.services.video_composer import VideoComposer

from .models import VoiceOverJob
from .openai_realtime import SAMPLE_RATE, generate_pcm
from .services import audio_duration


@skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg et ffprobe sont requis")
@override_settings(OPENAI_API_KEY="realtime-test-key")
class RealtimeVoiceoverTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="audio-test")
        self.client.force_login(self.user)
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.media_root = Path(directory.name)
        self.enterContext(self.settings(MEDIA_ROOT=self.media_root))

    def generate_narration(self, script, saved_voice, realtime_voice):
        campaign = AdCampaign.objects.create(user=self.user, nom_produit="Campagne audio test")
        samples = [int(3000 * math.sin(2 * math.pi * 440 * n / SAMPLE_RATE)) for n in range(SAMPLE_RATE // 2)]
        pcm = struct.pack(f"<{len(samples)}h", *samples)
        with patch("audio_studio.openai_realtime.connect") as connect:
            connection = connect.return_value.__enter__.return_value
            connection.recv.side_effect = [json.dumps(event) for event in (
                {"type": "session.created"},
                {"type": "response.output_audio.delta", "delta": base64.b64encode(pcm[:6001]).decode()},
                {"type": "response.output_audio.delta", "delta": base64.b64encode(pcm[6001:]).decode()},
                {"type": "response.done", "response": {"status": "completed"}},
            )]
            result = self.client.post(reverse("audio_studio:voiceover_create"), {
                "title": "Voix-off test", "script": script, "openai_voice": saved_voice,
                "campaign": campaign.pk, "mode": "local", "request_key": str(uuid4()),
            })

        self.assertRedirects(result, reverse("adgen:studio_audio"), fetch_redirect_response=False)
        self.assertEqual(connect.call_args.args[0], "wss://api.openai.com/v1/realtime?model=gpt-realtime-2.1-mini")
        request = json.loads(connection.send.call_args.args[0])
        self.assertEqual(request["type"], "response.create")
        self.assertEqual(request["response"]["input"][0]["content"][0]["text"], script)
        self.assertEqual(request["response"]["output_modalities"], ["audio"])
        self.assertEqual(request["response"]["audio"]["output"], {
            "format": {"type": "audio/pcm", "rate": 24000}, "voice": realtime_voice,
        })

        job = AdContent.objects.get(campaign=campaign).studio_voice
        self.assertEqual(job.status, VoiceOverJob.Status.DONE)
        self.assertEqual(job.openai_voice, saved_voice)
        self.assertEqual(job.duration_seconds, 1)
        self.assertTrue(job.audio_file.name.endswith(".mp3"))
        probe = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "stream=codec_name", "-of", "json", job.audio_file.path],
            capture_output=True, text=True, timeout=15, check=True,
        )
        self.assertEqual(json.loads(probe.stdout)["streams"][0]["codec_name"], "mp3")

        bed = self.media_root / "bed.wav"
        with wave.open(str(bed), "wb") as track:
            track.setparams((1, 2, SAMPLE_RATE, 0, "NONE", "not compressed"))
            track.writeframes(b"\0\0" * SAMPLE_RATE)
        self.assertEqual(VideoComposer(campaign, duration=1.5).prepare_studio_audio(str(bed)), job)
        self.assertAlmostEqual(audio_duration(bed), 1.5, delta=0.1)

    def test_french_marin_voiceover_is_mixed_by_adgen(self):
        self.generate_narration("Bonjour. Voici une courte voix-off en français.", "nova", "marin")

    def test_english_cedar_voiceover_is_mixed_by_adgen(self):
        self.generate_narration("Hello. This is a short English voiceover.", "onyx", "cedar")


class RealtimeCompletionTests(SimpleTestCase):
    def test_partial_audio_is_rejected_when_generation_is_incomplete(self):
        connection = MagicMock()
        connection.recv.side_effect = [
            '{"type":"response.output_audio.delta","delta":"AAA="}',
            '{"type":"response.done","response":{"status":"incomplete"}}',
        ]
        with patch("audio_studio.openai_realtime.connect") as connect:
            connect.return_value.__enter__.return_value = connection
            with self.assertRaisesMessage(RuntimeError, "n'a pas terminé"):
                generate_pcm("fake-key", "Une voix incomplète.", "alloy")
