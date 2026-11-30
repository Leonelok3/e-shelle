from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .admin import HomeAdSlideForm
from .models import HomeAdSlide


class PageDemoTests(TestCase):
    def test_main_pages_display_their_own_video_in_the_selected_language(self):
        pages = HomeAdSlide.FeaturedPage
        routes = {pages.ESTATE: "immobilier:offres_agences", pages.CONTACT: "services:contact"}
        for page in pages:
            HomeAdSlide.objects.create(
                title=f"Démo {page.label}", title_en=f"Featured demo {page}",
                media_type="video", featured_page=page,
                video_url=f"https://cdn.example.com/{page}.mp4",
                show_in_video_ads=page == pages.VIDEO_ADS,
            )
        for page in pages:
            with self.subTest(page=page):
                response = self.client.get(reverse(routes.get(page, page)), HTTP_ACCEPT_LANGUAGE="en")
                self.assertContains(response, 'class="es-page-demo"', count=1)
                self.assertContains(response, f"Featured demo {page}")
                self.assertContains(response, f'<source src="https://cdn.example.com/{page}.mp4" type="video/mp4">', count=1, html=True)
        restaurant = self.client.get(reverse("restaurant_landing"))
        self.assertContains(restaurant, 'id="demo-menu-restaurant"')
        self.assertNotContains(restaurant, "restaurant-parcours-demo.mp4")

    def test_unpublished_and_scheduled_videos_do_not_render(self):
        agents = HomeAdSlide.objects.create(
            title="Agents video", media_type="video", featured_page="public_agents",
            video_url="https://cdn.example.com/agents.mp4", is_active=False,
        )
        path = reverse("public_agents")
        self.assertNotContains(self.client.get(path), 'class="es-page-demo"')
        agents.is_active = True
        agents.starts_at = timezone.now() + timedelta(days=1)
        agents.save(update_fields=["is_active", "starts_at"])
        self.assertNotContains(self.client.get(path), 'class="es-page-demo"')

    def test_admin_requires_video_and_prevents_duplicate_page_selection(self):
        values = {
            "title": "Démo agences", "featured_page": "offres_agences",
            "media_type": "video", "order": 0, "impressions_count": 0, "clicks_count": 0,
        }
        self.assertIn("video", HomeAdSlideForm(values).errors)
        self.assertIn("featured_page", HomeAdSlideForm({**values, "media_type": "image"}).errors)

        with_video = {**values, "video_url": "https://cdn.example.com/agences.mp4"}
        form = HomeAdSlideForm(with_video)
        self.assertTrue(form.is_valid(), form.errors)
        existing = form.save()
        duplicate = HomeAdSlideForm(with_video)
        self.assertIn("déjà attribuée", duplicate.non_field_errors()[0])
        updated = HomeAdSlideForm({**with_video, "title": "Nouveau titre"}, instance=existing)
        self.assertTrue(updated.is_valid(), updated.errors)
