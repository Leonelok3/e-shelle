from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from accounts.models import Role
from billing.models import AffiliateProfile
from business.models import BusinessProfile
from payments.models import Transaction


class WorkspaceTests(TestCase):
    def setUp(self):
        self.dashboard = reverse("dashboard:index")
        self.users = get_user_model().objects

    def test_guest_and_personal_account(self):
        self.assertEqual(self.client.get(self.dashboard).status_code, 302)
        user = self.users.create_user(username="learner")
        self.client.force_login(user)
        response = self.client.get(self.dashboard)
        self.assertContains(response, 'data-workspace="personnel"')
        self.assertNotContains(response, "Transactions récentes")
        self.assertFalse(AffiliateProfile.objects.filter(user=user).exists())
        self.assertIn("no-store", response.headers["Cache-Control"])

    def test_administration_requires_privilege(self):
        user = self.users.create_user(username="role-only", role=Role.SUPERADMIN)
        self.client.force_login(user)
        self.assertContains(self.client.get(self.dashboard), 'data-workspace="personnel"')
        self.assertEqual(self.client.get(self.dashboard, {"espace": "administration"}).status_code, 403)

        admin = self.users.create_superuser(username="operator")
        self.client.force_login(admin)
        Transaction.objects.create(utilisateur=user, type_tx="abonnement", statut="succes", montant=6000)
        Transaction.objects.create(utilisateur=user, type_tx="abonnement", statut="succes", montant=100, devise="EUR")
        response = self.client.get(self.dashboard)
        self.assertContains(response, 'data-workspace="administration"')
        self.assertContains(response, reverse("admin:business_homeadslide_changelist"))
        self.assertEqual(response.context["revenus"], 6000)

    def test_provider_and_partner_share_the_same_workspace(self):
        user = self.users.create_user(username="provider-partner")
        other = self.users.create_user(username="other-provider")
        business = BusinessProfile.objects.create(owner=user, name="Ma boutique", phone="+237699111111")
        foreign_business = BusinessProfile.objects.create(owner=other, name="Fiche privée", phone="+237699111112")
        AffiliateProfile.objects.create(user=user)
        self.client.force_login(user)
        response = self.client.get(self.dashboard)
        self.assertContains(response, 'data-workspace="prestataire"')
        self.assertContains(response, business.name)
        self.assertNotContains(response, foreign_business.name)
        self.assertEqual(
            self.client.get(self.dashboard, {"espace": "prestataire", "business": foreign_business.pk}).status_code, 404
        )
        self.assertEqual(self.client.get(self.dashboard, {"espace": "prestataire", "business": "invalide"}).status_code, 404)

        legacy = self.client.get(reverse("business:dashboard"), {"business": business.pk, "days": 7}, follow=True)
        self.assertEqual(legacy.request["PATH_INFO"], self.dashboard)
        self.assertEqual(legacy.context["filters"], {"days": 7, "business": business.pk})
        partner = self.client.get(reverse("business:partner_dashboard"), follow=True)
        self.assertEqual(partner.request["PATH_INFO"], self.dashboard)
        self.assertContains(partner, 'data-workspace="partenaire"')
        self.assertContains(partner, reverse("business:partner_sales"))
        self.assertContains(self.client.get(self.dashboard, {"espace": "personnel"}), 'data-workspace="personnel"')

    def test_teacher_and_partner_open_their_default_workspaces(self):
        user = self.users.create_user(username="teacher", role=Role.TEACHER)
        self.client.force_login(user)
        self.assertContains(self.client.get(self.dashboard), 'data-workspace="formation"')
        partner = self.users.create_user(username="partner")
        AffiliateProfile.objects.create(user=partner, is_enabled=False)
        self.client.force_login(partner)
        response = self.client.get(self.dashboard)
        self.assertContains(response, 'data-workspace="partenaire"')
        self.assertContains(response, "Le lien de recommandation est désactivé.")
        self.assertNotContains(response, "data-partner-copy=")

    def test_registration_cannot_assign_administrator_role(self):
        response = self.client.post(reverse("accounts:register"), {
            "username": "new-member",
            "email": "member@example.com",
            "password1": "A-long-test-password",
            "password2": "A-long-test-password",
            "role": Role.SUPERADMIN,
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.users.get(username="new-member").role, Role.STUDENT)
