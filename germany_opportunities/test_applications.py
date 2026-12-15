from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import AusbildungOffer, GermanyApplication, UserOpportunityBookmark


class GermanyApplicationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = get_user_model().objects.create_user(username="application-owner")
        cls.other = get_user_model().objects.create_user(username="application-other")
        cls.offer = AusbildungOffer.objects.create(
            ref_nr="BA-follow-up-01", title="Ausbildung IT", company="IT Berlin",
            city="Berlin", url_apply="https://example.com/apply", ai_summary_fr="Résumé de l’offre.",
        )

    def setUp(self):
        self.dashboard = reverse("allemagne_applications")
        self.add = reverse("allemagne_application_add")
        self.track = reverse("allemagne_application_track_offer", args=[self.offer.pk])

    def test_offer_to_bookmark_to_application(self):
        detail = reverse("germany_opportunities:offer_detail", args=[self.offer.pk])
        bookmark = reverse("germany_opportunities:toggle_bookmark", args=[self.offer.pk])
        catalogue = reverse("germany_opportunities:catalogue")
        self.assertContains(self.client.get(catalogue, {"city": "Berlin"}), f'{detail}?city=Berlin')
        self.assertContains(self.client.get(detail, {"city": "Berlin"}), f'{catalogue}?city=Berlin#offre-{self.offer.pk}')
        self.assertContains(self.client.get(detail), f"?next={detail}")
        self.client.force_login(self.owner)
        self.assertContains(self.client.get(detail), f'action="{bookmark}"')
        self.assertTrue(self.client.post(bookmark).json()["bookmarked"])
        self.assertContains(self.client.get(detail), "Retirer des favoris")
        self.assertContains(self.client.get(self.dashboard), self.track)
        editor = self.client.post(self.track, follow=True)
        self.assertContains(editor, self.offer.title)
        self.assertContains(editor, "destination--germany")

    def test_create_edit_and_delete_personal_application(self):
        self.assertRedirects(self.client.get(self.dashboard), f"{reverse('accounts:login')}?next={self.dashboard}")
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(self.add, {"type": "etudes"}).context["form"]["kind"].value(), "etudes")
        data = {
            "kind": "etudes", "title": "Licence en informatique", "organization": "Université",
            "status": "preparing", "deadline": "2027-07-15", "follow_up": "2027-07-08",
            "next_action": "Demander une traduction", "notes": "Consulter le site de l’université",
        }
        self.assertRedirects(self.client.post(self.add, data), self.dashboard)
        item = GermanyApplication.objects.get(user=self.owner)
        self.assertEqual(item.deadline.isoformat(), "2027-07-15")
        edit = reverse("allemagne_application_edit", args=[item.pk])
        delete = reverse("allemagne_application_delete", args=[item.pk])
        self.assertContains(self.client.get(edit), 'value="2027-07-08"')
        self.assertRedirects(self.client.post(edit, {**data, "status": "interview", "deadline": ""}), self.dashboard)
        item.refresh_from_db()
        self.assertEqual(item.status, "interview")
        self.assertIsNone(item.deadline)
        self.assertEqual(self.client.get(delete).status_code, 405)
        self.assertRedirects(self.client.post(delete), self.dashboard)
        self.assertFalse(GermanyApplication.objects.filter(pk=item.pk).exists())

    def test_add_saved_offer_once_and_keep_snapshot(self):
        bookmark = UserOpportunityBookmark.objects.create(user=self.owner, offer=self.offer, applied=True, notes="Vérifier le contrat")
        self.offer.is_active = False
        self.offer.save(update_fields=["is_active"])
        self.client.force_login(self.owner)
        self.assertContains(self.client.get(self.dashboard), "Déjà marquée comme envoyée")
        self.assertEqual(self.client.get(self.track).status_code, 405)
        self.assertEqual(self.client.post(self.track).status_code, 302)
        item = GermanyApplication.objects.get(user=self.owner, offer=self.offer)
        self.assertEqual(item.status, "sent")
        self.assertEqual(item.notes, bookmark.notes)
        self.assertRedirects(self.client.post(self.track), reverse("allemagne_application_edit", args=[item.pk]))
        self.assertEqual(GermanyApplication.objects.count(), 1)
        self.assertNotContains(self.client.get(self.dashboard), "Suivre cette offre")
        self.offer.delete()
        item.refresh_from_db()
        self.assertEqual(item.title, "Ausbildung IT")
        self.assertIsNone(item.offer_id)

    def test_another_account_cannot_read_edit_delete_or_import_private_records(self):
        item = GermanyApplication.objects.create(user=self.owner, kind="emploi", title="Privé")
        UserOpportunityBookmark.objects.create(user=self.owner, offer=self.offer)
        self.offer.is_active = False
        self.offer.save(update_fields=["is_active"])
        self.client.force_login(self.other)
        edit = reverse("allemagne_application_edit", args=[item.pk])
        delete = reverse("allemagne_application_delete", args=[item.pk])
        self.assertNotContains(self.client.get(self.dashboard), "Privé")
        self.assertEqual(self.client.get(edit).status_code, 404)
        self.assertEqual(self.client.post(edit).status_code, 404)
        self.assertEqual(self.client.post(delete).status_code, 404)
        self.assertEqual(self.client.post(self.track).status_code, 404)

    def test_reminders_follow_dates_and_ignore_completed_actions(self):
        self.client.force_login(self.owner)
        today = timezone.localdate()
        yesterday = today - timedelta(days=1)
        GermanyApplication.objects.create(user=self.owner, kind="emploi", title="Relance", status="sent", deadline=yesterday, follow_up=today, next_action="Contacter RH")
        GermanyApplication.objects.create(user=self.owner, kind="etudes", title="Admission", deadline=yesterday)
        GermanyApplication.objects.create(user=self.owner, kind="emploi", title="Contrat accepté", status="accepted", follow_up=today)

        response = self.client.get(self.dashboard, {"statut": "sent"})
        self.assertContains(response, "En retard")
        self.assertContains(response, "Aujourd’hui")
        self.assertEqual([item.title for item in response.context["page_obj"]], ["Relance"])
        self.assertEqual([(action, item.title) for _, action, item in response.context["reminders"]], [
            ("Date limite de candidature", "Admission"), ("Contacter RH", "Relance"),
        ])

    def test_normal_entry_points(self):
        self.client.force_login(self.owner)
        for name in ("allemagne_travel_project", "allemagne_hub", "germany_opportunities:catalogue"):
            with self.subTest(name=name):
                self.assertContains(self.client.get(reverse(name)), f'href="{self.dashboard}"')
        self.assertContains(self.client.get(reverse("germany_opportunities:offer_detail", args=[self.offer.pk])), self.track)
        self.assertEqual(self.client.post(self.track).status_code, 302)
