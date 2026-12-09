import math
import os
import shutil
import subprocess
import wave
from pathlib import Path
from tempfile import TemporaryDirectory

import requests
from django.conf import settings
from django.core.files import File

from . import openai_realtime

SAMPLE_RATE = 44100
ELEVENLABS_API_BASE = "https://api.elevenlabs.io/v1"


def audio_duration(path):
    result = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                             "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
                            capture_output=True, text=True, timeout=15, check=True)
    duration = float(result.stdout.strip())
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("Durée audio invalide.")
    return duration


def _elevenlabs_api_key():
    return getattr(settings, "ELEVENLABS_API_KEY", "") or os.getenv("ELEVENLABS_API_KEY", "")


def _elevenlabs_error(response, fallback):
    try:
        payload = response.json()
    except ValueError:
        return fallback
    detail = payload.get("detail")
    if isinstance(detail, dict):
        return detail.get("message") or fallback
    if isinstance(detail, str):
        return detail
    return fallback


def register_cloned_voice(voice_profile):
    """Envoie l'echantillon audio a ElevenLabs pour creer une voix clonee.
    Renvoie le voice_id et le sauvegarde sur le profil."""
    api_key = _elevenlabs_api_key()
    if not api_key:
        raise RuntimeError("ELEVENLABS_API_KEY n'est pas configuree sur le serveur.")
    if not voice_profile.sample:
        raise ValueError("Aucun echantillon audio sur ce profil de voix.")

    with voice_profile.sample.open("rb") as sample_file:
        response = requests.post(
            f"{ELEVENLABS_API_BASE}/voices/add",
            headers={"xi-api-key": api_key},
            data={
                "name": f"eshelle-{voice_profile.owner_id}-{voice_profile.pk}-{voice_profile.name}"[:100],
                "description": voice_profile.consent_note or "Voix E-Shelle",
            },
            files={"files": (os.path.basename(voice_profile.sample.name), sample_file, "audio/mpeg")},
            timeout=90,
        )
    if response.status_code >= 400:
        raise RuntimeError(_elevenlabs_error(response, "Erreur ElevenLabs lors de la creation de la voix clonee."))

    voice_id = response.json().get("voice_id")
    if not voice_id:
        raise RuntimeError("ElevenLabs n'a pas retourne d'identifiant de voix.")

    voice_profile.provider_voice_id = voice_id
    voice_profile.save(update_fields=["provider_voice_id"])
    return voice_id


def _generate_elevenlabs_voiceover(job):
    """Genere la voix-off avec la voix clonee ElevenLabs de l'utilisateur."""
    api_key = _elevenlabs_api_key()
    if not api_key:
        raise RuntimeError("ELEVENLABS_API_KEY n'est pas configuree sur le serveur.")

    profile = job.voice_profile
    if not profile:
        raise ValueError("Selectionnez une voix enregistree pour le mode voix clonee.")
    if not profile.consent_confirmed:
        raise ValueError("Consentement vocal obligatoire.")

    voice_id = profile.provider_voice_id
    if not voice_id:
        voice_id = register_cloned_voice(profile)

    script = (job.script or "").strip()
    if not script:
        raise ValueError("Le texte de la voix-off est vide.")

    response = requests.post(
        f"{ELEVENLABS_API_BASE}/text-to-speech/{voice_id}",
        headers={"xi-api-key": api_key, "Accept": "audio/mpeg"},
        json={
            "text": script[:4500],
            "model_id": "eleven_multilingual_v2",
            "voice_settings": {"stability": 0.5, "similarity_boost": 0.75},
        },
        timeout=90,
    )
    if response.status_code >= 400:
        raise RuntimeError(_elevenlabs_error(response, "Erreur ElevenLabs lors de la generation de la voix-off."))

    media_path = _media_output_path("voiceovers", f"voiceover_{job.pk}.mp3")
    media_path.write_bytes(response.content)

    with media_path.open("rb") as fh:
        job.audio_file.save(media_path.name, File(fh), save=False)
    job.duration_seconds = math.ceil(audio_duration(media_path))
    job.status = job.Status.DONE
    job.error_message = ""
    job.save(update_fields=["audio_file", "duration_seconds", "status", "error_message"])
    return job


def generate_voiceover_audio(job):
    """Genere une voix-off. Mode local = voix IA OpenAI. Mode clone = voix personnelle via ElevenLabs."""
    if job.mode == "clone":
        return _generate_elevenlabs_voiceover(job)
    return _generate_openai_voiceover(job)


def _generate_openai_voiceover(job):
    """Génère une voix-off Realtime et conserve le format MP3 attendu par AdGen."""
    api_key = getattr(settings, "OPENAI_API_KEY", "") or os.getenv("OPENAI_API_KEY", "")
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY n'est pas configuree sur le serveur.")

    script = (job.script or "").strip()
    if not script:
        raise ValueError("Le texte de la voix-off est vide.")

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("L'encodage MP3 est temporairement indisponible.")
    pcm = openai_realtime.generate_pcm(api_key, script[:4000], job.openai_voice or "nova")
    with TemporaryDirectory() as directory:
        media_path = Path(directory) / f"voiceover_{job.pk}.mp3"
        try:
            subprocess.run(
                [ffmpeg, "-nostdin", "-v", "error", "-f", "s16le", "-ar", str(openai_realtime.SAMPLE_RATE),
                 "-ac", "1", "-i", "pipe:0", "-c:a", "libmp3lame", "-b:a", "96k", str(media_path)],
                input=pcm, capture_output=True, timeout=30, check=True,
            )
        except (OSError, subprocess.SubprocessError):
            raise RuntimeError("L'encodage MP3 de la voix-off a échoué.") from None
        job.duration_seconds = math.ceil(audio_duration(media_path))
        with media_path.open("rb") as fh:
            job.audio_file.save(media_path.name, File(fh), save=False)
    job.status = job.Status.DONE
    job.error_message = ""
    job.save(update_fields=["audio_file", "duration_seconds", "status", "error_message"])
    return job


def generate_music_track(job):
    """Genere une musique de fond locale simple en WAV."""
    media_path = _media_output_path("music", f"music_{job.pk}.wav")
    duration = max(5, min(int(job.duration_seconds or 20), 120))
    mood = job.mood or "afrobeat"

    patterns = {
        "afrobeat": [(220, .16), (330, .12), (392, .12), (440, .18), (330, .1), (494, .14)],
        "corporate": [(262, .22), (330, .22), (392, .22), (523, .26)],
        "emotional": [(196, .35), (262, .35), (330, .35), (294, .35)],
        "ambient": [(174, .5), (220, .5), (261, .5), (329, .5)],
        "energetic": [(330, .12), (440, .12), (554, .12), (660, .16), (554, .1), (440, .1)],
    }
    pattern = patterns.get(mood, patterns["afrobeat"])
    samples = []
    elapsed = 0.0
    i = 0
    while elapsed < duration:
        freq, beat = pattern[i % len(pattern)]
        samples.extend(_tone(freq, min(beat, duration - elapsed), volume=.32))
        elapsed += beat
        i += 1
    _write_wav(media_path, samples)

    with media_path.open("rb") as fh:
        job.audio_file.save(media_path.name, File(fh), save=False)
    job.status = job.Status.DONE
    job.error_message = ""
    job.save(update_fields=["audio_file", "status", "error_message"])
    return job


def _media_output_path(kind, filename):
    path = Path(settings.MEDIA_ROOT) / "audio_studio" / kind
    path.mkdir(parents=True, exist_ok=True)
    return path / filename


def _tone(freq, seconds, volume=.3):
    count = max(1, int(SAMPLE_RATE * seconds))
    return [
        int(32767 * volume * math.sin(2 * math.pi * freq * (i / SAMPLE_RATE)))
        for i in range(count)
    ]


def _silence(seconds):
    return [0] * max(1, int(SAMPLE_RATE * seconds))


def _write_wav(path, samples):
    with wave.open(str(path), "w") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(SAMPLE_RATE)
        frames = bytearray()
        for sample in samples:
            sample = max(-32767, min(32767, int(sample)))
            frames.extend(sample.to_bytes(2, byteorder="little", signed=True))
        wav.writeframes(bytes(frames))
