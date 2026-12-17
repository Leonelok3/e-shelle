from datetime import timedelta
from io import BytesIO

from PIL import Image
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from social_studio.models import SocialPost
from .models import BusinessProfile, BusinessCatalogItem


class MobileJourneyTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user(username="mobileprovider")
        self.shop = BusinessProfile.objects.create(owner=self.owner, name="Nova", country="Cameroun", city="Douala",
            plan="business", activation_status="active", subscription_expires_at=timezone.now()+timedelta(days=10))
        self.item = BusinessCatalogItem.objects.create(business=self.shop, title="Cours de langue", price_label="5000 FCFA")

    def test_mobile(self):
        self.assertContains(self.client.get("/mobile/"), "Installer E-Shelle")
        self.assertContains(self.client.get("/mobile/"), "/mobile/app.webmanifest")
        self.assertEqual(self.client.get("/mobile/app.webmanifest").json()["start_url"], "/mobile/")
        for size in (192,512):
            image = self.client.get(f"/mobile/icon-{size}.png")
            self.assertEqual(Image.open(BytesIO(image.content)).size, (size,size))
        self.assertNotContains(self.client.get("/mobile/worker.js"), "caches.open")
        self.client.force_login(self.owner)
        self.assertContains(self.client.get("/mobile/"), "Nova")

    def test_market(self):
        url = reverse("es_market")
        self.assertContains(self.client.get(url, {"q":"formation", "budget":"5000", "country":"CM"}), self.item.title)
        self.assertNotContains(self.client.get(url, {"budget":"3000"}), self.item.title)
        self.assertNotContains(self.client.get(url, {"budget":"6000", "currency":"EUR"}), self.item.title)
        self.shop.is_active = False
        self.shop.save()
        self.assertNotContains(self.client.get(url), self.item.title)

    def test_multi_channel(self):
        url = reverse("social_studio:distribution")
        data = {"offer":f"article-{self.item.pk}", "channels":["facebook","whatsapp","instagram"]}
        self.client.force_login(get_user_model().objects.create_user(username="other"))
        self.client.post(url,data)
        self.assertFalse(SocialPost.objects.exists())
        self.client.force_login(self.owner)
        self.assertEqual(self.client.post(url,data).status_code,302)
        self.assertEqual(SocialPost.objects.filter(stage="draft").count(),3)
        post = SocialPost.objects.get(channel="whatsapp")
        from social_studio.offers import current_offer
        post.stage = "ready"
        post.reviewed_price = current_offer(post.brief).price
        post.save()
        self.assertContains(self.client.get(url), "campagne=")
        self.item.is_active = False
        self.item.save()
        self.assertNotContains(self.client.get(url), "campagne=")

    def test_partner_invites(self):
        self.client.force_login(self.owner)
        response = self.client.get(reverse("business:partner_dashboard"), follow=True)
        self.assertContains(response, "Mon réseau international")
        self.assertContains(response, "Deutsch")
