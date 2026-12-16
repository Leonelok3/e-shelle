"""Private training workspace. Simulations never queue messages or call an LLM."""
import csv
import io

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from business.models import BusinessProfile
from .entitlements import whatsapp_entitlements
from .training_insights import document_pairs, insights, profession
from .voice import voice_available
from .immigration_agent import PERSONAL_DATA, is_immigration_inbox
from .models import AgentAnswer, AgentTraining, BusinessWhatsAppActivation, BusinessWhatsAppConnection, BusinessWhatsAppMessage
from .training_engine import TOOLS, PROTECTED, normalize, tool_link, trained_reply


class AnswerForm(forms.ModelForm):
    class Meta:
        model = AgentAnswer
        fields = ["questions", "answer", "link"]
        labels = {"questions": "Questions équivalentes · une par ligne", "answer": "Réponse à envoyer", "link": "Lien facultatif"}
        widgets = {
            "questions": forms.Textarea(attrs={"rows": 3, "placeholder": "Combien coûte la formation ?\nQuel est le tarif de la formation ?"}),
            "answer": forms.Textarea(attrs={"rows": 4, "placeholder": "Donne une réponse précise et une prochaine étape."}),
            "link": forms.URLInput(attrs={"placeholder": "https://…"}),
        }

    def clean_questions(self):
        value = self.cleaned_data["questions"]
        lines = [normalize(q) for q in value.splitlines() if q.strip()]
        if not lines or any(len(line) < 2 or len(line) > 240 or PROTECTED.search(line) for line in lines):
            raise forms.ValidationError("Utilise des questions de 2 à 240 caractères. Les commandes et demandes de conseiller sont réservées.")
        if PERSONAL_DATA.search(value):
            raise forms.ValidationError("Retire les coordonnées et identifiants du client.")
        return value

    def clean_link(self):
        link = self.cleaned_data["link"]
        if link and not link.startswith("https://"):
            raise forms.ValidationError("Utilise un lien HTTPS.")
        return link


class SettingsForm(forms.ModelForm):
    class Meta:
        model = AgentTraining
        fields = ["greeting", "instructions", "audio_answers"]
        labels = {"audio_answers": "Répondre par audio aux notes vocales pour les réponses apprises", "greeting": "Accueil WhatsApp personnalisé", "instructions": "Consignes de style pour les réponses générées par IA"}
        widgets = {
            "greeting": forms.Textarea(attrs={"rows": 3, "placeholder": "Laisse vide pour garder l’accueil par défaut."}),
            "instructions": forms.Textarea(attrs={"rows": 3, "placeholder": "Vouvoie le client. Réponds en trois phrases et pose une seule question."}),
        }


def import_answers(upload, business):
    if not upload or upload.size > 256 * 1024:
        raise ValueError("Choisis un fichier CSV de 256 Ko maximum.")
    rows = csv.DictReader(io.StringIO(upload.read().decode("utf-8-sig"), newline=""), strict=True)
    answers = []
    for index, row in enumerate(rows, 2):
        if index > 101:
            raise ValueError("Importe au maximum 100 réponses à la fois.")
        form = AnswerForm({"questions": row.get("question"), "answer": row.get("reponse"), "link": row.get("lien", "")})
        if not form.is_valid():
            raise ValueError(f"Ligne {index} invalide. Vérifie la question, la réponse et le lien HTTPS.")
        item = form.save(commit=False)
        item.business = business
        answers.append(item)
    if not answers:
        raise ValueError("Le fichier ne contient aucune réponse.")
    AgentAnswer.objects.bulk_create(answers)
    return len(answers)


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def center(request, business_id):
    business = get_object_or_404(BusinessProfile, pk=business_id, owner=request.user)
    connection = BusinessWhatsAppConnection.objects.filter(business=business).first()
    special = connection and is_immigration_inbox(connection) and business.module == business.Module.SERVICES
    base = reverse("whatsapp_commerce:training", args=[business.pk])
    rows = business.agent_answers.all()
    config = AgentTraining.objects.filter(business=business).first()
    eligible = whatsapp_entitlements(business)["can_use_crm"]
    data = request.POST if request.method == "POST" else request.GET
    action = request.POST.get("action", "")
    identifier = data.get("lesson", "")
    if identifier and (not identifier.isdecimal() or len(identifier) > 18):
        raise Http404
    lesson = get_object_or_404(rows, pk=identifier) if identifier else None
    question = data.get("question", "").strip()[:1200]
    result = ""
    profile = profession(business, special)
    review = BusinessWhatsAppMessage.objects.filter(
        contact__business=business, reply_job__connection__business=business,
        reply_job__status__in=["review", "sent"], message_type__in=["text", "audio"],
        direction="inbound", is_activation_test=False, reply_job__activation_code="",
    ).exclude(body="").order_by("-pk")
    suggested = ""
    if request.method == "GET" and request.GET.get("example") in {"1", "2", "3"}:
        question = profile[int(request.GET["example"])]
        suggested = trained_reply(business, connection, question, history=[]) or ""
    if request.method == "GET" and request.GET.get("review", "").isdecimal() and len(request.GET["review"]) < 19:
        source = get_object_or_404(review, pk=request.GET["review"])
        question = PERSONAL_DATA.sub("[à retirer]", source.body)[:240]
        following = source.contact.messages.filter(pk__gt=source.pk, is_activation_test=False).order_by("pk").first()
        if (following and following.direction == "outbound" and following.message_type == "text"
                and source.reply_job.status == "sent"):
            suggested = PERSONAL_DATA.sub("[à retirer]", following.body)[:2000]
    form = AnswerForm(request.POST if action == "save" else None, instance=lesson,
                      initial={"questions": question.splitlines()[-1], "answer": suggested} if question and not lesson else None)
    settings_form = SettingsForm(request.POST if action == "settings" else None, instance=config)
    if action == "simulate" and question:
        lines = [line.strip() for line in question.splitlines() if line.strip()]
        result = trained_reply(business, connection, lines[-1], history=lines[:-1][-5:][::-1], draft=lesson)
        if not result:
            result = "Aucune réponse de la base ne correspond. Le parcours habituel prend le relais. Tu peux ajouter un exemple ci-dessous."
    elif action == "save" and form.is_valid():
        item = form.save(commit=False)
        if item.published:
            item.pk = None  # Keep the active answer live while the replacement is reviewed.
        item.business = business
        item.published = False
        item.save()
        messages.success(request, "Brouillon enregistré. Teste-le avant de le publier.")
        return redirect(f"{base}?lesson={item.pk}#simulate")
    elif action == "settings" and settings_form.is_valid():
        config = settings_form.save(commit=False)
        config.business = business
        config.save()
        messages.success(request, "Accueil et consignes enregistrés.")
        return redirect(base + "#settings")
    elif action in {"publish", "pause"} and lesson:
        if action == "publish" and not eligible:
            messages.error(request, "La diffusion WhatsApp nécessite une formule Business ou Premium active.")
            return redirect(base)
        with transaction.atomic():
            BusinessProfile.objects.select_for_update().get(pk=business.pk)
            lesson = get_object_or_404(rows.select_for_update(), pk=lesson.pk)
            if action == "publish":
                validate = AnswerForm({"questions": lesson.questions, "answer": lesson.answer, "link": lesson.link})
                if not validate.is_valid() or any(mark in lesson.answer + lesson.questions for mark in ("[à retirer]", "[masqué]")):
                    messages.error(request, "Corrige les champs ou les coordonnées masquées avant de publier.")
                    return redirect(f"{base}?lesson={lesson.pk}#teach")
                keys = {normalize(q) for q in lesson.questions.splitlines() if q.strip()}
                replaced = [r.pk for r in rows.filter(published=True) if any(normalize(q) in keys for q in r.questions.splitlines())]
                rows.filter(pk__in=replaced).update(published=False)
            lesson.published = action == "publish"
            lesson.save(update_fields=["published", "updated_at"])
        messages.success(request, "Réponse publiée." if lesson.published else "Réponse suspendue.")
        return redirect(base + "#library")
    elif action == "discard" and lesson:
        rows.filter(pk=lesson.pk, published=False).delete()
        return redirect(base + "#library")
    elif action == "document":
        upload = request.FILES.get("document")
        try:
            if not upload:
                raise ValueError("Sélectionne un document.")
            pairs = document_pairs(upload)
            AgentAnswer.objects.bulk_create([
                AgentAnswer(business=business, questions=title, answer=body) for title, body in pairs
            ])
            messages.success(request, f"{len(pairs)} extrait(s) en brouillon. Vérifie chaque question et sa réponse avant publication.")
        except ValueError as exc:
            messages.error(request, str(exc))
        return redirect(base + "#library")
    elif action == "import":
        try:
            count = import_answers(request.FILES.get("file"), business)
        except (UnicodeError, csv.Error):
            messages.error(request, "Utilise un CSV UTF-8 séparé par des virgules.")
        except ValueError as error:
            messages.error(request, str(error))
        else:
            messages.success(request, f"{count} brouillon(s) importé(s).")
        return redirect(base + "#library")
    return render(request, "whatsapp_commerce/training.html", {
        "business": business, "base": base, "form": form, "settings_form": settings_form,
        "lesson": lesson, "rows": Paginator(rows, 12).get_page(request.GET.get("page")), "published_count": rows.filter(published=True).count(),
        "review": [(msg.pk, PERSONAL_DATA.sub("[masqué]", msg.body)[:130]) for msg in review.filter(reply_job__status="review")[:8]],
        "answered": [(msg.pk, PERSONAL_DATA.sub("[masqué]", msg.body)[:130]) for msg in review.filter(reply_job__status="sent")[:8]],
        "stats": insights(business), "profession": profile[0], "examples": profile[1:],
        "voice_ready": voice_available() and BusinessWhatsAppActivation.objects.filter(connection=connection, voice_enabled=True).exists(),
        "result": result, "question": question or (lesson.questions.splitlines()[0] if lesson else ""),
        "tools": [(label, tool_link(key)) for key, (label, _) in TOOLS.items()] if special else [],
        "eligible": eligible, "enabled": connection and connection.agent_enabled,
    })
