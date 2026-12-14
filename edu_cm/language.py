from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from django.conf import settings
from django.middleware.locale import LocaleMiddleware
from django.urls import Resolver404, resolve
from django.utils.cache import patch_vary_headers
from django.views.i18n import set_language


class SiteLocaleMiddleware(LocaleMiddleware):
    def process_response(self, request, response):
        response = super().process_response(request, response)
        # LocaleMiddleware already varies by Accept-Language. The site selector writes a cookie.
        patch_vary_headers(response, ("Cookie",))
        return response


def switch_language(request):
    response = set_language(request)
    if request.POST.get("language") not in dict(settings.LANGUAGES):
        response.cookies.pop(settings.LANGUAGE_COOKIE_NAME, None)
    if not response.cookies or not response.has_header("Location"):
        return response
    destination = urlsplit(response["Location"])
    filters = parse_qsl(destination.query, keep_blank_values=True)
    if not any(key == "lang" for key, _ in filters):
        return response
    try:
        match = resolve(destination.path)
    except Resolver404:
        return response
    if getattr(match.func, "uses_public_language", False):
        query = urlencode([(key, value) for key, value in filters if key != "lang"])
        response["Location"] = urlunsplit(destination._replace(query=query))
    return response
