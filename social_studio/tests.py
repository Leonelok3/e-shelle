from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from adgen.models import AdCampaign, AdContent
from business.models import BusinessCatalogItem, BusinessProfile
from facebook_agent.models import FacebookPageConfig, PublishedPost, ScheduledPost
from facebook_agent.tasks import publish_scheduled_post

from .models import Channel, EditorialBrief, SocialPost, Stage
from .offers import current_offer, tracked_url


class SocialStudioTests(TestCase):
    def setUp(self):
        users = get_user_model().objects
        self.owner = users.create_user(username="studio-owner")
        self.other = users.create_user(username="studio-other")
        self.client.force_login(self.owner)

    def post_for(self, stage=Stage.DRAFT, channel=Channel.FACEBOOK, scheduled_at=None):
        brief = EditorialBrief.objects.create(owner=self.owner, title="Offre de novembre")
        return brief.posts.create(channel=channel, body="Notre nouvelle offre est disponible.", stage=stage, scheduled_at=scheduled_at)

    def edit_payload(self, post, **changes):
        return {"body": post.body, "stage": post.stage, "revision": post.revision, **changes}

    def test_adgen_text_is_used_for_owned_campaign_and_drafts_are_unique(self):
        campaign = AdCampaign.objects.create(user=self.owner, nom_produit="Lampes", description="Lampes de table.", prix="5000")
        AdContent.objects.create(campaign=campaign, facebook_post="Version AdGen Facebook")
        new = reverse("social_studio:new_brief")
        self.assertContains(self.client.get(new, {"adgen": campaign.pk}), "Lampes de table.")
        response = self.client.post(new, {
            "title": "Lampes", "message": "Lampes de table.", "channels": [Channel.FACEBOOK, Channel.NEWSLETTER], "adgen_campaign": campaign.pk,
        })
        brief = EditorialBrief.objects.get()
        self.assertRedirects(response, reverse("social_studio:brief", args=[brief.pk]))
        self.assertEqual(brief.posts.get(channel=Channel.FACEBOOK).body, "Version AdGen Facebook")
        self.assertIn("Objet : Lampes", brief.posts.get(channel=Channel.NEWSLETTER).body)
        add = reverse("social_studio:add_channels", args=[brief.pk])
        self.assertEqual(self.client.post(add, {"channels": [Channel.FACEBOOK]}).status_code, 400)
        self.assertEqual(brief.posts.count(), 2)

    def test_cross_account_posts_and_related_objects_are_private(self):
        post = self.post_for()
        private = EditorialBrief.objects.create(owner=self.other, title="Projet confidentiel")
        business = BusinessProfile.objects.create(owner=self.other, name="Entreprise privée")
        campaign = AdCampaign.objects.create(user=self.other, nom_produit="Campagne privée", prix="5000")
        for route, pk in (("brief", private.pk), ("post", post.pk)):
            if route == "post":
                self.client.force_login(self.other)
            self.assertEqual(self.client.get(reverse(f"social_studio:{route}", args=[pk])).status_code, 404)
        self.client.force_login(self.owner)
        new = reverse("social_studio:new_brief")
        denied = self.client.post(new, {"title": "Test", "business": business.pk, "adgen_campaign": campaign.pk})
        self.assertIn("business", denied.context["form"].errors)
        self.assertIn("adgen_campaign", denied.context["form"].errors)
        self.assertNotContains(self.client.get(reverse("social_studio:index")), private.title)

    def test_editor_schedules_then_confirms_publication_and_rejects_stale_edits(self):
        post = self.post_for(channel=Channel.INSTAGRAM)
        edit = reverse("social_studio:post", args=[post.pk])
        payload = self.edit_payload(post, body="Version validée", stage=Stage.PLANNED)
        self.assertEqual(self.client.post(edit, payload).status_code, 400)
        planned = timezone.localtime(timezone.now() + timedelta(days=2))
        payload["scheduled_at"] = planned.strftime("%Y-%m-%dT%H:%M")
        self.assertRedirects(self.client.post(edit, payload), edit)
        self.client.post(edit, {**payload, "body": "Version périmée"})
        post.refresh_from_db()
        self.assertEqual(post.body, "Version validée")
        planner = reverse("social_studio:index")
        for mode in ("semaine", "mois"):
            response = self.client.get(planner, {"vue": mode, "date": planned.date().isoformat(), "canal": Channel.INSTAGRAM})
            self.assertContains(response, post.brief.title)
        publish = reverse("social_studio:publish", args=[post.pk])
        self.assertEqual(self.client.get(publish).status_code, 405)
        self.client.post(publish, {"published_url": "https://example.com/p/123"})
        post.refresh_from_db()
        self.assertEqual(post.stage, Stage.PUBLISHED)
        response = self.client.get(planner, {"etat": Stage.PUBLISHED})
        self.assertContains(response, post.brief.title)
        self.assertContains(self.client.get(edit), "Ouvrir la publication")

    def test_facebook_handoff_is_staff_only_and_starts_in_approval_queue(self):
        post = self.post_for(stage=Stage.PLANNED, scheduled_at=timezone.now() + timedelta(days=1))
        page = FacebookPageConfig.objects.create(page_name="Page test", page_id="test-page", page_access_token="test-token")
        self.owner.is_staff = True
        self.owner.save(update_fields=["is_staff"])
        url = reverse("social_studio:facebook", args=[post.pk])
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(url, {"page": page.pk}).status_code, 403)
        self.client.force_login(self.owner)
        self.client.post(url, {"page": page.pk})
        self.client.post(url, {"page": page.pk})
        draft = ScheduledPost.objects.get(source_object_type="social_studio")
        self.assertEqual(draft.status, "en_attente")
        self.assertTrue(draft.requires_approval)
        self.assertFalse(PublishedPost.objects.exists())
        PublishedPost.objects.create(
            scheduled_post=draft, page_config=page, section="business", facebook_post_id="confirmed", content=draft.content,
        )
        self.assertContains(self.client.get(reverse("social_studio:index"), {"etat": Stage.PUBLISHED}), post.brief.title)
        self.assertContains(self.client.get(reverse("social_studio:post", args=[post.pk])), "Publication Facebook confirmée.")

    def test_offer_variants_review_price_and_prevent_stale_dispatch(self):
        business = BusinessProfile.objects.create(
            owner=self.owner, name="Boutique publiée", plan=BusinessProfile.Plan.BUSINESS,
            activation_status=BusinessProfile.ActivationStatus.ACTIVE,
            subscription_expires_at=timezone.now() + timedelta(days=10),
        )
        item = BusinessCatalogItem.objects.create(business=business, title="Sac artisanal", price_label="5 000 F CFA")
        self.client.post(reverse("social_studio:new_brief"), {"offer": f"article-{item.pk}", "channels": [Channel.FACEBOOK]})
        brief = EditorialBrief.objects.get()
        self.assertEqual((brief.title, brief.business_id), ("Sac artisanal", business.pk))
        post = brief.posts.get()
        offer = current_offer(brief)
        self.assertIn(offer.price, post.body)
        edit = reverse("social_studio:post", args=[post.pk])
        schedule = timezone.localtime(timezone.now() + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M")
        plan = self.edit_payload(post, stage=Stage.PLANNED, scheduled_at=schedule, confirm_price="on")
        self.assertEqual(self.client.post(edit, {**plan, "expected_offer_price": "prix périmé"}).status_code, 400)
        self.assertRedirects(self.client.post(edit, {**plan, "expected_offer_price": offer.price}), edit)
        self.assertContains(self.client.get(edit), "Lien suivi de cette version")
        duplicate = reverse("social_studio:duplicate", args=[post.pk])
        self.client.post(duplicate)
        self.client.post(duplicate)
        variant = brief.posts.get(version="B")
        self.assertEqual(brief.posts.count(), 2)
        self.assertNotEqual(tracked_url(post, offer), tracked_url(variant, offer))
        self.assertIsNone(variant.scheduled_at)

        self.owner.is_staff = True
        self.owner.save(update_fields=["is_staff"])
        self.client.force_login(self.owner)
        page = FacebookPageConfig.objects.create(page_name="Page test", page_id="offer-page", page_access_token="test-token")
        self.client.post(reverse("social_studio:facebook", args=[post.pk]), {"page": page.pk})
        post.refresh_from_db()
        draft = post.facebook_draft
        self.assertIn("campagne=", draft.link_url)
        draft.status = "approuve"
        draft.save(update_fields=["status"])
        item.price_label = "8 000 F CFA"
        item.save(update_fields=["price_label"])
        self.assertEqual(publish_scheduled_post.run(str(draft.pk))["status"], "offer_review_required")
        self.assertFalse(PublishedPost.objects.exists())
        self.client.post(reverse("social_studio:reopen", args=[post.pk]))
        post.refresh_from_db()
        self.assertEqual(post.stage, Stage.DRAFT)
        self.assertContains(self.client.get(edit), "Le prix de l’offre a changé")
        item.is_active = False
        item.save(update_fields=["is_active"])
        self.assertContains(self.client.get(edit), "Cette offre n’est plus disponible")

    def test_week_generates_three_dated_drafts_without_duplicates(self):
        source = EditorialBrief.objects.create(owner=self.owner, title="Notre nouvelle offre", message="Un cadeau à découvrir.")
        monday = timezone.localdate() + timedelta(days=7 - timezone.localdate().weekday())
        url = reverse("social_studio:week", args=[source.pk])
        fields = {"starts_on": monday.isoformat(), "rhythm": "tue", "offre": "facebook", "demo": "facebook", "rappel": "whatsapp"}
        preview = self.client.post(url, {**fields, "action": "preview"})
        self.assertContains(preview, "Aperçu des créneaux")
        self.assertFalse(source.weekly_briefs.exists())
        self.assertEqual(self.client.post(url, fields).status_code, 302)
        self.assertEqual(self.client.post(url, fields).status_code, 302)
        posts = list(SocialPost.objects.filter(brief__weekly_source=source).order_by("scheduled_at"))
        self.assertEqual([timezone.localtime(post.scheduled_at).weekday() for post in posts], [1, 3, 5])
        self.assertEqual([slot["scheduled_at"] for slot in preview.context["preview"]], [post.scheduled_at for post in posts])
        self.assertTrue(all(post.stage == Stage.DRAFT for post in posts))
        self.assertContains(self.client.get(reverse("social_studio:results")), "Les données sont encore limitées")

    def test_listing_results_open_a_campaign_for_an_owned_public_offer(self):
        business = BusinessProfile.objects.create(
            owner=self.owner, name="Restaurant publié", plan=BusinessProfile.Plan.BUSINESS,
            activation_status=BusinessProfile.ActivationStatus.ACTIVE,
            subscription_expires_at=timezone.now() + timedelta(days=10),
        )
        item = BusinessCatalogItem.objects.create(business=business, title="Menu du jour")
        key = f"article-{item.pk}"
        new = reverse("social_studio:new_brief")
        results = self.client.get(reverse("business:first_results", args=[business.pk]), {"offer": item.pk})
        self.assertContains(results, f'{new}?offer={key}')
        self.assertEqual(self.client.get(new, {"offer": key}).context["form"]["offer"].value(), key)
        response = self.client.post(new, {"offer": key, "action": "week", "objective": "Obtenir des commandes"})
        brief = EditorialBrief.objects.get(owner=self.owner, offer_id=item.pk)
        week = reverse("social_studio:week", args=[brief.pk])
        self.assertRedirects(response, week)
        self.assertContains(self.client.get(week), f'{reverse("adgen:create")}?offer={key}')

        self.client.force_login(self.other)
        form = self.client.get(new, {"offer": key}).context["form"]
        self.assertNotEqual(form["offer"].value(), key)
        self.assertIn("offer", self.client.post(new, {"offer": key, "action": "week"}).context["form"].errors)
        self.assertEqual(self.client.get(week).status_code, 404)
