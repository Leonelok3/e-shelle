import re
from html import escape, unescape
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import polib
from django.conf import settings
from django.contrib.auth import get_user_model
from django.template.base import Lexer, TokenType
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from django.utils.cache import has_vary_header
from django.utils.text import unescape_string_literal
from django.utils.translation import gettext, override

from business.models import BusinessProfile
from whatsapp_agent.models import Campagne
from whatsapp_commerce.models import BusinessWhatsAppConnection


@override_settings(SECURE_SSL_REDIRECT=False, LANGUAGES=[("fr", "Français"), ("en", "English")])
class SiteLanguageTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = get_user_model().objects.create_user(username="language-owner", password="test-language-1234")
        cls.business = BusinessProfile.objects.create(
            owner=cls.owner, name="Atelier Kora", country="CM", city="Douala",
            description="Présentation originale du commerçant.",
            plan=BusinessProfile.Plan.BUSINESS, subscription_expires_at=timezone.now() + timezone.timedelta(days=20),
            activation_status=BusinessProfile.ActivationStatus.ACTIVE, whatsapp="+237699000001",
        )
        cls.offer = cls.business.catalog_items.create(
            title="Objets du quartier", description="Description originale de l’offre.", price_label="5000 FCFA",
        )

    def switch(self, client, language, url):
        page = client.get(url)
        html = page.content.decode()
        action = reverse("set_language")
        self.assertIn(f'action="{action}"', html)
        self.assertIn(f'name="language" value="{language}"', html)
        self.assertIn(f'name="next" value="{escape(url)}"', html)
        csrf = client.cookies[settings.CSRF_COOKIE_NAME].value
        response = client.post(action, {"language": language, "next": url, "csrfmiddlewaretoken": csrf})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(client.cookies[settings.LANGUAGE_COOKIE_NAME].value, language)
        return response

    def assert_language(self, response, language):
        self.assertEqual(response.headers["Content-Language"], language)
        self.assertRegex(response.content.decode(response.charset), rf'<html\b[^>]*\blang="{language}"')
        self.assertTrue(has_vary_header(response, "Cookie"))
        self.assertTrue(has_vary_header(response, "Accept-Language"))

    @override_settings(LANGUAGES=[("fr", "Français")])
    def test_site_ignores_english_urls_headers_cookies_and_switches(self):
        self.business.description_en = "English text retained in storage."
        self.business.save(update_fields=["description_en"])
        client = self.client
        client.cookies[settings.LANGUAGE_COOKIE_NAME] = "en"
        home = client.get(reverse("home"), HTTP_ACCEPT_LANGUAGE="en-US,pt")
        self.assert_language(home, "fr")
        self.assertNotContains(home, 'name="language" value="en"')

        path = self.business.get_absolute_url()
        page = client.get(path, {"lang": "en"})
        self.assert_language(page, "fr")
        self.assertContains(page, self.business.description)
        self.assertNotContains(page, self.business.description_en)
        self.assertNotContains(page, 'hreflang="en"')
        attempted_switch = client.post(reverse("set_language"), {"language": "en", "next": path})
        self.assertRedirects(attempted_switch, path, fetch_redirect_response=False)
        self.assertNotIn(settings.LANGUAGE_COOKIE_NAME, attempted_switch.cookies)

        client.force_login(self.owner)
        edit = reverse("business:business_edit", args=[self.business.pk])
        self.assertNotContains(client.get(edit), 'name="description_en"')
        response = client.post(edit, {
            "name": self.business.name, "phone": self.business.whatsapp, "whatsapp": self.business.whatsapp,
            "description": "Présentation française modifiée.",
        })
        self.assertEqual(response.status_code, 302)
        self.business.refresh_from_db()
        self.assertEqual(self.business.description_en, "English text retained in storage.")

    def test_public_pages_and_whatsapp_drafts_follow_the_real_selector(self):
        client = Client(enforce_csrf_checks=True)
        campaigns = reverse("message_campaigns_landing")
        screens = (
            ("home", ("Créer ma fiche gratuite", "Ton commerce en ligne"), ("Create my free listing", "Your business online")),
            ("message_campaigns_landing", ("Parler de ma campagne", "Aperçu SMS"), ("Talk about my campaign", "SMS preview")),
            ("shop_landing", ("Robe en wax", "Créer ma boutique gratuite"), ("Wax-print dress", "Create my free shop")),
            ("boutique:index", ("Explorer les ressources", "Appliquer les filtres"), ("Browse resources", "Apply filters")),
            ("restaurant_landing", ("Crée ta fiche", "Trouver un restaurant"), ("Create your profile", "Find a restaurant")),
            ("resto:restaurant_list", ("Rechercher un restaurant", "Filtres"), ("Search for a restaurant", "Filters")),
            ("resto:register", ("Inscrivez votre restaurant", "Créer mon restaurant gratuitement"), ("List your restaurant", "List my restaurant for free")),
            ("tarifs", ("Comparer les forfaits", "Choisir Business"), ("Compare plans", "Choose Business")),
            ("accounts:register", ("Créer mon compte gratuitement", "Mot de passe"), ("Create my free account", "Password")),
            ("accounts:login", ("Se connecter", "Connexion sécurisée"), ("Sign in", "Secure sign-in")),
        )
        drafts = {
            "fr": [
                "Bonjour, je veux parler d’une campagne publicitaire WhatsApp ou SMS E-Shelle.",
                "Bonjour, je souhaite un devis pour une campagne SMS E-Shelle.",
            ],
            "en": [
                "Hello, I’d like to discuss an E-Shelle WhatsApp or SMS advertising campaign.",
                "Hello, I’d like a quote for an E-Shelle SMS campaign.",
            ],
        }
        for language in ("fr", "en", "fr"):
            self.assertRedirects(self.switch(client, language, campaigns), campaigns, fetch_redirect_response=False)
            for name, french, english in screens:
                with self.subTest(language=language, name=name):
                    response = client.get(reverse(name), HTTP_ACCEPT_LANGUAGE="en" if language == "fr" else "fr")
                    self.assert_language(response, language)
                    for label in english if language == "en" else french:
                        self.assertContains(response, label)
            response = client.get(campaigns)
            links = re.findall(r'href="(https://wa\.me/[^"]+\?text=[^"]+)"', response.content.decode())
            parsed = [urlsplit(unescape(link)) for link in links]
            self.assertEqual([(link.netloc, link.path) for link in parsed], [("wa.me", "/237687156257")] * 2)
            self.assertEqual([parse_qs(link.query)["text"][0] for link in parsed], drafts[language])
            self.assertNotContains(response, drafts["en" if language == "fr" else "fr"][0])
            self.assertNotContains(response, "Parler de ma campagne" if language == "en" else "Talk about my campaign")
            shop = client.get(reverse("shop_landing"))
            self.assertNotContains(shop, "Exemple de boutique" if language == "en" else "Sample shop")
            shortcut = "I want to sell on E\\u002DShelle" if language == "en" else "je veux vendre sur e\\u002Dshelle"
            self.assertIn(f"openChatWithQuery('{shortcut}')", response.content.decode())
            self.assertContains(response, 'data-error="Search failed."' if language == "en" else 'data-error="Erreur de recherche."')
            search = client.get("/api/v1/search/", {"q": "zz-no-result"})
            self.assertEqual(search.status_code, 200)
            self.assertIn(
                "No exact match" if language == "en" else "Aucun resultat parfait",
                search.json()["unmet_search"]["message"],
            )

    def test_sessions_filters_auth_redirect_and_validation(self):
        en = Client(enforce_csrf_checks=True)
        fr = Client(enforce_csrf_checks=True)
        target = reverse("business:onboarding", query={"plan": "free", "module": "resto"})
        path = reverse("resto:restaurant_list", query={"country": "CM", "city": "douala"})
        self.assertRedirects(self.switch(en, "en", path), path, fetch_redirect_response=False)
        self.switch(fr, "fr", path)
        self.assert_language(en.get(path), "en")
        self.assert_language(fr.get(path), "fr")
        for client, language in ((en, "en"), (fr, "fr")):
            login = client.get(target, follow=True)
            self.assertEqual(login.request["PATH_INFO"], reverse("accounts:login"))
            self.assert_language(login, language)
            self.assertEqual(login.context["next"], target)
            signup_url = reverse("accounts:register", query={"next": target})
            signup = client.get(signup_url)
            self.assertContains(signup, "Create my free account" if language == "en" else "Créer mon compte gratuitement")
            csrf = client.cookies[settings.CSRF_COOKIE_NAME].value
            invalid = client.post(signup_url, {"csrfmiddlewaretoken": csrf})
            self.assertContains(invalid, "Fill in all required fields." if language == "en" else "Tous les champs obligatoires")
            response = client.post(
                reverse("accounts:login"), {
                    "username": self.owner.username, "password": "test-language-1234", "next": target,
                    "csrfmiddlewaretoken": csrf,
                }, follow=True,
            )
            self.assertEqual(response.redirect_chain[0][0], target)
            self.assert_language(response, language)
            self.assertContains(response, "Voice message language" if language == "en" else "Langue des messages vocaux")
            campaign_url = reverse("whatsapp_commerce:business_campaigns", args=[self.business.pk])
            self.assertContains(client.get(campaign_url), "Import contacts" if language == "en" else "Importer les contacts")
            editor = client.get(reverse("business_whatsapp_campaigns"))
            self.assertContains(editor, "Save draft" if language == "en" else "Sauvegarder brouillon")
            self.assertIn("Refresh audience" if language == "en" else "Actualiser l'audience", unescape(editor.content.decode()))
            brief = client.get(reverse("social_studio:new_brief"))
            self.assertContains(brief, "Start from a published offer" if language == "en" else "Partir d’une offre publiée")
            self.assertContains(brief, "Create the brief and plan a week" if language == "en" else "Créer le brief et préparer une semaine")
            planner = client.get(reverse("social_studio:index"))
            self.assertContains(planner, "Editorial calendar" if language == "en" else "Planning éditorial")
            self.assertContains(planner, "All channels" if language == "en" else "Tous les réseaux")
            studio_results = client.get(reverse("social_studio:results"))
            self.assertContains(studio_results, "Next action" if language == "en" else "Prochaine action")
            results = client.get(reverse("business:first_results", args=[self.business.pk]))
            self.assertContains(results, "Plan a campaign for this offer" if language == "en" else "Préparer une campagne pour cette offre")

    def test_original_merchant_content_and_seo_variant_are_preserved(self):
        path = self.business.get_absolute_url()
        self.switch(self.client, "en", path)
        listing = self.client.get(path)
        self.assertContains(listing, "Available in French only")
        self.assertContains(listing, '<div lang="fr">')
        self.assertContains(listing, self.business.description)
        offer = self.client.get(reverse("whatsapp_commerce:catalogue_offer", args=[self.business.public_slug, self.offer.pk]))
        self.assertContains(offer, "Available in French only")
        self.assertContains(offer, self.offer.description)
        self.assertContains(offer, "Message the provider on WhatsApp")
        self.business.description_en = "The merchant’s English description."
        self.business.save(update_fields=["description_en"])
        seo_link = f"{path}?lang=en&source=listing"
        direct = self.client.get(seo_link)
        self.assertContains(direct, self.business.description_en)
        switch = self.switch(self.client, "fr", seo_link)
        self.assertRedirects(switch, f"{path}?source=listing", fetch_redirect_response=False)
        self.assert_language(self.client.get(switch["Location"]), "fr")
        self.assert_language(self.client.get(seo_link), "en")
        self.assert_language(self.client.get(path), "fr")

    @override_settings(WHATSAPP_COMMERCE_ENABLED=True, LANGUAGES=[("fr", "Français")])
    def test_missing_approved_meta_language_variant_is_reported(self):
        self.client.force_login(self.owner)
        connection = BusinessWhatsAppConnection.objects.create(
            business=self.business, status=BusinessWhatsAppConnection.Status.ACTIVE,
            phone_registered=True, webhook_subscribed=True,
        )
        campaign = Campagne.objects.create(
            business=self.business, cree_par=self.owner, nom="Campagne test",
            statut=Campagne.STATUT_VALIDEE,
            message_template="Original approuvé", template_meta_name="announcement",
            template_meta_language="fr", template_meta_preview="Original approuvé",
        )
        path = reverse("whatsapp_commerce:business_campaign_detail", args=[self.business.pk, campaign.pk])
        english_variant = {"key": "announcement|en_US", "name": "announcement", "language": "en_US", "supported": True}
        french_variant = {"key": "announcement|fr", "name": "announcement", "language": "fr", "supported": True}
        warning = "La variante Meta approuvée dans la langue prévue pour cette campagne est indisponible."
        with (
            patch("whatsapp_commerce.business_campaigns.whatsapp_entitlements", return_value={"can_use_crm": True}),
            patch("whatsapp_commerce.business_campaigns.business_campaign_template_catalog") as catalog,
        ):
            catalog.return_value = [english_variant]
            self.assertContains(self.client.get(path), warning)
            catalog.return_value = [french_variant]
            self.assertNotContains(self.client.get(path), warning)
        campaign.refresh_from_db()
        self.assertEqual(campaign.template_meta_language, "fr")
        self.assertEqual(campaign.template_meta_preview, "Original approuvé")
        self.assertEqual(connection.business_id, self.business.pk)


class SiteCatalogueChecks(SimpleTestCase):
    def test_literal_translation_tags_on_covered_templates_are_in_the_catalogue(self):
        if "en" not in dict(settings.LANGUAGES):
            self.skipTest("Le catalogue anglais est désactivé.")
        catalogue = polib.pofile(str(settings.BASE_DIR / "locale/en/LC_MESSAGES/django.po"))
        paths = (
            "templates/business/message_campaigns_landing.html", "templates/business/shop_landing.html",
            "templates/business/sales_landing_base.html", "templates/accounts/login.html", "templates/accounts/register.html",
            "templates/partials/chat_widget.html", "templates/partials/french_only.html",
            "resto/templates/resto/restaurant_list.html", "resto/templates/resto/register.html",
            "business/templates/business/restaurant_order.html",
            "social_studio/templates/social_studio/base.html", "social_studio/templates/social_studio/brief.html",
            "social_studio/templates/social_studio/week.html", "social_studio/templates/social_studio/planner.html",
            "social_studio/templates/social_studio/briefs.html",
            "social_studio/templates/social_studio/results.html",
            "whatsapp_commerce/templates/whatsapp_commerce/business_campaigns.html",
            "whatsapp_agent/templates/whatsapp_agent/creer_campagne.html",
            "templates/partials/whatsapp_nav.html",
        )
        for path in paths:
            for token in Lexer((settings.BASE_DIR / path).read_text(encoding="utf-8")).tokenize():
                if token.token_type != TokenType.BLOCK:
                    continue
                parts = token.split_contents()
                if len(parts) < 2 or parts[0] not in ("translate", "trans") or parts[1][:1] not in ("'", '"'):
                    continue
                message = unescape_string_literal(parts[1])
                with self.subTest(path=path, line=token.lineno, message=message):
                    entry = catalogue.find(message)
                    self.assertTrue(entry and entry.translated(), f"Missing English translation for {message!r}")
                    with override("en"):
                        self.assertEqual(gettext(message), entry.msgstr, "Recompile the Django translation catalogues")
                    with override("fr"):
                        self.assertEqual(gettext(message), message)
