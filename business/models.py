import uuid
import urllib.parse
from datetime import timedelta

from django.conf import settings
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.db import models, router, transaction as db_transaction
from django.urls import NoReverseMatch, reverse
from django.utils import timezone
from django.utils.translation import get_language
from django.utils.text import slugify

from core.whatsapp import public_whatsapp_number

from .locations import country_label


class BusinessNewsEdition(models.Model):
    date = models.DateField(unique=True)
    articles = models.JSONField(default=list)

    class Meta:
        ordering = ["-date"]


class BusinessProfile(models.Model):
    """Profil economique global lie a une fiche prestataire d'un module."""

    class Language(models.TextChoices):
        FRENCH = "fr", "Français"
        ENGLISH = "en", "English"
        PORTUGUESE = "pt", "Português"
        PIDGIN = "pidgin", "Cameroonian Pidgin"
        EWONDO = "ewondo", "Ewondo"
        BASSA = "bassa", "Bassa"

    class Module(models.TextChoices):
        RESTO = "resto", "Resto"
        GAZ = "gaz", "Gaz"
        PRESSING = "pressing", "Pressing"
        SANTE = "sante", "Sante"
        PHARMA = "pharma", "Pharma"
        JOBS = "jobs", "Jobs"
        SERVICES = "services", "Services"
        FORMATION = "formation", "Formation"
        BOUTIQUE = "boutique", "Boutique"
        MARKET = "market", "Market"
        AGRO = "agro", "Agro"
        IMMOBILIER = "immobilier", "Immobilier"
        AUTO = "auto", "Auto"
        TRANSPORT = "transport", "Transport"
        NJANGI = "njangi", "Njangi"
        ADGEN = "adgen", "AdGen"
        EDU = "edu", "EduCam Pro"
        QUINCAILLERIE = "quincaillerie", "Quincaillerie"
        HOSPITALITY = "hebergement", "Hôtels et meublés"
        SALONS = "salons", "Coiffure et beauté"
        DRIVING_SCHOOL = "auto_ecole", "Auto-école"
        GENERAL = "general", "General"

    class Plan(models.TextChoices):
        FREE = "free", "Gratuit"
        PRO = "pro", "Pro"
        BUSINESS = "business", "Business"
        PREMIUM = "premium", "Premium"

    class ActivationStatus(models.TextChoices):
        DEMO = "demo", "Demo"
        PENDING = "pending", "Paiement en attente"
        ACTIVE = "active", "Activee"

    # Limites du catalogue par palier. None = illimite.
    CATALOG_ITEM_LIMITS = {
        Plan.FREE: 5,
        Plan.PRO: 20,
        Plan.BUSINESS: 50,
        Plan.PREMIUM: None,
    }
    FREE_VISIBILITY_DAYS = 14
    # Nombre de photos supplementaires (en plus de la photo principale) par produit/service.
    CATALOG_EXTRA_PHOTO_LIMITS = {
        Plan.FREE: 0,
        Plan.PRO: 2,
        Plan.BUSINESS: 4,
        Plan.PREMIUM: 7,
    }

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="business_profiles",
    )
    module = models.CharField(max_length=30, choices=Module.choices, db_index=True)
    name = models.CharField(max_length=180)
    name_en = models.CharField(max_length=180, blank=True, verbose_name="Business name (English)")
    slug = models.SlugField(max_length=220, blank=True)
    public_slug = models.SlugField(
        max_length=240,
        unique=True,
        null=True,
        blank=True,
        db_index=True,
        help_text="Slug public stable pour la vitrine E-Shelle, ex: /business/@ma-boutique/.",
    )
    country = models.CharField(max_length=100, default="Cameroun", blank=True)
    city = models.CharField(max_length=100, blank=True)
    district = models.CharField(max_length=120, blank=True)
    language = models.CharField(max_length=16, choices=Language.choices, default=Language.FRENCH)
    phone = models.CharField(max_length=40, blank=True)
    whatsapp = models.CharField(max_length=40, blank=True)
    description = models.TextField(blank=True)
    description_en = models.TextField(blank=True, verbose_name="Business description (English)")
    promo_headline = models.CharField(
        max_length=140,
        blank=True,
        help_text="Titre court affiche sur la page d'accueil.",
    )
    promo_headline_en = models.CharField(max_length=140, blank=True, verbose_name="Promotion headline (English)")
    promo_offer = models.CharField(
        max_length=160,
        blank=True,
        help_text="Offre, phrase d'accroche ou avantage commercial.",
    )
    promo_offer_en = models.CharField(max_length=160, blank=True, verbose_name="Promotion text (English)")
    promo_image = models.ImageField(
        upload_to="business/promos/",
        blank=True,
        null=True,
        help_text="Visuel publicitaire affiche dans le hero et les sections premium.",
    )
    promo_url = models.URLField(
        blank=True,
        help_text="Lien de destination de la publicite. Laisser vide pour utiliser WhatsApp ou le module.",
    )
    logo = models.ImageField(
        upload_to="business/logos/",
        blank=True,
        null=True,
        help_text="Logo officiel du business.",
    )

    content_type = models.ForeignKey(ContentType, null=True, blank=True, on_delete=models.SET_NULL)
    object_id = models.PositiveIntegerField(null=True, blank=True)
    content_object = GenericForeignKey("content_type", "object_id")

    plan = models.CharField(max_length=20, choices=Plan.choices, default=Plan.FREE, db_index=True)
    activation_status = models.CharField(
        max_length=20,
        choices=ActivationStatus.choices,
        default=ActivationStatus.DEMO,
        db_index=True,
    )
    subscription_expires_at = models.DateTimeField(null=True, blank=True)
    subscription_started_at = models.DateTimeField(null=True, blank=True)
    free_visibility_expires_at = models.DateTimeField(null=True, blank=True)
    free_visibility_pending = models.BooleanField(default=False)
    boost_expires_at = models.DateTimeField(null=True, blank=True)
    ai_credits = models.PositiveIntegerField(default=0)

    is_verified = models.BooleanField(default=False, help_text="Badge Vérifié — active automatiquement au premier paiement confirme.")
    is_trial = models.BooleanField(default=False, help_text="Essai Business gratuit de 7 jours en cours (pas un vrai paiement).")
    expiry_reminder_sent_at = models.DateTimeField(null=True, blank=True)
    partner_support_enabled = models.BooleanField(default=False)
    growth_first_result_notice_at = models.DateTimeField(null=True, blank=True)
    is_active = models.BooleanField(default=True)

    views_count = models.PositiveIntegerField(default=0)
    whatsapp_clicks = models.PositiveIntegerField(default=0)
    phone_clicks = models.PositiveIntegerField(default=0)
    detail_clicks = models.PositiveIntegerField(default=0)
    leads_count = models.PositiveIntegerField(default=0)

    facebook_shared_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="Dernier partage Facebook",
        help_text="Date et heure de la dernière publication sur la Page Facebook E-Shelle.",
    )
    last_facebook_post_id = models.CharField(
        max_length=100,
        null=True,
        blank=True,
        verbose_name="ID dernier post Facebook",
        help_text="Identifiant Meta Graph de la dernière publication Facebook.",
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-boost_expires_at", "-subscription_expires_at", "-leads_count", "name"]
        indexes = [
            models.Index(fields=["module", "plan", "is_active"]),
            models.Index(fields=["content_type", "object_id"]),
        ]
        verbose_name = "Profil business"
        verbose_name_plural = "Profils business"

    @classmethod
    def publicly_visible(cls):
        now = timezone.now()
        return cls.objects.filter(is_active=True).filter(
            models.Q(
                plan=cls.Plan.FREE,
                activation_status__in=[cls.ActivationStatus.DEMO, cls.ActivationStatus.ACTIVE],
                free_visibility_expires_at__gt=now,
            )
            | (
                ~models.Q(plan=cls.Plan.FREE)
                & models.Q(
                    activation_status=cls.ActivationStatus.ACTIVE,
                    subscription_expires_at__gt=now,
                )
            )
        )

    @classmethod
    def user_has_business_key_entitlement(cls, user_id):
        return cls.objects.filter(
            owner_id=user_id,
            plan__in=[cls.Plan.BUSINESS, cls.Plan.PREMIUM],
            activation_status=cls.ActivationStatus.ACTIVE,
            is_active=True,
            is_trial=False,
            subscription_expires_at__gt=timezone.now(),
        ).exists()

    def __str__(self):
        return f"{self.name} ({self.get_module_display()})"

    def save(self, *args, **kwargs):
        if not self.public_slug:
            self.public_slug = self._build_unique_public_slug()
        if self._state.adding and self.plan == self.Plan.FREE and not self.free_visibility_pending and not self.free_visibility_expires_at:
            self.free_visibility_expires_at = timezone.now() + timedelta(days=self.FREE_VISIBILITY_DAYS)
        super().save(*args, **kwargs)

    @classmethod
    def start_free_visibility(cls, business_id, *, using=None):
        now = timezone.now()
        return cls.objects.using(using).filter(
            pk=business_id, plan=cls.Plan.FREE, is_active=True, free_visibility_pending=True,
            free_visibility_expires_at__isnull=True,
            activation_status__in=[cls.ActivationStatus.DEMO, cls.ActivationStatus.ACTIVE],
        ).update(free_visibility_pending=False, free_visibility_expires_at=now + timedelta(days=cls.FREE_VISIBILITY_DAYS))

    def _build_unique_public_slug(self):
        base = slugify(self.slug or f"{self.name}-{self.city}" or self.name)[:210] or "business"
        slug = base
        n = 1
        while BusinessProfile.objects.filter(public_slug=slug).exclude(pk=self.pk).exists():
            slug = f"{base}-{n}"[:240]
            n += 1
        return slug

    def get_absolute_url(self):
        if self.public_slug:
            try:
                return reverse("business_public_short", kwargs={"public_slug": self.public_slug})
            except NoReverseMatch:
                return reverse("business:public_profile", kwargs={"public_slug": self.public_slug})
        return reverse("business:dashboard")

    @property
    def public_url(self):
        return self.get_absolute_url()

    @property
    def clean_whatsapp_number(self):
        return public_whatsapp_number(self.whatsapp or self.phone, self.country)

    def whatsapp_url(self, text=None):
        number = self.clean_whatsapp_number
        if not number:
            return ""
        if text:
            message = text
        elif get_language() == "en":
            message = f"Hello {self.display_name}, I found your business on E-Shelle."
        else:
            message = f"Bonjour {self.display_name}, je viens de E-Shelle."
        import urllib.parse
        return f"https://wa.me/{number}?text={urllib.parse.quote(message)}"

    def share_text(self):
        if get_language() == "en":
            return f"Discover {self.display_name} on E-Shelle: {self.get_absolute_url()}"
        return f"Decouvrez {self.display_name} sur E-Shelle: {self.get_absolute_url()}"

    @property
    def subscription_active(self):
        return bool(self.subscription_expires_at and self.subscription_expires_at > timezone.now())

    @property
    def boost_active(self):
        return bool(self.boost_expires_at and self.boost_expires_at > timezone.now())

    @property
    def is_premium(self):
        return self.plan == self.Plan.PREMIUM

    @property
    def is_published(self):
        if self.plan == self.Plan.FREE:
            visible = bool(
                self.free_visibility_expires_at
                and self.free_visibility_expires_at > timezone.now()
            )
            status_allows_publication = self.activation_status in {
                self.ActivationStatus.DEMO,
                self.ActivationStatus.ACTIVE,
            }
        else:
            visible = self.subscription_active
            status_allows_publication = self.activation_status == self.ActivationStatus.ACTIVE
        return bool(
            self.is_active
            and status_allows_publication
            and visible
        )

    @property
    def nom(self):
        return self.name

    @property
    def catalog_item_limit(self):
        """Nombre max de produits/services actif pour ce plan. None = illimite."""
        return self.CATALOG_ITEM_LIMITS.get(self.plan, 5)

    @property
    def catalog_extra_photo_limit(self):
        """Nombre de photos supplementaires autorisees par produit/service pour ce plan."""
        return self.CATALOG_EXTRA_PHOTO_LIMITS.get(self.plan, 0)

    @property
    def catalog_video_enabled(self):
        return self.plan in {self.Plan.BUSINESS, self.Plan.PREMIUM}

    def check_expiry(self):
        """
        Retrograde la fiche vers le plan Gratuit si l'abonnement est expire
        ou si un plan payant n'a pas de date d'expiration.
        A appeler avant toute verification de limite ou d'affichage du plan.
        Retourne True si la fiche a ete retrogradee.
        """
        if (
            self.plan != self.Plan.FREE
            and (
                not self.subscription_expires_at
                or timezone.now() >= self.subscription_expires_at
            )
        ):
            self.plan = self.Plan.FREE
            self.activation_status = self.ActivationStatus.DEMO
            self.is_verified = False
            self.is_trial = False
            self.boost_expires_at = None
            self.ai_credits = 0
            self.subscription_started_at = None
            self.free_visibility_expires_at = timezone.now() + timedelta(days=self.FREE_VISIBILITY_DAYS)
            self.free_visibility_pending = False
            self.save(update_fields=[
                "plan", "activation_status", "is_verified", "is_trial",
                "boost_expires_at", "ai_credits", "subscription_started_at",
                "free_visibility_expires_at", "free_visibility_pending", "updated_at",
            ])
            return True
        if (
            self.plan == self.Plan.FREE
            and self.is_active
            and self.free_visibility_expires_at
            and timezone.now() >= self.free_visibility_expires_at
        ):
            self.is_active = False
            self.save(update_fields=["is_active", "updated_at"])
            return True
        return False

    @property
    def economic_score(self):
        score = self.leads_count * 5 + self.whatsapp_clicks * 3 + self.phone_clicks * 2 + self.views_count
        if self.subscription_active:
            score += 100
        if self.boost_active:
            score += 250
        if self.plan == self.Plan.PREMIUM:
            score += 300
        elif self.plan == self.Plan.BUSINESS:
            score += 180
        elif self.plan == self.Plan.PRO:
            score += 80
        return score

    @property
    def approved_reviews(self):
        return self.reviews.filter(is_approved=True)

    @property
    def average_rating(self):
        avg = self.approved_reviews.aggregate(avg=models.Avg("rating"))["avg"]
        return round(avg, 1) if avg else 0

    @property
    def reviews_count(self):
        return self.approved_reviews.count()

    def activate_plan(self, plan: str, days: int = 30, ai_credits: int | None = None):
        self.plan = plan
        self.activation_status = self.ActivationStatus.ACTIVE
        self.is_active = True
        self.is_trial = False
        now = timezone.now()
        base = self.subscription_expires_at if self.subscription_active else now
        self.subscription_started_at = now
        self.subscription_expires_at = base + timedelta(days=days)
        self.free_visibility_expires_at = None
        self.free_visibility_pending = False
        self.expiry_reminder_sent_at = None
        if ai_credits is None:
            ai_credits = {
                self.Plan.PRO: 5,
                self.Plan.BUSINESS: 20,
                self.Plan.PREMIUM: 50,
            }.get(plan, 0)
        self.ai_credits = ai_credits
        self.save(update_fields=[
            "plan", "activation_status", "subscription_started_at",
            "subscription_expires_at", "free_visibility_expires_at", "free_visibility_pending",
            "expiry_reminder_sent_at", "ai_credits", "is_active", "is_trial", "updated_at",
        ])

    def activate_boost(self, days: int = 7):
        base = self.boost_expires_at if self.boost_active else timezone.now()
        self.boost_expires_at = base + timedelta(days=days)
        self.save(update_fields=["boost_expires_at", "updated_at"])

    @property
    def display_name(self):
        return (self.name_en or self.name) if get_language() == "en" else self.name

    @property
    def display_country(self):
        return country_label(self.country)

    @property
    def display_location(self):
        parts = (self.district, self.city, self.display_country)
        return ", ".join(dict.fromkeys(part.strip() for part in parts if part.strip()))

    @property
    def display_description(self):
        return (self.description_en or self.description) if get_language() == "en" else self.description

    @property
    def french_only_description(self):
        return bool(self.description.strip() and not self.description_en.strip())

    @property
    def display_promo_headline(self):
        return (self.promo_headline_en or self.promo_headline) if get_language() == "en" else self.promo_headline

    @property
    def display_promo_offer(self):
        return (self.promo_offer_en or self.promo_offer) if get_language() == "en" else self.promo_offer

    @property
    def display_module(self):
        if get_language() != "en":
            return self.get_module_display()
        return {
            "resto": "Restaurant", "gaz": "Gas", "pressing": "Laundry",
            "sante": "Health", "pharma": "Pharmacy", "jobs": "Jobs",
            "services": "Services", "formation": "Learning", "boutique": "Store",
            "market": "Marketplace", "agro": "Agriculture", "immobilier": "Real estate",
            "auto": "Automotive", "transport": "Transport", "njangi": "Njangi",
            "adgen": "AdGen", "edu": "EduCam Pro", "quincaillerie": "Hardware store",
            "hebergement": "Hotels and furnished stays", "salons": "Hair and beauty",
            "auto_ecole": "Driving school",
            "general": "General",
        }.get(self.module, self.get_module_display())


class BusinessCatalogItem(models.Model):
    """Produit ou service ajoute directement sur une fiche business autonome."""

    class ItemType(models.TextChoices):
        PRODUCT = "product", "Produit"
        SERVICE = "service", "Service"
        MENU = "menu", "Menu"
        DELIVERY = "delivery", "Livraison"
        OFFER = "offer", "Offre"

    business = models.ForeignKey(
        BusinessProfile,
        on_delete=models.CASCADE,
        related_name="catalog_items",
    )
    item_type = models.CharField(max_length=20, choices=ItemType.choices, default=ItemType.PRODUCT)
    title = models.CharField(max_length=140)
    title_en = models.CharField(max_length=140, blank=True, verbose_name="Title (English)")
    sku = models.CharField(max_length=80, blank=True)
    category = models.CharField(max_length=120, blank=True)
    description = models.TextField(blank=True)
    description_en = models.TextField(blank=True, verbose_name="Description (English)")
    price_label = models.CharField(max_length=80, blank=True, help_text="Ex: 2 500 FCFA, Prix a discuter.")
    price_label_en = models.CharField(max_length=80, blank=True, verbose_name="Price label (English)")
    prix_gros_xaf = models.PositiveIntegerField(null=True, blank=True)
    stock_quantity = models.PositiveIntegerField(null=True, blank=True, help_text="Quantite en stock (laisser vide si non suivi).")
    image = models.ImageField(upload_to="business/catalogue/", blank=True, null=True)
    video_url = models.URLField(max_length=2048, blank=True, null=True, help_text="Lien de la vidéo (Cloudinary, YouTube, TikTok...)")

    is_active = models.BooleanField(default=True)
    order = models.PositiveIntegerField(default=0)
    views_count = models.PositiveIntegerField(default=0, help_text="Nombre de fois que ce produit/service precis a ete consulte.")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["order", "-created_at"]
        indexes = [
            models.Index(fields=["business", "is_active", "order"]),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["business", "sku"],
                condition=~models.Q(sku=""),
                name="business_catalog_sku_uniq",
            ),
        ]
        verbose_name = "Produit/service business"
        verbose_name_plural = "Produits/services business"

    def __str__(self):
        return f"{self.title} - {self.business.name}"

    def save(self, *args, **kwargs):
        fields = kwargs.get("update_fields")
        if not self.is_active or not self.title.strip() or (
            fields is not None and not {"is_active", "title", "business", "business_id"}.intersection(fields)
        ):
            return super().save(*args, **kwargs)
        using = kwargs.get("using") or router.db_for_write(type(self), instance=self)
        with db_transaction.atomic(using=using):
            super().save(*args, **kwargs)
            BusinessProfile.start_free_visibility(self.business_id, using=self._state.db)

    @property
    def image_url(self):
        if not self.image:
            return ""
        try:
            return self.image.url
        except Exception:
            return ""

    @property
    def display_title(self):
        return (self.title_en or self.title) if get_language() == "en" else self.title

    @property
    def display_description(self):
        return (self.description_en or self.description) if get_language() == "en" else self.description

    @property
    def french_only_title(self):
        return bool(self.title.strip() and not self.title_en.strip())

    @property
    def french_only_description(self):
        return bool(self.description.strip() and not self.description_en.strip())

    @property
    def display_price_label(self):
        return (self.price_label_en or self.price_label) if get_language() == "en" else self.price_label

    @property
    def display_item_type(self):
        if get_language() != "en":
            return self.get_item_type_display()
        return {
            "product": "Product", "service": "Service", "menu": "Menu",
            "delivery": "Delivery", "offer": "Offer",
        }.get(self.item_type, self.get_item_type_display())

    @property
    def price_numeric(self):
        """Valeur numerique brute du prix, pour les donnees structurees Schema.org.
        Retourne None si le prix n'est pas un montant exploitable (ex: 'Prix a discuter')."""
        val = (self.display_price_label or "").strip()
        if not val:
            return None
        try:
            cleaned = val.replace(" ", "").replace(",", "")
            return float(cleaned)
        except ValueError:
            return None

    @property
    def price_schema(self):
        """Prix numerique en texte simple (point decimal, sans separateur regional),
        pour les donnees structurees Schema.org. None si non exploitable."""
        num = self.price_numeric
        if num is None:
            return None
        if num.is_integer():
            return str(int(num))
        return f"{num:.2f}"

    @property
    def formatted_price(self):
        val = (self.display_price_label or "").strip()
        if not val:
            return "Price negotiable" if get_language() == "en" else "Prix a discuter"
        try:
            cleaned = val.replace(" ", "").replace(",", "")
            num_val = float(cleaned)
            if num_val.is_integer():
                return f"{int(num_val):,}".replace(",", " ") + " XAF"
            else:
                return f"{num_val:,.2f}".replace(",", " ") + " XAF"
        except ValueError:
            return val

    def to_public_item(self):
        return {
            "id": self.id,
            "type": self.display_item_type,
            "title": self.display_title,
            "description": self.display_description,
            "french_only_title": self.french_only_title,
            "french_only_description": self.french_only_description,
            "price": self.formatted_price,
            "price_raw": self.price_schema,
            "image": self.image_url,
            "images": ([self.image.url] if self.image else []) + [img.image.url for img in self.images.all() if img.image],
            "video": self.video_url,
            "url": "",
            "contact_url": self.business.whatsapp_url(
                (
                    f"Hello {self.business.display_name}, I am interested in {self.display_title} on E-Shelle."
                    if get_language() == "en"
                    else f"Bonjour {self.business.display_name}, je suis interesse par {self.display_title} vu sur E-Shelle."
                )
            ),
            "meta": self.business.display_location,
            "views": self.views_count,
        }


class PartnerCatalogueDelegation(models.Model):
    business = models.ForeignKey(BusinessProfile, on_delete=models.CASCADE, related_name="catalogue_delegations")
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    partner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    granted_at = models.DateTimeField(auto_now_add=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["business"], condition=models.Q(revoked_at__isnull=True),
                name="business_one_open_catalogue_delegate",
            ),
        ]


class PartnerOfferDraft(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "À vérifier"
        PUBLISHED = "published", "Publiée"
        REJECTED = "rejected", "Écartée"

    delegation = models.ForeignKey(PartnerCatalogueDelegation, on_delete=models.CASCADE, related_name="drafts")
    item_type = models.CharField(max_length=20, choices=BusinessCatalogItem.ItemType.choices,
                                 default=BusinessCatalogItem.ItemType.PRODUCT)
    title = models.CharField(max_length=140)
    title_en = models.CharField(max_length=140, blank=True)
    description = models.TextField(blank=True)
    description_en = models.TextField(blank=True)
    price_label = models.CharField(max_length=80, blank=True)
    price_label_en = models.CharField(max_length=80, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    published_item = models.ForeignKey(BusinessCatalogItem, on_delete=models.SET_NULL, null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at", "-pk"]


class BusinessCatalogItemImage(models.Model):
    """Photos supplementaires pour un produit/service du catalogue."""

    item = models.ForeignKey(
        BusinessCatalogItem,
        on_delete=models.CASCADE,
        related_name="images",
    )
    image = models.ImageField(upload_to="business/catalogue/extra/")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Photo produit supplementaire"
        verbose_name_plural = "Photos produit supplementaires"

    def __str__(self):
        return f"Photo pour {self.item.title}"


class BusinessReview(models.Model):
    """Avis client public sur une fiche business (pas de compte requis)."""

    business = models.ForeignKey(
        BusinessProfile,
        on_delete=models.CASCADE,
        related_name="reviews",
    )
    author_name = models.CharField(max_length=100)
    rating = models.PositiveSmallIntegerField(
        choices=[(i, str(i)) for i in range(1, 6)],
        help_text="Note de 1 a 5.",
    )
    comment = models.TextField(blank=True)
    is_approved = models.BooleanField(default=True, help_text="Decoche pour masquer cet avis de la fiche publique.")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Avis client"
        verbose_name_plural = "Avis clients"

    def __str__(self):
        return f"{self.rating}/5 - {self.author_name} ({self.business.name})"


def validate_chariow_link(value):
    from django.core.exceptions import ValidationError
    try:
        parsed = urllib.parse.urlsplit(value)
        host, port = parsed.hostname or "", parsed.port
    except ValueError as exc:
        raise ValidationError("Lien Chariow incorrect.") from exc
    if (parsed.scheme != "https" or parsed.username is not None or parsed.password is not None
            or port not in (None, 443) or "\\" in value
            or not any(host == d or host.endswith("." + d) for d in ("chariow.com", "mychariow.com", "mychariow.store", "mychariow.shop"))):
        raise ValidationError("Utilise le lien HTTPS officiel du produit sur Chariow.")


class ProviderPlan(models.Model):
    """Offres commerciales vendues aux prestataires."""

    chariow_product_id = models.CharField(
        "Identifiant produit Chariow pour le contrôle automatique", max_length=100, blank=True,
        help_text="Facultatif. Renseigner uniquement après configuration de la clé API sur le serveur. Exige alors une référence de vente à l’activation.",
    )
    chariow_url = models.URLField("Lien d’achat Chariow", blank=True, max_length=500,
                                  validators=[validate_chariow_link],
                                  help_text="Laisser vide pour masquer l’achat. Utiliser le produit correspondant à cette durée et à ce prix.")

    code = models.CharField(max_length=40, unique=True)
    name = models.CharField(max_length=120)
    name_en = models.CharField(max_length=120, blank=True, verbose_name="Plan name (English)")
    plan_level = models.CharField(max_length=20, choices=BusinessProfile.Plan.choices)
    monthly_price_xaf = models.PositiveIntegerField(default=0)
    duration_days = models.PositiveIntegerField(default=30)
    included_boost_days = models.PositiveIntegerField(default=0)
    included_ai_credits = models.PositiveIntegerField(default=0)
    description = models.TextField(blank=True)
    description_en = models.TextField(blank=True, verbose_name="Plan description (English)")
    is_active = models.BooleanField(default=True)
    order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["order", "monthly_price_xaf"]
        verbose_name = "Plan prestataire"
        verbose_name_plural = "Plans prestataires"

    def __str__(self):
        return f"{self.name} - {self.monthly_price_xaf:,} FCFA".replace(",", " ")

    @classmethod
    def for_sale(cls):
        return cls.objects.filter(
            is_active=True, monthly_price_xaf__gt=0,
            plan_level__in=(BusinessProfile.Plan.BUSINESS, BusinessProfile.Plan.PREMIUM),
        )

    @classmethod
    def standard_offers(cls):
        return cls.for_sale().filter(code__in=("business", "premium"))

    @property
    def display_name(self):
        return (self.name_en or self.name) if get_language() == "en" else self.name

    @property
    def display_description(self):
        return (self.description_en or self.description) if get_language() == "en" else self.description

    @property
    def whatsapp_activation_url(self):
        """Lien WhatsApp pre-rempli pour demander l'activation de ce plan."""
        if get_language() == "en":
            text = f"Hello E-Shelle, I want to activate the {self.display_name} plan ({self.monthly_price_xaf:,} XAF/month) for my business profile.".replace(",", " ")
        else:
            text = f"Bonjour E-Shelle, je veux activer le plan {self.name} ({self.monthly_price_xaf:,} FCFA/mois) pour ma fiche business.".replace(",", " ")
        return f"https://wa.me/237687156257?text={urllib.parse.quote(text)}"


class HomeAdSlide(models.Model):
    """Slide publicitaire visible sur la page d'accueil."""

    class MediaType(models.TextChoices):
        IMAGE = "image", "Image / flyer"
        VIDEO = "video", "Video"

    class FeaturedPage(models.TextChoices):
        HOME = "home", "Accueil"
        AGENTS = "public_agents", "Agents IA"
        RESTAURANT = "restaurant_landing", "Restaurants"
        ESTATE = "offres_agences", "Immobilier"
        EDUCATION = "education_landing", "Éducation"
        VIDEO_ADS = "video_ads_landing", "Vidéo publicitaire"
        ABOUT = "presentation", "À propos"
        CONTACT = "contact", "Contact"
        PRICING = "tarifs", "Tarifs"

    business = models.ForeignKey(
        BusinessProfile,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="home_ad_slides",
        help_text="Business premium/business associe au slide.",
    )
    title = models.CharField(max_length=140)
    title_en = models.CharField(max_length=140, blank=True, verbose_name="Title (English)")
    subtitle = models.CharField(max_length=190, blank=True)
    subtitle_en = models.CharField(max_length=190, blank=True, verbose_name="Subtitle (English)")
    image = models.ImageField(upload_to="business/home-slides/", blank=True)
    media_type = models.CharField(max_length=10, choices=MediaType.choices, default=MediaType.IMAGE)
    video = models.FileField(upload_to="business/home-slides/videos/", blank=True, null=True)
    video_url = models.URLField(blank=True, help_text="Lien direct MP4 optionnel si la video n'est pas uploadee.")
    badge = models.CharField(max_length=60, blank=True, default="Premium")
    badge_en = models.CharField(max_length=60, blank=True, verbose_name="Badge (English)")
    cta_label = models.CharField(max_length=40, blank=True, default="Commander")
    cta_label_en = models.CharField(max_length=40, blank=True, verbose_name="CTA label (English)")
    cta_url = models.URLField(
        blank=True,
        help_text="Lien de commande. Si vide, E-Shelle utilise WhatsApp ou la recherche IA du business.",
    )
    city = models.CharField(max_length=100, blank=True)
    is_active = models.BooleanField(default=True)
    show_in_home_header = models.BooleanField("Afficher dans l’en-tête de l’accueil", default=False)
    show_in_restaurant_demos = models.BooleanField(
        "Afficher dans les démonstrations restaurant",
        default=False,
        db_default=False,
        help_text="Ajoute cette vidéo au bloc situé avant les offres pour restaurants sur l’accueil.",
    )
    show_in_video_ads = models.BooleanField(
        "Afficher dans le portfolio Vidéo publicitaire",
        default=False,
        db_default=False,
        help_text="Publie cette vidéo sur la page Vidéo publicitaire.",
    )
    featured_page = models.CharField(
        "Page de démonstration principale",
        max_length=24,
        choices=FeaturedPage.choices,
        blank=True,
        default="",
        db_default="",
        help_text="Affiche la vidéo en grand sous l’introduction de la page choisie.",
    )
    demo_button_label = models.CharField("Libellé du bouton FR", max_length=80, blank=True, default="", db_default="")
    demo_button_label_en = models.CharField("Libellé du bouton EN", max_length=80, blank=True, default="", db_default="")
    demo_button_url = models.URLField(
        "Destination HTTPS du bouton", max_length=500, blank=True, default="", db_default="",
        help_text="Laisse vide pour utiliser le parcours E-Shelle proposé pour la page. Un lien direct wa.me permet de suivre un message effectivement reçu si le numéro est connecté.",
    )
    starts_at = models.DateTimeField(null=True, blank=True)
    ends_at = models.DateTimeField(null=True, blank=True)
    order = models.PositiveIntegerField(default=0)
    impressions_count = models.PositiveIntegerField(default=0)
    clicks_count = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["order", "-created_at"]
        verbose_name = "Slide publicitaire accueil"
        verbose_name_plural = "Slides publicitaires accueil"
        constraints = [
            models.UniqueConstraint(
                fields=["featured_page"],
                condition=~models.Q(featured_page=""),
                name="unique_featured_demo_per_page",
                violation_error_message="Une vidéo principale est déjà attribuée à cette page. Modifie sa fiche pour la remplacer.",
            ),
        ]

    def __str__(self):
        return self.title

    @property
    def display_title(self):
        return (self.title_en or self.title) if get_language() == "en" else self.title

    @property
    def display_subtitle(self):
        return (self.subtitle_en or self.subtitle) if get_language() == "en" else self.subtitle

    @property
    def display_badge(self):
        return (self.badge_en or self.badge) if get_language() == "en" else self.badge

    @property
    def display_cta_label(self):
        return (self.cta_label_en or self.cta_label) if get_language() == "en" else self.cta_label

    @property
    def header_video_url(self):
        if self.media_type != self.MediaType.VIDEO:
            return ""
        return self.video.url if self.video else self.video_url

    @property
    def header_video_mime(self):
        path = urllib.parse.urlsplit(self.header_video_url).path.lower()
        return "video/webm" if path.endswith(".webm") else "video/mp4"

    @classmethod
    def public_media(cls, now):
        profiles = BusinessProfile.publicly_visible().filter(
            plan__in=[BusinessProfile.Plan.BUSINESS, BusinessProfile.Plan.PREMIUM],
        )
        return (
            cls.objects.filter(is_active=True)
            .filter(models.Q(starts_at__isnull=True) | models.Q(starts_at__lte=now))
            .filter(models.Q(ends_at__isnull=True) | models.Q(ends_at__gte=now))
            .filter(models.Q(business__isnull=True) | models.Q(business__in=profiles))
            .exclude(models.Q(media_type=cls.MediaType.IMAGE, image=""))
            .exclude(models.Q(media_type=cls.MediaType.VIDEO, video_url="") & (models.Q(video__isnull=True) | models.Q(video="")))
            .order_by("order", "pk")
        )

    @classmethod
    def featured_demo(cls, page):
        return cls.public_media(timezone.now()).filter(
            featured_page=page,
            media_type=cls.MediaType.VIDEO,
        ).first()

    @property
    def is_live(self):
        now = timezone.now()
        if not self.is_active:
            return False
        if self.starts_at and self.starts_at > now:
            return False
        if self.ends_at and self.ends_at < now:
            return False
        if self.business and self.business.plan not in [BusinessProfile.Plan.BUSINESS, BusinessProfile.Plan.PREMIUM]:
            return False
        return True

    def destination_url(self):
        if self.cta_url:
            return self.cta_url
        if self.business:
            whatsapp = self.business.whatsapp_url()
            if whatsapp:
                return whatsapp
            query = urllib.parse.quote(f"Je veux commander chez {self.business.name}")
            return f"/chat/?q={query}"
        return "/chat/"


class PageDemoInteraction(models.Model):
    class Kind(models.TextChoices):
        PLAY = "play", "Lecture"
        CLICK = "click", "Clic"

    class Action(models.TextChoices):
        ONBOARDING = "onboarding", "Création de fiche"
        VIDEO_BRIEF = "video_brief", "Brief vidéo"
        CUSTOM = "custom", "Lien personnalisé"

    slide = models.ForeignKey(HomeAdSlide, on_delete=models.CASCADE, related_name="demo_interactions")
    reference = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    kind = models.CharField(max_length=8, choices=Kind.choices)
    action = models.CharField(max_length=16, choices=Action.choices, blank=True)
    module = models.CharField(max_length=24, blank=True)
    whatsapp_number = models.CharField(max_length=20, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    received_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=["slide", "kind"], name="demo_slide_kind_idx")]


class BoostCampaign(models.Model):
    """Historique des boosts achetes par un prestataire."""

    business = models.ForeignKey(BusinessProfile, on_delete=models.CASCADE, related_name="boosts")
    starts_at = models.DateTimeField(default=timezone.now)
    ends_at = models.DateTimeField()
    amount_xaf = models.PositiveIntegerField(default=0)
    source = models.CharField(max_length=40, default="manual")
    is_paid = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-ends_at"]
        verbose_name = "Boost prestataire"
        verbose_name_plural = "Boosts prestataires"

    def __str__(self):
        return f"Boost {self.business} jusqu'au {self.ends_at:%d/%m/%Y}"


class PremiumSectorCampaign(models.Model):
    """Campagne commerciale pour pousser un secteur premium sur E-Shelle."""

    class Status(models.TextChoices):
        DRAFT = "draft", "Brouillon"
        ACTIVE = "active", "Active"
        PAUSED = "paused", "En pause"
        DONE = "done", "Terminee"

    name = models.CharField(max_length=160)
    module = models.CharField(max_length=30, choices=BusinessProfile.Module.choices, db_index=True)
    city = models.CharField(max_length=100, blank=True)
    goal = models.CharField(max_length=180, blank=True, help_text="Ex: recruter 20 restos Premium a Douala")
    pitch = models.TextField(blank=True, help_text="Script commercial ou message WhatsApp de campagne.")
    starts_at = models.DateTimeField(default=timezone.now)
    ends_at = models.DateTimeField(null=True, blank=True)
    target_businesses = models.PositiveIntegerField(default=0)
    budget_xaf = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-starts_at", "name"]
        verbose_name = "Campagne secteur premium"
        verbose_name_plural = "Campagnes secteurs premium"

    def __str__(self):
        return self.name

    @property
    def is_live(self):
        now = timezone.now()
        if self.status != self.Status.ACTIVE:
            return False
        if self.starts_at and self.starts_at > now:
            return False
        if self.ends_at and self.ends_at < now:
            return False
        return True


class AICreditLedger(models.Model):
    """Mouvements de credits IA pour les services payants."""

    class Movement(models.TextChoices):
        CREDIT = "credit", "Credit"
        DEBIT = "debit", "Debit"

    business = models.ForeignKey(BusinessProfile, on_delete=models.CASCADE, related_name="ai_credit_movements")
    movement = models.CharField(max_length=10, choices=Movement.choices)
    quantity = models.PositiveIntegerField()
    reason = models.CharField(max_length=160)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Mouvement credit IA"
        verbose_name_plural = "Mouvements credits IA"

    def __str__(self):
        return f"{self.business} {self.movement} {self.quantity}"


class BusinessLeadEvent(models.Model):
    """Evenement commercial: vue, clic WhatsApp, appel, detail, commande."""

    class EventType(models.TextChoices):
        VIEW = "view", "Vue"
        WHATSAPP = "whatsapp", "WhatsApp"
        PHONE = "phone", "Appel"
        DETAIL = "detail", "Details"
        ORDER = "order", "Commande"

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    business = models.ForeignKey(BusinessProfile, on_delete=models.CASCADE, related_name="lead_events")
    event_type = models.CharField(max_length=20, choices=EventType.choices, db_index=True)
    source = models.CharField(max_length=40, default="chat")
    target_url = models.CharField(max_length=500, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Demande/clic business"
        verbose_name_plural = "Demandes/clics business"

    def __str__(self):
        return f"{self.get_event_type_display()} - {self.business.name}"

    def tracking_url(self):
        return reverse("business:track", kwargs={"public_id": self.public_id})


class BusinessReportedOutcome(models.Model):
    class Kind(models.TextChoices):
        ENQUIRY = "enquiry", "Demande reçue"
        SALE = "sale", "Vente confirmée"

    business = models.ForeignKey(BusinessProfile, on_delete=models.CASCADE, related_name="reported_outcomes")
    offer = models.ForeignKey(BusinessCatalogItem, on_delete=models.SET_NULL, null=True, blank=True)
    kind = models.CharField(max_length=12, choices=Kind.choices)
    submission = models.UUIDField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["business", "submission"], name="business_reported_outcome_once"),
        ]
        indexes = [models.Index(fields=["business", "created_at"])]


class PaymentRequest(models.Model):
    """A payment request whose admin confirmation activates its selected plan."""

    class Method(models.TextChoices):
        CASH_ON_DELIVERY = "cash_on_delivery", "Paiement a la reception"
        MOMO_MANUAL = "momo_manual", "Mobile Money manuel"
        CASH = "cash", "Espèces"
        DEPOSIT = "deposit", "Dépôt"
        BANK_TRANSFER = "bank_transfer", "Virement bancaire"
        OTHER = "other", "Autre moyen encaissé"
        ACCESS_CODE = "access_code", "Code d'acces"
        ONLINE = "online", "Paiement en ligne"

    class Status(models.TextChoices):
        PENDING = "pending", "En attente"
        CONFIRMED = "confirmed", "Confirme"
        CANCELED = "canceled", "Annule"

    business = models.ForeignKey(BusinessProfile, on_delete=models.CASCADE, related_name="payment_requests")
    plan = models.ForeignKey(ProviderPlan, on_delete=models.PROTECT, related_name="payment_requests")
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="business_payment_requests")
    method = models.CharField(max_length=30, choices=Method.choices, default=Method.CASH_ON_DELIVERY)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    amount_xaf = models.PositiveIntegerField(default=0)
    phone = models.CharField(max_length=40, blank=True)
    note = models.TextField(blank=True)
    payment_reference = models.CharField(max_length=120, blank=True, verbose_name="Référence d’encaissement", help_text="Facultative. Utilise la même référence si ce paiement est déjà associé à un code.")
    created_at = models.DateTimeField(auto_now_add=True)
    confirmed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Demande de paiement prestataire"
        verbose_name_plural = "Demandes de paiement prestataire"

    def __str__(self):
        return f"{self.business.name} - {self.plan.name} - {self.get_status_display()}"

    @db_transaction.atomic
    def confirm(self):
        from .services import claim_manual_provider_reference, record_provider_plan_payment

        payment_request = type(self).objects.select_for_update().select_related(
            "business", "plan", "requested_by"
        ).get(pk=self.pk)
        if payment_request.status == self.Status.CONFIRMED:
            return None
        if payment_request.status != self.Status.PENDING:
            raise ValueError("Cette demande est annulée et ne peut pas être activée.")
        if payment_request.business.owner_id != payment_request.requested_by_id:
            raise ValueError("Le compte client ne possède pas cette fiche business.")
        if payment_request.amount_xaf <= 0:
            raise ValueError("Le montant de la demande doit être supérieur à zéro.")
        claim_manual_provider_reference(payment_request.business, payment_request.payment_reference)

        tx = record_provider_plan_payment(
            business=payment_request.business,
            plan=payment_request.plan,
            paid_by=payment_request.requested_by,
            amount_xaf=payment_request.amount_xaf,
            payment_method=payment_request.method.upper(),
            manual_payment={"method": payment_request.method, "request_id": payment_request.pk, "reference": payment_request.payment_reference},
        )
        if payment_request.plan.plan_level in {
            BusinessProfile.Plan.BUSINESS,
            BusinessProfile.Plan.PREMIUM,
        }:
            from payments.models import Transaction as PaymentTransaction

            approved_at = timezone.now().isoformat()
            PaymentTransaction.objects.create(
                utilisateur=payment_request.requested_by,
                type_tx="abonnement",
                methode="manual",
                montant=payment_request.amount_xaf,
                devise="XAF",
                statut="succes",
                metadata={
                    "product_type": "provider_whatsapp_onboarding",
                    "provider_whatsapp_business_id": payment_request.business_id,
                    "provider_whatsapp_plan_code": payment_request.plan.code,
                    "provider_whatsapp_plan_level": payment_request.plan.plan_level,
                    "provider_whatsapp_duration_days": payment_request.plan.duration_days,
                    "provider_whatsapp_boost_days": payment_request.plan.included_boost_days,
                    "provider_whatsapp_ai_credits": payment_request.plan.included_ai_credits,
                    "provider_whatsapp_amount_xaf": payment_request.amount_xaf,
                    "provider_whatsapp_payment_request_id": payment_request.pk,
                    "provider_manual_method": payment_request.method,
                    "provider_whatsapp_manual_approved_at": approved_at,
                    "provider_whatsapp_activated_at": approved_at,
                },
            )

        payment_request.status = self.Status.CONFIRMED
        payment_request.confirmed_at = timezone.now()
        payment_request.save(update_fields=["status", "confirmed_at"])
        self.status = payment_request.status
        self.confirmed_at = payment_request.confirmed_at
        return tx


class BusinessActivationCode(models.Model):
    """
    Code d'activation manuel : le proprietaire E-Shelle discute le paiement par
    WhatsApp avec un prestataire, cree ce code pour SA fiche et SON plan precis,
    puis le lui transmet. Le client entre le code sur E-Shelle pour activer
    instantanement le plan et les credits IA correspondants.
    """

    class PaymentMethod(models.TextChoices):
        ORANGE_MONEY = "orange_money", "Orange Money"
        MTN_MOMO = "mtn_momo", "MTN Mobile Money"
        CASH = "cash", "Especes"
        DEPOSIT = "deposit", "Dépôt"
        VIREMENT = "virement", "Virement bancaire"
        AUTRE = "autre", "Autre"

    code = models.CharField(max_length=20, unique=True, editable=False)
    business = models.ForeignKey(
        BusinessProfile,
        on_delete=models.CASCADE,
        related_name="activation_codes",
    )
    plan = models.ForeignKey(
        ProviderPlan,
        on_delete=models.PROTECT,
        related_name="activation_codes",
    )
    amount_paid_xaf = models.PositiveIntegerField(
        default=0,
        help_text="Laisser a 0 pour reprendre automatiquement le prix du plan.",
    )
    payment_method = models.CharField(
        max_length=20, choices=PaymentMethod.choices, default=PaymentMethod.MTN_MOMO,
    )
    unlocks_whatsapp_onboarding = models.BooleanField(
        default=False,
        verbose_name="Débloquer aussi WhatsApp officiel",
        help_text="À cocher uniquement après vérification manuelle du paiement de l'offre WhatsApp officiel.",
    )
    notes = models.TextField(blank=True, help_text="Reference de transaction, remarques...")
    payment_reference = models.CharField(max_length=120, blank=True, verbose_name="Référence d’encaissement", help_text="Facultative. Utilise la même référence si ce paiement a déjà été enregistré comme demande.")

    is_used = models.BooleanField(default=False)
    used_at = models.DateTimeField(null=True, blank=True)
    used_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    expires_at = models.DateTimeField(null=True, blank=True)

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Code d'activation business"
        verbose_name_plural = "Codes d'activation business"

    def __str__(self):
        return f"{self.code} - {self.business.name} - {self.plan.name}"

    def save(self, *args, **kwargs):
        if not self.code:
            self.code = self._generate_unique_code()
        if not self.expires_at:
            self.expires_at = timezone.now() + timedelta(days=14)
        super().save(*args, **kwargs)

    @staticmethod
    def _generate_unique_code():
        import secrets
        import string

        while True:
            candidate = "ESH-" + "".join(secrets.choice(string.ascii_uppercase + string.digits) for _ in range(8))
            if not BusinessActivationCode.objects.filter(code=candidate).exists():
                return candidate

    @property
    def is_expired(self):
        return bool(self.expires_at and self.expires_at < timezone.now())

    @db_transaction.atomic
    def redeem(self, user):
        """Active le plan sur la fiche liee. Leve ValueError si le code est invalide."""
        from .services import claim_manual_provider_reference, record_provider_plan_payment

        code = type(self).objects.select_for_update().select_related(
            "business", "plan"
        ).get(pk=self.pk)
        if code.is_used:
            raise ValueError("Ce code a deja ete utilise.")
        if code.is_expired:
            raise ValueError("Ce code a expire. Contactez E-Shelle sur WhatsApp pour un nouveau code.")
        if code.business.owner_id != user.id:
            raise ValueError("Ce code est lie a une autre fiche business que la votre.")

        amount = code.amount_paid_xaf or code.plan.monthly_price_xaf
        claim_manual_provider_reference(code.business, code.payment_reference)
        record_provider_plan_payment(
            business=code.business,
            plan=code.plan,
            paid_by=user,
            amount_xaf=amount,
            payment_method="CODE",
            manual_payment={"method": code.payment_method, "code_id": code.pk, "reference": code.payment_reference},
        )
        if code.unlocks_whatsapp_onboarding and amount > 0 and code.plan.plan_level in {BusinessProfile.Plan.BUSINESS, BusinessProfile.Plan.PREMIUM}:
            from payments.models import Transaction

            activated_at = timezone.now().isoformat()
            Transaction.objects.create(
                utilisateur=user,
                type_tx="abonnement",
                methode="manual",
                montant=amount,
                devise="XAF",
                statut="succes",
                metadata={
                    "product_type": "provider_whatsapp_onboarding",
                    "provider_whatsapp_business_id": code.business_id,
                    "provider_whatsapp_plan_code": code.plan.code,
                    "provider_whatsapp_plan_level": code.plan.plan_level,
                    "provider_whatsapp_duration_days": code.plan.duration_days,
                    "provider_whatsapp_boost_days": code.plan.included_boost_days,
                    "provider_whatsapp_ai_credits": code.plan.included_ai_credits,
                    "provider_whatsapp_amount_xaf": amount,
                    "provider_whatsapp_activation_code_id": code.pk,
                    "provider_manual_method": code.payment_method,
                    "provider_whatsapp_manual_approved_at": activated_at,
                    "provider_whatsapp_activated_at": activated_at,
                },
            )
        code.is_used = True
        code.used_at = timezone.now()
        code.used_by = user
        code.save(update_fields=["is_used", "used_at", "used_by"])
        self.is_used = code.is_used
        self.used_at = code.used_at
        self.used_by = code.used_by


class ManualProviderPaymentReference(models.Model):
    business = models.ForeignKey(BusinessProfile, on_delete=models.CASCADE)
    reference = models.CharField(max_length=120)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["business", "reference"], name="business_unique_manual_payment_ref")]


class BusinessKeyAccount(models.Model):
    """Statut commercial d'un partenaire E-Shelle Business Key."""

    class Tier(models.TextChoices):
        FREE = "free", "Gratuit"
        KEY = "key", "Business Key"
        PRO = "pro", "Ambassadeur Pro"

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="business_key_account")
    tier = models.CharField(max_length=20, choices=Tier.choices, default=Tier.FREE, db_index=True)
    activated_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Compte Business Key"
        verbose_name_plural = "Comptes Business Key"

    def __str__(self):
        return f"{self.user} - {self.get_tier_display()}"

    @property
    def is_paid(self):
        return self.tier in {self.Tier.KEY, self.Tier.PRO}

    @property
    def is_active_paid(self):
        return self.is_paid and (not self.expires_at or self.expires_at > timezone.now())

    def activate(self, tier, days=30):
        self.tier = tier
        self.activated_at = timezone.now()
        base = self.expires_at if self.expires_at and self.expires_at > timezone.now() else timezone.now()
        self.expires_at = base + timedelta(days=days)
        self.save(update_fields=["tier", "activated_at", "expires_at", "updated_at"])


class BusinessKeyPaymentRequest(models.Model):
    """Demande de paiement manuel pour activer une Business Key."""

    class Status(models.TextChoices):
        PENDING = "pending", "En attente"
        CONFIRMED = "confirmed", "Confirme"
        CANCELED = "canceled", "Annule"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="business_key_payment_requests")
    tier = models.CharField(max_length=20, choices=BusinessKeyAccount.Tier.choices, db_index=True)
    amount_xaf = models.PositiveIntegerField(default=0)
    momo_number = models.CharField(max_length=40, blank=True)
    proof = models.FileField(upload_to="business_key/proofs/", blank=True, null=True)
    note = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    confirmed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Paiement Business Key"
        verbose_name_plural = "Paiements Business Key"

    def __str__(self):
        return f"{self.user} - {self.get_tier_display()} - {self.amount_xaf} FCFA"

    @db_transaction.atomic
    def confirm(self):
        from billing.affiliates import create_commission_for_transaction
        from billing.models import Transaction

        payment_request = type(self).objects.select_for_update().select_related("user").get(pk=self.pk)
        if payment_request.status == self.Status.CONFIRMED:
            return None
        if not BusinessProfile.user_has_business_key_entitlement(payment_request.user_id):
            raise ValueError(
                "Un abonnement Croissance — Business ou Premium actif est requis pour activer la Business Key."
            )
        account, _ = BusinessKeyAccount.objects.get_or_create(user=payment_request.user)
        account = BusinessKeyAccount.objects.select_for_update().get(pk=account.pk)
        account.activate(payment_request.tier, days=30)
        tx = Transaction.objects.create(
            user=payment_request.user,
            amount=payment_request.amount_xaf,
            currency="XAF",
            type="CREDIT",
            status="COMPLETED",
            payment_method="OTHER",
            description="Activation E-Shelle Business Key",
            metadata={
                "business_key_tier": payment_request.tier,
                "commission_base": str(payment_request.amount_xaf),
                "product_type": "business_key_subscription",
                "payment_request_id": payment_request.pk,
            },
        )
        create_commission_for_transaction(tx)
        payment_request.status = self.Status.CONFIRMED
        payment_request.confirmed_at = timezone.now()
        payment_request.save(update_fields=["status", "confirmed_at"])
        self.status = payment_request.status
        self.confirmed_at = payment_request.confirmed_at
        return account


class AppCommission(models.Model):
    """Catalogue des apps E-Shelle vendables par les partenaires."""

    class AppName(models.TextChoices):
        MARKETPLACE = "marketplace", "Marketplace"
        LOVE = "love", "E-Shelle Love"
        FORMATIONS = "formations", "Formations"
        NJANGI = "njangi", "Njangi Tontine"
        AGRO = "agro", "Agro B2B/B2C"
        PHARMA = "pharma", "Pharma"
        TRANSPORT = "transport", "Transport"
        TCHASLUCPAY = "tchaslucpay", "Tchaslucpay"
        PRESSING = "pressing", "Pressing"
        RESTO = "resto", "Resto"
        IMMOBILIER = "immobilier", "Immobilier"
        AUTO = "auto", "Auto"
        GAZ = "gaz", "Gaz & Livraison"
        JOBS = "jobs", "Jobs"
        ADGEN = "adgen", "AdGen"
        EDU = "edu", "EduCam Pro"
        SANTE = "sante", "Sante"
        SIMPLO = "simplo", "Simplo"
        MARKET = "market", "Market general"
        SERVICES_WEB = "services_web", "Services Web"

    app_name = models.CharField(max_length=50, choices=AppName.choices, unique=True)
    label = models.CharField(max_length=100)
    description = models.TextField(blank=True)
    commission_rate = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=10.00,
        help_text="% commission sur vente",
    )
    commission_fixe = models.DecimalField(
        max_digits=10,
        decimal_places=0,
        default=0,
        help_text="Commission fixe en FCFA",
    )
    is_recurring = models.BooleanField(default=False, help_text="Commission mensuelle recurrente")
    is_active = models.BooleanField(default=True)
    script_vente = models.TextField(blank=True, help_text="Script WhatsApp pour vendre cette app")
    priority = models.IntegerField(default=0, help_text="Ordre d'affichage (0=premier)")
    icon = models.CharField(max_length=50, blank=True, help_text="Icone ou emoji simple")

    class Meta:
        ordering = ["priority", "app_name"]
        verbose_name = "Commission par App"
        verbose_name_plural = "Commissions par App"

    def __str__(self):
        return f"{self.label} - {self.commission_rate}%"


class PartnerLevel(models.Model):
    """Niveau commercial Business Key et apps debloquees."""

    class Level(models.TextChoices):
        GRATUIT = "gratuit", "Gratuit"
        BUSINESS_KEY = "business_key", "Business Key"
        AMBASSADEUR = "ambassadeur", "Ambassadeur Pro"
        MULTI_APP = "multi_app", "Multi-App Master"

    level = models.CharField(max_length=30, choices=Level.choices, unique=True)
    label = models.CharField(max_length=100)
    prix_fcfa = models.IntegerField(default=0)
    description = models.TextField(blank=True)
    apps_accessibles = models.ManyToManyField(
        AppCommission,
        blank=True,
        help_text="Apps dont le partenaire peut vendre et toucher commission",
    )
    bonus_description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        verbose_name = "Niveau Partenaire"
        verbose_name_plural = "Niveaux Partenaires"

    def __str__(self):
        return f"{self.label} - {self.prix_fcfa} FCFA"


class PartnerCRMLead(models.Model):
    """Prospect suivi par un partenaire Business Key."""

    class Status(models.TextChoices):
        NEW = "new", "Nouveau"
        CONTACTED = "contacted", "Contacte"
        INTERESTED = "interested", "Interesse"
        FOLLOW_UP = "follow_up", "A relancer"
        CONVERTED = "converted", "Converti"
        REFUSED = "refused", "Refuse"

    class Sector(models.TextChoices):
        RESTAURANT = "restaurant", "Restaurant"
        PRESSING = "pressing", "Pressing"
        GAZ = "gaz", "Gaz"
        IMMOBILIER = "immobilier", "Immobilier"
        AUTO = "auto", "Auto"
        AGRO = "agro", "Agro"
        MARKET = "market", "Market"
        SANTE = "sante", "Sante"
        SERVICES = "services", "Services"
        OTHER = "other", "Autre"

    partner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="business_key_crm_leads")
    business_name = models.CharField(max_length=180)
    contact_name = models.CharField(max_length=120, blank=True)
    phone = models.CharField(max_length=40, blank=True)
    whatsapp = models.CharField(max_length=40, blank=True)
    city = models.CharField(max_length=100, blank=True)
    district = models.CharField(max_length=120, blank=True)
    sector = models.CharField(max_length=30, choices=Sector.choices, default=Sector.OTHER, db_index=True)
    status = models.CharField(max_length=30, choices=Status.choices, default=Status.NEW, db_index=True)
    potential_xaf = models.PositiveIntegerField(default=15000)
    next_follow_up_at = models.DateField(null=True, blank=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["status", "next_follow_up_at", "-updated_at"]
        indexes = [
            models.Index(fields=["partner", "status"]),
            models.Index(fields=["partner", "sector"]),
        ]
        verbose_name = "Prospect CRM partenaire"
        verbose_name_plural = "Prospects CRM partenaires"

    def __str__(self):
        return f"{self.business_name} - {self.get_status_display()}"

    @property
    def preferred_phone(self):
        return self.whatsapp or self.phone

    def whatsapp_url(self, text=""):
        number = (self.preferred_phone or "").replace("+", "").replace(" ", "").replace("-", "")
        if not number:
            return ""
        if not number.startswith("237"):
            number = f"237{number}"
        return f"https://wa.me/{number}?text={urllib.parse.quote(text)}"


class ClientAIKit(models.Model):
    """Kit de livraison IA réutilisable pour personnaliser E-Shelle à un client."""

    class Status(models.TextChoices):
        DRAFT = "draft", "Brouillon"
        READY = "ready", "Prêt à vendre"
        DELIVERED = "delivered", "Livré"
        ARCHIVED = "archived", "Archivé"

    business = models.OneToOneField(
        BusinessProfile,
        on_delete=models.CASCADE,
        related_name="ai_delivery_kit",
    )
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT, db_index=True)
    client_brief = models.JSONField(default=dict, blank=True)
    recommended_agents = models.JSONField(default=list, blank=True)
    chatbot_prompt = models.TextField(blank=True)
    website_plan = models.JSONField(default=dict, blank=True)
    content_pack = models.JSONField(default=dict, blank=True)
    whatsapp_scripts = models.JSONField(default=list, blank=True)
    seo_plan = models.JSONField(default=dict, blank=True)
    video_plan = models.JSONField(default=dict, blank=True)
    automation_plan = models.JSONField(default=list, blank=True)
    qa_checklist = models.JSONField(default=list, blank=True)
    content_en = models.JSONField(default=dict, blank=True, verbose_name="English content")
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="created_client_ai_kits",
    )
    generated_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]
        verbose_name = "Kit client IA"
        verbose_name_plural = "Kits clients IA"

    def __str__(self):
        return f"Kit IA - {self.business.name}"


class UnmetSearchRequest(models.Model):
    """Demande client creee quand E-Shelle ne trouve pas de resultat satisfaisant."""

    class Status(models.TextChoices):
        NEW = "new", "Nouvelle"
        VIEWED = "viewed", "Vue"
        NOTIFIED = "notified", "Prestataires notifies"
        IN_PROGRESS = "in_progress", "En traitement"
        CONTACTED = "contacted", "Client contacte"
        PROVIDER_FOUND = "provider_found", "Prestataire trouve"
        SOLD = "sold", "Vendu"
        LOST = "lost", "Perdu"
        SATISFIED = "satisfied", "Satisfaite"
        EXPIRED = "expired", "Expiree"
        CANCELED = "canceled", "Annulee"

    query = models.CharField(max_length=260)
    module = models.CharField(max_length=30, choices=BusinessProfile.Module.choices, default=BusinessProfile.Module.GENERAL, db_index=True)
    city = models.CharField(max_length=100, blank=True, db_index=True)
    district = models.CharField(max_length=120, blank=True)
    customer_name = models.CharField(max_length=120, blank=True)
    whatsapp = models.CharField(max_length=40, blank=True)
    email = models.EmailField(blank=True)
    notes = models.TextField(blank=True)
    consent_share_contact = models.BooleanField(default=False)
    consent_promotions = models.BooleanField(default=False)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.NEW, db_index=True)
    source = models.CharField(max_length=40, default="search")
    notified_count = models.PositiveIntegerField(default=0)
    assigned_partner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="assigned_unmet_search_requests",
    )
    ai_category = models.CharField(max_length=80, blank=True)
    ai_priority = models.CharField(max_length=20, default="normal", db_index=True)
    lead_score = models.PositiveIntegerField(default=50, db_index=True)
    estimated_value_xaf = models.PositiveIntegerField(default=0)
    conversion_note = models.TextField(blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="unmet_search_requests",
    )
    expires_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["module", "city", "status"]),
            models.Index(fields=["created_at", "status"]),
        ]
        verbose_name = "Demande non satisfaite"
        verbose_name_plural = "Demandes non satisfaites"

    def __str__(self):
        return f"{self.query} - {self.get_module_display()} - {self.city or 'zone non precisee'}"

    @property
    def preferred_contact(self):
        return self.whatsapp or self.email

    @property
    def clean_whatsapp_number(self):
        number = (self.whatsapp or "").replace("+", "").replace(" ", "").replace("-", "")
        if number and not number.startswith("237"):
            number = f"237{number}"
        return number


class UnmetSearchResponse(models.Model):
    """Action d'un prestataire sur une demande client non satisfaite."""

    class Status(models.TextChoices):
        CONTACTED = "contacted", "Client contacte"
        NOT_AVAILABLE = "not_available", "Non disponible"
        SATISFIED = "satisfied", "Client satisfait"

    request = models.ForeignKey(UnmetSearchRequest, on_delete=models.CASCADE, related_name="responses")
    business = models.ForeignKey(BusinessProfile, on_delete=models.CASCADE, related_name="unmet_search_responses")
    responded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="unmet_search_responses",
    )
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.CONTACTED)
    note = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["request", "business"], name="uniq_unmet_response_per_business"),
        ]
        verbose_name = "Reponse a une demande non satisfaite"
        verbose_name_plural = "Reponses aux demandes non satisfaites"

    def __str__(self):
        return f"{self.business.name} -> {self.request.query}"


class PresentationSlide(models.Model):
    """Slide pour le Slider Revolution de la page de présentation."""
    
    class MockupType(models.TextChoices):
        DESKTOP = "desktop", "Navigateur Desktop"
        LAPTOP = "laptop", "MacBook Laptop"
        MOBILE = "mobile", "Smartphone Mobile"
        GLASS = "glass", "Carte Glassmorphism"

    title = models.CharField(max_length=150, verbose_name="Nom du site / Titre")
    subtitle = models.CharField(max_length=250, blank=True, verbose_name="Sous-titre / Tagline")
    badge = models.CharField(max_length=50, blank=True, verbose_name="Badge / Catégorie")
    image = models.ImageField(upload_to="business/presentation-slides/", verbose_name="Capture / Maquette", blank=True, null=True)
    mockup_type = models.CharField(
        max_length=20, 
        choices=MockupType.choices, 
        default=MockupType.DESKTOP, 
        verbose_name="Type de Maquette"
    )
    cta_label = models.CharField(max_length=50, default="Visiter le site", verbose_name="Texte du bouton")
    cta_url = models.CharField(max_length=250, blank=True, verbose_name="URL du bouton")
    tech_stack = models.CharField(
        max_length=200, 
        blank=True, 
        verbose_name="Technologies (séparées par des virgules)", 
        help_text="Ex: Django, Postgres, TailwindCSS"
    )
    features = models.TextField(
        blank=True, 
        verbose_name="Fonctionnalités clés (une par ligne)", 
        help_text="Ex: Paiement Mobile Money\nAlertes temps réel"
    )
    bg_gradient = models.CharField(
        max_length=250, 
        blank=True, 
        default="linear-gradient(135deg, #0f172a, #1e293b)", 
        verbose_name="Gradient de fond CSS", 
        help_text="Style linear-gradient CSS complet."
    )
    text_color = models.CharField(max_length=30, default="#ffffff", verbose_name="Couleur du texte (Hex)")
    is_active = models.BooleanField(default=True, verbose_name="Actif")
    order = models.PositiveIntegerField(default=0, verbose_name="Ordre d'affichage")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["order", "-created_at"]
        verbose_name = "Slide de Présentation (Maquette)"
        verbose_name_plural = "Slides de Présentation (Maquettes)"

    def __str__(self):
        return self.title

    @property
    def tech_tags(self):
        """Retourne la liste des technologies."""
        if not self.tech_stack:
            return []
        return [tag.strip() for tag in self.tech_stack.split(",") if tag.strip()]

    @property
    def features_list(self):
        """Retourne la liste des fonctionnalités (séparées par des sauts de ligne)."""
        if not self.features:
            return []
        return [f.strip() for f in self.features.split("\n") if f.strip()]


class AppPromotionSlide(models.Model):
    """Slide pour uploader les affiches Canva de promotion des applications d'E-Shelle."""

    title = models.CharField(max_length=150, verbose_name="Titre descriptif (admin)")
    title_en = models.CharField(max_length=150, blank=True, verbose_name="Title (English)")
    image = models.ImageField(upload_to="business/promo-slides/", verbose_name="Affiche Canva")
    cta_url = models.CharField(max_length=250, blank=True, verbose_name="Lien de l'application (optionnel)")
    cta_label = models.CharField(max_length=100, blank=True, default="Accéder à l'application", verbose_name="Texte du bouton sous l'affiche (optionnel)")
    cta_label_en = models.CharField(max_length=100, blank=True, verbose_name="Button label (English)")
    is_active = models.BooleanField(default=True, verbose_name="Actif")
    order = models.PositiveIntegerField(default=0, verbose_name="Ordre d'affichage")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["order", "-created_at"]
        verbose_name = "Slide de promotion E-Shelle"
        verbose_name_plural = "Slides de promotion E-Shelle"

    def __str__(self):
        return self.title

    @property
    def display_title(self):
        return (self.title_en or self.title) if get_language() == "en" else self.title

    @property
    def display_cta_label(self):
        return (self.cta_label_en or self.cta_label) if get_language() == "en" else self.cta_label


class PartnerLogo(models.Model):
    """Partenaire à afficher dans le défilement de la page d'accueil."""

    name = models.CharField(max_length=100, verbose_name="Nom du partenaire")
    logo = models.ImageField(upload_to="business/partners/", verbose_name="Logo du partenaire")
    website_url = models.URLField(max_length=250, blank=True, verbose_name="Lien du site (optionnel)")
    is_active = models.BooleanField(default=True, verbose_name="Actif")
    order = models.PositiveIntegerField(default=0, verbose_name="Ordre d'affichage")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["order", "-created_at"]
        verbose_name = "Partenaire E-Shelle"
        verbose_name_plural = "Partenaires E-Shelle"

    def __str__(self):
        return self.name


class FacebookShareLog(models.Model):
    """Journal des partages automatiques des offres Premium sur la Page Facebook E-Shelle."""

    business = models.ForeignKey(
        BusinessProfile,
        on_delete=models.CASCADE,
        related_name="facebook_share_logs",
        verbose_name="Profil Business",
    )
    post_id = models.CharField(max_length=100, blank=True, verbose_name="ID du post Facebook")
    shared_at = models.DateTimeField(auto_now_add=True, verbose_name="Date de partage")
    status = models.CharField(max_length=20, default="success", verbose_name="Statut")  # success / failed
    message = models.TextField(blank=True, verbose_name="Message / Détails")

    class Meta:
        ordering = ["-shared_at"]
        verbose_name = "Log Partage Facebook"
        verbose_name_plural = "Logs Partages Facebook"

    def __str__(self):
        return f"Partage FB #{self.id} — {self.business.name} ({self.status})"


from .hospitality_models import HospitalityProfile, StayCalendarBlock, StayDeposit, StayRequest, StayUnit  # noqa: E402,F401


class ChariowLicense(models.Model):
    fingerprint = models.CharField(max_length=64, unique=True, editable=False)
    suffix = models.CharField(max_length=8)
    batch = models.UUIDField(db_index=True)
    plan = models.ForeignKey(ProviderPlan, on_delete=models.PROTECT)
    level = models.CharField(max_length=24)
    days = models.PositiveIntegerField()
    credits = models.PositiveIntegerField()
    boost = models.PositiveIntegerField()
    price = models.PositiveIntegerField()
    issuer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    revoked = models.BooleanField(default=False)
    business = models.ForeignKey(BusinessProfile, null=True, on_delete=models.SET_NULL)
    redeemed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    redeemed_at = models.DateTimeField(null=True, db_index=True)
    valid_until = models.DateTimeField(null=True)
    sale_reference = models.CharField(max_length=100, unique=True, null=True, blank=True)
    checked_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    checked_at = models.DateTimeField(null=True)

    class Meta:
        verbose_name = "Licence Chariow"
        verbose_name_plural = "Licences Chariow"
        ordering = ("-pk",)

    def __str__(self):
        return f"{self.plan.name} · …{self.suffix}"
