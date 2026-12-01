from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .assistants import REMINDER_TYPE
from .models import Contribution, Notification, Session
from .tests import make_group, make_membership, make_user


class MeetingAssistantTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.manager = make_user("njangi-president")
        cls.member = make_user("njangi-membre")
        cls.other = make_user("njangi-autre")
        cls.group = make_group(cls.manager, name="Cercle témoin")
        cls.bureau = make_membership(cls.manager, cls.group, role="president")
        cls.member_entry = make_membership(cls.member, cls.group, hand_order=2)
        cls.other_entry = make_membership(cls.other, cls.group)
        cls.today = timezone.localdate()
        cls.session = Session.objects.create(
            group=cls.group, session_number=1, date=cls.today,
            status="in_progress", proposals="Proposition du bureau",
        )
        cls.foreign = make_group(cls.manager, name="Groupe voisin")
        cls.foreign_session = Session.objects.create(group=cls.foreign, session_number=1, date=cls.today)
        Contribution.objects.create(
            membership=cls.member_entry, session=cls.session,
            amount_due=10000, amount_paid=2000, status="partial",
        )
        Contribution.objects.create(
            membership=cls.other_entry, session=cls.session, amount_due=14000,
        )
        Contribution.objects.create(
            membership=cls.bureau, session=cls.session,
            amount_due=10000, amount_paid=10000, status="paid",
        )

    def assistant_path(self):
        return reverse("njangi:assistant", kwargs={"slug": self.group.slug})

    def reminder_path(self, session=None):
        return reverse("njangi:assistant_reminder", kwargs={"slug": self.group.slug, "pk": (session or self.session).pk})

    def test_member_has_personal_scope_and_no_bureau_assistants(self):
        path = self.assistant_path()
        self.assertEqual(self.client.get(path).status_code, 302)
        self.client.force_login(self.member)
        response = self.client.post(path, {"question": "Combien reste-t-il sur mes cotisations ?"})
        self.assertContains(response, "8 000 F CFA")
        self.assertNotContains(response, "14 000 F CFA")
        self.assertNotContains(response, "njangi-autre")
        self.assertNotContains(response, "Proposition du bureau")
        self.assertNotContains(response, "tresorerie")
        self.assertIn("no-store", response["Cache-Control"])
        self.assertNotContains(self.client.get(path, {"theme": "compte-rendu"}), "Proposition du bureau")
        rotation = self.client.get(path, {"theme": "tour"})
        self.assertEqual(rotation.context["result"]["facts"][0][1], 2)

    def test_bureau_gets_drafts_and_reconciliation_without_recording_changes(self):
        self.client.force_login(self.manager)
        path = self.assistant_path()
        agenda = self.client.post(path, {"question": "Prépare l’ordre du jour de la prochaine réunion"})
        self.assertContains(agenda, "Brouillon d’ordre du jour")
        self.assertContains(agenda, "Proposition du bureau")
        self.session.status = "completed"
        self.session.total_collected = 12345
        self.session.save(update_fields=["status", "total_collected"])
        minutes = self.client.get(path, {"theme": "compte-rendu", "seance": self.session.pk})
        self.assertContains(minutes, "Brouillon de compte rendu")
        self.assertContains(minutes, "12 345 F CFA")
        self.assertContains(self.client.get(path, {"theme": "tresorerie"}), "Solde du journal")
        self.assertFalse(Notification.objects.filter(type=REMINDER_TYPE).exists())
        self.session.refresh_from_db()
        self.assertEqual(self.session.notes, "")

    def test_reminders_require_confirmation_and_recheck_current_cotisations(self):
        self.client.force_login(self.manager)
        preview = self.client.get(self.assistant_path(), {"theme": "rappels"})
        self.assertEqual(preview.context["result"]["recipient_count"], 2)
        path = self.reminder_path()
        self.assertEqual(self.client.get(path).status_code, 405)
        self.client.post(path)
        self.assertFalse(Notification.objects.filter(type=REMINDER_TYPE).exists())

        Contribution.objects.filter(session=self.session, membership=self.other_entry).update(status="paid", amount_paid=14000)
        for _ in range(2):
            self.assertEqual(self.client.post(path, {"confirm": "on"}).status_code, 302)
        self.assertEqual(
            list(Notification.objects.filter(type=REMINDER_TYPE, reference_session=self.session).values_list("membership_id", flat=True)),
            [self.member_entry.pk],
        )
        self.client.force_login(self.member)
        self.assertContains(self.client.get(reverse("njangi:member_notifications")), "Rappel de cotisation")

    def test_session_and_reminder_routes_reject_foreign_or_unauthorized_access(self):
        self.client.force_login(self.other)
        foreign_path = reverse("njangi:assistant", kwargs={"slug": self.foreign.slug})
        self.assertEqual(self.client.get(foreign_path).status_code, 404)
        self.client.post(self.reminder_path(), {"confirm": "on"})
        self.assertFalse(Notification.objects.filter(type=REMINDER_TYPE).exists())
        self.client.force_login(self.manager)
        self.assertEqual(self.client.get(self.assistant_path(), {"seance": self.foreign_session.pk}).status_code, 404)
        self.assertEqual(self.client.post(self.reminder_path(self.foreign_session), {"confirm": "on"}).status_code, 404)
        self.assertFalse(Notification.objects.filter(type=REMINDER_TYPE).exists())
