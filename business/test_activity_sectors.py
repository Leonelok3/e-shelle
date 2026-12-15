from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .hospitality_models import HospitalityProfile
from .models import BusinessProfile
from .sectors import SECTOR_BY_MODULE, SECTORS, inventory_url, sector_directory_url


class ActivitySectorTests(TestCase):
    def test_each_activity_routes_to_the_matching_workspace_and_directory(self):
        modules = BusinessProfile.Module
        self.assertEqual(set(modules.values) - set(SECTOR_BY_MODULE), {modules.GENERAL})
        onboarding = reverse("business:onboarding")
        for module in modules:
            with self.subTest(module=module):
                owner = get_user_model().objects.create_user(username=f"owner-{module}")
                self.client.force_login(owner)
                response = self.client.post(onboarding, {
                    "name": f"Prestataire {module}", "module": module, "country": "Cameroun",
                    "city": "Douala", "phone": "+237699000011", "whatsapp": "+237699000011",
                })
                profile = BusinessProfile.objects.get(owner=owner)
                self.assertEqual(profile.module, module)
                if module == modules.GENERAL:
                    workspace = reverse("dashboard:index", query={"espace": "prestataire", "business": profile.pk})
                elif module == modules.IMMOBILIER:
                    workspace = reverse("immobilier:publier_bien", query={"agence": profile.pk})
                elif module == modules.HOSPITALITY:
                    workspace = reverse("business:hospitality_reception", args=[profile.pk])
                else:
                    workspace = reverse("sector_catalog_manage", args=[SECTOR_BY_MODULE[module], profile.pk]) + "#catalog-add"
                self.assertRedirects(response, workspace, fetch_redirect_response=False)
                self.assertFalse(profile.is_published)
                BusinessProfile.start_free_visibility(profile.pk)

        self.client.logout()
        for key, sector in SECTORS.items():
            with self.subTest(sector=key):
                profile = BusinessProfile.objects.get(module=sector.module)
                unrelated = BusinessProfile.objects.exclude(module=sector.module).first()
                directory = sector_directory_url(key)
                listing = self.client.get(directory)
                self.assertContains(listing, profile.get_absolute_url())
                self.assertNotContains(listing, unrelated.get_absolute_url())
                for page in sector.public_pages:
                    with self.subTest(page=page):
                        application = self.client.get(reverse(page))
                        self.assertContains(application, profile.get_absolute_url())

    def test_unknown_activity_does_not_create_a_general_profile(self):
        owner = get_user_model().objects.create_user(username="unknown-sector")
        self.client.force_login(owner)
        response = self.client.post(reverse("business:onboarding"), {
            "name": "Activité inconnue", "module": "unknown-activity", "country": "Cameroun",
            "city": "Douala", "phone": "+237699000011", "whatsapp": "+237699000011",
        })
        self.assertContains(response, "Choisis un type d’activité proposé dans la liste.")
        self.assertFalse(owner.business_profiles.exists())

    def test_hotel_adds_a_room_to_the_same_business(self):
        owner = get_user_model().objects.create_user(username="hotel-owner")
        self.client.force_login(owner)
        business = BusinessProfile.objects.create(
            owner=owner, module=BusinessProfile.Module.HOSPITALITY, name="Hôtel du Centre",
            country="Cameroun", city="Douala", free_visibility_pending=True,
        )
        reception = inventory_url(business, add=True)
        response = self.client.post(reception, {"kind": HospitalityProfile.Kind.HOTEL, "enabled": "on"})
        self.assertRedirects(response, reception)
        business.refresh_from_db()
        room_form = inventory_url(business, add=True)
        self.assertEqual(room_form, reverse("business:hospitality_add_unit", args=[business.pk]))
        response = self.client.post(room_form, {
            "action": "save", "name": "Chambre double", "capacity": 2, "nightly_rate": 25000, "active": "on",
        })
        room = HospitalityProfile.objects.get(business=business).units.get()
        self.assertRedirects(response, reverse("business:hospitality_unit", args=[business.pk, room.pk]))
        self.client.logout()
        self.assertContains(self.client.get(reverse("business:hospitality_sales")), business.get_absolute_url())

    def test_editing_an_existing_profile_keeps_its_url_and_offers(self):
        owner = get_user_model().objects.create_user(username="salon-owner")
        business = BusinessProfile.objects.create(
            owner=owner, module=BusinessProfile.Module.SERVICES, name="Salon Horizon",
            country="Cameroun", city="Douala",
        )
        offer = business.catalog_items.create(title="Coupe")
        public_url = business.get_absolute_url()
        self.client.force_login(owner)
        self.client.post(reverse("business:business_edit", args=[business.pk]), {
            "name": business.name, "module": BusinessProfile.Module.SALONS, "country": "Cameroun",
            "city": "Douala", "phone": "+237699000011", "whatsapp": "+237699000011",
        })
        business.refresh_from_db()
        self.assertEqual(business.module, BusinessProfile.Module.SALONS)
        self.assertEqual(business.get_absolute_url(), public_url)
        self.assertEqual(business.catalog_items.get(), offer)
        self.client.logout()
        self.assertContains(self.client.get(reverse("salons:home")), public_url)
        self.assertNotContains(self.client.get(sector_directory_url("artisans")), public_url)
