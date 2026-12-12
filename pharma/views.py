"""pharma/views.py — E-Shelle Pharma"""
from django.shortcuts import render, get_object_or_404
from django.core.paginator import Paginator
from django.db.models import Q, Count
from django.urls import reverse
from .models import (VillePharma, QuartierPharma, CategorieMedicament,
                     Medicament, Pharmacie, StockPharmacie, AvisPharmacie, garde_en_cours, pharmacy_visibility)


def _pharmacies_actives():
    return Pharmacie.objects.filter(pharmacy_visibility())


def _disponibilites(request, prefix=""):
    filters = pharmacy_visibility(f"{prefix}pharmacie__") & Q(**{f"{prefix}disponible": True})
    if ville := request.GET.get("ville"):
        filters &= Q(**{f"{prefix}pharmacie__ville__slug": ville})
    if request.GET.get("garde") == "1":
        filters &= garde_en_cours(f"{prefix}pharmacie__")
    if request.GET.get("livraison") == "1":
        filters &= Q(**{f"{prefix}pharmacie__livraison": True})
    return filters


# ─── Accueil ──────────────────────────────────────────────────────────────────

def accueil(request):
    villes      = VillePharma.objects.filter(active=True)
    categories  = CategorieMedicament.objects.filter(active=True)
    pharmacies_vedette = _pharmacies_actives().filter(is_featured=True).select_related("ville", "quartier")[:6]
    medicaments_populaires = Medicament.objects.filter(actif=True).annotate(
        nb_dispo=Count("stocks", filter=pharmacy_visibility("stocks__pharmacie__") & Q(stocks__disponible=True))
    ).filter(nb_dispo__gt=0).order_by("-nb_dispo")[:12]

    stats = {
        "nb_pharmacies": _pharmacies_actives().count(),
        "nb_medicaments": Medicament.objects.filter(actif=True).count(),
        "nb_villes": villes.count(),
        "nb_stocks": StockPharmacie.objects.filter(pharmacy_visibility("pharmacie__"), disponible=True, medicament__actif=True).count(),
    }

    return render(request, "pharma/accueil.html", {
        "villes": villes,
        "categories": categories,
        "pharmacies_vedette": pharmacies_vedette,
        "medicaments_populaires": medicaments_populaires,
        "stats": stats,
    })


# ─── Recherche médicament ─────────────────────────────────────────────────────

def recherche(request):
    q            = request.GET.get("q", "").strip()[:120]
    ville_slug   = request.GET.get("ville", "")
    cat_slug     = request.GET.get("cat", "")
    garde_only   = request.GET.get("garde") == "1"
    livraison    = request.GET.get("livraison") == "1"

    villes     = VillePharma.objects.filter(active=True)
    categories = CategorieMedicament.objects.filter(active=True)

    medicaments = Medicament.objects.filter(actif=True)
    if q:
        medicaments = medicaments.filter(nom__icontains=q)
    if cat_slug:
        medicaments = medicaments.filter(categorie__slug=cat_slug)

    medicaments = medicaments.annotate(
        nb_dispo=Count("stocks", filter=_disponibilites(request, "stocks__"))
    ).order_by("-nb_dispo", "nom")
    if ville_slug or garde_only or livraison:
        medicaments = medicaments.filter(nb_dispo__gt=0)
    resultats = Paginator(medicaments, 30).get_page(request.GET.get("page"))
    detail_query = {key: request.GET[key] for key in ("ville", "garde", "livraison") if request.GET.get(key)}
    for medicament in resultats:
        medicament.result_url = reverse("pharma:detail_medicament", args=[medicament.slug], query=detail_query)

    return render(request, "pharma/recherche.html", {
        "q": q,
        "villes": villes,
        "categories": categories,
        "medicaments": resultats,
        "ville_slug": ville_slug,
        "cat_slug": cat_slug,
        "garde_only": garde_only,
        "livraison": livraison,
        "nb_results": resultats.paginator.count,
    })


# ─── Détail médicament → pharmacies qui l'ont ────────────────────────────────

def detail_medicament(request, slug):
    medicament = get_object_or_404(Medicament, slug=slug, actif=True)
    ville_slug = request.GET.get("ville", "")
    garde_only = request.GET.get("garde") == "1"
    livraison = request.GET.get("livraison") == "1"

    stocks = StockPharmacie.objects.filter(
        _disponibilites(request), medicament=medicament,
    ).select_related("pharmacie", "pharmacie__ville", "pharmacie__quartier").order_by("-pharmacie__is_verified", "-updated_at")

    villes = VillePharma.objects.filter(active=True)

    return render(request, "pharma/detail_medicament.html", {
        "medicament": medicament,
        "stocks": stocks,
        "nb_results": stocks.count(),
        "villes": villes,
        "ville_slug": ville_slug,
        "garde_only": garde_only,
        "livraison": livraison,
    })


# ─── Catalogue pharmacies ─────────────────────────────────────────────────────

def catalogue(request):
    q           = request.GET.get("q", "").strip()
    ville_slug  = request.GET.get("ville", "")
    quartier_id = request.GET.get("quartier", "")
    garde_only  = request.GET.get("garde", "")
    livraison   = request.GET.get("livraison", "")

    villes = VillePharma.objects.filter(active=True)
    pharmacies = _pharmacies_actives().select_related("ville", "quartier")

    ville_active = None
    if ville_slug:
        try:
            ville_active = VillePharma.objects.get(slug=ville_slug)
            pharmacies = pharmacies.filter(ville=ville_active)
        except VillePharma.DoesNotExist:
            pass

    quartiers_list = []
    if ville_active:
        quartiers_list = QuartierPharma.objects.filter(ville=ville_active, active=True)

    if quartier_id.isascii() and quartier_id.isdecimal() and len(quartier_id) <= 18:
        pharmacies = pharmacies.filter(quartier__pk=quartier_id)
    if garde_only == "1":
        pharmacies = pharmacies.filter(garde_en_cours())
    if livraison:
        pharmacies = pharmacies.filter(livraison=True)
    if q:
        pharmacies = pharmacies.filter(
            Q(nom__icontains=q) | Q(adresse__icontains=q) | Q(quartier__nom__icontains=q)
        )

    pharmacies = pharmacies.order_by("-is_featured", "-is_verified", "nom")

    return render(request, "pharma/catalogue.html", {
        "pharmacies": pharmacies,
        "villes": villes,
        "ville_active": ville_active,
        "ville_slug": ville_slug,
        "quartiers_list": quartiers_list,
        "quartier_id": quartier_id,
        "garde_only": garde_only,
        "livraison": livraison,
        "q": q,
        "nb_results": pharmacies.count(),
    })


# ─── Détail pharmacie ─────────────────────────────────────────────────────────

def detail_pharmacie(request, slug):
    pharmacie = get_object_or_404(_pharmacies_actives().select_related("ville", "quartier"), slug=slug)

    # Stock médicaments disponibles
    stocks = pharmacie.stocks.filter(disponible=True, medicament__actif=True).select_related(
        "medicament", "medicament__categorie"
    ).order_by("medicament__categorie__nom", "medicament__nom")

    # Filtrer par catégorie
    cat_slug = request.GET.get("cat", "")
    if cat_slug:
        stocks = stocks.filter(medicament__categorie__slug=cat_slug)
    q_med = request.GET.get("q_med", "").strip()[:120]
    if q_med:
        stocks = stocks.filter(medicament__nom__icontains=q_med)

    categories_dispo = CategorieMedicament.objects.filter(
        medicaments__stocks__pharmacie=pharmacie,
        medicaments__stocks__disponible=True,
        medicaments__actif=True,
    ).distinct()

    # Avis
    avis_list = pharmacie.avis.select_related("auteur").all()
    user_avis = None
    avis_error = ""

    if request.method == "POST" and request.user.is_authenticated:
        note = request.POST.get("note")
        commentaire = request.POST.get("commentaire", "").strip()
        if note and note.isdigit() and 1 <= int(note) <= 5:
            obj, created = AvisPharmacie.objects.get_or_create(
                pharmacie=pharmacie,
                auteur=request.user,
                defaults={"note": int(note), "commentaire": commentaire},
            )
            if not created:
                obj.note = int(note)
                obj.commentaire = commentaire
                obj.save()
        else:
            avis_error = "Veuillez sélectionner une note."

    if request.user.is_authenticated:
        user_avis = AvisPharmacie.objects.filter(
            pharmacie=pharmacie, auteur=request.user
        ).first()

    # Pharmacies similaires
    similaires = _pharmacies_actives().filter(
        ville=pharmacie.ville
    ).exclude(pk=pharmacie.pk).select_related("ville", "quartier")[:4]

    return render(request, "pharma/detail_pharmacie.html", {
        "pharmacie": pharmacie,
        "stocks": stocks,
        "categories_dispo": categories_dispo,
        "cat_slug": cat_slug,
        "q_med": q_med,
        "avis_list": avis_list,
        "user_avis": user_avis,
        "avis_error": avis_error,
        "similaires": similaires,
    })
