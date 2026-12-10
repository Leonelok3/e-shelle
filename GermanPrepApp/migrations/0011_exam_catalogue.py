from django.db import migrations

from GermanPrepApp.catalogue_v1 import EXAMS
from GermanPrepApp.practice_v1 import course_material, preparation_levels


def add_exam_catalogue(apps, schema_editor, *, specs=EXAMS, material_factory=course_material):
    exams = apps.get_model("GermanPrepApp", "GermanExam").objects.using(schema_editor.connection.alias)
    lessons = apps.get_model("GermanPrepApp", "GermanLesson").objects.using(schema_editor.connection.alias)
    exercises = apps.get_model("GermanPrepApp", "GermanExercise").objects.using(schema_editor.connection.alias)

    for spec in specs:
        levels = preparation_levels(spec)
        exam, created = exams.get_or_create(
            slug=spec.slug,
            defaults={
                "title": spec.title,
                "short_description": spec.note[:255],
                "description": spec.note,
                "exam_type": spec.family,
                "level": levels[-1],
                "level_floor": levels[0] if len(levels) > 1 else "",
                "audience": spec.audience,
                "official_url": spec.url,
                "guided_practice": True,
            },
        )
        if not created:
            if exam.exam_type != spec.family or exam.level != levels[-1]:
                continue
            if not exam.official_url:
                exam.official_url = spec.url
                exam.save(update_fields=["official_url"])
            if lessons.filter(exam_id=exam.pk).exists():
                continue
            exam.guided_practice = True
            exam.save(update_fields=["guided_practice"])

        order = 0
        for level in levels:
            for module, question in material_factory(spec, level):
                order += 1
                lesson = lessons.create(exam_id=exam.pk, order=order, **module)
                if question:
                    exercises.create(lesson_id=lesson.pk, **question)


class Migration(migrations.Migration):
    dependencies = [("GermanPrepApp", "0010_exam_catalogue_fields")]

    operations = [migrations.RunPython(add_exam_catalogue, migrations.RunPython.noop)]
