from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .admin import HomeAdSlideForm
from .models import BusinessCatalogItem, BusinessProfile, HomeAdSlide
from .oasis_showcase import OASIS_SLUG


class VideoAdsLandingTests(TestCase):
    def test_launch_page_shows_oasis_spot_and_packages_without_admin_uploads(self):
        response = self.client.get(reverse("video_ads_landing"))
        self.assertContains(response, "Comparer les packs")
        self.assertContains(response, "53,36 €")
        self.assertContains(response, "91,47 €")
        self.assertContains(response, "137,20 €")
        self.assertContains(response, 'id="oasis-lounge-video"')
        self.assertContains(response, "video/oasis-lounge/spot-vertical.mp4")
        self.assertContains(response, "img/oasis-lounge/spot.webp")
        for visual in ("menu", "milkshake", "anniversaire"):
            self.assertContains(response, f"img/oasis-lounge/{visual}.webp")
        self.assertContains(response, "img/video-studio-cover.webp")
        self.assertContains(response, "Film de marque et série")

    def test_oasis_case_links_to_active_offers_on_the_published_profile(self):
        business = BusinessProfile.objects.create(
            name="Oasis Lounge Bafoussam", public_slug=OASIS_SLUG,
            module=BusinessProfile.Module.RESTO, plan=BusinessProfile.Plan.BUSINESS,
            activation_status=BusinessProfile.ActivationStatus.ACTIVE,
            subscription_expires_at=timezone.now() + timedelta(days=7),
        )
        shake = business.catalog_items.create(title="Milkshake", item_type=BusinessCatalogItem.ItemType.PRODUCT)
        hidden = business.catalog_items.create(title="Pack anniversaire", is_active=False)
        offer_url = reverse("whatsapp_commerce:catalogue_offer", args=[OASIS_SLUG, shake.pk])
        hidden_url = reverse("whatsapp_commerce:catalogue_offer", args=[OASIS_SLUG, hidden.pk])
        url = reverse("video_ads_landing")

        response = self.client.get(url, HTTP_ACCEPT_LANGUAGE="fr")
        self.assertContains(response, f'href="{business.get_absolute_url()}"')
        self.assertContains(response, f'href="{offer_url}"')
        self.assertNotContains(response, hidden_url)

        business.is_active = False
        business.save(update_fields=["is_active"])
        response = self.client.get(url, HTTP_ACCEPT_LANGUAGE="en")
        self.assertContains(response, "Grilled chicken and fries")
        self.assertNotContains(response, business.get_absolute_url())
        self.assertNotContains(response, offer_url)

    def test_studio_links_are_visible_in_the_hero_and_navigation(self):
        page = reverse("video_ads_landing")
        for language, adgen_label, film_label in (
            ("fr", "Ouvrir AdGen", "Films et séries"),
            ("en", "Open AdGen", "Films and series"),
        ):
            with self.subTest(language=language):
                response = self.client.get(page, HTTP_ACCEPT_LANGUAGE=language)
                content = response.content.decode()
                hero = content.split('<div class="ev-actions">', 1)[1].split("</div>", 1)[0]
                navigation = content.split('<nav class="navbar es-main-navbar"', 1)[1].split("</nav>", 1)[0]
                for route, label in (("adgen:dashboard", adgen_label), ("adgen:films", film_label)):
                    destination = reverse(route)
                    self.assertIn(f'href="{destination}">{label}</a>', hero)
                    self.assertEqual(navigation.count(f'href="{destination}"'), 2)
                    self.assertIn(f"next={destination}", self.client.get(destination)["Location"])

    def test_portfolio_only_shows_published_video_ads_in_order(self):
        for title, overrides in (
            ("Portfolio Two", {"order": 2}),
            ("Portfolio One", {"order": 1, "title_en": "Featured video", "video_url": "https://cdn.example.com/first.webm", "image": "poster.webp"}),
            ("Other placement", {"show_in_video_ads": False}),
            ("Inactive video", {"is_active": False}),
            ("Future video", {"starts_at": timezone.now() + timedelta(days=1)}),
            ("Missing media", {"video_url": ""}),
            ("Expired video", {"ends_at": timezone.now() - timedelta(days=1)}),
        ):
            HomeAdSlide.objects.create(**{
                "title": title,
                "media_type": "video",
                "show_in_video_ads": True,
                "video_url": "https://cdn.example.com/video.mp4",
                **overrides,
            })

        response = self.client.get(reverse("video_ads_landing"), HTTP_ACCEPT_LANGUAGE="en")
        self.assertEqual(response.context["featured_demo"].title, "Portfolio One")
        self.assertEqual([video.title for video in response.context["videos"]], ["Portfolio Two"])
        self.assertContains(response, 'id="oasis-lounge-video"', count=1)
        self.assertContains(response, "Featured video")
        self.assertNotContains(response, "Illustration of an advertising shoot")
        self.assertContains(response, '<source src="https://cdn.example.com/first.webm" type="video/webm">', html=True)
        self.assertContains(response, 'property="og:image" content="http://testserver/media/poster.webp"')
        self.assertContains(response, "12 videos per month")
        self.assertContains(response, "137.20 €")
        self.assertNotContains(self.client.get(reverse("home")), "Portfolio One")

    def test_format_is_preselected_and_carried_to_whatsapp(self):
        path = reverse("video_ads_landing")
        response = self.client.get(f"{path}?format=avatar", HTTP_ACCEPT_LANGUAGE="en")
        self.assertContains(response, "Talking avatar")
        self.assertEqual(response.context["brief"]["video_format"].value(), "avatar")
        submitted = self.client.post(path, {
            "offer": "Notre catalogue", "goal": "Présenter le service", "video_format": "avatar",
        }, HTTP_ACCEPT_LANGUAGE="en")
        self.assertEqual(submitted.status_code, 302)
        message = parse_qs(urlsplit(submitted["Location"]).query)["text"][0]
        self.assertIn("Video type: Talking avatar", message)

    def test_brief_redirects_to_whatsapp_with_selected_package(self):
        path = reverse("video_ads_landing")
        response = self.client.post(path, {
            "offer": "Cours de physique",
            "goal": "Contacter les parents sur Instagram",
            "plan": "croissance",
            "reference": "https://example.com/physique",
        }, HTTP_ACCEPT_LANGUAGE="en")
        self.assertEqual(response.status_code, 302)
        target = urlsplit(response["Location"])
        self.assertEqual(target.netloc, "wa.me")
        message = parse_qs(target.query)["text"][0]
        self.assertIn("Package: Growth", message)
        self.assertIn("Cours de physique", message)
        self.assertIn("https://example.com/physique", message)

        invalid = self.client.post(path, {"plan": "unknown"})
        self.assertEqual(invalid.status_code, 200)
        self.assertIn("plan", invalid.context["brief"].errors)
        self.assertIn("offer", invalid.context["brief"].errors)

    def test_portfolio_admin_accepts_video_without_a_poster(self):
        fields = {
            "title": "Démo produit",
            "media_type": "video",
            "show_in_video_ads": True,
            "order": 0,
            "impressions_count": 0,
            "clicks_count": 0,
        }
        self.assertTrue(HomeAdSlideForm({**fields, "video_url": "https://cdn.example.com/demo.mp4"}).is_valid())
        self.assertIn("video", HomeAdSlideForm(fields).errors)
        self.assertIn("media_type", HomeAdSlideForm({**fields, "media_type": "image"}).errors)
