from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.shortcuts import redirect
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .hospitality_models import HospitalityProfile, StayCalendarBlock, StayDeposit, StayRequest, StayUnit
from .models import BusinessProfile


@override_settings(SECURE_SSL_REDIRECT=False)
class HospitalityTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = get_user_model().objects.create_user(username="reception")
        cls.outsider = get_user_model().objects.create_user(username="another-reception")
        cls.business = BusinessProfile.objects.create(owner=cls.owner, name="Résidence du Jardin", module="services")
        cls.other_business = BusinessProfile.objects.create(owner=cls.outsider, name="Autre résidence", module="services")
        cls.profile = HospitalityProfile.objects.create(business=cls.business, enabled=True, kind="furnished")
        cls.other_profile = HospitalityProfile.objects.create(business=cls.other_business, enabled=True, kind="hotel")
        cls.unit = StayUnit.objects.create(profile=cls.profile, name="Studio jardin", nightly_rate=25000, capacity=2)
        cls.other_unit = StayUnit.objects.create(profile=cls.other_profile, name="Suite", nightly_rate=35000, capacity=4)
        cls.arrival = timezone.localdate() + timedelta(days=5)
        cls.departure = cls.arrival + timedelta(days=2)

    def request_payload(self, **changes):
        url = reverse("business:stay_request", args=[self.business.public_slug])
        form = self.client.get(url).context["form"]
        return url, {
            "unit": self.unit.pk, "arrival": self.arrival, "departure": self.departure,
            "guests": 2, "guest_name": "Voyageur Démo", "guest_phone": "699 123 456",
            "submission": form.initial["submission"], **changes,
        }

    def make_stay(self, **changes):
        return self.profile.requests.create(**{
            "unit": self.unit, "arrival": self.arrival, "departure": self.departure,
            "guests": 2, "guest_name": "Voyageur Démo", "guest_phone": "+237699123456", **changes,
        })

    def test_sales_demo_previews_request_without_creating_one(self):
        response = self.client.get(reverse("business:hospitality_sales"), {
            "demo": 1, "unit": "Studio meublé", "arrival": self.arrival, "departure": self.departure, "guests": 2,
        })
        self.assertContains(response, "15 000 FCFA")
        self.assertEqual(response.context["demo_stay"]["nights"], 2)
        self.assertFalse(StayRequest.objects.exists())

    def test_public_request_is_idempotent_and_private(self):
        url, payload = self.request_payload()
        first = self.client.post(url, payload)
        self.assertEqual(first.status_code, 302)
        self.assertEqual(self.client.post(url, payload).url, first.url)
        stay = StayRequest.objects.get()
        self.assertEqual((stay.guest_phone, stay.nights), ("+237699123456", 2))
        self.assertNotContains(self.client.get(first.url), stay.guest_phone)
        self.client.force_login(self.outsider)
        self.assertEqual(self.client.get(reverse("business:hospitality_stay", args=[self.business.pk, stay.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("business:hospitality_reception", args=[self.business.pk])).status_code, 404)

    def test_invalid_guest_count_wrong_unit_and_disabled_profile(self):
        url, payload = self.request_payload(guests=3)
        self.assertContains(self.client.post(url, payload), "peut accueillir 2")
        self.assertEqual(self.client.post(url, {**payload, "unit": self.other_unit.pk}).status_code, 200)
        self.assertFalse(StayRequest.objects.exists())
        self.profile.enabled = False
        self.profile.save(update_fields=["enabled"])
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_confirmed_stay_blocks_overlap_and_counts_confirmed_nights(self):
        first = self.make_stay()
        overlapping = self.make_stay()
        adjacent = self.make_stay(arrival=self.departure, departure=self.departure + timedelta(days=1))
        self.client.force_login(self.owner)
        offer = {"status": "confirmed", "quoted_total": 50000}
        url = reverse("business:hospitality_stay", args=[self.business.pk, first.pk])
        self.assertEqual(self.client.post(url, offer).status_code, 302)
        url = reverse("business:hospitality_stay", args=[self.business.pk, overlapping.pk])
        self.assertContains(self.client.post(url, offer), "déjà bloqué")
        url = reverse("business:hospitality_stay", args=[self.business.pk, adjacent.pk])
        self.assertEqual(self.client.post(url, offer).status_code, 302)
        summary = self.client.get(reverse("business:hospitality_reception", args=[self.business.pk])).context["summary"]
        self.assertEqual((summary["requests"], summary["confirmed"], summary["nights"]), (3, 2, 3))

    def test_import_blocks_nights_without_exposing_guest_information_in_feed(self):
        stay = self.make_stay(status="confirmed")
        self.client.force_login(self.owner)
        url = reverse("business:hospitality_unit", args=[self.business.pk, self.unit.pk])
        arrival = self.departure + timedelta(days=3)
        calendar = (
            "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VEVENT\r\n"
            f"DTSTART;VALUE=DATE:{arrival:%Y%m%d}\r\nDTEND;VALUE=DATE:{arrival + timedelta(days=2):%Y%m%d}\r\n"
            "SUMMARY:Nom privé\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
        )
        response = self.client.post(url, {"action": "import", "source": "Plateforme", "calendar_file": SimpleUploadedFile("stays.ics", calendar.encode())})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(StayCalendarBlock.objects.get().arrival, arrival)
        self.client.logout()
        url, payload = self.request_payload(arrival=arrival, departure=arrival + timedelta(days=1))
        self.assertContains(self.client.post(url, payload), "n’est plus disponible")
        feed = self.client.get(reverse("business:hospitality_calendar", args=[self.unit.calendar_key]))
        self.assertContains(feed, f"DTSTART;VALUE=DATE:{stay.arrival:%Y%m%d}")
        self.assertNotContains(feed, stay.guest_phone)
        self.assertNotContains(feed, "Nom privé")

    @override_settings(CAMPAY_MODE="production", CAMPAY_PUBLIC_BASE_URL="https://e-shelle.com")
    @patch("payments.views._start_campay_checkout", return_value=redirect("https://pay.campay.net/demo"))
    def test_deposit_checkout_is_idempotent_and_reception_requires_verified_payment(self, start_checkout):
        stay = self.make_stay(status="offer", quoted_total=50000, deposit_amount=10000)
        pay_url = reverse("business:stay_payment", args=[stay.reference])
        with override_settings(HOSPITALITY_CAMPAY_BUSINESS_IDS=str(self.business.pk)):
            self.client.post(pay_url)
            self.client.post(pay_url)
        start_checkout.assert_called_once()
        payment = StayDeposit.objects.get(stay=stay).payment
        self.assertEqual(payment.montant, 10000)
        self.client.force_login(self.owner)
        url = reverse("business:hospitality_stay", args=[self.business.pk, stay.pk])
        decision = {"status": "confirmed", "quoted_total": 50000, "deposit_amount": 10000}
        self.assertContains(self.client.post(url, decision), "Attends la vérification de l’acompte")
        payment.statut = "pending_awaiting_manual_validation"
        payment.metadata = {"campay": {"mode": "production", "provider_status": "SUCCESSFUL", "verified_at": timezone.now().isoformat()}}
        payment.save(update_fields=["statut", "metadata"])
        self.assertEqual(self.client.post(url, decision).status_code, 302)
        stay.refresh_from_db()
        self.assertEqual(stay.status, StayRequest.Status.CONFIRMED)

    @patch("payments.campay.reconcile_transaction")
    def test_guest_can_recheck_pending_payment_without_confirming_stay(self, reconcile):
        from payments.models import Transaction

        stay = self.make_stay(status="offer", quoted_total=50000, deposit_amount=10000)
        payment = Transaction.objects.create(type_tx="service", methode="campay", montant=10000,
                                             statut="en_attente", ref_operateur="acompte-test")
        StayDeposit.objects.create(stay=stay, payment=payment)
        receipt = reverse("business:stay_receipt", args=[stay.reference])
        check = reverse("business:stay_payment_check", args=[stay.reference])
        self.assertContains(self.client.get(receipt), "Vérifier mon paiement")
        self.assertEqual(self.client.post(check).url, receipt)
        self.assertEqual(self.client.post(check).url, receipt)
        reconcile.assert_called_once_with(payment)
        stay.refresh_from_db()
        self.assertEqual(stay.status, StayRequest.Status.OFFER)
