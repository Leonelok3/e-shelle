import logging
from datetime import timedelta

from django.apps import apps
from django.conf import settings
from celery import shared_task
from django.db import transaction
from django.utils import timezone

from .models import ProductView
from .services import normalize_phone, send_abandoned_cart_whatsapp

logger = logging.getLogger(__name__)


def _has_paid_order(product_view, now):
    if not product_view.visitor_phone:
        return False
    try:
        order_lines = apps.get_model("boutique", "LigneCommande").objects.filter(
            produit_id=product_view.boutique_product_id,
            commande__created_at__gte=product_view.viewed_at,
            commande__created_at__lte=now,
            commande__statut__in=("payee", "livree"),
        ).select_related("commande")
        wanted_phone = normalize_phone(product_view.visitor_phone)
        return any(normalize_phone(line.commande.telephone) == wanted_phone for line in order_lines.iterator())
    except Exception:
        logger.warning("WhatsApp Commerce: vérification achat impossible (view_id=%s).", product_view.pk, exc_info=True)
        return False


def check_abandoned_carts():
    """Send one opted-in reminder for an unpurchased product view older than 30 minutes."""
    if not getattr(settings, "WHATSAPP_COMMERCE_ENABLED", True):
        return 0

    cutoff = timezone.now() - timedelta(minutes=30)
    now = timezone.now()
    candidates = ProductView.objects.filter(
        viewed_at__lt=cutoff,
        converted=False,
        abandoned_sent=False,
        whatsapp_opt_in=True,
    ).exclude(visitor_phone__isnull=True).exclude(visitor_phone="").order_by("viewed_at")
    sent_count = 0
    for candidate in candidates.iterator():
        try:
            if _has_paid_order(candidate, now):
                ProductView.objects.filter(pk=candidate.pk, converted=False).update(converted=True)
                continue
            with transaction.atomic():
                claimed = ProductView.objects.filter(
                    pk=candidate.pk,
                    converted=False,
                    abandoned_sent=False,
                ).update(abandoned_sent=True)
            if not claimed:
                continue
            if send_abandoned_cart_whatsapp(candidate):
                sent_count += 1
            else:
                ProductView.objects.filter(pk=candidate.pk, converted=False).update(abandoned_sent=False)
        except Exception:
            ProductView.objects.filter(pk=candidate.pk, converted=False).update(abandoned_sent=False)
            logger.warning("WhatsApp Commerce: traitement vue abandonnée échoué (view_id=%s).", candidate.pk, exc_info=True)
    return sent_count


@shared_task(ignore_result=True)
def expire_sales_briefs():
    from django.db.models import Q
    from .models import SalesBrief
    from .sales_memory import TTL

    return SalesBrief.objects.filter(
        Q(updated_at__lt=timezone.now()-TTL) | Q(contact__opted_out_at__isnull=False)
    ).delete()[0]


@shared_task
def process_due_business_whatsapp_follow_ups():
    from .automations import cancel_all_scheduled_follow_ups, send_due_template_follow_ups
    from .workflows import plan_workflows

    if not getattr(settings, "WHATSAPP_BUSINESS_AUTOMATIONS_ENABLED", False):
        cancel_all_scheduled_follow_ups("Les relances WhatsApp ont été désactivées côté serveur.")
        return 0

    try:
        plan_workflows()
    except Exception:
        logger.exception("Échec de la planification des automatisations WhatsApp.")
    return send_due_template_follow_ups()


@shared_task(ignore_result=True, acks_late=True, soft_time_limit=120, time_limit=150)
def process_business_whatsapp_reply(job_id):
    from .reply_jobs import process_reply_job

    return process_reply_job(job_id)


@shared_task(ignore_result=True)
def dispatch_business_whatsapp_replies():
    from .reply_jobs import dispatch_pending_jobs

    return dispatch_pending_jobs(
        lambda job_id: process_business_whatsapp_reply.apply_async(
            args=[job_id], retry=False, expires=90,
        )
    )


@shared_task(ignore_result=True, acks_late=True, soft_time_limit=120, time_limit=150)
def process_whatsapp_catalog_submission(submission_id):
    from .catalog_forwarding import process_submission

    return process_submission(submission_id)


@shared_task(ignore_result=True)
def dispatch_whatsapp_catalog_submissions():
    from .catalog_forwarding import dispatch_catalog_submissions

    return dispatch_catalog_submissions(
        lambda submission_id: process_whatsapp_catalog_submission.apply_async(
            args=[submission_id], retry=False, expires=90,
        )
    )


@shared_task(ignore_result=True)
def notify_whatsapp_catalog_published(submission_id):
    from .catalog_forwarding import Status, _notice
    from .models import WhatsAppCatalogSubmission

    submission = WhatsAppCatalogSubmission.objects.select_related("sender__business").filter(
        pk=submission_id, status=Status.PUBLISHED,
    ).first()
    if submission and submission.item_id:
        _notice(submission)
