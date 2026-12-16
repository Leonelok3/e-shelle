import logging
import os
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.core.management.base import CommandError
from django.http import HttpResponse
from django.test import RequestFactory, TestCase, override_settings
from dotenv import dotenv_values

from .security import PrivateResponseMiddleware, RedactedFormatter
from whatsapp_commerce.management.commands.rotate_eshelle_keys import rotate
from whatsapp_commerce.security import encrypt_access_token, decrypt_access_token
from whatsapp_commerce.models import WhatsAppProviderConfig


class DefensiveDefaultsTests(TestCase):
    def test_production_requires_independent_keys(self):
        from django.core.exceptions import ImproperlyConfigured
        from .security import runtime_keys
        import secrets

        env = {"DJANGO_SECRET_KEY": secrets.token_urlsafe(64), "WHATSAPP_TOKEN_KEY": secrets.token_urlsafe(64)}
        self.assertEqual(runtime_keys(env), tuple(env.values()))
        for bad in ({}, {**env, "DJANGO_SECRET_KEY": "short"}, {**env, "WHATSAPP_TOKEN_KEY": "a"*80},
                    {**env, "WHATSAPP_TOKEN_KEY": env["DJANGO_SECRET_KEY"]}):
            with self.assertRaises(ImproperlyConfigured):
                runtime_keys(bad)

    def test_private_responses_and_public_cache(self):
        middleware = PrivateResponseMiddleware(lambda req: HttpResponse("ok", headers={"Cache-Control": "public, max-age=3600"}))
        request = RequestFactory().get("/")
        public = middleware(request)
        self.assertIn("public", public["Cache-Control"])
        self.assertIn("base-uri", public["Content-Security-Policy"])
        request.COOKIES[settings.SESSION_COOKIE_NAME] = "test"
        private = middleware(request)
        self.assertIn("no-store", private["Cache-Control"])
        self.assertNotIn("public", private["Cache-Control"])
        self.assertIn("Cookie", private["Vary"])
        self.assertEqual(private["Referrer-Policy"], "same-origin")
        self.assertIn("no-store", middleware(RequestFactory().get("/admin/"))["Cache-Control"])
        self.assertIn("no-store", middleware(RequestFactory().get("/", HTTP_AUTHORIZATION="test"))["Cache-Control"])

    def test_log_formatter(self):
        record = logging.LogRecord("example", 40, "", 1, "path?access_token=%s&event=ok\nAuthorization: Bearer abc123\npassword='private value'\nhttps://user:pass@host/path", ("abc123",), None)
        formatted = RedactedFormatter().format(record)
        self.assertIn("event=ok", formatted)
        for secret in ["abc123", "private value", "user:pass"]:
            self.assertNotIn(secret, formatted)

    @override_settings(WHATSAPP_TOKEN_KEY="dedicated")
    def test_independent_encryption(self):
        token = encrypt_access_token("example-only")
        with override_settings(SECRET_KEY="another-test-signature"):
            self.assertEqual(decrypt_access_token(token), "example-only")
        with override_settings(WHATSAPP_TOKEN_KEY="different"):
            self.assertEqual(decrypt_access_token(token), "")

    @override_settings(WHATSAPP_TOKEN_KEY="")
    @patch.dict(os.environ)
    def test_offline_rotation(self):
        for key in ("DJANGO_SECRET_KEY", "WHATSAPP_TOKEN_KEY"):
            os.environ.pop(key, None)
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            path = base / "app" / ".env"
            path.parent.mkdir()
            path.write_bytes(b"EXAMPLE=ok\n")
            path.chmod(0o600)
            row = WhatsAppProviderConfig.objects.create(boutique_id=1, access_token_encrypted=encrypt_access_token("example-only"))
            with patch("whatsapp_commerce.management.commands.rotate_eshelle_keys.encrypt_access_token", return_value="invalid"):
                with self.assertRaises(CommandError):
                    rotate(path, base / "failed")
            row.refresh_from_db()
            self.assertEqual(row.get_access_token(), "example-only")
            self.assertEqual(path.read_bytes(), b"EXAMPLE=ok\n")
            count = rotate(path, base / "backup")
            self.assertEqual(count, 1)
            data = dotenv_values(path)
            self.assertNotEqual(data["DJANGO_SECRET_KEY"], data["WHATSAPP_TOKEN_KEY"])
            self.assertEqual((base / "backup" / "environment.before").read_bytes(), b"EXAMPLE=ok\n")
            row.refresh_from_db()
            with override_settings(WHATSAPP_TOKEN_KEY=data["WHATSAPP_TOKEN_KEY"]):
                self.assertEqual(row.get_access_token(), "example-only")
            with self.assertRaises(CommandError):
                rotate(path, base / "again")
