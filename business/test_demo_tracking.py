import uuid
from importlib import import_module
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

from django.apps import apps
from django.contrib.auth import get_user_model
from django.contrib.admin.sites import AdminSite
from django.test import Client, RequestFactory, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from whatsapp_commerce.inbox import _save_inbound
from whatsapp_commerce.models import BusinessWhatsAppConnection

from .admin import HomeAdSlideAdmin
from .models import BusinessProfile, HomeAdSlide, PageDemoInteraction


class DemoTrackingTests(TestCase):
    def slide(self, page, **kwargs):
        return HomeAdSlide.objects.create(
            title="Démo", media_type="video", featured_page=page,
            video_url="https://example.com/demo.mp4", **kwargs,
        )

    def url(self, name, slide):
        return reverse("business:page_demo_" + name, args=[slide.featured_page, slide.pk])

    def test_player_uses_csrf_and_counts_one_start_per_reference(self):
        slide = self.slide("public_agents", demo_button_label_en="Start here")
        client = Client(enforce_csrf_checks=True)
        response = client.get(reverse("public_agents"), HTTP_ACCEPT_LANGUAGE="en")
        self.assertContains(response, "Start here")
        self.assertContains(response, self.url("play", slide))
        play = self.url("play", slide)
        self.assertEqual(client.post(play).status_code, 403)
        data = {"reference": uuid.uuid4(), "csrfmiddlewaretoken": client.cookies["csrftoken"].value}
        for _ in range(2):
            self.assertEqual(client.post(play, data).status_code, 204)
        self.assertEqual(slide.demo_interactions.filter(kind="play").count(), 1)
        self.assertEqual(client.get(self.url("click", slide)).status_code, 405)

    def test_mapex_and_restaurant_onboarding_is_attributed_after_creation(self):
        users = get_user_model().objects
        for page, module in [("education_landing", "edu"), ("restaurant_landing", "resto")]:
            slide = self.slide(page)
            click = self.client.post(self.url("click", slide))
            target = urlsplit(click["Location"])
            query = parse_qs(target.query)
            self.assertEqual(query["module"], [module])
            login = self.client.get(click["Location"])
            self.assertEqual(login.status_code, 302)
            self.assertEqual(parse_qs(urlsplit(login["Location"]).query)["next"], [click["Location"]])
            self.client.force_login(users.create_user(username=module))
            token = query["demo_ref"][0]
            self.assertContains(self.client.get(click["Location"]), f'name="demo_ref" value="{token}"')
            self.client.post(target.path, {"name": f"Test {module}", "phone": "+237690000101", "module": module, "demo_ref": token})
            self.assertIsNotNone(slide.demo_interactions.get(kind="click").completed_at)
            self.client.logout()

    @override_settings(WHATSAPP_SUPPORT="237690000100")
    def test_quote_counts_brief_then_inbound_on_the_correct_number(self):
        slide = self.slide("video_ads_landing")
        response = self.client.post(self.url("click", slide))
        target = urlsplit(response["Location"])
        token = parse_qs(target.query)["demo_ref"][0]
        self.assertEqual(target.fragment, "brief-video")
        self.assertContains(self.client.get(response["Location"]), f'name="demo_ref" value="{token}"')
        quote = self.client.post(target.path, {"offer": "Cours Mapex", "goal": "Présenter le centre", "demo_ref": token})
        tracked = slide.demo_interactions.get(kind=PageDemoInteraction.Kind.CLICK)
        self.assertIsNotNone(tracked.completed_at)
        self.assertIsNone(tracked.received_at)
        message = parse_qs(urlsplit(quote["Location"]).query)["text"][0]
        self.assertIn(f"[ES-DEMO-{tracked.reference.hex}]", message)

        for suffix, receiver in (("wrong", "+237 690 000 199"), ("right", "+237 690 000 100")):
            owner = get_user_model().objects.create_user(username=suffix)
            profile = BusinessProfile.objects.create(owner=owner, name=suffix)
            connection = BusinessWhatsAppConnection.objects.create(
                business=profile, waba_id=f"waba-{suffix}", phone_number_id=f"phone-{suffix}", display_phone_number=receiver,
            )
            inbound = {"from": "237690000101", "id": f"inbound-{suffix}", "type": "text", "text": {"body": message}}
            _, saved, created = _save_inbound(connection, inbound, "", timezone.now())
            self.assertTrue(created)
            self.assertNotIn("ES-DEMO", saved.body)
            tracked.refresh_from_db()
            self.assertEqual(tracked.received_at is not None, suffix == "right")
            _, _, repeated = _save_inbound(connection, inbound, "", timezone.now())
            self.assertFalse(repeated)

        model_admin = HomeAdSlideAdmin(HomeAdSlide, AdminSite())
        admin_slide = model_admin.get_queryset(RequestFactory().get("/admin/")).get(pk=slide.pk)
        self.assertEqual((admin_slide.demo_clicks, admin_slide.demo_briefs, admin_slide.demo_messages), (1, 1, 1))

    def test_configured_whatsapp_destination_preserves_the_message(self):
        slide = self.slide("offres_agences", demo_button_url="https://wa.me/237690000100?text=Salut")
        response = self.client.post(self.url("click", slide))
        click = slide.demo_interactions.get(kind="click")
        target = urlsplit(response["Location"])
        self.assertEqual(target.netloc, "wa.me")
        self.assertEqual(parse_qs(target.query)["text"], [f"Salut [ES-DEMO-{click.reference.hex}]"])

    def test_sample_demos_are_installed_without_replacing_an_existing_video(self):
        restaurant = self.slide("restaurant_landing")
        setup = import_module("business.migrations.0046_starter_pilot_demos")
        schema = SimpleNamespace(connection=SimpleNamespace(alias="default"))
        setup.add_pilot_demos(apps, schema)
        setup.add_pilot_demos(apps, schema)
        self.assertEqual(HomeAdSlide.featured_demo("restaurant_landing"), restaurant)
        for route, filename in (
            ("home", "restaurant-parcours-demo.mp4"),
            ("education_landing", "mapex-parcours-demo.mp4"),
            ("immobilier:offres_agences", "immobilier-parcours-demo.mp4"),
        ):
            with self.subTest(route=route):
                response = self.client.get(reverse(route))
                self.assertContains(response, filename)
                self.assertContains(response, 'class="es-page-demo-action"')
