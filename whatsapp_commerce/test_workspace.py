from datetime import timedelta
from unittest.mock import patch, Mock

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from . import test_business_agents as fixtures
from .agent_finance import balance, credit_verified_request
from .inbox import _refund_ai_credit, _reserve_ai_credit
from .models import AgentMonthlyCost, AgentWorkspace, CreditRequest, SalesBrief
from .training_engine import trained_reply, tool_link
from .workspace import usage, ROLES


class WorkspaceTests(TestCase):
    def setUp(self):
        fixtures.BusinessAgentsTests.setUp(self)
        self.client.force_login(self.owner)
        self.url = reverse("whatsapp_commerce:workspace", args=[self.business.pk])

    def enable(self):
        self.client.post(self.url, {"action": "roles", "roles": list(ROLES), "memory": "on"})

    def reply(self, body):
        with patch("whatsapp_commerce.training_engine.is_immigration_inbox", return_value=True):
            return trained_reply(self.business, self.connection, body, contact=self.contact, job=Mock(), history=[])

    def test_dashboard_and_privacy(self):
        self.assertContains(self.client.get(self.url), "Piloter mes agents")
        self.reply("Je veux préparer le TCF")
        self.assertFalse(SalesBrief.objects.exists())
        self.enable()
        self.assertEqual(len(AgentWorkspace.objects.get().roles), 7)
        self.reply("Je suis électricien au Canada, bac technique")
        self.assertIn(tool_link("cv_ca"), self.reply("Et ensuite ?"))
        self.reply("Quel est le prix ? Mon budget est de 5000 XAF")
        self.assertTrue(SalesBrief.objects.get().priority)
        self.assertContains(self.client.get(self.url), "Prioritaire")
        self.reply("Oublie mon projet")
        self.assertFalse(SalesBrief.objects.exists())
        self.client.force_login(get_user_model().objects.create_user(username="other-owner"))
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.assertEqual(self.client.post(self.url, {"action": "roles"}).status_code, 404)

    def test_memory_expiry_and_safety(self):
        self.enable()
        self.reply("Préparer le TCF")
        self.assertIn(tool_link("daily"), self.reply("Un exercice"))
        self.assertIsNone(self.reply("Je veux un conseiller"))
        self.assertIsNone(self.reply("STOP"))
        SalesBrief.objects.update(updated_at=timezone.now()-timedelta(days=91))
        self.assertNotIn(tool_link("daily"), self.reply("Un exercice"))
        self.client.post(self.url, {"action": "roles"})
        self.assertFalse(SalesBrief.objects.exists())

    @patch("whatsapp_commerce.workspace.schedule_sales_follow_ups")
    def test_follow_requires_consent_and_confirmation(self, schedule):
        self.enable()
        self.reply("Je veux acheter")
        data = {"brief": SalesBrief.objects.get().pk, "action": "follow"}
        self.assertEqual(self.client.post(self.url, data).status_code, 400)
        data["confirm"] = "yes"
        self.client.post(self.url, data)
        schedule.assert_not_called()
        self.contact.consent_marketing = True
        self.contact.save()
        self.client.post(self.url, data)
        schedule.assert_called_once()

    def test_credit_and_margin(self):
        for _ in range(2):
            self.client.post(self.url, {"action": "recharge", "quantity": "25"})
        row = CreditRequest.objects.get()
        with self.assertRaises(PermissionError):
            credit_verified_request(row.pk, "TEST", 500, self.owner)
        admin = get_user_model().objects.create_user(username="staff", is_staff=True, is_superuser=True)
        self.assertTrue(credit_verified_request(row.pk, "TEST", 500, admin))
        self.assertFalse(credit_verified_request(row.pk, "TEST", 500, admin))
        self.assertTrue(_reserve_ai_credit(self.business, "Transcription"))
        self.assertEqual(usage(self.business)["Transcription"], 1)
        _refund_ai_credit(self.business, "Transcription")
        self.assertEqual(usage(self.business)["Transcription"], 0)
        self.business.refresh_from_db()
        self.assertEqual(self.business.ai_credits, 30)
        cost = AgentMonthlyCost(business=self.business, month=timezone.localdate().replace(day=1),
                                text_xaf=10, transcription_xaf=10, synthesis_xaf=10, other_xaf=10)
        self.assertEqual(balance(cost), (500, 0, 460))

    def test_country_switch_and_budget(self):
        from .tasks import expire_sales_briefs
        self.enable()
        self.reply("Je veux préparer le TCF")
        self.assertIn(reverse("billing:pricing"), self.reply("Quel est le prix"))
        self.reply("Mon budget est de 250 000 FCFA")
        self.assertEqual(SalesBrief.objects.get().signals["budget"], "250 000 FCFA")
        self.reply("Je cherche un emploi en Allemagne")
        self.assertNotIn("budget", SalesBrief.objects.get().signals)
        self.assertIn(tool_link("cv_de"), self.reply("Mon projet"))
        SalesBrief.objects.update(updated_at=timezone.now()-timedelta(days=91))
        self.assertEqual(expire_sales_briefs(), 1)

    def test_recharge_admin(self):
        from .admin import VerifiedRecharge
        row = CreditRequest.objects.create(business=self.business, quantity=25)
        data = {"amount_xaf": "500", "reference": "TEST"}
        self.assertFalse(VerifiedRecharge(data, instance=row).is_valid())
        data["verified"] = "on"
        self.assertTrue(VerifiedRecharge(data, instance=row).is_valid())
        admin = get_user_model().objects.create_user(username="admin", is_staff=True, is_superuser=True)
        credit_verified_request(row.pk, "test", 500, admin)
        row = CreditRequest.objects.create(business=self.business, quantity=50)
        self.assertFalse(VerifiedRecharge(data, instance=row).is_valid())

    def test_journey_uses_active_catalog_and_current_number(self):
        from business.models import BusinessCatalogItem
        from business.sectors import inventory_url
        from .models import AgentAnswer

        AgentAnswer.objects.create(business=self.business, questions="Prix ?", answer="Sur devis", published=True)
        item = BusinessCatalogItem.objects.create(business=self.business, title="Atelier", is_active=False)
        response = self.client.get(self.url)
        self.assertEqual(response.context["offer_count"], 0)
        self.assertEqual(response.context["steps"][1][2], inventory_url(self.business, add=True))
        self.assertFalse(response.context["enabled"])
        self.assertFalse(response.context["connected"])
        self.assertContains(response, 'data-provider-path="%s"' % self.business.pk, count=1)
        self.assertContains(response, "?payment=review")
        item.is_active = True
        item.save()
        self.assertEqual(self.client.get(self.url).context["offer_count"], 1)

    def test_journey_navigation_and_payment_filters(self):
        from business.models import BusinessCatalogItem
        from decimal import Decimal
        from .models import WhatsAppDraftOrder
        from .orchestrator import confirm_draft_order

        orders = reverse("whatsapp_commerce:order_operations", args=[self.business.pk])
        for route in ("training", "business_dashboard", "agent_center", "order_operations", "today"):
            with self.subTest(route=route):
                response = self.client.get(reverse("whatsapp_commerce:"+route, args=[self.business.pk]))
                self.assertContains(response, 'data-provider-path="%s"' % self.business.pk, count=1)
                self.assertContains(response, orders)
        item = BusinessCatalogItem.objects.create(business=self.business, title="Diagnostic")
        order = WhatsAppDraftOrder.objects.create(
            business=self.business, connection=self.connection, contact=self.contact, catalog_item=item,
            unit_price=Decimal("4000"), total_price=Decimal("4000"),
            status=WhatsAppDraftOrder.Status.AWAITING_CONFIRMATION,
        )
        payment = confirm_draft_order(self.contact.phone, "oui", business=self.business)["transaction"]
        def count(state):
            return self.client.get(orders, {"payment": state}).context["page"].paginator.count
        self.assertEqual((count("review"), count("verified")), (1, 0))
        payment.statut, payment.methode = "succes", "manuel"
        payment.save()
        self.assertEqual((count("review"), count("verified")), (0, 1))
        order.refresh_from_db()
        order.boutique_order.statut = "remboursee"
        order.boutique_order.save()
        self.assertEqual((count("review"), count("verified"), count("closed")), (0, 0, 1))
