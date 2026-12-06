from datetime import date
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.urls import reverse

from edu_cm.celery import app

from .models import BusinessNewsEdition
from .news import _verified_article, publish_morning_news
from .tasks import refresh_morning_news


TODAY = date(2026, 12, 6)
ARTICLE_URL = "https://about.fb.com/news/2026/12/business-update"
OLD_URL = "https://openai.com/index/old-announcement"


def publisher_page(published):
    return (f'<title>Verified update</title><meta property="article:published_time" content="{published}T07:30:00Z">'
            '<meta name="description" content="Businesses can preview replies from a test account before activation.">')


@override_settings(SECURE_SSL_REDIRECT=False, SITE_URL="https://e-shelle.com")
class MorningNewsTests(TestCase):
    @patch("business.news.fetch")
    def test_shopify_uses_the_article_date_and_ignores_svg_titles(self, fetch):
        url = "https://changelog.shopify.com/posts/new-update"
        fetch.return_value = ("<title>Shopify update</title><svg><title>Logo</title></svg>"
                              "<span class='heading--5 gutter-bottom'>December 04, 2026</span>", url)
        article = _verified_article(url, date(2026, 12, 1), TODAY)
        self.assertEqual(article["published"], "2026-12-04")
        self.assertEqual(article["title_en"], "Shopify update")

    @patch("business.news.timezone.localdate", return_value=TODAY)
    @patch("business.news.call_openai_json")
    @patch("business.news.fetch")
    @patch("business.news.call_openai_web")
    def test_daily_job_checks_publisher_and_date_and_renders_both_languages(self, search, fetch, editor, clock):
        search.return_value = f"{ARTICLE_URL}?utm_source=search\n{ARTICLE_URL}/\n{OLD_URL}\nhttps://example.org/unsafe/article"
        pages = {ARTICLE_URL: publisher_page("2026-12-04"), OLD_URL: publisher_page("2026-11-04")}
        fetch.side_effect = lambda url, domains: (pages[url], url)
        editor.return_value = [{"id": 0, "title_fr": "Nouveauté WhatsApp", "title_en": "WhatsApp update",
                                "summary_fr": "Résumé en français.", "summary_en": "English summary.",
                                "action_fr": "Vérifie une réponse depuis ton compte de test.",
                                "action_en": "Preview a reply from your test account.",
                                "topic": "whatsapp", "url": "https://example.org/change"}]
        self.assertEqual(refresh_morning_news(), "published")
        self.assertEqual(refresh_morning_news(), "already_published")
        search.assert_called_once()
        self.assertEqual(fetch.call_count, 2)
        edition = BusinessNewsEdition.objects.get()
        self.assertEqual(edition.date, TODAY)
        self.assertEqual([item["url"] for item in edition.articles], [ARTICLE_URL])

        url = reverse("business_news")
        for language, button, title, summary, action in (
            ("fr", "Actus IA", "Nouveauté WhatsApp", "Résumé en français.", "Vérifie une réponse depuis ton compte de test."),
            ("en", "AI &amp; business news", "WhatsApp update", "English summary.", "Preview a reply from your test account."),
        ):
            with self.subTest(language=language):
                home = self.client.get(reverse("home"), HTTP_ACCEPT_LANGUAGE=language)
                self.assertContains(home, f'href="{url}"')
                self.assertContains(home, button)
                page = self.client.get(url, HTTP_ACCEPT_LANGUAGE=language)
                self.assertContains(page, title)
                self.assertContains(page, summary)
                self.assertContains(page, action)
                self.assertContains(page, ARTICLE_URL)
                self.assertContains(page, 'datetime="2026-12-04"')
        self.assertContains(self.client.get(reverse("sitemap_xml")), f"https://e-shelle.com{url}")

    @patch("business.news.timezone.localdate", return_value=TODAY)
    @patch("business.news.call_openai_web", side_effect=RuntimeError("offline"))
    @patch("business.news.call_openai_json", side_effect=RuntimeError("offline"))
    @patch("business.news.fetch")
    @patch("business.news.NEWS_INDEXES", (("https://about.fb.com/news/whatsapp/", "/news/20"),))
    def test_official_index_fallback_and_no_duplicate_in_next_edition(self, fetch, editor, search, clock):
        index = 'https://about.fb.com/news/whatsapp/'
        index_html = f'<a href="{ARTICLE_URL}">Verified update</a>'
        fetch.side_effect = [(index_html, index), (publisher_page("2026-12-04"), ARTICLE_URL), (index_html, index)]
        self.assertEqual(publish_morning_news(), "published")
        clock.return_value = date(2026, 12, 7)
        with self.settings(OPENAI_API_KEY=""):
            self.assertEqual(publish_morning_news(), "no_new_articles")
        edition = BusinessNewsEdition.objects.get()
        self.assertEqual(edition.articles[0]["title_fr"], "Verified update")
        self.assertEqual(edition.articles[0]["summary_fr"], "")
        page = self.client.get(reverse("business_news"))
        self.assertContains(page, ARTICLE_URL)
        self.assertNotContains(page, "À tester dans ton entreprise")

    def test_topic_links_filter_recent_editions_without_requiring_action_fields(self):
        def legacy_article(title, topic):
            return {
                "url": ARTICLE_URL, "published": "2026-12-04", "source": "Meta", "topic": topic,
                "title_fr": title, "title_en": title, "summary_fr": "", "summary_en": "",
            }

        BusinessNewsEdition.objects.create(date=TODAY, articles=[legacy_article("Un sujet IA", "ai")])
        BusinessNewsEdition.objects.create(date=date(2026, 12, 5), articles=[legacy_article("Un sujet WhatsApp", "whatsapp")])
        url = reverse("business_news")
        filtered_url = reverse("business_news", query={"topic": "whatsapp"})
        page = self.client.get(filtered_url)
        self.assertContains(page, f'href="{filtered_url}#bulletin" aria-current="page"')
        self.assertContains(page, "Un sujet WhatsApp")
        self.assertNotContains(page, "Un sujet IA")
        self.assertNotContains(page, "Dernière édition")
        self.assertNotContains(page, "À tester dans ton entreprise")
        self.assertContains(page, 'content="noindex, follow"')
        self.assertContains(page, f'rel="canonical" href="https://e-shelle.com{url}"')
        missing = self.client.get(url, {"topic": "sales"}, HTTP_ACCEPT_LANGUAGE="en")
        self.assertContains(missing, "No recent articles on this topic")
        self.assertContains(missing, "See all recent articles")
        all_topics = self.client.get(url, {"topic": "unknown"})
        self.assertContains(all_topics, "Un sujet IA")
        self.assertContains(all_topics, "Un sujet WhatsApp")

    def test_empty_public_page_and_daily_schedule(self):
        response = self.client.get(reverse("business_news"))
        self.assertContains(response, "La première édition se prépare")
        self.assertContains(response, 'content="noindex, follow"')
        self.assertNotContains(self.client.get(reverse("sitemap_xml")), "https://e-shelle.com/actualites/")
        schedule = app.conf.beat_schedule["business-morning-news"]
        self.assertEqual(schedule["task"], refresh_morning_news.name)
        self.assertEqual(app.conf.timezone, "Africa/Douala")
        self.assertEqual(schedule["schedule"].hour, {7})
        self.assertEqual(schedule["schedule"].minute, {0})
