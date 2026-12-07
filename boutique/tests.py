from pathlib import Path
from tempfile import TemporaryDirectory

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import CategorieProduit, Commande, Produit, Telechargement


class DigitalStoreTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.customer = users.create_user(username="digital-customer", password="digital-local-test-password")
        cls.stranger = users.create_user(username="another-customer")
        category = CategorieProduit.objects.create(nom="Guides")
        cls.paid = Produit.objects.create(titre="Guide Cameroun", titre_en="Cameroon guide", categorie=category, prix=3000)
        cls.free = Produit.objects.create(titre="Kit gratuit", categorie=category, prix=0, fichier="boutique/demo.pdf")
        cls.unpublished = Produit.objects.create(titre="Guide secret", categorie=category, is_published=False)

    def test_catalogue_filters_and_preserves_public_routes(self):
        catalogue = reverse("boutique:index")
        response = self.client.get(catalogue, {"q": "Cameroon", "tri": "prix"}, HTTP_ACCEPT_LANGUAGE="en")
        self.assertContains(response, "Search the store")
        self.assertContains(response, "Cameroon guide")
        self.assertNotContains(response, "Guide secret")
        self.assertNotContains(response, "Kit gratuit")
        self.assertContains(self.client.get(catalogue, {"gratuit": 1}), self.free.titre)
        self.assertRedirects(self.client.get(reverse("boutique:catalogue"), {"q": "guide"}), catalogue + "?q=guide")
        self.assertEqual(self.client.get(reverse("boutique:detail", args=[self.unpublished.slug])).status_code, 404)

    def test_guest_cart_survives_sign_in_and_paid_order_keeps_payment_route(self):
        self.client.post(reverse("boutique:ajouter", args=[self.paid.pk]))
        checkout = reverse("boutique:checkout")
        self.assertEqual(self.client.get(checkout).status_code, 302)
        self.client.login(username=self.customer.username, password="digital-local-test-password")
        self.assertContains(self.client.get(checkout), self.paid.titre)
        response = self.client.post(checkout, {"telephone": "+237690000001"})
        order = Commande.objects.get()
        self.assertRedirects(response, reverse("payments:initier", args=[order.pk]), fetch_redirect_response=False)
        self.assertEqual((order.montant_total, order.statut), (3000, "en_attente"))
        self.assertEqual(order.lignes.get().produit_id, self.paid.pk)
        self.assertFalse(Telechargement.objects.exists())

    def test_free_order_has_private_links_and_is_created_once(self):
        self.client.force_login(self.customer)
        self.client.post(reverse("boutique:ajouter", args=[self.free.pk]))
        checkout = reverse("boutique:checkout")
        self.assertContains(self.client.get(checkout), "Accéder à mes téléchargements")
        response = self.client.post(checkout)
        order = Commande.objects.get()
        self.assertEqual((order.montant_total, order.statut), (0, "livree"))
        download = Telechargement.objects.get(commande=order)
        download_url = reverse("boutique:telecharger", args=[download.token])
        self.assertContains(self.client.get(response.url), download_url)
        with TemporaryDirectory() as media_root, override_settings(MEDIA_ROOT=media_root):
            file = Path(media_root) / "boutique" / "demo.pdf"
            file.parent.mkdir()
            file.write_bytes(b"E-Shelle demo")
            download_response = self.client.get(download_url)
            self.assertEqual(b"".join(download_response.streaming_content), b"E-Shelle demo")
            download_response.close()
        self.client.post(checkout)
        self.assertEqual(Commande.objects.count(), 1)
        self.client.force_login(self.stranger)
        self.assertEqual(self.client.get(response.url).status_code, 404)
        self.assertEqual(self.client.get(download_url).status_code, 404)
