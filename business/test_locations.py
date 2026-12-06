from datetime import time, timedelta
from urllib.parse import urlparse

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from resto.models import City, Neighborhood, Restaurant

from .locations import COUNTRIES, RANKED_CITIES
from .models import BusinessProfile
from .services import ensure_business_for_object


@override_settings(SECURE_SSL_REDIRECT=False)
class BusinessLocationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = get_user_model().objects.create_user(username="international-provider")

    def setUp(self):
        self.client.force_login(self.owner)
        self.onboarding = reverse("business:onboarding")

    def test_form_requires_country_and_city_and_preserves_other_fields(self):
        response = self.client.post(self.onboarding, {"name": "Studio Abena", "phone": "+233241234567"})
        self.assertEqual(set(response.context["location_form"].errors), {"country", "city"})
        self.assertContains(response, 'value="Studio Abena"')
        self.assertFalse(BusinessProfile.objects.filter(owner=self.owner).exists())

    def test_country_city_picker_covers_the_full_country_list(self):
        self.assertEqual(set(RANKED_CITIES), {country["code"] for country in COUNTRIES})
        for code, cities in RANKED_CITIES.items():
            with self.subTest(country=code):
                self.assertLessEqual(len(cities), 10)
                self.assertEqual(len(cities), len(set(cities)))
        for code, city in (("CM", "Douala"), ("NG", "Lagos"), ("GH", "Accra"), ("CA", "Montréal"), ("FR", "Paris")):
            with self.subTest(country=code):
                self.assertEqual(len(RANKED_CITIES[code]), 10)
                self.assertIn(city, RANKED_CITIES[code])
        self.assertNotIn("Lagos", RANKED_CITIES["FR"])
        response = self.client.get(self.onboarding)
        self.assertContains(response, 'id="business-city-choice"')
        self.assertContains(response, "Saisir une autre ville")
        suggestions = response.context["location_form"].suggestions
        self.assertEqual(suggestions["cities"]["Nigeria"], RANKED_CITIES["NG"])
        self.assertIn("Bonamoussadi", suggestions["districts"]["Cameroun"]["Douala"])

    def test_english_onboarding_publishes_african_location_and_international_contact(self):
        form = self.client.get(self.onboarding, HTTP_ACCEPT_LANGUAGE="en")
        self.assertContains(form, "Select a country")
        self.assertContains(form, 'value="Nigeria"')
        self.assertNotContains(form, "Other countries and territories")
        response = self.client.post(self.onboarding, {
            "name": "Lagos Studio", "name_en": "Lagos Design Studio", "country": "NG",
            "city": "lagos", "district": "yaba", "phone": "+234 803 123 4567",
        }, HTTP_ACCEPT_LANGUAGE="en")
        self.assertEqual(response.status_code, 302)
        profile = BusinessProfile.objects.get(owner=self.owner)
        self.assertEqual((profile.country, profile.city, profile.district), ("Nigeria", "Lagos", "Yaba"))
        self.assertTrue(profile.free_visibility_pending)
        profile.catalog_items.create(title="Première offre")
        self.client.logout()
        page = self.client.get(profile.get_absolute_url(), HTTP_ACCEPT_LANGUAGE="en")
        self.assertContains(page, "Lagos Design Studio")
        self.assertContains(page, "Yaba, Lagos, Nigeria")
        contact = self.client.get(reverse("business:go_business", args=[profile.pk, "whatsapp"]))
        self.assertEqual(urlparse(contact.url).path, "/2348031234567")

    def test_new_profiles_offer_african_countries_and_portuguese_in_both_interfaces(self):
        for language in ("fr", "en"):
            with self.subTest(language=language):
                response = self.client.get(self.onboarding, HTTP_ACCEPT_LANGUAGE=language)
                choices = dict(response.context["location_form"].fields["country"].choices)
                self.assertEqual(len(choices) - 1, 44)
                for country in ("Angola", "Cap-Vert", "Guinée-Bissau", "Mozambique", "Sao Tomé-et-Principe"):
                    self.assertIn(country, choices)
                for country in ("Canada", "Brésil", "Portugal", "Algérie", "Comores", "Maroc", "Soudan"):
                    self.assertNotIn(country, choices)
                self.assertContains(response, 'value="pt"')
                self.assertContains(response, "Português")
                self.assertIn("Luanda", response.context["location_form"].suggestions["cities"]["Angola"])
        for blocked in ("CA", "Morocco", "SO"):
            response = self.client.post(self.onboarding, {
                "name": "Studio", "phone": "+244923123456", "country": blocked, "city": "Cidade",
            })
            self.assertIn("country", response.context["location_form"].errors)
            self.assertFalse(BusinessProfile.objects.filter(owner=self.owner).exists())
        response = self.client.post(self.onboarding, {
            "name": "Estúdio Luanda", "phone": "+244923123456", "country": "AO",
            "city": "luanda", "district": "Maianga", "language": "pt",
        })
        self.assertEqual(response.status_code, 302)
        business = BusinessProfile.objects.get(owner=self.owner)
        self.assertEqual((business.country, business.city, business.district, business.language),
                         ("Angola", "Luanda", "Maianga", BusinessProfile.Language.PORTUGUESE))

    def test_edit_keeps_an_existing_diaspora_country_and_uses_a_custom_city(self):
        profile = BusinessProfile.objects.create(
            owner=self.owner, module="services", name="Studio Abena", city="Ottawa", country="Canada",
        )
        url = reverse("business:business_edit", args=[profile.pk])
        response = self.client.get(url)
        self.assertIn("Canada", dict(response.context["location_form"].fields["country"].choices))
        response = self.client.post(url, {
            "module": profile.module, "name": profile.name, "phone": "+1 613 555 0100",
            "country": "CA", "city": "Pembroke", "district": "", "language": "pt",
        })
        self.assertEqual(response.status_code, 302)
        profile.refresh_from_db()
        self.assertEqual((profile.country, profile.city, profile.district, profile.language), ("Canada", "Pembroke", "", "pt"))
        response = self.client.post(url, {
            "module": profile.module, "name": profile.name, "phone": profile.phone,
            "country": "FR", "city": "Paris", "district": "",
        })
        self.assertIn("country", response.context["location_form"].errors)
        profile.refresh_from_db()
        self.assertEqual(profile.country, "Canada")

    def test_preserves_an_existing_unlisted_country_when_updating_other_fields(self):
        profile = BusinessProfile.objects.create(
            owner=self.owner, module="services", name="Old profile", country="Former label", city="",
        )
        response = self.client.post(reverse("business:business_edit", args=[profile.pk]), {
            "module": profile.module, "name": "New name", "phone": "+33 612 345 678",
            "country": profile.country, "city": "",
        })
        self.assertEqual(response.status_code, 302)
        profile.refresh_from_db()
        self.assertEqual((profile.name, profile.country, profile.city), ("New name", "Former label", ""))

    def test_public_directory_distinguishes_countries_with_the_same_city_name(self):
        for country, name in (("France", "Paris France"), ("États-Unis", "Paris Texas")):
            BusinessProfile.objects.create(
                owner=self.owner, module="services", name=name, city="Paris", country=country,
            )
        response = self.client.get(reverse("business:provider_directory"), {"country": "US", "city": "Paris"})
        self.assertContains(response, "Paris Texas")
        self.assertNotContains(response, "Paris France")

    def test_products_page_accepts_country_names_and_displays_localized_countries(self):
        for country, name in (("Cameroun", "Studio Douala"), ("Canada", "Studio Québec")):
            profile = BusinessProfile.objects.create(
                owner=self.owner, module="services", name=name, country=country,
            )
            profile.catalog_items.create(title=f"Offer for {name}", is_active=True)
        response = self.client.get(reverse("products_services"), {"pays": "Cameroon"}, HTTP_ACCEPT_LANGUAGE="en")
        self.assertEqual(response.context["selected_country"], "CM")
        self.assertContains(response, "Offer for Studio Douala")
        self.assertNotContains(response, "Offer for Studio Québec")

    def test_provider_catalogue_keeps_offer_location_and_ownership_through_a_move(self):
        response = self.client.post(self.onboarding, {
            "name": "Atelier Amina", "module": "services", "country": "NG", "city": "Lagos",
            "district": "Yaba", "phone": "+2348031234567",
        })
        self.assertEqual(response.status_code, 302)
        profile = BusinessProfile.objects.get(owner=self.owner)
        catalog_url = reverse("business:catalog_manage", args=[profile.pk])
        self.assertContains(self.client.get(catalog_url), "Yaba, Lagos, Nigeria")

        other_owner = get_user_model().objects.create_user(username="other-catalogue-provider")
        other = BusinessProfile.objects.create(
            owner=other_owner, module="services", name="Autre atelier", country="Nigeria",
            city="Lagos", district="Ikeja",
        )
        other_item = other.catalog_items.create(title="Panier d’Ikeja")
        response = self.client.post(catalog_url, {
            "title": "Panier de Yaba", "price_label": "15 EUR", "business": other.pk,
            "country": "France", "city": "Paris", "district": "Belleville",
        })
        item = profile.catalog_items.get()
        self.assertRedirects(response, reverse("business:first_results", args=[profile.pk], query={"offer": item.pk}))
        self.assertEqual(item.title, "Panier de Yaba")
        self.assertEqual(other.catalog_items.get().pk, other_item.pk)
        foreign_edit = reverse("business:catalog_item_edit", args=[profile.pk, other_item.pk])
        self.assertEqual(self.client.get(foreign_edit).status_code, 404)

        marketplace = reverse("products_services")
        lagos = {"pays": "NG", "city": "Lagos", "district": "Yaba", "categorie": "Produit"}
        offers = self.client.get(marketplace, lagos, HTTP_ACCEPT_LANGUAGE="en")
        self.assertContains(offers, item.title)
        self.assertNotContains(offers, other_item.title)
        offer_path = reverse("whatsapp_commerce:catalogue_offer", args=[profile.public_slug, item.pk])
        foreign_offer_path = reverse("whatsapp_commerce:catalogue_offer", args=[other.public_slug, item.pk])
        self.assertContains(offers, offer_path)
        self.assertEqual(self.client.head(offer_path).status_code, 200)
        item.refresh_from_db()
        self.assertEqual(item.views_count, 0)
        self.assertContains(self.client.get(offer_path), "Yaba, Lagos, Nigeria")
        item.refresh_from_db()
        self.assertEqual(item.views_count, 1)
        self.assertEqual(self.client.get(foreign_offer_path).status_code, 404)

        edit = reverse("business:business_edit", args=[profile.pk])
        response = self.client.post(edit, {
            "name": profile.name, "module": profile.module, "country": "GH", "city": "Accra",
            "phone": "+233241234567",
        })
        self.assertEqual(response.status_code, 302)
        profile.refresh_from_db()
        self.assertEqual(profile.district, "")
        response = self.client.post(edit, {
            "name": profile.name, "module": profile.module, "country": "GH", "city": "Accra",
            "district": "Osu", "phone": "+233241234567",
        })
        self.assertEqual(response.status_code, 302)
        self.client.logout()

        self.assertContains(self.client.get(offer_path), "Osu, Accra, Ghana")
        self.assertNotContains(self.client.get(marketplace, lagos), item.title)
        accra = {"pays": "GH", "city": "Accra", "district": "Osu"}
        self.assertContains(self.client.get(marketplace, accra), item.title)

    def test_marketplace_excludes_inactive_items_and_expired_profiles_with_or_without_filters(self):
        profile = BusinessProfile.objects.create(
            owner=self.owner, module="services", name="Boutique de Montréal", country="Canada",
            city="Montréal", district="Saint-Michel",
        )
        visible = profile.catalog_items.create(title="Article public")
        inactive = profile.catalog_items.create(title="Article masqué", is_active=False)
        marketplace = reverse("products_services")
        filters = {"country": "CA", "city": profile.city, "district": profile.district}
        self.assertContains(self.client.get(marketplace, filters), visible.title)
        self.assertNotContains(self.client.get(marketplace, filters), inactive.title)

        BusinessProfile.objects.filter(pk=profile.pk).update(free_visibility_expires_at=timezone.now() - timedelta(days=1))
        for query in ({}, filters):
            with self.subTest(query=query):
                self.assertNotContains(self.client.get(marketplace, query), visible.title)

    def test_linked_sector_preserves_full_location_and_does_not_reapply_a_legacy_city_after_a_move(self):
        city = City.objects.create(name="Douala")
        district = Neighborhood.objects.create(city=city, name="Makepe")
        restaurant = Restaurant.objects.create(
            owner=self.owner, name="Table des voyageurs", city=city, neighborhood=district, address="Douala",
            opening_time=time(10), closing_time=time(22),
        )
        profile = ensure_business_for_object(restaurant, "resto")
        self.assertEqual((profile.country, profile.city, profile.district), ("Cameroun", "Douala", "Makepe"))

        profile = ensure_business_for_object(restaurant, "resto", {
            "country": "Nigeria", "city": "Lagos", "district": "Yaba",
        })
        restaurant.name = "Nouvelle Table des voyageurs"
        restaurant.save(update_fields=["name"])
        profile.refresh_from_db()
        self.assertEqual(profile.name, restaurant.name)
        self.assertEqual((profile.country, profile.city, profile.district), ("Nigeria", "Lagos", "Yaba"))

    def test_restaurant_filters_are_localized_and_use_country_before_city(self):
        for country, name in (("France", "Bistro Paris France"), ("Canada", "Bistro Paris Ontario")):
            BusinessProfile.objects.create(
                owner=self.owner, module="resto", name=name, city="Paris", country=country,
            )
        response = self.client.get(reverse("restaurant_directory"), {"country": "CA", "city": "Paris"},
                                   HTTP_ACCEPT_LANGUAGE="en")
        self.assertContains(response, "Restaurants in Paris")
        self.assertContains(response, "All countries")
        self.assertContains(response, "Bistro Paris Ontario")
        self.assertNotContains(response, "Bistro Paris France")

    def test_local_service_page_keeps_country_with_an_accented_city(self):
        for country, name in (("France", "Restaurant Quebec France"), ("Canada", "Restaurant Quebec Canada")):
            BusinessProfile.objects.create(
                owner=self.owner, module="resto", name=name, city="Québec", country=country,
            )
        url = reverse("business:geo_landing", args=["quebec", "restaurants"], query={"country": "CA"})
        response = self.client.get(url)
        self.assertEqual(response.context["city_name"], "Québec")
        self.assertContains(response, "Restaurant Quebec Canada")
        self.assertNotContains(response, "Restaurant Quebec France")

    def test_home_presents_africa_and_the_diaspora_in_both_languages(self):
        for language, expected in (("fr", "entreprises d’Afrique et de la diaspora"),
                                   ("en", "businesses across Africa and the diaspora")):
            with self.subTest(language=language):
                response = self.client.get(reverse("home"), HTTP_ACCEPT_LANGUAGE=language)
                self.assertContains(response, expected)
