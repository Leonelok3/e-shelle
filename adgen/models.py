"""
AdGen — Advertising Content Generator
Modèles de données
"""
from django.db import models
from django.conf import settings

from .film_models import FilmAccess, FilmAvatar, FilmCharacter, FilmEpisode, FilmProject, FilmScene, FilmShot, FilmTake


PAYS_CHOICES = [
    ("cm", "Cameroun"),
    ("ci", "Côte d'Ivoire"),
    ("sn", "Sénégal"),
    ("cd", "RD Congo"),
    ("ga", "Gabon"),
    ("ng", "Nigeria"),
    ("gh", "Ghana"),
    ("bj", "Bénin"),
    ("ml", "Mali"),
    ("bf", "Burkina Faso"),
]

VILLE_CHOICES = [
    ("", "Choisir une ville"),
    ("douala", "Douala"),
    ("yaounde", "Yaoundé"),
    ("bafoussam", "Bafoussam"),
    ("bamenda", "Bamenda"),
    ("garoua", "Garoua"),
    ("maroua", "Maroua"),
    ("bertoua", "Bertoua"),
    ("limbe", "Limbé"),
    ("kribi", "Kribi"),
    ("ebolowa", "Ebolowa"),
    ("abidjan", "Abidjan"),
    ("dakar", "Dakar"),
    ("kinshasa", "Kinshasa"),
    ("libreville", "Libreville"),
    ("cotonou", "Cotonou"),
    ("bamako", "Bamako"),
    ("ouagadougou", "Ouagadougou"),
    ("accra", "Accra"),
    ("lagos", "Lagos"),
    ("autre", "Autre ville"),
]

STATUS_CHOICES = [
    ("pending",    "En attente"),
    ("processing", "En cours"),
    ("done",       "Terminé"),
    ("failed",     "Échec"),
]


class AdModule(models.Model):
    """Module de génération disponible (configurable via admin)."""
    slug        = models.CharField(max_length=30, unique=True)
    name        = models.CharField(max_length=100)
    description = models.TextField(blank=True)
    icon        = models.CharField(max_length=10, default="✨")
    is_active   = models.BooleanField(default=True)
    is_premium  = models.BooleanField(default=False)
    order       = models.IntegerField(default=0)

    class Meta:
        verbose_name = "Module"
        verbose_name_plural = "Modules"
        ordering = ["order"]

    def __str__(self):
        return self.name

    @classmethod
    def get_active_modules(cls):
        modules = cls.objects.filter(is_active=True).order_by("order")
        if not modules.exists():
            from django.core.management import call_command
            try:
                call_command("adgen_init_modules")
                modules = cls.objects.filter(is_active=True).order_by("order")
            except Exception:
                pass
        return modules


class AdCampaign(models.Model):
    """Une campagne = un produit soumis pour génération."""
    user             = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="ad_campaigns")
    nom_produit      = models.CharField(max_length=200, verbose_name="Nom du produit")
    description      = models.TextField(verbose_name="Description du produit")
    photo_produit    = models.ImageField(upload_to="adgen/products/", blank=True, null=True, verbose_name="Photo du produit")
    photo_produit_2  = models.ImageField(upload_to="adgen/products/", blank=True, null=True, verbose_name="Photo produit 2")
    photo_produit_3  = models.ImageField(upload_to="adgen/products/", blank=True, null=True, verbose_name="Photo produit 3")
    prix             = models.CharField(max_length=50, verbose_name="Prix")
    ancien_prix      = models.CharField(max_length=50, blank=True, null=True, verbose_name="Ancien prix")
    cible            = models.CharField(max_length=200, verbose_name="Cible / audience")
    pays             = models.CharField(max_length=5, choices=PAYS_CHOICES, default="cm", verbose_name="Pays cible")
    ville            = models.CharField(max_length=80, blank=True, verbose_name="Ville cible")
    modules_selected = models.JSONField(default=list, verbose_name="Modules sélectionnés")
    status           = models.CharField(max_length=15, choices=STATUS_CHOICES, default="pending")
    offer_kind       = models.CharField(max_length=10, blank=True)
    offer_id         = models.PositiveBigIntegerField(null=True, blank=True)
    created_at       = models.DateTimeField(auto_now_add=True)
    updated_at       = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Campagne"
        verbose_name_plural = "Campagnes"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.nom_produit} — {self.user} ({self.get_status_display()})"

    @property
    def is_done(self):
        return self.status == "done"

    @property
    def pays_label(self):
        return dict(PAYS_CHOICES).get(self.pays, self.pays)

    @property
    def ville_label(self):
        if not self.ville:
            return "Toutes les villes" if self.pays else ""
        return dict(VILLE_CHOICES).get(self.ville, self.ville.title())

    @property
    def photo_url(self):
        if not self.photo_produit:
            return ""
        try:
            return self.photo_produit.url
        except Exception:
            return ""

    def product_photos(self):
        photos = []
        for field_name in ("photo_produit", "photo_produit_2", "photo_produit_3"):
            image = getattr(self, field_name, None)
            if image:
                photos.append(image)
        return photos


class AdCinemaClip(models.Model):
    class Provider(models.TextChoices):
        RUNWAY = "runway", "Runway"
        HIGGSFIELD = "higgsfield", "Higgsfield"

    campaign = models.OneToOneField(AdCampaign, on_delete=models.CASCADE, related_name="cinema_clip")
    provider = models.CharField(max_length=16, choices=Provider.choices, default=Provider.RUNWAY, db_default=Provider.RUNWAY)
    task_id = models.UUIDField(null=True, blank=True)
    state = models.CharField(max_length=16, default="submitted")
    video = models.FileField(upload_to="adgen/cinema/", blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class AdContent(models.Model):
    """Contenu généré pour une campagne."""
    campaign             = models.OneToOneField(AdCampaign, on_delete=models.CASCADE, related_name="content")
    studio_voice = models.ForeignKey("audio_studio.VoiceOverJob", null=True, blank=True,
                                    on_delete=models.SET_NULL, related_name="ad_contents")
    studio_music = models.ForeignKey("audio_studio.MusicTrackJob", null=True, blank=True,
                                    on_delete=models.SET_NULL, related_name="ad_contents")

    # Titres & description
    titles               = models.JSONField(default=list, blank=True)
    description_generated = models.TextField(blank=True)
    benefits             = models.JSONField(default=list, blank=True)

    # Social media
    facebook_post        = models.TextField(blank=True)
    instagram_post       = models.TextField(blank=True)
    whatsapp_message     = models.TextField(blank=True)
    hashtags             = models.JSONField(default=list, blank=True)

    # TikTok
    tiktok_script        = models.TextField(blank=True)
    voice_over           = models.TextField(blank=True)
    ad_video_url         = models.CharField(max_length=500, blank=True, null=True, verbose_name="URL Vidéo Publicitaire")

    # Chatbot
    chatbot_reply        = models.TextField(blank=True)

    # Méta
    raw_json             = models.JSONField(default=dict, blank=True)
    generated_at         = models.DateTimeField(auto_now_add=True)
    tokens_used          = models.IntegerField(default=0)

    class Meta:
        verbose_name = "Contenu généré"
        verbose_name_plural = "Contenus générés"

    def __str__(self):
        return f"Contenu — {self.campaign.nom_produit}"


class SoraCreditWallet(models.Model):
    """Credits prepayes pour generer des videos OpenAI Sora."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="adgen_sora_wallet",
        verbose_name="Utilisateur",
    )
    credits_4s = models.PositiveIntegerField(default=0, verbose_name="Credits Sora 4s")
    credits_8s = models.PositiveIntegerField(default=0, verbose_name="Credits Sora 8s")
    credits_12s = models.PositiveIntegerField(default=0, verbose_name="Credits Sora 12s")
    used_4s = models.PositiveIntegerField(default=0, verbose_name="Sora 4s utilises")
    used_8s = models.PositiveIntegerField(default=0, verbose_name="Sora 8s utilises")
    used_12s = models.PositiveIntegerField(default=0, verbose_name="Sora 12s utilises")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Portefeuille Sora"
        verbose_name_plural = "Portefeuilles Sora"

    def __str__(self):
        return f"Sora — {self.user} ({self.credits_4s}/{self.credits_8s}/{self.credits_12s})"

    @classmethod
    def seconds_field(cls, seconds):
        try:
            seconds = int(seconds)
        except (TypeError, ValueError):
            seconds = 4
        if seconds <= 4:
            return "credits_4s", "used_4s", 4
        if seconds <= 8:
            return "credits_8s", "used_8s", 8
        return "credits_12s", "used_12s", 12

    def balance_for(self, seconds):
        credit_field, _, normalized_seconds = self.seconds_field(seconds)
        return getattr(self, credit_field), normalized_seconds

    def reserve(self, seconds):
        credit_field, used_field, normalized_seconds = self.seconds_field(seconds)
        available = getattr(self, credit_field)
        if available <= 0:
            return False, normalized_seconds
        setattr(self, credit_field, available - 1)
        setattr(self, used_field, getattr(self, used_field) + 1)
        self.save(update_fields=[credit_field, used_field, "updated_at"])
        return True, normalized_seconds

    def refund(self, seconds):
        credit_field, used_field, normalized_seconds = self.seconds_field(seconds)
        setattr(self, credit_field, getattr(self, credit_field) + 1)
        setattr(self, used_field, max(0, getattr(self, used_field) - 1))
        self.save(update_fields=[credit_field, used_field, "updated_at"])
        return normalized_seconds


class AdUsageStat(models.Model):
    """Statistiques d'utilisation par utilisateur."""
    user              = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="adgen_stats")
    campaigns_count   = models.IntegerField(default=0)
    tokens_total      = models.IntegerField(default=0)
    last_generation   = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Stat utilisateur"
        verbose_name_plural = "Stats utilisateurs"

    def __str__(self):
        return f"Stats — {self.user}"

    @property
    def campaigns_remaining(self):
        from django.conf import settings
        limit = getattr(settings, "ADGEN_MAX_CAMPAIGNS_FREE", 5)
        return max(0, limit - self.campaigns_count)


class StudioUsage(models.Model):
    is_trial = models.BooleanField(default=False, db_index=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    campaign = models.ForeignKey(AdCampaign, null=True, blank=True, on_delete=models.SET_NULL)
    resource = models.CharField(max_length=12)
    amount = models.PositiveIntegerField(default=1)
    request_key = models.CharField(max_length=64)
    payload = models.JSONField(default=dict, blank=True)
    status = models.CharField(max_length=12, default="reserved", choices=[
        ("reserved", "En attente"), ("running", "En cours"), ("consumed", "Terminé"),
        ("failed", "À vérifier"), ("released", "Restitué")])
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "request_key"], name="studio_request_once")]
        indexes = [models.Index(fields=["user", "resource", "created_at"], name="studio_usage_window")]
