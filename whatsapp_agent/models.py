from django.conf import settings
from django.utils.translation import gettext_lazy as _
from django.db import models


class ContactWhatsApp(models.Model):
    """Contact WhatsApp importe avec autorisation explicite."""

    SOURCE_CSV = "csv"
    SOURCE_EXCEL = "excel"
    SOURCE_MANUEL = "manuel"
    SOURCE_API = "api"

    SOURCES = [
        (SOURCE_CSV, "CSV"),
        (SOURCE_EXCEL, "Excel"),
        (SOURCE_MANUEL, "Manuel"),
        (SOURCE_API, "API"),
    ]

    nom = models.CharField(max_length=180, blank=True)
    numero = models.CharField(max_length=30, unique=True, db_index=True)
    ville = models.CharField(max_length=120, blank=True)
    groupe = models.CharField(max_length=180, blank=True)
    source = models.CharField(max_length=20, choices=SOURCES, default=SOURCE_API)
    consentement_confirme = models.BooleanField(default=False)
    consentement_source = models.CharField(max_length=80, blank=True)
    consentement_le = models.DateTimeField(null=True, blank=True)
    consent_service = models.BooleanField(default=False, null=True, blank=True)
    consent_marketing = models.BooleanField(default=False, null=True, blank=True)
    consent_date = models.DateTimeField(null=True, blank=True)
    consent_source = models.CharField(max_length=255, null=True, blank=True)
    consent_entity = models.ForeignKey(
        "business.BusinessProfile",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="whatsapp_consents",
    )
    call_permission_status = models.CharField(max_length=20, default="no_permission")
    call_permission_expires_at = models.DateTimeField(null=True, blank=True)
    desinscrit = models.BooleanField(default=False)
    desinscrit_le = models.DateTimeField(null=True, blank=True)
    note = models.TextField(blank=True)
    importe_par = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    cree_le = models.DateTimeField(auto_now_add=True)
    mis_a_jour_le = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-cree_le"]
        verbose_name = "Contact WhatsApp autorise"
        verbose_name_plural = "Contacts WhatsApp autorises"

    def __str__(self):
        return self.nom or self.numero


class Campagne(models.Model):
    """Campagne d'envoi WhatsApp vers les utilisateurs E-Shelle."""

    CONSENT_MARKETING = "marketing"
    CONSENT_SERVICE = "service"
    CONSENT_TYPES = [
        (CONSENT_MARKETING, "Marketing"),
        (CONSENT_SERVICE, "Service"),
    ]

    STATUT_BROUILLON = "brouillon"
    STATUT_VALIDEE = "validee"
    STATUT_EN_COURS = "en_cours"
    STATUT_TERMINEE = "terminee"
    STATUT_ANNULEE = "annulee"

    STATUTS = [
        (STATUT_BROUILLON, _("Brouillon")),
        (STATUT_VALIDEE, _("Validee")),
        (STATUT_EN_COURS, _("En cours")),
        (STATUT_TERMINEE, _("Terminee")),
        (STATUT_ANNULEE, _("Annulee")),
    ]

    nom = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    business = models.ForeignKey(
        "business.BusinessProfile",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="whatsapp_campaigns",
    )
    message_template = models.TextField(
        help_text=_("Message a envoyer. Utilise {{prenom}} pour personnaliser.")
    )
    consent_type = models.CharField(
        max_length=16,
        choices=CONSENT_TYPES,
        default=CONSENT_MARKETING,
        verbose_name=_("Type de consentement requis"),
    )
    audience_interest = models.CharField(max_length=180, blank=True)
    price_charged = models.IntegerField(default=10000)
    template_meta_name = models.CharField(max_length=512, blank=True)
    template_meta_language = models.CharField(max_length=20, blank=True)
    template_meta_params = models.JSONField(default=list, blank=True)
    template_meta_preview = models.TextField(blank=True)
    statut = models.CharField(max_length=20, choices=STATUTS, default=STATUT_BROUILLON)

    filtre_role = models.CharField(max_length=50, blank=True, help_text="ex: vendeur, acheteur, tous")
    filtre_ville = models.CharField(max_length=100, blank=True)
    filtre_date_inscription_depuis = models.DateField(null=True, blank=True)
    destinataires_contacts = models.ManyToManyField(
        ContactWhatsApp,
        blank=True,
        related_name="campagnes_whatsapp",
        help_text="Contacts WhatsApp selectionnes manuellement pour cette campagne.",
    )

    total_destinataires = models.IntegerField(default=0)
    total_envoyes = models.IntegerField(default=0)
    total_livres = models.IntegerField(default=0)
    total_lus = models.IntegerField(default=0)
    total_echecs = models.IntegerField(default=0)
    clicked_count = models.IntegerField(default=0)

    cree_par = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    cree_le = models.DateTimeField(auto_now_add=True)
    lance_le = models.DateTimeField(null=True, blank=True)
    termine_le = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-cree_le"]
        verbose_name = "Campagne WhatsApp"
        verbose_name_plural = "Campagnes WhatsApp"

    def __str__(self):
        return self.nom

    @property
    def taux_progression(self):
        if not self.total_destinataires:
            return 0
        return round((self.total_envoyes + self.total_echecs) * 100 / self.total_destinataires)


class CampaignLinkClick(models.Model):
    campaign = models.ForeignKey(Campagne, on_delete=models.CASCADE, related_name="link_clicks")
    contact = models.ForeignKey(
        "whatsapp_commerce.BusinessWhatsAppContact",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="campaign_link_clicks",
    )
    short_code = models.CharField(unique=True, max_length=20)
    clicked_at = models.DateTimeField(auto_now_add=True)
    ip = models.GenericIPAddressField(null=True, blank=True)

    class Meta:
        ordering = ["-clicked_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["campaign", "contact"],
                name="wa_campaign_contact_link_uniq",
            )
        ]


class WhatsAppTestSend(models.Model):
    """Delivery receipts for individual tests, excluded from campaign recipients."""

    campagne = models.ForeignKey(Campagne, on_delete=models.CASCADE, related_name="tests_envoi")
    numero = models.CharField(max_length=20)
    statut = models.CharField(max_length=20, default="en_attente")
    whatsapp_message_id = models.CharField(max_length=200, blank=True, db_index=True)
    erreur = models.TextField(blank=True)
    cree_le = models.DateTimeField(auto_now_add=True)
    mis_a_jour_le = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-cree_le"]


class WhatsAppWebhookHealth(models.Model):
    """Persists only the timestamp of the latest verified WhatsApp webhook."""

    key = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    last_received_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Etat de reception du webhook WhatsApp"


class MessageEnvoi(models.Model):
    """Message personnalise envoye dans une campagne."""

    STATUT_EN_ATTENTE = "en_attente"
    STATUT_ENVOYE = "envoye"
    STATUT_LIVRE = "livre"
    STATUT_LU = "lu"
    STATUT_ECHEC = "echec"

    STATUTS = [
        (STATUT_EN_ATTENTE, _("En attente")),
        (STATUT_ENVOYE, _("Envoye")),
        (STATUT_LIVRE, _("Livre")),
        (STATUT_LU, _("Lu")),
        (STATUT_ECHEC, _("Echec")),
    ]

    campagne = models.ForeignKey(Campagne, on_delete=models.CASCADE, related_name="messages")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.CASCADE)
    commercial_prospect = models.ForeignKey(
        "commercial_agent.ProspectBusiness",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="messages_whatsapp",
    )
    business_contact = models.ForeignKey(
        "whatsapp_commerce.BusinessWhatsAppContact",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="campaign_messages",
    )
    destinataire_nom = models.CharField(max_length=180, blank=True)
    numero_whatsapp = models.CharField(max_length=20)
    message_final = models.TextField()
    statut = models.CharField(max_length=20, choices=STATUTS, default=STATUT_EN_ATTENTE)
    whatsapp_message_id = models.CharField(max_length=100, blank=True, db_index=True)
    erreur = models.TextField(blank=True)
    envoye_le = models.DateTimeField(null=True, blank=True)
    mis_a_jour_le = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-mis_a_jour_le"]
        verbose_name = "Message WhatsApp envoye"
        verbose_name_plural = "Messages WhatsApp envoyes"

    def __str__(self):
        return f"{self.numero_whatsapp} - {self.get_statut_display()}"

    @property
    def destinataire_label(self):
        if self.user_id:
            return self.user.get_full_name() or self.user.username
        if self.destinataire_nom:
            return self.destinataire_nom
        if self.commercial_prospect_id:
            return self.commercial_prospect.nom
        return self.numero_whatsapp

class OutreachLog(models.Model):
    """Historique transversal des contacts marketing par email ou WhatsApp."""

    CANAL_WHATSAPP = "whatsapp"
    CANAL_EMAIL = "email"
    CANAUX = [(CANAL_WHATSAPP, "WhatsApp"), (CANAL_EMAIL, "Email")]

    canal = models.CharField(max_length=20, choices=CANAUX)
    identifiant = models.CharField(max_length=320, db_index=True)
    campagne = models.ForeignKey(Campagne, null=True, blank=True, on_delete=models.SET_NULL, related_name="outreach_logs")
    message_envoi = models.OneToOneField(MessageEnvoi, null=True, blank=True, on_delete=models.SET_NULL, related_name="outreach_log")
    statut = models.CharField(max_length=30, default="envoye")
    sujet = models.CharField(max_length=255, blank=True)
    envoye_le = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-envoye_le"]
        indexes = [models.Index(fields=["canal", "identifiant", "envoye_le"])]

    def __str__(self):
        return f"{self.canal}: {self.identifiant}"


class TemplateWhatsApp(models.Model):
    """Templates approuves Meta (HSM)."""

    nom = models.CharField(max_length=100)
    langue = models.CharField(max_length=10, default="fr")
    contenu_preview = models.TextField()
    actif = models.BooleanField(default=True)
    cree_le = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["nom", "langue"]
        verbose_name = "Template WhatsApp"
        verbose_name_plural = "Templates WhatsApp"

    def __str__(self):
        return f"{self.nom} ({self.langue})"


class ConversationWhatsApp(models.Model):
    """Fil de discussion bidirectionnel avec un prospect/client WhatsApp."""

    STATUT_NOUVEAU = "nouveau"
    STATUT_EN_COURS = "en_cours"
    STATUT_INTERESSE = "interesse"
    STATUT_QUALIFIE = "qualifie"
    STATUT_CONVERTI = "converti"
    STATUT_FERME = "ferme"

    STATUTS = [
        (STATUT_NOUVEAU, "Nouveau"),
        (STATUT_EN_COURS, _("En cours")),
        (STATUT_INTERESSE, "🔥 Intéressé"),
        (STATUT_QUALIFIE, "⭐ Qualifié"),
        (STATUT_CONVERTI, "✅ Converti / Vendu"),
        (STATUT_FERME, "Archivé / Fermé"),
    ]

    PRIORITE_NORMALE = "normale"
    PRIORITE_HAUTE = "haute"
    PRIORITE_URGENTE = "urgente"

    PRIORITES = [
        (PRIORITE_NORMALE, "Normale"),
        (PRIORITE_HAUTE, "Haute"),
        (PRIORITE_URGENTE, "Urgente"),
    ]

    contact = models.ForeignKey(
        ContactWhatsApp,
        on_delete=models.CASCADE,
        related_name="conversations",
    )
    statut = models.CharField(max_length=20, choices=STATUTS, default=STATUT_NOUVEAU, db_index=True)
    priorite = models.CharField(max_length=20, choices=PRIORITES, default=PRIORITE_NORMALE, db_index=True)
    dernier_message_apercu = models.TextField(blank=True)
    dernier_message_le = models.DateTimeField(null=True, blank=True, db_index=True)
    non_lus_count = models.PositiveIntegerField(default=0)

    commercial_prospect = models.ForeignKey(
        "commercial_agent.ProspectBusiness",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="conversations_whatsapp",
    )
    assigne_a = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="conversations_whatsapp_assignees",
    )
    derniere_campagne = models.ForeignKey(
        Campagne,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="conversations_initiees",
    )
    notes = models.TextField(blank=True)
    cree_le = models.DateTimeField(auto_now_add=True)
    mis_a_jour_le = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-dernier_message_le", "-mis_a_jour_le"]
        verbose_name = "Conversation WhatsApp"
        verbose_name_plural = "Conversations WhatsApp"

    def __str__(self):
        return f"Chat avec {self.contact}"

    @property
    def a_des_non_lus(self):
        return self.non_lus_count > 0


class MessageWhatsApp(models.Model):
    """Message individuel echange dans une conversation WhatsApp (entrant ou sortant)."""

    DIRECTION_ENTRANT = "entrant"
    DIRECTION_SORTANT = "sortant"

    DIRECTIONS = [
        (DIRECTION_ENTRANT, "Entrant (Prospect)"),
        (DIRECTION_SORTANT, "Sortant (E-Shelle)"),
    ]

    STATUT_EN_ATTENTE = "en_attente"
    STATUT_ENVOYE = "envoye"
    STATUT_LIVRE = "livre"
    STATUT_LU = "lu"
    STATUT_RECU = "recu"
    STATUT_SIMULATION = "simulation"
    STATUT_ECHEC = "echec"

    STATUTS = [
        (STATUT_EN_ATTENTE, _("En attente")),
        (STATUT_ENVOYE, _("Envoye")),
        (STATUT_LIVRE, _("Livre")),
        (STATUT_LU, _("Lu")),
        (STATUT_RECU, "Recu"),
        (STATUT_SIMULATION, "Simulation"),
        (STATUT_ECHEC, _("Echec")),
    ]

    conversation = models.ForeignKey(
        ConversationWhatsApp,
        on_delete=models.CASCADE,
        related_name="messages",
    )
    direction = models.CharField(max_length=10, choices=DIRECTIONS, default=DIRECTION_ENTRANT, db_index=True)
    texte = models.TextField(blank=True)
    whatsapp_msg_id = models.CharField(max_length=120, blank=True, db_index=True)
    statut = models.CharField(max_length=20, choices=STATUTS, default=STATUT_RECU)

    media_type = models.CharField(max_length=30, blank=True)
    media_url = models.TextField(blank=True)
    media_id = models.CharField(max_length=200, blank=True)
    media_filename = models.CharField(max_length=255, blank=True)
    media_mime_type = models.CharField(max_length=150, blank=True)
    media_size = models.PositiveBigIntegerField(default=0)
    erreur = models.TextField(blank=True)
    meta_timestamp = models.DateTimeField(null=True, blank=True)

    envoye_par = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="messages_whatsapp_envoyes",
    )
    campagne = models.ForeignKey(
        Campagne,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="messages_inbox",
    )
    cree_le = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["cree_le"]
        verbose_name = "Message WhatsApp (Chat)"
        verbose_name_plural = "Messages WhatsApp (Chats)"

    def __str__(self):
        dir_label = "<-" if self.direction == self.DIRECTION_ENTRANT else "->"
        return f"{dir_label} {self.conversation.contact.numero}: {self.texte[:40]}"

    @property
    def is_image(self):
        return self.media_type in ("image", "sticker")

    @property
    def is_document(self):
        return self.media_type == "document"

    @property
    def is_audio(self):
        return self.media_type == "audio"

    @property
    def is_video(self):
        return self.media_type == "video"

    @property
    def has_media(self):
        return self.media_type in ('image', 'document', 'audio', 'video', 'sticker') or bool(self.media_url)

    @property
    def media_download_url(self):
        if not self.has_media:
            return ""
        from django.urls import reverse
        try:
            return reverse("whatsapp_agent:wa_media", args=[self.pk])
        except Exception:
            return self.media_url or ""

    @property
    def display_filename(self):
        if self.media_filename:
            return self.media_filename
        if self.is_document:
            txt = (self.texte or "").strip()
            if txt and "." in txt and not txt.startswith("["):
                return txt
            if self.media_url:
                import os
                base = os.path.basename(self.media_url.split("?")[0])
                if "." in base and not base.isdigit():
                    if "_" in base:
                        parts = base.split("_", 1)
                        if parts[0].isdigit():
                            return parts[1]
                    return base
            return "Document"
        return ""


class WhatsAppCall(models.Model):
    DIRECTION_INBOUND = "inbound"
    DIRECTION_OUTBOUND = "outbound"
    DIRECTIONS = [(DIRECTION_INBOUND, "Entrant"), (DIRECTION_OUTBOUND, "Sortant")]

    STATUS_PENDING = "pending"
    STATUS_RINGING = "ringing"
    STATUS_CONNECTING = "connecting"
    STATUS_ACTIVE = "active"
    STATUS_REJECTED = "rejected"
    STATUS_ENDED = "ended"
    STATUS_FAILED = "failed"
    STATUSES = [
        (STATUS_PENDING, _("En attente")),
        (STATUS_RINGING, "Sonnerie"),
        (STATUS_CONNECTING, "Connexion"),
        (STATUS_ACTIVE, _("En cours")),
        (STATUS_REJECTED, "Refuse"),
        (STATUS_ENDED, "Termine"),
        (STATUS_FAILED, _("Echec")),
    ]

    conversation = models.ForeignKey(ConversationWhatsApp, on_delete=models.CASCADE, related_name="calls")
    contact = models.ForeignKey(ContactWhatsApp, on_delete=models.CASCADE, related_name="calls")
    initiated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="whatsapp_calls",
    )
    meta_call_id = models.CharField(max_length=255, unique=True, null=True, blank=True)
    direction = models.CharField(max_length=10, choices=DIRECTIONS)
    status = models.CharField(max_length=20, choices=STATUSES, default=STATUS_PENDING, db_index=True)
    sdp_offer = models.TextField(blank=True)
    sdp_answer = models.TextField(blank=True)
    error = models.TextField(blank=True)
    duration_seconds = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["status", "created_at"])]

    def __str__(self):
        return f"{self.direction} call with {self.contact.numero} ({self.status})"
