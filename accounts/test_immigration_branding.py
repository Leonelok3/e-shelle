from importlib import import_module
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlparse, parse_qs, unquote
from django.test import SimpleTestCase, TestCase, RequestFactory, override_settings
from django.urls import reverse
from django.utils.translation import override
from django.core.mail import EmailMultiAlternatives, EmailMessage
from django.contrib.auth.models import AnonymousUser
from allauth.account.adapter import DefaultAccountAdapter
from accounts.adapters import AccountAdapter
from accounts.models import AppPlan, AppSubscription, CustomUser
from accounts.views import upgrade, _envoyer_code_verification
from core.branding import public_text
from core.whatsapp import payment_request_url
from edu_cm.immigration_domain import ImmigrationDomainMiddleware
from pathlib import Path
from django.apps import apps
from django.db import connection
from business.models import BusinessProfile

TEMPLATES = [{"BACKEND": "django.template.backends.django.DjangoTemplates",
              "DIRS": [str(Path(__file__).resolve().parent.parent / "templates")],
              "APP_DIRS": True,
              "OPTIONS": {"context_processors": ["django.template.context_processors.request",
                         "django.contrib.auth.context_processors.auth"]}}]


@override_settings(ALLOWED_HOSTS=["e-shelle.com"])
class PublicBrandCopyTests(TestCase):
    @override("fr")
    def test_sign_in_shows_localized_security_label(self):
        for host in ("e-shelle.com",):
            for language, label in (("fr", "Connexion sécurisée"), ("en", "Secure sign-in")):
                with self.subTest(host=host, language=language):
                    response = self.client.get(reverse("accounts:login"), secure=True,
                                               HTTP_HOST=host, HTTP_ACCEPT_LANGUAGE=language)
                    self.assertContains(response, label)
                    self.assertNotContains(response, "Made in")
                    self.assertNotContains(response, "🇨🇲")

    @override("fr")
    def test_english_home_links_to_company_details_without_showing_them(self):
        response = self.client.get(reverse("home"), secure=True, HTTP_HOST="e-shelle.com",
                                   HTTP_ACCEPT_LANGUAGE="en")
        self.assertContains(response, "Available online")
        self.assertContains(response, 'href="/terms"')
        self.assertNotContains(response, "Technical Office: Bafoussam")
        self.assertNotContains(response, "Built in Cameroon")
        terms = self.client.get(reverse("terms"), secure=True, HTTP_HOST="e-shelle.com")
        self.assertContains(terms, "Bépanda, Douala")
        self.assertContains(terms, "Bafoussam, Ouest")

    @override("fr")
    def test_canada_footer_links_to_its_legal_page(self):
        response = self.client.get(reverse("canada_landing"), secure=True,
                                   HTTP_HOST="e-shelle.com")
        self.assertContains(response, f'href="{reverse("cgu")}#article-7"')
        self.assertNotContains(response, "Made with")
        self.assertNotContains(response, "1837509733943082")

    def test_public_pages_use_the_shared_logo_and_canonical_brand(self):
        for path in (
            "/canada/", "/prep/fr/tcf/", "/canada/pass/", "/accounts/login/?next=/canada/parcours/",
            "/jobs/canada/", "/accounts/upgrade/?app=prep",
        ):
            with self.subTest(path=path):
                if path.startswith("/accounts/upgrade/"):
                    self.client.force_login(CustomUser.objects.create_user(username="canada-learner"))
                response = self.client.get(path, secure=True, HTTP_HOST="e-shelle.com")
                self.assertContains(response, "E-Shelle Canada")
                self.assertContains(response, "/static/img/logo.png")
                self.assertNotContains(response, "immigration97")
                self.assertNotContains(response, ">I97<")

    def test_canada_footer_uses_a_text_link_for_the_brand(self):
        for route in ("canada_landing", "jobs:canada_jobs", "jobs:canada_scholarships", "preparation_tests:tcf_hub"):
            for language in ("fr", "en"):
                with self.subTest(route=route, language=language):
                    response = self.client.get(
                        reverse(route), secure=True, HTTP_HOST="e-shelle.com", HTTP_ACCEPT_LANGUAGE=language,
                    )
                    self.assertContains(
                        response,
                        '<a class="canada-footer-brand" href="/canada/">E-Shelle Canada</a>',
                        count=1, html=True,
                    )
                    self.assertNotContains(response, "canada-footer-logo")
                    self.assertNotContains(response, "immigration97")

    def test_renamed_plan_keeps_existing_subscription_and_profile(self):
        user = CustomUser.objects.create_user(username="canada-owner")
        plan = AppPlan.objects.create(
            app_key="prep", slug="immigration97-cad-30", name="Pass Immigration97",
            features=["Coach Immigration97"], price_xaf=9000,
        )
        subscription = AppSubscription.objects.create(user=user, plan=plan, payment_ref="PAID-123")
        profile = BusinessProfile.objects.create(
            owner=user, module=BusinessProfile.Module.SERVICES, name="Immigration97",
            public_slug="immigration97-douala", logo="business/logos/former-logo.png",
        )
        migration = import_module("accounts.migrations.0019_canada_public_brand")
        migration.rename_canada_content(apps, SimpleNamespace(connection=connection))
        plan.refresh_from_db()
        subscription.refresh_from_db()
        profile.refresh_from_db()
        self.assertEqual((plan.name, plan.features), ("Pass E-Shelle Canada", ["Coach E-Shelle Canada"]))
        self.assertEqual((plan.slug, plan.price_xaf), ("eshelle-canada-cad-30", 9000))
        self.assertEqual((subscription.plan_id, subscription.payment_ref), (plan.pk, "PAID-123"))
        self.assertEqual((profile.name, profile.public_slug), ("E-Shelle Canada", "e-shelle-canada-douala"))
        self.assertFalse(profile.logo)


class PublicIdentityTests(SimpleTestCase):
    def test_payment_link_has_correct_phone_and_cleans_stored_plan_labels(self):
        link = payment_request_url(brand="E-Shelle Canada", service="E-Shelle Premium",
                                   details="Groupe E-SHELLE", amount="9 000 FCFA", user=AnonymousUser())
        self.assertEqual(urlparse(link).path, "/237693649944")
        message = parse_qs(urlparse(link).query)["text"][0]
        self.assertIn("Bonjour E-Shelle Canada", message)
        self.assertIn("9 000 FCFA", message)
        self.assertNotIn("immigration97", message.lower())

    @override_settings(WHATSAPP_SUPPORT="237680625082")
    def test_other_apps_keep_their_contact(self):
        link = payment_request_url(service="E-Shelle Premium")
        self.assertEqual(urlparse(link).path, "/237680625082")
        self.assertIn("E-Shelle", unquote(link))
        self.assertEqual(public_text("E-Shelle"), "E-Shelle")

    @override_settings(TEMPLATES=TEMPLATES)
    def test_legacy_upgrade_renders_clean_prep_offer_without_saving_plan(self):
        request = RequestFactory().get("/accounts/upgrade/?app=prep", HTTP_HOST="e-shelle.com")
        ImmigrationDomainMiddleware(lambda r: None)(request)
        request.user = CustomUser(username="learner", email="learner@example.com")
        plan = AppPlan(pk=42, app_key="prep", name="E-Shelle Français Premium", level="pro",
                       price_xaf=9000, duration_days=30, is_active=True,
                       features=["Groupe WhatsApp E-Shelle"], description="Coach E-Shelle")
        with patch("accounts.views.AppPlan.objects.filter") as query, patch(
                "accounts.views.AppSubscription.get_active_for_user", return_value=None):
            query.return_value.exclude.return_value.order_by.return_value.filter.return_value = [plan]
            response = upgrade(request)
        html = response.content.decode()
        self.assertIn("E-Shelle Canada", html)
        self.assertIn("wa.me/237693649944", html)
        self.assertNotIn("immigration97", html.lower())
        self.assertNotIn("237680625082", html)
        self.assertEqual(plan.name, "E-Shelle Français Premium")
        self.assertEqual(plan.features, ["Groupe WhatsApp E-Shelle"])

    @override_settings(DEFAULT_FROM_EMAIL="E-Shelle <mail@example.com>")
    def test_verification_email_brand_and_configured_sender(self):
        request = SimpleNamespace(site_brand="E-Shelle Canada")
        user = SimpleNamespace(first_name="Learner", username="learner", email="learner@example.com")
        with patch("accounts.views.send_mail") as send:
            _envoyer_code_verification(user, "123456", request=request)
        payload = send.call_args.kwargs
        self.assertNotIn("immigration97", (payload["subject"] + payload["message"] + payload["html_message"]).lower())
        self.assertIn("E-Shelle Canada", payload["subject"])
        self.assertEqual(payload["from_email"], "E-Shelle Canada <mail@example.com>")

    @override_settings(DEFAULT_FROM_EMAIL="E-Shelle <mail@example.com>")
    def test_allauth_email_body_and_subject_are_branded(self):
        request = RequestFactory().get("/")
        request.is_canada_space = True
        adapter = AccountAdapter(request)
        original = EmailMultiAlternatives("E-Shelle", "E-Shelle reset", "mail@example.com", ["user@example.com"])
        original.attach_alternative("<p>E-Shelle</p>", "text/html")
        with patch.object(DefaultAccountAdapter, "render_mail", return_value=original):
            message = adapter.render_mail("account/email/password_reset", "user@example.com", {"request": request})
        self.assertEqual(message.subject, "E-Shelle Canada")
        self.assertEqual(message.body, "E-Shelle Canada reset")
        self.assertEqual(message.alternatives[0][0], "<p>E-Shelle Canada</p>")
        self.assertEqual(message.from_email, "E-Shelle Canada <mail@example.com>")

    def test_receipt_uses_brand_contact_and_preserves_amount(self):
        from billing.pdf import build_receipt_pdf
        from decimal import Decimal
        from django.utils import timezone
        receipt = SimpleNamespace(receipt_number="R-123", issued_at=timezone.now(),
            get_status_display=lambda: "Payé", client_full_name="Learner",
            client_email="user@example.com", client_phone="", service_name="E-Shelle Premium",
            service_description="Préparation E-Shelle", amount=Decimal("9000"), currency="XAF",
            payment_method="MTN", transaction_id="TX-123")
        with patch("billing.pdf.canvas.Canvas") as canvas:
            build_receipt_pdf(receipt, brand="E-Shelle Canada")
        text = " ".join(str(call.args[-1]) for call in canvas.return_value.drawString.call_args_list)
        self.assertNotIn("immigration97", text.lower())
        self.assertIn("+237 693 649 944", text)
        self.assertIn("9 000 XAF", text)
        self.assertEqual(receipt.service_name, "E-Shelle Premium")

    def test_allauth_html_only_email_is_supported(self):
        request = RequestFactory().get("/")
        request.is_canada_space = True
        original = EmailMessage("E-Shelle", "<p>E-Shelle</p>", "old@example.com", ["user@example.com"])
        with patch.object(DefaultAccountAdapter, "render_mail", return_value=original):
            message = AccountAdapter().render_mail("prefix", "user@example.com", {"request": request})
        self.assertEqual(message.body, "<p>E-Shelle Canada</p>")

    def test_historical_nested_feedback_is_branded_without_mutation(self):
        original = {"recommendations": ["Cours E-SHELLE"], "score": 90}
        self.assertEqual(public_text(original, "E-Shelle Canada"),
                         {"recommendations": ["Cours E-Shelle Canada"], "score": 90})
        self.assertEqual(original["recommendations"], ["Cours E-SHELLE"])

    def test_branding_preserves_current_urls_and_updates_old_copy(self):
        text = "E-Shelle Canada · https://e-shelle.com/canada/ · Immigration97 (https://immigration97.com/canada/)"
        self.assertEqual(
            public_text(text, "E-Shelle Canada"),
            "E-Shelle Canada · https://e-shelle.com/canada/ · E-Shelle Canada (https://e-shelle.com/canada/)",
        )
