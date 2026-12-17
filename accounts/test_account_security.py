import base64
import io
import time

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase
from django.urls import reverse
from PIL import Image

from .avatar import clean_avatar
from .security import AccountSession, otp, limited


class SecurityTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="demo-security", password="test-only-pass")
        self.client.force_login(self.user)
        self.url = reverse("accounts:security")
        self.challenge = reverse("accounts:verify_security")

    def test_standard_vector(self):
        self.assertEqual(otp(base64.b32encode(b"12345678901234567890"), 1), "287082")

    def test_second_factor(self):
        self.client.post(self.url, {"action": "start", "password": "test-only-pass"})
        page = self.client.get(self.url)
        code = otp(page.context["secret"], int(time.time()) // 30)
        result = self.client.post(self.url, {"action": "confirm", "code": code})
        backup = result.context["codes"][0]
        self.assertNotContains(self.client.get(self.url), backup)
        other = Client()
        other.force_login(self.user)
        self.assertRedirects(other.get(self.url), self.challenge, fetch_redirect_response=False)
        self.assertContains(other.post(self.challenge, {"code": code}), "incorrect")
        self.assertRedirects(other.post(self.challenge, {"code": backup}), self.url)
        other.logout()
        other.force_login(self.user)
        self.assertContains(other.post(self.challenge, {"code": backup}), "incorrect")

    def test_logout_from_navigation_and_profile(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        url = reverse("accounts:logout")
        page = client.get(reverse("accounts:profil"))
        self.assertContains(page, f'method="post" action="{url}"', count=3)
        self.assertNotContains(page, "data-open-cart")
        self.assertNotContains(page, f'href="{url}"')
        self.assertEqual(client.post(url).status_code, 403)
        response = client.post(url, {"csrfmiddlewaretoken": page.context["csrf_token"]})
        self.assertRedirects(response, reverse("accounts:login"), fetch_redirect_response=False)
        self.assertNotIn("_auth_user_id", client.session)
        self.assertTrue(AccountSession.objects.get(user=self.user).revoked)
        self.assertEqual(client.get(self.url).status_code, 302)

    def test_remote_logout(self):
        other = Client()
        other.force_login(self.user)
        other.get(self.url)
        row = AccountSession.objects.get(user=self.user)
        self.client.post(self.url, {"action": "revoke", "session": row.pk})
        self.assertRedirects(other.get(self.url), reverse("accounts:login"), fetch_redirect_response=False)
        self.assertEqual(self.client.get(self.url).status_code, 200)

    def test_protected_login_route(self):
        client = Client()
        for _ in range(8):
            limited("login:demo-security")
        self.assertEqual(client.post(reverse("accounts:login"), {"username": "DEMO-security"}).status_code, 429)

    def test_other_user_cannot_revoke(self):
        owner = Client()
        owner.force_login(get_user_model().objects.create_user(username="another-account"))
        owner.get(self.url)
        row = AccountSession.objects.get()
        self.client.post(self.url, {"action": "revoke", "session": row.pk})
        self.assertEqual(owner.get(self.url).status_code, 200)

    def test_limits(self):
        for _ in range(8):
            self.assertFalse(limited("one"))
        self.assertTrue(limited("one"))
        self.assertFalse(limited("two"))

    def test_avatar(self):
        with self.assertRaises(ValueError):
            clean_avatar(SimpleUploadedFile("bad.jpg", b"invalid"))
        data = io.BytesIO()
        Image.new("RGB", (20, 20)).save(data, "PNG")
        cleaned = clean_avatar(SimpleUploadedFile("test.png", data.getvalue()))
        self.assertEqual(Image.open(cleaned).format, "JPEG")
