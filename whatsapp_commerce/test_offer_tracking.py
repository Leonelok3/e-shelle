import io
import tempfile
from datetime import time, timedelta
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, quote, urlsplit

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from adgen.models import AdCampaign, StudioUsage
from adgen.services.studio_offers import owned_offers, source_for, variant_summary, variant_url
from business.models import BusinessCatalogItem, BusinessProfile
from immobilier_cameroun.models import Bien, StatutBien, StatutVisite
from payments.campay import reconcile_transaction
from salonhub.bookings.models import Appointment
from salonhub.salons.models import OpeningHour, Salon, Service
from social_studio.models import Channel, EditorialBrief
from social_studio.offers import current_offer, tracked_url
from social_studio.reporting import activity

from .inbox import _save_inbound
from .follow_ups import review_cases
from .models import BusinessWhatsAppActivation, BusinessWhatsAppBooking, BusinessWhatsAppConnection, WhatsAppDraftOrder, WhatsAppOfferClick
from .reply_jobs import process_reply_job


@override_settings(WHATSAPP_COMMERCE_AI_ENABLED=True, CAMPAY_PUBLIC_BASE_URL="https://e-shelle.com")
class OfferTrackingTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user(username="offers-owner")
        self.business, self.connection, self.activation = self.profile("Restaurant Test", BusinessProfile.Module.RESTO, 1)
        self.item = BusinessCatalogItem.objects.create(
            business=self.business, title="Poulet braisé", item_type=BusinessCatalogItem.ItemType.MENU,
            price_label="4 500 F CFA", stock_quantity=5,
        )
        self.sender = "237699000055"
        self.sequence = 0

    def profile(self, name, module, number):
        business = BusinessProfile.objects.create(
            owner=self.owner, module=module, name=name, city="Douala", plan=BusinessProfile.Plan.BUSINESS,
            activation_status=BusinessProfile.ActivationStatus.ACTIVE,
            subscription_expires_at=timezone.now() + timedelta(days=10), ai_credits=25,
        )
        connection = BusinessWhatsAppConnection.objects.create(
            business=business, waba_id=f"waba-{number}", phone_number_id=f"phone-{number}",
            display_phone_number=f"+23769900009{number}",
            status=BusinessWhatsAppConnection.Status.ACTIVE, agent_enabled=True,
        )
        connection.set_access_token("mock-token")
        connection.save(update_fields=["access_token_encrypted"])
        activation = BusinessWhatsAppActivation.objects.create(connection=connection, assist_sales=True)
        return business, connection, activation

    def test_share_networks_encode_the_correct_offer_and_never_a_management_url(self):
        import re
        from html import unescape
        self.client.force_login(self.owner)
        self.item.title = "Menu épicé & thé #2 + café"
        self.item.save()
        hidden = BusinessCatalogItem.objects.create(business=self.business, title="Brouillon", is_active=False)
        report = reverse("whatsapp_commerce:offer_report", args=[self.business.pk])
        html = self.client.get(report).content.decode()
        self.assertEqual(html.count('class="es-share-box"'), 2)
        self.assertEqual(html.count("window.esProviderSharing=true"), 1)
        self.assertNotIn(f'id="offer-message-{hidden.pk}"', html)
        for domain, field in (("www.facebook.com", "u"), ("www.linkedin.com", "url"),
                              ("twitter.com", "url"), ("t.me", "url"), ("wa.me", "text")):
            links = [urlsplit(unescape(h)) for h in re.findall(r'href="(https://[^"]+)"', html)]
            values = [parse_qs(link.query)[field][0] for link in links if link.hostname == domain and field in parse_qs(link.query)]
            path = reverse("whatsapp_commerce:catalogue_offer", args=[self.business.public_slug, self.item.pk])
            self.assertTrue(any(path in value for value in values), domain)
            self.assertFalse(any(report in value for value in values))
        self.assertIn(self.item.title, unescape(html))
        self.client.logout()
        for url in (path, self.business.get_absolute_url(), reverse("business_public_catalogue", args=[self.business.public_slug])):
            self.assertContains(self.client.get(url), "www.linkedin.com/sharing/share-offsite/")

    def test_private_listing_share_only_uses_whatsapp_and_studio_stays_scoped(self):
        self.business.activation_status = BusinessProfile.ActivationStatus.DEMO
        self.business.whatsapp = "+237699000091"
        self.business.save()
        self.client.force_login(self.owner)
        report = reverse("whatsapp_commerce:offer_report", args=[self.business.pk])
        response = self.client.get(report)
        self.assertContains(response, 'data-url="https://wa.me/237699000091?text=')
        self.assertNotContains(response, 'data-url="https://e-shelle.com/b/')
        self.assertContains(self.client.get(reverse("business:first_results", args=[self.business.pk]),
                                            {"offer": self.item.pk}), 'id="share-first-offer"')
        studio = reverse("social_studio:opportunities")
        page = self.client.get(studio, {"fiche": self.business.pk})
        self.assertContains(page, report)
        self.assertFalse(page.context["form"].errors)
        self.assertEqual(page.context["cards"], [])
        self.client.force_login(get_user_model().objects.create_user(username="outside-share"))
        self.assertEqual(self.client.get(report).status_code, 404)
        self.assertNotContains(self.client.get(studio, {"fiche": self.business.pk}), self.business.name)

    def item_click(self, item):
        return reverse("whatsapp_commerce:catalogue_offer_whatsapp", args=[item.business.public_slug, item.pk])

    def test_monthly_course_routes_first_month_to_centre_and_owner_verifies_payment(self):
        business, connection, _ = self.profile("Groupe Mapex", BusinessProfile.Module.EDU, 4)
        item = business.catalog_items.create(title="Mathématiques et physique", item_type=BusinessCatalogItem.ItemType.SERVICE,
                                             price_label="10 000 XAF / mois")
        with override_settings(WHATSAPP_CAMPAY_BUSINESS_IDS=str(business.pk)):
            self.assertIn("préparer une demande d’inscription", self.send(self.prefilled_message(self.item_click(item)), connection=connection))
            self.assertIn("le premier mois coûte 10 000 F CFA", self.send("COMMANDER", connection=connection))
            reply = self.send("OUI", connection=connection)
            self.assertIn("Le centre te confirme la place", reply)
            self.assertNotIn("https://", reply)
        draft = business.whatsapp_draft_orders.get()
        payment = draft.payment_transaction
        self.assertEqual((payment.montant, payment.methode, payment.statut), (10000, "mtn_momo", "pending_awaiting_manual_validation"))
        self.assertFalse(payment.payment_link)

        update = reverse("whatsapp_commerce:order_operations_update", args=[business.pk, draft.pk])
        self.client.force_login(get_user_model().objects.create_user(username="not-the-centre-owner"))
        self.assertEqual(self.client.post(update, {"action": "confirm_course_payment", "payment_received": "yes"}).status_code, 404)
        self.client.force_login(self.owner)
        orders = reverse("whatsapp_commerce:order_operations", args=[business.pk])
        self.assertContains(self.client.get(orders), "Enregistrer le règlement")
        self.client.post(update, {"action": "confirm_course_payment"})
        payment.refresh_from_db()
        self.assertEqual(payment.statut, "pending_awaiting_manual_validation")
        self.client.post(update, {"action": "confirm_course_payment", "payment_received": "yes"})
        payment.refresh_from_db()
        recorded = payment.metadata["course_payment"]
        self.client.post(update, {"action": "confirm_course_payment", "payment_received": "yes"})
        payment.refresh_from_db()
        draft.boutique_order.refresh_from_db()
        self.assertEqual((payment.statut, payment.methode, draft.boutique_order.statut), ("succes", "manual", "payee"))
        self.assertEqual(payment.metadata["course_payment"], recorded)
        self.assertNotContains(self.client.get(orders), "Expédiée")

    def test_monthly_course_requires_new_confirmation_if_price_changes(self):
        business, connection, _ = self.profile("Groupe Mapex", BusinessProfile.Module.EDU, 4)
        item = business.catalog_items.create(title="Anglais", item_type=BusinessCatalogItem.ItemType.SERVICE,
                                             price_label="25 000 XAF / mois")
        self.send(self.prefilled_message(self.item_click(item)), connection=connection)
        self.assertIn("25 000 F CFA", self.send("COMMANDER", connection=connection))
        item.price_label = "30 000 XAF / mois"
        item.save(update_fields=["price_label"])
        self.assertIn("ont changé", self.send("OUI", connection=connection))
        self.assertFalse(business.boutique_orders.exists())
        self.assertIn("30 000 F CFA", self.send("COMMANDER", connection=connection))

    def social_link(self, path, business, kind, offer_id):
        brief = EditorialBrief.objects.create(
            owner=self.owner, business=business, offer_kind=kind, offer_id=offer_id, title="Publication test",
        )
        post = brief.posts.create(channel=Channel.FACEBOOK, body="Voir l’offre.")
        token = urlsplit(tracked_url(post, current_offer(brief))).query
        return post, f"{path}?{token}"

    def social_result(self, post):
        now = timezone.now()
        return activity(post.brief.posts.all(), now - timedelta(days=1), now + timedelta(days=1))[post.pk]

    def prefilled_message(self, path):
        response = self.client.get(path)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(urlsplit(response.url).hostname, "wa.me")
        return parse_qs(urlsplit(response.url).query)["text"][0]

    def send(self, body, *, connection=None, sender=None, process=True):
        self.sequence += 1
        payload = {"id": f"offers-in-{self.sequence}", "from": sender or self.sender, "type": "text", "text": {"body": body}}
        _, message, _ = _save_inbound(connection or self.connection, payload, "", timezone.now())
        if not process:
            return message, payload
        with patch("whatsapp_commerce.inbox._request_meta", return_value={
            "messages": [{"id": f"offers-out-{self.sequence}"}],
        }) as meta:
            self.assertTrue(process_reply_job(message.reply_job.pk))
        return meta.call_args.kwargs["payload"]["text"]["body"] if meta.called else ""

    def report_row(self, business, offer, *, estate=False):
        self.client.force_login(self.owner)
        response = self.client.get(reverse("whatsapp_commerce:offer_report", args=[business.pk]))
        self.assertContains(response, "Résultats par offre")
        return next(row for row in response.context["listings" if estate else "items"] if row.pk == offer.pk)

    def test_product_whatsapp_share_prefills_sales_text_and_public_link(self):
        self.item.description = "<p>Poulet grillé, servi avec des plantains.</p>"
        self.item.save(update_fields=["description"])
        inactive = self.business.catalog_items.create(title="Offre inactive", is_active=False)
        self.client.force_login(self.owner)
        response = self.client.get(
            reverse("whatsapp_commerce:offer_report", args=[self.business.pk]),
            headers={"Accept-Language": "fr"},
        )
        offer, hidden = response.context["items"]
        self.assertEqual(hidden.pk, inactive.pk)
        self.assertFalse(hasattr(hidden, "share_message"))
        path = reverse("whatsapp_commerce:catalogue_offer", args=[self.business.public_slug, self.item.pk])
        self.assertEqual(offer.share_url, f"http://testserver{path}")
        message = (
            "Poulet braisé\n\nRestaurant Test · Douala, Cameroun\n4 500 F CFA\n"
            "Poulet grillé, servi avec des plantains.\n\n"
            f"Voir et commander 👇\n{offer.share_url}"
        )
        self.assertContains(response, f'href="https://wa.me/?text={quote(message, safe="")}"')
        self.assertContains(response, f'id="offer-message-{self.item.pk}"')

    def test_owner_can_navigate_between_catalogue_and_share_without_exposing_management_links(self):
        self.item.image = "business/catalogue/poulet.jpg"
        self.item.save(update_fields=["image"])
        public_catalogue = reverse("business_public_catalogue", args=[self.business.public_slug])
        public_offer = reverse("whatsapp_commerce:catalogue_offer", args=[self.business.public_slug, self.item.pk])
        catalogue = reverse("business:catalog_manage", args=[self.business.pk])
        item_editor = reverse("business:catalog_item_edit", args=[self.business.pk, self.item.pk])
        report = reverse("whatsapp_commerce:offer_report", args=[self.business.pk])

        catalogue_page = self.client.get(public_catalogue)
        self.assertContains(catalogue_page, self.item.image.url)
        self.assertContains(catalogue_page, public_offer)
        self.assertNotContains(catalogue_page, catalogue)
        self.assertNotContains(self.client.get(public_offer), item_editor)

        self.client.force_login(self.owner)
        self.assertContains(self.client.get(public_catalogue), catalogue)
        offer_page = self.client.get(public_offer)
        self.assertContains(offer_page, item_editor)
        self.assertContains(offer_page, report)
        self.assertContains(self.client.get(catalogue), report)
        self.assertContains(self.client.get(report), catalogue)

    def test_adgen_links_attribute_each_render_only_to_its_owned_offer(self):
        campaign = AdCampaign.objects.create(
            user=self.owner, nom_produit=self.item.title, description="Un plat disponible à Douala.",
            prix="4 500 F CFA", cible="+237699000090", offer_kind="article", offer_id=self.item.pk,
        )
        outsider = get_user_model().objects.create_user(username="adgen-outside")
        self.assertFalse(owned_offers(outsider, f"article-{self.item.pk}"))
        offer = source_for(campaign)
        self.assertEqual(offer.price, "4 500 F CFA")

        for index, hook in enumerate(("Le plat du jour", "À emporter"), 1):
            job = StudioUsage.objects.create(
                user=self.owner, campaign=campaign, resource="video", status="consumed", request_key=f"adgen-{index}",
                payload={"video_url": f"/media/test-{index}.mp4", "storyboard": {"hook": hook}},
            )
            token = parse_qs(urlsplit(variant_url(offer, job)).query)["campagne"][0]
            response = self.client.get(self.item_click(self.item), {"campagne": token})
            self.assertEqual(response.status_code, 302)
            click = WhatsAppOfferClick.objects.latest("pk")
            self.assertEqual(click.adgen_render_id, job.pk)
            if index == 1:
                body = parse_qs(urlsplit(response.url).query)["text"][0]
                self.send(body, process=False)
        summary = {item["hook"]: item["conversations"] for item in variant_summary(offer, StudioUsage.objects.filter(campaign=campaign))}
        self.assertEqual(summary, {"Le plat du jour": 1, "À emporter": 0})

        unrelated = BusinessCatalogItem.objects.create(business=self.business, title="Autre plat")
        self.client.get(self.item_click(unrelated), {"campagne": token})
        self.assertIsNone(WhatsAppOfferClick.objects.latest("pk").adgen_render_id)

    def test_social_versions_get_distinct_clicks_without_crossing_offers(self):
        path = self.item_click(self.item)
        version_a, tracked_a = self.social_link(path, self.business, "article", self.item.pk)
        brief = version_a.brief
        version_b = brief.posts.create(channel=version_a.channel, version="B", body="Une autre accroche.")
        token_b = urlsplit(tracked_url(version_b, current_offer(brief))).query
        self.send(self.prefilled_message(tracked_a), process=False)
        self.prefilled_message(f"{path}?{token_b}")
        other = BusinessCatalogItem.objects.create(business=self.business, title="Autre article disponible")
        self.prefilled_message(f"{self.item_click(other)}?{token_b}")
        self.assertIsNone(WhatsAppOfferClick.objects.latest("pk").social_post_id)
        self.assertEqual(self.social_result(version_a)["conversations"], 1)
        self.assertEqual(self.social_result(version_b)["conversations"], 0)
        self.assertEqual(self.social_result(version_b)["clicks"], 1)

    def test_adgen_import_uses_the_public_price_and_copies_the_photo(self):
        self.client.force_login(self.owner)
        url = reverse("adgen:create")
        key = f"article-{self.item.pk}"
        with tempfile.TemporaryDirectory() as directory, override_settings(MEDIA_ROOT=directory):
            photo = io.BytesIO()
            Image.new("RGB", (96, 96), "#aa3410").save(photo, format="PNG")
            self.item.image.save("plat.png", ContentFile(photo.getvalue()))
            page = self.client.get(url, {"offer": key})
            self.assertContains(page, "4 500 F CFA")
            response = self.client.post(url, {"offer": key, "nom_produit": self.item.title,
                                            "description": "Un plat préparé et présenté à Douala.", "prix": "1 CFA",
                                            "cible": "+237699000055", "pays": "cm", "modules": ["titres"]})
            self.assertEqual(response.status_code, 302)
            campaign = AdCampaign.objects.get(user=self.owner)
            self.assertEqual(campaign.prix, "4 500 F CFA")
            self.assertEqual(campaign.offer_id, self.item.pk)
            self.assertTrue(campaign.photo_produit.storage.exists(campaign.photo_produit.name))

    def agenda(self, activation, service_name):
        salon = Salon.objects.create(owner=self.owner, name="Agenda", city="Douala", whatsapp_number=self.sender)
        service = Service.objects.create(salon=salon, name=service_name, price=0, duration_minutes=60)
        activation.booking_service = service
        activation.save(update_fields=["booking_service"])
        day = timezone.localdate() + timedelta(days=1)
        OpeningHour.objects.create(salon=salon, weekday=day.weekday(), start_time=time(9), end_time=time(15))
        return day

    def test_connected_catalogue_click_keeps_its_discovery_source(self):
        path = reverse("whatsapp_commerce:catalogue_offer", args=[self.business.public_slug, self.item.pk])
        self.assertContains(self.client.get(path, {"via": "wa"}), "&amp;via=wa")
        click = self.client.get(self.item_click(self.item), {"via": "wa"})
        self.assertIn("ES-", click["Location"])
        self.assertEqual(self.report_row(self.business, self.item).click_count, 1)
        self.client.force_login(self.owner)
        response = self.client.get(reverse("business:first_results", args=[self.business.pk]), HTTP_ACCEPT_LANGUAGE="fr")
        self.assertEqual(response.context["channels"], [("Statut WhatsApp", 1, 1)])
        self.assertEqual(response.context["click_count"], 1)

    def test_restaurant_report_counts_only_received_conversations_and_verified_payments(self):
        path = reverse("whatsapp_commerce:catalogue_offer", args=[self.business.public_slug, self.item.pk])
        self.assertContains(self.client.get(path), self.item.title)
        self.assertFalse(WhatsAppOfferClick.objects.exists())
        click = self.item_click(self.item)
        self.client.get(click, headers={"Sec-Purpose": "prefetch"})
        self.assertFalse(WhatsAppOfferClick.objects.exists())
        social, tracked = self.social_link(click, self.business, "article", self.item.pk)
        message = self.prefilled_message(tracked)
        row = self.report_row(self.business, self.item)
        self.assertEqual((row.click_count, row.conversation_count, row.paid_count), (1, 0, 0))
        self.assertIn(path, row.share_url)
        self.assertIn(self.item.title, self.send(message))
        self.send(self.prefilled_message(tracked))
        row = self.report_row(self.business, self.item)
        self.assertEqual((row.click_count, row.conversation_count, row.paid_count), (2, 1, 0))
        with override_settings(WHATSAPP_CAMPAY_BUSINESS_IDS=str(self.business.pk)):
            self.assertIn("9 000", self.send("COMMANDER 2 x"))
            self.assertIn("confirmée", self.send("OUI"))
        draft = WhatsAppDraftOrder.objects.get(catalog_item=self.item)
        self.assertEqual(draft.source_click.catalog_item, self.item)
        self.assertEqual(draft.source_click.social_post, social)
        campaign = AdCampaign.objects.create(user=self.owner, nom_produit=self.item.title, prix="4 500 F CFA",
                                             offer_kind="article", offer_id=self.item.pk)
        version = StudioUsage.objects.create(user=self.owner, campaign=campaign, resource="video", status="consumed",
                                             request_key="adgen-paid", payload={"video_url": "/media/adgen-paid.mp4"})
        WhatsAppOfferClick.objects.filter(pk=draft.source_click_id).update(adgen_render=version)
        versions = StudioUsage.objects.filter(pk=version.pk)
        payment = draft.payment_transaction
        self.assertEqual(self.report_row(self.business, self.item).paid_count, 0)
        payment.ref_operateur = "test-ref"
        payment.save(update_fields=["ref_operateur"])
        provider = Mock(mode="sandbox")
        provider.get_transaction.return_value = {"reference": "test-ref", "currency": "XAF", "amount": "9000", "status": "SUCCESSFUL"}
        reconcile_transaction(payment, provider)
        self.assertEqual(self.report_row(self.business, self.item).paid_count, 0)
        self.assertEqual(variant_summary(source_for(campaign), versions)[0]["paid"], 0)
        self.assertEqual(self.social_result(social)["paid"], 0)
        provider.mode = "production"
        reconcile_transaction(payment, provider)
        self.assertEqual(self.report_row(self.business, self.item).paid_count, 1)
        self.assertEqual(variant_summary(source_for(campaign), versions)[0]["paid"], 1)
        self.assertEqual(self.social_result(social)["paid"], 1)
        payment.refresh_from_db()
        payment.statut = "rembourse"
        payment.save(update_fields=["statut"])
        self.assertEqual(self.report_row(self.business, self.item).paid_count, 0)
        self.assertEqual(self.social_result(social)["paid"], 0)

    def test_agency_visit_is_attributed_to_the_correct_listing_and_report_keeps_one_result(self):
        agency, connection, activation = self.profile("Agence Test", BusinessProfile.Module.IMMOBILIER, 2)
        listing = Bien.objects.create(
            agence=agency, proprietaire=self.owner, titre="Appartement Bonapriso", ville="Douala",
            quartier="Bonapriso", prix=250000, statut=StatutBien.PUBLIE,
        )
        day = self.agenda(activation, "Visite")
        click = reverse("immobilier:whatsapp_bien", args=[listing.slug])
        social, tracked = self.social_link(click, agency, "bien", listing.pk)
        message = self.prefilled_message(tracked)
        self.assertIn(f"BIEN {listing.pk}", message)
        self.assertIn(listing.titre, self.send(message, connection=connection))
        self.assertEqual(self.report_row(agency, listing, estate=True).booking_count, 0)
        self.assertIn("Visite confirmée", self.send(f"RDV {day} 09:00", connection=connection))
        booking = BusinessWhatsAppBooking.objects.get()
        self.assertEqual(booking.source_click.property_listing, listing)
        self.assertEqual(booking.source_click.social_post, social)
        campaign = AdCampaign.objects.create(user=self.owner, nom_produit=listing.titre, prix=listing.prix_formate,
                                             offer_kind="bien", offer_id=listing.pk)
        version = StudioUsage.objects.create(user=self.owner, campaign=campaign, resource="video", status="consumed",
                                             request_key="adgen-booking", payload={"video_url": "/media/adgen-booking.mp4"})
        WhatsAppOfferClick.objects.filter(pk=booking.source_click_id).update(adgen_render=version)
        versions = StudioUsage.objects.filter(pk=version.pk)
        self.assertEqual(variant_summary(source_for(campaign), versions)[0]["bookings"], 1)
        self.assertEqual(self.social_result(social)["bookings"], 1)
        self.assertIn("Visite reportée", self.send(f"REPORTER {booking.appointment_id} {day} 11:00", connection=connection))
        row = self.report_row(agency, listing, estate=True)
        self.assertEqual((row.click_count, row.conversation_count, row.booking_count), (1, 1, 1))
        booking.property_visit.statut = StatutVisite.ANNULE
        booking.property_visit.save(update_fields=["statut"])
        self.assertEqual(self.report_row(agency, listing, estate=True).booking_count, 0)
        self.assertEqual(variant_summary(source_for(campaign), versions)[0]["bookings"], 0)
        self.assertEqual(self.social_result(social)["bookings"], 0)

    def test_services_match_the_active_agenda_and_reference_is_isolated(self):
        salon, connection, activation = self.profile("Salon Test", BusinessProfile.Module.SERVICES, 3)
        item = BusinessCatalogItem.objects.create(business=salon, title="Diagnostic", item_type="service", price_label="3 000 XAF")
        day = self.agenda(activation, "Diagnostic")
        message = self.prefilled_message(self.item_click(item))
        self.send(message, process=False)
        self.assertIsNone(WhatsAppOfferClick.objects.get().entry_message_id)
        self.assertIn("Écris RDV", self.send(message, connection=connection))
        self.send(message, connection=connection, sender="237699000057", process=False)
        self.assertIn("Rendez-vous confirmé", self.send(f"RDV {day} 09:00", connection=connection))
        row = self.report_row(salon, item)
        self.assertEqual((row.click_count, row.conversation_count, row.booking_count), (1, 1, 1))
        Appointment.objects.update(status=Appointment.Status.CANCELLED)
        self.assertEqual(self.report_row(salon, item).booking_count, 0)
        self.client.force_login(get_user_model().objects.create_user(username="offers-outsider"))
        self.assertEqual(self.client.get(reverse("whatsapp_commerce:offer_report", args=[salon.pk])).status_code, 404)
        other_path = reverse("whatsapp_commerce:catalogue_offer", args=[self.business.public_slug, item.pk])
        self.assertEqual(self.client.get(other_path).status_code, 404)

    def opportunity_page(self, business, day=None):
        query = {"fiche": business.pk}
        if day:
            query["jour"] = day.isoformat()
        return self.client.get(reverse("social_studio:opportunities"), query)

    def test_marketing_opportunity_keeps_visit_attribution_and_detects_taken_slot(self):
        agency, connection, activation = self.profile("Agence Marketing", BusinessProfile.Module.IMMOBILIER, 3)
        listing = Bien.objects.create(
            agence=agency, proprietaire=self.owner, titre="Appartement disponible", ville="Douala",
            quartier="Bonapriso", prix=250000, statut=StatutBien.PUBLIE,
        )
        day = self.agenda(activation, "Visite")
        self.client.force_login(self.owner)
        response = self.opportunity_page(agency, day)
        self.assertContains(response, listing.titre)
        self.assertIn("09:00 et 10:00", response.context["cards"][0]["detail"])
        token = response.context["cards"][0]["token"]
        prepare = reverse("social_studio:prepare_opportunity")
        outsider = get_user_model().objects.create_user(username="marketing-outsider")
        self.client.force_login(outsider)
        self.client.post(prepare, {"opportunity": token})
        self.assertFalse(EditorialBrief.objects.exists())
        self.client.force_login(self.owner)
        self.client.post(prepare, {"opportunity": token})
        self.client.post(prepare, {"opportunity": token})
        brief = EditorialBrief.objects.get()
        self.assertEqual(brief.posts.count(), 3)
        post = brief.posts.get(channel=Channel.FACEBOOK)
        offer = current_offer(brief)
        post.reviewed_price = offer.price
        post.stage = "ready"
        post.save(update_fields=["reviewed_price", "stage"])
        edit = reverse("social_studio:post", args=[post.pk])
        self.assertContains(self.client.get(edit), "Lien suivi de cette version")
        path = reverse("immobilier:whatsapp_bien", args=[listing.slug])
        query = urlsplit(tracked_url(post, offer)).query
        self.send(self.prefilled_message(f"{path}?{query}"), connection=connection)
        self.assertIn("Visite confirmée", self.send(f"RDV {day} 09:00", connection=connection))
        self.assertContains(self.client.get(edit), "Un créneau annoncé a été pris ou est passé")
        self.client.post(reverse("social_studio:publish", args=[post.pk]), {"published_url": "https://example.com/visite"})
        post.refresh_from_db()
        self.assertEqual(post.stage, "ready")
        dashboard = self.opportunity_page(agency, day)
        self.assertContains(dashboard, "1 rendez-vous confirmé")
        self.assertContains(dashboard, "À revoir")
        self.assertIn("10:00 et 11:00", dashboard.context["cards"][0]["detail"])

    def test_salon_opportunity_does_not_count_overlapping_slots(self):
        business, _, activation = self.profile("Salon Marketing", BusinessProfile.Module.SERVICES, 4)
        item = BusinessCatalogItem.objects.create(business=business, title="Tresses", item_type="service", price_label="6 000 F CFA")
        day = self.agenda(activation, "Tresses")
        activation.booking_service.duration_minutes = 60
        activation.booking_service.save(update_fields=["duration_minutes"])
        self.client.force_login(self.owner)
        page = self.opportunity_page(business, day)
        self.assertContains(page, "09:00 et 10:00")
        token = page.context["cards"][0]["token"]
        self.client.post(reverse("social_studio:prepare_opportunity"), {"opportunity": token})
        brief = EditorialBrief.objects.get()
        self.assertEqual(brief.offer_id, item.pk)
        post = brief.posts.get(channel=Channel.FACEBOOK)
        edit = reverse("social_studio:post", args=[post.pk])
        result = self.client.post(edit, {
            "body": post.body, "stage": "planned", "revision": post.revision, "confirm_price": "on",
            "expected_offer_price": current_offer(brief).price, "scheduled_at": f"{day}T09:15",
        })
        self.assertContains(result, "Planifie la diffusion avant le premier créneau annoncé.", status_code=400)

    def test_restock_requires_a_real_stock_transition_and_invalidates_old_campaign(self):
        self.client.force_login(self.owner)
        page = self.opportunity_page(self.business)
        self.assertNotContains(page, "Retour en stock")
        self.item.stock_quantity = 0
        self.item.save(update_fields=["stock_quantity"])
        self.item.stock_quantity = 3
        self.item.save(update_fields=["stock_quantity"])
        page = self.opportunity_page(self.business)
        self.assertContains(page, "Retour en stock")
        token = page.context["cards"][0]["token"]
        self.client.post(reverse("social_studio:prepare_opportunity"), {"opportunity": token})
        brief = EditorialBrief.objects.get()
        self.assertEqual(brief.opportunity["kind"], "stock")
        self.item.stock_quantity = 0
        self.item.save(update_fields=["stock_quantity"])
        self.assertContains(self.opportunity_page(self.business), "À revoir")
        self.item.stock_quantity = 2
        self.item.save(update_fields=["stock_quantity"])
        page = self.opportunity_page(self.business)
        self.assertEqual(len(page.context["cards"]), 1)
        self.assertIsNone(page.context["cards"][0]["brief"])


    def test_no_payment_from_a_stale_price_or_an_unsupported_currency(self):
        self.send(self.prefilled_message(self.item_click(self.item)))
        self.assertIn("4 500", self.send("COMMANDER"))
        BusinessCatalogItem.objects.filter(pk=self.item.pk).update(price_label="5 000 XAF")
        self.assertIn("nouveau récapitulatif", self.send("OUI"))
        self.assertEqual(WhatsAppDraftOrder.objects.get().status, WhatsAppDraftOrder.Status.CANCELLED)
        BusinessCatalogItem.objects.filter(pk=self.item.pk).update(price_label="15 EUR")
        self.assertIn("prix de cet article", self.send("COMMANDER"))
        self.assertFalse(WhatsAppDraftOrder.objects.filter(status=WhatsAppDraftOrder.Status.CONFIRMED).exists())
        self.assertEqual(review_cases(self.business).get().follow_up_item, self.item)
