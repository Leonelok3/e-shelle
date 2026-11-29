from datetime import timedelta

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .admin import HomeAdSlideForm
from .models import HomeAdSlide


class HomeHeaderSlideTests(TestCase):
    def test_header_lists_only_selected_live_media_and_keeps_fallback(self):
        home = reverse("home")
        defaults = self.client.get(home)
        self.assertContains(defaults, "img/restaurant-demo.jpeg")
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
