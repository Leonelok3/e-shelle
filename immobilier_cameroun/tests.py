from io import BytesIO
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.utils import timezone
from django.urls import reverse
from PIL import Image

from business.models import BusinessProfile

from .forms import MAX_BIENS, PhotoBienFormSet
from .models import Bien, StatutBien
from .models_whatsapp_draft import WhatsappImmoDraft
from .services.whatsapp_parser import improve_description, parse_immo_text


class AgencyPublicationTests(TestCase):
    def test_paid_agency_publication_preserves_scope_and_independent_quota(self):
        users = get_user_model().objects
        owner = users.create_user(username="agency-owner")
        other = users.create_user(username="other-agency-owner")
        agency = BusinessProfile.objects.create(owner=owner, module="immobilier", name="Agence Business")
        foreign = BusinessProfile.objects.create(owner=other, module="immobilier", name="Agence privée")
        agency.activate_plan(BusinessProfile.Plan.BUSINESS)
        for index in range(MAX_BIENS):
            Bien.objects.create(
                titre=f"Bien indépendant {index}", proprietaire=owner, ville="Yaoundé",
                quartier="Bastos", prix=100000, statut=StatutBien.PUBLIE,
            )
        self.client.force_login(owner)
        publish = reverse("immobilier:publier_bien")
        scoped_publish = reverse("immobilier:publier_bien", query={"agence": agency.pk})
        scoped_inventory = reverse("immobilier:mes_biens", query={"agence": agency.pk})
        self.assertContains(self.client.get(scoped_publish), "Business actif")
        self.assertEqual(self.client.get(publish, {"agence": foreign.pk}).status_code, 404)
        self.assertEqual(self.client.get(reverse("immobilier:mes_biens"), {"agence": foreign.pk}).status_code, 404)

        photo_prefix = PhotoBienFormSet().prefix
        data = {
            "titre": "Appartement de démonstration",
            "description": "Appartement lumineux et spacieux, proche des commerces et transports.",
            "type_bien": "APPARTEMENT_NON_MEUBLE", "type_transaction": "LOCATION",
            "prix": 100000, "devise": "XAF", "periode_prix": "PAR_MOIS",
            "ville": "Yaoundé", "quartier": "Bastos", "nombre_pieces": 2,
            "nombre_chambres": 1, "nombre_salles_bain": 1,
            f"{photo_prefix}-TOTAL_FORMS": 0, f"{photo_prefix}-INITIAL_FORMS": 0,
        }
        agency.subscription_expires_at = timezone.now()
        agency.save(update_fields=["subscription_expires_at"])
        self.assertContains(self.client.post(scoped_publish, data), "quota Immobilier gratuit")
        agency.activate_plan(BusinessProfile.Plan.BUSINESS)
        self.assertContains(self.client.post(publish, data), "quota Immobilier gratuit")
        picture = BytesIO()
        Image.new("RGB", (48, 48), "forestgreen").save(picture, format="PNG")
        with TemporaryDirectory() as media, override_settings(MEDIA_ROOT=media):
            response = self.client.post(scoped_publish, {
                **data, "agence": foreign.pk, f"{photo_prefix}-TOTAL_FORMS": 1,
                f"{photo_prefix}-0-image": SimpleUploadedFile("studio.png", picture.getvalue(), "image/png"),
            })
            self.assertRedirects(response, scoped_inventory)
            listing = Bien.objects.get(titre=data["titre"])
            self.assertEqual(listing.agence, agency)
            self.assertEqual(listing.statut, StatutBien.PUBLIE)
            listing_profiles = BusinessProfile.objects.filter(content_type=ContentType.objects.get_for_model(Bien))
            self.assertFalse(listing_profiles.filter(object_id=listing.pk).exists())
            primary = listing.photo_principale
            self.assertTrue(primary.est_photo_principale)
            self.assertNotContains(self.client.get(scoped_inventory), "Bien indépendant")
            edit = reverse("immobilier:modifier_bien", args=[listing.slug])
            response = self.client.post(edit, {
                **data, "agence": agency.pk, f"{photo_prefix}-TOTAL_FORMS": 2,
                f"{photo_prefix}-INITIAL_FORMS": 1, f"{photo_prefix}-0-id": primary.pk,
                f"{photo_prefix}-0-est_photo_principale": "on",
                f"{photo_prefix}-1-image": SimpleUploadedFile("studio-2.png", picture.getvalue(), "image/png"),
            })
            self.assertRedirects(response, reverse("immobilier:mes_biens"))
            self.assertEqual(list(listing.photos.values_list("ordre", flat=True)), [0, 1])
            self.assertEqual(listing.photo_principale.pk, primary.pk)
            self.client.logout()
            self.assertContains(self.client.get(agency.get_absolute_url()), listing.titre)
            self.assertContains(self.client.get(reverse("immobilier:liste_biens"), {"q": "Bastos"}), listing.titre)
            self.assertContains(self.client.get(listing.get_absolute_url()), listing.titre)

            self.client.force_login(owner)
            independent = Bien.objects.get(titre="Bien indépendant 0")
            legacy_profile = listing_profiles.get(object_id=independent.pk)
            profiles = reverse("dashboard:index", query={"espace": "prestataire", "vue": "fiches"})
            self.assertNotContains(self.client.get(profiles), independent.titre)
            edit = reverse("immobilier:modifier_bien", args=[independent.slug])
            self.assertRedirects(
                self.client.get(reverse("dashboard:index", query={"espace": "prestataire", "business": legacy_profile.pk})),
                edit,
            )
            response = self.client.post(edit, {**data, "titre": independent.titre, "agence": agency.pk})
            self.assertRedirects(response, scoped_inventory)
            independent.refresh_from_db()
            self.assertEqual(independent.agence, agency)
            self.assertEqual(independent.statut, StatutBien.PUBLIE)
            self.assertContains(self.client.get(scoped_inventory), independent.titre)


class WhatsAppImmoParserTests(TestCase):
    def test_parser_does_not_invent_location_transaction_type_or_price(self):
        parsed = parse_immo_text("Annonce disponible. Contact 699123456")

        self.assertIsNone(parsed["prix"])
        self.assertEqual(parsed["ville"], "")
        self.assertEqual(parsed["type_transaction"], "")
        self.assertEqual(parsed["type_bien"], "")

    def test_parser_extracts_explicit_offer_without_treating_phone_as_price(self):
        parsed = parse_immo_text(
            "Studio à louer à Bastos, 150 000 FCFA par mois. Contact 699123456"
        )

        self.assertEqual(parsed["prix"], 150000)
        self.assertEqual(parsed["ville"], "Yaoundé")
        self.assertEqual(parsed["quartier"], "Bastos")
        self.assertEqual(parsed["type_bien"], "STUDIO")
        self.assertEqual(parsed["type_transaction"], "LOCATION")

    def test_description_only_repeats_source_facts_and_hides_phone_number(self):
        text = "Studio à louer à Bastos, 150 000 FCFA. Contact 699123456"
        parsed = parse_immo_text(text)

        description = improve_description(text, parsed)

        self.assertIn("150 000 XAF / mois", description)
        self.assertIn("[contact à confirmer]", description)
        self.assertNotIn("699123456", description)
        self.assertNotIn("sécurisé", description.lower())
        self.assertNotIn("garanti", description.lower())


class WhatsAppImmoIngestionAndPublicationTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_superuser(
            username="immo-admin",
            email="immo-admin@example.com",
            password="test-password",
        )
        self.client.force_login(self.user)
        self.draft = WhatsappImmoDraft.objects.create(
            raw_text="Appartement à louer à Bastos, 150 000 FCFA par mois.",
            parsed_titre="Appartement à louer à Bastos",
            parsed_type_bien="APPARTEMENT_NON_MEUBLE",
            parsed_type_transaction="LOCATION",
            parsed_prix=150000,
            parsed_ville="Yaoundé",
            parsed_quartier="Bastos",
            parsed_description="Appartement à louer à Bastos.",
            ai_improved_description="Appartement à louer à Bastos.",
            details_reviewed_at=timezone.now(),
            details_reviewed_by=self.user,
            created_by=self.user,
        )

    @override_settings(INTERNAL_WHATSAPP_SECRET="")
    def test_internal_ingest_rejects_requests_when_secret_is_not_configured(self):
        response = self.client.post(
            reverse("immobilier:internal_whatsapp_ingest"),
            data="{}",
            content_type="application/json",
            HTTP_X_INTERNAL_SECRET="anything",
        )

        self.assertEqual(response.status_code, 503)

    @override_settings(INTERNAL_WHATSAPP_SECRET="a" * 32)
    def test_internal_ingest_rejects_requests_without_valid_header_secret(self):
        response = self.client.post(
            reverse("immobilier:internal_whatsapp_ingest"),
            data="{}",
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 403)

    @override_settings(INTERNAL_WHATSAPP_SECRET="a" * 32)
    def test_internal_ingest_creates_a_pending_draft_without_publishing(self):
        response = self.client.post(
            reverse("immobilier:internal_whatsapp_ingest"),
            data={
                "raw_text": "Studio à louer à Bastos, 150 000 FCFA par mois. Contact 699123456",
                "source_name": "Agent immobilier",
                "source_phone": "+237699123456",
                "whatsapp_group_name": "E-Shelle Immobilier",
            },
            content_type="application/json",
            HTTP_X_INTERNAL_SECRET="a" * 32,
        )

        self.assertEqual(response.status_code, 200)
        draft = WhatsappImmoDraft.objects.get(uuid=response.json()["draft_uuid"])
        self.assertEqual(draft.status, WhatsappImmoDraft.Status.PENDING)
        self.assertEqual(draft.parsed_prix, 150000)
        self.assertFalse(Bien.objects.exists())

    @patch(
        "immobilier_cameroun.views.whatsapp_import.publier_bien_sur_facebook",
        return_value="facebook-post-1",
    )
    def test_staff_must_confirm_republication_before_site_and_facebook_publish(self, publish):
        response = self.client.post(
            reverse(
                "immobilier:valider_whatsapp_draft",
                kwargs={"draft_uuid": self.draft.uuid},
            ),
            {},
        )

        self.assertRedirects(
            response,
            reverse(
                "immobilier:modifier_whatsapp_draft",
                kwargs={"draft_uuid": self.draft.uuid},
            ),
        )
        self.assertFalse(Bien.objects.exists())
        publish.assert_not_called()

    @patch(
        "immobilier_cameroun.views.whatsapp_import.publier_bien_sur_facebook",
        return_value="facebook-post-1",
    )
    def test_authorized_complete_draft_publishes_and_records_approver(self, publish):
        response = self.client.post(
            reverse(
                "immobilier:valider_whatsapp_draft",
                kwargs={"draft_uuid": self.draft.uuid},
            ),
            {"confirm_republishing": "on"},
        )

        self.assertRedirects(response, reverse("immobilier:whatsapp_drafts"))
        self.draft.refresh_from_db()
        self.assertEqual(self.draft.status, WhatsappImmoDraft.Status.APPROVED)
        self.assertEqual(self.draft.republishing_authorized_by, self.user)
        self.assertIsNotNone(self.draft.republishing_authorized_at)
        self.assertEqual(self.draft.created_bien.statut, StatutBien.PUBLIE)
        self.assertEqual(self.draft.facebook_post_id, "facebook-post-1")
        publish.assert_called_once()

    @patch(
        "immobilier_cameroun.views.whatsapp_import.publier_bien_sur_facebook",
        return_value="facebook-post-1",
    )
    def test_incomplete_draft_cannot_publish(self, publish):
        self.draft.parsed_prix = None
        self.draft.save(update_fields=["parsed_prix"])

        response = self.client.post(
            reverse(
                "immobilier:valider_whatsapp_draft",
                kwargs={"draft_uuid": self.draft.uuid},
            ),
            {"confirm_republishing": "on"},
        )

        self.assertRedirects(
            response,
            reverse(
                "immobilier:modifier_whatsapp_draft",
                kwargs={"draft_uuid": self.draft.uuid},
            ),
        )
        self.assertFalse(Bien.objects.exists())
        publish.assert_not_called()

    @patch(
        "immobilier_cameroun.views.whatsapp_import.publier_bien_sur_facebook",
        return_value="facebook-post-1",
    )
    def test_draft_requires_manual_details_review(self, publish):
        self.draft.details_reviewed_at = None
        self.draft.details_reviewed_by = None
        self.draft.save(update_fields=["details_reviewed_at", "details_reviewed_by"])

        response = self.client.post(
            reverse(
                "immobilier:valider_whatsapp_draft",
                kwargs={"draft_uuid": self.draft.uuid},
            ),
            {"confirm_republishing": "on"},
        )

        self.assertRedirects(
            response,
            reverse(
                "immobilier:modifier_whatsapp_draft",
                kwargs={"draft_uuid": self.draft.uuid},
            ),
        )
        self.assertFalse(Bien.objects.exists())
        publish.assert_not_called()

    def test_staff_can_save_corrected_details_and_record_the_review(self):
        response = self.client.post(
            reverse(
                "immobilier:modifier_whatsapp_draft",
                kwargs={"draft_uuid": self.draft.uuid},
            ),
            {
                "titre": "Studio vérifié à Bastos",
                "type_bien": "STUDIO",
                "type_transaction": "LOCATION",
                "ville": "Yaoundé",
                "quartier": "Bastos",
                "prix": "175000",
                "conditions": "2 mois d'avance",
                "source_name": "Agent immobilier",
                "source_phone": "+237699123456",
                "description": "Studio à louer à Bastos.",
                "confirm_details_reviewed": "on",
            },
        )

        self.assertRedirects(response, reverse("immobilier:whatsapp_drafts"))
        self.draft.refresh_from_db()
        self.assertEqual(self.draft.parsed_type_bien, "STUDIO")
        self.assertEqual(self.draft.parsed_prix, 175000)
        self.assertEqual(self.draft.details_reviewed_by, self.user)
        self.assertIsNotNone(self.draft.details_reviewed_at)

# Create your tests here.
