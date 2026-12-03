"""Read-only inventory of advanced training material. No AI calls or repairs."""
import json
import re
from collections import Counter, defaultdict
from django.core.management.base import BaseCommand
from django.db.models import Q, Prefetch
from django.utils.html import strip_tags
from preparation_tests.models import CourseLesson, CourseExercise
from preparation_tests.services.listening_material import listening_script, text_flags


def normalized(text):
    return re.sub(r'\s+', ' ', strip_tags(text or '')).strip().casefold()


class Command(BaseCommand):
    help = 'Audit published C1/C2 lessons and active exercises without modifying content.'

    def add_arguments(self, parser):
        parser.add_argument('--all-levels', action='store_true', help='Inclure A1 à C2')
        parser.add_argument('--exam', choices=['tcf', 'tef'], default='tcf')
        parser.add_argument('--check-audio-files', action='store_true')

    def handle(self, *args, **options):
        exam = options['exam']
        levels = ['A1', 'A2', 'B1', 'B2', 'C1', 'C2'] if options['all_levels'] else ['C1', 'C2']
        lessons = CourseLesson.objects.filter(is_published=True, level__in=levels).filter(
            Q(exam__code__iexact=exam) | Q(exams__code__iexact=exam)).distinct().prefetch_related(
                Prefetch('exercises', queryset=CourseExercise.objects.filter(is_active=True).select_related('audio')))
        groups = {(level, skill): {'level': level, 'skill': skill, 'lessons': 0, 'exercises': 0,
            'separate_documents': 0, 'audio_references': 0} for level in levels for skill in ['ce', 'co', 'ee', 'eo']}
        issues = []
        audio_by_level = defaultdict(set)
        levels_by_audio = defaultdict(set)
        audio_checks = {}
        for lesson in lessons:
            group = groups.get((lesson.level, lesson.section))
            if group is None:
                continue
            group['lessons'] += 1
            exercises = list(lesson.exercises.all())
            group['exercises'] += len(exercises)
            flags = Counter()
            for field in ('title', 'content_html'):
                flags.update(text_flags(getattr(lesson, field)))
            if not normalized(lesson.content_html):
                flags['empty_lesson_content'] += 1
            if not exercises:
                flags['no_active_exercises'] += 1
            questions, documents = [], []
            for exercise in exercises:
                for field in ('title', 'instruction', 'question_text', 'document_text', 'summary', 'option_a', 'option_b', 'option_c', 'option_d'):
                    flags.update(text_flags(getattr(exercise, field)))
                question = normalized(exercise.question_text)
                if not question:
                    flags['empty_question_or_task'] += 1
                else:
                    questions.append(question)
                if lesson.section in ['ce', 'co']:
                    choices = [getattr(exercise, 'option_' + letter) for letter in 'abcd']
                    if any(not normalized(value) for value in choices):
                        flags['incomplete_answer_choices'] += 1
                    if len({normalized(value) for value in choices}) != 4:
                        flags['duplicate_answer_choices'] += 1
                    if exercise.correct_option not in 'ABCD' or len(exercise.correct_option) != 1:
                        flags['invalid_answer_key'] += 1
                    if not normalized(exercise.summary):
                        flags['missing_explanation'] += 1
                if lesson.section == 'ce':
                    if normalized(exercise.document_text):
                        group['separate_documents'] += 1
                        documents.append(normalized(exercise.document_text))
                        if not normalized(exercise.document_title):
                            flags['missing_document_title'] += 1
                    else:
                        flags['no_separate_document_review_legacy_instruction'] += 1
                        if not normalized(exercise.instruction):
                            flags['no_exercise_reading_support'] += 1
                    if any(marker in normalized(exercise.instruction) for marker in ('une enquete recente montre que les usagers acceptent', 'une enquête récente montre que les usagers acceptent')):
                        flags['generic_seed_document'] += 1
                if lesson.section == 'co':
                    if not listening_script(exercise):
                        flags['no_dedicated_audio_script'] += 1
                    asset = exercise.audio
                    if not asset or asset.kind != 'audio' or not asset.file:
                        flags['missing_audio_reference'] += 1
                    else:
                        group['audio_references'] += 1
                        audio_by_level[lesson.level].add(asset.file.name)
                        levels_by_audio[asset.file.name].add(lesson.level)
                        if options['check_audio_files']:
                            if asset.file.name not in audio_checks:
                                try:
                                    audio_checks[asset.file.name] = "" if asset.file.size > 0 else "audio_file_empty"
                                except FileNotFoundError:
                                    audio_checks[asset.file.name] = "audio_file_not_found"
                                except Exception:
                                    audio_checks[asset.file.name] = "audio_storage_check_failed"
                            if audio_checks[asset.file.name]:
                                flags[audio_checks[asset.file.name]] += 1
            for key, values in [('repeated_questions', questions), ('repeated_documents', documents)]:
                excess = sum(count - 1 for count in Counter(values).values() if count > 1)
                if excess:
                    flags[key] = excess
            if flags:
                issues.append({'lesson': lesson.pk, 'level': lesson.level, 'skill': lesson.section,
                               'title': lesson.title, 'flags': dict(flags)})
        report = {'exam': exam, 'read_only': True, 'groups': list(groups.values()),
                  'distinct_listening_files': {level: len(audio_by_level[level]) for level in levels},
                  'listening_files_shared_across_levels': sum(len(group) > 1 for group in levels_by_audio.values()),
                  'missing_groups': [f'{level}/{skill}' for (level, skill), g in groups.items() if not g['lessons']],
                  'lessons_to_review': issues,
                  'limits': 'Presence and structure only; not pedagogical certification. Legacy instructions may contain valid documents. Audio existence does not validate playback or transcription. EE/EO need a real learner submission test.'}
        self.stdout.write(json.dumps(report, ensure_ascii=False, indent=2))
