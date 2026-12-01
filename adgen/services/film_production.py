"""File de production persistée, du scénario jusqu’aux exports."""

import logging
import shutil
import uuid
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from adgen.film_models import FilmEpisode, FilmShot, FilmTake

from . import film_access, film_media, film_script
from .film_script import FilmError


logger = logging.getLogger(__name__)
RUNNABLE = (
    FilmEpisode.State.WRITING, FilmEpisode.State.PRODUCTION, FilmEpisode.State.ASSEMBLY,
)


def due_episodes(now):
    return FilmEpisode.objects.filter(
        Q(lease_until__isnull=True) | Q(lease_until__lte=now),
        state__in=RUNNABLE, next_step_at__lte=now,
    ).order_by("next_step_at", "pk")


def shots_for(episode):
    return FilmShot.objects.filter(scene__episode=episode).select_related(
        "scene__episode__project__owner", "speaker__voice_profile", "voice", "selected_take",
    )


def _start_charge(episode, operation, **amounts):
    with transaction.atomic():
        if operation == "voice":
            film_access.consume(episode.project.owner, "voice_characters", amounts["voice_characters_used"] - episode.voice_characters_used)
        else:
            film_access.consume(episode.project.owner, "script_requests", 1)
        episode.inflight = operation
        for attr, value in amounts.items():
            setattr(episode, attr, value)
        episode.save(update_fields=["inflight", *amounts])


def _failure(episode, message):
    episode.resume_state = episode.state
    episode.state = FilmEpisode.State.FAILED
    episode.error = message[:350]


def _advance_writing(episode):
    if not getattr(settings, "OPENAI_API_KEY", ""):
        raise FilmError("Configurez OPENAI_API_KEY pour les agents scénariste, dialoguiste et voix standard.")
    if not episode.scenes.exists():
        _start_charge(episode, "outline")
        film_script.write_outline(episode)
        return
    scene = episode.scenes.filter(written=False).first()
    if scene:
        _start_charge(episode, "scenario")
        film_script.write_scene(episode, scene)
        return
    episode.state = FilmEpisode.State.PRODUCTION if episode.automatic else FilmEpisode.State.SCRIPT_REVIEW


def _advance_take(episode, shot):
    if shot.speaker_id and shot.speaker.project_id != episode.project_id:
        raise FilmError("Le personnage associé appartient à un autre projet.")
    latest = shot.takes.filter(revision=shot.revision).exclude(kind=FilmTake.Kind.DRAFT).first()
    if latest and latest.state == FilmTake.State.SUBMITTING:
        raise FilmError("Envoi vidéo incertain. Vérifiez la demande dans le tableau de bord du fournisseur avant toute nouvelle génération.")
    if latest and latest.state == FilmTake.State.PENDING:
        if film_media.poll_take(latest):
            shot.selected_take = latest
            shot.rerender = False
            shot.save(update_fields=["selected_take", "rerender"])
        elif latest.created_at < timezone.now() - timedelta(hours=6):
            raise FilmError("La vidéo attend depuis plus de six heures. Vérifiez la demande chez le fournisseur, puis reprenez le suivi.")
        return
    if latest and latest.state == FilmTake.State.READY and not shot.rerender:
        shot.selected_take = latest
        shot.save(update_fields=["selected_take"])
        return
    if latest and latest.state == FilmTake.State.FAILED and not shot.rerender:
        raise FilmError("Une prise a échoué. Relancez ce plan depuis sa fiche.")
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        raise FilmError("Installez FFmpeg et ffprobe sur le worker avant de commander des prises.")
    film_media.validate_inputs(shot)
    if not _ensure_voice(episode, shot):
        return
    if shot.engine == FilmShot.Engine.HEYGEN and shot.voice.duration_seconds > shot.duration:
        raise FilmError("La réplique dépasse la durée du plan HeyGen. Raccourcissez le dialogue dans la fiche du plan.")
    _reserve_and_submit(episode, shot)


def _ensure_voice(episode, shot):
    if shot.dialogue and not (shot.voice_id and shot.voice.status == "done" and shot.voice.audio_file):
        if not (shot.speaker_id and shot.speaker.voice_profile_id) and not getattr(settings, "OPENAI_API_KEY", ""):
            raise FilmError("Configurez OPENAI_API_KEY pour cette voix standard.")
        spoken = film_media.spoken_dialogue(shot)
        if len(spoken) > 4000:
            raise FilmError("Le texte prononcé est trop long. Vérifiez les variantes de prononciation.")
        voice_used = episode.voice_characters_used + len(spoken)
        if voice_used > episode.max_voice_characters:
            raise FilmError("Le plafond de caractères audio est atteint. Ajustez le plafond pour reprendre ce plan.")
        _start_charge(episode, "voice", voice_characters_used=voice_used)
        film_media.render_voice(shot)
        return False
    return True


def _reserve_and_submit(episode, shot, take=None):
    video_used = episode.video_seconds_used + shot.duration
    if video_used > episode.max_video_seconds:
        raise FilmError("Le plafond de secondes vidéo est atteint. Augmentez-le pour commander une autre prise.")
    with transaction.atomic():
        film_access.consume(episode.project.owner, "video_seconds", shot.duration)
        episode.video_seconds_used = video_used
        episode.save(update_fields=["video_seconds_used"])
        if take is None:
            take = FilmTake(shot=shot, revision=shot.revision, engine=shot.engine)
        take.charged_seconds = shot.duration
        take.quote_usd = film_media.take_quote(take.engine, take.kind, shot.duration)
        take.state = FilmTake.State.SUBMITTING
        take.save()
    try:
        take.request_id = film_media.submit_take(take)
    except film_media.SubmissionRejected:
        with transaction.atomic():
            take.state = FilmTake.State.FAILED
            take.charged_seconds = 0
            take.save(update_fields=["state", "charged_seconds"])
            episode.video_seconds_used -= shot.duration
            episode.save(update_fields=["video_seconds_used"])
            film_access.restore(episode.project.owner, "video_seconds", shot.duration)
        raise
    take.state = FilmTake.State.PENDING
    take.save(update_fields=["request_id", "state"])


def _advance_special_take(episode, shots):
    take = episode.take_job
    shot = shots.get(pk=take.shot_id)
    if take.revision != shot.revision or take.engine != FilmShot.Engine.SEEDANCE:
        raise FilmError("Ce brouillon appartient à une version précédente du plan.")
    if take.state == FilmTake.State.SUBMITTING:
        raise FilmError("Envoi vidéo incertain. Vérifiez la demande chez Higgsfield avant de poursuivre.")
    if take.state == FilmTake.State.FAILED:
        raise FilmError("La prise a échoué. Écartez la demande dans la fiche du plan pour reprendre.")
    if take.state == FilmTake.State.QUEUED:
        film_media.validate_inputs(shot)
        if take.kind == FilmTake.Kind.FINAL:
            if not take.source_draft or take.source_draft.created_at <= timezone.now() - timedelta(days=7):
                raise FilmError("Le brouillon est expiré. Écartez la demande et générez un nouveau brouillon.")
            if not _ensure_voice(episode, shot):
                return
        _reserve_and_submit(episode, shot, take)
        return
    if take.state == FilmTake.State.PENDING and not film_media.poll_take(take):
        if take.created_at < timezone.now() - timedelta(hours=6):
            raise FilmError("La prise attend depuis plus de six heures. Vérifiez la demande et reprenez le suivi.")
        return
    if take.kind == FilmTake.Kind.FINAL:
        shot.selected_take = take
        shot.segment = ""
        shot.rerender = False
        shot.save(update_fields=["selected_take", "segment", "rerender"])
    episode.take_job = None
    episode.state = review_state(shots)


def review_state(shots):
    return FilmEpisode.State.SCRIPT_REVIEW if shots.filter(selected_take__isnull=True).exists() else FilmEpisode.State.REVIEW


def _advance(episode):
    if episode.state == FilmEpisode.State.WRITING:
        _advance_writing(episode)
        return
    shots = shots_for(episode)
    if not shots.exists():
        raise FilmError("Ce projet ne contient aucun plan.")
    if episode.state == FilmEpisode.State.PRODUCTION:
        if episode.take_job_id:
            _advance_special_take(episode, shots)
            return
        shot = shots.filter(Q(selected_take__isnull=True) | Q(rerender=True)).first()
        if shot:
            _advance_take(episode, shot)
        else:
            episode.state = FilmEpisode.State.ASSEMBLY if episode.automatic else FilmEpisode.State.REVIEW
        return
    if shots.filter(selected_take__isnull=True).exists():
        raise FilmError("Validez une prise pour chaque plan avant d’assembler l’épisode.")
    shot = shots.filter(segment="").first()
    if shot:
        film_media.normalize_shot(shot)
        return
    film_media.assemble_episode(episode, list(shots))
    episode.state = FilmEpisode.State.DONE


def run_step(episode_id):
    now = timezone.now()
    token = uuid.uuid4()
    if not due_episodes(now).filter(pk=episode_id).update(
        lease_token=token, lease_until=now + timedelta(minutes=35),
    ):
        return
    episode = FilmEpisode.objects.select_related("project__owner", "music").get(pk=episode_id)
    try:
        if not film_access.can_use_film(episode.project.owner):
            raise FilmError("Ce projet doit être repris par un compte de production actif.")
        if episode.inflight:
            raise FilmError("Une opération précédente a été interrompue. Vérifiez les dépenses avant de reprendre.")
        _advance(episode)
    except FilmError as exc:
        _failure(episode, str(exc))
    except Exception as exc:
        logger.warning("Film AdGen %s, étape %s, erreur %s", episode.pk, episode.state, type(exc).__name__)
        _failure(episode, "Étape interrompue. Les prises et voix terminées sont conservées. Vérifiez le fournisseur ou le worker avant de reprendre.")
    finally:
        exports = {}
        if episode.state == FilmEpisode.State.DONE:
            exports = {field: getattr(episode, field).name for field in ("master", "teaser", "subtitles", "translated_subtitles")}
        FilmEpisode.objects.filter(pk=episode_id, lease_token=token).update(
            state=episode.state, error=episode.error, resume_state=episode.resume_state, inflight="",
            take_job_id=episode.take_job_id,
            next_step_at=timezone.now() + timedelta(seconds=15),
            lease_until=None, lease_token=None, **exports,
        )
