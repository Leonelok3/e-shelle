import re

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from .models import BusinessCatalogItem, BusinessProfile


class EducationPilotTests(TestCase):
    def test_french_english_switcher_keeps_page_and_translates_public_content(self):
        client = Client(enforce_csrf_checks=True)
        page = reverse("home") + "?source=demo"
        first = client.get(page)
        self.assertContains(first, '<html lang="fr"')
        self.assertContains(first, 'name="language" value="en"', count=2)
        token = client.cookies[settings.CSRF_COOKIE_NAME].value
        english = client.post(reverse("set_language"), {"language": "en", "next": page}, HTTP_X_CSRFTOKEN=token, follow=True)
        self.assertEqual(english.redirect_chain[-1][0], page)
        self.assertEqual(english.headers["Content-Language"], "en")
        self.assertContains(english, '<html lang="en"')
        self.assertContains(english, "paid orders or confirmed appointments")
        self.assertContains(english, "How much does an E-Shelle listing cost?")
        self.assertContains(client.get(reverse("education_landing")), "Mathematics and physics")
        self.assertContains(client.get(reverse("video_ads_landing")), "Video ads that make people want to explore your offer")
        self.assertContains(client.get(reverse("restaurant_landing")), "Your menu online. Your customers on WhatsApp.")
        self.assertContains(client.get(reverse("presentation")), "Digital tools for")
        self.assertContains(client.get(reverse("services:contact")), "How can we help?")

        french = client.post(reverse("set_language"), {"language": "fr", "next": page}, HTTP_X_CSRFTOKEN=token, follow=True)
        self.assertEqual(french.headers["Content-Language"], "fr")
        self.assertContains(french, "commande payée ou en rendez-vous confirmé")

    def test_education_landing_and_mapex_link(self):
        landing = reverse("education_landing")
        self.assertContains(self.client.get(landing), "≈\u00a022,87\u00a0€ (15\u202f000\u00a0F\u00a0CFA) / mois")
        self.assertContains(self.client.get(landing), "?module=edu&amp;plan=free")
        self.assertContains(self.client.get(reverse("edu:landing")), landing)

    def test_main_navigation_points_to_public_offers_on_desktop_and_mobile(self):
        destinations = {
            reverse("video_ads_landing"): "Vidéo publicitaire",
            reverse("social_studio:index"): "Studio Social",
            reverse("boutique:index"): "Boutique digitale",
            reverse("formations:catalogue"): "Formations",
        }
        for route in (reverse("home"), reverse("education_landing"), reverse("video_ads_landing"), reverse("boutique:index")):
            with self.subTest(route=route):
                response = self.client.get(route)
                self.assertEqual(response.status_code, 200)
                content = response.content.decode()
                navigation = content.split('<nav class="navbar es-main-navbar"', 1)[1].split("</nav>", 1)[0]
                for landing, label in destinations.items():
                    link = f'href="{landing}" class="nav-link"'
                    if route == landing:
                        link += ' aria-current="page"'
                    self.assertEqual(navigation.count(f'{link}>{label}</a>'), 2)
                self.assertNotIn(reverse("whatsapp_seller_landing"), navigation)
                self.assertNotIn(reverse("done_for_you_landing"), navigation)
                self.assertNotIn(f'href="{reverse("presentation")}"', navigation)

        english = self.client.get(reverse("home"), HTTP_ACCEPT_LANGUAGE="en")
        navigation = english.content.decode().split('<nav class="navbar es-main-navbar"', 1)[1].split("</nav>", 1)[0]
        for name, label in (("social_studio:index", "Studio Social"), ("boutique:index", "Digital Store"), ("formations:catalogue", "Courses")):
            self.assertEqual(navigation.count(f'href="{reverse(name)}" class="nav-link">{label}</a>'), 2)
        self.assertEqual(self.client.get(reverse("formations:catalogue")).status_code, 200)

        studio = reverse("social_studio:index")
        self.assertEqual(self.client.get(studio).status_code, 302)
        self.client.force_login(get_user_model().objects.create_user(username="studio-navigation"))
        self.assertContains(self.client.get(studio), f'href="{studio}" class="nav-link" aria-current="page">Studio Social</a>', count=2)

    @override_settings(LANGUAGES=[("fr", "Français"), ("en", "English")])
    def test_sector_dropdown_groups_the_same_links_in_both_menus(self):
        destinations = (
            ("restaurant_landing", "Restaurants", "Restaurants"),
            ("immobilier:offres_agences", "Immobilier", "Real estate"),
            ("education_landing", "Éducation", "Education"),
            ("business:hospitality_sales", "Hôtels et meublés", "Hotels and furnished stays"),
            ("pharma:vente", "Pharmacie", "Pharmacy"),
        )
        groups = r'<details class="es-sector-menu es-sector-menu-current">.*?</details>'
        for page in ("education_landing", "business:hospitality_sales", "pharma:vente"):
            path = reverse(page)
            for lang, title in (("fr", "Secteurs"), ("en", "Industries")):
                with self.subTest(page=page, lang=lang):
                    response = self.client.get(path, HTTP_ACCEPT_LANGUAGE=lang)
                    self.assertEqual(response.status_code, 200)
                    nav = response.content.decode().split('<nav class="navbar es-main-navbar"', 1)[1].split("</nav>", 1)[0]
                    menus = re.findall(groups, nav, re.DOTALL)
                    self.assertEqual(len(menus), 2)
                    outside_menus = re.sub(groups, "", nav, flags=re.DOTALL)
                    for menu in menus:
                        self.assertIn(title, menu)
                        for route, french, english in destinations:
                            target = reverse(route)
                            label = french if lang == "fr" else english
                            active = ' aria-current="page"' if target == path else ""
                            self.assertIn(f'href="{target}" class="es-sector-link"{active}>{label}</a>', menu)
                            self.assertNotIn(f'href="{target}"', outside_menus)

    def test_centre_owner_can_prepare_and_publish_program_without_duplicates(self):
        users = get_user_model().objects
        owner = users.create_user(username="mapex-manager")
        self.client.force_login(owner)
        onboarding = reverse("business:onboarding") + "?module=edu&plan=free"
        self.assertContains(self.client.get(onboarding), 'value="edu" selected')
        response = self.client.post(onboarding, {"module": "edu", "name": "Groupe Mapex", "country": "Cameroun", "city": "Douala", "phone": "+237699000040", "whatsapp": "+237699000040"})
        centre = BusinessProfile.objects.get(owner=owner)
        self.assertRedirects(
            response, reverse("dashboard:index", query={"espace": "prestataire", "business": centre.pk}),
            fetch_redirect_response=False,
        )
        import_url = reverse("business:catalog_import_mapex", args=[centre.pk])
        catalogue = reverse("business:catalog_manage", args=[centre.pk])
        self.assertContains(self.client.get(catalogue), "Préparer les programmes Mapex")
        self.assertRedirects(self.client.post(import_url), catalogue, fetch_redirect_response=False)
        self.assertEqual(centre.catalog_items.count(), 4)
        self.assertFalse(centre.catalog_items.filter(is_active=True).exists())

        course = centre.catalog_items.get(sku="MAPEX-MATH-PHYSIQUE")
        course.title = "Maths et physique au centre"
        course.save(update_fields=["title"])
        self.client.post(import_url)
        self.assertEqual(centre.catalog_items.count(), 4)
        offer = reverse("whatsapp_commerce:catalogue_offer", args=[centre.public_slug, course.pk])
        self.assertEqual(self.client.get(offer).status_code, 404)
        toggle = reverse("business:catalog_item_action", args=[centre.pk, course.pk])
        self.client.post(toggle, {"action": "toggle"})
        self.assertContains(self.client.get(offer), "≈\u00a015,24\u00a0€ (10\u202f000\u00a0F\u00a0CFA) / mois")

        self.client.force_login(users.create_user(username="external-teacher"))
        self.assertEqual(self.client.post(import_url).status_code, 404)
        self.assertEqual(centre.catalog_items.filter(item_type=BusinessCatalogItem.ItemType.SERVICE).count(), 4)
