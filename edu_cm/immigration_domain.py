"""Route Canada pages and redirect bookmarks from the former host."""
from django.http import HttpResponseNotFound, HttpResponsePermanentRedirect
from django.utils.encoding import iri_to_uri

from core.branding import CANADA_BRAND, CANADA_ORIGIN


LEGACY_HOSTS = frozenset({"immigration97.com", "www.immigration97.com"})
CANADA_PREFIXES = ("/canada/", "/prep/", "/jobs/canada/")
ACCOUNT_PAGES = {"/accounts/login/", "/accounts/register/"}
LEGACY_PROFILE_PREFIXES = ("/b/immigration97-douala", "/business/@immigration97-douala")
LEGACY_CALLBACKS = {
    "/accounts/social/google/login/callback/",
    "/accounts/social/facebook/login/callback/",
    "/accounts/google/login/callback/",
    "/accounts/facebook/login/callback/",
    "/payments/campay/return/",
    "/canada/pass/retour/",
}
LEGACY_WEBHOOKS = {"/payments/webhook/", "/payments/campay/webhook/", "/canada/pass/stripe/webhook/"}
LEGACY_DESTINATIONS = {
    "/": "/canada/",
    "/dashboard/": "/canada/parcours/",
    "/accounts/go/": "/canada/parcours/",
    "/favicon.ico/": "/static/img/logo.png",
}


def is_canada_path(path):
    return (path.rstrip("/") + "/").startswith(CANADA_PREFIXES)


class ImmigrationDomainMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        legacy_host = request.get_host().split(":", 1)[0].lower() in LEGACY_HOSTS
        path = request.path_info.rstrip("/") + "/"
        method = request.method
        if method in {"GET", "HEAD"}:
            for prefix in LEGACY_PROFILE_PREFIXES:
                if path.startswith(prefix + "/"):
                    suffix = path[len(prefix):]
                    query = request.META.get("QUERY_STRING", "")
                    target = f"/b/e-shelle-canada-douala{suffix}"
                    return HttpResponsePermanentRedirect(target + (f"?{query}" if query else ""))

        if legacy_host:
            callback = method in {"GET", "HEAD"} and path in LEGACY_CALLBACKS
            webhook = method == "POST" and path in LEGACY_WEBHOOKS
            if not (callback or webhook):
                if method not in {"GET", "HEAD"}:
                    return HttpResponseNotFound()
                target = LEGACY_DESTINATIONS.get(path, request.path)
                query = request.META.get("QUERY_STRING", "")
                if path == "/tarifs/":
                    target = "/accounts/upgrade/"
                    query = f"{query}&app=prep" if query else "app=prep"
                if path in ACCOUNT_PAGES and "next" not in request.GET:
                    query = f"{query}&next=/canada/parcours/" if query else "next=/canada/parcours/"
                # Use a fixed origin even when the incoming path starts with two slashes.
                return HttpResponsePermanentRedirect(
                    CANADA_ORIGIN + "/" + iri_to_uri(target.lstrip("/")) + (f"?{query}" if query else "")
                )
            request.is_legacy_canada_host = True

        next_url = request.GET.get("next", "")
        canada_account = path in ACCOUNT_PAGES and next_url.startswith(CANADA_PREFIXES)
        canada_pricing = path == "/accounts/upgrade/" and request.GET.get("app") == "prep"
        if legacy_host or is_canada_path(path) or canada_pricing or canada_account:
            request.is_canada_space = True
            request.site_brand = CANADA_BRAND

        response = self.get_response(request)
        if legacy_host:
            for cookie in response.cookies.values():
                cookie["domain"] = ""
        return response
