import uuid
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core import signing
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Avg, Count, F, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from core.whatsapp import whatsapp_url

from .forms import AjoutStockForm, DemandeEtatForm, DisponibiliteForm, PharmacieForm, StockForm
from .models import DemandeDisponibilite, Medicament, Pharmacie, StockPharmacie, pharmacy_visibility


SUBMISSION_SALT = "pharma.demande-disponibilite"


def _officine(request, slug):
    return get_object_or_404(Pharmacie.objects.select_related("ville", "quartier"), slug=slug, gerant=request.user)


def _private(response):
    response["Referrer-Policy"] = "no-referrer"
    response["X-Robots-Tag"] = "noindex, nofollow"
    return response


@require_GET
def vente(request):
    demo = request.GET.get("demo", "")
    return render(request, "pharma/vente.html", {
        "demo": demo if demo in {"nouvelle", "disponible", "indisponible"} else "",
        "demo_url": whatsapp_url("Bonjour E-Shelle, je souhaite voir une démonstration pour mon officine."),
    })


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def inscription(request):
    form = PharmacieForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            get_user_model().objects.select_for_update().get(pk=request.user.pk)
            pharmacie = request.user.pharmacies.filter(nom__iexact=form.cleaned_data["nom"], ville=form.cleaned_data["ville"]).first()
            if not pharmacie:
                pharmacie = form.save(commit=False)
                pharmacie.gerant = request.user
                pharmacie.save()
                messages.success(request, "Ton officine est enregistrée. L’équipe EShelle pourra vérifier la fiche avant sa publication.")
        return redirect("pharma:espace_officine", slug=pharmacie.slug)
    return render(request, "pharma/inscription.html", {"form": form})


@never_cache
@require_http_methods(["GET", "POST"])
def demander(request, slug, medicament_slug=None):
    officines = Pharmacie.objects.filter(pharmacy_visibility(), is_verified=True, demandes_actives=True)
    pharmacie = get_object_or_404(officines.select_related("ville"), slug=slug)
    medicament = None
    if medicament_slug:
        medicament = get_object_or_404(Medicament, actif=True, slug=medicament_slug, stocks__pharmacie=pharmacie)
    medicament_id = medicament.pk if medicament else None
    token = signing.dumps([pharmacie.pk, medicament_id, str(uuid.uuid4())], salt=SUBMISSION_SALT)
    form = DisponibiliteForm(request.POST if request.method == "POST" else None, initial={"jeton": token})
    if request.method == "POST" and form.is_valid():
        try:
            target, product, reference = signing.loads(form.cleaned_data["jeton"], salt=SUBMISSION_SALT, max_age=3600)
            if (target, product) != (pharmacie.pk, medicament_id):
                raise signing.BadSignature
        except signing.BadSignature:
            form.add_error(None, "Le formulaire a expiré. Actualise la page pour réessayer.")
        else:
            with transaction.atomic():
                pharmacie = get_object_or_404(officines.select_for_update(of=("self",)), pk=pharmacie.pk)
                demande, _ = DemandeDisponibilite.objects.get_or_create(
                    pharmacie=pharmacie, reference=reference,
                    defaults={"medicament": medicament, "telephone": form.cleaned_data["telephone"]},
                )
            return _private(redirect("pharma:suivi", reference=demande.reference))
    return _private(render(request, "pharma/demander.html", {"pharmacie": pharmacie, "medicament": medicament, "form": form}))


@never_cache
@require_GET
def suivi(request, reference):
    demande = get_object_or_404(DemandeDisponibilite.objects.select_related("pharmacie"), reference=reference)
    pharmacie = demande.pharmacie
    contact_url = whatsapp_url(
        f"Bonjour, je vous contacte au sujet de ma demande EShelle {demande.code}.", pharmacie.whatsapp_number,
    ) if pharmacie.whatsapp_number else ""
    return _private(render(request, "pharma/suivi.html", {"demande": demande, "contact_url": contact_url}))


@login_required
@never_cache
@require_GET
def mes_officines(request):
    pharmacies = request.user.pharmacies.select_related("ville")
    return render(request, "pharma/mes_officines.html", {"pharmacies": pharmacies})


@login_required
@never_cache
@require_GET
def espace_officine(request, slug):
    pharmacie = _officine(request, slug)
    recent = pharmacie.demandes_disponibilite.filter(soumise_le__gte=timezone.now() - timedelta(days=30))
    bilan = recent.aggregate(
        total=Count("pk"), ouvertes=Count("pk", filter=Q(statut=DemandeDisponibilite.Statut.NOUVELLE)),
        traitees=Count("traitee_le"), delai=Avg(F("traitee_le") - F("soumise_le")),
    )
    bilan["minutes"] = round(bilan["delai"].total_seconds() / 60) if bilan["delai"] is not None else None
    demandes = pharmacie.demandes_disponibilite.select_related("medicament")
    statut = request.GET.get("statut", "")
    if statut in DemandeDisponibilite.Statut.values:
        demandes = demandes.filter(statut=statut)
    return _private(render(request, "pharma/espace_officine.html", {
        "pharmacie": pharmacie, "bilan": bilan, "statut": statut, "statuts": DemandeDisponibilite.Statut.choices,
        "publique": Pharmacie.objects.filter(pharmacy_visibility(), pk=pharmacie.pk).exists(),
        "demandes": Paginator(demandes, 25).get_page(request.GET.get("page")),
    }))


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def reglages(request, slug):
    pharmacie = _officine(request, slug)
    form = PharmacieForm(request.POST if request.method == "POST" else None, instance=pharmacie)
    if request.method == "POST" and form.is_valid():
        updated = form.save(commit=False)
        updated.save(update_fields=[*form.Meta.fields, "updated_at"])
        messages.success(request, "Les informations de l’officine ont été enregistrées.")
        return redirect("pharma:espace_officine", slug=pharmacie.slug)
    return render(request, "pharma/inscription.html", {"pharmacie": pharmacie, "form": form})


@login_required
@require_POST
def activer_demandes(request, slug):
    pharmacie = _officine(request, slug)
    enabled = request.POST.get("activer") == "1"
    queryset = request.user.pharmacies.filter(pk=pharmacie.pk)
    if enabled:
        queryset = queryset.filter(pharmacy_visibility(), is_verified=True)
    if not queryset.update(demandes_actives=enabled, updated_at=timezone.now()):
        messages.error(request, "Publie et fais vérifier ton officine pour recevoir les demandes.")
    return redirect("pharma:espace_officine", slug=slug)


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def traiter(request, slug, reference):
    pharmacie = _officine(request, slug)
    demande = get_object_or_404(pharmacie.demandes_disponibilite.select_related("medicament"), reference=reference)
    form = DemandeEtatForm(request.POST if request.method == "POST" else None, initial={"statut": demande.statut}, demande=demande)
    if request.method == "POST" and form.is_valid():
        statut = form.cleaned_data["statut"]
        with transaction.atomic():
            demande = pharmacie.demandes_disponibilite.select_for_update().get(pk=demande.pk)
            if demande.statut != statut:
                demande.statut = statut
                demande.traitee_le = timezone.now() if statut != DemandeDisponibilite.Statut.NOUVELLE else None
                demande.save(update_fields=["statut", "traitee_le"])
            if form.cleaned_data.get("actualiser_stock"):
                pharmacie.stocks.filter(medicament_id=demande.medicament_id, medicament__actif=True).update(
                    disponible=statut == DemandeDisponibilite.Statut.DISPONIBLE, updated_at=timezone.now(),
                )
        messages.success(request, "L’état de la demande a été enregistré.")
        return redirect(request.path)
    suivi_url = request.build_absolute_uri(reverse("pharma:suivi", args=[demande.reference]))
    reponse = f"Bonjour, voici le suivi de votre demande auprès de {pharmacie.nom} (réf. {demande.code}) : {suivi_url}"
    return _private(render(request, "pharma/traiter.html", {
        "pharmacie": pharmacie, "demande": demande, "form": form,
        "reponse_url": whatsapp_url(reponse, demande.telephone.lstrip("+")),
    }))


@login_required
@never_cache
@require_http_methods(["GET", "POST"])
def stock(request, slug, stock_id=None):
    pharmacie = _officine(request, slug)
    action = request.POST.get("action", "")
    recherche = request.GET.get("q", "").strip()[:100]
    lignes = pharmacie.stocks.select_related("medicament").filter(medicament__nom__icontains=recherche)
    instance = get_object_or_404(pharmacie.stocks.select_related("medicament"), pk=stock_id) if stock_id else None
    if stock_id:
        form = StockForm(request.POST if action == "modifier" else None, instance=instance)
        if action == "modifier" and form.is_valid():
            form.save()
            return redirect("pharma:stock", slug=slug)
    else:
        form = AjoutStockForm(request.POST if action == "ajouter" else None, pharmacie=pharmacie, search=recherche)
        if action == "ajouter" and form.is_valid():
            with transaction.atomic():
                Pharmacie.objects.select_for_update().get(pk=pharmacie.pk)
                _, created = StockPharmacie.objects.get_or_create(
                    pharmacie=pharmacie, medicament=form.cleaned_data["medicament"],
                    defaults={"disponible": form.cleaned_data["disponible"], "prix": form.cleaned_data["prix"]},
                )
                if not created:
                    form.add_error("medicament", "Cette référence est déjà dans ton inventaire.")
                else:
                    return redirect("pharma:stock", slug=slug)
    return render(request, "pharma/stock.html", {
        "pharmacie": pharmacie, "lignes": Paginator(lignes, 25).get_page(request.GET.get("page")),
        "form": form, "instance": instance, "recherche": recherche,
    })
