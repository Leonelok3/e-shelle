import json
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from .models import BusinessCatalogItem, BusinessProfile


@override_settings(SECURE_SSL_REDIRECT=False)
class ProfileTranslationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = get_user_model().objects.create_user(username="profile-translator")

    def setUp(self):
        self.url = reverse("business:suggest_profile_english")
        self.client.force_login(self.owner)

    def test_widget_is_available_on_creation_and_editing(self):
        profile = BusinessProfile.objects.create(owner=self.owner, name="Cuisine de Yaba")
        self.assertContains(self.client.get(reverse("business:onboarding")), self.url)
        edit_url = reverse("business:business_edit", args=[profile.pk])
        response = self.client.get(edit_url, HTTP_ACCEPT_LANGUAGE="en")
        self.assertContains(response, self.url)
        self.assertContains(response, "Suggest English wording with AI")
        self.assertContains(response, 'name="whatsapp" value="" type="tel" required')

    def test_owner_forms_require_a_valid_explicit_whatsapp_number(self):
        data = {"name": "Studio local", "country": "CM", "city": "Douala", "phone": "+237222123456"}
        for whatsapp in ("", "https://example.test", "+237 68"):
            response = self.client.post(reverse("business:onboarding"), {**data, "whatsapp": whatsapp})
            self.assertContains(response, "Renseigne un numéro WhatsApp valide")
        self.assertFalse(BusinessProfile.objects.filter(owner=self.owner).exists())

        profile = BusinessProfile.objects.create(owner=self.owner, **{**data, "country": "Cameroun"}, whatsapp="+237680625082")
        response = self.client.post(reverse("business:business_edit", args=[profile.pk]), data, HTTP_ACCEPT_LANGUAGE="en")
        self.assertContains(response, "Enter a valid WhatsApp number")
        profile.refresh_from_db()
        self.assertEqual(profile.whatsapp, "+237680625082")

    @patch("business.profile_translation.cache.add", return_value=True)
    @patch("business.profile_translation.call_llm", return_value='{"description":"Local services for every business."}')
    def test_generated_english_profile_displays_and_uses_the_saved_whatsapp_number(self, llm, reserve):
        description = "Services locaux pour les entreprises."
        number = "+237 680 625 082"
        suggestions = self.client.post(self.url, {"description": description, "whatsapp": number}).json()["suggestions"]
        self.assertEqual(json.loads(llm.call_args.args[1]), {"description": description})

        response = self.client.post(reverse("business:onboarding"), {
            "name": "Studio local", "module": "services", "country": "CM", "city": "Douala",
            "phone": "+237222123456", "whatsapp": number, "description": description, **suggestions,
        })
        self.assertEqual(response.status_code, 302)
        profile = BusinessProfile.objects.get(owner=self.owner)
        self.assertEqual(profile.whatsapp, "+237680625082")
        profile.catalog_items.create(title="Service")

        visitor = Client()
        form_url = reverse("business:whatsapp_consent", args=[profile.public_slug], query={"lang": "en"})
        english = visitor.get(profile.get_absolute_url(), {"lang": "en"}, HTTP_ACCEPT_LANGUAGE="fr")
        self.assertContains(english, "Local services for every business.")
        self.assertContains(english, "WhatsApp <bdi dir=\"ltr\">+237680625082</bdi>")
        self.assertContains(english, f'action="{form_url}"')
        french = visitor.get(profile.get_absolute_url(), {"lang": "fr"})
        self.assertContains(french, "WhatsApp <bdi dir=\"ltr\">+237680625082</bdi>")

        click = visitor.post(form_url, {"phone": "+237699000077", "consent_service": "on"}, HTTP_ACCEPT_LANGUAGE="fr")
        self.assertEqual(click.status_code, 302)
        target = urlsplit(click.url)
        self.assertEqual((target.netloc, target.path), ("wa.me", "/237680625082"))
        self.assertTrue(parse_qs(target.query)["text"][0].startswith("Hello Studio local"))

    @patch("business.profile_translation.cache.add", return_value=True)
    @patch("business.profile_translation.call_llm")
    def test_returns_english_drafts_without_creating_a_profile(self, llm, reserve):
        llm.return_value = '{"promo_headline":"Fresh local meals", "description":"We deliver in Yaba."}'
        source = {"promo_headline": "Plats locaux frais", "description": "On livre à Yaba."}
        response = self.client.post(self.url, {**source, "phone": "+2348031234567"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["suggestions"], {
            "promo_headline_en": "Fresh local meals", "description_en": "We deliver in Yaba.",
        })
        self.assertEqual(json.loads(llm.call_args.args[1]), source)
        self.assertFalse(BusinessProfile.objects.filter(owner=self.owner).exists())

    @patch("business.profile_translation.cache.add", return_value=True)
    @patch("business.profile_translation.call_llm", return_value='{"promo_headline":"Hello"}')
    def test_rejects_invalid_provider_data(self, llm, reserve):
        response = self.client.post(self.url, {"description": "Bienvenue"})
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {"error": "unavailable"})

    @patch("business.profile_translation.cache.add", return_value=False)
    @patch("business.profile_translation.call_llm")
    def test_rejects_empty_oversized_and_throttled_requests(self, llm, reserve):
        self.assertEqual(self.client.post(self.url).status_code, 400)
        self.assertEqual(self.client.post(self.url, {"promo_headline": "a" * 141}).status_code, 400)
        self.assertEqual(self.client.post(self.url, {"promo_headline": "Bienvenue"}).status_code, 429)
        llm.assert_not_called()

    def test_requires_login_post_and_csrf(self):
        self.assertEqual(Client().post(self.url, {"description": "Bienvenue"}).status_code, 302)
        self.assertEqual(self.client.get(self.url).status_code, 405)
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.owner)
        self.assertEqual(csrf_client.post(self.url, {"description": "Bienvenue"}).status_code, 403)

    @patch("business.profile_translation.cache.add", return_value=True)
    @patch("business.profile_translation.call_llm", return_value='{"title":"Fresh okra stew"}')
    def test_catalogue_create_edit_and_translation(self, llm, reserve):
        profile = BusinessProfile.objects.create(owner=self.owner, name="Cuisine de Yaba")
        item = BusinessCatalogItem.objects.create(business=profile, title="Sauce gombo fraîche")
        for path in (reverse("business:catalog_manage", args=[profile.pk]),
                     reverse("business:catalog_item_edit", args=[profile.pk, item.pk])):
            self.assertContains(self.client.get(path), 'data-fields="title description"')
        response = self.client.post(self.url, {"title": item.title})
        self.assertEqual(response.json()["suggestions"], {"title_en": "Fresh okra stew"})
        item.refresh_from_db()
        self.assertEqual(item.title_en, "")
