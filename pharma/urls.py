"""pharma/urls.py — E-Shelle Pharma"""
from django.urls import path
from . import views
from . import parcours

app_name = "pharma"

urlpatterns = [
    path("offre/", parcours.vente, name="vente"),
    path("inscrire-mon-officine/", parcours.inscription, name="inscription"),
    path("mes-officines/", parcours.mes_officines, name="mes_officines"),
    path("mes-officines/<slug:slug>/", parcours.espace_officine, name="espace_officine"),
    path("mes-officines/<slug:slug>/reglages/", parcours.reglages, name="reglages"),
    path("mes-officines/<slug:slug>/demandes/activer/", parcours.activer_demandes, name="activer_demandes"),
    path("mes-officines/<slug:slug>/demandes/<uuid:reference>/", parcours.traiter, name="traiter"),
    path("mes-officines/<slug:slug>/stock/", parcours.stock, name="stock"),
    path("mes-officines/<slug:slug>/stock/<int:stock_id>/", parcours.stock, name="modifier_stock"),
    path("pharmacie/<slug:slug>/disponibilite/", parcours.demander, name="demander"),
    path("pharmacie/<slug:slug>/disponibilite/<slug:medicament_slug>/", parcours.demander, name="demander_medicament"),
    path("suivi/<uuid:reference>/", parcours.suivi, name="suivi"),
    path("",                              views.accueil,            name="accueil"),
    path("medicaments/",                  views.recherche,          name="recherche"),
    path("medicament/<slug:slug>/",       views.detail_medicament,  name="detail_medicament"),
    path("pharmacies/",                   views.catalogue,          name="catalogue"),
    path("pharmacie/<slug:slug>/",        views.detail_pharmacie,   name="detail_pharmacie"),
]
