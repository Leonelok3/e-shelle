from django.http import HttpResponse
from django.test import RequestFactory, SimpleTestCase, override_settings

from edu_cm.immigration_domain import ImmigrationDomainMiddleware


@override_settings(ALLOWED_HOSTS=["immigration97.com", "www.immigration97.com", "e-shelle.com"])
class CanadaDomainTests(SimpleTestCase):
    def setUp(self):
        self.factory = RequestFactory()
        self.seen = []

        def application(request):
            self.seen.append(request)
            response = HttpResponse("application")
            response.set_cookie("sessionid", "example", domain=".e-shelle.com", httponly=True)
            return response

        self.middleware = ImmigrationDomainMiddleware(application)

    def request(self, path, host="immigration97.com", method="get"):
        return self.middleware(getattr(self.factory, method)(path, HTTP_HOST=host))

    def test_old_bookmarks_redirect_to_eshelle(self):
        for host in ("immigration97.com", "www.immigration97.com"):
            for path, target in {
                "/?utm_source=test": "/canada/?utm_source=test",
                "/canada/parcours/": "/canada/parcours/",
                "/prep/fr/tcf/?utm_source=test": "/prep/fr/tcf/?utm_source=test",
                "/accounts/login/": "/accounts/login/?next=/canada/parcours/",
                "/dashboard/": "/canada/parcours/",
                "/tarifs/": "/accounts/upgrade/?app=prep",
                "/favicon.ico": "/static/img/logo.png",
            }.items():
                with self.subTest(host=host, path=path):
                    response = self.request(path, host)
                    self.assertEqual(response.status_code, 301)
                    self.assertEqual(response["Location"], f"https://e-shelle.com{target}")
        self.assertEqual(self.seen, [])

    def test_inflight_payment_and_oauth_callbacks_can_still_finish(self):
        for path, method in (
            ("/accounts/social/google/login/callback/", "get"),
            ("/payments/campay/return/", "get"),
            ("/payments/campay/webhook/", "post"),
            ("/canada/pass/retour/", "get"),
            ("/canada/pass/stripe/webhook/", "post"),
        ):
            with self.subTest(path=path):
                response = self.request(path, method=method)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.cookies["sessionid"]["domain"], "")
                self.assertTrue(self.seen[-1].is_legacy_canada_host)
        self.assertEqual(self.request("/accounts/login/", method="post").status_code, 404)

    def test_canada_brand_is_scoped_to_its_pages(self):
        for path in ("/canada/", "/prep/", "/accounts/upgrade/?app=prep", "/accounts/login/?next=/canada/pass/"):
            response = self.request(path, host="e-shelle.com")
            self.assertEqual(response.cookies["sessionid"]["domain"], ".e-shelle.com")
            self.assertEqual(self.seen[-1].site_brand, "E-Shelle Canada")
        for path in ("/", "/boutique/", "/accounts/login/"):
            self.request(path, host="e-shelle.com")
            self.assertFalse(hasattr(self.seen[-1], "site_brand"))

    def test_old_profile_bookmark_keeps_its_catalogue_path_and_query(self):
        response = self.request("/b/immigration97-douala/catalogue/?page=2", host="e-shelle.com")
        self.assertEqual(response["Location"], "/b/e-shelle-canada-douala/catalogue/?page=2")
