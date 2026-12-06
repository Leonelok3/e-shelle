from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from services.models import ContactMessage

from .agent_catalogue import GROUPS
from .ai_arsenal import arsenal_agents


class PublicAgentCatalogueTests(TestCase):
    def test_agency_diagnostic_connects_each_goal_to_its_demo_and_contact(self):
        path = reverse("public_agents")
        for language in ("fr", "en"):
            for goal, demo, title in (
                ("commandes", "whatsapp_seller_landing", ("Traiter les demandes et commandes", "Handle enquiries and orders")),
                ("rendez-vous", "immobilier:offres_agences", ("Réserver des rendez-vous", "Book appointments")),
                ("visibilite", "video_ads_landing", ("Faire connaître une offre", "Get an offer noticed")),
            ):
                with self.subTest(language=language, goal=goal):
                    response = self.client.get(path, {"objectif": goal}, HTTP_ACCEPT_LANGUAGE=language)
                    self.assertEqual(response.context["selected_goal"]["key"], goal)
                    self.assertContains(response, f'href="{reverse(demo)}"')
                    contact = reverse("services:contact", query={"objectif": goal})
                    self.assertContains(response, f'href="{contact}#contact-form-title"')
                    response = self.client.get(contact, HTTP_ACCEPT_LANGUAGE=language)
                    self.assertContains(response, title[language == "en"])
        self.assertFalse(ContactMessage.objects.exists())

    def test_whatsapp_calls_link_home_diagnostic_demo_and_contact_in_both_languages(self):
        catalogue = reverse("public_agents")
        for language, title in (
            ("fr", "Faire répondre aux appels WhatsApp"), ("en", "Answer WhatsApp calls"),
        ):
            with self.subTest(language=language):
                headers = {"HTTP_ACCEPT_LANGUAGE": language}
                self.assertContains(self.client.get(reverse("home"), **headers), f'href="{catalogue}#appels-whatsapp"')
                response = self.client.get(catalogue, {"objectif": "appels"}, **headers)
                self.assertContains(response, 'id="appels-whatsapp"')
                self.assertContains(response, f'href="{catalogue}#appels-whatsapp"')
                contact = reverse("services:contact", query={"objectif": "appels"})
                self.assertContains(response, f'href="{contact}#contact-form-title"')
                self.assertContains(self.client.get(contact, **headers), title)
        self.assertFalse(ContactMessage.objects.exists())

    def test_unknown_diagnostic_goal_keeps_the_catalogue_and_contact_empty(self):
        response = self.client.get(reverse("public_agents"), {"objectif": "inconnu", "q": "simplo"})
        self.assertIsNone(response.context["selected_goal"])
        self.assertContains(response, "Simplo")
        self.assertNotContains(response, 'id="plan-agent"')
        response = self.client.get(reverse("services:contact"), {"objectif": "inconnu"})
        self.assertIsNone(response.context["agency_goal"])

    def test_inventory_covers_every_arsenal_entry_and_named_route(self):
        internal = {agent["catalogue_key"] for agent in arsenal_agents()}
        entries = [entry for group in GROUPS for entry in group.entries]
        self.assertEqual({entry.arsenal_key for entry in entries if entry.arsenal_key}, internal)
        for entry in entries:
            if entry.route and not entry.route.startswith("/"):
                with self.subTest(entry=entry.name):
                    self.assertTrue(reverse(entry.route.partition("#")[0]))

    def test_search_matches_accents_and_keeps_tools_available_to_the_right_role(self):
        path = reverse("public_agents")
        response = self.client.get(path, {"q": "fidelisation"})
        self.assertContains(response, "Agent Fidélisation")
        self.assertContains(response, "Accès équipe")
        private = reverse("business:ai_arsenal") + "#agent-fidelisation"
        self.assertNotContains(response, f'href="{private}"')
        self.assertNotContains(response, "Agent Prospection")

        staff = get_user_model().objects.create_user(username="catalogue-staff", is_staff=True)
        self.client.force_login(staff)
        response = self.client.get(path, {"q": "fidelisation"})
        self.assertContains(response, f'href="{private}"')
        self.assertIn("Cookie", response["Vary"])

    def test_english_catalogue_follows_the_language_cookie(self):
        path = reverse("public_agents")
        self.client.cookies[settings.LANGUAGE_COOKIE_NAME] = "en"
        response = self.client.get(path, HTTP_ACCEPT_LANGUAGE="fr")
        self.assertEqual(response["Content-Language"], "en")
        self.assertContains(response, "AI agents and software <span>from E-Shelle</span>")
        self.assertContains(response, "Search the catalogue")
        self.assertContains(response, "WhatsApp Sales and Voice Agent")
        self.assertContains(response, "Business command centre")
        self.assertContains(response, "Business workspace")
        self.assertContains(response, "AI Avatar")
        self.assertContains(response, 'aria-label="Main navigation"')
        self.assertContains(response, "E-Shelle AI shortcuts")
        self.assertEqual(response.context["result_count"], sum(len(group.entries) for group in GROUPS))
        self.assertNotContains(response, "Vendeur WhatsApp et vocal")

        for query in ("real estate advisor", "conseiller immobilier"):
            with self.subTest(query=query):
                search = self.client.get(path, {"q": query})
                self.assertContains(search, "Real Estate Advisor")
                self.assertContains(search, f"1 result for “{query}”")
                self.assertContains(search, f'href="{reverse("immobilier:offres_agences")}"')
                self.assertNotContains(search, "Appointment Agent")

        empty = self.client.get(path, {"q": "zz-for-empty"})
        self.assertContains(empty, "0 results")
        self.assertContains(empty, "Try an app name")

        self.client.cookies[settings.LANGUAGE_COOKIE_NAME] = "fr"
        french = self.client.get(path, HTTP_ACCEPT_LANGUAGE="en")
        self.assertEqual(french["Content-Language"], "fr")
        self.assertContains(french, "Vendeur WhatsApp et vocal")

    def test_english_agency_landing(self):
        response = self.client.get(reverse("immobilier:offres_agences"), HTTP_ACCEPT_LANGUAGE="en")
        self.assertEqual(response["Content-Language"], "en")
        self.assertContains(response, "From the first enquiry to a confirmed viewing")
        self.assertContains(response, "Create my agency profile")
        self.assertContains(response, "Example conversation")
        self.assertNotContains(response, "Exemple de conversation")

    @override_settings(SIMPLO_PUBLIC_URL="https://simplo.e-shelle.com/")
    def test_public_app_uses_its_configured_link(self):
        response = self.client.get(reverse("public_agents"), {"q": "simplo"})
        self.assertContains(response, 'href="https://simplo.e-shelle.com/"')
        self.assertNotContains(response, "Ouvrir AdGen Studio")
        self.assertContains(self.client.get(reverse("public_agents"), {"q": "zz-for-empty"}), "0 résultat")
