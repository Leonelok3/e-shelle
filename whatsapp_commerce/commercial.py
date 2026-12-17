"""Business-scoped CRM. Count confirmed sales by order date, not provider settlement date."""
from datetime import timedelta

from django.core.paginator import Paginator
from django.db.models import Count, Q, Sum
from django.utils import timezone

from .models import BusinessWhatsAppContact as Contact, BusinessWhatsAppReplyJob as Job, WhatsAppDraftOrder
from .order_operations import paid_orders


def opportunities(business):
    return WhatsAppDraftOrder.objects.filter(
        business=business, contact__business=business, connection__business=business,
        catalog_item__business=business, catalog_item__is_active=True,
        status="awaiting_confirmation", follow_up_closed_at=None,
        created_at__range=(timezone.now()-timedelta(days=7), timezone.now()-timedelta(hours=1)),
        contact__opted_out_at=None, contact__agent_paused=False,
    ).exclude(contact__pipeline_status__in=["won", "lost"])


def overview(request, business, orders):
    now = timezone.localdate()
    month = now.replace(day=1)
    contacts = Contact.objects.filter(business=business, opted_out_at=None)
    open_contacts = contacts.exclude(pipeline_status__in=["won", "lost"])
    due = open_contacts.filter(next_follow_up_at__lte=now)
    drafts = opportunities(business)
    buckets = dict(contacts.values_list("pipeline_status").annotate(total=Count("pk")).order_by())
    status = request.GET.get("stage", "")
    if status == "due":
        selection = due.order_by("next_follow_up_at", "pk")
    elif status == "draft":
        selection = contacts.filter(pk__in=drafts.values("contact_id")).order_by("-last_activity_at", "-pk")
    else:
        if status not in Contact.PipelineStatus.values:
            status = ""
        selection = (contacts.filter(pipeline_status=status) if status else contacts).order_by("-last_activity_at", "-pk")
    page = Paginator(selection, 10).get_page(request.GET.get("page"))
    sales = paid_orders(orders).filter(confirmed_at__date__range=(month, now))
    totals = sales.aggregate(month=Sum("total_price"), today=Sum("total_price", filter=Q(confirmed_at__date=now)), count=Count("pk"))
    best = sales.values("catalog_item_id", "catalog_item__title").annotate(
        units=Sum("quantity"), revenue=Sum("total_price")).order_by("-units", "catalog_item_id")[:5]
    jobs = Job.objects.filter(connection__business=business, message__contact__business=business,
                              message__is_activation_test=False, updated_at__date__gte=month)
    return {
        "status": status, "page": page, "due": due.count(), "drafts": drafts.count(),
        "stages": [(key, text, buckets.get(key, 0)) for key, text in Contact.PipelineStatus.choices],
        "totals": totals, "best": best, "today": now,
        "responses": jobs.filter(status="sent").values("resolution").annotate(n=Count("pk")).order_by("-n")[:6],
        "review": jobs.filter(status="review").count(),
    }


def recommend(business, connection, text):
    import re
    from .activation import selected_catalog
    from .models import BusinessWhatsAppActivation
    from .orchestrator import offer_price_xaf
    from .training_engine import normalize

    if not connection or connection.business_id != business.pk:
        return
    if not re.search(r"\b(?:recommande[rz]?|conseille[rz]?|mon budget|proposez|suggestion|recommandation)\b", text):
        return
    if re.search(r"\b(?:sans|pas|allergie|sante|medicament|urgent|diagnostic|remboursement)\b", text):
        return
    if business.module in ("pharma", "sante", "immobilier") or not BusinessWhatsAppActivation.objects.filter(
            connection=connection, answer_catalog=True).exists():
        return
    match = re.search(r"\b(\d{1,3}(?: \d{3})+|\d{1,9}) (?:xaf|fcfa)\b", text)
    if re.search(r"\d", text) and not match:
        return
    cap = int(match[1].replace(" ", "")) if match else None
    words = set(text.split()) - set("que quel quelle quoi me vous conseillez proposez propose recommande recommandez suggestion un une pour de des mon budget est avec xaf fcfa".split())
    words = {word for word in words if len(word) > 2 and not word.isdigit()}
    options = []
    for item in selected_catalog(connection).exclude(stock_quantity=0)[:100]:
        price = offer_price_xaf(item)
        if cap is not None and (price is None or price > cap):
            continue
        score = len(words.intersection(normalize(item.title+" "+item.category).split()))
        if words and not score:
            continue
        options.append((score, f"• {item.title} · {item.price_label or 'Tarif à confirmer'}"))
    if options:
        options.sort(key=lambda pair: -pair[0])
        return "Voici les offres qui correspondent à votre demande :\n" + "\n".join(
            line for _, line in options[:3]) + "\nLaquelle vous intéresse ?"
