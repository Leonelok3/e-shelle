from django.conf import settings
from django.utils.translation import gettext_lazy as _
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
    DRAFT = "draft", _("En rédaction")
    READY = "ready", _("Prêt")
    PLANNED = "planned", _("Planifié")
    PUBLISHED = "published", _("Publié")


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


CREATOR_LANGUAGES = [("fr", "Français"), ("en", "English")]
CREATOR_FORMATS = [("face", "Face caméra"), ("hybrid", "Hybride"), ("faceless", "Sans visage")]


class CreatorMembership(models.Model):
    class Status(models.TextChoices):
        APPLIED = "applied", "Candidature"
        APPROVED = "approved", "Approuvé"
        SUSPENDED = "suspended", "Suspendu"

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.APPLIED)
    monthly_quota = models.PositiveSmallIntegerField(default=20)
    partner_kit_enabled = models.BooleanField(default=False)


class CreatorUsage(models.Model):
    membership = models.ForeignKey(CreatorMembership, on_delete=models.CASCADE)
    month = models.DateField()
    attempts = models.PositiveSmallIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["membership", "month"], name="creator_usage_month")]


class CreatorBrand(models.Model):
    membership = models.OneToOneField(CreatorMembership, on_delete=models.CASCADE)
    niche = models.CharField(max_length=160)
    audience = models.CharField(max_length=240)
    language = models.CharField(max_length=2, choices=CREATOR_LANGUAGES, default="fr")
    tone = models.CharField(max_length=180)
    examples = models.TextField(max_length=2000, blank=True)
    exclusions = models.TextField(max_length=600, blank=True)
    channel = models.CharField(max_length=16, choices=Channel.choices, default=Channel.INSTAGRAM)
    format = models.CharField(max_length=10, choices=CREATOR_FORMATS, default="face")


class CreatorSeries(models.Model):
    brief = models.OneToOneField(EditorialBrief, on_delete=models.CASCADE, related_name="creator_series")
    starts_on = models.DateField()
    minutes = models.PositiveSmallIntegerField()
    language = models.CharField(max_length=2, choices=CREATOR_LANGUAGES)
    channel = models.CharField(max_length=16, choices=Channel.choices)
    format = models.CharField(max_length=10, choices=CREATOR_FORMATS)
    connection = models.CharField(max_length=500)
    created_at = models.DateTimeField(auto_now_add=True)


class CreatorContent(models.Model):
    series = models.ForeignKey(CreatorSeries, on_delete=models.CASCADE, related_name="contents")
    day = models.PositiveSmallIntegerField()
    title = models.CharField(max_length=140)
    objective = models.CharField(max_length=200)
    hook = models.CharField(max_length=300)
    cta = models.CharField(max_length=220)
    format = models.CharField(max_length=10, choices=CREATOR_FORMATS)
    script = models.JSONField(default=dict, blank=True)
    validated = models.BooleanField(default=False)
    revision = models.PositiveIntegerField(default=0)
    draft = models.OneToOneField(SocialPost, on_delete=models.SET_NULL, null=True, blank=True)

    class Meta:
        ordering = ["day", "pk"]
        constraints = [models.UniqueConstraint(fields=["series", "day"], name="creator_series_day")]


class CreatorResult(models.Model):
    content = models.OneToOneField(CreatorContent, on_delete=models.CASCADE, related_name="result")
    days_observed = models.PositiveSmallIntegerField()
    views = models.PositiveIntegerField()
    retention = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    clicks = models.PositiveIntegerField(null=True, blank=True)
    inquiries = models.PositiveIntegerField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)


class CreatorReferralClick(models.Model):
    affiliate = models.ForeignKey("billing.AffiliateProfile", on_delete=models.CASCADE)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["affiliate", "created_at"], name="creator_click_affiliate_date")]


class CreatorPaymentLink(models.Model):
    payment = models.OneToOneField("payments.Transaction", on_delete=models.PROTECT)
    billing_transaction = models.OneToOneField("billing.Transaction", on_delete=models.PROTECT)
    affiliate = models.ForeignKey("billing.AffiliateProfile", on_delete=models.PROTECT)
    provider_reference = models.CharField(max_length=200, unique=True)
    verified_at = models.DateTimeField()

    class Meta:
        indexes = [models.Index(fields=["affiliate", "verified_at"], name="creator_payment_date")]


class CreatorCommissionAdjustment(models.Model):
    commission = models.ForeignKey("billing.Commission", on_delete=models.PROTECT, related_name="creator_adjustments")
    reference = models.CharField(max_length=120)
    kind = models.CharField(max_length=24)
    reversed_base = models.DecimalField(max_digits=12, decimal_places=2)
    commission_delta = models.DecimalField(max_digits=12, decimal_places=2)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["commission", "reference"], name="creator_adjustment_reference")]
