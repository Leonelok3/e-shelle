"""
boutique/views.py — Vues du module Boutique Digitale E-Shelle
Catalogue produits, détail, panier, checkout, téléchargement.
"""
from django.shortcuts import render, get_object_or_404, redirect
from django.urls import reverse
from django.contrib.auth.decorators import login_required
from django.http import FileResponse, Http404
from django.db import transaction
from django.db.models import F, Q
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST
from django.contrib import messages

from .models import (
    CategorieProduit, Produit, Panier, LignePanier,
    Commande, LigneCommande, Telechargement
)


def index(request):
    """Catalogue public unique : tous les produits publiés, avec filtres."""
    produits = Produit.objects.filter(is_published=True).select_related("categorie")
    categories = CategorieProduit.objects.filter(active=True)

    cat_slug = request.GET.get("categorie", "")
    type_prod = request.GET.get("type", "")
    recherche = request.GET.get("q", "").strip()
    gratuit = request.GET.get("gratuit", "")
    tri = request.GET.get("tri", "-created_at")
    tris_autorises = {"-created_at", "prix", "-prix", "-nb_ventes", "-note_moyenne"}
    if tri not in tris_autorises:
        tri = "-created_at"

    if cat_slug:
        produits = produits.filter(categorie__slug=cat_slug)
    if type_prod in dict(Produit.TYPES):
        produits = produits.filter(type_produit=type_prod)
    if gratuit:
        produits = produits.filter(prix=0)
    if recherche:
        produits = produits.filter(
            Q(titre__icontains=recherche)
            | Q(description__icontains=recherche)
            | Q(titre_en__icontains=recherche)
            | Q(description_en__icontains=recherche)
        )

    context = {
        "produits": produits.order_by(tri),
        "categories": categories,
        "cat_slug": cat_slug,
        "type_prod": type_prod,
        "recherche": recherche,
        "gratuit": gratuit,
        "tri": tri,
        "types": Produit.TYPES,
    }
    if not (cat_slug or type_prod or recherche or gratuit or tri != "-created_at"):
        context["featured_product"] = produits.filter(is_featured=True).first() or produits.first()
    return render(request, "boutique/index.html", context)


def catalogue(request):
    """Ancienne URL conservée et redirigée vers le catalogue unique."""
    query = request.GET.urlencode()
    url = reverse("boutique:index")
    return redirect(f"{url}?{query}" if query else url)


def detail_produit(request, slug):
    """Page détail d'un produit."""
    produit   = get_object_or_404(Produit, slug=slug, is_published=True)
    similaires = Produit.objects.filter(
        categorie=produit.categorie, is_published=True
    ).exclude(pk=produit.pk)[:4]
    avis       = produit.avis.select_related("utilisateur").order_by("-created_at")

    context = {
        "produit":   produit,
        "similaires": similaires,
        "avis":       avis,
    }
    return render(request, "boutique/detail.html", context)


def _get_panier(request):
    """Récupère ou crée le panier de l'utilisateur (connecté ou session)."""
    if request.user.is_authenticated:
        panier, _ = Panier.objects.get_or_create(utilisateur=request.user)
        guest_id = request.session.get("digital_guest_cart")
        if guest_id:
            with transaction.atomic():
                panier = Panier.objects.select_for_update().get(pk=panier.pk)
                guest = Panier.objects.select_for_update().filter(pk=guest_id, utilisateur__isnull=True).first()
                if guest:
                    for line in guest.lignes.all():
                        target, created = panier.lignes.get_or_create(produit_id=line.produit_id, defaults={"quantite": line.quantite})
                        if not created:
                            panier.lignes.filter(pk=target.pk).update(quantite=F("quantite") + line.quantite)
                    guest.delete()
            request.session.pop("digital_guest_cart", None)
    else:
        if not request.session.session_key:
            request.session.create()
        session_key = request.session.session_key
        panier, _  = Panier.objects.get_or_create(session_key=session_key)
        if request.session.get("digital_guest_cart") != panier.pk:
            request.session["digital_guest_cart"] = panier.pk
    return panier


@never_cache
def voir_panier(request):
    """Page panier."""
    panier = _get_panier(request)
    lignes = list(panier.lignes.select_related("produit"))
    context = {"lignes": lignes, "total": sum(ligne.sous_total for ligne in lignes)}
    return render(request, "boutique/panier.html", context)


@require_POST
@transaction.atomic
def ajouter_au_panier(request, produit_id):
    """Ajoute un produit au panier (AJAX ou form)."""
    produit = get_object_or_404(Produit, pk=produit_id, is_published=True)
    panier = Panier.objects.select_for_update().get(pk=_get_panier(request).pk)

    ligne, created = LignePanier.objects.get_or_create(panier=panier, produit=produit)
    if not created:
        ligne.quantite += 1
        ligne.save()

    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        from django.http import JsonResponse
        return JsonResponse({"nb_articles": panier.nb_articles, "total": str(panier.total)})

    product_title = produit.titre_en or produit.titre if request.LANGUAGE_CODE == "en" else produit.titre
    messages.success(request, f'"{product_title}" added to your cart.' if request.LANGUAGE_CODE == "en" else f"« {product_title} » ajouté au panier.")
    return redirect("boutique:panier")


@require_POST
@transaction.atomic
def retirer_du_panier(request, ligne_id):
    """Retire une ligne du panier."""
    panier = Panier.objects.select_for_update().get(pk=_get_panier(request).pk)
    LignePanier.objects.filter(pk=ligne_id, panier=panier).delete()
    return redirect("boutique:panier")


@login_required
@never_cache
def checkout(request):
    """Page de paiement / finalisation commande."""
    if request.method == "GET" and request.GET.get("commande_gratuite"):
        order_id = request.GET["commande_gratuite"]
        if not order_id.isascii() or not order_id.isdecimal() or len(order_id) > 18:
            raise Http404
        commande = get_object_or_404(Commande, pk=int(order_id), utilisateur=request.user, source="web_free", montant_total=0, statut="livree")
        downloads = Telechargement.objects.filter(commande=commande, utilisateur=request.user).select_related("produit")
        return render(request, "boutique/checkout.html", {"commande_gratuite": commande, "downloads": downloads})

    panier = _get_panier(request)
    if request.method == "POST":
        with transaction.atomic():
            panier = Panier.objects.select_for_update().get(pk=panier.pk)
            lignes = list(panier.lignes.select_related("produit"))
            if lignes:
                total = sum(ligne.sous_total for ligne in lignes)
                free = all(ligne.produit.prix == 0 for ligne in lignes)
                if any(not ligne.produit.is_published for ligne in lignes) or (free and any(not ligne.produit.fichier for ligne in lignes)):
                    messages.error(request, "One or more items are no longer available." if request.LANGUAGE_CODE == "en" else "Un ou plusieurs articles ne sont plus disponibles.")
                    return redirect("boutique:panier")
                commande = Commande.objects.create(
                    utilisateur=request.user, montant_total=total, email_acheteur=request.user.email,
                    telephone=request.POST.get("telephone", ""),
                    source="web_free" if free else "web", statut="livree" if free else "en_attente",
                )
                for ligne in lignes:
                    LigneCommande.objects.create(
                        commande=commande, produit=ligne.produit, quantite=ligne.quantite, prix_unit=ligne.produit.prix,
                    )
                    if free:
                        Telechargement.objects.create(commande=commande, produit=ligne.produit, utilisateur=request.user)
                panier.lignes.filter(pk__in=[ligne.pk for ligne in lignes]).delete()
                if free:
                    return redirect(reverse("boutique:checkout", query={"commande_gratuite": commande.pk}))
                return redirect("payments:initier", commande_id=commande.pk)

    lignes = list(panier.lignes.select_related("produit"))
    if not lignes:
        messages.warning(request, "Your cart is empty." if request.LANGUAGE_CODE == "en" else "Votre panier est vide.")
        return redirect("boutique:catalogue")
    context = {"lignes": lignes, "total": sum(ligne.sous_total for ligne in lignes), "free_order": all(ligne.produit.prix == 0 for ligne in lignes)}
    return render(request, "boutique/checkout.html", context)


@login_required
def telecharger(request, token):
    """Téléchargement sécurisé d'un produit digital."""
    telechargement = get_object_or_404(Telechargement, token=token, utilisateur=request.user)

    if not telechargement.est_valide:
        raise Http404("Ce lien de téléchargement est expiré ou invalide.")

    produit = telechargement.produit
    if not produit.fichier:
        raise Http404("Aucun fichier disponible pour ce produit.")

    try:
        fichier = produit.fichier.open("rb")
    except FileNotFoundError as exc:
        raise Http404("Aucun fichier disponible pour ce produit.") from exc

    updated = Telechargement.objects.filter(pk=telechargement.pk, nb_telechargements__lt=F("max_telechargements")).update(
        nb_telechargements=F("nb_telechargements") + 1,
    )
    if not updated:
        fichier.close()
        raise Http404("Ce lien de téléchargement est expiré ou invalide.")

    return FileResponse(
        fichier,
        as_attachment=True,
        filename=produit.fichier.name.split("/")[-1]
    )
