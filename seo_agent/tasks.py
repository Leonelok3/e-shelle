import logging

from celery import shared_task

from .indexnow import default_state_file, indexnow_key, submit_catalogue_changes

logger = logging.getLogger(__name__)


@shared_task(ignore_result=True)
def notify_public_catalogue_changes():
    key = indexnow_key()
    if key:
        sent, pending = submit_catalogue_changes(default_state_file(), key, batch_size=1000)
        if sent:
            logger.info("IndexNow accepted %d changed catalogue URLs, %d pending", sent, pending)
