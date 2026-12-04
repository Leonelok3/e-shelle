from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from accounts.models import Role


class AdminGuideTests(TestCase):
    def test_guide_requires_active_staff(self):
        guide = reverse("admin_guide")
        admin_login = reverse("admin:login", query={"next": guide})
        self.assertRedirects(self.client.get(guide), admin_login, fetch_redirect_response=False)

        users = get_user_model().objects
        for user in (
            users.create_user(username="provider"),
            users.create_user(username="role-only", role=Role.SUPERADMIN),
            users.create_user(username="inactive-staff", is_staff=True, is_active=False),
        ):
            with self.subTest(user=user.username):
                self.client.force_login(user)
                self.assertRedirects(self.client.get(guide), admin_login, fetch_redirect_response=False)

    def test_guide_is_discoverable_and_links_to_existing_admin_screens(self):
        self.client.force_login(get_user_model().objects.create_user(username="operator", is_staff=True))
        guide = reverse("admin_guide")
        self.assertContains(self.client.get(reverse("admin:index")), guide)
        response = self.client.get(guide)
        self.assertContains(response, "Guide administrateur")
        self.assertIn("no-store", response.headers["Cache-Control"])
        for name in (
            "admin:business_paymentrequest_changelist",
            "admin:business_businessprofile_changelist",
            "admin:accounts_appsubscription_changelist",
            "admin:business_homeadslide_add",
            "admin:business_homeadslide_changelist",
            "admin:business_businesscatalogitem_changelist",
        ):
            with self.subTest(url=name):
                self.assertContains(response, reverse(name))
        self.assertEqual(self.client.post(guide).status_code, 405)
