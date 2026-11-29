from django.core.exceptions import ValidationError
from django.utils import timezone

from facebook_agent.models import ScheduledPost

from .models import Channel, Stage
from .offers import check_offer_before_publication, tracked_url


def mark_published(post, url):
    if post.stage not in (Stage.READY, Stage.PLANNED) or post.facebook_draft_id:
        raise ValidationError("Sélectionnez d’abord Prêt ou Planifié pour enregistrer une publication manuelle.")
    check_offer_before_publication(post)
    post.published_url = url
    post.published_at = timezone.now()
    post.stage = Stage.PUBLISHED
    post.revision += 1
    post.save(update_fields=["published_url", "published_at", "stage", "revision", "updated_at"])


def prepare_facebook_draft(post, page):
    if post.channel != Channel.FACEBOOK or post.stage != Stage.PLANNED or post.facebook_draft_id:
        raise ValidationError("Planifiez une publication Facebook avant de l’envoyer à l’agent.")
    if not post.scheduled_at or post.scheduled_at <= timezone.now():
        raise ValidationError("La date de publication doit être dans le futur.")
    if not page.is_active or not page.is_token_valid():
        raise ValidationError("La connexion de cette page doit être vérifiée dans l’agent Facebook.")
    offer = check_offer_before_publication(post, post.scheduled_at)
    post.facebook_draft = ScheduledPost.objects.create(
        page_config=page,
        section="business",
        title=post.brief.title,
        content=post.body,
        link_url=tracked_url(post, offer) if offer else post.brief.target_url,
        scheduled_at=post.scheduled_at,
        requires_approval=True,
        ai_generated=False,
        source_object_id=str(post.pk),
        source_object_type="social_studio",
    )
    post.revision += 1
    post.save(update_fields=["facebook_draft", "revision", "updated_at"])
