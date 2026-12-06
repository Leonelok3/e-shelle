from datetime import date, time, timedelta
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from auto_cameroun.models import StatutVehicule, Vehicule
from immobilier_cameroun.models import Bien, StatutBien
from resto.models import City, Dish, Restaurant

from .models import BusinessCatalogItem, BusinessProfile
from .product_seo import offer_path


@override_settings(SECURE_SSL_REDIRECT=False, WHATSAPP_COMMERCE_AI_ENABLED=False, SITE_URL="https://e-shelle.com")
class CustomerAssistantTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = get_user_model().objects.create_user(username="assistant-provider")
        cls.business = BusinessProfile.objects.create(
            owner=cls.owner, name="Yaba Kitchen", module="resto", country="Nigeria", city="Lagos",
            district="Yaba", whatsapp="+2348031234567",
        )
        cls.offer = cls.business.catalog_items.create(
            title="Service traiteur de Yaba", title_en="Catering in Yaba", item_type=BusinessCatalogItem.ItemType.SERVICE,
            price_label="12 000 NGN", description="Repas pour événements.",
        )

    @patch("business.assistant_views._can_parse_with_ai", return_value=True)
    @patch("business.customer_assistant.call_llm")
    def test_ai_search_returns_only_public_matching_offers_and_locations(self, model, quota):
        model.return_value = '{"sector":"resto","district":"Yaba","keywords":["caterer"],"guests":30}'
        wrong = BusinessProfile.objects.create(owner=self.owner, name="Foreign caterer", module="resto", country="Canada", city="Toronto", district="Yaba")
        wrong.catalog_items.create(title="Catering abroad")
        self.business.catalog_items.create(title="Catering hidden", is_active=False)
        self.business.catalog_items.create(title="Catering too expensive", price_label="40 000 NGN")
        response = self.client.post(reverse("business:discover_assistant"), {
            "question": "Caterer for 30 guests in Yaba, Nigeria", "budget": 15000, "currency": "NGN",
        }, HTTP_ACCEPT_LANGUAGE="en")
        self.assertContains(response, "Catering in Yaba")
        self.assertContains(response, offer_path(self.business.public_slug, self.offer.pk))
        draft_url = reverse("business:offer_contact_assistant", args=[self.business.public_slug, self.offer.pk], query={"lang": "en"})
        self.assertContains(response, f'href="{draft_url}"')
        self.assertContains(response, "Prepare a quote or order")
        self.assertContains(response, "capacity for 30 guests")
        self.assertNotContains(response, "Catering abroad")
        self.assertNotContains(response, "Catering hidden")
        self.assertNotContains(response, "Catering too expensive")
        self.assertContains(response, 'name="robots" content="noindex, follow"')

    @patch("business.assistant_views._can_parse_with_ai", return_value=False)
    def test_french_query_works_without_an_ai_provider(self, quota):
        response = self.client.post(reverse("business:discover_assistant"), {"question": "Traiteur pour 30 personnes à Yaba"})
        self.assertContains(response, "Service traiteur de Yaba")
        self.assertContains(response, "Préparer un devis ou une commande")
        self.assertEqual(response.context["criteria"].district, "Yaba")
        self.assertEqual(response.context["criteria"].guests, 30)

    def test_search_keeps_prefilled_location_in_a_compact_form_without_floating_chat(self):
        url = reverse("business:discover_assistant")
        response = self.client.get(url, {"country": "CM", "city": "Douala", "district": "Maképé"})
        self.assertContains(response, "Douala, Maképé, Cameroun")
        self.assertContains(response, 'value="Maképé"')
        self.assertContains(response, '<details id="discovery-filters" class="discovery-assistant__details">')
        self.assertNotContains(response, 'id="chat-float"')
        self.assertContains(response, 'content="noindex, follow"')
        invalid = self.client.post(url, {"question": "Livraison de gaz", "budget": "12000"})
        self.assertContains(invalid, '<details id="discovery-filters" class="discovery-assistant__details" open>')
        self.assertContains(invalid, "Choisis la devise du budget.")

    @patch("business.assistant_views._can_parse_with_ai", return_value=False)
    def test_auto_and_property_use_native_public_listings_and_filters(self, quota):
        listing = Vehicule.objects.create(
            proprietaire=self.owner, titre="Toyota automatique Douala", marque="Toyota", modele="Yaris", annee=2022,
            ville="Douala", quartier="Bonapriso", prix=5000000, boite="AUTOMATIQUE", statut=StatutVehicule.PUBLIE,
        )
        Vehicule.objects.create(
            proprietaire=self.owner, titre="Toyota manuelle Douala", marque="Toyota", modele="Yaris", annee=2022,
            ville="Douala", quartier="Bonapriso", prix=4000000, boite="MANUELLE", statut=StatutVehicule.PUBLIE,
        )
        property_listing = Bien.objects.create(
            proprietaire=self.owner, titre="Appartement Bonapriso", ville="Douala", quartier="Bonapriso",
            prix=300000, nombre_chambres=2, statut=StatutBien.PUBLIE,
        )
        Bien.objects.create(proprietaire=self.owner, titre="Appartement caché", ville="Douala", quartier="Bonapriso",
                            prix=250000, nombre_chambres=3, statut=StatutBien.BROUILLON)
        url = reverse("business:discover_assistant")
        auto = self.client.post(url, {"question": "Toyota automatique à Douala", "sector": "auto", "country": "CM"})
        self.assertContains(auto, listing.get_absolute_url())
        self.assertNotContains(auto, "Toyota manuelle Douala")
        immo = self.client.post(url, {"question": "Appartement à louer 2 chambres à Bonapriso", "sector": "immobilier", "country": "CM"})
        self.assertContains(immo, property_listing.get_absolute_url())
        self.assertNotContains(immo, "Appartement caché")

    @patch("business.assistant_views._can_parse_with_ai", return_value=False)
    def test_native_restaurant_dishes_respect_availability_and_approval(self, quota):
        from resto.models import Subscription

        city = City.objects.create(name="Douala")
        restaurant = Restaurant.objects.create(
            owner=self.owner, name="Bistro Douala", slug="bistro-douala", city=city, is_approved=True,
            opening_time=time(8), closing_time=time(21),
        )
        Subscription.objects.create(restaurant=restaurant, is_active=True, expiry_date=date.today() + timedelta(days=7))
        Dish.objects.create(restaurant=restaurant, name="Poulet grillé", name_en="Grilled chicken", price=3000)
        Dish.objects.create(restaurant=restaurant, name="Poulet épuisé", name_en="Unavailable chicken", price=2500,
                            availability="unavailable")
        result = self.client.post(reverse("business:discover_assistant"), {
            "question": "Chicken in Douala", "sector": "resto", "country": "CM",
        }, HTTP_ACCEPT_LANGUAGE="en")
        self.assertContains(result, "Grilled chicken")
        self.assertNotContains(result, "Unavailable chicken")

    def test_contact_assistant_previews_and_uses_only_the_published_offer_number(self):
        url = reverse("business:offer_contact_assistant", args=[self.business.public_slug, self.offer.pk])
        response = self.client.post(url, {"intent": "quote", "details": "Repas végétariens", "quantity": 30, "location": "Yaba"})
        self.assertContains(response, "Relis ton message")
        self.assertContains(response, "Repas végétariens")
        token = response.context["preview_token"]
        redirect_response = self.client.post(url, {"preview_token": token, "number": "+33100000000"})
        target = urlsplit(redirect_response["Location"])
        self.assertEqual((target.hostname, target.path), ("wa.me", "/2348031234567"))
        self.assertIn("Repas végétariens", parse_qs(target.query)["text"][0])
        self.assertEqual(self.client.post(url, {"preview_token": token + "x"}).status_code, 404)
        self.offer.is_active = False
        self.offer.save(update_fields=["is_active"])
        self.assertEqual(self.client.post(url, {"preview_token": token}).status_code, 404)

    def test_dashboard_prioritizes_incomplete_public_offers_for_the_owner(self):
        urgent = self.business.catalog_items.create(title="Offre à compléter en premier")
        self.business.catalog_items.create(title="Offre masquée", is_active=False)
        self.client.force_login(self.owner)
        url = reverse("dashboard:index", query={"espace": "prestataire", "business": self.business.pk})
        response = self.client.get(url)
        self.assertContains(response, "Offres à compléter en priorité")
        first, *_ = response.context["visibility"]["priorities"]["offers"]
        self.assertEqual(first["url"], reverse("business:catalog_item_edit", args=[self.business.pk, urgent.pk]))
        self.assertNotContains(response, "Offre masquée")
        other = get_user_model().objects.create_user(username="assistant-other")
        self.client.force_login(other)
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_public_entry_points_link_to_the_relevant_assistant(self):
        assistant = reverse("business:discover_assistant")
        for route in ("home", "business:provider_directory", "business:geo_index", "products_services"):
            with self.subTest(route=route):
                self.assertContains(self.client.get(reverse(route)), assistant)
        for route, sector in (("restaurant_directory", "resto"), ("auto:liste_vehicules", "auto"),
                              ("immobilier:liste_biens", "immobilier")):
            with self.subTest(route=route):
                self.assertContains(self.client.get(reverse(route)), f"{assistant}?sector={sector}")
        geo_url = reverse("business:geo_landing", args=["lagos", "restaurants"], query={"country": "NG"})
        self.assertContains(self.client.get(geo_url), f"{assistant}?sector=resto&amp;country=NG&amp;city=Lagos")

    @patch("business.assistant_views._can_parse_with_ai", return_value=False)
    def test_search_prefers_matching_offer_then_company_for_a_company_query(self, quota):
        oasis = BusinessProfile.objects.create(owner=self.owner, name="Oasis Lounge Bafoussam", module="resto",
                                               country="Cameroun", city="Bafoussam", whatsapp="+237699000001")
        item = oasis.catalog_items.create(title="Milkshake", item_type="menu", price_label="3 000 XAF")
        boosted = BusinessProfile.objects.create(owner=self.owner, name="Autre café", module="resto", country="Cameroun",
                                                 city="Bafoussam", boost_expires_at=timezone.now() + timedelta(days=1))
        noise = boosted.catalog_items.create(title="Jus frais", description="À déguster après un milkshake.", item_type="menu", order=0)
        hidden = oasis.catalog_items.create(title="Milkshake secret", item_type="menu", is_active=False)
        url = reverse("business:discover_assistant")
        filters = {"country": "CM", "city": "BAFOUSSAM"}
        response = self.client.post(url, {**filters, "question": "MiLKsHaKe à Bafoussam"})
        self.assertEqual([offer["url"] for offer in response.context["offers"]], [offer_path(oasis.public_slug, item.pk), offer_path(boosted.public_slug, noise.pk)])
        self.assertContains(response, "3 000 F CFA")
        self.assertContains(response, "/whatsapp/?lang=fr")
        redirect_response = self.client.get(response.context["offers"][0]["contact_url"], HTTP_SEC_PURPOSE="prefetch")
        destination = urlsplit(redirect_response["Location"])
        self.assertEqual((destination.hostname, destination.path), ("wa.me", "/237699000001"))
        message = parse_qs(destination.query)["text"][0]
        self.assertIn("Bonjour, j’ai vu votre offre « Milkshake » sur E-Shelle. Est-elle disponible ?", message)
        self.assertIn(offer_path(oasis.public_slug, item.pk), message)
        self.assertFalse(oasis.lead_events.filter(source="catalogue_whatsapp").exists())
        self.assertNotContains(response, hidden.title)
        self.assertEqual(self.client.get(offer_path(oasis.public_slug, hidden.pk)).status_code, 404)
        company = self.client.post(url, {**filters, "question": "Oasis Lounge"})
        self.assertEqual(company.context["result_groups"][0]["rows"][0]["url"], oasis.get_absolute_url())
        self.assertFalse(company.context["result_groups"][0]["is_offer"])
        equal = boosted.catalog_items.create(title="Milkshake", item_type="menu")
        response = self.client.post(url, {**filters, "question": "Milkshake"})
        self.assertEqual(response.context["offers"][0]["url"], offer_path(boosted.public_slug, equal.pk))

    @patch("business.assistant_views._can_parse_with_ai", return_value=False)
    def test_accent_independent_service_search_and_english_quote_link(self, quota):
        shop = BusinessProfile.objects.create(owner=self.owner, name="Atelier Couture", module="services",
                                              country="Canada", city="Montréal", whatsapp="+15145550123")
        offer = shop.catalog_items.create(title="Retouche de vêtements", title_en="Clothing alterations",
                                          item_type="service", price_label="Sur devis")
        url = reverse("business:discover_assistant")
        self.assertContains(self.client.post(url, {"question": "vEtEmEnTs", "country": "CA", "city": "MONTREAL"}),
                            offer_path(shop.public_slug, offer.pk))
        contact = reverse("whatsapp_commerce:catalogue_offer_whatsapp", args=[shop.public_slug, offer.pk], query={"lang": "en"})
        redirect_response = self.client.get(contact)
        destination = urlsplit(redirect_response["Location"])
        self.assertEqual((destination.hostname, destination.path), ("wa.me", "/15145550123"))
        message = parse_qs(destination.query)["text"][0]
        self.assertIn("Clothing alterations", message)
        self.assertIn("Could you send me a quote?", message)
        self.assertIn(offer_path(shop.public_slug, offer.pk), message)
        self.client.force_login(self.owner)
        report = self.client.get(reverse("whatsapp_commerce:offer_report", args=[shop.pk]))
        row = report.context["items"][0]
        self.assertEqual((row.click_count, row.conversation_count), (1, 0))
        editor = self.client.get(reverse("business:catalog_item_edit", args=[shop.pk, offer.pk]))
        self.assertContains(editor, "Copier le lien de cette offre")
        self.assertContains(editor, "Voir mon offre publique")
        self.assertContains(editor, f'data-offer-url="https://e-shelle.com{offer_path(shop.public_slug, offer.pk)}"')
        self.assertNotContains(editor, "Renseigner le prix et sa devise si connus")
