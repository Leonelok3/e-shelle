from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .models import AdCampaign, AdContent, AdModule


class StudioWorkspaceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.owner = users.create_user(username="workspace-studio", is_staff=True)
        cls.other = users.create_user(username="workspace-foreign")
        for user, name, status in (
            (cls.owner, "Mangue du marché", "done"),
            (cls.owner, "Mangue à relancer", "failed"),
            (cls.other, "Mangue de l’autre compte", "done"),
        ):
            AdCampaign.objects.create(user=user, nom_produit=name, description="Une offre de démonstration", prix="2 000 FCFA", cible="Douala", status=status)
        cls.campaign = AdCampaign.objects.get(user=cls.owner, status="done")
        AdContent.objects.create(campaign=cls.campaign, titles=["Une accroche de démo"])
        cls.module, _ = AdModule.objects.get_or_create(slug="workspace-copy", defaults={"name": "Texte démo"})

    def setUp(self):
        self.client.force_login(self.owner)

    def test_dashboard_and_studio_tools_share_the_navigation(self):
        for route in ("adgen:dashboard", "adgen:list", "adgen:create", "adgen:films", "adgen:studio_audio", "adgen:studio_pricing"):
            with self.subTest(route=route):
                response = self.client.get(reverse(route))
                self.assertContains(response, 'id="studio-main"')
                self.assertContains(response, "css/es-adgen.css")
                self.assertContains(response, f'href="{reverse("adgen:list")}"')
        detail = self.client.get(reverse("adgen:detail", args=[self.campaign.pk]))
        self.assertContains(detail, "Une accroche de démo")
        self.assertContains(detail, 'href="#studio-montage"')

    def test_campaign_search_is_scoped_and_retains_selected_status(self):
        response = self.client.get(reverse("adgen:list"), {"q": "mangue", "status": "done"})
        self.assertContains(response, self.campaign.nom_produit)
        self.assertNotContains(response, "Mangue à relancer")
        self.assertNotContains(response, "Mangue de l’autre compte")
        self.assertContains(response, 'value="done" selected')

    def test_new_campaign_has_no_implicit_geography(self):
        url = reverse("adgen:create")
        page = self.client.get(url)
        self.assertNotContains(page, 'name="pays"')
        self.assertNotContains(page, 'name="ville"')
        response = self.client.post(url, {
            "nom_produit": "Préparation TCF", "description": "Exercices de préparation au TCF Canada",
            "prix": "Sur demande", "cible": "+237699999999", "modules": [self.module.slug],
        })
        self.assertEqual(response.status_code, 302)
        campaign = AdCampaign.objects.get(nom_produit="Préparation TCF")
        self.assertEqual((campaign.pays_label, campaign.ville_label), ("", ""))
        self.campaign.refresh_from_db()
        self.assertEqual(self.campaign.pays, "cm")

    def test_campaign_form_keeps_module_selection_after_validation_error(self):
        response = self.client.post(reverse("adgen:create"), {"modules": [self.module.slug]})
        self.assertContains(response, f'value="{self.module.slug}" checked')
        self.assertContains(response, 'name="photo_produit_3"')
        self.assertEqual(AdCampaign.objects.filter(user=self.owner).count(), 2)
