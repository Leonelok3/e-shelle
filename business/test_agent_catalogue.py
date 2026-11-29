from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from .agent_catalogue import GROUPS
from .ai_arsenal import arsenal_agents


class PublicAgentCatalogueTests(TestCase):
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

    @override_settings(SIMPLO_PUBLIC_URL="https://simplo.e-shelle.com/")
    def test_public_app_uses_its_configured_link(self):
        response = self.client.get(reverse("public_agents"), {"q": "simplo"})
        self.assertContains(response, 'href="https://simplo.e-shelle.com/"')
        self.assertNotContains(response, "Ouvrir AdGen Studio")
        self.assertContains(self.client.get(reverse("public_agents"), {"q": "zz-for-empty"}), "0 résultat")
