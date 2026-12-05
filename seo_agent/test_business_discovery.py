from datetime import timedelta
import json
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from xml.etree import ElementTree

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from business.models import BusinessCatalogItem, BusinessCatalogItemImage, BusinessProfile
from seo_agent.tasks import notify_public_catalogue_changes


@override_settings(SITE_URL="https://e-shelle.com")
class BusinessDiscoveryTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        user = get_user_model().objects.create_user(username="discovery-owner")
        cls.business = BusinessProfile.objects.create(
            owner=user, name="Atelier Mboa", city="Douala", module=BusinessProfile.Module.BOUTIQUE,
        )
        cls.hidden = BusinessProfile.objects.create(
            owner=user, name="Comptoir expiré", city="Douala", free_visibility_expires_at=timezone.now() - timedelta(days=1),
        )
        cls.item = BusinessCatalogItem.objects.create(
            business=cls.business, title="Panier du marché", price_label="4 500 XAF", image="business/catalogue/panier.png",
        )
        cls.hidden_item = BusinessCatalogItem.objects.create(business=cls.hidden, title="Produit expiré")

    def item_path(self, item):
        return reverse("whatsapp_commerce:catalogue_offer", args=[item.business.public_slug, item.pk])

    def test_internal_links_reach_the_last_public_offer_without_javascript(self):
        for index in range(24):
            last = BusinessCatalogItem.objects.create(business=self.business, title=f"Article {index}", order=index + 1)
        root = reverse("business:provider_directory")
        catalogue = reverse("business_public_catalogue", args=[self.business.public_slug])
        page_two = reverse("business_public_catalogue_page", args=[self.business.public_slug, 2])

        self.assertContains(self.client.get(reverse("business:geo_index")), f'href="{root}"')
        self.assertContains(self.client.get(reverse("home")), f'href="{root}"')
        self.assertContains(self.client.get(reverse("business:geo_landing", args=["douala", "boutiques"])),
                            f'href="{self.business.get_absolute_url()}"')
        index = self.client.get(root)
        self.assertContains(index, self.business.get_absolute_url())
        self.assertNotContains(index, self.hidden.get_absolute_url())
        self.assertContains(self.client.get(self.business.get_absolute_url()), f'href="{catalogue}"')
        self.assertContains(self.client.get(catalogue), f'href="{page_two}"')
        page = self.client.get(page_two)
        self.assertContains(page, f'href="{self.item_path(last)}"')
        self.assertContains(page, f'<link rel="canonical" href="https://e-shelle.com{page_two}">', html=True)
        duplicate = reverse("business_public_catalogue_page", args=[self.business.public_slug, 1])
        self.assertEqual(self.client.get(duplicate).status_code, 301)
        self.assertEqual(self.client.get(reverse("business_public_catalogue", args=[self.hidden.public_slug])).status_code, 404)

    def test_sitemaps_use_real_dates_and_publish_product_images(self):
        old = timezone.now() - timedelta(days=40)
        BusinessProfile.objects.filter(pk=self.business.pk).update(updated_at=old)
        BusinessCatalogItemImage.objects.create(item=self.item, image="business/catalogue/extra/detail.png")
        main = ElementTree.fromstring(self.client.get(reverse("sitemap_xml")).content)
        entries = {node.findtext("{*}loc"): node for node in main.findall("{*}url")}
        self.assertEqual(entries["https://e-shelle.com" + self.business.get_absolute_url()].findtext("{*}lastmod"),
                         old.isoformat())
        self.assertIsNone(entries["https://e-shelle.com/"].find("{*}lastmod"))
        self.assertNotIn("https://e-shelle.com" + self.hidden.get_absolute_url(), entries)

        products = ElementTree.fromstring(self.client.get(reverse("product_sitemap_page", args=[1])).content)
        row, = products.findall("{*}url")
        self.assertEqual(row.findtext("{*}loc"), "https://e-shelle.com" + self.item_path(self.item))
        self.assertEqual([node.text for node in row.findall("{*}image/{*}loc")], [
            "https://e-shelle.com/media/business/catalogue/panier.png",
            "https://e-shelle.com/media/business/catalogue/extra/detail.png",
        ])

    def test_country_directories_are_indexable_and_keep_manual_filters_out_of_sitemaps(self):
        france = BusinessProfile.objects.create(owner=self.business.owner, name="Boutique Paris France", module="boutique",
                                                city="Paris", country="France", logo="business/logo-france.png")
        texas = BusinessProfile.objects.create(owner=self.business.owner, name="Boutique Paris Texas", module="boutique",
                                               city="Paris", country="États-Unis")
        country = reverse("business:provider_country", args=["fr"])
        response = self.client.get(country, HTTP_ACCEPT_LANGUAGE="en")
        self.assertContains(response, '<h1>Providers in France</h1>', html=True)
        self.assertContains(response, "business/logo-france.png")
        self.assertContains(response, france.get_absolute_url())
        self.assertNotContains(response, texas.get_absolute_url())
        self.assertNotContains(response, "noindex, follow")
        sitemap = self.client.get(reverse("sitemap_xml"))
        self.assertContains(sitemap, f"https://e-shelle.com{country}</loc>")
        self.assertContains(sitemap, "https://e-shelle.com/boutique/prestataires/</loc>")
        self.assertNotContains(sitemap, "?city=Paris")
        filtered = self.client.get(country, {"city": "Paris"})
        self.assertContains(filtered, "noindex, follow")
        self.assertFalse(filtered.context["directory_schema"])
        self.assertEqual(self.client.get(reverse("business:provider_country", args=["ca"])).status_code, 404)

    def test_provider_pagination_links_and_schema_list_only_the_current_results(self):
        for number in range(24):
            BusinessProfile.objects.create(owner=self.business.owner, name=f"Fiche publique {number}", city="Douala")
        page_two = reverse("business:provider_directory_page", args=[2])
        index = self.client.get(reverse("business:provider_directory"))
        self.assertContains(index, f'href="{page_two}" rel="next"')
        response = self.client.get(page_two)
        self.assertContains(response, f'<link rel="canonical" href="https://e-shelle.com{page_two}">', html=True)
        data = json.loads(response.context["directory_schema"])["@graph"][0]
        self.assertEqual(data["mainEntity"]["numberOfItems"], 1)
        self.assertEqual(data["mainEntity"]["itemListElement"][0]["url"], "https://e-shelle.com" + self.business.get_absolute_url())
        self.assertContains(self.client.get(reverse("sitemap_xml")), f"https://e-shelle.com{page_two}</loc>")

    def test_staff_audit_shows_published_and_expired_counts(self):
        owner = self.business.owner
        self.client.force_login(owner)
        path = reverse("seo_agent:dashboard")
        self.assertEqual(self.client.get(path).status_code, 302)
        owner.is_staff = True
        owner.save(update_fields=["is_staff"])
        response = self.client.get(path)
        self.assertContains(response, "1 fiche publique sur 2")
        self.assertContains(response, "1 offre publique")
        self.assertContains(response, "1 fiche dont la visibilité est échue")

    @override_settings(INDEXNOW_KEY="demonstration-indexnow-42")
    @patch("seo_agent.indexnow.requests.post")
    def test_indexnow_only_records_delivered_changes_and_sends_removals(self, send):
        key_url = reverse("indexnow_key_file", args=["demonstration-indexnow-42"])
        self.assertContains(self.client.get(key_url), "demonstration-indexnow-42")
        self.assertEqual(self.client.get("/other-indexnow-key.txt").status_code, 404)
        self.assertEqual(self.client.post(key_url).status_code, 405)
        with TemporaryDirectory() as temp:
            state = Path(temp) / "state.sqlite3"
            audit = StringIO()
            call_command("sync_search_catalogue", stdout=audit, state=state)
            self.assertIn("Fiches publiques : 1", audit.getvalue())
            self.assertFalse(state.exists())
            send.assert_not_called()

            send.return_value.status_code = 503
            with self.assertRaises(CommandError):
                call_command("sync_search_catalogue", submit=True, stdout=StringIO(), state=state)
            first = send.call_args.kwargs["json"]
            self.assertIn("https://e-shelle.com" + self.item_path(self.item), first["urlList"])
            self.assertNotIn("https://e-shelle.com" + self.item_path(self.hidden_item), first["urlList"])

            send.return_value.status_code = 202
            call_command("sync_search_catalogue", submit=True, stdout=StringIO(), state=state)
            self.assertEqual(send.call_args.kwargs["json"], first)
            BusinessProfile.objects.filter(pk=self.business.pk).update(views_count=10)
            call_command("sync_search_catalogue", submit=True, stdout=StringIO(), state=state)
            self.assertEqual(send.call_count, 2)

            self.business.free_visibility_expires_at = timezone.now() - timedelta(days=1)
            self.business.save(update_fields=["free_visibility_expires_at"])
            call_command("sync_search_catalogue", submit=True, stdout=StringIO(), state=state)
            self.assertEqual(set(send.call_args.kwargs["json"]["urlList"]), set(first["urlList"]))
            call_command("sync_search_catalogue", submit=True, stdout=StringIO(), state=state)
            self.assertEqual(send.call_count, 3)

    @patch("seo_agent.tasks.submit_catalogue_changes")
    def test_scheduled_notification_requires_a_configured_key(self, submit):
        with self.settings(INDEXNOW_KEY=""):
            notify_public_catalogue_changes()
        submit.assert_not_called()
        with self.settings(INDEXNOW_KEY="sample-key-1234"):
            submit.return_value = (0, 0)
            notify_public_catalogue_changes()
        self.assertEqual(submit.call_args.args[1], "sample-key-1234")
