from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from .catalog_import import CatalogImportError
from .models import BusinessCatalogItem, BusinessProfile
from .restaurant_menu import LOGPOM_MENU_URL, RICOS_MENU_URL, preview_menu_photo, preview_menu_url


def card(title, price, portion=""):
    tag = f'<span class="menu-card-tag">{portion}</span>' if portion else ""
    return f'<article class="menu-card">{tag}<h3>{title}</h3><p class="menu-card-price">{price} FCFA</p></article>'


def section(key, title, content=""):
    return f'<section class="menu-section" id="{key}"><h2>{title}</h2>{content}</section>'


MENU = (
    section("poulet", "Poulet", card("Poulet Mayo", "8 000", "Entier") + card("Poulet Mayo", "4 000", "Demi"))
    + section("viande", "Viande")
    + section("poisson", "Poisson", '<div class="section-heading section-heading-sub" id="accompagnement">'
              '</div>' + card("Plantains", "1 000"))
    + section("boissons", "Boissons", card("Eau", "500"))
)
RULES = """
const logpomOverrides = {
  'Poulet Mayo|Entier': { price: '6 000 FCFA' },
  'Poulet Mayo|Demi': { price: '3 000 FCFA' },
};
const boissonsSection = document.getElementById('boissons');
if (boissonsSection) boissonsSection.classList.add('is-hidden');
"""


class RestaurantMenuTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.owner = user_model.objects.create_user(username="menu-owner")
        self.admin = user_model.objects.create_user(username="menu-admin", is_staff=True, is_superuser=True)
        self.business = BusinessProfile.objects.create(
            owner=self.owner, module=BusinessProfile.Module.RESTO, name="Restaurant de test",
            whatsapp="+237699000000", is_active=False,
        )
        self.url = reverse("business:restaurant_menu_import", args=[self.business.pk])

    @patch("business.restaurant_menu._read_public_text", side_effect=[MENU, RULES])
    def preview(self, fetch, url=None):
        response = self.client.post(url or self.url, {"action": "preview", "url": LOGPOM_MENU_URL})
        self.assertContains(response, "Poulet Mayo — Demi")
        self.assertNotContains(response, 'value="Eau"')
        self.assertEqual(fetch.call_count, 2)
        return response

    def confirm_data(self, response, rows):
        form_data = {
            "action": "confirm", "preview": response.context["preview_token"],
            "form-TOTAL_FORMS": "3", "form-INITIAL_FORMS": "3",
        }
        for index, (title, category, price) in rows.items():
            prefix = f"form-{index}-"
            form_data.update({
                prefix + "include": "on", prefix + "title": title,
                prefix + "category": category, prefix + "price": price,
            })
        return form_data

    def test_owner_previews_and_reimports_selected_portion_without_activating_it(self):
        self.client.force_login(self.owner)
        preview = self.preview()
        self.assertFalse(self.business.catalog_items.exists())
        rows = {1: ("Poulet Mayo — Demi", "Poulet", 3000)}
        self.assertEqual(self.client.post(self.url, self.confirm_data(preview, rows)).status_code, 302)
        item = self.business.catalog_items.get()
        self.assertEqual((item.price_label, item.item_type, item.is_active), ("3000 FCFA", "menu", False))
        item.description = "À emporter"
        item.save()
        rows[1] = ("Poulet Mayo — Demi", "Poulet", 3200)
        self.assertEqual(self.client.post(self.url, self.confirm_data(self.preview(), rows)).status_code, 302)
        item.refresh_from_db()
        self.assertEqual((item.price_label, item.description, self.business.catalog_items.count()), ("3200 FCFA", "À emporter", 1))

    def test_admin_can_import_for_profile_without_owner_but_other_user_cannot(self):
        self.business.owner = None
        self.business.save(update_fields=["owner"])
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.client.force_login(self.admin)
        admin_url = reverse("admin:business_businessprofile_import_menu", args=[self.business.pk])
        change_url = reverse("admin:business_businessprofile_change", args=[self.business.pk])
        self.assertContains(self.client.get(change_url), admin_url)
        response = self.preview(url=admin_url)
        rows = {2: ("Plantains", "Accompagnement", 1000)}
        self.assertRedirects(self.client.post(admin_url, self.confirm_data(response, rows)), change_url, fetch_redirect_response=False)
        item = self.business.catalog_items.get()
        self.assertIsNone(item.stock_quantity)
        preview_order_url = reverse("admin:business_businessprofile_preview_order", args=[self.business.pk])
        self.assertContains(self.client.post(preview_order_url, {f"qty-{item.pk}": 2}), "2 × Plantains")
        public_order_url = reverse("business_restaurant_order", args=[self.business.public_slug])
        self.assertEqual(self.client.get(public_order_url).status_code, 404)

    def test_import_over_plan_limit_leaves_catalogue_unchanged(self):
        self.client.force_login(self.owner)
        for i in range(4):
            self.business.catalog_items.create(title=f"Offre existante {i}")
        rows = {0: ("Poulet Mayo — Entier", "Poulet", 6000), 1: ("Poulet Mayo — Demi", "Poulet", 3000)}
        response = self.client.post(self.url, self.confirm_data(self.preview(), rows))
        self.assertContains(response, "permet 5 offres")
        self.assertEqual(self.business.catalog_items.count(), 4)

    @patch("business.restaurant_menu._read_public_text")
    def test_external_url_is_rejected_before_network_access(self, fetch):
        with self.assertRaises(CatalogImportError):
            preview_menu_url("https://example.com/menu")
        fetch.assert_not_called()

    @patch("business.restaurant_menu._read_public_text")
    def test_ricos_website_import_preserves_a_price_on_request(self, fetch):
        fetch.return_value = """
            <section id="menu" class="menu-section">
              <h3 class="dish-card-name">Water Fufu &amp; Eru</h3>
              <p class="dish-card-desc">Eru et water fufu.</p>
              <span class="dish-price">Order to get price</span>
            </section>
        """
        self.client.force_login(self.owner)
        preview = self.client.post(self.url, {"action": "preview", "url": "https://ricoskitchen.org/#menu"})
        fetch.assert_called_once_with(RICOS_MENU_URL)
        self.assertContains(preview, "Water Fufu &amp; Eru")
        self.assertContains(preview, "Prix sur demande")
        self.assertFalse(self.business.catalog_items.exists())
        data = {
            "action": "confirm", "preview": preview.context["preview_token"],
            "form-TOTAL_FORMS": 1, "form-INITIAL_FORMS": 1,
            "form-0-include": "on", "form-0-title": "Water Fufu & Eru",
            "form-0-category": "Menu", "form-0-description": "Eru et water fufu.",
            "form-0-on_request": "on",
        }
        response = self.client.post(self.url, {**data, "form-0-price": 5000})
        self.assertContains(response, "Choisis un prix en FCFA ou un prix sur demande.")
        self.assertFalse(self.business.catalog_items.exists())
        self.assertEqual(self.client.post(self.url, data).status_code, 302)
        item = self.business.catalog_items.get()
        self.assertEqual((item.price_label, item.price_label_en), ("Prix sur demande", "Price on request"))
        self.assertEqual(item.description, "Eru et water fufu.")
        self.assertFalse(item.is_active)

    @patch("e_shelle_ai.services.openai_service.EshelleAIService")
    @patch("phone_ocr_agent.services.extract_from_image")
    def test_photo_keeps_uncertain_price_blank(self, extract, ai):
        extract.return_value.text = "Poulet entier 6000 FCFA\nPlantains"
        completion = Mock()
        completion.choices = [SimpleNamespace(message=SimpleNamespace(content=(
            '{"items":[{"name":"Poulet","portion":"entier","category":"Poulet","price_xaf":6000},'
            '{"name":"Plantains","category":"Accompagnement","price_xaf":null}]}'
        )))]
        ai.return_value.client.with_options.return_value.chat.completions.create.return_value = completion
        rows = preview_menu_photo(SimpleUploadedFile("menu.jpg", b"photo", content_type="image/jpeg"))
        self.assertEqual([(row["title"], row["price"]) for row in rows], [("Poulet — entier", 6000), ("Plantains", None)])
        self.assertFalse(self.business.catalog_items.exists())

    def test_public_order_combines_visible_dishes_and_excludes_hidden_ones(self):
        self.business.is_active = True
        self.business.save(update_fields=["is_active"])
        items = [
            self.business.catalog_items.create(title=title, price_label=f"{price} FCFA", item_type=BusinessCatalogItem.ItemType.MENU, is_active=active)
            for title, price, active in [("Poulet Mayo — Demi", 3000, True), ("Plantains", 1000, True), ("Plat masqué", 2000, False)]
        ]
        order_url = reverse("business_restaurant_order", args=[self.business.public_slug])
        self.assertContains(self.client.get(reverse("business_public_catalogue", args=[self.business.public_slug])), order_url)
        self.assertNotContains(self.client.get(order_url), "Plat masqué")
        response = self.client.post(order_url, {f"qty-{items[0].pk}": 1, f"qty-{items[1].pk}": 2})
        self.assertEqual(response.status_code, 302)
        location = urlsplit(response["Location"])
        self.assertEqual((location.netloc, location.path), ("wa.me", "/237699000000"))
        self.assertIn("2 × Plantains", parse_qs(location.query)["text"][0])
        self.assertIn("5 000 F CFA", parse_qs(location.query)["text"][0])
        self.assertContains(self.client.post(order_url, {f"qty-{items[2].pk}": 1}), "est devenu indisponible")
