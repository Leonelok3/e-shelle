"""Immigration 97 services. Only active, owner-selected offers can answer."""
import re

from django.core.management.base import CommandError
from django.db import transaction

from business.models import BusinessCatalogItem, BusinessProfile
from business.product_seo import offer_uses_quote
from .activation import selected_catalog
from .immigration_agent import IMMIGRATION_BUSINESS_ID, is_immigration_inbox
from .models import BusinessWhatsAppActivation, BusinessWhatsAppConnection, ServiceInquiry

# Permanent codes are independent of catalogue ordering and translated titles.
SERVICES = {
    "TCF": ("Préparation au TCF Canada", "Tests de langue",
            "Travaillez la compréhension et l’expression, à l’oral et à l’écrit. Commencez par la séance du jour et repérez les épreuves à renforcer.",
            "Quand passez-vous le TCF et quelle épreuve vous pose le plus de difficultés ?", "daily", r"t\s*c\s*f"),
    "TEF": ("Préparation au TEF Canada", "Tests de langue",
            "Entraînez-vous aux épreuves du TEF Canada avec des exercices ciblés. Nous vous aidons à organiser vos révisions selon votre objectif.",
            "Quel niveau visez-vous et quand prévoyez-vous de passer le TEF ?", "tef", r"t\s*e\s*f"),
    "ALLEMAND": ("Formation en allemand", "Langues",
                 "Préparez vos échanges en allemand pour les études, le travail ou une formation. Choisissez des exercices adaptés à votre niveau et à votre examen.",
                 "Quel est votre niveau actuel et quel objectif préparez-vous ?", "german", r"allemand|goethe|telc|testdaf"),
    "CV": ("Adaptation de CV canadien", "Emploi",
           "Adaptez votre CV à une offre canadienne. Mettez en avant vos réalisations, vos compétences et les mots-clés du poste, sans inventer d’expérience.",
           "Quel poste ciblez-vous au Canada et dans quel secteur ?", "cv_ca", r"cv(?: canadien)?|curriculum vitae"),
    "LEBENSLAUF": ("Création de Lebenslauf allemand", "Emploi",
                   "Structurez votre CV pour une candidature en Allemagne. Présentez clairement votre parcours, vos diplômes, vos langues et vos compétences.",
                   "Visez-vous un emploi ou une Ausbildung, et dans quel domaine ?", "cv_de", r"lebenslauf|cv (?:en )?allemand|cv (?:pour l |en )?allemagne"),
    "EMPLOI": ("Accompagnement à la recherche d’emploi", "Emploi",
               "Ciblez des offres au Canada ou en Allemagne et préparez vos candidatures. Nous vous aidons à lire les critères et à organiser vos démarches, sans garantie d’embauche.",
               "Dans quel pays et pour quel métier cherchez-vous un emploi ?", "job", r"emplois?|travail|job|boulot"),
    "ENTRETIEN": ("Préparation aux entretiens", "Emploi",
                  "Entraînez-vous à présenter votre parcours et à illustrer vos compétences par des situations concrètes. Préparez les questions liées au poste visé.",
                  "Pour quel poste, dans quel pays et dans quelle langue se déroule l’entretien ?", "interview", r"entretiens?|interview"),
    "ETUDES": ("Accompagnement aux études", "Études",
               "Comparez les parcours au Canada ou en Allemagne et préparez votre calendrier de candidature. L’admission et le visa relèvent des organismes compétents.",
               "Quel pays, quel diplôme et quelle rentrée envisagez-vous ?", "study", r"etudes?|etudier|admission"),
}


@transaction.atomic
def install():
    business = BusinessProfile.objects.select_for_update().get(pk=IMMIGRATION_BUSINESS_ID)
    conn = BusinessWhatsAppConnection.objects.select_for_update().get(business=business)
    if not is_immigration_inbox(conn) or business.module != "services" or not business.is_active:
        raise CommandError("Fiche ou numéro Immigration 97 non reconnu.")
    setup = BusinessWhatsAppActivation.objects.select_for_update().get(connection=conn)
    items = []
    for index, (code, (title, category, description, question, _, _)) in enumerate(SERVICES.items(), 1):
        sku = "I97-"+code
        item = business.catalog_items.filter(sku=sku).first()
        if not item:
            if business.catalog_items.filter(title__iexact=title).exists() or business.catalog_items.count() >= business.catalog_item_limit:
                raise CommandError("Doublon ou limite de catalogue atteinte.")
            item = BusinessCatalogItem.objects.create(
                business=business, sku=sku, title=title, category=category, item_type="service",
                price_label="Sur devis", order=index, description=description+"\n\n"+question)
        if not item.is_active or not offer_uses_quote(item) or item.title != title:
            raise CommandError("Offre modifiée par le prestataire. Aucune modification effectuée.")
        items.append(item)
    conn.agent_catalog_items.add(*items)
    setup.answer_catalog = True
    setup.save(update_fields=["answer_catalog"])
    return items


def storefront(connection, text, job=None):
    from .training_engine import tool_link
    menu = text in {"catalogue", "catalog", "services", "vos services", "vos offres", "tarifs", "devis", "prestations", "nos services"}
    direct = re.fullmatch(r"(?:service|offre|devis) ([a-z]+)", text)
    pricing = re.search(r"\b(?:devis|prix|tarifs?|combien|cout|coute|prestations?|services?)\b", text)
    request_quote = re.search(r"\b(?:je souhaite|je veux|j aimerais|je voudrais|puis je avoir|envoyez moi|faites moi|demander) (?:recevoir |avoir |obtenir )?(?:un |le )?devis\b", text)
    if not (menu or direct or pricing) or re.search(r"\b(?:pas|aucun|sans|refuse|annulation|remboursement)\b", text):
        return
    if re.search(r"\b(?:visa|gouvernement|frais officiels|inscription a l examen|centre d examen|passeport|admissibilite)\b", text):
        return
    if not BusinessWhatsAppActivation.objects.filter(connection=connection, answer_catalog=True).exists():
        return
    items = {item.sku[4:]: item for item in selected_catalog(connection).filter(sku__startswith="I97-")
             if item.sku[4:] in SERVICES and offer_uses_quote(item)}
    if not items:
        return
    codes = [code for code, spec in SERVICES.items() if re.search(r"\b(?:"+spec[5]+r")\b", text)]
    if "LEBENSLAUF" in codes:
        codes = [code for code in codes if code not in {"CV", "ALLEMAND"}]
    if direct and direct[1].upper() in SERVICES:
        codes = [direct[1].upper()]
    if menu or len(codes) != 1:
        if menu or codes:
            return ("Immigration 97 · Services sur devis\n\n" +
                    "\n".join(f"• {item.title} · {code}" for code, item in items.items()) +
                    "\n\nÉcrivez SERVICE suivi du code pour les détails, ou DEVIS suivi du code pour demander un tarif personnalisé. Exemple : SERVICE TCF ou DEVIS TCF.")
        return
    code = codes[0]
    item = items.get(code)
    if not item:
        return
    question, key = SERVICES[code][3:5]
    if text == "devis "+code.lower() or request_quote:
        if job is not None:
            ServiceInquiry.objects.get_or_create(job=job, defaults={"item": item})
            job.resolution = "quote_request"
        return (f"Demande de devis · {item.title}\n{question}\n"
                "L’équipe pourra vous proposer un tarif ici. Aucun paiement n’est demandé à ce stade.")
    if key in {"interview", "job", "study"}:
        links = f"Canada · {tool_link(key+'_ca')}\nAllemagne · {tool_link(key+'_de')}"
    else:
        links = tool_link(key)
    return f"{item.title} · Sur devis\n{item.description[:600]}\n\n{links}\n\nPour demander un tarif, écrivez DEVIS {code}."


@transaction.atomic
def confirm_service(quote, contact):
    from .checkout import checkout_url
    from .models import WhatsAppDraftOrder
    from .orchestrator import confirm_draft_order

    inquiry = ServiceInquiry.objects.select_for_update().get(quote=quote)
    connection = inquiry.job.connection
    unavailable = ("La commande reste à vérifier avec l’équipe. Aucun paiement n’est demandé.", True)
    if (not contact.consent_service or contact.opted_out_at or inquiry.order_id
            or inquiry.job.message.contact_id != contact.pk or connection.business_id != contact.business_id
            or not is_immigration_inbox(connection) or not selected_catalog(connection).filter(pk=inquiry.item_id).exists()
            or quote.currency != "XAF" or quote.amount <= 0 or quote.amount != int(quote.amount)
            or inquiry.item.title != quote.subject or not offer_uses_quote(inquiry.item)):
        return unavailable
    draft = WhatsAppDraftOrder.objects.create(
        connection=connection, business=contact.business, contact=contact, catalog_item=inquiry.item,
        unit_price=quote.amount, total_price=quote.amount, status=WhatsAppDraftOrder.Status.AWAITING_CONFIRMATION,
        audit={"source": "whatsapp", "quote_id": quote.pk})
    result = confirm_draft_order(contact.phone, str(draft.confirmation_token), business=contact.business)
    if result["status"] != "confirmed":
        transaction.set_rollback(True)
        return unavailable
    inquiry.order = draft
    inquiry.save(update_fields=["order"])
    quote.status = quote.Status.ACCEPTED
    quote.save(update_fields=["status", "updated_at"])
    payment = result["transaction"]
    reply = f"Commande {result['order'].reference} confirmée · {quote.subject} · {int(quote.amount)} FCFA. Paiement en attente."
    if payment.methode == "campay":
        return reply + "\nPour régler votre commande, ouvrez ce lien sécurisé.\n" + checkout_url(payment), False
    return reply + "\nL’équipe doit encore confirmer les modalités de règlement avec vous.", True
