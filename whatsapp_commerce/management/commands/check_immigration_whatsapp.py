from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from core.branding import CANADA_PHONE
from whatsapp_agent.public_opt_in import is_platform_inbox
from whatsapp_commerce.activation import connection_blockers
from whatsapp_commerce.immigration_agent import IMMIGRATION_BUSINESS_ID, is_immigration_inbox
from whatsapp_commerce.models import BusinessWhatsAppConnection
from whatsapp_commerce.services import normalize_phone


class Command(BaseCommand):
    help = "Vérifie en lecture seule que le numéro Immigration97 peut utiliser son agent WhatsApp."

    def handle(self, *args, **options):
        connection = BusinessWhatsAppConnection.objects.select_related("business").filter(
            business_id=IMMIGRATION_BUSINESS_ID,
        ).first()
        if connection is None:
            raise CommandError("La fiche Immigration97 n’a pas de connexion WhatsApp Business dans E-Shelle.")
        business = connection.business
        self.stdout.write(f"Fiche {business.pk} · {business.name} · {business.get_module_display()}")
        self.stdout.write(f"Publiée : {business.is_published} · {business.get_absolute_url()}")
        self.stdout.write(f"Accroche : {business.promo_headline}")
        self.stdout.write(f"Offre : {business.promo_offer}")
        self.stdout.write(f"Description : {business.description[:180]}")
        if business.module != business.Module.SERVICES:
            self.stdout.write(self.style.WARNING("La catégorie attendue pour Immigration97 est Services."))
        blockers = connection_blockers(connection)
        if not is_immigration_inbox(connection):
            blockers.append("La connexion Meta de la fiche ne confirme pas le numéro Immigration97 attendu.")
        if is_platform_inbox(connection.waba_id, connection.phone_number_id):
            blockers.append("Ce numéro passe par l’inbox centrale et ne reçoit pas les tâches de la fiche.")
        if not connection.agent_enabled or not getattr(settings, "WHATSAPP_COMMERCE_AI_ENABLED", False):
            blockers.append("Les réponses automatiques doivent être actives pour cette fiche.")
        if not (business.is_active and business.subscription_active and not business.is_trial
                and business.plan in {business.Plan.BUSINESS, business.Plan.PREMIUM}):
            blockers.append("La fiche ne dispose pas d’un accès actif à l’inbox WhatsApp.")
        if blockers:
            raise CommandError("\n".join(blockers))
        self.stdout.write(self.style.SUCCESS("Connexion Immigration97 prête selon les réglages locaux."))
        active = getattr(settings, "IMMIGRATION97_WHATSAPP_AGENT_ENABLED", False)
        pilot = getattr(settings, "IMMIGRATION97_WHATSAPP_PILOT_PHONE", "")
        if pilot and normalize_phone(pilot) in {"", f"+{CANADA_PHONE}"}:
            raise CommandError("Le numéro du contact pilote doit être valide et différent du numéro Immigration97.")
        public = getattr(settings, "IMMIGRATION97_WHATSAPP_PUBLIC_ENABLED", False)
        mode = ("contact pilote" if pilot else "public à la demande" if public else "désactivé") if active else "désactivé"
        self.stdout.write(f"Mode Immigration97 : {mode}.")
        if not connection.business.ai_credits:
            self.stdout.write(self.style.WARNING("Aucun crédit IA. Les exercices à choix de réponse restent disponibles après activation."))
