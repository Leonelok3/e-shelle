from datetime import timedelta
import json
import re

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import override

from resto.templatetags.es_home import catalogue_dual_price

from .admin import HomeAdSlideForm
from .models import HomeAdSlide


class HomeHeaderSlideTests(TestCase):
    @override("fr")
    def test_home_pathways_link_to_existing_public_services_in_both_languages(self):
        home = reverse("home")
        for language, heading in (("fr", "Que veux-tu faire avec E‑Shelle ?"), ("en", "What would you like to do?")):
            with self.subTest(language=language):
                self.client.post(reverse("set_language"), {"language": language, "next": home})
                page = self.client.get(home)
                self.assertContains(page, 'href="#parcours-eshelle"')
                _, _, pathways = page.content.decode().partition('id="parcours-eshelle"')
                pathways = pathways.partition("</section>")[0]
                self.assertIn(heading, pathways)
                self.assertIn('href="#steps-title"', pathways)
                for route in ("message_campaigns_landing", "business:discover_assistant", "canada_landing", "allemagne_hub", "njangi:landing"):
                    self.assertIn(f'href="{reverse(route)}"', pathways)

    def test_public_prices_convert_exact_xaf_and_preserve_other_price_labels(self):
        self.assertEqual(catalogue_dual_price("25 000 XAF par mois"), "≈\u00a038,11\u00a0€ (25\u202f000\u00a0F\u00a0CFA) / mois")
        for label in ("15 EUR", "25 CAD", "Sur devis", "5 000 à 10 000 XAF"):
            self.assertEqual(catalogue_dual_price(label), label)
        self.assertContains(self.client.get(reverse("tarifs")), "≈\u00a022,87\u00a0€")

    def test_header_lists_only_selected_live_media_and_keeps_fallback(self):
        home = reverse("home")
        defaults = self.client.get(home)
        self.assertContains(defaults, "img/restaurant-parcours-demo.webp")
        self.assertContains(defaults, "img/immobilier-agences.webp")
        self.assertContains(defaults, "Diapositive suivante")
        image = HomeAdSlide.objects.create(title="Catalogue témoin", image="test-slide.webp", show_in_home_header=True, order=20)
        cinema = HomeAdSlide.objects.create(
            title="Vidéo de réservation témoin", media_type="video",
            video_url="https://cdn.example.com/demo.webm?clip=1", show_in_home_header=True, order=10,
        )
        HomeAdSlide.objects.create(title="Publicité historique", image="old.jpg", order=0)
        HomeAdSlide.objects.create(
            title="Vidéo prévue demain", video="future.mp4", media_type="video", show_in_home_header=True,
            starts_at=timezone.now() + timedelta(days=1),
        )
        HomeAdSlide.objects.create(title="Diapositive désactivée", image="draft.webp", show_in_home_header=True, is_active=False)
        HomeAdSlide.objects.create(title="Diapositive sans média", show_in_home_header=True)
        response = self.client.get(home)
        self.assertEqual(response.context["home_header_slides"], [cinema, image])
        self.assertContains(response, '<source src="https://cdn.example.com/demo.webm?clip=1" type="video/webm">', html=True)
        self.assertContains(response, 'alt="Catalogue témoin"')
        self.assertContains(response, "Diapositive suivante")
        self.assertNotContains(response, "Démo agence immobilière")

    def test_header_accepts_uploaded_video_without_poster_and_rejects_wrong_format(self):
        fields = {"title": "Démo", "media_type": "video", "show_in_home_header": True, "order": 0,
                  "impressions_count": 0, "clicks_count": 0}
        uploaded = SimpleUploadedFile("demo.mp4", b"sample", content_type="video/mp4")
        self.assertTrue(HomeAdSlideForm(fields, {"video": uploaded}).is_valid())
        self.assertIn("video", HomeAdSlideForm(fields).errors)
        self.assertIn("video_url", HomeAdSlideForm({**fields, "video_url": "https://example.com/watch?demo=1"}).errors)
        self.assertIn("image", HomeAdSlideForm({**fields, "media_type": "image"}).errors)

    def test_restaurant_demos_remain_available_after_primary_listing_sections(self):
        HomeAdSlide.objects.filter(featured_page=HomeAdSlide.FeaturedPage.HOME).update(is_active=False)
        home = reverse("home")
        response = self.client.get(home)
        self.assertContains(response, 'href="#demos-restaurant"')
        self.assertContains(response, 'video/restaurant-parcours-demo.mp4')
        self.assertContains(response, 'class="es-restaurant-demo-player es-restaurant-demo-player-featured" id="demo-menu-accueil"')
        self.assertNotContains(response, 'class="es-home-restaurant-demos-grid"')
        html = response.content.decode()
        expected_order = ("steps-title", "metiers-title", "campaigns-title", "optional-ai-title", "prices-title", "listing-example-title", "demos-restaurant", "faq-title", "final-title")
        positions = [html.index(f'id="{anchor}"') for anchor in expected_order]
        self.assertEqual(positions, sorted(positions))

        video = HomeAdSlide.objects.create(
            title="Démo menu", media_type="video", show_in_restaurant_demos=True,
            video_url="https://cdn.example.com/menu.mp4", image="menu.webp",
        )
        HomeAdSlide.objects.create(
            title="Démo en brouillon", media_type="video", show_in_restaurant_demos=True,
            video="draft.mp4", is_active=False,
        )
        HomeAdSlide.objects.create(
            title="Démo programmée", media_type="video", show_in_restaurant_demos=True,
            video="future.mp4", starts_at=timezone.now() + timedelta(days=1),
        )
        HomeAdSlide.objects.create(
            title="Image seule", show_in_restaurant_demos=True, image="menu.webp",
        )
        response = self.client.get(home)
        self.assertEqual(response.context["restaurant_demo_videos"], [video])
        self.assertEqual(response.context["home_header_slides"], [])
        self.assertContains(response, 'href="#demos-restaurant"')
        self.assertContains(response, 'video/restaurant-parcours-demo.mp4')
        self.assertContains(response, '<source src="https://cdn.example.com/menu.mp4" type="video/mp4">', html=True)
        html = response.content.decode()
        self.assertLess(html.index('id="demo-menu-accueil"'), html.index('class="es-home-restaurant-demos-grid"'))
        self.assertLess(html.index('id="metiers-title"'), html.index('id="demos-restaurant"'))

    @override("fr")
    def test_conversion_sections_and_structured_faq(self):
        page = self.client.get(reverse("home"))
        html = page.content.decode()
        self.assertEqual(re.findall(r'data-cta="journey-(\d)"', html), list("123456"))
        self.assertEqual(re.findall(r'data-cta="pricing-(free|business|premium)"', html), ["free", "business", "premium"])
        graph = json.loads(re.search(r'<script type="application/ld\+json">\s*({.*?})\s*</script>', html, re.S)[1])["@graph"]
        self.assertTrue({"Organization", "SoftwareApplication", "FAQPage"} <= {node["@type"] for node in graph})
        faq = next(node["mainEntity"] for node in graph if node["@type"] == "FAQPage")
        self.assertEqual(len(faq), 8)
        self.assertTrue(all(question["name"] in html for question in faq))
        self.assertNotContains(page, 'id="testimonials-title"')

    def test_restaurant_offer_is_shared_and_demo_appears_in_landing_header(self):
        home = self.client.get(reverse("home"))
        restaurant = self.client.get(reverse("restaurant_landing"))
        for response in (home, restaurant):
            self.assertContains(response, 'id="offre-lancement-restaurant"', count=1)
            self.assertContains(response, "15\u202f000\u00a0F\u00a0CFA (≈\u00a022,87\u00a0€) / 30 jours par fiche")
            self.assertContains(response, "≈\u00a030,49\u00a0€ (20\u202f000\u00a0F\u00a0CFA)</strong> pour 4 vidéos et 8 visuels")
            self.assertContains(response, "≈\u00a015,24\u00a0€ (10\u202f000\u00a0F\u00a0CFA)</strong> pour l’accompagnement")
            self.assertContains(response, "≈\u00a045,73\u00a0€ (30\u202f000\u00a0F\u00a0CFA)</strong> pour les deux prestations")
            self.assertNotContains(response, "places restantes")
        html = restaurant.content.decode()
        self.assertLess(html.index('id="demo-menu-restaurant"'), html.index('id="offre-lancement-restaurant"'))

    def test_restaurant_demo_form_requires_video_but_allows_no_poster(self):
        fields = {
            "title": "Démo",
            "media_type": "video",
            "show_in_restaurant_demos": True,
            "order": 0,
            "impressions_count": 0,
            "clicks_count": 0,
        }
        self.assertTrue(HomeAdSlideForm({**fields, "video_url": "https://cdn.example.com/demo.mp4"}).is_valid())
        self.assertIn("video", HomeAdSlideForm(fields).errors)
        self.assertIn("media_type", HomeAdSlideForm({**fields, "media_type": "image"}).errors)
