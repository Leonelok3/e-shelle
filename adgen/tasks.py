from celery import shared_task
from django.conf import settings
from django.utils import timezone

from .services import film_production


@shared_task(ignore_result=True, soft_time_limit=1800, time_limit=1900)
def process_film_step(episode_id):
    film_production.run_step(episode_id)


@shared_task(ignore_result=True)
def dispatch_due_films():
    queue = getattr(settings, "ADGEN_FILM_QUEUE", "")
    options = {"queue": queue} if queue else {}
    for pk in film_production.due_episodes(timezone.now()).values_list("pk", flat=True)[:8]:
        process_film_step.apply_async(args=[pk], expires=300, **options)
