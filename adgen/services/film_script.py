"""Agents de développement du récit et de découpage des scènes."""

import json

from django.db import transaction

from adgen.film_models import FilmScene, FilmShot
from ai_engine.services.openai_adapter import call_openai_json


class FilmError(Exception):
    """Problème de production affichable dans AdGen."""


def shot_durations(duration):
    count = (duration + 14) // 15
    length, extra = divmod(duration, count)
    return [length + (index < extra) for index in range(count)]


def scene_durations(duration):
    durations = shot_durations(duration)
    return [durations[index:index + 6] for index in range(0, len(durations), 6)]


def _context(episode):
    project = episode.project
    prior = []
    for previous in project.episodes.filter(number__lt=episode.number).order_by("-number")[:3]:
        last_scene = previous.scenes.filter(written=True).order_by("-number").first()
        prior.append({
            "titre": previous.title, "consigne": previous.direction,
            "derniers raccords": last_scene.continuity if last_scene else "",
        })
    return {
        "projet": project.title, "synopsis": project.brief, "langue": project.language,
        "continuité du projet": project.continuity, "épisode": episode.title,
        "consigne épisode": episode.direction, "épisodes précédents": prior,
        "distribution": list(project.characters.values("id", "name", "description", "pronunciation")),
    }


def _text(item, key, limit, optional=False):
    value = item.get(key, "")
    if not isinstance(value, str) or (not optional and not value.strip()) or len(value) > limit:
        raise FilmError("Le scénario reçu est incomplet. Ajustez le brief et reprenez l’écriture.")
    return value.strip()


def _items(response, key, count):
    if not isinstance(response, dict) or not isinstance(response.get(key), list):
        raise FilmError("Le scénariste a renvoyé un format invalide.")
    items = response[key]
    if len(items) != count or not all(isinstance(item, dict) for item in items):
        raise FilmError(f"Le scénariste doit proposer exactement {count} éléments pour cette étape.")
    return items


def write_outline(episode):
    slots = scene_durations(episode.duration)
    context = {**_context(episode), "durée de chaque scène": [sum(slot) for slot in slots]}
    result = call_openai_json(
        "Tu es scénariste de cinéma. Écris un arc complet qui monte en tension et respecte le contexte fourni. "
        "Renvoie uniquement un objet JSON scenes contenant une entrée par durée, dans l’ordre. "
        "Chaque entrée a title (140 caractères maximum) et outline (900 caractères maximum).",
        json.dumps(context, ensure_ascii=False), max_tokens=6000,
    )
    FilmScene.objects.bulk_create([
        FilmScene(episode=episode, number=index, title=_text(item, "title", 140), outline=_text(item, "outline", 1100))
        for index, item in enumerate(_items(result, "scenes", len(slots)), 1)
    ])


def write_scene(episode, scene):
    slots = scene_durations(episode.duration)[scene.number - 1]
    project = episode.project
    actors = {actor.pk: actor for actor in project.characters.all()}
    previous = episode.scenes.filter(number__lt=scene.number, written=True).order_by("-number").first()
    context = {
        **_context(episode), "scène": scene.outline, "raccord depuis la scène précédente": previous.continuity if previous else "",
        "durées exactes des plans en secondes": slots, "langue de traduction": episode.subtitle_language,
        "suite du récit": list(episode.scenes.filter(number__gt=scene.number).values_list("outline", flat=True)[:2]),
    }
    result = call_openai_json(
        "Tu es réalisateur et dialoguiste. Réponds uniquement en JSON avec continuity (résumé des raccords, 700 caractères max) "
        "et shots (exactement un plan par durée, dans l’ordre). Chaque plan contient direction (max 1500 caractères, "
        "description visuelle concrète, cadre, lumière, gestes et costumes), dialogue (max 240, vide si aucun), "
        "caption (traduction du dialogue si demandée, max 240), speaker (ID du personnage fourni ou null pour narrateur), "
        "et cast (liste de 0 à 6 ID des personnages visibles). Une seule personne parle par plan. "
        "Limite le dialogue à environ 2 mots par seconde et fais progresser le récit à chaque plan.",
        json.dumps(context, ensure_ascii=False), max_tokens=4500,
    )
    with transaction.atomic():
        for number, (duration, item) in enumerate(zip(slots, _items(result, "shots", len(slots))), 1):
            speaker = item.get("speaker")
            cast = item.get("cast", [])
            if ((speaker is not None and (type(speaker) is not int or speaker not in actors))
                    or not isinstance(cast, list) or len(cast) > 6
                    or any(type(actor) is not int or actor not in actors for actor in cast)):
                raise FilmError("Une scène cite un personnage absent de la bible du projet.")
            refs = [actors[pk] for pk in dict.fromkeys(cast) if actors[pk].reference]
            dialogue = _text(item, "dialogue", 240, optional=True)
            if len(dialogue.split()) > duration * 3:
                raise FilmError("Une réplique dépasse le temps de son plan.")
            shot = FilmShot.objects.create(
                scene=scene, number=number, duration=duration, direction=_text(item, "direction", 1800),
                dialogue=dialogue, caption=_text(item, "caption", 240, optional=not (episode.subtitle_language and dialogue)),
                speaker_id=speaker, engine=FilmShot.Engine.KLING if len(refs) > 1 else FilmShot.Engine.SEEDANCE,
            )
            shot.references.set(actors[pk] for pk in dict.fromkeys(cast))
        scene.written = True
        scene.continuity = _text(result, "continuity", 800, optional=True)
        scene.save(update_fields=["written", "continuity"])
