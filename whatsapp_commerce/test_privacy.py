from types import SimpleNamespace

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase

from whatsapp_agent.media import validate_upload
from .brain import generate_sales_decision
from .privacy import minimise


class PrivacyTests(SimpleTestCase):
    def test_private_text(self):
        text = minimise({"items": ["demo@example.org +237 600 00 00 01 PIN: 1234 https://example.org/private"]})
        self.assertEqual(text["items"][0].split(), ["[masqué]"] * 4)

    def test_isolation_before_model(self):
        with self.assertRaises(ValueError):
            generate_sales_decision(SimpleNamespace(business_id=1), SimpleNamespace(business_id=2), "bonjour")

    def test_truncated_video(self):
        with self.assertRaises(ValidationError):
            validate_upload(SimpleUploadedFile("clip.mp4", b"\x00\x00\x00\x18ftypmp42"))
