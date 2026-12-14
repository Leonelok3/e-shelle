from functools import wraps

from django.conf import settings
from django.utils.translation import get_language, override


def language_urls(base, original, translated):
    if "en" not in dict(settings.LANGUAGES):
        return {}
    original, translated = original.strip(), translated.strip()
    if original and translated and original.casefold() != translated.casefold():
        return {"fr": base, "en": f"{base}?lang=en"}
    return {}


def localized_public_page(view):
    @wraps(view)
    def localized(request, *args, **kwargs):
        language = request.GET.get("lang")
        if language not in {"fr", "en"} or language not in dict(settings.LANGUAGES):
            return view(request, *args, **kwargs)
        previous = request.LANGUAGE_CODE
        with override(language):
            request.LANGUAGE_CODE = language
            try:
                response = view(request, *args, **kwargs)
                response.headers["Content-Language"] = language
                return response
            finally:
                request.LANGUAGE_CODE = previous
    localized.uses_public_language = True
    return localized


def localized_canonical(base, alternatives):
    return alternatives.get(get_language(), base)
