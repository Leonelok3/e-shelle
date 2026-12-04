"""Audit and publish the original E-Shelle Canada French practice material."""
from collections import Counter
from pathlib import Path
from random import Random
import re

from django.core.files import File
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Count, Max, Q
from django.utils.html import format_html, strip_tags

from preparation_tests.models import Asset, CourseExercise, CourseLesson, Exam
from preparation_tests.services.canada_french_bank import EXTRA_PRACTICE, LESSON_PREFIX, LEVELS
from preparation_tests.services.canada_listening_bank import EXTRA_LISTENING
from preparation_tests.services.listening_material import spoken_text


AUDIO_DIR = Path(__file__).resolve().parents[2] / "curriculum_audio"
LEGACY_AUDIO_PREFIX = "assets/immigration97-fr/"
CANADA_AUDIO_PREFIX = "assets/eshelle-canada-fr/"
SKILLS = ("co", "ce", "eo", "ee")
LEGACY_INSTRUCTIONS = re.compile(
    r"<div class=['\"](?P<skill>ee|eo)-instructions['\"]>\s*"
    r"<strong>Consigne\s*:\s*</strong>(?P<text>.*?)</div>",
    re.DOTALL,
)


def _legacy_task(lesson):
    match = LEGACY_INSTRUCTIONS.search(lesson.content_html)
    if match and match["skill"] == lesson.section:
        return spoken_text(match["text"])
    return ""


def _prepare_audio(key):
    source = AUDIO_DIR / f"{key}.mp3"
    path = CANADA_AUDIO_PREFIX + source.name
    storage = Asset._meta.get_field("file").storage
    if not storage.exists(path):
        with source.open("rb") as stream:
            path = storage.save(path, File(stream))
    assets = Asset.objects.filter(kind="audio", lang="fr")
    assets.filter(file=LEGACY_AUDIO_PREFIX + source.name).update(file=path)
    asset = assets.filter(file=path).first()
    return asset or Asset.objects.create(kind="audio", lang="fr", file=path)


def _prepare_lesson(exam, level, skill, key, title, content):
    last_order = CourseLesson.objects.filter(locale="fr", level=level, section=skill).aggregate(
        last=Max("order")
    )["last"] or 0
    lesson, created = CourseLesson.objects.get_or_create(
        slug=f"{LESSON_PREFIX}{key}",
        defaults={
            "title": title, "locale": "fr", "level": level, "section": skill,
            "content_html": content, "order": last_order + 1, "is_published": True,
        },
    )
    if (lesson.locale, lesson.level, lesson.section) != ("fr", level, skill):
        raise CommandError(f"Identifiant de leçon déjà utilisé : {lesson.slug}")
    lesson.exams.add(exam)
    return lesson, created


def _curriculum():
    for level, material in LEVELS.items():
        yield level, "co", material["co"]
        yield level, "ce", material["ce"]
        for document in EXTRA_LISTENING[level]:
            yield level, "co", document
        for skill in ("ee", "eo"):
            for task in material[skill]:
                yield level, skill, task
        extra_skill, task = EXTRA_PRACTICE[level]
        yield level, extra_skill, task


def _publish_bank(exam):
    counts = Counter()
    for level, skill, material in _curriculum():
        if skill in ("co", "ce"):
            key, title, guidance, document, questions = material
            if isinstance(document, tuple):
                document = "\n".join(f"– {turn}" for turn in document) if len(document) > 1 else document[0]
            content = format_html("<h2>Comment s’entraîner</h2><p>{}</p>", guidance)
            lesson, created = _prepare_lesson(exam, level, skill, key, title, content)
            counts["lessons"] += created
            audio = _prepare_audio(key) if skill == "co" else None
            for order, (prompt, answer, *rest) in enumerate(questions, 1):
                options, feedback = [answer, *rest[:-1]], rest[-1]
                Random(f"{key}:{order}").shuffle(options)
                exercise, created = CourseExercise.objects.get_or_create(
                    lesson=lesson, order=order,
                    defaults={
                        "title": f"Question {order}", "question_text": prompt,
                        "document_title": title, "document_text": document, "audio": audio,
                        **{f"option_{letter}": option for letter, option in zip("abcd", options)},
                        "correct_option": "ABCD"[options.index(answer)], "summary": feedback,
                    },
                )
                if audio and exercise.audio_id is None:
                    exercise.audio = audio
                    exercise.save(update_fields=["audio"])
                counts["exercises"] += created

        else:
            label = "Exemple de réponse" if skill == "ee" else "Aide pour préparer votre réponse"
            key, title, prompt, example = material
            content = format_html("<details><summary>{}</summary><p>{}</p></details>", label, example)
            lesson, created = _prepare_lesson(exam, level, skill, key, title, content)
            counts["lessons"] += created
            _, created = CourseExercise.objects.get_or_create(
                lesson=lesson, order=1,
                defaults={"title": title, "question_text": prompt},
            )
            counts["exercises"] += created
    return counts


class Command(BaseCommand):
    help = "Inventorie les contenus TCF du A1 au C2 et publie la série E-Shelle Canada avec --apply."

    def add_arguments(self, parser):
        modes = parser.add_mutually_exclusive_group()
        modes.add_argument("--apply", action="store_true", help="Ajouter les contenus et les exercices manquants.")
        modes.add_argument("--rebrand-audio", action="store_true", help="Mettre à jour les adresses des audios existants.")

    def handle(self, *args, **options):
        if options["rebrand_audio"]:
            legacy_paths = set(Asset.objects.filter(
                kind="audio", lang="fr", file__startswith=LEGACY_AUDIO_PREFIX,
            ).values_list("file", flat=True))
            for source in AUDIO_DIR.glob("*.mp3"):
                if LEGACY_AUDIO_PREFIX + source.name in legacy_paths:
                    _prepare_audio(source.stem)
            return

        lessons = CourseLesson.objects.filter(
            Q(exam__code__iexact="tcf") | Q(exams__code__iexact="tcf"),
            is_published=True, locale="fr", level__in=LEVELS, section__in=SKILLS,
        ).distinct()
        inventory = {(level, skill): (0, 0) for level in LEVELS for skill in SKILLS}
        for row in lessons.order_by().values("level", "section").annotate(
            total_lessons=Count("pk", distinct=True),
            total_exercises=Count("exercises", filter=Q(exercises__is_active=True), distinct=True),
        ):
            inventory[row["level"], row["section"]] = (row["total_lessons"], row["total_exercises"])
        self.stdout.write("Niveau | CO | CE | EO | EE (leçons/exercices actifs)")
        for level in LEVELS:
            self.stdout.write(f"{level} | " + " | ".join(
                f"{lesson_count}/{exercise_count}"
                for lesson_count, exercise_count in (inventory[level, skill] for skill in SKILLS)
            ))

        if not options["apply"]:
            return

        for _, skill, material in _curriculum():
            if skill != "co":
                continue
            source = AUDIO_DIR / f"{material[0]}.mp3"
            if not source.is_file() or not source.stat().st_size:
                raise CommandError(f"Audio de la série absent ou vide : {source.name}")

        with transaction.atomic():
            exam = Exam.objects.select_for_update().filter(code__iexact="tcf").order_by("pk").first()
            if exam is None:
                exam, _ = Exam.objects.get_or_create(code="tcf", defaults={"name": "TCF Canada", "language": "fr"})
            counts = _publish_bank(exam)
            legacy_count = 0
            legacy_lessons = list(lessons.filter(section__in=("eo", "ee"), exercises__isnull=True))
            for lesson in legacy_lessons:
                prompt = _legacy_task(lesson)
                if prompt:
                    CourseExercise.objects.create(lesson=lesson, title=strip_tags(lesson.title), question_text=prompt)
                    lesson.exams.add(exam)
                    legacy_count += 1
        self.stdout.write(self.style.SUCCESS(
            f"{counts['lessons']} nouvelles leçons, {counts['exercises']} nouveaux exercices "
            f"et {legacy_count} sujets existants rendus interactifs."
        ))
