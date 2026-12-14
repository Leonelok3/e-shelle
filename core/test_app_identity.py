from django.test import TestCase, override_settings
from django.urls import reverse


@override_settings(SECURE_SSL_REDIRECT=False, LANGUAGES=[("fr", "Français"), ("en", "English")])
class AfricanAppIdentityTests(TestCase):
    def test_african_identity_is_visible_in_both_languages_on_application_pages(self):
        routes = (
            "applications", "immobilier:liste_biens", "auto:liste_vehicules", "restaurant_landing",
            "restaurant_directory", "resto:home", "boutique:index", "shop_landing",
            "annonces:liste_annonces", "gaz:accueil", "pressing:accueil", "artisans:accueil",
            "agro:accueil", "sante:accueil", "transport:accueil", "jobs:accueil",
            "pharma:accueil", "formations:catalogue", "auto_ecole:home", "njangi:landing", "salons:home",
        )
        for language, text in (("fr", "Afrique francophone"), ("en", "French-speaking Africa")):
            for route in routes:
                with self.subTest(route=route, language=language):
                    response = self.client.get(reverse(route), HTTP_ACCEPT_LANGUAGE=language)
                    self.assertEqual(response.status_code, 200)
                    self.assertTrue(text in response.content.decode(response.charset), text)

    def test_main_sector_headlines_have_an_african_identity_in_english_and_french(self):
        for route, french, english in (
            ("immobilier:liste_biens", "E-Shelle Immobilier Afrique", "E-Shelle Real Estate Africa"),
            ("auto:liste_vehicules", "E-Shelle Auto Afrique", "E-Shelle Auto Africa"),
            ("resto:home", "E-Shelle Resto Afrique", "E-Shelle Resto Africa"),
            ("annonces:liste_annonces", "E-Shelle Market Afrique", "E-Shelle Market Africa"),
        ):
            for language, text in (("fr", french), ("en", english)):
                with self.subTest(route=route, language=language):
                    response = self.client.get(reverse(route), HTTP_ACCEPT_LANGUAGE=language)
                    self.assertEqual(response.status_code, 200)
                    self.assertTrue(text in response.content.decode(response.charset), text)
