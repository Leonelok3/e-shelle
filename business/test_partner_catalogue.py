from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from billing.affiliates import get_or_create_affiliate_profile
from billing.models import Referral

from .models import BusinessCatalogItem, BusinessProfile, PartnerCatalogueDelegation, PartnerOfferDraft


class PartnerCatalogueTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.owner = users.create_user(username="catalogue-merchant")
        cls.partner = users.create_user(username="catalogue-partner")
        cls.outsider = users.create_user(username="catalogue-outsider")
        cls.affiliate = get_or_create_affiliate_profile(cls.partner)
        Referral.objects.create(affiliate=cls.affiliate, referred_user=cls.owner)
        cls.business = BusinessProfile.objects.create(
            owner=cls.owner, name="Restaurant des tests", module=BusinessProfile.Module.RESTO,
            city="Douala", is_active=True, free_visibility_pending=True,
        )
        cls.other = BusinessProfile.objects.create(owner=cls.owner, name="Autre établissement")

    def route(self, name, *args):
        return reverse(f"business:partner_catalogue_{name}", args=args or [self.business.pk])

    def grant_access(self):
        self.client.force_login(self.owner)
        return self.client.post(self.route("owner"), {"action": "grant"})

    def draft_offer(self):
        self.grant_access()
        self.client.force_login(self.partner)
        self.assertRedirects(self.client.post(self.route("drafts"), {
            "title": "Poulet braisé", "title_en": "Grilled chicken", "item_type": "menu",
            "description": "Avec plantain", "price_label": "3 000 FCFA",
            "status": "published", "business": self.other.pk,
        }), self.route("drafts"))
        return PartnerOfferDraft.objects.get()

    def review(self, draft, action="publish", version=None):
        return self.client.post(self.route("review", self.business.pk, draft.pk), {
            "action": action, "version": version if version is not None else draft.updated_at.isoformat(),
        })

    def test_owner_grants_only_one_listing_and_one_partner(self):
        self.assertEqual(self.client.get(self.route("drafts")).status_code, 302)
        self.client.force_login(self.partner)
        self.assertEqual(self.client.get(self.route("drafts")).status_code, 404)
        self.assertEqual(self.client.post(self.route("owner"), {"action": "grant"}).status_code, 404)
        self.assertRedirects(self.grant_access(), self.route("owner"))
        self.grant_access()
        self.assertEqual(PartnerCatalogueDelegation.objects.count(), 1)
        self.client.force_login(self.partner)
        self.assertContains(self.client.get(self.route("drafts"), HTTP_ACCEPT_LANGUAGE="en"), "Offer type")
        self.assertContains(self.client.get(reverse("business:partner_portfolio")), self.route("drafts"))
        self.assertEqual(self.client.get(self.route("drafts", self.other.pk)).status_code, 404)
        self.assertEqual(self.client.post(self.route("drafts", self.other.pk), {"title": "Test"}).status_code, 404)
        self.client.force_login(self.outsider)
        self.assertEqual(self.client.get(self.route("drafts")).status_code, 404)

    def test_portfolio_lists_delegations_from_several_merchants(self):
        self.grant_access()
        Referral.objects.create(affiliate=self.affiliate, referred_user=self.outsider)
        third = BusinessProfile.objects.create(owner=self.outsider, name="Catalogue d’un autre client")
        self.client.force_login(self.outsider)
        self.assertRedirects(self.client.post(self.route("owner", third.pk), {"action": "grant"}), self.route("owner", third.pk))
        self.client.force_login(self.partner)
        portfolio = self.client.get(reverse("business:partner_portfolio"))
        self.assertContains(portfolio, self.route("drafts"))
        self.assertContains(portfolio, self.route("drafts", third.pk))
        self.assertNotContains(portfolio, self.route("drafts", self.other.pk))

    def test_partner_drafts_and_only_owner_can_publish_once(self):
        draft = self.draft_offer()
        public_catalogue = reverse("business_public_catalogue", args=[self.business.public_slug])
        self.assertEqual(draft.status, PartnerOfferDraft.Status.PENDING)
        self.assertFalse(self.business.catalog_items.exists())
        self.assertEqual(self.client.get(public_catalogue).status_code, 404)
        self.business.refresh_from_db()
        self.assertTrue(self.business.free_visibility_pending)
        self.assertEqual(self.review(draft).status_code, 404)
        self.client.force_login(self.owner)
        self.assertContains(self.client.get(self.route("owner")), f'value="{draft.updated_at.isoformat()}"')
        self.assertRedirects(self.review(draft), self.route("owner"))
        self.review(draft)
        item = self.business.catalog_items.get()
        self.assertEqual((item.title, item.title_en, item.price_label), ("Poulet braisé", "Grilled chicken", "3 000 FCFA"))
        self.assertTrue(item.is_active)
        draft.refresh_from_db()
        self.assertEqual(draft.published_item, item)
        self.assertEqual(draft.status, PartnerOfferDraft.Status.PUBLISHED)
        self.assertFalse(self.other.catalog_items.exists())
        self.client.logout()
        self.assertContains(self.client.get(public_catalogue), item.title)

    def test_changed_draft_requires_fresh_review_and_can_be_rejected(self):
        draft = self.draft_offer()
        old_version = draft.updated_at.isoformat()
        edit = self.route("edit", self.business.pk, draft.pk)
        self.assertRedirects(self.client.post(edit, {"title": "Poulet et riz", "item_type": "menu"}), self.route("drafts"))
        draft.refresh_from_db()
        self.client.force_login(self.owner)
        self.review(draft, version=old_version)
        draft.refresh_from_db()
        self.assertEqual(draft.status, PartnerOfferDraft.Status.PENDING)
        self.review(draft, action="reject")
        draft.refresh_from_db()
        self.assertEqual(draft.status, PartnerOfferDraft.Status.REJECTED)
        self.assertFalse(self.business.catalog_items.exists())
        self.client.force_login(self.partner)
        self.assertEqual(self.client.get(edit).status_code, 404)

    def test_revocation_blocks_partner_and_retains_drafts_for_owner(self):
        draft = self.draft_offer()
        self.client.force_login(self.owner)
        self.client.post(self.route("owner"), {"action": "revoke"})
        self.assertContains(self.client.get(self.route("owner")), draft.title)
        self.client.force_login(self.partner)
        self.assertEqual(self.client.get(self.route("drafts")).status_code, 404)
        self.assertEqual(self.client.post(self.route("edit", self.business.pk, draft.pk)).status_code, 404)

    def test_disabling_referral_or_transferring_ownership_removes_access(self):
        draft = self.draft_offer()
        self.affiliate.is_enabled = False
        self.affiliate.save(update_fields=["is_enabled"])
        self.assertEqual(self.client.get(self.route("drafts")).status_code, 404)
        self.affiliate.is_enabled = True
        self.affiliate.save(update_fields=["is_enabled"])
        BusinessProfile.objects.filter(pk=self.business.pk).update(owner=self.outsider)
        self.assertEqual(self.client.get(self.route("drafts")).status_code, 404)
        self.client.force_login(self.outsider)
        self.assertEqual(self.review(draft).status_code, 404)
        self.assertNotContains(self.client.get(self.route("owner")), draft.title)

    def test_publication_respects_catalogue_quota(self):
        draft = self.draft_offer()
        limit = self.business.catalog_item_limit
        BusinessCatalogItem.objects.bulk_create([
            BusinessCatalogItem(business=self.business, title=f"Existing offer {index}") for index in range(limit)
        ])
        self.client.force_login(self.owner)
        self.review(draft)
        draft.refresh_from_db()
        self.assertEqual(draft.status, PartnerOfferDraft.Status.PENDING)
        self.assertEqual(self.business.catalog_items.count(), limit)
