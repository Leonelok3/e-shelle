from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import DemandeDisponibilite, Medicament, Pharmacie, StockPharmacie, VillePharma


@override_settings(SECURE_SSL_REDIRECT=False)
class ParcoursPharmaTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.gerant = users.create_user(username="gerant-officine")
        cls.autre_gerant = users.create_user(username="autre-officine")
        cls.ville = VillePharma.objects.create(nom="Douala")
        cls.pharmacie = Pharmacie.objects.create(
            nom="Officine Centrale", gerant=cls.gerant, ville=cls.ville, telephone="699123456",
            is_active=True, abonnement_actif=True, is_verified=True, demandes_actives=True,
            garde=True, garde_jusquau=timezone.localdate(), livraison=True,
        )
        cls.autre_pharmacie = Pharmacie.objects.create(
            nom="Officine Voisine", gerant=cls.autre_gerant, ville=cls.ville, telephone="677123456",
            is_active=True, abonnement_actif=True, is_verified=True, demandes_actives=True,
            garde=True, garde_jusquau=timezone.localdate() - timedelta(days=1), livraison=True,
        )
        cls.produit = Medicament.objects.create(nom="Référence démo", ordonnance=True, description="Texte clinique non affiché")
        cls.stock = StockPharmacie.objects.create(pharmacie=cls.pharmacie, medicament=cls.produit, prix=17031)
        StockPharmacie.objects.create(pharmacie=cls.autre_pharmacie, medicament=cls.produit)

    def envoyer_demande(self, *, produit=True):
        if produit:
            url = reverse("pharma:demander_medicament", args=[self.pharmacie.slug, self.produit.slug])
        else:
            url = reverse("pharma:demander", args=[self.pharmacie.slug])
        form = self.client.get(url).context["form"]
        data = {"telephone": "677987654", "jeton": form.initial["jeton"]}
        first = self.client.post(url, data)
        self.assertEqual(first.status_code, 302)
        self.assertEqual(self.client.post(url, data).url, first.url)
        return first.url, self.pharmacie.demandes_disponibilite.get()

    def test_recherche_et_detail_conservent_la_ville_la_garde_et_la_livraison(self):
        filters = {"ville": self.ville.slug, "garde": "1", "livraison": "1"}
        response = self.client.get(reverse("pharma:recherche"), filters)
        result = response.context["medicaments"][0]
        self.assertEqual(result.nb_dispo, 1)
        self.assertEqual(parse_qs(urlsplit(result.result_url).query), {key: [value] for key, value in filters.items()})
        response = self.client.get(result.result_url)
        self.assertContains(response, "Officine Centrale")
        self.assertNotContains(response, "Officine Voisine")
        self.assertNotContains(response, "Texte clinique non affiché")
        self.assertNotContains(response, "17031")
        self.assertContains(response, reverse("pharma:demander_medicament", args=[self.pharmacie.slug, self.produit.slug]))

    def test_officine_expiree_et_recherche_interne(self):
        page = reverse("pharma:detail_pharmacie", args=[self.pharmacie.slug])
        self.assertNotContains(self.client.get(page, {"q_med": "autre médicament"}), self.produit.nom)
        self.assertContains(self.client.get(page, {"q_med": "Référence"}), self.produit.nom)
        Pharmacie.objects.filter(pk=self.pharmacie.pk).update(abonnement_expire_le=timezone.localdate() - timedelta(days=1))
        self.assertEqual(self.client.get(page).status_code, 404)
        self.assertNotContains(self.client.get(reverse("pharma:catalogue")), self.pharmacie.nom)

    def test_demande_suivi_et_reponse_pharmacien(self):
        suivi, demande = self.envoyer_demande()
        self.assertEqual(demande.telephone, "+237677987654")
        self.assertNotContains(self.client.get(suivi), demande.telephone)
        self.assertNotContains(self.client.get(suivi), self.produit.nom)
        url = reverse("pharma:traiter", args=[self.pharmacie.slug, demande.reference])
        self.client.force_login(self.autre_gerant)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.post(url, {"statut": "disponible"}).status_code, 404)
        self.client.force_login(self.gerant)
        self.assertEqual(self.client.post(url, {"statut": "indisponible", "actualiser_stock": "on"}).status_code, 302)
        espace = self.client.get(reverse("pharma:espace_officine", args=[self.pharmacie.slug]))
        self.assertEqual(espace.context["bilan"]["traitees"], 1)
        self.stock.refresh_from_db()
        self.assertFalse(self.stock.disponible)
        self.assertContains(self.client.get(url), "wa.me/237677987654")
        self.client.logout()
        self.assertContains(self.client.get(suivi), "Non disponible au moment de la vérification")

    def test_demande_generique_et_officine_non_verifiee(self):
        _, demande = self.envoyer_demande(produit=False)
        self.client.force_login(self.gerant)
        url = reverse("pharma:traiter", args=[self.pharmacie.slug, demande.reference])
        self.assertEqual(self.client.post(url, {"statut": "disponible"}).status_code, 200)
        demande.refresh_from_db()
        self.assertEqual(demande.statut, DemandeDisponibilite.Statut.NOUVELLE)
        Pharmacie.objects.filter(pk=self.pharmacie.pk).update(is_verified=False)
        self.assertEqual(self.client.get(reverse("pharma:demander", args=[self.pharmacie.slug])).status_code, 404)

    def test_inscription_et_activation_reservee_aux_officines_verifiees(self):
        self.client.force_login(self.gerant)
        url = reverse("pharma:inscription")
        payload = {"nom": "Officine candidate", "ville": self.ville.pk, "telephone": "+237699123456", "horaires": "08h–18h"}
        self.assertEqual(self.client.post(url, payload).status_code, 302)
        self.client.post(url, payload)
        candidate = Pharmacie.objects.get(nom="Officine candidate", gerant=self.gerant)
        self.assertFalse(candidate.is_active or candidate.is_verified or candidate.abonnement_actif)
        activate = reverse("pharma:activer_demandes", args=[candidate.slug])
        self.client.post(activate, {"activer": "1"})
        candidate.refresh_from_db()
        self.assertFalse(candidate.demandes_actives)
        Pharmacie.objects.filter(pk=candidate.pk).update(is_active=True, abonnement_actif=True, is_verified=True)
        self.client.post(activate, {"activer": "1"})
        self.assertEqual(self.client.get(reverse("pharma:demander", args=[candidate.slug])).status_code, 200)

    def test_stock_appartient_a_lofficine_et_verification_preserve_identite(self):
        self.client.force_login(self.autre_gerant)
        url = reverse("pharma:modifier_stock", args=[self.pharmacie.slug, self.stock.pk])
        self.assertEqual(self.client.post(url, {"action": "modifier", "prix": 900}).status_code, 404)
        self.client.force_login(self.gerant)
        produit = Medicament.objects.create(nom="Autre référence")
        ajout = reverse("pharma:stock", args=[self.pharmacie.slug])
        self.assertEqual(self.client.post(ajout, {"action": "ajouter", "medicament": produit.pk, "disponible": "on"}).status_code, 302)
        self.assertTrue(self.pharmacie.stocks.filter(medicament=produit, disponible=True).exists())
        reglages = reverse("pharma:reglages", args=[self.pharmacie.slug])
        response = self.client.post(reglages, {"nom": "Nom différent", "telephone": "+237699123456", "horaires": "08h–19h"})
        self.assertEqual(response.status_code, 302)
        self.pharmacie.refresh_from_db()
        self.assertEqual(self.pharmacie.nom, "Officine Centrale")
        self.assertEqual(self.pharmacie.horaires, "08h–19h")

    def test_demo_commerciale_ne_cree_pas_de_demande(self):
        response = self.client.get(reverse("pharma:vente"), {"demo": "disponible"})
        self.assertContains(response, "Démonstration fictive")
        self.assertContains(response, "Disponible au moment de la vérification")
        self.assertFalse(DemandeDisponibilite.objects.exists())
