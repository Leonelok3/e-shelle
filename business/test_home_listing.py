from urllib.parse import parse_qs, urlsplit

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import BusinessProfile
from .oasis_showcase import OASIS_SLUG


@override_settings(SECURE_SSL_REDIRECT=False, SITE_URL="https://e-shelle.com")
class HomeListingTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = get_user_model().objects.create_user(username="home-merchant", password="home-test-only-23")
        cls.oasis = BusinessProfile.objects.create(
            owner=cls.owner, name="Oasis Lounge Bafoussam", public_slug=OASIS_SLUG,
            module="resto", country="Cameroun", city="Bafoussam", whatsapp="+237699000001",
        )
        cls.oasis.catalog_items.create(title="Plat de la maison", title_en="House special", item_type="menu")

    def test_home_uses_live_listing_merchant_number_and_real_free_limits(self):
        response = self.client.get(reverse("home"))
        self.assertContains(response, "Fais découvrir ton entreprise et <em>vends sur WhatsApp.</em>")
        self.assertContains(response, f"{BusinessProfile.FREE_VISIBILITY_DAYS} jours de visibilité gratuite, jusqu’à 5 offres")
        self.assertContains(response, "Compte requis.")
        self.assertContains(response, "Plat de la maison")
        self.assertContains(response, "Prix sur demande")
        self.assertContains(response, self.oasis.get_absolute_url())
        self.assertContains(response, "https://wa.me/237699000001?")
        self.assertContains(response, 'rel="canonical" href="https://e-shelle.com/"')
        self.assertEqual(self.client.get(self.oasis.get_absolute_url()).status_code, 200)

    def test_switch_language_and_search_across_countries(self):
        self.client.post(reverse("set_language"), {"next": reverse("home"), "language": "en"})
        response = self.client.get(reverse("home"), HTTP_ACCEPT_LANGUAGE="fr-CA")
        self.assertContains(response, '<html lang="en"')
        self.assertContains(response, "Showcase your business and <em>sell on WhatsApp.</em>")
        self.assertContains(response, "See an example listing")
        self.assertContains(response, "House special")
        self.assertContains(response, "Share your business listing and sell on WhatsApp")
        self.assertNotContains(response, 'hreflang="en"')
        directory = self.client.get(reverse("business:provider_directory"), {"country": "CM", "city": "Bafoussam"})
        self.assertContains(directory, self.oasis.name)
        self.assertContains(directory, 'country=CM&amp;city=Bafoussam')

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
        login_url = self.client.get(target)["Location"]
        self.assertEqual(parse_qs(urlsplit(login_url).query)["next"], [target])
        login_page = self.client.get(login_url)
        self.assertContains(login_page, 'name="next"')
        self.assertContains(login_page, "next=/business/onboarding/%3Fplan%3Dfree")
        self.assertRedirects(self.client.post(reverse("accounts:login"), {
            "username": self.owner.username, "password": "home-test-only-23", "next": target,
        }), target)
        self.client.logout()
        signup_url = reverse("accounts:register", query={"next": target})
        self.assertContains(self.client.get(signup_url), 'name="next"')
        signup = self.client.post(signup_url, {
            "username": "home-new-merchant", "email": "merchant@example.test", "password1": "test-password-94",
            "password2": "test-password-94", "plan": "free", "next": target,
        })
        self.assertRedirects(signup, target)
