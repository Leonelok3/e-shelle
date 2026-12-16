"""Local draft extraction, business-specific coaching and measured outcomes."""
from collections import Counter
from datetime import timedelta
from pathlib import Path
import re
import subprocess
import sys

from django.db.models import Count, Sum
from django.utils import timezone

from .immigration_agent import PERSONAL_DATA
from .models import BusinessWhatsAppMessage as Message, BusinessWhatsAppReplyJob as Job
from .order_operations import orders_for_business, paid_orders
from .training_engine import normalize

PROFILES = {
    "resto": ("Restaurant", "Que contient le menu du jour ?", "Livrez-vous dans mon quartier ?", "Comment réserver une table ?"),
    "immobilier": ("Immobilier", "Quels biens sont disponibles ?", "Comment organiser une visite ?", "Quels sont les frais de dossier ?"),
    "formation": ("Formation", "Quels sont les frais de formation ?", "Quand commence la prochaine session ?", "Comment s’inscrire ?"),
    "salons": ("Salon de beauté", "Quelles prestations proposez-vous ?", "Quel est le tarif des tresses ?", "Comment réserver un créneau ?"),
    "hebergement": ("Hébergement", "Quel est le prix d’une nuit ?", "Le petit déjeuner est-il inclus ?", "À quelle heure puis-je arriver ?"),
    "jobs": ("Emploi", "Comment envoyer ma candidature ?", "Quels profils recherchez-vous ?", "Comment préparer mon entretien ?"),
    "boutique": ("Commerce", "Comment se passe la livraison ?", "Quels articles sont en stock ?", "Comment faire un échange ?"),
    "transport": ("Transport", "Quels sont vos trajets ?", "Combien coûte un billet ?", "Quels sont les horaires de départ ?"),
    "pressing": ("Pressing", "Quels sont vos délais de nettoyage ?", "Combien coûte le repassage ?", "Proposez-vous la collecte à domicile ?"),
    "auto": ("Automobile", "Quels véhicules proposez-vous ?", "Comment réserver un essai ?", "Quelles garanties proposez-vous ?"),
    "agro": ("Agriculture", "Quels produits sont disponibles cette saison ?", "Quel est le minimum d’achat ?", "Comment se passe la livraison ?"),
    "sante": ("Accueil santé", "Quels sont les horaires d’accueil ?", "Où se situe le centre ?", "Comment joindre le secrétariat ?"),
    "immigration": ("Immigration 97", "Comment préparer mon TCF ?", "Comment adapter mon CV allemand ?", "Comment trouver un emploi au Canada ?"),
}


def profession(business, special):
    key = "immigration" if special else business.module
    key = {"edu": "formation", "pharma": "sante", "market": "boutique", "quincaillerie": "boutique"}.get(key, key)
    return PROFILES.get(key, (business.get_module_display(), "Quels services proposez-vous ?", "Quels sont vos tarifs ?", "Comment vous trouver ?"))


def document_pairs(upload):
    kind = Path(upload.name).suffix.lower().lstrip(".")
    if kind not in {"pdf", "docx"} or upload.size > 5 * 1024**2:
        raise ValueError("Choisis un PDF texte ou un Word .docx de 5 Mo maximum.")
    try:
        output = subprocess.run(
            [sys.executable, str(Path(__file__).with_name("document_reader.py")), kind],
            input=upload.read(), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=10, check=True,
        ).stdout.decode("utf-8")
    except (subprocess.SubprocessError, OSError, UnicodeError):
        raise ValueError("Document illisible. Utilise un fichier texte non protégé, 40 pages PDF et 80 000 caractères maximum.") from None
    entries = []
    question, content = "", []
    for raw in output.splitlines():
        line = raw.strip()
        if not line:
            continue
        label = re.match(r"^(?:question|q)\s*[:.-]\s*(.+)$", line, re.I)
        heading = re.match(r"^([^:]{3,70}):\s+(.+)$", line)
        reply = re.match(r"^(?:réponse|reponse|r)\s*[:.-]\s*(.*)$", line, re.I)
        if reply:
            content.append(reply[1])
        elif label or line.endswith("?") or (heading and not line.startswith("http")):
            if content:
                entries.append((question, " ".join(content)))
            question = label[1] if label else line if line.endswith("?") else heading[1]
            content = [] if label or line.endswith("?") else [heading[2]]
        else:
            content.append(line)
    if content:
        entries.append((question, " ".join(content)))
    pairs = []
    for title, body in entries:
        for start in range(0, len(body), 1800):
            excerpt = body[start:start+1800].strip()
            if not excerpt:
                continue
            prompt = title if title and not start else "Que faut-il savoir sur " + " ".join(excerpt.split()[:6]) + " ?"
            pairs.append((PERSONAL_DATA.sub("[masqué]", prompt)[:240], PERSONAL_DATA.sub("[masqué]", excerpt)))
    if not 0 < len(pairs) <= 100:
        raise ValueError("Le document doit contenir entre 1 et 100 extraits exploitables.")
    return pairs


def insights(business):
    since = timezone.now() - timedelta(days=30)
    jobs = Job.objects.filter(connection__business=business, message__contact__business=business,
                              message__created_at__gte=since, message__is_activation_test=False,
                              activation_code="", message__direction=Message.Direction.INBOUND,
                              message__message_type__in=["text", "audio"])
    counts = Counter()
    for row in jobs.values("status", "resolution").annotate(n=Count("pk")).order_by():
        if row["status"] == Job.Status.SENT:
            counts["sent"] += row["n"]
        elif row["status"] == Job.Status.REVIEW:
            counts["review"] += row["n"]
        counts[row["resolution"]] += row["n"]
    gaps = jobs.filter(status=Job.Status.REVIEW, resolution="unanswered").order_by("-pk")
    questions = {}
    for pk, body in gaps.values_list("message_id", "message__body")[:500]:
        clean = PERSONAL_DATA.sub("[masqué]", body)[:180]
        key = normalize(clean)
        if key:
            entry = questions.setdefault(key, {"question": clean, "count": 0, "pk": pk})
            entry["count"] += 1
    frequent = sorted(questions.values(), key=lambda item: -item["count"])[:5]
    orders = paid_orders(orders_for_business(business)).filter(
        confirmed_at__gte=since, audit__source="whatsapp",
    ).exclude(boutique_order__statut__in=["annulee", "remboursee"])
    revenue = orders.values("payment_transaction__devise").annotate(
        orders=Count("pk"), amount=Sum("payment_transaction__montant"),
    ).order_by("payment_transaction__devise")
    return {
        "sent": counts["sent"], "review": counts["review"], "missing": counts["unanswered"],
        "learned": counts["learned"], "voice": counts["voice_unavailable"], "frequent": frequent,
        "revenue": revenue,
    }
