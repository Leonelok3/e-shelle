from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .models import Categorie, Chapitre, Formation, Inscription, Lecon


class CourseJourneyTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.student = get_user_model().objects.create_user(username="digital-learner")
        category = Categorie.objects.create(nom="Intelligence artificielle")
        cls.course = Formation.objects.create(titre="Apprendre les prompts", description="Programme pratique", categorie=category, is_published=True)
        cls.paid = Formation.objects.create(titre="Atelier avancé", description="Études de cas", categorie=category, is_published=True, prix=3000, langue="en")
        cls.unpublished = Formation.objects.create(titre="Cours privé", description="Brouillon", categorie=category)
        chapter = Chapitre.objects.create(formation=cls.course, titre="Premiers pas")
        cls.first = Lecon.objects.create(chapitre=chapter, titre="Premier exercice", contenu="Bonjour", ordre=1)
        cls.second = Lecon.objects.create(chapitre=chapter, titre="Second exercice", contenu="Exercice", ordre=2)
        cls.draft = Lecon.objects.create(chapitre=chapter, titre="Leçon cachée", contenu="Brouillon", is_published=False)

    def test_catalogue_filters_and_programme_only_show_published_content(self):
        response = self.client.get(reverse("formations:catalogue"), {"langue": "en", "tri": "invalid"}, HTTP_ACCEPT_LANGUAGE="en")
        self.assertContains(response, "Find a course")
        self.assertContains(response, self.paid.titre)
        self.assertNotContains(response, self.course.titre)
        self.assertNotContains(response, self.unpublished.titre)
        detail = self.client.get(reverse("formations:detail", args=[self.course.slug]))
        self.assertContains(detail, self.first.titre)
        self.assertNotContains(detail, self.draft.titre)

    def test_enrollment_progress_and_resume_use_the_next_published_lesson(self):
        self.client.force_login(self.student)
        detail_url = reverse("formations:detail", args=[self.course.slug])
        first_url = reverse("formations:lecteur", args=[self.course.slug, self.first.pk])
        second_url = reverse("formations:lecteur", args=[self.course.slug, self.second.pk])
        self.assertRedirects(self.client.get(first_url), detail_url)
        self.assertRedirects(self.client.get(reverse("formations:inscrire", args=[self.course.slug])), first_url)
        self.assertContains(self.client.get(first_url), "Marquer comme terminée")
        self.client.post(first_url, {"complete": "1"})
        self.assertEqual(Inscription.objects.get().progression_pct, 50)
        dashboard = self.client.get(reverse("formations:mon_dashboard"))
        self.assertContains(dashboard, f'href="{second_url}"')
        self.assertContains(self.client.get(detail_url), f'href="{second_url}"')
        draft_url = reverse("formations:lecteur", args=[self.course.slug, self.draft.pk])
        self.assertEqual(self.client.get(draft_url).status_code, 404)

    def test_paid_course_still_uses_existing_payment_page(self):
        self.client.force_login(self.student)
        response = self.client.get(reverse("formations:inscrire", args=[self.paid.slug]))
        self.assertRedirects(response, reverse("payments:payer_formation", args=[self.paid.pk]), fetch_redirect_response=False)
        self.assertFalse(Inscription.objects.exists())
