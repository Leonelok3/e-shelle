from celery import shared_task
from django.db.models import Count, Q
from django.utils import timezone

from .models import Campagne, ContactWhatsApp, MessageEnvoi
from .sender import verify_official_sender
from .services import WhatsAppService
from .meta_templates import message_parameters
from whatsapp_commerce.campaigns import send_business_campaign_message
from whatsapp_commerce.onboarding import MetaOnboardingError


def recalculer_stats_campagne(campagne: Campagne):
    """Met a jour les compteurs a partir des messages reels."""

    stats = campagne.messages.aggregate(
        total=Count("id"),
        envoyes=Count("id", filter=Q(statut__in=["envoye", "livre", "lu"])),
        livres=Count("id", filter=Q(statut__in=["livre", "lu"])),
        lus=Count("id", filter=Q(statut="lu")),
        echecs=Count("id", filter=Q(statut="echec")),
    )
    campagne.total_destinataires = stats["total"] or 0
    campagne.total_envoyes = stats["envoyes"] or 0
    campagne.total_livres = stats["livres"] or 0
    campagne.total_lus = stats["lus"] or 0
    campagne.total_echecs = stats["echecs"] or 0
    campagne.save(
        update_fields=[
            "total_destinataires",
            "total_envoyes",
            "total_livres",
            "total_lus",
            "total_echecs",
        ]
    )


def _global_campaign_block_reason(msg):
    campaign = msg.campagne
    contacts = ContactWhatsApp.objects.filter(numero=msg.numero_whatsapp)
    if contacts.filter(desinscrit=True).exists() or (msg.user_id and msg.user.whatsapp_marketing_opted_out):
        return "Destinataire désinscrit avant l’envoi."
    if campaign.filtre_role == "selection_contacts" or campaign.destinataires_contacts.exists():
        consent_field = "consent_service" if campaign.consent_type == Campagne.CONSENT_SERVICE else "consent_marketing"
        if not contacts.filter(**{consent_field: True}).exists():
            return "Consentement absent ou retiré avant l’envoi."
    elif WhatsAppService.deja_contacte(msg.numero_whatsapp):
        return "Destinataire deja contacte par une campagne precedente."
    try:
        verify_official_sender()
    except ValueError as exc:
        return str(exc)
    return ""


def _traiter_message_direct(msg: MessageEnvoi):
    """Traite un message sans Celery, utile en local et en simulation."""

    if msg.campagne.business_id:
        try:
            result = send_business_campaign_message(msg)
        except MetaOnboardingError as exc:
            result = {"success": False, "message_id": "", "erreur": str(exc)}
        if result["success"]:
            msg.statut = MessageEnvoi.STATUT_ENVOYE
            msg.whatsapp_message_id = result["message_id"]
            msg.erreur = ""
            msg.envoye_le = timezone.now()
        else:
            msg.statut = MessageEnvoi.STATUT_ECHEC
            msg.erreur = result["erreur"]
        msg.save(
            update_fields=[
                "statut",
                "whatsapp_message_id",
                "erreur",
                "envoye_le",
                "mis_a_jour_le",
            ]
        )
        return

    block_reason = _global_campaign_block_reason(msg)
    if block_reason:
        msg.statut = MessageEnvoi.STATUT_ECHEC
        msg.erreur = block_reason
        msg.save(update_fields=["statut", "erreur", "mis_a_jour_le"])
        return

    prenom = (msg.destinataire_nom or "").strip().split()[0] if msg.destinataire_nom else ""
    if not prenom and msg.user and msg.user.first_name:
        prenom = msg.user.first_name.strip()
    params = [prenom or "Client"]

    result = WhatsAppService.envoyer_message(
        msg.numero_whatsapp,
        msg.message_final,
        template_name=msg.campagne.template_meta_name,
        template_language=msg.campagne.template_meta_language,
        template_params=message_parameters(msg.campagne, msg) if msg.campagne.template_meta_name else params,
    )
    if result["success"]:
        msg.statut = MessageEnvoi.STATUT_ENVOYE
        msg.whatsapp_message_id = result["message_id"]
        msg.erreur = ""
        msg.envoye_le = timezone.now()
        msg.save(update_fields=["statut", "whatsapp_message_id", "erreur", "envoye_le", "mis_a_jour_le"])
        if not msg.campagne.business_id:
            WhatsAppService.journaliser_envoi(msg.numero_whatsapp, msg)
    else:
        msg.statut = MessageEnvoi.STATUT_ECHEC
        msg.erreur = result["erreur"]
        msg.save(update_fields=["statut", "erreur", "mis_a_jour_le"])


def lancer_campagne_direct(campagne_id: int):
    """Lance une campagne sans broker Celery, pour les tests locaux."""

    campagne = Campagne.objects.get(id=campagne_id)
    if campagne.statut not in [Campagne.STATUT_VALIDEE, Campagne.STATUT_EN_COURS]:
        return

    campagne.statut = Campagne.STATUT_EN_COURS
    campagne.lance_le = timezone.now()
    campagne.save(update_fields=["statut", "lance_le"])

    messages = list(campagne.messages.filter(statut=MessageEnvoi.STATUT_EN_ATTENTE).order_by("id"))
    for msg in messages:
        _traiter_message_direct(msg)

    recalculer_stats_campagne(campagne)
    campagne.refresh_from_db()
    if not campagne.messages.filter(statut=MessageEnvoi.STATUT_EN_ATTENTE).exists():
        campagne.statut = Campagne.STATUT_TERMINEE
        campagne.termine_le = timezone.now()
        campagne.save(update_fields=["statut", "termine_le"])


@shared_task(bind=True, max_retries=2)
def envoyer_message_task(self, message_envoi_id: int):
    """Envoie un message; les campagnes Business restent en tentative unique."""

    msg = MessageEnvoi.objects.select_related("campagne", "business_contact").get(id=message_envoi_id)
    if msg.campagne.business_id and msg.statut != MessageEnvoi.STATUT_EN_ATTENTE:
        return
    block_reason = "" if msg.campagne.business_id else _global_campaign_block_reason(msg)

    prenom = (msg.destinataire_nom or "").strip().split()[0] if msg.destinataire_nom else ""
    if not prenom and msg.user and msg.user.first_name:
        prenom = msg.user.first_name.strip()
    params = [prenom or "Client"]

    if block_reason:
        result = {"success": False, "erreur": block_reason}
    elif msg.campagne.business_id:
        try:
            result = send_business_campaign_message(msg)
        except MetaOnboardingError as exc:
            result = {"success": False, "message_id": "", "erreur": str(exc)}
    else:
        result = WhatsAppService.envoyer_message(
            msg.numero_whatsapp,
            msg.message_final,
            template_name=msg.campagne.template_meta_name,
            template_language=msg.campagne.template_meta_language,
            template_params=message_parameters(msg.campagne, msg) if msg.campagne.template_meta_name else params,
        )

    if result["success"]:
        msg.statut = MessageEnvoi.STATUT_ENVOYE
        msg.whatsapp_message_id = result["message_id"]
        msg.erreur = ""
        msg.envoye_le = timezone.now()
        msg.save(update_fields=["statut", "whatsapp_message_id", "erreur", "envoye_le", "mis_a_jour_le"])
        if not msg.campagne.business_id:
            WhatsAppService.journaliser_envoi(msg.numero_whatsapp, msg)
    else:
        msg.erreur = result["erreur"]
        if not block_reason and not msg.campagne.business_id and self.request.retries < self.max_retries:
            msg.save(update_fields=["erreur", "mis_a_jour_le"])
            raise self.retry(countdown=60)
        msg.statut = MessageEnvoi.STATUT_ECHEC
        msg.save(update_fields=["statut", "erreur", "mis_a_jour_le"])

    recalculer_stats_campagne(msg.campagne)
    campagne = Campagne.objects.get(pk=msg.campagne_id)
    restants = campagne.messages.filter(statut=MessageEnvoi.STATUT_EN_ATTENTE).exists()
    if not restants and campagne.statut == Campagne.STATUT_EN_COURS:
        campagne.statut = Campagne.STATUT_TERMINEE
        campagne.termine_le = timezone.now()
        campagne.save(update_fields=["statut", "termine_le"])


@shared_task
def lancer_campagne_task(campagne_id: int):
    """Lance l'envoi de toute la campagne par lots controles."""

    campagne = Campagne.objects.get(id=campagne_id)
    if campagne.statut not in [Campagne.STATUT_VALIDEE, Campagne.STATUT_EN_COURS]:
        return

    campagne.statut = Campagne.STATUT_EN_COURS
    campagne.lance_le = timezone.now()
    campagne.save(update_fields=["statut", "lance_le"])

    messages = campagne.messages.filter(statut=MessageEnvoi.STATUT_EN_ATTENTE).order_by("id")
    if not messages.exists():
        campagne.statut = Campagne.STATUT_TERMINEE
        campagne.termine_le = timezone.now()
        campagne.save(update_fields=["statut", "termine_le"])
        return

    import random
    for index, msg in enumerate(messages):
        # Espacement intelligent par minute avec gigue aleatoire (anti-ban Meta)
        base_minute = (index // 50) * 60
        jitter = random.randint(2, 12)
        countdown = base_minute + (index % 50) + jitter
        envoyer_message_task.apply_async(args=[msg.id], countdown=countdown)
