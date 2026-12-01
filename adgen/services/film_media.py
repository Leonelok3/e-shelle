"""Agents vidéo, voix et montage du studio Film et série."""

import re
import shutil
import subprocess
import tempfile
import uuid
from decimal import Decimal
from pathlib import Path

import requests
from django.conf import settings
from django.core.files import File

from adgen.film_models import FilmShot, FilmTake
from audio_studio.models import VoiceOverJob
from audio_studio.services import generate_voiceover_audio

from . import studio_cinema
from .film_script import FilmError


HEYGEN_API = "https://api.heygen.com/v3"
HEYGEN_DOMAINS = ("heygen.ai", "heygen.com", "cloudfront.net")
SEEDANCE_RATES = {
    FilmTake.Kind.STANDARD: Decimal("0.6518"),
    FilmTake.Kind.DRAFT: Decimal("0.1177"),
    FilmTake.Kind.FINAL: Decimal("0.6518"),
}


def take_quote(engine, kind, seconds):
    return SEEDANCE_RATES[kind] * seconds if engine == FilmShot.Engine.SEEDANCE else None


class SubmissionRejected(FilmError):
    """Le fournisseur n'a pas accepté de demande de génération."""


def _http(method, url, headers, **kwargs):
    return requests.request(method, url, headers=headers, timeout=(5, 25), allow_redirects=False, **kwargs)


def _submit(url, headers, payload, id_field, wrapped=False):
    response = _http("POST", url, headers, json=payload)
    if response.status_code in {400, 401, 402, 403, 404, 413, 422, 429}:
        raise SubmissionRejected("Le fournisseur a refusé la génération. Vérifiez l’accès, les références et le solde API.")
    if not 200 <= response.status_code < 300:
        raise FilmError("Envoi à vérifier chez le fournisseur avant de reprendre.")
    data = response.json()
    identifier = (data["data"] if wrapped else data)[id_field]
    if not isinstance(identifier, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,70}", identifier):
        raise FilmError("Identifiant de génération à vérifier chez le fournisseur.")
    return identifier


def _references(shot):
    actors = list(shot.references.order_by("pk"))
    if shot.speaker and all(actor.pk != shot.speaker_id for actor in actors):
        actors.insert(0, shot.speaker)
    project_id = shot.scene.episode.project_id
    return [actor for actor in actors if actor.project_id == project_id]


def validate_inputs(shot):
    owner_id = shot.scene.episode.project.owner_id
    if any(actor.avatar_id and not (actor.avatar.published and actor.avatar.consent_confirmed) for actor in _references(shot)):
        raise FilmError("Un avatar de ce plan a été retiré de la bibliothèque. Choisissez une autre référence.")
    profile = shot.speaker.voice_profile if shot.speaker_id else None
    if profile and (
        profile.owner_id != owner_id or not profile.is_active or not profile.consent_confirmed
        or not getattr(settings, "ADGEN_STUDIO_CLONING_ENABLED", False)
        or not getattr(settings, "ELEVENLABS_API_KEY", "")
    ):
        raise FilmError("Vérifiez l’activation et le consentement de la voix personnalisée dans Audio Studio.")
    if shot.engine == FilmShot.Engine.HEYGEN:
        if not getattr(settings, "HEYGEN_API_KEY", ""):
            raise FilmError("Configurez HEYGEN_API_KEY sur le serveur pour le moteur Avatar 6.")
        if not shot.dialogue or not shot.speaker_id or not shot.speaker.reference:
            raise FilmError("Un plan HeyGen demande une réplique et un personnage avec un portrait autorisé.")
    elif not getattr(settings, "HF_API_KEY", ""):
        raise FilmError("Configurez HF_API_KEY sur le serveur pour lancer la génération vidéo.")
    if shot.engine == FilmShot.Engine.KLING and not shot.scene.reference and not any(actor.reference for actor in _references(shot)):
        raise FilmError("Ajoutez au moins une image de référence au plan Kling.")


def spoken_dialogue(shot):
    aliases = {
        actor.name.casefold(): actor.pronunciation
        for actor in shot.scene.episode.project.characters.exclude(pronunciation="")
    }
    if not aliases:
        return shot.dialogue
    names = "|".join(re.escape(name) for name in sorted(aliases, key=len, reverse=True))
    return re.sub(rf"(?<!\w)(?:{names})(?!\w)", lambda word: aliases.get(word[0].casefold(), word[0]), shot.dialogue, flags=re.IGNORECASE)


def render_voice(shot):
    character = shot.speaker
    profile = character.voice_profile if character else None
    job = VoiceOverJob.objects.create(
        user=shot.scene.episode.project.owner, title=f"Film · scène {shot.scene.number} · plan {shot.number}",
        script=spoken_dialogue(shot), voice_profile=profile, openai_voice=character.openai_voice if character else "nova",
        mode=VoiceOverJob.Mode.CLONE if profile else VoiceOverJob.Mode.LOCAL,
    )
    shot.voice = job
    shot.save(update_fields=["voice"])
    try:
        generate_voiceover_audio(job)
    except Exception:
        VoiceOverJob.objects.filter(pk=job.pk).update(status=VoiceOverJob.Status.FAILED)
        raise


def _submit_higgsfield(take, refs, prompt):
    shot = take.shot
    try:
        urls = [studio_cinema._higgsfield_upload(studio_cinema._photo_jpeg(reference, (1280, 720))) for reference in refs]
    except (OSError, ValueError, TypeError, KeyError):
        raise SubmissionRejected("Le transfert des images de référence a échoué.") from None
    payload = {"prompt": prompt, "duration": shot.duration, "resolution": "1080p"}
    if take.engine == FilmShot.Engine.KLING:
        endpoint = "kling-video/v4.0/reference-to-video"
        payload.update(image_urls=urls, aspect_ratio="16:9", dynamic_range="sdr")
    else:
        endpoint = studio_cinema.HIGGSFIELD_MODEL if urls else "bytedance/seedance-2.5/text-to-video"
        payload.update(generate_audio=False, output_format="mp4")
        if take.kind == FilmTake.Kind.DRAFT:
            payload["draft"] = True
        if urls:
            payload["image_url"] = urls[0]
        else:
            payload["aspect_ratio"] = "16:9"
    return _submit(f"{studio_cinema.HIGGSFIELD_API}/{endpoint}", studio_cinema._higgsfield_headers(), payload, "request_id")


def _heygen_headers():
    return {"X-Api-Key": settings.HEYGEN_API_KEY}


def _heygen_asset(name, file, content_type):
    response = _http("POST", f"{HEYGEN_API}/assets", _heygen_headers(), files={"file": (name, file, content_type)})
    if not 200 <= response.status_code < 300:
        raise ValueError("Transfert HeyGen refusé.")
    return response.json()["data"]["asset_id"]


def _submit_heygen(take):
    shot = take.shot
    try:
        image = studio_cinema._photo_jpeg(shot.speaker.reference, (1280, 720))
        image_id = _heygen_asset("portrait.jpg", image, "image/jpeg")
        with shot.voice.audio_file.open("rb") as source:
            audio_id = _heygen_asset("dialogue.mp3", source, "audio/mpeg")
    except (OSError, ValueError, TypeError, KeyError):
        raise SubmissionRejected("Le transfert du portrait ou de la voix vers HeyGen a échoué.") from None
    return _submit(f"{HEYGEN_API}/models/avatars", _heygen_headers(), {
        "model": "heygen-avatar-6", "reference_images": [{"type": "asset_id", "asset_id": image_id}],
        "audio": {"type": "asset_id", "asset_id": audio_id}, "resolution": "1080p",
        "output_width": 1920, "output_height": 1080, "motion_prompt": shot.direction[:1200],
    }, "video_id", wrapped=True)


def submit_take(take):
    if take.kind == FilmTake.Kind.FINAL:
        return _submit(
            f"{studio_cinema.HIGGSFIELD_API}/bytedance/seedance-2.5/finalize-draft",
            studio_cinema._higgsfield_headers(),
            {"draft_id": take.source_draft.request_id, "resolution": "1080p"},
            "request_id",
        )
    if take.engine == FilmShot.Engine.HEYGEN:
        return _submit_heygen(take)
    cast = _references(take.shot)
    refs = [actor for actor in cast if actor.reference]
    bindings = refs if take.engine == FilmShot.Engine.KLING else refs[:1]
    guide = " ".join(f"Reference @image{index} shows {actor.name}." for index, actor in enumerate(bindings, 1))
    descriptions = " ".join(f"{actor.name} — {actor.description}" for actor in cast)
    scene = take.shot.scene
    images = [actor.reference for actor in bindings]
    if scene.reference and (take.engine == FilmShot.Engine.KLING or not images):
        images.append(scene.reference)
        if take.engine == FilmShot.Engine.KLING:
            guide += f" Reference @image{len(images)} shows the setting."
    prompt = f"{take.shot.direction}\nSetting and lighting: {scene.setting}\nContinuity: {scene.continuity}\n{guide}\n{descriptions}\nKeep faces, clothing and setting consistent. No text or subtitles."
    return _submit_higgsfield(take, images, prompt[:3700])


def poll_take(take):
    if take.engine == FilmShot.Engine.HEYGEN:
        response = _http("GET", f"{HEYGEN_API}/models/videos/{take.request_id}", _heygen_headers())
        domains, wrapped = HEYGEN_DOMAINS, True
    else:
        response = _http("GET", f"{studio_cinema.HIGGSFIELD_API}/requests/{take.request_id}/status", studio_cinema._higgsfield_headers())
        domains, wrapped = studio_cinema.HIGGSFIELD_ASSET_DOMAINS, False
    if response.status_code in {401, 403, 404}:
        raise FilmError("La demande vidéo est inaccessible chez le fournisseur. Vérifiez la clé et l’historique.")
    if response.status_code != 200:
        return False
    status = response.json()
    status = status["data"] if wrapped else status
    if status["status"] == "completed":
        video_url = status["video_url"] if wrapped else status["video"]["url"]
        studio_cinema._download(video_url, take, domains, max_output=128 * 1024 * 1024)
        take.state = FilmTake.State.READY
        take.save(update_fields=["state", "video"])
        return True
    if status["status"] in {"failed", "canceled", "cancelled", "nsfw"}:
        take.state = FilmTake.State.FAILED
        take.save(update_fields=["state"])
        raise FilmError("Le fournisseur a signalé un échec. Reprenez le plan depuis sa fiche.")
    return False


def _copy(field, path):
    with field.open("rb") as source, path.open("wb") as target:
        shutil.copyfileobj(source, target)


def _save(field, path):
    with path.open("rb") as content:
        field.save(path.name, File(content), save=False)


def _ffmpeg(args, timeout):
    if not shutil.which("ffmpeg"):
        raise FilmError("FFmpeg est nécessaire sur le worker vidéo.")
    subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-y", *map(str, args)],
        check=True, capture_output=True, timeout=timeout,
    )


def normalize_shot(shot):
    with tempfile.TemporaryDirectory(prefix="adgen-shot-") as folder:
        folder = Path(folder)
        source, audio, output = folder / "take.mp4", folder / "voice.mp3", folder / "segment.mp4"
        _copy(shot.selected_take.video, source)
        if shot.voice_id and shot.voice.audio_file:
            _copy(shot.voice.audio_file, audio)
            audio_args = ["-i", audio]
            audio_filter = "aresample=48000,apad"
            if shot.voice.duration_seconds > shot.duration:
                audio_filter = f"atempo={shot.voice.duration_seconds / shot.duration:.3f},{audio_filter}"
        else:
            audio_args = ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
            audio_filter = "apad"
        _ffmpeg([
            "-i", source, *audio_args, "-map", "0:v:0", "-map", "1:a:0", "-t", shot.play_duration,
            "-vf", f"scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2,"
            f"setsar=1,fps=25,tpad=stop_mode=clone:stop_duration={shot.duration}",
            "-af", audio_filter, "-ar", "48000", "-ac", "2", "-c:a", "aac", "-b:a", "160k",
            "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", output,
        ], timeout=210)
        _save(shot.segment, output)
        shot.save(update_fields=["segment"])


def _timecode(seconds):
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},000"


def _subtitles(shots, field):
    lines, start = [], 0
    for shot in shots:
        end = start + shot.play_duration
        text = " ".join(getattr(shot, field).split())
        if text:
            lines.append(f"{len(lines) + 1}\n{_timecode(start)} --> {_timecode(end)}\n{text}\n")
        start = end
    return "\n".join(lines)


def assemble_episode(episode, shots):
    with tempfile.TemporaryDirectory(prefix="adgen-film-") as folder:
        folder = Path(folder)
        manifest = folder / "segments.txt"
        master, teaser = folder / "master.mp4", folder / "extrait.mp4"
        for index, shot in enumerate(shots):
            _copy(shot.segment, folder / f"{index:04d}.mp4")
        duration = sum(shot.play_duration for shot in shots)
        manifest.write_text(
            "".join(f"file '{index:04d}.mp4'\nduration {shot.play_duration}\n" for index, shot in enumerate(shots)),
            encoding="ascii", newline="\n",
        )
        args = ["-f", "concat", "-safe", "1", "-i", manifest]
        if (episode.music_id and episode.music.user_id == episode.project.owner_id and episode.music.audio_file):
            music = folder / "music.wav"
            _copy(episode.music.audio_file, music)
            args += ["-stream_loop", "-1", "-i", music, "-filter_complex",
                     "[1:a]volume=0.12[bed];[0:a][bed]amix=inputs=2:duration=first:normalize=0[mix]",
                     "-map", "0:v", "-map", "[mix]", "-c:v", "copy", "-c:a", "aac"]
        else:
            args += ["-c", "copy"]
        _ffmpeg([*args, "-t", duration, "-movflags", "+faststart", master], timeout=1200)
        _ffmpeg([
            "-i", master, "-t", min(30, duration),
            "-vf", "crop=606:1080:(iw-ow)/2:0,scale=720:1280,setsar=1",
            "-c:v", "libx264", "-preset", "veryfast", "-c:a", "aac", "-movflags", "+faststart", teaser,
        ], timeout=240)
        _save(episode.master, master)
        _save(episode.teaser, teaser)
        for attr, source in (("subtitles", "dialogue"), ("translated_subtitles", "caption")):
            text = _subtitles(shots, source)
            if text:
                path = folder / f"{attr}.srt"
                path.write_text(text, encoding="utf-8", newline="\n")
                _save(getattr(episode, attr), path)
            else:
                getattr(episode, attr).name = ""
