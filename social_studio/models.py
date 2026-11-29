from django.conf import settings
from django.db import models
from django.db.models import Case, Value, When
from django.db.models.functions import Coalesce


class Channel(models.TextChoices):
    FACEBOOK = "facebook", "Facebook"
    INSTAGRAM = "instagram", "Instagram"
    TIKTOK = "tiktok", "TikTok"
    LINKEDIN = "linkedin", "LinkedIn"
    YOUTUBE = "youtube", "YouTube"
    WHATSAPP = "whatsapp", "WhatsApp"
    NEWSLETTER = "newsletter", "Newsletter"
    X = "x", "X"


class Stage(models.TextChoices):
    DRAFT = "draft", "En rédaction"
    READY = "ready", "Prêt"
    PLANNED = "planned", "Planifié"
    PUBLISHED = "published", "Publié"


class EditorialBrief(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    business = models.ForeignKey("business.BusinessProfile", on_delete=models.SET_NULL, blank=True, null=True)
    adgen_campaign = models.ForeignKey("adgen.AdCampaign", on_delete=models.SET_NULL, blank=True, null=True)
    title = models.CharField(max_length=160)
    objective = models.CharField(max_length=200, blank=True)
    audience = models.CharField(max_length=200, blank=True)
    message = models.TextField(blank=True)
    call_to_action = models.CharField(max_length=160, blank=True)
    target_url = models.URLField(max_length=500, blank=True)
    offer_kind = models.CharField(max_length=10, blank=True)
    offer_id = models.PositiveBigIntegerField(null=True, blank=True)
    weekly_source = models.ForeignKey("self", on_delete=models.SET_NULL, null=True, blank=True, related_name="weekly_briefs")
    week_start = models.DateField(null=True, blank=True)
    week_slot = models.CharField(max_length=16, blank=True)
    opportunity_key = models.CharField(max_length=64, blank=True)
    opportunity = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-updated_at", "-pk")
        indexes = [models.Index(fields=("owner", "-updated_at"))]
        constraints = [
            models.UniqueConstraint(fields=("weekly_source", "week_start", "week_slot"), name="social_unique_week_slot"),
            models.UniqueConstraint(
                fields=("owner", "opportunity_key"), condition=~models.Q(opportunity_key=""), name="social_unique_opportunity",
            ),
        ]

    def __str__(self):
        return self.title


class SocialPostQuerySet(models.QuerySet):
    def for_owner(self, owner):
        return self.filter(brief__owner=owner)

    def with_stage(self):
        return self.annotate(
            display_stage=Case(
                When(facebook_draft__published__isnull=False, then=Value(Stage.PUBLISHED)),
                default="stage",
                output_field=models.CharField(),
            ),
            display_published_at=Coalesce("published_at", "facebook_draft__published__published_at"),
        )


class SocialPost(models.Model):
    brief = models.ForeignKey(EditorialBrief, on_delete=models.CASCADE, related_name="posts")
    channel = models.CharField(max_length=16, choices=Channel.choices)
    version = models.CharField(max_length=1, choices=(("A", "A"), ("B", "B")), default="A")
    body = models.TextField()
    media_url = models.URLField(max_length=500, blank=True)
    reviewed_price = models.CharField(max_length=200, blank=True)
    stage = models.CharField(max_length=16, choices=Stage.choices, default=Stage.DRAFT)
    scheduled_at = models.DateTimeField(null=True, blank=True)
    published_at = models.DateTimeField(null=True, blank=True)
    published_url = models.URLField(max_length=500, blank=True)
    facebook_draft = models.OneToOneField(
        "facebook_agent.ScheduledPost", on_delete=models.PROTECT, null=True, blank=True,
    )
    revision = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    objects = SocialPostQuerySet.as_manager()

    class Meta:
        ordering = ("-updated_at", "-pk")
        indexes = [models.Index(fields=("brief", "scheduled_at"))]
        constraints = [
            models.UniqueConstraint(fields=("brief", "channel", "version"), name="social_unique_channel_version"),
        ]

    def __str__(self):
        return f"{self.brief.title} · {self.get_channel_display()}"
