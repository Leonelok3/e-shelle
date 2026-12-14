from hashlib import sha256
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

from allauth.socialaccount.internal.statekit import STATES_SESSION_KEY
from django.contrib.auth import get_user_model
from django.contrib.staticfiles import finders
from django.db import DatabaseError
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import BusinessProfile
from .oasis_showcase import OASIS_SLUG


@override_settings(
    SECURE_SSL_REDIRECT=False, SITE_URL="https://e-shelle.com",
    LANGUAGES=[("fr", "Français"), ("en", "English")],
)
class HomeListingTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = get_user_model().objects.create_user(username="home-merchant", password="home-test-only-23")
        cls.oasis = BusinessProfile.objects.create(
            owner=cls.owner, name="Oasis Lounge Bafoussam", public_slug=OASIS_SLUG,
            module="resto", country="Cameroun", city="Bafoussam", whatsapp="+237699000001",
        )
        cls.oasis.catalog_items.create(title="Plat de la maison", title_en="House special", item_type="menu")

    def test_home_reuses_shared_asset_urls_and_omits_lesson_assets(self):
        home = self.client.get(reverse("home"))
        pricing = self.client.get(reverse("tarifs"))
        for asset in ("css/eshelle.css", "css/eshelle-premium.css", "js/eshelle.js"):
            version = sha256(Path(finders.find(asset)).read_bytes()).hexdigest()[:12]
            url = f"/static/{asset}?v={version}"
            self.assertContains(home, url)
            self.assertContains(pricing, url)
        for asset in ("css/langues.css", "css/lesson_engine.css", "js/lesson_engine.js"):
            self.assertNotContains(home, f"/static/{asset}")
            self.assertContains(pricing, f"/static/{asset}")

    def test_home_uses_live_listing_merchant_number_and_real_free_limits(self):
        response = self.client.get(reverse("home"))
        self.assertContains(response, "Ton commerce en ligne, tes clients sur WhatsApp.")
        self.assertContains(response, "Crée une fiche publique pour tes produits, ton menu ou tes services.")
        self.assertContains(response, f"{BusinessProfile.FREE_VISIBILITY_DAYS} jours de visibilité gratuite, jusqu’à 5 offres")
        self.assertContains(response, "Compte requis.")
        self.assertContains(response, "Plat de la maison")
        self.assertContains(response, "Prix sur demande")
        self.assertContains(response, self.oasis.get_absolute_url())
        self.assertContains(response, "https://wa.me/237699000001?")
        self.assertContains(response, 'rel="canonical" href="https://e-shelle.com/"')
        self.assertEqual(self.client.get(self.oasis.get_absolute_url()).status_code, 200)

    def test_recent_carousel_lists_newest_public_profiles_with_direct_links(self):
        newest = BusinessProfile.objects.create(
            owner=self.owner, name="Atelier test récent", public_slug="atelier-test-recent",
            module="services", country="Cameroun", city="Douala",
        )
        draft = BusinessProfile.objects.create(
            owner=self.owner, name="Fiche test invisible", public_slug="fiche-test-invisible",
            module="services", country="Cameroun", is_active=False,
        )

        home = self.client.get(reverse("home"))
        self.assertEqual(home.status_code, 200)
        html = home.content.decode()
        start = html.index('aria-labelledby="recent-listings-title"')
        section = html[start:html.index("</section>", start)]
        self.assertLess(start, html.index('id="steps-title"'))
        self.assertLess(section.index(newest.name), section.index(self.oasis.name))
        self.assertIn(f'href="{newest.get_absolute_url()}" aria-label="Voir la fiche de {newest.name}"', section)
        self.assertNotIn(draft.name, section)
        self.assertNotIn(draft.get_absolute_url(), section)

    def test_switch_language_and_search_across_countries(self):
        self.client.post(reverse("set_language"), {"next": reverse("home"), "language": "en"})
        response = self.client.get(reverse("home"), HTTP_ACCEPT_LANGUAGE="fr-CA")
        self.assertContains(response, '<html lang="en"')
        self.assertContains(response, "Your business online. Your customers on WhatsApp.")
        self.assertContains(response, "Create a public listing for your products, menu or services.")
        self.assertContains(response, "Open the public listing")
        self.assertContains(response, "House special")
        self.assertContains(response, "Business listings, WhatsApp Business and AI assistant")
        self.assertNotContains(response, 'hreflang="en"')
        directory = self.client.get(reverse("business:provider_directory"), {"country": "CM", "city": "Bafoussam"})
        self.assertContains(directory, self.oasis.name)
        self.assertContains(directory, 'country=CM&amp;city=Bafoussam')

    def test_home_country_shortcuts_count_only_published_listings_and_open_the_directory(self):
        for country, slug, active in (
            ("Cameroon", "douala-workshop", True),
            ("TG", "lome-caterer", True),
            ("CA", "montreal-caterer", True),
            ("France", "private-paris-listing", False),
            (" France ", "legacy-france-location", True),
        ):
            BusinessProfile.objects.create(
                owner=self.owner, name=slug, country=country, public_slug=slug, is_active=active,
            )
        cameroon_url = reverse("business:provider_country", args=["cm"])
        togo_url = reverse("business:provider_country", args=["tg"])
        canada_url = reverse("business:provider_country", args=["ca"])

        for lang, cameroon, plural, singular in (
            ("fr", "Cameroun", "2 fiches publiées", "1 fiche publiée"),
            ("en", "Cameroon", "2 published listings", "1 published listing"),
        ):
            with self.subTest(lang=lang):
                headers = {"HTTP_ACCEPT_LANGUAGE": lang}
                home = self.client.get(reverse("home"), **headers)
                self.assertEqual(home.context["home_country_directories"], [
                    {"label": cameroon, "url": cameroon_url, "count": 2},
                    {"label": "Togo", "url": togo_url, "count": 1},
                ])
                self.assertContains(home, plural)
                self.assertContains(home, singular)
                self.assertContains(home, 'href="#home-countries-title"')
                self.assertNotContains(home, f'href="{canada_url}"')
                self.assertEqual(self.client.get(canada_url, **headers).status_code, 404)
                for url, count in ((cameroon_url, 2), (togo_url, 1)):
                    self.assertContains(home, f'href="{url}"')
                    directory = self.client.get(url, **headers)
                    self.assertEqual(directory.context["page"].paginator.count, count)
                    self.assertTrue(directory.context["indexable"])

    def test_home_hides_country_shortcuts_when_no_listings_are_published(self):
        BusinessProfile.objects.filter(pk=self.oasis.pk).update(is_active=False)
        home = self.client.get(reverse("home"))
        self.assertNotContains(home, 'id="home-countries-title"')
        self.assertNotContains(home, 'href="#home-countries-title"')
        self.assertContains(home, f'href="{reverse("business:discover_assistant")}"')

    def test_when_live_listing_is_unavailable_the_public_demo_is_explicit(self):
        self.oasis.is_active = False
        self.oasis.save(update_fields=["is_active"])
        response = self.client.get(reverse("home"))
        self.assertContains(response, f'href="{reverse("home_listing_demo")}"')
        self.assertNotContains(response, self.oasis.get_absolute_url())
        demo = self.client.get(reverse("home_listing_demo"))
        self.assertContains(demo, "Exemple fictif")
        self.assertContains(demo, 'content="noindex, follow"')
        self.assertNotContains(demo, "https://wa.me/237699000001")

    def test_creation_continues_after_password_login_or_signup(self):
        target = reverse("business:onboarding", query={"plan": "free"})
        signup_url = reverse("accounts:register", query={"next": target})
        for lang, title, signin in (
            ("fr", "Créer ton compte pour publier ta fiche", "Déjà un compte ? Se connecter"),
            ("en", "Create your account to publish your listing", "Already have an account? Sign in"),
        ):
            with self.subTest(lang=lang):
                headers = {"HTTP_ACCEPT_LANGUAGE": lang}
                home = self.client.get(reverse("home"), **headers)
                self.assertContains(home, f'href="{signup_url}"', count=4)
                signup_page = self.client.get(signup_url, **headers)
                self.assertContains(signup_page, title)
                self.assertContains(signup_page, 'name="next"')
                self.assertContains(signup_page, signin, count=1)
                self.assertIn(signin, signup_page.content.decode().split("</form>", 1)[1])
                login_url = reverse("accounts:login") + "?next=/business/onboarding/%3Fplan%3Dfree"
                self.assertContains(signup_page, f'href="{login_url}"')
                login_page = self.client.get(login_url, **headers)
                self.assertEqual(login_page.context["next"], target)
                self.assertRedirects(self.client.post(login_url, {
                    "username": self.owner.username, "password": "home-test-only-23", "next": target,
                }, **headers), target)
                self.assertContains(self.client.get(reverse("home"), **headers), f'href="{target}"', count=4)
                self.client.logout()
                signup = self.client.post(signup_url, {
                    "username": f"home-new-merchant-{lang}", "email": f"merchant-{lang}@example.test",
                    "password1": "test-password-94", "password2": "test-password-94", "plan": "free", "next": target,
                }, **headers)
                self.assertRedirects(signup, target)
                self.client.logout()

    @override_settings(SOCIALACCOUNT_LOGIN_ON_GET=True, SOCIALACCOUNT_PROVIDERS={
        "google": {"APP": {"client_id": "local-test-client", "secret": "local-test-secret", "key": ""}},
    })
    def test_google_opens_with_the_internal_listing_destination(self):
        target = reverse("business:onboarding", query={"plan": "free"})
        google = reverse("google_login", query={"next": target})
        for route in ("accounts:register", "accounts:login"):
            for lang in ("fr", "en"):
                with self.subTest(route=route, lang=lang):
                    response = self.client.get(reverse(route, query={"next": target}), HTTP_ACCEPT_LANGUAGE=lang)
                    self.assertContains(response, f'href="{google}"')
                    start = self.client.get(google)
                    self.assertEqual(start.status_code, 302)
                    oauth_state = parse_qs(urlsplit(start["Location"]).query)["state"][0]
                    self.assertEqual(self.client.session[STATES_SESSION_KEY][oauth_state][0]["next"], target)

    @patch("business.assistant_views._can_parse_with_ai", return_value=False)
    def test_home_local_search_retains_filters_and_distinguishes_empty_states(self, ai):
        url = reverse("business:discover_assistant")
        for lang, link, no_match, no_area, error in (
            ("fr", "Trouver une offre avec l’IA", "Aucun résultat pour cette recherche. Essaie une autre ville ou élargis les filtres.",
             "Aucune fiche publiée dans cette zone pour le moment.", "La recherche est temporairement indisponible."),
            ("en", "Find an offer with AI", "No results for this search. Try another city or broaden your filters.",
             "No listings have been published in this area yet.", "Search is temporarily unavailable."),
        ):
            with self.subTest(lang=lang):
                headers = {"HTTP_ACCEPT_LANGUAGE": lang}
                home = self.client.get(reverse("home"), **headers)
                self.assertContains(home, f'<a class="es-home-text-link" href="{url}" data-cta="path-discover">{link} <span aria-hidden="true">→</span></a>', html=True)
                initial = self.client.get(url, **headers)
                for code in ("SN", "CM"):
                    self.assertContains(initial, f'<option value="{code}">')
                self.assertNotContains(initial, '<option value="CA">')
                self.assertNotContains(initial, no_match)
                self.assertNotContains(initial, no_area)
                payload = {"country": "CM", "city": "Bafoussam", "question": "Oasis"}
                match = self.client.post(url, payload, **headers)
                self.assertContains(match, self.oasis.name)
                self.assertContains(match, '<option value="CM" selected>')
                self.assertContains(match, 'value="Bafoussam"')
                missing = self.client.post(url, {**payload, "question": "Extraterrestre"}, **headers)
                self.assertContains(missing, no_match)
                self.assertNotContains(missing, no_area)
                senegal = self.client.post(url, {"country": "SN", "city": "Dakar", "district": "Plateau", "question": "Oasis"}, **headers)
                self.assertContains(senegal, no_area)
                self.assertContains(senegal, '<option value="SN" selected>')
                self.assertContains(senegal, 'value="Dakar"')
                self.assertContains(senegal, 'value="Plateau"')
                with patch("business.assistant_views.search_public_offers", side_effect=DatabaseError("test")):
                    failure = self.client.post(url, payload, **headers)
                self.assertContains(failure, error, status_code=503)
                self.assertNotContains(failure, no_area, status_code=503)

    def test_pricing_lists_creation_below_business_for_visitors_and_existing_owners(self):
        pricing = reverse("tarifs")
        for plan in ("free", "business"):
            with self.subTest(plan=plan):
                if plan == "business":
                    self.client.force_login(self.owner)
                page = self.client.get(pricing)
                target = reverse("business:onboarding", query={"plan": plan})
                self.assertContains(page, f'<a href="{target}" class="btn-plan btn-plan-create">Créer ma fiche</a>', html=True)
                content = page.content.decode()
                self.assertLess(content.index('class="btn-plan btn-plan-business"'), content.index('class="btn-plan btn-plan-create"'))
